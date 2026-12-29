"""Automatisch teilen und zusammenführen (``services/teilung_punkte.automatik``) und eine Teilung zurücknehmen.

Die Zusagen: Von selbst geschieht nur, was eindeutig ist; nie zweimal; und nach „Rückgängig“ steht alles
wie davor, ohne dass derselbe Punkt noch einmal auslöst."""
import asyncio
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, update

from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.fahrtaufzeichnung import FahrtPlan, FahrtPunkt
from app.models.geplante_teilung import GeplanteTeilung
from app.models.public_tracker import PublicTrackerConvoy, PublicTrackerPost, VehiclePositionTrail
from app.models.route import Route
from app.models.vehicle_position import VehiclePosition
from app.models.waypoint import Waypoint
from app.services import org_plan, teilung_punkte
from app.services.org_export import zeile
from app.services.teilung_punkte import automatik
from tests.aktionsseite_fixtures import aktion, client, h, reset_db_engine, seite_anlegen  # noqa: F401
from tests.test_fahrtaufzeichnung_api import rollen  # noqa: F401
from tests.test_konvoi_teilen import stamm  # noqa: F401
from tests.test_konvoi_teilen_kanal import _belegen, _offen, _pos, verband  # noqa: F401
from tests.test_teilungen_am_punkt import _position, _teilen, unterwegs  # noqa: F401
from tests.test_teilungen_planen import geplant, netz  # noqa: F401

ABGEBOGEN = (48.2, 11.5)  # auf dem Weg zur Schule, 22 km neben der Route des Stamms
TREFF = (48.0, 12.5)


@pytest.fixture
async def auto(unterwegs):  # noqa: F811
    async with AsyncSessionLocal() as db:
        await db.execute(update(Convoy).where(Convoy.id == unterwegs.convoy_id).values(auto_teilen=True))
        await db.execute(update(GeplanteTeilung).where(GeplanteTeilung.gruppe_id == unterwegs.gruppe).values(
            teilung_erreicht_at=datetime.now(timezone.utc)
        ))
        await db.commit()
    return unterwegs


async def _plan(a) -> GeplanteTeilung:
    async with AsyncSessionLocal() as db:
        return (await db.scalars(select(GeplanteTeilung).where(GeplanteTeilung.gruppe_id == a.gruppe))).one()


async def _erreicht(client, a):  # noqa: F811
    r = await client.get("/api/convoys/teilungen/erreicht", headers=h(a.planer))
    assert r.status_code == 200, r.text
    return [z["art"] for z in r.json()]


async def _zurueck(client, a):  # noqa: F811
    return await client.post(f"/api/convoys/{a.convoy_id}/teilungen/{a.plan['id']}/rueckgaengig", headers=h(a.planer))


async def _bild(a) -> str:
    """Alles, was „Rückgängig“ wiederherstellen muss."""
    async with AsyncSessionLocal() as db:
        aus = {}
        for t in (Route, Waypoint, ConvoyVehicle):
            zeilen = await db.scalars(select(t).where(t.convoy_id.in_([a.convoy_id, a.gruppe])))
            aus[t.__name__] = sorted(json.dumps(zeile(z), default=str, sort_keys=True) for z in zeilen)
        g = zeile(await db.get(Convoy, a.gruppe))
        aus["gruppe"] = {k: str(g[k]) for k in (
            "status", "start_point", "end_point", "start_time", "geteilt_at", "aktiv_seit", "marschfolge_vorher",
        )}
        return json.dumps(aus, indent=1, sort_keys=True)


# ── Teilen ────────────────────────────────────────────────────────────────


async def test_teilt_nach_zwei_eindeutigen_positionen(client, auto):  # noqa: F811
    a = auto
    await _position(a.convoy_id, a.schluss, *ABGEBOGEN)
    assert await automatik() == 0
    # Dieselbe Position noch einmal gesehen zählt nicht als zweite.
    assert await automatik() == 0
    await _position(a.convoy_id, a.schluss, 48.22, 11.5)
    assert await automatik() == 1
    assert (await _plan(a)).geteilt_at and await automatik() == 0
    async with AsyncSessionLocal() as db:
        assert await db.scalar(select(ConvoyVehicle.convoy_id).where(ConvoyVehicle.vehicle_id == a.schluss)) == a.gruppe
        [eintrag] = await db.scalars(select(AuditLog).where(
            AuditLog.action == "convoy.geteilt", AuditLog.target_id == str(a.convoy_id)
        ))
    assert eintrag.actor_id is None and eintrag.detail["automatisch"] is True
    assert await _erreicht(client, a) == ["geteilt"]


@pytest.mark.parametrize("fahrzeug,ort", [
    ("schluss", (48.01, 11.5)),  # erst 1 km abgebogen
    ("schluss", (48.0, 12.2)),  # mit dem Stamm weitergefahren
    ("schluss", (48.2, 11.8)),  # neben beiden Strecken
    ("dritter", ABGEBOGEN),  # nicht vorgemerkt
])
async def test_teilt_nicht_ohne_eindeutigen_grund(client, auto, fahrzeug, ort):  # noqa: F811
    for i in range(3):
        await _position(auto.convoy_id, getattr(auto, fahrzeug), ort[0] + i / 10_000, ort[1])
        assert await automatik() == 0


async def test_alte_position_zaehlt_nicht(client, auto):  # noqa: F811
    for minuten in (30, 20):
        await _position(auto.convoy_id, auto.schluss, *ABGEBOGEN)
        async with AsyncSessionLocal() as db:
            await db.execute(update(VehiclePosition).where(VehiclePosition.vehicle_id == auto.schluss).values(
                recorded_at=datetime.now(timezone.utc) - timedelta(minutes=minuten)
            ))
            await db.commit()
        assert await automatik() == 0


@pytest.mark.parametrize("grund", ["schalter", "planung", "lizenz", "plan", "veraltet", "anfahrt"])
async def test_teilt_nicht_wenn_es_nicht_darf(client, auto, monkeypatch, grund):  # noqa: F811
    a = auto
    async with AsyncSessionLocal() as db:
        if grund in ("schalter", "planung"):
            werte = {"auto_teilen": False} if grund == "schalter" else {"status": "planning"}
            await db.execute(update(Convoy).where(Convoy.id == a.convoy_id).values(**werte))
        if grund == "anfahrt":  # noch niemand war am Teilungspunkt
            await db.execute(update(GeplanteTeilung).values(teilung_erreicht_at=None))
        if grund == "veraltet":
            await db.execute(update(GeplanteTeilung).values(route_veraltet=True))
        await db.commit()

    async def nein(*_):
        return False

    async def ja(*_):
        return True
    if grund == "lizenz":
        monkeypatch.setattr(teilung_punkte, "is_licensed", nein)
    if grund == "plan":
        monkeypatch.setattr(org_plan, "ist_gesperrt", ja)
    for i in range(3):
        await _position(a.convoy_id, a.schluss, ABGEBOGEN[0] + i / 100, ABGEBOGEN[1])
        assert await automatik() == 0


async def test_von_hand_und_von_selbst_teilen_nur_einmal(client, auto):  # noqa: F811
    a = auto
    await _position(a.convoy_id, a.schluss, *ABGEBOGEN)
    await automatik()
    await _position(a.convoy_id, a.schluss, 48.22, 11.5)
    antwort, *_ = await asyncio.gather(
        client.post(f"/api/convoys/{a.convoy_id}/teilungen/{a.plan['id']}/teilen", json={}, headers=h(a.planer)),
        automatik(), automatik(),
    )
    assert antwort.status_code in (200, 409)
    async with AsyncSessionLocal() as db:
        assert await db.scalar(select(func.count()).select_from(AuditLog).where(
            AuditLog.action == "convoy.geteilt", AuditLog.target_id == str(a.convoy_id)
        )) == 1


# ── Zusammenführen ────────────────────────────────────────────────────────


@pytest.fixture
async def am_treffpunkt(client, auto):  # noqa: F811
    """Zwei Fahrzeuge in der Gruppe, seit der Teilung weg gewesen; eines ist am Treffpunkt, der Stamm auch."""
    a = auto
    r = await client.post(f"/api/convoys/{a.convoy_id}/teilungen/{a.plan['id']}/teilen", headers=h(a.planer), json={
        "vehicle_ids": [str(a.schluss), str(a.dritter)],
    })
    assert r.status_code == 200, r.text
    async with AsyncSessionLocal() as db:
        await db.execute(update(GeplanteTeilung).where(GeplanteTeilung.gruppe_id == a.gruppe).values(
            gruppe_weg_at=datetime.now(timezone.utc)
        ))
        await db.commit()
    await _position(a.convoy_id, a.spitze, *TREFF)
    await _position(a.gruppe, a.schluss, *TREFF)
    return a


async def test_fuehrt_zusammen_wenn_alle_fuenf_minuten_dort_sind(client, am_treffpunkt):  # noqa: F811
    a, jetzt = am_treffpunkt, datetime.now(timezone.utc)
    # Der Dritte schweigt: Er könnte am Ziel liegen geblieben sein.
    for m in (0, 3, 6):
        assert await automatik(jetzt + timedelta(minutes=m)) == 0
    await _position(a.gruppe, a.dritter, 48.001, 12.501)
    assert await automatik(jetzt) == 0
    assert await automatik(jetzt + timedelta(minutes=4)) == 0
    assert await automatik(jetzt + timedelta(minutes=5)) == 1
    async with AsyncSessionLocal() as db:
        assert (await db.get(Convoy, a.gruppe)).status == "completed"
        assert await db.scalar(select(func.count()).select_from(ConvoyVehicle).where(
            ConvoyVehicle.convoy_id == a.convoy_id
        )) == 3
    assert await _erreicht(client, a) == ["zusammengefuehrt"]
    r = await client.post(f"/api/convoys/{a.gruppe}/zusammenfuehren/rueckgaengig", headers=h(a.planer))
    assert r.status_code == 200, r.text
    for m in (5, 9):
        assert await automatik(jetzt + timedelta(minutes=m)) == 0
    assert (await _plan(a)).zusammengefuehrt_at is None


async def test_wer_kurz_wegfaehrt_beginnt_von_vorn(client, am_treffpunkt):  # noqa: F811
    a, jetzt = am_treffpunkt, datetime.now(timezone.utc)
    await _position(a.gruppe, a.dritter, *TREFF)
    assert await automatik(jetzt) == 0
    await _position(a.gruppe, a.dritter, 48.0, 12.4)
    assert await automatik(jetzt + timedelta(minutes=4)) == 0
    await _position(a.gruppe, a.dritter, *TREFF)
    assert await automatik(jetzt + timedelta(minutes=6)) == 0


async def test_nachzuegler_am_gemeinsamen_hafen_zaehlt_nicht_als_weg(client, auto):  # noqa: F811
    """Treffpunkt = Teilungspunkt: Wer den Hafen erst noch erreicht, war nicht am Ziel der Gruppe."""
    a = auto
    async with AsyncSessionLocal() as db:
        ort = await db.scalar(select(Waypoint.location).where(Waypoint.id == a.wps[1]))
        await db.execute(update(Waypoint).where(Waypoint.id == a.wps[2]).values(location=ort))
        await db.commit()
    await _teilen(client, a)
    await _position(a.gruppe, a.schluss, 48.0, 11.4)  # 7 km davor, auf der Route des Stamms
    await teilung_punkte.durchlauf()
    assert (await _plan(a)).gruppe_weg_at is None
    await _position(a.gruppe, a.schluss, *ABGEBOGEN)
    await teilung_punkte.durchlauf()
    assert (await _plan(a)).gruppe_weg_at


async def test_abgeschaltet_vergisst_sie_was_sie_sah(client, am_treffpunkt):  # noqa: F811
    a, jetzt = am_treffpunkt, datetime.now(timezone.utc)
    await _position(a.gruppe, a.dritter, *TREFF)
    await automatik(jetzt)
    await teilung_punkte._aufraeumen()
    assert (await _plan(a)).treffpunkt_alle_seit
    async with AsyncSessionLocal() as db:
        await db.execute(update(Convoy).where(Convoy.id == a.convoy_id).values(auto_teilen=False))
        await db.commit()
    await teilung_punkte._aufraeumen()
    assert (await _plan(a)).treffpunkt_alle_seit is None


# ── Rückgängig ────────────────────────────────────────────────────────────


async def test_rueckgaengig_stellt_alles_wieder_her(client, auto):  # noqa: F811
    a = auto
    async with AsyncSessionLocal() as db:
        await db.execute(update(Convoy).where(Convoy.id == a.convoy_id).values(fahrt_aufzeichnen=True))
        db.add(FahrtPunkt(
            convoy_id=a.convoy_id, vehicle_id=a.schluss, fahrzeug_name="x", lat=48, lon=11,
            recorded_at=datetime.now(timezone.utc) - timedelta(hours=1),
        ))
        await db.commit()
    # Der Zeitplan der Testlage ist geleert; einmal nachgezogen steht er wie im Betrieb.
    r = await client.put(f"/api/convoys/{a.convoy_id}", headers=h(a.planer), json={"start_time": "2026-12-28T07:01:00"})
    assert r.status_code == 200, r.text
    vorher = await _bild(a)
    await _position(a.convoy_id, a.schluss, *ABGEBOGEN)
    await automatik()
    await _position(a.convoy_id, a.schluss, 48.22, 11.5)
    assert await automatik() == 1
    assert await _bild(a) != vorher
    r = await _zurueck(client, a)
    assert r.status_code == 200 and r.json()["konvoi"]["id"] == str(a.convoy_id), r.text
    assert await _bild(a) == vorher
    async with AsyncSessionLocal() as db:
        for t in (VehiclePosition, VehiclePositionTrail, FahrtPunkt, FahrtPlan):
            assert not list(await db.scalars(select(t).where(t.convoy_id == a.gruppe))), t.__name__
        assert await db.scalar(select(VehiclePosition.convoy_id).where(
            VehiclePosition.vehicle_id == a.schluss
        )) == a.convoy_id
    # Derselbe Punkt löst nicht noch einmal aus, von Hand geht es weiter.
    for i in range(3):
        await _position(a.convoy_id, a.schluss, 48.24 + i / 100, 11.5)
        assert await automatik() == 0
    await _teilen(client, a)
    assert (await _plan(a)).geteilt_at


async def test_rueckgaengig_geht_nur_solange_nichts_geaendert_ist(client, auto):  # noqa: F811
    a = auto
    r = await _zurueck(client, a)
    assert r.status_code == 409 and "nicht geteilt" in r.json()["detail"]
    await _teilen(client, a)
    async with AsyncSessionLocal() as db:
        wp = await db.scalar(select(Waypoint.id).where(Waypoint.convoy_id == a.gruppe).limit(1))
    url = f"/api/convoys/{a.gruppe}/waypoints/{wp}"
    r = await client.put(url, headers=h(a.planer), json={"hold_duration_min": 77})
    assert r.status_code == 200, r.text
    r = await _zurueck(client, a)
    assert r.status_code == 409 and "inzwischen geändert" in r.json()["detail"]
    async with AsyncSessionLocal() as db:
        await db.execute(update(GeplanteTeilung).where(GeplanteTeilung.gruppe_id == a.gruppe).values(
            geteilt_at=datetime.now(timezone.utc) - timedelta(minutes=61)
        ))
        await db.commit()
    r = await _zurueck(client, a)
    assert r.status_code == 409 and "eine Stunde" in r.json()["detail"]
    await teilung_punkte._aufraeumen()
    assert (await _plan(a)).vorher is None


@pytest.mark.parametrize("was,grund", [("ueberfahrten", "Überfahrten"), ("status", "abgeschlossen")])
async def test_rueckgaengig_verwirft_nichts_still(client, auto, was, grund):  # noqa: F811
    a = auto
    await _teilen(client, a)
    async with AsyncSessionLocal() as db:
        wert = "completed" if was == "status" else [{"schiff": "Adria"}]
        await db.execute(update(Convoy).where(Convoy.id == a.gruppe).values(**{was: wert}))
        await db.commit()
    r = await _zurueck(client, a)
    assert r.status_code == 409 and grund in r.json()["detail"]


async def test_teilweise_zurueck_bietet_kein_rueckgaengig_der_teilung(client, am_treffpunkt):  # noqa: F811
    a = am_treffpunkt
    r = await client.post(f"/api/convoys/{a.gruppe}/zusammenfuehren", headers=h(a.planer), json={
        "vehicle_ids": [str(a.schluss)],
    })
    assert r.status_code == 200, r.text
    [t] = (await client.get(f"/api/convoys/{a.convoy_id}/teilungen", headers=h(a.planer))).json()
    assert t["ruecknehmbar_bis"] is None


async def test_rueckgaengig_nicht_mit_fotos_und_nicht_fuer_beobachter(client, auto):  # noqa: F811
    a = auto
    seite = await seite_anlegen(client, a)
    async with AsyncSessionLocal() as db:
        db.add(PublicTrackerConvoy(tracker_id=uuid.UUID(seite["id"]), convoy_id=a.gruppe, display_name="Ost", position=5))
        await db.commit()
    await _teilen(client, a)
    r = await client.post(
        f"/api/convoys/{a.convoy_id}/teilungen/{a.plan['id']}/rueckgaengig", headers=h(a.beobachter)
    )
    assert r.status_code == 403
    async with AsyncSessionLocal() as db:
        db.add(PublicTrackerPost(
            public_id=secrets.token_urlsafe(16), tracker_id=uuid.UUID(seite["id"]), convoy_id=a.gruppe, quelle="foto_link", status="wartet",
            taken_at=datetime.now(timezone.utc),
        ))
        await db.commit()
    r = await _zurueck(client, a)
    assert r.status_code == 409 and "Fotos" in r.json()["detail"]


async def test_schalter_kommt_mit_der_teilung_und_am_konvoi(client, geplant):  # noqa: F811
    a, url = geplant, f"/api/convoys/{geplant.convoy_id}"
    r = await client.put(f"{url}/teilungen/{a.plan['id']}", headers=h(a.planer), json={
        "name": "Ost", "fahrzeuge": [str(a.schluss)], "ziel": a.plan["ziel"], "treffpunkt": str(a.wps[2]),
        "auto_teilen": True,
    })
    assert r.status_code == 200, r.text
    assert (await client.get(url, headers=h(a.planer))).json()["auto_teilen"] is True
    r = await client.put(url, headers=h(a.planer), json={"auto_teilen": False})
    assert r.status_code == 200 and r.json()["auto_teilen"] is False


async def test_fahrer_link_folgt_hin_und_zurueck(client, auto, verband):  # noqa: F811
    """Der Link nennt den Stamm; nach „Rückgängig“ wird wieder dort geschrieben und gehört."""
    a = auto
    async with _offen(a) as ws:
        await ws.sagen(_belegen(a.schluss))
        await _teilen(client, a)
        await ws.sagen(_pos(a.schluss))
        assert ws.raum == a.gruppe
        ws.sent.clear()
        assert (await _zurueck(client, a)).status_code == 200
        assert "gruppen_geaendert" in ws.typen()
        await ws.sagen(_pos(a.schluss))
        assert ws.raum == a.convoy_id
    async with AsyncSessionLocal() as db:
        assert list(await db.scalars(select(VehiclePosition.convoy_id).where(
            VehiclePosition.vehicle_id == a.schluss
        ))) == [a.convoy_id]
