import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, Field

# Gebietsschlüssel: ISO-Länderkürzel, Bindestrich, Schlüssel der jeweiligen
# Landesebene — "DE-08115" (AGS), "AT-322" (Bezirkskennziffer), "CH-040"
# (Kanton), "LI-000". Das Präfix ist Pflicht, weil sich die Nummernkreise sonst
# überschneiden: der dreistellige österreichische Bezirk "401" und ein
# deutscher AGS-Anfang wären nicht mehr auseinanderzuhalten.
#
# Die Prüfung ist bewusst nur formal — welche Schlüssel es wirklich gibt, steht
# in `frontend/static/geo/gebiete.geojson`, und die Liste hier gegen den
# Geodatensatz zu spiegeln hieße, sie bei jeder Gebietsreform doppelt zu pflegen.
DistrictCode = Annotated[str, Field(pattern=r"^(DE|AT|CH|LI)-[A-Za-z0-9]{1,10}$")]


class ZusatzKanal(BaseModel):
    name: str
    kanal: str


class LeistelleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    anrufgruppe: str = Field(min_length=1, max_length=50)
    zusatz_kanaele: list[ZusatzKanal] = []
    district_codes: list[DistrictCode] | None = None


class LeistelleUpdate(BaseModel):
    name: str | None = None
    anrufgruppe: str | None = None
    zusatz_kanaele: list[ZusatzKanal] | None = None
    district_codes: list[DistrictCode] | None = None


class LeistelleAnpassen(LeistelleUpdate):
    """Globale Leitstelle für die eigene Organisation anpassen.

    Ohne Felder entsteht eine unveränderte Kopie. `einreichen` legt sie gleich
    als Änderungsvorschlag vor — „für uns speichern" und „vorschlagen" in einem.
    """
    einreichen: bool = False


class LeistelleReject(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class LeitstelleAenderung(BaseModel):
    """Ein Feld, das ein Änderungsvorschlag an der globalen Leitstelle ändert."""
    feld: str
    vorher: Any = None
    nachher: Any = None
    hinzu: list[Any] | None = None
    entfernt: list[Any] | None = None


class LeistelleResponse(BaseModel):
    id: uuid.UUID
    name: str
    anrufgruppe: str
    zusatz_kanaele: list[ZusatzKanal]
    has_geometry: bool
    district_codes: list[str] = []
    org_id: uuid.UUID | None = None
    org_name: str | None = None
    status: str = "global"
    proposed_by_org_id: uuid.UUID | None = None
    proposed_by_org_name: str | None = None
    review_note: str | None = None
    # Anpassung einer globalen Leitstelle (siehe services/leitstellen_anpassung.py)
    basis_id: uuid.UUID | None = None
    basis_name: str | None = None
    # Die globale wurde geändert, seit die Anpassung von ihr abgeleitet ist.
    basis_geaendert: bool = False
    # Nur an Vorschlägen mit Basis: was sich gegenüber der globalen ändert.
    aenderungen: list[LeitstelleAenderung] | None = None
    # Abgleich zwischen Instanzen (services/leitstellen_abgleich.py)
    zentral_id: uuid.UUID | None = None
    zentral_stand: datetime | None = None
    zentral_einreichung: str | None = None
    zentral_hinweis: str | None = None
    # Hosting-Server: Vorschlag einer anderen Instanz — deren Adresse
    herkunft: str | None = None

    model_config = {"from_attributes": True}


class LeistelleDetailResponse(LeistelleResponse):
    geometry_geojson: dict | None = None
