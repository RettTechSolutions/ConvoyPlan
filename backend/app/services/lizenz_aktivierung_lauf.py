"""Aktivieren ausführen: Code einlösen, Lizenz abholen, Aktivierungsdatei schreiben.

Die Regeln stehen in ``lizenz_aktivierung.py``; hier Datenbank und Netz.

Zustand in ``system_settings`` unter ``lizenz.aktivierung`` (JSON): Kennung der
Anfrage, Zustand, die letzten vier Zeichen des Codes, Zeitpunkte und der letzte
Fehler. Der Code selbst wird **nicht** gespeichert — eingelöst ist eingelöst, und
eine Wiederholung der Anfrage braucht nur die Kennung.

Abgeholt wird, solange die Anfrage offen ist: beim Blick ins Portal und im
Hintergrund jede Minute (``abholen_loop``), höchstens ``OFFEN_TAGE`` lang. Ausgestellt
wird im Takt der Verwaltung des Lizenzservers, also meist nach weniger als einer
Minute; der Superadmin muss dafür die Seite nicht offen halten.
"""
import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.organization import Organization
from app.models.settings import SystemSetting
from app.services import betriebsart, instanz_identitaet, lizenz_meldung_lauf
from app.services import lizenz_aktivierung as la
from app.services import lizenz_meldung as lm
from app.services.instance import (
    gesperrte_aussteller,
    get_or_create_instance_id,
    get_saved_license_key,
    lizenz_pruefen,
    save_license_key,
)

logger = logging.getLogger(__name__)

ZUSTAND_SCHLUESSEL = "lizenz.aktivierung"
TAKT_S = 60
# Beim Blick ins Portal nicht öfter fragen als so — das Portal fragt alle paar Sekunden.
MINDESTABSTAND_S = 5
OFFEN_TAGE = 7


def _client() -> httpx.AsyncClient:
    """Eine Stelle für den Client — die Tests stellen hier den Lizenzserver."""
    return httpx.AsyncClient(timeout=lm.FRIST_S)


def basis() -> str | None:
    url = (settings.lizenzserver_url or "").strip().rstrip("/")
    return url or None


def _jetzt() -> datetime:
    return datetime.now(timezone.utc)


def _zeit(t: datetime) -> str:
    return t.replace(microsecond=0).isoformat()


def _lesen_zeit(text: object) -> datetime | None:
    if not isinstance(text, str):
        return None
    try:
        t = datetime.fromisoformat(text)
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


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


async def _schreiben(db: AsyncSession, stand: dict) -> None:
    wert = json.dumps(stand, ensure_ascii=False)
    zeile = await db.get(SystemSetting, ZUSTAND_SCHLUESSEL)
    if zeile is None:
        db.add(SystemSetting(key=ZUSTAND_SCHLUESSEL, value=wert))
    else:
        zeile.value = wert
    await db.commit()


async def _aendern(db: AsyncSession, **felder) -> dict:
    stand = await zustand(db)
    stand.update(felder)
    await _schreiben(db, stand)
    return stand


async def verwerfen(db: AsyncSession) -> None:
    await _schreiben(db, {})


def offen(stand: dict, jetzt: datetime | None = None) -> bool:
    """Ob noch abgeholt wird: Anfrage gestellt, nichts ausgestellt, nicht zu alt."""
    if stand.get("zustand") != la.ANGEFRAGT or not stand.get("anfrage"):
        return False
    seit = _lesen_zeit(stand.get("angefragt"))
    return seit is not None and (jetzt or _jetzt()) - seit < timedelta(days=OFFEN_TAGE)


# ── Was mitgeht ──────────────────────────────────────────────────────────


async def betreiber_vorschlag(db: AsyncSession) -> str:
    """Name der ersten echten Organisation — der Lizenzserver legt damit den Kunden an.

    Nur ein Vorschlag: Das Portal zeigt ihn im Feld, und was dort steht, geht hinaus.
    """
    name = (
        await db.execute(
            select(Organization.name)
            .where(Organization.is_demo.is_(False))
            .order_by(Organization.created_at)
            .limit(1)
        )
    ).scalar_one_or_none()
    return name or ""


async def _koerper(db: AsyncSession, code: str, betreiber: str) -> dict:
    identitaet = await instanz_identitaet.laden(db)
    return la.koerper(
        instance_id=await get_or_create_instance_id(db),
        instance_pub=identitaet.pub,
        zeit=_zeit(_jetzt()),
        code=code,
        betreiber=betreiber,
        version=settings.app_version or "",
    )


# ── Online ───────────────────────────────────────────────────────────────


async def aktivieren(db: AsyncSession, eingabe: str, betreiber: str) -> dict:
    """Code einlösen. Liefert den neuen Zustand oder wirft ``AktivierungFehler``.

    Holt danach gleich einmal ab — ist die Lizenz schon da (der Server hatte die
    Anfrage schon und hat ausgestellt), ist der Superadmin damit fertig.
    """
    url = basis()
    if url is None:
        raise la.AktivierungFehler(
            "Kein Lizenzserver eingestellt (LIZENZSERVER_URL). Nehmen Sie die Aktivierungsdatei.", 409
        )
    code = la.code_pruefen(eingabe)
    k = await _koerper(db, code, betreiber)
    roh = lm.koerper_bytes(k)
    identitaet = await instanz_identitaet.laden(db)
    kopf = {
        "Content-Type": "application/json",
        lm.KOPF_ZEIT: k["zeit"],
        lm.KOPF_SIGNATUR: identitaet.signieren(lm.signierte_bytes(k["zeit"], roh)),
    }
    try:
        async with _client() as client:
            antwort = await client.post(url + la.AKTIVIEREN_PFAD, content=roh, headers=kopf)
    except httpx.HTTPError as e:
        raise la.AktivierungFehler(
            f"Lizenzserver nicht erreichbar ({type(e).__name__}). Ohne Verbindung geht es "
            "mit der Aktivierungsdatei.",
            502,
        ) from e
    if antwort.status_code != 200:
        raise la.fehler_aus_status(antwort.status_code)
    geprueft = la.antwort_pruefen(
        antwort.content,
        antwort.headers.get(lm.KOPF_SIGNATUR),
        antwort.headers.get(lm.KOPF_ZERTIFIKAT),
        k["instance_id"],
        _jetzt().date(),
        await gesperrte_aussteller(db),
    )
    jetzt = _zeit(_jetzt())
    await _schreiben(
        db,
        {
            "anfrage": geprueft.daten["anfrage"],
            "zustand": la.ANGEFRAGT,
            "code_ende": la.code_ende(code),
            "angefragt": jetzt,
            "letzte_abfrage": None,
            "letzter_fehler": None,
            "geprueft": geprueft.geprueft,
        },
    )
    return await abholen(db, erzwingen=True)


async def _lizenz_uebernehmen(db: AsyncSession, lizenz: str) -> tuple[str, str | None]:
    """Prüfen und speichern. Liefert (Zustand, Fehler)."""
    from app.middleware.license_guard import reset_license_cache

    info = await lizenz_pruefen(db, lizenz)
    if not info.valid:
        logger.warning("Lizenz vom Lizenzserver gilt hier nicht: %s", info.error)
        return la.UNGUELTIG, f"Die ausgestellte Lizenz gilt hier nicht: {info.error}"
    if lizenz.strip() != (await get_saved_license_key(db)).strip():
        await save_license_key(db, lizenz.strip())
    await instanz_identitaet.hinweis_erledigen_wenn_gebunden(db, info)
    reset_license_cache()
    await betriebsart.aktualisieren(db)
    # Der Lizenzserver soll den neuen Stand gleich sehen, nicht erst in 24 h.
    lizenz_meldung_lauf.bald_melden()
    return la.AKTIVIERT, None


async def abholen(db: AsyncSession, *, erzwingen: bool = False) -> dict:
    """Einmal nachfragen, wenn eine Anfrage offen ist. Wirft nicht."""
    stand = await zustand(db)
    url = basis()
    if url is None or not offen(stand):
        return stand
    zuletzt = _lesen_zeit(stand.get("letzte_abfrage"))
    if not erzwingen and zuletzt and _jetzt() - zuletzt < timedelta(seconds=MINDESTABSTAND_S):
        return stand

    anfrage = stand["anfrage"]
    stand["letzte_abfrage"] = _zeit(_jetzt())
    try:
        async with _client() as client:
            antwort = await client.get(url + la.ABHOLEN_PFAD + anfrage)
        if antwort.status_code == 404:
            # Unbekannt beim Server: Die Anfrage ist weg (Datenbank zurückgespielt).
            # Neu einlösen geht nicht, der Code ist verbraucht — das sagt der Text.
            stand.update(
                zustand=la.ZURUECKGEZOGEN,
                letzter_fehler="Der Lizenzserver kennt diese Anfrage nicht mehr. Bitte beim Hersteller melden.",
            )
            await _schreiben(db, stand)
            return stand
        if antwort.status_code != 200:
            raise la.fehler_aus_status(antwort.status_code)
        geprueft = la.antwort_pruefen(
            antwort.content,
            antwort.headers.get(lm.KOPF_SIGNATUR),
            antwort.headers.get(lm.KOPF_ZERTIFIKAT),
            await get_or_create_instance_id(db),
            _jetzt().date(),
            await gesperrte_aussteller(db),
            anfrage=anfrage,
        )
    except la.AktivierungFehler as e:
        stand["letzter_fehler"] = e.text
        await _schreiben(db, stand)
        return stand
    except httpx.HTTPError as e:
        stand["letzter_fehler"] = f"Lizenzserver nicht erreichbar ({type(e).__name__})"
        await _schreiben(db, stand)
        return stand

    daten = geprueft.daten
    stand["letzter_fehler"] = None
    stand["geprueft"] = geprueft.geprueft
    if daten["zustand"] == la.ZURUECKGEZOGEN:
        stand["zustand"] = la.ZURUECKGEZOGEN
        stand["letzter_fehler"] = "Der Hersteller hat den Code zurückgezogen."
    elif (
        daten["zustand"] == la.AUSGESTELLT
        and isinstance(daten.get("lizenz"), str)
        and daten["lizenz"].strip()
        and not await instanz_identitaet.lesbar(db)
    ):
        # Die Lizenz ist an genau diesen Schlüssel gebunden und lässt sich gerade
        # nicht prüfen. Nicht als „gilt hier nicht" verwerfen: Mit der richtigen .env
        # holt der nächste Abruf sie ab.
        stand["letzter_fehler"] = f"{instanz_identitaet.MELDUNG} — die Lizenz wird abgeholt, sobald er es wieder ist."
    elif daten["zustand"] == la.AUSGESTELLT and isinstance(daten.get("lizenz"), str) and daten["lizenz"].strip():
        zustand_neu, fehler = await _lizenz_uebernehmen(db, daten["lizenz"])
        stand.update(zustand=zustand_neu, letzter_fehler=fehler, ausgestellt=_zeit(_jetzt()))
        if zustand_neu == la.AKTIVIERT:
            stand["umgebung"] = bool(settings.license_key)
    await _schreiben(db, stand)
    return stand


async def abholen_loop() -> None:
    """Offene Anfragen jede Minute nachfragen. Ohne offene Anfrage kostet das eine
    Datenbankabfrage je Minute und keinen Netzverkehr."""
    while True:
        await asyncio.sleep(TAKT_S)
        try:
            async with AsyncSessionLocal() as db:
                if offen(await zustand(db)):
                    await abholen(db)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Lizenz abholen: unerwarteter Fehler")


# ── Datei ────────────────────────────────────────────────────────────────


async def datei(db: AsyncSession, eingabe: str, betreiber: str) -> dict:
    """Die Anfrage als signierte Datei. Der Code ist freiwillig — ohne ihn stellt
    der Hersteller von Hand aus, die Datei belegt dann nur die Instanz."""
    code = la.code_pruefen(eingabe) if eingabe.strip() else ""
    identitaet = await instanz_identitaet.laden(db)
    return la.aktivierungsdatei(identitaet.signieren, await _koerper(db, code, betreiber))
