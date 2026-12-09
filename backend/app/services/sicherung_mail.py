"""Mails der Sicherung an alle aktiven Superadmins.

Alles, was Daten aus dem Haus bringen kann, wartet 24 h und wird **vorher** allen
Superadmins gemailt (``pflicht=True``): Scheitert auch nur eine Mail, gibt es den Auftrag
nicht (``KeinMailversand``) — eine Bremse, von der niemand erfährt, bremst nicht.
Mitteilungen ohne Wartezeit (pausiert, entfernt, aktiv) gehen bestmöglich hinaus.
"""
from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.services import email as email_svc

logger = logging.getLogger(__name__)


class KeinMailversand(Exception):
    """Die Pflichtmail ging nicht an alle Superadmins."""


async def mailversand_moeglich(db: AsyncSession) -> bool:
    try:
        return await email_svc.is_smtp_configured(db)
    except Exception:  # noqa: BLE001 - Statusabfrage, kein 500
        logger.warning("SMTP-Einstellungen nicht lesbar", exc_info=True)
        return False


async def _empfaenger(db: AsyncSession) -> list[str]:
    result = await db.execute(
        select(User.email).where(User.is_superadmin.is_(True), User.is_active.is_(True))
    )
    return [e for e in result.scalars().all() if e]


async def an_alle(db: AsyncSession, betreff: str, html: str, *, pflicht: bool) -> int:
    """An jeden aktiven Superadmin mit Adresse; Zahl der zugestellten Mails."""
    if not await mailversand_moeglich(db):
        if pflicht:
            raise KeinMailversand("SMTP nicht eingerichtet")
        logger.info("Sicherungsmail übersprungen: kein SMTP eingerichtet")
        return 0
    empfaenger = await _empfaenger(db)
    if not empfaenger:
        if pflicht:
            raise KeinMailversand("kein Superadmin mit Adresse")
        logger.warning("Sicherungsmail: kein Superadmin mit Adresse")
        return 0
    gesendet = 0
    for adresse in empfaenger:
        try:
            await email_svc.send_update_notification(db, adresse, betreff, html)
        except email_svc.AdresseGesperrt as exc:
            logger.warning("Sicherungsmail an %s nicht gesendet: Adresse gesperrt (%s)", adresse, exc.status)
            if pflicht:
                raise KeinMailversand("Adresse gesperrt") from None
            continue
        except Exception as exc:  # noqa: BLE001 - SMTP, ValueError (kein Host), Netz
            logger.warning("Sicherungsmail an %s fehlgeschlagen: %s", adresse, type(exc).__name__)
            if pflicht:
                raise KeinMailversand(type(exc).__name__) from None
            continue
        gesendet += 1
    return gesendet
