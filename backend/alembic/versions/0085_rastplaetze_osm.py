"""Rastplätze aus OpenStreetMap: Herkunft und Stand des letzten Imports.

`quelle` ('redaktion' | 'osm') geht mit dem Datenstand hinaus (Namensnennung,
ODbL). `osm_ref`, `osm_land` und `osm_hash` bleiben auf dem Hosting-Server: der
Hash ist der Inhalt, den der letzte Import geschrieben hat — weicht der Eintrag
davon ab, hat ihn jemand von Hand geändert, und ein neuer Import lässt ihn stehen.

Revision ID: 0085
Revises: 0084
Create Date: 2026-12-02
"""
import sqlalchemy as sa
from alembic import op

revision = "0085"
down_revision = "0084"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("rastplaetze", sa.Column("quelle", sa.String(12), nullable=False, server_default="redaktion"))
    op.add_column("rastplaetze", sa.Column("osm_ref", sa.String(40), nullable=True))
    op.add_column("rastplaetze", sa.Column("osm_land", sa.String(2), nullable=True))
    op.add_column("rastplaetze", sa.Column("osm_hash", sa.String(64), nullable=True))
    op.create_unique_constraint("uq_rastplaetze_osm_ref", "rastplaetze", ["osm_ref"])
    op.create_check_constraint("ck_rastplaetze_quelle", "rastplaetze", "quelle IN ('redaktion', 'osm')")


def downgrade() -> None:
    op.drop_constraint("ck_rastplaetze_quelle", "rastplaetze", type_="check")
    op.drop_constraint("uq_rastplaetze_osm_ref", "rastplaetze", type_="unique")
    for spalte in ("osm_hash", "osm_land", "osm_ref", "quelle"):
        op.drop_column("rastplaetze", spalte)
