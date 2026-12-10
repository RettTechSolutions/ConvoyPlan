"""Presse-Links der Aktionsseiten: Freigabe ohne Konto.

Spec: docs/superpowers/specs/2026-12-10-presse-link-und-whatsapp-design.md,
Teil 1 „Regeln“. Das Token steht nur als SHA-256 in der Datenbank. Geprüft wird
bei jedem Aufruf (``gueltig``), nicht beim Laden der Seite. Eine abgeschaltete
oder abgelaufene Seite macht den Link **nicht** ungültig — die Presse soll nach
der Aktion noch zurückziehen können.
"""
import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.public_tracker import PublicTracker, PublicTrackerPresseLink
from app.services import org_module

# Ohne ``valid_until`` an der Seite gilt ein Link höchstens so lange.
PRESSE_LINK_OHNE_ENDE = timedelta(days=90)
# Mit ``valid_until``: so lange danach noch, damit die Presse zurückziehen kann.
PRESSE_LINK_NACHLAUF = timedelta(days=7)


def hoechster_ablauf(seite: PublicTracker, jetzt: datetime) -> datetime:
    if seite.valid_until is not None:
        return seite.valid_until + PRESSE_LINK_NACHLAUF
    return jetzt + PRESSE_LINK_OHNE_ENDE


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def anlegen(
    db: AsyncSession,
    seite: PublicTracker,
    *,
    name: str,
    expires_at: datetime | None,
    emails: list[str],
    von: uuid.UUID | None,
    jetzt: datetime,
) -> tuple[PublicTrackerPresseLink, str]:
    """Legt den Link an (ohne Commit). Ein späterer Ablauf als erlaubt wird
    gekappt, kein Ablauf heißt: so lange wie erlaubt."""
    grenze = hoechster_ablauf(seite, jetzt)
    ablauf = grenze if expires_at is None else min(expires_at, grenze)
    token = secrets.token_urlsafe(32)
    zeile = PublicTrackerPresseLink(
        tracker_id=seite.id,
        name=name,
        token_hash=token_hash(token),
        expires_at=ablauf,
        emails=list(emails),
        created_by_id=von,
    )
    db.add(zeile)
    await db.flush()
    return zeile, token


async def gueltig(
    db: AsyncSession, token: str, jetzt: datetime
) -> tuple[PublicTrackerPresseLink, PublicTracker] | None:
    """Link und Seite, wenn der Link jetzt wirkt — sonst None."""
    if not token:
        return None
    gesucht = token_hash(token)
    zeile = (
        await db.execute(
            select(PublicTrackerPresseLink).where(PublicTrackerPresseLink.token_hash == gesucht)
        )
    ).scalar_one_or_none()
    if zeile is None or not hmac.compare_digest(zeile.token_hash, gesucht):
        return None
    if zeile.revoked_at is not None or zeile.expires_at <= jetzt:
        return None
    seite = await db.get(PublicTracker, zeile.tracker_id)
    if seite is None:
        return None
    if not await org_module.freigegeben(db, seite.organization_id, org_module.AKTIONSSEITEN):
        return None
    return zeile, seite
