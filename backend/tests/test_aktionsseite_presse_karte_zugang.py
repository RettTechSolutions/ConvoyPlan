"""Private Freigabekarte: Schalter, Zugang und was der Org-Admin davon sieht.

Ein Bot darf niemanden zuerst anschreiben; Karten bekommt deshalb nur, wer als
Presse eingetragen ist **und** den Privatchat gestartet hat. Gemerkt wird das je
Seite, die Person entscheidet aber für alle Seiten der Organisation.
Spec: docs/superpowers/specs/2026-12-26-private-presse-karte-design.md.
"""
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import delete, select

from app.database import AsyncSessionLocal
from app.models.organization import Organization
from app.models.public_tracker import (
    PublicTracker,
    PublicTrackerPresse,
    PublicTrackerPresseKarte,
    PublicTrackerTelegram,
)
from app.models.user import User
from app.services import aktionsseite_telegram as tg
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    h,
    reset_db_engine,
    seite_anlegen,
)
from tests.test_aktionsseite_telegram import (  # noqa: F401 — Fixtures und Helfer
    TOKEN,
    _nachricht,
    _presse,
    _update,
    seite,
    telegram,
)

SATZ = "Fotos aus Foto-Link und WhatsApp"
FRUEHER = datetime(2026, 1, 2, 3, 4, tzinfo=timezone.utc)


async def _eintraege(*seiten) -> list[PublicTrackerPresse]:
    async with AsyncSessionLocal() as db:
        return list((await db.execute(
            select(PublicTrackerPresse).where(PublicTrackerPresse.tracker_id.in_(seiten))
        )).scalars().all())


async def _privat(text_: str, von: int) -> None:
    await _update("message", _nachricht(text_, chat=von, von=von, typ="private"))


async def _mitglied(status: str, vorher: str, von: int) -> None:
    await _update("my_chat_member", {
        "chat": {"id": von, "type": "private"},
        "from": {"id": von, "is_bot": False, "first_name": f"Person{von}"},
        "old_chat_member": {"status": vorher},
        "new_chat_member": {"status": status},
    })


async def _zweite_seite(client, aktion) -> uuid.UUID:
    return uuid.UUID((await seite_anlegen(client, aktion))["id"])


@pytest.fixture
async def fremde_seite():
    """Eine Aktionsseite einer anderen Organisation, mit eigenem Bot-losem Stand."""
    marker = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as db:
        chef = User(email=f"fremd-{marker}@test.invalid", hashed_password="x")
        db.add(chef)
        await db.flush()
        org = Organization(name=f"Fremd {marker}", slug=f"f{marker[:7]}", owner_id=chef.id)
        db.add(org)
        await db.flush()
        s = PublicTracker(
            organization_id=org.id, slug=marker, title="Fremd", delay_minutes=120,
            fetch_token_hash="0" * 64,
        )
        db.add(s)
        await db.commit()
        ids = (s.id, org.id, chef.id)
    yield ids[0]
    async with AsyncSessionLocal() as db:
        await db.execute(delete(PublicTracker).where(PublicTracker.id == ids[0]))
        await db.execute(delete(Organization).where(Organization.id == ids[1]))
        await db.execute(delete(User).where(User.id == ids[2]))
        await db.commit()


async def _vergiss_start(seite_id) -> None:
    async with AsyncSessionLocal() as db:
        for e in (await db.execute(
            select(PublicTrackerPresse).where(PublicTrackerPresse.tracker_id == seite_id)
        )).scalars():
            e.privat_seit = None
        await db.commit()


def _antwort(telegram) -> str:
    return telegram.gesendet("sendMessage")[-1]["text"]


async def test_schalter_ist_aus_und_laesst_sich_setzen(aktion, client):
    s = await seite_anlegen(client, aktion)
    assert s["presse_karten_privat"] is False
    daten = {
        "title": s["title"], "delay_minutes": s["delay_minutes"], "convoys": [],
        "presse_karten_privat": True,
    }
    r = await client.put(f"/api/org/aktionsseiten/{s['id']}", json=daten, headers=h(aktion.admin))
    assert r.status_code == 200, r.text
    assert r.json()["presse_karten_privat"] is True
    r = await client.get("/api/org/aktionsseiten", headers=h(aktion.admin))
    assert [z["presse_karten_privat"] for z in r.json() if z["id"] == s["id"]] == [True]
    del daten["presse_karten_privat"]
    r = await client.put(f"/api/org/aktionsseiten/{s['id']}", json=daten, headers=h(aktion.admin))
    assert r.json()["presse_karten_privat"] is False


async def test_start_merkt_den_privatchat_fuer_alle_seiten_der_organisation(
    aktion, seite, client, telegram
):
    zweite = await _zweite_seite(client, aktion)
    await _presse(seite, 901)
    await _presse(zweite, 901)
    assert all(e.privat_seit for e in await _eintraege(seite, zweite))
    for text_ in ("/start", "/start anleitung", "/anleitung", "/karten"):
        await _vergiss_start(seite)
        await _vergiss_start(zweite)
        await _privat(text_, 901)
        stand = await _eintraege(seite, zweite)
        assert len(stand) == 2 and all(e.privat_seit for e in stand), text_
    # Ein vorhandener Zeitpunkt bleibt.
    vorher = {e.tracker_id: e.privat_seit for e in await _eintraege(seite, zweite)}
    await _privat("/start", 901)
    assert {e.tracker_id: e.privat_seit for e in await _eintraege(seite, zweite)} == vorher


async def test_karten_aus_und_an(aktion, seite, client, telegram):
    await _presse(seite, 901)
    await _presse(seite, 902)
    await _privat("/karten aus", 901)
    assert "/karten an" in _antwort(telegram)
    assert {e.telegram_user_id: e.karten_aus for e in await _eintraege(seite)} == {901: True, 902: False}
    # „Aus“ gilt je Person: auch für eine Seite, für die sie sich danach einträgt.
    zweite = await _zweite_seite(client, aktion)
    await _presse(zweite, 901)
    assert [e.karten_aus for e in await _eintraege(zweite)] == [True]
    await _privat("/karten", 901)
    assert "aus" in _antwort(telegram)
    assert "/karten an" in _antwort(telegram) and "/karten aus" in _antwort(telegram)
    await _privat("/karten an", 901)
    assert not any(e.karten_aus for e in await _eintraege(seite, zweite))


async def test_karten_ohne_presse_wird_abgewiesen(aktion, seite, telegram):
    for text_ in ("/karten", "/karten aus"):
        await _privat(text_, 903)
        assert _antwort(telegram) == tg.TEXT_NUR_PRESSE, text_
    assert await _eintraege(seite) == []
    # In der Gruppe gibt es den Befehl nicht.
    telegram.aufrufe.clear()
    await _update("message", _nachricht("/karten aus"))
    assert telegram.gesendet("sendMessage") == []


def test_karten_steht_nur_im_privatchat_in_der_befehlsliste():
    assert "karten" in [n for n, _ in tg.BEFEHLE["all_private_chats"]]
    assert "karten" not in [n for n, _ in tg.BEFEHLE["all_group_chats"]]


async def test_blockiert_und_wieder_freigegeben(aktion, seite, client, telegram):
    zweite = await _zweite_seite(client, aktion)
    await _presse(seite, 901)
    await _presse(zweite, 901)
    await _presse(seite, 902)
    telegram.aufrufe.clear()
    await _mitglied("kicked", "member", 901)
    assert [e.privat_seit for e in await _eintraege(seite, zweite) if e.telegram_user_id == 901] == [None, None]
    assert all(e.privat_seit for e in await _eintraege(seite) if e.telegram_user_id == 902)
    await _mitglied("member", "kicked", 901)
    assert all(e.privat_seit for e in await _eintraege(seite, zweite))
    # Weder Begrüßung noch sonst etwas in den Privatchat, und kein neuer Eintrag.
    await _mitglied("member", "kicked", 905)
    assert [m for m, _ in telegram.aufrufe if m != "getMe"] == []  # getMe holt der Testhelfer
    assert 905 not in [e.telegram_user_id for e in await _eintraege(seite)]


async def test_org_admin_sieht_wer_karten_bekommt(aktion, seite, client, telegram):
    for von in (901, 902, 903):
        await _presse(seite, von)
    await _privat("/karten aus", 902)
    await _mitglied("kicked", "member", 903)
    r = await client.get(f"/api/org/aktionsseiten/{seite}/telegram", headers=h(aktion.admin))
    assert r.status_code == 200, r.text
    assert {p["telegram_user_id"]: p["karten"] for p in r.json()["presse"]} == {
        901: "an", 902: "aus", 903: "nicht_gestartet",
    }


async def test_eingetragen_nennt_karten_nur_mit_schalter(aktion, seite, client, telegram):
    await _presse(seite, 901)
    assert SATZ not in _antwort(telegram)
    r = await client.put(
        f"/api/org/aktionsseiten/{seite}",
        json={"title": "Weihnachtskonvoi {2026}", "delay_minutes": 120, "presse_karten_privat": True},
        headers=h(aktion.admin),
    )
    assert r.status_code == 200, r.text
    await _presse(seite, 902)
    assert SATZ in _antwort(telegram) and "/karten aus" in _antwort(telegram)
    assert "Weihnachtskonvoi {2026}" in _antwort(telegram)


async def test_eingetragen_verspricht_abbestellte_karten_nicht(aktion, seite, client, telegram):
    await _presse(seite, 901)
    await _privat("/karten aus", 901)
    zweite = await _zweite_seite(client, aktion)
    async with AsyncSessionLocal() as db:
        (await db.get(PublicTracker, zweite)).presse_karten_privat = True
        await db.commit()
    await _presse(zweite, 901)
    assert tg.TEXT_PRESSE_KARTEN not in _antwort(telegram)
    assert "abgestellt" in _antwort(telegram) and "/karten an" in _antwort(telegram)


async def test_anderer_bot_faengt_ohne_privatchats_und_karten_an(
    aktion, seite, client, telegram, fremde_seite
):
    async with AsyncSessionLocal() as db:
        fremde_org = (await db.get(PublicTracker, fremde_seite)).organization_id
        db.add(PublicTrackerPresse(
            tracker_id=fremde_seite, telegram_user_id=901, display_name="P", privat_seit=FRUEHER
        ))
        for org_id in (aktion.org_id, fremde_org):
            db.add(PublicTrackerPresseKarte(
                organization_id=org_id, telegram_user_id=901, message_id=5, stand="0" * 64
            ))
        await db.commit()
    await _presse(seite, 901)

    async def _setzen() -> tuple[bool, set]:
        r = await client.put(
            "/api/org/aktionsseiten/telegram", json={"token": TOKEN}, headers=h(aktion.admin)
        )
        assert r.status_code == 200, r.text
        async with AsyncSessionLocal() as db:
            orgs = set((await db.execute(select(PublicTrackerPresseKarte.organization_id))).scalars())
        [e] = await _eintraege(seite)
        return e.privat_seit is not None, orgs & {aktion.org_id, fremde_org}

    # Derselbe Bot mit neuem Token: nichts geht verloren.
    assert await _setzen() == (True, {aktion.org_id, fremde_org})
    async with AsyncSessionLocal() as db:
        (await db.get(PublicTrackerTelegram, aktion.org_id)).bot_username = "AlterBot"
        await db.commit()
    assert await _setzen() == (False, {fremde_org})
    [fremd] = await _eintraege(fremde_seite)
    assert fremd.privat_seit == FRUEHER


async def test_zweite_organisation_bleibt_unberuehrt(aktion, seite, telegram, fremde_seite):
    async with AsyncSessionLocal() as db:
        db.add(PublicTrackerPresse(
            tracker_id=fremde_seite, telegram_user_id=901, display_name="Person901",
            privat_seit=FRUEHER, karten_aus=True,
        ))
        await db.commit()
    await _mitglied("kicked", "member", 901)
    await _presse(seite, 901)
    [eigen] = await _eintraege(seite)
    assert eigen.privat_seit is not None and eigen.karten_aus is False
    for text_ in ("/start", "/karten an"):
        await _privat(text_, 901)
    [fremd] = await _eintraege(fremde_seite)
    assert fremd.privat_seit == FRUEHER and fremd.karten_aus is True
