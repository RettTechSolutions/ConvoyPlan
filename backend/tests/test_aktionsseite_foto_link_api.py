"""Aktionsseite: Foto-Link — die Routen für Org-Admin, Presse und Hochladen.

Die Regeln der Annahme prüft ``test_aktionsseite_foto_link.py`` am Dienst. Hier
geht es um das, was erst an der Leitung entsteht: Wer den Link kennt, erfährt
nichts Internes; eine Absage ist für jeden ungültigen Link dieselbe; und eine zu
große oder kaputte Anfrage endet mit einer Meldung, nicht mit einem Fehler 500,
den der Browser endlos wiederholte.

Spec: docs/superpowers/specs/2026-12-25-foto-link-design.md.
"""
import asyncio
import io
import logging
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import starlette.formparsers
from PIL import Image
from sqlalchemy import select, update

from app.api.routes.aktionsseite_telegram import GERAET_ENTSPERRT, GERAET_GESPERRT
from app.config import settings
from app.database import AsyncSessionLocal, engine
from app.models.audit_log import AuditLog
from app.models.convoy import Convoy
from app.models.public_tracker import (
    PublicTracker,
    PublicTrackerFotoGeraet,
    PublicTrackerFotoLink,
    PublicTrackerPost,
)
from app.services import aktionsseite_foto_link as fl
from app.services import org_module, rate_limit
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    GEHEIMER_KONVOINAME,
    aktion,
    client,
    fahrt,
    h,
    reset_db_engine,
    seite_anlegen,
    verlauf,
)

MB = 1024 * 1024
KOPF = {
    "cache-control": "no-store", "x-robots-tag": "noindex", "referrer-policy": "no-referrer",
}


def _jpeg() -> bytes:
    puffer = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 30, 30)).save(puffer, format="JPEG")
    return puffer.getvalue()


JPEG = _jpeg()


def _jetzt() -> datetime:
    return datetime.now(timezone.utc)


def _geraet() -> str:
    return secrets.token_urlsafe(32)


@pytest.fixture
async def seite(aktion, client) -> dict:
    return await seite_anlegen(client, aktion)


async def _neu(client, aktion, seite, **koerper) -> dict:
    r = await client.post(
        f"/api/org/aktionsseiten/{seite['id']}/foto-links",
        json={"convoy_id": str(aktion.convoy_id), **koerper}, headers=h(aktion.admin),
    )
    assert r.status_code == 201, r.text
    return r.json()


def _token(zeile: dict) -> str:
    return zeile["link"].split("#", 1)[1]


@pytest.fixture
async def link(client, aktion, seite) -> dict:
    return await _neu(client, aktion, seite, name="Fahrzeug 3")


@pytest.fixture
def token(link) -> str:
    return _token(link)


def _kopf(token, geraet=None, upload=None) -> dict:
    return {
        "Authorization": f"Bearer {token}", "X-Foto-Geraet": geraet or _geraet(),
        "X-Foto-Upload": upload or str(uuid.uuid4()),
    }


async def _senden(client, token, geraet=None, *, upload=None, bilder=None, **felder):
    return await client.post(
        "/api/foto/beitraege", headers=_kopf(token, geraet, upload), data=felder,
        files=[("bilder", (f"{n}.jpg", b, "image/jpeg")) for n, b in
               enumerate([JPEG] if bilder is None else bilder)],
    )


def _teil(name: str, inhalt: bytes, datei: str | None = None) -> bytes:
    zusatz = f'; filename="{datei}"' if datei else ""
    return (
        f'--grenze\r\nContent-Disposition: form-data; name="{name}"{zusatz}\r\n\r\n'.encode()
        + inhalt + b"\r\n"
    )


async def _roh(client, token, koerper, **kopf):
    """Eine von Hand gebaute Anfrage; als Generator ohne ``Content-Length``."""
    return await client.post(
        "/api/foto/beitraege", content=koerper,
        headers={
            **_kopf(token), "Content-Type": "multipart/form-data; boundary=grenze", **kopf,
        },
    )


async def _posts(seite) -> list[PublicTrackerPost]:
    async with AsyncSessionLocal() as db:
        return list((await db.execute(
            select(PublicTrackerPost).where(PublicTrackerPost.tracker_id == uuid.UUID(seite["id"]))
            .order_by(PublicTrackerPost.created_at)
        )).scalars())


async def _setzen(modell, kennung, **werte) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(update(modell).where(modell.id == uuid.UUID(str(kennung))).values(**werte))
        await db.commit()


async def _audit(aktion) -> list[AuditLog]:
    async with AsyncSessionLocal() as db:
        return list((await db.execute(
            select(AuditLog).where(AuditLog.org_id == aktion.org_id).order_by(AuditLog.created_at)
        )).scalars())


async def _presse(client, aktion, seite) -> str:
    r = await client.post(
        f"/api/org/aktionsseiten/{seite['id']}/presse-links", json={"name": "Pressestelle"},
        headers=h(aktion.admin),
    )
    return r.json()["link"].rsplit("/", 1)[1]


def _fehler(r, status: int, grund: str) -> str:
    assert r.status_code == status, r.text
    assert set(r.json()["detail"]) == {"grund", "meldung"}, r.text
    assert r.json()["detail"]["grund"] == grund
    for name, wert in KOPF.items():
        assert r.headers[name] == wert
    return r.json()["detail"]["meldung"]


# ── Ganzer Weg ─────────────────────────────────────────────────────────────


async def test_vom_qr_code_bis_auf_die_karte(client, aktion, seite, token):
    await verlauf(aktion, fahrt(aktion.spitze, _jetzt(), 300))
    r = await client.get("/api/foto", headers=h(token))
    assert r.status_code == 200 and r.json()["annahme"] is True

    r = await _senden(client, token, bilder=[JPEG, JPEG], text="Grenze geschafft", alter_s="60")
    assert (r.status_code, r.json()) == (201, {"bilder": 2}), r.text

    presse = await _presse(client, aktion, seite)
    [b] = (await client.get(f"/api/presse/{presse}/beitraege?status=wartet")).json()
    assert (b["quelle"], b["ort_quelle"], len(b["photos"])) == ("foto_link", "aufnahme", 2)
    assert b["neues_geraet"] is True
    r = await client.put(f"/api/presse/{presse}/beitraege/{b['id']}", json={"aktion": "frei"})
    assert r.status_code == 200, r.text
    assert r.json()["neues_geraet"] is False

    async def oeffentlich():
        from app.api.routes import aktionsseite as routen

        routen._cache.clear()
        r = await client.get(
            f"/api/public/aktion/{seite['slug']}", headers=h(seite["fetch_token"])
        )
        assert r.status_code == 200, r.text
        assert "foto_link" not in r.text
        return r.json()["convoys"][0]["posts"]

    assert await oeffentlich() == []
    # Drei Stunden später — die Uhr lässt sich nicht stellen, also rückt der Beitrag.
    vor3 = _jetzt() - timedelta(hours=3)
    await _setzen(PublicTrackerPost, b["id"], taken_at=vor3, created_at=vor3)
    [post] = await oeffentlich()
    assert post["text"] == "Grenze geschafft" and len(post["photos"]) == 2


# ── Was der Link verrät ────────────────────────────────────────────────────


async def test_seite_nennt_nur_acht_dinge(client, token):
    r = await client.get("/api/foto", headers=h(token))
    j = r.json()
    assert isinstance(j.pop("name_erfragen"), bool)
    assert j == {
        "title": "Weihnachtskonvois 2026", "konvoi": "Konvoi Bosnien", "verzoegerung_min": 120,
        "annahme": True, "meldung": None, "pruefung_telegram": False, "videos": True,
    }
    assert GEHEIMER_KONVOINAME not in r.text
    for name, wert in KOPF.items():
        assert r.headers[name] == wert


def _strecke(client, token, geraet=None, **frage):
    return client.get("/api/foto/strecke", headers=_kopf(token, geraet), params=frage)


async def test_strecke_reicht_bis_jetzt(client, aktion, token):
    """Unverzögert, anders als auf der Aktionsseite: Fotografiert wird vorne."""
    await verlauf(aktion, fahrt(aktion.spitze, _jetzt(), 60))
    r = await _strecke(client, token)
    assert r.status_code == 200, r.text
    j = r.json()
    assert set(j) == {"weg", "hier", "andere"} and j["andere"] == []
    assert j["weg"][0] == [12.1, 48.5] and j["weg"][-1] == pytest.approx([12.69, 48.5])
    # Ohne Alter: der Moment des Abschickens.
    assert j["hier"] == pytest.approx([12.69, 48.5])
    for name, wert in KOPF.items():
        assert r.headers[name] == wert

    vor30 = (await _strecke(client, token, alter_s=30 * 60)).json()["hier"]
    assert vor30 == pytest.approx([12.39, 48.5], abs=0.002)
    # Vor der ersten Position war der Konvoi nirgends.
    assert (await _strecke(client, token, alter_s=3 * 3600)).json()["hier"] is None


async def test_strecke_ohne_positionen_ist_leer(client, token):
    assert (await _strecke(client, token)).json() == {"weg": [], "hier": None, "andere": []}


async def test_strecke_beginnt_mit_der_abfahrt(client, aktion, token):
    jetzt = _jetzt()
    await verlauf(aktion, fahrt(aktion.spitze, jetzt, 60))
    await _setzen(Convoy, aktion.convoy_id, aktiv_seit=jetzt - timedelta(minutes=20))
    weg = (await _strecke(client, token)).json()["weg"]
    assert len(weg) <= 21 and weg[0][0] > 12.4


async def test_strecke_nur_solange_fotos_angenommen_werden(client, aktion, seite, link, token):
    await verlauf(aktion, fahrt(aktion.spitze, _jetzt(), 60))
    ohne = {k: v for k, v in _kopf(token).items() if k != "X-Foto-Geraet"}
    _fehler(await client.get("/api/foto/strecke", headers=ohne), 422, "eingabe")
    _fehler(await _strecke(client, "falsch"), 404, "link_ungueltig")

    geraet = _geraet()
    assert (await _senden(client, token, geraet)).status_code == 201
    async with AsyncSessionLocal() as db:
        await db.execute(update(PublicTrackerFotoGeraet).values(gesperrt_at=_jetzt()).where(
            PublicTrackerFotoGeraet.link_id == uuid.UUID(link["id"])
        ))
        await db.commit()
    _fehler(await _strecke(client, token, geraet), 403, "geraet_gesperrt")

    await _setzen(Convoy, aktion.convoy_id, status="planning")
    _fehler(await _strecke(client, token), 409, "planung")
    await _setzen(Convoy, aktion.convoy_id, status="active")
    await _setzen(PublicTracker, seite["id"], enabled=False)
    r = await _strecke(client, token)
    assert r.status_code == 409 and "weg" not in r.json()


async def test_name_nur_erfragen_wenn_absender_gezeigt_werden(client, aktion):
    for zeigen in (True, False):
        seite = await seite_anlegen(client, aktion, show_sender=zeigen)
        token = _token(await _neu(client, aktion, seite))
        assert (await client.get("/api/foto", headers=h(token))).json()["name_erfragen"] is zeigen


async def test_seite_sagt_wenn_zur_pruefung_telegram_dient(client, aktion):
    seite = await seite_anlegen(client, aktion, presse_karten_privat=True)
    token = _token(await _neu(client, aktion, seite))
    assert (await client.get("/api/foto", headers=h(token))).json()["pruefung_telegram"] is True


async def test_in_planung_sagt_die_seite_warum_nicht(client, aktion, token):
    await _setzen(Convoy, aktion.convoy_id, status="planning")
    j = (await client.get("/api/foto", headers=h(token))).json()
    assert j["annahme"] is False
    assert j["meldung"] == fl.GRUENDE["planung"][1]
    assert _fehler(await _senden(client, token), 409, "planung") == j["meldung"]


# ── Ungültige Links ────────────────────────────────────────────────────────


async def test_ungueltig_ist_immer_dieselbe_404(client, aktion, seite, link, token, monkeypatch):
    kopf = {k: v for k, v in _kopf("").items() if k != "Authorization"}
    antworten = []

    async def beide(auth: dict):
        antworten.append(await client.get("/api/foto", headers=auth))
        antworten.append(await client.post(
            "/api/foto/beitraege", headers={**auth, **kopf},
            files=[("bilder", ("a.jpg", JPEG))],
        ))

    for auth in (
        {}, {"Authorization": ""}, {"Authorization": "Bearer"}, {"Authorization": "Bearer "},
        {"Authorization": token}, {"Authorization": f"Basic {token}"},
        h(secrets.token_urlsafe(32)), h(token + "x"),
    ):
        await beide(auth)
    await _setzen(PublicTrackerFotoLink, link["id"], revoked_at=_jetzt())
    await beide(h(token))
    await _setzen(
        PublicTrackerFotoLink, link["id"], revoked_at=None,
        expires_at=_jetzt() - timedelta(seconds=1),
    )
    await beide(h(token))
    await _setzen(PublicTrackerFotoLink, link["id"], expires_at=_jetzt() + timedelta(days=1))

    # Gesperrt, während die Bilder schon verarbeitet werden: Das sagt der Dienst.
    echt = fl._bilder_verarbeiten

    async def dabei_gesperrt(bilder):
        await _setzen(PublicTrackerFotoLink, link["id"], revoked_at=_jetzt())
        return await echt(bilder)

    monkeypatch.setattr(fl, "_bilder_verarbeiten", dabei_gesperrt)
    antworten.append(await _senden(client, token))
    await _setzen(PublicTrackerFotoLink, link["id"], revoked_at=None)
    async with AsyncSessionLocal() as db:
        await org_module.setzen(db, aktion.org_id, {org_module.AKTIONSSEITEN: False})
        await db.commit()
    await beide(h(token))

    assert {r.status_code for r in antworten} == {404}
    assert len({(r.content, tuple(sorted(r.headers.items()))) for r in antworten}) == 1
    _fehler(antworten[0], 404, "link_ungueltig")
    assert await _posts(seite) == []


async def test_vor_dem_lesen_abgewiesen(client, aktion, token):
    """Ohne gültigen Link oder bei geschlossener Seite wird kein Bild gelesen."""
    gelesen = []

    async def koerper():
        for _ in range(20):
            gelesen.append(1)
            yield b"x" * MB

    assert (await _roh(client, "falsch", koerper())).status_code == 404
    await _setzen(Convoy, aktion.convoy_id, status="planning")
    _fehler(await _roh(client, token, koerper()), 409, "planung")
    assert len(gelesen) <= 2


async def test_gesperrt_waehrend_des_lesens(client, seite, link, token):
    async def koerper():
        yield ANFANG
        await _setzen(PublicTrackerFotoLink, link["id"], revoked_at=_jetzt())
        yield _teil("bilder", JPEG, "a.jpg") + b"--grenze--\r\n"

    _fehler(await _roh(client, token, koerper()), 404, "link_ungueltig")
    assert await _posts(seite) == []


# ── Hochladen ──────────────────────────────────────────────────────────────


async def test_wiederholung_antwortet_gleich(client, seite, token):
    upload, geraet = str(uuid.uuid4()), _geraet()
    for _ in range(2):
        r = await _senden(client, token, geraet, upload=upload)
        assert (r.status_code, r.json()) == (201, {"bilder": 1})
    assert len(await _posts(seite)) == 1


async def _ohne_telegram(seite) -> list[bool]:
    async with AsyncSessionLocal() as db:
        return list((await db.execute(
            select(PublicTrackerPost.ohne_telegram).where(PublicTrackerPost.tracker_id == uuid.UUID(seite["id"]))
        )).scalars())


# Als Karte geht nur, was der Fahrer nach dem Hinweis abgeschickt hat.
@pytest.mark.parametrize("felder, ohne", [
    ({"pruefung_telegram": "1"}, False), ({}, True), ({"pruefung_telegram": "ja"}, True),
])
async def test_karte_nur_wenn_der_hinweis_zu_sehen_war(client, seite, token, felder, ohne):
    r = await _senden(client, token, **felder)
    assert (r.status_code, r.json()) == (201, {"bilder": 1})
    assert await _ohne_telegram(seite) == [ohne]


@pytest.mark.parametrize("zuerst, danach, ohne", [
    ({}, {"pruefung_telegram": "1"}, True), ({"pruefung_telegram": "1"}, {}, False),
])
async def test_wiederholung_aendert_den_weg_nicht(client, seite, token, zuerst, danach, ohne):
    upload = str(uuid.uuid4())
    geraet = _geraet()
    assert (await _senden(client, token, geraet, upload=upload, **zuerst)).status_code == 201
    assert (await _senden(client, token, geraet, upload=upload, **danach)).status_code == 201
    assert await _ohne_telegram(seite) == [ohne]


async def test_alle_felder_auf_einmal(client, seite, token):
    r = await _senden(
        client, token, text="x", name="y", alter_s="60", lat="48.5", lon="11.25",
        zeit_hand="1", ort_hand="1", pruefung_telegram="1",
    )
    assert r.status_code == 201, r.text
    assert await _ohne_telegram(seite) == [False]


async def test_wiederholung_nach_ende_der_aktion(client, aktion, seite, link, token):
    """Die Antwort ging verloren, inzwischen ist die Aktion pausiert. Eine Absage
    hieße für den Fahrer, seine Fotos seien nicht da."""
    upload, geraet, gelesen = str(uuid.uuid4()), _geraet(), []
    r = await _senden(client, token, geraet, upload=upload, bilder=[JPEG, JPEG])
    assert (r.status_code, r.json()) == (201, {"bilder": 2})
    await _setzen(PublicTracker, seite["id"], enabled=False)
    _fehler(await _senden(client, token, geraet), 409, "nicht_aktiv")

    async def koerper():
        gelesen.append(1)
        yield b"x" * MB

    r = await _roh(client, token, koerper(), **{"X-Foto-Upload": upload})
    assert (r.status_code, r.json()) == (201, {"bilder": 2})
    assert gelesen == []
    assert len(await _posts(seite)) == 1
    # Ein gesperrter Link bestätigt nichts mehr.
    await _setzen(PublicTrackerFotoLink, link["id"], revoked_at=_jetzt())
    r = await _senden(client, token, geraet, upload=upload)
    _fehler(r, 404, "link_ungueltig")


async def test_langsame_leitung_verschiebt_das_foto_nicht(client, seite, token, monkeypatch):
    """Das Alter gilt für den Beginn des Sendens. Fünf Minuten Hochladen wären
    sonst mehrere Kilometer auf der Karte."""
    bekommen = {}

    async def annehmen(*_, **kw):
        bekommen.update(kw)
        return 1

    monkeypatch.setattr(fl, "annehmen", annehmen)

    async def koerper():
        yield _teil("alter_s", b"100")
        await asyncio.sleep(0.6)
        yield BILD + SCHLUSS

    vorher = _jetzt()
    assert (await _roh(client, token, koerper())).status_code == 201
    assert 100.6 <= bekommen["alter_s"] < 103
    aufnahme = bekommen["jetzt"] - timedelta(seconds=bekommen["alter_s"])
    assert abs(aufnahme - (vorher - timedelta(seconds=100))) < timedelta(seconds=0.4)
    assert bekommen["jetzt"] >= vorher + timedelta(seconds=0.6)


async def test_eingang_zaehlt_ab_dem_letzten_byte_und_haelt_keine_verbindung(client, seite, token):
    """An ``created_at`` hängt der Schutz des Halts: Wer die Anfrage vorher
    öffnet und das Bild Stunden später nachschiebt, darf nicht früher dran sein."""
    ende, verbindungen = [], []

    async def koerper():
        yield ANFANG
        # Eine langsame Leitung darf keine Datenbankverbindung blockieren.
        verbindungen.append(engine.pool.checkedout())
        yield _teil("bilder", JPEG, "a.jpg")
        ende.append(_jetzt())
        yield b"--grenze--\r\n"

    r = await _roh(client, token, koerper())
    assert r.status_code == 201, r.text
    assert verbindungen == [0]
    [post] = await _posts(seite)
    assert post.created_at >= ende[0]


async def test_nur_wenige_sendungen_zugleich_im_speicher(client, token, monkeypatch):
    """Was auf die Bildverarbeitung wartet, liegt auf der Platte: Dreißig
    Sendungen zu 30 MB nähmen der Instanz sonst fast ein Gigabyte."""
    from app.api.routes import aktionsseite_foto_link as routen

    dran, hoechstens = 0, 0
    voll, weiter = asyncio.Event(), asyncio.Event()

    async def annehmen(*_, bilder, **__):
        nonlocal dran, hoechstens
        dran += 1
        hoechstens = max(hoechstens, dran)
        if dran == routen.IM_SPEICHER:
            voll.set()
        await weiter.wait()
        dran -= 1
        return len(bilder)

    monkeypatch.setattr(fl, "annehmen", annehmen)
    alle = asyncio.gather(*(_senden(client, token) for _ in range(routen.IM_SPEICHER + 4)))
    await asyncio.wait_for(voll.wait(), 10)
    await asyncio.sleep(0.3)
    weiter.set()
    assert {r.status_code for r in await alle} == {201}
    assert hoechstens == routen.IM_SPEICHER


async def _zu_gross():
    yield ANFANG
    yield _teil("bilder", b"", "a.jpg")[:-2]
    for _ in range(31):
        yield b"x" * MB
    yield b"\r\n--grenze--\r\n"


@pytest.mark.parametrize("laenge", [None, "10", "unsinn", "9" * 5000])
async def test_ueber_30_mb_ist_schluss(client, seite, token, laenge):
    kopf = {} if laenge is None else {"Content-Length": laenge}
    _fehler(await _roh(client, token, _zu_gross(), **kopf), 413, "zu_gross")
    assert await _posts(seite) == []


async def test_angesagte_uebergroesse_wird_gar_nicht_gelesen(client, token):
    gelesen = []

    async def koerper():
        gelesen.append(1)
        yield b"x"

    r = await _roh(client, token, koerper(), **{"Content-Length": str(30 * MB + 1)})
    _fehler(r, 413, "zu_gross")
    assert gelesen == []


async def test_elf_bilder_sind_zu_viele(client, seite, token):
    assert "10" in _fehler(await _senden(client, token, bilder=[JPEG] * 11), 422, "eingabe")
    r = await _senden(client, token, bilder=[JPEG] * 10)
    assert (r.status_code, r.json()) == (201, {"bilder": 10})


@pytest.mark.parametrize("felder", [
    {"lat": "48.5"}, {"lon": "12.1"},
    {"lat": "nan", "lon": "12.1"}, {"lat": "48.5", "lon": "inf"},
    {"lat": "91", "lon": "12.1"}, {"lat": "48.5", "lon": "-181"}, {"lat": "nord", "lon": "ost"},
    {"alter_s": "nan"}, {"alter_s": "inf"}, {"alter_s": "gestern"},
    {"text": "x" * 501}, {"name": "x" * 81},
    {"zeit_hand": "1"}, {"ort_hand": "1"}, {"ort_hand": "1", "alter_s": "60"},
    {"zeit_hand": "1", "lat": "48.5", "lon": "12.1"},
    *({"alter_s": "60", "zeit_hand": w} for w in ("0", "true", "ja", "11")),
    {"lat": "48.5", "lon": "12.1", "ort_hand": "on"},
])
async def test_unbrauchbare_angaben(client, seite, token, felder):
    r = await _senden(client, token, **felder)
    _fehler(r, 422, "eingabe")
    # Was geschickt wurde, steht nicht in der Absage — auch keine Koordinate.
    assert "48.5" not in r.text and "xxx" not in r.text
    assert await _posts(seite) == []


async def test_von_hand_verraet_nicht_ob_der_ort_an_der_strecke_liegt(
    client, aktion, seite, token, caplog
):
    """Sonst fragte jeder mit dem Link Ort für Ort ab, wo der Konvoi fährt."""
    await verlauf(aktion, fahrt(aktion.spitze, _jetzt(), 300))
    alles = {"text": "Grüße", "name": "Jonas", "alter_s": "3600", "zeit_hand": "1", "ort_hand": "1"}
    antworten = []
    with caplog.at_level(logging.DEBUG):
        for lat in ("48.50017", "48.95017"):  # an der Strecke, rund 50 km daneben
            r = await _senden(client, token, lat=lat, lon="12.30023", **alles)
            antworten.append((r.status_code, r.content, sorted(r.headers.items())))
    assert antworten[0] == antworten[1]
    assert antworten[0][:2] == (201, b'{"bilder":1}')
    assert "50017" not in caplog.text and "95017" not in caplog.text and "30023" not in caplog.text
    # Intern sind es zwei verschiedene Stellen, die Presse liest beide Male „von Hand“.
    a, b = await _posts(seite)
    assert a.taken_at != b.taken_at
    presse = await _presse(client, aktion, seite)
    zeilen = (await client.get(f"/api/presse/{presse}/beitraege")).json()
    assert [z["ort_quelle"] for z in zeilen] == ["hand", "hand"]


async def test_zeilenumbrueche_zaehlen_einfach(client, seite, token):
    """Browser schicken Umbrüche in Formularen als CRLF. 500 Zeichen auf der
    Seite dürfen hier nicht 583 sein."""
    text = "Zeile\n" * 83 + "xx"
    r = await _senden(client, token, text=text.replace("\n", "\r\n"), name="Jo\x00nas")
    assert len(text) == 500 and r.status_code == 201, r.text
    assert (await _posts(seite))[0].text_public == text


@pytest.mark.parametrize("kopf, werte", [
    ("X-Foto-Geraet", [None, "", "x" * 42, "x" * 44, "x" * 42 + "ä", "x" * 42 + "!"]),
    ("X-Foto-Upload", [None, "", "17", "ä" * 32, "0d9f7a52-6d0e-4a55-9d0c-0f7f2b1a1c1"]),
])
async def test_ohne_brauchbare_kennung(client, seite, token, kopf, werte):
    for wert in werte:
        koepfe = {k.encode(): v.encode() for k, v in _kopf(token).items()}
        del koepfe[kopf.encode()]
        if wert is not None:
            koepfe[kopf.encode()] = wert.encode("latin-1")
        r = await client.post(
            "/api/foto/beitraege", headers=koepfe, files=[("bilder", ("a.jpg", JPEG))],
        )
        _fehler(r, 422, "eingabe")
    assert await _posts(seite) == []


ANFANG = _teil("alter_s", b"5")
BILD = _teil("bilder", JPEG, "a.jpg")
SCHLUSS = b"--grenze--\r\n"
KAPUTT = {
    "leer": b"",
    "kein multipart": b"hallo",
    "falsche grenze": (ANFANG + BILD + SCHLUSS).replace(b"--grenze", b"--andere"),
    # Zwei ganze Bilder und ein halbes: Als „2 angekommen“ wäre das dritte still verloren.
    "abgeschnitten im dritten bild": ANFANG + BILD + BILD + BILD[:-40],
    "ohne schlussgrenze": ANFANG + BILD,
    "teil ohne namen": b"--grenze\r\nContent-Disposition: form-data\r\n\r\nx\r\n" + SCHLUSS,
    "bild unter anderem namen": ANFANG + BILD + _teil("foto", JPEG, "b.jpg") + SCHLUSS,
    "bild als text": ANFANG + BILD + _teil("bilder", b"kein Bild") + SCHLUSS,
    "zu viele felder": ANFANG + BILD + b"".join(_teil(f"f{n}", b"x") for n in range(8)) + SCHLUSS,
    "riesiges textfeld": ANFANG + BILD + _teil("text", b"x" * (MB + 1)) + SCHLUSS,
    "ohne bild": ANFANG + SCHLUSS,
}


@pytest.fixture
def temp_dateien(monkeypatch) -> list:
    offen = []
    echt = starlette.formparsers.SpooledTemporaryFile

    def merken(*a, **kw):
        offen.append(echt(*a, **kw))
        return offen[-1]

    monkeypatch.setattr(starlette.formparsers, "SpooledTemporaryFile", merken)
    return offen


@pytest.mark.parametrize("fall", KAPUTT)
async def test_kaputte_anfrage_ist_eine_absage_und_raeumt_auf(client, seite, token, temp_dateien, fall):
    r = await _roh(client, token, KAPUTT[fall])
    _fehler(r, 422, "bild" if fall == "ohne bild" else "eingabe")
    assert await _posts(seite) == []
    assert all(d.closed for d in temp_dateien)


@pytest.mark.parametrize("typ", ["", "application/json", "multipart/form-data",
                                 "multipart/form-data; boundary=" + "x" * 300])
async def test_falscher_inhaltstyp(client, token, typ):
    _fehler(await _roh(client, token, ANFANG + BILD, **{"Content-Type": typ}), 422, "eingabe")


async def test_temporaere_dateien_werden_immer_geschlossen(client, token, temp_dateien):
    assert (await _senden(client, token, bilder=[JPEG, JPEG])).status_code == 201
    await _senden(client, token, bilder=[b"kaputt"])
    await _senden(client, token, bilder=[JPEG], lat="91", lon="0")
    await _senden(client, token, bilder=[JPEG] * 11)
    await _roh(client, token, _zu_gross())
    assert len(temp_dateien) == 15
    assert all(d.closed for d in temp_dateien)


async def test_abgebrochene_leitung_ist_kein_absturz(seite, token, temp_dateien):
    """Unterwegs reißt die Verbindung ständig ab. Ein Traceback je Abriss
    verdeckte im Log die echten Fehler."""
    from app.main import app

    nachrichten = iter([
        {"type": "http.request", "body": ANFANG + BILD[:-40], "more_body": True},
        {"type": "http.disconnect"},
    ])
    gesendet = []

    async def empfangen():
        return next(nachrichten, {"type": "http.disconnect"})

    async def senden(m):
        gesendet.append(m)

    kopf = {**_kopf(token), "Content-Type": "multipart/form-data; boundary=grenze"}
    await app({
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
        "scheme": "http", "path": "/api/foto/beitraege", "raw_path": b"/api/foto/beitraege",
        "root_path": "", "query_string": b"", "client": ("1.2.3.4", 5), "server": ("test", 80),
        "headers": [(k.lower().encode(), v.encode()) for k, v in kopf.items()],
    }, empfangen, senden)
    # 408 wiederholt der Browser, jede andere 4xx wäre endgültig.
    assert [m["status"] for m in gesendet if "status" in m] == [408]
    assert await _posts(seite) == []
    assert len(temp_dateien) == 1 and temp_dateien[0].closed


@pytest.mark.parametrize("grenze, pause", [("LESEN_STILLE_S", 5), ("LESEN_GESAMT_S", 0.05)])
async def test_troepfelnde_sendung_endet(
    client, seite, token, temp_dateien, monkeypatch, grenze, pause
):
    """Wer Byte für Byte schickt, hielte sonst beliebig lange Verbindung und Datei."""
    from app.api.routes import aktionsseite_foto_link as routen

    assert (routen.LESEN_STILLE_S, routen.LESEN_GESAMT_S) == (60, 600)
    monkeypatch.setattr(routen, grenze, 0.3)

    async def koerper():
        yield ANFANG + BILD[:-40]
        while True:
            await asyncio.sleep(pause)
            yield b"x"

    r = await asyncio.wait_for(_roh(client, token, koerper()), 4)
    _fehler(r, 408, "abgebrochen")
    assert len(temp_dateien) == 1 and temp_dateien[0].closed
    assert await _posts(seite) == []
    assert (await _senden(client, token)).status_code == 201


async def test_hoechstens_so_viele_sendungen_zugleich(client, aktion, seite, token, monkeypatch):
    from app.api.routes import aktionsseite_foto_link as routen

    assert (routen.OFFEN_JE_PROZESS, routen.OFFEN_JE_LINK) == (40, 20)
    monkeypatch.setattr(routen, "OFFEN_JE_PROZESS", 3)
    monkeypatch.setattr(routen, "OFFEN_JE_LINK", 2)
    zweiter, dritter = [_token(await _neu(client, aktion, seite)) for _ in range(2)]
    weiter, offen, gelesen = asyncio.Event(), [], []

    async def haengt():
        yield ANFANG
        offen.append(1)
        await weiter.wait()
        yield BILD + SCHLUSS

    async def nie():
        gelesen.append(1)
        yield b"x"

    async def halten(t):
        n = len(offen)
        aufgabe = asyncio.create_task(_roh(client, t, haengt()))
        while len(offen) == n:
            await asyncio.sleep(0.01)
        return aufgabe

    laufend = [await halten(token), await halten(token)]
    r = await _roh(client, token, nie())
    _fehler(r, 429, "zu_viele")
    assert int(r.headers["retry-after"]) > 0
    # Ein voller Link hält die anderen nicht auf, erst der ganze Prozess.
    laufend.append(await halten(zweiter))
    _fehler(await _roh(client, dritter, nie()), 429, "zu_viele")
    assert gelesen == []
    weiter.set()
    assert {r.status_code for r in await asyncio.gather(*laufend)} == {201}
    assert (await _senden(client, dritter)).status_code == 201
    assert not routen._offen


async def test_gesperrtes_geraet_wird_nicht_gelesen(client, aktion, seite, token):
    geraet, upload, gelesen = _geraet(), str(uuid.uuid4()), []
    assert (await _senden(client, token, geraet, upload=upload)).status_code == 201
    [post] = await _posts(seite)
    await _setzen(PublicTrackerFotoGeraet, post.foto_geraet_id, gesperrt_at=_jetzt())

    async def koerper():
        gelesen.append(1)
        yield b"x"

    r = await _roh(client, token, koerper(), **{"X-Foto-Geraet": geraet})
    _fehler(r, 403, "geraet_gesperrt")
    # Was vor der Sperre ankam, bleibt angekommen.
    r = await _roh(client, token, koerper(), **{"X-Foto-Geraet": geraet, "X-Foto-Upload": upload})
    assert (r.status_code, r.json()) == (201, {"bilder": 1})
    assert gelesen == []


# ── Drosselung ─────────────────────────────────────────────────────────────


@pytest.fixture
def gedrosselt(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    rate_limit.reset()
    yield
    rate_limit.reset()


@pytest.fixture
def ohne_annahme(monkeypatch):
    """Alles bis zur Annahme echt; deren eigene Grenzen redeten sonst mit."""
    async def annehmen(*_, bilder, **__):
        return len(bilder)

    monkeypatch.setattr(fl, "annehmen", annehmen)


async def test_falsche_token_drosseln_niemanden(
    client, aktion, seite, link, token, gedrosselt, ohne_annahme
):
    """Hinter einem Tunnel haben alle dieselbe Adresse. Nach fremden Fehlversuchen
    eine 429 statt der 404, und die Seite versuchte es mit einem gesperrten Link
    endlos weiter. Raten lohnt bei 256 Bit ohnehin nicht."""
    gut = _token(await _neu(client, aktion, seite))
    await _setzen(PublicTrackerFotoLink, link["id"], revoked_at=_jetzt())
    for n in range(30):
        r = await client.get("/api/foto", headers=h(f"falsch{n}"))
        _fehler(r, 404, "link_ungueltig")
    _fehler(await client.get("/api/foto", headers=h(token)), 404, "link_ungueltig")
    _fehler(await _senden(client, token), 404, "link_ungueltig")
    assert (await client.get("/api/foto", headers=h(gut))).status_code == 200
    assert (await _senden(client, gut)).status_code == 201


async def test_viele_geraete_hinter_einer_adresse(client, token, gedrosselt, ohne_annahme):
    for _ in range(40):
        assert (await _senden(client, token)).status_code == 201


async def test_dreissig_sendungen_je_geraet(client, token, gedrosselt, ohne_annahme):
    geraet, gelesen = _geraet(), []

    async def koerper():
        gelesen.append(1)
        yield b"x"

    for _ in range(30):
        assert (await _senden(client, token, geraet)).status_code == 201
    r = await _roh(client, token, koerper(), **{"X-Foto-Geraet": geraet})
    _fehler(r, 429, "zu_viele")
    assert "retry-after" in r.headers and gelesen == []
    assert (await _senden(client, token)).status_code == 201
    # Die Kennung liegt auch im Speicher nur als Hash.
    assert not any(geraet in k or token in k for k in rate_limit._failures)


async def test_je_link_und_adresse_ist_trotzdem_schluss(
    client, aktion, seite, token, gedrosselt, ohne_annahme, monkeypatch
):
    """Eine Kennung ist schnell erfunden. Hinter einem Tunnel darf ein Link in
    falschen Händen aber nur sich selbst lahmlegen; ihn zu ersetzen hilft dann."""
    from app.api.routes import aktionsseite_foto_link as routen

    assert routen.JE_ADRESSE == 300
    monkeypatch.setattr(routen, "JE_ADRESSE", 3)
    # Ohne gültigen Link zählt nichts, sonst sperrte jeder alle anderen aus.
    for _ in range(5):
        await _senden(client, "falsch")
    for _ in range(3):
        assert (await _senden(client, token)).status_code == 201
    merker = len(rate_limit._failures)
    _fehler(await _senden(client, token), 429, "zu_viele")
    # … und erfundene Kennungen füllen den Speicher nicht weiter.
    assert len(rate_limit._failures) == merker
    anderer = _token(await _neu(client, aktion, seite))
    assert (await _senden(client, anderer)).status_code == 201


# ── Ohne Lizenz ────────────────────────────────────────────────────────────


async def test_ohne_lizenz_wie_beim_presse_link(client, aktion, seite, token, monkeypatch):
    """Lesen geht, Schreiben ist dieselbe 402 — der Foto-Link ist weder strenger
    noch ein Weg daran vorbei."""
    import app.middleware.license_guard as lgm

    presse = await _presse(client, aktion, seite)
    monkeypatch.setattr(lgm, "_license_valid", False)
    monkeypatch.setattr(lgm, "_license_checked_at", time.monotonic())
    assert (await client.get("/api/foto", headers=h(token))).status_code == 200
    assert (await client.get(f"/api/presse/{presse}")).status_code == 200
    foto = await _senden(client, token)
    frei = await client.put(f"/api/presse/{presse}/beitraege/{uuid.uuid4()}", json={"aktion": "frei"})
    assert (foto.status_code, foto.json()) == (frei.status_code, frei.json())
    assert foto.status_code == 402


# ── Org-Admin ──────────────────────────────────────────────────────────────


async def test_anlegen_auflisten_sperren(client, aktion, seite):
    basis = f"/api/org/aktionsseiten/{seite['id']}/foto-links"
    neu = await _neu(client, aktion, seite)
    token = _token(neu)
    assert len(token) == 43
    assert neu["link"].endswith(f"/foto#{token}")
    assert neu["name"] == "Foto-Link" and neu["gueltig"] is True

    await _senden(client, token)
    r = await client.get(basis, headers=h(aktion.admin))
    [zeile] = r.json()
    assert set(zeile) == {
        "id", "convoy_id", "name", "expires_at", "revoked_at", "created_at", "gueltig",
        "beitraege", "voll",
    }
    assert (zeile["convoy_id"], zeile["beitraege"], zeile["voll"]) == (str(aktion.convoy_id), 1, False)
    assert token not in r.text

    for _ in range(2):
        assert (await client.delete(f"{basis}/{neu['id']}", headers=h(aktion.admin))).status_code == 204
    [zeile] = (await client.get(basis, headers=h(aktion.admin))).json()
    assert zeile["gueltig"] is False and zeile["revoked_at"]
    assert (await client.get("/api/foto", headers=h(token))).status_code == 404
    aktionen = [a.action for a in await _audit(aktion)]
    assert aktionen.count("org.aktionsseite.foto_link_angelegt") == 1
    assert aktionen.count("org.aktionsseite.foto_link_gesperrt") == 1


async def test_abgelaufene_seite_bekommt_keinen_link(client, aktion, seite, link):
    """Er gälte vom ersten Moment an nicht und hinge trotzdem im Fahrzeug."""
    basis = f"/api/org/aktionsseiten/{seite['id']}/foto-links"
    await _setzen(PublicTracker, seite["id"], valid_until=_jetzt() - timedelta(minutes=1))
    for pfad, koerper in (
        ("", {"convoy_id": str(aktion.convoy_id)}),
        (f"/{link['id']}/ersetzen", {"wartende_ablehnen": True}),
    ):
        r = await client.post(basis + pfad, json=koerper, headers=h(aktion.admin))
        assert (r.status_code, r.json()["detail"]) == (409, {
            "grund": "abgelaufen",
            "meldung": "Die Aktionsseite ist abgelaufen. Verlängere sie zuerst.",
        })
    [zeile] = (await client.get(basis, headers=h(aktion.admin))).json()
    assert (zeile["id"], zeile["revoked_at"]) == (link["id"], None)


async def test_adresse_aus_der_einstellung(client, aktion, seite, monkeypatch):
    monkeypatch.setattr(settings, "app_base_url", "https://plan.example.org/")
    neu = await _neu(client, aktion, seite)
    assert neu["link"].startswith("https://plan.example.org/foto#")


async def test_voll_zaehlt_nur_wartende_neuer_geraete(client, aktion, seite, token, monkeypatch):
    monkeypatch.setattr(fl, "WARTEND_NEUE_JE_LINK", 2)
    basis = f"/api/org/aktionsseiten/{seite['id']}/foto-links"

    presse = await _presse(client, aktion, seite)

    async def voll():
        [z] = (await client.get(basis, headers=h(aktion.admin))).json()
        # Die Presse räumt auf, also muss sie es auch sehen: je Konvoi, ohne zu
        # erfahren, welcher Link es ist.
        [k] = (await client.get(f"/api/presse/{presse}")).json()["konvois"]
        assert set(k) == {"id", "display_name", "color", "voll"}
        assert k["voll"] == z["voll"]
        return z["beitraege"], z["voll"]

    await _senden(client, token)
    assert await voll() == (1, False)
    await _senden(client, token)
    assert await voll() == (2, True)
    _fehler(await _senden(client, token), 409, "link_voll")
    post = (await _posts(seite))[0]
    await _setzen(PublicTrackerFotoGeraet, post.foto_geraet_id, freigegeben_at=_jetzt())
    assert await voll() == (2, False)
    await _setzen(PublicTrackerFotoGeraet, post.foto_geraet_id, freigegeben_at=None)
    assert await voll() == (2, True)
    # Ein gesperrter Link nimmt ohnehin nichts mehr an.
    await _setzen(PublicTrackerFotoLink, post.foto_link_id, revoked_at=_jetzt())
    assert await voll() == (2, False)


async def test_nur_konvois_dieser_seite(client, aktion, seite):
    r = await client.post(
        f"/api/org/aktionsseiten/{seite['id']}/foto-links",
        json={"convoy_id": str(uuid.uuid4())}, headers=h(aktion.admin),
    )
    assert r.status_code == 404


@pytest.mark.parametrize("ablehnen", [True, False])
async def test_ersetzen(client, aktion, seite, link, token, ablehnen):
    await _senden(client, token)
    pfad = f"/api/org/aktionsseiten/{seite['id']}/foto-links/{link['id']}/ersetzen"
    r = await client.post(pfad, json={"wartende_ablehnen": ablehnen}, headers=h(aktion.admin))
    assert r.status_code == 201, r.text
    neu = r.json()
    assert neu["id"] != link["id"] and neu["name"] == "Fahrzeug 3" and neu["beitraege"] == 0
    assert (await client.get("/api/foto", headers=h(token))).status_code == 404
    assert (await client.get("/api/foto", headers=h(_token(neu)))).status_code == 200
    [post] = await _posts(seite)
    assert post.status == ("abgelehnt" if ablehnen else "wartet")

    audit = await _audit(aktion)
    [e] = [a for a in audit if a.action == "org.aktionsseite.foto_link_ersetzt"]
    assert e.detail["link"] == link["id"] and e.detail["neu"] == neu["id"]
    assert e.detail["wartende_ablehnen"] is ablehnen
    # Was dabei abgelehnt wurde, steht einzeln im Protokoll.
    assert len([a for a in audit if a.target_id == str(post.id)]) == int(ablehnen)

    # Doppelt gedrückt: kein zweiter neuer Link, von dem niemand weiß.
    r = await client.post(pfad, json={"wartende_ablehnen": ablehnen}, headers=h(aktion.admin))
    assert r.status_code == 409, r.text
    assert set(r.json()["detail"]) == {"grund", "meldung"}
    assert r.json()["detail"]["grund"] == "schon_gesperrt"


async def test_geraet_sperren_und_entsperren(client, aktion, seite, token):
    geraet = _geraet()
    await _senden(client, token, geraet)
    [post] = await _posts(seite)
    pfad = f"/api/org/aktionsseiten/{seite['id']}/beitraege/{post.id}/geraet-sperre"
    liste = f"/api/org/aktionsseiten/{seite['id']}/beitraege"

    for _ in range(2):
        assert (await client.post(pfad, headers=h(aktion.admin))).status_code == 204
    [z] = (await client.get(liste, headers=h(aktion.admin))).json()
    assert (z["status"], z["geraet_gesperrt"], z["neues_geraet"]) == ("abgelehnt", True, True)
    _fehler(await _senden(client, token, geraet), 403, "geraet_gesperrt")
    assert (await _senden(client, token)).status_code == 201

    for _ in range(2):
        assert (await client.delete(pfad, headers=h(aktion.admin))).status_code == 204
    assert (await _senden(client, token, geraet)).status_code == 201
    audit = await _audit(aktion)
    aktionen = [a.action for a in audit]
    assert aktionen.count("org.aktionsseite.foto_geraet_gesperrt") == 1
    assert aktionen.count("org.aktionsseite.foto_geraet_entsperrt") == 1
    [abgelehnt] = [a for a in audit if (a.detail or {}).get("von") == "wartet"]
    assert abgelehnt.target_id == str(post.id)


async def test_doppelklick_steht_einmal_im_audit(client, aktion, seite, token):
    """Beide Klicks haben den alten Stand gelesen; es zählt der unter der Sperre."""
    await _senden(client, token)
    [post] = await _posts(seite)
    pfad = f"/api/org/aktionsseiten/{seite['id']}/beitraege/{post.id}/geraet-sperre"
    for methode, modell, kennung in (
        ("POST", PublicTracker, post.tracker_id),
        ("DELETE", PublicTrackerFotoGeraet, post.foto_geraet_id),
    ):
        async with AsyncSessionLocal() as db:
            await db.execute(select(modell).where(modell.id == kennung).with_for_update())
            klicks = [
                asyncio.create_task(client.request(methode, pfad, headers=h(aktion.admin)))
                for _ in range(2)
            ]
            await asyncio.wait(klicks, timeout=0.5)
            assert not any(k.done() for k in klicks)
            await db.commit()
        assert [k.status_code for k in await asyncio.gather(*klicks)] == [204, 204]
    aktionen = [a.action for a in await _audit(aktion)]
    assert aktionen.count(GERAET_GESPERRT) == 1
    assert aktionen.count(GERAET_ENTSPERRT) == 1


async def test_beitrag_ohne_geraet(client, aktion, seite):
    async with AsyncSessionLocal() as db:
        p = PublicTrackerPost(
            public_id=secrets.token_urlsafe(16), tracker_id=uuid.UUID(seite["id"]),
            convoy_id=aktion.convoy_id, taken_at=_jetzt(), status="wartet", quelle="telegram",
        )
        db.add(p)
        await db.commit()
        pfad = f"beitraege/{p.id}/geraet-sperre"
    basis = f"/api/org/aktionsseiten/{seite['id']}"
    for methode in ("POST", "DELETE"):
        r = await client.request(methode, f"{basis}/{pfad}", headers=h(aktion.admin))
        assert (r.status_code, r.json()["detail"]["grund"]) == (409, "kein_geraet")
    [z] = (await client.get(f"{basis}/beitraege", headers=h(aktion.admin))).json()
    assert (z["ort_quelle"], z["neues_geraet"], z["geraet_gesperrt"]) == (None, False, False)


# ── Rechte ─────────────────────────────────────────────────────────────────


async def test_fahrer_und_fremde_seite(client, aktion, seite, link, token):
    await _senden(client, token)
    [post] = await _posts(seite)
    andere = await seite_anlegen(client, aktion, title="Andere Seite")

    def aufrufe(sid):
        basis = f"/api/org/aktionsseiten/{sid}"
        return [
            ("GET", f"{basis}/foto-links", None),
            ("POST", f"{basis}/foto-links", {"convoy_id": str(aktion.convoy_id)}),
            ("DELETE", f"{basis}/foto-links/{link['id']}", None),
            ("POST", f"{basis}/foto-links/{link['id']}/ersetzen", {"wartende_ablehnen": True}),
            ("POST", f"{basis}/beitraege/{post.id}/geraet-sperre", None),
            ("DELETE", f"{basis}/beitraege/{post.id}/geraet-sperre", None),
        ]

    for methode, pfad, koerper in aufrufe(seite["id"]):
        r = await client.request(methode, pfad, json=koerper, headers=h(aktion.fahrer))
        assert r.status_code == 403, pfad
        assert (await client.request(methode, pfad, json=koerper)).status_code == 401, pfad
    # Eine Seite, die es für diese Organisation nicht gibt.
    for methode, pfad, koerper in aufrufe(uuid.uuid4()):
        r = await client.request(methode, pfad, json=koerper, headers=h(aktion.admin))
        assert r.status_code == 404, pfad
    # Eigene Seite, aber Link und Beitrag gehören zu einer anderen.
    for methode, pfad, koerper in aufrufe(andere["id"])[2:]:
        r = await client.request(methode, pfad, json=koerper, headers=h(aktion.admin))
        assert r.status_code == 404, pfad

    presse = await _presse(client, aktion, andere)
    r = await client.post(f"/api/presse/{presse}/beitraege/{post.id}/geraet-sperre")
    assert r.status_code == 404
    [post] = await _posts(seite)
    assert post.status == "wartet" and post.foto_geraet.gesperrt_at is None
    assert (await client.get("/api/foto", headers=h(token))).status_code == 200


async def test_presse_sperrt_aber_entsperrt_nicht(client, aktion, seite, token):
    geraet = _geraet()
    await _senden(client, token, geraet, name="Jonas")
    [post] = await _posts(seite)
    presse = await _presse(client, aktion, seite)
    r = await client.get(f"/api/presse/{presse}/beitraege")
    [b] = r.json()
    assert (b["neues_geraet"], b["geraet_gesperrt"]) == (True, False)
    for geheim in (geraet, fl.hash_von(geraet), token, fl.hash_von(token), str(post.foto_geraet_id),
                   str(post.foto_link_id), str(post.upload_id)):
        assert geheim not in r.text

    pfad = f"/api/presse/{presse}/beitraege/{post.id}/geraet-sperre"
    r = await client.post(pfad)
    assert r.status_code == 204 and r.headers["cache-control"] == "no-store"
    assert (await client.delete(pfad)).status_code == 405
    [b] = (await client.get(f"/api/presse/{presse}/beitraege")).json()
    assert (b["status"], b["geraet_gesperrt"], b["geprueft_von"]) == ("abgelehnt", True, "Pressestelle")
    [e] = [a for a in await _audit(aktion) if a.action == "org.aktionsseite.foto_geraet_gesperrt"]
    assert e.actor_id is None and e.detail["presse_link"] == "Pressestelle"
    r = await client.post(f"/api/presse/{secrets.token_urlsafe(32)}/beitraege/{post.id}/geraet-sperre")
    assert r.status_code == 404


async def test_nichts_geheimes_in_audit_und_log(client, aktion, seite, caplog):
    geraet = _geraet()
    await verlauf(aktion, fahrt(aktion.spitze, _jetzt(), 60))
    with caplog.at_level(logging.DEBUG):
        link = await _neu(client, aktion, seite)
        token = _token(link)
        await client.get("/api/foto", headers=h(token))
        r = await _senden(client, token, geraet, lat="48.50017", lon="12.30023")
        assert r.status_code == 201, r.text
        await _senden(client, token, geraet, lat="91.50017", lon="12.30023")
        await _senden(client, token, geraet, bilder=[b"kaputt"])
        [post] = await _posts(seite)
        await client.post(
            f"/api/org/aktionsseiten/{seite['id']}/beitraege/{post.id}/geraet-sperre",
            headers=h(aktion.admin),
        )
        await _senden(client, token, geraet)
        await client.post(
            f"/api/org/aktionsseiten/{seite['id']}/foto-links/{link['id']}/ersetzen",
            json={"wartende_ablehnen": True}, headers=h(aktion.admin),
        )
        await client.get("/api/foto", headers=h(token))
    assert post.ort_quelle == "gps"
    audit = await _audit(aktion)
    assert len(audit) >= 4
    text = "\n".join(
        [r.getMessage() for r in caplog.records]
        + [f"{a.action} {a.target_id} {a.detail}" for a in audit]
    )
    for geheim in (token, geraet, fl.hash_von(token), fl.hash_von(geraet), "50017", "30023"):
        assert geheim not in text
