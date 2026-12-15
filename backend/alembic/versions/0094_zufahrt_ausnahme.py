"""Zufahrt mit Ausnahme (Sondergenehmigung) je Punkt der Route.

``waypoints.zufahrt_ausnahme`` sowie ``convoys.start_zufahrt_ausnahme`` und
``convoys.ziel_zufahrt_ausnahme``: Der Punkt darf über Gewichts-, Achslast-,
Lkw- und Zufahrtssperren erreicht werden, aber nur auf dem kürzesten Weg hinein
und hinaus (``services/zufahrt.py``, ``routing.ausnahme_korridor``).

Revision ID: 0094
Revises: 0093
Create Date: 2026-12-15
"""
import sqlalchemy as sa
from alembic import op

revision = "0094"
down_revision = "0093"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "waypoints",
        sa.Column("zufahrt_ausnahme", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "convoys",
        sa.Column("start_zufahrt_ausnahme", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "convoys",
        sa.Column("ziel_zufahrt_ausnahme", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("convoys", "ziel_zufahrt_ausnahme")
    op.drop_column("convoys", "start_zufahrt_ausnahme")
    op.drop_column("waypoints", "zufahrt_ausnahme")
