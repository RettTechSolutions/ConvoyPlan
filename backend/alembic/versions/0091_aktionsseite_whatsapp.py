"""Aktionsseite: WhatsApp als zweiter Eingang für Beiträge.

Drei Tabellen (Nummer der Organisation, Absender je Konvoi, Eingangswarteschlange),
zwei Spalten am Beitrag (``wa_message_id``, ``sender_wa_id``), ein CHECK auf
``quelle``, ``art = 'whatsapp'`` bei den Codes und ``wa_hinweis_at`` an den
Telegram-Gruppen. Spec: ``docs/superpowers/specs/2026-12-10-presse-link-und-whatsapp-design.md``.

Revision ID: 0091
Revises: 0090
Create Date: 2026-12-10
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0091"
down_revision = "0090"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "public_tracker_whatsapp",
        sa.Column(
            "organization_id", sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True,
        ),
        sa.Column("phone_number_id", sa.String(32), nullable=False, unique=True),
        sa.Column("webhook_schluessel", sa.String(43), nullable=False, unique=True),
        sa.Column("waba_id", sa.String(32), nullable=False),
        sa.Column("token_enc", sa.Text(), nullable=False),
        sa.Column("app_secret_enc", sa.Text(), nullable=False),
        sa.Column("verify_token_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_table(
        "public_tracker_wa_absender",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id", sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("tracker_id", sa.Uuid(), nullable=False),
        sa.Column("convoy_id", sa.Uuid(), nullable=False),
        sa.Column("wa_hash", sa.String(64), nullable=False),
        sa.Column("wa_enc", sa.Text(), nullable=False),
        sa.Column("profil_name", sa.String(255), nullable=True),
        sa.Column(
            "letzte_nachricht_at", sa.DateTime(timezone=True),
            server_default=sa.func.now(), nullable=False,
        ),
        sa.Column("ansage_grund", sa.String(20), nullable=True),
        sa.Column("ansage_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["tracker_id", "convoy_id"],
            ["public_tracker_convoys.tracker_id", "public_tracker_convoys.convoy_id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("organization_id", "wa_hash", name="uq_public_tracker_wa_absender_nummer"),
    )
    op.create_index(
        "ix_public_tracker_wa_absender_organization_id", "public_tracker_wa_absender",
        ["organization_id"],
    )
    op.create_index(
        "ix_public_tracker_wa_absender_konvoi", "public_tracker_wa_absender",
        ["tracker_id", "convoy_id"],
    )
    op.create_table(
        "public_tracker_wa_eingang",
        sa.Column("wamid", sa.String(128), primary_key=True),
        sa.Column(
            "organization_id", sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("nutzlast", postgresql.JSONB(), nullable=False),
        sa.Column("versuche", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "ix_public_tracker_wa_eingang_org_zeit", "public_tracker_wa_eingang",
        ["organization_id", "created_at"],
    )

    op.add_column(
        "public_tracker_posts", sa.Column("wa_message_id", sa.String(128), nullable=True)
    )
    op.add_column(
        "public_tracker_posts",
        sa.Column(
            "sender_wa_id", sa.Uuid(),
            sa.ForeignKey("public_tracker_wa_absender.id", ondelete="SET NULL"), nullable=True,
        ),
    )
    op.create_index(
        "uq_public_tracker_posts_wamid", "public_tracker_posts", ["wa_message_id"], unique=True,
        postgresql_where=sa.text("wa_message_id IS NOT NULL"),
    )
    op.create_check_constraint(
        "ck_public_tracker_posts_quelle", "public_tracker_posts",
        "quelle IN ('telegram', 'whatsapp')",
    )

    op.drop_constraint("ck_public_tracker_codes_art", "public_tracker_codes", type_="check")
    op.drop_constraint("ck_public_tracker_codes_konvoi", "public_tracker_codes", type_="check")
    op.create_check_constraint(
        "ck_public_tracker_codes_art", "public_tracker_codes",
        "art IN ('verbinden', 'presse', 'whatsapp')",
    )
    op.create_check_constraint(
        "ck_public_tracker_codes_konvoi", "public_tracker_codes",
        "(art IN ('verbinden', 'whatsapp')) = (convoy_id IS NOT NULL)",
    )

    op.add_column(
        "public_tracker_chats",
        sa.Column("wa_hinweis_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("public_tracker_chats", "wa_hinweis_at")

    op.drop_constraint("ck_public_tracker_codes_konvoi", "public_tracker_codes", type_="check")
    op.drop_constraint("ck_public_tracker_codes_art", "public_tracker_codes", type_="check")
    op.execute("DELETE FROM public_tracker_codes WHERE art = 'whatsapp'")
    op.create_check_constraint(
        "ck_public_tracker_codes_art", "public_tracker_codes", "art IN ('verbinden', 'presse')"
    )
    op.create_check_constraint(
        "ck_public_tracker_codes_konvoi", "public_tracker_codes",
        "(art = 'verbinden') = (convoy_id IS NOT NULL)",
    )

    # Beiträge mit ``quelle='whatsapp'`` bleiben bewusst stehen (die Spalte ``quelle``
    # gibt es seit 0070): Der alte Code behandelt sie wie Beiträge ohne Telegram-Karte
    # (``chat_id`` NULL); unschädlich.
    op.drop_constraint("ck_public_tracker_posts_quelle", "public_tracker_posts", type_="check")
    op.drop_index("uq_public_tracker_posts_wamid", "public_tracker_posts")
    op.drop_column("public_tracker_posts", "sender_wa_id")
    op.drop_column("public_tracker_posts", "wa_message_id")

    op.drop_index("ix_public_tracker_wa_eingang_org_zeit", "public_tracker_wa_eingang")
    op.drop_table("public_tracker_wa_eingang")
    op.drop_index("ix_public_tracker_wa_absender_konvoi", "public_tracker_wa_absender")
    op.drop_index("ix_public_tracker_wa_absender_organization_id", "public_tracker_wa_absender")
    op.drop_table("public_tracker_wa_absender")
    op.drop_table("public_tracker_whatsapp")
