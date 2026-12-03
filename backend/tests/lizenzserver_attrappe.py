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
    """Antwortet wie der öffentliche Container auf ``POST /v1/meldung``,
    ``POST /v1/aktivieren`` und ``GET /v1/lizenz/<anfrage>``.

    Aktivieren: ``codes`` sind die einlösbaren Codes (normalisiert). Ausgestellt
    wird beim ersten Abholen, wenn ``ausstellen`` an ist — im echten Server tut das
    die Verwaltung in ihrem Takt.
    """

    kette: Kette
    kid: str = "antwort-2027"
    antworten: dict = field(default_factory=dict)
    status: int = 200
    signieren: bool = True
    meldungen: list[dict] = field(default_factory=list)
    roh: list[bytes] = field(default_factory=list)
    fehler: Exception | None = None
    falsche_seq: bool = False
    codes: set[str] = field(default_factory=set)
    anfragen: dict[str, dict] = field(default_factory=dict)
    aktivierungen: list[dict] = field(default_factory=list)
    abholungen: int = 0
    ausstellen: bool = True
    lizenz_felder: dict = field(default_factory=dict)
    fremde_anfrage: bool = False

    def __post_init__(self):
        if self.kid not in self.kette.unter:
            self.kette.zertifikat(self.kid, ["antwort"])

    def _signiert(self, antwort: dict) -> httpx.Response:
        roh = kanonisch(antwort)
        kopf = {"Content-Type": "application/json"}
        if self.signieren:
            kopf["X-CP-Signatur"] = b64(self.kette.unter[self.kid].sign(roh))
            kopf["X-CP-Zertifikat"] = self.kette.zertifikate[self.kid]
        return httpx.Response(200, content=roh, headers=kopf)

    @staticmethod
    def _signatur_pruefen(request: httpx.Request) -> dict:
        """Die Signatur so prüfen, wie der Lizenzserver es tut."""
        koerper = request.content
        daten = json.loads(koerper)
        Ed25519PublicKey.from_public_bytes(b64_lesen(daten["instance_pub"])).verify(
            b64_lesen(request.headers["X-CP-Signatur"]),
            request.headers["X-CP-Zeit"].encode() + b"\n" + koerper,
        )
        return daten

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.fehler is not None:
            raise self.fehler
        if request.url.path == "/v1/aktivieren":
            return self._aktivieren(request)
        if request.url.path.startswith("/v1/lizenz/"):
            return self._abholen(request.url.path.removeprefix("/v1/lizenz/"))
        assert request.url.path == "/v1/meldung"
        koerper = request.content
        zeit = request.headers["X-CP-Zeit"]
        daten = self._signatur_pruefen(request)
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
        return self._signiert(antwort)

    def _aktivieren(self, request: httpx.Request) -> httpx.Response:
        daten = self._signatur_pruefen(request)
        self.aktivierungen.append(daten)
        if self.status != 200:
            return httpx.Response(self.status, json={"fehler": "nein"})
        code = daten.get("code", "")
        if code not in self.codes:
            return httpx.Response(404, json={"fehler": "Code unbekannt oder abgelaufen"})
        anfrage = f"anfrage-{code.lower()}"
        bisher = self.anfragen.get(anfrage)
        if bisher and bisher["instance_pub"] != daten["instance_pub"]:
            return httpx.Response(409, json={"fehler": "Code bereits eingelöst"})
        if not bisher:
            self.anfragen[anfrage] = {
                "instance_id": daten["instance_id"],
                "instance_pub": daten["instance_pub"],
                "zustand": "angefragt",
                "lizenz": None,
            }
        return self._signiert(
            {
                "anfrage": anfrage,
                "instance_id": daten["instance_id"],
                "ok": True,
                "zustand": self.anfragen[anfrage]["zustand"],
            }
        )

    def _abholen(self, anfrage: str) -> httpx.Response:
        self.abholungen += 1
        a = self.anfragen.get(anfrage)
        if a is None:
            return httpx.Response(404, json={"fehler": "unbekannt"})
        if self.ausstellen and a["zustand"] == "angefragt":
            felder = {"instance_id": a["instance_id"], "instance_pub": a["instance_pub"], **self.lizenz_felder}
            a.update(zustand="ausgestellt", lizenz=self.kette.lizenz(lizenz_payload(**felder)))
        return self._signiert(
            {
                "anfrage": "eine-andere-anfrage" if self.fremde_anfrage else anfrage,
                "instance_id": a["instance_id"],
                "lizenz": a["lizenz"],
                "zustand": a["zustand"],
            }
        )

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler))
