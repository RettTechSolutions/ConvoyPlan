"""Veröffentlichte Datenstände des Hosting-Servers (services/datenstand.py).

Eine Zeile je Version und Datensatz. Der Inhalt ist kanonisches JSON, gzip-
komprimiert; `sha256` gilt für die entpackten Bytes. Signiert wird erst bei der
Auslieferung, je Empfänger — deshalb steht hier keine Signatur.
"""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Integer, LargeBinary, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Datenstand(Base):
    __tablename__ = "datenstaende"
    __table_args__ = (UniqueConstraint("datensatz", "version", name="uq_datenstaende_datensatz_version"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    datensatz: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int] = mapped_column(Integer)
    erstellt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    erstellt_von: Mapped[str | None] = mapped_column(String(255), nullable=True)
    inhalt: Mapped[bytes] = mapped_column(LargeBinary)
    sha256: Mapped[str] = mapped_column(String(64))
    anzahl: Mapped[int] = mapped_column(Integer)
    # {"neu"|"geaendert"|"entfernt": {"anzahl": n, "namen": [...]}} gegenüber der Version davor
    aenderungen: Mapped[dict] = mapped_column(JSONB)
