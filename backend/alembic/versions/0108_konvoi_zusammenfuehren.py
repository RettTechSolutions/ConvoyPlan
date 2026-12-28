"""Gruppen eines geteilten Konvois wieder zusammenführen.

Revision ID: 0108
Revises: 0107
Create Date: 2026-12-28
"""
import geoalchemy2
import sqlalchemy as sa
from alembic import op

revision = "0108"
down_revision = "0107"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("convoys", sa.Column("zusammengefuehrt_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("convoys", sa.Column("marschfolge_vorher", sa.JSON(), nullable=True))
    op.create_table(
        "zusammenfuehrungen",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("stamm_id", sa.Uuid(), sa.ForeignKey("convoys.id", ondelete="CASCADE"), nullable=False),
        sa.Column("gruppe_id", sa.Uuid(), sa.ForeignKey("convoys.id", ondelete="CASCADE"), nullable=False),
        sa.Column("wann", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ziel_lat", sa.Float(), nullable=True),
        sa.Column("ziel_lon", sa.Float(), nullable=True),
        sa.Column(
            "route", geoalchemy2.Geometry("LINESTRING", srid=4326, spatial_index=False), nullable=True
        ),
        sa.Column("distance_m", sa.Integer(), nullable=True),
        sa.Column("vorher", sa.JSON(), nullable=False),
        sa.Column("nachher", sa.String(64), nullable=False),
    )
    op.create_index("ix_zusammenfuehrungen_stamm", "zusammenfuehrungen", ["stamm_id", "wann"])
    op.create_index("ix_zusammenfuehrungen_gruppe", "zusammenfuehrungen", ["gruppe_id"])
    op.create_table(
        "gruppen_fahrten",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("gruppe_id", sa.Uuid(), sa.ForeignKey("convoys.id", ondelete="CASCADE"), nullable=False),
        sa.Column("vehicle_id", sa.Uuid(), sa.ForeignKey("vehicles.id", ondelete="SET NULL"), nullable=True),
        sa.Column(
            "zusammenfuehrung_id", sa.Uuid(),
            sa.ForeignKey("zusammenfuehrungen.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("von", sa.DateTime(timezone=True), nullable=False),
        sa.Column("bis", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reihenfolge", sa.Integer(), nullable=False),
        sa.Column("spitze", sa.Boolean(), nullable=False),
        sa.Column("fahrzeug_name", sa.String(100), nullable=False),
    )
    op.create_index("ix_gruppen_fahrten_gruppe", "gruppen_fahrten", ["gruppe_id"])
    op.create_index("ix_gruppen_fahrten_zusammenfuehrung", "gruppen_fahrten", ["zusammenfuehrung_id"])


def downgrade() -> None:
    op.drop_table("gruppen_fahrten")
    op.drop_table("zusammenfuehrungen")
    op.drop_column("convoys", "marschfolge_vorher")
    op.drop_column("convoys", "zusammengefuehrt_at")
