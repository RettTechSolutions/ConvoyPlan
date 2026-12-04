"""Melder per Mail über den Stand seiner Meldung informieren.

Der Hosting-Server mailt dem Melder bei relevanten Statuswechseln und bei einer
Antwort (services/melder_benachrichtigung.py). Dafür: die Wahl des Melders
(`benachrichtigen`), die Antwort, die getrennt von der internen Notiz steht,
und der Stand der Vormerkung.

Bestehende Zeilen bekommen `benachrichtigen = true` — wie eine Meldung einer
alten Instanz, die das Feld nicht kennt. Gemailt wird trotzdem erst nach der
nächsten Änderung, denn vorgemerkt ist nichts.

Revision ID: 0082
Revises: 0081
Create Date: 2026-12-04
"""
import sqlalchemy as sa
from alembic import op

revision = "0082"
down_revision = "0081"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "feedback_reports",
        sa.Column("benachrichtigen", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column("feedback_reports", sa.Column("antwort", sa.Text(), nullable=True))
    op.add_column(
        "feedback_reports",
        sa.Column("benachrichtigung_faellig_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "feedback_reports",
        sa.Column("benachrichtigung_vorgemerkt_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("feedback_reports", sa.Column("benachrichtigt_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("feedback_reports", sa.Column("benachrichtigt_stand", sa.String(80), nullable=True))
    op.add_column("feedback_reports", sa.Column("benachrichtigung_fehler", sa.String(32), nullable=True))
    op.create_index(
        "ix_feedback_reports_benachrichtigung_faellig_at",
        "feedback_reports",
        ["benachrichtigung_faellig_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_feedback_reports_benachrichtigung_faellig_at", table_name="feedback_reports")
    op.drop_column("feedback_reports", "benachrichtigung_fehler")
    op.drop_column("feedback_reports", "benachrichtigt_stand")
    op.drop_column("feedback_reports", "benachrichtigt_at")
    op.drop_column("feedback_reports", "benachrichtigung_vorgemerkt_at")
    op.drop_column("feedback_reports", "benachrichtigung_faellig_at")
    op.drop_column("feedback_reports", "antwort")
    op.drop_column("feedback_reports", "benachrichtigen")
