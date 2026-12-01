"""Systemübersicht je Knoten: Kennung und Live-Verbindungen.

Vorbereitung für den Betrieb auf mehreren Servern (Phase 0 in
docs/superpowers/plans/2026-12-01-skalierung-mehrere-server.md): Host-Kennzahlen
gehören zu einem Server, also trägt jede Stichprobe, welcher es war
(`node_id`). Dazu die offenen Tracking-WebSockets (`live_connections`) — die
Zahl, nach der sich die Last eines Backends am ehesten bemisst.

Bestehende Zeilen bleiben NULL: welcher Knoten sie gemessen hat, ist nicht
mehr zu sagen, und eine geratene Zahl wäre schlechter als keine.

Revision ID: 0080
Revises: 0079
Create Date: 2026-12-01
"""
import sqlalchemy as sa
from alembic import op

revision = "0080"
down_revision = "0079"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("system_metrics", sa.Column("node_id", sa.String(64), nullable=True))
    op.add_column("system_metrics", sa.Column("live_connections", sa.Integer(), nullable=True))
    op.add_column("system_metrics_daily", sa.Column("live_connections_avg", sa.Float(), nullable=True))
    op.add_column("system_metrics_daily", sa.Column("live_connections_max", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("system_metrics_daily", "live_connections_max")
    op.drop_column("system_metrics_daily", "live_connections_avg")
    op.drop_column("system_metrics", "live_connections")
    op.drop_column("system_metrics", "node_id")
