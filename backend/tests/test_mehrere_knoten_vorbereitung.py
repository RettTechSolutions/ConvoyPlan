"""Phase 0 des Verbunds: ein Migrationslauf zur Zeit, jeder Knoten mit Namen.

Plan: ``docs/superpowers/plans/2026-12-01-skalierung-mehrere-server.md``.

Der Migrationstest startet ``alembic upgrade head`` wirklich als zweiten Prozess,
während dieser Test die Sperre hält — dieselbe Lage wie zwei Backends, die
gleichzeitig hochfahren. Die Datenbank steht dabei schon auf dem Kopf (CI führt
die Migrationen vor den Tests aus), der Lauf hat also nichts zu tun; geprüft
wird allein, dass er wartet.
"""

import asyncio
import os
import re
import sys
from pathlib import Path

import asyncpg
import pytest
from httpx import ASGITransport, AsyncClient

from app.config import settings
from app.database import AsyncSessionLocal
from app.main import app
from app.services import knoten, system_metrics
from app.services.tracking import tracking_manager

BACKEND = Path(__file__).resolve().parents[1]


# ── Sperrschlüssel ──────────────────────────────────────────────────────────


def test_sperrschluessel_ist_stabil_und_passt_in_bigint():
    """Zwei Knoten müssen für denselben Namen denselben Schlüssel rechnen."""
    assert knoten.sperrschluessel("alembic") == knoten.sperrschluessel("alembic")
    assert knoten.sperrschluessel("alembic") != knoten.sperrschluessel("retention")
    for name in ("alembic", "x", "ä" * 100):
        assert -(2**63) <= knoten.sperrschluessel(name) < 2**63


def test_migrationssperre_trifft_keine_telegram_sperre():
    """Eigenes Präfix: der Migrationslauf darf keinen Bot blockieren."""
    import uuid

    from app.services.aktionsseite_telegram import _sperrschluessel

    assert knoten.MIGRATIONEN != _sperrschluessel(uuid.UUID(int=0))


# ── Knotenkennung ───────────────────────────────────────────────────────────


def test_node_id_gesetzt_schlaegt_hostname(monkeypatch):
    monkeypatch.setattr(settings, "node_id", "  node-2  ")
    assert knoten.node_id() == "node-2"


def test_node_id_ohne_angabe_ist_hostname(monkeypatch):
    monkeypatch.setattr(settings, "node_id", "")
    monkeypatch.setattr(knoten.socket, "gethostname", lambda: "a1b2c3")
    assert knoten.node_id() == "a1b2c3"


def test_node_id_passt_in_die_spalte(monkeypatch):
    monkeypatch.setattr(settings, "node_id", "n" * 200)
    assert len(knoten.node_id()) == knoten.MAX_LAENGE


async def test_health_nennt_den_knoten(monkeypatch):
    monkeypatch.setattr(settings, "node_id", "node-1")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        antwort = await client.get("/health")
    assert antwort.status_code == 200
    assert antwort.json()["node"] == "node-1"


async def test_stichprobe_traegt_knoten_und_live_verbindungen(monkeypatch):
    monkeypatch.setattr(settings, "node_id", "node-3")
    monkeypatch.setattr(settings, "docker_metrics_enabled", False)
    vorher = dict(tracking_manager._connections)
    tracking_manager._connections.clear()
    tracking_manager._connections["konvoi-a"].extend([object(), object()])
    tracking_manager._connections["konvoi-b"].append(object())
    try:
        async with AsyncSessionLocal() as db:
            probe = await system_metrics.collect_sample(db)
            await db.delete(probe)
            await db.commit()
    finally:
        tracking_manager._connections.clear()
        tracking_manager._connections.update(vorher)
    assert probe.node_id == "node-3"
    assert probe.live_connections == 3


# ── Migrationen: nur einer zur Zeit ─────────────────────────────────────────


def test_migrationen_laufen_in_einer_transaktion():
    """Die Sperre ist transaktionsgebunden. Eine Migration, die zwischendurch
    committet, gäbe sie mitten im Lauf frei — und der zweite Knoten migrierte
    gegen einen halben Stand."""
    env = (BACKEND / "alembic" / "env.py").read_text()
    assert "transaction_per_migration=True" not in env.replace(" ", "")
    assert "pg_advisory_xact_lock" in env
    for datei in (BACKEND / "alembic" / "versions").glob("*.py"):
        assert not re.search(r"autocommit_block|CONCURRENTLY", datei.read_text()), (
            f"{datei.name} committet mitten im Lauf; die Migrationssperre in "
            "alembic/env.py hielte dann nicht mehr. Erst die Sperre umbauen."
        )


def _asyncpg_dsn() -> str:
    return settings.database_url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def test_zweiter_migrationslauf_wartet_auf_den_ersten():
    halter = await asyncpg.connect(_asyncpg_dsn())
    try:
        await halter.execute("SELECT pg_advisory_lock($1)", knoten.MIGRATIONEN)
        lauf = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "alembic",
            "upgrade",
            "head",
            cwd=BACKEND,
            env={**os.environ, "DATABASE_URL": settings.database_url},
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(lauf.wait(), timeout=5)
        except BaseException:
            lauf.kill()
            raise
        await halter.execute("SELECT pg_advisory_unlock($1)", knoten.MIGRATIONEN)
        ausgabe, _ = await asyncio.wait_for(lauf.communicate(), timeout=60)
        assert lauf.returncode == 0, ausgabe.decode()
    finally:
        await halter.close()
