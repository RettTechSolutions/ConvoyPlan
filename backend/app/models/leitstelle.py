import uuid
from datetime import datetime

from geoalchemy2 import Geometry
from sqlalchemy import DateTime, ForeignKey, Index, JSON, String, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


# Status-Werte einer Leitstelle:
#   "global"   — für alle Organisationen sichtbar (vom Superadmin angelegt oder
#                ein freigegebener Vorschlag); org_id ist NULL.
#   "local"    — gehört einer Organisation, nur für diese sichtbar.
#   "pending"  — von einer Organisation als Vorschlag eingereicht, wartet auf
#                Review durch den Superadmin.
#   "rejected" — Vorschlag wurde abgelehnt, bleibt org-lokal.
#
# Eine org-eigene Zeile mit `basis_id` ist die **Anpassung** einer globalen
# Leitstelle (Migration 0078): Sie verdeckt die globale für diese eine
# Organisation (Liste, Karte, Kanalwechsel) und kann als Änderungsvorschlag
# eingereicht werden. Die Regeln stehen in app/services/leitstellen_anpassung.py.
LEITSTELLE_STATUSES = ("global", "local", "pending", "rejected")


class Leitstelle(Base):
    __tablename__ = "leitstellen"
    __table_args__ = (
        # Eine Anpassung je Organisation und globaler Leitstelle (Migration 0078).
        Index(
            "uq_leitstellen_org_basis", "org_id", "basis_id",
            unique=True, postgresql_where=text("basis_id IS NOT NULL"),
        ),
        # Eine Einreichung je Instanz und lokaler Kennung (wiederholbar).
        Index(
            "uq_leitstellen_herkunft", "herkunft_instanz", "herkunft_id",
            unique=True, postgresql_where=text("herkunft_instanz IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100))
    anrufgruppe: Mapped[str] = mapped_column(String(50))
    zusatz_kanaele: Mapped[list | None] = mapped_column(JSON, nullable=True)
    geometry = mapped_column(Geometry("GEOMETRY", srid=4326), nullable=True)
    # Schlüssel der gewählten Gebiete, sofern das Gebiet über die Gebietsauswahl
    # statt als freies Polygon definiert wurde. Ermöglicht u. a. die Markierung
    # bereits vergebener Gebiete. Format: ISO-Länderkürzel + Landesschlüssel —
    # "DE-08115" (AGS), "AT-322" (Bezirkskennziffer), "CH-040" (Kanton),
    # "LI-000"; siehe app/schemas/leitstelle.py und Migration 0039.
    district_codes: Mapped[list | None] = mapped_column(JSON, nullable=True)

    # Org-Zuordnung & Vorschlags-Workflow
    org_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(20), server_default="global", default="global")
    proposed_by_org_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True
    )
    review_note: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # Anpassung einer globalen Leitstelle (siehe oben). SET NULL: Verschwindet
    # die globale, bleibt die Anpassung als gewöhnliche org-eigene stehen.
    basis_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("leitstellen.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # `aktualisiert_at` der globalen beim Anlegen der Anpassung — weicht er
    # später ab, hat jemand die globale seitdem geändert.
    basis_stand: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # ── Abgleich zwischen Instanzen (Migration 0079, services/leitstellen_abgleich.py)
    # Selbst gehostet: Verknüpfung mit dem zentralen Katalog. `zentral_hash` ist der
    # Inhalt, wie er zuletzt übernommen wurde — weicht der heutige ab, wurde lokal
    # geändert, und der Abgleich überschreibt nicht.
    zentral_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True, unique=True)
    zentral_stand: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    zentral_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Einreichung beim Hersteller: "offen", "abgelehnt", "erledigt"; Hinweis bei Ablehnung.
    zentral_einreichung: Mapped[str | None] = mapped_column(String(16), nullable=True)
    zentral_hinweis: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Hosting-Server: woher ein eingereichter Vorschlag kommt (statt proposed_by_org_id).
    herkunft_instanz: Mapped[str | None] = mapped_column(String(64), nullable=True)
    herkunft_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    herkunft_url: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Gesetzt von jeder Stelle, die Inhalt ändert (leitstellen_anpassung.geaendert),
    # nicht per onupdate: eine Statusänderung (Einreichen, Ablehnen) ist keine
    # inhaltliche, und sie soll Anpassungen anderer nicht als veraltet markieren.
    aktualisiert_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
