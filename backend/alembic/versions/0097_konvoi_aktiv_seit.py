"""Konvoi: seit wann er aktiv ist.

``convoys.aktiv_seit`` wird beim Wechsel aus der Planung gesetzt. Die öffentliche
Aktionsseite zeigt nichts von davor: Vor der Abfahrt stehen die Fahrzeuge auf dem
Hof oder machen Probefahrten. NULL heißt „nicht bekannt" — Konvois, die schon vor
dieser Fassung aktiv waren, zeigen ihren Verlauf wie bisher.

Revision ID: 0097
Revises: 0096
Create Date: 2026-12-22
"""
import sqlalchemy as sa
from alembic import op

revision = "0097"
down_revision = "0096"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("convoys", sa.Column("aktiv_seit", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("convoys", "aktiv_seit")
