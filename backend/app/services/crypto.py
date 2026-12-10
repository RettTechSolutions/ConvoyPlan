"""Symmetric encryption for secrets at rest (currently MFA secrets, T7).

Uses Fernet (AES-128-CBC + HMAC). The key comes from `MFA_ENCRYPTION_KEY` when
set, otherwise it is derived deterministically from `JWT_SECRET` so existing
deployments keep working without a new mandatory variable.

SECURITY NOTE: The SHA-256 fallback derives an encryption key directly from
`JWT_SECRET` without a salt or iteration count. This is not a proper KDF.
Set `MFA_ENCRYPTION_KEY` to an independent Fernet key in production to avoid
coupling MFA secret confidentiality to JWT_SECRET compromise.
Generate one with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
"""

import base64
import hashlib
import hmac
import json
import logging

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings

logger = logging.getLogger(__name__)

# Die Warnung ohne ``MFA_ENCRYPTION_KEY`` einmal je Prozess, nicht je Aufruf —
# ``kennung_hash`` läuft in der WhatsApp-Schleife für jede Zeile alle 5 s.
_gewarnt = False


def _fernet_key_bytes() -> bytes:
    global _gewarnt
    key = settings.mfa_encryption_key.strip()
    if key:
        return key.encode()
    if not _gewarnt:
        _gewarnt = True
        logger.warning(
            "MFA_ENCRYPTION_KEY is not set. MFA secrets are encrypted with a key "
            "derived from JWT_SECRET (SHA-256, no salt). Set MFA_ENCRYPTION_KEY to "
            "an independent Fernet key for proper separation of secrets."
        )
    digest = hashlib.sha256(settings.jwt_secret.encode()).digest()
    return base64.urlsafe_b64encode(digest)


def _fernet() -> Fernet:
    return Fernet(_fernet_key_bytes())


def encrypt_secret(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt_secret(token: str) -> str:
    """Decrypt a stored secret.

    Backward-compatible: a value that is not a valid Fernet token is assumed to
    be a legacy plaintext secret (stored before encryption was introduced) and
    returned as-is. It will be re-encrypted the next time MFA is set up.
    """
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        return token


class UngueltigesPaket(ValueError):
    """Ein Paket ist nicht von dieser Instanz, abgelaufen, verändert oder kein JSON-Objekt."""


def paket_verschluesseln(daten: dict) -> str:
    """Verschlüsseltes, zeitgestempeltes JSON für einen Umweg über den Browser."""
    return _fernet().encrypt(json.dumps(daten, separators=(",", ":")).encode()).decode()


def paket_entschluesseln(token: str, ttl_s: int) -> dict:
    """Gegenstück zu ``paket_verschluesseln``. Anders als ``decrypt_secret`` geht hier
    nichts im Klartext durch: was nicht entschlüsselt, älter als ``ttl_s`` oder kein
    JSON-Objekt ist, wirft ``UngueltigesPaket``."""
    try:
        roh = _fernet().decrypt(token.encode(), ttl=ttl_s)
        daten = json.loads(roh)
    except (InvalidToken, ValueError, TypeError, AttributeError):
        raise UngueltigesPaket from None
    if not isinstance(daten, dict):
        raise UngueltigesPaket
    return daten


def kennung_hash(wert: str, zweck: str) -> str:
    """Schlüssel-Hash (HMAC-SHA256, hex) einer Kennung, z. B. einer Telefonnummer.

    Der Schlüssel stammt aus demselben Geheimnis wie der Fernet-Schlüssel, ist
    aber je ``zweck`` getrennt: Gleiche Werte ergeben zu verschiedenen Zwecken
    verschiedene Hashes, und ohne das Geheimnis lässt sich nichts nachrechnen.
    Stabil über Aufrufe und Prozesse, solange die Konfiguration gleich bleibt."""
    fernet_key = base64.urlsafe_b64decode(_fernet_key_bytes())
    schluessel = hashlib.sha256(b"kennung:" + zweck.encode() + b":" + fernet_key).digest()
    return hmac.new(schluessel, wert.encode(), hashlib.sha256).hexdigest()
