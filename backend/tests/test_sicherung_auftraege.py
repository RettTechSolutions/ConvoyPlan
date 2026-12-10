"""Aufträge des Portals an den Updater: Ablage, Ergebnis, Einbinden, Zeitplan."""
import base64
import json
import os
import pathlib
import re
import stat
import subprocess
import time
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.routes import admin as admin_routes
from app.database import get_db
from app.main import app
from app.services import region_switch, sicherung, sicherung_auftrag

SKRIPT = pathlib.Path(__file__).resolve().parents[2] / "docker" / "updater" / "sicherung.sh"


@pytest.fixture
def pfade(tmp_path, monkeypatch):
    monkeypatch.setattr(sicherung, "SPIEGEL", str(tmp_path / "sicherung.json"))
    monkeypatch.setattr(sicherung, "TRIGGER", str(tmp_path / "backup-trigger"))
    monkeypatch.setattr(admin_routes, "TRIGGER_FILE", str(tmp_path / "trigger"))
    monkeypatch.setattr(sicherung_auftrag, "AUFTRAEGE_DIR", str(tmp_path / "auftraege"))
    monkeypatch.setattr(region_switch, "is_busy", lambda: False)
    return tmp_path


@pytest.fixture
def als_superadmin():
    from app.api.deps import require_superadmin
    user = MagicMock()
    user.is_superadmin = True
    user.email = "root@example.org"
    app.dependency_overrides[require_superadmin] = lambda: user
    db = MagicMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()

    async def _db():
        yield db

    app.dependency_overrides[get_db] = _db
    yield db
    app.dependency_overrides.clear()


def _jetzt() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _nicht_eingebunden(pfade, moeglich=True, **kw):
    s = {"eingebunden": False, "grund": "nicht eingebunden", "gespiegelt_at": _jetzt(),
         "einbinden": {"moeglich": moeglich, "grund": None if moeglich else "Compose zu alt",
                       "installation": "/opt/convoyplan", "ziel": "/opt/convoyplan/backups"}}
    s.update(kw)
    (pfade / "sicherung.json").write_text(json.dumps(s))


def _eingebunden(pfade, **kw):
    s = {"eingebunden": True, "grund": None, "gespiegelt_at": _jetzt(),
         "index": {"ziel": "/srv/b", "aufbewahrung_tage": 14, "sicherungen": []},
         "letzter_lauf": None, "laeuft": None}
    s.update(kw)
    (pfade / "sicherung.json").write_text(json.dumps(s))


async def _call(methode, pfad, **kw):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        return await getattr(c, methode)(pfad, **kw)


def _auftragsdateien(pfade):
    return sorted((pfade / "auftraege").glob("*.json")) if (pfade / "auftraege").exists() else []


def _entschluesselt(datei):
    return {k: base64.b64decode(v).decode() for k, v in json.loads(datei.read_text()).items()}


# ── Ablage ───────────────────────────────────────────────────────────────────

def test_auftrag_datei_600_und_base64(pfade):
    i = sicherung_auftrag.schreiben("zeitplan", {"uhrzeit": "03:15", "aufbewahrung_tage": "14"})
    d = pfade / "auftraege" / f"{i}.json"
    assert stat.S_IMODE(d.stat().st_mode) == 0o600
    assert stat.S_IMODE((pfade / "auftraege").stat().st_mode) == 0o700
    roh = json.loads(d.read_text())
    assert d.read_text().count("\n") == 1
    assert all(re.fullmatch(r"[A-Za-z0-9+/=]*", v) for v in roh.values())
    assert _entschluesselt(d) == {"art": "zeitplan", "uhrzeit": "03:15", "aufbewahrung_tage": "14"}


def test_keine_halbe_datei_und_kein_rest(pfade):
    sicherung_auftrag.schreiben("zeitplan", {"uhrzeit": "03:15"})
    assert [p.name for p in (pfade / "auftraege").iterdir() if not p.name.endswith(".json")] == []


def test_ungueltige_art_und_schluessel(pfade):
    with pytest.raises(ValueError):
        sicherung_auftrag.schreiben("rm_rf", {})
    with pytest.raises(ValueError):
        sicherung_auftrag.schreiben("zeitplan", {"Ziel": "x"})


def test_ablagefehler(pfade, monkeypatch):
    monkeypatch.setattr(os, "makedirs", lambda *a, **k: (_ for _ in ()).throw(PermissionError("ro")))
    with pytest.raises(sicherung_auftrag.AblageFehler):
        sicherung_auftrag.schreiben("zeitplan", {})


def test_sonderzeichen_rundreise(pfade):
    wert = 'a"b\\c\'d $(touch x)\nzeile'
    i = sicherung_auftrag.schreiben("einbinden", {"ziel": wert})
    d = pfade / "auftraege" / f"{i}.json"
    r = subprocess.run(
        ["bash", "-c", 'log() { :; }; export SICHERUNG_STATUS_DIR="$2"; source "$1"; '
                       '_auftrag_wert "$3" ziel; printf "|"; _auftrag_wert "$3" art',
         "x", str(SKRIPT), str(pfade), str(d)], capture_output=True, text=True, cwd=pfade)
    assert r.returncode == 0
    assert r.stdout == wert + "|einbinden"
    assert not (pfade / "x").exists()


# ── Ergebnis und Verfall ─────────────────────────────────────────────────────

def test_verfall_nach_10_minuten(pfade):
    i = sicherung_auftrag.schreiben("zeitplan", {"uhrzeit": "03:15"})
    d = pfade / "auftraege" / f"{i}.json"
    t0 = d.stat().st_mtime
    assert sicherung_auftrag.ergebnis(i, t0 + 10)["status"] == "offen"
    assert sicherung_auftrag.aufraeumen(t0 + 599) == 0 and d.exists()
    assert sicherung_auftrag.aufraeumen(t0 + 601) == 1
    assert not d.exists()
    assert sicherung_auftrag.ergebnis(i, t0 + 602) == {"status": "verfallen"}
    # Ergebnis und Merker verschwinden nach einer Stunde.
    sicherung_auftrag.aufraeumen(t0 + 601 + 3601)
    assert list((pfade / "auftraege").iterdir()) == []


def test_ergebnis_positivliste(pfade):
    i = str(uuid.uuid4())
    (pfade / "auftraege").mkdir()
    (pfade / "auftraege" / f"{i}.ergebnis.json").write_text(json.dumps({
        "auftrag": i, "art": "einbinden", "ok": True, "code": "ok", "meldung": "Erledigt.",
        "ende": "2026-12-09T10:00:00Z", "aktiv_ab": "x", "geheim": "nein", "pfad": "/srv"}))
    r = sicherung_auftrag.ergebnis(i, time.time())
    assert r == {"status": "fertig", "ok": True, "code": "ok", "meldung": "Erledigt.", "aktiv_ab": "x"}


def test_aufgenommen_ohne_ergebnis_ist_offen(pfade):
    (pfade / "auftraege").mkdir()
    assert sicherung_auftrag.ergebnis(str(uuid.uuid4()), time.time()) == {"status": "offen"}


async def test_auftrag_id_kein_pfad(pfade, als_superadmin):
    for roh in ("..%2Fx", "x", "1234", "../../etc/passwd"):
        r = await _call("get", f"/api/admin/sicherung/auftraege/{roh}")
        assert r.status_code == 404


async def test_ergebnis_route(pfade, als_superadmin):
    i = sicherung_auftrag.schreiben("zeitplan", {"uhrzeit": "03:15"})
    r = await _call("get", f"/api/admin/sicherung/auftraege/{i}")
    assert r.status_code == 200 and r.json() == {"status": "offen"}


# ── Einbinden ────────────────────────────────────────────────────────────────

async def test_einbinden_202_audit(pfade, als_superadmin):
    _nicht_eingebunden(pfade)
    r = await _call("post", "/api/admin/sicherung/einbinden", json={"ziel": "/srv/sicherung"})
    assert r.status_code == 202
    dateien = _auftragsdateien(pfade)
    assert [d.stem for d in dateien] == [r.json()["auftrag"]]
    assert _entschluesselt(dateien[0]) == {"art": "einbinden", "ziel": "/srv/sicherung"}
    zeilen = [c.args[0] for c in als_superadmin.add.call_args_list]
    assert any(getattr(z, "action", None) == "admin.sicherung.eingebunden" for z in zeilen)


async def test_einbinden_ohne_ziel(pfade, als_superadmin):
    _nicht_eingebunden(pfade)
    r = await _call("post", "/api/admin/sicherung/einbinden", json={})
    assert r.status_code == 202
    assert _entschluesselt(_auftragsdateien(pfade)[0]) == {"art": "einbinden"}


async def test_einbinden_eingebunden_409(pfade, als_superadmin):
    _eingebunden(pfade)
    r = await _call("post", "/api/admin/sicherung/einbinden", json={})
    assert r.status_code == 409
    assert _auftragsdateien(pfade) == []


async def test_einbinden_nicht_moeglich_409_mit_grund(pfade, als_superadmin):
    _nicht_eingebunden(pfade, moeglich=False)
    r = await _call("post", "/api/admin/sicherung/einbinden", json={})
    assert r.status_code == 409 and "Compose zu alt" in r.json()["detail"]


async def test_einbinden_ungueltiges_ziel_422(pfade, als_superadmin):
    _nicht_eingebunden(pfade)
    for ziel in ("/etc/x", "relativ", "/opt/convoyplan/daten", "/opt"):
        r = await _call("post", "/api/admin/sicherung/einbinden", json={"ziel": ziel})
        assert r.status_code == 422, ziel
    assert _auftragsdateien(pfade) == []


async def test_einbinden_unbekanntes_feld_422(pfade, als_superadmin):
    _nicht_eingebunden(pfade)
    r = await _call("post", "/api/admin/sicherung/einbinden", json={"ziel": "/srv/x", "x": 1})
    assert r.status_code == 422


@pytest.mark.parametrize("fall", ["sicherung", "upload", "region", "update"])
async def test_einbinden_409_wenn_der_stack_beschaeftigt_ist(fall, pfade, als_superadmin, monkeypatch):
    _nicht_eingebunden(pfade)
    if fall == "upload":
        monkeypatch.setattr(sicherung, "status", lambda s, j: {
            "zustand": "nicht_eingebunden", "grund": None, "laeuft": False,
            "offsite": {"laeuft": True}, "einbinden": {"moeglich": True, "installation": "/opt/convoyplan"}})
    elif fall == "sicherung":
        monkeypatch.setattr(sicherung, "status", lambda s, j: {
            "zustand": "nicht_eingebunden", "grund": None, "laeuft": True,
            "offsite": {"laeuft": False}, "einbinden": {"moeglich": True, "installation": "/opt/convoyplan"}})
    elif fall == "region":
        monkeypatch.setattr(region_switch, "is_busy", lambda: True)
    else:
        (pfade / "trigger").write_text("x")
    r = await _call("post", "/api/admin/sicherung/einbinden", json={})
    assert r.status_code == 409
    assert _auftragsdateien(pfade) == []


async def test_einbinden_503_bei_nicht_beschreibbarem_volume(pfade, als_superadmin, monkeypatch):
    _nicht_eingebunden(pfade)
    monkeypatch.setattr(os, "makedirs", lambda *a, **k: (_ for _ in ()).throw(PermissionError("ro")))
    r = await _call("post", "/api/admin/sicherung/einbinden", json={})
    assert r.status_code == 503


# ── Zeitplan ─────────────────────────────────────────────────────────────────

async def test_zeitplan_grenzen(pfade, als_superadmin):
    _eingebunden(pfade)
    for body in ({"uhrzeit": "03:15", "aufbewahrung_tage": 0},
                 {"uhrzeit": "03:15", "aufbewahrung_tage": 366},
                 {"uhrzeit": "3:15", "aufbewahrung_tage": 14},
                 {"uhrzeit": "24:00", "aufbewahrung_tage": 14},
                 {"uhrzeit": "03:15\n", "aufbewahrung_tage": 14},
                 {"uhrzeit": "03:60", "aufbewahrung_tage": 14},
                 {"uhrzeit": "03:15"},
                 {"uhrzeit": "03:15", "aufbewahrung_tage": 14, "x": 1}):
        r = await _call("put", "/api/admin/sicherung/zeitplan", json=body)
        assert r.status_code == 422, body
    assert _auftragsdateien(pfade) == []
    r = await _call("put", "/api/admin/sicherung/zeitplan", json={"uhrzeit": "03:15", "aufbewahrung_tage": 14})
    assert r.status_code == 202
    assert _entschluesselt(_auftragsdateien(pfade)[0]) == {
        "art": "zeitplan", "uhrzeit": "03:15", "aufbewahrung_tage": "14"}
    r = await _call("put", "/api/admin/sicherung/zeitplan", json={"uhrzeit": "00:00", "aufbewahrung_tage": 365})
    assert r.status_code == 202


async def test_zeitplan_audit(pfade, als_superadmin):
    _eingebunden(pfade)
    await _call("put", "/api/admin/sicherung/zeitplan", json={"uhrzeit": "03:15", "aufbewahrung_tage": 14})
    zeilen = [c.args[0] for c in als_superadmin.add.call_args_list]
    assert any(getattr(z, "action", None) == "admin.sicherung.zeitplan_geaendert" for z in zeilen)


async def test_zeitplan_uebernehmen_nur_mit_neuem_backup_sh(pfade, als_superadmin):
    """Liegt der Zeitplan beim Timer, gibt ihn das Portal dem Updater — aber nur, wenn backup.sh
    BACKUP_ZEITPLAN kennt; sonst liefe ein altes Skript zusätzlich vom Timer."""
    body = {"uhrzeit": "03:15", "aufbewahrung_tage": 14}
    _eingebunden(pfade, zeitplan={"art": "timer", "uebernehmbar": False, "uhrzeit": "03:15"})
    r = await _call("put", "/api/admin/sicherung/zeitplan", json=body)
    assert r.status_code == 409 and r.json()["detail"]["grund"] == "skript_veraltet"
    assert _auftragsdateien(pfade) == []
    _eingebunden(pfade, zeitplan={"art": "timer", "uebernehmbar": True, "uhrzeit": "03:15"})
    r = await _call("put", "/api/admin/sicherung/zeitplan", json=body)
    assert r.status_code == 202, r.text
    _eingebunden(pfade, zeitplan={"art": "updater", "uebernehmbar": True, "uhrzeit": "03:15"})
    r = await _call("put", "/api/admin/sicherung/zeitplan", json=body)
    assert r.status_code == 202, r.text


def test_verfallen_vom_updater_ist_verfallen(pfade):
    """Der Updater verwirft einen Auftrag nach VERFALL_S und meldet code verfallen."""
    i = sicherung_auftrag.schreiben("zeitplan", {"uhrzeit": "03:15"})
    (pfade / "auftraege" / f"{i}.json").unlink()
    (pfade / "auftraege" / f"{i}.ergebnis.json").write_text(json.dumps(
        {"auftrag": i, "art": "zeitplan", "ok": False, "code": "verfallen",
         "meldung": "Der Auftrag lag zu lange und wurde verworfen.", "ende": "2026-12-09T12:00:00Z"}))
    assert sicherung_auftrag.ergebnis(i, time.time()) == {"status": "verfallen"}


def test_updater_verwirft_nach_derselben_frist():
    text = SKRIPT.read_text()
    assert f"AUFTRAG_VERFALL_S={sicherung_auftrag.VERFALL_S}" in text


async def test_zeitplan_nicht_eingebunden_409(pfade, als_superadmin):
    _nicht_eingebunden(pfade)
    r = await _call("put", "/api/admin/sicherung/zeitplan", json={"uhrzeit": "03:15", "aufbewahrung_tage": 14})
    assert r.status_code == 409
    assert _auftragsdateien(pfade) == []


# ── Rechte ───────────────────────────────────────────────────────────────────

async def test_nicht_superadmin_403(pfade):
    from app.api.deps import TokenData, get_token_data
    _eingebunden(pfade)
    app.dependency_overrides[get_token_data] = lambda: TokenData(user_id=uuid.uuid4())
    try:
        for m, p, kw in (("post", "/api/admin/sicherung/einbinden", {"json": {}}),
                         ("put", "/api/admin/sicherung/zeitplan",
                          {"json": {"uhrzeit": "03:15", "aufbewahrung_tage": 14}}),
                         ("get", f"/api/admin/sicherung/auftraege/{uuid.uuid4()}", {})):
            assert (await _call(m, p, **kw)).status_code == 403
    finally:
        app.dependency_overrides.clear()
    assert _auftragsdateien(pfade) == []


def test_alle_routen_verlangen_superadmin():
    from app.api.deps import require_superadmin
    from app.api.routes import sicherung_verwaltung

    def aufrufe(dep):  # auch über require_bestaetigung, das selbst require_superadmin verlangt
        for d in dep.dependencies:
            yield d.call
            yield from aufrufe(d)

    assert len(sicherung_verwaltung.router.routes) == 17
    for route in sicherung_verwaltung.router.routes:
        assert require_superadmin in list(aufrufe(route.dependant)), route.path


async def test_ablage_scheitert_503_ohne_audit(pfade, als_superadmin, monkeypatch):
    monkeypatch.setattr(os, "makedirs", lambda *a, **k: (_ for _ in ()).throw(PermissionError("ro")))
    _nicht_eingebunden(pfade)
    assert (await _call("post", "/api/admin/sicherung/einbinden", json={})).status_code == 503
    _eingebunden(pfade)
    r = await _call("put", "/api/admin/sicherung/zeitplan",
                    json={"uhrzeit": "03:15", "aufbewahrung_tage": 14})
    assert r.status_code == 503
    assert als_superadmin.add.call_count == 0


def test_pfad_ausserhalb_des_verzeichnisses_ist_keyerror(pfade):
    for roh in ("../x", "/etc/passwd", "a/../../b"):
        with pytest.raises(KeyError):
            sicherung_auftrag._pfad(roh, ".json")
    with pytest.raises(KeyError):
        sicherung_auftrag._pfad("..", "/x")


# ── Skripte aktualisieren ────────────────────────────────────────────────────

ALLE_ARTEN = ["einbinden", "skripte", "verzeichnis", "zeitplan", "ziel_anlegen", "ziel_aendern",
              "ziel_pausieren", "ziel_fortsetzen", "ziel_entfernen", "ziel_abbrechen"]


def _skripte_spiegel(pfade, auftraege=ALLE_ARTEN, moeglich=True, **kw):
    _eingebunden(pfade, auftraege=auftraege,
                 einbinden={"moeglich": moeglich, "grund": None if moeglich else "Quellbau-Variante",
                            "installation": "/opt/convoyplan", "skripte_veraltet": True}, **kw)


@pytest.fixture
def bestaetigt(als_superadmin):
    from app.api.deps import require_superadmin
    from app.api.routes.sicherung_verwaltung import require_bestaetigung
    app.dependency_overrides[require_bestaetigung] = app.dependency_overrides[require_superadmin]
    return als_superadmin


async def test_skripte_braucht_bestaetigung(pfade, als_superadmin):
    _skripte_spiegel(pfade)
    r = await _call("post", "/api/admin/sicherung/skripte")
    assert r.status_code == 403 and r.json()["detail"]["grund"] == "bestaetigung_noetig"
    assert _auftragsdateien(pfade) == []


async def test_skripte_aktualisieren(pfade, bestaetigt):
    _skripte_spiegel(pfade)
    r = await _call("post", "/api/admin/sicherung/skripte")
    assert r.status_code == 202, r.text
    assert set(r.json()) == {"auftrag"}
    [datei] = _auftragsdateien(pfade)
    assert datei.stem == r.json()["auftrag"]
    assert _entschluesselt(datei) == {"art": "skripte"}
    zeilen = [c.args[0] for c in bestaetigt.add.call_args_list]
    assert any(getattr(z, "action", None) == "admin.sicherung.skripte_aktualisiert" for z in zeilen)


@pytest.mark.parametrize("auftraege", [None, [a for a in ALLE_ARTEN if a != "skripte"]])
async def test_skripte_aktualisieren_409_alt(pfade, bestaetigt, auftraege):
    _skripte_spiegel(pfade, auftraege=auftraege)
    r = await _call("post", "/api/admin/sicherung/skripte")
    assert r.status_code == 409 and r.json()["detail"]["grund"] == "updater_zu_alt"
    assert _auftragsdateien(pfade) == []
    assert bestaetigt.add.call_count == 0


@pytest.mark.parametrize("fall", ["sicherung", "region", "update"])
async def test_skripte_aktualisieren_409_beschaeftigt(fall, pfade, bestaetigt, monkeypatch):
    if fall == "sicherung":
        _skripte_spiegel(pfade, laeuft={"beginn": _jetzt()})
    else:
        _skripte_spiegel(pfade)
        if fall == "region":
            monkeypatch.setattr(region_switch, "is_busy", lambda: True)
        else:
            (pfade / "trigger").write_text("x")
    r = await _call("post", "/api/admin/sicherung/skripte")
    assert r.status_code == 409 and r.json()["detail"]["grund"] == "beschaeftigt"
    assert _auftragsdateien(pfade) == []


async def test_skripte_aktualisieren_409_nicht_moeglich(pfade, bestaetigt):
    _skripte_spiegel(pfade, moeglich=False)
    r = await _call("post", "/api/admin/sicherung/skripte")
    assert r.status_code == 409 and r.json()["detail"]["grund"] == "nicht_moeglich"
    assert "Quellbau-Variante" in r.json()["detail"]["meldung"]
    assert _auftragsdateien(pfade) == []


async def test_skripte_aktualisieren_409_nicht_eingebunden(pfade, bestaetigt):
    _nicht_eingebunden(pfade, auftraege=ALLE_ARTEN)
    r = await _call("post", "/api/admin/sicherung/skripte")
    assert r.status_code == 409 and r.json()["detail"]["grund"] == "nicht_moeglich"
    assert _auftragsdateien(pfade) == []
    assert bestaetigt.add.call_count == 0
