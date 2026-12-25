"""Presse-Links der Aktionsseiten: Freigabe ohne Konto.

Spec: docs/superpowers/specs/2026-12-10-presse-link-und-whatsapp-design.md,
Teil 1 „Regeln“. Das Token steht nur als SHA-256 in der Datenbank. Geprüft wird
bei jedem Aufruf (``gueltig``), nicht beim Laden der Seite. Eine abgeschaltete
oder abgelaufene Seite macht den Link **nicht** ungültig — die Presse soll nach
der Aktion noch zurückziehen können.
"""
import asyncio
import hashlib
import hmac
import html
import logging
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, or_, select, text, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal, engine
from app.models.public_tracker import (
    PublicTracker,
    PublicTrackerConvoy,
    PublicTrackerPost,
    PublicTrackerPresseLink,
)
from app.services import org_module

logger = logging.getLogger(__name__)

# Ohne ``valid_until`` an der Seite gilt ein Link höchstens so lange.
PRESSE_LINK_OHNE_ENDE = timedelta(days=90)
# Mit ``valid_until``: so lange danach noch, damit die Presse zurückziehen kann.
PRESSE_LINK_GILT_NACH_SEITENENDE = timedelta(days=7)
# Höchstens eine Hinweis-Mail je Link in dieser Zeit (gebündelt).
PRESSE_HINWEIS_PAUSE = timedelta(minutes=15)
# Bei ``foto_link`` ist ``created_at`` der Eingang, gestempelt vor der
# Bildverarbeitung; sichtbar wird der Beitrag erst mit dem Commit. Ein Hinweis
# dazwischen hielte ihn sonst für alt und kündigte ihn nie an. Eine Grenze, keine
# Garantie: Dauert die Verarbeitung länger, bleibt der Hinweis aus, der Beitrag
# steht trotzdem in der Liste. Muss kürzer als die Pause bleiben, sonst
# wiederholte sich der Hinweis endlos.
FOTO_LINK_HINWEIS_MARGE = timedelta(minutes=2)


def neu_seit(seit: datetime):
    """SQL-Bedingung „seit dem letzten Hinweis neu“ — eine Regel für E-Mail und Telegram."""
    return or_(
        PublicTrackerPost.created_at > seit,
        and_(
            PublicTrackerPost.quelle == "foto_link",
            PublicTrackerPost.created_at > seit - FOTO_LINK_HINWEIS_MARGE,
        ),
    )


def hoechster_ablauf(seite: PublicTracker, jetzt: datetime) -> datetime:
    if seite.valid_until is not None:
        return seite.valid_until + PRESSE_LINK_GILT_NACH_SEITENENDE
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
    seite = await _wirksam(db, zeile, jetzt)
    return None if seite is None else (zeile, seite)


async def _wirksam(
    db: AsyncSession, zeile: PublicTrackerPresseLink, jetzt: datetime
) -> PublicTracker | None:
    """Die Seite, wenn der Link jetzt wirkt: nicht gesperrt, nicht abgelaufen,
    Seite da, Modul frei. Eine Regel für Aufruf (``gueltig``) und Hinweis-Mail."""
    if zeile.revoked_at is not None or zeile.expires_at <= jetzt:
        return None
    seite = await db.get(PublicTracker, zeile.tracker_id)
    if seite is None:
        return None
    if not await org_module.freigegeben(db, seite.organization_id, org_module.AKTIONSSEITEN):
        return None
    return seite


# ── E-Mail-Hinweis ───────────────────────────────────────────────────────────

_STEUER = re.compile(r"[\x00-\x1f\x7f]+")


def hinweis_mail(seite: PublicTracker, wartend: dict[str, int]) -> tuple[str, str]:
    """(Betreff, HTML). Nur Titel und Zahlen je Konvoi — kein Link, kein Token,
    kein Text, kein Absender."""
    n = sum(wartend.values())
    titel = _STEUER.sub(" ", seite.title)
    if n == 1:
        betreff = f"„1 Beitrag wartet auf Freigabe – {titel}“"
        freigeben = "ihn"
    else:
        betreff = f"„{n} Beiträge warten auf Freigabe – {titel}“"
        freigeben = "sie"
    zeilen = "".join(f"<li>{html.escape(name)}: {zahl}</li>" for name, zahl in wartend.items())
    body = (
        f"<p>{html.escape(seite.title)}</p><ul>{zeilen}</ul>"
        f"<p>Öffne deinen Presse-Link (Lesezeichen oder QR-Code), um {freigeben} freizugeben. "
        "Abbestellen: beim Org-Admin melden.</p>"
    )
    return betreff, body


async def _wartende_je_konvoi(
    db: AsyncSession, seite: PublicTracker, seit: datetime | None
) -> dict[str, int] | None:
    """Wartende Beiträge je Konvoi (öffentlicher Name) — nur, wenn mindestens
    einer davon neu ist (``neu_seit``); sonst None."""
    zeilen = (
        await db.execute(
            select(
                PublicTrackerPost.convoy_id,
                (true() if seit is None else neu_seit(seit)).label("neu"),
            ).where(
                PublicTrackerPost.tracker_id == seite.id, PublicTrackerPost.status == "wartet"
            )
        )
    ).all()
    if not any(z.neu for z in zeilen):
        return None
    namen = {
        k.convoy_id: k.display_name
        for k in (
            await db.execute(
                select(PublicTrackerConvoy)
                .where(PublicTrackerConvoy.tracker_id == seite.id)
                .order_by(PublicTrackerConvoy.position)
            )
        ).scalars()
    }
    zahlen: dict[str, int] = {}
    for name in namen.values():
        zahlen[name] = 0
    for z in zeilen:
        name = namen.get(z.convoy_id)
        if name is not None:
            zahlen[name] += 1
    zahlen = {k: v for k, v in zahlen.items() if v}
    return zahlen or None


async def hinweise_senden(jetzt: datetime | None = None) -> int:
    """Mailt jedem wirksamen Link mit Adressen, dass Beiträge warten — höchstens
    einmal je ``PRESSE_HINWEIS_PAUSE`` und nur, wenn seit der letzten Mail
    etwas Neues wartet. Gibt die Zahl verschickter Mails zurück."""
    from app.services import email as email_svc

    jetzt = jetzt or datetime.now(timezone.utc)
    verschickt = 0
    async with AsyncSessionLocal() as db:
        links = (
            await db.execute(
                select(PublicTrackerPresseLink).where(
                    PublicTrackerPresseLink.revoked_at.is_(None),
                    PublicTrackerPresseLink.expires_at > jetzt,
                    PublicTrackerPresseLink.emails != [],
                    (PublicTrackerPresseLink.hinweis_at.is_(None))
                    | (PublicTrackerPresseLink.hinweis_at <= jetzt - PRESSE_HINWEIS_PAUSE),
                )
            )
        ).scalars().all()
        for link in links:
            seite = await _wirksam(db, link, jetzt)
            if seite is None:
                continue
            wartend = await _wartende_je_konvoi(db, seite, link.hinweis_at)
            if wartend is None:
                continue
            betreff, body = hinweis_mail(seite, wartend)
            geschickt = 0
            gescheitert = 0
            for adresse in link.emails:
                try:
                    await email_svc._send_html_email(db, adresse, betreff, body)
                    geschickt += 1
                except email_svc.AdresseGesperrt:
                    continue
                except Exception as e:
                    gescheitert += 1
                    # Ohne Adresse: das Log soll keine Presse-Adressen sammeln.
                    logger.warning(
                        "Presse-Hinweis für Link %s: Versand gescheitert (%s)", link.id, type(e).__name__
                    )
            if geschickt:
                link.hinweis_at = jetzt
                await db.commit()
                verschickt += geschickt
            elif gescheitert == 0:
                # Alle Adressen gesperrt: nicht jede Runde neu versuchen.
                link.hinweis_at = jetzt
                await db.commit()
    return verschickt


def _hinweis_sperrschluessel() -> int:
    return int.from_bytes(hashlib.sha256(b"presse-hinweis").digest()[:8], "big", signed=True)


async def presse_hinweis_schleife(intervall: float = 60.0) -> None:
    """Prüft jede Minute, ob Presse-Links einen Hinweis brauchen — im Cluster
    nur auf einem Knoten (``pg_try_advisory_lock``, ein Schlüssel für alles).
    Ein Knoten ohne Sperre fragt jede Runde neu, falls der andere ausfällt.
    Ein Datenbankfehler beendet die Schleife nicht; Abbruch (CancelledError)
    geht durch."""
    schluessel = _hinweis_sperrschluessel()
    while True:
        try:
            async with engine.connect() as conn:
                if await conn.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": schluessel}):
                    try:
                        while True:
                            try:
                                await hinweise_senden()
                            except Exception:
                                logger.exception("Presse-Hinweis: Durchgang gescheitert")
                            await asyncio.sleep(intervall)
                    finally:
                        await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": schluessel})
        except Exception:
            logger.exception("Presse-Hinweis: Sperre oder Verbindung gescheitert")
        await asyncio.sleep(intervall)
