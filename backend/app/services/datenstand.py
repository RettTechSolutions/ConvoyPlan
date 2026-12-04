"""Veröffentlichte, signierte Datenstände statt der Live-Datenbank.

Phase 3 im Plan (intern, Repo ConvoyPlan-Lizenzserver,
docs/architektur/2026-12-02-saas-und-onprem-trennen.md).
Bis hierher holte eine Instanz den Leitstellen-Katalog direkt aus der
Datenbank des Hosting-Servers: eine halbe Bearbeitung im Portal ging beim
nächsten Abgleich an alle. Jetzt veröffentlicht der Superadmin einen **Stand**
(Version, Änderungsliste), und nur der geht hinaus.

Drei Regeln:

- **Der Inhalt ist kanonisches JSON** (`kanonisch`), gespeichert gzip-komprimiert
  mit seinem SHA-256. Gleicher Inhalt, gleicher Hash: ein Veröffentlichen ohne
  Änderung legt keine neue Version an.
- **Signiert wird je Auslieferung**, nicht je Stand: über Datensatz, Version,
  SHA-256 **und die Instanzkennung des Empfängers** (`signierter_text`). Eine
  Instanz nimmt nur an, was für sie signiert ist; eine weitergegebene Kopie trägt
  nachweisbar, an wen sie ausgeliefert wurde. Kopieren verhindert das nicht.
- **Der öffentliche Schlüssel steht im Code** (`OEFFENTLICHER_SCHLUESSEL_B64`) wie
  beim Lizenzschlüssel — aus der Umgebung geladen, könnte ihn jeder ersetzen. Der
  private liegt nur auf dem Hosting-Server (`DATENSTAND_SIGNATURSCHLUESSEL`),
  erzeugt mit `scripts/datenschluessel-erzeugen.py`. Solange die Konstante leer
  ist, holen Instanzen weiter den Katalog wie bisher (`aktiv()`); aktiv wird die
  Signatur mit dem Release, das den Schlüssel trägt.
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
import zlib
from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

# Öffentlicher Ed25519-Schlüssel des Herstellers für Datenstände (32 Bytes, base64).
# Eingetragen 2026-12-04. Leer hieße: Signatur nicht eingerichtet, Katalog wie
# vorher. Nie aus Umgebung oder Datenbank laden; tauschen nur per Release, bevor
# der Hosting-Server mit einem neuen privaten Schlüssel signiert.
OEFFENTLICHER_SCHLUESSEL_B64 = "rlzUOszCEaSSEf65U7oifX4IVbRcCSC76CejhbX8TLM="

# Obergrenze für den entpackten Inhalt — eine Antwort darf die Instanz nicht fluten.
MAX_ENTPACKT_BYTES = 200 * 1024 * 1024
# So viele Namen je Art stehen in der Änderungsliste, der Rest als Zahl.
MAX_NAMEN = 50
PROTOKOLL = "convoyplan-datenstand/1"


class DatenstandFehler(Exception):
    """Ein ausgelieferter Stand ist unbrauchbar: Hash, Signatur oder Inhalt."""


def aktiv() -> bool:
    return bool(OEFFENTLICHER_SCHLUESSEL_B64)


# ── Inhalt ───────────────────────────────────────────────────────────────


def kanonisch(obj) -> bytes:
    """Eindeutige Bytes für denselben Inhalt: sortierte Schlüssel, ohne Leerraum."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sha256(daten: bytes) -> str:
    return hashlib.sha256(daten).hexdigest()


def packen(daten: bytes) -> bytes:
    # mtime=0: dieselben Bytes ergeben dieselbe Datei.
    return gzip.compress(daten, mtime=0)


def entpacken(daten: bytes, grenze: int = MAX_ENTPACKT_BYTES) -> bytes:
    d = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        roh = d.decompress(daten, grenze + 1)
    except zlib.error as exc:
        raise DatenstandFehler("Inhalt ist kein gültiges gzip") from exc
    if len(roh) > grenze or d.unconsumed_tail:
        raise DatenstandFehler("Inhalt ist zu groß")
    return roh


def unterschiede(alt: list[dict], neu: list[dict], schluessel: str = "zentral_id", anzeigename: str = "name") -> dict:
    """Was zwischen zwei Ständen neu, geändert oder entfernt ist — je Eintrag über `schluessel`."""
    a = {e[schluessel]: e for e in alt}
    n = {e[schluessel]: e for e in neu}

    def name(e: dict) -> str:
        return str(e.get(anzeigename) or e[schluessel])

    neu_ = sorted(name(n[k]) for k in n.keys() - a.keys())
    weg = sorted(name(a[k]) for k in a.keys() - n.keys())
    geaendert = sorted(name(n[k]) for k in n.keys() & a.keys() if kanonisch(n[k]) != kanonisch(a[k]))

    def kappe(namen: list[str]) -> dict:
        return {"anzahl": len(namen), "namen": namen[:MAX_NAMEN]}

    return {"neu": kappe(neu_), "geaendert": kappe(geaendert), "entfernt": kappe(weg)}


# ── Signatur ─────────────────────────────────────────────────────────────


def signierter_text(datensatz: str, version: int, inhalt_sha256: str, instanz: str) -> bytes:
    return f"{PROTOKOLL}\n{datensatz}\n{version}\n{inhalt_sha256}\n{instanz}".encode()


def signieren(text: bytes, privat_b64: str) -> str:
    schluessel = Ed25519PrivateKey.from_private_bytes(base64.b64decode(privat_b64))
    return base64.b64encode(schluessel.sign(text)).decode()


def signatur_gueltig(text: bytes, signatur_b64: str, oeffentlich_b64: str | None = None) -> bool:
    pub = oeffentlich_b64 if oeffentlich_b64 is not None else OEFFENTLICHER_SCHLUESSEL_B64
    if not pub:
        return False
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(pub)).verify(base64.b64decode(signatur_b64), text)
        return True
    except (InvalidSignature, ValueError):
        return False


def passt_zum_code(privat_b64: str) -> bool:
    """Gehört der private Schlüssel des Servers zum öffentlichen im Code?"""
    if not privat_b64 or not aktiv():
        return False
    try:
        roh = Ed25519PrivateKey.from_private_bytes(base64.b64decode(privat_b64)).public_key().public_bytes_raw()
    except ValueError:
        return False
    return base64.b64encode(roh).decode() == OEFFENTLICHER_SCHLUESSEL_B64


# ── Auslieferung und Annahme ─────────────────────────────────────────────


@dataclass(frozen=True)
class Angenommen:
    datensatz: str
    version: int
    inhalt: dict


def ausliefern(datensatz: str, version: int, inhalt_gz: bytes, inhalt_sha256: str, instanz: str, privat_b64: str) -> dict:
    """Was der Hosting-Server einer Instanz schickt — signiert für genau sie."""
    return {
        "protokoll": PROTOKOLL,
        "datensatz": datensatz,
        "version": version,
        "sha256": inhalt_sha256,
        "instanz": instanz,
        "inhalt": base64.b64encode(inhalt_gz).decode(),
        "signatur": signieren(signierter_text(datensatz, version, inhalt_sha256, instanz), privat_b64),
    }


def annehmen(antwort: dict, datensatz: str, instanz: str, oeffentlich_b64: str | None = None) -> Angenommen:
    """Prüft einen ausgelieferten Stand, bevor irgendetwas davon übernommen wird.

    Erst Form, dann Hash über die entpackten Bytes, dann die Signatur — mit der
    **eigenen** Instanzkennung, nicht der aus der Antwort."""
    try:
        if antwort.get("protokoll") != PROTOKOLL or antwort.get("datensatz") != datensatz:
            raise DatenstandFehler("Antwort ist kein Datenstand dieses Datensatzes")
        version = int(antwort["version"])
        gz = base64.b64decode(antwort["inhalt"], validate=True)
        signatur = str(antwort["signatur"])
        angegeben = str(antwort["sha256"])
    except (KeyError, TypeError, ValueError) as exc:
        raise DatenstandFehler("Antwort ist unvollständig") from exc
    roh = entpacken(gz)
    if sha256(roh) != angegeben:
        raise DatenstandFehler("Inhalt passt nicht zu seinem Hash")
    if not signatur_gueltig(signierter_text(datensatz, version, angegeben, instanz), signatur, oeffentlich_b64):
        raise DatenstandFehler("Signatur ungültig — nicht vom Hersteller oder nicht für diese Instanz")
    try:
        inhalt = json.loads(roh)
    except ValueError as exc:
        raise DatenstandFehler("Inhalt ist kein JSON") from exc
    if not isinstance(inhalt, dict) or inhalt.get("datensatz") != datensatz:
        raise DatenstandFehler("Inhalt gehört nicht zu diesem Datensatz")
    return Angenommen(datensatz=datensatz, version=version, inhalt=inhalt)
