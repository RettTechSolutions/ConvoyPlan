"""Auf der Fähre steht der Konvoi auf der Aktionsseite auf See, nicht auf einem
Parkplatz vor dem Hafen — verzögert wie alles, und ohne Name und Schiff."""
from datetime import datetime, timedelta, timezone

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString

from app.database import AsyncSessionLocal
from app.models.convoy import Convoy
from app.models.route import Route
from app.services import ueberfahrt as svc
from app.services.geometry import point_to_wkt
from tests.aktionsseite_fixtures import (  # noqa: F401
    aktion, client, h, reset_db_engine, seite_anlegen, verlauf,
)
from tests.test_ueberfahrt import COORDS, _faehre

H = timedelta(hours=1)


async def _stand(aktion, client, ab_vor_stich, art="faehre", halt=None):  # noqa: F811
    """``halt``: das Ziel, an dem er davor eine halbe Stunde stand. Fahrt bis zum Hafen (1,0° Ost), dort still; die Seite verzögert um 2 h."""
    jetzt = datetime.now(timezone.utc)
    stich = jetzt - 2 * H
    ab = stich - ab_vor_stich

    def ortszeit(t):
        return t.astimezone(svc.ORTSZEIT).replace(tzinfo=None).isoformat()

    f = _faehre()
    async with AsyncSessionLocal() as db:
        db.add(Route(convoy_id=aktion.convoy_id, geometry=from_shape(LineString(COORDS), srid=4326),
                     distance_m=286_000, duration_s=12 * 3600, faehren=[f]))
        (await db.get(Convoy, aktion.convoy_id)).ueberfahrten = [{
            **{k: f[k] for k in svc.HAEFEN}, "art": art, "name": "Geheimer Buchungsname", "schiff": "MS Geheim",
            "mmsi": "247000001", "ab": ortszeit(ab), "an": ortszeit(ab + 8 * H),
        }]
        await db.commit()
    ende = ab - H
    if halt:
        async with AsyncSessionLocal() as db:
            (await db.get(Convoy, aktion.convoy_id)).end_point = point_to_wkt(*halt)
            await db.commit()
        await verlauf(aktion, [
            (aktion.spitze, ende - timedelta(minutes=100 - 5 * i), *halt) for i in range(7)])
    await verlauf(aktion, [
        *((aktion.spitze, ende - timedelta(minutes=60 - i), 50.0, i / 60) for i in range(61)),
    ])
    seite = await seite_anlegen(client, aktion)
    r = await client.get(f"/api/public/aktion/{seite['slug']}", headers=h(seite["fetch_token"]))
    assert r.status_code == 200, r.text
    assert "Geheim" not in r.text and "247000001" not in r.text
    return r.json()["convoys"][0]


@pytest.mark.parametrize("art", ["faehre", "autozug"])
async def test_an_bord_nach_fahrplan_zur_stichzeit(aktion, client, art):  # noqa: F811
    k = await _stand(aktion, client, 2 * H, art)
    # Zwei von acht Stunden zur Stichzeit, nicht vier von acht jetzt.
    assert k["ferry"] == art and k["status"] == "pause"
    assert k["position"]["lon"] == pytest.approx(1.5, abs=0.01) and k["position"]["coarse"]
    # Vom Ende der Linie bis zum Schiff.
    assert k["gap"][0] == k["trail"][-1] and k["gap"][-1] == [k["position"]["lon"], k["position"]["lat"]]


async def test_nach_der_uebergabe_auf_die_faehre(aktion, client):  # noqa: F811
    """Der Hafen liegt noch im Schutzbereich des Ziels: Er steht trotzdem auf See."""
    k = await _stand(aktion, client, 2 * H, halt=(50.0, 0.9))
    assert (k["ferry"], k["status"], k["returning"]) == ("faehre", "pause", True)
    assert k["position"]["lon"] == pytest.approx(1.5, abs=0.01)


async def test_vor_der_abfahrt_zur_stichzeit_ist_es_eine_pause(aktion, client):  # noqa: F811
    k = await _stand(aktion, client, -timedelta(minutes=30))
    assert k["ferry"] is None and k["status"] == "pause"


async def test_ueberfaellig_ist_wieder_eine_pause(aktion, client):  # noqa: F811
    k = await _stand(aktion, client, 9 * H)
    assert k["ferry"] is None and k["status"] == "pause"


async def test_ohne_faehre_auf_der_route_steht_das_feld_leer(aktion, client):  # noqa: F811
    seite = await seite_anlegen(client, aktion)
    r = await client.get(f"/api/public/aktion/{seite['slug']}", headers=h(seite["fetch_token"]))
    assert r.json()["convoys"][0]["ferry"] is None
