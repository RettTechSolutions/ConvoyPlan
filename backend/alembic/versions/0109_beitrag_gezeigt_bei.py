"""Aktionsseite: Die Presse darf einen Beitrag auf den Weg eines anderen Konvois legen.

Revision ID: 0109
Revises: 0108
Create Date: 2026-12-28
"""
import sqlalchemy as sa
from alembic import op

revision = "0109"
down_revision = "0108"
branch_labels = None
depends_on = None

_NAME = "fk_public_tracker_posts_gezeigt_bei"


def upgrade() -> None:
    op.add_column("public_tracker_posts", sa.Column("gezeigt_bei", sa.Uuid(), nullable=True))
    # Nur diese Spalte leeren (PostgreSQL ab 15): ``tracker_id`` ist Pflicht.
    op.create_foreign_key(
        _NAME, "public_tracker_posts", "public_tracker_convoys",
        ["tracker_id", "gezeigt_bei"], ["tracker_id", "convoy_id"], ondelete="SET NULL (gezeigt_bei)",
    )


def downgrade() -> None:
    op.drop_constraint(_NAME, "public_tracker_posts", type_="foreignkey")
    op.drop_column("public_tracker_posts", "gezeigt_bei")
