"""Aktionsseite: Tabelle für Presse-Links.

Freigabe-Link für die Presse ohne Konto: je Aktionsseite befristet, mit Namen,
nur als SHA-256 gespeichert. ``reviewed_by_presse_link_id`` am Beitrag nennt,
über welchen Link freigegeben wurde (SET NULL, der Beitrag bleibt). Spec:
``docs/superpowers/specs/2026-12-10-presse-link-und-whatsapp-design.md``.

Revision ID: 0090
Revises: 0089
Create Date: 2026-12-10
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0090"
down_revision = "0089"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "public_tracker_presse_links",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "tracker_id", sa.Uuid(),
            sa.ForeignKey("public_trackers.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "emails", postgresql.ARRAY(sa.String(254)), nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column("hinweis_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by_id", sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "cardinality(emails) <= 5", name="ck_public_tracker_presse_links_emails"
        ),
    )
    op.create_index(
        "ix_public_tracker_presse_links_tracker_id", "public_tracker_presse_links", ["tracker_id"]
    )
    op.add_column(
        "public_tracker_posts",
        sa.Column(
            "reviewed_by_presse_link_id", sa.Uuid(),
            sa.ForeignKey("public_tracker_presse_links.id", ondelete="SET NULL"), nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("public_tracker_posts", "reviewed_by_presse_link_id")
    op.drop_index("ix_public_tracker_presse_links_tracker_id", "public_tracker_presse_links")
    op.drop_table("public_tracker_presse_links")
