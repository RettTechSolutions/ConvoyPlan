"""„Gerade online" zählt nur die eigene Organisation.

Bis 2026-12 war die Zahl instanzweit; auf dem Hosting-Server sah jede
Organisation die Planer der anderen mit. Geprüft am Endpunkt selbst, weil ein
endloser SSE-Strom durch ``ASGITransport`` nicht sauber abzubrechen ist.
"""

import json
import uuid

import pytest
from fastapi import HTTPException

from app.api.deps import TokenData
from app.api.routes import users
from app.api.routes.auth import create_stream_ticket


@pytest.fixture(autouse=True)
def _leer():
    users._connections.clear()
    users._zuhoerer.clear()
    yield
    users._connections.clear()
    users._zuhoerer.clear()


def _ticket(
    org_id: uuid.UUID | None, user_id: uuid.UUID | None = None, superadmin: bool = False
) -> str:
    return create_stream_ticket(
        TokenData(
            user_id=user_id or uuid.uuid4(),
            org_id=org_id,
            role="planer",
            is_superadmin=superadmin,
        )
    )


async def _oeffnen(ticket: str):
    resp = await users.online_users(token=ticket)
    it = resp.body_iterator
    erste = await it.__anext__()
    return it, json.loads(erste.removeprefix("data: ").strip())["count"]


async def test_zaehlt_nur_die_eigene_organisation():
    org_a, org_b = uuid.uuid4(), uuid.uuid4()
    offen = []
    for _ in range(3):
        it, _n = await _oeffnen(_ticket(org_a))
        offen.append(it)

    it_b, count_b = await _oeffnen(_ticket(org_b))
    assert count_b == 1
    assert users.online_count(org_a) == 3
    assert users.online_count(org_b) == 1

    for it in offen + [it_b]:
        await it.aclose()


async def test_benachrichtigt_keine_fremde_organisation():
    org_a, org_b = uuid.uuid4(), uuid.uuid4()
    it_a, _ = await _oeffnen(_ticket(org_a))
    it_b, _ = await _oeffnen(_ticket(org_b))
    queue_a = next(iter(next(iter(users._connections[org_a].values()))))
    # Die eigene Anmeldung hat A schon benachrichtigt — das ist erwartet.
    while not queue_a.empty():
        queue_a.get_nowait()

    # Ein weiterer Planer in B darf bei A keine Nachricht auslösen.
    it_b2, count = await _oeffnen(_ticket(org_b))
    assert count == 2
    assert queue_a.empty()

    for it in (it_a, it_b, it_b2):
        await it.aclose()


async def test_mehrere_tabs_zaehlen_einmal_und_schliessen_raeumt_auf():
    org, user = uuid.uuid4(), uuid.uuid4()
    it1, _ = await _oeffnen(_ticket(org, user))
    it2, count = await _oeffnen(_ticket(org, user))
    assert count == 1
    await it1.aclose()
    assert users.online_count(org) == 1
    await it2.aclose()
    assert users.online_count(org) == 0
    assert org not in users._connections


@pytest.mark.parametrize("ticket", [None, "kaputt"])
async def test_ohne_gueltiges_ticket_keine_zahl(ticket):
    with pytest.raises(HTTPException) as exc:
        await users.online_users(token=ticket)
    assert exc.value.status_code == 401


async def test_ohne_organisation_keine_zahl():
    with pytest.raises(HTTPException) as exc:
        await users.online_users(token=_ticket(None))
    assert exc.value.status_code == 401


async def test_superadmin_sieht_die_zahl_zaehlt_aber_nicht_mit():
    org = uuid.uuid4()
    it_planer, _ = await _oeffnen(_ticket(org))
    queue_planer = next(iter(next(iter(users._connections[org].values()))))
    while not queue_planer.empty():
        queue_planer.get_nowait()

    it_admin, count = await _oeffnen(_ticket(org, superadmin=True))
    assert count == 1
    assert users.online_count(org) == 1
    # Sein Kommen ändert nichts, also auch keine Nachricht an die Planer.
    assert queue_planer.empty()

    # Kommt ein Planer dazu, erfährt es auch der Superadmin.
    queue_admin = next(iter(users._zuhoerer[org]))
    it_planer2, _ = await _oeffnen(_ticket(org))
    assert "2" in queue_admin.get_nowait()

    await it_admin.aclose()
    assert org not in users._zuhoerer
    assert users.online_count(org) == 2
    for it in (it_planer, it_planer2):
        await it.aclose()
