"""Der Setup-Assistent schlägt vor, was der Installer abgefragt hat.

Ohne den Vorschlag tippte man die Domain zweimal, und wer im Installer die
interne CA gewählt hatte (Server ohne Erreichbarkeit aus dem Internet), bekam
im Assistenten Let's Encrypt vorausgewählt. Ein Klick auf „Weiter" hieß dann:
kein Zertifikat, keine erreichbare Instanz.

Die Vorgabe gibt es nur, solange die Ersteinrichtung aussteht — danach ist der
Endpunkt öffentlich und sagt nur noch `setup_required: false`.
"""

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.routes import setup as setup_route
from app.config import settings
from app.database import get_db
from app.main import app


@pytest.fixture
def installer(monkeypatch):
    def setzen(domain="", email="", tls=""):
        monkeypatch.setattr(settings, "setup_domain", domain)
        monkeypatch.setattr(settings, "setup_acme_email", email)
        monkeypatch.setattr(settings, "setup_tls_mode", tls)
    return setzen


def test_interne_ca_wird_vorgeschlagen(installer):
    installer("convoy.intern.example", "it@example.org", "internal")
    v = setup_route.installer_vorgabe()
    assert (v.domain, v.acme_email, v.tls_mode) == (
        "convoy.intern.example", "it@example.org", "internal")


def test_ohne_modus_mit_domain_ist_es_lets_encrypt(installer):
    installer("convoy.example.org", "it@example.org", "")
    assert setup_route.installer_vorgabe().tls_mode == "letsencrypt"


def test_standardwerte_der_compose_datei_sind_kein_vorschlag(installer):
    # localhost und admin@example.com setzt Compose, wenn die .env nichts sagt.
    installer("localhost", "admin@example.com", "")
    v = setup_route.installer_vorgabe()
    assert (v.domain, v.acme_email, v.tls_mode) == ("", "", "")


@pytest.mark.parametrize("domain", ["evil.example\nfoo", "a b", "x;rm"])
def test_ungueltige_domain_wird_verworfen(installer, domain):
    installer(domain, "", "")
    assert setup_route.installer_vorgabe().domain == ""


def test_unbekannter_modus_wird_nicht_durchgereicht(installer):
    # "custom" braucht Zertifikat und Schlüssel, die nur der Assistent annimmt.
    installer("convoy.example.org", "", "custom")
    assert setup_route.installer_vorgabe().tls_mode == "letsencrypt"


async def _status(monkeypatch, superadmin: bool) -> dict:
    async def _exists(_db):
        return superadmin

    async def _keine_db():
        yield None

    monkeypatch.setattr(setup_route, "_superadmin_exists", _exists)
    app.dependency_overrides[get_db] = _keine_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            r = await c.get("/api/setup/status")
    finally:
        app.dependency_overrides.pop(get_db, None)
    assert r.status_code == 200
    return r.json()


async def test_status_nennt_die_vorgabe_vor_der_einrichtung(monkeypatch, installer):
    installer("convoy.intern.example", "it@example.org", "internal")
    body = await _status(monkeypatch, superadmin=False)
    assert body["setup_required"] is True
    assert body["vorgabe"] == {
        "domain": "convoy.intern.example",
        "acme_email": "it@example.org",
        "tls_mode": "internal",
    }


async def test_status_schweigt_nach_der_einrichtung(monkeypatch, installer):
    installer("convoy.intern.example", "it@example.org", "internal")
    body = await _status(monkeypatch, superadmin=True)
    assert body == {"setup_required": False, "vorgabe": None}
