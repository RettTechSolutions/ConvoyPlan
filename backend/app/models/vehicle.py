import uuid

from sqlalchemy import Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Vehicle(Base):
    __tablename__ = "vehicles"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100))
    callsign: Mapped[str | None] = mapped_column(String(50))
    license_plate: Mapped[str | None] = mapped_column(String(20))
    height_cm: Mapped[int | None] = mapped_column(Integer)
    # Tatsächliche Breite **mit Spiegeln** (so misst Zeichen 264), nicht die aus
    # dem Fahrzeugschein — geprüft an Autobahnbaustellen (services/baustellen.py).
    width_cm: Mapped[int | None] = mapped_column(Integer)
    weight_kg: Mapped[int | None] = mapped_column(Integer)
    # Größte Achslast (Zeichen 263) — gesperrt wird mit der größten im Verband.
    axle_load_kg: Mapped[int | None] = mapped_column(Integer)
    length_cm: Mapped[int | None] = mapped_column(Integer)
    convoy_role: Mapped[str | None] = mapped_column(String(50))
    # Antriebsart: "combustion" (Verbrenner) oder "electric" (E-Fahrzeug)
    propulsion: Mapped[str] = mapped_column(String(20), default="combustion", server_default="combustion")
    # Kraftstoff (Verbrenner)
    tank_capacity_l: Mapped[float | None] = mapped_column(Float, nullable=True)
    fuel_consumption_l100km: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_fuel_l: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Akku (E-Fahrzeug)
    battery_capacity_kwh: Mapped[float | None] = mapped_column(Float, nullable=True)
    consumption_kwh_100km: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_charge_kwh: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Regelbesatzung des Fahrzeugs in der Notation Führer/Unterführer/
    # Mannschaften (0/1/8) — ein Stammdatum: mit wem dieses Fahrzeug
    # üblicherweise ausrückt. Beim Zuordnen zu einem Konvoi wird sie in dessen
    # Sollstärke übernommen (app/api/routes/convoys.py); danach lebt die
    # Planung eigenständig weiter, eine spätere Änderung hier schreibt keine
    # bestehende Marschfolge um. NULL heißt „nicht angegeben", 0 heißt
    # „niemand" — dieselbe Unterscheidung wie in ConvoyVehicle.
    staerke_soll_fuehrer: Mapped[int | None] = mapped_column(Integer, nullable=True)
    staerke_soll_unterfuehrer: Mapped[int | None] = mapped_column(Integer, nullable=True)
    staerke_soll_mannschaften: Mapped[int | None] = mapped_column(Integer, nullable=True)
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    # Direct org scoping — prevents vehicles from leaking across orgs when a user is member of multiple orgs
    org_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True
    )

    owner: Mapped["User"] = relationship(back_populates="vehicles")
    convoy_vehicles: Mapped[list["ConvoyVehicle"]] = relationship(back_populates="vehicle", cascade="all, delete-orphan")
