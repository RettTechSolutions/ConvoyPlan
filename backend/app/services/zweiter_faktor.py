"""Ob ein Konto einen zweiten Faktor hat — und ob es darauf hingewiesen wird.

Ein Konto, das sich nur mit Passwort anmeldet, ist die Schwachstelle jeder
Instanz. Das Portal zeigt ihm deshalb nach dem Login einen Dialog, über den sich
ein Passkey oder eine Authenticator-App einrichten lässt
(``ZweiterFaktorDialog.svelte``). Hier steht nur die Regel, ohne Datenbank und
ohne Uhr; ``/api/auth/me`` wendet sie an.

- **Ein Passkey allein genügt.** Er verlangt Benutzerverifikation, und der Login
  mit Passkey fragt danach kein TOTP mehr (``services/passkey.py``).
- **Demo-Konten nie.** Dort meldet sich ein Besucher für eine Stunde an.
- **„Später erinnern" gilt sieben Tage**, in der Datenbank
  (``users.zweiter_faktor_hinweis_bis``) und damit auf jedem Gerät.

Stufe 2 — eine Pflicht je Organisation — setzt hier auf: derselbe Dialog ohne
„Später", dazu eine Sperre im Backend. Spec:
``docs/superpowers/specs/2026-12-09-zweiter-faktor-hinweis-design.md``.
"""
from datetime import datetime, timedelta

ZURUECKSTELLEN = timedelta(days=7)


def vorhanden(mfa_enabled: bool, anzahl_passkeys: int) -> bool:
    """TOTP aktiv oder mindestens ein Passkey."""
    return bool(mfa_enabled) or anzahl_passkeys > 0


def hinweis_faellig(
    *, vorhanden: bool, is_demo: bool, hinweis_bis: datetime | None, jetzt: datetime
) -> bool:
    """Ob der Dialog erscheinen soll. Eine abgelaufene Zurückstellung
    (``hinweis_bis <= jetzt``) zählt nicht mehr."""
    if vorhanden or is_demo:
        return False
    return hinweis_bis is None or hinweis_bis <= jetzt


def zurueckgestellt_bis(jetzt: datetime) -> datetime:
    return jetzt + ZURUECKSTELLEN
