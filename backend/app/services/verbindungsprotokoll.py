"""Verbindungsprotokoll: warum von einem Fahrzeug keine Position kam.

Zwei Quellen. Der **Server** sieht, wann ein Fahrer-Link verbunden war und wann zwischen
zwei Positionen eine Lücke lag; das gilt für jeden Client. Die **App** weiß, was am Telefon
war (Ortung aus, App im Hintergrund, App beendet), und reicht es mit dem Frame
``protokoll`` nach, auch nach einem Funkloch.

Nie Koordinaten, Tempo, Slug oder Gerätekennung. Ein Fehler hier darf keine Position
kosten: Geschrieben wird in einer eigenen Transaktion, nach der Position.
"""

import hashlib
import hmac
import logging
import re
import time
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.verbindungsprotokoll import VerbindungsEreignis
from app.models.vehicle_position import VehiclePosition
from app.services import belegung, gruppen, meldezeit, rate_limit

logger = logging.getLogger(__name__)

#: Ab hier ist es eine Lücke — wie ``FUNKSTILLE_MS`` im Frontend. Die App meldet sich auch im
#: Stand jede Minute.
LUECKE_S = 180

#: Höchstens so viele Ereignisse je Fahrzeug und Stunde; ein Link ist kein Schreibrecht auf die Platte.
JE_STUNDE = 120
MAX_IM_BUENDEL = 50

#: Was die App melden darf, je Art die erlaubten Gründe (``None`` = ohne Grund).
APP_ARTEN: dict[str, frozenset[str | None]] = {
    "start": frozenset({"background", "foreground"}),
    "ende": frozenset({None}),
    # Die App war während der Übertragung weg; ``dauer_s`` ab ihrem letzten Lebenszeichen.
    "app_beendet": frozenset({None}),
    "vorn": frozenset({None}),
    "hinten": frozenset({None}),
    # So lange kam am Telefon keine Messung an.
    "ortung_stumm": frozenset({None}),
    "hindernis": frozenset({"services-disabled", "foreground-denied", "ungenau"}),
    "hindernis_weg": frozenset({None}),
}

_ID = re.compile(r"[A-Za-z0-9_-]{1,32}")
_APP = re.compile(r"[A-Za-z0-9 .()_-]{1,40}")
_TAG_S = 86_400


# (Stamm, Fahrzeug) → wann dieser Prozess dafür zuletzt eine Position vom Fahrer-Link annahm. Nur
# damit nicht jede Position eine Abfrage mehr kostet; fehlt ein Eintrag, entscheidet die Datenbank.
_zuletzt: dict[tuple[str, str], float] = {}
_ZULETZT_MAX = 5000


def geraet_hash(convoy_id: str, kennung: str | None) -> str | None:
    """Unterscheidet Geräte im selben Konvoi. Über Konvois hinweg lässt sich nichts verbinden."""
    if kennung is None:
        return None
    text = f"verbindungsprotokoll:{gruppen.stamm(convoy_id)}:{kennung}"
    return hmac.new(settings.jwt_secret.encode(), text.encode(), hashlib.sha256).hexdigest()[:16]


def trennungsgrund(code: int | None) -> str:
    """Aus dem Schließcode der WebSocket: ordentlich geschlossen, Neustart oder abgerissen."""
    if code in (1000, 1001, 1005):
        return "geschlossen"
    return "neustart" if code == 1012 else "abgerissen"


def ereignis_lesen(roh: object, jetzt: datetime) -> dict | None:
    """Ein Ereignis der App als Spaltenwerte, oder ``None``, wenn es nicht verwertbar ist."""
    if not isinstance(roh, dict):
        return None
    art, grund, dauer, kennung = (roh.get(k) for k in ("art", "grund", "dauer_s", "id"))
    if not isinstance(art, str) or not (grund is None or isinstance(grund, str)):
        return None
    if grund not in APP_ARTEN.get(art, ()):
        return None
    if not isinstance(kennung, str) or not _ID.fullmatch(kennung):
        return None
    zeit = meldezeit.abgegeben(roh, jetzt)
    if zeit is None:
        return None
    if isinstance(dauer, bool) or not isinstance(dauer, int) or dauer < 0:
        dauer = None
    return {
        "art": art, "grund": grund, "ereignis_id": kennung, "zeit": zeit,
        "dauer_s": None if dauer is None else min(dauer, _TAG_S),
    }


def _frei(convoy_id: uuid.UUID, vehicle_id: uuid.UUID) -> bool:
    if not settings.rate_limit_enabled:
        return True
    schluessel = f"verbindungsprotokoll:{gruppen.stamm(str(convoy_id))}:{vehicle_id}"
    return rate_limit.check(schluessel, JE_STUNDE, 3600, record=True) is None


async def _schreiben(convoy_id: uuid.UUID, vehicle_id: uuid.UUID, zeilen: list[dict]) -> bool:
    zeilen = [z for z in zeilen if _frei(convoy_id, vehicle_id)]
    if not zeilen:
        return True
    leer = {"grund": None, "dauer_s": None, "geraet": None, "app": None, "ereignis_id": None}
    try:
        async with AsyncSessionLocal() as db:
            await db.execute(
                pg_insert(VerbindungsEreignis)
                .values([
                    {**leer, "id": uuid.uuid4(), "convoy_id": convoy_id, "vehicle_id": vehicle_id, **z}
                    for z in zeilen
                ])
                .on_conflict_do_nothing()
            )
            await db.commit()
        return True
    except Exception:
        # Auch: Konvoi oder Fahrzeug eben gelöscht.
        logger.warning("Verbindungsprotokoll nicht geschrieben (convoy_id=%s)", convoy_id, exc_info=True)
        return False


async def merken(
    convoy_id: uuid.UUID, vehicle_id: uuid.UUID, kennung: str | None, art: str,
    grund: str | None = None, dauer_s: int | None = None,
) -> None:
    """Etwas, das der Server selbst beobachtet hat."""
    await _schreiben(convoy_id, vehicle_id, [{
        "zeit": datetime.now(timezone.utc), "art": art, "grund": grund, "dauer_s": dauer_s,
        "geraet": geraet_hash(str(convoy_id), kennung),
    }])


async def letzte_position(db, convoy_id: uuid.UUID, vehicle_id: uuid.UUID):
    """(Zeit, Quelle) der gespeicherten Position, bevor die neue sie überschreibt.

    ``None`` auch, wenn hier eben erst eine ankam: Dann ist keine Lücke möglich."""
    schluessel = (gruppen.stamm(str(convoy_id)), str(vehicle_id))
    jetzt = time.monotonic()
    zuletzt = _zuletzt.get(schluessel)
    if zuletzt is None and len(_zuletzt) >= _ZULETZT_MAX:
        _zuletzt.clear()
    _zuletzt[schluessel] = jetzt
    if zuletzt is not None and jetzt - zuletzt < LUECKE_S:
        return None
    return (await db.execute(
        select(VehiclePosition.recorded_at, VehiclePosition.quelle).where(
            VehiclePosition.convoy_id == convoy_id, VehiclePosition.vehicle_id == vehicle_id
        )
    )).first()


async def luecke_merken(
    convoy_id: uuid.UUID, vehicle_id: uuid.UUID, kennung: str | None, vorher, verbunden_seit: datetime | None,
) -> None:
    """Hält fest, dass vor der eben angekommenen Position lange keine kam.

    Der Grund trennt die beiden Fälle, die von außen gleich aussehen: Stand die Verbindung
    die ganze Zeit, hat das Telefon nicht geortet; stand sie nicht, fehlte der Weg hierher.
    Verglichen wird mit der gespeicherten Position des Fahrzeugs, gleich von welchem Gerät."""
    if vorher is None:
        return
    jetzt = datetime.now(timezone.utc)
    dauer = int((jetzt - vorher.recorded_at).total_seconds())
    if dauer < LUECKE_S or dauer > _TAG_S:
        return
    try:
        async with AsyncSessionLocal() as db:
            beendet = await db.scalar(select(VerbindungsEreignis.id).where(
                VerbindungsEreignis.convoy_id.in_(await gruppen.familie(db, convoy_id)),
                VerbindungsEreignis.vehicle_id == vehicle_id,
                VerbindungsEreignis.art == "ende",
                # Die letzte Position kann nach dem Ende ankommen, sie war schon unterwegs.
                VerbindungsEreignis.zeit >= vorher.recorded_at - timedelta(seconds=30),
            ).limit(1))
    except Exception:
        logger.warning("Lücke nicht geprüft (convoy_id=%s)", convoy_id, exc_info=True)
        return
    if beendet:
        return
    if vorher.quelle == "tracker":
        grund = "tracker"
    elif verbunden_seit is not None and verbunden_seit <= vorher.recorded_at:
        grund = "verbunden"
    else:
        grund = "getrennt"
    await merken(convoy_id, vehicle_id, kennung, "luecke", grund, dauer)


async def buendel_annehmen(convoy_id: uuid.UUID, kennung: str | None, raw: dict) -> dict:
    """Ein Bündel der App (``protokoll``). Nennt, was sie nicht noch einmal schicken muss.

    Belegt das Fahrzeug nicht: ``ende`` kommt, wenn die Besatzung es gerade abgegeben hat.
    Unbrauchbares ist auch erledigt, sonst schickte die App es ewig."""
    roh = raw.get("ereignisse")
    roh = roh[:MAX_IM_BUENDEL] if isinstance(roh, list) else []
    ids = [e["id"] for e in roh if isinstance(e, dict) and isinstance(e.get("id"), str)]
    fertig = {"type": "protokoll_ok", "ids": ids}
    jetzt = datetime.now(timezone.utc)
    zeilen = [z for e in roh if (z := ereignis_lesen(e, jetzt))]
    try:
        vehicle_id = uuid.UUID(str(raw.get("vehicle_id")))
    except ValueError:
        return fertig
    # Ohne Kennung ließe sich eine Wiederholung nicht erkennen.
    if not zeilen or kennung is None:
        return fertig
    # Hält ein anderes Gerät das Fahrzeug, gehört dessen Protokoll nicht diesem.
    if str(vehicle_id) in belegung.belegungen.belegte(str(convoy_id), ausser=kennung):
        return fertig
    async with AsyncSessionLocal() as db:
        cv = await gruppen.zuordnung(db, convoy_id, vehicle_id)
        ziel = cv.convoy_id if cv else None
    if ziel is None:
        return fertig
    fassung = raw.get("app")
    fassung = fassung if isinstance(fassung, str) and _APP.fullmatch(fassung) else None
    geraet = geraet_hash(str(ziel), kennung)
    ok = await _schreiben(ziel, vehicle_id, [{**z, "geraet": geraet, "app": fassung} for z in zeilen])
    return fertig if ok else {**fertig, "ids": []}
