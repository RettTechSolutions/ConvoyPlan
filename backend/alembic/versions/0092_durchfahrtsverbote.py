"""Lkw-Verbote und Zufahrtsbeschränkungen entlang der Route (services/durchfahrtsverbote.py).

Wie ``gewichtsgrenzen`` (0059): bei der Berechnung festgehalten, damit
Planungsansicht, Marschbefehl und Roadbook zur geplanten Route passen. NULL
heißt „nicht ermittelt" — Route von vorher, importiert, oder der Graph kannte
``hgv``/``road_access`` noch nicht (GraphHopper-Container nicht neu gebaut).
Eine leere Liste heißt „keine bekannte Beschränkung".

Revision ID: 0092
Revises: 0091
Create Date: 2026-12-14
"""
import sqlalchemy as sa
from alembic import op

revision = "0092"
down_revision = "0091"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("routes", sa.Column("durchfahrtsverbote", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("routes", "durchfahrtsverbote")
