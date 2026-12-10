"""Erneut anmelden für die Sicherung: ein kurzlebiges Token je Sitzung.

Was Daten aus dem Haus bringt oder den Sicherungsort wechselt, verlangt eine frische
Bestätigung des Superadmins (Passwort, bei MFA mit Code, oder Passkey mit
Benutzerverifikation; ``api/routes/sicherung_verwaltung.py``). Wer eine Sitzung kurz
in die Hand bekommt, soll darüber keine Sicherung nach außen schicken können.

Das Token ist ein JWT wie die übrigen des Backends (``JWT_SECRET``), aber mit eigenem
``typ``: ein Login-Token geht hier nicht durch, und ``deps._decode_token`` lässt dieses
nirgends als Anmeldung gelten. Gebunden an

* das Konto (``sub``) und seine ``token_version`` — ein Passwortwechsel beendet es,
* die Sitzung, in der es entstand (``sitzung`` = Kennung des vorgelegten Login-Tokens),
* ``GUELTIG_S`` Sekunden.

Innerhalb dieser Zeit gilt es für jeden Auftrag dieser Sitzung, nicht nur für einen.
"""
import hashlib
import hmac
from datetime import datetime, timedelta

import jwt as _jwt
from jwt.exceptions import InvalidTokenError

from app.config import settings
from app.models.user import User

GUELTIG_S = 300
HEADER = "X-Sicherung-Bestaetigung"
TYP = "sicherung_bestaetigt"


def sitzung_kennung(credential: str) -> str:
    """Kennung der Sitzung: SHA-256 des Login-Tokens (hex, 32 Zeichen) — das Token selbst
    steht nicht in der Bestätigung."""
    return hashlib.sha256(credential.encode()).hexdigest()[:32]


def ausstellen(user: User, sitzung: str, jetzt: datetime) -> tuple[str, datetime]:
    bis = jetzt + timedelta(seconds=GUELTIG_S)
    token = _jwt.encode(
        {"typ": TYP, "sub": str(user.id), "tv": user.token_version, "sitzung": sitzung,
         "iat": jetzt, "exp": bis},
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    return token, bis


def pruefen(token: str, user: User, sitzung: str) -> bool:
    try:
        nutzlast = _jwt.decode(
            token, settings.jwt_secret, algorithms=[settings.jwt_algorithm],
            options={"require": ["exp", "sub", "typ", "sitzung"], "verify_aud": False},
        )
    except (InvalidTokenError, ValueError):
        return False
    if nutzlast.get("typ") != TYP or nutzlast.get("sub") != str(user.id):
        return False
    tv = nutzlast.get("tv")
    if not isinstance(tv, int) or isinstance(tv, bool) or tv != user.token_version:
        return False
    s = nutzlast.get("sitzung")
    return isinstance(s, str) and hmac.compare_digest(s, sitzung)
