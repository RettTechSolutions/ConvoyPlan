"""Aktionsseite: Datenmodell für WhatsApp (Spec Teil 2, „Daten“).

Prüft, was die Datenbank selbst zusagt: Absender fallen mit dem Konvoi, ein
Beitrag überlebt seinen Absender, eine Nummer gilt einmal je Organisation, ein
WhatsApp-Code braucht einen Konvoi.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.exc import IntegrityError

from app.database import AsyncSessionLocal
from app.models.public_tracker import (
    PublicTrackerCode,
    PublicTrackerConvoy,
    PublicTrackerPost,
    PublicTrackerWaAbsender,
)
from app.services import aktionsseite_beitrag as beitrag
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    h,
    reset_db_engine,
    seite_anlegen,
)


def _absender(aktion, seite_id, wa_hash="a" * 64) -> PublicTrackerWaAbsender:
    return PublicTrackerWaAbsender(
        organization_id=aktion.org_id, tracker_id=uuid.UUID(seite_id),
        convoy_id=aktion.convoy_id, wa_hash=wa_hash, wa_enc="verschluesselt",
        profil_name="Jonas",
    )


async def _mit_beitrag(aktion, seite_id):
    async with AsyncSessionLocal() as db:
        ab = _absender(aktion, seite_id)
        db.add(ab)
        await db.flush()
        post = beitrag.neuer_beitrag(
            tracker_id=uuid.UUID(seite_id), convoy_id=aktion.convoy_id, quelle="whatsapp",
            taken_at=datetime.now(timezone.utc), text_="Hallo", sender_name="Jonas",
            wa_message_id="wamid.X1", sender_wa_id=ab.id,
        )
        db.add(post)
        await db.commit()
        return ab.id, post.id


async def test_absender_faellt_mit_konvoi(client, aktion):
    seite = await seite_anlegen(client, aktion)
    ab_id, _ = await _mit_beitrag(aktion, seite["id"])
    async with AsyncSessionLocal() as db:
        zeile = await db.get(PublicTrackerConvoy, (uuid.UUID(seite["id"]), aktion.convoy_id))
        await db.delete(zeile)
        await db.commit()
    async with AsyncSessionLocal() as db:
        assert await db.get(PublicTrackerWaAbsender, ab_id) is None


async def test_beitrag_bleibt_ohne_absender(client, aktion):
    seite = await seite_anlegen(client, aktion)
    ab_id, post_id = await _mit_beitrag(aktion, seite["id"])
    async with AsyncSessionLocal() as db:
        await db.delete(await db.get(PublicTrackerWaAbsender, ab_id))
        await db.commit()
    async with AsyncSessionLocal() as db:
        post = await db.get(PublicTrackerPost, post_id)
        assert post is not None
        assert post.sender_wa_id is None
        assert post.wa_message_id == "wamid.X1"


async def test_nummer_einmal_je_org(client, aktion):
    seite = await seite_anlegen(client, aktion)
    async with AsyncSessionLocal() as db:
        db.add(_absender(aktion, seite["id"]))
        await db.commit()
    async with AsyncSessionLocal() as db:
        db.add(_absender(aktion, seite["id"]))
        with pytest.raises(IntegrityError):
            await db.commit()


async def test_wa_message_id_nur_einmal(client, aktion):
    seite = await seite_anlegen(client, aktion)
    await _mit_beitrag(aktion, seite["id"])
    async with AsyncSessionLocal() as db:
        db.add(beitrag.neuer_beitrag(
            tracker_id=uuid.UUID(seite["id"]), convoy_id=aktion.convoy_id, quelle="whatsapp",
            taken_at=datetime.now(timezone.utc), text_=None, sender_name=None,
            wa_message_id="wamid.X1",
        ))
        with pytest.raises(IntegrityError):
            await db.commit()


async def test_quelle_nur_bekannte(client, aktion):
    seite = await seite_anlegen(client, aktion)
    async with AsyncSessionLocal() as db:
        db.add(beitrag.neuer_beitrag(
            tracker_id=uuid.UUID(seite["id"]), convoy_id=aktion.convoy_id, quelle="signal",
            taken_at=datetime.now(timezone.utc), text_=None, sender_name=None,
        ))
        with pytest.raises(IntegrityError):
            await db.commit()


@pytest.mark.parametrize("art,mit_konvoi,geht", [
    ("whatsapp", True, True),
    ("whatsapp", False, False),
    ("verbinden", False, False),
    ("presse", True, False),
    ("presse", False, True),
])
async def test_whatsapp_code_braucht_konvoi(client, aktion, art, mit_konvoi, geht):
    seite = await seite_anlegen(client, aktion)
    async with AsyncSessionLocal() as db:
        db.add(PublicTrackerCode(
            code_hash=uuid.uuid4().hex + uuid.uuid4().hex, tracker_id=uuid.UUID(seite["id"]),
            convoy_id=aktion.convoy_id if mit_konvoi else None, art=art,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        ))
        if geht:
            await db.commit()
        else:
            with pytest.raises(IntegrityError):
                await db.commit()
