"""Das Schlüsselpaar der Instanz.

Beim ersten Bedarf erzeugt die Instanz ein Ed25519-Paar. Der private Teil liegt
verschlüsselt in ``system_settings`` (``services/crypto.py``, wie die
MFA-Geheimnisse), der öffentliche geht in jeder Meldung an den Lizenzserver
und bindet Lizenzen v3 (``instance_pub``).

Wofür: Die ``instance_id`` steht im Admin-Portal und in Kopfzeilen an die
Zentrale — wer sie kennt, könnte in ihrem Namen melden. Eine Signatur kann nur,
wer den Schlüssel hat. Ein Datenbank-Dump bringt ihn verschlüsselt mit; lesbar
ist er nur mit demselben ``MFA_ENCRYPTION_KEY`` bzw. ``JWT_SECRET``. Ist er
nicht mehr lesbar (Geheimnis gewechselt), entsteht ein neuer — eine an den
alten gebundene Lizenz v3 gilt dann nicht mehr, und das ist richtig so.
"""
import logging
from dataclasses import dataclass

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.settings import SystemSetting
from app.services import crypto, lizenz_kette

logger = logging.getLogger(__name__)

SCHLUESSEL = "lizenz.instanz_schluessel"


@dataclass(frozen=True)
class Identitaet:
    privat: Ed25519PrivateKey

    @property
    def pub(self) -> str:
        return lizenz_kette.oeffentlich_text(self.privat.public_key())

    def signieren(self, daten: bytes) -> str:
        return lizenz_kette.b64url(self.privat.sign(daten))


def _pem(privat: Ed25519PrivateKey) -> str:
    return privat.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode("ascii")


def _lesen(gespeichert: str) -> Ed25519PrivateKey | None:
    # decrypt_secret gibt einen unlesbaren Wert unverändert zurück (Altbestand
    # bei MFA). Hier heißt das: kein PEM, also kein Schlüssel.
    try:
        schluessel = serialization.load_pem_private_key(
            crypto.decrypt_secret(gespeichert).encode("ascii"), password=None
        )
    except (ValueError, TypeError, UnicodeEncodeError):
        return None
    return schluessel if isinstance(schluessel, Ed25519PrivateKey) else None


async def laden(db: AsyncSession) -> Identitaet:
    """Das Paar der Instanz — beim ersten Aufruf erzeugt und gespeichert.

    Committet, wenn es ein neues anlegt. Zwei Prozesse, die gleichzeitig
    anlegen, einigen sich über den Primärschlüssel: der zweite liest den ersten.
    """
    zeile = await db.get(SystemSetting, SCHLUESSEL)
    if zeile is not None:
        privat = _lesen(zeile.value)
        if privat is not None:
            return Identitaet(privat)
        logger.warning(
            "Instanzschlüssel nicht lesbar (MFA_ENCRYPTION_KEY oder JWT_SECRET geändert?) — "
            "erzeuge einen neuen. Eine an den alten gebundene Lizenz gilt nicht mehr."
        )
        neu = Ed25519PrivateKey.generate()
        zeile.value = crypto.encrypt_secret(_pem(neu))
        await db.commit()
        return Identitaet(neu)

    neu = Ed25519PrivateKey.generate()
    await db.execute(
        insert(SystemSetting)
        .values(key=SCHLUESSEL, value=crypto.encrypt_secret(_pem(neu)))
        .on_conflict_do_nothing(index_elements=["key"])
    )
    await db.commit()
    wert = (
        await db.execute(select(SystemSetting.value).where(SystemSetting.key == SCHLUESSEL))
    ).scalar_one()
    privat = _lesen(wert)
    if privat is None:  # pragma: no cover — gerade selbst geschrieben
        raise RuntimeError("Instanzschlüssel nach dem Anlegen nicht lesbar")
    return Identitaet(privat)
