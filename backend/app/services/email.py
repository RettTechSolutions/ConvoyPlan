"""
Async email service backed by SMTP settings stored in system_settings.

Settings keys:
  smtp.host        — SMTP server hostname
  smtp.port        — port (default: 587)
  smtp.username    — login username (leave empty for anonymous)
  smtp.password    — login password
  smtp.from_email  — From address
  smtp.from_name   — From display name (default: ConvoyPlan)
  smtp.use_tls     — "true" = STARTTLS on port 587 (default), "ssl" = SSL on port 465, "false" = plaintext

Template keys (stored in system_settings, editable by superadmin):
  email.template.subject   — subject line template
  email.template.html      — HTML body template
"""

from __future__ import annotations

import html
from datetime import datetime
from zoneinfo import ZoneInfo
import logging
import re
import ssl
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import aiosmtplib
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings as _app_settings
from app.models.settings import SystemSetting

logger = logging.getLogger(__name__)


# ── Default email template ─────────────────────────────────────────────────────

DEFAULT_EMAIL_TEMPLATE_SUBJECT = "Deine Zugangsdaten für {app_name}"

DEFAULT_EMAIL_TEMPLATE_HTML = """<!DOCTYPE html>
<html lang="de">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width,initial-scale=1.0"/>
</head>
<body style="margin:0;padding:0;background:#f4f5f7;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;">
  <table role="presentation" cellpadding="0" cellspacing="0" width="100%" style="background:#f4f5f7;padding:40px 16px;">
    <tr><td align="center">
      <table role="presentation" cellpadding="0" cellspacing="0" width="100%" style="max-width:520px;">

        <!-- Header mit Logo -->
        <tr>
          <td style="background:{color_primary};border-radius:10px 10px 0 0;padding:28px 40px;text-align:center;">
            {logo_block}
          </td>
        </tr>

        <!-- Body -->
        <tr>
          <td style="background:#ffffff;padding:36px 40px;">
            <p style="margin:0 0 8px;font-size:22px;font-weight:700;color:#1a1a2e;">&#128272; Deine Zugangsdaten</p>
            <p style="margin:0 0 20px;font-size:15px;color:#444;line-height:1.6;">
              Hallo{recipient_name_greeting},<br/>
              dein Konto f&#252;r <strong>{app_name}</strong> wurde eingerichtet (oder dein Passwort wurde zur&#252;ckgesetzt).
            </p>

            <!-- Credentials box -->
            <table role="presentation" cellpadding="0" cellspacing="0" width="100%"
                   style="background:#f8f9fa;border:1px solid #e0e0e8;border-radius:8px;margin-bottom:28px;">
              <tr><td style="padding:20px 24px;">
                <p style="margin:0 0 4px;font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.08em;color:#888;">&#128231; E-Mail</p>
                <p style="margin:0 0 16px;font-size:15px;color:#1a1a2e;">{email}</p>
                <p style="margin:0 0 4px;font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.08em;color:#888;">&#128273; Passwort</p>
                <code style="font-size:20px;font-weight:700;color:{color_primary};letter-spacing:.06em;font-family:'Menlo','Consolas','Monaco',monospace;">{password}</code>
              </td></tr>
            </table>

            <p style="margin:0 0 28px;font-size:14px;color:#666;line-height:1.5;">
              &#9888;&#65039; Bitte &#228;ndere dein Passwort nach dem ersten Login. Bewahre deine Zugangsdaten sicher auf.
            </p>

            <table role="presentation" cellpadding="0" cellspacing="0" width="100%">
              <tr><td align="center">
                <a href="{login_url}"
                   style="display:inline-block;background:{color_primary};color:#ffffff;text-decoration:none;
                          font-size:15px;font-weight:600;padding:13px 36px;border-radius:7px;">
                  &#128640; Jetzt anmelden &#8594;
                </a>
              </td></tr>
            </table>
          </td>
        </tr>

        <!-- Footer -->
        <tr>
          <td style="background:#f0f1f3;border-radius:0 0 10px 10px;padding:20px 40px;text-align:center;">
            <p style="margin:0;font-size:12px;color:#999;line-height:1.6;">
              Diese E-Mail wurde automatisch von {app_name} versandt.<br/>
              Falls du diese E-Mail nicht erwartet hast, kannst du sie ignorieren.
            </p>
          </td>
        </tr>

      </table>
    </td></tr>
  </table>
</body>
</html>"""


# ── Default org-membership notification template ───────────────────────────────

# Human-readable German labels for the internal role keys.
_ORG_ROLE_LABELS = {
    "beobachter": "Beobachter",
    "fahrer": "Fahrer",
    "planer": "Planer",
    "admin": "Admin",
}

DEFAULT_ORG_MEMBERSHIP_SUBJECT = "Du wurdest zu {org_name} hinzugefügt"

DEFAULT_ORG_MEMBERSHIP_HTML = """<!DOCTYPE html>
<html lang="de">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width,initial-scale=1.0"/>
</head>
<body style="margin:0;padding:0;background:#f4f5f7;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;">
  <table role="presentation" cellpadding="0" cellspacing="0" width="100%" style="background:#f4f5f7;padding:40px 16px;">
    <tr><td align="center">
      <table role="presentation" cellpadding="0" cellspacing="0" width="100%" style="max-width:520px;">

        <!-- Header mit Logo -->
        <tr>
          <td style="background:{color_primary};border-radius:10px 10px 0 0;padding:28px 40px;text-align:center;">
            {logo_block}
          </td>
        </tr>

        <!-- Body -->
        <tr>
          <td style="background:#ffffff;padding:36px 40px;">
            <p style="margin:0 0 8px;font-size:22px;font-weight:700;color:#1a1a2e;">&#127881; Neue Organisation</p>
            <p style="margin:0 0 20px;font-size:15px;color:#444;line-height:1.6;">
              Hallo{recipient_name_greeting},<br/>
              du wurdest der Organisation <strong>{org_name}</strong> in {app_name}
              hinzugef&#252;gt. Du kannst dich ab sofort anmelden und mit der Arbeit beginnen.
            </p>

            <!-- Info box -->
            <table role="presentation" cellpadding="0" cellspacing="0" width="100%"
                   style="background:#f8f9fa;border:1px solid #e0e0e8;border-radius:8px;margin-bottom:28px;">
              <tr><td style="padding:20px 24px;">
                <p style="margin:0 0 4px;font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.08em;color:#888;">&#127970; Organisation</p>
                <p style="margin:0 0 16px;font-size:15px;color:#1a1a2e;">{org_name}</p>
                <p style="margin:0 0 4px;font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.08em;color:#888;">&#128100; Deine Rolle</p>
                <p style="margin:0;font-size:15px;color:#1a1a2e;">{role_label}</p>
              </td></tr>
            </table>

            <p style="margin:0 0 28px;font-size:14px;color:#666;line-height:1.5;">
              Melde dich mit deinen bestehenden Zugangsdaten &#252;ber den Button unten an.
            </p>

            <table role="presentation" cellpadding="0" cellspacing="0" width="100%">
              <tr><td align="center">
                <a href="{login_url}"
                   style="display:inline-block;background:{color_primary};color:#ffffff;text-decoration:none;
                          font-size:15px;font-weight:600;padding:13px 36px;border-radius:7px;">
                  &#128640; Jetzt anmelden &#8594;
                </a>
              </td></tr>
            </table>
          </td>
        </tr>

        <!-- Footer -->
        <tr>
          <td style="background:#f0f1f3;border-radius:0 0 10px 10px;padding:20px 40px;text-align:center;">
            <p style="margin:0;font-size:12px;color:#999;line-height:1.6;">
              Diese E-Mail wurde automatisch von {app_name} versandt.<br/>
              Falls du diese E-Mail nicht erwartet hast, kannst du sie ignorieren.
            </p>
          </td>
        </tr>

      </table>
    </td></tr>
  </table>
</body>
</html>"""


# ── Default demo follow-up template ────────────────────────────────────────────

# Geht einmalig raus, nachdem eine Demo-Sitzung abgelaufen ist: Die Umgebung
# ist zu diesem Zeitpunkt bereits gelöscht, die Fragen („hat alles gepasst,
# ist etwas offen geblieben, wollen wir uns das gemeinsam ansehen?") sind
# genau dann fällig, solange der Eindruck noch frisch ist.

DEFAULT_DEMO_FOLLOWUP_SUBJECT = "Wie lief deine {app_name}-Demo?"

DEFAULT_DEMO_FOLLOWUP_HTML = """<!DOCTYPE html>
<html lang="de">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width,initial-scale=1.0"/>
</head>
<body style="margin:0;padding:0;background:#f4f5f7;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;">
  <table role="presentation" cellpadding="0" cellspacing="0" width="100%" style="background:#f4f5f7;padding:40px 16px;">
    <tr><td align="center">
      <table role="presentation" cellpadding="0" cellspacing="0" width="100%" style="max-width:520px;">

        <!-- Header mit Logo -->
        <tr>
          <td style="background:{color_primary};border-radius:10px 10px 0 0;padding:28px 40px;text-align:center;">
            {logo_block}
          </td>
        </tr>

        <!-- Body -->
        <tr>
          <td style="background:#ffffff;padding:36px 40px;">
            <p style="margin:0 0 8px;font-size:22px;font-weight:700;color:#1a1a2e;">&#128172; Hat alles gepasst?</p>
            <p style="margin:0 0 20px;font-size:15px;color:#444;line-height:1.6;">
              Hallo{recipient_name_greeting},<br/>
              deine Demo-Umgebung f&#252;r <strong>{app_name}</strong> ist abgelaufen und wurde
              samt aller Testdaten gel&#246;scht. Wir w&#252;rden gern wissen, wie es gelaufen ist.
            </p>

            <!-- Fragenbox -->
            <table role="presentation" cellpadding="0" cellspacing="0" width="100%"
                   style="background:#f8f9fa;border:1px solid #e0e0e8;border-radius:8px;margin-bottom:28px;">
              <tr><td style="padding:20px 24px;">
                <p style="margin:0 0 10px;font-size:15px;color:#1a1a2e;line-height:1.5;">&#9989; Hat in der Demo alles so funktioniert, wie du es erwartet hast?</p>
                <p style="margin:0 0 10px;font-size:15px;color:#1a1a2e;line-height:1.5;">&#10067; Ist eine Frage offen geblieben?</p>
                <p style="margin:0;font-size:15px;color:#1a1a2e;line-height:1.5;">&#128101; Sollen wir uns das Ganze gemeinsam in einer Session ansehen?</p>
              </td></tr>
            </table>

            <p style="margin:0 0 28px;font-size:14px;color:#666;line-height:1.5;">
              Eine Antwort auf diese E-Mail gen&#252;gt &#8212; oder du vereinbarst gleich einen Termin:
            </p>

            <table role="presentation" cellpadding="0" cellspacing="0" width="100%">
              <tr><td align="center">
                <a href="{contact_url}"
                   style="display:inline-block;background:{color_primary};color:#ffffff;text-decoration:none;
                          font-size:15px;font-weight:600;padding:13px 36px;border-radius:7px;">
                  &#128197; Gemeinsame Session vereinbaren &#8594;
                </a>
              </td></tr>
            </table>
          </td>
        </tr>

        <!-- Footer -->
        <tr>
          <td style="background:#f0f1f3;border-radius:0 0 10px 10px;padding:20px 40px;text-align:center;">
            <p style="margin:0;font-size:12px;color:#999;line-height:1.6;">
              Du bekommst diese einmalige Nachfrage, weil du unter dieser Adresse einen
              Demo-Zugang f&#252;r {app_name} gestartet hast.<br/>
              <a href="{unsubscribe_url}" style="color:#999;">Keine weiteren E-Mails zu Demo-Zug&#228;ngen</a>
            </p>
          </td>
        </tr>

      </table>
    </td></tr>
  </table>
</body>
</html>"""


# ── SMTP config helper ────────────────────────────────────────────────────────

async def _get_smtp_settings(db: AsyncSession) -> dict[str, str]:
    result = await db.execute(
        select(SystemSetting).where(
            SystemSetting.key.in_([
                "smtp.host", "smtp.port", "smtp.username", "smtp.password",
                "smtp.from_email", "smtp.from_name", "smtp.use_tls",
            ])
        )
    )
    rows = result.scalars().all()
    return {r.key: r.value for r in rows}


async def save_smtp_settings(db: AsyncSession, settings: dict[str, str]) -> None:
    """Upsert SMTP settings into system_settings."""
    for key, value in settings.items():
        existing = await db.execute(select(SystemSetting).where(SystemSetting.key == key))
        row = existing.scalar_one_or_none()
        if row:
            row.value = value
        else:
            db.add(SystemSetting(key=key, value=value))
    await db.commit()


# ── Hinterlegte Vorlagen ──────────────────────────────────────────────────────

# Schlüssel in system_settings. Die Zugangsdaten-Mail trägt die historischen
# Namen ohne Kennung — umbenennen hieße, bereits angepasste Vorlagen bestehender
# Installationen stillschweigend auf den Standard zurückzusetzen.
PASSWORD_SUBJECT_KEY = "email.template.subject"
PASSWORD_HTML_KEY = "email.template.html"
DEMO_FOLLOWUP_SUBJECT_KEY = "email.template.demo_followup.subject"
DEMO_FOLLOWUP_HTML_KEY = "email.template.demo_followup.html"
FEEDBACK_STATUS_SUBJECT_KEY = "email.template.feedback_status.subject"
FEEDBACK_STATUS_HTML_KEY = "email.template.feedback_status.html"


async def get_template(
    db: AsyncSession,
    subject_key: str,
    html_key: str,
    default_subject: str,
    default_html: str,
) -> tuple[str, str]:
    """Betreff und HTML einer Vorlage — hinterlegt, sonst Standard.

    Ein leerer Wert zählt als „nicht hinterlegt": Eine Vorlage ohne Text wäre
    eine Mail ohne Inhalt, und die ist nie gemeint.
    """
    result = await db.execute(
        select(SystemSetting).where(SystemSetting.key.in_([subject_key, html_key]))
    )
    rows = {r.key: r.value for r in result.scalars().all()}
    return (
        rows.get(subject_key) or default_subject,
        rows.get(html_key) or default_html,
    )


async def is_smtp_configured(db: AsyncSession) -> bool:
    """Whether a send would even have a chance — no host, no mail.

    Used by the background jobs so an instance without SMTP quietly skips
    sending instead of logging one failure per pass.
    """
    cfg = await _get_smtp_settings(db)
    return bool(cfg.get("smtp.host", "").strip())


# ── Login URL helper ───────────────────────────────────────────────────────────

def build_login_url(
    base_url: str,
    *,
    org_slug: str | None = None,
    is_superadmin: bool = False,
) -> str:
    """Build the login link used in credential emails.

    There is no standalone ``/login`` route — org members log in under
    ``/o/<slug>/login`` and superadmins under ``/admin``. Everyone else lands
    on the root org-code entry page. Falling back to ``/login`` (as older code
    did) produced a dead link.
    """
    base = base_url.rstrip("/")
    if org_slug:
        return f"{base}/o/{org_slug}/login"
    if is_superadmin:
        return f"{base}/admin"
    return f"{base}/"


# ── Branding helper ────────────────────────────────────────────────────────────

async def _get_branding_settings(db: AsyncSession) -> dict[str, str]:
    result = await db.execute(
        select(SystemSetting).where(SystemSetting.key.like("branding.%"))
    )
    rows = result.scalars().all()
    defaults = {
        "branding.app_name": "ConvoyPlan",
        "branding.logo_main": "",
        "branding.color_primary": "#E23D28",
        "branding.color_primary_hover": "#C23020",
    }
    stored = {r.key: r.value for r in rows}
    return {**defaults, **stored}


def _build_logo_block(logo_main: str, app_name: str, base_url: str = "") -> str:
    """Return the logo HTML block for email header."""
    safe_name = html.escape(app_name)
    if logo_main:
        safe_logo = html.escape(logo_main)
        return (
            f'<img src="{base_url}/api/branding/logos/{safe_logo}" '
            f'height="50" alt="{safe_name}" style="display:block;margin:0 auto;"/>'
        )
    return (
        f'<span style="font-size:26px;font-weight:700;color:#ffffff;">'
        f"{safe_name}</span>"
    )


# ── Template rendering ─────────────────────────────────────────────────────────

_PLACEHOLDER_RE = re.compile(r"\{(\w+)\}")


def _safe_format(template: str, values: dict[str, str]) -> str:
    """Substitute ``{key}`` placeholders without Python format-string power.

    ``str.format_map`` allows attribute/index access (e.g.
    ``{login_url.__class__.__init__.__globals__}``) which, on a
    superadmin-editable template, is a server-side template injection vector
    (CWE-1336). This only replaces bare ``{word}`` tokens for known keys and
    leaves anything else (including ``{x.attr}``) untouched.
    """
    return _PLACEHOLDER_RE.sub(
        lambda m: str(values.get(m.group(1), m.group(0))), template
    )


async def _render_password_email_async(
    db: AsyncSession,
    recipient_name: str,
    email: str,
    password: str,
    login_url: str,
    base_url: str = "",
) -> tuple[str, str]:
    """Render the password email from DB template or default. Returns (subject, html_body)."""
    # Load branding settings
    branding = await _get_branding_settings(db)
    app_name = branding.get("branding.app_name", "ConvoyPlan")
    color_primary = branding.get("branding.color_primary", "#E23D28")
    color_primary_hover = branding.get("branding.color_primary_hover", "#C23020")
    logo_main = branding.get("branding.logo_main", "")

    subject_tpl, html_tpl = await get_template(
        db, PASSWORD_SUBJECT_KEY, PASSWORD_HTML_KEY,
        DEFAULT_EMAIL_TEMPLATE_SUBJECT, DEFAULT_EMAIL_TEMPLATE_HTML,
    )

    # Build computed fragments. Resolve base_url so logo src is absolute: email
    # clients cannot follow relative URLs (there is no page URL to resolve against).
    effective_base_url = base_url or _app_settings.app_base_url.rstrip("/")
    logo_block = _build_logo_block(logo_main, app_name, effective_base_url)
    # HTML-escape user-controlled values to prevent HTML injection when a
    # custom template is used or a user sets a malicious display name.
    safe_name = html.escape(recipient_name)
    recipient_name_greeting = f" {safe_name}" if recipient_name else ""

    html_vars = {
        "recipient_name": safe_name,
        "recipient_name_greeting": recipient_name_greeting,
        "email": html.escape(email),
        "password": html.escape(password),
        "login_url": login_url,
        "app_name": app_name,
        "logo_block": logo_block,
        "color_primary": color_primary,
        "color_primary_hover": color_primary_hover,
    }
    # Subject is plain text — use raw (unescaped) values so &amp; never appears.
    plain_vars = {**html_vars, "app_name": app_name}

    subject = _safe_format(subject_tpl, plain_vars)
    html_body = _safe_format(html_tpl, html_vars)

    return subject, html_body


# ── Legacy sync helper (kept for backwards compat) ─────────────────────────────

def _render_password_email(
    recipient_name: str,
    email: str,
    password: str,
    login_url: str,
    app_name: str = "ConvoyPlan",
) -> tuple[str, str]:
    """Synchronous fallback renderer using the default template.

    Prefer _render_password_email_async when a DB session is available.
    """
    subject = DEFAULT_EMAIL_TEMPLATE_SUBJECT.format(app_name=app_name)
    logo_block = _build_logo_block("", app_name)
    safe_name = html.escape(recipient_name)
    recipient_name_greeting = f" {safe_name}" if recipient_name else ""
    html_body = DEFAULT_EMAIL_TEMPLATE_HTML.format(
        recipient_name=safe_name,
        recipient_name_greeting=recipient_name_greeting,
        email=html.escape(email),
        password=html.escape(password),
        login_url=login_url,
        app_name=app_name,
        logo_block=logo_block,
        color_primary="#E23D28",
        color_primary_hover="#C23020",
    )
    return subject, html_body


# ── Send helpers ──────────────────────────────────────────────────────────────

def _smtp_connect_kwargs(cfg: dict[str, str], timeout: int = 15) -> dict:
    """aiosmtplib connection kwargs from stored SMTP settings (TLS mode etc.)."""
    smtp_kwargs: dict = {
        "hostname": cfg.get("smtp.host", "").strip(),
        "port": int(cfg.get("smtp.port", "587")),
        "timeout": timeout,
    }
    use_tls = cfg.get("smtp.use_tls", "starttls").strip().lower()
    if use_tls == "ssl":
        # Direct SSL (port 465)
        smtp_kwargs["use_tls"] = True
        smtp_kwargs["tls_context"] = ssl.create_default_context()
    elif use_tls in ("false", "none", "plain"):
        smtp_kwargs["use_tls"] = False
        smtp_kwargs["start_tls"] = False
    else:
        # STARTTLS (default, port 587)
        smtp_kwargs["use_tls"] = False
        smtp_kwargs["start_tls"] = True
        smtp_kwargs["tls_context"] = ssl.create_default_context()
    return smtp_kwargs


class AdresseGesperrt(Exception):
    """Die Adresse steht nach einem Rückläufer auf der Sperrliste."""

    def __init__(self, adresse: str, status: str):
        self.adresse = adresse
        self.status = status
        super().__init__(
            f"{adresse} ist nach einem Rückläufer gesperrt (Status {status}) — "
            "im Admin-Portal unter System → Rückläufer entsperren."
        )


async def _send_html_email(
    db: AsyncSession,
    recipient_email: str,
    subject: str,
    html_body: str,
    app_name: str = "ConvoyPlan",
) -> None:
    """Send an HTML email via the configured SMTP server.

    Eine Adresse auf der Sperrliste (Rückläufer, `services/bounces.py`)
    bekommt nichts mehr — jeder Versuch wäre nur ein weiterer Rückläufer.
    """
    from app.services import bounces

    sperre = await bounces.ist_gesperrt(db, recipient_email)
    if sperre is not None:
        raise AdresseGesperrt(recipient_email, sperre.status)

    cfg = await _get_smtp_settings(db)

    host = cfg.get("smtp.host", "").strip()
    if not host:
        raise ValueError("SMTP nicht konfiguriert — bitte Host in den Systemeinstellungen hinterlegen")

    username = cfg.get("smtp.username", "").strip()
    password_smtp = cfg.get("smtp.password", "").strip()
    from_email = cfg.get("smtp.from_email", "").strip() or username
    from_name = cfg.get("smtp.from_name", app_name).strip()

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"{from_name} <{from_email}>" if from_name else from_email
    msg["To"] = recipient_email
    # Belegt einem späteren Rückläufer, dass die Mail von hier kam und an wen.
    msg[bounces.KOPFZEILE] = bounces.referenz(recipient_email)
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    async with aiosmtplib.SMTP(**_smtp_connect_kwargs(cfg)) as client:
        if username and password_smtp:
            await client.login(username, password_smtp)
        await client.send_message(msg)


async def send_password_email(
    db: AsyncSession,
    recipient_email: str,
    recipient_name: str,
    password: str,
    login_url: str,
    app_name: str = "ConvoyPlan",
) -> None:
    """Send a welcome/password-reset email via configured SMTP."""
    subject, html_body = await _render_password_email_async(
        db=db,
        recipient_name=recipient_name,
        email=recipient_email,
        password=password,
        login_url=login_url,
    )
    await _send_html_email(db, recipient_email, subject, html_body, app_name=app_name)


async def send_update_notification(
    db: AsyncSession,
    recipient_email: str,
    subject: str,
    html_body: str,
) -> None:
    """Send an update-available notification to an admin via configured SMTP."""
    await _send_html_email(db, recipient_email, subject, html_body)


async def _render_org_membership_email_async(
    db: AsyncSession,
    recipient_name: str,
    org_name: str,
    role: str,
    login_url: str,
    base_url: str = "",
) -> tuple[str, str]:
    """Render the org-membership notification. Returns (subject, html_body)."""
    branding = await _get_branding_settings(db)
    app_name = branding.get("branding.app_name", "ConvoyPlan")
    color_primary = branding.get("branding.color_primary", "#E23D28")
    logo_main = branding.get("branding.logo_main", "")

    effective_base_url = base_url or _app_settings.app_base_url.rstrip("/")
    logo_block = _build_logo_block(logo_main, app_name, effective_base_url)

    safe_name = html.escape(recipient_name)
    recipient_name_greeting = f" {safe_name}" if recipient_name else ""
    role_label = _ORG_ROLE_LABELS.get(role, role)

    html_vars = {
        "recipient_name": safe_name,
        "recipient_name_greeting": recipient_name_greeting,
        "org_name": html.escape(org_name),
        "role_label": html.escape(role_label),
        "login_url": login_url,
        "app_name": app_name,
        "logo_block": logo_block,
        "color_primary": color_primary,
    }
    # Subject is plain text — use raw (unescaped) values so &amp; never appears.
    plain_vars = {**html_vars, "org_name": org_name}

    subject = _safe_format(DEFAULT_ORG_MEMBERSHIP_SUBJECT, plain_vars)
    html_body = _safe_format(DEFAULT_ORG_MEMBERSHIP_HTML, html_vars)
    return subject, html_body


async def send_org_membership_email(
    db: AsyncSession,
    recipient_email: str,
    recipient_name: str,
    org_name: str,
    role: str,
    login_url: str,
    app_name: str = "ConvoyPlan",
) -> None:
    """Notify a user that they were granted access to an organization."""
    subject, html_body = await _render_org_membership_email_async(
        db=db,
        recipient_name=recipient_name,
        org_name=org_name,
        role=role,
        login_url=login_url,
    )
    await _send_html_email(db, recipient_email, subject, html_body, app_name=app_name)



async def _render_demo_followup_email_async(
    db: AsyncSession,
    recipient_name: str,
    unsubscribe_url: str,
    contact_url: str,
    base_url: str = "",
) -> tuple[str, str]:
    """Render the demo follow-up. Returns (subject, html_body)."""
    branding = await _get_branding_settings(db)
    app_name = branding.get("branding.app_name", "ConvoyPlan")
    color_primary = branding.get("branding.color_primary", "#E23D28")
    logo_main = branding.get("branding.logo_main", "")

    effective_base_url = base_url or _app_settings.app_base_url.rstrip("/")
    logo_block = _build_logo_block(logo_main, app_name, effective_base_url)

    safe_name = html.escape(recipient_name)
    html_vars = {
        "recipient_name": safe_name,
        "recipient_name_greeting": f" {safe_name}" if recipient_name else "",
        "app_name": app_name,
        "logo_block": logo_block,
        "color_primary": color_primary,
        "contact_url": contact_url,
        "unsubscribe_url": unsubscribe_url,
    }

    subject_tpl, html_tpl = await get_template(
        db, DEMO_FOLLOWUP_SUBJECT_KEY, DEMO_FOLLOWUP_HTML_KEY,
        DEFAULT_DEMO_FOLLOWUP_SUBJECT, DEFAULT_DEMO_FOLLOWUP_HTML,
    )
    subject = _safe_format(subject_tpl, html_vars)
    html_body = _safe_format(html_tpl, html_vars)
    return subject, html_body


async def send_demo_followup_email(
    db: AsyncSession,
    recipient_email: str,
    recipient_name: str,
    unsubscribe_url: str,
    contact_url: str,
) -> None:
    """Ask a demo visitor how it went, once the session has expired."""
    subject, html_body = await _render_demo_followup_email_async(
        db=db,
        recipient_name=recipient_name,
        unsubscribe_url=unsubscribe_url,
        contact_url=contact_url,
    )
    await _send_html_email(db, recipient_email, subject, html_body)


# ── Stand einer Meldung an den Melder (services/melder_benachrichtigung.py) ──
#
# Im Vorlagen-Editor anpassbar (`feedback_status`). Die Bausteine sind fertiges,
# escaptes HTML (`gruss`, `titel`, `status_block`, `antwort_block`); was davon
# vom Melder kommt, kann deshalb nichts in die Mail schreiben, gleich wie die
# Vorlage aussieht. Im Standard: kein Link — ein Melder einer anderen Instanz
# könnte hier nichts öffnen —, und der Hinweis, dass niemand Antworten liest.

FEEDBACK_STATUS_TEXT = {
    "geplant": "ist eingeplant.",
    "in_arbeit": "wird gerade bearbeitet.",
    "erledigt": "ist erledigt.",
    "abgelehnt": "wird nicht umgesetzt.",
    "duplikat": "ist bereits bekannt und wird mit einer anderen Meldung zusammen bearbeitet.",
}

DEFAULT_FEEDBACK_STATUS_SUBJECT = "Ihre Meldung: {titel}"

DEFAULT_FEEDBACK_STATUS_HTML = """<!DOCTYPE html>
<html lang="de">
<head><meta charset="utf-8"/><meta name="viewport" content="width=device-width,initial-scale=1.0"/></head>
<body style="margin:0;padding:0;background:#f4f5f7;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;">
  <table role="presentation" cellpadding="0" cellspacing="0" width="100%" style="background:#f4f5f7;padding:40px 16px;">
    <tr><td align="center">
      <table role="presentation" cellpadding="0" cellspacing="0" width="100%" style="max-width:520px;">
        <tr><td style="background:{color_primary};border-radius:10px 10px 0 0;padding:28px 40px;text-align:center;">{logo_block}</td></tr>
        <tr><td style="background:#ffffff;border-radius:0 0 10px 10px;padding:36px 40px;">
          <p style="margin:0 0 16px;font-size:15px;color:#444;line-height:1.6;">{gruss}<br/>es gibt Neues zu Ihrer Meldung{datum}:</p>
          <p style="margin:0 0 16px;font-size:17px;font-weight:700;color:#1a1a2e;">{titel}</p>
          {status_block}
          {antwort_block}
          <p style="margin:0;font-size:13px;color:#888;line-height:1.5;">Kennung der Meldung: {kennung}. Diese Nachricht wurde automatisch verschickt; Antworten auf diese Mail werden nicht gelesen.</p>
        </td></tr>
      </table>
    </td></tr>
  </table>
</body>
</html>"""


_ORTSZEIT = ZoneInfo("Europe/Berlin")


def _meldedatum(zeitpunkt: datetime) -> str:
    """Datum der Meldung, wie der Melder es kennt: deutsche Ortszeit, nicht UTC.

    In der Datenbank steht UTC; eine Meldung kurz nach Mitternacht trüge sonst
    das Datum des Vortags.
    """
    return f"{zeitpunkt.astimezone(_ORTSZEIT):%d.%m.%Y}"


def _einzeilig(text: str) -> str:
    """Für den Betreff: ein Umbruch darin ließe den Versand am Header scheitern
    (HeaderParseError) — und sieben Tage lang wiederholen."""
    return " ".join(text.split())


async def _render_feedback_status_email_async(
    db: AsyncSession,
    recipient_name: str | None,
    titel: str,
    kennung: str,
    status: str | None,
    antwort: str | None,
    gemeldet_am: datetime | None,
) -> tuple[str, str]:
    """Betreff und HTML der Mail über den Stand einer Meldung."""
    branding = await _get_branding_settings(db)
    app_name = branding.get("branding.app_name", "ConvoyPlan")
    subject_tpl, html_tpl = await get_template(
        db, FEEDBACK_STATUS_SUBJECT_KEY, FEEDBACK_STATUS_HTML_KEY,
        DEFAULT_FEEDBACK_STATUS_SUBJECT, DEFAULT_FEEDBACK_STATUS_HTML,
    )

    status_block = ""
    if status in FEEDBACK_STATUS_TEXT:
        status_block = (
            '<p style="margin:0 0 16px;font-size:15px;color:#444;line-height:1.6;">'
            f"Ihre Meldung {FEEDBACK_STATUS_TEXT[status]}</p>"
        )
    antwort_block = ""
    if antwort:
        text = html.escape(antwort).replace("\n", "<br/>")
        antwort_block = (
            '<table role="presentation" cellpadding="0" cellspacing="0" width="100%" '
            'style="background:#f8f9fa;border:1px solid #e0e0e8;border-radius:8px;margin-bottom:20px;">'
            '<tr><td style="padding:16px 20px;font-size:15px;color:#1a1a2e;line-height:1.5;">'
            f'<p style="margin:0 0 8px;font-size:13px;color:#666;">Antwort</p>{text}</td></tr></table>'
        )
    datum = f" vom {_meldedatum(gemeldet_am)}" if gemeldet_am else ""
    html_values = {
        "app_name": html.escape(app_name),
        "logo_block": _build_logo_block(
            branding.get("branding.logo_main", ""), app_name,
            _app_settings.app_base_url.rstrip("/"),
        ),
        "color_primary": html.escape(branding.get("branding.color_primary", "#E23D28")),
        "gruss": f"Hallo {html.escape(recipient_name)}," if recipient_name else "Hallo,",
        "datum": datum,
        "titel": html.escape(titel),
        "status_block": status_block,
        "antwort_block": antwort_block,
        "kennung": html.escape(kennung),
    }
    # Der Betreff ist Text, kein HTML: dort nichts escapen, aber alles auf eine Zeile.
    subject_values = {
        **html_values,
        "app_name": _einzeilig(app_name),
        "gruss": "",
        "titel": _einzeilig(titel),
        "status_block": "",
        "antwort_block": "",
        "kennung": _einzeilig(kennung),
        "logo_block": "",
    }
    subject = _einzeilig(_safe_format(subject_tpl, subject_values))
    return subject, _safe_format(html_tpl, html_values)


async def send_feedback_status_email(
    db: AsyncSession,
    recipient_email: str,
    recipient_name: str | None,
    titel: str,
    kennung: str,
    status: str | None,
    antwort: str | None,
    gemeldet_am: datetime | None,
) -> None:
    """Dem Melder den Stand seiner Meldung mitteilen. Wirft wie `_send_html_email`."""
    subject, html_body = await _render_feedback_status_email_async(
        db, recipient_name, titel, kennung, status, antwort, gemeldet_am
    )
    await _send_html_email(db, recipient_email, subject, html_body)


async def test_smtp_connection(db: AsyncSession) -> dict:
    """Check if SMTP is reachable. Returns {ok, error}."""
    cfg = await _get_smtp_settings(db)
    host = cfg.get("smtp.host", "").strip()
    if not host:
        return {"ok": False, "error": "Kein SMTP-Host konfiguriert"}
    username = cfg.get("smtp.username", "").strip()
    password_smtp = cfg.get("smtp.password", "").strip()

    try:
        async with aiosmtplib.SMTP(**_smtp_connect_kwargs(cfg, timeout=10)) as client:
            if username and password_smtp:
                await client.login(username, password_smtp)
        return {"ok": True, "error": None}
    except Exception as exc:
        logger.error("SMTP connection test failed: %s", exc)
        return {"ok": False, "error": "SMTP connection failed"}
