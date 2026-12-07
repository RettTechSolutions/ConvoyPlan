"""Der TLS-Modus des Reverse Proxy, nach der Ersteinrichtung änderbar.

Bis 2026-12 legte der Setup-Assistent den Modus einmal fest, und danach ging
er nur noch per SQL zu ändern. Gemeldet (2026-12-07): Installiert mit
``--tls internal`` für eine Domain, die nur im eigenen Netz auflöst, im
Assistenten aber Let's Encrypt gewählt. Caddy lieferte trotzdem weiter ein
Zertifikat aus — das der internen CA aus der Zeit vor der Einrichtung, aus
seinem Zwischenspeicher. Erst der neu erstellte Container beim nächsten Update
hatte keins mehr, versuchte ACME und bekam ``NXDOMAIN``: kein HTTPS, auch kein
Portal. Eine Korrektur in ``/certs/Caddyfile`` von Hand hielt nicht, weil jedes
Neuschreiben (Reparatur im Portal, Nachrüstung beim Start) wieder aus der
Datenbank erzeugt.

Drei Regeln:

- **Die Datenbank bleibt die Wahrheit** (``system_settings.tls_mode``). Geändert
  wird sie hier, nicht in der Datei; die Datei folgt.
- **Erst übernimmt Caddy, dann wird gespeichert.** Lehnt Caddy die Konfiguration
  ab oder ist seine Admin-API nicht erreichbar, ändert sich nichts — auch nicht
  an ``cert.pem``/``key.pem``. Sonst stünde beim nächsten Neustart eine
  Konfiguration im Volume, die nie jemand laufen gesehen hat.
- **Gezeigt wird auch, was Caddy ausliefert** (``ausgeliefert``), nicht nur, was
  eingestellt ist. Genau dieser Unterschied — eingestellt Let's Encrypt,
  ausgeliefert die interne CA — ist der Zustand, der erst beim nächsten Update
  auffällt.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import ssl
import tempfile
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from cryptography.x509.oid import NameOID
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.settings import SystemSetting
from app.services import caddy_config

logger = logging.getLogger(__name__)

LETSENCRYPT = "letsencrypt"
INTERN = "internal"
EIGEN = "custom"
MODI = (LETSENCRYPT, INTERN, EIGEN)

# Aussteller der Zertifikate aus Caddys eigener CA („Caddy Local Authority -
# ECC Intermediate"). Daran erkennt die Anzeige ein internes Zertifikat.
CADDY_CA = "Caddy Local Authority"

# Caddys HTTPS-Port im Container (HTTPS_PORT verschiebt nur den Port am Host).
TLS_PORT = 443

_TLS_ZEILE = re.compile(r"^[ \t]+tls(?:[ \t]+(\S+))?", re.MULTILINE)


def modus_normalisieren(wert: str | None) -> str:
    """``auto`` (Vorgabe von ``_persisted_setup_values``) und leer sind beide
    Let's Encrypt — sie erzeugen dieselbe Datei."""
    wert = (wert or "").strip().lower()
    return wert if wert in (INTERN, EIGEN) else LETSENCRYPT


def modus_aus_caddyfile(text: str) -> str:
    """Welchen Modus eine Caddyfile tatsächlich trägt.

    Keine ``tls``-Zeile heißt automatisch (Let's Encrypt), ``tls internal``
    die interne CA, alles andere mit Argument ein eigenes Zertifikat. Eine
    leere ``tls``-Zeile gibt es in Caddy nicht; sie zählt als automatisch."""
    # Nur der Block der Domain: die Blöcke aus ADDITIONAL_HOSTS tragen für
    # lokale Namen immer `tls internal` und sagten sonst „interne CA".
    for m in _TLS_ZEILE.finditer(caddy_config.domain_block(text)):
        arg = m.group(1)
        if arg is None:
            continue
        return INTERN if arg == "internal" else EIGEN
    return LETSENCRYPT


def installer_modus() -> str:
    """``internal``, wenn der Installer die interne CA gewählt hat, sonst leer.

    Mehr sagt ``CADDY_TLS_MODE`` nicht: leer heißt nur „nichts Besonderes"."""
    return INTERN if settings.setup_tls_mode.strip().lower() == INTERN else ""


@dataclass(frozen=True)
class Ausgeliefert:
    """Das Zertifikat, das Caddy für die Domain gerade ausliefert."""

    aussteller: str
    gueltig_bis: str  # ISO 8601
    intern: bool


@dataclass(frozen=True)
class TlsBefund:
    domain: str | None
    modus: str | None  # aus der Datenbank; None ohne Ersteinrichtung
    datei_modus: str | None  # aus /certs/Caddyfile; None ohne Datei
    installer: str
    eigenes_zertifikat: bool
    ausgeliefert: Ausgeliefert | None  # None: nicht feststellbar

    @property
    def hinweise(self) -> list[str]:
        """Was der Betreiber wissen muss, als fertige Sätze fürs Portal."""
        if self.modus is None:
            return [
                "Die Ersteinrichtung hat keine Domain hinterlegt — der Proxy läuft "
                "mit der Konfiguration aus der Umgebung (.env)."
            ]
        aus: list[str] = []
        if self.modus == LETSENCRYPT and self.ausgeliefert and self.ausgeliefert.intern:
            aus.append(
                "Eingestellt ist Let's Encrypt, Caddy liefert aber ein Zertifikat "
                "seiner internen Zertifizierungsstelle aus. Offenbar bekommt er "
                "keins von Let's Encrypt — ist die Domain aus dem Internet nicht "
                "erreichbar, gibt es nach dem nächsten Neustart des Proxy (etwa "
                "beim nächsten Update) gar kein Zertifikat mehr. Dann hier die "
                "interne Zertifizierungsstelle wählen."
            )
        if self.installer == INTERN and self.modus != INTERN:
            aus.append(
                "Der Installer hat die interne Zertifizierungsstelle gewählt "
                "(CADDY_TLS_MODE=internal), eingestellt ist "
                f"{BEZEICHNUNG[self.modus]}. Das ist nur richtig, wenn die Domain "
                "inzwischen aus dem Internet erreichbar ist."
            )
        if self.datei_modus is not None and self.datei_modus != self.modus:
            aus.append(
                "Die hinterlegte Proxy-Konfiguration verwendet "
                f"{BEZEICHNUNG[self.datei_modus]}, eingestellt ist "
                f"{BEZEICHNUNG[self.modus]} — sie wurde vermutlich von Hand "
                "geändert. Jedes Neuschreiben (Proxy-Reparatur, Nachrüstung beim "
                "Start) setzt sie auf die Einstellung zurück. Bitte den Modus "
                "hier festlegen."
            )
        return aus


BEZEICHNUNG = {
    LETSENCRYPT: "Let's Encrypt",
    INTERN: "die interne Zertifizierungsstelle",
    EIGEN: "ein eigenes Zertifikat",
}


def _cert_pfade() -> tuple[Path, Path]:
    return caddy_config.CERTS_DIR / "cert.pem", caddy_config.CERTS_DIR / "key.pem"


async def ausgeliefertes_zertifikat(domain: str) -> Ausgeliefert | None:
    """Das Zertifikat, mit dem Caddy für ``domain`` antwortet, oder None.

    Gefragt wird der Proxy im Docker-Netz (Host aus ``CADDY_ADMIN_URL``,
    ``TLS_PORT``) mit der Domain als SNI — ohne Prüfung, es geht ums Ansehen."""
    host = urlparse(settings.caddy_admin_url).hostname or "caddy"
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(host, TLS_PORT, ssl=ctx, server_hostname=domain), timeout=5.0
        )
    except Exception as exc:
        logger.debug("Zertifikat des Proxy nicht abrufbar: %s", exc)
        return None
    try:
        der = writer.get_extra_info("ssl_object").getpeercert(binary_form=True)
    finally:
        writer.close()
        with suppress(Exception):
            await writer.wait_closed()
    if not der:
        return None
    return zertifikat_beschreiben(der)


def zertifikat_beschreiben(der: bytes) -> Ausgeliefert:
    cert = x509.load_der_x509_certificate(der)
    namen = cert.issuer.get_attributes_for_oid(NameOID.COMMON_NAME) or cert.issuer.get_attributes_for_oid(
        NameOID.ORGANIZATION_NAME
    )
    aussteller = str(namen[0].value) if namen else cert.issuer.rfc4514_string()
    return Ausgeliefert(
        aussteller=aussteller,
        gueltig_bis=cert.not_valid_after_utc.isoformat(),
        intern=aussteller.startswith(CADDY_CA),
    )


async def befund(db: AsyncSession) -> TlsBefund:
    werte = await caddy_config._persisted_setup_values(db)
    datei_modus = None
    if caddy_config.CADDYFILE_PATH.is_file():
        try:
            datei_modus = modus_aus_caddyfile(caddy_config.CADDYFILE_PATH.read_text())
        except OSError:
            datei_modus = None
    cert, key = _cert_pfade()
    domain = werte[0] if werte else None
    return TlsBefund(
        domain=domain,
        modus=modus_normalisieren(werte[1]) if werte else None,
        datei_modus=datei_modus,
        installer=installer_modus(),
        eigenes_zertifikat=cert.is_file() and key.is_file(),
        ausgeliefert=await ausgeliefertes_zertifikat(domain) if domain else None,
    )


class Abgelehnt(ValueError):
    """Eingabe oder Zustand, an dem das Setzen scheitert — die Meldung geht so
    ins Portal."""


def zertifikat_pruefen(cert_pem: str, key_pem: str) -> None:
    """PEM lesbar, und der Schlüssel gehört zum Zertifikat.

    Das Zweite prüft der Assistent nicht; hier schon, weil ein Paar, das nicht
    zusammenpasst, Caddy beim Laden ablehnt — und das soll als Satz ankommen,
    nicht als „Caddy hat nicht übernommen"."""
    try:
        cert = x509.load_pem_x509_certificate(cert_pem.encode())
    except Exception:
        raise Abgelehnt("Das Zertifikat ist kein gültiges PEM.") from None
    try:
        key = load_pem_private_key(key_pem.encode(), password=None)
    except Exception:
        raise Abgelehnt("Der Schlüssel ist kein gültiges, unverschlüsseltes PEM.") from None
    fmt = (serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    if cert.public_key().public_bytes(*fmt) != key.public_key().public_bytes(*fmt):
        raise Abgelehnt("Schlüssel und Zertifikat gehören nicht zusammen.")


def _ersetzen(ziel: Path, inhalt: bytes, rechte: int) -> None:
    """Atomar ersetzen, wie ``caddy_config._caddyfile_schreiben``."""
    ziel.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=ziel.parent, prefix=f".{ziel.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(inhalt)
        os.chmod(tmp, rechte)
        os.replace(tmp, ziel)
    except BaseException:
        with suppress(OSError):
            os.unlink(tmp)
        raise


@dataclass(frozen=True)
class Ergebnis:
    dauerhaft: bool
    meldung: str


async def setzen(db: AsyncSession, modus: str, cert_pem: str = "", key_pem: str = "") -> Ergebnis:
    """Den TLS-Modus wechseln. Wirft ``Abgelehnt``, wenn nichts geändert wurde."""
    if modus not in MODI:
        raise Abgelehnt("Unbekannter TLS-Modus.")
    werte = await caddy_config._persisted_setup_values(db)
    if werte is None:
        raise Abgelehnt(
            "Die Ersteinrichtung hat keine Domain hinterlegt — daraus lässt sich "
            "keine Proxy-Konfiguration erzeugen."
        )
    domain, _alt, acme_email = werte

    cert_pfad, key_pfad = _cert_pfade()
    neues_paar = bool(cert_pem.strip() or key_pem.strip())
    if modus == EIGEN:
        if neues_paar:
            if not (cert_pem.strip() and key_pem.strip()):
                raise Abgelehnt("Zertifikat und Schlüssel gehören zusammen hochgeladen.")
            zertifikat_pruefen(cert_pem, key_pem)
        elif not (cert_pfad.is_file() and key_pfad.is_file()):
            raise Abgelehnt("Für ein eigenes Zertifikat bitte Zertifikat und Schlüssel angeben.")
    elif neues_paar:
        raise Abgelehnt("Zertifikat und Schlüssel gibt es nur beim eigenen Zertifikat.")

    caddyfile = caddy_config.generate_caddyfile(domain, modus, acme_email)

    # Ein neues Paar muss liegen, bevor Caddy lädt — er liest es von der Platte.
    # Das alte wird gemerkt und zurückgelegt, wenn Caddy nicht übernimmt.
    vorher: dict[Path, bytes | None] = {}
    if modus == EIGEN and neues_paar:
        for pfad in (cert_pfad, key_pfad):
            vorher[pfad] = pfad.read_bytes() if pfad.is_file() else None
        try:
            _ersetzen(cert_pfad, cert_pem.encode(), 0o644)
            _ersetzen(key_pfad, key_pem.encode(), 0o600)
        except OSError as exc:
            _zuruecklegen(vorher)
            raise Abgelehnt(
                "Zertifikat und Schlüssel ließen sich nicht ablegen. "
                + caddy_config._rechte_hinweis(exc)
            ) from None

    if not await caddy_config.reload_caddy(caddyfile):
        _zuruecklegen(vorher)
        raise Abgelehnt(
            "Caddy hat die neue Konfiguration nicht übernommen — seine Admin-API "
            "war nicht erreichbar, oder er hat sie abgelehnt (Logs des "
            "Caddy-Containers). Geändert wurde nichts."
        )

    zeile = await db.scalar(select(SystemSetting).where(SystemSetting.key == "tls_mode"))
    if zeile is None:
        db.add(SystemSetting(key="tls_mode", value=modus))
    else:
        zeile.value = modus
    await db.commit()

    try:
        caddy_config._caddyfile_schreiben(caddyfile)
    except OSError as exc:
        logger.warning("Caddyfile nach TLS-Wechsel nicht geschrieben: %s", exc)
        return Ergebnis(False, (
            f"Caddy verwendet jetzt {BEZEICHNUNG[modus]}, hinterlegen ließ sich die "
            f"Konfiguration aber nicht. {caddy_config._rechte_hinweis(exc)} Bis "
            "dahin startet ein neuer Caddy-Container mit der alten Datei."
        ))

    logger.info("TLS-Modus des Proxy auf %s gesetzt (Domain %s)", modus, domain)
    meldung = f"Caddy verwendet jetzt {BEZEICHNUNG[modus]}."
    if modus == LETSENCRYPT:
        meldung += (
            " Das Zertifikat holt er im Hintergrund; dafür muss die Domain aus dem "
            "Internet über Port 80 und 443 erreichbar sein. Ein Zertifikat aus dem "
            "vorigen Modus kann er bis zu seinem nächsten Neustart weiter ausliefern "
            "— die Anzeige „Ausgeliefert“ sagt, welches gerade gilt."
        )
    elif modus == INTERN:
        meldung += " Die Browser müssen der Wurzel der internen CA vertrauen."
    return Ergebnis(True, meldung)


def _zuruecklegen(vorher: dict[Path, bytes | None]) -> None:
    for pfad, inhalt in vorher.items():
        try:
            if inhalt is None:
                pfad.unlink(missing_ok=True)
            else:
                _ersetzen(pfad, inhalt, 0o600 if pfad.name == "key.pem" else 0o644)
        except OSError:
            logger.warning("Konnte %s nicht zurücklegen", pfad, exc_info=True)
