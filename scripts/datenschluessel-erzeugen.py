#!/usr/bin/env python3
"""Schlüsselpaar für signierte Datenstände erzeugen (backend/app/services/datenstand.py).

Auf einem vertrauenswürdigen Rechner ausführen, nicht auf einem Server und nicht in
einer Cloud-Sitzung:

    python3 scripts/datenschluessel-erzeugen.py datenstand-privat.key

Danach:

1. Den **privaten** Schlüssel (Inhalt der Datei) als DATENSTAND_SIGNATURSCHLUESSEL in
   die .env des Hosting-Servers eintragen und die Datei sicher verwahren (Passwort-
   manager, Tresor). Wer ihn hat, kann Datenstände im Namen des Herstellers signieren.
2. Den **öffentlichen** Schlüssel (Ausgabe unten) in
   backend/app/services/datenstand.py als OEFFENTLICHER_SCHLUESSEL_B64 eintragen und
   per PR ausliefern. Erst mit diesem Release prüfen Instanzen die Signatur.

Der private Schlüssel erscheint nie auf dem Bildschirm, nur in der Datei (Rechte 600).
Eine vorhandene Datei wird nicht überschrieben.
"""
import base64
import os
import sys

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    ziel = sys.argv[1]
    if os.path.exists(ziel):
        print(f"FEHLER: {ziel} existiert schon — nicht überschrieben.", file=sys.stderr)
        return 1
    privat = Ed25519PrivateKey.generate()
    privat_b64 = base64.b64encode(privat.private_bytes_raw()).decode()
    oeffentlich_b64 = base64.b64encode(privat.public_key().public_bytes_raw()).decode()
    fd = os.open(ziel, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(privat_b64 + "\n")
    print(f"Privater Schlüssel: {ziel} (Rechte 600) → DATENSTAND_SIGNATURSCHLUESSEL auf dem Hosting-Server")
    print("Öffentlicher Schlüssel → OEFFENTLICHER_SCHLUESSEL_B64 in backend/app/services/datenstand.py:")
    print(oeffentlich_b64)
    return 0


if __name__ == "__main__":
    sys.exit(main())
