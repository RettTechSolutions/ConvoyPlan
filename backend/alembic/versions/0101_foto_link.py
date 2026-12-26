"""Aktionsseite: Foto-Link als dritter Eingang für Beiträge.

Zwei Tabellen (Upload-Links je Konvoi, Geräte je Link), vier Spalten am Beitrag
(``foto_link_id``, ``foto_geraet_id``, ``upload_id``, ``ort_quelle``) und
``quelle = 'foto_link'``. Spec: ``docs/superpowers/specs/2026-12-25-foto-link-design.md``.

Revision ID: 0101
Revises: 0100
Create Date: 2026-12-25
"""
import sqlalchemy as sa
from alembic import op

revision = "0101"
down_revision = "0100"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "public_tracker_foto_links",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tracker_id", sa.Uuid(), nullable=False),
        sa.Column("convoy_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by_id", sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["tracker_id", "convoy_id"],
            ["public_tracker_convoys.tracker_id", "public_tracker_convoys.convoy_id"],
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_public_tracker_foto_links_konvoi", "public_tracker_foto_links",
        ["tracker_id", "convoy_id"],
    )
    op.create_table(
        "public_tracker_foto_geraete",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "link_id", sa.Uuid(),
            sa.ForeignKey("public_tracker_foto_links.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("kennung_hash", sa.String(64), nullable=False),
        sa.Column("freigegeben_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("gesperrt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint(
            "link_id", "kennung_hash", name="uq_public_tracker_foto_geraete_kennung"
        ),
    )

    op.add_column(
        "public_tracker_posts",
        sa.Column(
            "foto_link_id", sa.Uuid(),
            sa.ForeignKey("public_tracker_foto_links.id", ondelete="SET NULL"), nullable=True,
        ),
    )
    op.add_column(
        "public_tracker_posts",
        sa.Column(
            "foto_geraet_id", sa.Uuid(),
            sa.ForeignKey("public_tracker_foto_geraete.id", ondelete="SET NULL"), nullable=True,
        ),
    )
    op.add_column("public_tracker_posts", sa.Column("upload_id", sa.Uuid(), nullable=True))
    op.add_column("public_tracker_posts", sa.Column("ort_quelle", sa.String(10), nullable=True))
    op.create_index(
        "uq_public_tracker_posts_upload", "public_tracker_posts", ["foto_link_id", "upload_id"],
        unique=True, postgresql_where=sa.text("upload_id IS NOT NULL"),
    )
    for name, spalte in (
        ("ix_public_tracker_posts_foto_geraet", "foto_geraet_id"),
        ("ix_public_tracker_posts_foto_link", "foto_link_id"),
    ):
        op.create_index(
            name, "public_tracker_posts", [spalte],
            postgresql_where=sa.text(f"{spalte} IS NOT NULL"),
        )
    op.create_check_constraint(
        "ck_public_tracker_posts_ort_quelle", "public_tracker_posts",
        "ort_quelle IN ('gps', 'aufnahme', 'eingang', 'hand')",
    )
    op.drop_constraint("ck_public_tracker_posts_quelle", "public_tracker_posts", type_="check")
    op.create_check_constraint(
        "ck_public_tracker_posts_quelle", "public_tracker_posts",
        "quelle IN ('telegram', 'whatsapp', 'foto_link')",
    )


def downgrade() -> None:
    # Der alte CHECK kennt ``foto_link`` nicht, und der alte Code weiß mit diesen
    # Beiträgen nichts anzufangen (Bilder fallen per CASCADE mit).
    op.execute("DELETE FROM public_tracker_posts WHERE quelle = 'foto_link'")
    op.drop_constraint("ck_public_tracker_posts_quelle", "public_tracker_posts", type_="check")
    op.create_check_constraint(
        "ck_public_tracker_posts_quelle", "public_tracker_posts",
        "quelle IN ('telegram', 'whatsapp')",
    )
    op.drop_constraint("ck_public_tracker_posts_ort_quelle", "public_tracker_posts", type_="check")
    op.drop_index("ix_public_tracker_posts_foto_link", "public_tracker_posts")
    op.drop_index("ix_public_tracker_posts_foto_geraet", "public_tracker_posts")
    op.drop_index("uq_public_tracker_posts_upload", "public_tracker_posts")
    op.drop_column("public_tracker_posts", "ort_quelle")
    op.drop_column("public_tracker_posts", "upload_id")
    op.drop_column("public_tracker_posts", "foto_geraet_id")
    op.drop_column("public_tracker_posts", "foto_link_id")
    op.drop_table("public_tracker_foto_geraete")
    op.drop_index("ix_public_tracker_foto_links_konvoi", "public_tracker_foto_links")
    op.drop_table("public_tracker_foto_links")
