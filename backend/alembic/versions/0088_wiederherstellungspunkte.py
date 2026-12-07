"""Wiederherstellungspunkte je Organisation.

Ein Punkt hält Konvois, Wegpunkte, Routen, Fahrzeugzuordnungen und Fahrzeuge einer
Organisation als gepackten JSON-Stand fest (`services/wiederherstellung.py`), damit ein
versehentlich gelöschter Konvoi ohne Zugriff auf die Instanzsicherung zurückkommt. Der
Stand liegt als `bytea` in der Datenbank, also im Backup. Die Tabelle ist kein Inhalt der
Organisation und steht deshalb in `org_export.NICHT_EXPORTIERT`.

Revision ID: 0088
Revises: 0087
Create Date: 2026-12-07
"""
import sqlalchemy as sa
from alembic import op

revision = "0088"
down_revision = "0087"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "org_wiederherstellungspunkte",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "organization_id", sa.UUID(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("erstellt_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("geprueft_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("anlass", sa.String(20), nullable=False),
        sa.Column("format_version", sa.Integer(), nullable=False),
        sa.Column("alembic_rev", sa.String(64), nullable=True),
        sa.Column("inhalt_sha256", sa.String(64), nullable=False),
        sa.Column("groesse_bytes", sa.Integer(), nullable=False),
        sa.Column("daten", sa.LargeBinary(), nullable=False),
        sa.Column("anzahl_konvois", sa.Integer(), nullable=False),
        sa.Column("anzahl_fahrzeuge", sa.Integer(), nullable=False),
        sa.Column("erstellt_von", sa.UUID(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index(
        "ix_org_wiederherstellungspunkte_organization_id",
        "org_wiederherstellungspunkte", ["organization_id", "erstellt_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_org_wiederherstellungspunkte_organization_id", table_name="org_wiederherstellungspunkte")
    op.drop_table("org_wiederherstellungspunkte")
