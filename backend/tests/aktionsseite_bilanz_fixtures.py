"""Gemeinsames der Bilanz-Tests: eine abgeschlossene Fahrt und ihre Beiträge."""
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, update

from app.database import AsyncSessionLocal
from app.models.convoy import Convoy
from app.models.public_tracker import (
    PublicTrackerPhoto,
    PublicTrackerPhotoData,
    PublicTrackerPost,
    VehiclePositionTrail,
)
from app.services import geofabrik
from tests.aktionsseite_fixtures import h


def _umriss(name: str, pfad: str, iso: str, von: float, bis: float) -> dict:
    ring = [[von, 47.0], [bis, 47.0], [bis, 50.0], [von, 50.0], [von, 47.0]]
    return {
        "properties": {
            "id": pfad.rsplit("/", 1)[-1], "parent": "europe", "name": name,
            "iso3166-1:alpha2": [iso],
            "urls": {"pbf": f"https://download.geofabrik.de/{pfad}-latest.osm.pbf"},
        },
        "geometry": {"type": "Polygon", "coordinates": [ring]},
    }


INDEX = [
    {"properties": {"id": "europe", "name": "Europe", "urls": {}}, "geometry": None},
    _umriss("Germany", "europe/germany", "DE", 10.0, 13.0),
    _umriss("Austria", "europe/austria", "AT", 13.0, 20.0),
]


@pytest.fixture(autouse=True)
def geofabrik_index(monkeypatch):
    async def index():
        return INDEX

    monkeypatch.setattr(geofabrik, "index_features", index)


async def status(convoy_id: uuid.UUID, wert: str) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(update(Convoy).where(Convoy.id == convoy_id).values(status=wert))
        await db.commit()


async def verlauf_loeschen(convoy_id: uuid.UUID) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(delete(VehiclePositionTrail).where(VehiclePositionTrail.convoy_id == convoy_id))
        await db.commit()


async def beitrag(seite, convoy_id: uuid.UUID, t: datetime, status: str = "freigegeben", **mehr):
    """Ein Beitrag mit einem Foto; liefert seine und die Kennung des Bildes."""
    async with AsyncSessionLocal() as db:
        p = PublicTrackerPost(
            public_id=secrets.token_urlsafe(16), tracker_id=uuid.UUID(seite["id"]),
            convoy_id=convoy_id, taken_at=t, status=status, text_public="Grenze geschafft",
            sender_name="Jonas Fahrer", **mehr,
        )
        foto = PublicTrackerPhoto(public_id=secrets.token_urlsafe(16), position=0, width=4, height=3)
        p.photos.append(foto)
        db.add(p)
        await db.flush()
        db.add(PublicTrackerPhotoData(photo_id=foto.id, gross=b"RIFFgross", klein=b"RIFFklein"))
        await db.commit()
        return p.public_id, foto.public_id


def vor(**dauer) -> datetime:
    return datetime.now(timezone.utc) - timedelta(**dauer)


def pfad(seite) -> str:
    return f"/api/org/aktionsseiten/{seite['id']}/bilanz"


def eingabe(aktion, **felder) -> dict:
    return {
        "dank": "Danke an alle!",
        "zahlen": [{"wert": "68.000", "bezeichnung": "Päckchen"}],
        "tage": 6,
        "konvois": [{"convoy_id": str(aktion.convoy_id), "km": 220, "laender": ["Deutschland"]}],
        "beitraege": [],
        **felder,
    }


async def freigeben(client, aktion, seite, **felder) -> dict:
    r = await client.put(pfad(seite), json=eingabe(aktion, **felder), headers=h(aktion.admin))
    assert r.status_code == 200, r.text
    return r.json()
