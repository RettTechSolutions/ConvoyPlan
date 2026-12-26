"""Aktionsseite: was die Datenbank für den Foto-Link zusagt.

Links hängen am Konvoi einer Seite und fallen mit ihm, die Geräte mit dem
Link. Der Beitrag überlebt das Löschen seines Links — was veröffentlicht ist,
verschwindet nicht, weil jemand einen Link aufräumt. Und eine wiederholte
Sendung (gleiche ``upload_id``) ergibt keinen zweiten Beitrag.
"""
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.database import AsyncSessionLocal
from app.models.public_tracker import (
    PublicTrackerFotoGeraet,
    PublicTrackerFotoLink,
    PublicTrackerPost,
)
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    h,
    reset_db_engine,
    seite_anlegen,
)

JETZT = datetime.now(timezone.utc)


async def _seite(client, aktion) -> uuid.UUID:
    return uuid.UUID((await seite_anlegen(client, aktion))["id"])


def _link(tracker_id, convoy_id) -> PublicTrackerFotoLink:
    return PublicTrackerFotoLink(
        tracker_id=tracker_id, convoy_id=convoy_id, name="Fahrer Spitze",
        token_hash=secrets.token_hex(32), expires_at=JETZT + timedelta(days=3),
    )


def _beitrag(tracker_id, convoy_id, **kw) -> PublicTrackerPost:
    return PublicTrackerPost(
        public_id=secrets.token_urlsafe(16), tracker_id=tracker_id, convoy_id=convoy_id,
        taken_at=JETZT, **kw,
    )


async def _speichern(*zeilen) -> None:
    async with AsyncSessionLocal() as db:
        db.add_all(zeilen)
        await db.commit()


async def _scheitert(*zeilen) -> None:
    with pytest.raises(IntegrityError):
        await _speichern(*zeilen)


async def _link_mit_geraet(tracker_id, convoy_id) -> tuple[uuid.UUID, uuid.UUID]:
    async with AsyncSessionLocal() as db:
        link = _link(tracker_id, convoy_id)
        db.add(link)
        await db.flush()
        geraet = PublicTrackerFotoGeraet(link_id=link.id, kennung_hash=secrets.token_hex(32))
        db.add(geraet)
        await db.commit()
        return link.id, geraet.id


async def test_quelle_foto_link_erlaubt_unbekannte_nicht(client, aktion):
    sid = await _seite(client, aktion)
    await _speichern(_beitrag(sid, aktion.convoy_id, quelle="foto_link"))
    await _scheitert(_beitrag(sid, aktion.convoy_id, quelle="sms"))


async def test_ort_quelle_nur_bekannte_werte(client, aktion):
    sid = await _seite(client, aktion)
    for wert in ("gps", "aufnahme", "eingang", "hand", None):
        await _speichern(_beitrag(sid, aktion.convoy_id, ort_quelle=wert))
    await _scheitert(_beitrag(sid, aktion.convoy_id, ort_quelle="exif"))


async def test_gleiche_upload_id_je_link_nur_einmal(client, aktion):
    sid = await _seite(client, aktion)
    erster, _ = await _link_mit_geraet(sid, aktion.convoy_id)
    zweiter, _ = await _link_mit_geraet(sid, aktion.convoy_id)
    upload = uuid.uuid4()

    def neu(link_id):
        return _beitrag(
            sid, aktion.convoy_id, quelle="foto_link", foto_link_id=link_id, upload_id=upload
        )

    await _speichern(neu(erster))
    await _scheitert(neu(erster))
    await _speichern(neu(zweiter))


async def test_konvoi_aus_der_seite_nimmt_links_mit(client, aktion):
    sid = await _seite(client, aktion)
    link_id, geraet_id = await _link_mit_geraet(sid, aktion.convoy_id)

    r = await client.put(
        f"/api/org/aktionsseiten/{sid}",
        json={
            "title": "Weihnachtskonvois 2026", "theme": "weihnachten",
            "delay_minutes": 120, "convoys": [],
        },
        headers=h(aktion.admin),
    )
    assert r.status_code == 200, r.text

    async with AsyncSessionLocal() as db:
        for modell, kennung in (
            (PublicTrackerFotoLink, link_id), (PublicTrackerFotoGeraet, geraet_id),
        ):
            anzahl = await db.execute(
                select(func.count()).select_from(modell).where(modell.id == kennung)
            )
            assert anzahl.scalar_one() == 0


async def test_link_geloescht_beitrag_bleibt(client, aktion):
    sid = await _seite(client, aktion)
    link_id, geraet_id = await _link_mit_geraet(sid, aktion.convoy_id)
    post = _beitrag(
        sid, aktion.convoy_id, quelle="foto_link",
        foto_link_id=link_id, foto_geraet_id=geraet_id, upload_id=uuid.uuid4(),
    )
    async with AsyncSessionLocal() as db:
        db.add(post)
        await db.commit()
        post_id = post.id
    async with AsyncSessionLocal() as db:
        # Das Gerät kommt ohne eigenes Nachladen mit — Listen zeigen es je Beitrag.
        assert (await db.get(PublicTrackerPost, post_id)).foto_geraet.id == geraet_id

    async with AsyncSessionLocal() as db:
        await db.delete(await db.get(PublicTrackerFotoLink, link_id))
        await db.commit()

    async with AsyncSessionLocal() as db:
        bleibt = await db.get(PublicTrackerPost, post_id)
        assert bleibt is not None
        assert bleibt.foto_link_id is None
        assert bleibt.foto_geraet_id is None
        assert bleibt.foto_geraet is None
