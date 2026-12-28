"""Konvoi teilen: Gruppen sind Unterkonvois mit ``geteilt_at``.

Revision ID: 0107
Revises: 0106
Create Date: 2026-12-28
"""
import sqlalchemy as sa
from alembic import op

revision = "0107"
down_revision = "0106"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("convoys", sa.Column("geteilt_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("convoy_vehicles", sa.Column("umgezogen_at", sa.DateTime(timezone=True), nullable=True))
    # Jeder Frame fragt nach den Gruppen eines Stamms (services/gruppen.py).
    op.create_index(
        "ix_convoys_gruppen", "convoys", ["parent_convoy_id"],
        postgresql_where=sa.text("geteilt_at IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_convoys_gruppen", table_name="convoys")
    op.drop_column("convoy_vehicles", "umgezogen_at")
    op.drop_column("convoys", "geteilt_at")
