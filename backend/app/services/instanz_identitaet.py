"""Das Schlüsselpaar der Instanz.

Beim ersten Bedarf erzeugt die Instanz ein Ed25519-Paar. Der private Teil liegt
verschlüsselt in ``system_settings`` (``services/crypto.py``, wie die
MFA-Geheimnisse), der öffentliche geht in jeder Meldung an den Lizenzserver
und bindet Lizenzen v3 (``instance_pub``).

Wofür: Die ``instance_id`` steht im Admin-Portal und in Kopfzeilen an die
Zentrale — wer sie kennt, könnte in ihrem Namen melden. Eine Signatur kann nur,
wer den Schlüssel hat. Ein Datenbank-Dump bringt ihn verschlüsselt mit; lesbar
ist er nur mit demselben ``MFA_ENCRYPTION_KEY`` bzw. ``JWT_SECRET``.

**Ein unlesbarer Schlüssel wird nie überschrieben** (``NichtLesbar``). Bis
2026.12.11 entstand dann still ein neuer, und die an den alten gebundene Lizenz v3
war verloren — dabei war fast immer nicht der Schlüssel kaputt, sondern dem
Backend fehlte die ``.env`` (Restart-Helper ohne ``--no-deps``, 2026-12-10). Mit
der richtigen ``.env`` ist derselbe Wert wieder lesbar und dieselbe Lizenz gilt
wieder. Bis dahin gilt keine Lizenz v3 (sie lässt sich nicht prüfen), es wird
nicht gemeldet und nicht aktiviert. Einen neuen Schlüssel gibt es nur als
bewussten Schritt eines Superadmins (``neu_erzeugen``); der alte Wert bleibt dabei
unter ``ALT`` liegen.
"""
import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.settings import SystemSetting
from app.services import crypto, lizenz_kette

logger = logging.getLogger(__name__)

SCHLUESSEL = "lizenz.instanz_schluessel"
# Wann der Schlüssel zuletzt neu erzeugt wurde (seit 2026.12.12 nur noch bewusst,
# ``neu_erzeugen``; bis dahin still bei jedem unlesbaren Wert). Das Portal zeigt den
# Hinweis, bis ein Superadmin ihn quittiert oder eine an den neuen Schlüssel
# gebundene Lizenz gespeichert wird.
NEU_ERZEUGT = "lizenz.instanz_schluessel_neu"
# Der verschlüsselte Wert vor dem letzten bewussten Neuerzeugen — falls sich später
# die passende .env findet, lässt er sich zurückholen. Nur ein Stand.
ALT = "lizenz.instanz_schluessel_alt"

MELDUNG = "Instanzschlüssel nicht lesbar"
HINWEIS = (
    "Der gespeicherte Instanzschlüssel lässt sich mit MFA_ENCRYPTION_KEY/JWT_SECRET des Backends nicht "
    "entschlüsseln. Meist fehlt dem Backend die .env der Installation (z. B. nach einem Update). "
    "Mit der richtigen .env neu starten: docker compose --env-file .env up -d backend"
)


class NichtLesbar(Exception):
    """Der gespeicherte Instanzschlüssel lässt sich nicht entschlüsseln.

    Kein Geheimnis in der Meldung; der verschlüsselte Wert bleibt unverändert."""

    def __init__(self) -> None:
        super().__init__(MELDUNG)


# Je Prozess einmal warnen, nicht bei jeder Anfrage (der Lizenzwächter fragt oft).
_gewarnt = False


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

    Wirft ``NichtLesbar``, wenn ein gespeicherter Schlüssel sich nicht lesen lässt,
    und lässt ihn dann unverändert. Committet nur, wenn es das erste Paar anlegt.
    Zwei Prozesse, die gleichzeitig anlegen, einigen sich über den Primärschlüssel:
    der zweite liest den ersten.
    """
    global _gewarnt
    zeile = await db.get(SystemSetting, SCHLUESSEL)
    if zeile is not None:
        privat = _lesen(zeile.value)
        if privat is not None:
            _gewarnt = False
            return Identitaet(privat)
        if not _gewarnt:
            _gewarnt = True
            logger.error(
                "Instanzschlüssel nicht lesbar — MFA_ENCRYPTION_KEY oder JWT_SECRET passen nicht zum "
                "gespeicherten Wert (fehlt dem Backend die .env?). Der Schlüssel bleibt unverändert; "
                "bis zur Abhilfe gilt keine Lizenz v3, und es wird nicht gemeldet."
            )
        raise NichtLesbar()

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
    if privat is None:
        # Ein anderer Prozess hat gleichzeitig angelegt, mit anderem Geheimnis.
        raise NichtLesbar()
    return Identitaet(privat)


async def versuchen(db: AsyncSession) -> Identitaet | None:
    """Wie ``laden``, aber ``None`` statt ``NichtLesbar``."""
    try:
        return await laden(db)
    except NichtLesbar:
        return None


async def lesbar(db: AsyncSession) -> bool:
    return await versuchen(db) is not None


async def neu_erzeugen(db: AsyncSession) -> Identitaet:
    """Bewusst ein neues Paar anlegen — nur, wenn das gespeicherte nicht lesbar ist.

    Der alte verschlüsselte Wert wandert nach ``ALT``. Eine an den alten Schlüssel
    gebundene Lizenz v3 gilt danach nicht mehr. Committet nicht.
    Wirft ``ValueError``, wenn der gespeicherte Schlüssel lesbar ist."""
    global _gewarnt
    zeile = await db.get(SystemSetting, SCHLUESSEL)
    if zeile is not None and _lesen(zeile.value) is not None:
        raise ValueError("Der Instanzschlüssel ist lesbar — kein Grund, ihn zu ersetzen.")
    neu = Ed25519PrivateKey.generate()
    if zeile is None:
        db.add(SystemSetting(key=SCHLUESSEL, value=crypto.encrypt_secret(_pem(neu))))
    else:
        await db.execute(
            insert(SystemSetting)
            .values(key=ALT, value=zeile.value)
            .on_conflict_do_update(index_elements=["key"], set_={"value": zeile.value})
        )
        zeile.value = crypto.encrypt_secret(_pem(neu))
    await _vermerken(db)
    _gewarnt = False
    logger.warning("Instanzschlüssel auf Wunsch eines Superadmins neu erzeugt; der alte Wert liegt unter %s.", ALT)
    return Identitaet(neu)


async def _vermerken(db: AsyncSession) -> None:
    jetzt = datetime.now(timezone.utc).isoformat(timespec="seconds")
    await db.execute(
        insert(SystemSetting)
        .values(key=NEU_ERZEUGT, value=jetzt)
        .on_conflict_do_update(index_elements=["key"], set_={"value": jetzt})
    )


async def neu_erzeugt_seit(db: AsyncSession) -> str | None:
    """Zeitpunkt des letzten Neuerzeugens, solange der Hinweis offen ist."""
    return (
        await db.execute(select(SystemSetting.value).where(SystemSetting.key == NEU_ERZEUGT))
    ).scalar_one_or_none() or None


async def hinweis_quittieren(db: AsyncSession) -> None:
    await db.execute(delete(SystemSetting).where(SystemSetting.key == NEU_ERZEUGT))


def lizenz_gebunden_an(info, pub: str) -> bool:
    """Ist ``info`` (aus ``lizenz_pruefen``) eine gültige Lizenz v3 für genau diesen Schlüssel?"""
    return bool(info.valid and info.version == 3 and info.instance_pub and info.instance_pub == pub)


async def hinweis_erledigen_wenn_gebunden(db: AsyncSession, info) -> None:
    """Nach dem Speichern einer Lizenz: Gilt sie für den jetzigen Schlüssel, ist der
    Hinweis erledigt — genau das wäre die Abhilfe gewesen. Committet nicht."""
    if not await neu_erzeugt_seit(db):
        return
    identitaet = await versuchen(db)
    if identitaet is not None and lizenz_gebunden_an(info, identitaet.pub):
        await hinweis_quittieren(db)

