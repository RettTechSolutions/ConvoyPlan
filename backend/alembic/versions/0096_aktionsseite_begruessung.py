"""Aktionsseite: eigener Zusatz zur Begrüßung in den Telegram-Gruppen.

``public_trackers.welcome_note`` (Freitext, höchstens 1000 Zeichen, geprüft in
der API). Der Bot hängt ihn an die Begrüßung neuer Mitglieder und an die
angeheftete Anleitung an — nie statt des festen Textes, der sagt, dass Fotos
öffentlich werden können. Ohne Eintrag bleibt alles wie bisher.

``public_tracker_chats.anleitung_id``/``anleitung_stand``: welche Nachricht die
Anleitung ist und welchen Text (SHA-256) sie zeigt — damit der Bot sie
nachzieht, wenn sich Zusatz, Titel oder Verzögerung ändern. Gruppen, die vor
dieser Fassung verbunden wurden, haben keine; dort hilft neu verbinden.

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
    op.add_column("public_tracker_chats", sa.Column("anleitung_id", sa.BigInteger(), nullable=True))
    op.add_column("public_tracker_chats", sa.Column("anleitung_stand", sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column("public_tracker_chats", "anleitung_stand")
    op.drop_column("public_tracker_chats", "anleitung_id")
    op.drop_column("public_trackers", "welcome_note")
