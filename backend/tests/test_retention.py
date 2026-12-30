"""Tests for data retention (T5) and subject-rights endpoints (T5b)."""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from unittest.mock import AsyncMock, MagicMock

from app.api.deps import get_db, require_superadmin
from app.main import app
from app.services import retention


# ── Retention purge ──────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_run_all_returns_counts_and_audits(monkeypatch):
    db = AsyncMock()
    r_pos = MagicMock(); r_pos.rowcount = 3
    r_trail = MagicMock(); r_trail.rowcount = 6  # Verlaufspunkte der Aktionsseiten
    r_beitraege = MagicMock(); r_beitraege.rowcount = 2  # Beiträge der Aktionsseiten
    r_bcodes = MagicMock(); r_bcodes.rowcount = 1  # abgelaufene Codes für Gruppen und Presse
    r_audit = MagicMock(); r_audit.rowcount = 0
    r_links = MagicMock(); r_links.rowcount = 2
    r_hours = MagicMock(); r_hours.scalar_one_or_none.return_value = None  # session-hours setting unset
    r_demo = MagicMock(); r_demo.all.return_value = []  # no expired demo orgs
    r_cooldown = MagicMock(); r_cooldown.scalar_one_or_none.return_value = None  # cooldown setting unset
    r_origins = MagicMock(); r_origins.rowcount = 1  # one expired demo IP lock
    r_leads = MagicMock(); r_leads.rowcount = 4  # four contact rows past the retention window
    r_codes = MagicMock(); r_codes.rowcount = 5  # five expired OAuth authorization codes
    r_refresh = MagicMock(); r_refresh.rowcount = 1  # one rotated refresh token past the grace period
    r_clients = MagicMock(); r_clients.rowcount = 7  # sieben verwaiste Client-Registrierungen
    db.execute.side_effect = [
        r_pos, r_trail, r_beitraege, r_bcodes, r_audit, r_links, r_hours, r_demo, r_cooldown, r_origins, r_leads,
        r_codes, r_refresh, r_clients,
    ]

    recorded = []

    async def _spy(_db, action, **kwargs):
        recorded.append((action, kwargs.get("detail")))

    monkeypatch.setattr("app.services.retention.audit.record", _spy)
    # Der Mailversand hat eigene Tests; hier geht es um die Zählung der Purges.
    monkeypatch.setattr("app.services.retention.send_due_demo_followups", AsyncMock(return_value=2))
    # Ebenso die Rückläufer (tests/test_bounces.py): ein Fund, eine verfallene Sperre.
    monkeypatch.setattr(
        "app.services.retention.bounces.durchgang", AsyncMock(return_value={"gesperrt": 1})
    )
    monkeypatch.setattr(
        "app.services.retention.bounces.alte_sperren_loeschen", AsyncMock(return_value=1)
    )
    # Das Abrufprotokoll des Datenbezugs (tests/test_datenbezug.py).
    monkeypatch.setattr(
        "app.services.retention.datenbezug.alte_abrufe_loeschen", AsyncMock(return_value=3)
    )
    # Fahrtaufzeichnungen (tests/test_fahrtaufzeichnung_api.py): eigene Datenbankprobe.
    monkeypatch.setattr("app.services.retention.purge_fahrten", AsyncMock(return_value=4))
    # Verbindungsprotokoll (tests/test_verbindungsprotokoll.py): ebenso.
    monkeypatch.setattr("app.services.retention.purge_verbindungen", AsyncMock(return_value=2))

    counts = await retention.run_all(db)

    assert counts == {
        "demo_followups": 2,
        "bounces_gesperrt": 1, "email_sperren": 1,
        "positions": 3, "position_trail": 6, "fahrten": 4, "verbindungen": 2, "beitraege": 2, "beitrag_codes": 1,
        "audit_logs": 0, "datenbezug_abrufe": 3, "share_links": 2,
        "demo_sessions": 0, "demo_origins": 1, "demo_leads": 4,
        "oauth_codes": 5, "oauth_refresh_tokens": 1, "oauth_clients": 7,
    }
    db.commit.assert_awaited()
    # an audit entry is written because something was deleted
    assert recorded and recorded[0][0] == "retention.purge"
    assert recorded[0][1] == counts


@pytest.mark.asyncio
async def test_run_all_skips_audit_when_nothing_deleted(monkeypatch):
    db = AsyncMock()
    results = [MagicMock(rowcount=0) for _ in range(6)]
    r_hours = MagicMock(); r_hours.scalar_one_or_none.return_value = None
    r_demo = MagicMock(); r_demo.all.return_value = []
    r_cooldown = MagicMock(); r_cooldown.scalar_one_or_none.return_value = None
    r_origins = MagicMock(); r_origins.rowcount = 0
    r_leads = MagicMock(); r_leads.rowcount = 0
    r_codes = MagicMock(); r_codes.rowcount = 0
    r_refresh = MagicMock(); r_refresh.rowcount = 0
    r_clients = MagicMock(); r_clients.rowcount = 0
    db.execute.side_effect = results + [
        r_hours, r_demo, r_cooldown, r_origins, r_leads, r_codes, r_refresh, r_clients,
    ]

    recorded = []

    async def _spy(_db, action, **kwargs):
        recorded.append(action)

    monkeypatch.setattr("app.services.retention.audit.record", _spy)
    monkeypatch.setattr("app.services.retention.send_due_demo_followups", AsyncMock(return_value=0))
    monkeypatch.setattr(
        "app.services.retention.bounces.durchgang", AsyncMock(return_value={"gesperrt": 0})
    )
    monkeypatch.setattr(
        "app.services.retention.bounces.alte_sperren_loeschen", AsyncMock(return_value=0)
    )
    monkeypatch.setattr(
        "app.services.retention.datenbezug.alte_abrufe_loeschen", AsyncMock(return_value=0)
    )
    monkeypatch.setattr("app.services.retention.purge_fahrten", AsyncMock(return_value=0))
    monkeypatch.setattr("app.services.retention.purge_verbindungen", AsyncMock(return_value=0))

    counts = await retention.run_all(db)
    assert counts == {
        "demo_followups": 0,
        "bounces_gesperrt": 0, "email_sperren": 0,
        "positions": 0, "position_trail": 0, "fahrten": 0, "verbindungen": 0, "beitraege": 0, "beitrag_codes": 0,
        "audit_logs": 0, "datenbezug_abrufe": 0, "share_links": 0,
        "demo_sessions": 0, "demo_origins": 0, "demo_leads": 0,
        "oauth_codes": 0, "oauth_refresh_tokens": 0, "oauth_clients": 0,
    }
    assert recorded == []  # nothing deleted → no audit entry


# ── Subject rights ───────────────────────────────────────────────────────────────

def _superadmin():
    u = MagicMock()
    u.id = uuid.uuid4()
    u.is_superadmin = True
    u.email = "admin@example.com"
    return u


@pytest.mark.asyncio
async def test_erase_user_data_rejects_self():
    sa = _superadmin()
    app.dependency_overrides[require_superadmin] = lambda: sa

    db = AsyncMock()
    async def _db():
        yield db
    app.dependency_overrides[get_db] = _db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.request("DELETE", f"/api/admin/users/{sa.id}/data")
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_erase_user_data_404_when_missing():
    sa = _superadmin()
    app.dependency_overrides[require_superadmin] = lambda: sa

    db = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = None
    db.execute.return_value = result

    async def _db():
        yield db
    app.dependency_overrides[get_db] = _db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.request("DELETE", f"/api/admin/users/{uuid.uuid4()}/data")
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 404
