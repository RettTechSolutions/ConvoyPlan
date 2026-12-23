"""Feste Abfahrtszeit je Wegpunkt statt einer Haltezeit in Minuten.

``waypoints.abfahrt_fest`` ist Ortszeit ohne Zone wie ``planned_departure``
(siehe 0030). Gesetzt heißt: ``hold_duration_min`` wird daraus und aus der
Ankunft abgeleitet (``services/zeitplan.py``). NULL heißt Haltezeit von Hand —
das gilt für jeden bestehenden Wegpunkt.

Revision ID: 0099
Revises: 0098
Create Date: 2026-12-23
"""
import sqlalchemy as sa
from alembic import op

revision = "0099"
down_revision = "0098"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("waypoints", sa.Column("abfahrt_fest", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("waypoints", "abfahrt_fest")
