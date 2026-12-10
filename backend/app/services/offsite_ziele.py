"""Ziele der Kopie außer Haus: Regeln ohne Netz, Datenbank und Dateien.

Ausgeführt wird beim Updater (``docker/updater/sicherung.sh``, ``_auftrag_ziel_*``);
hier steht, was das Backend vorher entscheidet:

* ``braucht_wartezeit`` — ob eine Änderung 24 h wartet, erneut anmelden verlangt und
  allen Superadmins gemailt wird. Dieselbe Regel steht im Updater
  (``_ziel_braucht_wartezeit``); wer eine ändert, zieht die andere mit. Das Backend ist
  **mindestens so streng**: Was der Updater wartet, wartet hier auch — sonst ginge eine
  Änderung ohne Bestätigung und Mail durch, die der Updater dann 24 h hält. Unbekannter
  alter Stand wartet.
* Die Mails nennen Art, Name und Rechner, nie Zugangsdaten, Bucket oder Pfad. Jeder
  Baustein ist HTML-escaped. Mit einer Vorlage aus dem Register (``offsite_register``)
  heißt die Art wie die Vorlage („Wasabi“ statt „S3“), und der Rechner kommt aus deren
  Feld oder ist ein fester Name („Google Drive“).
"""
from __future__ import annotations

import html
import secrets
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from app.config import settings

if TYPE_CHECKING:
    from app.services.offsite_register import Vorlage

WARTEZEIT = timedelta(hours=24)

ART_NAMEN = {"s3": "S3", "webdav": "WebDAV", "sftp": "SFTP", "onedrive": "OneDrive", "rclone": "rclone",
             "rclone_typ": "rclone"}
_LOESCHEN = ("anbieter", "server")


def ziel_id_neu() -> str:
    return "z" + secrets.token_hex(4)


def _tage(x: Any) -> int | None:
    return x if isinstance(x, int) and not isinstance(x, bool) else None


def braucht_wartezeit(alt: dict, aenderung: dict, zugang: bool) -> bool:
    """Zugang, Löschen auf ``server``, Aufbewahrung gesenkt — oder alter Stand unbekannt.

    ``alt`` ist ein Ziel aus dem Status (``modus``, ``aufbewahrung_tage``), ``aenderung``
    die Anfrage (``loeschen``, ``aufbewahrung_tage``)."""
    if zugang:
        return True
    alt_loeschen = alt.get("loeschen", alt.get("modus"))
    if alt_loeschen not in _LOESCHEN:
        return True
    if aenderung.get("loeschen") == "server" and alt_loeschen != "server":
        return True
    alt_tage = _tage(alt.get("aufbewahrung_tage"))
    if alt_tage is None:
        return True
    neu_tage = aenderung.get("aufbewahrung_tage")
    if neu_tage is not None and (_tage(neu_tage) is None or neu_tage < alt_tage):
        return True
    return False


def _hostname(wert: str) -> str | None:
    if "://" not in wert:
        wert = "https://" + wert
    try:
        return urlsplit(wert).hostname or None
    except ValueError:
        return None


def ziel_host(art: str, zugang: dict | None, vorlage: Vorlage | None = None) -> str | None:
    """Rechnername des Ziels für die Mail — kein Bucket, kein Pfad, kein Benutzer.

    Mit Vorlage deren fester Name oder der Rechner aus ihrem Feld (bei ``rclone_typ`` unter
    ``zugang["felder"]``; leer = Vorgabe des Feldes); sonst wie ohne Vorlage."""
    z = zugang or {}
    if vorlage is not None:
        if vorlage.rechner_fest:
            return vorlage.rechner_fest
        if vorlage.rechner_feld:
            quelle = z.get("felder") if isinstance(z.get("felder"), dict) else z
            wert = str(quelle.get(vorlage.rechner_feld) or "").strip()
            if not wert:
                wert = next((f.vorgabe for f in vorlage.felder if f.schluessel == vorlage.rechner_feld), "")
            host = _hostname(wert) if wert else None
            if host:
                return host
    if art == "s3":
        endpoint = (z.get("endpoint") or "").strip()
        if not endpoint:
            return "s3.amazonaws.com"
        if "://" not in endpoint:
            endpoint = "https://" + endpoint
        return urlsplit(endpoint).hostname or None
    if art == "webdav":
        return urlsplit(z.get("url") or "").hostname or None
    if art == "sftp":
        return z.get("host") or None
    return None


def aktiv_ab_iso(jetzt: datetime) -> str:
    """Zeitpunkt nach der Wartezeit, im Format, das der Updater annimmt (UTC, ``Z``)."""
    return (jetzt.astimezone(timezone.utc) + WARTEZEIT).strftime("%Y-%m-%dT%H:%M:%SZ")


# ── Mails ────────────────────────────────────────────────────────────────────

def _link() -> str:
    return f"{settings.app_base_url.rstrip('/')}/admin"


def _zeit_text(iso: str | None) -> str:
    if not iso:
        return "-"
    try:
        t = datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return iso
    try:
        from zoneinfo import ZoneInfo

        return f"{t.astimezone(ZoneInfo('Europe/Berlin')):%d.%m.%Y um %H:%M} Uhr"
    except Exception:  # noqa: BLE001 - keine Zeitzonendaten: UTC nennen
        return f"{t:%d.%m.%Y um %H:%M} Uhr (UTC)"


def _betreff(text: str) -> str:
    # Eine Zeile: der Name stammt aus der Eingabe bzw. einer ziel.env.
    return " ".join(text.split())


def _ziel_zeilen(art: str | None, name: str, host: str | None, vorlage: Vorlage | None = None) -> str:
    e = html.escape
    art_name = vorlage.name if vorlage is not None else ART_NAMEN.get(art or "", art or "unbekannt")
    zeilen = [f"<li>Name: <strong>{e(name)}</strong></li>",
              f"<li>Art: {e(art_name)}</li>"]
    if host:
        zeilen.append(f"<li>Rechner: {e(host)}</li>")
    return "<ul>" + "".join(zeilen) + "</ul>"


def _rahmen(absaetze: list[str], link: str | None) -> str:
    link = link or _link()
    teile = "".join(f"<p>{a}</p>" if not a.startswith("<ul>") else a for a in absaetze)
    return (
        "<!DOCTYPE html><html><body style=\"font-family: sans-serif;\">"
        f"{teile}"
        f"<p>Im Portal: <a href=\"{html.escape(link, quote=True)}\">Admin → System → Sicherung</a></p>"
        "<p style=\"color:#666;font-size:12px;\">Diese Mail geht an alle Superadmins der Instanz. "
        "Zugangsdaten stehen nie darin.</p>"
        "</body></html>"
    )


def mail_beantragt(wer: str, art: str, name: str, host: str | None, aktiv_ab: str,
                   link: str | None = None, *, aenderung: bool = False,
                   vorlage: Vorlage | None = None) -> tuple[str, str]:
    e = html.escape
    was = "eine Änderung am Ziel" if aenderung else "ein neues Ziel"
    betreff = _betreff(f"Kopie außer Haus: {'Änderung an' if aenderung else 'neues'} Ziel „{name}“ beantragt")
    return betreff, _rahmen([
        f"{e(wer)} hat für die Kopie außer Haus {was} beantragt:",
        _ziel_zeilen(art, name, host, vorlage),
        f"Frühestens wirksam ab <strong>{e(_zeit_text(aktiv_ab))}</strong>. Bis dahin gilt der bisherige Stand.",
        "War das nicht abgesprochen, kann jeder Superadmin den Antrag im Portal mit einem Klick "
        "abbrechen.",
    ], link)


def mail_aktiv(art: str | None, name: str, aenderung: bool, link: str | None = None, *,
               vorlage: Vorlage | None = None) -> tuple[str, str]:
    if aenderung:
        betreff = _betreff(f"Kopie außer Haus: Änderung an Ziel „{name}“ ist wirksam")
        satz = "Die beantragte Änderung an diesem Ziel der Kopie außer Haus ist jetzt wirksam:"
    else:
        betreff = _betreff(f"Kopie außer Haus: Ziel „{name}“ ist aktiv")
        satz = "Dieses Ziel der Kopie außer Haus ist jetzt aktiv — Sicherungen werden dorthin kopiert:"
    return betreff, _rahmen([satz, _ziel_zeilen(art, name, None, vorlage)], link)


def mail_abgebrochen(wer: str, art: str | None, name: str, link: str | None = None, *,
                     vorlage: Vorlage | None = None) -> tuple[str, str]:
    return _betreff(f"Kopie außer Haus: Antrag für Ziel „{name}“ abgebrochen"), _rahmen([
        f"{html.escape(wer)} hat den wartenden Antrag für dieses Ziel abgebrochen:",
        _ziel_zeilen(art, name, None, vorlage),
        "Es gilt weiter der bisherige Stand.",
    ], link)


def mail_pausiert(wer: str, art: str | None, name: str, link: str | None = None, *,
                  vorlage: Vorlage | None = None) -> tuple[str, str]:
    return _betreff(f"Kopie außer Haus: Ziel „{name}“ pausiert"), _rahmen([
        f"{html.escape(wer)} hat dieses Ziel der Kopie außer Haus pausiert:",
        _ziel_zeilen(art, name, None, vorlage),
        "Bis es fortgesetzt wird, wird nichts dorthin kopiert.",
    ], link)


def mail_entfernt(wer: str, art: str | None, name: str, link: str | None = None, *,
                  vorlage: Vorlage | None = None) -> tuple[str, str]:
    return _betreff(f"Kopie außer Haus: Ziel „{name}“ entfernt"), _rahmen([
        f"{html.escape(wer)} hat dieses Ziel der Kopie außer Haus entfernt:",
        _ziel_zeilen(art, name, None, vorlage),
        "Am Ziel selbst wurde nichts gelöscht; dorthin wird nichts mehr kopiert.",
    ], link)
