"""Public live-tracking share link endpoints.

These endpoints are reachable without login — access is gated by the slug and
(optionally) a password. They MUST stay under /api/track/* and /api/ws/track/*
so the license-guard whitelist matches.
"""

import asyncio
import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Request, WebSocket, WebSocketDisconnect, Query
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import AsyncSessionLocal, get_db
from app.models.convoy import Convoy, ConvoyVehicle
from app.services.rate_limit import rate_limit, register_failure
from app.models.route import Route
from app.models.share_link import ConvoyShareLink
from app.models.vehicle import Vehicle
from app.models.vehicle_position import VehiclePosition
from app.schemas.share_link import (
    TrackAuthRequest,
    TrackAuthResponse,
    TrackGate,
    TrackGruppe,
    TrackGruppeStand,
    TrackHaltVermerk,
    TrackPosition,
    TrackPublic,
    TrackVehicle,
    TrackWaypoint,
)
from app.schemas.ueberfahrt import UeberfahrtLinkAntwort
from app.api.routes.routing import _zusammengelegte_halte
from app.services import alarm_quittung
from app.services import anwesenheit
from app.services import betriebsstoff as betriebsstoff_svc
from app.services import belegung
from app.services import geometry as geo_svc
from app.services import gruppen
from app.services import meldezeit
from app.services import positionsquelle
from app.services import fahrtaufzeichnung, positionsverlauf
from app.services import route_steps as route_steps_svc
from app.services import share_links as share_links_svc
from app.services import staerke as staerke_svc
from app.services import ueberfahrt_lauf
from app.services import vehicle_status as vs
from app.services import verbindungsprotokoll
from app.services.tracking import tracking_manager

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/track", tags=["track"])
ws_router = APIRouter(prefix="/ws/track", tags=["track"])


async def _load_link(slug: str, db: AsyncSession) -> ConvoyShareLink:
    result = await db.execute(
        select(ConvoyShareLink).where(ConvoyShareLink.slug == slug)
    )
    link = result.scalar_one_or_none()
    if not link or link.revoked:
        raise HTTPException(status_code=404, detail="Tracking-Link nicht gefunden")
    return link


async def _load_link_offen(slug: str, db: AsyncSession, token: str | None) -> ConvoyShareLink:
    """Wie :func:`_load_link`, bei einem geschützten Link nur mit gültigem Token (sonst 401)."""
    link = await _load_link(slug, db)
    if link.password_hash is not None:
        if (share_links_svc.decode_session_token(token) if token else None) != slug:
            raise HTTPException(status_code=401, detail="Dieser Link ist passwortgeschützt")
    return link


async def _bump_access(db: AsyncSession, link_id: uuid.UUID) -> None:
    await db.execute(
        update(ConvoyShareLink)
        .where(ConvoyShareLink.id == link_id)
        .values(
            access_count=ConvoyShareLink.access_count + 1,
            last_accessed_at=datetime.now(timezone.utc),
        )
    )
    await db.commit()


def _fahrzeug(cv: ConvoyVehicle, gruppe: TrackGruppe | None, *, eigene: bool) -> TrackVehicle:
    """``eigene=False``: aus einer anderen Gruppe, nur zur Auswahl. Ohne Status und Meldungen,
    denn deren Änderungen hört die Verbindung nicht — ein alter Alarm bliebe stehen."""
    v = cv.vehicle
    gemeldet = {
        "vehicle_status": cv.vehicle_status,
        "staerke_soll_fuehrer": cv.staerke_soll_fuehrer,
        "staerke_soll_unterfuehrer": cv.staerke_soll_unterfuehrer,
        "staerke_soll_mannschaften": cv.staerke_soll_mannschaften,
        "staerke_ist_fuehrer": cv.staerke_ist_fuehrer,
        "staerke_ist_unterfuehrer": cv.staerke_ist_unterfuehrer,
        "staerke_ist_mannschaften": cv.staerke_ist_mannschaften,
        "alarm_ts": alarm_quittung.alarm_ts(cv),
        "alarm_quittiert_at": cv.alarm_quittiert_at,
        "alarm_quittiert_von": cv.alarm_quittiert_von,
        "tracker_uebersteuert_at": cv.tracker_uebersteuert_at,
        "betriebsstoff_verbrauch": cv.betriebsstoff_verbrauch,
        "betriebsstoff_tank": cv.betriebsstoff_tank,
        "betriebsstoff_fuellstand": cv.betriebsstoff_fuellstand,
        "betriebsstoff_gemeldet_at": cv.betriebsstoff_gemeldet_at,
    } if eigene else {"vehicle_status": "planned"}
    return TrackVehicle(
        id=cv.vehicle_id,
        name=v.name,
        callsign=v.callsign,
        sonderfunktion=cv.sonderfunktion,
        position=cv.position,
        propulsion=v.propulsion or "combustion",
        tank_capacity_l=v.tank_capacity_l,
        fuel_consumption_l100km=v.fuel_consumption_l100km,
        battery_capacity_kwh=v.battery_capacity_kwh,
        consumption_kwh_100km=v.consumption_kwh_100km,
        gruppe=gruppe,
        **gemeldet,
    )


async def _gruppen(
    db: AsyncSession, convoy: Convoy
) -> tuple[TrackGruppe | None, list[tuple[Convoy, TrackGruppe]]]:
    """Der Konvoi als Gruppe seiner Familie und die übrigen; ``None``, wenn nie geteilt wurde."""
    familie = await gruppen.familie(db, convoy.id)
    if len(familie) < 2:
        return None, []
    konvois = await db.scalars(
        select(Convoy)
        .where(Convoy.id.in_([k for k in familie if k != convoy.id]))
        .options(selectinload(Convoy.convoy_vehicles).selectinload(ConvoyVehicle.vehicle))
    )
    andere = sorted(konvois, key=lambda k: familie.index(k.id))
    return TrackGruppe(id=convoy.id, name=convoy.name), [
        (k, TrackGruppe(id=k.id, name=k.name)) for k in andere
    ]


async def _konvoi_am_link(db: AsyncSession, link: ConvoyShareLink, fahrzeug: str | None) -> uuid.UUID | None:
    """In welchem Konvoi der Familie ``fahrzeug`` fährt; ``None``: unbekannt oder kein Fahrer-Link.

    Unbekanntes ist kein Fehler: Das Fahrzeug kann ausgeplant sein, und die Seite soll
    trotzdem laden."""
    if link.scope != "driver" or fahrzeug is None:
        return None
    try:
        vehicle_id = uuid.UUID(fahrzeug)
    except ValueError:
        return None
    return await gruppen.konvoi_des_fahrzeugs(db, link.convoy_id, vehicle_id)


async def _gezeigter_konvoi(db: AsyncSession, link: ConvoyShareLink, fahrzeug: str | None) -> uuid.UUID:
    """Die Gruppe, in der ``fahrzeug`` fährt, sonst der Konvoi des Links (Lese-Link: immer)."""
    return await _konvoi_am_link(db, link, fahrzeug) or link.convoy_id


async def _positionen(db: AsyncSession, convoy_id: uuid.UUID) -> list[TrackPosition]:
    positions = await db.scalars(select(VehiclePosition).where(VehiclePosition.convoy_id == convoy_id))
    return [
        TrackPosition(
            vehicle_id=p.vehicle_id,
            lat=p.lat,
            lon=p.lon,
            speed_kmh=p.speed_kmh,
            heading=p.heading,
            recorded_at=p.recorded_at,
            quelle=p.quelle,
        )
        for p in positions
    ]


async def _build_payload(convoy_id: uuid.UUID, db: AsyncSession, scope: str = "track") -> TrackPublic:
    convoy_result = await db.execute(
        select(Convoy)
        .where(Convoy.id == convoy_id)
        .options(
            selectinload(Convoy.waypoints),
            selectinload(Convoy.convoy_vehicles).selectinload(ConvoyVehicle.vehicle),
        )
    )
    convoy = convoy_result.scalar_one_or_none()
    if not convoy:
        raise HTTPException(status_code=404, detail="Marschverband nicht gefunden")

    route_result = await db.execute(select(Route).where(Route.convoy_id == convoy_id))
    route = route_result.scalar_one_or_none()

    geojson = geo_svc.linestring_to_geojson(route.geometry) if route else None
    # Vermerk „zugleich Technischer Halt" wie in Planung und Marschbefehl — Beiwerk,
    # scheitert die Rechnung, kommen die Wegpunkte ohne (`_zusammengelegte_halte`).
    zusammengelegt = _zusammengelegte_halte(convoy, route, (geojson or {}).get("coordinates", []))

    waypoints_sorted = sorted(convoy.waypoints, key=lambda w: w.order_index)
    waypoints = [
        TrackWaypoint(
            name=w.name,
            type=w.type,
            **geo_svc.waypoint_coords(w),
            planned_arrival=w.planned_arrival,
            planned_departure=w.planned_departure,
            halt_purpose=getattr(w, "halt_purpose", None),
            hold_duration_min=w.hold_duration_min or 0,
            zusammengelegt=[
                TrackHaltVermerk(kind=z["kind"], duration_min=z["duration_min"])
                for z in zusammengelegt.get(str(w.id), [])
            ],
        )
        for w in waypoints_sorted
    ]
    # Der Fahrer-Link nennt die Fahrzeuge aller Gruppen, die des gezeigten Konvois zuerst:
    # Auch eine App, die von Gruppen nichts weiß, findet so ihr Fahrzeug.
    gruppe, andere = (await _gruppen(db, convoy)) if scope == "driver" else (None, [])
    vehicles = [
        _fahrzeug(cv, g, eigene=k is convoy)
        for k, g in [(convoy, gruppe), *andere]
        for cv in sorted(k.convoy_vehicles, key=lambda c: c.position)
    ]
    track_positions = await _positionen(db, convoy_id)

    # Aus derselben Linie, die ausgeliefert wird — nur dann passen die Meter
    # zu dem, was der Empfänger daraus misst.
    steps = (
        route_steps_svc.track_steps(route.instructions, (geojson or {}).get("coordinates", []))
        if route
        else []
    )

    return TrackPublic(
        name=convoy.name,
        organization=convoy.organization,
        start_time=convoy.start_time,
        scope=scope,
        waypoints=waypoints,
        geojson=geojson,
        distance_m=route.distance_m if route else None,
        kanalwechsel=(route.kanalwechsel or []) if route else [],
        route_steps=steps,
        vehicles=vehicles,
        positions=track_positions,
        fahrt_aufzeichnen=bool(convoy.fahrt_aufzeichnen),
        hat_ueberfahrt=bool(route and route.faehren),
        gruppe=gruppe,
    )


@router.get("/{slug}", response_model=TrackPublic | TrackGate)
async def get_track(
    slug: str,
    fahrzeug: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    x_track_token: str | None = Header(default=None, alias="X-Track-Token"),
):
    link = await _load_link(slug, db)

    if link.password_hash is not None:
        token_slug = share_links_svc.decode_session_token(x_track_token) if x_track_token else None
        if token_slug != slug:
            convoy_result = await db.execute(
                select(Convoy.name).where(Convoy.id == link.convoy_id)
            )
            convoy_name = convoy_result.scalar_one_or_none() or ""
            return TrackGate(
                requires_password=True,
                convoy_name=convoy_name,
                scope=link.scope,
            )

    payload = await _build_payload(await _gezeigter_konvoi(db, link, fahrzeug), db, scope=link.scope)
    await _bump_access(db, link.id)
    return payload


@router.get("/{slug}/ueberfahrten", response_model=UeberfahrtLinkAntwort)
async def track_ueberfahrten(
    slug: str,
    fahrzeug: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    x_track_token: str | None = Header(default=None, alias="X-Track-Token"),
):
    """Fähren und Autozüge samt Fahrzeugen an Bord, für Fahrer- und Lese-Link.

    Wird alle 30 s abgefragt und zählt deshalb nicht als Zugriff. Nur lesend; MMSI und
    was die Führung von Hand eingetragen hat, bleiben in der Tracking-Ansicht."""
    link = await _load_link_offen(slug, db, x_track_token)
    convoy = await db.get(Convoy, await _gezeigter_konvoi(db, link, fahrzeug))
    if convoy is None:
        raise HTTPException(status_code=404, detail="Marschverband nicht gefunden")
    antwort = await ueberfahrt_lauf.antwort(db, convoy)
    return UeberfahrtLinkAntwort(ueberfahrten=antwort.ueberfahrten, fahrzeuge=antwort.fahrzeuge)


@router.get("/{slug}/gruppe", response_model=TrackGruppeStand)
async def track_gruppe(
    slug: str,
    fahrzeug: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    x_track_token: str | None = Header(default=None, alias="X-Track-Token"),
):
    """In welcher Gruppe des geteilten Konvois das Fahrzeug fährt, und deren Positionen.

    Für die Karte der Begleit-App: Ihr Kanal zieht nicht mit um, weil sie kein Fahrzeug
    belegt, und für jede Abfrage die ganze Antwort zu laden kostete Volumen. Positionen
    deshalb nur aus einer **anderen** Gruppe; die des Links kommen über den Kanal. Wird
    laufend abgefragt und zählt nicht als Zugriff."""
    link = await _load_link_offen(slug, db, x_track_token)
    ziel = await _konvoi_am_link(db, link, fahrzeug)
    # Fährt es woanders als im Konvoi des Links, ist geteilt; sonst sagt es die Familie.
    if ziel is None or (ziel == link.convoy_id and len(await gruppen.familie(db, ziel)) < 2):
        return TrackGruppeStand(gruppe=None, positions=[])
    name = await db.scalar(select(Convoy.name).where(Convoy.id == ziel))
    if name is None:  # eben gelöscht
        return TrackGruppeStand(gruppe=None, positions=[])
    return TrackGruppeStand(
        gruppe=TrackGruppe(id=ziel, name=name),
        positions=[] if ziel == link.convoy_id else await _positionen(db, ziel),
    )


@router.post(
    "/{slug}/auth",
    response_model=TrackAuthResponse,
    dependencies=[Depends(rate_limit("track-auth", max_attempts=5, window_seconds=300))],
)
async def auth_track(
    slug: str,
    data: TrackAuthRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    link = await _load_link(slug, db)
    if link.password_hash is None:
        raise HTTPException(status_code=400, detail="Dieser Link ist nicht passwortgeschützt")
    if not share_links_svc.verify_password(data.password, link.password_hash):
        register_failure(request, "track-auth")
        await asyncio.sleep(0.5)  # mild brute-force friction
        raise HTTPException(status_code=401, detail="Falsches Passwort")
    return TrackAuthResponse(token=share_links_svc.issue_session_token(slug))


async def _ingest_driver_position(
    convoy_uuid: uuid.UUID,
    msg: dict,
    ws: WebSocket | None = None,
    mit_kennung: bool = False,
    kennung: str | None = None,
    verbunden_seit: datetime | None = None,
) -> None:
    """Persist + broadcast a position sent by a "driver" share-link holder.

    Authorization happens at connect time (slug + scope + optional password);
    the vehicle must belong to the convoy or, once it was split, to one of its groups —
    written and broadcast there (``services/gruppen.py``). On the first movement a vehicle that
    is still "planned" is auto-advanced to "en_route", mirroring the authed app.
    Sendet ein Tracker für das Fahrzeug, wird die Position verworfen und nur dem
    Absender gesagt (``services/positionsquelle.py``).
    """
    try:
        vehicle_id = uuid.UUID(str(msg.get("vehicle_id")))
        lat = float(msg["lat"])
        lon = float(msg["lon"])
    except (KeyError, TypeError, ValueError):
        return
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return
    speed = msg.get("speed_kmh")
    heading = msg.get("heading")
    speed = float(speed) if isinstance(speed, (int, float)) else None
    heading = float(heading) if isinstance(heading, (int, float)) else None
    if heading is not None and not (0 <= heading < 360):
        heading = None

    auto_status = None
    async with AsyncSessionLocal() as db:
        cv = await gruppen.zuordnung(db, convoy_uuid, vehicle_id)
        if cv is None:
            return  # vehicle is not part of this convoy → ignore
        ziel = cv.convoy_id
        erlaubt, nachricht = positionsquelle.telefon_erlaubt(
            str(convoy_uuid), str(vehicle_id), cv.tracker_uebersteuert_at, mit_kennung, kennung
        )
        if erlaubt:
            vorher = await verbindungsprotokoll.letzte_position(db, ziel, vehicle_id)
            stmt = (
                pg_insert(VehiclePosition)
                .values(
                    convoy_id=ziel, vehicle_id=vehicle_id, lat=lat, lon=lon,
                    speed_kmh=speed, heading=heading, recorded_at=datetime.now(timezone.utc),
                    quelle=None,
                )
                .on_conflict_do_update(
                    index_elements=["convoy_id", "vehicle_id"],
                    set_={"lat": lat, "lon": lon, "speed_kmh": speed, "heading": heading,
                          "recorded_at": datetime.now(timezone.utc), "quelle": None},
                )
            )
            await db.execute(stmt)
            await positionsverlauf.aufzeichnen(db, ziel, vehicle_id, lat, lon)
            await fahrtaufzeichnung.aufzeichnen(db, ziel, vehicle_id, lat, lon, quelle=None)
            if cv.vehicle_status == "planned":
                cv.vehicle_status = "en_route"
                cv.status_changed_at = datetime.now(timezone.utc)
                alarm_quittung.zuruecksetzen(cv)
                auto_status = "en_route"
            await db.commit()

    await positionsquelle.absender_melden(ws, nachricht)
    if not erlaubt:
        return
    await tracking_manager.broadcast(str(ziel), {
        "type": "position", "vehicle_id": str(vehicle_id),
        "lat": lat, "lon": lon, "speed_kmh": speed, "heading": heading,
    })
    if auto_status:
        await tracking_manager.broadcast(str(ziel), {
            "type": "status_update", "vehicle_id": str(vehicle_id),
            "vehicle_status": auto_status, "status_level": None, "status_note": None,
        })
    await verbindungsprotokoll.luecke_merken(
        ziel, vehicle_id, kennung if mit_kennung else None, vorher, verbunden_seit
    )


def _rejected(reason: str) -> dict:
    return {"result": "rejected", "reason": reason}


async def _ingest_driver_status(convoy_uuid: uuid.UUID, msg: dict) -> dict:
    """Persist + broadcast a status change sent by a "driver" share-link holder.

    Gibt das Ergebnis für die Quittung zurück (``_ack``). Wer keine
    ``client_id`` mitschickt, bekommt davon nichts zu sehen — für ihn bleibt
    der Kanal einseitig wie bisher.
    """
    try:
        vehicle_id = uuid.UUID(str(msg.get("vehicle_id")))
    except (TypeError, ValueError):
        return _rejected("invalid-vehicle")
    status = msg.get("vehicle_status")
    if not isinstance(status, str) or status not in vs.VALID_VEHICLE_STATUSES:
        return _rejected("unknown-status")
    try:
        level = vs.normalize_level(status, msg.get("status_level"))
    except ValueError:
        return _rejected("invalid-level")
    note = msg.get("status_note")
    note = str(note)[:200] if isinstance(note, str) and note.strip() else None
    abgegeben = meldezeit.abgegeben(msg, datetime.now(timezone.utc))
    if abgegeben is None:
        return _rejected("invalid-alter")

    async with AsyncSessionLocal() as db:
        cv = await gruppen.zuordnung(db, convoy_uuid, vehicle_id)
        if cv is None:
            return _rejected("vehicle-not-in-convoy")
        ziel = cv.convoy_id
        if meldezeit.ueberholt(abgegeben, cv.status_changed_at):
            # Eine nachgeschickte Meldung, die älter ist als der Stand: kein
            # Schreiben, kein Broadcast, vor allem kein Alarm.
            return {"result": "superseded"}
        cv.vehicle_status = status
        cv.status_level = level
        cv.status_note = note
        cv.status_changed_at = abgegeben
        # Ein neuer Status ist ein neuer Alarm — oder keiner mehr.
        alarm_quittung.zuruecksetzen(cv)
        await db.commit()
        ts = cv.status_changed_at.isoformat()
        vehicle = await db.get(Vehicle, vehicle_id)
        vehicle_label = (vehicle.callsign or vehicle.name) if vehicle else None

    await tracking_manager.broadcast(str(ziel), {
        "type": "status_update", "vehicle_id": str(vehicle_id),
        "vehicle_status": status, "status_level": level, "status_note": note,
    })
    if status in vs.ALERT_STATUSES:
        await tracking_manager.broadcast(str(ziel), {
            "type": "alert", "alert_type": status, "vehicle_id": str(vehicle_id),
            "vehicle_label": vehicle_label, "level": level, "note": note, "ts": ts,
        })
    return {
        "result": "ok",
        "applied": {"vehicle_status": status, "status_level": level, "status_note": note},
        "ts": ts,
    }


async def _ingest_driver_staerke(convoy_uuid: uuid.UUID, msg: dict) -> dict:
    """Persist + broadcast a crew strength sent by a "driver" share-link holder.

    Wie beim Status: die Berechtigung entstand beim Verbinden, das Fahrzeug muss
    zu diesem Verband gehören. Eine unplausible Meldung wird verworfen statt
    beantwortet — der Kanal ist einseitig, und die alte Zahl ist allemal besser
    als eine falsche.
    """
    try:
        vehicle_id = uuid.UUID(str(msg.get("vehicle_id")))
    except (TypeError, ValueError):
        return _rejected("invalid-vehicle")
    try:
        werte = staerke_svc.normalisieren(
            msg.get("fuehrer"), msg.get("unterfuehrer"), msg.get("mannschaften")
        )
    except (TypeError, ValueError):
        return _rejected("invalid-staerke")
    if werte is None:
        return _rejected("invalid-staerke")  # eine Meldung ohne jede Zahl ist keine
    fuehrer, unterfuehrer, mannschaften = werte
    abgegeben = meldezeit.abgegeben(msg, datetime.now(timezone.utc))
    if abgegeben is None:
        return _rejected("invalid-alter")

    async with AsyncSessionLocal() as db:
        cv = await gruppen.zuordnung(db, convoy_uuid, vehicle_id)
        if cv is None:
            return _rejected("vehicle-not-in-convoy")
        ziel = cv.convoy_id
        if meldezeit.ueberholt(abgegeben, cv.staerke_gemeldet_at):
            return {"result": "superseded"}
        cv.staerke_ist_fuehrer = fuehrer
        cv.staerke_ist_unterfuehrer = unterfuehrer
        cv.staerke_ist_mannschaften = mannschaften
        cv.staerke_gemeldet_at = abgegeben
        await db.commit()
        ts = cv.staerke_gemeldet_at.isoformat()

    await tracking_manager.broadcast(str(ziel), {
        "type": "staerke_update", "vehicle_id": str(vehicle_id),
        "fuehrer": fuehrer, "unterfuehrer": unterfuehrer, "mannschaften": mannschaften,
        "gesamt": fuehrer + unterfuehrer + mannschaften,
    })
    return {
        "result": "ok",
        "applied": {"fuehrer": fuehrer, "unterfuehrer": unterfuehrer, "mannschaften": mannschaften},
        "ts": ts,
    }


# ── Quittung ──────────────────────────────────────────────────────────────────
#
# Der Fahrer muss wissen, ob seine Meldung angekommen ist. Das Echo im Broadcast
# sagt es nur ungefähr: Es trägt keinen Absender, bleibt bei einer Ablehnung
# stumm, und ein Frame, der im Funkloch zwischen Socket und Server verloren ging,
# sieht aus wie einer, auf den der Server nur noch nicht geantwortet hat.
#
# Deshalb antwortet der Server auf Status-, Stärke- und Betriebsstoff-Frames mit einer
# ``client_id`` ausdrücklich — und nur dem Absender. Ohne ``client_id`` bleibt
# alles wie gehabt; die PWA und ältere Apps merken nichts davon.

# Was der Server auf dieser Verbindung kann. Kommt beim Verbinden als erster
# Frame, damit ein Client weiß, ob er auf eine Quittung warten darf — ein
# älterer Server schickt keinen, und dann bleibt nur das Echo.
#
# ``ack-betriebsstoff`` steht eigens dabei: Ein Server, der Status und Stärke
# schon quittiert, den Betriebsstoff-Frame aber noch nicht kennt, sagte sonst
# ebenfalls „ack" — und die App wartete auf eine Quittung, die nie kommt.
#
# ``alarm-quittung`` ebenso: Erst dann darf ein Client den Knopf „Quittieren"
# an den Server schicken und auf ``alarm_quittiert`` warten
# (``_alarm_quittieren``).
#
# ``nahfunk``: Die Verbindung, die ein Fahrzeug mit Tracker belegt, bekommt den Schlüssel,
# mit dem die App ohne Netz über den Tracker meldet (``_nahfunk_senden``,
# ``services/nahfunk.py``).
#
# ``meldezeit``: Status-, Stärke- und Betriebsstoff-Frames dürfen ``alter_ms`` tragen; der
# Server ordnet nach der Abgabe und antwortet auf eine überholte mit ``superseded``
# (``services/meldezeit.py``).
#
# ``gruppen``: Wird der Konvoi geteilt, zieht die Verbindung mit ihrem Fahrzeug um und bekommt
# ``gruppe`` (``raum_wechseln``); ``gruppen_geaendert`` heißt: neu laden.
HELLO = {
    "type": "hello",
    "protocol": 2,
    "features": ["ack", "ack-betriebsstoff", "alarm-quittung", "nahfunk", "zweitgeraet", "meldezeit", "gruppen", "protokoll"],
}

# Welche Frames eine Quittung bekommen, und wer sie verarbeitet.
_QUITTIERT = ("status", "staerke", "betriebsstoff")

_CLIENT_ID_MAX = 64


def _client_id(raw: dict) -> str | None:
    """Die Kennung des Frames, wenn er eine brauchbare trägt."""
    value = raw.get("client_id")
    if isinstance(value, str) and 0 < len(value) <= _CLIENT_ID_MAX:
        return value
    return None


def _ack(client_id: str, frame: str, result: dict) -> dict:
    return {"type": "ack", "client_id": client_id, "frame": frame, **result}


async def _ingest_acked(convoy_uuid: uuid.UUID, frame: str, raw: dict, client_id: str) -> dict:
    """Verarbeitet einen Frame **höchstens einmal** und liefert seine Quittung.

    Schickt der Client denselben Frame erneut — weil die Verbindung abriss, ehe
    die Quittung ankam —, bekommt er die Quittung des ersten Durchlaufs. Die
    Meldung selbst wird nicht wiederholt: Ein zweiter technischer Halt wäre ein
    zweiter Alarm bei allen Beteiligten.
    """
    key = tracking_manager.ack_schluessel(str(convoy_uuid), client_id)
    known = tracking_manager.claim_ack(key)
    if known is not None:
        return await known

    ingest = {
        "status": _ingest_driver_status,
        "staerke": _ingest_driver_staerke,
        "betriebsstoff": _ingest_driver_betriebsstoff,
    }[frame]
    try:
        result = _ack(client_id, frame, await ingest(convoy_uuid, raw))
    except Exception:
        # Nicht merken: Ein Fehler hier ist keine Antwort auf den Frame, und
        # ein erneuter Versuch darf es noch einmal probieren.
        logger.warning("track_ws: %s-Frame nicht verarbeitet", frame, exc_info=True)
        failed = _ack(client_id, frame, _rejected("server-error"))
        tracking_manager.forget_ack(key, failed)
        return failed
    except BaseException:
        # Abgebrochen (Herunterfahren, Verbindungsende): Ohne Freigabe warteten
        # Duplikate auf ein Ergebnis, das nie kommt.
        tracking_manager.forget_ack(key, _ack(client_id, frame, _rejected("server-error")))
        raise
    tracking_manager.settle_ack(key, result)
    return result


async def _ingest_driver_betriebsstoff(convoy_uuid: uuid.UUID, msg: dict) -> dict:
    """Persist + broadcast a fuel report sent by a "driver" share-link holder.

    Dieselben Regeln wie bei der Stärke: Das Fahrzeug muss zu diesem Verband
    gehören, und eine unplausible Meldung wird verworfen — mit ``client_id``
    samt Quittung und Grund, ohne still.

    Die Meldung ersetzt die vorige **ganz** — auch eine Angabe, die diesmal
    fehlt. Die App schickt immer ihren vollständigen Stand; ein fehlendes Feld
    heißt dort „nicht bekannt", und das soll die Führung auch so sehen, statt
    einen alten Tank neben einem neuen Füllstand.
    """
    try:
        vehicle_id = uuid.UUID(str(msg.get("vehicle_id")))
    except (TypeError, ValueError):
        return _rejected("invalid-vehicle")
    try:
        werte = betriebsstoff_svc.normalisieren(
            msg.get("verbrauch"), msg.get("tank"), msg.get("fuellstand")
        )
    except (TypeError, ValueError):
        return _rejected("invalid-betriebsstoff")
    if werte is None:
        return _rejected("invalid-betriebsstoff")  # eine Meldung ohne jede Angabe ist keine
    verbrauch, tank, fuellstand = werte
    abgegeben = meldezeit.abgegeben(msg, datetime.now(timezone.utc))
    if abgegeben is None:
        return _rejected("invalid-alter")

    async with AsyncSessionLocal() as db:
        cv = await gruppen.zuordnung(db, convoy_uuid, vehicle_id)
        if cv is None:
            return _rejected("vehicle-not-in-convoy")
        ziel = cv.convoy_id
        if meldezeit.ueberholt(abgegeben, cv.betriebsstoff_gemeldet_at):
            return {"result": "superseded"}
        cv.betriebsstoff_verbrauch = verbrauch
        cv.betriebsstoff_tank = tank
        cv.betriebsstoff_fuellstand = fuellstand
        cv.betriebsstoff_gemeldet_at = abgegeben
        await db.commit()
        gemeldet_at = cv.betriebsstoff_gemeldet_at

    await tracking_manager.broadcast(
        str(ziel), betriebsstoff_svc.update_nachricht(vehicle_id, werte, gemeldet_at)
    )
    return {
        "result": "ok",
        "applied": {"verbrauch": verbrauch, "tank": tank, "fuellstand": fuellstand},
        "ts": gemeldet_at.isoformat(),
    }


async def _alarm_quittieren(
    convoy_uuid: uuid.UUID, convoy_id: str, raw: dict, kennung: str
) -> dict:
    """Ein Gerät am Fahrer-Link quittiert den Alarm eines anderen Fahrzeugs.

    Wer quittiert hat, sagt das Fahrzeug, das dieses Gerät belegt — seine
    Kennung, wie sie auch im Alarm steht. Ein Gerät ohne Fahrzeug (Führung,
    die nur mitliest) heißt „Fahrer-Link". Ein Text vom Client wird nicht
    genommen: Sonst stünde bei der Besatzung, wen immer das Gerät behauptet.
    """
    eigene = belegung.belegungen.gehalten(convoy_id, kennung)
    von = "Fahrer-Link"
    if eigene:
        async with AsyncSessionLocal() as db:
            fahrzeug = await db.get(Vehicle, uuid.UUID(eigene[0]))
            if fahrzeug is not None:
                von = fahrzeug.callsign or fahrzeug.name
    return await alarm_quittung.quittieren(convoy_uuid, raw, von, eigene)


def _fahrzeug_aus(raw: dict) -> str | None:
    try:
        return str(uuid.UUID(str(raw.get("vehicle_id"))))
    except (TypeError, ValueError):
        return None


async def _im_verband(convoy_uuid: uuid.UUID, vehicle_id: str) -> uuid.UUID | None:
    """In welcher Gruppe des Verbands das Fahrzeug heute steht; ``None``: in keiner."""
    async with AsyncSessionLocal() as db:
        return await gruppen.konvoi_des_fahrzeugs(db, convoy_uuid, uuid.UUID(vehicle_id))


async def _fahrt_stand_senden(ws: WebSocket, convoy_id: str, convoy_uuid: uuid.UUID) -> None:
    """Der Schalter der Fahrtaufzeichnung, wie er jetzt in der Datenbank steht — nur an diese
    Verbindung, bei jedem Aufbau, auch wenn er aus ist.

    Ein Gerät, das im Funkloch war, hat das Umschalten verpasst; die Nutzlast holt es beim
    Wiederverbinden nicht neu. Frisch gelesen, nicht aus ``fahrtaufzeichnung._zustand``: Der
    Zwischenspeicher ist bis zu einer Minute alt. Die Sperre hält einen Umschalt-Frame zurück,
    bis dieser Stand draußen ist (``fahrtaufzeichnung.schalter_sperre``).
    """
    try:
        async with fahrtaufzeichnung.schalter_sperre(convoy_id):
            async with AsyncSessionLocal() as db:
                an = (
                    await db.execute(select(Convoy.fahrt_aufzeichnen).where(Convoy.id == convoy_uuid))
                ).scalar_one_or_none()
            if an is None:
                return
            await ws.send_json(fahrtaufzeichnung.schalter_frame(an))
    except Exception:
        # Gleich nach dem Aufbau wieder getrennt — der nächste Aufbau schickt ihn neu.
        logger.debug("Aufzeichnungsstand nicht zustellbar (convoy_id=%s)", convoy_id, exc_info=True)


def raum_wechseln(ws: WebSocket, von: str, nach: uuid.UUID, kennung: str, *, fahrer_link: bool) -> str:
    """Die Verbindung folgt ihrem Fahrzeug in dessen Gruppe; nennt den neuen Raum.

    Ohne ``await``, damit der Aufrufer den Raum kennt, bevor beim Melden (:func:`umzug_melden`)
    etwas abbricht: Er trägt die Verbindung am Ende dort aus."""
    raum = str(nach)
    tracking_manager.umziehen(ws, von, raum)
    if fahrer_link:
        anwesenheit.fahrer_links.umgezogen(kennung, von, raum)
    return raum


async def umzug_melden(
    ws: WebSocket, nach: uuid.UUID, vehicle_id: str | None, kennung: str, mit_kennung: bool
) -> None:
    """Sagt der Verbindung, wo sie jetzt ist, und schickt den Stand wie beim Aufbau.

    Vor dem Frame, der den Umzug auslöst: Er gehört schon der neuen Gruppe, und wer ihn
    schickt, soll danach sein Echo hören. Ohne ``vehicle_id`` ging es zurück zum Konvoi des
    Links, weil das Fahrzeug in keiner Gruppe mehr steht (gelöscht); dann nur der Stand."""
    if not mit_kennung:
        return
    raum = str(nach)
    if vehicle_id is not None and tracking_manager.kennt_gruppen(ws):
        async with AsyncSessionLocal() as db:
            name = await db.scalar(select(Convoy.name).where(Convoy.id == nach))
        try:
            await ws.send_json(
                {"type": "gruppe", "vehicle_id": vehicle_id, "gruppe": {"id": raum, "name": name}}
            )
        except Exception:
            # Verbindung weg: Der Frame wird trotzdem noch gebucht.
            logger.debug("gruppe nicht zustellbar (convoy_id=%s)", raum, exc_info=True)
    await belegung.stand_senden(raum, kennung, ws)
    await _fahrt_stand_senden(ws, raum, nach)


async def _nahfunk_senden(ws: WebSocket, vehicle_id: str) -> None:
    """Der Nahfunk-Zugang für das Fahrzeug, das diese Verbindung gerade belegt hat.

    Geht bei jedem ``belegen`` mit, also beim Wählen und mit dem Keepalive jede Minute: So
    kommt ein neuer Schlüssel (anderer Konvoi, Tracker gekoppelt) ohne eigene Benachrichtigung
    an, und ``kennung: null`` zieht ihn zurück. Die App übergeht einen unveränderten.
    """
    # Spät importiert: geraete.py holt sich von hier die Quittung (``_ingest_acked``).
    from app.api.routes.geraete import nahfunk_fuer_fahrzeug
    from app.services import nahfunk

    async with AsyncSessionLocal() as db:
        zugang = await nahfunk_fuer_fahrzeug(db, uuid.UUID(vehicle_id))
    try:
        await ws.send_json(nahfunk.ws_nachricht(vehicle_id, zugang))
    except Exception:
        logger.debug("nahfunk nicht zustellbar (vehicle_id=%s)", vehicle_id, exc_info=True)


@ws_router.websocket("/{slug}")
async def track_ws(
    slug: str,
    ws: WebSocket,
    token: str | None = Query(default=None),
    client: str | None = Query(default=None),
):
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(ConvoyShareLink).where(ConvoyShareLink.slug == slug)
        )
        link = result.scalar_one_or_none()
        if not link or link.revoked:
            await ws.close(code=4404)
            return
        if link.password_hash is not None:
            token_slug = share_links_svc.decode_session_token(token) if token else None
            if token_slug != slug:
                await ws.close(code=4001)
                return
        convoy_id = str(link.convoy_id)
        convoy_uuid = link.convoy_id
        is_driver = link.scope == "driver"
        # Belegung und Quittungen stehen unter dem Stamm; hier wird er sicher bekannt, auch
        # wenn das Laden beim Start gescheitert ist.
        await gruppen.familie(db, convoy_uuid)

    # Ohne Kennung: ein Client von vor der Belegung. Er sendet weiter wie bisher,
    # belegt aber, was er sendet (services/belegung.py).
    kennung = belegung.kennung_pruefen(client)
    durchsetzen = kennung is not None
    kennung = kennung or belegung.alt_kennung()

    # Der Raum, in dem die Verbindung gerade hört: der Konvoi des Links, nach dem Teilen die
    # Gruppe des eigenen Fahrzeugs.
    raum = convoy_id
    # Fürs Verbindungsprotokoll: seit wann, und für welches Fahrzeug diese Verbindung sendet.
    verbunden_seit = datetime.now(timezone.utc)
    fahrzeug: str | None = None
    ende: str | None = None
    await tracking_manager.connect(raum, ws, mit_kennung=durchsetzen, link=slug)
    # Ein verbundener Fahrer-Link hält automatische Updates zurück
    # (services/anwesenheit.py), solange sein Konvoi läuft. Nur Fahrer: ein
    # Lese-Link plant und fährt nicht.
    if is_driver:
        anwesenheit.fahrer_links.verbunden(kennung, convoy_id)
    if durchsetzen:
        await belegung.stand_senden(convoy_id, kennung, ws)
    if durchsetzen:
        # Neue Nachrichtentypen nur an Verbindungen mit Gerätekennung — wie die
        # Belegung (``tracking_manager.connect``): Wer keine mitbringt, ist älter
        # als beides und kennt den Typ nicht.
        await ws.send_json(HELLO)
        # Erst jetzt: Die Verbindung steht schon im ``tracking_manager``, ein Umschalten von
        # hier an erreicht sie ohnehin.
        await _fahrt_stand_senden(ws, convoy_id, convoy_uuid)
    try:
        while True:
            raw = await ws.receive_json()
            if not isinstance(raw, dict):
                continue
            if is_driver:
                anwesenheit.fahrer_links.aktiv(kennung, raum)
            kind = raw.get("type")
            client_id = _client_id(raw) if kind in (*_QUITTIERT, "alarm_quittieren") else None
            # Viewer links are read-only — drained frames (heartbeats) are ignored.
            # Wer ausdrücklich nach einer Quittung fragt, erfährt, warum nichts geschah.
            if not is_driver:
                if client_id is not None:
                    await ws.send_json(_ack(client_id, kind, _rejected("read-only")))
                continue
            if kind == "alarm_quittieren":
                # Vor der Belegung: ``vehicle_id`` ist hier das **alarmierende**
                # Fahrzeug, nicht das eigene — es zu belegen, nähme es der
                # Besatzung weg, die gerade liegengeblieben ist.
                ergebnis = await _alarm_quittieren(convoy_uuid, convoy_id, raw, kennung)
                if client_id is not None:
                    await ws.send_json(_ack(client_id, kind, ergebnis))
                continue
            if kind == "protokoll":
                await ws.send_json(await verbindungsprotokoll.buendel_annehmen(
                    convoy_uuid, kennung if durchsetzen else None, raw
                ))
                continue
            vehicle_id = _fahrzeug_aus(raw)
            if vehicle_id is None:
                if client_id is not None:
                    await ws.send_json(_ack(client_id, kind, _rejected("invalid-vehicle")))
                continue
            if kind == "freigeben":
                await belegung.freigeben(convoy_id, vehicle_id, kennung)
                if vehicle_id == fahrzeug:
                    fahrzeug = None
                if raum != convoy_id and not belegung.belegungen.gehalten(convoy_id, kennung):
                    # Ohne Fahrzeug zeigt die Seite den Konvoi des Links, nicht mehr die Gruppe.
                    raum = raum_wechseln(ws, raum, convoy_uuid, kennung, fahrer_link=True)
                    await umzug_melden(ws, convoy_uuid, None, kennung, durchsetzen)
                continue
            # Bei jedem Frame: Das Fahrzeug kann seit dem letzten umgezogen sein.
            ziel = await _im_verband(convoy_uuid, vehicle_id)
            if ziel is None:
                # nicht in diesem Verband → nichts zu belegen
                if raum != convoy_id:
                    raum = raum_wechseln(ws, raum, convoy_uuid, kennung, fahrer_link=True)
                    await umzug_melden(ws, convoy_uuid, None, kennung, durchsetzen)
                if client_id is not None:
                    await ws.send_json(_ack(client_id, kind, _rejected("vehicle-not-in-convoy")))
                continue
            teilen = kind == "belegen" and raw.get("zweitgeraet") is True and durchsetzen
            kann_reserve = kind == "belegen" and raw.get("kann_reserve") is True and durchsetzen
            if not await belegung.pruefen(
                convoy_id, vehicle_id, kennung, ws, durchsetzen, teilen, kann_reserve
            ):
                # `belegung_abgelehnt` ist schon beim Absender. Die Quittung sagt
                # dasselbe noch einmal für die Meldung, die er gerade abgab.
                if client_id is not None:
                    await ws.send_json(_ack(client_id, kind, _rejected("vehicle-taken")))
                continue
            # Erst nach der Belegung: Ein abgewiesenes Gerät fährt nicht in diesem Fahrzeug.
            if str(ziel) != raum:
                raum = raum_wechseln(ws, raum, ziel, kennung, fahrer_link=True)
                await umzug_melden(ws, ziel, vehicle_id, kennung, durchsetzen)
            if vehicle_id != fahrzeug:
                fahrzeug = vehicle_id
                await verbindungsprotokoll.merken(
                    ziel, uuid.UUID(vehicle_id), kennung if durchsetzen else None, "verbunden"
                )
            if kind == "belegen":
                if durchsetzen:
                    await _nahfunk_senden(ws, vehicle_id)
                continue
            if client_id is not None:
                await ws.send_json(await _ingest_acked(convoy_uuid, kind, raw, client_id))
            elif kind == "status":
                await _ingest_driver_status(convoy_uuid, raw)
            elif kind == "staerke":
                await _ingest_driver_staerke(convoy_uuid, raw)
            elif kind == "betriebsstoff":
                await _ingest_driver_betriebsstoff(convoy_uuid, raw)
            else:
                await _ingest_driver_position(convoy_uuid, raw, ws, durchsetzen, kennung, verbunden_seit)
    except WebSocketDisconnect as getrennt:
        ende = verbindungsprotokoll.trennungsgrund(getrennt.code)
    except Exception as exc:
        ende = "abgerissen"
        logger.warning("track_ws error for slug %s: %s", slug, exc)
    finally:
        tracking_manager.disconnect(raum, ws)
        if is_driver:
            anwesenheit.fahrer_links.getrennt(kennung, raum)
        if ende is not None and fahrzeug is not None:
            await verbindungsprotokoll.merken(
                uuid.UUID(raum), uuid.UUID(fahrzeug), kennung if durchsetzen else None, "getrennt", ende,
                int((datetime.now(timezone.utc) - verbunden_seit).total_seconds()),
            )
