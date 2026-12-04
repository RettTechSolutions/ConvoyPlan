"""Veröffentlichte, signiert ausgelieferte Datenstände (Phase 3).

Selbst gehostete Instanzen bekommen den Leitstellen-Katalog nicht mehr aus der
Live-Datenbank des Hosting-Servers, sondern als veröffentlichten Stand mit
Version und Änderungsliste (services/datenstand.py). Nur auf dem Hosting-Server
gefüllt; keine Bestandsdaten — bis zum ersten Veröffentlichen gilt der alte Weg.

Revision ID: 0084
Revises: 0083
Create Date: 2026-12-02
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0084"
down_revision = "0083"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "datenstaende",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("datensatz", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("erstellt_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("erstellt_von", sa.String(255), nullable=True),
        sa.Column("inhalt", sa.LargeBinary(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("anzahl", sa.Integer(), nullable=False),
        sa.Column("aenderungen", postgresql.JSONB(), nullable=False),
        sa.UniqueConstraint("datensatz", "version", name="uq_datenstaende_datensatz_version"),
    )
    op.create_index("ix_datenstaende_datensatz", "datenstaende", ["datensatz"])


def downgrade() -> None:
    op.drop_index("ix_datenstaende_datensatz", table_name="datenstaende")
    op.drop_table("datenstaende")
