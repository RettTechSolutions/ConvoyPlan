"""Pfadregel für lokale Sicherungsverzeichnisse (Einbinden, Verzeichniswechsel).

Dieselbe Regel wie ``_sich_pfad_pruefen`` in ``docker/updater/sicherung.sh`` — sie steht
dort und hier (und als Zeichensatz im Installer); ``tests/test_sicherung_pfad.py``
vergleicht beide Umsetzungen Fall für Fall. Wer eine ändert, zieht die andere mit.

Absolut, nur ``[A-Za-z0-9._/@+-]``, keine Segmente ``.``/``..``, kein ``//``, kein ``/`` am
Ende, nicht ``/``; unter ``VERBOTEN`` liegt nichts; das Ziel ist weder die Installation noch
ein Vorfahr von ihr, und innerhalb der Installation ist nur ``<inst>/backups`` (und darunter)
erlaubt.
"""
import re

VERBOTEN = ("/proc", "/sys", "/dev", "/etc", "/usr", "/bin", "/sbin", "/lib", "/boot", "/run",
            "/var/lib/docker")
_ZEICHEN = re.compile(r"[A-Za-z0-9._/@+-]+")


def pruefen(pfad: str, installation: str | None) -> str | None:
    """Fehlertext oder ``None``, wenn der Pfad zulässig ist."""
    if not pfad:
        return "Kein Verzeichnis angegeben."
    if not pfad.startswith("/"):
        return "Der Pfad muss absolut sein (mit / beginnen)."
    if not _ZEICHEN.fullmatch(pfad):
        return "Der Pfad enthält Zeichen außerhalb von A–Z a–z 0–9 . _ / @ + -."
    if pfad == "/":
        return "Das Wurzelverzeichnis ist nicht erlaubt."
    if "//" in pfad or pfad.endswith("/"):
        return "Der Pfad enthält leere Segmente (// oder / am Ende)."
    if any(s in (".", "..") for s in pfad.split("/")):
        return "Der Pfad darf kein . oder .. enthalten."
    for v in VERBOTEN:
        if pfad == v or pfad.startswith(v + "/"):
            return f"Unter {v} darf keine Sicherung liegen."
    if installation:
        if installation.startswith(pfad + "/"):
            return "Die Sicherung darf nicht das Verzeichnis sein, in dem die Installation liegt."
        if pfad == installation:
            return "Die Sicherung darf nicht im Installationsverzeichnis selbst liegen."
        backups = installation + "/backups"
        if pfad == backups or pfad.startswith(backups + "/"):
            return None
        if pfad.startswith(installation + "/"):
            return f"Innerhalb der Installation ist nur {backups} erlaubt."
    return None
