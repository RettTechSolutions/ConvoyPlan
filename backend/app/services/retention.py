"""Automatic data-retention purges (ISO 27001 A.8.15 / DSGVO Art. 5(1)(e)).

Pure, side-effect-light functions plus a `run_all` orchestrator. Triggered by
the `retention` cron container via `python -m app.jobs.retention`.
"""

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_ as sa_and, delete, exists, func, or_ as sa_or, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.audit_log import AuditLog
from app.models.oauth_client import OAuthClient
from app.models.oauth_code import OAuthCode
from app.models.oauth_refresh_token import OAuthRefreshToken
from app.models.convoy import Convoy
from app.models.fahrtaufzeichnung import FahrtPlan, FahrtPunkt
from app.models.verbindungsprotokoll import VerbindungsEreignis
from app.models.organization import Organization
from app.models.public_tracker import PublicTrackerCode, PublicTrackerPost, VehiclePositionTrail
from app.models.share_link import ConvoyShareLink
from app.models.user import User
from app.models.vehicle_position import VehiclePosition
from app.models.demo_lead import DemoLead
from app.services import aktionsseite_presse_karte
from app.services import audit
from app.services import demo as demo_svc
from app.services import email as email_svc
from app.services import bounces
from app.services import datenbezug
from app.services import email_plausibel

logger = logging.getLogger(__name__)


def _cutoff(*, hours: int = 0, days: int = 0) -> datetime:
    return datetime.now(timezone.utc) - timedelta(hours=hours, days=days)


async def purge_stale_positions(db: AsyncSession, max_age_hours: int) -> int:
    """Delete live positions older than the retention window."""
    result = await db.execute(
        delete(VehiclePosition).where(VehiclePosition.recorded_at < _cutoff(hours=max_age_hours))
    )
    return result.rowcount or 0


async def purge_old_position_trail(db: AsyncSession, max_age_days: int) -> int:
    """Positionsverlauf der Aktionsseiten nach Ablauf der Aufbewahrung löschen."""
    result = await db.execute(
        delete(VehiclePositionTrail).where(
            VehiclePositionTrail.recorded_at < _cutoff(days=max_age_days)
        )
    )
    return result.rowcount or 0


async def purge_fahrten(db: AsyncSession) -> int:
    """Fahrtaufzeichnungen löschen, deren letzter Punkt älter ist als die Frist der
    Organisation (``fahrt_aufbewahrung_tage``). Gezählt ab dem letzten Punkt des
    Konvois, nicht je Punkt: eine laufende Fahrt wird nie angeschnitten. Punkte und
    Pläne gehen zusammen; liefert die Zahl gelöschter Punkte."""
    jetzt = datetime.now(timezone.utc)
    letzter = (
        select(
            FahrtPunkt.convoy_id.label("convoy_id"),
            func.max(FahrtPunkt.recorded_at).label("letzter"),
        )
        .group_by(FahrtPunkt.convoy_id)
        .subquery()
    )
    faellig = (
        select(letzter.c.convoy_id)
        .join(Convoy, Convoy.id == letzter.c.convoy_id)
        .join(Organization, Organization.id == Convoy.organization_id)
        .where(
            letzter.c.letzter
            < jetzt - Organization.fahrt_aufbewahrung_tage * func.make_interval(0, 0, 0, 1)
        )
    )
    # Plan ohne Punkte (Konvoi nie gefahren) bleibt bis zum Löschen des Konvois.
    await db.execute(delete(FahrtPlan).where(FahrtPlan.convoy_id.in_(faellig)))
    result = await db.execute(delete(FahrtPunkt).where(FahrtPunkt.convoy_id.in_(faellig)))
    return result.rowcount or 0


async def purge_verbindungen(db: AsyncSession, max_age_days: int) -> int:
    """Verbindungsprotokoll nach Ablauf der Frist löschen."""
    result = await db.execute(
        delete(VerbindungsEreignis).where(VerbindungsEreignis.zeit < _cutoff(days=max_age_days))
    )
    return result.rowcount or 0


# Beiträge der Aktionsseite, die niemand mehr braucht: abgelehnte und
# zurückgezogene nach einer Woche, nie bearbeitete nach einem Monat.
BEITRAG_ABGELEHNT_TAGE = 7
BEITRAG_WARTEND_TAGE = 30


async def purge_old_beitraege(db: AsyncSession, max_age_days: int) -> int:
    """Beiträge der Aktionsseiten löschen; Bilder und ihre Bytes fallen per
    Fremdschlüssel mit.

    Freigegebene so lange wie der Positionsverlauf, nach dem sie platziert
    werden: ohne Verlauf wüsste niemand mehr, wo sie hingehören. Ausgenommen sind
    die der Bilanz (``in_bilanz``, ihr Ort ist gespeichert) — solange sie
    freigegeben sind; zurückgezogen gehen sie wie alle anderen."""
    result = await db.execute(
        delete(PublicTrackerPost).where(
            sa_or(
                sa_and(
                    PublicTrackerPost.taken_at < _cutoff(days=max_age_days),
                    sa_or(
                        PublicTrackerPost.in_bilanz.is_(False),
                        PublicTrackerPost.status != "freigegeben",
                    ),
                ),
                sa_and(
                    PublicTrackerPost.status.in_(("abgelehnt", "zurueckgezogen")),
                    PublicTrackerPost.updated_at < _cutoff(days=BEITRAG_ABGELEHNT_TAGE),
                ),
                sa_and(
                    PublicTrackerPost.status == "wartet",
                    PublicTrackerPost.created_at < _cutoff(days=BEITRAG_WARTEND_TAGE),
                ),
            )
        )
    )
    return result.rowcount or 0


async def purge_expired_beitrag_codes(db: AsyncSession) -> int:
    """Abgelaufene Codes zum Verbinden einer Gruppe und für die Presse."""
    result = await db.execute(
        delete(PublicTrackerCode).where(PublicTrackerCode.expires_at < _cutoff())
    )
    return result.rowcount or 0


async def purge_old_audit_logs(db: AsyncSession, max_age_days: int) -> int:
    """Delete audit-log entries older than the retention window."""
    result = await db.execute(
        delete(AuditLog).where(AuditLog.created_at < _cutoff(days=max_age_days))
    )
    return result.rowcount or 0


async def purge_expired_share_links(db: AsyncSession, grace_days: int) -> int:
    """Delete revoked share links past the grace period."""
    result = await db.execute(
        delete(ConvoyShareLink).where(
            ConvoyShareLink.revoked.is_(True),
            ConvoyShareLink.created_at < _cutoff(days=grace_days),
        )
    )
    return result.rowcount or 0


async def purge_expired_oauth_codes(db: AsyncSession) -> int:
    """Autorisierungscodes aufräumen, sobald sie abgelaufen sind.

    Kein Karenzfenster: ein abgelaufener Code ist wertlos, und ein bereits
    eingelöster ist es erst recht. Der Replay-Schutz leidet nicht darunter —
    er greift über die Lebensdauer des Codes (Minuten), nicht über die Zeile."""
    result = await db.execute(delete(OAuthCode).where(OAuthCode.expires_at < _cutoff()))
    return result.rowcount or 0


async def purge_expired_oauth_refresh_tokens(db: AsyncSession, grace_days: int) -> int:
    """Abgelaufene, rotierte und widerrufene Refresh-Tokens aufräumen.

    Rotierte und widerrufene Zeilen bleiben die Karenzzeit stehen, damit die
    Wiederverwendungserkennung ein gestohlenes Token in dieser Spanne noch als
    solches erkennt statt es nur als unbekannt abzulehnen. Abgelaufene Tokens
    brauchen diese Schonfrist nicht: sie werden ohnehin abgewiesen."""
    result = await db.execute(
        delete(OAuthRefreshToken).where(
            sa_or(
                OAuthRefreshToken.expires_at < _cutoff(),
                sa_and(
                    OAuthRefreshToken.rotated_at.is_not(None),
                    OAuthRefreshToken.rotated_at < _cutoff(days=grace_days),
                ),
                sa_and(
                    OAuthRefreshToken.revoked.is_(True),
                    OAuthRefreshToken.created_at < _cutoff(days=grace_days),
                ),
            )
        )
    )
    return result.rowcount or 0


# Karenz für das Aufräumen von Hand im Adminportal. Zwischen der
# Registrierung und der Zustimmung steht die Anmeldung des Benutzers — in
# dieser Spanne trägt die Zeile weder Token noch Code und sähe wie Müll aus.
# Eine Stunde ist großzügig für einen Anmeldevorgang und kurz genug, dass der
# Knopf sich nicht wirkungslos anfühlt.
ORPHAN_CLIENT_MANUAL_GRACE_HOURS = 1


def orphan_client_filter(cutoff: datetime):
    """Was als „verwaiste Registrierung" zählt.

    Drei Bedingungen, jede davon nötig:

    * **Kein Refresh-Token mehr** — auch kein rotiertes oder widerrufenes. Die
      stehen absichtlich ihre Karenzzeit lang herum, damit die
      Wiederverwendungserkennung greift; ein Löschen des Clients nähme sie per
      ``ON DELETE CASCADE`` mit und entwertete genau diesen Schutz.
    * **Kein Autorisierungscode mehr** — sonst träfe es einen Fluss, der
      gerade zwischen Zustimmung und Token-Tausch steht.
    * **Alt genug** — gerechnet ab dem letzten Lebenszeichen
      (``last_used_at``, ersatzweise ``created_at``).

    Die Sperre (``revoked``) steht bewusst *nicht* darin: sie ist kein
    eigenes Kriterium. Ein gesperrter Client mit lebenden Tokens bleibt
    stehen, ein unbenutzter ohne Tokens geht — in beide Richtungen
    entscheidet, ob an der Zeile noch etwas hängt.
    """
    from app.services.app_client import CLIENT_ID as APP_CLIENT_ID

    return sa_and(
        # Der App-Client ist keine Registrierung, sondern steht im Code; seine
        # Zeile trägt nur die Fremdschlüssel und wird nie aufgeräumt.
        OAuthClient.client_id != APP_CLIENT_ID,
        ~exists().where(OAuthRefreshToken.client_id == OAuthClient.client_id),
        ~exists().where(OAuthCode.client_id == OAuthClient.client_id),
        func.coalesce(OAuthClient.last_used_at, OAuthClient.created_at) < cutoff,
    )


async def purge_orphaned_oauth_clients(db: AsyncSession, cutoff: datetime) -> int:
    """Client-Registrierungen löschen, an denen nichts mehr hängt.

    Bei Selbstregistrierung (RFC 7591) legt jeder Verbindungsversuch eine
    Zeile an — auch der abgebrochene, und ein Programm, das sich bei jedem
    Anlauf neu registriert, legt deren viele an. Ohne dieses Aufräumen wächst
    die Liste im Portal unbegrenzt und die wenigen Registrierungen, die
    wirklich etwas tragen, gehen darin unter.

    Läuft im Durchgang **nach** den Tokens und Codes: was dort gerade
    weggeräumt wurde, fällt so im selben Lauf mit, statt einen Durchgang
    länger liegenzubleiben."""
    result = await db.execute(delete(OAuthClient).where(orphan_client_filter(cutoff)))
    return result.rowcount or 0


async def purge_demo_sessions(db: AsyncSession, max_age_hours: int, karten: list | None = None) -> int:
    """Delete ephemeral demo orgs and their owners that have expired.

    A session expires at demo_expires_at (settable/extendable by the superadmin);
    legacy rows without that column value fall back to created_at + TTL.

    Order matters: org before its owner_user (FK with NO ACTION). Convoys go
    with the org by FK cascade (migration 0050); they are still deleted
    explicitly first so the purge does not depend on the schema version.

    ``karten`` sammelt ein, was der Aufrufer nach seinem Commit an
    ``aktionsseite_presse_karte.nach_dem_loeschen`` gibt."""
    from sqlalchemy import or_, select as _select
    from app.models.convoy import Convoy

    now = datetime.now(timezone.utc)
    cutoff = _cutoff(hours=max_age_hours)
    rows = (await db.execute(
        _select(Organization.id, Organization.owner_id)
        .where(
            Organization.is_demo.is_(True),
            or_(
                Organization.demo_expires_at < now,
                Organization.demo_expires_at.is_(None) & (Organization.created_at < cutoff),
            ),
        )
    )).all()
    if not rows:
        return 0

    org_ids = [r.id for r in rows]
    user_ids = [r.owner_id for r in rows]

    abgeloest = await aktionsseite_presse_karte.vor_dem_loeschen(db, org_ids)
    if karten is not None:
        karten += abgeloest
    # The FK cascades since 0050; deleting explicitly keeps the order obvious.
    await db.execute(delete(Convoy).where(Convoy.organization_id.in_(org_ids)))
    # Deleting the org cascades UserOrganization memberships.
    await db.execute(delete(Organization).where(Organization.id.in_(org_ids)))
    # Deleting the user cascades their vehicles and any remaining memberships.
    await db.execute(delete(User).where(User.id.in_(user_ids)))

    return len(org_ids)


async def purge_old_demo_leads(db: AsyncSession, max_age_days: int) -> int:
    """Delete demo contact details past the retention window."""
    return await demo_svc.purge_old_leads(db, max_age_days)


def _unsubscribe_url(lead: DemoLead) -> str:
    base = settings.app_base_url.rstrip("/")
    return f"{base}/demo/abmelden?token={lead.unsubscribe_token}"


async def send_due_demo_followups(db: AsyncSession, *, limit: int = 50) -> int:
    """Die Nachfrage-Mail an alle verschicken, deren Demo-Sitzung abgelaufen ist.

    Läuft im selben Durchgang wie die Aufräumarbeiten und *vor* dem Löschen der
    Sitzungen — den Zeitpunkt trägt aber die Kontaktzeile selbst
    (`session_expires_at`), die Reihenfolge ist also nur eine Frage des
    frühesten Versands, keine Bedingung.

    Ein Fehlschlag beim einzelnen Empfänger wird gezählt und vermerkt, bricht
    den Durchgang aber nicht ab; nach MAX_FOLLOWUP_ATTEMPTS Versuchen ruht die
    Adresse. Gibt die Zahl der tatsächlich versandten Mails zurück.
    """
    if not await demo_svc.is_demo_followup_enabled(db):
        return 0
    if not await email_svc.is_smtp_configured(db):
        # Ohne SMTP gäbe es je Durchgang einen Fehlversuch pro Kontakt — nach
        # drei Stunden wäre die Adresse verbraucht, ohne dass je eine Mail
        # möglich gewesen wäre.
        logger.info("Demo-Nachfrage übersprungen: kein SMTP konfiguriert.")
        return 0

    leads = await demo_svc.due_followups(db, limit=limit)
    if not leads:
        return 0

    sent = 0
    for lead in leads:
        # Was sicher nicht ankommt, gar nicht erst schicken: Jeder Versuch
        # wäre ein Bounce im Absenderpostfach. Die Adresse ruht sofort statt
        # nach drei Fehlversuchen — sie wird nicht besser.
        sperre = await bounces.ist_gesperrt(db, lead.email)
        if sperre is not None:
            lead.followup_attempts = demo_svc.MAX_FOLLOWUP_ATTEMPTS
            lead.followup_error = f"nicht zustellbar: Rückläufer {sperre.status}"
            continue
        befund = await email_plausibel.zustellbar(lead.email)
        if not befund.ok:
            lead.followup_attempts = demo_svc.MAX_FOLLOWUP_ATTEMPTS
            lead.followup_error = f"nicht zustellbar: {befund.grund}"
            logger.info("Demo-Nachfrage an %s übersprungen: %s", lead.email, befund.grund)
            continue
        try:
            await email_svc.send_demo_followup_email(
                db,
                recipient_email=lead.email,
                recipient_name=demo_svc.lead_display_name(lead),
                unsubscribe_url=_unsubscribe_url(lead),
                contact_url=settings.demo_followup_contact_url,
            )
        except Exception as exc:  # noqa: BLE001 — ein Postfach darf den Rest nicht aufhalten
            lead.followup_attempts = (lead.followup_attempts or 0) + 1
            lead.followup_error = str(exc)[:255]
            logger.warning(
                "Demo-Nachfrage an %s fehlgeschlagen (Versuch %s): %s",
                lead.email, lead.followup_attempts, exc,
            )
            continue
        lead.followup_sent_at = datetime.now(timezone.utc)
        lead.followup_attempts = (lead.followup_attempts or 0) + 1
        lead.followup_error = None
        sent += 1

    await db.commit()
    return sent


async def run_all(db: AsyncSession) -> dict[str, int]:
    """Run every retention purge, commit, and record an audit entry if anything
    was deleted. Returns the per-category deletion counts."""
    # Vor dem Aufräumen: Wessen Sitzung abgelaufen ist, bekommt die Nachfrage.
    # Der Versand committet selbst, damit ein Fehler beim Aufräumen die bereits
    # verschickten Mails nicht erneut in die Warteschlange legt.
    # Erst die Rückläufer: Was seit dem letzten Lauf zurückkam, ist gesperrt,
    # bevor die nächste Nachfrage an dieselbe Adresse ginge.
    try:
        bounce_ergebnis = await bounces.durchgang(db)
    except Exception:  # noqa: BLE001 — die Auswertung darf das Aufräumen nicht aufhalten
        logger.warning("Bounce-Auswertung fehlgeschlagen", exc_info=True)
        await db.rollback()
        bounce_ergebnis = {"gesperrt": 0}
    followups_sent = await send_due_demo_followups(db)

    karten: list = []
    counts = {
        "demo_followups": followups_sent,
        "bounces_gesperrt": bounce_ergebnis.get("gesperrt", 0),
        "email_sperren": await bounces.alte_sperren_loeschen(
            db, settings.retention_email_sperren_days
        ),
        "positions": await purge_stale_positions(db, settings.retention_positions_hours),
        "position_trail": await purge_old_position_trail(
            db, settings.retention_position_trail_days
        ),
        "fahrten": await purge_fahrten(db),
        "verbindungen": await purge_verbindungen(db, settings.retention_verbindung_days),
        "beitraege": await purge_old_beitraege(db, settings.retention_position_trail_days),
        "beitrag_codes": await purge_expired_beitrag_codes(db),
        "audit_logs": await purge_old_audit_logs(db, settings.retention_audit_days),
        # Abrufprotokoll des Datenbezugs (nur auf dem Hosting-Server gefüllt).
        "datenbezug_abrufe": await datenbezug.alte_abrufe_loeschen(db),
        "share_links": await purge_expired_share_links(db, settings.retention_share_links_days),
        # Always purge expired demo sessions — the demo mode can be toggled at
        # runtime (admin panel), so gating on the env flag would leave demo orgs
        # behind after the mode is switched off. The hours act only as fallback
        # TTL for legacy rows without demo_expires_at.
        "demo_sessions": await purge_demo_sessions(db, await demo_svc.get_demo_session_hours(db), karten),
        # Die IP-Sperre der Demo hält nur die Karenzzeit; danach ist die
        # gespeicherte Adresse zwecklos und wird gelöscht.
        "demo_origins": await demo_svc.purge_expired_origins(
            db, await demo_svc.get_demo_ip_cooldown_hours(db)
        ),
        # Kontaktangaben aus dem Demo-Start halten länger als die Sitzung, aber
        # nicht unbegrenzt.
        "demo_leads": await purge_old_demo_leads(db, settings.retention_demo_leads_days),
        # MCP/OAuth: Codes sind Minuten gültig, Refresh-Tokens Wochen. Beide
        # werden immer aufgeräumt, auch wenn MCP_ENABLED zwischenzeitlich
        # abgeschaltet wurde — sonst blieben Zeilen einer früheren Nutzung
        # unbegrenzt liegen.
        "oauth_codes": await purge_expired_oauth_codes(db),
        "oauth_refresh_tokens": await purge_expired_oauth_refresh_tokens(
            db, settings.retention_oauth_tokens_grace_days
        ),
        # Zuletzt die Registrierungen: erst nachdem Codes und Tokens weg sind,
        # ist zu sehen, an welchen Zeilen wirklich nichts mehr hängt.
        "oauth_clients": await purge_orphaned_oauth_clients(
            db, _cutoff(days=settings.retention_oauth_clients_days)
        ),
    }
    await db.commit()
    if any(counts.values()):
        await audit.record(db, "retention.purge", detail=counts)
    await aktionsseite_presse_karte.nach_dem_loeschen(karten)
    # Nur die Summe ins Log: die Schlüssel nennen OAuth-Tokens, und eine
    # Zeile mit Tokens im Namen ist für Scanner nicht von einem Geheimnis zu
    # unterscheiden. Die Aufschlüsselung steht im Audit-Eintrag oben.
    logger.info("Retention purge complete: %d rows deleted", sum(counts.values()))
    return counts
