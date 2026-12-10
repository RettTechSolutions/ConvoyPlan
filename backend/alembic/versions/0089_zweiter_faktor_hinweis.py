"""Hinweis auf den zweiten Faktor: bis wann er zurückgestellt ist.

Konten ohne TOTP und ohne Passkey bekommen nach dem Login einen Dialog
(``services/zweiter_faktor.py``). „Später erinnern" stellt ihn sieben Tage
zurück — in der Datenbank, damit es auf jedem Gerät gilt. NULL heißt: nie
zurückgestellt. Spec: ``docs/superpowers/specs/2026-12-09-zweiter-faktor-hinweis-design.md``.

Revision ID: 0089
Revises: 0088
Create Date: 2026-12-09
"""
import sqlalchemy as sa
from alembic import op

revision = "0089"
down_revision = "0088"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("zweiter_faktor_hinweis_bis", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "zweiter_faktor_hinweis_bis")
