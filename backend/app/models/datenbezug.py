"""Datenbezug: Abrufprotokoll und Sperren (nur auf dem Hosting-Server gefüllt).

Regeln in `services/datenbezug.py`. Der Lizenzschlüssel steht nirgends, nur sein
SHA-256 (`lizenz_fp`) — wie Abruf-Token und Gerätecodes.
"""
import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class DatenbezugAbruf(Base):
    """Eine Anfrage nach einem Datensatz, auch eine abgelehnte."""

    __tablename__ = "datenbezug_abrufe"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    zeit: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    # z. B. "leitstellen.katalog", "leitstellen.eingang"
    datensatz: Mapped[str] = mapped_column(String(64))
    instanz: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    lizenz_fp: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    lizenz_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    kunde: Mapped[str | None] = mapped_column(String(200), nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # "ok" oder ein Grund aus datenbezug.GRUENDE
    ergebnis: Mapped[str] = mapped_column(String(32))


class DatenbezugSperre(Base):
    """Gesperrte Lizenz (Fingerabdruck) oder Instanz — kein Datenbezug mehr."""

    __tablename__ = "datenbezug_sperren"
    __table_args__ = (
        CheckConstraint("art IN ('lizenz', 'instanz')", name="ck_datenbezug_sperren_art"),
        UniqueConstraint("art", "wert", name="uq_datenbezug_sperren_art_wert"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # "lizenz" (wert = SHA-256 des Schlüssels) oder "instanz" (wert = Instanzkennung)
    art: Mapped[str] = mapped_column(String(16))
    wert: Mapped[str] = mapped_column(String(64))
    grund: Mapped[str | None] = mapped_column(String(500), nullable=True)
    seit: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    von: Mapped[str | None] = mapped_column(String(255), nullable=True)
