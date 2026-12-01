"""Globale Leitstellen je Organisation anpassen und Änderungen vorschlagen.

Die Zusagen:

- Eine Organisation kann eine globale Leitstelle für sich anpassen (Anrufgruppe,
  Rufgruppen, Gebiet). Die Anpassung ersetzt die globale **nur für sie** — in
  der Liste, auf der Karte und beim Kanalwechsel. Andere sehen die globale.
- Die Anpassung lässt sich als Änderungsvorschlag einreichen, auch gleich beim
  Anlegen. Der Superadmin sieht, was sich gegenüber der globalen ändert.
- Freigegeben wird die globale geändert, nicht verdoppelt; die Anpassung
  verschwindet, und die Organisation sieht die neue globale.
- Abgelehnt bleibt die Anpassung die Fassung dieser Organisation.
- Löschen der Anpassung heißt: zurück zum zentralen Stand.
- Ändert der Superadmin die globale danach, sagt die Anpassung das.

Zuerst die Regeln ohne Datenbank, danach der Weg durch die App.
"""
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString, Polygon
from sqlalchemy import delete, select

from app.database import AsyncSessionLocal
from app.models.leitstelle import Leitstelle
from app.models.organization import Organization, UserOrganization
from app.models.user import User
from app.services import leitstellen_anpassung as anpassung
from tests.aktionsseite_fixtures import _token, client, h, reset_db_engine  # noqa: F401

# Abseits jeder echten Leitstelle (Atlantik), damit der Kanalwechsel nur die
# Gebiete dieses Tests trifft, auch wenn andere Tests Leitstellen liegen lassen.
GEBIET = Polygon([(-31.0, 40.0), (-29.0, 40.0), (-29.0, 41.0), (-31.0, 41.0)])
ROUTE = LineString([(-32.0, 40.5), (-28.0, 40.5)])


# ── Regeln ───────────────────────────────────────────────────────────────


def _ls(**kw) -> Leitstelle:
    return Leitstelle(
        name=kw.get("name", "ILS Atlantik"),
        anrufgruppe=kw.get("anrufgruppe", "468"),
        zusatz_kanaele=kw.get("zusatz_kanaele", [{"name": "Betrieb", "kanal": "469"}]),
        district_codes=kw.get("district_codes", ["DE-09162"]),
    )


def test_unveraenderte_kopie_hat_keine_unterschiede():
    basis = _ls()
    assert anpassung.unterschiede(basis, _ls(), geometrie_gleich=True) == []


def test_rufgruppen_werden_aufgeschluesselt():
    basis = _ls()
    vorschlag = _ls(
        anrufgruppe="470",
        zusatz_kanaele=[{"name": "Betrieb", "kanal": "469"}, {"name": "Konvoi", "kanal": "471"}],
    )
    u = {a["feld"]: a for a in anpassung.unterschiede(basis, vorschlag, geometrie_gleich=True)}
    assert u["anrufgruppe"] == {"feld": "anrufgruppe", "vorher": "468", "nachher": "470"}
    assert u["zusatz_kanaele"]["hinzu"] == [{"name": "Konvoi", "kanal": "471"}]
    assert u["zusatz_kanaele"]["entfernt"] == []
    assert set(u) == {"anrufgruppe", "zusatz_kanaele"}


def test_gebiete_ohne_reihenfolge_verglichen():
    basis = _ls(district_codes=["DE-09162", "DE-09184"])
    gleich = _ls(district_codes=["DE-09184", "DE-09162"])
    assert anpassung.unterschiede(basis, gleich, geometrie_gleich=True) == []
    mehr = _ls(district_codes=["DE-09184", "DE-09162", "DE-09175"])
    (u,) = anpassung.unterschiede(basis, mehr, geometrie_gleich=True)
    assert u["feld"] == "district_codes" and u["hinzu"] == ["DE-09175"]


def test_geaenderte_flaeche_steht_als_aenderung_da():
    (u,) = anpassung.unterschiede(_ls(), _ls(), geometrie_gleich=False)
    assert u["feld"] == "geometry"


def test_basis_veraltet_nur_nach_spaeterer_aenderung():
    t = datetime(2026, 12, 1, tzinfo=timezone.utc)
    basis, kopie = _ls(), _ls()
    basis.aktualisiert_at = t
    kopie.basis_stand = t
    assert not anpassung.basis_veraltet(kopie, basis)
    basis.aktualisiert_at = t + timedelta(minutes=1)
    assert anpassung.basis_veraltet(kopie, basis)
    assert not anpassung.basis_veraltet(kopie, None)


# ── Durch die App ────────────────────────────────────────────────────────


async def _org(db, marker: str, n: int):
    admin = User(email=f"lsa-{n}-{marker}@test.invalid", hashed_password="x")
    planer = User(email=f"lsp-{n}-{marker}@test.invalid", hashed_password="x")
    db.add_all([admin, planer])
    await db.flush()
    org = Organization(name=f"LS {n} {marker}", slug=f"l{n}{marker[:6]}", owner_id=admin.id)
    db.add(org)
    await db.flush()
    db.add_all([
        UserOrganization(user_id=admin.id, organization_id=org.id, role="admin"),
        UserOrganization(user_id=planer.id, organization_id=org.id, role="planer"),
    ])
    return SimpleNamespace(
        id=org.id,
        admin=_token(admin.id, admin.token_version, org_id=str(org.id), org_slug=org.slug, role="admin"),
        planer=_token(planer.id, planer.token_version, org_id=str(org.id), org_slug=org.slug, role="planer"),
        users=[admin.id, planer.id],
    )


@pytest.fixture
async def lage():
    marker = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as db:
        a = await _org(db, marker, 1)
        b = await _org(db, marker, 2)
        chef = User(email=f"lss-{marker}@test.invalid", hashed_password="x", is_superadmin=True)
        db.add(chef)
        await db.flush()
        globale = Leitstelle(
            name=f"ILS Atlantik {marker}",
            anrufgruppe="468",
            zusatz_kanaele=[{"name": "Betrieb", "kanal": "469"}],
            district_codes=None,
            geometry=from_shape(GEBIET, srid=4326),
            status="global",
        )
        db.add(globale)
        await db.commit()
        ids = SimpleNamespace(
            a=a, b=b, globale=globale.id,
            chef=_token(chef.id, chef.token_version, is_superadmin=True),
            users=[*a.users, *b.users, chef.id],
        )
    yield ids
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Leitstelle).where(Leitstelle.org_id.in_([ids.a.id, ids.b.id])))
        await db.execute(delete(Leitstelle).where(Leitstelle.id == ids.globale))
        await db.execute(delete(UserOrganization).where(UserOrganization.organization_id.in_([ids.a.id, ids.b.id])))
        await db.execute(delete(Organization).where(Organization.id.in_([ids.a.id, ids.b.id])))
        await db.execute(delete(User).where(User.id.in_(ids.users)))
        await db.commit()


async def _liste(client, token) -> dict[str, dict]:
    r = await client.get("/api/org/leitstellen/", headers=h(token))
    assert r.status_code == 200, r.text
    return {ls["id"]: ls for ls in r.json()}


async def _kanalwechsel(org_id) -> list[str]:
    from app.api.routes.routing import _compute_kanalwechsel

    async with AsyncSessionLocal() as db:
        kw = await _compute_kanalwechsel(db, ROUTE, 340_000, org_id)
    return [k["anrufgruppe"] for k in kw if k.get("anrufgruppe")]


async def _anpassen(client, lage, **body) -> dict:
    r = await client.post(
        f"/api/org/leitstellen/{lage.globale}/anpassen", json=body, headers=h(lage.a.admin)
    )
    assert r.status_code == 201, r.text
    return r.json()


async def test_anpassung_ersetzt_die_globale_nur_fuer_die_eigene_org(client, lage):
    neu = await _anpassen(
        client, lage, anrufgruppe="470",
        zusatz_kanaele=[{"name": "Betrieb", "kanal": "469"}, {"name": "Konvoi", "kanal": "471"}],
    )
    assert neu["status"] == "local"
    assert neu["basis_id"] == str(lage.globale)
    assert neu["org_id"] == str(lage.a.id)
    assert neu["has_geometry"] is True  # Gebiet kommt mit

    eigene = await _liste(client, lage.a.admin)
    assert str(lage.globale) not in eigene
    assert eigene[neu["id"]]["anrufgruppe"] == "470"
    assert eigene[neu["id"]]["basis_name"].startswith("ILS Atlantik")

    fremde = await _liste(client, lage.b.admin)
    assert str(lage.globale) in fremde and neu["id"] not in fremde
    assert fremde[str(lage.globale)]["anrufgruppe"] == "468"

    # Karte ebenso
    karte = (await client.get("/api/org/leitstellen/geojson", headers=h(lage.a.admin))).json()
    ids = {f["properties"]["id"] for f in karte["features"]}
    assert neu["id"] in ids and str(lage.globale) not in ids

    # Und der Kanalwechsel nennt nur die eigene Anrufgruppe, nicht beide.
    assert set(await _kanalwechsel(lage.a.id)) == {"470"}
    assert set(await _kanalwechsel(lage.b.id)) == {"468"}


async def test_nur_org_admin_passt_an_und_nur_einmal(client, lage):
    r = await client.post(
        f"/api/org/leitstellen/{lage.globale}/anpassen", json={}, headers=h(lage.a.planer)
    )
    assert r.status_code == 403
    await _anpassen(client, lage)
    r = await client.post(
        f"/api/org/leitstellen/{lage.globale}/anpassen", json={}, headers=h(lage.a.admin)
    )
    # Die globale ist jetzt verdeckt — für diese Organisation gibt es sie nicht mehr.
    assert r.status_code == 404


async def test_eigene_leitstelle_laesst_sich_nicht_anpassen(client, lage):
    r = await client.post(
        "/api/org/leitstellen/", json={"name": "Eigene", "anrufgruppe": "1"}, headers=h(lage.a.admin)
    )
    eigene = r.json()["id"]
    r = await client.post(f"/api/org/leitstellen/{eigene}/anpassen", json={}, headers=h(lage.a.admin))
    assert r.status_code == 409


async def test_zuruecksetzen_zeigt_wieder_die_globale(client, lage):
    neu = await _anpassen(client, lage, anrufgruppe="470")
    r = await client.delete(f"/api/org/leitstellen/{neu['id']}", headers=h(lage.a.admin))
    assert r.status_code == 204
    eigene = await _liste(client, lage.a.admin)
    assert str(lage.globale) in eigene and neu["id"] not in eigene
    assert set(await _kanalwechsel(lage.a.id)) == {"468"}


async def test_vorschlag_zeigt_die_aenderungen(client, lage):
    neu = await _anpassen(
        client, lage, einreichen=True, anrufgruppe="470",
        zusatz_kanaele=[{"name": "Betrieb", "kanal": "469"}, {"name": "Konvoi", "kanal": "471"}],
    )
    assert neu["status"] == "pending"
    assert neu["proposed_by_org_id"] == str(lage.a.id)

    alle = {ls["id"]: ls for ls in (await client.get("/api/leitstellen/", headers=h(lage.chef))).json()}
    vorschlag = alle[neu["id"]]
    felder = {a["feld"]: a for a in vorschlag["aenderungen"]}
    assert set(felder) == {"anrufgruppe", "zusatz_kanaele"}  # Gebiet unverändert
    assert felder["zusatz_kanaele"]["hinzu"] == [{"name": "Konvoi", "kanal": "471"}]
    # Die globale selbst trägt keine Änderungsliste.
    assert alle[str(lage.globale)]["aenderungen"] is None

    # Bis zur Freigabe gilt für die Organisation schon ihre Fassung.
    assert set(await _kanalwechsel(lage.a.id)) == {"470"}


async def test_freigabe_aendert_die_globale_statt_sie_zu_verdoppeln(client, lage):
    neu = await _anpassen(client, lage, einreichen=True, anrufgruppe="470")
    r = await client.post(f"/api/leitstellen/{neu['id']}/approve", headers=h(lage.chef))
    assert r.status_code == 200, r.text
    assert r.json()["id"] == str(lage.globale)
    assert r.json()["status"] == "global"
    assert r.json()["anrufgruppe"] == "470"

    async with AsyncSessionLocal() as db:
        assert await db.get(Leitstelle, uuid.UUID(neu["id"])) is None
        rest = (await db.execute(
            select(Leitstelle).where(Leitstelle.basis_id == lage.globale)
        )).scalars().all()
        assert rest == []

    # Beide Organisationen sehen jetzt dieselbe, geänderte globale.
    for org in (lage.a, lage.b):
        eigene = await _liste(client, org.admin)
        assert eigene[str(lage.globale)]["anrufgruppe"] == "470"
        assert set(await _kanalwechsel(org.id)) == {"470"}


async def test_ablehnung_laesst_die_eigene_fassung_stehen(client, lage):
    neu = await _anpassen(client, lage, einreichen=True, anrufgruppe="470")
    r = await client.post(
        f"/api/leitstellen/{neu['id']}/reject", json={"note": "Gruppe gilt nur intern"},
        headers=h(lage.chef),
    )
    assert r.status_code == 200
    eigene = await _liste(client, lage.a.admin)
    assert eigene[neu["id"]]["status"] == "rejected"
    assert eigene[neu["id"]]["review_note"] == "Gruppe gilt nur intern"
    assert str(lage.globale) not in eigene
    assert set(await _kanalwechsel(lage.a.id)) == {"470"}
    # Und erneut einreichen geht.
    r = await client.post(f"/api/org/leitstellen/{neu['id']}/submit", headers=h(lage.a.admin))
    assert r.json()["status"] == "pending"


async def test_spaetere_aenderung_der_globalen_wird_angezeigt(client, lage):
    neu = await _anpassen(client, lage, anrufgruppe="470")
    assert (await _liste(client, lage.a.admin))[neu["id"]]["basis_geaendert"] is False

    r = await client.put(
        f"/api/leitstellen/{lage.globale}", json={"name": "ILS Atlantik Nord"}, headers=h(lage.chef)
    )
    assert r.status_code == 200
    eintrag = (await _liste(client, lage.a.admin))[neu["id"]]
    assert eintrag["basis_geaendert"] is True
    assert eintrag["basis_name"] == "ILS Atlantik Nord"


async def test_geloeschte_globale_laesst_die_anpassung_stehen(client, lage):
    neu = await _anpassen(client, lage, anrufgruppe="470")
    r = await client.delete(f"/api/leitstellen/{lage.globale}", headers=h(lage.chef))
    assert r.status_code == 204
    eintrag = (await _liste(client, lage.a.admin))[neu["id"]]
    assert eintrag["basis_id"] is None
    assert eintrag["status"] == "local"


# ── Gebiet entfernen ─────────────────────────────────────────────────────


def test_entfernte_flaeche_heisst_entfernt():
    basis, vorschlag = _ls(), _ls()
    basis.geometry = from_shape(GEBIET, srid=4326)
    (u,) = anpassung.unterschiede(basis, vorschlag, geometrie_gleich=False)
    assert u == {"feld": "geometry", "vorher": None, "nachher": "entfernt"}


async def test_eigenes_gebiet_entfernen_nimmt_es_aus_dem_kanalwechsel(client, lage):
    neu = await _anpassen(client, lage, anrufgruppe="470", district_codes=["DE-09190"])
    r = await client.delete(f"/api/org/leitstellen/{neu['id']}/boundary", headers=h(lage.a.admin))
    assert r.status_code == 200, r.text
    assert r.json()["has_geometry"] is False
    assert r.json()["district_codes"] == []
    assert r.json()["geometry_geojson"] is None
    # Die Anpassung verdeckt die globale weiter — nur eben ohne Gebiet.
    assert await _kanalwechsel(lage.a.id) == []
    assert set(await _kanalwechsel(lage.b.id)) == {"468"}


async def test_org_darf_das_globale_gebiet_nicht_entfernen(client, lage):
    r = await client.delete(f"/api/org/leitstellen/{lage.globale}/boundary", headers=h(lage.a.admin))
    assert r.status_code == 403
    r = await client.delete(f"/api/org/leitstellen/{lage.globale}/boundary", headers=h(lage.a.planer))
    assert r.status_code == 403
    assert set(await _kanalwechsel(lage.a.id)) == {"468"}


async def test_superadmin_entfernt_das_globale_gebiet(client, lage):
    r = await client.delete(f"/api/leitstellen/{lage.globale}/boundary", headers=h(lage.chef))
    assert r.status_code == 200
    assert r.json()["has_geometry"] is False
    assert await _kanalwechsel(lage.b.id) == []
    r = await client.delete(f"/api/leitstellen/{lage.globale}/boundary", headers=h(lage.a.admin))
    assert r.status_code in (401, 403)


async def test_vorschlag_ohne_gebiet_sagt_entfernt(client, lage):
    neu = await _anpassen(client, lage)
    await client.delete(f"/api/org/leitstellen/{neu['id']}/boundary", headers=h(lage.a.admin))
    await client.post(f"/api/org/leitstellen/{neu['id']}/submit", headers=h(lage.a.admin))
    alle = {ls["id"]: ls for ls in (await client.get("/api/leitstellen/", headers=h(lage.chef))).json()}
    felder = {a["feld"]: a for a in alle[neu["id"]]["aenderungen"]}
    assert felder["geometry"]["nachher"] == "entfernt"
