"""Rückläufer im Absenderpostfach auswerten und die Adresse sperren.

Gemeldet: Im Absenderpostfach lagen regelmäßig „Undelivered Mail Returned to
Sender". Die Plausibilitätsprüfung fängt kaputte Domains ab, aber nicht ein
falsches Postfach bei einem echten Anbieter — das sagt nur der Rückläufer.

Die Zusagen:
- **Gesperrt wird nur nach einem endgültigen Rückläufer** (RFC 3464, `failed`,
  5.x.x), nie nach „Delayed Mail" oder 4.x.x.
- **Nur zu Mails von ConvoyPlan.** Ohne passende `X-ConvoyPlan-Ref` im
  Originalkopf zählt kein Rückläufer — eine Mail, die ein Mensch aus demselben
  Postfach schrieb, sperrt nichts, ein gefälschter Rückläufer auch nicht.
- **Das Postfach wird nur gelesen**: `EXAMINE`, `BODY.PEEK`, kein `STORE`.
- **Eine gesperrte Adresse bekommt keine Mail mehr**, und wer sie anschreiben
  will, liest warum.
"""

import uuid
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from unittest.mock import AsyncMock

import jwt as _jwt
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.config import settings
from app.database import AsyncSessionLocal, engine
from app.models.email_sperre import EmailSperre
from app.models.settings import SystemSetting
from app.models.user import User
from app.services import bounces
from app.services import email as email_svc
from app.services.crypto import decrypt_secret


# ── Rückläufer bauen, wie Postfix sie schickt ────────────────────────────────

def _ruecklaeufer(
    empfaenger: str = "max.musterman@gmail.com",
    *,
    aktion: str = "failed",
    status: str = "5.1.1",
    ref: str | None = "passend",
    original_als: str = "text/rfc822-headers",
    original_recipient: str | None = None,
    final_recipient: str | None = None,
) -> bytes:
    if ref == "passend":
        ref = bounces.referenz(empfaenger)
    kopf = (
        "From: ConvoyPlan <noreply@convoyplan.example>\n"
        f"To: {empfaenger}\n"
        "Subject: Wie war die Demo?\n"
        + (f"{bounces.KOPFZEILE}: {ref}\n" if ref else "")
        + "\n"
    )
    pro_empfaenger = (
        f"Final-Recipient: rfc822; {final_recipient or empfaenger}\n"
        + (f"Original-Recipient: rfc822;{original_recipient}\n" if original_recipient else "")
        + f"Action: {aktion}\n"
        f"Status: {status}\n"
        "Remote-MTA: dns; gmail-smtp-in.l.google.com\n"
        f"Diagnostic-Code: smtp; 550-{status} The email account that you tried to reach does not exist.\n"
    )
    if original_als == "message/rfc822":
        original = (
            "Content-Type: message/rfc822\n\n" + kopf + "Hallo,\nwie war die Demo?\n"
        )
    else:
        original = "Content-Type: text/rfc822-headers\n\n" + kopf
    roh = (
        "From: MAILER-DAEMON@smtp02-ext3.udag.de (Mail Delivery System)\n"
        "To: noreply@convoyplan.example\n"
        "Subject: Undelivered Mail Returned to Sender\n"
        "MIME-Version: 1.0\n"
        'Content-Type: multipart/report; report-type=delivery-status; boundary="GRENZE"\n'
        "\n"
        "--GRENZE\n"
        "Content-Type: text/plain; charset=us-ascii\n\n"
        "This is the mail system at host smtp02-ext3.udag.de.\n\n"
        "I'm sorry to have to inform you that your message could not\n"
        "be delivered to one or more recipients.\n\n"
        "--GRENZE\n"
        "Content-Type: message/delivery-status\n\n"
        "Reporting-MTA: dns; smtp02-ext3.udag.de\n"
        "Arrival-Date: Sun, 22 Nov 2026 10:00:00 +0100\n"
        "\n"
        + pro_empfaenger
        + "\n--GRENZE\n"
        + original
        + "\n--GRENZE--\n"
    )
    return roh.encode()


# ── Erkennen (ohne Netz, ohne Datenbank) ─────────────────────────────────────

def test_endgueltiger_ruecklaeufer_wird_erkannt():
    [fund] = bounces.auswerten(_ruecklaeufer())
    assert fund.email == "max.musterman@gmail.com"
    assert fund.status == "5.1.1"
    assert "does not exist" in fund.diagnose


def test_auch_mit_vollstaendiger_originalmail():
    assert bounces.auswerten(_ruecklaeufer(original_als="message/rfc822"))


@pytest.mark.parametrize("aktion, status", [("delayed", "4.4.1"), ("failed", "4.2.2"), ("delivered", "2.0.0")])
def test_voruebergehendes_sperrt_nicht(aktion, status):
    """„Delayed Mail" und ein volles Postfach sind heute so, morgen nicht mehr."""
    assert bounces.auswerten(_ruecklaeufer(aktion=aktion, status=status)) == []


def test_ohne_kopfzeile_von_convoyplan_kein_fund():
    """Ein Rückläufer zu einer Mail, die ein Mensch aus diesem Postfach schrieb."""
    assert bounces.auswerten(_ruecklaeufer(ref=None)) == []


def test_kopfzeile_zu_einer_anderen_adresse_zaehlt_nicht():
    """Ein gefälschter Rückläufer sperrt keine Adresse, an die nie etwas ging."""
    fremd = bounces.referenz("jemand.anderes@example.org")
    assert bounces.auswerten(_ruecklaeufer(ref=fremd)) == []


def test_weitergeleitet_zaehlt_die_urspruengliche_adresse():
    """Ging die Mail an a@ und wurde nach b@ weitergeleitet, sperren wir a@ —
    an a@ haben wir geschrieben."""
    roh = _ruecklaeufer(
        "max@feuerwehr.de", final_recipient="max@privat.example", original_recipient="max@feuerwehr.de",
    )
    [fund] = bounces.auswerten(roh)
    assert fund.email == "max@feuerwehr.de"


def test_gewoehnliche_mail_ist_kein_ruecklaeufer():
    msg = EmailMessage()
    msg["Subject"] = "Undelivered Mail Returned to Sender"
    msg.set_content("Kein Bericht, nur Text.")
    assert bounces.auswerten(msg.as_bytes()) == []
    assert bounces.auswerten(b"\x00\xffkaputt") == []


def test_referenz_haengt_nicht_an_gross_und_kleinschreibung():
    assert bounces.referenz(" Max@Example.ORG ") == bounces.referenz("max@example.org")
    assert bounces.referenz("max@example.org") != bounces.referenz("moritz@example.org")


# ── Abrufen: nur lesen ───────────────────────────────────────────────────────

class _FalschesImap:
    """Antwortet wie ein IMAP-Server und schreibt mit, was verlangt wurde."""

    def __init__(self, mails: dict[int, bytes], uidvalidity: str = "77"):
        self.mails = mails
        self.uidvalidity = uidvalidity
        self.befehle: list[tuple] = []
        self.readonly = None

    def login(self, user, pw):
        self.befehle.append(("LOGIN", user))
        return "OK", [b"ok"]

    def select(self, ordner, readonly=False):
        self.readonly = readonly
        self.befehle.append(("SELECT", ordner))
        return "OK", [str(len(self.mails)).encode()]

    def response(self, code):
        return code, [self.uidvalidity.encode()]

    def uid(self, befehl, *args):
        self.befehle.append((befehl,) + args)
        if befehl == "SEARCH":
            kriterium = args[1]
            if kriterium.startswith("UID "):
                ab = int(kriterium.split()[1].split(":")[0])
                uids = [u for u in self.mails if u >= ab] or [max(self.mails)]
            else:
                uids = list(self.mails)
            return "OK", [" ".join(str(u) for u in sorted(uids)).encode()]
        if befehl == "FETCH":
            menge, teile = args
            antwort = []
            for u in (int(x) for x in menge.split(",")):
                roh = self.mails[u]
                if "HEADER.FIELDS" in teile:
                    kopf = next(
                        (z for z in roh.split(b"\n") if z.lower().startswith(b"content-type")), b""
                    )
                    antwort += [(f"{u} (UID {u} BODY[HEADER.FIELDS (CONTENT-TYPE)] {{{len(kopf)}}}".encode(), kopf), b")"]
                else:
                    antwort += [(f"{u} (UID {u} BODY[] {{{len(roh)}}}".encode(), roh), b")"]
            return "OK", antwort
        raise AssertionError(f"unerwarteter Befehl {befehl}")

    def logout(self):
        self.befehle.append(("LOGOUT",))


_ZUGANG = bounces.Zugang("imap.example", 993, "postfach", "geheim", "ssl", "INBOX")


def _postfach(monkeypatch, mails, **kw) -> _FalschesImap:
    server = _FalschesImap(mails, **kw)
    monkeypatch.setattr(bounces, "_verbinden", lambda z: server)
    return server


def test_abruf_nur_lesend_und_nur_berichte(monkeypatch):
    normal = EmailMessage()
    normal["Subject"] = "Dienstplan"
    normal.set_content("Hallo")
    server = _postfach(monkeypatch, {1: normal.as_bytes(), 2: _ruecklaeufer(), 3: normal.as_bytes()})

    abruf = bounces.abholen(_ZUGANG, "", 0)

    assert server.readonly is True
    assert abruf.uidvalidity == "77"
    assert abruf.letzte_uid == 3
    assert len(abruf.mails) == 1
    gesendet = " ".join(str(b) for b in server.befehle)
    assert "STORE" not in gesendet and "EXPUNGE" not in gesendet and "COPY" not in gesendet
    # Vollständig abgerufen wird nur der Rückläufer, und nur mit PEEK.
    voll = [b for b in server.befehle if b[0] == "FETCH" and "HEADER" not in b[2]]
    assert voll == [("FETCH", "2", "(BODY.PEEK[])")]
    # Erster Durchgang: nicht das ganze Postfach, sondern die letzten Wochen.
    assert any(b[0] == "SEARCH" and b[2].startswith("SINCE ") for b in server.befehle)


def test_naechster_abruf_setzt_hinter_der_letzten_uid_an(monkeypatch):
    server = _postfach(monkeypatch, {5: _ruecklaeufer()})
    abruf = bounces.abholen(_ZUGANG, "77", 5)
    # `5:*` liefert die 5 noch einmal — sie zählt nicht als neu.
    assert abruf.mails == [] and abruf.letzte_uid == 5
    assert ("SEARCH", None, "UID 6:*") in server.befehle


def test_neue_uidvalidity_faengt_von_vorn_an(monkeypatch):
    server = _postfach(monkeypatch, {1: _ruecklaeufer()}, uidvalidity="99")
    abruf = bounces.abholen(_ZUGANG, "77", 500)
    assert abruf.uidvalidity == "99" and len(abruf.mails) == 1
    assert any(b[0] == "SEARCH" and b[2].startswith("SINCE ") for b in server.befehle)


# ── Mit Datenbank ────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
async def reset_db_engine():
    yield
    await engine.dispose()


_IMAP_KEYS = bounces.IMAP_SCHLUESSEL + bounces.STAND_SCHLUESSEL


@pytest.fixture
async def sauber():
    async def _weg():
        async with AsyncSessionLocal() as db:
            await db.execute(delete(EmailSperre).where(EmailSperre.email.like("%@bounce-test.example")))
            await db.execute(delete(SystemSetting).where(SystemSetting.key.in_(_IMAP_KEYS)))
            await db.commit()

    await _weg()
    yield
    await _weg()


ADRESSE = "max.musterman@bounce-test.example"


async def _imap_einrichten():
    async with AsyncSessionLocal() as db:
        await bounces.einstellungen_speichern(db, {
            "imap.host": "imap.example", "imap.port": "993", "imap.username": "postfach",
            "imap.use_tls": "ssl", "imap.folder": "INBOX",
        }, "geheim")


async def test_durchgang_sperrt_und_merkt_sich_den_stand(sauber):
    await _imap_einrichten()
    aufrufe = []

    def _holen(z, uv, letzte):
        aufrufe.append((uv, letzte))
        if letzte == 0:
            return bounces.Abruf("77", 12, [_ruecklaeufer(ADRESSE)])
        return bounces.Abruf("77", letzte, [])

    async with AsyncSessionLocal() as db:
        assert await bounces.durchgang(db, holen=_holen) == {"konfiguriert": True, "gesperrt": 1, "fehler": None}
    async with AsyncSessionLocal() as db:
        await bounces.durchgang(db, holen=_holen)

    assert aufrufe == [("", 0), ("77", 12)]
    async with AsyncSessionLocal() as db:
        sperre = await bounces.ist_gesperrt(db, ADRESSE.upper())
        assert sperre is not None and sperre.status == "5.1.1" and sperre.anzahl == 1
        stand = await bounces.stand(db)
        assert stand["imap.letzter_fehler"] == ""
        assert stand["imap.letzte_sperren"] == "0"


async def test_zweiter_ruecklaeufer_zaehlt_hoch(sauber):
    await _imap_einrichten()
    for _ in range(2):
        async with AsyncSessionLocal() as db:
            await bounces.durchgang(db, holen=lambda z, uv, l: bounces.Abruf("1", l + 1, [_ruecklaeufer(ADRESSE)]))
    async with AsyncSessionLocal() as db:
        assert (await bounces.ist_gesperrt(db, ADRESSE)).anzahl == 2


async def test_fehler_wird_vermerkt_und_nichts_gesperrt(sauber):
    await _imap_einrichten()

    def _kaputt(z, uv, letzte):
        raise TimeoutError("timed out")

    async with AsyncSessionLocal() as db:
        ergebnis = await bounces.durchgang(db, holen=_kaputt)
    assert ergebnis["fehler"] == "IMAP-Server nicht erreichbar (TimeoutError)"
    async with AsyncSessionLocal() as db:
        assert (await bounces.stand(db))["imap.letzter_fehler"].startswith("IMAP-Server nicht erreichbar")


async def test_ohne_imap_passiert_nichts(sauber):
    async with AsyncSessionLocal() as db:
        assert (await bounces.durchgang(db, holen=None))["konfiguriert"] is False


async def test_passwort_liegt_verschluesselt_und_leer_heisst_behalten(sauber):
    await _imap_einrichten()
    async with AsyncSessionLocal() as db:
        gespeichert = (await db.execute(
            select(SystemSetting.value).where(SystemSetting.key == "imap.password")
        )).scalar_one()
        assert gespeichert != "geheim" and decrypt_secret(gespeichert) == "geheim"
        await bounces.einstellungen_speichern(db, {"imap.host": "imap.example", "imap.username": "postfach",
                                                   "imap.folder": "INBOX"}, None)
        assert (await bounces.zugang(db)).password == "geheim"


async def test_anderes_postfach_faengt_von_vorn_an(sauber):
    await _imap_einrichten()
    async with AsyncSessionLocal() as db:
        await bounces.durchgang(db, holen=lambda z, uv, l: bounces.Abruf("77", 40, []))
        await bounces.einstellungen_speichern(db, {"imap.host": "imap.anders.example", "imap.username": "postfach",
                                                   "imap.folder": "INBOX"}, None)
        assert (await bounces.stand(db)).get("imap.last_uid") == ""


async def test_gesperrte_adresse_bekommt_keine_mail(sauber, monkeypatch):
    async with AsyncSessionLocal() as db:
        await bounces.sperren(db, bounces.Ruecklaeufer(ADRESSE, "5.1.1", None))
        await db.commit()
    smtp = AsyncMock()
    monkeypatch.setattr(email_svc.aiosmtplib, "SMTP", smtp)
    async with AsyncSessionLocal() as db:
        with pytest.raises(email_svc.AdresseGesperrt, match="5.1.1"):
            await email_svc.send_update_notification(db, ADRESSE, "Betreff", "<p>x</p>")
    smtp.assert_not_called()


async def test_jede_mail_traegt_die_referenz(sauber, monkeypatch):
    gesendet = []

    class _Smtp:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def login(self, *a):
            pass

        async def send_message(self, msg):
            gesendet.append(msg)

    monkeypatch.setattr(email_svc.aiosmtplib, "SMTP", _Smtp)
    monkeypatch.setattr(email_svc, "_get_smtp_settings", AsyncMock(return_value={"smtp.host": "smtp.example"}))
    async with AsyncSessionLocal() as db:
        await email_svc.send_update_notification(db, "Moritz@bounce-test.example", "Betreff", "<p>x</p>")
    assert gesendet[0][bounces.KOPFZEILE] == bounces.referenz("moritz@bounce-test.example")


async def test_alte_sperren_verfallen(sauber):
    async with AsyncSessionLocal() as db:
        db.add(EmailSperre(email=ADRESSE, status="5.1.1",
                           zuletzt_at=datetime.now(timezone.utc) - timedelta(days=400)))
        await db.commit()
        assert await bounces.alte_sperren_loeschen(db, 365) >= 1
        await db.commit()
        assert await bounces.ist_gesperrt(db, ADRESSE) is None


# ── Durch die App ────────────────────────────────────────────────────────────

@pytest.fixture
async def superadmin():
    async with AsyncSessionLocal() as db:
        user = User(email=f"bounce-{uuid.uuid4().hex[:8]}@test.invalid", hashed_password="x",
                    is_active=True, is_superadmin=True)
        db.add(user)
        await db.commit()
        await db.refresh(user)
    yield user
    async with AsyncSessionLocal() as db:
        await db.execute(delete(User).where(User.id == user.id))
        await db.commit()


def _kopf(user: User) -> dict:
    claims = {"sub": str(user.id), "exp": datetime.now(timezone.utc) + timedelta(hours=1),
              "typ": "access", "tv": user.token_version, "is_superadmin": True}
    return {"Authorization": f"Bearer {_jwt.encode(claims, settings.jwt_secret, algorithm=settings.jwt_algorithm)}"}


async def _client():
    from app.main import app
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_einstellungen_verraten_das_passwort_nicht(sauber, superadmin):
    async with await _client() as c:
        r = await c.put("/api/admin/settings/imap", headers=_kopf(superadmin), json={
            "host": "imap.example", "port": 993, "username": "postfach", "password": "geheim",
            "use_tls": "ssl", "folder": "INBOX",
        })
        assert r.status_code == 204
        r = await c.get("/api/admin/settings/imap", headers=_kopf(superadmin))
    daten = r.json()
    assert daten["configured"] is True and daten["password_set"] is True
    assert "geheim" not in r.text


async def test_sperrliste_zeigen_und_entsperren(sauber, superadmin):
    async with AsyncSessionLocal() as db:
        await bounces.sperren(db, bounces.Ruecklaeufer(ADRESSE, "5.1.1", "user unknown"))
        await db.commit()
    async with await _client() as c:
        liste = (await c.get("/api/admin/email-sperren", headers=_kopf(superadmin))).json()
        [eintrag] = [e for e in liste if e["email"] == ADRESSE]
        assert eintrag["status"] == "5.1.1" and eintrag["diagnose"] == "user unknown"
        r = await c.delete(f"/api/admin/email-sperren/{eintrag['id']}", headers=_kopf(superadmin))
        assert r.status_code == 204
    async with AsyncSessionLocal() as db:
        assert await bounces.ist_gesperrt(db, ADRESSE) is None


async def test_passwort_an_gesperrte_adresse_sagt_warum(sauber, superadmin):
    async with AsyncSessionLocal() as db:
        ziel = User(email=ADRESSE, hashed_password="x", is_active=True)
        db.add(ziel)
        await bounces.sperren(db, bounces.Ruecklaeufer(ADRESSE, "5.1.1", None))
        await db.commit()
        await db.refresh(ziel)
    try:
        async with await _client() as c:
            r = await c.post(f"/api/admin/users/{ziel.id}/send-password", headers=_kopf(superadmin))
        assert r.status_code == 409
        assert "Rückläufer" in r.json()["detail"]
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(User).where(User.id == ziel.id))
            await db.commit()


async def test_smtp_passwort_bleibt_beim_speichern_ohne_neues(sauber, superadmin):
    """Das Formular verspricht „leer lassen = nicht ändern"."""
    werte = {"host": "smtp.example", "port": 587, "username": "u", "from_email": "a@b.example",
             "from_name": "ConvoyPlan", "use_tls": "starttls"}
    try:
        async with await _client() as c:
            await c.put("/api/admin/settings/smtp", headers=_kopf(superadmin), json={**werte, "password": "pw1"})
            await c.put("/api/admin/settings/smtp", headers=_kopf(superadmin), json={**werte, "password": ""})
            daten = (await c.get("/api/admin/settings/smtp", headers=_kopf(superadmin))).json()
        assert daten["password_set"] is True
        async with AsyncSessionLocal() as db:
            assert (await db.execute(
                select(SystemSetting.value).where(SystemSetting.key == "smtp.password")
            )).scalar_one() == "pw1"
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(SystemSetting).where(SystemSetting.key.like("smtp.%")))
            await db.commit()
