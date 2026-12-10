"""Sicherungsstatus im Portal: Zustand aus dem Spiegel des Updaters, 'Jetzt sichern'."""
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.database import get_db
from app.main import app
from app.services import offsite_register, sicherung

JETZT = datetime(2026, 12, 7, 12, 0, 0, tzinfo=timezone.utc)


def _z(delta: timedelta) -> str:
    return (JETZT - delta).strftime("%Y-%m-%dT%H:%M:%SZ")


def _eintrag(alter: timedelta, **extra):
    e = {"ordner": "x", "beginn": _z(alter + timedelta(minutes=5)), "ende": _z(alter),
         "groesse_bytes": 1000, "vollstaendig": True, "pruefsummen_ok": None}
    e.update(extra)
    return e


def _spiegel(**kw):
    s = {
        "eingebunden": True, "grund": None,
        "index": {"ziel": "/srv/backups", "aufbewahrung_tage": 14,
                  "sicherungen": [_eintrag(timedelta(hours=3))]},
        "letzter_lauf": {"ergebnis": "ok", "beginn": _z(timedelta(hours=3, minutes=5)),
                         "ende": _z(timedelta(hours=3)), "ordner": "x", "meldung": None,
                         "ausloeser": "portal"},
        "laeuft": None, "gespiegelt_at": _z(timedelta(seconds=30)),
    }
    s.update(kw)
    return s


def test_ok():
    r = sicherung.status(_spiegel(), JETZT)
    assert r["zustand"] == "ok"
    assert r["laeuft"] is False
    assert r["ziel"] == "/srv/backups" and r["aufbewahrung_tage"] == 14
    assert r["letzte_erfolgreiche"] == _z(timedelta(hours=3))
    assert len(r["sicherungen"]) == 1


def test_keine_datei_ist_updater_alt():
    r = sicherung.status(None, JETZT)
    assert r["zustand"] == "updater_alt" and r["grund"]


def test_spiegel_zu_alt():
    r = sicherung.status(_spiegel(gespiegelt_at=_z(timedelta(seconds=sicherung.SPIEGEL_ALT_S + 5))), JETZT)
    assert r["zustand"] == "updater_alt" and r["grund"]


def test_updater_alt_ist_neutral_formuliert():
    """Ein Spiegel veraltet auch, wenn der Updater lange arbeitet (Update, Regionswechsel):
    der Grund sagt nur, dass gerade kein Stand kommt — keine Behauptung über seine Version."""
    for spiegel in (None, _spiegel(gespiegelt_at=_z(timedelta(seconds=sicherung.SPIEGEL_ALT_S + 5)))):
        grund = sicherung.status(spiegel, JETZT)["grund"]
        assert "meldet gerade keinen Sicherungsstand" in grund
        assert "alt" not in grund.split() and "Version" not in grund


def test_spiegel_ohne_lesbaren_zeitstempel():
    assert sicherung.status(_spiegel(gespiegelt_at="gestern"), JETZT)["zustand"] == "updater_alt"
    assert sicherung.status({"eingebunden": True}, JETZT)["zustand"] == "updater_alt"


def test_nicht_eingebunden():
    r = sicherung.status(_spiegel(eingebunden=False, grund="BACKUP_DIR fehlt", index=None,
                                  letzter_lauf=None), JETZT)
    assert r["zustand"] == "nicht_eingebunden"
    assert r["grund"] == "BACKUP_DIR fehlt"
    assert r["sicherungen"] == []


def test_laeuft_frisch():
    r = sicherung.status(_spiegel(laeuft={"beginn": _z(timedelta(minutes=3)), "ausloeser": "portal",
                                          "pid": 5}), JETZT)
    assert r["laeuft"] is True and r["zustand"] == "ok"


def test_veraltetes_laeuft():
    r = sicherung.status(_spiegel(laeuft={"beginn": _z(timedelta(seconds=sicherung.HOLD_MAX_S + 60)),
                                          "ausloeser": "timer", "pid": 5}), JETZT)
    assert r["laeuft"] is False
    assert r["zustand"] == "fehler"
    assert "abgebrochen" in r["grund"]


def test_laeuft_ohne_lesbaren_beginn_gilt_als_abgebrochen():
    r = sicherung.status(_spiegel(laeuft={"pid": 5}), JETZT)
    assert r["laeuft"] is False and r["zustand"] == "fehler"


def test_letzter_lauf_fehler():
    s = _spiegel(letzter_lauf={"ergebnis": "fehler", "beginn": _z(timedelta(hours=1)),
                               "ende": _z(timedelta(minutes=50)), "ordner": None,
                               "meldung": "pg_dump fehlgeschlagen", "ausloeser": "timer"})
    r = sicherung.status(s, JETZT)
    assert r["zustand"] == "fehler"
    assert "pg_dump" in r["grund"]
    assert r["letzter_lauf"]["ergebnis"] == "fehler"
    # die frühere erfolgreiche Sicherung bleibt sichtbar
    assert r["letzte_erfolgreiche"] == _z(timedelta(hours=3))


def test_zu_alt_ist_warnung():
    alt = timedelta(hours=sicherung.WARN_STUNDEN, minutes=1)
    s = _spiegel(index={"ziel": "/b", "aufbewahrung_tage": 14, "sicherungen": [_eintrag(alt)]},
                 letzter_lauf=None)
    r = sicherung.status(s, JETZT)
    assert r["zustand"] == "warnung" and r["grund"]
    assert r["letzte_erfolgreiche"] == _z(alt)


def test_genau_an_der_grenze_ist_ok():
    s = _spiegel(index={"ziel": "/b", "aufbewahrung_tage": 14,
                        "sicherungen": [_eintrag(timedelta(hours=sicherung.WARN_STUNDEN))]},
                 letzter_lauf=None)
    assert sicherung.status(s, JETZT)["zustand"] == "ok"


def test_noch_keine_sicherung_ist_warnung():
    r = sicherung.status(_spiegel(index={"ziel": "/b", "aufbewahrung_tage": 14, "sicherungen": []},
                                  letzter_lauf=None), JETZT)
    assert r["zustand"] == "warnung" and r["letzte_erfolgreiche"] is None


def test_index_fehlt_ganz_ist_warnung():
    r = sicherung.status(_spiegel(index=None, letzter_lauf=None), JETZT)
    assert r["zustand"] == "warnung" and r["sicherungen"] == []


def test_alte_ordner_ohne_status_sind_kein_fehler_und_zaehlen_nicht():
    alt = {"ordner": "20260101-020000", "beginn": None, "ende": None, "groesse_bytes": 5,
           "vollstaendig": False, "pruefsummen_ok": None}
    # daneben gibt es eine frische erfolgreiche: die gilt, der Altbestand stört nicht
    s = _spiegel(index={"ziel": "/b", "aufbewahrung_tage": 14,
                        "sicherungen": [_eintrag(timedelta(hours=2)), alt]})
    r = sicherung.status(s, JETZT)
    assert r["zustand"] == "ok"
    assert r["letzte_erfolgreiche"] == _z(timedelta(hours=2))
    assert len(r["sicherungen"]) == 2


def test_nur_altbestand_ist_warnung_nicht_fehler():
    alt = {"ordner": "20260101-020000", "beginn": None, "ende": None, "groesse_bytes": 5,
           "vollstaendig": False, "pruefsummen_ok": None}
    s = _spiegel(index={"ziel": "/b", "aufbewahrung_tage": 14, "sicherungen": [alt]},
                 letzter_lauf=None)
    r = sicherung.status(s, JETZT)
    assert r["zustand"] == "warnung"
    assert r["letzte_erfolgreiche"] is None


def test_unvollstaendiger_lauf_zaehlt_nicht_als_erfolg():
    halb = _eintrag(timedelta(hours=1), vollstaendig=False)
    s = _spiegel(index={"ziel": "/b", "aufbewahrung_tage": 14, "sicherungen": [halb]},
                 letzter_lauf=None)
    assert sicherung.status(s, JETZT)["letzte_erfolgreiche"] is None


def test_kaputte_form_wirft_nicht():
    for index in ("text", [], {"sicherungen": "x"}, {"sicherungen": [1, None, {"ende": 5}]}):
        r = sicherung.status(_spiegel(index=index, letzter_lauf="kaputt"), JETZT)
        assert r["zustand"] in {"ok", "warnung", "fehler"}


# ── Routen ────────────────────────────────────────────────────────────────────

@pytest.fixture
def pfade(tmp_path, monkeypatch):
    monkeypatch.setattr(sicherung, "SPIEGEL", str(tmp_path / "sicherung.json"))
    monkeypatch.setattr(sicherung, "TRIGGER", str(tmp_path / "backup-trigger"))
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


def _spiegel_jetzt(**kw):
    s = _spiegel(**kw)
    s["gespiegelt_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return s


async def _call(methode, pfad):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        return await getattr(c, methode)(pfad)


async def test_get_ohne_spiegel_ist_updater_alt(pfade, als_superadmin):
    r = await _call("get", "/api/admin/sicherung")
    assert r.status_code == 200
    assert r.json()["zustand"] == "updater_alt"


async def test_get_unlesbarer_spiegel_ist_kein_500(pfade, als_superadmin):
    (pfade / "sicherung.json").write_text("{kaputt")
    r = await _call("get", "/api/admin/sicherung")
    assert r.status_code == 200
    assert r.json()["zustand"] == "updater_alt"


async def test_get_liest_spiegel(pfade, als_superadmin):
    (pfade / "sicherung.json").write_text(json.dumps(_spiegel_jetzt(
        index={"ziel": "/b", "aufbewahrung_tage": 14,
               # Gegen die echte Uhr, nicht gegen JETZT: die App bewertet mit
               # ``datetime.now``, und ein fester Zeitpunkt wurde nach 48 h zur
               # „warnung" (rot ab 2026-12-09).
               "sicherungen": [_eintrag(JETZT - datetime.now(timezone.utc) + timedelta(hours=1))]},
        letzter_lauf=None)))
    r = await _call("get", "/api/admin/sicherung")
    assert r.json()["zustand"] == "ok"
    assert r.json()["ziel"] == "/b"


async def test_jetzt_legt_trigger_an_und_zweiter_409(pfade, als_superadmin):
    (pfade / "sicherung.json").write_text(json.dumps(_spiegel_jetzt()))
    r = await _call("post", "/api/admin/sicherung/jetzt")
    assert r.status_code == 202
    assert (pfade / "backup-trigger").exists()
    r2 = await _call("post", "/api/admin/sicherung/jetzt")
    assert r2.status_code == 409


async def test_jetzt_schreibt_audit(pfade, als_superadmin):
    (pfade / "sicherung.json").write_text(json.dumps(_spiegel_jetzt()))
    await _call("post", "/api/admin/sicherung/jetzt")
    zeilen = [c.args[0] for c in als_superadmin.add.call_args_list]
    assert any(getattr(z, "action", None) == "admin.backup.triggered" for z in zeilen)


async def test_jetzt_409_wenn_es_schon_laeuft(pfade, als_superadmin):
    jetzt = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    (pfade / "sicherung.json").write_text(json.dumps(_spiegel_jetzt(
        laeuft={"beginn": jetzt, "ausloeser": "timer", "pid": 1})))
    r = await _call("post", "/api/admin/sicherung/jetzt")
    assert r.status_code == 409
    assert not (pfade / "backup-trigger").exists()


async def test_jetzt_409_nicht_eingebunden_mit_grund(pfade, als_superadmin):
    (pfade / "sicherung.json").write_text(json.dumps(_spiegel_jetzt(
        eingebunden=False, grund="BACKUP_DIR fehlt", index=None, letzter_lauf=None)))
    r = await _call("post", "/api/admin/sicherung/jetzt")
    assert r.status_code == 409
    assert "BACKUP_DIR fehlt" in r.json()["detail"]
    assert not (pfade / "backup-trigger").exists()


async def test_jetzt_409_updater_alt(pfade, als_superadmin):
    r = await _call("post", "/api/admin/sicherung/jetzt")
    assert r.status_code == 409
    assert not (pfade / "backup-trigger").exists()


async def test_jetzt_503_bei_nicht_beschreibbarem_volume(pfade, als_superadmin, monkeypatch):
    (pfade / "sicherung.json").write_text(json.dumps(_spiegel_jetzt()))
    monkeypatch.setattr(sicherung, "TRIGGER", str(pfade / "gibt-es-nicht" / "x" / "t"))
    import os
    monkeypatch.setattr(os, "makedirs", lambda *a, **k: (_ for _ in ()).throw(PermissionError("ro")))
    r = await _call("post", "/api/admin/sicherung/jetzt")
    assert r.status_code == 503
    assert "nicht beschreibbar" in r.json()["detail"]


async def test_ohne_anmeldung_nicht_erreichbar(pfade):
    for m, p in (("get", "/api/admin/sicherung"), ("post", "/api/admin/sicherung/jetzt")):
        assert (await _call(m, p)).status_code in (401, 403)


def test_beide_routen_verlangen_superadmin():
    from app.api.deps import require_superadmin
    gefunden = 0
    from app.api.routes import admin
    for route in admin.router.routes:
        if route.path.startswith("/admin/sicherung"):
            gefunden += 1
            deps = [d.call for d in route.dependant.dependencies]
            assert require_superadmin in deps
    assert gefunden == 3


# ── Kopie außer Haus ─────────────────────────────────────────────────────────

def _off_status(alter: timedelta = timedelta(hours=2), **kw):
    s = {"ergebnis": "ok", "beginn": _z(alter + timedelta(minutes=10)), "ende": _z(alter),
         "ordner_neu": 1, "bytes_neu": 1000, "modus": "anbieter", "aufbewahrung_tage": 30,
         "anbieter": "s3", "meldung": None, "ausloeser": "backup"}
    s.update(kw)
    return s


def _off(status=None, laeuft=None, **kw):
    o = {"eingerichtet": True, "grund": None, "status": status, "laeuft": laeuft}
    o.update(kw)
    return o


def _mit_off(**kw):
    return _spiegel(offsite=_off(**kw))


def test_offsite_ok():
    r = sicherung.status(_mit_off(status=_off_status()), JETZT)["offsite"]
    assert r["zustand"] == "ok" and r["grund"] is None and r["laeuft"] is False
    assert r["modus"] == "anbieter" and r["aufbewahrung_tage"] == 30 and r["anbieter"] == "s3"
    assert r["letzte_erfolgreiche"] == _z(timedelta(hours=2))
    assert r["letzter_lauf"]["ergebnis"] == "ok"


def test_offsite_ohne_zielangaben():
    r = sicherung.status(_mit_off(status=_off_status(
        bucket="geheim", remote="x", pfad="/y")), JETZT)["offsite"]
    assert set(r) == {"zustand", "grund", "laeuft", "modus", "aufbewahrung_tage", "anbieter", "ziele",
                      "letzte_erfolgreiche", "letzter_lauf", "typen"}
    assert set(r["letzter_lauf"]) == {
        "ergebnis", "beginn", "ende", "ordner_neu", "bytes_neu", "modus", "aufbewahrung_tage",
        "anbieter", "meldung", "ausloeser"}
    assert not {"bucket", "remote", "pfad"} & set(r["letzter_lauf"])
    assert "geheim" not in json.dumps(r)


def test_offsite_nicht_eingerichtet():
    r = sicherung.status(_mit_off(eingerichtet=False, grund="nicht eingerichtet"), JETZT)["offsite"]
    assert r["zustand"] == "nicht_eingerichtet" and r["grund"] == "nicht eingerichtet"
    assert r["laeuft"] is False and r["modus"] is None


def test_offsite_ergebnis_nicht_eingerichtet_ist_kein_fehler():
    # Der Updater sieht kein Ziel: der Stand sagt dasselbe, ohne Fehler.
    r = sicherung.status(_mit_off(eingerichtet=False, grund="nicht eingerichtet", status=_off_status(
        ergebnis="nicht_eingerichtet", meldung="Kein Ziel")), JETZT)["offsite"]
    assert r["zustand"] == "nicht_eingerichtet"


def test_offsite_frisch_eingerichtet_trotz_altem_stand_nicht_eingerichtet():
    # offsite-einrichten.sh lief nach dem letzten Backup: offsite.json ist noch von vorher.
    r = sicherung.status(_mit_off(status=_off_status(
        ergebnis="nicht_eingerichtet", meldung="Kein Ziel")), JETZT)["offsite"]
    assert r["zustand"] == "warnung"
    assert "noch keine erfolgreiche" in r["grund"]


def test_offsite_alter_updater_ohne_block():
    r = sicherung.status(_spiegel(), JETZT)["offsite"]
    assert r["zustand"] == "nicht_eingerichtet"
    assert "Updater" in r["grund"]


def test_offsite_bei_updater_alt_traegt_grund_der_sicherung():
    r = sicherung.status(None, JETZT)
    assert r["offsite"]["zustand"] == "nicht_eingerichtet"
    assert r["offsite"]["grund"] == r["grund"]


def test_offsite_laeuft_frisch():
    r = sicherung.status(_mit_off(status=_off_status(), laeuft={
        "beginn": _z(timedelta(minutes=5)), "ausloeser": "portal", "pid": 3}), JETZT)["offsite"]
    assert r["laeuft"] is True and r["zustand"] == "ok"


def test_offsite_veraltetes_laeuft():
    r = sicherung.status(_mit_off(status=_off_status(), laeuft={
        "beginn": _z(timedelta(seconds=sicherung.OFFSITE_HOLD_MAX_S + 60)),
        "ausloeser": "portal", "pid": 3}), JETZT)["offsite"]
    assert r["laeuft"] is False and r["zustand"] == "fehler"
    assert "Upload abgebrochen" in r["grund"]


def test_offsite_verwaister_lauf_ist_abgebrochen_und_haelt_nichts():
    # Der Updater meldet die Marke als verwaist (Sperre frei): frisch oder nicht, abgebrochen.
    r = sicherung.status(_mit_off(status=_off_status(), verwaist=True, laeuft={
        "beginn": _z(timedelta(minutes=5)), "ausloeser": "portal", "pid": 3}), JETZT)["offsite"]
    assert r["laeuft"] is False and r["zustand"] == "fehler"
    assert "Upload abgebrochen" in r["grund"] and "nächste Upload" in r["grund"]


def test_offsite_verwaist_ohne_laufmarke_aendert_nichts():
    r = sicherung.status(_mit_off(status=_off_status(), verwaist=True), JETZT)["offsite"]
    assert r["zustand"] == "ok" and r["laeuft"] is False


def test_offsite_frist_aus_dem_spiegel():
    # OFFSITE_HOLD_MAX=3600 in der .env: nach 90 min gilt der Lauf als abgebrochen,
    # nicht erst nach den 6 h der Vorgabe.
    laeuft = {"beginn": _z(timedelta(minutes=90)), "ausloeser": "portal", "pid": 3}
    r = sicherung.status(_mit_off(status=_off_status(), laeuft=laeuft, hold_max_s=3600), JETZT)["offsite"]
    assert r["zustand"] == "fehler" and "seit über 1 Stunde" in r["grund"]
    r = sicherung.status(_mit_off(status=_off_status(), laeuft=laeuft), JETZT)["offsite"]
    assert r["laeuft"] is True


def test_unplausible_frist_gilt_nicht():
    laeuft = {"beginn": _z(timedelta(minutes=90)), "ausloeser": "portal", "pid": 3}
    for wert in (0, 5, True, "3600", 10 * 86400, None):
        r = sicherung.status(_mit_off(status=_off_status(), laeuft=laeuft, hold_max_s=wert), JETZT)["offsite"]
        assert r["laeuft"] is True, wert


def test_backup_frist_aus_dem_spiegel():
    laeuft = {"beginn": _z(timedelta(minutes=45)), "ausloeser": "portal"}
    r = sicherung.status(_spiegel(laeuft=laeuft, hold_max_s=1800), JETZT)
    assert r["laeuft"] is False and r["zustand"] == "fehler" and "seit über 30 Minuten" in r["grund"]
    assert sicherung.status(_spiegel(laeuft=laeuft), JETZT)["laeuft"] is True


def test_offsite_modus_und_aufbewahrung_vor_dem_ersten_lauf():
    r = sicherung.status(_mit_off(status=None, modus="server", aufbewahrung_tage=45), JETZT)["offsite"]
    assert r["modus"] == "server" and r["aufbewahrung_tage"] == 45 and r["zustand"] == "warnung"
    # Der letzte Lauf geht vor; Unsinn aus dem Spiegel wird verworfen.
    r = sicherung.status(_mit_off(status=_off_status(), modus="server", aufbewahrung_tage=45), JETZT)["offsite"]
    assert r["modus"] == "anbieter" and r["aufbewahrung_tage"] == 30
    r = sicherung.status(_mit_off(status=None, modus="alles", aufbewahrung_tage="viel"), JETZT)["offsite"]
    assert r["modus"] is None and r["aufbewahrung_tage"] is None


def test_offsite_letzter_lauf_fehler():
    r = sicherung.status(_mit_off(status=_off_status(
        ergebnis="fehler", meldung="Ziel nicht erreichbar")), JETZT)["offsite"]
    assert r["zustand"] == "fehler" and r["grund"] == "Ziel nicht erreichbar"


def test_offsite_zu_alt_ist_warnung():
    r = sicherung.status(_mit_off(status=_off_status(timedelta(hours=49))), JETZT)["offsite"]
    assert r["zustand"] == "warnung"


def test_offsite_noch_nie_hochgeladen_ist_warnung():
    r = sicherung.status(_mit_off(status=None), JETZT)["offsite"]
    assert r["zustand"] == "warnung" and r["letzte_erfolgreiche"] is None


def test_offsite_kaputte_form_wirft_nicht():
    for o in ("text", [], {"eingerichtet": True, "status": "x", "laeuft": 5}):
        r = sicherung.status(_spiegel(offsite=o), JETZT)["offsite"]
        assert r["zustand"] in {"ok", "warnung", "fehler", "nicht_eingerichtet"}


@pytest.fixture
def off_pfade(pfade, monkeypatch):
    monkeypatch.setattr(sicherung, "OFFSITE_TRIGGER", str(pfade / "offsite-trigger"))
    return pfade


def _schreibe(pfade, **kw):
    (pfade / "sicherung.json").write_text(json.dumps(_spiegel_jetzt(offsite=_off(**kw))))


async def test_hochladen_legt_trigger_an_und_zweiter_409(off_pfade, als_superadmin):
    _schreibe(off_pfade, status=_off_status())
    r = await _call("post", "/api/admin/sicherung/hochladen")
    assert r.status_code == 202
    assert (off_pfade / "offsite-trigger").exists()
    assert (await _call("post", "/api/admin/sicherung/hochladen")).status_code == 409
    zeilen = [c.args[0] for c in als_superadmin.add.call_args_list]
    assert any(getattr(z, "action", None) == "admin.offsite.triggered" for z in zeilen)


async def test_hochladen_ohne_skript_409(off_pfade, als_superadmin):
    _schreibe(off_pfade, eingerichtet=False, grund="scripts/offsite.sh fehlt — Installer erneut ausführen")
    r = await _call("post", "/api/admin/sicherung/hochladen")
    assert r.status_code == 409
    assert "offsite.sh fehlt" in r.json()["detail"]
    assert not (off_pfade / "offsite-trigger").exists()


async def test_hochladen_409_wenn_es_schon_laeuft(off_pfade, als_superadmin):
    _schreibe(off_pfade, status=_off_status(), laeuft={
        "beginn": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "ausloeser": "backup", "pid": 1})
    assert (await _call("post", "/api/admin/sicherung/hochladen")).status_code == 409
    assert not (off_pfade / "offsite-trigger").exists()


async def test_hochladen_503_bei_nicht_beschreibbarem_volume(off_pfade, als_superadmin, monkeypatch):
    _schreibe(off_pfade, status=_off_status())
    import os
    monkeypatch.setattr(os, "makedirs", lambda *a, **k: (_ for _ in ()).throw(PermissionError("ro")))
    r = await _call("post", "/api/admin/sicherung/hochladen")
    assert r.status_code == 503


async def test_hochladen_ohne_superadmin_403(off_pfade):
    import uuid
    from app.api.deps import TokenData, get_token_data
    app.dependency_overrides[get_token_data] = lambda: TokenData(user_id=uuid.uuid4())
    try:
        r = await _call("post", "/api/admin/sicherung/hochladen")
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 403
    assert not (off_pfade / "offsite-trigger").exists()


def test_offsite_fehler_zeigt_letzte_erfolgreiche_weiter():
    alt = _z(timedelta(hours=20))
    r = sicherung.status(_mit_off(status=_off_status(
        ergebnis="fehler", meldung="Ziel nicht erreichbar", letzte_erfolgreiche=alt)), JETZT)["offsite"]
    assert r["zustand"] == "fehler" and r["grund"] == "Ziel nicht erreichbar"
    assert r["letzte_erfolgreiche"] == alt


def test_offsite_letzte_erfolgreiche_ueber_48h_ist_warnung():
    r = sicherung.status(_mit_off(status=_off_status(
        ergebnis="ok", letzte_erfolgreiche=_z(timedelta(hours=50)))), JETZT)["offsite"]
    assert r["zustand"] == "warnung"
    assert r["letzte_erfolgreiche"] == _z(timedelta(hours=50))


def test_offsite_ohne_feld_faellt_auf_ende_des_ok_laufs_zurueck():
    r = sicherung.status(_mit_off(status=_off_status(timedelta(hours=3))), JETZT)["offsite"]
    assert r["zustand"] == "ok" and r["letzte_erfolgreiche"] == _z(timedelta(hours=3))


def test_offsite_fehler_ohne_feld_und_ohne_erfolg_hat_kein_datum():
    r = sicherung.status(_mit_off(status=_off_status(ergebnis="fehler", meldung="x")), JETZT)["offsite"]
    assert r["zustand"] == "fehler" and r["letzte_erfolgreiche"] is None


def test_offsite_letzte_erfolgreiche_in_der_zukunft_ist_unbekannt():
    r = sicherung.status(_mit_off(status=_off_status(
        ergebnis="fehler", meldung="x", letzte_erfolgreiche=_z(-timedelta(days=30)))), JETZT)["offsite"]
    assert r["letzte_erfolgreiche"] is None
    r = sicherung.status(_mit_off(status=_off_status(
        ergebnis="ok", ende=_z(-timedelta(days=30)), letzte_erfolgreiche=_z(-timedelta(days=30)))), JETZT)["offsite"]
    assert r["zustand"] == "warnung"


def test_offsite_kleine_uhrenabweichung_wird_toleriert():
    r = sicherung.status(_mit_off(status=_off_status(
        letzte_erfolgreiche=_z(-timedelta(minutes=2)))), JETZT)["offsite"]
    assert r["zustand"] == "ok"


# ── Einbinden, Zeitplan, mehrere Ziele ───────────────────────────────────────

def _einb(**kw):
    e = {"moeglich": True, "grund": None, "installation": "/opt/convoyplan", "ziel": "/opt/convoyplan/backups",
         "ziel_quelle": "verzeichnis", "skripte_veraltet": False, "timer_gefunden": True,
         "unit_ohne_ausloeser": False, "befehl": "curl -sSL https://convoyplan.de/install.sh | bash"}
    e.update(kw)
    return e


def _zielkonf(id="a", **kw):
    z = {"id": id, "name": id.upper(), "art": "s3", "modus": "anbieter", "aufbewahrung_tage": 30,
         "pausiert": False, "aktiv_ab": None, "aenderung_ab": None, "hostkey": None, "angelegt_von": "x@y.de"}
    z.update(kw)
    return z


def _lauf(id="a", alter=timedelta(hours=2), **kw):
    e = {"id": id, "ergebnis": "ok", "beginn": _z(alter + timedelta(minutes=10)), "ende": _z(alter),
         "ordner_neu": 1, "bytes_neu": 10, "anbieter": "s3", "meldung": None,
         "letzte_erfolgreiche": _z(alter)}
    e.update(kw)
    return e


def _mehrere(konfigs, laeufe, **kw):
    st = {"ergebnis": "ok", "beginn": _z(timedelta(hours=3)), "ende": _z(timedelta(hours=2)),
          "ausloeser": "timer", "ziele": laeufe}
    return sicherung.status(_spiegel(offsite=_off(status=st, ziele=konfigs, **kw)), JETZT)["offsite"]


def test_einbinden_block_positivliste():
    r = sicherung.status(_spiegel(einbinden=_einb(secret="x")), JETZT)
    assert set(r["einbinden"]) == set(sicherung._EINBINDEN_FELDER)
    assert "secret" not in json.dumps(r)
    assert sicherung.status(_spiegel(), JETZT)["einbinden"] is None


def test_einbinden_auch_bei_nicht_eingebunden():
    r = sicherung.status(_spiegel(eingebunden=False, grund="nein", einbinden=_einb(moeglich=False)), JETZT)
    assert r["zustand"] == "nicht_eingebunden" and r["einbinden"]["moeglich"] is False
    alt = sicherung.status(_spiegel(einbinden=_einb(), gespiegelt_at=_z(timedelta(hours=1))), JETZT)
    assert alt["zustand"] == "updater_alt" and alt["einbinden"] is None and alt["zeitplan"] is None


def test_zeitplan_block():
    z = {"art": "updater", "uhrzeit": "02:30", "aufbewahrung_tage": 14, "letzter_start_tag": "2026-12-09",
         "tz": "Europe/Berlin"}
    r = sicherung.status(_spiegel(zeitplan=z), JETZT)
    assert r["zeitplan"] == {"art": "updater", "uebernehmbar": False, "uhrzeit": "02:30",
                             "aufbewahrung_tage": 14, "tz": "Europe/Berlin"}
    assert sicherung.status(_spiegel(zeitplan="x"), JETZT)["zeitplan"] is None


def test_zeitplan_uebernehmbar_nur_bei_true():
    for wert, erwartet in ((True, True), (False, False), ("true", False), (1, False), (None, False)):
        z = {"art": "timer", "uebernehmbar": wert}
        assert sicherung.status(_spiegel(zeitplan=z), JETZT)["zeitplan"]["uebernehmbar"] is erwartet


def test_auftraege_faehigkeiten_aus_dem_spiegel():
    """Nur bekannte Arten gehen hinaus; ein Updater ohne das Feld ergibt ``None`` (älter)."""
    r = sicherung.status(_spiegel(auftraege=["ziel_anlegen", "rm_rf", 3, "zeitplan"]), JETZT)
    assert r["auftraege"] == ["zeitplan", "ziel_anlegen"]
    assert sicherung.status(_spiegel(), JETZT)["auftraege"] is None
    assert sicherung.status(_spiegel(auftraege="ziel_anlegen"), JETZT)["auftraege"] is None


def test_auftragsarten_gleich_wie_die_ablage():
    from app.services import sicherung_auftrag
    assert set(sicherung._AUFTRAG_ARTEN) == sicherung_auftrag.ARTEN


def test_ziel_aus_spiegel_vor_index():
    assert sicherung.status(_spiegel(ziel="/neu"), JETZT)["ziel"] == "/neu"
    assert sicherung.status(_spiegel(), JETZT)["ziel"] == "/srv/backups"


def test_offsite_gesamt_schlechtester_aktiver():
    r = _mehrere([_zielkonf("a"), _zielkonf("b")],
                 [_lauf("a"), _lauf("b", ergebnis="fehler", meldung="kaputt")])
    assert r["zustand"] == "fehler" and r["grund"] == "kaputt"
    assert [z["zustand"] for z in r["ziele"]] == ["ok", "fehler"]
    assert r["ziele"][0]["letzte_erfolgreiche"] == _z(timedelta(hours=2))
    assert r["ziele"][0]["letzter_lauf"]["ausloeser"] == "timer"
    r = _mehrere([_zielkonf("a"), _zielkonf("b")], [_lauf("a"), _lauf("b", timedelta(hours=60))])
    assert r["zustand"] == "warnung"


def test_pausiert_und_wartend_zaehlen_nicht():
    zukunft = _z(-timedelta(days=1))
    r = _mehrere([_zielkonf("a"), _zielkonf("b", pausiert=True), _zielkonf("c", aktiv_ab=zukunft)],
                 [_lauf("a"), _lauf("b", ergebnis="fehler"), _lauf("c", ergebnis="fehler")])
    assert r["zustand"] == "ok"
    assert [z["zustand"] for z in r["ziele"]] == ["ok", "pausiert", "wartend"]
    assert "Ziel wird am" in r["ziele"][2]["grund"]


def test_nur_wartend_ist_nicht_eingerichtet():
    r = _mehrere([_zielkonf("a", aktiv_ab=_z(-timedelta(days=1)))], [])
    assert r["zustand"] == "nicht_eingerichtet" and "Ziel wird am" in r["grund"]
    r = _mehrere([_zielkonf("a", aktiv_ab="9999-12-31T23:59:59Z")], [])
    assert r["zustand"] == "nicht_eingerichtet"


def test_alle_pausiert_ist_warnung():
    r = _mehrere([_zielkonf("a", pausiert=True), _zielkonf("b", pausiert=True)], [])
    assert r["zustand"] == "warnung"
    assert r["grund"] == "Alle Ziele sind pausiert — es wird nichts außer Haus kopiert."


def test_keine_ziele_ist_nicht_eingerichtet():
    assert _mehrere([], [])["zustand"] == "nicht_eingerichtet"


def test_ziel_ohne_lauf_ist_warnung_und_abbruch_gilt_gesamt():
    r = _mehrere([_zielkonf("a")], [])
    assert r["zustand"] == "warnung" and r["ziele"][0]["letzter_lauf"] is None
    r = _mehrere([_zielkonf("a")], [_lauf("a")], laeuft={"beginn": _z(timedelta(days=2))})
    assert r["zustand"] == "fehler" and r["ziele"][0]["zustand"] == "ok"


def test_alter_spiegel_wird_ziel_standard():
    r = sicherung.status(_mit_off(status=_off_status()), JETZT)["offsite"]
    assert [z["id"] for z in r["ziele"]] == ["standard"]
    assert r["ziele"][0]["zustand"] == "ok" and r["ziele"][0]["modus"] == "anbieter"
    assert r["ziele"][0]["anbieter"] == "s3" and r["ziele"][0]["aufbewahrung_tage"] == 30


def test_ziel_felder_nur_positivliste():
    k = _zielkonf("a", secret_access_key="GEHEIM", token="TOKEN", bucket="B")
    r = sicherung.status(_spiegel(offsite=_off(
        status={"ergebnis": "ok", "ziele": [_lauf("a", token="T2", bucket="B2")]}, ziele=[k])), JETZT)
    text = json.dumps(r)
    for s in ("GEHEIM", "TOKEN", "T2", "B2", '"B"'):
        assert s not in text
    assert set(r["offsite"]["ziele"][0]) == set(sicherung._ZIEL_FELDER) | {
        "zustand", "grund", "letzter_lauf", "letzte_erfolgreiche", "anbieter"}


def test_ziel_mit_ungueltiger_id_faellt_weg():
    r = _mehrere([_zielkonf("../x"), _zielkonf("a")], [_lauf("a")])
    assert [z["id"] for z in r["ziele"]] == ["a"]


# ── Register: Vorlage je Ziel, Typen, Skripte ────────────────────────────────

RC_VORLAGEN = sorted(k for k, v in offsite_register.VORLAGEN.items() if v.weg == "rclone_typ")
ARTEN_MIT_SKRIPTE = ["einbinden", "skripte", "ziel_anlegen"]


def test_ziel_vorlage_und_art_rclone_typ():
    r = _mehrere([_zielkonf("a", art="rclone_typ", vorlage="smb"), _zielkonf("b", vorlage="B2!"),
                  _zielkonf("c", vorlage=3), _zielkonf("d")], [])
    assert [(z["art"], z["vorlage"]) for z in r["ziele"]] == [
        ("rclone_typ", "smb"), ("s3", None), ("s3", None), ("s3", None)]


def test_offsite_typen():
    assert _mehrere([], [], typen=["b2", "gdrive"])["typen"] == ["b2", "gdrive"]
    assert _mehrere([], [], typen=["b2", "B2!", 3, "x" * 33])["typen"] == ["b2"]
    for unplausibel in ("b2", {"b2": 1}, None, 3):
        assert _mehrere([], [], typen=unplausibel)["typen"] is None
    assert _mehrere([], [])["typen"] is None
    # Auch ohne eingerichtetes Ziel meldet der Updater die Typen.
    r = sicherung.status(_spiegel(offsite={"eingerichtet": False, "grund": "x", "typen": ["b2"]}), JETZT)
    assert r["offsite"]["typen"] == ["b2"]


def test_skripte_block():
    def skripte(**kw):
        return sicherung.status(_spiegel(**kw), JETZT)["skripte"]

    alle = skripte(auftraege=ARTEN_MIT_SKRIPTE, einbinden=_einb(), offsite=_off(typen=RC_VORLAGEN))
    assert alle == {"angeboten": False, "fehlende_typen": [], "veraltet": False}
    fehlt = skripte(auftraege=ARTEN_MIT_SKRIPTE, einbinden=_einb(),
                    offsite=_off(typen=[t for t in RC_VORLAGEN if t != "box"]))
    assert fehlt == {"angeboten": True, "fehlende_typen": ["box"], "veraltet": False}
    veraltet = skripte(auftraege=ARTEN_MIT_SKRIPTE, einbinden=_einb(skripte_veraltet=True),
                       offsite=_off(typen=RC_VORLAGEN))
    assert veraltet == {"angeboten": True, "fehlende_typen": [], "veraltet": True}
    # Ohne typen (altes Skript): alle rclone_typ-Vorlagen fehlen.
    ohne = skripte(auftraege=ARTEN_MIT_SKRIPTE, einbinden=_einb(), offsite=_off())
    assert ohne["fehlende_typen"] == RC_VORLAGEN and ohne["angeboten"] is True
    # Nur, wenn der Updater den Auftrag kennt und es möglich ist.
    assert skripte(auftraege=["einbinden"], einbinden=_einb(), offsite=_off())["angeboten"] is False
    assert skripte(einbinden=_einb(), offsite=_off())["angeboten"] is False
    assert skripte(auftraege=ARTEN_MIT_SKRIPTE, einbinden=_einb(moeglich=False),
                   offsite=_off())["angeboten"] is False
    assert skripte(auftraege=ARTEN_MIT_SKRIPTE, offsite=_off())["angeboten"] is False
    # Nicht eingebunden: das Einbinden lädt dieselben Skripte.
    assert skripte(eingebunden=False, grund="nein", auftraege=ARTEN_MIT_SKRIPTE,
                   einbinden=_einb(skripte_veraltet=True), offsite=_off())["angeboten"] is False
    alt = sicherung.status(_spiegel(auftraege=ARTEN_MIT_SKRIPTE, einbinden=_einb(skripte_veraltet=True),
                                    gespiegelt_at=_z(timedelta(hours=1))), JETZT)
    assert alt["skripte"]["angeboten"] is False and alt["skripte"]["veraltet"] is False
