"""Fahrtaufzeichnung: gefahrene Strecke je Fahrzeug, geplante Route zur Fahrt.

Zwei Tabellen (``fahrt_punkte``, ``fahrt_plaene``), der Schalter
``convoys.fahrt_aufzeichnen``, der Abschlusszeitpunkt ``convoys.abgeschlossen_at``
und die Löschfrist je Organisation. Spec:
``docs/superpowers/specs/2026-12-14-fahrtaufzeichnung-design.md``.

Revision ID: 0093
Revises: 0092
Create Date: 2026-12-14
"""
import sqlalchemy as sa
from alembic import op

revision = "0093"
down_revision = "0092"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "convoys",
        sa.Column("fahrt_aufzeichnen", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("convoys", sa.Column("abgeschlossen_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "organizations",
        sa.Column("fahrt_aufbewahrung_tage", sa.Integer(), nullable=False, server_default="90"),
    )
    op.create_check_constraint(
        "ck_organizations_fahrt_aufbewahrung_tage",
        "organizations",
        "fahrt_aufbewahrung_tage BETWEEN 7 AND 730",
    )

    op.create_table(
        "fahrt_punkte",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "convoy_id", sa.Uuid(), sa.ForeignKey("convoys.id", ondelete="CASCADE"), nullable=False
        ),
        # Das Fahrzeug darf nach dem Marsch aus dem Pool verschwinden; Name und
        # Farbe stehen deshalb am Punkt.
        sa.Column(
            "vehicle_id", sa.Uuid(), sa.ForeignKey("vehicles.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("fahrzeug_name", sa.String(100), nullable=False),
        sa.Column("fahrzeug_farbe", sa.String(20), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lon", sa.Float(), nullable=False),
        sa.Column("quelle", sa.String(20), nullable=True),
    )
    # Eindeutig: ein wiederholtes Tracker-Bündel (Antwort verloren) speichert nichts doppelt.
    op.create_index(
        "ix_fahrt_punkte_cv_t", "fahrt_punkte", ["convoy_id", "vehicle_id", "recorded_at"],
        unique=True,
    )

    op.create_table(
        "fahrt_plaene",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "convoy_id", sa.Uuid(), sa.ForeignKey("convoys.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("gueltig_ab", sa.DateTime(timezone=True), nullable=False),
        sa.Column("geojson", sa.JSON(), nullable=False),
        sa.Column("distance_m", sa.Integer(), nullable=True),
        sa.Column("duration_s", sa.Integer(), nullable=True),
        sa.Column("wegpunkte", sa.JSON(), nullable=False),
    )
    op.create_index("ix_fahrt_plaene_cv_ab", "fahrt_plaene", ["convoy_id", "gueltig_ab"])


def downgrade() -> None:
    op.drop_index("ix_fahrt_plaene_cv_ab", table_name="fahrt_plaene")
    op.drop_table("fahrt_plaene")
    op.drop_index("ix_fahrt_punkte_cv_t", table_name="fahrt_punkte")
    op.drop_table("fahrt_punkte")
    op.drop_constraint("ck_organizations_fahrt_aufbewahrung_tage", "organizations", type_="check")
    op.drop_column("organizations", "fahrt_aufbewahrung_tage")
    op.drop_column("convoys", "abgeschlossen_at")
    op.drop_column("convoys", "fahrt_aufzeichnen")
