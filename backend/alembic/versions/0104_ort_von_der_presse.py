"""Aktionsseite: Die Presse darf den Ort eines Beitrags ändern.

Spec: ``docs/superpowers/specs/2026-12-26-presse-korrekturen-design.md``.

Revision ID: 0104
Revises: 0103
Create Date: 2026-12-26
"""
from alembic import op

revision = "0104"
down_revision = "0103"
branch_labels = None
depends_on = None

_NAME = "ck_public_tracker_posts_ort_quelle"


def upgrade() -> None:
    op.drop_constraint(_NAME, "public_tracker_posts", type_="check")
    op.create_check_constraint(
        _NAME, "public_tracker_posts",
        "ort_quelle IN ('gps', 'aufnahme', 'eingang', 'hand', 'presse')",
    )


def downgrade() -> None:
    op.execute("UPDATE public_tracker_posts SET ort_quelle = 'hand' WHERE ort_quelle = 'presse'")
    op.drop_constraint(_NAME, "public_tracker_posts", type_="check")
    op.create_check_constraint(
        _NAME, "public_tracker_posts", "ort_quelle IN ('gps', 'aufnahme', 'eingang', 'hand')",
    )
