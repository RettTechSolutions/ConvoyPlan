"""Aktionsseite: private Freigabekarte für die Presse in Telegram.

Schalter je Seite (Standard aus) samt Zeitpunkt, Ausschluss je Beitrag, Spalten an der Presse (Privatchat
gestartet, Karten abbestellt, letzte Karte mit Ton, Pause nach Störungen) und eine Tabelle für die
verschickten Karten. Spec:
``docs/superpowers/specs/2026-12-26-private-presse-karte-design.md``.

Revision ID: 0102
Revises: 0101
Create Date: 2026-12-26
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0102"
down_revision = "0101"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "public_trackers",
        sa.Column("presse_karten_privat", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "public_trackers",
        sa.Column("presse_karten_seit", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "public_tracker_posts",
        # Ja, solange niemand etwas anderes sagt: Ein älteres Backend (Rollback)
        # legt Beiträge an, deren Absender den Hinweis nicht gesehen hat.
        sa.Column("ohne_telegram", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "public_tracker_presse", sa.Column("privat_seit", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "public_tracker_presse",
        sa.Column("karten_aus", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "public_tracker_presse",
        sa.Column("karte_laut_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "public_tracker_presse",
        sa.Column("karten_faellig_ab", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "public_tracker_presse",
        sa.Column("karten_fehler", sa.Integer(), nullable=False, server_default="0"),
    )
    # Eintragen ging bisher nur im Privatchat: Wer schon Presse ist, hat den Bot
    # gestartet. Hat er ihn seither blockiert, sagt das der erste Versand (403).
    op.execute("UPDATE public_tracker_presse SET privat_seit = added_at")

    op.create_table(
        "public_tracker_presse_karten",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id", sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False,
        ),
        # SET NULL statt CASCADE: Verschwindet Seite oder Beitrag, muss der Bot
        # das Bild im Chat noch entfernen.
        sa.Column(
            "tracker_id", sa.Uuid(),
            sa.ForeignKey("public_trackers.id", ondelete="SET NULL"), nullable=True,
        ),
        sa.Column(
            "post_id", sa.Uuid(),
            sa.ForeignKey("public_tracker_posts.id", ondelete="SET NULL"), nullable=True,
        ),
        sa.Column("telegram_user_id", sa.BigInteger(), nullable=False),
        sa.Column("message_id", sa.BigInteger(), nullable=False),
        sa.Column("bild", sa.String(10), nullable=True),
        sa.Column(
            "weitere_ids", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column("stand", sa.String(64), nullable=False),
        sa.Column("beitrag_stand", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rueckfrage_bis", sa.DateTime(timezone=True), nullable=True),
        sa.Column("faellig_ab", sa.DateTime(timezone=True), nullable=True),
        sa.Column("versuche", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint(
            "post_id", "telegram_user_id", name="uq_public_tracker_presse_karten_person"
        ),
    )
    op.create_index(
        "ix_public_tracker_presse_karten_organization_id", "public_tracker_presse_karten",
        ["organization_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_public_tracker_presse_karten_organization_id", "public_tracker_presse_karten"
    )
    op.drop_table("public_tracker_presse_karten")
    op.drop_column("public_tracker_presse", "karten_fehler")
    op.drop_column("public_tracker_presse", "karten_faellig_ab")
    op.drop_column("public_tracker_presse", "karte_laut_at")
    op.drop_column("public_tracker_presse", "karten_aus")
    op.drop_column("public_tracker_presse", "privat_seit")
    op.drop_column("public_tracker_posts", "ohne_telegram")
    op.drop_column("public_trackers", "presse_karten_seit")
    op.drop_column("public_trackers", "presse_karten_privat")
