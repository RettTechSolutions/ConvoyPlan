"""Automatisch teilen und zusammenführen, und eine Teilung zurücknehmen.

Revision ID: 0111
Revises: 0110
Create Date: 2026-12-29
"""
import sqlalchemy as sa
from alembic import op

revision = "0111"
down_revision = "0110"
branch_labels = None
depends_on = None

SPALTEN = (
    ("abzweig", sa.JSON()), ("treffpunkt_alle_seit", sa.DateTime(timezone=True)), ("automatisch", sa.String(20)),
    ("vorher", sa.JSON()), ("nachher", sa.String(64)),
)
SCHALTER = ("auto_teilung_aus", "auto_treffpunkt_aus")


def upgrade() -> None:
    op.add_column("convoys", sa.Column("auto_teilen", sa.Boolean(), nullable=False, server_default="false"))
    for name, typ in SPALTEN:
        op.add_column("geplante_teilungen", sa.Column(name, typ, nullable=True))
    for name in SCHALTER:
        op.add_column("geplante_teilungen", sa.Column(name, sa.Boolean(), nullable=False, server_default="false"))


def downgrade() -> None:
    for name in (*SCHALTER, *(n for n, _ in SPALTEN)):
        op.drop_column("geplante_teilungen", name)
    op.drop_column("convoys", "auto_teilen")
