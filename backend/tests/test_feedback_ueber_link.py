"""Melden aus der Begleit-App: über den Freigabelink, ohne Konto.

Eine Besatzung kommt per QR-Code und hat kein Konto. Festgehalten wird:

- Der Link genügt; ist er passwortgeschützt, braucht es das Sitzungstoken dazu,
  und ein widerrufener meldet nichts mehr.
- Die Organisation kommt aus dem Link, nie aus dem Körper.
- Eine E-Mail-Adresse ist freiwillig. Ohne sie wird niemand benachrichtigt, und
  mehr als eine nackte Adresse kommt nicht durch.
- Die Meldung geht denselben Weg wie jede andere: selbst gehostet auch an den
  Hersteller.
- Ein zweiter Versuch mit derselben Kennung legt nichts doppelt an.
"""

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.routes import feedback as feedback_route
from app.config import settings
from app.database import get_db
from app.main import app
from app.models.feedback import FeedbackReport
from app.models.organization import Organization
from app.models.share_link import ConvoyShareLink
from app.services import feedback_weiterleitung as fw
from app.services import share_links

JETZT = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
MELDUNG = {"kind": "bug", "title": "Ansage bleibt stumm", "description": "Nach dem Halt kam keine Ansage mehr."}


class _Umgebung:
    def __init__(self, link, org, vorhanden=None):
        self.zeilen: list[FeedbackReport] = []
        self.sofort = AsyncMock()
        self.db = AsyncMock()
        self.db.add = MagicMock(side_effect=self.zeilen.append)
        self.db.get.return_value = vorhanden

        async def _execute(abfrage):
            ziel = abfrage.column_descriptions[0]["entity"]
            ergebnis = MagicMock()
            ergebnis.scalar_one_or_none.return_value = {ConvoyShareLink: link, Organization: org}[ziel]
            return ergebnis

        self.db.execute.side_effect = _execute

        async def _refresh(zeile):
            zeile.created_at = JETZT

        self.db.refresh.side_effect = _refresh

    async def melden(self, slug="abcd1234", headers=None, **mehr):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.post(f"/api/track/{slug}/feedback", json={**MELDUNG, **mehr}, headers=headers or {})


@pytest.fixture
def umgebung(monkeypatch):
    monkeypatch.setattr(settings, "instance_mode", "selfhost")
    monkeypatch.setattr(settings, "central_url", "https://zentrale.example.org")
    monkeypatch.setattr(settings, "app_base_url", "https://ff-musterstadt.example.net")
    monkeypatch.setattr(feedback_route.audit, "record", AsyncMock())

    def _bauen(*, passwort=None, widerrufen=False, scope="driver", demo=False, vorhanden=None):
        link = ConvoyShareLink(
            id=uuid.uuid4(),
            convoy_id=uuid.uuid4(),
            slug="abcd1234",
            scope=scope,
            revoked=widerrufen,
            password_hash=passwort,
        )
        org = Organization(id=uuid.uuid4(), slug="ff", name="FF Musterstadt", is_demo=demo)
        u = _Umgebung(link, org, vorhanden)
        u.org = org

        async def _db():
            yield u.db

        app.dependency_overrides[get_db] = _db
        monkeypatch.setattr(fw, "sofort_weiterleiten", u.sofort)
        return u

    yield _bauen
    app.dependency_overrides.clear()


async def test_besatzung_meldet_ohne_konto(umgebung):
    u = umgebung()
    antwort = await u.melden(app_version="App 1.4.0 (123)")
    assert antwort.status_code == 201
    assert set(antwort.json()) == {"id", "kind", "created_at"}
    zeile = u.zeilen[0]
    assert (zeile.org_id, zeile.org_slug, zeile.org_name) == (u.org.id, "ff", "FF Musterstadt")
    assert zeile.user_id is None
    assert zeile.reporter_role == "fahrer-link"
    assert zeile.app_version == "App 1.4.0 (123)"


async def test_lese_link_meldet_auch(umgebung):
    u = umgebung(scope="track")
    assert (await u.melden()).status_code == 201
    assert u.zeilen[0].reporter_role == "lese-link"


async def test_geht_selbst_gehostet_an_den_hersteller(umgebung):
    u = umgebung()
    await u.melden()
    assert u.zeilen[0].weiterleitung == fw.OFFEN
    u.sofort.assert_awaited_once_with(u.zeilen[0].id)


async def test_auf_dem_hosting_server_nichts_weiterzuleiten(umgebung, monkeypatch):
    u = umgebung()
    monkeypatch.setattr(settings, "instance_mode", "hosting")
    await u.melden()
    assert u.zeilen[0].weiterleitung is None
    u.sofort.assert_not_awaited()


async def test_widerrufener_link_meldet_nicht(umgebung):
    u = umgebung(widerrufen=True)
    antwort = await u.melden()
    assert antwort.status_code == 404
    # Die App unterscheidet daran eine alte Instanz ohne diesen Pfad ("Not Found").
    assert antwort.json()["detail"] == "Tracking-Link nicht gefunden"
    assert u.zeilen == []


async def test_passwortlink_verlangt_das_sitzungstoken(umgebung):
    u = umgebung(passwort="hash")
    assert (await u.melden()).status_code == 401
    fremd = share_links.issue_session_token("anderer1")
    assert (await u.melden(headers={"X-Track-Token": fremd})).status_code == 401
    assert u.zeilen == []
    eigen = share_links.issue_session_token("abcd1234")
    assert (await u.melden(headers={"X-Track-Token": eigen})).status_code == 201


async def test_ohne_adresse_keine_benachrichtigung(umgebung):
    u = umgebung()
    await u.melden(benachrichtigen=True)
    assert u.zeilen[0].reporter_email is None
    assert u.zeilen[0].benachrichtigen is False


async def test_mit_adresse_wird_benachrichtigt(umgebung):
    u = umgebung()
    await u.melden(email=" fahrer@example.org ")
    assert u.zeilen[0].reporter_email == "fahrer@example.org"
    assert u.zeilen[0].benachrichtigen is True


@pytest.mark.parametrize("adresse", ["a@example.org,b@example.org", "Name <a@example.org>", "kein-at"])
async def test_nur_eine_nackte_adresse(umgebung, adresse):
    u = umgebung()
    assert (await u.melden(email=adresse)).status_code == 422
    assert u.zeilen == []


async def test_demo_bleibt_erkennbar(umgebung):
    u = umgebung(demo=True)
    await u.melden()
    assert u.zeilen[0].is_demo is True


async def test_zweiter_versuch_legt_nichts_doppelt_an(umgebung):
    """Die Quittung ging verloren, die App schickt dieselbe Meldung noch einmal."""
    kennung = uuid.uuid4()
    vorhanden = FeedbackReport(id=kennung, kind="bug", org_slug="ff", title=MELDUNG["title"], created_at=JETZT)
    u = umgebung(vorhanden=vorhanden)
    antwort = await u.melden(id=str(kennung))
    assert antwort.status_code == 200
    assert antwort.json()["id"] == str(kennung)
    assert u.zeilen == []
    u.sofort.assert_not_awaited()


async def test_fremde_kennung_ist_keine_quittung(umgebung):
    kennung = uuid.uuid4()
    vorhanden = FeedbackReport(id=kennung, kind="bug", org_slug="andere", title="Anderes", created_at=JETZT)
    u = umgebung(vorhanden=vorhanden)
    assert (await u.melden(id=str(kennung))).status_code == 409


async def test_begrenzt_auf_zehn_je_stunde(umgebung, monkeypatch):
    u = umgebung()
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    for _ in range(10):
        assert (await u.melden()).status_code == 201
    assert (await u.melden()).status_code == 429
