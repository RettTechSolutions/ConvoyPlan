"""Wann ein geplanter Teilungs- oder Treffpunkt erreicht ist (``services/geplante_teilung.py``).

Gemeldet wird immer; teilen und zusammenführen bestätigt die Führung. Mit ``convoys.auto_teilen``
geschieht es von selbst, nach strengeren Regeln (``automatik``): Ein Hinweis zu viel stört, eine
Teilung zu viel reißt den Verband auseinander. Alle 15 s, auf jedem
Knoten: Jedes ``UPDATE`` prüft seine Bedingung selbst. Teilungspunkt und Abwesenheit der
Gruppe kommen auch aus Verlauf und Fahrtaufzeichnung — ein Fahrzeug fährt an einem Punkt in
einer Minute vorbei, und ein Neustart dazwischen soll es nicht verschlucken.
"""

import asyncio
import logging
import math
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal
from app.middleware.license_guard import is_licensed
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.fahrtaufzeichnung import FahrtPunkt
from app.models.geplante_teilung import GeplanteTeilung
from app.models.public_tracker import VehiclePositionTrail
from app.models.vehicle_position import VehiclePosition
from app.models.waypoint import Waypoint
from app.services import audit, geplante_teilung, gruppen, konvoi_teilen, konvoi_zusammenfuehren, org_plan
from app.services import geometry as geo_svc
from app.services.aktionsseite import strecke
from app.services.auto_aktivierung import ortszeit_jetzt
from app.services.ortungsgeraet import LAUFEND
from app.services.positionsverlauf import abstand_m
from app.services.tracking import tracking_manager

logger = logging.getLogger(__name__)

TAKT_S = 15
TEILUNG_M = 500
TREFFPUNKT_M = 1000
# Teilung und Treffpunkt liegen oft am selben Hafen: Der Treffpunkt zählt erst, wenn die
# Gruppe an ihrem Ziel oder so weit weg war.
WEG_M = 5000
# Am Hafen der Hinfahrt darf nicht schon die Teilung der Rückfahrt gemeldet werden.
VORLAUF = timedelta(hours=12)

# Automatik: so weit auf dem Stück der Gruppe und zugleich neben der Route des Stamms, zwei
# Positionen hintereinander; am Treffpunkt müssen alle so lange stehen, mit frischen Positionen.
ABGEBOGEN_M = 2000
BEISAMMEN = timedelta(minutes=5)
FRISCH = timedelta(minutes=10)

Ort = tuple[float, float]


def _im_kasten(tabelle, ort: Ort, radius_m: float):
    grad = radius_m / 111_000
    lon = grad / max(0.1, math.cos(math.radians(ort[0])))
    return tabelle.lat.between(ort[0] - grad, ort[0] + grad) & tabelle.lon.between(ort[1] - lon, ort[1] + lon)


async def _war_dort(db: AsyncSession, convoy_id: uuid.UUID, seit: datetime | None, ort: Ort, radius_m: float) -> bool:
    for t in (VehiclePosition, VehiclePositionTrail, FahrtPunkt):
        bedingung = [t.convoy_id == convoy_id, _im_kasten(t, ort, radius_m)]
        if seit is not None:
            bedingung.append(t.recorded_at > seit)
        punkte = await db.execute(select(t.lat, t.lon).where(*bedingung).limit(500))
        if any(abstand_m(*ort, lat, lon) <= radius_m for lat, lon in punkte):
            return True
    return False


async def _war_weg(db: AsyncSession, p: GeplanteTeilung, stamm: Convoy, ort: Ort) -> bool:
    """War die Gruppe seit der Teilung weg vom Treffpunkt? Auf der Route des Stamms zählt nicht:
    Dort fährt ein Nachzügler, der den gemeinsamen Hafen erst noch erreicht."""
    seine = strecke(await konvoi_teilen._routenpunkte(db, stamm.id))
    for t in (VehiclePosition, VehiclePositionTrail, FahrtPunkt):
        punkte = await db.execute(
            select(t.lat, t.lon)
            .where(t.convoy_id == p.gruppe_id, t.recorded_at > p.geteilt_at, ~_im_kasten(t, ort, WEG_M))
            .order_by(t.recorded_at.desc()).limit(200)
        )
        if any(seine is None or seine.linie.distance(seine.meter(lat, lon)) > ABGEBOGEN_M for lat, lon in punkte):
            return True
    return False


async def _steht_dort(db: AsyncSession, convoy_id: uuid.UUID, seit: datetime | None, ort: Ort) -> bool:
    """Nach der letzten Position; ein geparktes Fahrzeug schweigt oft."""
    bedingung = [VehiclePosition.convoy_id == convoy_id, _im_kasten(VehiclePosition, ort, TREFFPUNKT_M)]
    if seit is not None:
        bedingung.append(VehiclePosition.recorded_at > seit)
    return any(
        abstand_m(*ort, lat, lon) <= TREFFPUNKT_M
        for lat, lon in await db.execute(select(VehiclePosition.lat, VehiclePosition.lon).where(*bedingung))
    )


async def _ort(db: AsyncSession, waypoint_id: uuid.UUID | None) -> Ort | None:
    w = await db.get(Waypoint, waypoint_id) if waypoint_id else None
    c = geo_svc.waypoint_coords(w) if w else None
    return (c["lat"], c["lon"]) if c and c["lat"] is not None else None


async def _zu_frueh(db: AsyncSession, p: GeplanteTeilung) -> bool:
    w = await db.get(Waypoint, p.wegpunkt_id)
    return w is None or (w.planned_arrival is not None and ortszeit_jetzt() < w.planned_arrival - VORLAUF)


async def _faellig(db: AsyncSession, p: GeplanteTeilung, stamm: Convoy) -> str | None:
    """Welche Spalte dieser Teilung jetzt gesetzt gehört."""
    if p.geteilt_at is None:
        if await _zu_frueh(db, p):
            return None
        ort = await _ort(db, p.wegpunkt_id)
        if ort and await _war_dort(db, stamm.id, stamm.aktiv_seit, ort, TEILUNG_M):
            return "teilung_erreicht_at"
        return None
    ort = await _ort(db, p.treffpunkt_id)
    if ort is None:
        return None
    if p.gruppe_weg_at is None:
        ziel = await _ort(db, p.ziel_wegpunkt_id)
        weg = await _war_weg(db, p, stamm, ort) or (
            ziel is not None and await _war_dort(db, p.gruppe_id, p.geteilt_at, ziel, TREFFPUNKT_M)
        )
        return "gruppe_weg_at" if weg else None
    if await _steht_dort(db, p.gruppe_id, p.gruppe_weg_at, ort) and await _steht_dort(db, stamm.id, None, ort):
        return "treffpunkt_erreicht_at"
    return None


async def _plan(db: AsyncSession, plan_id: uuid.UUID) -> GeplanteTeilung | None:
    return await db.scalar(
        select(GeplanteTeilung).where(GeplanteTeilung.id == plan_id)
        .options(geplante_teilung.OHNE_VORHER).execution_options(populate_existing=True)
    )


async def durchlauf() -> int:
    """Ein Durchgang; Zahl der neu erreichten Zustände."""
    anzahl = 0
    async with AsyncSessionLocal() as db:
        ids = (await db.execute(
            select(GeplanteTeilung.id, Convoy.id)
            .join(Convoy, Convoy.id == GeplanteTeilung.stamm_id)
            .where(
                Convoy.status.in_(LAUFEND), GeplanteTeilung.zusammengefuehrt_at.is_(None),
                (GeplanteTeilung.geteilt_at.is_(None) & GeplanteTeilung.teilung_erreicht_at.is_(None))
                | (
                    GeplanteTeilung.geteilt_at.is_not(None) & GeplanteTeilung.treffpunkt_id.is_not(None)
                    & GeplanteTeilung.treffpunkt_erreicht_at.is_(None)
                ),
            )
        )).all()
        for plan_id, stamm_id in ids:
            try:
                p, stamm = await _plan(db, plan_id), await db.get(Convoy, stamm_id)
                if p is None or stamm is None or (spalte := await _faellig(db, p, stamm)) is None:
                    continue
                gesetzt = await db.scalar(
                    update(GeplanteTeilung)
                    .where(GeplanteTeilung.id == plan_id, getattr(GeplanteTeilung, spalte).is_(None))
                    .values({spalte: func.now()}).returning(GeplanteTeilung.id)
                )
                await db.commit()
            except Exception:  # noqa: BLE001 - eine Teilung hält die anderen nicht auf
                await db.rollback()
                logger.warning("Teilung %s nicht geprüft", plan_id, exc_info=True)
                continue
            anzahl += gesetzt is not None
    return anzahl


# ── Automatik ─────────────────────────────────────────────────────────────


async def _abgebogen(db: AsyncSession, p: GeplanteTeilung, stamm: Convoy, jetzt: datetime) -> dict[str, str]:
    """Vorgemerkte Fahrzeuge, die eindeutig auf dem Weg der Gruppe sind, mit der Zeit ihrer Position."""
    # Ohne den Punkt wäre auch die Anfahrt von zu Hause „abgebogen“.
    if p.teilung_erreicht_at is None or p.route_veraltet or not p.fahrzeuge or await _zu_frueh(db, p):
        return {}
    eigene, seine = [strecke(await konvoi_teilen._routenpunkte(db, k)) for k in (p.gruppe_id, stamm.id)]
    if eigene is None or seine is None:
        return {}
    aus = {}
    for v, lat, lon, wann in await db.execute(
        select(VehiclePosition.vehicle_id, VehiclePosition.lat, VehiclePosition.lon, VehiclePosition.recorded_at)
        .join(ConvoyVehicle, (ConvoyVehicle.convoy_id == VehiclePosition.convoy_id)
              & (ConvoyVehicle.vehicle_id == VehiclePosition.vehicle_id))
        .where(VehiclePosition.convoy_id == stamm.id, VehiclePosition.recorded_at > jetzt - FRISCH,
               VehiclePosition.vehicle_id.in_([uuid.UUID(f) for f in p.fahrzeuge]))
    ):
        if (
            eigene.linie.distance(eigene.meter(lat, lon)) <= TEILUNG_M
            and eigene.entlang(lat, lon) > ABGEBOGEN_M
            and seine.linie.distance(seine.meter(lat, lon)) > ABGEBOGEN_M
        ):
            aus[str(v)] = wann.isoformat()
    return aus


async def _beisammen(db: AsyncSession, p: GeplanteTeilung, stamm: Convoy, jetzt: datetime) -> bool:
    """Alle Fahrzeuge der Gruppe und eines des Stamms am Treffpunkt. Wer schweigt, fehlt."""
    ort = await _ort(db, p.treffpunkt_id)
    if ort is None:
        return False

    async def da(konvoi: uuid.UUID) -> tuple[int, int]:
        zeilen = (await db.execute(
            select(VehiclePosition.lat, VehiclePosition.lon, VehiclePosition.recorded_at)
            .select_from(ConvoyVehicle)
            .outerjoin(VehiclePosition, (VehiclePosition.convoy_id == ConvoyVehicle.convoy_id)
                       & (VehiclePosition.vehicle_id == ConvoyVehicle.vehicle_id))
            .where(ConvoyVehicle.convoy_id == konvoi)
        )).all()
        return len(zeilen), sum(
            wann is not None and wann > jetzt - FRISCH and abstand_m(*ort, lat, lon) <= TREFFPUNKT_M
            for lat, lon, wann in zeilen
        )

    alle, angekommen = await da(p.gruppe_id)
    return alle > 0 and angekommen == alle and (await da(stamm.id))[1] > 0


async def _ist_faellig(db: AsyncSession, p: GeplanteTeilung, stamm: Convoy, jetzt: datetime) -> bool:
    """Ob es jetzt geschieht. Merkt sich, was für den nächsten Durchgang zählt."""
    if p.geteilt_at is None:
        bisher, neu = p.abzweig or {}, await _abgebogen(db, p, stamm, jetzt)
        if any(v in bisher and datetime.fromisoformat(wann) > datetime.fromisoformat(bisher[v])
               for v, wann in neu.items()):
            return True
        if neu != bisher:
            p.abzweig = neu or None
        return False
    if not await _beisammen(db, p, stamm, jetzt):
        p.treffpunkt_alle_seit = None
        return False
    if p.treffpunkt_alle_seit is None:
        p.treffpunkt_alle_seit = jetzt
    return jetzt - p.treffpunkt_alle_seit >= BEISAMMEN


def _offen(teilung: bool):
    """Als Bedingung, damit sie vor und unter der Sperre dieselbe ist."""
    bedingung = (Convoy.status.in_(LAUFEND), Convoy.auto_teilen.is_(True), GeplanteTeilung.zusammengefuehrt_at.is_(None))
    if teilung:
        return *bedingung, GeplanteTeilung.geteilt_at.is_(None), GeplanteTeilung.auto_teilung_aus.is_(False)
    return (
        *bedingung, GeplanteTeilung.geteilt_at.is_not(None), GeplanteTeilung.auto_treffpunkt_aus.is_(False),
        GeplanteTeilung.treffpunkt_id.is_not(None), GeplanteTeilung.gruppe_weg_at.is_not(None),
    )


async def _ausloesen(db: AsyncSession, plan_id: uuid.UUID, stamm: Convoy, gruppe_id: uuid.UUID, teilung: bool) -> bool:
    await gruppen.sperren(db, stamm.id)
    # Unter der Sperre noch einmal: Jemand hat inzwischen bestätigt, zurückgenommen oder abgeschaltet.
    if await db.scalar(
        select(GeplanteTeilung.id).join(Convoy, Convoy.id == GeplanteTeilung.stamm_id)
        .where(GeplanteTeilung.id == plan_id, *_offen(teilung))
    ) is None:
        await db.rollback()
        return False
    if teilung:
        ergebnis = await geplante_teilung.ausfuehren(db, stamm.id, plan_id, automatisch=True)
        slugs = [t.slug for t in ergebnis.seiten]
        aktion = audit.CONVOY_GETEILT
    else:
        zurueck = await konvoi_zusammenfuehren.zusammenfuehren(db, gruppe_id)
        await db.execute(
            update(GeplanteTeilung).where(GeplanteTeilung.id == plan_id).values(automatisch="treffpunkt")
            .execution_options(synchronize_session=False)
        )
        slugs, aktion = zurueck.seiten, audit.CONVOY_ZUSAMMENGEFUEHRT
    await db.commit()
    konvoi_teilen.nachziehen(gruppe_id, stamm.id)
    await audit.record(
        db, aktion, org_id=stamm.organization_id, target_type="convoy", target_id=stamm.id,
        detail={
            "name": stamm.name, "gruppe": await db.scalar(select(Convoy.name).where(Convoy.id == gruppe_id)),
            "gruppe_id": str(gruppe_id), "fahrzeuge": "alle", "automatisch": True,
        },
    )
    if not teilung:
        for slug in zurueck.links:
            await tracking_manager.link_trennen(slug)
    await tracking_manager.broadcast_familie(str(stamm.id), {"type": "gruppen_geaendert"})
    # Spät importiert: Die Route holt sich ihre Dienste beim Laden.
    from app.api.routes.aktionsseite import _vergessen
    for slug in slugs:
        _vergessen(slug)
    return True


async def automatik(jetzt: datetime | None = None) -> int:
    """Ein Durchgang für alle Konvois mit ``auto_teilen``; Zahl der Teilungen und Zusammenführungen."""
    jetzt = jetzt or datetime.now(timezone.utc)
    anzahl = 0
    async with AsyncSessionLocal() as db:
        kandidaten = [
            (*z, teilung) for teilung in (True, False) for z in (await db.execute(
                select(GeplanteTeilung.id, GeplanteTeilung.gruppe_id, GeplanteTeilung.stamm_id)
                .join(Convoy, Convoy.id == GeplanteTeilung.stamm_id).where(*_offen(teilung))
            )).all()
        ]
        if not kandidaten or not await is_licensed():
            return 0
        for plan_id, gruppe_id, stamm_id, teilung in kandidaten:
            try:
                p = await _plan(db, plan_id)
                stamm = await db.scalar(
                    select(Convoy).where(Convoy.id == stamm_id).execution_options(populate_existing=True)
                )
                # Eben erst geteilt: Der Treffpunkt ist im nächsten Durchgang dran.
                if p is None or stamm is None or (p.geteilt_at is None) != teilung:
                    continue
                if stamm.organization_id is not None and await org_plan.ist_gesperrt(db, stamm.organization_id):
                    continue
                faellig = await _ist_faellig(db, p, stamm, jetzt)
                await db.commit()
                anzahl += faellig and await _ausloesen(db, plan_id, stamm, gruppe_id, teilung)
            except konvoi_teilen.Abgelehnt as e:
                # Bilanz freigegeben, alle Fahrzeuge vorgemerkt …: Der Hinweis bleibt, und dort steht der Grund.
                await db.rollback()
                logger.debug("Teilung %s nicht automatisch: %s", plan_id, e.grund)
            except Exception:  # noqa: BLE001 - eine Teilung hält die anderen nicht auf
                await db.rollback()
                logger.warning("Teilung %s nicht automatisch ausgeführt", plan_id, exc_info=True)
        return anzahl


async def _aufraeumen() -> None:
    """Der Stand für „Rückgängig“ trägt eine ganze Route; nach der Frist braucht ihn niemand mehr.
    Und abgeschaltet vergisst die Automatik, was sie sah: Beim Einschalten zählt es von vorn."""
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(GeplanteTeilung)
            .where(GeplanteTeilung.nachher.is_not(None),
                   GeplanteTeilung.geteilt_at < func.now() - konvoi_zusammenfuehren.RUECKGAENGIG_BIS)
            .values(vorher=None, nachher=None).execution_options(synchronize_session=False)
        )
        await db.execute(
            update(GeplanteTeilung)
            .where(GeplanteTeilung.stamm_id == Convoy.id, Convoy.auto_teilen.is_(False),
                   GeplanteTeilung.treffpunkt_alle_seit.is_not(None) | GeplanteTeilung.abzweig.is_not(None))
            .values(treffpunkt_alle_seit=None, abzweig=None).execution_options(synchronize_session=False)
        )
        await db.commit()


async def teilung_punkte_loop() -> None:
    while True:
        try:
            await durchlauf()
            await automatik()
            await _aufraeumen()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - die Schleife überlebt jeden Fehler
            logger.warning("Teilungspunkte nicht geprüft", exc_info=True)
        await asyncio.sleep(TAKT_S)
