"""Gesperrte Adressen nach Rückläufern (Bounce-Auswertung per IMAP).

Eine Zeile je Adresse, an die nach einem endgültigen Rückläufer nichts mehr
geschickt wird (siehe app.models.email_sperre). Leer zu Beginn: Gesperrt wird
erst, was die Auswertung findet — und nur zu Mails, die die Kopfzeile
`X-ConvoyPlan-Ref` tragen, also ab diesem Stand verschickt wurden.

Revision ID: 0077
Revises: 0076
Create Date: 2026-12-01
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0077"
down_revision = "0076"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "email_sperren",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("diagnose", sa.String(500), nullable=True),
        sa.Column("erstmals_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("zuletzt_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("anzahl", sa.Integer(), server_default="1", nullable=False),
    )
    op.create_index("ix_email_sperren_email", "email_sperren", ["email"], unique=True)
    op.create_index("ix_email_sperren_zuletzt_at", "email_sperren", ["zuletzt_at"])


def downgrade() -> None:
    op.drop_index("ix_email_sperren_zuletzt_at", table_name="email_sperren")
    op.drop_index("ix_email_sperren_email", table_name="email_sperren")
    op.drop_table("email_sperren")
