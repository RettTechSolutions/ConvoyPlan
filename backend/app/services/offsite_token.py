"""Ausgabe von ``rclone authorize`` lesen: das OAuth-Token eines Cloud-Laufwerks.

Der Betreiber führt ``rclone authorize "drive"`` (usw.) auf einem Rechner mit Browser aus
und fügt die Ausgabe ins Portal ein. Angenommen werden zwei Formen, jeweils zwischen
beliebigem Rahmentext („Paste the following …“, CRLF aus Windows-Terminals, Einrückung):

* das JSON-Objekt des Tokens selbst (ältere rclone-Fassungen),
* die base64-Form neuerer Fassungen: ein JSON mit ``token`` als String (darin das Token)
  und weiteren Angaben wie ``drive_id``/``drive_type`` — diese landen in ``extra``.

Verlangt werden ``access_token`` und ``token_type``; ``refresh_token`` und ``expiry`` gehen mit,
wenn vorhanden. Durch geht **nur** diese vier, kompakt auf einer Zeile. Ein Fehler heißt immer ``ValueError("token")`` — nie mit Teilen der Eingabe.
"""
from __future__ import annotations

import base64
import binascii
import itertools
import json
import re
from dataclasses import dataclass, field
from typing import Any, Iterator

PFLICHT = ("access_token", "token_type")
SCHLUESSEL = (*PFLICHT, "refresh_token", "expiry")
MAX_EINGABE = 65536
MAX_TOKEN = 16384
_BASE64_WORT = re.compile(r"[A-Za-z0-9+/_-]{16,}={0,2}")
_EXTRA_SCHLUESSEL = re.compile(r"[a-z0-9_]{1,64}")


@dataclass(frozen=True)
class TokenAuszug:
    token: str = field(repr=False)
    extra: dict[str, str] = field(default_factory=dict, repr=False)


def _json_objekte(text: str) -> Iterator[Any]:
    decoder = json.JSONDecoder()
    start = text.find("{")
    while start != -1:
        try:
            wert, _ = decoder.raw_decode(text, start)
        except (ValueError, RecursionError):
            pass
        else:
            yield wert
        start = text.find("{", start + 1)


def _base64_objekte(text: str) -> Iterator[Any]:
    for m in _BASE64_WORT.finditer(text):
        wort = m.group(0).rstrip("=")
        wort += "=" * (-len(wort) % 4)
        try:
            roh = base64.b64decode(wort.replace("-", "+").replace("_", "/"), validate=True)
            yield json.loads(roh.decode("utf-8"))
        except (binascii.Error, ValueError, RecursionError):
            continue


def _auswerten(d: Any) -> TokenAuszug | None:
    if not isinstance(d, dict):
        return None
    extra: dict[str, str] = {}
    if "access_token" in d:
        inner: Any = d
    elif "token" in d:
        inner = d["token"]
        if isinstance(inner, str):
            try:
                inner = json.loads(inner)
            except (ValueError, RecursionError):
                return None
        extra = {k: v for k, v in d.items()
                 if k != "token" and isinstance(v, str) and _EXTRA_SCHLUESSEL.fullmatch(k)}
    else:
        return None
    if not isinstance(inner, dict):
        return None
    if not all(isinstance(inner.get(k), str) and inner[k] for k in PFLICHT):
        return None
    # refresh_token und expiry nur, wenn vorhanden: pCloud-Token laufen nicht ab und haben
    # keins, ebenso alte langlebige Dropbox-Token.
    token = json.dumps({k: inner[k] for k in SCHLUESSEL if isinstance(inner.get(k), str)},
                       separators=(",", ":"))
    if len(token) > MAX_TOKEN:
        return None
    return TokenAuszug(token=token, extra=extra)


def lesen(text: str) -> TokenAuszug:
    """Token aus eingefügter Ausgabe; ``ValueError("token")``, wenn keins darin steht."""
    if not isinstance(text, str) or len(text) > MAX_EINGABE:
        raise ValueError("token")
    for kandidat in itertools.chain(_json_objekte(text), _base64_objekte(text)):
        auszug = _auswerten(kandidat)
        if auszug is not None:
            return auszug
    raise ValueError("token")
