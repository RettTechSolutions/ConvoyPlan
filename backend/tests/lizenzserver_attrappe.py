"""Ein gestellter Lizenzserver mit echten Ed25519-Schlüsseln.

Wurzel, Unterschlüssel und Formate wie im Repo ConvoyPlan-Lizenzserver
(``lizenzserver/krypto.py``, ``tools/wurzel.py``) — nachgebaut ohne dessen Code,
damit diese Tests die Gegenstelle prüfen und nicht sich selbst.
"""
import base64
import json
from dataclasses import dataclass, field
from datetime import date, timedelta

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


def b64(daten: bytes) -> str:
    return base64.urlsafe_b64encode(daten).rstrip(b"=").decode()


def b64_lesen(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def kanonisch(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def pub(schluessel: Ed25519PrivateKey) -> str:
    return b64(
        schluessel.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    )


@dataclass
class Kette:
    """Wurzel A und je Zweck ein Unterschlüssel."""

    wurzel: Ed25519PrivateKey = field(default_factory=Ed25519PrivateKey.generate)
    unter: dict[str, Ed25519PrivateKey] = field(default_factory=dict)
    zertifikate: dict[str, str] = field(default_factory=dict)

    @property
    def wurzeln(self) -> dict[str, str]:
        return {"A": pub(self.wurzel)}

    def zertifikat(
        self,
        kid: str,
        zweck: list[str],
        ab: date | None = None,
        bis: date | None = None,
        wurzel: Ed25519PrivateKey | None = None,
    ) -> tuple[Ed25519PrivateKey, str]:
        schluessel = Ed25519PrivateKey.generate()
        heute = date.today()
        payload = kanonisch(
            {
                "v": 1,
                "kid": kid,
                "pub": pub(schluessel),
                "zweck": zweck,
                "ab": (ab or heute - timedelta(days=1)).isoformat(),
                "bis": (bis or heute + timedelta(days=365)).isoformat(),
                "wurzel": "A",
            }
        )
        text = f"{b64(payload)}.{b64((wurzel or self.wurzel).sign(payload))}"
        self.unter[kid] = schluessel
        self.zertifikate[kid] = text
        return schluessel, text

    def lizenz(self, payload: dict, kid: str = "lizenz-2027") -> str:
        if kid not in self.unter:
            self.zertifikat(kid, ["lizenz"])
        roh = kanonisch({"v": 3, **payload})
        sig = self.unter[kid].sign(roh)
        return f"CPL3.{b64(roh)}.{b64(sig)}.{b64(self.zertifikate[kid].encode())}"


def lizenz_payload(**felder) -> dict:
    heute = date.today()
    return {
        "id": "11111111-2222-3333-4444-555555555555",
        "kunde": "K-0042",
        "customer": "Feuerwehr Musterstadt",
        "instance_id": "",
        "instance_pub": "",
        "issued": heute.isoformat(),
        "expires": (heute + timedelta(days=365)).isoformat(),
        "contract": "wartung_basis",
        "contract_until": "",
        "lts_until": "",
        "max_orgs": 1,
        "module": [],
        "gesperrte_aussteller": [],
        **felder,
    }


@dataclass
class Server:
    """Antwortet auf ``POST /v1/meldung`` wie der öffentliche Container."""

    kette: Kette
    kid: str = "antwort-2027"
    antworten: dict = field(default_factory=dict)
    status: int = 200
    signieren: bool = True
    meldungen: list[dict] = field(default_factory=list)
    roh: list[bytes] = field(default_factory=list)
    fehler: Exception | None = None
    falsche_seq: bool = False

    def __post_init__(self):
        if self.kid not in self.kette.unter:
            self.kette.zertifikat(self.kid, ["antwort"])

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.fehler is not None:
            raise self.fehler
        assert request.url.path == "/v1/meldung"
        koerper = request.content
        zeit = request.headers["X-CP-Zeit"]
        daten = json.loads(koerper)
        # Die Signatur so prüfen, wie der Lizenzserver es tut.
        Ed25519PublicKey.from_public_bytes(b64_lesen(daten["instance_pub"])).verify(
            b64_lesen(request.headers["X-CP-Signatur"]), zeit.encode() + b"\n" + koerper
        )
        self.roh.append(koerper)
        self.meldungen.append(daten)
        if self.status != 200:
            return httpx.Response(self.status, json={"detail": "nein"})
        antwort = {
            "gesperrte_aussteller": [],
            "hinweise": [],
            "instance_id": daten["instance_id"],
            "lizenz_neu": None,
            "naechste_meldung_s": 86400,
            "ok": True,
            "seq": daten["seq"] + (1 if self.falsche_seq else 0),
            "server_zeit": zeit,
            "widerrufen": False,
            **self.antworten,
        }
        roh = kanonisch(antwort)
        kopf = {"Content-Type": "application/json"}
        if self.signieren:
            kopf["X-CP-Signatur"] = b64(self.kette.unter[self.kid].sign(roh))
            kopf["X-CP-Zertifikat"] = self.kette.zertifikate[self.kid]
        return httpx.Response(200, content=roh, headers=kopf)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler))
