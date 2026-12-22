"""Breite am Fahrzeug, Baustellenprüfung an der Route.

``vehicles.width_cm`` ist die tatsächliche Breite **mit Spiegeln** — so misst
Zeichen 264. Ohne Angabe gilt das Fahrzeug bei der Prüfung als unbekannt.
``routes.baustellen`` hält das Ergebnis der Prüfung gegen die Autobahn-API
(services/baustellen.py); NULL heißt: noch nicht geprüft.

Revision ID: 0098
Revises: 0097
Create Date: 2026-12-22
"""
import sqlalchemy as sa
from alembic import op

revision = "0098"
down_revision = "0097"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("vehicles", sa.Column("width_cm", sa.Integer(), nullable=True))
    op.add_column("routes", sa.Column("baustellen", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("routes", "baustellen")
    op.drop_column("vehicles", "width_cm")
