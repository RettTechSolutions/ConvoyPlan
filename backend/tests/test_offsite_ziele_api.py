"""Ziele der Kopie außer Haus im Portal: Wartezeit, erneut anmelden, Mail an alle Superadmins.

Alles, womit Daten das Haus verlassen könnten (Ziel anlegen, Zugang ändern, Löschen auf
``server``, Aufbewahrung am Ziel senken), wartet 24 h, verlangt eine frische Bestätigung
und wird **vorher** allen Superadmins gemailt; ohne Mailversand gibt es den Auftrag nicht.
Zugangsdaten gehen genau einmal hindurch — in die Auftragsdatei an den Updater, nie in
Antwort, Log, Audit oder Mail. Echte Datenbank, echter Spiegel, Versand gestellt.
"""
import base64
import json
import logging
import pathlib
import re
import subprocess
import uuid
from datetime import datetime, timedelta, timezone

import bcrypt
import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.api.routes import admin as admin_routes
from app.api.routes.auth import create_token
from app.database import AsyncSessionLocal, engine
from app.models.audit_log import AuditLog
from app.models.settings import SystemSetting
from app.models.user import User
from app.services import (
    audit,
    email,
    offsite_ziele,
    onedrive,
    region_switch,
    sicherung,
    sicherung_auftrag,
    sicherung_bestaetigung,
    sicherung_lauf,
    sicherung_mail,
)

PASSWORT = "Offsite-Passwort-2026!"
GEHEIM = "GEHEIM-Q1"
ACCESS = "AKIAZUGANG77"
SKRIPT = pathlib.Path(__file__).resolve().parents[2] / "docker" / "updater" / "sicherung.sh"
ZIEL_ID = "zabc1234"
CRYPT = {"crypt_passwort": "Crypt-Passwort-0123456789", "crypt_salt": "Crypt-Salz-0123456789"}


@pytest.fixture(autouse=True)
async def reset_db_engine():
    yield
    await engine.dispose()


@pytest.fixture
def pfade(tmp_path, monkeypatch):
    monkeypatch.setattr(sicherung, "SPIEGEL", str(tmp_path / "sicherung.json"))
    monkeypatch.setattr(sicherung, "TRIGGER", str(tmp_path / "backup-trigger"))
    monkeypatch.setattr(admin_routes, "TRIGGER_FILE", str(tmp_path / "trigger"))
    monkeypatch.setattr(sicherung_auftrag, "AUFTRAEGE_DIR", str(tmp_path / "auftraege"))
    monkeypatch.setattr(region_switch, "is_busy", lambda: False)
    return tmp_path


@pytest.fixture
def post(monkeypatch):
    """Gestellter Versand: SMTP eingerichtet, jede Mail landet in der Liste."""
    gesendet: list[dict] = []
    fehler: dict[str, Exception] = {}

    async def smtp(db):
        return post.smtp

    async def senden(db, an, betreff, inhalt):
        if an in fehler:
            raise fehler[an]
        gesendet.append({"an": an, "betreff": betreff, "html": inhalt})

    post.smtp = True
    post.gesendet = gesendet
    post.fehler = fehler
    monkeypatch.setattr(email, "is_smtp_configured", smtp)
    monkeypatch.setattr(email, "send_update_notification", senden)
    return post


@pytest.fixture
async def konten():
    marker = uuid.uuid4().hex[:8]
    hashed = bcrypt.hashpw(PASSWORT.encode(), bcrypt.gensalt(4)).decode()
    async with AsyncSessionLocal() as db:
        admin = User(email=f"offsite-{marker}@test.invalid", hashed_password=hashed, is_superadmin=True)
        anderer = User(email=f"offsite-anderer-{marker}@test.invalid", hashed_password=hashed,
                       is_superadmin=True)
        db.add_all([admin, anderer])
        await db.commit()
        await db.refresh(admin)
        await db.refresh(anderer)
    yield {"admin": admin, "anderer": anderer}
    async with AsyncSessionLocal() as db:
        ids = [admin.id, anderer.id]
        await db.execute(delete(AuditLog).where(AuditLog.actor_id.in_(ids)))
        await db.execute(delete(User).where(User.id.in_(ids)))
        await db.commit()


def _client() -> AsyncClient:
    from app.main import app

    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def _login(user: User) -> str:
    return create_token(str(user.id), True, token_version=user.token_version)


def _kopf(token: str, bestaetigung: str | None = None) -> dict:
    h = {"Authorization": f"Bearer {token}"}
    if bestaetigung:
        h[sicherung_bestaetigung.HEADER] = bestaetigung
    return h


async def _bestaetigung(login: str) -> str:
    async with _client() as c:
        r = await c.post("/api/admin/sicherung/bestaetigen", json={"passwort": PASSWORT}, headers=_kopf(login))
    assert r.status_code == 200, r.text
    return r.json()["bestaetigung"]


def _jetzt_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ziel(**kw) -> dict:
    z = {"id": ZIEL_ID, "name": "Büro-S3", "art": "s3", "modus": "anbieter", "aufbewahrung_tage": 30,
         "pausiert": False, "aktiv_ab": None, "aenderung_ab": None, "hostkey": None, "angelegt_von": None}
    z.update(kw)
    return z


# Was der Updater ausführt (``auftraege`` im Spiegel, _auftraege_json in sicherung.sh).
ALLE_AUFTRAEGE = ["einbinden", "verzeichnis", "zeitplan", "ziel_anlegen", "ziel_aendern",
                  "ziel_pausieren", "ziel_fortsetzen", "ziel_entfernen", "ziel_abbrechen"]


def _spiegel(pfade, ziele=None, aktiviert=None, **kw):
    s = {"eingebunden": True, "grund": None, "gespiegelt_at": _jetzt_iso(), "auftraege": ALLE_AUFTRAEGE,
         "index": {"ziel": "/srv/b", "aufbewahrung_tage": 14, "sicherungen": []},
         "letzter_lauf": None, "laeuft": None,
         "einbinden": {"moeglich": True, "grund": None, "installation": "/opt/convoyplan", "ziel": "/srv/b"},
         "offsite": {"eingerichtet": True, "grund": None, "status": None, "laeuft": None, "verwaist": False,
                     "hold_max_s": 21600, "ziele": [_ziel()] if ziele is None else ziele,
                     "aktiviert": aktiviert or []}}
    s.update(kw)
    (pfade / "sicherung.json").write_text(json.dumps(s))


def _auftraege(pfade):
    d = pfade / "auftraege"
    return sorted(p for p in d.glob("*.json") if not p.name.endswith(".ergebnis.json")) if d.exists() else []


def _gelesen(datei) -> dict:
    return {k: base64.b64decode(v).decode() for k, v in json.loads(datei.read_text()).items()}


def _s3(**kw) -> dict:
    z = {"endpoint": "https://s3.eu-central-1.example.net", "bucket": "convoy-backup/instanz",
         "region": "eu-central-1", "access_key": ACCESS, "secret_key": GEHEIM}
    z.update(kw)
    return z


def _anlegen_koerper(**kw) -> dict:
    k = {"name": "Büro-S3", "art": "s3", "loeschen": "anbieter", "aufbewahrung_tage": 30, **CRYPT, "s3": _s3()}
    k.update(kw)
    return k


async def _anlegen(login, bestaetigung, koerper):
    async with _client() as c:
        return await c.post("/api/admin/sicherung/offsite/ziele", json=koerper, headers=_kopf(login, bestaetigung))


async def _aendern(login, bestaetigung, koerper, ziel_id=ZIEL_ID):
    async with _client() as c:
        return await c.patch(f"/api/admin/sicherung/offsite/ziele/{ziel_id}", json=koerper,
                             headers=_kopf(login, bestaetigung))


async def _audit(user: User) -> list[AuditLog]:
    async with AsyncSessionLocal() as db:
        return list((await db.execute(
            select(AuditLog).where(AuditLog.actor_id == user.id).order_by(AuditLog.created_at)
        )).scalars().all())


def _an(post, *users) -> list[dict]:
    adressen = {u.email for u in users}
    return [m for m in post.gesendet if m["an"] in adressen]


# ── Regeln ohne App ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("alt, aenderung, zugang, erwartet", [
    ({"modus": "server", "aufbewahrung_tage": 30}, {}, True, True),                      # Zugang
    ({"modus": "anbieter", "aufbewahrung_tage": 30}, {"loeschen": "server"}, False, True),
    ({"modus": "server", "aufbewahrung_tage": 30}, {"loeschen": "anbieter"}, False, False),
    ({"modus": "server", "aufbewahrung_tage": 30}, {"aufbewahrung_tage": 7}, False, True),
    ({"modus": "server", "aufbewahrung_tage": 30}, {"aufbewahrung_tage": 30}, False, False),
    ({"modus": "server", "aufbewahrung_tage": 30}, {"aufbewahrung_tage": 60}, False, False),
    ({"modus": None, "aufbewahrung_tage": 30}, {}, False, True),                         # unbekannt
    ({"aufbewahrung_tage": 30}, {"loeschen": "anbieter"}, False, True),                  # fehlt
    ({"modus": "kaputt", "aufbewahrung_tage": 30}, {}, False, True),
    ({"modus": "server", "aufbewahrung_tage": None}, {}, False, True),                   # nicht numerisch
    ({"modus": "server", "aufbewahrung_tage": "30"}, {"aufbewahrung_tage": 60}, False, True),
    ({"modus": "server", "aufbewahrung_tage": True}, {}, False, True),
    ({"modus": "server", "aufbewahrung_tage": 30}, {"name": "Neu"}, False, False),
])
def test_braucht_wartezeit(alt, aenderung, zugang, erwartet):
    assert offsite_ziele.braucht_wartezeit(alt, aenderung, zugang) is erwartet


def test_ziel_host():
    assert offsite_ziele.ziel_host("s3", {"endpoint": None}) == "s3.amazonaws.com"
    assert offsite_ziele.ziel_host("s3", {"endpoint": "minio.example.org:9000"}) == "minio.example.org"
    assert offsite_ziele.ziel_host("webdav", {"url": "https://cloud.example.org/remote.php/dav"}) \
        == "cloud.example.org"
    assert offsite_ziele.ziel_host("sftp", {"host": "backup.example.org"}) == "backup.example.org"
    assert offsite_ziele.ziel_host("onedrive", {"paket": "x"}) is None


def test_mails_escapen():
    for betreff, inhalt in (
        offsite_ziele.mail_beantragt("<b>a@x</b>", "s3", "<script>x</script>", "h<o>st", "2026-12-10T12:00:00Z"),
        offsite_ziele.mail_aktiv("s3", "<script>x</script>", False),
        offsite_ziele.mail_pausiert("<b>a@x</b>", "s3", "<script>x</script>"),
        offsite_ziele.mail_entfernt("<b>a@x</b>", "s3", "<script>x</script>"),
        offsite_ziele.mail_abgebrochen("<b>a@x</b>", "s3", "<script>x</script>"),
    ):
        assert "<script>" not in inhalt and "<b>a@x" not in inhalt
        assert "&lt;script&gt;" in inhalt
        assert "\n" not in betreff
        assert "Admin → System → Sicherung" in inhalt and "/admin" in inhalt


# ── Wartezeit und Bestätigung ────────────────────────────────────────────────

async def test_wartezeit_faelle_ohne_bestaetigung_403(konten, pfade, post):
    _spiegel(pfade)
    login = _login(konten["admin"])
    r = await _anlegen(login, None, _anlegen_koerper())
    assert r.status_code == 403 and r.json()["detail"]["grund"] == "bestaetigung_noetig"
    for koerper in ({"s3": _s3()}, {"loeschen": "server"}, {"aufbewahrung_tage": 7}):
        r = await _aendern(login, None, koerper)
        assert r.status_code == 403, (koerper, r.text)
        assert r.json()["detail"]["grund"] == "bestaetigung_noetig"
        assert GEHEIM not in r.text
    assert _auftraege(pfade) == []
    assert post.gesendet == []


async def test_anlegen_ohne_smtp_409_kein_mailversand(konten, pfade, post):
    _spiegel(pfade)
    post.smtp = False
    login = _login(konten["admin"])
    r = await _anlegen(login, await _bestaetigung(login), _anlegen_koerper())
    assert r.status_code == 409
    assert r.json()["detail"]["grund"] == "kein_mailversand"
    assert _auftraege(pfade) == []
    assert not [a for a in await _audit(konten["admin"]) if a.action == audit.OFFSITE_ZIEL_BEANTRAGT]


async def test_anlegen_mail_teilweise_kein_auftrag(konten, pfade, post):
    _spiegel(pfade)
    post.fehler[konten["anderer"].email] = RuntimeError("SMTP 451")
    login = _login(konten["admin"])
    r = await _anlegen(login, await _bestaetigung(login), _anlegen_koerper())
    assert r.status_code == 409 and r.json()["detail"]["grund"] == "kein_mailversand"
    assert _auftraege(pfade) == []
    # Auch eine gesperrte Adresse (Rückläufer) ist ein Fehlschlag.
    post.fehler[konten["anderer"].email] = email.AdresseGesperrt(konten["anderer"].email, "hart")
    r = await _anlegen(login, await _bestaetigung(login), _anlegen_koerper())
    assert r.status_code == 409 and r.json()["detail"]["grund"] == "kein_mailversand"
    assert _auftraege(pfade) == []


async def test_anlegen_wartend_24h_mail_an_alle(konten, pfade, post):
    _spiegel(pfade)
    login = _login(konten["admin"])
    vorher = datetime.now(timezone.utc)
    r = await _anlegen(login, await _bestaetigung(login), _anlegen_koerper())
    assert r.status_code == 202, r.text
    d = r.json()
    assert set(d) == {"auftrag", "ziel_id", "aktiv_ab"}
    assert re.fullmatch(r"z[0-9a-f]{8}", d["ziel_id"])
    ab = datetime.strptime(d["aktiv_ab"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    assert abs((ab - vorher) - timedelta(hours=24)) < timedelta(minutes=1)
    assert {m["an"] for m in _an(post, konten["admin"], konten["anderer"])} \
        == {konten["admin"].email, konten["anderer"].email}

    [datei] = _auftraege(pfade)
    roh = json.loads(datei.read_text())
    assert roh["aktiv_ab"] == base64.b64encode(d["aktiv_ab"].encode()).decode()
    f = _gelesen(datei)
    assert f["art"] == "ziel_anlegen" and f["ziel_id"] == d["ziel_id"]
    assert f["ziel_art"] == "s3" and f["loeschen"] == "anbieter" and f["aufbewahrung_tage"] == "30"
    assert f["s3_secret_key"] == GEHEIM and f["s3_access_key"] == ACCESS
    assert f["crypt_passwort"] == CRYPT["crypt_passwort"] and f["von"] == konten["admin"].email
    assert f["name"] == "Büro-S3"


async def test_auftrag_liest_der_updater(konten, pfade, post):
    """Feldnamen und Werte so, wie ``sicherung.sh`` sie liest (``_auftrag_wert``)."""
    _spiegel(pfade)
    login = _login(konten["admin"])
    schluessel = "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAABG5vbmU=\n-----END OPENSSH PRIVATE KEY-----\n"
    r = await _anlegen(login, await _bestaetigung(login), _anlegen_koerper(
        art="sftp", loeschen="server", s3=None,
        sftp={"host": "backup.example.org", "port": 2222, "benutzer": "konvoi", "schluessel": schluessel}))
    assert r.status_code == 202, r.text
    [datei] = _auftraege(pfade)
    r = subprocess.run(
        ["bash", "-c", 'log() { :; }; export SICHERUNG_STATUS_DIR="$2"; source "$1"; '
                       'for f in art ziel_id ziel_art sftp_host sftp_port sftp_user sftp_pfad loeschen; do '
                       '_auftrag_wert "$3" "$f"; printf "|"; done; _auftrag_wert "$3" sftp_key_b64',
         "x", str(SKRIPT), str(pfade), str(datei)], capture_output=True, text=True, cwd=pfade)
    assert r.returncode == 0, r.stderr
    teile = r.stdout.split("|")
    assert teile[:8] == ["ziel_anlegen", teile[1], "sftp", "backup.example.org", "2222", "konvoi",
                         "convoyplan", "server"]
    assert re.fullmatch(r"z[0-9a-f]{8}", teile[1])
    assert base64.b64decode(teile[8]).decode() == schluessel
    assert "sftp_pass" not in _gelesen(datei)


async def test_mail_ohne_zugangsdaten(konten, pfade, post):
    _spiegel(pfade)
    login = _login(konten["admin"])
    r = await _anlegen(login, await _bestaetigung(login), _anlegen_koerper())
    assert r.status_code == 202, r.text
    mails = _an(post, konten["admin"], konten["anderer"])
    assert mails
    for m in mails:
        text = m["betreff"] + m["html"]
        for geheim in (GEHEIM, ACCESS, CRYPT["crypt_passwort"], CRYPT["crypt_salt"], "convoy-backup", "instanz"):
            assert geheim not in text, geheim
        assert "S3" in text and "Büro-S3" in text and re.search(r"\bs3\.eu-central-1\.example\.net\b", text)
        assert konten["admin"].email in text


async def test_audit_antwort_log_ohne_geheimnis(konten, pfade, post, caplog):
    caplog.set_level(logging.DEBUG)
    _spiegel(pfade)
    login = _login(konten["admin"])
    b = await _bestaetigung(login)
    antworten = [await _anlegen(login, b, _anlegen_koerper()),
                 await _anlegen(login, b, _anlegen_koerper(loeschen="kaputt")),  # 422
                 await _aendern(login, b, {"s3": _s3()})]
    assert [a.status_code for a in antworten] == [202, 422, 202]
    for a in antworten:
        assert GEHEIM not in a.text and ACCESS not in a.text and CRYPT["crypt_passwort"] not in a.text
    assert GEHEIM not in caplog.text and ACCESS not in caplog.text
    eintraege = [a for a in await _audit(konten["admin"]) if a.action.startswith("admin.offsite.")]
    assert [a.action for a in eintraege] == [audit.OFFSITE_ZIEL_BEANTRAGT, audit.OFFSITE_ZIEL_BEANTRAGT]
    for a in eintraege:
        assert set(a.detail) == {"ziel_id", "art", "name"}
        assert GEHEIM not in json.dumps(a.detail)


async def test_aendern_zugang_wartet(konten, pfade, post):
    _spiegel(pfade)
    login = _login(konten["admin"])
    r = await _aendern(login, await _bestaetigung(login),
                       {"webdav": {"url": "https://cloud.example.org/remote.php/dav", "vendor": "nextcloud",
                                   "benutzer": "konvoi", "passwort": GEHEIM}, "loeschen": "server"})
    assert r.status_code == 202, r.text
    assert r.json()["wartend"] is True and r.json()["aktiv_ab"]
    [datei] = _auftraege(pfade)
    f = _gelesen(datei)
    assert f["art"] == "ziel_aendern" and f["ziel_id"] == ZIEL_ID and f["aktiv_ab"] == r.json()["aktiv_ab"]
    assert f["ziel_art"] == "webdav" and f["webdav_pass"] == GEHEIM
    # Nur, was angefragt ist; den Rest nimmt der Updater aus der ziel.env.
    assert f["loeschen"] == "server" and "name" not in f and "aufbewahrung_tage" not in f
    assert "crypt_passwort" not in f
    assert len(_an(post, konten["admin"], konten["anderer"])) == 2
    assert any(re.search(r"\bcloud\.example\.org\b", m["html"]) for m in post.gesendet)


async def test_aendern_aufbewahrung_hoeher_sofort(konten, pfade, post):
    _spiegel(pfade)
    login = _login(konten["admin"])
    r = await _aendern(login, None, {"aufbewahrung_tage": 60})
    assert r.status_code == 202, r.text
    assert r.json()["wartend"] is False and r.json()["aktiv_ab"] is None
    [datei] = _auftraege(pfade)
    f = _gelesen(datei)
    assert f == {"art": "ziel_aendern", "ziel_id": ZIEL_ID, "aufbewahrung_tage": "60"}
    assert post.gesendet == []
    assert [a.action for a in await _audit(konten["admin"])] == [audit.OFFSITE_ZIEL_GEAENDERT]


async def test_aendern_nur_name_schickt_nur_name(konten, pfade, post):
    """Kein Wert aus dem Spiegel: der hinkt hinterher und setzte eine frische Änderung zurück."""
    _spiegel(pfade, ziele=[_ziel(modus="server")])
    login = _login(konten["admin"])
    r = await _aendern(login, None, {"name": "Neuer Name"})
    assert r.status_code == 202, r.text
    assert r.json()["wartend"] is False
    [datei] = _auftraege(pfade)
    assert _gelesen(datei) == {"art": "ziel_aendern", "ziel_id": ZIEL_ID, "name": "Neuer Name"}
    assert post.gesendet == []


async def test_mail_nennt_fruehestens(konten, pfade, post):
    _spiegel(pfade)
    login = _login(konten["admin"])
    r = await _aendern(login, await _bestaetigung(login), {"aufbewahrung_tage": 7})
    assert r.status_code == 202 and r.json()["wartend"] is True
    assert all("Frühestens wirksam ab" in m["html"] for m in _an(post, konten["admin"], konten["anderer"]))


async def test_aendern_modus_anbieter_sofort(konten, pfade, post):
    _spiegel(pfade, ziele=[_ziel(modus="server")])
    login = _login(konten["admin"])
    r = await _aendern(login, None, {"loeschen": "anbieter"})
    assert r.status_code == 202, r.text
    assert r.json()["wartend"] is False
    assert _gelesen(_auftraege(pfade)[0])["loeschen"] == "anbieter"


async def test_aendern_ohne_smtp_wartezeit_409(konten, pfade, post):
    _spiegel(pfade)
    post.smtp = False
    login = _login(konten["admin"])
    r = await _aendern(login, await _bestaetigung(login), {"aufbewahrung_tage": 7})
    assert r.status_code == 409 and r.json()["detail"]["grund"] == "kein_mailversand"
    assert _auftraege(pfade) == []
    # Ohne Wartezeit geht es weiter.
    assert (await _aendern(login, None, {"aufbewahrung_tage": 90})).status_code == 202


async def test_aendern_unbekannter_modus_wartet(konten, pfade, post):
    _spiegel(pfade, ziele=[_ziel(modus=None)])
    login = _login(konten["admin"])
    r = await _aendern(login, None, {"name": "Neu"})
    assert r.status_code == 403
    r = await _aendern(login, await _bestaetigung(login), {"name": "Neu"})
    assert r.status_code == 202 and r.json()["wartend"] is True


async def test_aendern_unbekanntes_ziel_404(konten, pfade, post):
    _spiegel(pfade)
    login = _login(konten["admin"])
    for ziel_id in ("zfehlt00", "ZGROSS", "a" * 33, "..%2f..%2fetc"):
        r = await _aendern(login, None, {"aufbewahrung_tage": 60}, ziel_id=ziel_id)
        assert r.status_code == 404, ziel_id
    async with _client() as c:
        r = await c.post("/api/admin/sicherung/offsite/ziele/zfehlt00/pausieren", headers=_kopf(login))
    assert r.status_code == 404
    assert _auftraege(pfade) == []


async def test_aendern_waehrend_aenderung_wartet_409(konten, pfade, post):
    _spiegel(pfade, ziele=[_ziel(aenderung_ab="2026-12-31T00:00:00Z")])
    login = _login(konten["admin"])
    r = await _aendern(login, None, {"aufbewahrung_tage": 60})
    assert r.status_code == 409 and r.json()["detail"]["grund"] == "aenderung_wartet"


# ── Ohne Wartezeit ───────────────────────────────────────────────────────────

async def test_pausieren_ohne_smtp_geht(konten, pfade, post):
    _spiegel(pfade)
    post.smtp = False
    login = _login(konten["admin"])
    async with _client() as c:
        r = await c.post(f"/api/admin/sicherung/offsite/ziele/{ZIEL_ID}/pausieren", headers=_kopf(login))
    assert r.status_code == 202, r.text
    assert set(r.json()) == {"auftrag"}
    [datei] = _auftraege(pfade)
    assert _gelesen(datei) == {"art": "ziel_pausieren", "ziel_id": ZIEL_ID}
    [a] = await _audit(konten["admin"])
    assert a.action == audit.OFFSITE_ZIEL_PAUSIERT and a.detail == {"ziel_id": ZIEL_ID, "art": "s3",
                                                                    "name": "Büro-S3"}


async def test_fortsetzen(konten, pfade, post):
    _spiegel(pfade, ziele=[_ziel(pausiert=True)])
    login = _login(konten["admin"])
    async with _client() as c:
        r = await c.post(f"/api/admin/sicherung/offsite/ziele/{ZIEL_ID}/fortsetzen", headers=_kopf(login))
    assert r.status_code == 202
    assert _gelesen(_auftraege(pfade)[0])["art"] == "ziel_fortsetzen"
    assert [a.action for a in await _audit(konten["admin"])] == [audit.OFFSITE_ZIEL_FORTGESETZT]


async def test_entfernen_mail_an_alle(konten, pfade, post):
    _spiegel(pfade)
    login = _login(konten["admin"])
    async with _client() as c:
        r = await c.delete(f"/api/admin/sicherung/offsite/ziele/{ZIEL_ID}", headers=_kopf(login))
    assert r.status_code == 202, r.text
    assert _gelesen(_auftraege(pfade)[0]) == {"art": "ziel_entfernen", "ziel_id": ZIEL_ID}
    mails = _an(post, konten["admin"], konten["anderer"])
    assert {m["an"] for m in mails} == {konten["admin"].email, konten["anderer"].email}
    assert all("entfernt" in m["betreff"] and "nichts gelöscht" in m["html"] for m in mails)
    assert [a.action for a in await _audit(konten["admin"])] == [audit.OFFSITE_ZIEL_ENTFERNT]


async def test_entfernen_mail_scheitert_auftrag_trotzdem(konten, pfade, post):
    _spiegel(pfade)
    post.fehler[konten["anderer"].email] = RuntimeError("SMTP")
    login = _login(konten["admin"])
    async with _client() as c:
        r = await c.delete(f"/api/admin/sicherung/offsite/ziele/{ZIEL_ID}", headers=_kopf(login))
    assert r.status_code == 202
    assert len(_auftraege(pfade)) == 1


async def test_abbrechen_ohne_bestaetigung(konten, pfade, post):
    ab = (datetime.now(timezone.utc) + timedelta(hours=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _spiegel(pfade, ziele=[_ziel(aktiv_ab=ab)])
    login = _login(konten["anderer"])
    async with _client() as c:
        r = await c.post(f"/api/admin/sicherung/offsite/ziele/{ZIEL_ID}/abbrechen", headers=_kopf(login))
    assert r.status_code == 202, r.text
    assert _gelesen(_auftraege(pfade)[0]) == {"art": "ziel_abbrechen", "ziel_id": ZIEL_ID}
    assert [a.action for a in await _audit(konten["anderer"])] == [audit.OFFSITE_ZIEL_ABGEBROCHEN]
    assert len(_an(post, konten["admin"], konten["anderer"])) == 2


async def test_abbrechen_ohne_wartendes_409(konten, pfade, post):
    _spiegel(pfade)
    login = _login(konten["admin"])
    async with _client() as c:
        r = await c.post(f"/api/admin/sicherung/offsite/ziele/{ZIEL_ID}/abbrechen", headers=_kopf(login))
    assert r.status_code == 409 and r.json()["detail"]["grund"] == "nichts_wartet"
    assert _auftraege(pfade) == []


async def test_nicht_eingebunden_409(konten, pfade, post):
    (pfade / "sicherung.json").write_text(json.dumps({
        "eingebunden": False, "grund": "nicht eingebunden", "gespiegelt_at": _jetzt_iso()}))
    login = _login(konten["admin"])
    r = await _anlegen(login, await _bestaetigung(login), _anlegen_koerper())
    assert r.status_code == 409 and r.json()["detail"]["grund"] == "nicht_verfuegbar"
    assert post.gesendet == [] and _auftraege(pfade) == []


@pytest.mark.parametrize("auftraege", [None, ["einbinden", "verzeichnis", "zeitplan"]])
async def test_updater_zu_alt_409_ohne_mail_und_auftrag(konten, pfade, post, auftraege):
    """Ein Updater, der Ziel-Aufträge nicht kennt, ließe sie liegen, bis sie verfallen — die
    Pflichtmail an alle Superadmins ginge trotzdem hinaus. Deshalb vorher die Fähigkeit."""
    _spiegel(pfade)
    s = json.loads((pfade / "sicherung.json").read_text())
    if auftraege is None:
        s.pop("auftraege")
    else:
        s["auftraege"] = auftraege
    (pfade / "sicherung.json").write_text(json.dumps(s))
    login = _login(konten["admin"])
    antworten = [await _anlegen(login, await _bestaetigung(login), _anlegen_koerper()),
                 await _aendern(login, await _bestaetigung(login), {"name": "Neu", "s3": _s3()})]
    async with _client() as c:
        antworten.append(await c.post(f"/api/admin/sicherung/offsite/ziele/{ZIEL_ID}/pausieren",
                                      headers=_kopf(login)))
        antworten.append(await c.delete(f"/api/admin/sicherung/offsite/ziele/{ZIEL_ID}",
                                        headers=_kopf(login)))
    for r in antworten:
        assert r.status_code == 409, r.text
        assert r.json()["detail"]["grund"] == "updater_zu_alt"
    assert post.gesendet == [] and _auftraege(pfade) == []


# ── Eingaben ─────────────────────────────────────────────────────────────────

async def test_anbieter_nur_s3_422(konten, pfade, post):
    _spiegel(pfade, ziele=[_ziel(art="webdav", modus="server")])
    login = _login(konten["admin"])
    b = await _bestaetigung(login)
    r = await _anlegen(login, b, _anlegen_koerper(
        art="webdav", s3=None, webdav={"url": "https://cloud.example.org/dav", "vendor": "other",
                                       "benutzer": "u", "passwort": GEHEIM}))
    assert r.status_code == 422 and GEHEIM not in r.text
    r = await _aendern(login, b, {"loeschen": "anbieter"})
    assert r.status_code == 422
    assert _auftraege(pfade) == [] and post.gesendet == []


@pytest.mark.parametrize("name", ["Büro\nS3", "A\x07", 'Mit "Zitat"', "Back\\slash", "Preis $5", "`cmd`",
                                  "x" * 61, "", "   "])
async def test_name_mit_steuerzeichen_422(konten, pfade, post, name):
    _spiegel(pfade)
    login = _login(konten["admin"])
    r = await _anlegen(login, await _bestaetigung(login), _anlegen_koerper(name=name))
    assert r.status_code == 422, name
    assert GEHEIM not in r.text
    assert _auftraege(pfade) == []


async def test_sftp_passwort_oder_schluessel(konten, pfade, post):
    _spiegel(pfade)
    login = _login(konten["admin"])
    b = await _bestaetigung(login)
    basis = {"host": "backup.example.org", "benutzer": "konvoi"}
    pem = "-----BEGIN OPENSSH PRIVATE KEY-----\nAAAA\n-----END OPENSSH PRIVATE KEY-----"
    for sftp, erwartet in (({**basis}, 422),
                           ({**basis, "passwort": GEHEIM, "schluessel": pem}, 422),
                           ({**basis, "schluessel": "kein pem"}, 422),
                           ({**basis, "passwort": GEHEIM, "pfad": "../etc"}, 422),
                           ({**basis, "passwort": GEHEIM}, 202)):
        r = await _anlegen(login, b, _anlegen_koerper(art="sftp", loeschen="server", s3=None, sftp=sftp))
        assert r.status_code == erwartet, (sftp, r.text)
        assert GEHEIM not in r.text
    f = _gelesen(_auftraege(pfade)[0])
    assert f["sftp_pass"] == GEHEIM and f["sftp_port"] == "22" and "sftp_key_b64" not in f


async def test_zugang_passt_zur_art(konten, pfade, post):
    _spiegel(pfade)
    login = _login(konten["admin"])
    b = await _bestaetigung(login)
    for koerper in (_anlegen_koerper(art="webdav", loeschen="server"),           # s3-Zugang, Art webdav
                    _anlegen_koerper(s3=None),                                    # kein Zugang
                    _anlegen_koerper(unbekannt=1),                                # extra
                    _anlegen_koerper(crypt_passwort="kurz"),
                    _anlegen_koerper(s3=_s3(bucket="Gross/../x"))):
        r = await _anlegen(login, b, koerper)
        assert r.status_code == 422, koerper.get("art")
        assert GEHEIM not in r.text
    assert _auftraege(pfade) == []


async def test_onedrive_ohne_client_id_404(konten, pfade, post):
    _spiegel(pfade)
    login = _login(konten["admin"])
    r = await _anlegen(login, await _bestaetigung(login), _anlegen_koerper(
        art="onedrive", loeschen="server", s3=None, onedrive={"paket": "abc"}))
    assert r.status_code == 404
    assert post.gesendet == [] and _auftraege(pfade) == []


async def test_geheimnis_frisch_je_aufruf(konten, pfade):
    login = _login(konten["admin"])
    async with _client() as c:
        a = await c.post("/api/admin/sicherung/offsite/geheimnis", headers=_kopf(login))
        b = await c.post("/api/admin/sicherung/offsite/geheimnis", headers=_kopf(login))
    assert a.status_code == b.status_code == 200
    assert a.headers["cache-control"] == "no-store"
    for d in (a.json(), b.json()):
        assert set(d) == {"crypt_passwort", "crypt_salt"}
        assert all(len(v) >= 32 for v in d.values())
        assert d["crypt_passwort"] != d["crypt_salt"]
    assert a.json()["crypt_passwort"] != b.json()["crypt_passwort"]
    assert a.json()["crypt_salt"] != b.json()["crypt_salt"]


async def test_nur_superadmin(konten, pfade, post):
    _spiegel(pfade)
    async with AsyncSessionLocal() as db:
        u = await db.get(User, konten["anderer"].id)
        u.is_superadmin = False
        await db.commit()
    login = create_token(str(konten["anderer"].id), False, token_version=konten["anderer"].token_version)
    async with _client() as c:
        for m, p in (("post", "/api/admin/sicherung/offsite/geheimnis"),
                     ("post", f"/api/admin/sicherung/offsite/ziele/{ZIEL_ID}/pausieren"),
                     ("delete", f"/api/admin/sicherung/offsite/ziele/{ZIEL_ID}")):
            r = await getattr(c, m)(p, headers=_kopf(login))
            assert r.status_code in (401, 403), p
        r = await c.patch(f"/api/admin/sicherung/offsite/ziele/{ZIEL_ID}", json={"aufbewahrung_tage": 60},
                          headers=_kopf(login))
        assert r.status_code in (401, 403)
    assert _auftraege(pfade) == []


# ── Aktiv-Meldung und Status ─────────────────────────────────────────────────

async def test_aktiv_mail_einmal(konten, pfade, post):
    schl = f"{ZIEL_ID}:{uuid.uuid4().hex}"
    _spiegel(pfade, aktiviert=[{"schluessel": schl, "id": ZIEL_ID, "name": "Büro-S3", "art": "s3",
                                "aenderung": False, "at": _jetzt_iso()},
                               {"schluessel": "kaputt", "id": "../x", "name": "x", "art": "s3",
                                "aenderung": False, "at": _jetzt_iso()}])
    try:
        assert await sicherung_lauf.durchlauf() == 1
        mails = _an(post, konten["admin"], konten["anderer"])
        assert len(mails) == 2 and all("aktiv" in m["betreff"] for m in mails)
        assert await sicherung_lauf.durchlauf() == 0
        assert len(_an(post, konten["admin"], konten["anderer"])) == 2
        async with AsyncSessionLocal() as db:
            eintraege = (await db.execute(select(AuditLog).where(
                AuditLog.action == audit.OFFSITE_ZIEL_AKTIV, AuditLog.target_id == ZIEL_ID))).scalars().all()
            assert [e.detail for e in eintraege] == [{"ziel_id": ZIEL_ID, "art": "s3", "name": "Büro-S3"}]
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(AuditLog).where(AuditLog.action == audit.OFFSITE_ZIEL_AKTIV,
                                                    AuditLog.target_id == ZIEL_ID))
            await db.execute(delete(SystemSetting).where(SystemSetting.key == sicherung_lauf.GEMELDET_SCHLUESSEL))
            await db.commit()


async def test_aktiv_mail_nennt_vorlage(konten, pfade, post):
    schl = f"{ZIEL_ID}:{uuid.uuid4().hex}"
    _spiegel(pfade, ziele=[_ziel(vorlage="wasabi")],
             aktiviert=[{"schluessel": schl, "id": ZIEL_ID, "name": "Büro-S3", "art": "s3",
                         "aenderung": False, "at": _jetzt_iso()}])
    try:
        assert await sicherung_lauf.durchlauf() == 1
        mails = _an(post, konten["admin"], konten["anderer"])
        assert mails and all("Wasabi" in m["html"] for m in mails)
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(AuditLog).where(AuditLog.action == audit.OFFSITE_ZIEL_AKTIV,
                                                    AuditLog.target_id == ZIEL_ID))
            await db.execute(delete(SystemSetting).where(SystemSetting.key == sicherung_lauf.GEMELDET_SCHLUESSEL))
            await db.commit()


async def test_aktiv_merkt_nur_die_letzten(konten, pfade, post, monkeypatch):
    monkeypatch.setattr(sicherung_lauf, "MERKEN", 3)
    ereignisse = [{"schluessel": f"{ZIEL_ID}:{i}-{uuid.uuid4().hex[:6]}", "id": ZIEL_ID, "name": "B", "art": "s3",
                   "aenderung": True, "at": _jetzt_iso()} for i in range(5)]
    _spiegel(pfade, aktiviert=ereignisse)
    try:
        assert await sicherung_lauf.durchlauf() == 5
        async with AsyncSessionLocal() as db:
            s = await db.get(SystemSetting, sicherung_lauf.GEMELDET_SCHLUESSEL)
            assert json.loads(s.value) == [e["schluessel"] for e in ereignisse[-3:]]
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(AuditLog).where(AuditLog.action == audit.OFFSITE_ZIEL_AKTIV,
                                                    AuditLog.target_id == ZIEL_ID))
            await db.execute(delete(SystemSetting).where(SystemSetting.key == sicherung_lauf.GEMELDET_SCHLUESSEL))
            await db.commit()


async def test_status_meldet_mailversand(konten, pfade, post):
    _spiegel(pfade)
    login = _login(konten["admin"])
    async with _client() as c:
        r = await c.get("/api/admin/sicherung", headers=_kopf(login))
        assert r.status_code == 200
        assert r.json()["mailversand"] is True and r.json()["onedrive_verfuegbar"] is False
        post.smtp = False
        r = await c.get("/api/admin/sicherung", headers=_kopf(login))
        assert r.json()["mailversand"] is False


async def test_mailversand_moeglich_faellt_auf_false(monkeypatch):
    async def kaputt(db):
        raise RuntimeError("db weg")

    monkeypatch.setattr(email, "is_smtp_configured", kaputt)
    assert await sicherung_mail.mailversand_moeglich(None) is False


# ── Register: Vorlagen und rclone_typ ────────────────────────────────────────

B2_KEY = "K001Geheim/Schluessel+77="
B2_ACCOUNT = "0012ab34cd"
TOKEN_ACCESS = "ya29.ZUGANG-geheim-4711"
TOKEN_REFRESH = "1//REFRESH-geheim-0815"
RC_TYPEN = ["azureblob_key", "azureblob_sas", "b2", "box", "dropbox", "ftp", "gcs", "gdrive", "mega",
            "onedrive_token", "pcloud", "smb"]


def _register_spiegel(pfade, typen=RC_TYPEN, **kw):
    _spiegel(pfade, **kw)
    s = json.loads((pfade / "sicherung.json").read_text())
    if typen is not None:
        s["offsite"]["typen"] = typen
    (pfade / "sicherung.json").write_text(json.dumps(s))


def _rc_optionen(f: dict) -> dict:
    zeilen = base64.b64decode(f["rc_optionen"]).decode().split("\n")
    return {z.split("=", 1)[0]: base64.b64decode(z.split("=", 1)[1]).decode() for z in zeilen}


def _b2_koerper(**kw) -> dict:
    k = {"name": "B2 außer Haus", "art": "rclone_typ", "vorlage": "b2", "loeschen": "server",
         "aufbewahrung_tage": 30, **CRYPT,
         "rclone_typ": {"felder": {"account": B2_ACCOUNT, "key": B2_KEY}, "basis": "eimer-geheim/cp"}}
    k.update(kw)
    return k


def _token_ausgabe(**extra) -> str:
    token = json.dumps({"access_token": TOKEN_ACCESS, "token_type": "Bearer", "refresh_token": TOKEN_REFRESH,
                        "expiry": "2026-12-10T12:00:00Z"})
    if not extra:
        return ("Paste the following into your remote machine --->\r\n" + token + "\r\n<---End paste\r\n")
    blob = base64.b64encode(json.dumps({"token": token, **extra}).encode()).decode()
    return "Paste the following into your remote machine --->\n" + blob + "\n<---End paste"


async def test_arten_liste(konten, pfade, post):
    login = _login(konten["admin"])
    _register_spiegel(pfade)
    async with _client() as c:
        r = await c.get("/api/admin/sicherung/offsite/arten", headers=_kopf(login))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["gruppen"] == [{"schluessel": "objekt", "name": "Objektspeicher (S3 & Co.)"},
                            {"schluessel": "laufwerk", "name": "Cloud-Laufwerke"},
                            {"schluessel": "eigen", "name": "Eigener Server & NAS"},
                            {"schluessel": "protokoll", "name": "Server-Protokolle"}]
    vorlagen = {v["schluessel"]: v for v in d["vorlagen"]}
    assert "onedrive" not in vorlagen  # ohne Client-ID
    assert vorlagen["b2"]["angeboten"] is True and vorlagen["wasabi"]["angeboten"] is True
    assert '"muster"' not in r.text and '"beispiel"' not in r.text
    # Ohne typen (alter Updater oder altes Skript): nur die alten Wege.
    _register_spiegel(pfade, typen=None)
    async with _client() as c:
        r = await c.get("/api/admin/sicherung/offsite/arten", headers=_kopf(login))
    vorlagen = {v["schluessel"]: v for v in r.json()["vorlagen"]}
    assert vorlagen["b2"]["angeboten"] is False and vorlagen["b2"]["grund"]
    assert vorlagen["wasabi"]["angeboten"] is True


async def test_arten_nur_superadmin(konten, pfade):
    _register_spiegel(pfade)
    login = create_token(str(konten["anderer"].id), False, token_version=konten["anderer"].token_version)
    async with AsyncSessionLocal() as db:
        u = await db.get(User, konten["anderer"].id)
        u.is_superadmin = False
        await db.commit()
    async with _client() as c:
        r = await c.get("/api/admin/sicherung/offsite/arten", headers=_kopf(login))
    assert r.status_code in (401, 403)


async def test_rclone_typ_anlegen_auftrag(konten, pfade, post, caplog):
    caplog.set_level(logging.DEBUG)
    _register_spiegel(pfade)
    login = _login(konten["admin"])
    r = await _anlegen(login, await _bestaetigung(login), _b2_koerper())
    assert r.status_code == 202, r.text
    [datei] = _auftraege(pfade)
    f = _gelesen(datei)
    assert f["ziel_art"] == "rclone_typ" and f["rc_typ"] == "b2" and f["vorlage"] == "b2"
    assert f["rc_basis"] == "eimer-geheim/cp" and f["loeschen"] == "server"
    assert _rc_optionen(f) == {"account": B2_ACCOUNT, "key": B2_KEY}
    assert not any(k.startswith(("s3_", "webdav_", "sftp_", "onedrive_")) for k in f)
    for text in (r.text, caplog.text):
        assert B2_KEY not in text and B2_ACCOUNT not in text and "eimer-geheim" not in text
    [a] = [a for a in await _audit(konten["admin"]) if a.action == audit.OFFSITE_ZIEL_BEANTRAGT]
    assert a.detail == {"ziel_id": r.json()["ziel_id"], "art": "rclone_typ", "name": "B2 außer Haus",
                        "vorlage": "b2"}
    mails = _an(post, konten["admin"], konten["anderer"])
    assert len(mails) == 2
    for m in mails:
        text = m["betreff"] + m["html"]
        assert "Backblaze B2" in text
        for geheim in (B2_KEY, B2_ACCOUNT, "eimer-geheim", CRYPT["crypt_passwort"]):
            assert geheim not in text


async def test_rclone_typ_ohne_typen_409_vor_mail(konten, pfade, post):
    login = _login(konten["admin"])
    b = await _bestaetigung(login)
    for typen in (None, [t for t in RC_TYPEN if t != "b2"]):
        _register_spiegel(pfade, typen=typen)
        r = await _anlegen(login, b, _b2_koerper())
        assert r.status_code == 409, r.text
        assert r.json()["detail"]["grund"] == "updater_zu_alt"
    assert post.gesendet == [] and _auftraege(pfade) == []


@pytest.mark.parametrize("koerper", [
    _anlegen_koerper(vorlage="nextcloud"),                     # Vorlage webdav, Art s3
    _anlegen_koerper(vorlage="gibtsnicht"),
    _anlegen_koerper(vorlage="B2!"),
    _b2_koerper(vorlage=None),                                 # rclone_typ ohne Vorlage
    _b2_koerper(vorlage="wasabi"),                             # Vorlage s3, Art rclone_typ
    _b2_koerper(rclone_typ={"felder": {"account": B2_ACCOUNT, "key": B2_KEY, "hard_delete": "true"},
                            "basis": "eimer/cp"}),
    _b2_koerper(rclone_typ={"felder": {"account": B2_ACCOUNT, "key": B2_KEY}, "basis": "../x"}),
    _b2_koerper(rclone_typ={"felder": {"account": B2_ACCOUNT}, "basis": "eimer/cp"}),
    _b2_koerper(rclone_typ={"felder": {"account": B2_ACCOUNT, "key": B2_KEY + "\n[x]"}, "basis": "eimer/cp"}),
    _b2_koerper(rclone_typ={"felder": {"account": B2_ACCOUNT, "key": B2_KEY}, "basis": "eimer/cp", "x": 1}),
])
async def test_vorlage_passt_nicht_zur_art(konten, pfade, post, koerper):
    _register_spiegel(pfade)
    login = _login(konten["admin"])
    r = await _anlegen(login, await _bestaetigung(login), koerper)
    assert r.status_code == 422, r.text
    assert B2_KEY not in r.text and GEHEIM not in r.text
    assert post.gesendet == [] and _auftraege(pfade) == []


async def test_wasabi_als_s3(konten, pfade, post):
    _register_spiegel(pfade, typen=None)   # geht auch mit altem Skript: alter Weg
    login = _login(konten["admin"])
    r = await _anlegen(login, await _bestaetigung(login), _anlegen_koerper(
        name="Wasabi", vorlage="wasabi", s3=_s3(endpoint="s3.eu-central-1.wasabisys.com")))
    assert r.status_code == 202, r.text
    f = _gelesen(_auftraege(pfade)[0])
    assert f["ziel_art"] == "s3" and f["vorlage"] == "wasabi" and f["s3_secret_key"] == GEHEIM
    assert "rc_typ" not in f and "rc_optionen" not in f
    mails = _an(post, konten["admin"], konten["anderer"])
    # Der Ziel-Host als ganzes Wort, nicht als Teil eines laengeren Namens.
    host = re.compile(r"(?<![\w.-])s3\.eu-central-1\.wasabisys\.com(?![\w.-])")
    assert mails and all("Wasabi" in m["html"] and host.search(m["html"]) for m in mails)
    assert all("convoy-backup" not in m["html"] for m in mails)


async def test_ohne_vorlage_wie_bisher(konten, pfade, post):
    _register_spiegel(pfade)
    login = _login(konten["admin"])
    r = await _anlegen(login, await _bestaetigung(login), _anlegen_koerper())
    assert r.status_code == 202, r.text
    f = _gelesen(_auftraege(pfade)[0])
    assert "vorlage" not in f and f["ziel_art"] == "s3"


async def test_anbieter_nur_s3(konten, pfade, post):
    _register_spiegel(pfade)
    login = _login(konten["admin"])
    r = await _anlegen(login, await _bestaetigung(login), _b2_koerper(loeschen="anbieter"))
    assert r.status_code == 422 and B2_KEY not in r.text
    assert post.gesendet == [] and _auftraege(pfade) == []


async def test_gdrive_token_einfuegen(konten, pfade, post):
    _register_spiegel(pfade)
    login = _login(konten["admin"])
    r = await _anlegen(login, await _bestaetigung(login), _b2_koerper(
        name="Drive", vorlage="gdrive", rclone_typ={"felder": {"token": _token_ausgabe()}, "basis": "convoyplan"}))
    assert r.status_code == 202, r.text
    f = _gelesen(_auftraege(pfade)[0])
    assert f["rc_typ"] == "gdrive" and f["vorlage"] == "gdrive" and f["rc_basis"] == "convoyplan"
    token = json.loads(_rc_optionen(f)["token"])
    assert token == {"access_token": TOKEN_ACCESS, "token_type": "Bearer", "refresh_token": TOKEN_REFRESH,
                     "expiry": "2026-12-10T12:00:00Z"}
    assert "\n" not in _rc_optionen(f)["token"]
    assert TOKEN_ACCESS not in r.text and TOKEN_REFRESH not in r.text
    assert all("Google Drive" in m["html"] and TOKEN_ACCESS not in m["html"] for m in post.gesendet)
    # Keine Ausgabe von rclone authorize: 422 ohne Mail.
    post.gesendet.clear()
    r = await _anlegen(login, await _bestaetigung(login), _b2_koerper(
        name="Drive", vorlage="gdrive", rclone_typ={"felder": {"token": "kein Token"}, "basis": "convoyplan"}))
    assert r.status_code == 422
    assert r.json()["detail"]["fehler"] == [{"feld": "rclone_typ.felder.token", "meldung": "Ungültiger Wert."}]
    assert post.gesendet == []


@pytest.mark.parametrize("haelfte", [{"client_id": "1234-abc.apps.googleusercontent.com"},
                                     {"client_secret": GEHEIM}])
async def test_eigene_app_halb_422_vor_mail(konten, pfade, post, haelfte):
    """Eine halbe eigene OAuth-App bestünde die Probe und scheiterte erst nach der Wartezeit."""
    _register_spiegel(pfade)
    login = _login(konten["admin"])
    r = await _anlegen(login, await _bestaetigung(login), _b2_koerper(
        name="Drive", vorlage="gdrive",
        rclone_typ={"felder": {"token": _token_ausgabe(), **haelfte}, "basis": "convoyplan"}))
    assert r.status_code == 422, r.text
    fehlt = "client_secret" if "client_id" in haelfte else "client_id"
    assert r.json()["detail"]["fehler"] == [{"feld": f"rclone_typ.felder.{fehlt}", "meldung": "Ungültiger Wert."}]
    assert GEHEIM not in r.text and TOKEN_ACCESS not in r.text
    assert post.gesendet == [] and _auftraege(pfade) == []
    # Ändern: ebenso nur beide oder keine.
    _register_spiegel(pfade, ziele=[_ziel(name="Drive", art="rclone_typ", modus="server", vorlage="gdrive")])
    r = await _aendern(login, await _bestaetigung(login), {"rclone_typ": {"felder": dict(haelfte)}})
    assert r.status_code == 422, r.text
    assert post.gesendet == [] and _auftraege(pfade) == []


async def test_gcs_nur_dienstkonto_422_vor_mail(konten, pfade, post):
    """Ein external_account mit credential_source liefe als Befehl oder Dateizugriff am Host."""
    _register_spiegel(pfade)
    login = _login(konten["admin"])
    fremd = {"type": "external_account", "credential_source": {"executable": {"command": "/bin/id"}}}
    r = await _anlegen(login, await _bestaetigung(login), _b2_koerper(
        name="GCS", vorlage="gcs",
        rclone_typ={"felder": {"service_account_credentials": json.dumps(fremd)}, "basis": "eimer"}))
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["fehler"] == [
        {"feld": "rclone_typ.felder.service_account_credentials", "meldung": "Ungültiger Wert."}]
    assert "/bin/id" not in r.text
    assert post.gesendet == [] and _auftraege(pfade) == []


class _Graph:
    def __init__(self, status=200, drive=None):
        self.status = status
        self.drive = drive or {"id": "b!Laufwerk-1", "driveType": "business"}
        self.anfragen = []

    def __call__(self, request):
        self.anfragen.append(request)
        assert str(request.url) == onedrive.DRIVE_URL
        assert request.headers["authorization"] == f"Bearer {TOKEN_ACCESS}"
        return httpx.Response(self.status, json=self.drive if self.status == 200 else {"error": {"code": "x"}})


@pytest.fixture
def graph(monkeypatch):
    g = _Graph()
    monkeypatch.setattr(onedrive, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(g)))
    return g


def _onedrive_token_koerper(ausgabe: str) -> dict:
    return _b2_koerper(name="SharePoint", vorlage="onedrive_token",
                       rclone_typ={"felder": {"token": ausgabe}, "basis": "convoyplan"})


async def test_onedrive_token_laufwerk(konten, pfade, post, graph):
    _register_spiegel(pfade)
    login = _login(konten["admin"])
    r = await _anlegen(login, await _bestaetigung(login), _onedrive_token_koerper(_token_ausgabe()))
    assert r.status_code == 202, r.text
    assert len(graph.anfragen) == 1
    opt = _rc_optionen(_gelesen(_auftraege(pfade)[0]))
    assert opt["drive_id"] == "b!Laufwerk-1" and opt["drive_type"] == "business"
    assert json.loads(opt["token"])["access_token"] == TOKEN_ACCESS
    assert "b!Laufwerk-1" not in r.text


async def test_onedrive_token_laufwerk_aus_ausgabe(konten, pfade, post, graph):
    """Die neue Form von rclone authorize nennt das Laufwerk selbst: keine Frage an Graph."""
    _register_spiegel(pfade)
    login = _login(konten["admin"])
    r = await _anlegen(login, await _bestaetigung(login), _onedrive_token_koerper(
        _token_ausgabe(drive_id="b!AusDerAusgabe", drive_type="personal")))
    assert r.status_code == 202, r.text
    assert graph.anfragen == []
    opt = _rc_optionen(_gelesen(_auftraege(pfade)[0]))
    assert opt["drive_id"] == "b!AusDerAusgabe" and opt["drive_type"] == "personal"


async def test_onedrive_token_abgelaufen_ohne_mail(konten, pfade, post, graph):
    _register_spiegel(pfade)
    graph.status = 401
    login = _login(konten["admin"])
    r = await _anlegen(login, await _bestaetigung(login), _onedrive_token_koerper(_token_ausgabe()))
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == {
        "grund": "token_abgelaufen",
        "meldung": "Das Token ist abgelaufen — bitte den Befehl erneut ausführen und die neue Ausgabe einfügen."}
    assert TOKEN_ACCESS not in r.text
    assert post.gesendet == [] and _auftraege(pfade) == []


async def test_onedrive_token_kein_laufwerk(konten, pfade, post, graph):
    _register_spiegel(pfade)
    graph.drive = {"id": "b!x", "driveType": "unbekannt"}
    login = _login(konten["admin"])
    r = await _anlegen(login, await _bestaetigung(login), _onedrive_token_koerper(_token_ausgabe()))
    assert r.status_code == 422 and r.json()["detail"]["grund"] == "onedrive_laufwerk"
    assert post.gesendet == [] and _auftraege(pfade) == []


async def test_onedrive_token_laufwerk_nicht_von_hand(konten, pfade, post, graph):
    _register_spiegel(pfade)
    login = _login(konten["admin"])
    k = _onedrive_token_koerper(_token_ausgabe())
    k["rclone_typ"]["felder"]["drive_id"] = "b!Fremd"
    r = await _anlegen(login, await _bestaetigung(login), k)
    assert r.status_code == 422
    assert post.gesendet == [] and _auftraege(pfade) == []


async def test_aendern_onedrive_token_erst_bestaetigen_dann_graph(konten, pfade, post, graph):
    _register_spiegel(pfade, ziele=[_ziel(name="SP", art="rclone_typ", modus="server", vorlage="onedrive_token")])
    login = _login(konten["admin"])
    koerper = {"rclone_typ": {"felder": {"token": _token_ausgabe()}}}
    r = await _aendern(login, None, koerper)
    assert r.status_code == 403 and graph.anfragen == []
    r = await _aendern(login, await _bestaetigung(login), koerper)
    assert r.status_code == 202, r.text
    assert len(graph.anfragen) == 1
    f = _gelesen(_auftraege(pfade)[0])
    assert f["rc_typ"] == "onedrive_token" and _rc_optionen(f)["drive_id"] == "b!Laufwerk-1"


def _smb_ziel(**kw):
    return _ziel(**{"name": "NAS", "art": "rclone_typ", "modus": "server", "vorlage": "smb", **kw})


async def test_aendern_rclone_typ_teilweise(konten, pfade, post):
    _register_spiegel(pfade, ziele=[_smb_ziel()])
    login = _login(konten["admin"])
    r = await _aendern(login, await _bestaetigung(login), {"rclone_typ": {"felder": {"pass": GEHEIM}}})
    assert r.status_code == 202, r.text
    assert r.json()["wartend"] is True and r.json()["aktiv_ab"]
    f = _gelesen(_auftraege(pfade)[0])
    assert f["ziel_art"] == "rclone_typ" and f["rc_typ"] == "smb" and f["vorlage"] == "smb"
    assert _rc_optionen(f) == {"pass": GEHEIM} and "rc_basis" not in f
    mails = _an(post, konten["admin"], konten["anderer"])
    assert len(mails) == 2 and all("SMB / NAS" in m["html"] and GEHEIM not in m["html"] for m in mails)
    assert GEHEIM not in r.text


async def test_aendern_rclone_typ_nur_name_ohne_rc_typ(konten, pfade, post):
    _register_spiegel(pfade, ziele=[_smb_ziel()])
    login = _login(konten["admin"])
    r = await _aendern(login, None, {"name": "NAS 2", "rclone_typ": {"felder": {}}})
    assert r.status_code == 202, r.text
    assert _gelesen(_auftraege(pfade)[0]) == {"art": "ziel_aendern", "ziel_id": ZIEL_ID, "name": "NAS 2"}


@pytest.mark.parametrize("ziel, koerper", [
    (_smb_ziel(), {"vorlage": "ftp", "rclone_typ": {"felder": {"pass": GEHEIM}}}),   # andere Vorlage
    (_smb_ziel(vorlage=None), {"rclone_typ": {"felder": {"pass": GEHEIM}}}),         # Bestand unbekannt
    (_ziel(), {"rclone_typ": {"felder": {"pass": GEHEIM}}}),                          # s3 → rclone_typ
    (_smb_ziel(), {"s3": _s3()}),                                                     # rclone_typ → s3
    (_smb_ziel(), {"rclone_typ": {"felder": {"pass": GEHEIM, "user": "a\nb"}}}),
    (_smb_ziel(), {"rclone_typ": {"felder": {}}}),                                    # nichts zu ändern
])
async def test_aendern_rclone_typ_abgelehnt(konten, pfade, post, ziel, koerper):
    _register_spiegel(pfade, ziele=[ziel])
    login = _login(konten["admin"])
    r = await _aendern(login, await _bestaetigung(login), koerper)
    assert r.status_code == 422, r.text
    assert GEHEIM not in r.text
    assert post.gesendet == [] and _auftraege(pfade) == []


async def test_aendern_rclone_typ_unbekannt_409_vor_mail(konten, pfade, post):
    _register_spiegel(pfade, ziele=[_smb_ziel()], typen=["b2"])
    login = _login(konten["admin"])
    r = await _aendern(login, await _bestaetigung(login), {"rclone_typ": {"felder": {"pass": GEHEIM}}})
    assert r.status_code == 409 and r.json()["detail"]["grund"] == "updater_zu_alt"
    assert post.gesendet == [] and _auftraege(pfade) == []
    # Name ändern geht weiter, auch wenn das Skript den Typ nicht (mehr) kennt.
    r = await _aendern(login, None, {"name": "NAS 2"})
    assert r.status_code == 202


async def test_pausieren_mail_nennt_vorlage(konten, pfade, post):
    _register_spiegel(pfade, ziele=[_smb_ziel()])
    login = _login(konten["admin"])
    async with _client() as c:
        r = await c.delete(f"/api/admin/sicherung/offsite/ziele/{ZIEL_ID}", headers=_kopf(login))
    assert r.status_code == 202
    mails = _an(post, konten["admin"], konten["anderer"])
    assert mails and all("SMB / NAS" in m["html"] for m in mails)
