"""Verbindungsprotokoll: wann ein Fahrzeug verbunden war und warum keine Position kam.

Ohne Koordinaten. Geschrieben von ``services/verbindungsprotokoll.py``.
"""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class VerbindungsEreignis(Base):
    __tablename__ = "verbindungs_ereignisse"
    __table_args__ = (
        Index("ix_verbindungs_ereignisse_cv_z", "convoy_id", "vehicle_id", "zeit"),
        Index("ix_verbindungs_ereignisse_zeit", "zeit"),
        # Die App schickt ein Bündel noch einmal, dessen Bestätigung verloren ging.
        Index("uq_verbindungs_ereignisse_geraet_id", "geraet", "ereignis_id", unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    convoy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("convoys.id", ondelete="CASCADE"))
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    zeit: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    art: Mapped[str] = mapped_column(String(20))
    grund: Mapped[str | None] = mapped_column(String(20), nullable=True)
    dauer_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Prüfwert der Gerätekennung, nur innerhalb eines Konvois vergleichbar. NULL: Client ohne Kennung.
    geraet: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Betriebssystem und Fassung der App. NULL: Der Server hat es selbst beobachtet.
    app: Mapped[str | None] = mapped_column(String(40), nullable=True)
    ereignis_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
