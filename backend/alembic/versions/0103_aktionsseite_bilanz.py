"""Aktionsseite: Bilanz nach der Rückkehr.

Die freigegebene Fassung an Seite, Konvoi und Beitrag, unabhängig vom
Positionsverlauf, den die Retention löscht. Spec:
``docs/superpowers/specs/2026-12-26-bilanz-der-aktionsseite-design.md``.

Revision ID: 0103
Revises: 0102
Create Date: 2026-12-26
"""
import sqlalchemy as sa
from alembic import op

revision = "0103"
down_revision = "0102"
branch_labels = None
depends_on = None

_FK = "fk_public_trackers_bilanz_von_id_users"


def upgrade() -> None:
    op.add_column("public_trackers", sa.Column("bilanz", sa.JSON(), nullable=True))
    op.add_column(
        "public_trackers",
        sa.Column("bilanz_freigegeben_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("public_trackers", sa.Column("bilanz_von_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        _FK, "public_trackers", "users", ["bilanz_von_id"], ["id"], ondelete="SET NULL"
    )
    op.add_column("public_tracker_convoys", sa.Column("bilanz", sa.JSON(), nullable=True))
    op.add_column(
        "public_tracker_posts",
        sa.Column("in_bilanz", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("public_tracker_posts", sa.Column("bilanz_position", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("public_tracker_posts", "bilanz_position")
    op.drop_column("public_tracker_posts", "in_bilanz")
    op.drop_column("public_tracker_convoys", "bilanz")
    op.drop_constraint(_FK, "public_trackers", type_="foreignkey")
    op.drop_column("public_trackers", "bilanz_von_id")
    op.drop_column("public_trackers", "bilanz_freigegeben_at")
    op.drop_column("public_trackers", "bilanz")
