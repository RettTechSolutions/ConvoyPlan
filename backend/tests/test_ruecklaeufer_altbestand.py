"""Rückläufer von vor der Kopfzeile: einmal von Hand, mit Vorschau, nur bekannte Adressen.

`X-ConvoyPlan-Ref` gibt es erst seit #790. Die Rückläufer davor lagen im
Postfach und sperrten nichts — zu Recht, sie belegen nicht, dass die Mail von
ConvoyPlan kam. Der Altbestand-Abruf im Admin-Portal lässt sie unter
Ersatzbedingungen doch sperren.

Die Zusagen:
- **Nur Adressen, die ConvoyPlan kennt** (Konto, Demo-Anfrage). Ein gefälschter
  Rückläufer sperrt höchstens eine Adresse, an die ConvoyPlan ohnehin schreibt.
- **Nur zu Mails des eingestellten Absenders**, und nur für einen Empfänger aus
  dem Originalkopf.
- **Endgültig bleibt endgültig**: „Delayed Mail" und 4.x.x sperren auch hier nicht.
- **Ein Originalkopf mit Kopfzeile ist kein Altbestand** — eine unpassende
  Kopfzeile sperrt auch hier nicht.
- **Die Vorschau sperrt nichts**, und das Sperren prüft das Postfach erneut: die
  Auswahl aus dem Portal allein sperrt keine Adresse.
- **Der Stand des stündlichen Abrufs bleibt unberührt**, das Postfach wird nur gelesen.
"""

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import delete, select

from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.demo_lead import DemoLead
from app.models.email_sperre import EmailSperre
from app.models.settings import SystemSetting
from app.models.user import User
from app.services import bounces
from tests.test_bounces import (  # noqa: F401 — Fixtures, per Import aktiviert
    _ZUGANG,
    _client,
    _imap_einrichten,
    _kopf,
    _postfach,
    _ruecklaeufer,
    reset_db_engine,
    sauber,
    superadmin,
)

ABSENDER = "noreply@convoyplan.example"
KONTO = "konto.tippfehler@bounce-test.example"
DEMO = "demo.tippfehler@bounce-test.example"
FREMD = "niemand@bounce-test.example"


def _alt(empfaenger: str, **kw) -> bytes:
    """Ein Rückläufer, wie er vor #790 kam: ohne Kopfzeile im Originalkopf."""
    return _ruecklaeufer(empfaenger, ref=None, **kw)


# ── Erkennen (ohne Datenbank) ────────────────────────────────────────────────

def test_ruecklaeufer_ohne_kopfzeile_wird_als_altbestand_erkannt():
    [fund] = bounces.auswerten_altbestand(_alt(KONTO), ABSENDER)
    assert fund.email == KONTO and fund.status == "5.1.1"
    assert fund.diagnose and "does not exist" in fund.diagnose
    # Der gewöhnliche Weg sperrt ihn weiterhin nicht.
    assert bounces.auswerten(_alt(KONTO)) == []


def test_absender_wird_ohne_gross_und_kleinschreibung_verglichen():
    assert bounces.auswerten_altbestand(_alt(KONTO), "NoReply@ConvoyPlan.example")


def test_anderer_absender_ist_kein_altbestand():
    assert bounces.auswerten_altbestand(_alt(KONTO), "mensch@convoyplan.example") == []


def test_ohne_absender_kein_altbestand():
    assert bounces.auswerten_altbestand(_alt(KONTO), "") == []


@pytest.mark.parametrize("aktion,status", [("delayed", "4.4.1"), ("failed", "4.2.2")])
def test_voruebergehendes_sperrt_auch_im_altbestand_nicht(aktion, status):
    assert bounces.auswerten_altbestand(_alt(KONTO, aktion=aktion, status=status), ABSENDER) == []


def test_mit_kopfzeile_ist_es_kein_altbestand():
    """Passend: der gewöhnliche Weg. Unpassend: nirgends."""
    assert bounces.auswerten_altbestand(_ruecklaeufer(KONTO), ABSENDER) == []
    falsch = _ruecklaeufer(KONTO, ref=bounces.referenz(FREMD))
    assert bounces.auswerten_altbestand(falsch, ABSENDER) == []


def test_empfaenger_muss_im_originalkopf_stehen():
    """Ein Bericht, der eine andere Adresse als gescheitert nennt, sperrt sie nicht."""
    roh = _alt(KONTO, final_recipient=DEMO)
    assert bounces.auswerten_altbestand(roh, ABSENDER) == []


def test_auch_mit_vollstaendiger_originalmail():
    assert bounces.auswerten_altbestand(_alt(KONTO, original_als="message/rfc822"), ABSENDER)


def test_altbestand_abruf_nur_lesend(monkeypatch):
    server = _postfach(monkeypatch, {1: _alt(KONTO), 2: _alt(DEMO)})
    mails = bounces.abholen_altbestand(_ZUGANG)
    assert len(mails) == 2 and server.readonly is True
    gesendet = " ".join(str(b) for b in server.befehle)
    assert "STORE" not in gesendet and "EXPUNGE" not in gesendet and "COPY" not in gesendet
    assert all("PEEK" in b[2] for b in server.befehle if b[0] == "FETCH")
    assert any(b[0] == "SEARCH" and b[2].startswith("SINCE ") for b in server.befehle)


# ── Mit Datenbank ────────────────────────────────────────────────────────────

@pytest.fixture
async def bekannte(sauber):
    """Ein Konto, eine Demo-Anfrage, ein eingestellter Absender."""
    async with AsyncSessionLocal() as db:
        konto = User(email=KONTO.upper(), hashed_password="x", is_active=True)
        lead = DemoLead(email=DEMO, org_slug=f"demo-{uuid.uuid4().hex[:8]}",
                        session_expires_at=datetime.now(timezone.utc))
        db.add_all([konto, lead])
        db.add(SystemSetting(key="smtp.from_email", value=ABSENDER))
        await db.commit()
    await _imap_einrichten()
    yield
    async with AsyncSessionLocal() as db:
        await db.execute(delete(User).where(User.id == konto.id))
        await db.execute(delete(DemoLead).where(DemoLead.id == lead.id))
        await db.execute(delete(SystemSetting).where(SystemSetting.key == "smtp.from_email"))
        await db.commit()


def _postfach_mit(*mails: bytes):
    return lambda z: list(mails)


async def test_vorschau_nennt_nur_bekannte_adressen_und_sperrt_nichts(bekannte):
    holen = _postfach_mit(_alt(KONTO), _alt(KONTO), _alt(DEMO), _alt(FREMD))
    async with AsyncSessionLocal() as db:
        eintraege = await bounces.altbestand(db, holen=holen)

    nach_adresse = {e.email: e for e in eintraege}
    assert set(nach_adresse) == {KONTO, DEMO}
    assert nach_adresse[KONTO].bekannt_als == ["konto"] and nach_adresse[KONTO].anzahl == 2
    assert nach_adresse[DEMO].bekannt_als == ["demo"]
    assert not any(e.schon_gesperrt for e in eintraege)
    async with AsyncSessionLocal() as db:
        assert await bounces.ist_gesperrt(db, KONTO) is None


async def test_sperren_nur_was_ausgewaehlt_und_bestaetigt_ist(bekannte):
    holen = _postfach_mit(_alt(KONTO), _alt(DEMO))
    async with AsyncSessionLocal() as db:
        # FREMD ist ausgewählt, steht aber nicht im Postfach-Befund — die Auswahl allein sperrt nichts.
        neu = await bounces.altbestand_sperren(db, {KONTO.upper(), FREMD}, holen=holen)
    assert neu == [KONTO]
    async with AsyncSessionLocal() as db:
        assert (await bounces.ist_gesperrt(db, KONTO)).status == "5.1.1"
        assert await bounces.ist_gesperrt(db, DEMO) is None
        assert await bounces.ist_gesperrt(db, FREMD) is None

    # Ein zweiter Lauf zählt nicht hoch — dieselben alten Rückläufer.
    async with AsyncSessionLocal() as db:
        assert await bounces.altbestand_sperren(db, {KONTO}, holen=holen) == []
        eintraege = await bounces.altbestand(db, holen=holen)
    assert {e.email: e.schon_gesperrt for e in eintraege} == {KONTO: True, DEMO: False}
    async with AsyncSessionLocal() as db:
        assert (await bounces.ist_gesperrt(db, KONTO)).anzahl == 1


async def test_stand_des_stuendlichen_abrufs_bleibt(bekannte):
    async with AsyncSessionLocal() as db:
        # Das Einrichten hat die Schlüssel schon angelegt (leer).
        await bounces._schreiben(db, {"imap.uidvalidity": "77", "imap.last_uid": "42"})
        await db.commit()
    async with AsyncSessionLocal() as db:
        await bounces.altbestand_sperren(db, {KONTO}, holen=_postfach_mit(_alt(KONTO)))
    async with AsyncSessionLocal() as db:
        stand = await bounces.stand(db)
    assert stand["imap.uidvalidity"] == "77" and stand["imap.last_uid"] == "42"
    assert not stand.get("imap.letzte_sperren")


async def test_ohne_absender_meldet_es_einen_fehler(sauber):
    await _imap_einrichten()
    async with AsyncSessionLocal() as db:
        with pytest.raises(bounces.AltbestandFehler) as fehler:
            await bounces.altbestand(db, holen=_postfach_mit(_alt(KONTO)))
    assert fehler.value.status_code == 400


async def test_postfach_nicht_erreichbar_ist_502(bekannte):
    def _kaputt(z):
        raise TimeoutError("weg")

    async with AsyncSessionLocal() as db:
        with pytest.raises(bounces.AltbestandFehler) as fehler:
            await bounces.altbestand(db, holen=_kaputt)
    assert fehler.value.status_code == 502


# ── Durch die App ────────────────────────────────────────────────────────────

async def test_portal_vorschau_und_sperren_mit_audit(bekannte, superadmin, monkeypatch):
    monkeypatch.setattr(bounces, "abholen_altbestand", lambda z, tage=365: [_alt(KONTO), _alt(DEMO)])

    async with await _client() as c:
        r = await c.post("/api/admin/settings/imap/altbestand", headers=_kopf(superadmin))
        assert r.status_code == 200
        assert {e["email"] for e in r.json()} == {KONTO, DEMO}

        r = await c.post("/api/admin/settings/imap/altbestand/sperren", headers=_kopf(superadmin),
                         json={"adressen": [DEMO]})
        assert r.status_code == 200
        assert r.json() == {"gesperrt": 1, "adressen": [DEMO]}

        r = await c.post("/api/admin/settings/imap/altbestand/sperren", headers=_kopf(superadmin),
                         json={"adressen": []})
        assert r.status_code == 422

    async with AsyncSessionLocal() as db:
        assert await bounces.ist_gesperrt(db, DEMO) is not None
        assert await bounces.ist_gesperrt(db, KONTO) is None
        eintrag = (await db.execute(
            select(AuditLog).where(AuditLog.action == "email.sperre.altbestand")
            .order_by(AuditLog.created_at.desc()).limit(1)
        )).scalar_one()
        assert eintrag.detail == {"emails": [DEMO]}
        await db.execute(delete(AuditLog).where(AuditLog.id == eintrag.id))
        await db.execute(delete(EmailSperre).where(EmailSperre.email == DEMO))
        await db.commit()


async def test_nur_fuer_superadmins(bekannte):
    async with await _client() as c:
        r = await c.post("/api/admin/settings/imap/altbestand")
        assert r.status_code == 401
