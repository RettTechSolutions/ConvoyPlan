"""„Gerade online" in der Planungsansicht — je Organisation.

Gezählt wird, wer eine offene SSE-Verbindung hält, und zwar nur innerhalb der
Organisation aus dem Stream-Ticket. Bis 2026-12 war die Zahl instanzweit: auf
dem Hosting-Server sah jede Organisation, wie viele Leute *anderer*
Organisationen gerade planen, und anonyme Verbindungen zählten mit. Beides ist
eine Auskunft über fremde Mandanten und gehört nicht in die Planungsansicht.

Deshalb: ohne gültiges Ticket mit ``org_id`` keine Verbindung (401), Zählung
und Benachrichtigung je ``org_id``.
"""

import asyncio
import json
import uuid

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import StreamingResponse

from app.api.deps import decode_stream_token

router = APIRouter(prefix="/users", tags=["users"])

# Organisation -> Benutzer -> offene Verbindungen dieses Benutzers. Ein Benutzer
# zählt, solange er mindestens eine Verbindung hält; weitere Tabs oder ein
# Neuladen fallen auf dieselbe Identität zusammen.
_connections: dict[uuid.UUID, dict[uuid.UUID, set[asyncio.Queue]]] = {}


def _org_and_user(token: str | None) -> tuple[uuid.UUID, uuid.UUID]:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
    )
    if not token:
        raise unauthorized
    td = decode_stream_token(token)  # wirft selbst 401
    if td.org_id is None:
        # Superadmin im Admin-Portal o. Ä.: keine Organisation, keine Zahl.
        raise unauthorized
    return td.org_id, td.user_id


def online_count(org_id: uuid.UUID) -> int:
    return len(_connections.get(org_id, {}))


async def _broadcast(org_id: uuid.UUID) -> None:
    msg = f"data: {json.dumps({'count': online_count(org_id)})}\n\n"
    for queues in list(_connections.get(org_id, {}).values()):
        for q in list(queues):
            await q.put(msg)


@router.get("/online")
async def online_users(token: str | None = Query(default=None)) -> StreamingResponse:
    org_id, user_id = _org_and_user(token)
    queue: asyncio.Queue = asyncio.Queue()
    org_conns = _connections.setdefault(org_id, {})
    conns = org_conns.setdefault(user_id, set())
    is_newly_online = not conns
    conns.add(queue)
    # Nur ein neu hinzukommender Benutzer ändert die Zahl, kein Reconnect.
    if is_newly_online:
        await _broadcast(org_id)

    async def stream():
        try:
            yield f"data: {json.dumps({'count': online_count(org_id)})}\n\n"
            while True:
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=30.0)
                    yield msg
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        except (GeneratorExit, asyncio.CancelledError):
            pass
        finally:
            org = _connections.get(org_id)
            remaining = org.get(user_id) if org is not None else None
            if remaining is not None:
                remaining.discard(queue)
                # Offline erst, wenn die letzte Verbindung zu ist.
                if not remaining:
                    del org[user_id]
                    if not org:
                        del _connections[org_id]
                    await _broadcast(org_id)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
