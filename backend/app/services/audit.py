"""Security audit logging.

`record()` writes an append-only entry and is intentionally defensive: a
logging failure must never break the request that triggered it.
"""

import logging
import uuid

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog

logger = logging.getLogger(__name__)

# ── Action constants ──────────────────────────────────────────────────────────
LOGIN_SUCCESS = "auth.login.success"
LOGIN_FAILURE = "auth.login.failure"
MFA_ENABLED = "auth.mfa.enabled"
MFA_DISABLED = "auth.mfa.disabled"
PASSKEY_ADDED = "auth.passkey.added"
PASSKEY_REMOVED = "auth.passkey.removed"
PASSWORD_CHANGED = "auth.password.changed"
PASSWORD_RESET_REQUESTED = "auth.password.reset_requested"
USER_CREATED = "admin.user.created"
USER_DELETED = "admin.user.deleted"
USER_UPDATED = "admin.user.updated"
ORG_CREATED = "admin.org.created"
ORG_DELETED = "admin.org.deleted"
ORG_PLAN_SET = "admin.org.plan_set"
ORG_PLAN_REMOVED = "admin.org.plan_removed"
ORG_MODULES_SET = "admin.org.modules_set"
ORG_KARTENGEBIET_SET = "admin.org.kartengebiet_set"
# Ein Export trägt alle Daten der Organisation aus dem System — wer ihn wann
# gezogen hat, gehört ins Protokoll.
ORG_EXPORTED = "org.exported"
# Wiederherstellung gelöschter Konvois und Fahrzeuge aus einem Punkt der Organisation
# (services/wiederherstellung_lauf.py) — und das Anlegen eines Punkts von Hand.
ORG_WIEDERHERGESTELLT = "org.wiederhergestellt"
ORG_PUNKT_ANGELEGT = "org.wiederherstellungspunkt_angelegt"
BACKUP_TRIGGERED = "admin.backup.triggered"
OFFSITE_TRIGGERED = "admin.offsite.triggered"
# Aufträge des Portals an den Updater (services/sicherung_auftrag.py).
SICHERUNG_EINGEBUNDEN = "admin.sicherung.eingebunden"
SICHERUNG_ZEITPLAN = "admin.sicherung.zeitplan_geaendert"
SICHERUNG_VERZEICHNIS = "admin.sicherung.verzeichnis_geaendert"
SICHERUNG_SKRIPTE_AKTUALISIERT = "admin.sicherung.skripte_aktualisiert"
# Ziele der Kopie außer Haus (services/offsite_ziele.py); detail nur ziel_id, art, name
# (dazu vorlage, wenn das Ziel aus dem Register kommt) — nie Zugangsdaten.
OFFSITE_ZIEL_BEANTRAGT = "admin.offsite.ziel_beantragt"
OFFSITE_ZIEL_AKTIV = "admin.offsite.ziel_aktiv"
OFFSITE_ZIEL_ABGEBROCHEN = "admin.offsite.ziel_abgebrochen"
OFFSITE_ZIEL_PAUSIERT = "admin.offsite.ziel_pausiert"
OFFSITE_ZIEL_FORTGESETZT = "admin.offsite.ziel_fortgesetzt"
OFFSITE_ZIEL_ENTFERNT = "admin.offsite.ziel_entfernt"
OFFSITE_ZIEL_GEAENDERT = "admin.offsite.ziel_geaendert"
API_KEY_CREATED = "admin.api_key.created"
API_KEY_REVOKED = "admin.api_key.revoked"
LICENSE_ACTIVATED = "license.activated"
# Instanzschlüssel bewusst ersetzt, weil der gespeicherte nicht lesbar war.
INSTANZSCHLUESSEL_NEU = "license.instanzschluessel_neu"
DATENBEZUG_GESPERRT = "admin.datenbezug.gesperrt"
DATENBEZUG_ENTSPERRT = "admin.datenbezug.entsperrt"
DATENSTAND_VEROEFFENTLICHT = "admin.datenstand.veroeffentlicht"
RASTPLATZ_GEAENDERT = "admin.rastplatz.geaendert"
# Aktivierungscode beim Lizenzserver eingelöst — die Lizenz kann später kommen.
LICENSE_ACTIVATION_REQUESTED = "license.activation_requested"
CONVOY_CREATED = "convoy.created"
CONVOY_UPDATED = "convoy.updated"
CONVOY_DELETED = "convoy.deleted"
CONVOY_GETEILT = "convoy.geteilt"
TEILUNG_GEPLANT = "convoy.teilung_geplant"
TEILUNG_GEAENDERT = "convoy.teilung_geaendert"
TEILUNG_ENTFERNT = "convoy.teilung_entfernt"
CONVOY_FAHRZEUG_VERSCHOBEN = "convoy.fahrzeug_verschoben"
CONVOY_TEILEN_ZURUECK = "convoy.teilen_rueckgaengig"
CONVOY_ZUSAMMENGEFUEHRT = "convoy.zusammengefuehrt"
CONVOY_ZUSAMMENFUEHREN_ZURUECK = "convoy.zusammenfuehren_rueckgaengig"
# Sondergenehmigung für die Zufahrt zu einem Wegpunkt gesetzt oder entfernt
# (Start und Ziel stehen in ``convoy.updated`` unter ``changed``).
WAYPOINT_ZUFAHRT_AUSNAHME = "waypoint.zufahrt_ausnahme"
# Zur Startzeit vom Server aktiviert, ohne Handelnden (services/auto_aktivierung.py).
CONVOY_AUTO_AKTIVIERT = "convoy.automatisch_aktiviert"
CONVOY_FAHRT_AN = "convoy.fahrt_aufzeichnen_an"
CONVOY_FAHRT_AUS = "convoy.fahrt_aufzeichnen_aus"
CONVOY_FAHRT_GELOESCHT = "convoy.fahrt_geloescht"
# Löschfrist der Fahrtaufzeichnung je Organisation (alte und neue Tage).
ORG_FAHRT_AUFBEWAHRUNG = "org.fahrt_aufbewahrung_geaendert"
SHARE_LINK_CREATED = "convoy.share_link.created"
SHARE_LINK_REVOKED = "convoy.share_link.revoked"
# Eine Marschbefehl-Vorlage enthält Ausdrücke, die der Server auswertet (in
# einer Sandbox) — wer sie ausgetauscht hat, gehört ins Protokoll.
MARSCHBEFEHL_VORLAGE_SET = "org.marschbefehl_vorlage.set"
MARSCHBEFEHL_VORLAGE_REMOVED = "org.marschbefehl_vorlage.removed"
# Meldungen aus der Anwendung. Das Eingehen wird mitgeschrieben, weil der
# Melde-Dialog der einzige Weg ist, auf dem ein beliebiges Mitglied Text und
# ein Bild auf die Instanz legen kann — wer das missbraucht, soll auffindbar
# sein. Statuswechsel und Löschungen, weil sie fremde Aussagen betreffen.
FEEDBACK_SUBMITTED = "feedback.submitted"
FEEDBACK_UPDATED = "admin.feedback.updated"
FEEDBACK_DELETED = "admin.feedback.deleted"
# MCP: jeder schreibende Werkzeugaufruf. Ein eigener Präfix, damit sich im
# Audit-Log auf einen Blick trennen lässt, was ein Mensch im Portal getan hat
# und was ein Sprachmodell über die Schnittstelle. Für ein BOS-Produkt ist
# diese Unterscheidung keine Kür.
MCP_TOOL_CALL = "mcp.tool.call"
# Kennzeichnung in AuditLog.detail["source"]. Die Tabelle hat keine eigene
# Spalte dafür, und eine Migration nur für ein Wort wäre unverhältnismäßig —
# der Präfix der Aktion trägt die Information ohnehin doppelt.
SOURCE_MCP = "mcp"


def client_ip(request: Request | None) -> str | None:
    """Real client IP as reported by the Caddy reverse proxy.

    Caddy's reverse_proxy appends the connecting client's IP to the right of
    any existing X-Forwarded-For header rather than replacing it. Reading
    split(",")[0] (the leftmost entry) would be attacker-controlled: a client
    can send "X-Forwarded-For: fake-ip" and Caddy forwards it as
    "fake-ip, real-client-ip". Taking split(",")[-1] selects the entry Caddy
    itself added, which the client cannot forge.
    """
    if request is None:
        return None
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[-1].strip()[:64]
    return request.client.host if request.client else None


def eintrag(
    action: str,
    *,
    request: Request | None = None,
    actor_id: uuid.UUID | None = None,
    actor_email: str | None = None,
    org_id: uuid.UUID | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    detail: dict | None = None,
) -> AuditLog:
    """Der Eintrag allein, ohne Commit — für Vorgänge, deren Protokoll in derselben
    Transaktion stehen muss wie die Änderung selbst (``record`` schluckt Fehler und
    rollt dabei zurück, was die Änderung mitnähme)."""
    ua = request.headers.get("user-agent") if request else None
    return AuditLog(
        action=action,
        actor_id=actor_id,
        actor_email=actor_email,
        org_id=org_id,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        ip=client_ip(request),
        user_agent=ua[:512] if ua else None,
        detail=detail,
    )


async def record(
    db: AsyncSession,
    action: str,
    *,
    request: Request | None = None,
    actor_id: uuid.UUID | None = None,
    actor_email: str | None = None,
    org_id: uuid.UUID | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    detail: dict | None = None,
) -> None:
    try:
        db.add(eintrag(
            action, request=request, actor_id=actor_id, actor_email=actor_email,
            org_id=org_id, target_type=target_type, target_id=target_id, detail=detail,
        ))
        await db.commit()
    except Exception:
        logger.warning("Audit record failed for action=%s", action, exc_info=True)
        try:
            await db.rollback()
        except Exception:
            pass
