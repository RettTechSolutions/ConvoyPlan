"""Betriebsart der Instanz: selbst gehostet oder Hosting-Server.

Derselbe Code läuft an beiden Stellen. Die Betriebsart schaltet keine
Funktionen frei und keine ab, sie entscheidet über **Standards**: was eine
Instanz von sich aus ankündigt, wohin Meldungen gehen und später, was das
Adminportal zeigt. Eine zweite Codebasis für Selbsthoster hieße doppelte Tests
und Migrationen, die auseinanderlaufen; ein Schalter heißt eine Zeile.

Unbekannte Werte gelten als ``selfhost``. Das ist die zurückhaltendere Seite:
eine Selbsthoster-Instanz, die sich als Hosting-Server ausgäbe, nähme
Meldungen fremder Instanzen an und kündigte sich bei Suchmaschinen an.

**Hosting braucht die Lizenz** (seit 2026-12). ``INSTANCE_MODE=hosting`` ist der
Wunsch, die Erlaubnis kommt aus einer Lizenz v3 mit dem Modul ``hosting``,
gebunden an genau diese Instanz (``instance_id`` **und** ``instance_pub``). Fehlt
eins, gilt ``selfhost`` — mit Warnung im Log und Hinweis im Portal
(``zustand()``). Unter AGPL ist das ein Zaun für Ehrliche: es verhindert, dass
sich eine Instanz aus Versehen oder ohne Vertrag als Bereitsteller ausgibt. Den
Datenbestand schützt weiter die Signatur der Datenstände.

Ein **Ablauf** nimmt die Erlaubnis nicht weg — sonst stünden mit dem Hosting-
Server Katalog, Datenstände und Meldungsannahme aller Kundeninstanzen still.
Widerruf, gesperrter Aussteller und falsche Bindung nehmen sie weg.

``aktuell()`` ist synchron und hat viele Leser; die Prüfung braucht die
Datenbank. Deshalb liegt die Erlaubnis im Speicher und wird gesetzt beim Start,
nach jeder Lizenzänderung (dieselben Stellen wie ``reset_license_cache``) und
alle ``PRUEF_ABSTAND_S`` (``erlaubnis_loop``, auch für mehrere Backends).
"""

import asyncio
import logging
from dataclasses import dataclass

from app.config import settings

logger = logging.getLogger(__name__)

SELFHOST = "selfhost"
HOSTING = "hosting"
BETRIEBSARTEN = (SELFHOST, HOSTING)

# Name des Moduls in der Lizenz v3 (Lizenzserver, ``ausstellen.MODULE``).
LIZENZ_MODUL = HOSTING
PRUEF_ABSTAND_S = 300
# Solange die erste Prüfung scheitert (Datenbank startet noch), öfter.
WIEDERHOLEN_S = 30


@dataclass(frozen=True)
class Erlaubnis:
    erlaubt: bool
    grund: str = ""
    # Abgelaufen, aber noch erlaubt: das Portal warnt.
    abgelaufen: bool = False


_erlaubnis = Erlaubnis(False, "Noch nicht geprüft")
_gemeldet: str | None = None


def gewuenscht() -> str:
    """Was ``INSTANCE_MODE`` verlangt — ohne Lizenz."""
    wert = (settings.instance_mode or "").strip().lower()
    if wert in BETRIEBSARTEN:
        return wert
    if wert:
        logger.warning("INSTANCE_MODE=%r ist unbekannt — gilt als %s", settings.instance_mode, SELFHOST)
    return SELFHOST


def aktuell() -> str:
    if gewuenscht() == HOSTING and _erlaubnis.erlaubt:
        return HOSTING
    return SELFHOST


def ist_hosting() -> bool:
    return aktuell() == HOSTING


def erlaubnis_aus_lizenz(info, instance_id: str, instance_pub: str, widerrufen: bool) -> Erlaubnis:
    """Die Regel, ohne Datenbank. ``info`` ist ein ``LicenseInfo`` aus ``lizenz_pruefen``."""
    if widerrufen:
        return Erlaubnis(False, "Die Lizenz wurde widerrufen")
    if info.version != 3:
        return Erlaubnis(False, "Hosting braucht eine Lizenz v3 mit dem Modul hosting")
    if LIZENZ_MODUL not in (info.module or []):
        if not info.valid and info.error:
            return Erlaubnis(False, f"Lizenz ungültig: {info.error}")
        return Erlaubnis(False, "Die Lizenz enthält das Modul hosting nicht")
    # Bindung hier selbst: ``_validate_v3`` prüft sie erst nach dem Ablauf und
    # überspringt sie bei leeren Werten — beides darf hier nicht durchgehen.
    if not (info.instance_id and info.instance_pub):
        return Erlaubnis(False, "Die Hosting-Lizenz ist an keine Instanz gebunden")
    if info.instance_id != instance_id or info.instance_pub != instance_pub:
        return Erlaubnis(False, "Die Hosting-Lizenz gilt für eine andere Instanz")
    if info.valid:
        return Erlaubnis(True)
    if info.expired:
        return Erlaubnis(True, f"Lizenz abgelaufen am {info.expires}", abgelaufen=True)
    return Erlaubnis(False, f"Lizenz ungültig: {info.error}")


def setzen(e: Erlaubnis) -> None:
    """Für ``aktualisieren`` und Tests. Meldet einen Wechsel einmal im Log."""
    global _erlaubnis, _gemeldet
    _erlaubnis = e
    if gewuenscht() != HOSTING:
        _gemeldet = None
        return
    schluessel = f"{e.erlaubt}:{e.grund}"
    if schluessel == _gemeldet:
        return
    _gemeldet = schluessel
    if not e.erlaubt:
        logger.warning("INSTANCE_MODE=hosting, aber keine Hosting-Erlaubnis (%s) — läuft als selfhost", e.grund)
    elif e.abgelaufen:
        logger.warning("Hosting-Lizenz abgelaufen (%s) — Hosting bleibt, bitte verlängern", e.grund)
    else:
        logger.info("Hosting-Erlaubnis aus der Lizenz bestätigt")


async def aktualisieren(db) -> Erlaubnis:
    """Erlaubnis aus der gespeicherten bzw. Umgebungslizenz neu bestimmen."""
    from app.services import instance, instanz_identitaet

    if gewuenscht() != HOSTING:
        e = Erlaubnis(False, "INSTANCE_MODE ist nicht hosting")
        setzen(e)
        return e
    key = (settings.license_key or await instance.get_saved_license_key(db)).strip()
    if not key:
        e = Erlaubnis(False, "Keine Lizenz eingespielt")
    else:
        info = await instance.lizenz_pruefen(db, key)
        instance_id = await instance.get_or_create_instance_id(db)
        identitaet = await instanz_identitaet.versuchen(db)
        if identitaet is None:
            e = Erlaubnis(False, instanz_identitaet.MELDUNG)
        else:
            e = erlaubnis_aus_lizenz(info, instance_id, identitaet.pub, await instance.ist_widerrufen(db, key))
    setzen(e)
    return e


async def aktualisieren_sicher() -> bool:
    """Mit eigener Sitzung, wirft nicht. True, wenn geprüft werden konnte."""
    from app.database import AsyncSessionLocal

    try:
        async with AsyncSessionLocal() as db:
            await aktualisieren(db)
        return True
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("Hosting-Erlaubnis konnte nicht geprüft werden")
        return False


async def erlaubnis_loop(zuletzt_ok: bool) -> None:
    """Aus dem Lifespan, nach der ersten Prüfung dort. Danach alle ``PRUEF_ABSTAND_S``,
    nach einem Fehlschlag (Datenbank startet noch) alle ``WIEDERHOLEN_S``."""
    while True:
        await asyncio.sleep(PRUEF_ABSTAND_S if zuletzt_ok else WIEDERHOLEN_S)
        zuletzt_ok = await aktualisieren_sicher()


def zustand() -> dict:
    """Für Portal und Statusabfragen."""
    return {
        "betriebsart": aktuell(),
        "gewuenscht": gewuenscht(),
        "hosting_erlaubt": _erlaubnis.erlaubt,
        "hosting_grund": _erlaubnis.grund,
        "hosting_lizenz_abgelaufen": _erlaubnis.abgelaufen,
    }
