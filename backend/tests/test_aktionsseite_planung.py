"""Ein Konvoi in Planung ist öffentlich noch nicht losgefahren.

Die Fahrzeuge stehen dann auf dem Hof, ihre Handys und Tracker senden zum Teil
schon. Bis zum 2026-12-22 machte die Aktionsseite daraus „Macht Pause" und
zeigte grob, wo der Konvoi vor der Abfahrt steht.
"""
from datetime import datetime, timedelta, timezone

from app.database import AsyncSessionLocal
from app.models.convoy import Convoy
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    fahrt,
    h,
    reset_db_engine,
    seite_anlegen,
    verlauf,
)

VOR_ABFAHRT = {"status": "vor_abfahrt", "position": None, "trail": [], "driven_km": 0.0}


async def _setzen(aktion, **felder) -> None:  # noqa: F811
    async with AsyncSessionLocal() as db:
        k = await db.get(Convoy, aktion.convoy_id)
        for name, wert in felder.items():
            setattr(k, name, wert)
        await db.commit()


async def _aktiv_seit(aktion) -> datetime | None:  # noqa: F811
    async with AsyncSessionLocal() as db:
        return (await db.get(Convoy, aktion.convoy_id)).aktiv_seit


async def _status(client, aktion, status: str) -> None:  # noqa: F811
    r = await client.put(
        f"/api/convoys/{aktion.convoy_id}", json={"status": status}, headers=h(aktion.admin)
    )
    assert r.status_code == 200, r.text


async def _oeffentlich(client, aktion, seite) -> dict:  # noqa: F811
    r = await client.get(f"/api/org/aktionsseiten/{seite['id']}/vorschau", headers=h(aktion.admin))
    assert r.status_code == 200, r.text
    return r.json()["convoys"][0]


def _stand(k: dict) -> dict:
    return {f: k[f] for f in VOR_ABFAHRT}


async def test_in_planung_steht_nichts_ausser_vor_abfahrt(aktion, client):  # noqa: F811
    seite = await seite_anlegen(client, aktion)
    await verlauf(aktion, fahrt(aktion.spitze, datetime.now(timezone.utc) - timedelta(hours=3), 30))
    await _setzen(aktion, status="planning")
    k = await _oeffentlich(client, aktion, seite)
    assert _stand(k) == VOR_ABFAHRT
    assert k["posts"] == []
    # Die Zahl der eingeplanten Fahrzeuge bleibt.
    assert k["vehicles"] == 2


async def test_aktiv_zeigt_wie_bisher(aktion, client):  # noqa: F811
    seite = await seite_anlegen(client, aktion)
    await verlauf(aktion, fahrt(aktion.spitze, datetime.now(timezone.utc) - timedelta(hours=3), 30))
    assert (await _oeffentlich(client, aktion, seite))["status"] == "pause"


async def test_punkte_aus_der_planung_kommen_nach_dem_aktivieren_nicht_hinaus(aktion, client):  # noqa: F811
    seite = await seite_anlegen(client, aktion)
    await _setzen(aktion, status="planning")
    await verlauf(aktion, fahrt(aktion.spitze, datetime.now(timezone.utc) - timedelta(hours=3), 30))
    await _status(client, aktion, "active")
    assert _stand(await _oeffentlich(client, aktion, seite)) == VOR_ABFAHRT


async def test_nach_dem_aktivieren_zaehlt_nur_was_danach_kam(aktion, client):  # noqa: F811
    seite = await seite_anlegen(client, aktion)
    jetzt = datetime.now(timezone.utc)
    # Probefahrt gestern bei Länge 10, heute seit vier Stunden aktiv und unterwegs ab 12,1.
    await verlauf(aktion, fahrt(aktion.spitze, jetzt - timedelta(days=1), 60, lon0=10.0))
    await verlauf(aktion, fahrt(aktion.spitze, jetzt, 240))
    await _setzen(aktion, status="active", aktiv_seit=jetzt - timedelta(hours=4, minutes=1))
    k = await _oeffentlich(client, aktion, seite)
    assert k["status"] == "unterwegs"
    assert k["trail"] and min(lon for lon, _ in k["trail"]) > 12.0


async def test_aktiv_seit_nur_beim_wechsel_aus_der_planung(aktion, client):  # noqa: F811
    await _setzen(aktion, status="planning")
    vorher = datetime.now(timezone.utc)
    await _status(client, aktion, "active")
    seit = await _aktiv_seit(aktion)
    assert seit is not None and vorher <= seit <= datetime.now(timezone.utc)
    # Abschließen und wieder aktivieren ist dieselbe Fahrt.
    await _status(client, aktion, "completed")
    await _status(client, aktion, "active")
    assert await _aktiv_seit(aktion) == seit
