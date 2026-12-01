"""Kartengebiet je Organisation: in welchen Ländern sie planen darf.

Keine Zeile heißt Standard der Betriebsart (``services/kartengebiet.py``):
auf dem Hosting-Server Deutschland, selbst gehostet die ganze Region.
Anders als bei den Modulen (``0068``) schreibt diese Migration bewusst
**nichts** für bestehende Organisationen: so entschieden, auch Bestands-
organisationen auf dem Hosting-Server gilt ab dem Update Deutschland, bis der
Betreiber weitere Länder freischaltet.

``kartengebiet_umrisse`` bleibt leer; gefüllt wird beim ersten Bedarf aus dem
Geofabrik-Index.

Revision ID: 0078
Revises: 0077
Create Date: 2026-12-01
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0078"
down_revision = "0077"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "organization_kartengebiete",
        sa.Column(
            "organization_id",
            sa.UUID(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("laender", postgresql.JSONB(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column(
            "updated_by_id",
            sa.UUID(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_table(
        "kartengebiet_umrisse",
        sa.Column("pfad", sa.String(200), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("geometrie", postgresql.JSONB(), nullable=False),
        sa.Column("abgerufen_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("kartengebiet_umrisse")
    op.drop_table("organization_kartengebiete")
