"""Leitstellen zwischen Instanzen abgleichen.

Selbst gehostet: `zentral_id`/`zentral_stand`/`zentral_hash` verknüpfen eine
Leitstelle mit dem Katalog des Hosting-Servers, `zentral_einreichung`/
`zentral_hinweis` halten den Stand einer Einreichung dort. Hosting-Server:
`herkunft_*` sagt, von welcher Instanz ein Vorschlag kam.

Bestandszeilen bleiben unverknüpft: Der erste Abgleich legt zentrale Einträge
neu an, wo kein lokaler mit überlappendem Gebiet steht — verknüpft wird nichts
auf Verdacht.

Revision ID: 0079
Revises: 0078
Create Date: 2026-12-01
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0079"
down_revision = "0078"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("leitstellen", sa.Column("zentral_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("leitstellen", sa.Column("zentral_stand", sa.DateTime(timezone=True), nullable=True))
    op.add_column("leitstellen", sa.Column("zentral_hash", sa.String(64), nullable=True))
    op.add_column("leitstellen", sa.Column("zentral_einreichung", sa.String(16), nullable=True))
    op.add_column("leitstellen", sa.Column("zentral_hinweis", sa.String(500), nullable=True))
    op.add_column("leitstellen", sa.Column("herkunft_instanz", sa.String(64), nullable=True))
    op.add_column("leitstellen", sa.Column("herkunft_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("leitstellen", sa.Column("herkunft_url", sa.String(255), nullable=True))
    op.create_unique_constraint("leitstellen_zentral_id_key", "leitstellen", ["zentral_id"])
    op.create_index(
        "uq_leitstellen_herkunft",
        "leitstellen",
        ["herkunft_instanz", "herkunft_id"],
        unique=True,
        postgresql_where=sa.text("herkunft_instanz IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_leitstellen_herkunft", table_name="leitstellen")
    op.drop_constraint("leitstellen_zentral_id_key", "leitstellen", type_="unique")
    for spalte in (
        "herkunft_url", "herkunft_id", "herkunft_instanz", "zentral_hinweis",
        "zentral_einreichung", "zentral_hash", "zentral_stand", "zentral_id",
    ):
        op.drop_column("leitstellen", spalte)
