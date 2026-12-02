"""Datenbezug: Abrufprotokoll und Sperren für gepflegte Daten des Herstellers.

Der Leitstellen-Katalog geht seitdem nur noch gegen gültige, gebundene Lizenz mit
laufendem Vertrag hinaus (services/datenbezug.py). Jede Anfrage steht im
Protokoll, auch die abgelehnten; Sperren pflegt der Superadmin. Beides wird nur
auf dem Hosting-Server gefüllt. Keine Bestandsdaten.

Revision ID: 0082
Revises: 0081
Create Date: 2026-12-02
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0082"
down_revision = "0081"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "datenbezug_abrufe",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("zeit", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("datensatz", sa.String(64), nullable=False),
        sa.Column("instanz", sa.String(64), nullable=True),
        sa.Column("lizenz_fp", sa.String(64), nullable=True),
        sa.Column("lizenz_id", sa.String(100), nullable=True),
        sa.Column("kunde", sa.String(200), nullable=True),
        sa.Column("ip", sa.String(64), nullable=True),
        sa.Column("ergebnis", sa.String(32), nullable=False),
    )
    op.create_index("ix_datenbezug_abrufe_zeit", "datenbezug_abrufe", ["zeit"])
    op.create_index("ix_datenbezug_abrufe_instanz", "datenbezug_abrufe", ["instanz"])
    op.create_index("ix_datenbezug_abrufe_lizenz_fp", "datenbezug_abrufe", ["lizenz_fp"])
    op.create_table(
        "datenbezug_sperren",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("art", sa.String(16), nullable=False),
        sa.Column("wert", sa.String(64), nullable=False),
        sa.Column("grund", sa.String(500), nullable=True),
        sa.Column("seit", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("von", sa.String(255), nullable=True),
        sa.CheckConstraint("art IN ('lizenz', 'instanz')", name="ck_datenbezug_sperren_art"),
        sa.UniqueConstraint("art", "wert", name="uq_datenbezug_sperren_art_wert"),
    )


def downgrade() -> None:
    op.drop_table("datenbezug_sperren")
    op.drop_index("ix_datenbezug_abrufe_lizenz_fp", table_name="datenbezug_abrufe")
    op.drop_index("ix_datenbezug_abrufe_instanz", table_name="datenbezug_abrufe")
    op.drop_index("ix_datenbezug_abrufe_zeit", table_name="datenbezug_abrufe")
    op.drop_table("datenbezug_abrufe")
