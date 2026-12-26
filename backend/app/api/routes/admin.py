import asyncio
import json
import logging
import os
import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from typing import Literal

import bcrypt
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import decode_stream_token, get_db, require_superadmin
from app.config import settings
from app.models.api_key import SCOPE_ORGANIZATION, SCOPE_SYSTEM, ApiKey
from app.models.audit_log import AuditLog
from app.models.convoy import Convoy
from app.models.demo_ip_allowlist import DemoIpAllowlistEntry
from app.models.demo_lead import DemoLead
from app.models.demo_origin import DemoOrigin
from app.models.email_sperre import EmailSperre
from app.models.organization import Organization, UserOrganization
from app.models.passkey import Passkey
from app.models.settings import SystemSetting
from app.models.share_link import ConvoyShareLink
from app.models.user import User
from app.schemas.api_key import (
    ApiKeyCreate,
    ApiKeyCreatedResponse,
    ApiKeyResponse,
    SystemApiKeyCreate,
)
from app.models.vehicle import Vehicle
from app.schemas.user import AdminUserCreate, AdminUserResponse, AdminUserUpdate, AdminUserOrgInfo
from app.services import aktionsseite_presse_karte
from app.services import api_key as api_key_svc
from app.services import audit
from app.services import onedrive
from app.services import org_export
from app.services import sicherung as sicherung_svc
from app.services import sicherung_mail
from app.services.update_check import (
    VALID_CHANNELS,
    current_license as _current_license,
    VALID_MODES,
    env_channel as _env_channel,
    env_mode as _env_mode,
    fetch_update_state,
    resolve_channel as _resolve_channel,
    resolve_mode as _resolve_mode,
    resolve_notify_on_auto as _resolve_notify_on_auto,
    write_channel_file as _write_channel_file,
    write_mode_file as _write_mode_file,
)
from app.services import demo as demo_svc
from app.services import email as email_svc
from app.services import bounces
from app.services import email_plausibel
from app.services import traffic_flow as traffic_flow_svc
from app.services.email import build_login_url, save_smtp_settings, send_password_email, test_smtp_connection
from app.services.password import assert_password_not_breached, generate_password, validate_password

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin"])

TRIGGER_FILE = "/update_status/trigger"
LOG_FILE = "/update_status/update.log"


@router.get("/users", response_model=list[AdminUserResponse])
async def list_users(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    result = await db.execute(
        select(User)
        .options(selectinload(User.org_memberships).selectinload(UserOrganization.organization))
        .order_by(User.created_at)
    )
    users = result.scalars().all()
    out = []
    for u in users:
        orgs = [
            AdminUserOrgInfo(id=m.organization.id, name=m.organization.name, role=m.role)
            for m in u.org_memberships
            if m.organization is not None
        ]
        out.append(AdminUserResponse(
            id=u.id,
            email=u.email,
            first_name=u.first_name,
            last_name=u.last_name,
            is_active=u.is_active,
            is_superadmin=u.is_superadmin,
            is_demo=u.is_demo,
            mfa_enabled=u.mfa_enabled,
            created_at=u.created_at,
            orgs=orgs,
        ))
    return out


@router.post("/users", response_model=AdminUserResponse, status_code=201)
async def create_user(
    data: AdminUserCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    existing = await db.execute(select(User).where(User.email == data.email))
    if existing.scalar_one_or_none():
        raise HTTPException(400, "Email already registered")
    await email_plausibel.pruefen_oder_abweisen(data.email, bestaetigt=data.email_bestaetigt)

    # Resolve the optional org membership target before creating anything, so
    # a bad org_id fails cleanly instead of leaving an orphaned user behind.
    org: Organization | None = None
    if data.org_id is not None:
        org_result = await db.execute(select(Organization).where(Organization.id == data.org_id))
        org = org_result.scalar_one_or_none()
        if org is None:
            raise HTTPException(404, "Organization not found")

    # Use the admin-supplied password if given, otherwise generate a strong one.
    # generate_password() already satisfies the policy, so it needs no re-check.
    if data.password:
        validate_password(data.password)
        await assert_password_not_breached(data.password)
        password = data.password
    else:
        password = generate_password()

    user = User(
        email=data.email,
        first_name=data.first_name,
        last_name=data.last_name,
        hashed_password=bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode(),
        is_superadmin=data.is_superadmin,
    )
    db.add(user)
    await db.flush()  # assign user.id so the membership can reference it

    orgs: list[AdminUserOrgInfo] = []
    if org is not None:
        db.add(UserOrganization(user_id=user.id, organization_id=org.id, role=data.org_role))
        orgs = [AdminUserOrgInfo(id=org.id, name=org.name, role=data.org_role)]

    await db.commit()
    await db.refresh(user)
    await audit.record(
        db, audit.USER_CREATED, request=request, actor_id=current.id,
        actor_email=current.email, target_type="user", target_id=user.id,
        detail={"email": user.email, "name": user.full_name or None,
                "is_superadmin": user.is_superadmin,
                "org": org.slug if org is not None else None},
    )
    return AdminUserResponse(id=user.id, email=user.email,
                             first_name=user.first_name, last_name=user.last_name,
                             is_active=user.is_active,
                             is_superadmin=user.is_superadmin, mfa_enabled=user.mfa_enabled,
                             created_at=user.created_at, orgs=orgs)


@router.patch("/users/{user_id}", response_model=AdminUserResponse)
async def update_user(
    user_id: uuid.UUID,
    data: AdminUserUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    result = await db.execute(
        select(User)
        .options(selectinload(User.org_memberships).selectinload(UserOrganization.organization))
        .where(User.id == user_id)
    )
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(404, "User not found")
    if user.id == current.id:
        if data.is_superadmin is False or data.is_active is False:
            raise HTTPException(400, "Cannot demote or deactivate your own account")
    if data.is_active is not None:
        user.is_active = data.is_active
    if data.is_superadmin is not None:
        user.is_superadmin = data.is_superadmin
    # Names are nullable: only fields explicitly present in the PATCH are
    # applied, so sending an empty string clears while omitting keeps the value.
    if "first_name" in data.model_fields_set:
        user.first_name = data.first_name
    if "last_name" in data.model_fields_set:
        user.last_name = data.last_name
    if data.email is not None:
        conflict = await db.execute(select(User).where(User.email == data.email, User.id != user_id))
        if conflict.scalar_one_or_none():
            raise HTTPException(400, "Email already in use")
        user.email = data.email
    if data.password is not None:
        validate_password(data.password)
        await assert_password_not_breached(data.password)
        user.hashed_password = bcrypt.hashpw(data.password.encode(), bcrypt.gensalt()).decode()
        user.token_version += 1  # revoke the user's existing sessions
    await db.commit()
    await db.refresh(user)
    await audit.record(
        db, audit.USER_UPDATED, request=request, actor_id=current.id,
        actor_email=current.email, target_type="user", target_id=user.id,
        detail=data.model_dump(exclude_unset=True, exclude={"password"}),
    )
    orgs = [
        AdminUserOrgInfo(id=m.organization.id, name=m.organization.name, role=m.role)
        for m in user.org_memberships
        if m.organization is not None
    ]
    return AdminUserResponse(id=user.id, email=user.email,
                             first_name=user.first_name, last_name=user.last_name,
                             is_active=user.is_active,
                             is_superadmin=user.is_superadmin, is_demo=user.is_demo,
                             mfa_enabled=user.mfa_enabled,
                             created_at=user.created_at, orgs=orgs)


async def _eigene_orgs(db: AsyncSession, user_id: uuid.UUID) -> Sequence[uuid.UUID]:
    """Fallen mit ihrem Inhaber weg (``ON DELETE CASCADE``)."""
    return (await db.execute(select(Organization.id).where(Organization.owner_id == user_id))).scalars().all()


@router.delete("/users/{user_id}", status_code=204)
async def delete_user(
    user_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    if user_id == current.id:
        raise HTTPException(400, "Cannot delete yourself")
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(404, "User not found")
    deleted_email = user.email
    karten = await aktionsseite_presse_karte.vor_dem_loeschen(db, await _eigene_orgs(db, user_id))
    await db.delete(user)
    await db.commit()
    await audit.record(
        db, audit.USER_DELETED, request=request, actor_id=current.id,
        actor_email=current.email, target_type="user", target_id=user_id,
        detail={"email": deleted_email},
    )
    await aktionsseite_presse_karte.nach_dem_loeschen(karten)


@router.get("/update-status")
async def get_update_status(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """Update-Status für den aktiven Kanal (Anzeige im Admin-Panel).

    Die eigentliche Logik lebt in app.services.update_check, damit der
    Update-Benachrichtigungs-Task exakt dieselbe Bewertung nutzt.
    """
    from app.api.routes.version import merke_update_state

    state = await fetch_update_state(db)
    merke_update_state(state)
    return state


@router.get("/settings/github-token-set")
async def github_token_is_set(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """Returns whether a GitHub token is configured (DB or env), without revealing it."""
    if settings.github_token:
        return {"set": True, "source": "env"}
    result = await db.execute(select(SystemSetting).where(SystemSetting.key == "github.token"))
    setting = result.scalar_one_or_none()
    if setting and setting.value:
        return {"set": True, "source": "db"}
    return {"set": False, "source": None}


class GithubTokenUpdate(BaseModel):
    token: str


@router.put("/settings/github-token", status_code=204)
async def set_github_token(
    data: GithubTokenUpdate,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """Store (or clear) the GitHub API token in system_settings."""
    result = await db.execute(select(SystemSetting).where(SystemSetting.key == "github.token"))
    setting = result.scalar_one_or_none()
    if setting:
        setting.value = data.token
    else:
        db.add(SystemSetting(key="github.token", value=data.token))
    await db.commit()


# ── Live-Verkehrslage (HERE / TomTom) ───────────────────────────────────────


class TrafficKeyState(BaseModel):
    set: bool
    source: str | None  # "db" | "env" | None


class TrafficKeysResponse(BaseModel):
    here: TrafficKeyState
    tomtom: TrafficKeyState
    provider: str | None      # aktuell wirksamer Anbieter (oder None)
    forced: str               # erzwungener Anbieter ("", "here", "tomtom")


class TrafficKeysUpdate(BaseModel):
    # Optionale Felder: nur gesetzte werden aktualisiert. Leerer String löscht.
    here_key: str | None = None
    tomtom_key: str | None = None
    provider: str | None = Field(None, description="'', 'here' oder 'tomtom'")


async def _get_setting(db: AsyncSession, key: str) -> str | None:
    row = (await db.execute(select(SystemSetting).where(SystemSetting.key == key))).scalar_one_or_none()
    return row.value if row is not None else None


async def _set_setting(db: AsyncSession, key: str, value: str) -> None:
    row = (await db.execute(select(SystemSetting).where(SystemSetting.key == key))).scalar_one_or_none()
    if row:
        row.value = value
    else:
        db.add(SystemSetting(key=key, value=value))


def _key_state(db_value: str | None, env_value: str) -> TrafficKeyState:
    if db_value:
        return TrafficKeyState(set=True, source="db")
    if env_value:
        return TrafficKeyState(set=True, source="env")
    return TrafficKeyState(set=False, source=None)


@router.get("/settings/traffic-keys", response_model=TrafficKeysResponse)
async def get_traffic_keys(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """Konfigurationsstatus der Verkehrslage-Keys (ohne die Werte preiszugeben)."""
    cfg = await traffic_flow_svc.resolve_config(db)
    here_db = await _get_setting(db, traffic_flow_svc.KEY_HERE)
    tomtom_db = await _get_setting(db, traffic_flow_svc.KEY_TOMTOM)
    return TrafficKeysResponse(
        here=_key_state(here_db, settings.here_traffic_api_key),
        tomtom=_key_state(tomtom_db, settings.tomtom_traffic_api_key),
        provider=cfg.provider,
        forced=cfg.forced or "",
    )


@router.put("/settings/traffic-keys", status_code=204)
async def set_traffic_keys(
    data: TrafficKeysUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    """HERE-/TomTom-Keys und Anbieterwahl in system_settings ablegen.

    Nur übergebene Felder werden geändert; ein leerer String löscht den Wert
    (DB-Eintrag hat Vorrang vor der ENV-Konfiguration).
    """
    if data.provider is not None and data.provider not in ("", "here", "tomtom"):
        raise HTTPException(status_code=422, detail="provider muss '', 'here' oder 'tomtom' sein")
    if data.here_key is not None:
        await _set_setting(db, traffic_flow_svc.KEY_HERE, data.here_key.strip())
    if data.tomtom_key is not None:
        await _set_setting(db, traffic_flow_svc.KEY_TOMTOM, data.tomtom_key.strip())
    if data.provider is not None:
        await _set_setting(db, traffic_flow_svc.KEY_PROVIDER, data.provider.strip())
    await db.commit()
    await audit.record(
        db, "admin.settings.traffic_keys_changed", request=request, actor_id=current.id,
    )


# ── Update-Channel (stable / beta / nightly / lts) ──────────────────────────


class UpdateChannelResponse(BaseModel):
    channel: str             # effective channel ("stable" | "beta" | "nightly" | "lts")
    source: str              # "db" | "env" — where the effective value comes from
    env_channel: str         # the UPDATE_CHANNEL env fallback
    # LTS gehört zum Wartungsvertrag: freigeschaltet über lts_until im
    # Lizenzschlüssel. Läuft es ab, bleibt ein gesetzter LTS-Kanal stehen —
    # ein stiller Wechsel auf Stable wäre ein ungefragter Versionssprung.
    lts_available: bool
    lts_until: str | None


class UpdateChannelUpdate(BaseModel):
    channel: str = Field(..., description="Release channel: 'stable', 'beta', 'nightly' or 'lts'")


@router.get("/settings/update-channel", response_model=UpdateChannelResponse)
async def get_update_channel(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    channel, source = await _resolve_channel(db)
    # Keep the shared file in sync on read too, so the updater picks up the
    # current value even if it was only ever set via the env var.
    _write_channel_file(channel)
    lizenz = await _current_license(db)
    return UpdateChannelResponse(
        channel=channel, source=source, env_channel=_env_channel(),
        lts_available=lizenz.lts_active, lts_until=lizenz.lts_until or None,
    )


@router.put("/settings/update-channel", status_code=204)
async def set_update_channel(
    data: UpdateChannelUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    """Store the release channel in system_settings and mirror it to the shared
    volume so the updater switches between tracking published releases (stable),
    numbered pre-releases (beta), every main commit (nightly) or the current
    LTS line (lts — only with a licence that covers it)."""
    if data.channel not in VALID_CHANNELS:
        raise HTTPException(422, "channel must be 'stable', 'beta', 'nightly' or 'lts'")
    if data.channel == "lts" and not (await _current_license(db)).lts_active:
        raise HTTPException(
            403,
            "Der LTS-Kanal gehört zum Wartungsvertrag und braucht einen Lizenzschlüssel "
            "mit LTS-Freigabe (lts_until).",
        )
    result = await db.execute(select(SystemSetting).where(SystemSetting.key == "update.channel"))
    setting = result.scalar_one_or_none()
    if setting:
        setting.value = data.channel
    else:
        db.add(SystemSetting(key="update.channel", value=data.channel))
    await db.commit()
    _write_channel_file(data.channel)
    await audit.record(
        db, "admin.settings.update_channel_changed", request=request, actor_id=current.id,
        detail={"channel": data.channel},
    )


# ── Update-Modus (auto / notify) ─────────────────────────────────────────────


class UpdateModeResponse(BaseModel):
    mode: str                # effective mode ("auto" | "notify")
    source: str              # "db" | "env" — where the effective value comes from
    env_mode: str            # the UPDATE_MODE env fallback
    notify_on_auto: bool     # email superadmins after automatic installs (mode "auto")


class UpdateModeUpdate(BaseModel):
    mode: str = Field(..., description="Update mode: 'auto' (install automatically) or 'notify' (email superadmins only)")
    notify_on_auto: bool | None = Field(
        None,
        description="Optional: also email superadmins after an automatic install (mode 'auto'). Omit to keep the current value.",
    )


@router.get("/settings/update-mode", response_model=UpdateModeResponse)
async def get_update_mode(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    mode, source = await _resolve_mode(db)
    notify_on_auto, _src = await _resolve_notify_on_auto(db)
    # Keep the shared file in sync on read too, so the updater picks up the
    # current value even if it was only ever set via the env var.
    _write_mode_file(mode)
    return UpdateModeResponse(
        mode=mode, source=source, env_mode=_env_mode(), notify_on_auto=notify_on_auto
    )


@router.put("/settings/update-mode", status_code=204)
async def set_update_mode(
    data: UpdateModeUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    """Store the update mode in system_settings and mirror it to the shared
    volume: 'auto' lets the updater install channel updates by itself,
    'notify' disables automatic installs — superadmins get an email instead
    and update manually via the admin panel. The optional notify_on_auto flag
    additionally emails the superadmins AFTER an automatic install."""
    if data.mode not in VALID_MODES:
        raise HTTPException(422, "mode must be 'auto' or 'notify'")
    result = await db.execute(select(SystemSetting).where(SystemSetting.key == "update.mode"))
    setting = result.scalar_one_or_none()
    if setting:
        setting.value = data.mode
    else:
        db.add(SystemSetting(key="update.mode", value=data.mode))

    if data.notify_on_auto is not None:
        value = "true" if data.notify_on_auto else "false"
        result = await db.execute(
            select(SystemSetting).where(SystemSetting.key == "update.notify_on_auto")
        )
        flag = result.scalar_one_or_none()
        if flag:
            flag.value = value
        else:
            db.add(SystemSetting(key="update.notify_on_auto", value=value))

    await db.commit()
    _write_mode_file(data.mode)
    detail: dict = {"mode": data.mode}
    if data.notify_on_auto is not None:
        detail["notify_on_auto"] = data.notify_on_auto
    await audit.record(
        db, "admin.settings.update_mode_changed", request=request, actor_id=current.id,
        detail=detail,
    )


# ── Demo-Modus ────────────────────────────────────────────────────────────────


class DemoSettingsResponse(BaseModel):
    enabled: bool            # effective state (DB setting wins, env is fallback)
    source: str              # "db" | "env"
    env_enabled: bool        # value of the DEMO_ENABLED env var
    session_hours: int
    ip_cooldown_hours: int   # 0 = keine IP-Sperre
    # Nachfrage-Mail nach Ablauf einer Sitzung. Ohne SMTP bleibt sie wirkungslos
    # — deshalb wird der Zustand der SMTP-Einrichtung gleich mitgeliefert.
    followup_enabled: bool
    smtp_configured: bool


class DemoSettingsUpdate(BaseModel):
    enabled: bool
    followup_enabled: bool | None = None
    session_hours: int | None = Field(
        None, ge=demo_svc.MIN_SESSION_HOURS, le=demo_svc.MAX_SESSION_HOURS,
        description="Laufzeit neuer Demo-Sitzungen in Stunden",
    )
    ip_cooldown_hours: int | None = Field(
        None, ge=demo_svc.MIN_IP_COOLDOWN_HOURS, le=demo_svc.MAX_IP_COOLDOWN_HOURS,
        description="Karenzzeit je IP-Adresse in Stunden (0 = keine Sperre)",
    )


async def _demo_settings_response(db: AsyncSession, *, source: str, enabled: bool) -> DemoSettingsResponse:
    return DemoSettingsResponse(
        enabled=enabled,
        source=source,
        env_enabled=settings.demo_enabled,
        session_hours=await demo_svc.get_demo_session_hours(db),
        ip_cooldown_hours=await demo_svc.get_demo_ip_cooldown_hours(db),
        followup_enabled=await demo_svc.is_demo_followup_enabled(db),
        smtp_configured=await email_svc.is_smtp_configured(db),
    )


@router.get("/settings/demo", response_model=DemoSettingsResponse)
async def get_demo_settings(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    db_value = await demo_svc.get_demo_enabled_setting(db)
    return await _demo_settings_response(
        db,
        source="db" if db_value is not None else "env",
        enabled=db_value == "true" if db_value is not None else settings.demo_enabled,
    )


@router.put("/settings/demo", response_model=DemoSettingsResponse)
async def update_demo_settings(
    data: DemoSettingsUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    if data.session_hours is not None:
        await demo_svc.set_demo_session_hours(db, data.session_hours)
    if data.ip_cooldown_hours is not None:
        await demo_svc.set_demo_ip_cooldown_hours(db, data.ip_cooldown_hours)
    if data.followup_enabled is not None:
        await demo_svc.set_demo_followup_enabled(db, data.followup_enabled)
    await demo_svc.set_demo_enabled(db, data.enabled)
    await audit.record(
        db, "admin.settings.demo_updated", request=request, actor_id=current.id,
        actor_email=current.email,
        detail={
            "enabled": data.enabled,
            "session_hours": data.session_hours,
            "ip_cooldown_hours": data.ip_cooldown_hours,
            "followup_enabled": data.followup_enabled,
        },
    )
    return await _demo_settings_response(db, source="db", enabled=data.enabled)


class DemoIpLock(BaseModel):
    ip: str
    last_created_at: datetime
    blocked_until: datetime
    sessions: int


@router.get("/demo-ip-locks", response_model=list[DemoIpLock])
async def list_demo_ip_locks(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """IP-Adressen, die aktuell keine neue Demo starten können."""
    cooldown = await demo_svc.get_demo_ip_cooldown_hours(db)
    return [DemoIpLock(**row) for row in await demo_svc.list_ip_locks(db, cooldown)]


@router.delete("/demo-ip-locks/{ip}", status_code=204)
async def release_demo_ip_lock(
    ip: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    """Sperre einer IP aufheben — für den Fall, dass hinter einer Adresse mehrere
    Interessenten sitzen (Firmenanschluss, Messe-WLAN)."""
    if not await demo_svc.release_ip(db, ip):
        raise HTTPException(404, "Für diese IP-Adresse besteht keine Sperre")
    await audit.record(
        db, "admin.demo_ip_lock.released", request=request, actor_id=current.id,
        actor_email=current.email, target_type="ip", target_id=ip,
    )


class DemoIpAllowlistEntryResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    pattern: str
    note: str | None
    created_at: datetime
    created_by: str | None


class DemoIpAllowlistCreate(BaseModel):
    pattern: str = Field(
        ..., max_length=64,
        description="Einzelne IP-Adresse (203.0.113.7) oder Netz in CIDR-Schreibweise (203.0.113.0/24)",
    )
    note: str | None = Field(None, max_length=200, description="Wozu die Ausnahme gehört")


@router.get("/demo-ip-allowlist", response_model=list[DemoIpAllowlistEntryResponse])
async def list_demo_ip_allowlist(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """Adressen und Netze, für die die Demo-Karenzzeit dauerhaft nicht gilt."""
    return await demo_svc.list_ip_allowlist(db)


@router.post("/demo-ip-allowlist", response_model=DemoIpAllowlistEntryResponse, status_code=201)
async def add_demo_ip_allowlist_entry(
    data: DemoIpAllowlistCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    """Anschluss dauerhaft von der Karenzzeit ausnehmen — für Adressen, hinter
    denen planmäßig viele Interessenten sitzen (Firmenanschluss, Messe-WLAN).
    Eine bereits laufende Sperre für diese Adresse wird dabei mit aufgehoben."""
    try:
        entry, released = await demo_svc.add_ip_allowlist_entry(
            db, data.pattern, note=data.note, created_by=current.email,
        )
    except demo_svc.DuplicateAllowlistEntry:
        raise HTTPException(409, "Diese Adresse steht bereits auf der Liste") from None
    except ValueError as exc:
        raise HTTPException(
            422, f"Keine gültige IP-Adresse und kein gültiges Netz: {exc}"
        ) from None
    await audit.record(
        db, "admin.demo_ip_allowlist.added", request=request, actor_id=current.id,
        actor_email=current.email, target_type="ip", target_id=entry.pattern,
        detail={"note": entry.note, "released_locks": released},
    )
    return entry


@router.delete("/demo-ip-allowlist/{entry_id}", status_code=204)
async def remove_demo_ip_allowlist_entry(
    entry_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    """Ausnahme zurücknehmen — ab dann gilt für diese Adresse wieder die
    normale Karenzzeit."""
    pattern = await demo_svc.remove_ip_allowlist_entry(db, entry_id)
    if pattern is None:
        raise HTTPException(404, "Diesen Eintrag gibt es nicht")
    await audit.record(
        db, "admin.demo_ip_allowlist.removed", request=request, actor_id=current.id,
        actor_email=current.email, target_type="ip", target_id=pattern,
    )


class DemoSessionInfo(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    created_at: datetime
    expires_at: datetime
    convoy_count: int
    created_ip: str | None = None
    created_location: str | None = None
    # Beim Start angegebene Kontaktdaten (aus demo_leads). None bei Sitzungen
    # aus der Zeit vor der Abfrage.
    contact_email: str | None = None
    contact_name: str | None = None


@router.get("/demo-sessions", response_model=list[DemoSessionInfo])
async def list_demo_sessions(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """All currently open demo sessions (one ephemeral org per session)."""
    result = await db.execute(
        select(Organization)
        .where(Organization.is_demo.is_(True))
        .order_by(Organization.created_at.desc())
    )
    orgs = result.scalars().all()
    if not orgs:
        return []

    counts_result = await db.execute(
        select(Convoy.organization_id, func.count(Convoy.id))
        .where(Convoy.organization_id.in_([o.id for o in orgs]))
        .group_by(Convoy.organization_id)
    )
    convoy_counts = dict(counts_result.all())

    leads_result = await db.execute(
        select(DemoLead).where(DemoLead.org_id.in_([o.id for o in orgs]))
    )
    leads = {lead.org_id: lead for lead in leads_result.scalars().all()}

    fallback_hours = await demo_svc.get_demo_session_hours(db)
    return [
        DemoSessionInfo(
            id=o.id,
            name=o.name,
            slug=o.slug,
            created_at=o.created_at,
            expires_at=demo_svc.effective_expiry(o, fallback_hours),
            convoy_count=convoy_counts.get(o.id, 0),
            created_ip=o.demo_created_ip,
            created_location=o.demo_created_location,
            contact_email=leads[o.id].email if o.id in leads else None,
            contact_name=demo_svc.lead_display_name(leads[o.id]) or None if o.id in leads else None,
        )
        for o in orgs
    ]


class DemoExtendRequest(BaseModel):
    hours: int = Field(24, ge=1, le=demo_svc.MAX_SESSION_HOURS)


@router.post("/demo-sessions/{org_id}/extend", response_model=DemoSessionInfo)
async def extend_demo_session(
    org_id: uuid.UUID,
    data: DemoExtendRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    """Extend a demo session: pushes the expiry *hours* beyond its current
    expiry (or beyond now, if it would otherwise already be in the past)."""
    result = await db.execute(
        select(Organization).where(Organization.id == org_id, Organization.is_demo.is_(True))
    )
    org = result.scalar_one_or_none()
    if not org:
        raise HTTPException(404, "Demo-Sitzung nicht gefunden")

    fallback_hours = await demo_svc.get_demo_session_hours(db)
    now = datetime.now(timezone.utc)
    base = max(demo_svc.effective_expiry(org, fallback_hours), now)
    org.demo_expires_at = base + timedelta(hours=data.hours)
    # Die Nachfrage-Mail hängt am gespiegelten Ablauf in demo_leads, nicht an
    # der Org — sonst ginge sie trotz Verlängerung zum alten Termin raus.
    await demo_svc.sync_lead_expiry(db, org.id, org.demo_expires_at)
    await db.commit()
    await db.refresh(org)

    await audit.record(
        db, "admin.demo_session.extended", request=request, actor_id=current.id,
        actor_email=current.email, org_id=org.id, target_type="organization",
        target_id=org.id,
        detail={"slug": org.slug, "hours": data.hours, "expires_at": org.demo_expires_at.isoformat()},
    )

    convoy_count = (await db.execute(
        select(func.count(Convoy.id)).where(Convoy.organization_id == org.id)
    )).scalar_one()
    return DemoSessionInfo(
        id=org.id, name=org.name, slug=org.slug, created_at=org.created_at,
        expires_at=org.demo_expires_at, convoy_count=convoy_count,
        created_ip=org.demo_created_ip, created_location=org.demo_created_location,
    )


@router.delete("/demo-sessions/{org_id}", status_code=204)
async def terminate_demo_session(
    org_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    """End a demo session immediately: delete its convoys, org and demo user.

    Same deletion order as the retention purge — convoys before the org, org
    before its owner user."""
    result = await db.execute(
        select(Organization).where(Organization.id == org_id, Organization.is_demo.is_(True))
    )
    org = result.scalar_one_or_none()
    if not org:
        raise HTTPException(404, "Demo-Sitzung nicht gefunden")

    detail = {"name": org.name, "slug": org.slug}
    owner_id = org.owner_id
    # Vor dem Löschen: Für die Nachfrage endet die Sitzung jetzt. Danach wäre
    # die Zuordnung weg (org_id fällt beim Löschen auf NULL).
    await demo_svc.sync_lead_expiry(db, org_id, datetime.now(timezone.utc))
    karten = await aktionsseite_presse_karte.vor_dem_loeschen(db, [org_id])
    await db.execute(delete(Convoy).where(Convoy.organization_id == org_id))
    await db.execute(delete(Organization).where(Organization.id == org_id))
    # Guard on is_demo so a (mis)assigned regular account can never be deleted here.
    await db.execute(delete(User).where(User.id == owner_id, User.is_demo.is_(True)))
    await db.commit()

    await audit.record(
        db, "admin.demo_session.terminated", request=request, actor_id=current.id,
        actor_email=current.email, org_id=org_id, target_type="organization",
        target_id=org_id, detail=detail,
    )
    await aktionsseite_presse_karte.nach_dem_loeschen(karten)


class DemoLeadInfo(BaseModel):
    """Eine Kontaktangabe aus dem Demo-Start, samt Stand der Nachfrage."""

    id: uuid.UUID
    email: str
    first_name: str | None = None
    last_name: str | None = None
    org_slug: str
    created_at: datetime
    session_expires_at: datetime
    # True, solange die dazugehörige Demo-Sitzung noch existiert (org_id wird
    # beim Aufräumen auf NULL gesetzt).
    session_active: bool
    followup_sent_at: datetime | None = None
    followup_attempts: int = 0
    followup_error: str | None = None
    unsubscribed_at: datetime | None = None


class DemoStats(BaseModel):
    """Kennzahlen für die Übersicht im Demo-Tab.

    Bewusst in SQL gezählt statt aus den (auf 100 Zeilen begrenzten) Listen
    abgeleitet — sonst stünde in der Übersicht etwas anderes als in der
    Datenbank, sobald mehr Kontakte zusammenkommen.
    """

    # Laufende Sitzungen
    sessions_open: int
    sessions_expiring_24h: int
    convoys_in_demo: int
    # Interessenten
    leads_total: int
    leads_last_7d: int
    leads_last_30d: int
    # Stand der Nachfrage
    followups_sent: int
    followups_due: int          # Sitzung abgelaufen, Mail steht noch aus
    followups_waiting: int      # Sitzung läuft noch, Nachfrage kommt später
    followups_failed: int       # nach MAX_FOLLOWUP_ATTEMPTS aufgegeben
    unsubscribed: int
    # Zugangssteuerung
    ip_locks_active: int
    allowlist_entries: int


@router.get("/demo-stats", response_model=DemoStats)
async def get_demo_stats(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """Zahlen für die Übersicht: was läuft gerade, wer hat sich gemeldet, was
    steht beim Versand an."""
    now = datetime.now(timezone.utc)
    fallback_hours = await demo_svc.get_demo_session_hours(db)

    async def _count(stmt) -> int:
        return (await db.execute(stmt)).scalar_one() or 0

    demo_org_ids = select(Organization.id).where(Organization.is_demo.is_(True))

    sessions_open = await _count(
        select(func.count(Organization.id)).where(Organization.is_demo.is_(True))
    )
    # Der Ablauf steht in demo_expires_at; ältere Zeilen ohne diesen Wert
    # fallen auf created_at + Laufzeit zurück — derselbe Rückfall wie überall.
    soon = now + timedelta(hours=24)
    sessions_expiring_24h = await _count(
        select(func.count(Organization.id)).where(
            Organization.is_demo.is_(True),
            or_(
                and_(
                    Organization.demo_expires_at.is_not(None),
                    Organization.demo_expires_at <= soon,
                ),
                and_(
                    Organization.demo_expires_at.is_(None),
                    Organization.created_at <= soon - timedelta(hours=fallback_hours),
                ),
            ),
        )
    )
    convoys_in_demo = await _count(
        select(func.count(Convoy.id)).where(Convoy.organization_id.in_(demo_org_ids))
    )

    leads_total = await _count(select(func.count(DemoLead.id)))
    leads_last_7d = await _count(
        select(func.count(DemoLead.id)).where(DemoLead.created_at >= now - timedelta(days=7))
    )
    leads_last_30d = await _count(
        select(func.count(DemoLead.id)).where(DemoLead.created_at >= now - timedelta(days=30))
    )

    followups_sent = await _count(
        select(func.count(DemoLead.id)).where(DemoLead.followup_sent_at.is_not(None))
    )
    unsubscribed = await _count(
        select(func.count(DemoLead.id)).where(DemoLead.unsubscribed_at.is_not(None))
    )
    # Dieselben Bedingungen wie demo_svc.due_followups — die Übersicht soll
    # dieselbe Menge zählen, die der Versandjob im nächsten Durchgang anfasst.
    open_followup = and_(
        DemoLead.followup_sent_at.is_(None),
        DemoLead.unsubscribed_at.is_(None),
    )
    followups_due = await _count(
        select(func.count(DemoLead.id)).where(
            open_followup,
            DemoLead.session_expires_at <= now,
            DemoLead.followup_attempts < demo_svc.MAX_FOLLOWUP_ATTEMPTS,
        )
    )
    followups_waiting = await _count(
        select(func.count(DemoLead.id)).where(
            open_followup,
            DemoLead.session_expires_at > now,
        )
    )
    followups_failed = await _count(
        select(func.count(DemoLead.id)).where(
            open_followup,
            DemoLead.followup_attempts >= demo_svc.MAX_FOLLOWUP_ATTEMPTS,
        )
    )

    cooldown_hours = await demo_svc.get_demo_ip_cooldown_hours(db)
    ip_locks_active = (
        await _count(
            select(func.count(DemoOrigin.ip)).where(
                DemoOrigin.last_created_at >= now - timedelta(hours=cooldown_hours)
            )
        )
        if cooldown_hours > 0
        else 0
    )
    allowlist_entries = await _count(select(func.count(DemoIpAllowlistEntry.id)))

    return DemoStats(
        sessions_open=sessions_open,
        sessions_expiring_24h=sessions_expiring_24h,
        convoys_in_demo=convoys_in_demo,
        leads_total=leads_total,
        leads_last_7d=leads_last_7d,
        leads_last_30d=leads_last_30d,
        followups_sent=followups_sent,
        followups_due=followups_due,
        followups_waiting=followups_waiting,
        followups_failed=followups_failed,
        unsubscribed=unsubscribed,
        ip_locks_active=ip_locks_active,
        allowlist_entries=allowlist_entries,
    )


@router.get("/demo-leads", response_model=list[DemoLeadInfo])
async def list_demo_leads(
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """Wer die Demo gestartet hat — neueste zuerst.

    Überdauert die Sitzung selbst: Die Demo-Org ist nach Ablauf gelöscht, der
    Kontakt bleibt bis zum Ende der Aufbewahrungsfrist
    (`RETENTION_DEMO_LEADS_DAYS`) stehen.
    """
    result = await db.execute(
        select(DemoLead).order_by(DemoLead.created_at.desc()).limit(limit)
    )
    return [
        DemoLeadInfo(
            id=lead.id,
            email=lead.email,
            first_name=lead.first_name,
            last_name=lead.last_name,
            org_slug=lead.org_slug,
            created_at=lead.created_at,
            session_expires_at=lead.session_expires_at,
            session_active=lead.org_id is not None,
            followup_sent_at=lead.followup_sent_at,
            followup_attempts=lead.followup_attempts or 0,
            followup_error=lead.followup_error,
            unsubscribed_at=lead.unsubscribed_at,
        )
        for lead in result.scalars().all()
    ]


@router.delete("/demo-leads/{lead_id}", status_code=204)
async def delete_demo_lead(
    lead_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    """Eine Kontaktangabe vorzeitig löschen — für ein Löschersuchen nach
    DSGVO Art. 17, ohne auf die Aufbewahrungsfrist zu warten.

    Die laufende Demo-Sitzung bleibt davon unberührt; sie läuft wie gehabt ab.
    Eine Nachfrage-Mail geht danach nicht mehr raus.
    """
    lead = await db.get(DemoLead, lead_id)
    if lead is None:
        raise HTTPException(404, "Diesen Kontakt gibt es nicht")
    await db.delete(lead)
    await db.commit()
    await audit.record(
        db, "admin.demo_lead.deleted", request=request, actor_id=current.id,
        actor_email=current.email, target_type="demo_lead", target_id=str(lead_id),
    )


class AdminOrgAssign(BaseModel):
    org_id: uuid.UUID
    role: str = "beobachter"


@router.post("/users/{user_id}/orgs", status_code=201)
async def admin_add_user_to_org(
    user_id: uuid.UUID,
    data: AdminOrgAssign,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    user_result = await db.execute(select(User).where(User.id == user_id))
    if not user_result.scalar_one_or_none():
        raise HTTPException(404, "User not found")

    org_result = await db.execute(select(Organization).where(Organization.id == data.org_id))
    if not org_result.scalar_one_or_none():
        raise HTTPException(404, "Organization not found")

    existing = await db.execute(
        select(UserOrganization).where(
            UserOrganization.user_id == user_id,
            UserOrganization.organization_id == data.org_id,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(400, "User is already a member of this organization")

    db.add(UserOrganization(user_id=user_id, organization_id=data.org_id, role=data.role))
    await db.commit()
    return {"status": "added"}


@router.delete("/users/{user_id}/orgs/{org_id}", status_code=204)
async def admin_remove_user_from_org(
    user_id: uuid.UUID,
    org_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    result = await db.execute(
        select(UserOrganization).where(
            UserOrganization.user_id == user_id,
            UserOrganization.organization_id == org_id,
        )
    )
    membership = result.scalar_one_or_none()
    if membership:
        await db.delete(membership)
        await db.commit()


class AdminOrgCreate(BaseModel):
    name: str
    slug: str


@router.post("/organizations", status_code=201)
async def admin_create_organization(
    data: AdminOrgCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    from app.services import org_kontingent

    await org_kontingent.pruefe_anlegen(db)

    slug = data.slug.strip().lower()
    # Validate slug chars
    import re as _re
    slug = _re.sub(r"[^a-z0-9-]+", "", slug).strip("-")[:8]
    if not slug:
        raise HTTPException(400, "Invalid slug")

    existing = await db.execute(select(Organization).where(Organization.slug == slug))
    if existing.scalar_one_or_none():
        raise HTTPException(400, "Slug already in use")

    org = Organization(name=data.name.strip(), slug=slug, owner_id=current.id)
    db.add(org)
    await db.flush()
    membership = UserOrganization(user_id=current.id, organization_id=org.id, role="admin")
    db.add(membership)
    await db.commit()
    await db.refresh(org)
    await audit.record(
        db, audit.ORG_CREATED, request=request, actor_id=current.id,
        actor_email=current.email, org_id=org.id, target_type="organization",
        target_id=org.id, detail={"name": org.name, "slug": org.slug},
    )
    return {
        "id": str(org.id),
        "name": org.name,
        "slug": org.slug,
        "owner_email": current.email,
        "member_count": 1,
    }


@router.get("/organizations")
async def list_all_organizations(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    result = await db.execute(
        select(Organization)
        .options(selectinload(Organization.members), selectinload(Organization.owner))
        .order_by(Organization.name)
    )
    orgs = result.scalars().all()
    return [
        {
            "id": str(org.id),
            "name": org.name,
            "slug": org.slug,
            "owner_email": org.owner.email if org.owner else None,
            "member_count": len(org.members),
            "is_demo": org.is_demo,
        }
        for org in orgs
    ]


class AdminOrgUpdate(BaseModel):
    owner_id: uuid.UUID


@router.patch("/organizations/{org_id}", status_code=200)
async def admin_update_organization(
    org_id: uuid.UUID,
    data: AdminOrgUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    result = await db.execute(
        select(Organization).where(Organization.id == org_id).options(selectinload(Organization.owner))
    )
    org = result.scalar_one_or_none()
    if not org:
        raise HTTPException(404, "Organization not found")

    new_owner = await db.get(User, data.owner_id)
    if not new_owner:
        raise HTTPException(404, "User not found")

    org.owner_id = data.owner_id
    await db.commit()
    await db.refresh(org)
    await audit.record(
        db, "admin.org.updated",
        request=request, actor_id=current.id, actor_email=current.email,
        org_id=org.id, target_type="organization", target_id=org.id,
        detail={"owner_id": str(data.owner_id), "owner_email": new_owner.email},
    )
    return {
        "id": str(org.id),
        "name": org.name,
        "slug": org.slug,
        "owner_id": str(org.owner_id),
        "owner_email": new_owner.email,
    }


@router.get("/organizations/{org_id}/export")
async def admin_export_organization(
    org_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    """Alle Daten einer Organisation als ZIP — für die Rückgabe bei Vertragsende
    (§ 11 AV-Vertrag). Inhalt und Ausnahmen: ``app.services.org_export``."""
    org = await db.get(Organization, org_id)
    if not org:
        raise HTTPException(404, "Organization not found")
    return await org_export.export_response(db, org, request, current)


@router.delete("/organizations/{org_id}", status_code=204)
async def admin_delete_organization(
    org_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    result = await db.execute(select(Organization).where(Organization.id == org_id))
    org = result.scalar_one_or_none()
    if not org:
        raise HTTPException(404, "Organization not found")
    deleted = {"name": org.name, "slug": org.slug}
    karten = await aktionsseite_presse_karte.vor_dem_loeschen(db, [org_id])
    await db.delete(org)
    await db.commit()
    await audit.record(
        db, audit.ORG_DELETED, request=request, actor_id=current.id,
        actor_email=current.email, org_id=org_id, target_type="organization",
        target_id=org_id, detail=deleted,
    )
    await aktionsseite_presse_karte.nach_dem_loeschen(karten)


# ── Organization-scoped API keys ───────────────────────────────────────────────

@router.get("/organizations/{org_id}/api-keys", response_model=list[ApiKeyResponse])
async def list_api_keys(
    org_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    org = await db.get(Organization, org_id)
    if not org:
        raise HTTPException(404, "Organization not found")
    result = await db.execute(
        select(ApiKey)
        .where(ApiKey.organization_id == org_id, ApiKey.scope == SCOPE_ORGANIZATION)
        .order_by(ApiKey.created_at.desc())
    )
    return result.scalars().all()


@router.post(
    "/organizations/{org_id}/api-keys",
    response_model=ApiKeyCreatedResponse,
    status_code=201,
)
async def create_api_key(
    org_id: uuid.UUID,
    data: ApiKeyCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    org = await db.get(Organization, org_id)
    if not org:
        raise HTTPException(404, "Organization not found")

    name = data.name.strip()
    if not name:
        raise HTTPException(400, "Name darf nicht leer sein")

    generated = api_key_svc.generate_key()
    api_key = ApiKey(
        organization_id=org_id,
        scope=SCOPE_ORGANIZATION,
        name=name,
        prefix=generated.prefix,
        key_hash=generated.key_hash,
        role=data.role,
        created_by_id=current.id,
        expires_at=data.expires_at,
    )
    db.add(api_key)
    await db.commit()
    await db.refresh(api_key)
    await audit.record(
        db, audit.API_KEY_CREATED, request=request, actor_id=current.id,
        actor_email=current.email, org_id=org_id, target_type="api_key",
        target_id=api_key.id, detail={"name": name, "role": data.role, "prefix": generated.prefix},
    )
    base = ApiKeyResponse.model_validate(api_key)
    return ApiKeyCreatedResponse(**base.model_dump(), key=generated.full_key)


@router.delete("/organizations/{org_id}/api-keys/{key_id}", status_code=204)
async def revoke_api_key(
    org_id: uuid.UUID,
    key_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    api_key = await db.get(ApiKey, key_id)
    # scope guard as well as the org match, so a system key can never be reached
    # (let alone revoked) through a tenant's path.
    if not api_key or api_key.scope != SCOPE_ORGANIZATION or api_key.organization_id != org_id:
        raise HTTPException(404, "API key not found")
    if not api_key.revoked:
        api_key.revoked = True
        await db.commit()
        await audit.record(
            db, audit.API_KEY_REVOKED, request=request, actor_id=current.id,
            actor_email=current.email, org_id=org_id, target_type="api_key",
            target_id=key_id, detail={"name": api_key.name, "prefix": api_key.prefix},
        )


# ── System-scoped API keys ────────────────────────────────────────────────────
#
# Unlike the org keys above these belong to no tenant. They open the read-only
# system-metrics endpoints (/api/admin/system/*) and nothing else, so a
# monitoring system can poll the instance without a superadmin login whose
# token expires after a week.

@router.get("/system-api-keys", response_model=list[ApiKeyResponse])
async def list_system_api_keys(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    result = await db.execute(
        select(ApiKey).where(ApiKey.scope == SCOPE_SYSTEM).order_by(ApiKey.created_at.desc())
    )
    return result.scalars().all()


@router.post("/system-api-keys", response_model=ApiKeyCreatedResponse, status_code=201)
async def create_system_api_key(
    data: SystemApiKeyCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    name = data.name.strip()
    if not name:
        raise HTTPException(400, "Name darf nicht leer sein")

    generated = api_key_svc.generate_key()
    api_key = ApiKey(
        organization_id=None,
        scope=SCOPE_SYSTEM,
        name=name,
        prefix=generated.prefix,
        key_hash=generated.key_hash,
        # Unused for this scope — system keys read the instance metrics and have
        # no say over tenant data, so the org role hierarchy does not apply.
        role="beobachter",
        created_by_id=current.id,
        expires_at=data.expires_at,
    )
    db.add(api_key)
    await db.commit()
    await db.refresh(api_key)
    await audit.record(
        db, audit.API_KEY_CREATED, request=request, actor_id=current.id,
        actor_email=current.email, target_type="api_key", target_id=api_key.id,
        detail={"name": name, "scope": SCOPE_SYSTEM, "prefix": generated.prefix},
    )
    base = ApiKeyResponse.model_validate(api_key)
    return ApiKeyCreatedResponse(**base.model_dump(), key=generated.full_key)


@router.delete("/system-api-keys/{key_id}", status_code=204)
async def revoke_system_api_key(
    key_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    api_key = await db.get(ApiKey, key_id)
    if not api_key or api_key.scope != SCOPE_SYSTEM:
        raise HTTPException(404, "API key not found")
    if not api_key.revoked:
        api_key.revoked = True
        await db.commit()
        await audit.record(
            db, audit.API_KEY_REVOKED, request=request, actor_id=current.id,
            actor_email=current.email, target_type="api_key", target_id=key_id,
            detail={"name": api_key.name, "scope": SCOPE_SYSTEM, "prefix": api_key.prefix},
        )


@router.post("/trigger-update", status_code=202)
async def trigger_update(
    _: User = Depends(require_superadmin),
):
    if os.path.exists(TRIGGER_FILE):
        raise HTTPException(409, "Update already triggered")
    # Spiegelt die Pruefung in region.py's switch_region(): ein Regionswechsel
    # und ein normales Update duerfen nie gleichzeitig laufen — beide
    # schreiben ins selbe geteilte /update_status-Volume und stossen beide
    # letztlich einen Container-Neustart bzw. -Austausch an. Import bewusst
    # lokal (nicht auf Modulebene) — admin.py und region.py haben sonst keine
    # Abhaengigkeit voneinander, ein Import auf Modulebene wuerde nur fuer
    # diese eine gespiegelte Pruefung eine erzeugen. Ein auf spaeter geplanter
    # Wechsel sperrt nicht (siehe sperrt_update).
    from app.services import region_switch
    if region_switch.sperrt_update():
        raise HTTPException(409, "Ein Regionswechsel läuft — Update währenddessen gesperrt.")
    # Write initial message so the SSE terminal shows something immediately
    # (updater may be sleeping up to INTERVAL seconds before it picks up the trigger)
    try:
        os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        with open(LOG_FILE, "w") as f:
            f.write(f"[{ts}] Manuelles Update ausgelöst — warte auf Updater…\n")
    except OSError:
        pass
    # The backend runs as a non-root user; the shared /update_status volume is
    # owned by the updater. If the volume is not writable (e.g. an old, root-owned
    # volume that predates the non-root switch), surface a clear error instead of
    # a bare 500 — the updater chowns the volume to the backend user on its next
    # cycle, which heals this automatically.
    #
    # Exklusiv angelegt ("x"-Modus, Fix-Runde 1 zu Task 5): der Vorab-Check
    # oben (os.path.exists) und dieses Schreiben liegen nicht atomar
    # zueinander — zwei fast gleichzeitige Trigger-Aufrufe koennten beide den
    # Vorab-Check bestehen. "x" lehnt eine bereits bestehende Datei mit
    # FileExistsError ab, statt sie stillschweigend zu ueberschreiben (wie
    # "w" es taete); nur der erste Aufrufer gewinnt, der zweite bekommt
    # zuverlaessig 409. Dieselbe Absicherung wie region_switch.write_request()
    # fuer REQUEST_FILE — siehe dort fuer die ausfuehrliche Begruendung.
    try:
        os.makedirs(os.path.dirname(TRIGGER_FILE), exist_ok=True)
        with open(TRIGGER_FILE, "x") as f:
            f.write(datetime.now(timezone.utc).isoformat())
    except FileExistsError as exc:
        raise HTTPException(409, "Update already triggered") from exc
    except OSError as exc:
        logger.error("Cannot write update trigger file %s: %s", TRIGGER_FILE, exc)
        raise HTTPException(
            503,
            "Update konnte nicht ausgelöst werden: Das Update-Volume ist nicht "
            "beschreibbar. Der Updater repariert die Rechte automatisch beim "
            "nächsten Lauf — bitte in wenigen Minuten erneut versuchen.",
        ) from exc
    return {"status": "triggered"}


def _sicherung_spiegel() -> dict | None:
    """Spiegel des Updaters lesen; unlesbar heisst wie fehlend (kein 500)."""
    try:
        with open(sicherung_svc.SPIEGEL, encoding="utf-8") as f:
            daten = json.load(f)
    except (OSError, ValueError):
        return None
    return daten if isinstance(daten, dict) else None


@router.get("/sicherung")
async def sicherung_status(
    _: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    st = sicherung_svc.status(_sicherung_spiegel(), datetime.now(timezone.utc))
    # Ohne Mailversand nimmt das Backend nichts mit Wartezeit an (Ziele anlegen, Zugang ändern).
    st["mailversand"] = await sicherung_mail.mailversand_moeglich(db)
    # OneDrive per Gerätecode nur mit eingetragener Client-ID (services/onedrive.py).
    st["onedrive_verfuegbar"] = bool(onedrive.ONEDRIVE_CLIENT_ID)
    return st


@router.post("/sicherung/jetzt", status_code=202)
async def sicherung_jetzt(
    request: Request,
    current: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    st = sicherung_svc.status(_sicherung_spiegel(), datetime.now(timezone.utc))
    if st["zustand"] in ("nicht_eingebunden", "updater_alt"):
        raise HTTPException(409, st["grund"] or "Die Sicherung ist nicht verfügbar.")
    if st["laeuft"] or os.path.exists(sicherung_svc.TRIGGER):
        raise HTTPException(409, "Eine Sicherung läuft bereits oder ist angefordert.")
    # Exklusiv ("x"), wie bei trigger-update: zwei gleichzeitige Aufrufe, nur einer gewinnt.
    try:
        os.makedirs(os.path.dirname(sicherung_svc.TRIGGER), exist_ok=True)
        with open(sicherung_svc.TRIGGER, "x") as f:
            f.write(datetime.now(timezone.utc).isoformat())
    except FileExistsError as exc:
        raise HTTPException(409, "Eine Sicherung läuft bereits oder ist angefordert.") from exc
    except OSError as exc:
        logger.error("Cannot write backup trigger file %s: %s", sicherung_svc.TRIGGER, exc)
        raise HTTPException(
            503,
            "Die Sicherung konnte nicht angestoßen werden: Das Update-Volume ist nicht "
            "beschreibbar. Der Updater repariert die Rechte automatisch beim "
            "nächsten Lauf — bitte in wenigen Minuten erneut versuchen.",
        ) from exc
    await audit.record(
        db, audit.BACKUP_TRIGGERED, request=request, actor_id=current.id,
        actor_email=current.email, target_type="backup",
    )
    return {"status": "triggered"}


@router.post("/sicherung/hochladen", status_code=202)
async def sicherung_hochladen(
    request: Request,
    current: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    """Kopie außer Haus von Hand anstoßen (der Updater startet offsite.sh des Hosts)."""
    st = sicherung_svc.status(_sicherung_spiegel(), datetime.now(timezone.utc))["offsite"]
    if st["zustand"] == "nicht_eingerichtet":
        raise HTTPException(409, st["grund"] or "Die Kopie außer Haus ist nicht eingerichtet.")
    if st["laeuft"] or os.path.exists(sicherung_svc.OFFSITE_TRIGGER):
        raise HTTPException(409, "Ein Upload läuft bereits oder ist angefordert.")
    try:
        os.makedirs(os.path.dirname(sicherung_svc.OFFSITE_TRIGGER), exist_ok=True)
        with open(sicherung_svc.OFFSITE_TRIGGER, "x") as f:
            f.write(datetime.now(timezone.utc).isoformat())
    except FileExistsError as exc:
        raise HTTPException(409, "Ein Upload läuft bereits oder ist angefordert.") from exc
    except OSError as exc:
        logger.error("Cannot write offsite trigger file %s: %s", sicherung_svc.OFFSITE_TRIGGER, exc)
        raise HTTPException(
            503,
            "Der Upload konnte nicht angestoßen werden: Das Update-Volume ist nicht "
            "beschreibbar. Der Updater repariert die Rechte automatisch beim "
            "nächsten Lauf — bitte in wenigen Minuten erneut versuchen.",
        ) from exc
    await audit.record(
        db, audit.OFFSITE_TRIGGERED, request=request, actor_id=current.id,
        actor_email=current.email, target_type="backup",
    )
    return {"status": "triggered"}


@router.get("/update-log")
async def stream_update_log(
    token: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
    """SSE stream of the live updater log.

    Uses a token query-param because browser EventSource cannot set headers.
    The token must be a valid superadmin JWT.
    """
    # Validate token — require superadmin.  Re-check the DB so a revoked or
    # demoted admin cannot keep streaming after token_version is bumped or the
    # is_superadmin flag is cleared.
    # decode_stream_token rejects mfa_pending tokens and accepts a short-lived
    # stream ticket; the DB re-check below still ensures the account is active,
    # is (still) superadmin and the token version is current.
    token_data = decode_stream_token(token)
    if not token_data.is_superadmin:
        raise HTTPException(403, "Superadmin required")
    db_result = await db.execute(select(User).where(User.id == token_data.user_id))
    db_user = db_result.scalar_one_or_none()
    if not db_user or not db_user.is_active:
        raise HTTPException(401, "Invalid token")
    if not db_user.is_superadmin:
        raise HTTPException(403, "Superadmin required")
    if token_data.token_version != db_user.token_version:
        raise HTTPException(401, "Session expired — please log in again")

    async def log_generator():
        offset = 0
        # Stream for at most 15 minutes
        deadline = asyncio.get_event_loop().time() + 900
        done_phrases = ("Update complete", "Update failed", "Deploy failed", "update failed")

        yield "retry: 2000\n\n"  # reconnect interval hint

        # Keep the connection alive — send a comment every 20s if quiet
        last_activity = asyncio.get_event_loop().time()

        while asyncio.get_event_loop().time() < deadline:
            try:
                with open(LOG_FILE, "r", errors="replace") as f:
                    f.seek(offset)
                    chunk = f.read()
                    if chunk:
                        offset += len(chunk.encode("utf-8", errors="replace"))
                        last_activity = asyncio.get_event_loop().time()
                        for line in chunk.splitlines():
                            # Send every non-empty line (skip truly blank lines)
                            if line.strip():
                                yield f"data: {line}\n\n"
                            # Signal end when a terminal phrase appears
                            if any(p in line for p in done_phrases):
                                yield "event: done\ndata: \n\n"
                                return
            except FileNotFoundError:
                pass

            # Keep-alive comment if silent for > 20s (prevents proxy timeouts)
            if asyncio.get_event_loop().time() - last_activity > 20:
                yield ": keepalive\n\n"
                last_activity = asyncio.get_event_loop().time()

            await asyncio.sleep(0.5)

        yield "event: done\ndata: timeout\n\n"

    return StreamingResponse(
        log_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # disable Nginx/Caddy buffering
        },
    )


# ── SMTP Settings ─────────────────────────────────────────────────────────────

SMTP_KEYS = ["smtp.host", "smtp.port", "smtp.username", "smtp.password",
             "smtp.from_email", "smtp.from_name", "smtp.use_tls"]


class SmtpConfig(BaseModel):
    host: str = ""
    port: int = 587
    username: str = ""
    password: str = ""
    from_email: str = ""
    from_name: str = "ConvoyPlan"
    use_tls: str = "starttls"   # "starttls" | "ssl" | "false"


class SmtpConfigResponse(BaseModel):
    host: str
    port: int
    username: str
    password_set: bool          # never expose actual password
    from_email: str
    from_name: str
    use_tls: str
    configured: bool


@router.get("/settings/smtp", response_model=SmtpConfigResponse)
async def get_smtp_settings(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    result = await db.execute(
        select(SystemSetting).where(SystemSetting.key.in_(SMTP_KEYS))
    )
    rows = {r.key: r.value for r in result.scalars().all()}
    host = rows.get("smtp.host", "")
    return SmtpConfigResponse(
        host=host,
        port=int(rows.get("smtp.port", "587")),
        username=rows.get("smtp.username", ""),
        password_set=bool(rows.get("smtp.password", "")),
        from_email=rows.get("smtp.from_email", ""),
        from_name=rows.get("smtp.from_name", "ConvoyPlan"),
        use_tls=rows.get("smtp.use_tls", "starttls"),
        configured=bool(host),
    )


@router.put("/settings/smtp", status_code=204)
async def update_smtp_settings(
    data: SmtpConfig,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    werte = {
        "smtp.host": data.host,
        "smtp.port": str(data.port),
        "smtp.username": data.username,
        "smtp.from_email": data.from_email,
        "smtp.from_name": data.from_name,
        "smtp.use_tls": data.use_tls,
    }
    # Das Formular verspricht „leer lassen = nicht ändern" und schickt das
    # Passwort deshalb leer, solange niemand eines eintippt. Bis hierher löschte
    # jedes Speichern ohne neues Passwort das gespeicherte.
    if data.password:
        werte["smtp.password"] = data.password
    await save_smtp_settings(db, werte)


@router.post("/settings/smtp/test")
async def smtp_test(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    result = await test_smtp_connection(db)
    if not result["ok"]:
        raise HTTPException(400, result["error"])
    return {"status": "ok"}


# ── Rückläufer (IMAP) ─────────────────────────────────────────────────────────
#
# Die Auswertung selbst läuft im Retention-Durchgang (stündlich,
# services/bounces.py); hier stehen Zugang, Stand, ein Abruf von Hand und die
# Sperrliste.


class ImapConfig(BaseModel):
    host: str = ""
    port: int = 993
    username: str = ""
    # Leer = bisheriges behalten (bzw. das SMTP-Passwort, wenn keines gesetzt ist).
    password: str = ""
    use_tls: Literal["ssl", "starttls", "false"] = "ssl"
    folder: str = "INBOX"


class ImapConfigResponse(BaseModel):
    host: str
    port: int
    username: str
    password_set: bool
    use_tls: str
    folder: str
    configured: bool
    letzter_lauf: str | None
    letzter_fehler: str | None
    letzte_sperren: int | None


class EmailSperreResponse(BaseModel):
    id: uuid.UUID
    email: str
    status: str
    diagnose: str | None
    erstmals_at: datetime
    zuletzt_at: datetime
    anzahl: int

    model_config = {"from_attributes": True}


@router.get("/settings/imap", response_model=ImapConfigResponse)
async def get_imap_settings(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    result = await db.execute(
        select(SystemSetting).where(SystemSetting.key.in_(bounces.IMAP_SCHLUESSEL + bounces.STAND_SCHLUESSEL))
    )
    rows = {r.key: r.value for r in result.scalars().all()}
    use_tls = rows.get("imap.use_tls", "ssl") or "ssl"
    try:
        letzte = int(rows["imap.letzte_sperren"]) if rows.get("imap.letzte_sperren") else None
    except ValueError:
        letzte = None
    return ImapConfigResponse(
        host=rows.get("imap.host", ""),
        port=int(rows.get("imap.port") or (993 if use_tls == "ssl" else 143)),
        username=rows.get("imap.username", ""),
        password_set=bool(rows.get("imap.password", "")),
        use_tls=use_tls,
        folder=rows.get("imap.folder", "") or "INBOX",
        configured=bool(rows.get("imap.host", "").strip()),
        letzter_lauf=rows.get("imap.letzter_lauf") or None,
        letzter_fehler=rows.get("imap.letzter_fehler") or None,
        letzte_sperren=letzte,
    )


@router.put("/settings/imap", status_code=204)
async def update_imap_settings(
    data: ImapConfig,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    await bounces.einstellungen_speichern(db, {
        "imap.host": data.host.strip(),
        "imap.port": str(data.port),
        "imap.username": data.username.strip(),
        "imap.use_tls": data.use_tls,
        "imap.folder": data.folder.strip() or "INBOX",
    }, data.password or None)
    await audit.record(
        db, "settings.imap.updated", request=request, actor_id=current.id,
        actor_email=current.email, detail={"host": data.host.strip() or None},
    )


@router.post("/settings/imap/test")
async def imap_test(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    z = await bounces.zugang(db)
    if z is None:
        raise HTTPException(400, "Kein IMAP-Host konfiguriert")
    try:
        await asyncio.to_thread(bounces.verbindung_testen, z)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, bounces.fehlertext(exc))
    return {"status": "ok"}


@router.post("/settings/imap/abrufen")
async def imap_abrufen(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """Ein Durchgang sofort statt beim nächsten Retention-Lauf."""
    ergebnis = await bounces.durchgang(db)
    if not ergebnis["konfiguriert"]:
        raise HTTPException(400, "Kein IMAP-Host konfiguriert")
    if ergebnis["fehler"]:
        raise HTTPException(502, ergebnis["fehler"])
    return {"gesperrt": ergebnis["gesperrt"]}


class AltbestandEintragResponse(BaseModel):
    email: str
    status: str
    diagnose: str | None
    zuletzt: datetime | None
    anzahl: int
    bekannt_als: list[str]
    schon_gesperrt: bool


class AltbestandSperren(BaseModel):
    adressen: list[str] = Field(..., min_length=1, max_length=bounces.MAX_ALTBESTAND)


@router.post("/settings/imap/altbestand", response_model=list[AltbestandEintragResponse])
async def imap_altbestand(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """Vorschau: Rückläufer von vor der Kopfzeile, die sperren dürften. Sperrt nichts.

    POST statt GET, weil der Aufruf das Postfach abfragt.
    """
    try:
        return await bounces.altbestand(db)
    except bounces.AltbestandFehler as exc:
        raise HTTPException(exc.status_code, str(exc))


@router.post("/settings/imap/altbestand/sperren")
async def imap_altbestand_sperren(
    data: AltbestandSperren,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    """Sperrt aus der Auswahl, was eine erneute Prüfung des Postfachs bestätigt."""
    try:
        neu = await bounces.altbestand_sperren(db, set(data.adressen))
    except bounces.AltbestandFehler as exc:
        raise HTTPException(exc.status_code, str(exc))
    if neu:
        await audit.record(
            db, "email.sperre.altbestand", request=request, actor_id=current.id,
            actor_email=current.email, detail={"emails": neu},
        )
    return {"gesperrt": len(neu), "adressen": neu}


@router.get("/email-sperren", response_model=list[EmailSperreResponse])
async def list_email_sperren(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    result = await db.execute(select(EmailSperre).order_by(EmailSperre.zuletzt_at.desc()))
    return result.scalars().all()


@router.delete("/email-sperren/{sperre_id}", status_code=204)
async def delete_email_sperre(
    sperre_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    """Entsperren: Postfach wieder da, Tippfehler im Konto korrigiert.

    Kommt danach wieder ein Rückläufer, wird die Adresse erneut gesperrt.
    """
    sperre = await db.get(EmailSperre, sperre_id)
    if sperre is None:
        raise HTTPException(404, "Nicht gefunden")
    adresse = sperre.email
    await db.delete(sperre)
    await db.commit()
    await audit.record(
        db, "email.sperre.removed", request=request, actor_id=current.id,
        actor_email=current.email, detail={"email": adresse},
    )


# ── Send password email ───────────────────────────────────────────────────────


@router.post("/users/{user_id}/send-password", status_code=202)
async def send_user_password(
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """Generate a new password, update the user, and email credentials."""
    result = await db.execute(
        select(User)
        .options(selectinload(User.org_memberships).selectinload(UserOrganization.organization))
        .where(User.id == user_id)
    )
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(404, "User not found")

    new_password = generate_password()
    user.hashed_password = bcrypt.hashpw(new_password.encode(), bcrypt.gensalt()).decode()
    user.token_version += 1  # revoke the user's existing sessions
    await db.commit()

    # Pick login URL: first org login page if member, else superadmin/root.
    first_org = user.org_memberships[0].organization if user.org_memberships else None
    login_url = build_login_url(
        settings.app_base_url,
        org_slug=first_org.slug if first_org else None,
        is_superadmin=user.is_superadmin,
    )

    try:
        await send_password_email(
            db=db,
            recipient_email=user.email,
            recipient_name=user.full_name,
            password=new_password,
            login_url=login_url,
        )
    except email_svc.AdresseGesperrt as e:
        # Vor ValueError: Die Sperre ist kein Konfigurationsfehler, und der
        # Superadmin soll lesen, warum und wo er sie aufhebt.
        raise HTTPException(409, str(e))
    except ValueError as e:
        logger.warning("Password email validation error: %s", e)
        raise HTTPException(400, "E-Mail-Konfiguration ungültig")
    except Exception as e:
        logger.warning("Failed to send password email: %s", e)
        logger.error("Failed to send password e-mail to user %s: %s", user.id, e)
        raise HTTPException(502, "E-Mail konnte nicht gesendet werden")

    return {"status": "sent", "email": user.email}


@router.post("/users/{user_id}/reset-password")
async def reset_user_password(
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """Generate a new password, update the user, and return the plaintext password
    so the admin can communicate it manually (without sending an email)."""
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(404, "User not found")

    new_password = generate_password()
    user.hashed_password = bcrypt.hashpw(new_password.encode(), bcrypt.gensalt()).decode()
    user.token_version += 1  # revoke the user's existing sessions
    await db.commit()

    return {"password": new_password, "email": user.email}


@router.post("/users/{user_id}/reset-mfa")
async def reset_user_mfa(
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """Clear MFA secret and disable MFA so a locked-out user can log in again."""
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(404, "User not found")

    user.mfa_enabled = False
    user.mfa_secret = None
    user.token_version += 1  # revoke the user's existing sessions
    await db.commit()
    return {"status": "reset"}


# ── Audit log ─────────────────────────────────────────────────────────────────


class AuditLogEntry(BaseModel):
    id: uuid.UUID
    created_at: datetime
    action: str
    actor_email: str | None
    org_id: uuid.UUID | None
    target_type: str | None
    target_id: str | None
    ip: str | None
    detail: dict | None


@router.get("/audit-log", response_model=list[AuditLogEntry])
async def list_audit_log(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
    action: str | None = Query(None, description="Filter by action, e.g. auth.login.failure"),
    limit: int = Query(100, ge=1, le=500),
):
    """Return the most recent audit-log entries (newest first), superadmin only."""
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)
    if action:
        stmt = select(AuditLog).where(AuditLog.action == action).order_by(
            AuditLog.created_at.desc()
        ).limit(limit)
    result = await db.execute(stmt)
    rows = result.scalars().all()
    return [
        AuditLogEntry(
            id=r.id, created_at=r.created_at, action=r.action, actor_email=r.actor_email,
            org_id=r.org_id, target_type=r.target_type, target_id=r.target_id,
            ip=r.ip, detail=r.detail,
        )
        for r in rows
    ]


# ── Betroffenenrechte (DSGVO Art. 15 / 17) ──────────────────────────────────────


@router.get("/users/{user_id}/export")
async def export_user_data(
    user_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    """Export all personal data held about a user as a JSON bundle (Art. 15).
    Secrets (password hash, MFA secret, tokens) are deliberately omitted."""
    result = await db.execute(
        select(User)
        .options(selectinload(User.org_memberships).selectinload(UserOrganization.organization))
        .where(User.id == user_id)
    )
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(404, "User not found")

    vehicles = (await db.execute(select(Vehicle).where(Vehicle.owner_id == user_id))).scalars().all()
    convoys = (await db.execute(select(Convoy).where(Convoy.owner_id == user_id))).scalars().all()
    share_links = (
        await db.execute(select(ConvoyShareLink).where(ConvoyShareLink.created_by_id == user_id))
    ).scalars().all()
    audit_rows = (
        await db.execute(
            select(AuditLog).where(AuditLog.actor_id == user_id).order_by(AuditLog.created_at.desc())
        )
    ).scalars().all()
    passkeys = (
        await db.execute(select(Passkey).where(Passkey.user_id == user_id).order_by(Passkey.created_at))
    ).scalars().all()

    bundle = {
        "exported_at": datetime.now(timezone.utc),
        "user": {
            "id": user.id,
            "email": user.email,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "is_active": user.is_active,
            "is_superadmin": user.is_superadmin,
            "mfa_enabled": user.mfa_enabled,
            "created_at": user.created_at,
        },
        "organizations": [
            {"org_id": m.organization.id, "name": m.organization.name, "role": m.role}
            for m in user.org_memberships if m.organization is not None
        ],
        "vehicles": [
            {
                "id": v.id, "name": v.name, "callsign": v.callsign,
                "license_plate": v.license_plate, "convoy_role": v.convoy_role,
                "height_cm": v.height_cm, "weight_kg": v.weight_kg, "axle_load_kg": v.axle_load_kg,
                "width_cm": v.width_cm, "length_cm": v.length_cm,
                "org_id": v.org_id,
            }
            for v in vehicles
        ],
        "convoys": [
            {
                "id": c.id, "name": c.name, "organization": c.organization,
                "organization_id": c.organization_id, "status": c.status,
                "start_time": c.start_time, "created_at": c.created_at,
            }
            for c in convoys
        ],
        "share_links_created": [
            {
                "id": s.id, "convoy_id": s.convoy_id, "slug": s.slug, "scope": s.scope,
                "created_at": s.created_at, "last_accessed_at": s.last_accessed_at,
                "access_count": s.access_count, "revoked": s.revoked,
            }
            for s in share_links
        ],
        # Ohne Kennung und öffentlichen Schlüssel: beides sagt über die Person
        # nichts, was die Liste nicht schon sagt.
        "passkeys": [
            {
                "id": p.id, "name": p.name, "backed_up": p.backed_up,
                "created_at": p.created_at, "last_used_at": p.last_used_at,
            }
            for p in passkeys
        ],
        "audit_log": [
            {
                "id": a.id, "created_at": a.created_at, "action": a.action,
                "target_type": a.target_type, "target_id": a.target_id,
                "ip": a.ip, "detail": a.detail,
            }
            for a in audit_rows
        ],
    }

    await audit.record(
        db, "user.data_exported", request=request, actor_id=current.id,
        actor_email=current.email, target_type="user", target_id=user_id,
    )
    return bundle


@router.delete("/users/{user_id}/data", status_code=204)
async def erase_user_data(
    user_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    """Erase a user (Art. 17): delete the user + cascaded data, but *pseudonymise*
    the append-only audit trail instead of deleting it (security evidence is kept
    under the retention policy; see docs/iso-t5-retention-plan.md)."""
    if user_id == current.id:
        raise HTTPException(400, "Cannot erase yourself")
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(404, "User not found")

    # Pseudonymise the user's audit entries (keep actor_id reference + actions).
    await db.execute(
        update(AuditLog)
        .where(AuditLog.actor_id == user_id)
        .values(actor_email=None, ip=None, user_agent=None)
    )
    karten = await aktionsseite_presse_karte.vor_dem_loeschen(db, await _eigene_orgs(db, user_id))
    await db.delete(user)
    await db.commit()

    await audit.record(
        db, "user.data_erased", request=request, actor_id=current.id,
        actor_email=current.email, target_type="user", target_id=user_id,
        detail={"audit_pseudonymized": True},
    )
    await aktionsseite_presse_karte.nach_dem_loeschen(karten)


# ── MCP-Server ────────────────────────────────────────────────────────────────
#
# Verwaltung der KI-Schnittstelle: Status, registrierte Clients und die daraus
# entstandenen Verbindungen. Superadmin-only wie der übrige Admin-Router.
#
# Der Plan sah zusätzlich einen Zugang für Org-Admins auf die eigene
# Organisation vor. Das ist hier bewusst nicht umgesetzt: /api/admin/* ist
# durchgehend superadmin-gesichert, und eine zweite, org-bezogene Oberfläche
# wäre eine eigene Änderung mit eigener Abwägung — halb gebaut wäre sie
# schlechter als gar nicht. Ein Org-Admin, der eine Verbindung trennen will,
# wendet sich bis dahin an den Betreiber; ein Benutzer kann seine eigene
# Verbindung jederzeit im Client löschen und über /revoke widerrufen lassen.


class McpStatusResponse(BaseModel):
    # Der *geltende* Zustand: die Einstellung aus der Datenbank schlägt die
    # Umgebungsvariable. Bis zum Laufzeitschalter war das schlicht
    # settings.mcp_enabled.
    enabled: bool
    # Woher der geltende Zustand kommt ("db" | "env") und was in der
    # Umgebung steht. Ohne beides sähe jemand im Portal einen Schalter und
    # wüsste nicht, warum er nach einem Neustart wieder anders steht.
    source: str
    env_enabled: bool
    allow_dcr: bool
    # Client ID Metadata Documents: der zweite Schalter. Mit denselben drei
    # Angaben wie oben, aus demselben Grund — wer im Portal einen Haken
    # setzt, soll sehen, ob er gerade die Umgebung überstimmt.
    allow_cimd: bool
    cimd_source: str
    env_allow_cimd: bool
    # Die Adresse, die ein Client als Remote-MCP-Server einträgt.
    connection_url: str
    issuer_url: str
    access_token_ttl_minutes: int
    refresh_token_ttl_days: int
    tool_calls_per_minute: int
    registered_clients: int
    active_connections: int
    # Wie viele Organisationen die Schnittstelle nutzen — und wie viele es
    # überhaupt gibt. Der Instanzschalter allein sagt nichts darüber aus:
    # eingeschaltet heißt nur, dass es /mcp gibt, nicht dass jemand
    # teilnimmt (siehe services/org_mcp_policy.py).
    organizations_enabled: int
    organizations_total: int
    # Der Reverse Proxy. Ohne diese Angaben zeigte das Portal „An" samt
    # Verbindungsadresse, während von außen nichts erreichbar ist — der
    # Schalter mountet nur die Routen im Backend, ans Weiterleiten kommt er
    # nicht heran. Genau diese Lücke hat eine Instanz stillschweigend
    # unbrauchbar gemacht.
    #
    # None heißt „nicht feststellbar" (Caddys Admin-API antwortet nicht) und
    # ist nicht dasselbe wie False.
    proxy_routes_live: bool | None = None
    proxy_repairable: bool = False
    proxy_hint: str | None = None
    # Nur der Reparatur-Endpunkt füllt das: was der eben gedrückte Knopf
    # erreicht hat. Eine Reparatur kann gelingen, ohne dauerhaft zu sein,
    # und dann soll nicht bloß ein grüner Haken erscheinen.
    proxy_repair_note: str | None = None


class McpClientResponse(BaseModel):
    client_id: str
    # Selbstauskunft aus der Registrierung. Ungeprüft — bei Dynamic Client
    # Registration darf sich jeder registrieren, und der Name ist frei wählbar.
    client_name: str
    name_verified: bool
    redirect_uris: list[str]
    created_at: datetime
    last_used_at: datetime | None
    revoked: bool
    active_connections: int
    # Ob „Verwaiste entfernen" diese Zeile mitnähme: keine Tokens, keine
    # Codes, alt genug. Steht in der Antwort, damit das Portal zeigen kann,
    # was der Knopf tut, statt es hinterher an der Zahl ablesen zu lassen.
    orphaned: bool


class McpCleanupResponse(BaseModel):
    removed: int


class McpConnectionResponse(BaseModel):
    family_id: uuid.UUID
    client_id: str
    client_name: str
    user_id: uuid.UUID
    user_email: str | None
    organization_id: uuid.UUID
    organization_name: str | None
    scopes: list[str]
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime


class McpOrgPolicyResponse(BaseModel):
    """Was eine Organisation über die KI-Schnittstelle hergibt.

    Nur zum Ansehen. Einstellen kann es allein der Admin der Organisation
    (``api/routes/org_mcp.py``) — wer die Instanz betreibt, sieht *dass*
    eine Organisation teilnimmt und in welchem Umfang, entscheidet aber
    nicht über ihre Einsatzdaten. Genau dafür gibt es die zweite Ebene.
    """

    organization_id: uuid.UUID
    name: str
    slug: str
    is_demo: bool
    enabled: bool
    # Ob der Betreiber das Modul „KI-Zugriff" freigeschaltet hat. Ohne Freigabe
    # ist ``enabled`` false, gleich was die Organisation eingestellt hat.
    modul_freigegeben: bool = True
    scopes: list[str]
    bereiche: list[str]
    # Ob je etwas eingestellt wurde. Trennt „bewusst abgeschaltet" von
    # „nie angefasst" — bei einem Standard, der aus ist, sind das zwei
    # verschiedene Zustände und nur einer davon braucht ein Gespräch.
    konfiguriert: bool
    active_connections: int
    updated_at: datetime | None = None


def _mcp_models():
    """Die MCP-Modelle erst beim Aufruf importieren.

    Hält den Import-Graphen von admin.py frei von der MCP-Schicht, die
    ihrerseits das SDK lädt — auf einer Instanz mit abgeschaltetem MCP soll
    dafür kein Grund bestehen."""
    from app.models.oauth_client import OAuthClient
    from app.models.oauth_refresh_token import OAuthRefreshToken

    return OAuthClient, OAuthRefreshToken


def _app_client_id() -> str:
    from app.services.app_client import CLIENT_ID

    return CLIENT_ID


def _active_connection_filter(OAuthRefreshToken):
    """Was als „aktive Verbindung" zählt.

    Eine Verbindung ist eine Token-*Familie*, nicht ein einzelnes Token: die
    Tokens rotieren bei jeder Nutzung, die Verbindung bleibt dieselbe.
    Gezählt wird deshalb das jeweils jüngste, noch nicht rotierte Glied.

    Die Anmeldungen der Begleit-App zählen nicht mit: sie laufen über
    dieselben Tabellen, sind aber keine KI-Verbindung."""
    from app.services.app_client import CLIENT_ID as APP_CLIENT_ID

    return and_(
        OAuthRefreshToken.revoked.is_(False),
        OAuthRefreshToken.rotated_at.is_(None),
        OAuthRefreshToken.expires_at > datetime.now(timezone.utc),
        OAuthRefreshToken.client_id != APP_CLIENT_ID,
    )


@router.get("/mcp/status", response_model=McpStatusResponse)
async def mcp_status(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """Zustand der KI-Schnittstelle und die Adresse zum Verbinden."""
    from app.services import caddy_config, mcp_config, oauth_tokens

    OAuthClient, OAuthRefreshToken = _mcp_models()
    db_wert = await mcp_config.get_mcp_enabled_setting(db)
    cimd_wert = await mcp_config.get_cimd_setting(db)

    clients = await db.scalar(
        select(func.count()).select_from(OAuthClient).where(
            OAuthClient.revoked.is_(False), OAuthClient.client_id != _app_client_id()
        )
    )
    connections = await db.scalar(
        select(func.count(func.distinct(OAuthRefreshToken.family_id))).where(
            _active_connection_filter(OAuthRefreshToken)
        )
    )
    from app.models.org_mcp_policy import OrganizationMcpPolicy

    orgs_gesamt = await db.scalar(select(func.count()).select_from(Organization))
    orgs_aktiv = await db.scalar(
        select(func.count())
        .select_from(OrganizationMcpPolicy)
        .join(Organization, Organization.id == OrganizationMcpPolicy.organization_id)
        .where(OrganizationMcpPolicy.enabled.is_(True))
    )

    befund = await caddy_config.diagnose_proxy(db)
    return McpStatusResponse(
        proxy_routes_live=befund.routen_aktiv,
        proxy_repairable=befund.reparierbar,
        proxy_hint=_proxy_hinweis(befund),
        enabled=db_wert == "true" if db_wert is not None else settings.mcp_enabled,
        source="db" if db_wert is not None else "env",
        env_enabled=settings.mcp_enabled,
        allow_cimd=cimd_wert == "true" if cimd_wert is not None else settings.mcp_allow_cimd,
        cimd_source="db" if cimd_wert is not None else "env",
        env_allow_cimd=settings.mcp_allow_cimd,
        allow_dcr=settings.mcp_allow_dcr,
        connection_url=oauth_tokens.public_resource_url(),
        issuer_url=oauth_tokens.issuer_url(),
        access_token_ttl_minutes=settings.mcp_access_token_ttl_minutes,
        refresh_token_ttl_days=settings.mcp_refresh_token_ttl_days,
        tool_calls_per_minute=settings.mcp_tool_calls_per_minute,
        registered_clients=clients or 0,
        active_connections=connections or 0,
        organizations_enabled=orgs_aktiv or 0,
        organizations_total=orgs_gesamt or 0,
    )


def _proxy_hinweis(befund) -> str | None:
    """Was der Betreiber über den Proxy wissen muss — oder None, wenn alles passt.

    Der Text landet unverändert im Portal, formuliert also für jemanden, der
    gerade den Schalter umgelegt hat und nicht weiß, warum trotzdem nichts
    geht."""
    if befund.routen_aktiv is True:
        if befund.persistierte_datei and befund.datei_hat_routen is False:
            return (
                "Der Reverse Proxy leitet die MCP-Pfade zwar ans Backend, seine "
                "hinterlegte Konfiguration kennt sie aber nicht — ein Neustart "
                "des Caddy-Containers verliert sie wieder. „Proxy reparieren\u201c "
                "versucht erneut, sie dauerhaft zu hinterlegen."
            )
        return None
    if befund.routen_aktiv is None:
        return (
            "Der Zustand des Reverse Proxy lässt sich nicht feststellen — Caddys "
            "Admin-API antwortet nicht. Die Schnittstelle kann trotzdem "
            "funktionieren; prüfen lässt es sich mit einem Aufruf von außen."
        )
    if not befund.setup_werte_vorhanden:
        return (
            "Der Reverse Proxy leitet die MCP-Pfade nicht ans Backend, und die "
            "Setup-Werte (Domain, TLS-Modus) stehen nicht in der Datenbank — "
            "daraus lässt sich keine Konfiguration erzeugen. Bitte den "
            "Setup-Assistenten erneut durchlaufen."
        )
    if not befund.persistierte_datei:
        return (
            "Der Reverse Proxy leitet die MCP-Pfade nicht ans Backend. Er läuft "
            "mit der Konfiguration, die sein Container beim Start erzeugt hat, "
            "und die stammt aus der Zeit vor dieser Schnittstelle. „Proxy "
            "reparieren\u201c schreibt eine dauerhafte Konfiguration und lädt sie "
            "sofort nach."
        )
    return (
        "Der Reverse Proxy leitet die MCP-Pfade nicht ans Backend. Seine "
        "hinterlegte Konfiguration stammt aus der Zeit vor dieser "
        "Schnittstelle. „Proxy reparieren\u201c erneuert sie und lädt sie sofort nach."
    )


@router.post("/mcp/proxy-repair", response_model=McpStatusResponse)
async def repair_mcp_proxy(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    """Die MCP-Pfade im Reverse Proxy herstellen — ohne Zugriff auf den Server.

    Schreibt eine frische Proxy-Konfiguration und lädt sie über Caddys
    Admin-API nach. Beides ist nötig: das Laden wirkt sofort, die Datei sorgt
    dafür, dass es einen Neustart übersteht.

    Bewusst ein eigener Knopf und nicht etwas, das beim Start passiert: die
    Instanz bekommt dadurch eine dauerhaft hinterlegte Proxy-Konfiguration,
    und das ist eine Änderung an ihrer Betriebsweise, die jemand entscheiden
    soll."""
    from app.services import caddy_config

    ergebnis = await caddy_config.repair_mcp_routes(db)
    await audit.record(
        db, "admin.mcp.proxy_repaired", request=request, actor_id=current.id,
        actor_email=current.email,
        detail={
            "erfolg": ergebnis.erfolg,
            "dauerhaft": ergebnis.dauerhaft,
            "begruendung": ergebnis.meldung,
        },
    )
    if not ergebnis.erfolg:
        raise HTTPException(status_code=503, detail=ergebnis.meldung)
    status = await mcp_status(db=db, _=current)
    # Auch der gelungene Fall bekommt seinen Satz: „erreichbar, aber nicht
    # hinterlegt" sähe sonst wie ein vollständiger Erfolg aus.
    status.proxy_repair_note = ergebnis.meldung
    return status


class McpToggleRequest(BaseModel):
    enabled: bool


@router.put("/settings/mcp", response_model=McpStatusResponse)
async def update_mcp_enabled(
    data: McpToggleRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    """Die KI-Schnittstelle ein- oder ausschalten — ohne Neustart.

    Wirkt sofort und vollständig: eingeschaltet werden die Routen angehängt,
    ausgeschaltet wieder entfernt. Danach gibt es ``/mcp`` und die
    Well-Known-Dokumente nicht als 404 eines Handlers, sondern gar nicht.

    **Was das Ausschalten nicht tut:** bereits ausgestellte Zugriffstokens
    ungültig machen. Die laufen ins Leere, weil der Endpunkt fehlt, bleiben
    aber Tokens. Wer sie wirklich loswerden will, trennt die Verbindungen im
    Reiter MCP — das steht auch im Portal neben dem Schalter."""
    from app.mcp import mount as mcp_mount
    from app.services import caddy_config, mcp_config

    await mcp_config.set_mcp_enabled(db, data.enabled)
    geaendert = await mcp_mount.zustand_anwenden()

    # Beim Einschalten den vorhandenen Retrofit anstoßen: er erneuert eine
    # hinterlegte Proxy-Konfiguration, der die MCP-Pfade fehlen. Dasselbe
    # läuft beim Backend-Start, hier greift es ohne Neustart. Schlägt es
    # fehl, bleibt der Schalter trotzdem umgelegt — der Status sagt dann,
    # woran es liegt, statt die Einstellung zu verweigern.
    if data.enabled:
        try:
            await caddy_config.ensure_caddyfile_current(db)
        except Exception:
            logger.warning("Proxy-Auffrischung beim Einschalten fehlgeschlagen", exc_info=True)
    await audit.record(
        db, "admin.settings.mcp_updated", request=request, actor_id=current.id,
        actor_email=current.email,
        detail={"enabled": data.enabled, "wirksam": geaendert},
    )
    return await mcp_status(db=db, _=current)


@router.put("/settings/mcp/cimd", response_model=McpStatusResponse)
async def update_mcp_allow_cimd(
    data: McpToggleRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    """Ausweis per Metadatendokument erlauben oder verbieten — ohne Neustart.

    Eingeschaltet darf sich ein Programm mit einer HTTPS-Adresse ausweisen,
    unter der sein Metadatendokument liegt, statt sich vorher zu registrieren.
    OpenAI bevorzugt diesen Weg für ChatGPT; ohne ihn bleibt die
    Selbstregistrierung (DCR), die weiterhin funktioniert.

    **Was dabei mitgekauft wird:** Diese Instanz ruft dann eine Adresse ab,
    die der Anfragende bestimmt. ``app/services/safe_fetch.py`` hält das eng
    (nur HTTPS, keine privaten oder Link-Local-Adressen, keine
    Weiterleitungen, harte Zeitgrenzen, Größenlimit); DNS-Rebinding bleibt
    als Restrisiko. Wer das nicht tragen will, lässt den Schalter aus.

    Ausschalten wirkt sofort: die Prüfung steht **vor** dem Zwischenspeicher,
    ein bereits abgerufenes Dokument hilft danach niemandem mehr. Bestehende
    Verbindungen bleiben bestehen — sie hängen an ihren Tokens, nicht am
    Ausweisweg. Wer auch die loswerden will, trennt sie im Reiter MCP."""
    from app.services import mcp_config

    await mcp_config.set_cimd_allowed(db, data.enabled)
    await audit.record(
        db, "admin.settings.mcp_cimd_updated", request=request, actor_id=current.id,
        actor_email=current.email,
        detail={"enabled": data.enabled},
    )
    return await mcp_status(db=db, _=current)


@router.get("/mcp/clients", response_model=list[McpClientResponse])
async def list_mcp_clients(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """Die registrierten MCP-Clients, neueste zuerst."""
    OAuthClient, OAuthRefreshToken = _mcp_models()

    rows = (
        await db.execute(
            select(OAuthClient)
            # Der App-Client ist kein MCP-Client und lässt sich hier weder
            # sperren noch löschen — er steht im Code (services/app_client.py).
            .where(OAuthClient.client_id != _app_client_id())
            .order_by(OAuthClient.created_at.desc())
        )
    ).scalars().all()

    counts = dict(
        (
            await db.execute(
                select(
                    OAuthRefreshToken.client_id,
                    func.count(func.distinct(OAuthRefreshToken.family_id)),
                )
                .where(_active_connection_filter(OAuthRefreshToken))
                .group_by(OAuthRefreshToken.client_id)
            )
        ).all()
    )
    verwaist = await _orphaned_client_ids(db)

    return [
        McpClientResponse(
            client_id=row.client_id,
            client_name=row.client_name or "(ohne Namen)",
            # Immer False, und das bleibt so: der Name stammt aus der
            # Registrierung. Das Feld existiert, damit die Oberfläche ihn gar
            # nicht erst vertrauenswürdig darstellen *kann*.
            name_verified=False,
            redirect_uris=list(row.redirect_uris or []),
            created_at=row.created_at,
            last_used_at=row.last_used_at,
            revoked=row.revoked,
            active_connections=counts.get(row.client_id, 0),
            orphaned=row.client_id in verwaist,
        )
        for row in rows
    ]


def _orphan_cutoff() -> datetime:
    """Ab wann eine Registrierung im Portal als verwaist gilt."""
    from app.services import retention

    return datetime.now(timezone.utc) - timedelta(
        hours=retention.ORPHAN_CLIENT_MANUAL_GRACE_HOURS
    )


async def _orphaned_client_ids(db: AsyncSession) -> set[str]:
    """Die client_ids, die „Verwaiste entfernen" jetzt löschen würde.

    Dieselbe Bedingung wie der Aufräum-Endpunkt und wie der nächtliche
    Durchgang — deshalb aus ``retention`` geholt und nicht hier noch einmal
    formuliert. Zwei Fassungen derselben Regel liefen unweigerlich
    auseinander, und die Oberfläche zeigte dann etwas anderes an, als der
    Knopf tut."""
    from app.services import retention

    OAuthClient, _OAuthRefreshToken = _mcp_models()
    rows = await db.execute(
        select(OAuthClient.client_id).where(retention.orphan_client_filter(_orphan_cutoff()))
    )
    return set(rows.scalars().all())


@router.post("/mcp/clients/cleanup", response_model=McpCleanupResponse)
async def cleanup_mcp_clients(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    """Verwaiste Registrierungen entfernen.

    Bei Selbstregistrierung legt **jeder** Verbindungsversuch eine Zeile an,
    auch der abgebrochene. Ein Programm, das sich bei jedem Anlauf neu
    registriert, hinterlässt entsprechend viele — und sie stehen bleiben zu
    lassen wäre nicht nur unordentlich: in einer Liste aus Dutzenden
    Karteileichen sieht niemand mehr, welche Registrierung tatsächlich etwas
    trägt.

    Entfernt wird nur, woran nichts mehr hängt (keine Tokens, keine Codes)
    und was älter ist als die Karenzzeit — ein gerade laufender
    Verbindungsversuch soll den Knopf überleben. Nichts davon entzieht einen
    Zugang: eine Registrierung *ist* keiner. Dasselbe passiert ohnehin im
    nächtlichen Durchgang (``RETENTION_OAUTH_CLIENTS_DAYS``); der Knopf ist
    die ungeduldige Fassung davon."""
    from app.services import retention

    entfernt = await retention.purge_orphaned_oauth_clients(db, _orphan_cutoff())
    await db.commit()
    if entfernt:
        await audit.record(
            db,
            "mcp.clients.cleanup",
            request=request,
            actor_id=current.id,
            actor_email=current.email,
            detail={"entfernt": entfernt},
        )
    return McpCleanupResponse(removed=entfernt)


@router.delete("/mcp/clients/{client_id}", status_code=204)
async def revoke_mcp_client(
    client_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    """Einen Client sperren und alle seine Verbindungen trennen.

    Beides zusammen, nicht nur das eine: ein gesperrter Client, dessen
    Refresh-Tokens weiterleben, behielte seinen Zugang bis zu deren Ablauf."""
    from app.services import oauth_tokens

    OAuthClient, OAuthRefreshToken = _mcp_models()

    client = await db.get(OAuthClient, client_id)
    # Der App-Client steht nicht in der Liste und wird hier auch nicht
    # gesperrt: die Sperre in der Zeile läse ``get_client`` für ihn gar nicht,
    # sie sähe nur nach Wirkung aus. Abschalten: ``APP_OAUTH_ENABLED=false``.
    if client is None or client_id == _app_client_id():
        raise HTTPException(404, "Client nicht gefunden")

    familien = (
        await db.execute(
            select(func.distinct(OAuthRefreshToken.family_id)).where(
                OAuthRefreshToken.client_id == client_id
            )
        )
    ).scalars().all()
    for family_id in familien:
        await oauth_tokens.revoke_family(db, family_id, reason="Client im Adminportal gesperrt")

    client.revoked = True
    await db.commit()
    await audit.record(
        db,
        "mcp.client.revoked",
        request=request,
        actor_id=current.id,
        actor_email=current.email,
        target_type="oauth_client",
        target_id=client_id,
        detail={"client_name": client.client_name, "familien": len(familien)},
    )


@router.get("/mcp/organizations", response_model=list[McpOrgPolicyResponse])
async def list_mcp_organizations(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """Welche Organisationen die KI-Schnittstelle nutzen — und in welchem Umfang.

    **Alle** Organisationen, nicht nur die eingeschalteten. Eine Liste, die
    nur die Teilnehmer zeigt, beantwortet die häufigere Frage nicht: „warum
    kommt die Anbindung bei denen nicht zustande?" — die Antwort steht hier
    dann als Zeile mit „aus", statt dass jemand sie im Nichts sucht.

    Ohne Zeile in ``organization_mcp_policies`` gilt der Standard, und der
    ist aus. Deshalb ein LEFT JOIN und keine Abfrage über die Richtlinien:
    andernfalls fehlte genau die Mehrheit der Organisationen.

    Rein lesend. Einstellen kann es nur der Admin der Organisation.
    """
    from app.models.org_mcp_policy import OrganizationMcpPolicy
    from app.services import org_mcp_policy as policy_svc
    from app.services import org_module as org_module_svc

    _OAuthClient, OAuthRefreshToken = _mcp_models()

    # Verbindungen je Organisation in einem Zugriff statt einer Abfrage je
    # Zeile — bei dreißig Organisationen wären das dreißig Rundreisen.
    verbindungen = dict(
        (
            await db.execute(
                select(
                    OAuthRefreshToken.organization_id,
                    func.count(func.distinct(OAuthRefreshToken.family_id)),
                )
                .where(_active_connection_filter(OAuthRefreshToken))
                .group_by(OAuthRefreshToken.organization_id)
            )
        ).all()
    )

    zeilen = (
        await db.execute(
            select(Organization, OrganizationMcpPolicy)
            .join(
                OrganizationMcpPolicy,
                OrganizationMcpPolicy.organization_id == Organization.id,
                isouter=True,
            )
            # Wer teilnimmt, zuerst — danach alphabetisch. Die Liste wird im
            # Portal gelesen, um etwas zu finden, nicht um sie durchzugehen.
            .order_by(
                func.coalesce(OrganizationMcpPolicy.enabled, False).desc(),
                Organization.name,
            )
        )
    ).all()

    module = await org_module_svc.fuer_orgs(db, [org.id for org, _ in zeilen])
    antwort = []
    for org, zeile in zeilen:
        frei = module[org.id][org_module_svc.KI]
        policy = policy_svc.aus_zeile(zeile) if frei else policy_svc.AUS
        antwort.append(
            McpOrgPolicyResponse(
                organization_id=org.id,
                name=org.name,
                slug=org.slug,
                is_demo=org.is_demo,
                enabled=policy.enabled,
                modul_freigegeben=frei,
                scopes=list(policy.scopes),
                bereiche=list(policy.bereiche),
                konfiguriert=zeile is not None,
                active_connections=verbindungen.get(org.id, 0),
                updated_at=zeile.updated_at if zeile else None,
            )
        )
    return antwort


@router.get("/mcp/connections", response_model=list[McpConnectionResponse])
async def list_mcp_connections(
    org_id: uuid.UUID | None = Query(None),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """Die aktiven Verbindungen, optional auf eine Organisation eingegrenzt.

    Eine Zeile je Token-Familie — also je erteilter Zustimmung, nicht je
    ausgestelltem Token."""
    OAuthClient, OAuthRefreshToken = _mcp_models()

    query = (
        select(OAuthRefreshToken, OAuthClient.client_name, User.email, Organization.name)
        .join(OAuthClient, OAuthClient.client_id == OAuthRefreshToken.client_id)
        .join(User, User.id == OAuthRefreshToken.user_id, isouter=True)
        .join(
            Organization,
            Organization.id == OAuthRefreshToken.organization_id,
            isouter=True,
        )
        .where(_active_connection_filter(OAuthRefreshToken))
        .order_by(OAuthRefreshToken.created_at.desc())
    )
    if org_id is not None:
        query = query.where(OAuthRefreshToken.organization_id == org_id)

    return [
        McpConnectionResponse(
            family_id=token.family_id,
            client_id=token.client_id,
            client_name=client_name or "(ohne Namen)",
            user_id=token.user_id,
            user_email=user_email,
            organization_id=token.organization_id,
            organization_name=org_name,
            scopes=token.scopes.split(),
            created_at=token.created_at,
            last_used_at=token.last_used_at,
            expires_at=token.expires_at,
        )
        for token, client_name, user_email, org_name in (await db.execute(query)).all()
    ]


@router.delete("/mcp/connections/{family_id}", status_code=204)
async def disconnect_mcp_connection(
    family_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    """Eine Verbindung trennen.

    Widerruft die ganze Token-Familie. Ein bereits ausgegebenes Access-Token
    bleibt noch bis zu seinem Ablauf gültig (MCP_ACCESS_TOKEN_TTL_MINUTES,
    Standard 15 Minuten) — das ist der Preis zustandsloser Tokens und in
    wiki/MCP-Server.md benannt, nicht verschwiegen."""
    from app.services import oauth_tokens

    _OAuthClient, OAuthRefreshToken = _mcp_models()

    vorhanden = await db.scalar(
        select(func.count()).select_from(OAuthRefreshToken).where(
            OAuthRefreshToken.family_id == family_id
        )
    )
    if not vorhanden:
        raise HTTPException(404, "Verbindung nicht gefunden")

    org_id = await db.scalar(
        select(OAuthRefreshToken.organization_id).where(
            OAuthRefreshToken.family_id == family_id
        ).limit(1)
    )
    anzahl = await oauth_tokens.revoke_family(db, family_id, reason="Trennung im Adminportal")
    await db.commit()
    await audit.record(
        db,
        "mcp.connection.revoked",
        request=request,
        actor_id=current.id,
        actor_email=current.email,
        org_id=org_id,
        target_type="oauth_connection",
        target_id=str(family_id),
        detail={"tokens": anzahl},
    )
