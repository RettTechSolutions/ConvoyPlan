"""Konvoi zur Startzeit automatisch aktivieren.

``convoys.auto_aktivieren`` ist je Konvoi zuschaltbar und steht überall auf aus:
Kein bestehender Konvoi wird durch das Update von selbst aktiv
(``services/auto_aktivierung.py``).

Revision ID: 0100
Revises: 0099
Create Date: 2026-12-25
"""
import sqlalchemy as sa
from alembic import op

revision = "0100"
down_revision = "0099"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "convoys", sa.Column("auto_aktivieren", sa.Boolean(), nullable=False, server_default="false")
    )


def downgrade() -> None:
    op.drop_column("convoys", "auto_aktivieren")
