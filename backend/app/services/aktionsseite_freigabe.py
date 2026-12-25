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

from sqlalchemy import event, inspect, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.models.public_tracker import (
    PublicTracker,
    PublicTrackerFotoGeraet,
    PublicTrackerPost,
    PublicTrackerTelegram,
)
from app.services import aktionsseite_telegram as tg
from app.services.crypto import decrypt_secret


class _Leer:
    """Marke für „Feld nicht übergeben" — ``None`` ist bei Text und Termin ein Wert."""

    def __repr__(self) -> str:
        return "LEER"


LEER: Final = _Leer()


@dataclass(frozen=True)
class Pruefer:
    """Wer freigibt: ein angemeldeter Nutzer oder ein Presse-Link."""

    user_id: uuid.UUID | None = None
    presse_link_id: uuid.UUID | None = None  # ab Aufgabe 2 gesetzt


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

    Committet nicht — das tut der Aufrufer, danach schreibt er die Ereignisse."""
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
        post.reviewed_by_telegram_id = None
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
