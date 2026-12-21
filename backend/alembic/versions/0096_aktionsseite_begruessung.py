"""Aktionsseite: eigener Zusatz zur Begrüßung in den Telegram-Gruppen.

``public_trackers.welcome_note`` (Freitext, höchstens 1000 Zeichen, geprüft in
der API). Der Bot hängt ihn an die Begrüßung neuer Mitglieder und an die
angeheftete Anleitung an — nie statt des festen Textes, der sagt, dass Fotos
öffentlich werden können. Ohne Eintrag bleibt alles wie bisher.

Revision ID: 0096
Revises: 0095
Create Date: 2026-12-21
"""
import sqlalchemy as sa
from alembic import op

revision = "0096"
down_revision = "0095"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("public_trackers", sa.Column("welcome_note", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("public_trackers", "welcome_note")
