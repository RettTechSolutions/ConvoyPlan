"""Erneut anmelden für die Sicherung — und der erste Nutzer davon: Verzeichnis ändern.

Was Daten aus dem Haus bringt oder den Sicherungsort wechselt, verlangt eine frische
Bestätigung des Superadmins: Passwort (mit Code, wenn MFA eingerichtet ist) oder ein
Passkey mit Benutzerverifikation. Die Bestätigung gilt fünf Minuten und nur für die
Sitzung, in der sie entstand. Echte Datenbank, echter Software-Authenticator
(``Geraet`` aus ``test_passkey_anmeldung``), echter Spiegel des Updaters.
"""
import base64
import json
import pathlib
import subprocess
import uuid
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt as _jwt
import pyotp
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.api.routes import admin as admin_routes
from app.api.routes.auth import create_token
from app.config import settings
from app.database import AsyncSessionLocal, engine
from app.models.audit_log import AuditLog
from app.models.passkey import Passkey
from app.models.user import User
from app.services import passkey as pk
from app.services import region_switch, sicherung, sicherung_auftrag, sicherung_bestaetigung
from app.services.crypto import encrypt_secret
from tests.test_passkey_anmeldung import UP, Geraet

PASSWORT = "Sicherung-Passwort-2026!"
SKRIPT = pathlib.Path(__file__).resolve().parents[2] / "docker" / "updater" / "sicherung.sh"


@pytest.fixture(autouse=True)
def offene_challenges_leeren():
    pk.reset()
    yield
    pk.reset()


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
async def konten():
    """Zwei Superadmins; der erste ohne MFA."""
    marker = uuid.uuid4().hex[:8]
    hashed = bcrypt.hashpw(PASSWORT.encode(), bcrypt.gensalt(4)).decode()
    async with AsyncSessionLocal() as db:
        admin = User(email=f"sich-{marker}@test.invalid", hashed_password=hashed, is_superadmin=True)
        anderer = User(email=f"sich-anderer-{marker}@test.invalid", hashed_password=hashed, is_superadmin=True)
        db.add_all([admin, anderer])
        await db.commit()
        await db.refresh(admin)
        await db.refresh(anderer)
    yield {"admin": admin, "anderer": anderer}
    async with AsyncSessionLocal() as db:
        ids = [admin.id, anderer.id]
        await db.execute(delete(Passkey).where(Passkey.user_id.in_(ids)))
        await db.execute(delete(AuditLog).where(AuditLog.actor_id.in_(ids)))
        await db.execute(delete(User).where(User.id.in_(ids)))
        await db.commit()


def _client() -> AsyncClient:
    from app.main import app

    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def _sitzung(user: User, *, versatz_s: int = 0) -> str:
    """Ein Superadmin-Token; ``versatz_s`` gibt eine zweite, andere Sitzung desselben Kontos."""
    if not versatz_s:
        return create_token(str(user.id), True, token_version=user.token_version)
    jetzt = datetime.now(timezone.utc) - timedelta(seconds=versatz_s)
    return _jwt.encode(
        {"sub": str(user.id), "iat": jetzt, "exp": jetzt + timedelta(hours=1), "typ": "access",
         "is_superadmin": True, "org_id": None, "org_slug": None, "role": None, "tv": user.token_version},
        settings.jwt_secret, algorithm=settings.jwt_algorithm,
    )


def _kopf(token: str, bestaetigung: str | None = None) -> dict:
    h = {"Authorization": f"Bearer {token}"}
    if bestaetigung:
        h[sicherung_bestaetigung.HEADER] = bestaetigung
    return h


async def _bestaetigen(token: str, **body):
    async with _client() as c:
        return await c.post("/api/admin/sicherung/bestaetigen", json=body, headers=_kopf(token))


async def _mfa_einschalten(user: User) -> str:
    geheim = pyotp.random_base32()
    async with AsyncSessionLocal() as db:
        u = await db.get(User, user.id)
        u.mfa_enabled = True
        u.mfa_secret = encrypt_secret(geheim)
        await db.commit()
    return geheim


async def _passkey_einrichten(user: User, geraet: Geraet) -> None:
    token = _sitzung(user)
    async with _client() as c:
        r = await c.post("/api/auth/passkeys/register/options", json={"password": PASSWORT},
                         headers=_kopf(token))
        assert r.status_code == 200, r.text
        d = r.json()
        r = await c.post("/api/auth/passkeys/register",
                         json={"challenge_id": d["challenge_id"], "credential": geraet.erstellen(d["options"])},
                         headers=_kopf(token))
        assert r.status_code == 201, r.text


async def _passkey_bestaetigen(token: str, geraet: Geraet, **kw):
    async with _client() as c:
        r = await c.post("/api/admin/sicherung/bestaetigen/passkey", headers=_kopf(token))
        assert r.status_code == 200, r.text
        d = r.json()
        return await c.post("/api/admin/sicherung/bestaetigen", headers=_kopf(token),
                            json={"challenge_id": d["challenge_id"],
                                  "credential": geraet.anmelden(d["options"], **kw)}), d


async def _audit(user: User) -> list[AuditLog]:
    async with AsyncSessionLocal() as db:
        return list((await db.execute(select(AuditLog).where(AuditLog.actor_id == user.id))).scalars())


def _jetzt_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _eingebunden(pfade, **kw):
    s = {"eingebunden": True, "grund": None, "gespiegelt_at": _jetzt_iso(),
         "index": {"ziel": "/srv/b", "aufbewahrung_tage": 14, "sicherungen": []},
         "letzter_lauf": None, "laeuft": None,
         "einbinden": {"moeglich": True, "grund": None, "installation": "/opt/convoyplan",
                       "ziel": "/srv/b"},
         "zeitplan": {"art": "updater", "uebernehmbar": True, "uhrzeit": "03:15",
                      "aufbewahrung_tage": 14, "tz": "Europe/Berlin"}}
    s.update(kw)
    (pfade / "sicherung.json").write_text(json.dumps(s))


def _auftragsdateien(pfade):
    return sorted((pfade / "auftraege").glob("*.json")) if (pfade / "auftraege").exists() else []


def _entschluesselt(datei):
    return {k: base64.b64decode(v).decode() for k, v in json.loads(datei.read_text()).items()}


# ── Das Token ────────────────────────────────────────────────────────────────


def test_sitzung_kennung():
    k = sicherung_bestaetigung.sitzung_kennung("abc")
    assert len(k) == 32 and k == sicherung_bestaetigung.sitzung_kennung("abc")
    assert k != sicherung_bestaetigung.sitzung_kennung("abd")


async def test_token_nach_300_s_ungueltig(konten):
    user = konten["admin"]
    sitzung = sicherung_bestaetigung.sitzung_kennung(_sitzung(user))
    jetzt = datetime.now(timezone.utc)
    token, bis = sicherung_bestaetigung.ausstellen(user, sitzung, jetzt)
    assert bis == jetzt + timedelta(seconds=sicherung_bestaetigung.GUELTIG_S)
    assert sicherung_bestaetigung.pruefen(token, user, sitzung)
    alt, _ = sicherung_bestaetigung.ausstellen(user, sitzung, jetzt - timedelta(seconds=301))
    assert not sicherung_bestaetigung.pruefen(alt, user, sitzung)


async def test_token_gebunden_an_konto_version_und_typ(konten):
    user, anderer = konten["admin"], konten["anderer"]
    login = _sitzung(user)
    sitzung = sicherung_bestaetigung.sitzung_kennung(login)
    token, _ = sicherung_bestaetigung.ausstellen(user, sitzung, datetime.now(timezone.utc))
    assert not sicherung_bestaetigung.pruefen(token, anderer, sitzung)
    assert not sicherung_bestaetigung.pruefen("kein-jwt", user, sitzung)
    # Ein Login-Token ist keine Bestätigung …
    assert not sicherung_bestaetigung.pruefen(login, user, sitzung)
    # … und eine Bestätigung kein Login.
    async with _client() as c:
        r = await c.get("/api/auth/me", headers=_kopf(token))
    assert r.status_code == 401
    # Ein Passwortwechsel (token_version) beendet die Bestätigung.
    user.token_version += 1
    try:
        assert not sicherung_bestaetigung.pruefen(token, user, sitzung)
    finally:
        user.token_version -= 1


# ── Bestätigen ───────────────────────────────────────────────────────────────


async def test_passwort_ohne_mfa(konten):
    user = konten["admin"]
    login = _sitzung(user)
    r = await _bestaetigen(login, passwort=PASSWORT)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"bestaetigung", "gueltig_bis"}
    bis = datetime.fromisoformat(body["gueltig_bis"])
    assert 290 <= (bis - datetime.now(timezone.utc)).total_seconds() <= 300
    assert sicherung_bestaetigung.pruefen(
        body["bestaetigung"], user, sicherung_bestaetigung.sitzung_kennung(login))


async def test_passwort_falsch_401(konten):
    user = konten["admin"]
    r = await _bestaetigen(_sitzung(user), passwort="Falsch-Passwort-2026")
    assert r.status_code == 401
    assert "bestaetigung" not in r.text
    eintraege = [a for a in await _audit(user) if a.action == "auth.login.failure"]
    assert [a.detail for a in eintraege] == [{"zweck": "sicherung"}]


async def test_nur_eins_von_passwort_und_passkey(konten):
    login = _sitzung(konten["admin"])
    assert (await _bestaetigen(login)).status_code == 422
    r = await _bestaetigen(login, passwort=PASSWORT, challenge_id="x", credential={})
    assert r.status_code == 422


async def test_nur_superadmin(konten):
    async with AsyncSessionLocal() as db:
        u = await db.get(User, konten["admin"].id)
        u.is_superadmin = False
        await db.commit()
        await db.refresh(u)
    r = await _bestaetigen(_sitzung(u), passwort=PASSWORT)
    assert r.status_code == 403


async def test_mfa_braucht_code(konten):
    user = konten["admin"]
    geheim = await _mfa_einschalten(user)
    login = _sitzung(user)
    r = await _bestaetigen(login, passwort=PASSWORT)
    assert r.status_code == 401
    assert r.json()["detail"]["grund"] == "code_noetig"
    r = await _bestaetigen(login, passwort=PASSWORT, code=pyotp.TOTP(geheim).now())
    assert r.status_code == 200, r.text


async def test_mfa_code_falsch_401(konten):
    user = konten["admin"]
    geheim = await _mfa_einschalten(user)
    falsch = f"{(int(pyotp.TOTP(geheim).now()) + 500000) % 1000000:06d}"
    r = await _bestaetigen(_sitzung(user), passwort=PASSWORT, code=falsch)
    assert r.status_code == 401
    assert r.json()["detail"]["grund"] != "code_noetig"
    # Falsches Passwort mit richtigem Code: dieselbe Absage.
    r2 = await _bestaetigen(_sitzung(user), passwort="Falsch-Passwort-2026", code=pyotp.TOTP(geheim).now())
    assert r2.status_code == 401 and r2.json() == r.json()


async def test_passkey_bestaetigt(konten):
    user = konten["admin"]
    geraet = Geraet(zaehlt=True)
    await _passkey_einrichten(user, geraet)
    login = _sitzung(user)
    r, optionen = await _passkey_bestaetigen(login, geraet)
    assert r.status_code == 200, r.text
    assert [e["id"] for e in optionen["options"]["allowCredentials"]] == [
        base64.urlsafe_b64encode(geraet.credential_id).rstrip(b"=").decode()]
    assert optionen["options"]["userVerification"] == "required"
    assert sicherung_bestaetigung.pruefen(
        r.json()["bestaetigung"], user, sicherung_bestaetigung.sitzung_kennung(login))
    async with AsyncSessionLocal() as db:
        eintrag = (await db.execute(select(Passkey).where(Passkey.user_id == user.id))).scalar_one()
    assert eintrag.sign_count == geraet.zaehler and eintrag.last_used_at is not None


async def test_passkey_challenge_gilt_einmal_und_nicht_zum_login(konten):
    user = konten["admin"]
    geraet = Geraet()
    await _passkey_einrichten(user, geraet)
    login = _sitzung(user)
    async with _client() as c:
        d = (await c.post("/api/admin/sicherung/bestaetigen/passkey", headers=_kopf(login))).json()
        cred = geraet.anmelden(d["options"])
        # Als Login taugt die Challenge nicht — und ist danach verbraucht.
        r = await c.post("/api/auth/login/passkey", json={"challenge_id": d["challenge_id"], "credential": cred})
        assert r.status_code == 401
        r = await c.post("/api/admin/sicherung/bestaetigen", headers=_kopf(login),
                         json={"challenge_id": d["challenge_id"], "credential": cred})
        assert r.status_code == 401


async def test_passkey_ohne_uv_401(konten):
    user = konten["admin"]
    geraet = Geraet()
    await _passkey_einrichten(user, geraet)
    r, _ = await _passkey_bestaetigen(_sitzung(user), geraet, flags=UP)
    assert r.status_code == 401


async def test_passkey_eines_anderen_401(konten):
    user, anderer = konten["admin"], konten["anderer"]
    geraet = Geraet()
    await _passkey_einrichten(anderer, geraet)
    # user hat selbst einen, damit Optionen entstehen; signiert wird mit dem des anderen.
    await _passkey_einrichten(user, Geraet())
    r, _ = await _passkey_bestaetigen(_sitzung(user), geraet)
    assert r.status_code == 401


async def test_passkey_optionen_ohne_passkey_409(konten):
    async with _client() as c:
        r = await c.post("/api/admin/sicherung/bestaetigen/passkey", headers=_kopf(_sitzung(konten["admin"])))
    assert r.status_code == 409


# ── Verzeichnis ändern ───────────────────────────────────────────────────────


async def _verzeichnis(token, bestaetigung=None, **body):
    async with _client() as c:
        return await c.put("/api/admin/sicherung/verzeichnis", json=body, headers=_kopf(token, bestaetigung))


async def _bestaetigung(login: str) -> str:
    r = await _bestaetigen(login, passwort=PASSWORT)
    assert r.status_code == 200, r.text
    return r.json()["bestaetigung"]


async def test_verzeichnis_ohne_bestaetigung_403_grund(konten, pfade):
    _eingebunden(pfade)
    login = _sitzung(konten["admin"])
    for b in (None, "unsinn"):
        r = await _verzeichnis(login, b, ziel="/srv/neu")
        assert r.status_code == 403
        assert r.json()["detail"] == {"grund": "bestaetigung_noetig", "meldung": "Bitte erneut anmelden."}
    assert _auftragsdateien(pfade) == []


async def test_token_anderer_sitzung_403(konten, pfade):
    _eingebunden(pfade)
    user = konten["admin"]
    bestaetigung = await _bestaetigung(_sitzung(user))
    r = await _verzeichnis(_sitzung(user, versatz_s=60), bestaetigung, ziel="/srv/neu")
    assert r.status_code == 403
    assert r.json()["detail"]["grund"] == "bestaetigung_noetig"
    # Bestätigung eines anderen Superadmins taugt auch nicht.
    anderer = await _bestaetigung(_sitzung(konten["anderer"]))
    r = await _verzeichnis(_sitzung(user), anderer, ziel="/srv/neu")
    assert r.status_code == 403
    assert _auftragsdateien(pfade) == []


async def test_verzeichnis_mit_bestaetigung_202(konten, pfade):
    _eingebunden(pfade)
    user = konten["admin"]
    login = _sitzung(user)
    b = await _bestaetigung(login)
    r = await _verzeichnis(login, b, ziel="/srv/neu")
    assert r.status_code == 202, r.text
    dateien = _auftragsdateien(pfade)
    assert [d.stem for d in dateien] == [r.json()["auftrag"]]
    assert _entschluesselt(dateien[0]) == {"art": "verzeichnis", "ziel": "/srv/neu", "mitnehmen": "1"}
    eintraege = [a for a in await _audit(user) if a.action == "admin.sicherung.verzeichnis_geaendert"]
    assert len(eintraege) == 1 and eintraege[0].detail["ziel"] == "/srv/neu"

    r = await _verzeichnis(login, b, ziel="/opt/convoyplan/backups/neu", mitnehmen=False)
    assert r.status_code == 202, r.text
    neu = [d for d in _auftragsdateien(pfade) if d.stem == r.json()["auftrag"]][0]
    assert _entschluesselt(neu)["mitnehmen"] == "0"


def test_verzeichnis_auftrag_liest_der_updater(pfade):
    """Feldnamen und Werte, wie ``_auftrag_verzeichnis`` sie erwartet (``ziel``, ``mitnehmen`` 1|0)."""
    for mit, erwartet in ((True, "1"), (False, "0")):
        i = sicherung_auftrag.schreiben("verzeichnis", {"ziel": "/srv/neu", "mitnehmen": "1" if mit else "0"})
        d = pfade / "auftraege" / f"{i}.json"
        r = subprocess.run(
            ["bash", "-c", 'log() { :; }; export SICHERUNG_STATUS_DIR="$2"; source "$1"; '
                           '_auftrag_wert "$3" art; printf "|"; _auftrag_wert "$3" ziel; printf "|"; '
                           '_auftrag_wert "$3" mitnehmen',
             "x", str(SKRIPT), str(pfade), str(d)], capture_output=True, text=True, cwd=pfade)
        assert r.returncode == 0, r.stderr
        assert r.stdout == f"verzeichnis|/srv/neu|{erwartet}"


async def test_verzeichnis_waehrend_sicherung_409(konten, pfade):
    jetzt = _jetzt_iso()
    _eingebunden(pfade, laeuft={"beginn": jetzt, "ausloeser": "zeitplan"})
    assert sicherung.status(json.loads((pfade / "sicherung.json").read_text()),
                            datetime.now(timezone.utc))["laeuft"] is True
    login = _sitzung(konten["admin"])
    r = await _verzeichnis(login, await _bestaetigung(login), ziel="/srv/neu")
    assert r.status_code == 409
    assert "Sicherung läuft" in r.json()["detail"]
    assert _auftragsdateien(pfade) == []


@pytest.mark.parametrize("fall", ["region", "update"])
async def test_verzeichnis_stack_beschaeftigt_409(fall, konten, pfade, monkeypatch):
    _eingebunden(pfade)
    if fall == "region":
        monkeypatch.setattr(region_switch, "is_busy", lambda: True)
    else:
        (pfade / "trigger").write_text("1")
    login = _sitzung(konten["admin"])
    r = await _verzeichnis(login, await _bestaetigung(login), ziel="/srv/neu")
    assert r.status_code == 409
    assert _auftragsdateien(pfade) == []


@pytest.mark.parametrize("zeitplan", [
    {"art": "timer", "uebernehmbar": True, "uhrzeit": "03:15"},
    {"art": "timer", "uebernehmbar": False, "uhrzeit": "03:15"},
    None,
])
async def test_verzeichnis_zeitplan_beim_timer_409(zeitplan, konten, pfade):
    """Sonst sicherte der systemd-Timer weiter ins alte Verzeichnis (zwei Sicherungsorte)."""
    _eingebunden(pfade, zeitplan=zeitplan)
    login = _sitzung(konten["admin"])
    r = await _verzeichnis(login, await _bestaetigung(login), ziel="/srv/neu")
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["grund"] == "zeitplan_beim_timer"
    assert "Zeitplan im Portal übernehmen" in r.json()["detail"]["meldung"]
    assert _auftragsdateien(pfade) == []
    assert not [a for a in await _audit(konten["admin"]) if a.action == "admin.sicherung.verzeichnis_geaendert"]


async def test_verzeichnis_nicht_eingebunden_409(konten, pfade):
    (pfade / "sicherung.json").write_text(json.dumps({
        "eingebunden": False, "grund": "nicht eingebunden", "gespiegelt_at": _jetzt_iso(),
        "einbinden": {"moeglich": True, "installation": "/opt/convoyplan"}}))
    login = _sitzung(konten["admin"])
    r = await _verzeichnis(login, await _bestaetigung(login), ziel="/srv/neu")
    assert r.status_code == 409
    assert _auftragsdateien(pfade) == []


async def test_verzeichnis_pfadregel_422(konten, pfade):
    _eingebunden(pfade)
    login = _sitzung(konten["admin"])
    b = await _bestaetigung(login)
    for ziel in ("/etc/x", "relativ", "/opt/convoyplan/daten", "/opt", "/opt/convoyplan", "/srv/a b"):
        r = await _verzeichnis(login, b, ziel=ziel)
        assert r.status_code == 422, ziel
    assert _auftragsdateien(pfade) == []


async def test_antwort_ohne_passwort(konten, pfade):
    """Das Passwort steht in keiner Antwort und keinem Audit-Detail — weder bei Erfolg noch bei Absage."""
    _eingebunden(pfade)
    user = konten["admin"]
    login = _sitzung(user)
    antworten = [await _bestaetigen(login, passwort=PASSWORT),
                 await _bestaetigen(login, passwort=PASSWORT + "x"),
                 # Ungültige Körper: FastAPIs 422 schickte die Eingabe zurück.
                 await _bestaetigen(login, passwort=PASSWORT, challenge_id="x", credential={}),
                 await _bestaetigen(login, passwort=PASSWORT, unbekannt=1),
                 await _bestaetigen(login, passwort=PASSWORT * 100)]
    assert [r.status_code for r in antworten] == [200, 401, 422, 422, 422]
    b = antworten[0].json()["bestaetigung"]
    antworten.append(await _verzeichnis(login, b, ziel="/srv/neu"))
    for r in antworten:
        assert PASSWORT not in r.text
    nutzlast = _jwt.decode(b, options={"verify_signature": False})
    assert PASSWORT not in json.dumps(nutzlast)
    for a in await _audit(user):
        assert PASSWORT not in json.dumps(a.detail or {})
