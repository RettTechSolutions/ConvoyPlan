"""Aufträge des Portals an den Updater (Einbinden, Zeitplan, Ziele …).

Das Backend darf den Host nicht anfassen; der Updater (root, Docker-Socket) tut es. Der Weg
ist eine Datei je Auftrag in ``/update_status/auftraege``, so wie ``docker/updater/sicherung.sh``
sie liest (``auftraege_runde``, ``_auftrag_wert``):

* ``<uuid>.json``, eine Zeile JSON, **jeder** Wert ``base64(utf-8)`` — der Updater liest mit
  ``sed`` und führt nichts aus, Sonderzeichen können nichts anrichten. Schlüssel ``art`` plus
  die Felder der Art.
* Geschrieben wird über eine Datei ohne Endung ``.json`` (``O_EXCL``, 0600, fsync) und
  ``rename``: der Updater sieht nie eine halbe Datei.
* Er löscht die Datei vor der Ausführung und schreibt ``<uuid>.ergebnis.json`` (fester
  Text, keine Eingabewerte). Was nach ``VERFALL_S`` unabgeholt liegt, ist verfallen
  (``aufraeumen``) — der Updater wartet mit Stack-Aufträgen, solange etwas läuft. Er führt
  einen Auftrag nach derselben Frist auch nicht mehr aus (``AUFTRAG_VERFALL_S`` in
  ``sicherung.sh``) und meldet ``code: verfallen``; ``ergebnis`` liest das als ``verfallen``.
"""
import base64
import json
import os
import re
import uuid
from typing import Any

AUFTRAEGE_DIR = "/update_status/auftraege"
VERFALL_S = 600
ERGEBNIS_AUFBEWAHRUNG_S = 3600
ARTEN = frozenset({"einbinden", "skripte", "verzeichnis", "zeitplan", "ziel_anlegen", "ziel_aendern",
                   "ziel_pausieren", "ziel_fortsetzen", "ziel_entfernen", "ziel_abbrechen"})
_SCHLUESSEL = re.compile(r"^[a-z][a-z0-9_]*$")  # s3_…, sftp_key_b64
# Was aus dem Ergebnis des Updaters hinausgeht (er schreibt noch auftrag, art, ende).
_ERGEBNIS_FELDER = ("ok", "code", "meldung", "aktiv_ab", "hostkey")


class AblageFehler(Exception):
    """Die Auftragsdatei konnte nicht abgelegt werden (Volume nicht beschreibbar)."""


def _pfad(auftrag_id: str, endung: str) -> str:
    p = os.path.normpath(os.path.join(AUFTRAEGE_DIR, f"{auftrag_id}{endung}"))
    if not p.startswith(os.path.normpath(AUFTRAEGE_DIR) + os.sep):
        raise KeyError(auftrag_id)
    return p


def _uuid(auftrag_id: str) -> str:
    try:
        u = uuid.UUID(auftrag_id)
    except (ValueError, AttributeError, TypeError) as exc:
        raise KeyError(auftrag_id) from exc
    if str(u) != auftrag_id:
        raise KeyError(auftrag_id)
    # Pfade entstehen nur aus dieser, aus dem UUID-Objekt gebauten Zeichenkette.
    return str(u)


def schreiben(art: str, felder: dict[str, str]) -> str:
    """Legt einen Auftrag ab und gibt seine ID zurück."""
    if art not in ARTEN:
        raise ValueError(f"unbekannte Art {art!r}")
    daten = {"art": art, **felder}
    for k, v in daten.items():
        if not _SCHLUESSEL.match(k) or not isinstance(v, str):
            raise ValueError(f"ungültiges Feld {k!r}")
    zeile = json.dumps({k: base64.b64encode(v.encode("utf-8")).decode("ascii")
                        for k, v in daten.items()}) + "\n"
    auftrag_id = str(uuid.uuid4())
    tmp = _pfad(auftrag_id, ".tmp")
    try:
        os.makedirs(AUFTRAEGE_DIR, mode=0o700, exist_ok=True)
        os.chmod(AUFTRAEGE_DIR, 0o700)
        fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="ascii") as f:
                f.write(zeile)
                f.flush()
                os.fsync(f.fileno())
            os.rename(tmp, _pfad(auftrag_id, ".json"))
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except OSError as exc:
        raise AblageFehler(str(exc)) from exc
    return auftrag_id


def ergebnis(auftrag_id: str, jetzt: float) -> dict[str, Any]:
    """Stand eines Auftrags: offen, fertig oder verfallen. ``KeyError`` bei fremder ID."""
    auftrag_id = _uuid(auftrag_id)
    try:
        with open(_pfad(auftrag_id, ".ergebnis.json"), encoding="utf-8") as f:
            roh = json.load(f)
    except (OSError, ValueError):
        roh = None
    if isinstance(roh, dict):
        if roh.get("code") == "verfallen":
            # Der Updater hat den Auftrag nach VERFALL_S verworfen statt ausgeführt.
            return {"status": "verfallen"}
        r: dict[str, Any] = {"status": "fertig"}
        r.update({k: roh[k] for k in _ERGEBNIS_FELDER if k in roh})
        return r
    if os.path.exists(_pfad(auftrag_id, ".verfallen")):
        return {"status": "verfallen"}
    try:
        mtime = os.stat(_pfad(auftrag_id, ".json")).st_mtime
    except OSError:
        # Weder Datei noch Ergebnis: der Updater hat sie aufgenommen und arbeitet noch.
        return {"status": "offen"}
    return {"status": "verfallen" if jetzt - mtime > VERFALL_S else "offen"}


def aufraeumen(jetzt: float) -> int:
    """Verfallene Aufträge löschen (mit Merker), alte Ergebnisse und Merker entfernen."""
    n = 0
    try:
        namen = os.listdir(AUFTRAEGE_DIR)
    except OSError:
        return 0
    for name in namen:
        pfad = os.path.join(AUFTRAEGE_DIR, name)
        try:
            alter = jetzt - os.stat(pfad).st_mtime
            if name.endswith(".ergebnis.json") or name.endswith(".verfallen"):
                if alter > ERGEBNIS_AUFBEWAHRUNG_S:
                    os.unlink(pfad)
            elif name.endswith(".json") and alter > VERFALL_S:
                os.unlink(pfad)
                merker = os.open(pfad[:-5] + ".verfallen", os.O_CREAT | os.O_WRONLY, 0o600)
                os.close(merker)
                n += 1
            elif name.endswith(".tmp") and alter > VERFALL_S:
                os.unlink(pfad)
        except OSError:
            continue
    return n
