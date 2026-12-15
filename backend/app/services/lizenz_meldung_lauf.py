"""Meldung an den Lizenzserver ausführen: Zahlen sammeln, senden, Antwort anwenden.

Die Regeln stehen in ``lizenz_meldung.py``; hier nur Datenbank und Netz.
Gegenstelle ist ``LIZENZSERVER_URL`` (Standard ``https://lizenz.convoyplan.de``).

Zustand in ``system_settings`` unter ``lizenz.meldung`` (JSON): laufende Nummer,
letzter Versuch und Erfolg, letzter Fehler, Fehler in Folge, Hinweise des
Servers und die **zuletzt gesendete Nutzlast** — das Portal zeigt genau sie,
nicht eine Beschreibung davon.

Gemeldet wird, wenn ``LIZENZSERVER_URL`` gesetzt ist und die Instanz entweder
lizenziert ist (Teil des Vertrags) oder ``LIZENZ_MELDUNG`` nicht ausschaltet (E9).
Im Cluster meldet nur ein Prozess zugleich (``pg_try_advisory_lock``), damit die
Nummern nicht durcheinander kommen.
"""
import asyncio
import hashlib
import json
import logging
import os
import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import AsyncSessionLocal, engine
from app.models.convoy import Convoy
from app.models.organization import Organization, UserOrganization
from app.models.settings import SystemSetting
from app.services import betriebsart, instanz_identitaet, knoten, lizenz_kette, org_module, org_plan
from app.services import lizenz_meldung as lm
from app.services.instance import (
    GESPERRT_SCHLUESSEL,
    WIDERRUFEN_SCHLUESSEL,
    aktuelle_lizenz,
    gesperrte_aussteller,
    get_or_create_instance_id,
    get_saved_license_key,
    lizenz_pruefen,
    save_license_key,
)

logger = logging.getLogger(__name__)

ZUSTAND_SCHLUESSEL = "lizenz.meldung"
SPERRE = knoten.sperrschluessel("lizenz-meldung")
# Ohne Meldung (abgeschaltet, anderer Prozess meldet) wird so oft nachgesehen,
# ob sich daran etwas geändert hat.
NACHSEHEN_S = 3600


def _client() -> httpx.AsyncClient:
    """Eine Stelle für den Client — die Tests stellen hier den Lizenzserver."""
    return httpx.AsyncClient(timeout=lm.FRIST_S)


def basis() -> str | None:
    url = (settings.lizenzserver_url or "").strip().rstrip("/")
    return url or None


async def aktiv(db: AsyncSession) -> bool:
    if basis() is None:
        return False
    if settings.lizenz_meldung:
        return True
    return (await aktuelle_lizenz(db)).valid


# ── Zustand ──────────────────────────────────────────────────────────────


async def zustand(db: AsyncSession) -> dict:
    zeile = await db.get(SystemSetting, ZUSTAND_SCHLUESSEL)
    if zeile is None:
        return {}
    try:
        wert = json.loads(zeile.value or "{}")
    except ValueError:
        return {}
    return wert if isinstance(wert, dict) else {}


async def _setzen(db: AsyncSession, key: str, wert: str) -> None:
    zeile = await db.get(SystemSetting, key)
    if zeile is None:
        db.add(SystemSetting(key=key, value=wert))
    else:
        zeile.value = wert


async def _zustand_schreiben(db: AsyncSession, **felder) -> dict:
    stand = await zustand(db)
    stand.update(felder)
    await _setzen(db, ZUSTAND_SCHLUESSEL, json.dumps(stand, ensure_ascii=False))
    return stand


async def naechste_seq(db: AsyncSession) -> int:
    """Die nächste Nummer — gespeichert, **bevor** gesendet wird.

    Ginge sie nach dem Senden verloren (Absturz, Neustart), käme dieselbe
    Nummer zweimal, und der Lizenzserver hielte die Instanz für einen Klon.
    """
    await db.execute(
        insert(SystemSetting)
        .values(key=ZUSTAND_SCHLUESSEL, value="{}")
        .on_conflict_do_nothing(index_elements=["key"])
    )
    await db.execute(
        select(SystemSetting)
        .where(SystemSetting.key == ZUSTAND_SCHLUESSEL)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    seq = int((await zustand(db)).get("seq", 0)) + 1
    await _zustand_schreiben(db, seq=seq)
    await db.commit()
    return seq


# ── Was gemeldet wird ────────────────────────────────────────────────────


async def zahlen(db: AsyncSession) -> tuple[lm.OrgZahlen, ...]:
    orgs = (await db.execute(select(Organization.id, Organization.name, Organization.is_demo))).all()
    if not orgs:
        return ()
    nutzung = await org_plan.nutzung_alle(db)
    mitglieder = dict(
        (
            await db.execute(
                select(UserOrganization.organization_id, func.count(UserOrganization.user_id)).group_by(
                    UserOrganization.organization_id
                )
            )
        ).all()
    )
    seit = datetime.now(timezone.utc) - timedelta(days=30)
    konvois = dict(
        (
            await db.execute(
                select(Convoy.organization_id, func.count(Convoy.id))
                .where(Convoy.organization_id.is_not(None), Convoy.created_at >= seit)
                .group_by(Convoy.organization_id)
            )
        ).all()
    )
    module = await org_module.fuer_orgs(db, [o.id for o in orgs])
    leer = org_plan.Nutzung(fahrzeuge=0, planer=0, tracker=0)
    aus = []
    for o in orgs:
        n = nutzung.get(o.id, leer)
        aus.append(
            lm.OrgZahlen(
                id=str(o.id),
                name=o.name,
                demo=bool(o.is_demo),
                fahrzeuge=n.fahrzeuge,
                planer=n.planer,
                mitglieder=mitglieder.get(o.id, 0),
                tracker=n.tracker,
                konvois_30_tage=konvois.get(o.id, 0),
                module=tuple(m for m, frei in module.get(o.id, {}).items() if frei),
            )
        )
    return tuple(aus)


def _region() -> str:
    try:
        from app.api.routes.region import _active_region_paths

        return "|".join(p for p in _active_region_paths() if p)
    except Exception:
        return ""


def _commit() -> str:
    sha = os.environ.get("GIT_SHA", "")
    return "" if not sha or sha == "unknown" else sha[:12]


async def stand(db: AsyncSession) -> lm.Stand:
    from app.services.update_check import resolve_channel

    schluessel = settings.license_key or await get_saved_license_key(db)
    info = await aktuelle_lizenz(db)
    identitaet = await instanz_identitaet.laden(db)
    kanal, _ = await resolve_channel(db)
    return lm.Stand(
        instance_id=await get_or_create_instance_id(db),
        instance_pub=identitaet.pub,
        lizenz_schluessel=schluessel or "",
        lizenz_id=info.license_id if schluessel else "",
        version=settings.app_version or "",
        kanal=kanal,
        commit=_commit(),
        betriebsart=betriebsart.aktuell(),
        demo_modus=not info.valid,
        region=_region(),
        # Nur ein Abdruck: Der Name des Rechners geht niemanden etwas an, aber
        # zwei Knoten mit demselben Schlüssel sind kein Klon.
        knoten=hashlib.sha256(knoten.node_id().encode()).hexdigest()[:16],
        organisationen=await zahlen(db),
    )


def _jetzt() -> datetime:
    return datetime.now(timezone.utc)


def _zeit(t: datetime) -> str:
    return t.replace(microsecond=0).isoformat()


async def vorschau(db: AsyncSession) -> dict | None:
    """Was die nächste Meldung enthielte, ohne Nummer zu verbrauchen.

    ``None``, solange der Instanzschlüssel nicht lesbar ist — dann geht nichts hinaus."""
    try:
        return lm.nutzlast(await stand(db), seq=0, zeit=_zeit(_jetzt()))
    except instanz_identitaet.NichtLesbar:
        return None


# ── Senden ───────────────────────────────────────────────────────────────


@dataclass
class Ergebnis:
    ok: bool
    abstand_s: int
    fehler: str = ""


async def _anwenden(db: AsyncSession, wirkung: lm.Wirkung) -> list[str]:
    """Die Wirkung einer geprüften Antwort speichern. Liefert, was sich änderte."""
    from app.middleware.license_guard import reset_license_cache

    geaendert: list[str] = []
    bisher = await gesperrte_aussteller(db)
    if wirkung.gesperrte_aussteller != bisher:
        await _setzen(db, GESPERRT_SCHLUESSEL, json.dumps(sorted(wirkung.gesperrte_aussteller)))
        geaendert.append("gesperrte_aussteller")

    schluessel = settings.license_key or await get_saved_license_key(db)
    if wirkung.widerrufen is not None and schluessel.strip():
        sha = lizenz_kette.lizenz_sha256(schluessel)
        zeile = await db.get(SystemSetting, WIDERRUFEN_SCHLUESSEL)
        bisher_widerrufen = zeile is not None and zeile.value == sha
        if wirkung.widerrufen and not bisher_widerrufen:
            await _setzen(db, WIDERRUFEN_SCHLUESSEL, sha)
            geaendert.append("widerrufen")
            logger.warning("Der Lizenzserver hat die Lizenz dieser Instanz widerrufen — Demo-Modus.")
        elif not wirkung.widerrufen and bisher_widerrufen:
            await _setzen(db, WIDERRUFEN_SCHLUESSEL, "")
            geaendert.append("widerruf_aufgehoben")

    if wirkung.lizenz_neu:
        info = await lizenz_pruefen(db, wirkung.lizenz_neu)
        if not info.valid:
            logger.warning("Neue Lizenz vom Lizenzserver ist hier nicht gültig: %s", info.error)
        elif settings.license_key:
            # LICENSE_KEY aus der Umgebung schlägt den gespeicherten — die neue
            # läge ungenutzt in der Datenbank. Gespeichert wird sie trotzdem,
            # das Portal sagt, dass die Umgebung nachgezogen werden muss.
            await save_license_key(db, wirkung.lizenz_neu)
            geaendert.append("lizenz_neu_umgebung")
        elif wirkung.lizenz_neu.strip() != (await get_saved_license_key(db)).strip():
            await save_license_key(db, wirkung.lizenz_neu)
            geaendert.append("lizenz_neu")
        if info.valid:
            await instanz_identitaet.hinweis_erledigen_wenn_gebunden(db, info)

    await db.commit()
    if geaendert:
        reset_license_cache()
        await betriebsart.aktualisieren(db)
    return geaendert


async def melden(db: AsyncSession) -> Ergebnis:
    """Eine Meldung, mit allem drum herum. Wirft nicht — ein Fehler ist ein Ergebnis."""
    url = basis()
    if url is None:
        return Ergebnis(ok=False, abstand_s=NACHSEHEN_S, fehler="Kein Lizenzserver eingestellt")

    # Ohne lesbaren Schlüssel keine Signatur — und keine Nummer verbraucht, kein
    # neuer Schlüssel. Ein Fehlversuch wie jeder andere, mit eigenem Text.
    try:
        s = await stand(db)
        identitaet = await instanz_identitaet.laden(db)
    except instanz_identitaet.NichtLesbar:
        await db.rollback()
        fehler = instanz_identitaet.MELDUNG
        await _zustand_schreiben(
            db, letzter_fehler=fehler, naechste=_zeit(_jetzt() + timedelta(seconds=NACHSEHEN_S))
        )
        await db.commit()
        return Ergebnis(ok=False, abstand_s=NACHSEHEN_S, fehler=fehler)
    seq = await naechste_seq(db)
    zeit = _zeit(_jetzt())
    koerper = lm.nutzlast(s, seq, zeit)
    roh = lm.koerper_bytes(koerper)
    kopf = {
        "Content-Type": "application/json",
        lm.KOPF_ZEIT: zeit,
        lm.KOPF_SIGNATUR: identitaet.signieren(lm.signierte_bytes(zeit, roh)),
    }
    await _zustand_schreiben(db, letzter_versuch=zeit, letzte_nutzlast=koerper)
    await db.commit()

    fehler = ""
    wirkung: lm.Wirkung | None = None
    try:
        async with _client() as client:
            antwort = await client.post(url + lm.MELDE_PFAD, content=roh, headers=kopf)
        if antwort.status_code != 200:
            raise lm.AntwortFehler(f"Lizenzserver antwortete {antwort.status_code}")
        geprueft = lm.antwort_pruefen(
            antwort.content,
            antwort.headers.get(lm.KOPF_SIGNATUR),
            antwort.headers.get(lm.KOPF_ZERTIFIKAT),
            s.instance_id,
            seq,
            _jetzt().date(),
            await gesperrte_aussteller(db),
        )
        wirkung = lm.auswerten(geprueft, await gesperrte_aussteller(db))
    except lm.AntwortFehler as e:
        fehler = str(e)
    except httpx.HTTPError as e:
        fehler = f"Lizenzserver nicht erreichbar ({type(e).__name__})"

    if wirkung is None:
        folge = int((await zustand(db)).get("fehler_in_folge", 0)) + 1
        abstand = lm.rueckzug_s(folge)
        await _zustand_schreiben(
            db,
            letzter_fehler=fehler,
            fehler_in_folge=folge,
            naechste=_zeit(_jetzt() + timedelta(seconds=abstand)),
        )
        await db.commit()
        logger.info("Meldung an den Lizenzserver gescheitert: %s", fehler)
        return Ergebnis(ok=False, abstand_s=abstand, fehler=fehler)

    geaendert = await _anwenden(db, wirkung)
    felder = {
        "letzter_erfolg": zeit,
        "letzter_fehler": "",
        "fehler_in_folge": 0,
        "naechste": _zeit(_jetzt() + timedelta(seconds=wirkung.abstand_s)),
        "geprueft": geprueft.geprueft,
    }
    if geprueft.geprueft:
        felder["hinweise"] = wirkung.hinweise
        felder["lizenz_neu_umgebung"] = "lizenz_neu_umgebung" in geaendert
    await _zustand_schreiben(db, **felder)
    await db.commit()
    return Ergebnis(ok=True, abstand_s=wirkung.abstand_s)


async def melden_gesperrt() -> Ergebnis | None:
    """Melden, wenn kein anderer Prozess es gerade tut. None = ein anderer tut es."""
    async with engine.connect() as conn:
        if not await conn.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": SPERRE}):
            return None
        try:
            async with AsyncSessionLocal() as db:
                if not await aktiv(db):
                    return Ergebnis(ok=False, abstand_s=NACHSEHEN_S, fehler="Meldung abgeschaltet")
                return await melden(db)
        finally:
            await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": SPERRE})


async def meldedatei(db: AsyncSession) -> dict:
    """Die Meldung als Datei — verbraucht eine Nummer wie eine Meldung online."""
    s = await stand(db)
    identitaet = await instanz_identitaet.laden(db)
    seq = await naechste_seq(db)
    koerper = lm.nutzlast(s, seq, _zeit(_jetzt()))
    await _zustand_schreiben(db, letzte_meldedatei=koerper["zeit"], letzte_nutzlast=koerper)
    await db.commit()
    return lm.meldedatei(identitaet.signieren, koerper)


# Weckt meldung_loop vor dem nächsten planmäßigen Termin (bis zu 24 h). Gesetzt nach
# jeder neu gespeicherten Lizenz: Sonst zeigt der Lizenzserver einen Tag lang den
# Stand von vorher — gemeldet am 2026-12-04, „Demo" und „selfhost" nach der Aktivierung
# einer Hosting-Lizenz. Ohne laufende Schleife (Tests, Skripte) bewirkt es nichts.
_angestossen = False
_wecker: asyncio.Event | None = None
BALD_VERZUG_S = 5


def bald_melden() -> None:
    """Die nächste Meldung vorziehen. Wirft nicht, wartet nicht."""
    global _angestossen
    _angestossen = True
    if _wecker is not None:
        _wecker.set()


def angestossen() -> bool:
    return _angestossen


async def _warten(abstand: float) -> None:
    global _angestossen, _wecker
    # Je Durchgang ein frisches Event: Ein asyncio.Event gehört der Schleife, in der
    # zuerst darauf gewartet wurde.
    _wecker = asyncio.Event()
    if not _angestossen:
        try:
            await asyncio.wait_for(_wecker.wait(), timeout=abstand)
        except asyncio.TimeoutError:
            return
    _angestossen = False
    # Kurz warten: Wer bald_melden ruft, steckt meist noch in seiner Transaktion.
    await asyncio.sleep(BALD_VERZUG_S)


async def meldung_loop() -> None:
    """Kurz nach dem Start melden, danach im Abstand, den der Server vorgibt.

    Ohne Netz scheitert jede Meldung still und mit wachsendem Abstand; die
    Instanz läuft davon unberührt weiter.
    """
    await asyncio.sleep(random.uniform(*lm.START_VERZUG_S))
    while True:
        abstand: float = NACHSEHEN_S
        try:
            ergebnis = await melden_gesperrt()
            if ergebnis is not None:
                abstand = lm.mit_zufall(ergebnis.abstand_s) if ergebnis.ok else ergebnis.abstand_s
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Meldung an den Lizenzserver: unerwarteter Fehler")
        await _warten(abstand)

