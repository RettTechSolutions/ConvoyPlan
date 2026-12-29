"""Teilungen eines Konvois über Wegpunkte planen.

Revision ID: 0110
Revises: 0109
Create Date: 2026-12-28
"""
import sqlalchemy as sa
from alembic import op

revision = "0110"
down_revision = "0109"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("waypoints", sa.Column("wartezeit_min", sa.Integer(), nullable=False, server_default="0"))
    op.create_table(
        "geplante_teilungen",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("stamm_id", sa.Uuid(), sa.ForeignKey("convoys.id", ondelete="CASCADE"), nullable=False),
        sa.Column("gruppe_id", sa.Uuid(), sa.ForeignKey("convoys.id", ondelete="CASCADE"), nullable=False),
        sa.Column("wegpunkt_id", sa.Uuid(), sa.ForeignKey("waypoints.id", ondelete="CASCADE"), nullable=False),
        sa.Column("treffpunkt_id", sa.Uuid(), sa.ForeignKey("waypoints.id", ondelete="SET NULL"), nullable=True),
        sa.Column("ziel_wegpunkt_id", sa.Uuid(), sa.ForeignKey("waypoints.id", ondelete="SET NULL"), nullable=True),
        sa.Column("fahrzeuge", sa.JSON(), nullable=False),
        sa.Column("route_veraltet", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("teilung_erreicht_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("geteilt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("gruppe_weg_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("treffpunkt_erreicht_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("zusammengefuehrt_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("gruppe_id", name="uq_geplante_teilungen_gruppe"),
    )
    op.create_index("ix_geplante_teilungen_stamm", "geplante_teilungen", ["stamm_id"])


def downgrade() -> None:
    op.drop_table("geplante_teilungen")
    op.drop_column("waypoints", "wartezeit_min")
