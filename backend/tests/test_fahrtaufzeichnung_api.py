"""Fahrtaufzeichnung, Schema und Schalter am Konvoi (Task 1)."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select

from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.user import User
from app.models.organization import UserOrganization
from tests.aktionsseite_fixtures import _token, aktion, client, h, reset_db_engine  # noqa: F401


@pytest.fixture
async def rollen(aktion):
    """Planer und Beobachter in der Organisation des Konvois."""
    marker = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as db:
        planer = User(email=f"fa-pl-{marker}@test.invalid", hashed_password="x")
        beob = User(email=f"fa-be-{marker}@test.invalid", hashed_password="x")
        db.add_all([planer, beob])
        await db.flush()
        db.add_all([
            UserOrganization(user_id=planer.id, organization_id=aktion.org_id, role="planer"),
            UserOrganization(user_id=beob.id, organization_id=aktion.org_id, role="beobachter"),
        ])
        await db.commit()
        aktion.users.extend([planer.id, beob.id])
        kopf = {"org_id": str(aktion.org_id), "org_slug": "x"}
        aktion.planer = _token(planer.id, planer.token_version, role="planer", **kopf)
        aktion.beobachter = _token(beob.id, beob.token_version, role="beobachter", **kopf)
    yield aktion
    async with AsyncSessionLocal() as db:
        await db.execute(delete(AuditLog).where(AuditLog.org_id == aktion.org_id))
        await db.commit()


async def _holen(client, aktion):
    r = await client.get(f"/api/convoys/{aktion.convoy_id}", headers=h(aktion.admin))
    assert r.status_code == 200, r.text
    return r.json()


async def _put(client, aktion, token, body):
    return await client.put(f"/api/convoys/{aktion.convoy_id}", json=body, headers=h(token))


async def _audit(org_id, action):
    async with AsyncSessionLocal() as db:
        return (await db.execute(
            select(AuditLog).where(AuditLog.org_id == org_id, AuditLog.action == action)
        )).scalars().all()


async def test_schalter_standard_aus(client, rollen):
    assert (await _holen(client, rollen))["fahrt_aufzeichnen"] is False


async def test_planer_schaltet_ein_mit_audit(client, rollen):
    r = await _put(client, rollen, rollen.planer, {"fahrt_aufzeichnen": True})
    assert r.status_code == 200, r.text
    assert r.json()["fahrt_aufzeichnen"] is True
    assert len(await _audit(rollen.org_id, "convoy.fahrt_aufzeichnen_an")) == 1

    r = await _put(client, rollen, rollen.planer, {"fahrt_aufzeichnen": False})
    assert r.json()["fahrt_aufzeichnen"] is False
    assert len(await _audit(rollen.org_id, "convoy.fahrt_aufzeichnen_aus")) == 1


async def test_unveraenderter_schalter_schreibt_kein_audit(client, rollen):
    await _put(client, rollen, rollen.planer, {"fahrt_aufzeichnen": False})
    assert await _audit(rollen.org_id, "convoy.fahrt_aufzeichnen_aus") == []


async def test_beobachter_darf_nicht_schalten(client, rollen):
    r = await _put(client, rollen, rollen.beobachter, {"fahrt_aufzeichnen": True})
    assert r.status_code == 403
    assert (await _holen(client, rollen))["fahrt_aufzeichnen"] is False


async def _abgeschlossen_at(convoy_id):
    from app.models.convoy import Convoy

    async with AsyncSessionLocal() as db:
        return (await db.execute(
            select(Convoy.abgeschlossen_at).where(Convoy.id == convoy_id)
        )).scalar_one()


async def test_abgeschlossen_at_bei_completed(client, rollen):
    assert await _abgeschlossen_at(rollen.convoy_id) is None
    r = await _put(client, rollen, rollen.planer, {"status": "completed"})
    assert r.status_code == 200, r.text
    t = await _abgeschlossen_at(rollen.convoy_id)
    assert abs(datetime.now(timezone.utc) - t) < timedelta(seconds=30)

    # Ein weiteres Speichern im Status completed verschiebt den Zeitpunkt nicht.
    await _put(client, rollen, rollen.planer, {"name": "Umbenannt"})
    assert await _abgeschlossen_at(rollen.convoy_id) == t

    r = await _put(client, rollen, rollen.planer, {"status": "running"})
    assert r.status_code == 200, r.text
    assert await _abgeschlossen_at(rollen.convoy_id) is None


# ── Task 6: API, Hinweis an Fahrer, Löschfrist ─────────────────────────────

from sqlalchemy import update  # noqa: E402

from app.models.convoy import Convoy  # noqa: E402
from app.models.fahrtaufzeichnung import FahrtPlan, FahrtPunkt  # noqa: E402
from app.models.organization import Organization  # noqa: E402
from app.models.share_link import ConvoyShareLink  # noqa: E402
from app.models.vehicle import Vehicle  # noqa: E402
from app.services import retention  # noqa: E402
from app.services.tracking import tracking_manager  # noqa: E402

_PLAN = {"type": "LineString", "coordinates": [[10.0, 50.0], [10.0, 50.1]]}


async def _daten_anlegen(aktion, *, vor=timedelta(hours=1), mit_plan=True):
    """Zwei Punkte für LKW 1 (Fahrzeug im Pool), ein Plan."""
    t0 = datetime.now(timezone.utc) - vor
    async with AsyncSessionLocal() as db:
        await db.execute(update(Convoy).where(Convoy.id == aktion.convoy_id).values(fahrt_aufzeichnen=True))
        for i, lat in enumerate((50.0, 50.01)):
            db.add(FahrtPunkt(
                convoy_id=aktion.convoy_id, vehicle_id=aktion.spitze, fahrzeug_name="LKW 1",
                fahrzeug_farbe=None, recorded_at=t0 + timedelta(minutes=i), lat=lat, lon=10.0,
            ))
        if mit_plan:
            db.add(FahrtPlan(
                convoy_id=aktion.convoy_id, gueltig_ab=t0, geojson=_PLAN,
                distance_m=11000, duration_s=600, wegpunkte=[],
            ))
        await db.commit()


@pytest.fixture
async def fahrt(rollen):
    yield rollen
    async with AsyncSessionLocal() as db:
        await db.execute(delete(FahrtPunkt).where(FahrtPunkt.convoy_id == rollen.convoy_id))
        await db.execute(delete(FahrtPlan).where(FahrtPlan.convoy_id == rollen.convoy_id))
        await db.commit()


async def test_planer_und_admin_lesen(client, fahrt):
    await _daten_anlegen(fahrt)
    for token in (fahrt.planer, fahrt.admin):
        r = await client.get(f"/api/convoys/{fahrt.convoy_id}/fahrt", headers=h(token))
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["aufzeichnen"] is True
        assert len(j["plaene"]) == 1 and j["plaene"][0]["geojson"]["type"] == "LineString"
        [fz] = j["fahrzeuge"]
        assert fz["vehicle_id"] == str(fahrt.spitze) and fz["name"] == "LKW 1" and fz["farbe"] is None
        assert len(fz["punkte"]) == 2 and fz["punkte"][0][:2] == [10.0, 50.0]
        assert fz["strecke_m"] > 1000


async def test_beobachter_und_fahrer_403(client, fahrt):
    for token in (fahrt.beobachter, fahrt.fahrer):
        assert (await client.get(f"/api/convoys/{fahrt.convoy_id}/fahrt", headers=h(token))).status_code == 403


async def test_ohne_anmeldung_und_mit_linktoken_kein_zugriff(client, fahrt):
    url = f"/api/convoys/{fahrt.convoy_id}/fahrt"
    assert (await client.get(url)).status_code in (401, 403)
    assert (await client.get(url, headers=h("fahrer-link-slug"))).status_code in (401, 403, 404)
    assert (await client.delete(url)).status_code in (401, 403)


async def test_fremde_organisation_404(client, fahrt):
    async with AsyncSessionLocal() as db:
        marker = uuid.uuid4().hex[:8]
        u = User(email=f"fa-fremd-{marker}@test.invalid", hashed_password="x")
        db.add(u)
        await db.flush()
        org = Organization(name=f"Fremd {marker}", slug=f"f{marker[:7]}", owner_id=u.id)
        db.add(org)
        await db.flush()
        db.add(UserOrganization(user_id=u.id, organization_id=org.id, role="admin"))
        await db.commit()
        tok = _token(u.id, u.token_version, org_id=str(org.id), org_slug=org.slug, role="admin")
        uid, oid = u.id, org.id
    try:
        r = await client.get(f"/api/convoys/{fahrt.convoy_id}/fahrt", headers=h(tok))
        assert r.status_code == 404
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(UserOrganization).where(UserOrganization.organization_id == oid))
            await db.execute(delete(Organization).where(Organization.id == oid))
            await db.execute(delete(User).where(User.id == uid))
            await db.commit()


async def test_loeschen_nur_admin_mit_audit(client, fahrt):
    await _daten_anlegen(fahrt)
    url = f"/api/convoys/{fahrt.convoy_id}/fahrt"
    assert (await client.delete(url, headers=h(fahrt.planer))).status_code == 403
    assert (await client.delete(url, headers=h(fahrt.admin))).status_code == 204
    assert len(await _audit(fahrt.org_id, "convoy.fahrt_geloescht")) == 1
    async with AsyncSessionLocal() as db:
        for modell in (FahrtPunkt, FahrtPlan):
            assert (await db.execute(
                select(modell).where(modell.convoy_id == fahrt.convoy_id)
            )).first() is None
    j = (await client.get(url, headers=h(fahrt.admin))).json()
    assert j["fahrzeuge"] == [] and j["plaene"] == []


async def test_loeschen_ohne_aufzeichnung_ohne_audit(client, fahrt):
    url = f"/api/convoys/{fahrt.convoy_id}/fahrt"
    assert (await client.delete(url, headers=h(fahrt.admin))).status_code == 204
    assert await _audit(fahrt.org_id, "convoy.fahrt_geloescht") == []


async def test_fahrt_vorhanden_am_konvoi(client, fahrt):
    """Ob Punkte vorliegen, steht am Konvoi — in Liste, Einzelabruf und nach dem Speichern."""
    assert (await _holen(client, fahrt))["fahrt_vorhanden"] is False
    await _daten_anlegen(fahrt)
    assert (await _holen(client, fahrt))["fahrt_vorhanden"] is True
    liste = (await client.get("/api/convoys/", headers=h(fahrt.admin))).json()
    assert next(k for k in liste if k["id"] == str(fahrt.convoy_id))["fahrt_vorhanden"] is True
    # Auf „Planung" zurückgesetzt und ausgeschaltet: die Punkte bleiben, also auch das Feld.
    r = await _put(client, fahrt, fahrt.admin, {"status": "planning", "fahrt_aufzeichnen": False})
    assert r.json()["fahrt_vorhanden"] is True
    await client.delete(f"/api/convoys/{fahrt.convoy_id}/fahrt", headers=h(fahrt.admin))
    assert (await _holen(client, fahrt))["fahrt_vorhanden"] is False


async def test_geloeschtes_fahrzeug_bleibt_mit_name(client, fahrt):
    await _daten_anlegen(fahrt)
    async with AsyncSessionLocal() as db:
        await db.execute(update(FahrtPunkt).where(FahrtPunkt.convoy_id == fahrt.convoy_id)
                         .values(fahrzeug_farbe="#ff0000"))
        # Wie beim Löschen aus dem Pool nach dem Marsch: erst aus dem Verband, dann das Fahrzeug.
        from app.models.convoy import ConvoyVehicle
        await db.execute(delete(ConvoyVehicle).where(ConvoyVehicle.vehicle_id == fahrt.spitze))
        await db.execute(delete(Vehicle).where(Vehicle.id == fahrt.spitze))
        await db.commit()
    j = (await client.get(f"/api/convoys/{fahrt.convoy_id}/fahrt", headers=h(fahrt.planer))).json()
    [fz] = j["fahrzeuge"]
    assert fz["vehicle_id"] is None and fz["name"] == "LKW 1" and fz["farbe"] == "#ff0000"
    assert len(fz["punkte"]) == 2


async def test_abweichung_in_antwort(client, fahrt):
    """Auswertung läuft beim Abruf: ein Fahrzeug weit neben dem Plan."""
    t0 = datetime.now(timezone.utc) - timedelta(hours=1)
    async with AsyncSessionLocal() as db:
        await db.execute(update(Convoy).where(Convoy.id == fahrt.convoy_id).values(fahrt_aufzeichnen=True))
        db.add(FahrtPlan(convoy_id=fahrt.convoy_id, gueltig_ab=t0, geojson=_PLAN,
                         distance_m=11000, duration_s=600, wegpunkte=[]))
        # Plan entlang lon 10.0; Punkte bei lon 10.05 (~3,5 km daneben), 3 km Weg.
        for i in range(4):
            db.add(FahrtPunkt(convoy_id=fahrt.convoy_id, vehicle_id=fahrt.spitze, fahrzeug_name="LKW 1",
                              recorded_at=t0 + timedelta(minutes=i), lat=50.0 + i * 0.01, lon=10.05))
        await db.commit()
    j = (await client.get(f"/api/convoys/{fahrt.convoy_id}/fahrt", headers=h(fahrt.admin))).json()
    assert len(j["abweichungen"]) == 1
    assert j["abweichungen"][0]["name"] == "LKW 1" and j["abweichungen"][0]["max_abstand_m"] > 3000


async def test_track_public_traegt_schalter(client, fahrt):
    async with AsyncSessionLocal() as db:
        link = ConvoyShareLink(convoy_id=fahrt.convoy_id, slug=f"fa{uuid.uuid4().hex[:8]}",
                               scope="track", created_by_id=fahrt.users[0])
        db.add(link)
        await db.commit()
        slug = link.slug
    try:
        j = (await client.get(f"/api/track/{slug}")).json()
        assert j["fahrt_aufzeichnen"] is False
        await _put(client, fahrt, fahrt.planer, {"fahrt_aufzeichnen": True})
        j = (await client.get(f"/api/track/{slug}")).json()
        assert j["fahrt_aufzeichnen"] is True
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(ConvoyShareLink).where(ConvoyShareLink.slug == slug))
            await db.commit()


class _Ws:
    def __init__(self):
        self.frames = []

    async def accept(self):
        pass

    async def send_json(self, data):
        self.frames.append(data)


async def test_umschalten_sendet_frame_nur_mit_kennung(client, fahrt):
    mit, ohne = _Ws(), _Ws()
    cid = str(fahrt.convoy_id)
    await tracking_manager.connect(cid, mit, mit_kennung=True)
    await tracking_manager.connect(cid, ohne, mit_kennung=False)
    try:
        await _put(client, fahrt, fahrt.planer, {"fahrt_aufzeichnen": True})
        await _put(client, fahrt, fahrt.planer, {"name": "Nur umbenannt"})
        await _put(client, fahrt, fahrt.planer, {"fahrt_aufzeichnen": False})
    finally:
        tracking_manager.disconnect(cid, mit)
        tracking_manager.disconnect(cid, ohne)
    assert mit.frames == [
        {"type": "fahrt_aufzeichnung", "an": True},
        {"type": "fahrt_aufzeichnung", "an": False},
    ]
    assert ohne.frames == []


# ── Anfangsstand beim Verbinden: nach einem Funkloch gilt, was jetzt gespeichert ist ──

import asyncio  # noqa: E402

from fastapi import WebSocketDisconnect  # noqa: E402

from app.api.routes import track as track_module  # noqa: E402

_GERAET = "app-geraet-fahrt01"


class _Kanal:
    """Eine Verbindung zu ``track_ws``: sendet nichts, sammelt, was ankommt, bis ``trennen()``.

    ``halten`` lässt den ersten Aufzeichnungsstand im Sendeaufruf stehen, bis ``loslassen()`` —
    eine Verbindung, die genau im Aufbau hängt. Was ankommt, wird erst beim Zustellen notiert.
    """

    def __init__(self, halten: bool = False):
        self.frames: list[dict] = []
        self._getrennt = asyncio.Event()
        self._halten = halten
        self.haengt = asyncio.Event()
        self._weiter = asyncio.Event()

    async def accept(self):
        pass

    async def close(self, code: int = 1000):
        pass

    async def send_json(self, data):
        if self._halten and data.get("type") == "fahrt_aufzeichnung":
            self._halten = False
            self.haengt.set()
            await self._weiter.wait()
        self.frames.append(data)

    async def receive_json(self):
        await self._getrennt.wait()
        raise WebSocketDisconnect()

    def loslassen(self):
        self._weiter.set()

    def trennen(self):
        self._getrennt.set()

    def staende(self) -> list[bool]:
        return [f["an"] for f in self.frames if f.get("type") == "fahrt_aufzeichnung"]


@pytest.fixture
async def fahrer_link(fahrt):
    async with AsyncSessionLocal() as db:
        link = ConvoyShareLink(convoy_id=fahrt.convoy_id, slug=f"fk{uuid.uuid4().hex[:8]}",
                               scope="driver", created_by_id=fahrt.users[0])
        db.add(link)
        await db.commit()
        slug = link.slug
    yield slug
    async with AsyncSessionLocal() as db:
        await db.execute(delete(ConvoyShareLink).where(ConvoyShareLink.slug == slug))
        await db.commit()


async def _schalter_setzen(convoy_id, an: bool):
    async with AsyncSessionLocal() as db:
        await db.execute(update(Convoy).where(Convoy.id == convoy_id).values(fahrt_aufzeichnen=an))
        await db.commit()


async def _verbinden(slug: str, client: str | None, kanal: "_Kanal | None" = None):
    kanal = kanal or _Kanal()
    task = asyncio.create_task(track_module.track_ws(slug, kanal, token=None, client=client))
    return kanal, task


async def _bis_verbunden(kanal: _Kanal):
    for _ in range(200):
        if any(f.get("type") == "hello" for f in kanal.frames) and kanal.staende():
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"kein Aufzeichnungsstand angekommen: {kanal.frames}")


async def _schliessen(kanal: _Kanal, task: asyncio.Task):
    kanal.loslassen()
    kanal.trennen()
    await asyncio.wait_for(task, timeout=5)


async def test_verbinden_sendet_den_gespeicherten_stand(fahrt, fahrer_link):
    """Die Führung schaltet um, während das Gerät im Funkloch ist: Nach dem Wiederverbinden
    steht der Hinweis, ohne dass die App die Nutzlast neu holt — und verschwindet wieder."""
    await _schalter_setzen(fahrt.convoy_id, True)
    kanal, task = await _verbinden(fahrer_link, _GERAET)
    await _bis_verbunden(kanal)
    await _schliessen(kanal, task)
    assert kanal.staende() == [True]

    # „aus" muss ausdrücklich ankommen, sonst bliebe ein alter Hinweis stehen.
    await _schalter_setzen(fahrt.convoy_id, False)
    kanal, task = await _verbinden(fahrer_link, _GERAET)
    await _bis_verbunden(kanal)
    await _schliessen(kanal, task)
    assert kanal.staende() == [False]
    # Nach dem Gruß: Wer ``hello`` liest, kennt auch den Typ.
    typen = [f["type"] for f in kanal.frames]
    assert typen.index("hello") < typen.index("fahrt_aufzeichnung")


async def test_ohne_kennung_kein_neuer_frame(fahrt, fahrer_link):
    await _schalter_setzen(fahrt.convoy_id, True)
    kanal, task = await _verbinden(fahrer_link, None)
    await asyncio.sleep(0.3)
    await _schliessen(kanal, task)
    assert kanal.frames == []


async def test_umschalten_im_aufbau_der_neuere_stand_gewinnt(client, fahrt, fahrer_link):
    """Die Führung schaltet ein, während das Gerät seinen Anfangsstand (noch „aus") gerade
    zustellt. Der ältere Anfangsstand darf das Live-Update nicht überschreiben: Was zuletzt
    ankommt, ist, was gespeichert ist."""
    kanal, task = await _verbinden(fahrer_link, _GERAET, _Kanal(halten=True))
    try:
        # Der Anfangsstand ist gelesen (aus) und hängt im Senden.
        await asyncio.wait_for(kanal.haengt.wait(), timeout=5)
        umschalten = asyncio.create_task(
            _put(client, fahrt, fahrt.planer, {"fahrt_aufzeichnen": True})
        )
        # Dem Umschalten Zeit geben, bis zum Commit und an die Sperre zu kommen.
        await asyncio.sleep(0.5)
        kanal.loslassen()
        r = await asyncio.wait_for(umschalten, timeout=5)
        assert r.status_code == 200, r.text
        assert r.json()["fahrt_aufzeichnen"] is True
    finally:
        await _schliessen(kanal, task)
    assert kanal.staende() == [False, True]
    async with AsyncSessionLocal() as db:
        gespeichert = (await db.execute(
            select(Convoy.fahrt_aufzeichnen).where(Convoy.id == fahrt.convoy_id)
        )).scalar_one()
    assert kanal.staende()[-1] is gespeichert is True


async def _frist_setzen(org_id, tage):
    async with AsyncSessionLocal() as db:
        await db.execute(update(Organization).where(Organization.id == org_id)
                         .values(fahrt_aufbewahrung_tage=tage))
        await db.commit()


async def _vorhanden(convoy_id):
    async with AsyncSessionLocal() as db:
        p = (await db.execute(select(FahrtPunkt.id).where(FahrtPunkt.convoy_id == convoy_id))).first()
        pl = (await db.execute(select(FahrtPlan.id).where(FahrtPlan.convoy_id == convoy_id))).first()
        return p is not None, pl is not None


async def test_loeschfrist_loescht_punkte_und_plaene(fahrt):
    await _frist_setzen(fahrt.org_id, 7)
    await _daten_anlegen(fahrt, vor=timedelta(days=8))
    async with AsyncSessionLocal() as db:
        n = await retention.purge_fahrten(db)
        await db.commit()
    assert n >= 2
    assert await _vorhanden(fahrt.convoy_id) == (False, False)


async def test_loeschfrist_zaehlt_ab_letztem_punkt(fahrt):
    """Erster Punkt vor 100 Tagen, letzter gestern, Frist 90: bleibt ganz."""
    await _frist_setzen(fahrt.org_id, 90)
    await _daten_anlegen(fahrt, vor=timedelta(days=1))
    async with AsyncSessionLocal() as db:
        db.add(FahrtPunkt(convoy_id=fahrt.convoy_id, vehicle_id=fahrt.spitze, fahrzeug_name="LKW 1",
                          recorded_at=datetime.now(timezone.utc) - timedelta(days=100), lat=50.0, lon=10.0))
        await db.commit()
        await retention.purge_fahrten(db)
        await db.commit()
    assert await _vorhanden(fahrt.convoy_id) == (True, True)
    async with AsyncSessionLocal() as db:
        n = (await db.execute(select(FahrtPunkt).where(FahrtPunkt.convoy_id == fahrt.convoy_id))).scalars().all()
        assert len(n) == 3


async def test_loeschfrist_je_organisation(fahrt):
    """Punkte von vor 10 Tagen: bei 7 Tagen weg, bei 30 Tagen da."""
    await _daten_anlegen(fahrt, vor=timedelta(days=10))
    await _frist_setzen(fahrt.org_id, 30)
    async with AsyncSessionLocal() as db:
        await retention.purge_fahrten(db)
        await db.commit()
    assert await _vorhanden(fahrt.convoy_id) == (True, True)


async def test_org_einstellung(client, fahrt):
    url = "/api/org/fahrtaufzeichnung"
    assert (await client.get(url, headers=h(fahrt.admin))).json() == {"aufbewahrung_tage": 90}
    assert (await client.put(url, json={"aufbewahrung_tage": 6}, headers=h(fahrt.admin))).status_code == 422
    assert (await client.put(url, json={"aufbewahrung_tage": 731}, headers=h(fahrt.admin))).status_code == 422
    r = await client.put(url, json={"aufbewahrung_tage": 30}, headers=h(fahrt.admin))
    assert r.status_code == 200 and r.json() == {"aufbewahrung_tage": 30}
    assert (await client.get(url, headers=h(fahrt.admin))).json() == {"aufbewahrung_tage": 30}
    eintraege = await _audit(fahrt.org_id, "org.fahrt_aufbewahrung_geaendert")
    assert [e.detail for e in eintraege] == [{"vorher": 90, "nachher": 30}]
    # Unverändert gespeichert: kein weiterer Eintrag.
    await client.put(url, json={"aufbewahrung_tage": 30}, headers=h(fahrt.admin))
    assert len(await _audit(fahrt.org_id, "org.fahrt_aufbewahrung_geaendert")) == 1
    # Nur der Org-Admin.
    assert (await client.put(url, json={"aufbewahrung_tage": 30}, headers=h(fahrt.planer))).status_code == 403
    assert (await client.get(url, headers=h(fahrt.planer))).status_code == 403
