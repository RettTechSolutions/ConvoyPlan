"""Überfahrten eines Konvois aus der Datenbank — die Regeln stehen in ``ueberfahrt``."""
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.convoy import Convoy, ConvoyVehicle
from app.models.route import Route
from app.models.vehicle_position import VehiclePosition
from app.schemas.ueberfahrt import FahrzeugAnBord, UeberfahrtAntwort, UeberfahrtZeile
from app.services import geometry as geo_svc
from app.services import ortungsgeraet as og
from app.services import ueberfahrt, zeitplan


async def laden(db: AsyncSession, convoy_id: uuid.UUID) -> list[ueberfahrt.Ueberfahrt]:
    """Die Überfahrten der gespeicherten Route samt Angaben; leer ohne Fähre."""
    route = await db.scalar(select(Route).where(Route.convoy_id == convoy_id))
    if route is None or not route.faehren or route.geometry is None:
        return []
    convoy = await db.scalar(
        select(Convoy).where(Convoy.id == convoy_id).options(selectinload(Convoy.waypoints))
    )
    coords = (geo_svc.linestring_to_geojson(route.geometry) or {}).get("coordinates") or []
    if convoy is None or len(coords) < 2:
        return []
    return ueberfahrt.aufbauen(
        route.faehren, coords, convoy.ueberfahrten, zeitplan.durchfahrtszeit(convoy, route, coords)
    )


def _zeile(ue: ueberfahrt.Ueberfahrt) -> UeberfahrtZeile:
    f = ue.faehre
    return UeberfahrtZeile(
        nr=ue.nr, km=f["km"], laenge_km=f["laenge_km"], von_m=f["von_m"], bis_m=f["bis_m"],
        lat=f["lat"], lon=f["lon"], ziel_lat=f["ziel_lat"], ziel_lon=f["ziel_lon"],
        linie=ue.linie.coords, dauer_s=ue.dauer_s, art=ue.art, name=ue.name, schiff=ue.schiff,
        mmsi=ue.mmsi, ab_eingetragen=ue.ab_eingetragen, an_eingetragen=ue.an_eingetragen,
        ab=ue.ab, an=ue.ab + timedelta(seconds=ue.dauer_s) if ue.ab else None, ab_quelle=ue.ab_quelle,
    )


async def antwort(db: AsyncSession, convoy: Convoy) -> UeberfahrtAntwort:
    """Überfahrten und wer an Bord ist — dieselbe Rechnung für Tracking-Ansicht und Links."""
    ueberfahrten = await laden(db, convoy.id)
    fahrzeuge: list[FahrzeugAnBord] = []
    von_hand: dict[uuid.UUID, bool] = {}
    if ueberfahrten and convoy.status in og.LAUFEND:
        jetzt = datetime.now(timezone.utc)
        zeilen = (await db.execute(
            select(ConvoyVehicle, VehiclePosition)
            .outerjoin(VehiclePosition, (VehiclePosition.convoy_id == ConvoyVehicle.convoy_id)
                       & (VehiclePosition.vehicle_id == ConvoyVehicle.vehicle_id))
            .where(ConvoyVehicle.convoy_id == convoy.id)
            .order_by(ConvoyVehicle.position)
        )).all()
        for cv, pos in zeilen:
            hand = cv.ueberfahrt
            if hand and any(ueberfahrt.gleich(ue.faehre, hand) for ue in ueberfahrten):
                von_hand[cv.vehicle_id] = bool(hand.get("an_bord"))
            elif cv.vehicle_status == "arrived":
                continue
            fix = ueberfahrt.Fix(pos.recorded_at, pos.lat, pos.lon) if pos is not None else None
            st = ueberfahrt.stand(ueberfahrten, fix, hand, jetzt)
            if st is not None:
                fahrzeuge.append(FahrzeugAnBord(
                    vehicle_id=cv.vehicle_id, nr=st.nr, ab=st.ab, an=st.an, quelle=st.quelle,
                    geschaetzt=st.geschaetzt, ueberfaellig=st.ueberfaellig,
                ))
    return UeberfahrtAntwort(
        ueberfahrten=[_zeile(ue) for ue in ueberfahrten], fahrzeuge=fahrzeuge, von_hand=von_hand,
    )
