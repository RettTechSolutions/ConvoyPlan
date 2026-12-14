import re
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def _slugify(text: str) -> str:
    """'Rettdienst München' → 'rettdienst-munchen'"""
    text = text.lower()
    text = text.translate(str.maketrans("äöüß", "aous"))
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")[:80].strip("-")


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(150))
    description: Mapped[str | None] = mapped_column(Text)
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Demo sessions only: when the retention job deletes the org. Extendable by
    # the superadmin; NULL for regular orgs (and legacy demo rows → fallback
    # created_at + demo session TTL).
    demo_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Demo sessions only: client IP at session creation and the resolved rough
    # location ("Stadt, Region, Land"), so the superadmin can associate demo
    # sessions with interested parties. Deleted together with the org.
    demo_created_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    demo_created_location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # JSON dict of branding overrides (app_name, colors, logo filenames).
    # NULL = no override, the org inherits the platform branding.
    branding: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Wie oft die Tracker dieser Organisation in Fahrt senden (``buendel_s``).
    # NULL = Standard aus ``services/ortungsgeraet.TAKT``; erlaubt ist nur
    # ``BUENDEL_WAHL``.
    tracker_buendel_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Wie lange eine Fahrtaufzeichnung nach dem letzten Punkt des Konvois
    # aufbewahrt wird (Tage, 7–730; Migration 0093).
    fahrt_aufbewahrung_tage: Mapped[int] = mapped_column(Integer, default=90, server_default="90")

    owner: Mapped["User"] = relationship(foreign_keys=[owner_id])
    members: Mapped[list["UserOrganization"]] = relationship(back_populates="organization", cascade="all, delete-orphan")
    # Die Datenbank löscht die Konvois mit (Migration 0050). passive_deletes hält
    # das ORM davon ab, vorher organization_id auf NULL zu setzen und sie so
    # als Waisen zurückzulassen.
    convoys: Mapped[list["Convoy"]] = relationship(
        back_populates="org", cascade="all", passive_deletes=True
    )


class UserOrganization(Base):
    __tablename__ = "user_organizations"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    # admin | planer | fahrer | beobachter
    role: Mapped[str] = mapped_column(String(30), default="beobachter")
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    organization: Mapped["Organization"] = relationship(back_populates="members")
    user: Mapped["User"] = relationship(back_populates="org_memberships")
