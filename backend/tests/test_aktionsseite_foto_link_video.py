"""Aktionsseite: Videos über den Foto-Link, in Stücken hochgeladen.

Zusagen: Nach einem Abriss geht es dort weiter, wo der Server steht; aus einer
Sendung wird genau ein Beitrag, auch über einen Neustart hinweg; das Original
mit Ort und Gerät bleibt nicht liegen; und wer den QR-Code nur gefunden hat,
füllt weder Platte noch Warteschlange.

Spec: docs/superpowers/specs/2026-12-25-foto-link-design.md, „Zweite Stufe“.
"""
import asyncio
import json
import os
import shutil
import time
import uuid
from collections import namedtuple
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.convoy import Convoy
from app.models.public_tracker import (
    PublicTrackerFotoGeraet,
    PublicTrackerFotoLink,
    PublicTrackerPost,
    PublicTrackerVideo,
)
from app.services import aktionsseite_beitrag as ab
from app.services import aktionsseite_foto_link as fl
from app.services import aktionsseite_foto_video as fv
from app.services import aktionsseite_video as av
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    fahrt,
    h,
    reset_db_engine,
    verlauf,
)
from tests.test_aktionsseite_foto_link_api import (  # noqa: F401
    _fehler,
    _geraet,
    _jetzt,
    _kopf,
    _posts,
    _presse,
    _senden,
    _setzen,
    link,
    seite,
    token,
)
from tests.test_aktionsseite_videos import MP4, medien  # noqa: F401

FILM = os.urandom(5000)


@pytest.fixture(autouse=True)
async def eingang(monkeypatch, tmp_path, medien):  # noqa: F811
    monkeypatch.setattr(settings, "tile_cache_dir", str(tmp_path / "cache"))
    monkeypatch.setattr(fv, "_eins", asyncio.Semaphore(1))
    fv._auftraege.clear()
    yield
    for t in list(fv._auftraege.values()):
        t.cancel()
    fv._auftraege.clear()


async def _stueck(client, kopf, stelle, inhalt, groesse=len(FILM)):  # noqa: F811
    return await client.put(
        "/api/foto/videos/stueck", content=inhalt,
        headers={**kopf, "X-Foto-Stelle": str(stelle), "X-Foto-Groesse": str(groesse)},
    )


async def _fertig(client, kopf, groesse=len(FILM), **felder):  # noqa: F811
    return await client.post(
        "/api/foto/videos/fertig", json=felder, headers={**kopf, "X-Foto-Groesse": str(groesse)}
    )


async def _warten(client, kopf, **felder):  # noqa: F811
    for _ in range(200):
        r = await _fertig(client, kopf, **felder)
        if r.status_code != 202:
            return r
        assert r.json() == {"stand": len(FILM)}
        await asyncio.sleep(0.02)
    raise AssertionError("nicht fertig geworden")


async def _ganz(client, token, geraet=None, **felder):  # noqa: F811
    kopf = _kopf(token, geraet)
    r = await _stueck(client, kopf, 0, FILM)
    assert (r.status_code, r.json()) == (200, {"stand": len(FILM)}), r.text
    return await _warten(client, kopf, **felder)


def _reste() -> list[str]:
    return [d.name for d in av.eingang_dir().glob("*")]


# ── Ganzer Weg ─────────────────────────────────────────────────────────────


async def test_vom_telefon_bis_auf_die_seite(client, aktion, seite, token, medien):  # noqa: F811
    await verlauf(aktion, fahrt(aktion.spitze, _jetzt(), 300))
    assert (await client.get("/api/foto", headers=h(token))).json()["videos"] is True
    kopf = _kopf(token)
    for ab_, bis in ((0, 2000), (2000, 4000), (4000, 5000)):
        r = await _stueck(client, kopf, ab_, FILM[ab_:bis])
        assert (r.status_code, r.json()) == (200, {"stand": bis}), r.text
        assert r.headers["cache-control"] == "no-store"
    vorher = _jetzt()
    r = await _warten(client, kopf, text="Abfahrt", alter_s="3600")
    assert (r.status_code, r.json()) == (201, {"bilder": 1}), r.text
    # Der Container bekam genau das Hochgeladene, mit Länge.
    [auf] = medien.aufrufe
    assert auf.headers["content-length"] == str(len(FILM))
    assert "transfer-encoding" not in auf.headers

    [post] = await _posts(seite)
    assert (post.quelle, post.ort_quelle, post.text_public) == ("foto_link", "aufnahme", "Abfahrt")
    assert post.ohne_telegram is True
    # Beide Zeitpunkte zählen: Aufnahme vor einer Stunde, Eingang jetzt.
    assert post.created_at >= vorher
    assert timedelta(minutes=59) < post.created_at - post.taken_at < timedelta(minutes=62)
    async with AsyncSessionLocal() as db:
        video = (await db.execute(
            select(PublicTrackerVideo).where(PublicTrackerVideo.post_id == post.id)
        )).scalar_one()
    assert av.pfad(video.public_id).read_bytes() == MP4
    assert _reste() == []

    presse = await _presse(client, aktion, seite)
    [b] = (await client.get(f"/api/presse/{presse}/beitraege?status=wartet")).json()
    assert b["video"]["sound"] is True and b["neues_geraet"] is True
    r = await client.put(f"/api/presse/{presse}/beitraege/{b['id']}", json={"aktion": "frei"})
    assert r.json()["neues_geraet"] is False

    from app.api.routes import aktionsseite as routen

    async def oeffentlich():
        routen._cache.clear()
        r = await client.get(f"/api/public/aktion/{seite['slug']}", headers=h(seite["fetch_token"]))
        return r.json()["convoys"][0]["posts"]

    assert await oeffentlich() == []
    vor3 = _jetzt() - timedelta(hours=3)
    await _setzen(PublicTrackerPost, b["id"], taken_at=vor3, created_at=vor3)
    [p] = await oeffentlich()
    assert p["video"]["id"] == video.public_id and p["photos"] == []


async def test_hinweis_auf_telegram_gilt_auch_hier(client, seite, token):  # noqa: F811
    assert (await _ganz(client, token, pruefung_telegram="1")).status_code == 201
    assert (await _posts(seite))[0].ohne_telegram is False


# ── Abriss und Wiederholung ────────────────────────────────────────────────


async def test_nach_einem_abriss_geht_es_am_stand_weiter(client, seite, token, medien):  # noqa: F811
    kopf = _kopf(token)
    await _stueck(client, kopf, 0, FILM[:2000])
    # Die Antwort ging verloren: Dasselbe Stück kommt noch einmal.
    assert (await _stueck(client, kopf, 0, FILM[:2000])).json() == {"stand": 2000}
    # Ein leeres Stück fragt nur nach.
    assert (await _stueck(client, kopf, 0, b"")).json() == {"stand": 2000}
    # Zu weit vorn: nichts geschrieben.
    assert (await _stueck(client, kopf, 4000, FILM[4000:])).json() == {"stand": 2000}
    r = await _fertig(client, kopf)
    assert (r.status_code, r.json()) == (202, {"stand": 2000})
    assert medien.aufrufe == []
    assert (await _stueck(client, kopf, 2000, FILM[2000:])).json() == {"stand": 5000}
    assert (await _warten(client, kopf)).status_code == 201
    assert len(await _posts(seite)) == 1


async def test_gleichzeitige_versuche_schreiben_das_stueck_einmal(client, token):  # noqa: F811
    kopf = _kopf(token)
    await _stueck(client, kopf, 0, b"")
    await asyncio.gather(*(_stueck(client, kopf, 0, FILM[:2000]) for _ in range(5)))
    [datei] = av.eingang_dir().glob("*")
    assert datei.read_bytes() == FILM[:2000]


async def test_fertiges_bleibt_ein_beitrag(client, aktion, seite, token, medien):  # noqa: F811
    kopf = _kopf(token)
    await _stueck(client, kopf, 0, FILM)
    await _warten(client, kopf)
    # Auch wenn die Aktion inzwischen pausiert.
    await _setzen(Convoy, aktion.convoy_id, status="planning")
    assert (await _stueck(client, kopf, 0, b"")).json() == {"stand": len(FILM)}
    assert (await _fertig(client, kopf)).status_code == 201
    assert len(await _posts(seite)) == 1 and len(medien.aufrufe) == 1
    assert _reste() == []


async def test_neustart_waehrend_des_umwandelns(client, seite, token, monkeypatch):  # noqa: F811
    haengt = asyncio.Event()

    async def nie(datei):
        await haengt.wait()

    echt = av.umwandeln
    monkeypatch.setattr(av, "umwandeln", nie)
    kopf = _kopf(token)
    await _stueck(client, kopf, 0, FILM)
    for _ in range(3):
        assert (await _fertig(client, kopf)).status_code == 202
    assert len(fv._auftraege) == 1
    [t] = fv._auftraege.values()
    t.cancel()
    await asyncio.sleep(0)
    fv._auftraege.clear()
    monkeypatch.setattr(av, "umwandeln", echt)
    assert (await _warten(client, kopf)).status_code == 201
    assert len(await _posts(seite)) == 1


async def test_container_weg_heisst_spaeter_nicht_nie(client, seite, token, medien):  # noqa: F811
    medien.antwort = httpx.Response(500)
    kopf = _kopf(token)
    await _stueck(client, kopf, 0, FILM)
    _fehler(await _warten(client, kopf), 503, "spaeter")
    assert len(_reste()) == 1
    medien.antwort = None
    assert (await _warten(client, kopf)).status_code == 201


async def test_abgelehntes_video_sagt_warum_und_bleibt_nicht_liegen(client, seite, token, medien):  # noqa: F811
    satz = "Das Video ist länger als 60 Sekunden."
    medien.antwort = httpx.Response(422, json={"grund": satz})
    assert _fehler(await _ganz(client, token), 422, "video") == satz
    assert _reste() == [] and await _posts(seite) == []


# ── Grenzen ────────────────────────────────────────────────────────────────


async def test_ohne_medien_container_nur_fotos(client, token, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "medien_url", "")
    assert (await client.get("/api/foto", headers=h(token))).json()["videos"] is False
    _fehler(await _stueck(client, _kopf(token), 0, FILM), 409, "ohne_video")
    assert (await _senden(client, token)).status_code == 201


async def test_zu_gross_vor_dem_ersten_byte(client, token):  # noqa: F811
    r = await _stueck(client, _kopf(token), 0, FILM, groesse=av.MAX_DATEI + 1)
    assert "200 MB" in _fehler(r, 413, "zu_gross")
    assert _reste() == []
    # Mehr als angekündigt oder ein zu großes Stück ebenso.
    _fehler(await _stueck(client, _kopf(token), 0, FILM, groesse=100), 422, "eingabe")
    _fehler(await _stueck(client, _kopf(token), 0, b"x" * (fv.MAX_STUECK + 1), groesse=10**8), 422, "eingabe")


@pytest.mark.parametrize("kopf", [{"X-Foto-Stelle": "-1"}, {"X-Foto-Groesse": "٣"}, {"X-Foto-Upload": "../x"}])
async def test_unsinn_im_kopf(client, token, kopf):  # noqa: F811
    roh = {k: v.encode() for k, v in {
        **_kopf(token), "X-Foto-Stelle": "0", "X-Foto-Groesse": "9", **kopf,
    }.items()}
    _fehler(await client.put("/api/foto/videos/stueck", content=b"x", headers=roh), 422, "eingabe")


@pytest.mark.parametrize("koerper", [b"[]", b"{", b'{"text": 5}', b'{"text": "\\ud800"}', b'{"lat": "48"}'])
async def test_unsinn_beim_abschluss(client, seite, token, koerper):  # noqa: F811
    kopf = _kopf(token)
    await _stueck(client, kopf, 0, FILM)
    r = await client.post(
        "/api/foto/videos/fertig", content=koerper, headers={**kopf, "X-Foto-Groesse": str(len(FILM))}
    )
    _fehler(r, 422, "eingabe")
    assert fv._auftraege == {}


async def test_ungueltiger_link_und_gesperrtes_geraet(client, seite, token):  # noqa: F811
    for r in (
        await _stueck(client, _kopf("falsch"), 0, FILM), await _fertig(client, _kopf("falsch")),
    ):
        _fehler(r, 404, "link_ungueltig")
    geraet = _geraet()
    assert (await _ganz(client, token, geraet)).status_code == 201
    [post] = await _posts(seite)
    await _setzen(PublicTrackerFotoGeraet, post.foto_geraet_id, gesperrt_at=_jetzt())
    _fehler(await _stueck(client, _kopf(token, geraet), 0, FILM), 403, "geraet_gesperrt")


async def test_link_gesperrt_waehrend_des_umwandelns(client, seite, link, token, monkeypatch):  # noqa: F811
    echt = av.umwandeln

    async def dabei_gesperrt(datei):
        await _setzen(PublicTrackerFotoLink, link["id"], revoked_at=_jetzt())
        return await echt(datei)

    monkeypatch.setattr(av, "umwandeln", dabei_gesperrt)
    _fehler(await _ganz(client, token), 404, "link_ungueltig")
    await asyncio.sleep(0.1)
    assert _reste() == [] and await _posts(seite) == []


async def test_neues_geraet_wartet_nach_zwei_beitraegen(client, token):  # noqa: F811
    geraet = _geraet()
    assert (await _senden(client, token, geraet)).status_code == 201
    assert (await _ganz(client, token, geraet)).status_code == 201
    _fehler(await _stueck(client, _kopf(token, geraet), 0, FILM), 409, "geraet_neu")


async def test_tagesgrenze_fuer_videos_laesst_fotos_durch(client, seite, token, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ab, "VIDEOS_JE_TAG", 1)
    geraet = _geraet()
    assert (await _ganz(client, token, geraet)).status_code == 201
    _fehler(await _stueck(client, _kopf(token), 0, FILM), 429, "tagesgrenze_video")
    # Ein freigegebenes Gerät misst sich nur an seinesgleichen, hier an sich selbst;
    # das Standbild zählt nicht als Foto.
    [post] = await _posts(seite)
    await _setzen(PublicTrackerFotoGeraet, post.foto_geraet_id, freigegeben_at=_jetzt())
    _fehler(await _stueck(client, _kopf(token, geraet), 0, FILM), 429, "tagesgrenze_video")
    monkeypatch.setattr(ab, "BILDER_JE_TAG", 1)
    assert (await _senden(client, token, geraet)).status_code == 201


async def test_angefangenes_je_geraet_und_link_ist_begrenzt(client, seite, token):  # noqa: F811
    geraet = _geraet()
    for _ in range(fv.JE_GERAET):
        assert (await _stueck(client, _kopf(token, geraet), 0, b"x")).status_code == 200
    _fehler(await _stueck(client, _kopf(token, geraet), 0, b"x"), 429, "zu_viele")
    for _ in range(fv.NEUE_JE_LINK - fv.JE_GERAET):
        assert (await _stueck(client, _kopf(token), 0, b"x")).status_code == 200
    _fehler(await _stueck(client, _kopf(token), 0, b"x"), 429, "zu_viele")

    # Ein bekanntes Gerät kommt trotzdem durch.
    bekannt = _geraet()
    assert (await _senden(client, token, bekannt)).status_code == 201
    [post] = await _posts(seite)
    await _setzen(PublicTrackerFotoGeraet, post.foto_geraet_id, freigegeben_at=_jetzt())
    assert (await _stueck(client, _kopf(token, bekannt), 0, b"x")).status_code == 200

    # Was ruht, weicht.
    ruht = sorted(d for d in av.eingang_dir().glob("*") if fl.hash_von(geraet) in d.name)[0]
    os.utime(ruht, (time.time() - fv.RUHE_LINK_S - 1,) * 2)
    assert (await _stueck(client, _kopf(token), 0, b"x")).status_code == 200
    assert not ruht.exists()


async def test_volle_platte_nimmt_nichts_an(client, token, monkeypatch):  # noqa: F811
    platte = namedtuple("platte", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda _: platte(10**12, 0, fv.MIN_FREI - 1))
    _fehler(await _stueck(client, _kopf(token), 0, FILM), 429, "zu_viele")
    assert _reste() == []


async def test_aufraeumen_nach_einem_tag(client, token):  # noqa: F811
    assert av.eingang_aufraeumen() == 0  # auch ohne Verzeichnis
    alt, neu = _kopf(token), _kopf(token)
    await _stueck(client, alt, 0, b"x")
    await _stueck(client, neu, 0, b"x")
    datei = next(d for d in av.eingang_dir().glob("*") if uuid.UUID(alt["X-Foto-Upload"]).hex in d.name)
    os.utime(datei, (time.time() - av.EINGANG_MAX_RUHE - 1,) * 2)
    assert av.eingang_aufraeumen() == 1
    assert not datei.exists() and len(_reste()) == 1


async def test_koordinate_steht_nirgends(client, aktion, seite, token, caplog):  # noqa: F811
    await verlauf(aktion, fahrt(aktion.spitze, _jetzt(), 300))
    assert (await _ganz(client, token, lat="50.0178", lon="30.0237")).status_code == 201
    [post] = await _posts(seite)
    zeile = json.dumps({c.name: str(getattr(post, c.key)) for c in post.__table__.columns})
    for wert in ("50.0178", "30.0237"):
        assert wert not in zeile and wert not in caplog.text
