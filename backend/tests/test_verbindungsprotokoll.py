"""Verbindungsprotokoll: Regeln, der Fahrer-Link-Kanal, die Abfrage und die Löschfrist."""

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import WebSocketDisconnect
from sqlalchemy import delete, select, update

from app.api.routes import track as track_module
from app.config import settings
from app.database import AsyncSessionLocal
from app.models.convoy import Convoy
from app.models.share_link import ConvoyShareLink
from app.models.vehicle_position import VehiclePosition
from app.models.verbindungsprotokoll import VerbindungsEreignis
from app.services import belegung as belegung_modul
from app.services import rate_limit, retention
from app.services import verbindungsprotokoll as vp
from app.services.belegung import Belegungen
from tests.aktionsseite_fixtures import aktion, client, h, reset_db_engine  # noqa: F401
from tests.test_fahrtaufzeichnung_api import rollen  # noqa: F401

JETZT = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)
HANDY = "app-geraet-0001"
ZWEITES = "app-geraet-0002"
UNFERTIG = {"id": "e1", "art": "hinten", "alter_ms": 0}


# ── Regeln ───────────────────────────────────────────────────────────────────

def test_ein_ereignis_traegt_seine_zeit_vom_telefon():
    e = vp.ereignis_lesen({"id": "e1", "art": "ortung_stumm", "dauer_s": 420, "alter_ms": 60_000}, JETZT)
    assert e == {
        "art": "ortung_stumm", "grund": None, "dauer_s": 420, "ereignis_id": "e1",
        "zeit": JETZT - timedelta(minutes=1),
    }


@pytest.mark.parametrize("roh", [
    None, "hinten", {}, {**UNFERTIG, "art": "luecke"}, {**UNFERTIG, "art": ["hinten"]},
    {**UNFERTIG, "grund": "48.1,11.5"}, {**UNFERTIG, "art": "hindernis"},
    {**UNFERTIG, "art": "hindernis", "grund": {"a": 1}}, {**UNFERTIG, "id": "x" * 33},
    {**UNFERTIG, "id": None}, {**UNFERTIG, "alter_ms": -1}, {**UNFERTIG, "alter_ms": 86_400_001},
])
def test_unbekanntes_kommt_nicht_hinein(roh):
    """Auch kein Freitext: Darin könnte ein Ort stehen. Arten des Servers darf die App nicht vortäuschen."""
    assert vp.ereignis_lesen(roh, JETZT) is None


@pytest.mark.parametrize("code,grund", [
    (1000, "geschlossen"), (1001, "geschlossen"), (1005, "geschlossen"),
    (1006, "abgerissen"), (1011, "abgerissen"), (None, "abgerissen"), (1012, "neustart"),
])
def test_trennungsgrund(code, grund):
    assert vp.trennungsgrund(code) == grund


def test_das_geraet_laesst_sich_ueber_konvois_nicht_verfolgen():
    a, b = str(uuid.uuid4()), str(uuid.uuid4())
    assert vp.geraet_hash(a, HANDY) == vp.geraet_hash(a, HANDY) != vp.geraet_hash(b, HANDY)
    assert vp.geraet_hash(a, None) is None


# ── Am Kanal ─────────────────────────────────────────────────────────────────

class Verbindung:
    """Liefert Frames (oder ruft Funktionen dazwischen auf) und trennt dann mit ``code``."""

    def __init__(self, frames, code=1006):
        self.frames, self.code, self.empfangen = list(frames), code, []

    async def accept(self): ...
    async def close(self, code=1000): ...

    async def send_json(self, data):
        self.empfangen.append(data)

    async def receive_json(self):
        while self.frames:
            f = self.frames.pop(0)
            if not callable(f):
                return f
            await f()
        raise WebSocketDisconnect(self.code)


class _Sitzung:
    abfragen = 0

    async def execute(self, _):
        self.abfragen += 1
        return SimpleNamespace(first=lambda: None)


@pytest.fixture
async def fahrt(rollen, monkeypatch):  # noqa: F811
    monkeypatch.setattr(belegung_modul, "belegungen", Belegungen())
    rollen.vehicle_id = rollen.spitze
    rollen.fahrer_slug = f"v{uuid.uuid4().hex[:7]}"
    async with AsyncSessionLocal() as db:
        convoy = await db.get(Convoy, rollen.convoy_id)
        db.add(ConvoyShareLink(
            convoy_id=convoy.id, slug=rollen.fahrer_slug, scope="driver", created_by_id=convoy.owner_id
        ))
        await db.commit()
    yield rollen
    async with AsyncSessionLocal() as db:
        await db.execute(delete(ConvoyShareLink).where(ConvoyShareLink.slug == rollen.fahrer_slug))
        await db.commit()


async def _fahren(fahrt, frames, client=HANDY, code=1006):
    ws = Verbindung(frames, code)
    await track_module.track_ws(fahrt.fahrer_slug, ws, token=None, client=client)
    return ws


def _position(fahrt):
    return {"vehicle_id": str(fahrt.vehicle_id), "lat": 48.1, "lon": 11.5, "speed_kmh": 40}


def _buendel(fahrt, *ereignisse, **mehr):
    return {
        "type": "protokoll", "vehicle_id": str(fahrt.vehicle_id), "app": "iOS 1.4.0",
        "ereignisse": list(ereignisse), **mehr,
    }


async def _aeltern(fahrt, minuten, quelle=None):
    async with AsyncSessionLocal() as db:
        await db.execute(update(VehiclePosition).where(VehiclePosition.convoy_id == fahrt.convoy_id).values(
            recorded_at=datetime.now(timezone.utc) - timedelta(minutes=minuten), quelle=quelle))
        await db.commit()
    vp._zuletzt.clear()


async def _protokoll(fahrt):
    async with AsyncSessionLocal() as db:
        return list(await db.scalars(
            select(VerbindungsEreignis).where(VerbindungsEreignis.convoy_id == fahrt.convoy_id)
            .order_by(VerbindungsEreignis.zeit)
        ))


async def test_verbunden_und_abgerissen_stehen_einmal_je_verbindung(fahrt):
    await _fahren(fahrt, [_position(fahrt), _position(fahrt), _position(fahrt)])
    zeilen = await _protokoll(fahrt)
    assert [(z.art, z.grund) for z in zeilen] == [("verbunden", None), ("getrennt", "abgerissen")]
    assert all(z.vehicle_id == fahrt.vehicle_id and z.app is None and z.geraet for z in zeilen)


async def test_ohne_fahrzeug_wird_nichts_gespeichert(fahrt):
    await _fahren(fahrt, [{"type": "ping"}])
    assert await _protokoll(fahrt) == []


async def test_nach_dem_abgeben_gehoert_die_trennung_zu_keinem_fahrzeug(fahrt):
    v = str(fahrt.vehicle_id)
    await _fahren(fahrt, [{"type": "belegen", "vehicle_id": v}, {"type": "freigeben", "vehicle_id": v}])
    assert [z.art for z in await _protokoll(fahrt)] == ["verbunden"]


async def test_luecke_bei_stehender_verbindung(fahrt, monkeypatch):
    """Der gesuchte Fall: Kanal offen, aber das Telefon ortet nicht."""
    seit = datetime.now(timezone.utc) - timedelta(hours=1)
    await _fahren(fahrt, [_position(fahrt)])
    await _aeltern(fahrt, 7)
    await track_module._ingest_driver_position(fahrt.convoy_id, _position(fahrt), None, True, HANDY, seit)
    luecke = (await _protokoll(fahrt))[-1]
    assert (luecke.art, luecke.grund) == ("luecke", "verbunden")
    assert 418 <= luecke.dauer_s <= 425


async def test_waehrend_der_fahrt_keine_abfrage_mehr_je_position(fahrt):
    v = fahrt.vehicle_id
    vp._zuletzt.clear()
    await vp.letzte_position(sitzung := _Sitzung(), fahrt.convoy_id, v)
    await vp.letzte_position(sitzung, fahrt.convoy_id, v)
    assert sitzung.abfragen == 1
    schluessel, zeit = next(iter(vp._zuletzt.items()))
    vp._zuletzt[schluessel] = zeit - vp.LUECKE_S
    await vp.letzte_position(sitzung, fahrt.convoy_id, v)
    assert sitzung.abfragen == 2


async def test_luecke_ohne_verbindung(fahrt):
    await _fahren(fahrt, [_position(fahrt)])
    await _aeltern(fahrt, 7)
    await _fahren(fahrt, [_position(fahrt)])
    assert [z.grund for z in await _protokoll(fahrt) if z.art == "luecke"] == ["getrennt"]


async def test_luecke_nach_dem_tracker(fahrt):
    await _fahren(fahrt, [_position(fahrt)])
    await _aeltern(fahrt, 6, quelle="tracker")
    await _fahren(fahrt, [_position(fahrt)])
    assert [z.grund for z in await _protokoll(fahrt) if z.art == "luecke"] == ["tracker"]


@pytest.mark.parametrize("minuten", [2, 25 * 60])
async def test_kurz_oder_gestern_ist_keine_luecke(fahrt, minuten):
    await _fahren(fahrt, [_position(fahrt)])
    await _aeltern(fahrt, minuten)
    await _fahren(fahrt, [_position(fahrt)])
    assert not [z for z in await _protokoll(fahrt) if z.art == "luecke"]


async def test_beendet_ist_keine_luecke(fahrt):
    await _fahren(fahrt, [_position(fahrt)])
    await _aeltern(fahrt, 30)
    await _fahren(fahrt, [_buendel(fahrt, {"id": "e1", "art": "ende", "alter_ms": 29 * 60_000}), _position(fahrt)])
    assert not [z for z in await _protokoll(fahrt) if z.art == "luecke"]


async def test_buendel_der_app_zaehlt_einmal_und_wird_bestaetigt(fahrt):
    b = _buendel(
        fahrt, {"id": "e1", "art": "ortung_stumm", "dauer_s": 300, "alter_ms": 1000},
        {"id": "e2", "art": "erfunden", "alter_ms": 0},
    )
    ws = await _fahren(fahrt, [b])
    # Auch das Unbrauchbare ist erledigt, sonst schickte die App es ewig.
    assert {"type": "protokoll_ok", "ids": ["e1", "e2"]} in ws.empfangen
    assert "protokoll" in next(f for f in ws.empfangen if f["type"] == "hello")["features"]
    await _fahren(fahrt, [b])
    zeilen = await _protokoll(fahrt)
    assert [(z.art, z.dauer_s, z.app) for z in zeilen] == [("ortung_stumm", 300, "iOS 1.4.0")]


async def test_ein_buendel_belegt_das_fahrzeug_nicht_und_gilt_nicht_fuer_ein_fremdes(fahrt):
    await _fahren(fahrt, [_buendel(fahrt, UNFERTIG)])
    assert belegung_modul.belegungen.belegte(str(fahrt.convoy_id)) == []
    await _fahren(fahrt, [{"type": "belegen", "vehicle_id": str(fahrt.vehicle_id)}])
    ws = await _fahren(fahrt, [_buendel(fahrt, {**UNFERTIG, "id": "e9"})], client=ZWEITES)
    assert {"type": "protokoll_ok", "ids": ["e9"]} in ws.empfangen
    assert [z.ereignis_id for z in await _protokoll(fahrt) if z.app] == ["e1"]


async def test_scheitert_das_schreiben_bleibt_die_position(fahrt, monkeypatch):
    def kaputt():
        raise RuntimeError("Datenbank weg")

    monkeypatch.setattr(vp, "AsyncSessionLocal", kaputt)
    ws = await _fahren(fahrt, [_position(fahrt)])
    assert await _protokoll(fahrt) == []
    async with AsyncSessionLocal() as db:
        assert await db.scalar(
            select(VehiclePosition.lat).where(VehiclePosition.convoy_id == fahrt.convoy_id)) == 48.1
    assert ws.empfangen


async def test_ein_link_fuellt_die_datenbank_nicht(fahrt, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(vp, "JE_STUNDE", 3)
    rate_limit.reset()
    await _fahren(fahrt, [_buendel(fahrt, *[{**UNFERTIG, "id": f"e{i}"} for i in range(20)])])
    assert len(await _protokoll(fahrt)) == 3


# ── Abfrage und Frist ────────────────────────────────────────────────────────

async def test_planer_liest_beobachter_nicht(client, fahrt):  # noqa: F811
    await _fahren(fahrt, [_position(fahrt), _buendel(fahrt, {"id": "e1", "art": "vorn", "alter_ms": 0})])
    belegung_modul.belegungen.leeren()
    await _fahren(fahrt, [_position(fahrt)], client=ZWEITES, code=1001)
    pfad = f"/api/convoys/{fahrt.convoy_id}/verbindung"
    r = await client.get(pfad, headers=h(fahrt.planer))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["aufbewahrung_tage"] == 14
    [f] = d["fahrzeuge"]
    assert f["vehicle_id"] == str(fahrt.vehicle_id)
    # Neueste zuerst, Geräte in der Reihenfolge ihres Auftretens.
    assert f["ereignisse"][0]["grund"] == "geschlossen" and f["ereignisse"][0]["geraet"] == 2
    assert f["ereignisse"][-1]["art"] in ("verbunden", "vorn") and f["ereignisse"][-1]["geraet"] == 1
    for verraeterisch in ("48.1", "11.5", HANDY, fahrt.fahrer_slug, "lat"):
        assert verraeterisch not in r.text
    assert (await client.get(pfad, headers=h(fahrt.beobachter))).status_code == 403
    assert (await client.get(pfad)).status_code in (401, 403)


async def test_nach_der_frist_geloescht(fahrt):
    await vp.merken(fahrt.convoy_id, fahrt.vehicle_id, HANDY, "verbunden")
    await vp.merken(fahrt.convoy_id, fahrt.vehicle_id, HANDY, "getrennt", "abgerissen", 5)
    async with AsyncSessionLocal() as db:
        await db.execute(update(VerbindungsEreignis).where(
            VerbindungsEreignis.convoy_id == fahrt.convoy_id, VerbindungsEreignis.art == "verbunden"
        ).values(zeit=datetime.now(timezone.utc) - timedelta(days=15)))
        await db.commit()
        assert await retention.purge_verbindungen(db, 14) >= 1
        await db.commit()
    assert [z.art for z in await _protokoll(fahrt)] == ["getrennt"]
