"""Die Schlüsselkette des Lizenzservers: Wurzeln, Unterschlüssel, Lizenz v3.

Gegenstelle ist das Repo ConvoyPlan-Lizenzserver (``docs/PROTOKOLL.md``,
``lizenzserver/krypto.py``). Wer an einem Format dreht, zieht beide.

Zwei Wurzeln (A, B als Reserve) liegen offline beim Hersteller. Sie signieren
nur Zertifikate für Unterschlüssel mit einem Zweck (``lizenz``, ``antwort``,
``katalog``) und einer Laufzeit. Die öffentlichen Wurzeln stehen **fest im
Code** — nie aus Umgebung oder Datenbank, sonst setzte jemand seine eigene ein.

Alles hier ist rein: keine Datenbank, kein Netz, die Uhr kommt als Argument.
"""
import base64
import hashlib
import json
from dataclasses import dataclass
from datetime import date

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

# Öffentliche Wurzeln (base64url, 32 Bytes), erzeugt am 2026-12-04 mit
# ``tools/wurzel.py`` aus dem Lizenzserver-Repo; dieselben Werte stehen dort in
# ``WURZELN`` des Stacks. A signiert die Unterschlüssel, B ist die Reserve.
# Wären sie leer, gälte keine Lizenz v3 und keine Antwort des Lizenzservers als
# geprüft — gemeldet würde trotzdem, nur bliebe die Antwort ohne Wirkung.
WURZELN: dict[str, str] = {
    "A": "QyHEZFxdgB2HyfUyEOqqVC-0RzGEL9HWB5x-k_1HrjI",
    "B": "GWfXo9b0MnNh9RrHagOfbCLeJhjajg2e6wX9uwQ1aRQ",
}

ZWECKE = frozenset({"lizenz", "antwort", "katalog"})
V3_PRAEFIX = "CPL3."


class KettenFehler(ValueError):
    """Signatur, Zertifikat oder Format stimmt nicht."""


def b64url(daten: bytes) -> str:
    return base64.urlsafe_b64encode(daten).rstrip(b"=").decode("ascii")


def b64url_lesen(text: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (ValueError, TypeError) as e:
        raise KettenFehler("kein base64url") from e


def kanonisch(obj: object) -> bytes:
    """JSON mit sortierten Schlüsseln, ohne Leerraum, UTF-8."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def lizenz_sha256(schluessel: str) -> str:
    """Kennung eines Lizenzschlüssels jeder Fassung, wie ihn der Lizenzserver führt."""
    return sha256_hex(schluessel.strip())


def oeffentlich_lesen(text: str) -> Ed25519PublicKey:
    roh = b64url_lesen(text)
    if len(roh) != 32:
        raise KettenFehler("öffentlicher Schlüssel hat nicht 32 Bytes")
    return Ed25519PublicKey.from_public_bytes(roh)


def oeffentlich_text(schluessel: Ed25519PublicKey) -> str:
    return b64url(schluessel.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))


def _pruefen(schluessel: Ed25519PublicKey, signatur: bytes, daten: bytes) -> None:
    try:
        schluessel.verify(signatur, daten)
    except InvalidSignature as e:
        raise KettenFehler("Signatur ungültig") from e


def wurzeln() -> dict[str, Ed25519PublicKey]:
    """Die eingebauten Wurzeln als Schlüssel. Zur Laufzeit gelesen, damit Tests sie stellen."""
    return {name: oeffentlich_lesen(pub) for name, pub in WURZELN.items()}


@dataclass(frozen=True)
class Zertifikat:
    kid: str
    pub: str
    zweck: frozenset[str]
    ab: date
    bis: date
    wurzel: str

    @property
    def oeffentlich(self) -> Ed25519PublicKey:
        return oeffentlich_lesen(self.pub)


def zertifikat_pruefen(
    text: str, zweck: str, heute: date, gesperrt: frozenset[str] | set[str] = frozenset()
) -> Zertifikat:
    """Zertifikat ``<payload>.<signatur>`` gegen die eingebauten Wurzeln prüfen.

    Reihenfolge wie in ``PROTOKOLL.md``: Fassung, Wurzel und Signatur, Zweck,
    Laufzeit (beide Tage eingeschlossen), Sperrliste.
    """
    teile = text.strip().split(".")
    if len(teile) != 2:
        raise KettenFehler("Zertifikat hat nicht zwei Teile")
    roh, signatur = b64url_lesen(teile[0]), b64url_lesen(teile[1])
    try:
        daten = json.loads(roh)
        z = Zertifikat(
            kid=str(daten["kid"]),
            pub=str(daten["pub"]),
            zweck=frozenset(daten["zweck"]),
            ab=date.fromisoformat(daten["ab"]),
            bis=date.fromisoformat(daten["bis"]),
            wurzel=str(daten["wurzel"]),
        )
        fassung = int(daten.get("v", 0))
    except (ValueError, KeyError, TypeError) as e:
        raise KettenFehler("Zertifikat unlesbar") from e
    if fassung != 1:
        raise KettenFehler("unbekannte Zertifikatsfassung")
    wurzel = wurzeln().get(z.wurzel)
    if wurzel is None:
        raise KettenFehler(f"Wurzel {z.wurzel} unbekannt")
    _pruefen(wurzel, signatur, roh)
    if zweck not in z.zweck:
        raise KettenFehler(f"Zertifikat {z.kid} erlaubt nicht „{zweck}“")
    if not (z.ab <= heute <= z.bis):
        raise KettenFehler(f"Zertifikat {z.kid} gilt nur {z.ab} bis {z.bis}")
    if z.kid in gesperrt:
        raise KettenFehler(f"Aussteller {z.kid} ist gesperrt")
    oeffentlich_lesen(z.pub)
    return z


def signiert_pruefen(
    daten: bytes,
    signatur_b64: str,
    zertifikat_text: str,
    zweck: str,
    heute: date,
    gesperrt: frozenset[str] | set[str] = frozenset(),
) -> Zertifikat:
    """Signatur eines Unterschlüssels über ``daten`` samt seines Zertifikats prüfen."""
    z = zertifikat_pruefen(zertifikat_text, zweck, heute, gesperrt)
    _pruefen(z.oeffentlich, b64url_lesen(signatur_b64), daten)
    return z


@dataclass(frozen=True)
class LizenzV3:
    payload: dict
    aussteller: str
    gesperrte_aussteller: frozenset[str]


def ist_v3(schluessel: str) -> bool:
    return schluessel.strip().startswith(V3_PRAEFIX)


def v3_lesen(
    schluessel: str, heute: date, gesperrt: frozenset[str] | set[str] = frozenset()
) -> LizenzV3:
    """``CPL3.<payload>.<signatur>.<zertifikat>`` prüfen und den Payload liefern.

    Geprüft werden hier Kette und Form. Ablauf und Bindung an die Instanz
    entscheidet ``license.validate_license`` wie bei v1/v2 — eine Stelle für
    diese Regeln.
    """
    text = schluessel.strip()
    if not text.startswith(V3_PRAEFIX):
        raise KettenFehler("keine Lizenz v3")
    teile = text[len(V3_PRAEFIX):].split(".")
    if len(teile) != 3:
        raise KettenFehler("Lizenz v3 hat nicht drei Teile")
    roh = b64url_lesen(teile[0])
    try:
        zertifikat_text = b64url_lesen(teile[2]).decode("ascii")
    except UnicodeDecodeError as e:
        raise KettenFehler("Zertifikat unlesbar") from e
    # Die Sperrliste der Lizenz selbst zählt mit: Sie kann den eigenen
    # Aussteller nicht sperren (dann hätte er sie nicht ausgestellt), wohl
    # aber einen früheren, und diese Kenntnis bleibt in der Instanz.
    z = signiert_pruefen(roh, teile[1], zertifikat_text, "lizenz", heute, gesperrt)
    try:
        payload = json.loads(roh)
    except ValueError as e:
        raise KettenFehler("Payload unlesbar") from e
    if not isinstance(payload, dict) or int(payload.get("v", 0)) != 3:
        raise KettenFehler("Payload ist keine Lizenz v3")
    neu_gesperrt = frozenset(str(k) for k in payload.get("gesperrte_aussteller") or [])
    return LizenzV3(payload=payload, aussteller=z.kid, gesperrte_aussteller=neu_gesperrt)
