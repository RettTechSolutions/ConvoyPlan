"""Freigabe von Beiträgen: Text ändern, terminieren, freigeben, ablehnen, zurückziehen.

Eine Stelle für alles, was ein Prüfer mit einem Beitrag tun darf — der Org-Admin
über ``PUT /org/aktionsseiten/{id}/beitraege/{id}`` und der Presse-Link ohne
Anmeldung. Die Regeln sind dieselben wie die Knöpfe in Telegram
(``aktionsseite_telegram.UEBERGAENGE``).
"""
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from fastapi import Request
from sqlalchemy import event, inspect, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.models.public_tracker import (
    PublicTracker,
    PublicTrackerFotoGeraet,
    PublicTrackerPost,
    PublicTrackerTelegram,
)
from app.models.user import User
from app.services import aktionsseite_telegram as tg
from app.services import audit
from app.services.crypto import decrypt_secret


class _Leer:
    """Marke für „Feld nicht übergeben" — ``None`` ist bei Text und Termin ein Wert."""

    def __repr__(self) -> str:
        return "LEER"


LEER: Final = _Leer()
AUDIT_GERAET_GESPERRT = "org.aktionsseite.foto_geraet_gesperrt"


@dataclass(frozen=True)
class Pruefer:
    """Wer freigibt: ein angemeldeter Nutzer, ein Presse-Link oder jemand in Telegram."""

    user_id: uuid.UUID | None = None
    presse_link_id: uuid.UUID | None = None
    telegram_id: int | None = None


class FreigabeFehler(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def aendern(
    post: PublicTrackerPost,
    seite: PublicTracker,
    *,
    aktion: str | None,
    text_public: str | None | _Leer,
    not_before: datetime | None | _Leer,
    wer: Pruefer,
    jetzt: datetime,
) -> list[tuple[str, dict]]:
    """Ändert ``post`` im Speicher und gibt die Audit-Ereignisse zurück.

    Committet nicht — das tut der Aufrufer, danach schreibt er die Ereignisse.
    Er lädt den Beitrag mit ``FOR UPDATE``: Sonst sehen Browser und Telegram im
    selben Moment beide „wartet“, und die zweite Entscheidung überschreibt die
    erste."""
    ereignisse: list[tuple[str, dict]] = []
    if not isinstance(text_public, _Leer):
        post.text_public = tg.kuerzen(text_public)
        post.text_edited_by_presse = True
        ereignisse.append((tg.AUDIT_TEXT, {}))
    if not isinstance(not_before, _Leer):
        if post.public_since is not None:
            raise FreigabeFehler(409, "Schon öffentlich — zurückziehen statt terminieren")
        termin = not_before
        if termin is not None:
            if termin.tzinfo is None:
                raise FreigabeFehler(422, "Zeitpunkt mit Zeitzone angeben")
            if termin > jetzt + tg.TERMIN_MAX:
                raise FreigabeFehler(422, "Höchstens sieben Tage voraus")
            if termin <= tg.regelzeit(post, seite.delay_minutes):
                termin = None  # früher als die Regeln heißt: die Regeln gelten
        post.not_before = termin
        ereignisse.append((tg.AUDIT_TERMIN, {"not_before": termin.isoformat() if termin else None}))
    if aktion is not None:
        erlaubt, ziel = tg.UEBERGAENGE[aktion]
        if post.status not in erlaubt:
            raise FreigabeFehler(409, "Schon erledigt")
        ereignisse.append((tg.AUDIT_BEITRAG[aktion], {"von": post.status}))
        post.status = ziel
        post.reviewed_by_user_id = wer.user_id
        post.reviewed_by_telegram_id = wer.telegram_id
        post.reviewed_by_presse_link_id = wer.presse_link_id
        post.reviewed_at = jetzt
        if ziel != "freigegeben":
            post.public_since = None
        elif post.foto_geraet is not None and post.foto_geraet.freigegeben_at is None:
            # Von diesem Gerät kam schon einmal etwas Brauchbares: Die engen
            # Grenzen für neue Geräte fallen weg (``aktionsseite_foto_link``).
            # Hier nur im Speicher; geschrieben wird in ``_geraet_bekannt``.
            set_committed_value(post.foto_geraet, "freigegeben_at", jetzt)
    return ereignisse


@event.listens_for(PublicTrackerPost, "after_update")
def _geraet_bekannt(mapper, connection, post: PublicTrackerPost) -> None:
    """Schreibt die erste Freigabe ans Gerät, in derselben Transaktion wie den
    Beitrag, aber **ohne je auf die Zeile zu warten**.

    Als gewöhnliche Änderung schriebe SQLAlchemy erst das Gerät, dann den
    Beitrag. Fällt der Konvoi im selben Moment aus der Seite, sperrt die
    Datenbank (CASCADE) erst die Beiträge, dann die Geräte: Deadlock. Die
    umgekehrte Reihenfolge hülfe nicht, denn beim Aufräumen alter Links sind es
    erst die Geräte. Hält gerade jemand das Gerät, wird es gelöscht, gesperrt
    oder ebenfalls freigegeben; schlimmstenfalls bleibt es bis zur nächsten
    Freigabe neu."""
    if post.foto_geraet_id is None or post.status != "freigegeben":
        return
    if not inspect(post).attrs.status.history.has_changes():
        return
    geraet = PublicTrackerFotoGeraet.__table__
    frei = (
        select(geraet.c.id)
        .where(geraet.c.id == post.foto_geraet_id, geraet.c.freigegeben_at.is_(None))
        .with_for_update(skip_locked=True, key_share=True)
    )
    connection.execute(
        update(geraet).where(geraet.c.id.in_(frei)).values(freigegeben_at=post.reviewed_at)
    )


async def gesperrt_laden(db: AsyncSession, post_id: uuid.UUID) -> PublicTrackerPost | None:
    """Der Beitrag, wie er jetzt ist, gesperrt bis zum Ende der Transaktion.

    Allein diese Zeile, sonst keine: Wer danach noch auf Seite, Link oder Gerät
    wartete, stünde quer zur Reihenfolge in ``aktionsseite_foto_link._sperren``."""
    return (
        await db.execute(
            select(PublicTrackerPost)
            .where(PublicTrackerPost.id == post_id)
            .with_for_update(of=PublicTrackerPost)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def ereignisse_vermerken(
    db: AsyncSession,
    request: Request | None,
    org_id: uuid.UUID,
    ereignisse: list[tuple[uuid.UUID, str, dict]],
    *,
    nutzer: User | None = None,
    zusatz: dict | None = None,
) -> None:
    """Je Beitrag ein Eintrag. Erst nach dem Commit der Änderung aufrufen."""
    # Vorab: Scheitert ein Eintrag, rollt er zurück, und ``nutzer`` ist nicht mehr lesbar.
    wer = {"actor_id": nutzer.id, "actor_email": nutzer.email} if nutzer else {}
    for beitrag_id, aktion, detail in ereignisse:
        await audit.record(
            db, aktion, request=request, org_id=org_id, **wer,
            target_type="aktionsseite_beitrag", target_id=str(beitrag_id),
            detail={**detail, **(zusatz or {})},
        )


async def geraet_sperren(
    db: AsyncSession,
    seite: PublicTracker,
    post: PublicTrackerPost,
    *,
    wer: Pruefer,
    jetzt: datetime,
    request: Request | None = None,
    nutzer: User | None = None,
    zusatz: dict | None = None,
) -> None:
    """Sperrt das Gerät dieses Beitrags samt Protokoll — für Org-Admin,
    Presse-Link und private Karte. Committet; ``aktionsseite_foto_link.Abgelehnt``,
    wenn es kein Gerät gibt."""
    # Erst hier: ``aktionsseite_foto_link`` baut auf diesem Modul auf.
    from app.services import aktionsseite_foto_link

    org_id, post_id = seite.organization_id, post.id
    neu, ereignisse = await aktionsseite_foto_link.geraet_sperren(db, post, seite, wer, jetzt)
    await db.commit()
    if neu:
        ereignisse = [(post_id, AUDIT_GERAET_GESPERRT, {}), *ereignisse]
    await ereignisse_vermerken(db, request, org_id, ereignisse, nutzer=nutzer, zusatz=zusatz)


async def nachziehen(
    db: AsyncSession, org_id: uuid.UUID, slug: str, post: PublicTrackerPost, jetzt: datetime
) -> None:
    """Die Karte in der Telegram-Gruppe zieht mit; die öffentliche Antwort wird
    vergessen, damit ein Zurückziehen sofort wirkt."""
    bot = await db.get(PublicTrackerTelegram, org_id)
    if bot is not None and bot.status != "ungueltig":
        await tg.karte_aktualisieren(db, tg.api_fuer(decrypt_secret(bot.bot_token_enc)), post, jetzt)
    # Erst hier, wie in aktionsseite_telegram: die Route-Module importieren ihrerseits Dienste.
    from app.api.routes.aktionsseite import _vergessen

    _vergessen(slug)
