"""Aktionsseite: den eigenen Zielpunkt auf Wunsch genau zeigen.

Revision ID: 0106
Revises: 0105
Create Date: 2026-12-28
"""
import sqlalchemy as sa
from alembic import op

revision = "0106"
down_revision = "0105"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "public_trackers",
        sa.Column("destination_exact", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("public_trackers", "destination_exact")
