"""Aktionsseite: Ein Foto über den Foto-Link erscheint nie früher als bisher.

Die Aufnahmezeit nennt das Telefon, und sie kann falsch sein. Ein Foto vom
jetzigen Halt mit einer Zeit von mittags stünde sonst sofort nach der Freigabe
auf der Seite — und zeigte, wo der Konvoi gerade steht. Deshalb müssen
Aufnahme **und** Eingang am Server sichtbar sein; der Platz auf der Karte kommt
weiter aus der Aufnahmezeit. Für Telegram und WhatsApp ändert sich nichts.

Spec: docs/superpowers/specs/2026-12-25-foto-link-design.md, „Ort und Zeit“.
"""
import io
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.database import AsyncSessionLocal
from app.models.public_tracker import (
    PublicTracker,
    PublicTrackerPhoto,
    PublicTrackerPhotoData,
    PublicTrackerPost,
)
from app.services import aktionsseite
from app.services import aktionsseite_foto_link as fl
from app.services import aktionsseite_telegram as tg
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    fahrt,
    h,
    reset_db_engine,
    seite_anlegen,
    verlauf,
)

LAT, LON0, JE_MIN = 48.5, 12.1, 0.01  # wie ``fahrt``: ~0,74 km je Minute nach Osten


def _min(n: float) -> timedelta:
    return timedelta(minutes=n)


async def _beitrag(seite_id, convoy_id, *, aufnahme, eingang, quelle="foto_link") -> tuple[str, str]:
    """Ein freigegebener Beitrag mit Bild; Kennungen von Beitrag und Bild."""
    async with AsyncSessionLocal() as db:
        p = PublicTrackerPost(
            public_id=secrets.token_urlsafe(16), tracker_id=seite_id, convoy_id=convoy_id,
            quelle=quelle, taken_at=aufnahme, created_at=eingang, status="freigegeben",
            text_public="Grüße von unterwegs",
        )
        foto = PublicTrackerPhoto(public_id=secrets.token_urlsafe(16), position=0, width=4, height=3)
        p.photos.append(foto)
        db.add(p)
        await db.flush()
        db.add(PublicTrackerPhotoData(photo_id=foto.id, gross=b"RIFFgross", klein=b"RIFFklein"))
        await db.commit()
        return p.public_id, foto.public_id


async def _konvoi(seite_id, jetzt: datetime) -> dict:
    async with AsyncSessionLocal() as db:
        seite = (await db.execute(
            select(PublicTracker).where(PublicTracker.id == seite_id)
            .options(selectinload(PublicTracker.convoys))
        )).scalar_one()
        [konvoi] = (await aktionsseite.nutzlast(db, seite, jetzt))["convoys"]
        return konvoi


async def _posts(seite_id, jetzt: datetime) -> list[dict]:
    return (await _konvoi(seite_id, jetzt))["posts"]


def _stand(fahrzeug, ab: datetime, minuten: int, lon: float):
    return [(fahrzeug, ab + _min(m), LAT, lon) for m in range(5, minuten + 1, 5)]


@pytest.fixture
async def in_fahrt(aktion, client):
    """Der Konvoi fährt von vor 6 h bis 3 h nach ``jetzt`` ohne Halt.
    Was nach dem Abruf liegt, sieht ``nutzlast`` nicht."""
    seite = await seite_anlegen(client, aktion)
    jetzt = datetime.now(timezone.utc)
    await verlauf(aktion, fahrt(aktion.spitze, jetzt + _min(180), 540, LAT, LON0))
    return seite, uuid.UUID(seite["id"]), jetzt


@pytest.fixture
async def am_halt(aktion, client):
    """Zehn Stunden Fahrt, seit 3 h Halt; zehn Minuten nach ``jetzt`` geht es
    weiter."""
    sid = uuid.UUID((await seite_anlegen(client, aktion))["id"])
    jetzt = datetime.now(timezone.utc)
    ankunft = jetzt - _min(180)
    halt_lon = LON0 + 599 * JE_MIN
    abfahrt = jetzt + _min(10)
    await verlauf(aktion, [
        *fahrt(aktion.spitze, ankunft, 600, LAT, LON0),
        *_stand(aktion.spitze, ankunft, 190, halt_lon),
        *fahrt(aktion.spitze, abfahrt + _min(240), 240, LAT, halt_lon + JE_MIN),
    ])
    return sid, jetzt, abfahrt


# ── Der Eingang zählt mit ──────────────────────────────────────────────────


async def test_altes_foto_erscheint_nicht_vor_eingang_plus_verzoegerung(aktion, in_fahrt):
    _, sid, jetzt = in_fahrt
    aufnahme = jetzt - timedelta(hours=5)
    kennung, _ = await _beitrag(sid, aktion.convoy_id, aufnahme=aufnahme, eingang=jetzt)

    assert await _posts(sid, jetzt) == []
    assert await _posts(sid, jetzt + _min(119)) == []
    [post] = await _posts(sid, jetzt + _min(121))
    assert post["id"] == kennung
    # Der Platz kommt aus der Aufnahme, nicht aus dem Eingang (dort 3° weiter östlich).
    assert post["position"]["lon"] == pytest.approx(LON0 + 59 * JE_MIN, abs=0.02)
    assert post["at"] == aufnahme


async def test_am_halt_hochgeladen_wartet_bis_zur_weiterfahrt(aktion, am_halt):
    """Der Eingang ist älter als die Verzögerung — die Uhr allein hielte das
    Foto nicht mehr zurück, nur der Halt, an dem der Konvoi noch steht."""
    sid, jetzt, abfahrt = am_halt
    eingang = jetzt - _min(150)
    kennung, _ = await _beitrag(
        sid, aktion.convoy_id, aufnahme=jetzt - timedelta(hours=8), eingang=eingang
    )

    assert await _posts(sid, jetzt) == []
    # Fünf Minuten nach der Abfahrt (auf der Seite) gilt er noch als haltend …
    assert await _posts(sid, abfahrt + _min(125)) == []
    # … nach 45 Minuten (~33 km) ist jeder Schutzbereich verlassen.
    [post] = await _posts(sid, abfahrt + _min(165))
    assert post["id"] == kennung


@pytest.mark.parametrize("ort", [False, True])
async def test_von_hand_gesetzt_wartet_genauso(aktion, am_halt, ort):
    """Am jetzigen Halt aufgenommen, die Zeit von Hand auf heute Morgen gestellt:
    Die freie Angabe darf den Halt nicht früher zeigen."""
    sid, jetzt, abfahrt = am_halt
    puffer = io.BytesIO()
    Image.new("RGB", (64, 48)).save(puffer, format="JPEG")
    async with AsyncSessionLocal() as db:
        seite = await db.get(PublicTracker, sid)
        link, _ = await fl.anlegen(db, seite, aktion.convoy_id, name="", von=None, jetzt=jetzt)
        await db.commit()
        await fl.annehmen(
            db, link, seite, geraet=secrets.token_urlsafe(32), upload_id=uuid.uuid4(),
            bilder=[puffer.getvalue()], text=None, name=None, alter_s=8 * 3600.0,
            gps=(LAT, LON0 + 599 * JE_MIN) if ort else None, jetzt=jetzt,
            zeit_von_hand=True, ort_von_hand=ort,
        )
        post = (await db.execute(
            select(PublicTrackerPost).where(PublicTrackerPost.tracker_id == sid)
        )).scalar_one()
        assert (post.ort_quelle, post.created_at) == ("hand", jetzt)
        post.status = "freigegeben"
        await db.commit()

    for wann in (jetzt, jetzt + _min(119), abfahrt + _min(125)):
        assert await _posts(sid, wann) == []
    assert len(await _posts(sid, abfahrt + _min(165))) == 1


async def test_aufnahme_am_halt_wartet_trotz_frueherem_eingang(aktion, am_halt):
    """Die Gegenrichtung: Hier hält nur ``taken_at`` zurück. Wer die beiden
    Prüfungen durch den Eingang allein ersetzte, zeigte dieses Foto am Halt."""
    sid, jetzt, abfahrt = am_halt
    eingang = jetzt - _min(240)  # eine Stunde vor der Ankunft
    vom_halt, _ = await _beitrag(
        sid, aktion.convoy_id, aufnahme=jetzt - _min(150), eingang=eingang
    )
    # Gegenprobe: Mit demselben Eingang erscheint, was unterwegs entstand.
    unterwegs, _ = await _beitrag(
        sid, aktion.convoy_id, aufnahme=eingang, eingang=eingang
    )

    assert [p["id"] for p in await _posts(sid, jetzt)] == [unterwegs]
    assert {p["id"] for p in await _posts(sid, abfahrt + _min(165))} == {vom_halt, unterwegs}


async def test_am_ziel_angekommen_erscheint_es(aktion, client):
    """Am Ziel fährt der Konvoi nicht weiter; das Hochladen dort darf die Fotos
    der Fahrt nicht für immer zurückhalten."""
    jetzt = datetime.now(timezone.utc)
    ankunft = jetzt - _min(300)
    ziel_lon = LON0 + 299 * JE_MIN
    seite = await seite_anlegen(client, aktion, convoys=[{
        "convoy_id": str(aktion.convoy_id), "display_name": "Konvoi Bosnien",
        "destination_label": "Tuzla", "destination_point": {"lat": LAT, "lon": ziel_lon},
    }])
    sid = uuid.UUID(seite["id"])
    await verlauf(aktion, [
        *fahrt(aktion.spitze, ankunft, 300, LAT, LON0),
        *_stand(aktion.spitze, ankunft, 300, ziel_lon),
    ])
    eingang = jetzt - _min(121)
    kennung, _ = await _beitrag(
        sid, aktion.convoy_id, aufnahme=ankunft - _min(150), eingang=eingang
    )

    assert await _posts(sid, eingang + _min(119)) == []
    konvoi = await _konvoi(sid, jetzt)
    assert konvoi["status"] == "angekommen"
    assert [p["id"] for p in konvoi["posts"]] == [kennung]


async def test_bild_und_oeffentlich_seit_warten_mit(aktion, client, in_fahrt):
    """Wer die Kennung des Bildes kennt, bekommt es vorher trotzdem nicht, und
    niemand erfährt, das Foto sei schon öffentlich."""
    seite, sid, jetzt = in_fahrt
    kennung, bild = await _beitrag(
        sid, aktion.convoy_id, aufnahme=jetzt - timedelta(hours=5), eingang=jetzt
    )
    r = await client.get(
        f"/api/public/aktion/{seite['slug']}/bild/{bild}/gross.webp",
        headers=h(seite["fetch_token"]),
    )
    assert r.status_code == 404

    async def seit():
        async with AsyncSessionLocal() as db:
            return (await db.execute(
                select(PublicTrackerPost.public_since).where(PublicTrackerPost.public_id == kennung)
            )).scalar_one()

    await tg.oeffentlich_markieren(jetzt)
    assert await seit() is None
    await tg.oeffentlich_markieren(jetzt + _min(121))
    assert await seit() == jetzt + _min(121)


# ── Telegram und WhatsApp bleiben, wie sie waren ───────────────────────────


@pytest.mark.parametrize("quelle", ["telegram", "whatsapp"])
async def test_telegram_unveraendert(aktion, in_fahrt, quelle):
    _, sid, jetzt = in_fahrt
    kennung, _ = await _beitrag(
        sid, aktion.convoy_id, aufnahme=jetzt - timedelta(hours=5), eingang=jetzt, quelle=quelle
    )
    assert [p["id"] for p in await _posts(sid, jetzt)] == [kennung]


async def test_telegram_unveraendert_am_halt(aktion, am_halt):
    sid, jetzt, _ = am_halt
    kennung, _ = await _beitrag(
        sid, aktion.convoy_id, aufnahme=jetzt - timedelta(hours=8),
        eingang=jetzt - _min(150), quelle="telegram",
    )
    assert [p["id"] for p in await _posts(sid, jetzt)] == [kennung]


# ── Was die Presse als frühesten Zeitpunkt liest ───────────────────────────


def test_regelzeit_foto_link():
    eingang = datetime(2026, 12, 27, 20, 0, tzinfo=timezone.utc)
    aufnahme = eingang - timedelta(hours=8)

    def regel(quelle, taken_at):
        return tg.regelzeit(
            PublicTrackerPost(quelle=quelle, taken_at=taken_at, created_at=eingang), 120
        )

    assert regel("foto_link", aufnahme) == eingang + _min(120)
    # Ginge die Uhr des Telefons vor, gilt die spätere der beiden Zeiten.
    assert regel("foto_link", eingang + _min(5)) == eingang + _min(125)
    assert regel("telegram", aufnahme) == aufnahme + _min(120)
