"""Verbindungsprotokoll je Fahrzeug: wann und warum keine Position kam.

Revision ID: 0113
Revises: 0112
Create Date: 2026-12-30
"""
import sqlalchemy as sa
from alembic import op

revision = "0113"
down_revision = "0112"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "verbindungs_ereignisse",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("convoy_id", sa.Uuid(), sa.ForeignKey("convoys.id", ondelete="CASCADE"), nullable=False),
        sa.Column("vehicle_id", sa.Uuid(), sa.ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("zeit", sa.DateTime(timezone=True), nullable=False),
        sa.Column("art", sa.String(20), nullable=False),
        sa.Column("grund", sa.String(20), nullable=True),
        sa.Column("dauer_s", sa.Integer(), nullable=True),
        sa.Column("geraet", sa.String(16), nullable=True),
        sa.Column("app", sa.String(40), nullable=True),
        sa.Column("ereignis_id", sa.String(32), nullable=True),
    )
    op.create_index("ix_verbindungs_ereignisse_cv_z", "verbindungs_ereignisse", ["convoy_id", "vehicle_id", "zeit"])
    op.create_index("ix_verbindungs_ereignisse_zeit", "verbindungs_ereignisse", ["zeit"])
    op.create_index(
        "uq_verbindungs_ereignisse_geraet_id", "verbindungs_ereignisse", ["geraet", "ereignis_id"], unique=True
    )


def downgrade() -> None:
    op.drop_table("verbindungs_ereignisse")
