"""Wiederherstellungspunkte: was in einem Punkt steht, wann ein neuer entsteht, was aufgeräumt wird.

Gegen die echte Datenbank, wie ``test_org_export.py``.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import undefer

from app.api.routes import convoys as convoy_routes
from app.api.routes import vehicles as vehicle_routes
from app.database import AsyncSessionLocal, engine
from app.models.audit_log import AuditLog
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.organization import Organization, UserOrganization
from app.models.route import Route
from app.models.user import User
from app.models.vehicle import Vehicle
from app.models.waypoint import Waypoint
from app.models.wiederherstellungspunkt import Wiederherstellungspunkt
from app.services import org_export, wiederherstellung, wiederherstellung_lauf
from tests.fake_request import fake_request


@pytest.fixture(autouse=True)
async def reset_db_engine():
    await engine.dispose()
    yield
    await engine.dispose()


@pytest.fixture
async def orgs():
    """Org A mit zwei Konvois samt Zubehör, Org B mit einem fremden Konvoi."""
    m = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as db:
        admin = User(email=f"wp-{m}@test.invalid", hashed_password="x", is_active=True)
        fremd = User(email=f"wpf-{m}@test.invalid", hashed_password="x", is_active=True)
        db.add_all([admin, fremd])
        await db.flush()
        org_a = Organization(name=f"A {m}", slug=f"wa-{m}", owner_id=admin.id)
        org_b = Organization(name=f"B {m}", slug=f"wb-{m}", owner_id=fremd.id)
        db.add_all([org_a, org_b])
        await db.flush()
        db.add_all([
            UserOrganization(user_id=admin.id, organization_id=org_a.id, role="admin"),
            UserOrganization(user_id=fremd.id, organization_id=org_b.id, role="admin"),
        ])
        elw = Vehicle(name="ELW", owner_id=admin.id, org_id=org_a.id)
        lf = Vehicle(name="LF", owner_id=admin.id, org_id=org_a.id)
        fremd_fz = Vehicle(name="Fremd", owner_id=fremd.id, org_id=org_b.id)
        k1 = Convoy(name=f"K1 {m}", owner_id=admin.id, organization_id=org_a.id)
        k2 = Convoy(name=f"K2 {m}", owner_id=admin.id, organization_id=org_a.id)
        fremd_k = Convoy(name=f"F {m}", owner_id=fremd.id, organization_id=org_b.id)
        db.add_all([elw, lf, fremd_fz, k1, k2, fremd_k])
        await db.flush()
        db.add_all([
            ConvoyVehicle(convoy_id=k1.id, vehicle_id=elw.id, position=0),
            ConvoyVehicle(convoy_id=k2.id, vehicle_id=lf.id, position=0),
            Waypoint(convoy_id=k1.id, name="BR", order_index=0, location="SRID=4326;POINT(13.4 52.5)"),
            Waypoint(convoy_id=k2.id, name="Ziel", order_index=0, location="SRID=4326;POINT(13.5 52.6)"),
            Route(convoy_id=k1.id, geometry="SRID=4326;LINESTRING(13.4 52.5, 13.5 52.6)"),
        ])
        await db.commit()
        ids = {
            "org_a": org_a.id, "org_b": org_b.id, "admin": admin.id, "fremd": fremd.id,
            "k1": k1.id, "k2": k2.id, "fremd_k": fremd_k.id, "elw": elw.id, "lf": lf.id,
            "fremd_fz": fremd_fz.id,
        }
    yield ids
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Organization).where(Organization.id.in_([ids["org_a"], ids["org_b"]])))
        await db.execute(delete(User).where(User.id.in_([ids["admin"], ids["fremd"]])))
        await db.commit()


async def _anlegen(org_id, anlass="nachts", von=None):
    async with AsyncSessionLocal() as db:
        org = await db.get(Organization, org_id)
        punkt, neu = await wiederherstellung.punkt_anlegen(db, org, anlass=anlass, von=von)
        await db.commit()
        return punkt.id, neu


async def test_punkt_enthaelt_konvois_und_fahrzeuge(orgs):
    punkt_id, neu = await _anlegen(orgs["org_a"])
    assert neu is True
    async with AsyncSessionLocal() as db:
        p = await db.get(Wiederherstellungspunkt, punkt_id, options=[undefer(Wiederherstellungspunkt.daten)])
        stand = wiederherstellung.entpacken(p.daten)
        assert p.anzahl_konvois == 2
        assert p.anzahl_fahrzeuge == 2
        assert p.groesse_bytes == len(p.daten)
        assert len(p.inhalt_sha256) == 64
        assert stand["format"] == wiederherstellung.FORMAT
        assert stand["version"] == wiederherstellung.FORMAT_VERSION
    assert {c["id"] for c in stand["convoys"]} == {str(orgs["k1"]), str(orgs["k2"])}
    assert len(stand["waypoints"]) == 2
    assert len(stand["routes"]) == 1
    assert len(stand["convoy_vehicles"]) == 2
    assert {v["id"] for v in stand["vehicles"]} == {str(orgs["elw"]), str(orgs["lf"])}
    assert stand["waypoints"][0]["location"]["type"] == "Point"


async def test_fremde_org_nicht_im_punkt(orgs):
    punkt_id, _ = await _anlegen(orgs["org_a"])
    async with AsyncSessionLocal() as db:
        stand = wiederherstellung.entpacken((await db.get(Wiederherstellungspunkt, punkt_id, options=[undefer(Wiederherstellungspunkt.daten)])).daten)
    assert str(orgs["fremd_k"]) not in {c["id"] for c in stand["convoys"]}
    assert str(orgs["fremd_fz"]) not in {v["id"] for v in stand["vehicles"]}


async def test_unveraendert_kein_neuer_punkt(orgs):
    erster, neu1 = await _anlegen(orgs["org_a"])
    async with AsyncSessionLocal() as db:
        vorher = (await db.get(Wiederherstellungspunkt, erster)).geprueft_at
    zweiter, neu2 = await _anlegen(orgs["org_a"])
    assert neu1 is True and neu2 is False
    assert zweiter == erster
    async with AsyncSessionLocal() as db:
        n = await db.scalar(
            select(func.count()).select_from(Wiederherstellungspunkt)
            .where(Wiederherstellungspunkt.organization_id == orgs["org_a"])
        )
        nachher = (await db.get(Wiederherstellungspunkt, erster)).geprueft_at
    assert n == 1
    assert nachher > vorher


async def test_geaenderter_stand_neuer_punkt(orgs):
    await _anlegen(orgs["org_a"])
    async with AsyncSessionLocal() as db:
        k = await db.get(Convoy, orgs["k1"])
        k.name = "Umbenannt"
        await db.commit()
    _, neu = await _anlegen(orgs["org_a"])
    assert neu is True


async def test_juengster_punkt_bleibt(orgs):
    jetzt = datetime.now(timezone.utc)
    async with AsyncSessionLocal() as db:
        for tage in (30, 20, 16):
            db.add(Wiederherstellungspunkt(
                organization_id=orgs["org_a"], erstellt_at=jetzt - timedelta(days=tage),
                geprueft_at=jetzt - timedelta(days=tage), anlass="nachts",
                format_version=1, inhalt_sha256=f"{tage:064d}", groesse_bytes=1, daten=b"x",
                anzahl_konvois=0, anzahl_fahrzeuge=0,
            ))
        await db.commit()
    async with AsyncSessionLocal() as db:
        geloescht = await wiederherstellung.alte_loeschen(db, tage=14)
        await db.commit()
    assert geloescht == 2
    async with AsyncSessionLocal() as db:
        rest = (await db.execute(
            select(Wiederherstellungspunkt).where(Wiederherstellungspunkt.organization_id == orgs["org_a"])
        )).scalars().all()
    assert len(rest) == 1
    assert rest[0].inhalt_sha256 == f"{16:064d}"


def test_punkte_nicht_im_export():
    assert "org_wiederherstellungspunkte" in org_export.NICHT_EXPORTIERT


def test_packen_ist_stabil():
    stand = {"format": "x", "b": [1], "a": [2]}
    daten1, h1 = wiederherstellung.packen(stand)
    daten2, h2 = wiederherstellung.packen({"a": [2], "b": [1], "format": "x"})
    assert (daten1, h1) == (daten2, h2)
    assert wiederherstellung.entpacken(daten1) == stand


# ---------------------------------------------------------------------------
# Regeln ohne Datenbank: was fehlt, was zurückkommt
# ---------------------------------------------------------------------------

def _uid() -> uuid.UUID:
    return uuid.uuid4()


class TestRegeln:
    """Reine Dicts, wie sie ``stand_lesen`` liefert (IDs als Text)."""

    def setup_method(self):
        self.admin = _uid()
        self.besitzer = _uid()
        self.k_a, self.k_b = _uid(), _uid()
        self.fz_heute, self.fz_weg = _uid(), _uid()

    def _konvoi(self, kid, name, *, status="planning", parent=None, owner=None):
        return {
            "id": str(kid), "name": name, "status": status,
            "parent_convoy_id": str(parent) if parent else None,
            "owner_id": str(owner or self.besitzer), "organization_id": str(_uid()),
            "start_point": {"type": "Point", "coordinates": [13.4, 52.5]},
            "start_time": "2026-12-01T08:00:00", "share_token": str(_uid()),
        }

    def _fahrzeug(self, fid, name, owner=None):
        return {"id": str(fid), "name": name, "owner_id": str(owner or self.besitzer)}

    def _cv(self, kid, fid, position):
        return {"convoy_id": str(kid), "vehicle_id": str(fid), "position": position,
                "vehicle_status": "planned"}

    def _stand(self, *, convoys, vehicles, convoy_vehicles=(), waypoints=(), routes=()):
        return {
            "format": wiederherstellung.FORMAT, "version": wiederherstellung.FORMAT_VERSION,
            "alembic_rev": None, "convoys": list(convoys), "vehicles": list(vehicles),
            "convoy_vehicles": list(convoy_vehicles), "waypoints": list(waypoints),
            "routes": list(routes),
        }

    def _heute(self, *, konvois=(), fahrzeuge=(), status=None, naechste=None, nutzer=None):
        return wiederherstellung.Heute(
            konvoi_ids=set(konvois),
            fahrzeug_ids=set(fahrzeuge),
            konvoi_status=status or {k: "planning" for k in konvois},
            naechste_position=naechste or {k: 0 for k in konvois},
            nutzer_ids=set(nutzer) if nutzer is not None else {self.besitzer, self.admin},
        )

    def _planen(self, stand, heute, *, konvois=(), fahrzeuge=()):
        return wiederherstellung.planen(
            stand, heute, konvois=set(konvois), fahrzeuge=set(fahrzeuge), admin_id=self.admin,
        )

    def test_fehlend_nur_was_heute_fehlt(self):
        stand = self._stand(
            convoys=[self._konvoi(self.k_a, "A"), self._konvoi(self.k_b, "B")],
            vehicles=[self._fahrzeug(self.fz_heute, "ELW")],
        )
        f = wiederherstellung.fehlend(stand, self._heute(konvois=[self.k_a], fahrzeuge=[self.fz_heute]))
        assert [k["name"] for k in f.konvois] == ["B"]
        assert f.konvois[0]["id"] == str(self.k_b)
        assert f.fahrzeuge == []

    def test_konvoi_kommt_mit_abhaengigen(self):
        fremd = _uid()  # Fahrzeug, das heute fehlt und nicht mitkommt
        stand = self._stand(
            convoys=[self._konvoi(self.k_b, "B")],
            vehicles=[self._fahrzeug(self.fz_heute, "ELW"), self._fahrzeug(fremd, "LF 20")],
            convoy_vehicles=[self._cv(self.k_b, self.fz_heute, 0), self._cv(self.k_b, fremd, 1)],
            waypoints=[{"id": str(_uid()), "convoy_id": str(self.k_b), "name": "BR", "order_index": 0}],
            routes=[{"id": str(_uid()), "convoy_id": str(self.k_b)}],
        )
        heute = self._heute(fahrzeuge=[self.fz_heute])
        f = wiederherstellung.fehlend(stand, heute)
        assert f.konvois[0]["wegpunkte"] == 1
        assert f.konvois[0]["fahrzeuge"] == 2
        plan = self._planen(stand, heute, konvois=[self.k_b])
        assert list(plan.zeilen) == ["convoys", "routes", "waypoints", "vehicles", "convoy_vehicles"]
        assert [z["name"] for z in plan.zeilen["waypoints"]] == ["BR"]
        assert len(plan.zeilen["routes"]) == 1
        assert plan.zeilen["vehicles"] == []
        assert [z["vehicle_id"] for z in plan.zeilen["convoy_vehicles"]] == [str(self.fz_heute)]
        assert any("LF 20" in h and "B" in h for h in plan.hinweise)

    def test_konvoi_und_fahrzeug_zusammen(self):
        stand = self._stand(
            convoys=[self._konvoi(self.k_b, "B")],
            vehicles=[self._fahrzeug(self.fz_weg, "MTW")],
            convoy_vehicles=[self._cv(self.k_b, self.fz_weg, 3)],
        )
        plan = self._planen(stand, self._heute(), konvois=[self.k_b], fahrzeuge=[self.fz_weg])
        assert [z["id"] for z in plan.zeilen["vehicles"]] == [str(self.fz_weg)]
        assert plan.zeilen["convoy_vehicles"] == [self._cv(self.k_b, self.fz_weg, 3)]

    def test_fahrzeug_nur_in_planung_ans_ende(self):
        k1, k2 = _uid(), _uid()
        stand = self._stand(
            convoys=[self._konvoi(k1, "K1"), self._konvoi(k2, "K2", status="running")],
            vehicles=[self._fahrzeug(self.fz_weg, "MTW")],
            convoy_vehicles=[self._cv(k1, self.fz_weg, 2), self._cv(k2, self.fz_weg, 0)],
        )
        heute = self._heute(
            konvois=[k1, k2], status={k1: "planning", k2: "running"}, naechste={k1: 7, k2: 4},
        )
        f = wiederherstellung.fehlend(stand, heute)
        war_in = {w["name"]: w for w in f.fahrzeuge[0]["war_in"]}
        assert war_in["K1"]["wird_eingeplant"] is True
        assert war_in["K1"]["grund"] is None
        assert war_in["K2"]["wird_eingeplant"] is False
        assert war_in["K2"]["grund"] == "Konvoi läuft"

        plan = self._planen(stand, heute, fahrzeuge=[self.fz_weg])
        assert [(z["convoy_id"], z["vehicle_id"], z["position"]) for z in plan.zeilen["convoy_vehicles"]] == [
            (str(k1), str(self.fz_weg), 7)
        ]
        assert any("K2" in h and "nicht wieder eingeplant" in h and "Konvoi läuft" in h
                   for h in plan.hinweise)

    def test_frueherer_konvoi_geloescht(self):
        weg = _uid()
        stand = self._stand(
            convoys=[self._konvoi(weg, "Weg")],
            vehicles=[self._fahrzeug(self.fz_weg, "MTW")],
            convoy_vehicles=[self._cv(weg, self.fz_weg, 0)],
        )
        heute = self._heute()
        f = wiederherstellung.fehlend(stand, heute)
        assert f.fahrzeuge[0]["war_in"] == [
            {"id": str(weg), "name": "Weg", "wird_eingeplant": False, "grund": "Konvoi gelöscht"}
        ]
        plan = self._planen(stand, heute, fahrzeuge=[self.fz_weg])
        assert plan.zeilen["convoy_vehicles"] == []
        assert any("MTW" in h and "„Weg“" in h and "Konvoi gelöscht" in h for h in plan.hinweise)

    def test_wieder_eingeplant_ohne_sonderfunktion(self):
        k1 = _uid()
        stand = self._stand(
            convoys=[self._konvoi(k1, "K1")],
            vehicles=[self._fahrzeug(self.fz_weg, "MTW")],
            convoy_vehicles=[{**self._cv(k1, self.fz_weg, 2), "sonderfunktion": "schließender"}],
        )
        plan = self._planen(stand, self._heute(konvois=[k1], naechste={k1: 4}), fahrzeuge=[self.fz_weg])
        [cv] = plan.zeilen["convoy_vehicles"]
        assert cv["position"] == 4
        assert cv["sonderfunktion"] is None
        assert any("MTW" in h and "„K1“" in h and "Schließender" in h for h in plan.hinweise)

    def test_sonderfunktion_bleibt_mit_konvoi(self):
        stand = self._stand(
            convoys=[self._konvoi(self.k_b, "B")],
            vehicles=[self._fahrzeug(self.fz_weg, "MTW")],
            convoy_vehicles=[{**self._cv(self.k_b, self.fz_weg, 3), "sonderfunktion": "schließender"}],
        )
        plan = self._planen(stand, self._heute(), konvois=[self.k_b], fahrzeuge=[self.fz_weg])
        assert plan.zeilen["convoy_vehicles"][0]["sonderfunktion"] == "schließender"
        assert not any("Schließender" in h for h in plan.hinweise)

    def test_zwei_fahrzeuge_in_denselben_konvoi(self):
        k1, f2 = _uid(), _uid()
        stand = self._stand(
            convoys=[self._konvoi(k1, "K1")],
            vehicles=[self._fahrzeug(self.fz_weg, "MTW"), self._fahrzeug(f2, "GW")],
            convoy_vehicles=[self._cv(k1, self.fz_weg, 0), self._cv(k1, f2, 1)],
        )
        heute = self._heute(konvois=[k1], naechste={k1: 5})
        plan = self._planen(stand, heute, fahrzeuge=[self.fz_weg, f2])
        assert sorted(z["position"] for z in plan.zeilen["convoy_vehicles"]) == [5, 6]

    def test_elternkonvoi_fehlt(self):
        weg = _uid()
        stand = self._stand(
            convoys=[self._konvoi(weg, "Eltern"), self._konvoi(self.k_b, "B", parent=weg)],
            vehicles=[],
        )
        plan = self._planen(stand, self._heute(), konvois=[self.k_b])
        assert plan.zeilen["convoys"][0]["parent_convoy_id"] is None
        assert any("„B“" in h and "„Eltern“" in h and "eigenständig" in h for h in plan.hinweise)

    def test_elternkonvoi_kommt_mit(self):
        eltern = _uid()
        stand = self._stand(
            convoys=[self._konvoi(self.k_b, "B", parent=eltern), self._konvoi(eltern, "Eltern")],
            vehicles=[],
        )
        plan = self._planen(stand, self._heute(), konvois=[self.k_b, eltern])
        assert [z["name"] for z in plan.zeilen["convoys"]] == ["Eltern", "B"]
        assert plan.zeilen["convoys"][1]["parent_convoy_id"] == str(eltern)

    def test_unterkonvois_bleiben(self):
        unter = _uid()
        stand = self._stand(
            convoys=[self._konvoi(self.k_b, "Eltern"), self._konvoi(unter, "Unter", parent=self.k_b)],
            vehicles=[],
        )
        heute = self._heute(konvois=[unter])
        f = wiederherstellung.fehlend(stand, heute)
        assert f.konvois[0]["unterkonvois_heute"] == ["Unter"]
        plan = self._planen(stand, heute, konvois=[self.k_b])
        assert [z["id"] for z in plan.zeilen["convoys"]] == [str(self.k_b)]

    def test_besitzer_weg(self):
        stand = self._stand(
            convoys=[self._konvoi(self.k_b, "B", owner=_uid())],
            vehicles=[self._fahrzeug(self.fz_weg, "MTW", owner=_uid())],
        )
        plan = self._planen(stand, self._heute(), konvois=[self.k_b], fahrzeuge=[self.fz_weg])
        assert plan.zeilen["convoys"][0]["owner_id"] == str(self.admin)
        assert plan.zeilen["vehicles"][0]["owner_id"] == str(self.admin)
        assert any("B" in h and "Besitzer" in h for h in plan.hinweise)
        assert any("MTW" in h and "Besitzer" in h for h in plan.hinweise)

    def test_nicht_mehr_fehlend(self):
        stand = self._stand(convoys=[self._konvoi(self.k_a, "A")], vehicles=[])
        with pytest.raises(wiederherstellung.NichtMehrFehlend) as e:
            self._planen(stand, self._heute(konvois=[self.k_a]), konvois=[self.k_a])
        assert self.k_a in e.value.ids
        with pytest.raises(wiederherstellung.NichtMehrFehlend):
            self._planen(stand, self._heute(), fahrzeuge=[_uid()])  # nicht im Punkt

    def test_schemaabweichung(self):
        daten = self._konvoi(self.k_b, "B")
        del daten["name"]
        daten["alte_spalte"] = 1
        z = wiederherstellung.zeile_zurueck(Convoy, daten)
        assert "alte_spalte" not in z and "name" not in z
        assert z["id"] == self.k_b
        assert z["start_time"] == datetime(2026, 12, 1, 8, 0)

    def test_typen_zurueck(self):
        z = wiederherstellung.zeile_zurueck(ConvoyVehicle, {
            "convoy_id": str(self.k_a), "vehicle_id": str(self.fz_weg), "position": 2,
            "status_changed_at": "2026-12-01T08:00:00+00:00", "betriebsstoff_verbrauch": 31.5,
            "status_level": None,
        })
        assert z["vehicle_id"] == self.fz_weg
        assert z["status_changed_at"] == datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
        assert z["status_level"] is None
        r = wiederherstellung.zeile_zurueck(Route, {"kanalwechsel": [{"a": 1}], "bruecken": None})
        assert r["kanalwechsel"] == [{"a": 1}] and r["bruecken"] is None

    def test_geometrie_hin_und_zurueck(self):
        from fastapi.encoders import jsonable_encoder
        from geoalchemy2.elements import WKTElement
        from geoalchemy2.shape import to_shape

        route = Route(id=_uid(), convoy_id=self.k_a,
                      geometry=WKTElement("LINESTRING(13.4 52.5, 13.5 52.6)", srid=4326))
        # WKTElement → WKB wie aus der Datenbank
        from geoalchemy2.shape import from_shape
        route.geometry = from_shape(to_shape(route.geometry), srid=4326)
        daten = jsonable_encoder(org_export.zeile(route))
        z = wiederherstellung.zeile_zurueck(Route, daten)
        assert to_shape(z["geometry"]).equals(to_shape(route.geometry))
        assert z["geometry"].srid == 4326

    def test_fremdes_format(self):
        with pytest.raises(ValueError):
            wiederherstellung.format_pruefen({"format": "x", "version": 1})
        with pytest.raises(ValueError):
            wiederherstellung.format_pruefen({"format": wiederherstellung.FORMAT, "version": 2})
        wiederherstellung.format_pruefen({"format": wiederherstellung.FORMAT, "version": 1})


# ---------------------------------------------------------------------------
# Durch die Datenbank: löschen wie die App, zurückholen, vergleichen
# ---------------------------------------------------------------------------

async def _konvoi_loeschen(ids, konvoi_id):
    async with AsyncSessionLocal() as db:
        user = await db.get(User, ids["admin"])
        org = await db.get(Organization, ids["org_a"])
        await convoy_routes.delete_convoy(konvoi_id, fake_request("DELETE"), (user, org, "admin"), db)


async def _fahrzeug_loeschen(ids, fahrzeug_id):
    async with AsyncSessionLocal() as db:
        user = await db.get(User, ids["admin"])
        org = await db.get(Organization, ids["org_a"])
        await vehicle_routes.delete_vehicle(fahrzeug_id, (user, org, "admin"), db)


async def _wiederherstellen(ids, punkt_id, *, konvois=(), fahrzeuge=()):
    async with AsyncSessionLocal() as db:
        user = await db.get(User, ids["admin"])
        org = await db.get(Organization, ids["org_a"])
        return await wiederherstellung_lauf.wiederherstellen(
            db, org, punkt_id, konvois=set(konvois), fahrzeuge=set(fahrzeuge),
            admin=user, request=fake_request("POST"),
        )


async def _bild(konvoi_id) -> dict:
    """Alles, was zu einem Konvoi gehört, in der Form von ``org_export.zeile``.

    Ohne ``share_token``: den Lese-Link vergibt die Wiederherstellung neu (``_identisch_bis_auf_link``)."""
    async with AsyncSessionLocal() as db:
        konvoi = await db.get(Convoy, konvoi_id)
        if konvoi is None:
            return {}

        async def alle(modell, *sortierung):
            return [org_export.zeile(o) for o in (await db.execute(
                select(modell).where(modell.convoy_id == konvoi_id).order_by(*sortierung)
            )).scalars().all()]

        konvoi_zeile = org_export.zeile(konvoi)
        return {
            "konvoi": {k: v for k, v in konvoi_zeile.items() if k != "share_token"},
            "share_token": konvoi_zeile["share_token"],
            "wegpunkte": await alle(Waypoint, Waypoint.id),
            "route": await alle(Route, Route.id),
            "zuordnungen": await alle(ConvoyVehicle, ConvoyVehicle.vehicle_id),
        }


def _identisch_bis_auf_link(nachher: dict, vorher: dict) -> None:
    """Alles wie vorher, nur der Lese-Link ist neu — der alte wurde mit dem Konvoi widerrufen."""
    assert nachher["share_token"] != vorher["share_token"]
    assert {k: v for k, v in nachher.items() if k != "share_token"} == \
        {k: v for k, v in vorher.items() if k != "share_token"}


class TestDurchDieDatenbank:
    async def test_geloeschter_konvoi_kommt_identisch_zurueck(self, orgs):
        async with AsyncSessionLocal() as db:
            cv = await db.get(ConvoyVehicle, (orgs["k1"], orgs["elw"]))
            cv.sonderfunktion = "spitzenführer"
            cv.staerke_soll_mannschaften = 8
            await db.commit()
        vorher = await _bild(orgs["k1"])
        assert vorher["wegpunkte"] and vorher["route"] and vorher["zuordnungen"]
        punkt_id, _ = await _anlegen(orgs["org_a"])

        await _konvoi_loeschen(orgs, orgs["k1"])
        assert await _bild(orgs["k1"]) == {}

        ergebnis = await _wiederherstellen(orgs, punkt_id, konvois=[orgs["k1"]])
        assert (ergebnis.konvois, ergebnis.fahrzeuge) == (1, 0)
        _identisch_bis_auf_link(await _bild(orgs["k1"]), vorher)

    async def test_bestehendes_unberuehrt(self, orgs):
        punkt_id, _ = await _anlegen(orgs["org_a"])
        async with AsyncSessionLocal() as db:
            (await db.get(Convoy, orgs["k1"])).name = "Neuer Name"
            await db.commit()
        await _konvoi_loeschen(orgs, orgs["k2"])

        await _wiederherstellen(orgs, punkt_id, konvois=[orgs["k2"]])
        async with AsyncSessionLocal() as db:
            assert (await db.get(Convoy, orgs["k1"])).name == "Neuer Name"
            assert (await db.get(Convoy, orgs["k2"])) is not None

    async def test_fahrzeug_zurueck_in_geplanten_konvoi(self, orgs):
        async with AsyncSessionLocal() as db:
            (await db.get(Convoy, orgs["k1"])).status = "running"
            db.add(ConvoyVehicle(convoy_id=orgs["k1"], vehicle_id=orgs["lf"], position=1))
            await db.commit()
        punkt_id, _ = await _anlegen(orgs["org_a"])

        await _fahrzeug_loeschen(orgs, orgs["lf"])
        async with AsyncSessionLocal() as db:
            assert await db.get(Vehicle, orgs["lf"]) is None
            # Nach dem Löschen: ein anderes Fahrzeug weiter hinten in K2
            gw = Vehicle(name="GW", owner_id=orgs["admin"], org_id=orgs["org_a"])
            db.add(gw)
            await db.flush()
            db.add(ConvoyVehicle(convoy_id=orgs["k2"], vehicle_id=gw.id, position=5))
            await db.commit()

        async with AsyncSessionLocal() as db:
            org = await db.get(Organization, orgs["org_a"])
            f = await wiederherstellung_lauf.fehlend_fuer(db, org, punkt_id)
        assert [x["name"] for x in f.fahrzeuge] == ["LF"]
        assert {w["name"].split()[0]: w["wird_eingeplant"] for w in f.fahrzeuge[0]["war_in"]} == {
            "K1": False, "K2": True,
        }

        ergebnis = await _wiederherstellen(orgs, punkt_id, fahrzeuge=[orgs["lf"]])
        assert (ergebnis.konvois, ergebnis.fahrzeuge) == (0, 1)
        assert any("Konvoi läuft" in h for h in ergebnis.hinweise)
        async with AsyncSessionLocal() as db:
            assert (await db.get(Vehicle, orgs["lf"])).name == "LF"
            zuordnungen = (await db.execute(
                select(ConvoyVehicle.convoy_id, ConvoyVehicle.position)
                .where(ConvoyVehicle.vehicle_id == orgs["lf"])
            )).all()
        assert zuordnungen == [(orgs["k2"], 6)]

    async def test_konvoi_und_fahrzeug_zusammen(self, orgs):
        punkt_id, _ = await _anlegen(orgs["org_a"])
        vorher = await _bild(orgs["k1"])
        await _fahrzeug_loeschen(orgs, orgs["elw"])
        await _konvoi_loeschen(orgs, orgs["k1"])

        await _wiederherstellen(orgs, punkt_id, konvois=[orgs["k1"]], fahrzeuge=[orgs["elw"]])
        _identisch_bis_auf_link(await _bild(orgs["k1"]), vorher)

    async def test_doppelt_wiederherstellen(self, orgs):
        punkt_id, _ = await _anlegen(orgs["org_a"])
        await _konvoi_loeschen(orgs, orgs["k2"])
        await _wiederherstellen(orgs, punkt_id, konvois=[orgs["k2"]])
        with pytest.raises(wiederherstellung.NichtMehrFehlend) as e:
            await _wiederherstellen(orgs, punkt_id, konvois=[orgs["k2"]])
        assert e.value.ids == {orgs["k2"]}

    async def test_eindeutigkeit_verletzt_heisst_nicht_mehr_fehlend(self, orgs, monkeypatch):
        """Hat ein zweiter Lauf die Zeile schon geschrieben, scheitert das Einfügen am
        Primärschlüssel — das ist kein 500, sondern „nicht mehr fehlend“, und nichts bleibt halb."""
        punkt_id, _ = await _anlegen(orgs["org_a"])
        await _konvoi_loeschen(orgs, orgs["k2"])
        echt = wiederherstellung_lauf.heute_lesen

        aufrufe = []

        async def veraltet(db, org_id, **kw):
            heute = await echt(db, org_id, **kw)
            if not aufrufe:  # nur der erste Blick ist veraltet: K1 „fehlt“ scheinbar
                heute.konvoi_ids.discard(orgs["k1"])
            aufrufe.append(1)
            return heute

        monkeypatch.setattr(wiederherstellung_lauf, "heute_lesen", veraltet)
        with pytest.raises(wiederherstellung.NichtMehrFehlend) as e:
            await _wiederherstellen(orgs, punkt_id, konvois=[orgs["k2"], orgs["k1"]])
        assert isinstance(e.value.__cause__, IntegrityError)
        assert e.value.ids == {orgs["k1"]}
        async with AsyncSessionLocal() as db:
            assert await db.get(Convoy, orgs["k2"]) is None  # eine Transaktion: nichts kam zurück

    async def test_anderer_integritaetsfehler_ist_kein_nicht_mehr_fehlend(self, orgs):
        punkt_id, _ = await _anlegen(orgs["org_a"])
        await _konvoi_loeschen(orgs, orgs["k2"])
        # Punkt von „vor einer Migration“, der eine heute verpflichtende Spalte ohne Standard nicht kennt.
        async with AsyncSessionLocal() as db:
            p = await db.get(Wiederherstellungspunkt, punkt_id, options=[undefer(Wiederherstellungspunkt.daten)])
            stand = wiederherstellung.entpacken(p.daten)
            for k in stand["convoys"]:
                del k["name"]
            p.daten, _ = wiederherstellung.packen(stand)
            await db.commit()
        with pytest.raises(ValueError) as e:
            await _wiederherstellen(orgs, punkt_id, konvois=[orgs["k2"]])
        assert not isinstance(e.value, wiederherstellung.NichtMehrFehlend)
        assert isinstance(e.value.__cause__, IntegrityError)
        async with AsyncSessionLocal() as db:
            assert await db.get(Convoy, orgs["k2"]) is None

    async def test_fremder_punkt(self, orgs):
        punkt_b, _ = await _anlegen(orgs["org_b"])
        async with AsyncSessionLocal() as db:
            org = await db.get(Organization, orgs["org_a"])
            with pytest.raises(LookupError):
                await wiederherstellung_lauf.fehlend_fuer(db, org, punkt_b)
            with pytest.raises(LookupError):
                await wiederherstellung_lauf.fehlend_fuer(db, org, uuid.uuid4())
        with pytest.raises(LookupError):
            await _wiederherstellen(orgs, punkt_b, konvois=[orgs["fremd_k"]])

    async def test_audit(self, orgs):
        punkt_id, _ = await _anlegen(orgs["org_a"])
        await _konvoi_loeschen(orgs, orgs["k2"])
        await _fahrzeug_loeschen(orgs, orgs["elw"])
        await _wiederherstellen(orgs, punkt_id, konvois=[orgs["k2"]], fahrzeuge=[orgs["elw"]])
        async with AsyncSessionLocal() as db:
            eintraege = (await db.execute(
                select(AuditLog).where(AuditLog.org_id == orgs["org_a"],
                                       AuditLog.action == "org.wiederhergestellt")
            )).scalars().all()
        assert len(eintraege) == 1
        e = eintraege[0]
        assert e.actor_id == orgs["admin"]
        assert e.target_type == "organization" and e.target_id == str(orgs["org_a"])
        assert e.detail["punkt_id"] == str(punkt_id)
        assert e.detail["konvois"] == [str(orgs["k2"])]
        assert e.detail["fahrzeuge"] == [str(orgs["elw"])]
        assert wiederherstellung_lauf.audit.ORG_PUNKT_ANGELEGT == "org.wiederherstellungspunkt_angelegt"


# ── Kartengebiet: geprüft, nicht abgewiesen ──────────────────────────────


def _gebiet_quadrat():
    """Ein Gebiet 10–11° O, 50–51° N, ohne Datenbank und Netz."""
    from shapely.geometry import box

    from app.services.kartengebiet import Gebiet

    return Gebiet(pfade=("europe/testland",), namen=("Testland",), _pruefen=box(10, 50, 11, 51),
                  umriss={}, routing=[])


def _zeilen(start, ziel, *wegpunkte):
    kid = str(uuid.uuid4())
    def punkt(lon_lat):
        return None if lon_lat is None else {"type": "Point", "coordinates": list(lon_lat)}
    return {
        "convoys": [{"id": kid, "name": "K", "start_point": punkt(start), "end_point": punkt(ziel)}],
        "waypoints": [
            {"id": str(uuid.uuid4()), "convoy_id": kid, "name": n, "location": punkt(ll)}
            for n, ll in wegpunkte
        ] + [{"id": str(uuid.uuid4()), "convoy_id": str(uuid.uuid4()), "name": "fremd",
              "location": punkt((30, 30))}],
        "routes": [], "vehicles": [], "convoy_vehicles": [],
    }


def test_gebiet_innen_kein_hinweis():
    from app.services.wiederherstellung_lauf import gebiet_hinweise

    zeilen = _zeilen((10.5, 50.5), (10.2, 50.2), ("Halt", (10.7, 50.7)))
    assert gebiet_hinweise(_gebiet_quadrat(), zeilen) == []


def test_gebiet_aussen_nennt_punkte_des_konvois():
    from app.services.wiederherstellung_lauf import gebiet_hinweise

    zeilen = _zeilen((10.5, 50.5), (20.0, 50.0), ("Brenner", (11.5, 47.0)), ("Halt", (10.7, 50.7)))
    hinweise = gebiet_hinweise(_gebiet_quadrat(), zeilen)
    assert len(hinweise) == 1
    assert "Konvoi „K“" in hinweise[0]
    assert "Ziel" in hinweise[0] and "Wegpunkt „Brenner“" in hinweise[0]
    # Was innen liegt und was zu einem anderen Konvoi gehört, wird nicht genannt.
    assert "Startpunkt" not in hinweise[0] and "„Halt“" not in hinweise[0] and "fremd" not in hinweise[0]
    assert "Testland" in hinweise[0]


def test_gebiet_ohne_punkte_kein_hinweis():
    from app.services.wiederherstellung_lauf import gebiet_hinweise

    assert gebiet_hinweise(_gebiet_quadrat(), _zeilen(None, None)) == []
