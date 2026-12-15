"""
Manages the installation's persistent instance ID and stored license key.

Generated once on first startup and stored in system_settings.
Used as the machine fingerprint for license binding.
"""
import uuid
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.settings import SystemSetting

if TYPE_CHECKING:
    from app.services.license import LicenseInfo

_SETTING_KEY = "license.instance_id"
_LICENSE_KEY_SETTING = "license.key"


async def get_or_create_instance_id(db: AsyncSession) -> str:
    result = await db.execute(
        select(SystemSetting).where(SystemSetting.key == _SETTING_KEY)
    )
    row = result.scalar_one_or_none()
    if row:
        return row.value

    instance_id = str(uuid.uuid4())
    db.add(SystemSetting(key=_SETTING_KEY, value=instance_id))
    await db.commit()
    return instance_id


async def get_saved_license_key(db: AsyncSession) -> str:
    result = await db.execute(
        select(SystemSetting).where(SystemSetting.key == _LICENSE_KEY_SETTING)
    )
    row = result.scalar_one_or_none()
    return row.value if row else ""


async def save_license_key(db: AsyncSession, key: str) -> None:
    result = await db.execute(
        select(SystemSetting).where(SystemSetting.key == _LICENSE_KEY_SETTING)
    )
    row = result.scalar_one_or_none()
    if row:
        row.value = key
    else:
        db.add(SystemSetting(key=_LICENSE_KEY_SETTING, value=key))
    await db.commit()


async def aktuelle_lizenz(db: AsyncSession) -> "LicenseInfo":
    """Die Lizenz, die für diese Instanz gerade gilt.

    Dieselbe Reihenfolge wie im Lizenzwächter (der diese Funktion benutzt):
    ``LICENSE_KEY`` aus der Umgebung schlägt den gespeicherten Schlüssel. Ohne
    Cache — wer hier fragt, will den Stand jetzt (Anlegen einer Organisation,
    Anzeige im Portal), und das passiert selten genug."""
    from app.config import settings

    key = settings.license_key or await get_saved_license_key(db)
    return await lizenz_pruefen(db, key)


# Vom Lizenzserver gemerkt (``services/lizenz_meldung_lauf.py``): gesperrte
# Unterschlüssel und der SHA-256 eines ausdrücklich widerrufenen Schlüssels.
GESPERRT_SCHLUESSEL = "lizenz.gesperrte_aussteller"
WIDERRUFEN_SCHLUESSEL = "lizenz.widerrufen_sha256"


async def _wert(db: AsyncSession, key: str) -> str:
    row = await db.get(SystemSetting, key)
    return row.value if row else ""


async def gesperrte_aussteller(db: AsyncSession) -> frozenset[str]:
    import json

    try:
        werte = json.loads(await _wert(db, GESPERRT_SCHLUESSEL) or "[]")
    except ValueError:
        return frozenset()
    return frozenset(str(w) for w in werte) if isinstance(werte, list) else frozenset()


async def ist_widerrufen(db: AsyncSession, key: str) -> bool:
    """Ob der Lizenzserver genau diesen Schlüssel widerrufen hat (E8)."""
    from app.services import lizenz_kette

    return bool(key.strip()) and await _wert(db, WIDERRUFEN_SCHLUESSEL) == lizenz_kette.lizenz_sha256(key)


async def lizenz_pruefen(db: AsyncSession, key: str) -> "LicenseInfo":
    """Einen Schlüssel für diese Instanz prüfen — mit allem, was sie weiß.

    Bindung an ``instance_id`` und Instanzschlüssel, Sperrliste der Aussteller
    und Widerruf durch den Lizenzserver (E8: nur ausdrücklich widerrufene
    Schlüssel, und nur, solange es derselbe Schlüssel ist)."""
    from app.services import instanz_identitaet, lizenz_kette
    from app.services.license import LicenseInfo, validate_license

    if not key or not key.strip():
        return validate_license(key)
    instance_id = await get_or_create_instance_id(db)
    identitaet = await instanz_identitaet.versuchen(db)
    if identitaet is None:
        # Eine Lizenz v3 ist an den Instanzschlüssel gebunden; ohne ihn lässt sie sich
        # nicht prüfen und gilt nicht. Ein leerer Schlüssel hieße für _validate_v3
        # „Bindung überspringen" — deshalb hier, vor der Prüfung.
        info = validate_license(key, instance_id, "", await gesperrte_aussteller(db))
        if info.version == 3:
            return LicenseInfo(
                valid=False,
                license_id=info.license_id,
                customer=info.customer,
                expires=info.expires,
                version=3,
                kunde=info.kunde,
                instance_pub=info.instance_pub,
                module=info.module,
                error=instanz_identitaet.MELDUNG,
            )
    else:
        info = validate_license(key, instance_id, identitaet.pub, await gesperrte_aussteller(db))
    if info.valid and await _wert(db, WIDERRUFEN_SCHLUESSEL) == lizenz_kette.lizenz_sha256(key):
        return LicenseInfo(
            valid=False,
            license_id=info.license_id,
            customer=info.customer,
            expires=info.expires,
            version=info.version,
            error="License revoked",
        )
    return info
