import uuid
from datetime import datetime

from geoalchemy2 import Geometry
from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Zusammenfuehrung(Base):
    """Fahrzeuge einer Gruppe kamen in ihren Stamm zurück (services/konvoi_zusammenfuehren.py)."""

    __tablename__ = "zusammenfuehrungen"
    __table_args__ = (
        Index("ix_zusammenfuehrungen_stamm", "stamm_id", "wann"),
        Index("ix_zusammenfuehrungen_gruppe", "gruppe_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    stamm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("convoys.id", ondelete="CASCADE"))
    gruppe_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("convoys.id", ondelete="CASCADE"))
    wann: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Ziel und Route des Stamms bis ``wann``. Die Aktionsseite braucht sie weiter: Ein
    # Halt von davor stünde mit dem neuen Ziel an einem anderen Ort.
    ziel_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    ziel_lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    route = mapped_column(Geometry("LINESTRING", srid=4326, spatial_index=False), nullable=True)
    distance_m: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Der Planungsstand davor und der Hash des Stands danach, für „Rückgängig“.
    vorher: Mapped[dict] = mapped_column(JSON)
    nachher: Mapped[str] = mapped_column(String(64))


class GruppenFahrt(Base):
    """Von wann bis wann ein zurückgekehrtes Fahrzeug in der Gruppe fuhr.

    ``convoy_vehicles`` kennt nur, wer jetzt in einem Konvoi steht; ohne diese Zeile
    hätte die Gruppe nach dem Zusammenführen weder Strecke noch Fahrzeuge."""

    __tablename__ = "gruppen_fahrten"
    __table_args__ = (
        Index("ix_gruppen_fahrten_gruppe", "gruppe_id"),
        Index("ix_gruppen_fahrten_zusammenfuehrung", "zusammenfuehrung_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    gruppe_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("convoys.id", ondelete="CASCADE"))
    vehicle_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("vehicles.id", ondelete="SET NULL"), nullable=True
    )
    zusammenfuehrung_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("zusammenfuehrungen.id", ondelete="CASCADE")
    )
    von: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    bis: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reihenfolge: Mapped[int] = mapped_column(Integer)
    spitze: Mapped[bool] = mapped_column(Boolean)
    fahrzeug_name: Mapped[str] = mapped_column(String(100))
