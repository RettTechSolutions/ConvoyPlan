import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class GeplanteTeilung(Base):
    """An einem Wegpunkt des Stamms soll eine Gruppe abgehen (services/geplante_teilung.py).

    Die Gruppe ist bis dahin ein Unterkonvoi ohne ``geteilt_at`` und ohne Fahrzeuge."""

    __tablename__ = "geplante_teilungen"
    __table_args__ = (
        UniqueConstraint("gruppe_id", name="uq_geplante_teilungen_gruppe"),
        Index("ix_geplante_teilungen_stamm", "stamm_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    stamm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("convoys.id", ondelete="CASCADE"))
    gruppe_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("convoys.id", ondelete="CASCADE"))
    # Beide am Stamm; ohne Treffpunkt endet die Gruppe an ihrem Ziel.
    wegpunkt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("waypoints.id", ondelete="CASCADE"))
    treffpunkt_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("waypoints.id", ondelete="SET NULL"), nullable=True
    )
    # Das Ziel als Wegpunkt der Gruppe; ohne Treffpunkt ist es ihr ``end_point``.
    ziel_wegpunkt_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("waypoints.id", ondelete="SET NULL"), nullable=True
    )
    # Vorgemerkte Fahrzeug-IDs; bis zur Teilung stehen sie in der Marschfolge des Stamms.
    fahrzeuge: Mapped[list] = mapped_column(JSON, default=list)
    # Start oder Ende der Gruppe haben sich seit der letzten Berechnung bewegt.
    route_veraltet: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # Vom Takt gesetzt (services/teilung_punkte.py); ``gruppe_weg_at``: Sie war seit der
    # Teilung am Ziel oder weit weg, erst dann zählt der Treffpunkt.
    teilung_erreicht_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    geteilt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    gruppe_weg_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    treffpunkt_erreicht_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    zusammengefuehrt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
