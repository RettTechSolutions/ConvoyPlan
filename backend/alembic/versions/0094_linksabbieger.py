"""Linksabbieger über Gegenverkehr: gemiedene Kreuzungen am Konvoi, Liste an der Route.

``convoys.gemiedene_kreuzungen`` (Liste von ``{lat, lon, name}``, Vorgabe ``[]``) und
``routes.linksabbieger`` (``None`` = nicht ermittelt, ``[]`` = keine). Spec:
``docs/superpowers/specs/2026-12-15-linksabbieger-design.md``.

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
        "convoys",
        sa.Column("gemiedene_kreuzungen", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )
    op.add_column("routes", sa.Column("linksabbieger", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("routes", "linksabbieger")
    op.drop_column("convoys", "gemiedene_kreuzungen")
