"""Rastplätze für Großfahrzeuge (erster gepflegter Datensatz nach den Leitstellen).

Auf dem Hosting-Server gepflegt, auf selbst gehosteten Instanzen ein Spiegel des
signierten Stands. Keine Bestandsdaten.

Revision ID: 0085
Revises: 0084
Create Date: 2026-12-02
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0085"
down_revision = "0084"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rastplaetze",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lon", sa.Float(), nullable=False),
        sa.Column("art", sa.String(20), nullable=False, server_default="parkplatz"),
        sa.Column("stellplaetze_lkw", sa.Integer(), nullable=True),
        sa.Column("max_laenge_m", sa.Float(), nullable=True),
        sa.Column("fahrtrichtung_grad", sa.Integer(), nullable=True),
        sa.Column("richtung", sa.String(120), nullable=True),
        sa.Column("versorgung", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("hinweis", sa.Text(), nullable=True),
        sa.Column("aktualisiert_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180", name="ck_rastplaetze_lage"),
        sa.CheckConstraint(
            "fahrtrichtung_grad IS NULL OR (fahrtrichtung_grad >= 0 AND fahrtrichtung_grad < 360)",
            name="ck_rastplaetze_fahrtrichtung",
        ),
    )
    op.create_index("ix_rastplaetze_lat", "rastplaetze", ["lat"])
    op.create_index("ix_rastplaetze_lon", "rastplaetze", ["lon"])


def downgrade() -> None:
    op.drop_index("ix_rastplaetze_lon", table_name="rastplaetze")
    op.drop_index("ix_rastplaetze_lat", table_name="rastplaetze")
    op.drop_table("rastplaetze")
