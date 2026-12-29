"""Aktionsseite: Die von der Presse gewählte Stelle steht am Beitrag.

Revision ID: 0112
Revises: 0111
Create Date: 2026-12-29
"""
import sqlalchemy as sa
from alembic import op

revision = "0112"
down_revision = "0111"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("public_tracker_posts", sa.Column("ort_position", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("public_tracker_posts", "ort_position")
