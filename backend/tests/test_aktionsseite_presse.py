"""Aktionsseite: Presse-Links (Datenmodell).

Ein Link gehört zu genau einer Seite und fällt mit ihr; der Prüfer-Verweis am
Beitrag überlebt das Löschen des Links als NULL (der Beitrag bleibt).
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.database import AsyncSessionLocal
from app.models.public_tracker import (
    PublicTracker,
    PublicTrackerPost,
    PublicTrackerPresseLink,
)
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    h,
    reset_db_engine,
    seite_anlegen,
)


def _link(tracker_id: uuid.UUID, **kw) -> PublicTrackerPresseLink:
    werte = dict(
        tracker_id=tracker_id, name="Redaktion Nord", token_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        expires_at=datetime.now(timezone.utc) + timedelta(days=3),
    )
    werte.update(kw)
    return PublicTrackerPresseLink(**werte)


async def test_presse_link_entfaellt_mit_seite(client, aktion):
    seite = await seite_anlegen(client, aktion)
    tid = uuid.UUID(seite["id"])
    async with AsyncSessionLocal() as db:
        link = _link(tid)
        db.add(link)
        await db.commit()
        link_id = link.id
        assert link.emails == []
        await db.delete(await db.get(PublicTracker, tid))
        await db.commit()
    async with AsyncSessionLocal() as db:
        assert await db.get(PublicTrackerPresseLink, link_id) is None


async def test_pruefer_link_wird_null(client, aktion):
    seite = await seite_anlegen(client, aktion)
    tid = uuid.UUID(seite["id"])
    async with AsyncSessionLocal() as db:
        link = _link(tid)
        db.add(link)
        await db.flush()
        post = PublicTrackerPost(
            tracker_id=tid, convoy_id=aktion.convoy_id, public_id=uuid.uuid4().hex,
            taken_at=datetime.now(timezone.utc), status="freigegeben",
            reviewed_by_presse_link_id=link.id,
        )
        db.add(post)
        await db.commit()
        post_id, link_id = post.id, link.id
    async with AsyncSessionLocal() as db:
        await db.delete(await db.get(PublicTrackerPresseLink, link_id))
        await db.commit()
    async with AsyncSessionLocal() as db:
        post = (await db.execute(
            select(PublicTrackerPost).where(PublicTrackerPost.id == post_id)
        )).scalar_one()
        assert post.reviewed_by_presse_link_id is None


async def test_hoechstens_fuenf_adressen(client, aktion):
    seite = await seite_anlegen(client, aktion)
    tid = uuid.UUID(seite["id"])
    async with AsyncSessionLocal() as db:
        db.add(_link(tid, emails=[f"a{i}@test.invalid" for i in range(5)]))
        await db.commit()
    async with AsyncSessionLocal() as db:
        db.add(_link(tid, emails=[f"a{i}@test.invalid" for i in range(6)]))
        with pytest.raises(IntegrityError):
            await db.commit()
