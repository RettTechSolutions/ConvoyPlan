"""Rastplätze aus dem Stellplatz-Informationsdienst (SID) von Toll Collect.

Die SID-Daten liegen als eigene Ebene neben dem Eintrag (`sid_daten`), damit sie sich
jederzeit zurücknehmen lassen, ohne OSM- oder Redaktionsdaten anzufassen
(`services/rastplatz_sid.py`). `sid_hash` ist bei Einträgen, die ganz aus dem SID
stammen, der Inhalt des letzten Imports — wie `osm_hash`. `quelle_sid` trägt der
Datenstand zur Instanz, damit sie die Quelle nennt.

Revision ID: 0087
Revises: 0086
Create Date: 2026-12-07
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0087"
down_revision = "0086"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("rastplaetze", sa.Column("sid_ref", sa.String(20), nullable=True))
    op.add_column("rastplaetze", sa.Column("sid_daten", postgresql.JSONB(), nullable=True))
    op.add_column("rastplaetze", sa.Column("sid_hash", sa.String(64), nullable=True))
    op.add_column("rastplaetze", sa.Column("quelle_sid", sa.Boolean(), nullable=False, server_default="false"))
    op.create_unique_constraint("uq_rastplaetze_sid_ref", "rastplaetze", ["sid_ref"])


def downgrade() -> None:
    op.drop_constraint("uq_rastplaetze_sid_ref", "rastplaetze", type_="unique")
    for spalte in ("quelle_sid", "sid_hash", "sid_daten", "sid_ref"):
        op.drop_column("rastplaetze", spalte)
