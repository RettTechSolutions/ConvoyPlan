"""Die Konvoiliste nennt den Stamm eines Unterkonvois.

Die Planung rückt Gruppen und Teilverbände darunter ein, und Planung wie
Tracking-Ansicht finden daran, was zusammengehört. Bis 2026-12 kam das Feld nie an.
"""
from app.database import AsyncSessionLocal
from app.models.convoy import Convoy
from tests.aktionsseite_fixtures import aktion, client, h, reset_db_engine  # noqa: F401


async def test_antwort_nennt_den_stamm(aktion, client):  # noqa: F811
    async with AsyncSessionLocal() as db:
        teil = Convoy(name="Teilverband Ost", organization_id=aktion.org_id, owner_id=aktion.users[0],
                      parent_convoy_id=aktion.convoy_id)
        db.add(teil)
        await db.commit()
        teil_id = str(teil.id)
    kopf = h(aktion.admin)
    liste = {c["id"]: c["parent_convoy_id"] for c in (await client.get("/api/convoys/", headers=kopf)).json()}
    assert liste[teil_id] == str(aktion.convoy_id)
    assert liste[str(aktion.convoy_id)] is None
    einzeln = await client.get(f"/api/convoys/{teil_id}", headers=kopf)
    assert einzeln.json()["parent_convoy_id"] == str(aktion.convoy_id)
