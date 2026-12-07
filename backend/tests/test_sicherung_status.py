"""Sicherungsstatus im Portal: Zustand aus dem Spiegel des Updaters, 'Jetzt sichern'."""
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.database import get_db
from app.main import app
from app.services import sicherung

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
               "sicherungen": [_eintrag(timedelta(hours=1))]},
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
    assert gefunden == 2
