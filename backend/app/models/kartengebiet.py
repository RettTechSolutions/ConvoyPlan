"""Kartengebiet je Organisation: in welchen Ländern sie planen darf.

Zwei Tabellen, Regeln in ``services/kartengebiet.py``:

- ``organization_kartengebiete``: eine Zeile je Organisation, für die der
  Superadmin entschieden hat. **Keine Zeile heißt Standard der Betriebsart**
  (Hosting-Server: Deutschland, selbst gehostet: die ganze geladene Region).
  ``laender`` NULL in einer vorhandenen Zeile heißt ausdrücklich „ganze
  Region" — das ist nicht dasselbe wie keine Zeile, denn der Standard kann
  sich mit der Betriebsart ändern, eine Entscheidung nicht.
- ``kartengebiet_umrisse``: die Umrisse der Länder aus dem Geofabrik-Index,
  vereinfacht abgelegt. Geprüft wird bei jeder Routenberechnung; das darf
  nicht an der Erreichbarkeit von Geofabrik hängen.
"""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class OrganizationKartengebiet(Base):
    __tablename__ = "organization_kartengebiete"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    # Geofabrik-Pfade wie "europe/germany". NULL = ganze Region.
    laender: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    updated_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class KartengebietUmriss(Base):
    __tablename__ = "kartengebiet_umrisse"

    pfad: Mapped[str] = mapped_column(String(200), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    # GeoJSON-Geometrie (Polygon/MultiPolygon), vereinfacht.
    geometrie: Mapped[dict] = mapped_column(JSONB)
    abgerufen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
