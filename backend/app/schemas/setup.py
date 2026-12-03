from typing import Literal

from pydantic import BaseModel, EmailStr

from app.schemas.user import NormalizedEmailStr


class SetupVorgabe(BaseModel):
    """Vorschlag aus dem Installer; jedes Feld leer, wenn unbekannt."""

    domain: str = ""
    acme_email: str = ""
    tls_mode: Literal["letsencrypt", "internal", ""] = ""


class SetupStatusResponse(BaseModel):
    setup_required: bool
    # Nur solange die Ersteinrichtung aussteht, danach None.
    vorgabe: SetupVorgabe | None = None


class SetupRequest(BaseModel):
    # Admin account — normalised so the first superadmin can log in regardless of
    # the case typed here vs. at login.
    email: NormalizedEmailStr
    password: str

    # Server config
    domain: str
    tls_mode: Literal["letsencrypt", "custom", "internal"]
    acme_email: EmailStr = "admin@example.com"

    # Custom cert (PEM content as strings, only when tls_mode == "custom")
    cert_pem: str = ""
    key_pem: str = ""

    # Optional: erste Organisation beim Setup anlegen
    org_name: str | None = None
    org_slug: str | None = None
