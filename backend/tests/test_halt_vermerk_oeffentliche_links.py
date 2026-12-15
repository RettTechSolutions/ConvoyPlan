"""Fahrer-, Lese- und Share-Link nennen am Wegpunkt den Halte-Vermerk („zugleich
Technischer Halt (WOLKE)"), wie Planung, Tracking-Ansicht und Marschbefehl.

Zusagen:
- Gerechnet wird an derselben Stelle wie für den Ausdruck (`_zusammengelegte_halte`).
- Hinaus gehen nur Art und empfohlene Dauer, dazu die Haltedauer des Wegpunkts —
  keine Wegpunkt-ID, kein Kilometer (der Link ist ohne Anmeldung lesbar).
- Ohne Route gibt es keinen Vermerk, und die Wegpunkte kommen trotzdem.
"""
import uuid

from sqlalchemy import delete, select

from app.api.routes import routing as routing_module
from app.api.routes import track as track_module
from app.database import AsyncSessionLocal
from app.models.convoy import Convoy
from app.models.route import Route
from app.models.share_link import ConvoyShareLink
from app.models.waypoint import Waypoint
from app.services import geometry as geo_svc
from tests.aktionsseite_fixtures import aktion, client, reset_db_engine  # noqa: F401 — Fixtures


async def _link(aktion, scope: str) -> str:
    slug = f"v{uuid.uuid4().hex[:7]}"
    async with AsyncSessionLocal() as db:
        db.add(ConvoyShareLink(convoy_id=aktion.convoy_id, slug=slug, scope=scope, created_by_id=aktion.users[0]))
        await db.commit()
    return slug


async def _wegpunkte(aktion, mit_route: bool) -> tuple[uuid.UUID, uuid.UUID]:
    tank_id, kontrolle_id = uuid.uuid4(), uuid.uuid4()
    async with AsyncSessionLocal() as db:
        if mit_route:
            db.add(Route(
                convoy_id=aktion.convoy_id,
                geometry="SRID=4326;LINESTRING(12.0 48.5, 12.5 48.5, 13.0 48.6)",
                distance_m=80_000, duration_s=3600,
            ))
        db.add_all([
            Waypoint(id=tank_id, convoy_id=aktion.convoy_id, name="Tankhalt", type="technical_stop",
                     halt_purpose="fuel", hold_duration_min=20,
                     location=geo_svc.point_to_wkt(48.5, 12.4), order_index=0),
            Waypoint(id=kontrolle_id, convoy_id=aktion.convoy_id, name="Kontrolle", type="checkpoint",
                     location=geo_svc.point_to_wkt(48.6, 12.9), order_index=1),
        ])
        await db.commit()
    return tank_id, kontrolle_id


async def _aufraeumen(aktion) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(delete(ConvoyShareLink).where(ConvoyShareLink.convoy_id == aktion.convoy_id))
        await db.execute(delete(Waypoint).where(Waypoint.convoy_id == aktion.convoy_id))
        await db.execute(delete(Route).where(Route.convoy_id == aktion.convoy_id))
        await db.commit()


async def test_fahrer_link_traegt_den_vermerk_am_wegpunkt(aktion, client, monkeypatch):
    tank_id, _ = await _wegpunkte(aktion, mit_route=True)
    gesehen = {}

    def _zusammengelegt(convoy, route, coords):
        gesehen["route"] = route is not None and len(coords) == 3
        return {str(tank_id): [{"waypoint_id": str(tank_id), "kind": "tech", "duration_min": 30, "faellig_km": 41.2}]}

    monkeypatch.setattr(track_module, "_zusammengelegte_halte", _zusammengelegt)
    try:
        for scope in ("driver", "track"):
            r = await client.get(f"/api/track/{await _link(aktion, scope)}")
            assert r.status_code == 200, r.text
            tank, kontrolle = r.json()["waypoints"]
            assert tank["name"] == "Tankhalt"
            assert tank["hold_duration_min"] == 20
            assert tank["zusammengelegt"] == [{"kind": "tech", "duration_min": 30}]
            assert kontrolle["zusammengelegt"] == [] and kontrolle["hold_duration_min"] == 0
            # Nichts, was auf Datenbank oder Kilometrierung schließen ließe.
            assert str(tank_id) not in r.text and "faellig_km" not in r.text
        assert gesehen["route"] is True
    finally:
        await _aufraeumen(aktion)


async def test_ohne_route_kein_vermerk(aktion, client):
    await _wegpunkte(aktion, mit_route=False)
    try:
        r = await client.get(f"/api/track/{await _link(aktion, 'driver')}")
        assert r.status_code == 200, r.text
        assert [w["zusammengelegt"] for w in r.json()["waypoints"]] == [[], []]
    finally:
        await _aufraeumen(aktion)


async def test_echte_rechnung_laeuft_durch(aktion, client):
    """Ohne Attrappe: die Halte-Analyse rechnet mit der echten Route und scheitert nicht."""
    await _wegpunkte(aktion, mit_route=True)
    try:
        r = await client.get(f"/api/track/{await _link(aktion, 'driver')}")
        assert r.status_code == 200, r.text
        for w in r.json()["waypoints"]:
            assert isinstance(w["zusammengelegt"], list)
    finally:
        await _aufraeumen(aktion)


async def _share_token(aktion) -> str:
    async with AsyncSessionLocal() as db:
        return str((await db.execute(select(Convoy.share_token).where(Convoy.id == aktion.convoy_id))).scalar_one())


async def test_share_link_traegt_den_vermerk_am_wegpunkt(aktion, client, monkeypatch):
    tank_id, _ = await _wegpunkte(aktion, mit_route=True)

    def _zusammengelegt(convoy, route, coords):
        assert route is not None and len(coords) == 3
        return {str(tank_id): [{"waypoint_id": str(tank_id), "kind": "break", "duration_min": 45, "faellig_km": 260.0}]}

    monkeypatch.setattr(routing_module, "_zusammengelegte_halte", _zusammengelegt)
    try:
        r = await client.get(f"/api/convoys/share/{await _share_token(aktion)}")
        assert r.status_code == 200, r.text
        tank, kontrolle = r.json()["waypoints"]
        assert (tank["name"], tank["halt_purpose"], tank["hold_duration_min"]) == ("Tankhalt", "fuel", 20)
        assert tank["zusammengelegt"] == [{"kind": "break", "duration_min": 45}]
        assert kontrolle["zusammengelegt"] == []
        assert str(tank_id) not in r.text and "faellig_km" not in r.text
    finally:
        await _aufraeumen(aktion)


async def test_share_link_echte_rechnung_und_ohne_route(aktion, client):
    await _wegpunkte(aktion, mit_route=True)
    try:
        r = await client.get(f"/api/convoys/share/{await _share_token(aktion)}")
        assert r.status_code == 200, r.text
        assert all(isinstance(w["zusammengelegt"], list) for w in r.json()["waypoints"])
    finally:
        await _aufraeumen(aktion)
    await _wegpunkte(aktion, mit_route=False)
    try:
        r = await client.get(f"/api/convoys/share/{await _share_token(aktion)}")
        assert r.status_code == 200, r.text
        assert [w["zusammengelegt"] for w in r.json()["waypoints"]] == [[], []]
        assert r.json()["geojson"] is None
    finally:
        await _aufraeumen(aktion)
