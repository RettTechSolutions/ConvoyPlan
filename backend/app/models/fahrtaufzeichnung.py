"""Fahrtaufzeichnung: gefahrene Punkte je Fahrzeug und die zur Fahrt eingefrorene
geplante Route. Geschrieben von ``services/fahrtaufzeichnung.py``; nur ``admin``
und ``planer`` lesen sie. Spec: docs/superpowers/specs/2026-12-14-fahrtaufzeichnung-design.md."""
import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class FahrtPunkt(Base):
    __tablename__ = "fahrt_punkte"
    # Eindeutig: ein Tracker wiederholt ein Bündel, dessen Antwort verloren ging;
    # ``aufzeichnen`` fügt mit ON CONFLICT DO NOTHING ein. NULL (Fahrzeug gelöscht)
    # kollidiert nicht — dorthin schreibt niemand mehr.
    __table_args__ = (
        Index("ix_fahrt_punkte_cv_t", "convoy_id", "vehicle_id", "recorded_at", unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    convoy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("convoys.id", ondelete="CASCADE"))
    # SET NULL: das Fahrzeug kann nach dem Marsch aus dem Pool gelöscht werden,
    # die Fahrt bleibt mit Name und Farbe lesbar.
    vehicle_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("vehicles.id", ondelete="SET NULL"), nullable=True
    )
    fahrzeug_name: Mapped[str] = mapped_column(String(100))
    fahrzeug_farbe: Mapped[str | None] = mapped_column(String(20), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    # "tracker" oder NULL (Telefon), wie ``vehicle_positions.quelle``.
    quelle: Mapped[str | None] = mapped_column(String(20), nullable=True)


class FahrtPlan(Base):
    """Die Route, wie sie zu Beginn der Fahrt galt — danach nicht mehr verändert."""

    __tablename__ = "fahrt_plaene"
    __table_args__ = (Index("ix_fahrt_plaene_cv_ab", "convoy_id", "gueltig_ab"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    convoy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("convoys.id", ondelete="CASCADE"))
    gueltig_ab: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    geojson: Mapped[dict] = mapped_column(JSON)
    distance_m: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # [{name, type, lat, lon, order_index}]
    wegpunkte: Mapped[list] = mapped_column(JSON)
