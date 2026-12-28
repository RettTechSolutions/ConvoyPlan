"""Fähren und Autozüge: Fahrplan je Überfahrt, „an Bord" je Fahrzeug.

``convoys.ueberfahrten`` trägt, was die Planung zu einer Überfahrt einträgt,
``convoy_vehicles.ueberfahrt`` die Eintragung der Führung (NULL = automatisch).
Regeln: ``services/ueberfahrt.py``.

Revision ID: 0105
Revises: 0104
Create Date: 2026-12-28
"""
import sqlalchemy as sa
from alembic import op

revision = "0105"
down_revision = "0104"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("convoys", sa.Column("ueberfahrten", sa.JSON(), nullable=False, server_default="[]"))
    op.add_column("convoy_vehicles", sa.Column("ueberfahrt", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("convoy_vehicles", "ueberfahrt")
    op.drop_column("convoys", "ueberfahrten")
