"""Wiederherstellungspunkt einer Organisation: gepackter Stand ihrer Konvois und Fahrzeuge.

Der Stand liegt als ``bytea`` in der Datenbank, also im Backup
(``services/wiederherstellung.py``). Kein Inhalt der Organisation im Sinne des
Exports — die Tabelle steht in ``org_export.NICHT_EXPORTIERT``.
"""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, LargeBinary, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Wiederherstellungspunkt(Base):
    __tablename__ = "org_wiederherstellungspunkte"
    __table_args__ = (
        Index("ix_org_wiederherstellungspunkte_organization_id", "organization_id", "erstellt_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    erstellt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Zuletzt festgestellt, dass der Stand unverändert ist (statt eines neuen Punkts).
    geprueft_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    anlass: Mapped[str] = mapped_column(String(20))  # zeitplan | manuell
    format_version: Mapped[int] = mapped_column(Integer)
    alembic_rev: Mapped[str | None] = mapped_column(String(64), nullable=True)
    inhalt_sha256: Mapped[str] = mapped_column(String(64))
    groesse_bytes: Mapped[int] = mapped_column(Integer)
    # Megabytes je Punkt: nur laden, wer den Stand braucht (``undefer``,
    # wiederherstellung_lauf._stand). Liste und Hash-Vergleich kommen ohne aus.
    daten: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    anzahl_konvois: Mapped[int] = mapped_column(Integer)
    anzahl_fahrzeuge: Mapped[int] = mapped_column(Integer)
    erstellt_von: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
