"""Wer bin ich im Verbund — Knotenkennung und Sperrschlüssel.

Vorbereitung für den Betrieb auf mehreren Servern
(``docs/superpowers/plans/2026-12-01-skalierung-mehrere-server.md``, Phase 0).
Auf einer Einzelinstanz ändert nichts hiervon das Verhalten.

``node_id()`` steht in ``/health`` und in jeder Stichprobe der Systemübersicht:
Ohne sie ist im Verbund nicht zu sagen, *welcher* Knoten gemessen oder geantwortet
hat. Vorgabe ist der Hostname — im Container die Container-ID, die bei jedem
Neuanlegen wechselt. Wer mehrere Knoten betreibt, setzt ``NODE_ID`` deshalb fest.

``sperrschluessel(name)`` macht aus einem Namen den Schlüssel für
``pg_advisory_lock``. Dieselbe Ableitung wie in
``aktionsseite_telegram._sperrschluessel`` — 64 Bit aus SHA-256, mit eigenem
Präfix, damit sich Namen verschiedener Stellen nicht treffen.
"""

import hashlib
import socket

from app.config import settings

# Länge der Spalte ``system_metrics.node_id``.
MAX_LAENGE = 64


def node_id() -> str:
    gesetzt = settings.node_id.strip()
    return (gesetzt or socket.gethostname() or "unbekannt")[:MAX_LAENGE]


def sperrschluessel(name: str) -> int:
    digest = hashlib.sha256(b"convoyplan:sperre:" + name.encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


# Gehalten für die Dauer von ``alembic upgrade`` (alembic/env.py). Starten zwei
# Backends gleichzeitig, migriert eines, das andere wartet und findet danach
# nichts mehr zu tun.
MIGRATIONEN = sperrschluessel("alembic")
