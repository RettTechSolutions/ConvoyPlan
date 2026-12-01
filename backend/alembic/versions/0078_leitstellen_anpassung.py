"""Leitstellen: Anpassungen globaler Einträge je Organisation.

`basis_id` verweist von einer org-eigenen Leitstelle auf die globale, die sie
für diese Organisation ersetzt; `basis_stand` hält fest, auf welchem Stand der
globalen sie beruht, `aktualisiert_at` ist dieser Stand. Bestandszeilen
bekommen ihren `created_at` als Stand — eine frühere Änderung ist unbekannt,
und keine bestehende Zeile ist eine Anpassung.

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
    op.add_column(
        "leitstellen",
        sa.Column(
            "basis_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("leitstellen.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column("leitstellen", sa.Column("basis_stand", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "leitstellen",
        sa.Column("aktualisiert_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.execute("UPDATE leitstellen SET aktualisiert_at = created_at WHERE created_at IS NOT NULL")
    op.create_index("ix_leitstellen_basis_id", "leitstellen", ["basis_id"])
    # Eine Anpassung je Organisation und globaler Leitstelle — zwei verdeckten
    # dieselbe, und der Kanalwechsel nennte beide.
    op.create_index(
        "uq_leitstellen_org_basis",
        "leitstellen",
        ["org_id", "basis_id"],
        unique=True,
        postgresql_where=sa.text("basis_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_leitstellen_org_basis", table_name="leitstellen")
    op.drop_index("ix_leitstellen_basis_id", table_name="leitstellen")
    op.drop_column("leitstellen", "aktualisiert_at")
    op.drop_column("leitstellen", "basis_stand")
    op.drop_column("leitstellen", "basis_id")
