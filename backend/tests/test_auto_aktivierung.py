"""Zur Startzeit wird ein Konvoi nur mit Schalter aktiv, und nur für diese Abfahrt."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.convoy import Convoy
from app.services import auto_aktivierung as auto
from tests.aktionsseite_fixtures import aktion, client, h, reset_db_engine  # noqa: F401

JETZT = datetime(2026, 12, 25, 6, 0)


@pytest.mark.parametrize("status, start, geht", [
    ("planning", JETZT + timedelta(minutes=1), True),
    ("planning", JETZT, False),
    ("planning", None, False),
    ("active", JETZT + timedelta(hours=1), False),
    ("completed", JETZT + timedelta(hours=1), False),
])
def test_einschalten_nur_in_planung_mit_startzeit_in_der_zukunft(status, start, geht):
    assert (auto.ablehnung(status, start, JETZT) is None) is geht


async def _setzen(aktion, **felder):  # noqa: F811
    async with AsyncSessionLocal() as db:
        k = await db.get(Convoy, aktion.convoy_id)
        for name, wert in felder.items():
            setattr(k, name, wert)
        await db.commit()


async def _lesen(aktion) -> Convoy:  # noqa: F811
    async with AsyncSessionLocal() as db:
        return await db.get(Convoy, aktion.convoy_id)


async def _put(client, aktion, **felder):  # noqa: F811
    return await client.put(f"/api/convoys/{aktion.convoy_id}", json=felder, headers=h(aktion.admin))


async def test_zur_startzeit_aktiv_mit_protokoll_und_schalter_aus(aktion):  # noqa: F811
    await _setzen(aktion, status="planning", start_time=JETZT, auto_aktivieren=True)
    await auto.durchlauf(JETZT - timedelta(seconds=1))
    assert (await _lesen(aktion)).status == "planning"

    vorher = datetime.now(timezone.utc)
    await auto.durchlauf(JETZT)
    k = await _lesen(aktion)
    assert k.status == "active" and k.auto_aktivieren is False
    # Die Aktionsseite zeigt nichts von vor diesem Zeitpunkt.
    assert k.aktiv_seit >= vorher
    async with AsyncSessionLocal() as db:
        zeilen = (await db.scalars(select(AuditLog).where(
            AuditLog.action == "convoy.automatisch_aktiviert", AuditLog.target_id == str(aktion.convoy_id)
        ))).all()
    assert len(zeilen) == 1 and zeilen[0].actor_id is None and zeilen[0].org_id == aktion.org_id


@pytest.mark.parametrize("felder", [
    {"auto_aktivieren": False, "start_time": JETZT},
    {"auto_aktivieren": True, "start_time": None},
    # Backend stand lange: Ein Konvoi von gestern wird nicht still aktiv.
    {"auto_aktivieren": True, "start_time": JETZT - auto.NACHHOLEN},
])
async def test_bleibt_in_planung(aktion, felder):  # noqa: F811
    await _setzen(aktion, status="planning", **felder)
    await auto.durchlauf(JETZT)
    assert (await _lesen(aktion)).status == "planning"


async def test_kurzer_ausfall_wird_nachgeholt(aktion):  # noqa: F811
    await _setzen(aktion, status="planning", auto_aktivieren=True, start_time=JETZT - timedelta(minutes=30))
    await auto.durchlauf(JETZT)
    assert (await _lesen(aktion)).status == "active"


async def test_abgeschlossen_bleibt_abgeschlossen(aktion):  # noqa: F811
    await _setzen(aktion, status="completed", auto_aktivieren=True, start_time=JETZT)
    await auto.durchlauf(JETZT)
    assert (await _lesen(aktion)).status == "completed"


@pytest.mark.parametrize("sperre", ["lizenz", "plan"])
async def test_ohne_schreibrecht_keine_aktivierung(aktion, monkeypatch, sperre):  # noqa: F811
    async def nein():
        return False

    async def gesperrt(_db, _org):
        return True

    if sperre == "lizenz":
        monkeypatch.setattr(auto, "is_licensed", nein)
    else:
        monkeypatch.setattr(auto.org_plan, "ist_gesperrt", gesperrt)
    await _setzen(aktion, status="planning", auto_aktivieren=True, start_time=JETZT)
    await auto.durchlauf(JETZT)
    assert (await _lesen(aktion)).status == "planning"


async def test_schalter_ueber_die_api(aktion, client):  # noqa: F811
    morgen = (auto.ortszeit_jetzt() + timedelta(days=1)).isoformat(timespec="minutes")
    await _setzen(aktion, status="planning", start_time=None)
    r = await _put(client, aktion, auto_aktivieren=True)
    assert r.status_code == 422 and "Startzeit" in r.json()["detail"]
    r = await _put(client, aktion, auto_aktivieren=True, start_time=morgen)
    assert r.status_code == 200, r.text
    assert r.json()["auto_aktivieren"] is True


async def test_zurueck_in_planung_aktiviert_nicht_erneut(aktion, client):  # noqa: F811
    start = auto.ortszeit_jetzt() + timedelta(minutes=5)
    await _setzen(aktion, status="planning", auto_aktivieren=True, start_time=start)
    assert (await _put(client, aktion, status="active")).json()["auto_aktivieren"] is False
    assert (await _put(client, aktion, status="planning")).status_code == 200
    await auto.durchlauf(start)
    assert (await _lesen(aktion)).status == "planning"


async def test_beim_anlegen_waehlbar(aktion, client):  # noqa: F811
    morgen = (auto.ortszeit_jetzt() + timedelta(days=1)).isoformat(timespec="minutes")
    kopf = h(aktion.admin)
    ohne = await client.post("/api/convoys/", json={"name": "X", "auto_aktivieren": True}, headers=kopf)
    assert ohne.status_code == 422
    r = await client.post(
        "/api/convoys/", json={"name": "X", "auto_aktivieren": True, "start_time": morgen}, headers=kopf
    )
    assert r.status_code == 201 and r.json()["auto_aktivieren"] is True
    assert (await client.delete(f"/api/convoys/{r.json()['id']}", headers=kopf)).status_code == 204
