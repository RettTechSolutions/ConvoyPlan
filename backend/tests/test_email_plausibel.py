"""Plausibilitätsprüfung der Demo-Adresse — damit die Nachfrage-Mail nicht bouncet.

Gemeldet: Im Absenderpostfach lagen regelmäßig „Undelivered Mail Returned to
Sender". Die Adressen kamen aus dem Demo-Start, syntaktisch gültig, aber mit
Tippfehlern, an Platzhalter oder an Domains ohne Mailserver. Der Besucher
erfuhr nie davon.

Drei Zusagen:
- **Was sicher nicht ankommt, wird beim Start abgewiesen** — mit Begründung,
  bei einem vermuteten Tippfehler mit Vorschlag, den der Besucher ausschlagen kann.
- **Eine DNS-Störung verweigert niemandem die Demo.** Abgewiesen wird nur auf
  eine eindeutige Antwort.
- **Vor dem Versand wird erneut geprüft**, damit auch Kontakte von vor der
  Prüfung keinen Bounce mehr erzeugen.
"""

from unittest.mock import AsyncMock

import dns.exception
import dns.resolver
import pytest
from httpx import ASGITransport, AsyncClient

from app.api.deps import get_db
from app.config import settings
from app.main import app
from app.services import email_plausibel as ep
from app.services import retention

from tests.test_demo_leads import _lead, _mail_setup


@pytest.fixture
def pruefung_an(monkeypatch):
    monkeypatch.setattr(settings, "email_plausibility_check", True)


@pytest.fixture
def mailserver(monkeypatch):
    """Stellt `domain_nimmt_mail_an`; Vorgabe: jede Domain nimmt an."""
    antworten: dict[str, bool | None] = {}

    async def _fake(domain: str):
        return antworten.get(domain, True)

    monkeypatch.setattr(ep, "domain_nimmt_mail_an", _fake)
    return antworten


# ── Ohne Netz ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("adresse", [
    "max@example.com", "max@example.org", "max@test.de", "max@firma.test",
    "max@rechner.local", "max@localhost", "max@mustermann.de",
])
def test_platzhalter_werden_abgewiesen(adresse):
    befund = ep.statisch_pruefen(adresse)
    assert not befund.ok and befund.grund == "platzhalter"


@pytest.mark.parametrize("adresse", ["x@mailinator.com", "x@trashmail.de", "x@yopmail.com"])
def test_wegwerfadressen_werden_abgewiesen(adresse):
    assert ep.statisch_pruefen(adresse).grund == "wegwerf"


def test_noreply_liest_niemand():
    assert ep.statisch_pruefen("noreply@feuerwehr.de").grund == "niemand_liest"


@pytest.mark.parametrize("eingabe, gemeint", [
    ("max@gmial.com", "max@gmail.com"),
    ("max@gamil.com", "max@gmail.com"),
    ("max@gmail.con", "max@gmail.com"),
    ("max@gmail.de", "max@gmail.com"),
    ("max@gmx.dee", "max@gmx.de"),
    ("max@gnx.de", "max@gmx.de"),
    ("max@wbe.de", "max@web.de"),
    ("max@t-onlne.de", "max@t-online.de"),
    ("max@tonline.de", "max@t-online.de"),
    ("max@hotmial.com", "max@hotmail.com"),
    ("max@outlok.com", "max@outlook.com"),
])
def test_tippfehler_bekommen_einen_vorschlag(eingabe, gemeint):
    befund = ep.statisch_pruefen(eingabe)
    assert befund.grund == "tippfehler"
    assert befund.vorschlag == gemeint
    assert gemeint in befund.meldung


@pytest.mark.parametrize("adresse", [
    "max@gmail.com", "max@web.de", "max@gmx.de", "max@t-online.de",
    # Nur die Endung anders: echte Ableger, keine Tippfehler.
    "max@gmx.fr", "max@yahoo.fr",
    # Ganz normale Organisationsdomains.
    "max@feuerwehr-musterstadt.de", "max@thw.de", "max@drk.de", "max@rettung.tech",
])
def test_echte_adressen_gehen_durch(adresse):
    assert ep.statisch_pruefen(adresse).ok


def test_ausgeschlagener_vorschlag_zaehlt_nicht_mehr():
    """`gmc.de` könnte echt sein — wer „stimmt so" sagt, kommt durch."""
    assert not ep.statisch_pruefen("max@gnx.de").ok
    assert ep.statisch_pruefen("max@gnx.de", bestaetigt=True).ok


def test_bestaetigen_uebergeht_nur_den_tippfehler():
    assert ep.statisch_pruefen("max@example.com", bestaetigt=True).grund == "platzhalter"


# ── DNS ───────────────────────────────────────────────────────────────────────

class _Mx:
    def __init__(self, ziel: str):
        self.exchange = ziel


def _resolver(monkeypatch, antworten):
    """`antworten[(name, typ)]` ist eine Liste oder eine Ausnahme."""

    async def _resolve(self, name, typ, *a, **kw):
        wert = antworten.get((name, typ), dns.resolver.NoAnswer())
        if isinstance(wert, Exception):
            raise wert
        return wert

    monkeypatch.setattr(ep.dns.asyncresolver.Resolver, "resolve", _resolve)


async def test_mx_vorhanden(monkeypatch):
    _resolver(monkeypatch, {("firma.de", "MX"): [_Mx("mx.firma.de.")]})
    assert await ep.domain_nimmt_mail_an("firma.de") is True


async def test_domain_gibt_es_nicht(monkeypatch):
    _resolver(monkeypatch, {("gmial.cm", "MX"): dns.resolver.NXDOMAIN()})
    assert await ep.domain_nimmt_mail_an("gmial.cm") is False


async def test_null_mx_nimmt_nichts_an(monkeypatch):
    """RFC 7505: ein einziger MX mit Ziel „.“ heißt ausdrücklich keine Mail."""
    _resolver(monkeypatch, {("nomail.de", "MX"): [_Mx(".")]})
    assert await ep.domain_nimmt_mail_an("nomail.de") is False


async def test_ohne_mx_reicht_eine_adresse(monkeypatch):
    """RFC 5321, 5.1: ohne MX wird an die A/AAAA-Adresse der Domain zugestellt."""
    _resolver(monkeypatch, {("klein.de", "A"): ["192.0.2.1"]})
    assert await ep.domain_nimmt_mail_an("klein.de") is True


async def test_weder_mx_noch_adresse(monkeypatch):
    _resolver(monkeypatch, {})
    assert await ep.domain_nimmt_mail_an("leer.de") is False


@pytest.mark.parametrize("fehler", [dns.exception.Timeout(), dns.resolver.NoNameservers()])
async def test_dns_stoerung_ist_unbekannt(monkeypatch, fehler):
    _resolver(monkeypatch, {("firma.de", "MX"): fehler})
    assert await ep.domain_nimmt_mail_an("firma.de") is None


async def test_bei_dns_stoerung_geht_die_adresse_durch(monkeypatch, pruefung_an, mailserver):
    mailserver["firma.de"] = None
    assert (await ep.pruefen("max@firma.de")).ok


async def test_ohne_mailserver_abgewiesen(pruefung_an, mailserver):
    mailserver["firma-ohne-mail.de"] = False
    befund = await ep.pruefen("max@firma-ohne-mail.de")
    assert befund.grund == "kein_mailserver"
    # Auch „stimmt so" hilft hier nicht — dort kommt sicher nichts an.
    assert not (await ep.pruefen("max@firma-ohne-mail.de", bestaetigt=True)).ok


async def test_abschaltbar(mailserver):
    """In Tests aus (conftest), auf Instanzen ohne DNS nach außen abschaltbar."""
    assert (await ep.pruefen("max@example.com")).ok


# ── Demo-Start ────────────────────────────────────────────────────────────────

async def _demo_start(monkeypatch, body):
    db = AsyncMock()

    async def _db():
        yield db

    monkeypatch.setattr("app.api.routes.auth.demo_svc.is_demo_enabled", AsyncMock(return_value=True))
    claim = AsyncMock(return_value=3600)
    monkeypatch.setattr(
        "app.api.routes.auth.demo_svc.get_demo_ip_cooldown_hours", AsyncMock(return_value=24)
    )
    monkeypatch.setattr(
        "app.api.routes.auth.demo_svc.get_demo_session_hours", AsyncMock(return_value=24)
    )
    monkeypatch.setattr(
        "app.api.routes.auth.demo_svc.find_resumable_session", AsyncMock(return_value=None)
    )
    monkeypatch.setattr("app.api.routes.auth.demo_svc.claim_ip", claim)
    monkeypatch.setattr("app.api.routes.auth.audit.record", AsyncMock())
    app.dependency_overrides[get_db] = _db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post("/api/auth/demo-session", json=body)
    finally:
        app.dependency_overrides.clear()
    return resp, claim


async def test_demo_start_weist_tippfehler_mit_vorschlag_ab(monkeypatch, pruefung_an, mailserver):
    resp, claim = await _demo_start(monkeypatch, {"email": "max@gmial.com"})

    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert detail["reason"] == "email"
    assert detail["grund"] == "tippfehler"
    assert detail["vorschlag"] == "max@gmail.com"
    # Vor der IP-Karenzzeit: ein Tippfehler kostet nicht die Demo des Tages.
    claim.assert_not_awaited()


async def test_demo_start_nach_stimmt_so_geht_weiter(monkeypatch, pruefung_an, mailserver):
    resp, claim = await _demo_start(
        monkeypatch, {"email": "max@gnx.de", "email_bestaetigt": True}
    )
    # Weiter bis zur Karenzzeit (hier gestellt: abgelehnt) — die Adresse ging durch.
    claim.assert_awaited()
    assert resp.status_code == 429
    assert resp.json()["detail"]["reason"] == "ip_cooldown"


async def test_demo_start_ohne_mailserver(monkeypatch, pruefung_an, mailserver):
    mailserver["feuerwer.de"] = False
    resp, claim = await _demo_start(monkeypatch, {"email": "max@feuerwer.de"})

    assert resp.status_code == 422
    assert resp.json()["detail"]["grund"] == "kein_mailserver"
    claim.assert_not_awaited()


# ── Versand ───────────────────────────────────────────────────────────────────

async def test_vor_dem_versand_wird_erneut_geprueft(monkeypatch, pruefung_an, mailserver):
    """Kontakte von vor der Prüfung: kein Versuch, kein Bounce, die Adresse ruht."""
    _mail_setup(monkeypatch)
    mailserver["weg.de"] = False
    tot = _lead(email="max@weg.de")
    platzhalter = _lead(email="max@test.de")
    gut = _lead(email="max@feuerwehr.de")
    monkeypatch.setattr(
        "app.services.retention.demo_svc.due_followups",
        AsyncMock(return_value=[tot, platzhalter, gut]),
    )
    sender = AsyncMock()
    monkeypatch.setattr("app.services.retention.email_svc.send_demo_followup_email", sender)

    assert await retention.send_due_demo_followups(AsyncMock()) == 1

    assert [c.kwargs["recipient_email"] for c in sender.await_args_list] == ["max@feuerwehr.de"]
    for lead in (tot, platzhalter):
        assert lead.followup_sent_at is None
        assert lead.followup_attempts == retention.demo_svc.MAX_FOLLOWUP_ATTEMPTS
        assert lead.followup_error.startswith("nicht zustellbar")


async def test_vermuteter_tippfehler_haelt_den_versand_nicht_auf(monkeypatch, pruefung_an, mailserver):
    """Beim Versand zählt nur, was sicher nicht ankommt — wer „stimmt so"
    gesagt hat, bekommt seine Mail."""
    _mail_setup(monkeypatch)
    lead = _lead(email="max@gnx.de")
    monkeypatch.setattr(
        "app.services.retention.demo_svc.due_followups", AsyncMock(return_value=[lead])
    )
    sender = AsyncMock()
    monkeypatch.setattr("app.services.retention.email_svc.send_demo_followup_email", sender)

    assert await retention.send_due_demo_followups(AsyncMock()) == 1


# ── Konto anlegen ─────────────────────────────────────────────────────────────
#
# Dieselbe Prüfung, wo ein Konto entsteht: Superadmin („Anlegen & Einladen"
# schickt die Zugangsdaten sofort hinterher) und Einladung durch den
# Org-Admin. Ein Konto an einer Adresse, an die nichts ankommt, erreicht
# niemand — und jede Mail daran kommt als Bounce zurück.

def _db_ohne_bestand():
    from unittest.mock import MagicMock

    db = AsyncMock()
    leer = MagicMock()
    leer.scalar_one_or_none.return_value = None
    db.execute.return_value = leer
    return db


async def _anlegen(monkeypatch, pfad, body):
    from app.api.deps import get_current_user, require_superadmin
    from app.models.user import User

    db = _db_ohne_bestand()

    async def _db():
        yield db

    admin = User(email="admin@feuerwehr.de", is_superadmin=True)
    monkeypatch.setattr(
        "app.api.routes.organizations._get_org_admin", AsyncMock(return_value=object())
    )
    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[require_superadmin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(pfad, json=body)
    finally:
        app.dependency_overrides.clear()
    return resp, db


_PFADE = [
    "/api/admin/users",
    "/api/organizations/00000000-0000-0000-0000-000000000001/members/invite",
]


@pytest.mark.parametrize("pfad", _PFADE)
async def test_konto_an_tippfehler_bekommt_vorschlag(monkeypatch, pruefung_an, mailserver, pfad):
    resp, db = await _anlegen(
        monkeypatch, pfad, {"email": "max@gmial.com", "password": "x" * 20}
    )

    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert detail["reason"] == "email"
    assert detail["vorschlag"] == "max@gmail.com"
    # Nichts angelegt.
    db.add.assert_not_called()
    db.commit.assert_not_awaited()


@pytest.mark.parametrize("pfad", _PFADE)
async def test_konto_ohne_mailserver_auch_bestaetigt_nicht(monkeypatch, pruefung_an, mailserver, pfad):
    mailserver["feuerwer.de"] = False
    resp, db = await _anlegen(
        monkeypatch, pfad,
        {"email": "max@feuerwer.de", "password": "x" * 20, "email_bestaetigt": True},
    )

    assert resp.status_code == 422
    assert resp.json()["detail"]["grund"] == "kein_mailserver"
    db.add.assert_not_called()


async def test_bestaetigter_vorschlag_kommt_an_der_pruefung_vorbei(pruefung_an, mailserver):
    """Was hinter der Prüfung kommt (Passwort, Datenbank), prüfen die Tests der
    Benutzerverwaltung; hier zählt nur, dass „trotzdem anlegen" durchgeht."""
    await ep.pruefen_oder_abweisen("max@gnx.de", bestaetigt=True)
