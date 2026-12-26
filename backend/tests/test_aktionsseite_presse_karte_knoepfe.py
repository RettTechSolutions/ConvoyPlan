"""Private Freigabekarte: Knöpfe.

Zusagen: Entscheiden kann nur, wer jetzt Presse dieser Seite ist, und nur auf
der eigenen Karte im Privatchat. Es gelten dieselben Übergänge wie im Browser,
zwei gleichzeitige ergeben eine Entscheidung, und niemand gibt aus Versehen
frei, was er nicht gesehen hat.
Spec: docs/superpowers/specs/2026-12-26-private-presse-karte-design.md.
"""
import asyncio
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.orm import selectinload

from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.public_tracker import (
    PublicTracker,
    PublicTrackerFotoGeraet,
    PublicTrackerPhoto,
    PublicTrackerPhotoData,
    PublicTrackerPost,
    PublicTrackerPresse,
    PublicTrackerPresseKarte,
    PublicTrackerPresseLink,
    PublicTrackerTelegram,
    PublicTrackerVideo,
)
from app.services import aktionsseite
from app.services import aktionsseite_presse as presse_links
from app.services import aktionsseite_presse_karte as pk
from app.services import aktionsseite_telegram as tg
from app.services import aktionsseite_video as av
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    fahrt,
    h,
    reset_db_engine,
    verlauf,
)
from tests.test_aktionsseite_presse_karte import (  # noqa: F401
    ANNA,
    BERND,
    ROT,
    _abgleich,
    _beitrag,
    _entscheiden,
    _geraet,
    _ist_rot,
    _karten,
    _knoepfe,
    _schalter,
    an,
)
from tests.test_aktionsseite_telegram import (  # noqa: F401
    GRUPPE,
    TOKEN,
    _foto,
    _nachricht,
    _presse,
    _uid,
    _update,
    _verbunden,
    seite,
    telegram,
)
from tests.test_aktionsseite_telegram import _knopf as _gruppen_knopf

WEG = "Diese Karte gilt nicht mehr."


def _druck(karte, was: str, von: int = ANNA, *, chat=None, typ="private", nr=None) -> dict:
    return {
        "id": f"cq{next(_uid)}", "from": {"id": von, "first_name": f"Person{von}"},
        "data": pk.callback(karte.id, was),
        "message": {
            "message_id": karte.message_id if nr is None else nr,
            "chat": {"id": von if chat is None else chat, "type": typ},
        },
    }


async def _tippen(karte, was: str, von: int = ANNA, **kw) -> None:
    await _update("callback_query", _druck(karte, was, von, **kw))


async def _karte(aktion, telegram, von: int = ANNA):
    """Karten schicken und die von ``von`` zurückgeben."""
    await _abgleich(aktion)
    [k] = [k for k in await _karten(aktion) if k.telegram_user_id == von]
    telegram.aufrufe.clear()
    return k


async def _post(post_id) -> PublicTrackerPost:
    async with AsyncSessionLocal() as db:
        return await db.get(PublicTrackerPost, post_id)


async def _protokoll(aktion, ziel=None) -> list[AuditLog]:
    async with AsyncSessionLocal() as db:
        q = select(AuditLog).where(
            AuditLog.org_id == aktion.org_id, AuditLog.target_type == "aktionsseite_beitrag"
        )
        return list((await db.execute(q if ziel is None else q.where(AuditLog.target_id == str(ziel)))).scalars())


def _quittung(telegram) -> dict:
    return telegram.gesendet("answerCallbackQuery")[-1]


def _aktionen(d: dict) -> list[str]:
    return [
        pk.callback_lesen(k["callback_data"])[1]
        for reihe in (d.get("reply_markup") or {}).get("inline_keyboard", []) for k in reihe
    ]


async def _foto_dazu(post_id, position: int) -> None:
    async with AsyncSessionLocal() as db:
        f = PublicTrackerPhoto(
            post_id=post_id, position=position, public_id=secrets.token_urlsafe(16), width=64, height=48
        )
        db.add(f)
        await db.flush()
        db.add(PublicTrackerPhotoData(photo_id=f.id, gross=ROT, klein=ROT))
        await db.commit()


# ── Entscheiden ────────────────────────────────────────────────────────────


async def test_freigeben_aus_der_karte(aktion, an, telegram):
    await _presse(an, BERND)
    geraet = await _geraet(an, aktion.convoy_id, bekannt=False)
    post_id = await _beitrag(an, aktion, geraet=geraet)
    karte = await _karte(aktion, telegram)
    await _tippen(karte, "frei")
    post = await _post(post_id)
    assert post.status == "freigegeben" and post.reviewed_by_telegram_id == ANNA
    assert post.reviewed_by_user_id is None and post.reviewed_by_presse_link_id is None
    async with AsyncSessionLocal() as db:
        assert (await db.get(PublicTrackerFotoGeraet, geraet)).freigegeben_at is not None
    [eintrag] = await _protokoll(aktion, post_id)
    assert eintrag.action == "org.aktionsseite.beitrag_freigegeben"
    assert eintrag.detail == {"von": "wartet", "telegram_user_id": ANNA, "name": f"Person{ANNA}"}
    # Gleich nachgezogen wird nur die Karte, auf der gedrückt wurde.
    [d] = telegram.gesendet("editMessageMedia")
    assert d["chat_id"] == ANNA and f"Freigegeben von Person{ANNA}" in d["media"]["caption"]
    assert "Freigegeben" in _quittung(telegram)["text"]
    telegram.aufrufe.clear()
    assert await _abgleich(aktion, datetime.now(timezone.utc)) == 1
    assert telegram.aufrufe[0][1]["chat_id"] == BERND


async def test_ablehnen_und_zurueckziehen(aktion, an, telegram):
    a = await _beitrag(an, aktion)
    karte = await _karte(aktion, telegram)
    await _tippen(karte, "ablehnen")
    assert (await _post(a)).status == "abgelehnt"
    [d] = telegram.gesendet("editMessageMedia")
    assert not _ist_rot(d["_dateien"]["bild"])
    # „Doch freigeben“: Ein einzelnes Foto braucht keine Rückfrage.
    await _tippen(karte, "frei")
    assert (await _post(a)).status == "freigegeben"
    await _tippen(karte, "zurueck")
    assert (await _post(a)).status == "zurueckgezogen"
    assert len(await _protokoll(aktion, a)) == 3


async def test_zurueckziehen_leert_den_zwischenspeicher(aktion, an, telegram):
    from app.api.routes import aktionsseite as routen

    post_id = await _beitrag(an, aktion)
    karte = await _karte(aktion, telegram)
    await _entscheiden(post_id, "frei")
    async with AsyncSessionLocal() as db:
        slug = (await db.get(PublicTracker, an)).slug
    routen._cache[slug] = (0, None)
    await _tippen(karte, "zurueck")
    assert slug not in routen._cache


async def test_erscheint_nicht_frueher_als_ueber_den_browser(aktion, an, telegram, client):
    jetzt = datetime.now(timezone.utc)
    await verlauf(aktion, fahrt(aktion.spitze, jetzt + timedelta(minutes=180), 540))
    ids = [
        await _beitrag(an, aktion, taken_at=jetzt - timedelta(hours=5), created_at=jetzt)
        for _ in range(2)
    ]
    await _abgleich(aktion)
    karte = next(k for k in await _karten(aktion) if k.post_id == ids[0])
    await _tippen(karte, "frei")
    r = await client.put(
        f"/api/org/aktionsseiten/{an}/beitraege/{ids[1]}", json={"aktion": "frei"}, headers=h(aktion.admin)
    )
    assert r.status_code == 200
    kennungen = {(await _post(i)).public_id for i in ids}

    async def sichtbar(nach_min: int) -> set[str]:
        async with AsyncSessionLocal() as db:
            s = (await db.execute(
                select(PublicTracker).where(PublicTracker.id == an)
                .options(selectinload(PublicTracker.convoys))
            )).scalar_one()
            [konvoi] = (await aktionsseite.nutzlast(db, s, jetzt + timedelta(minutes=nach_min)))["convoys"]
            return {p["id"] for p in konvoi["posts"]}

    assert await sichtbar(1) == set() and await sichtbar(118) == set()
    assert await sichtbar(122) == kennungen


async def test_schon_erledigt_zeigt_den_neuen_stand(aktion, an, telegram):
    post_id = await _beitrag(an, aktion)
    karte = await _karte(aktion, telegram)
    await _entscheiden(post_id, "ablehnen")
    await _tippen(karte, "ablehnen")
    assert _quittung(telegram)["text"] == "Schon erledigt."
    assert "Abgelehnt" in telegram.gesendet("editMessageMedia")[0]["media"]["caption"]
    assert await _protokoll(aktion, post_id) == []


async def test_alte_karte_hebt_keine_ablehnung_auf(aktion, an, telegram):
    """Die Karte zeigt noch „wartet“, abgelehnt ist schon: „Freigeben“ meinte
    etwas anderes als „Doch freigeben“."""
    post_id = await _beitrag(an, aktion)
    karte = await _karte(aktion, telegram)
    await _entscheiden(post_id, "ablehnen")
    await _tippen(karte, "frei")
    assert _quittung(telegram)["text"] == "Schon erledigt."
    assert (await _post(post_id)).status == "abgelehnt"
    assert telegram.gesendet("editMessageMedia")[0]["reply_markup"]["inline_keyboard"][0][0]["text"] == (
        "✅ Doch freigeben"
    )
    await _tippen(karte, "frei")
    assert (await _post(post_id)).status == "freigegeben"


async def test_quittung_scheitert_entscheidung_gilt(aktion, an, telegram):
    """Zu alt für eine Antwort: Die Karte zieht trotzdem nach."""
    post_id = await _beitrag(an, aktion)
    karte = await _karte(aktion, telegram)
    telegram.fehler["answerCallbackQuery"] = (400, "Bad Request: query is too old")
    await _tippen(karte, "ablehnen")
    assert (await _post(post_id)).status == "abgelehnt"
    assert len(telegram.gesendet("editMessageMedia")) == 1


# ── Wem geglaubt wird ──────────────────────────────────────────────────────


async def test_fremde_presse_und_fremde_nachricht_wirken_nicht(aktion, an, telegram):
    await _presse(an, BERND)
    post_id = await _beitrag(an, aktion)
    karte = await _karte(aktion, telegram)
    await _tippen(karte, "frei", von=BERND)  # Annas Karte
    await _tippen(karte, "frei", von=77)  # gar keine Presse
    await _tippen(karte, "frei", nr=karte.message_id + 500)
    await _tippen(karte, "frei", chat=GRUPPE, typ="supergroup")
    await _tippen(karte, "frei", typ="supergroup")
    assert [d["text"] for d in telegram.gesendet("answerCallbackQuery")] == [WEG] * 5
    assert (await _post(post_id)).status == "wartet"
    assert telegram.gesendet("deleteMessage") == []


async def test_karte_einer_fremden_organisation(aktion, an, telegram):
    post_id = await _beitrag(an, aktion)
    karte = await _karte(aktion, telegram)
    async with AsyncSessionLocal() as db:
        fremd = PublicTrackerTelegram(organization_id=karte.id, bot_token_enc="x", bot_username="Fremd")
        api = tg.api_fuer(TOKEN)
        await tg.verarbeiten(
            db, fremd, await api.ich(), api, {"update_id": 1, "callback_query": _druck(karte, "frei")}
        )
    assert _quittung(telegram)["text"] == WEG and (await _post(post_id)).status == "wartet"


async def test_karte_ohne_eintrag_entscheidet_nichts(aktion, an, telegram):
    """Nach einer Zeitüberschreitung kann eine Karte da sein, von der niemand weiß."""
    post_id = await _beitrag(an, aktion)
    karte = await _karte(aktion, telegram)
    async with AsyncSessionLocal() as db:
        await db.execute(delete(PublicTrackerPresseKarte))
        await db.commit()
    await _tippen(karte, "frei")
    assert (await _post(post_id)).status == "wartet" and _quittung(telegram)["text"] == WEG
    assert [(d["chat_id"], d["message_id"]) for d in telegram.gesendet("deleteMessage")] == [
        (ANNA, karte.message_id)
    ]
    # Nur im eigenen Privatchat wird gelöscht.
    await _tippen(karte, "frei", chat=GRUPPE, typ="supergroup")
    assert len(telegram.gesendet("deleteMessage")) == 1
    # Zu alt zum Löschen: Das Bild wird ersetzt.
    telegram.fehler["deleteMessage"] = (400, "Bad Request: message can't be deleted")
    await _tippen(karte, "frei")
    assert not _ist_rot(telegram.gesendet("editMessageMedia")[0]["_dateien"]["bild"])


async def test_ausgetragen_wirkt_sofort(aktion, an, telegram):
    post_id = await _beitrag(an, aktion)
    karte = await _karte(aktion, telegram)
    async with AsyncSessionLocal() as db:
        await db.delete(await db.get(PublicTrackerPresse, (an, ANNA)))
        await db.commit()
    await _tippen(karte, "frei")
    q = _quittung(telegram)
    assert q["text"] == tg.TEXT_NUR_PRESSE and q["show_alert"] is True
    assert (await _post(post_id)).status == "wartet"
    [d] = telegram.gesendet("editMessageMedia")
    assert not _ist_rot(d["_dateien"]["bild"]) and _knoepfe({"reply_markup": d["reply_markup"]}) == []


@pytest.mark.parametrize("was", ["frei", "ablehnen", "alle", "text", "sperren!"])
async def test_schalter_aus_wirkt_sofort(aktion, an, telegram, was):
    geraet = await _geraet(an, aktion.convoy_id, bekannt=True)
    post_id = await _beitrag(an, aktion, geraet=geraet, bilder=3)
    karte = await _karte(aktion, telegram)
    await _schalter(an, False)
    await _tippen(karte, was)
    assert _quittung(telegram)["text"] == WEG and (await _post(post_id)).status == "wartet"
    # Nur das Bild wird noch herausgenommen, nichts geht mehr hinaus.
    assert {m for m, _ in telegram.aufrufe} == {"getMe", "answerCallbackQuery", "editMessageMedia"}
    assert not _ist_rot(telegram.gesendet("editMessageMedia")[0]["_dateien"]["bild"])


# ── Zwei zugleich ──────────────────────────────────────────────────────────


async def _zugleich(post_id, *aufgaben) -> list:
    """Lässt alle bis zur Zeile des Beitrags laufen und gibt sie dann frei."""
    async with AsyncSessionLocal() as db:
        await db.execute(
            select(PublicTrackerPost.id).where(PublicTrackerPost.id == post_id).with_for_update()
        )
        laeuft = [asyncio.create_task(a) for a in aufgaben]
        await asyncio.sleep(0.7)
        assert not any(t.done() for t in laeuft)
        await db.commit()
    return await asyncio.wait_for(asyncio.gather(*laeuft), 20)


async def test_zwei_tippen_gleichzeitig_eine_entscheidung(aktion, an, telegram):
    await _presse(an, BERND)
    post_id = await _beitrag(an, aktion)
    anna = await _karte(aktion, telegram)
    [bernd] = [k for k in await _karten(aktion) if k.telegram_user_id == BERND]
    await _zugleich(post_id, _tippen(anna, "frei"), _tippen(bernd, "ablehnen", von=BERND))
    [eintrag] = await _protokoll(aktion, post_id)
    post = await _post(post_id)
    assert post.reviewed_by_telegram_id == eintrag.detail["telegram_user_id"]
    assert (post.status == "freigegeben") == (eintrag.action == tg.AUDIT_BEITRAG["frei"])
    assert "Schon erledigt." in [d["text"] for d in telegram.gesendet("answerCallbackQuery")]


@pytest.mark.parametrize("weg", ["admin", "presse-link"])
async def test_browser_und_karte_gleichzeitig(aktion, an, telegram, client, weg):
    post_id = await _beitrag(an, aktion)
    karte = await _karte(aktion, telegram)
    if weg == "admin":
        url, kopf = f"/api/org/aktionsseiten/{an}/beitraege/{post_id}", h(aktion.admin)
    else:
        async with AsyncSessionLocal() as db:
            _, token = await presse_links.anlegen(
                db, await db.get(PublicTracker, an), name="Redaktion", expires_at=None, emails=[],
                von=None, jetzt=datetime.now(timezone.utc),
            )
            await db.commit()
        url, kopf = f"/api/presse/{token}/beitraege/{post_id}", {}
    _, r = await _zugleich(
        post_id, _tippen(karte, "frei"), client.put(url, json={"aktion": "ablehnen"}, headers=kopf)
    )
    [_] = await _protokoll(aktion, post_id)
    post = await _post(post_id)
    if r.status_code == 200:
        assert post.status == "abgelehnt" and post.reviewed_by_telegram_id is None
    else:
        assert r.status_code == 409
        assert post.status == "freigegeben" and post.reviewed_by_telegram_id == ANNA
    if weg != "admin":
        async with AsyncSessionLocal() as db:
            await db.execute(delete(PublicTrackerPresseLink).where(PublicTrackerPresseLink.tracker_id == an))
            await db.commit()


async def test_gruppenknopf_und_browser_gleichzeitig(aktion, an, telegram, client):
    await _verbunden(aktion, an)
    await _update("message", _foto(caption="x"))
    async with AsyncSessionLocal() as db:
        post = (await db.execute(
            select(PublicTrackerPost).where(PublicTrackerPost.tracker_id == an)
        )).scalar_one()
    _, r = await _zugleich(
        post.id, _update("callback_query", _gruppen_knopf(post, "ablehnen", von=ANNA)),
        client.put(
            f"/api/org/aktionsseiten/{an}/beitraege/{post.id}", json={"aktion": "ablehnen"},
            headers=h(aktion.admin),
        ),
    )
    assert len(await _protokoll(aktion, post.id)) == 1
    neu = await _post(post.id)
    assert neu.status == "abgelehnt" and (neu.reviewed_by_user_id is not None) == (r.status_code == 200)
    assert (neu.reviewed_by_telegram_id is None) == (r.status_code == 200)


async def test_kein_aufruf_waehrend_einer_sperre(aktion, an, telegram, monkeypatch):
    geraet = await _geraet(an, aktion.convoy_id, bekannt=False)
    post_id = await _beitrag(an, aktion, geraet=geraet, bilder=3)
    karte = await _karte(aktion, telegram)

    async def pruefend(request: httpx.Request) -> httpx.Response:
        async with AsyncSessionLocal() as db:
            for tabelle, spalte, wert in (
                ("public_tracker_posts", "id", post_id),
                ("public_tracker_foto_geraete", "id", geraet),
                ("public_tracker_presse_karten", "id", karte.id),
                ("public_tracker_presse", "tracker_id", an),
                ("public_trackers", "id", an),
            ):
                await db.execute(
                    text(f"SELECT 1 FROM {tabelle} WHERE {spalte} = :w FOR UPDATE NOWAIT"), {"w": wert}
                )
        return telegram(request)

    monkeypatch.setattr(tg, "transport", httpx.MockTransport(pruefend))
    for was in ("frei", "alle", "sperren", "doch_nicht", "text", "frei", "frei", "zurueck", "frei", "sperren!"):
        await _tippen(karte, was)
    assert len(await _protokoll(aktion, post_id)) >= 3


# ── Nicht gesehen ──────────────────────────────────────────────────────────


async def test_mehrere_fotos_fragen_nach(aktion, an, telegram):
    post_id = await _beitrag(an, aktion, bilder=4)
    karte = await _karte(aktion, telegram)
    await _tippen(karte, "frei")
    [d] = telegram.gesendet("editMessageCaption")
    assert d["caption"] == "3 Fotos hast du noch nicht gesehen. Trotzdem freigeben?"
    assert _aktionen(d) == ["alle", "frei!3", "doch_nicht"]
    assert (await _post(post_id)).status == "wartet"
    await _tippen(karte, "doch_nicht")
    d = telegram.gesendet("editMessageCaption")[-1]
    assert "✅ Freigeben" in _knoepfe(d) and "Pause am Tauern" in d["caption"]
    await _tippen(karte, "frei")
    await _tippen(karte, "frei!3")
    assert (await _post(post_id)).status == "freigegeben"
    assert len(await _protokoll(aktion, post_id)) == 1


async def test_ein_foto_heisst_foto(aktion, an, telegram):
    await _beitrag(an, aktion, bilder=2)
    await _tippen(await _karte(aktion, telegram), "frei")
    assert telegram.gesendet("editMessageCaption")[0]["caption"].startswith("1 Foto hast du ")


async def test_neues_foto_nach_der_rueckfrage_fragt_noch_einmal(aktion, an, telegram):
    """WhatsApp liefert ein Album einzeln: Bestätigt sind nur die genannten."""
    post_id = await _beitrag(an, aktion, bilder=2, quelle="whatsapp")
    karte = await _karte(aktion, telegram)
    await _tippen(karte, "frei")
    await _foto_dazu(post_id, 2)
    await _tippen(karte, "frei!1")
    assert (await _post(post_id)).status == "wartet"
    d = telegram.gesendet("editMessageCaption")[-1]
    assert d["caption"].startswith("2 Fotos") and "frei!2" in _aktionen(d)


async def test_nach_alle_zeigen_ohne_rueckfrage(aktion, an, telegram):
    post_id = await _beitrag(an, aktion, bilder=4)
    karte = await _karte(aktion, telegram)
    await _tippen(karte, "alle")
    [album] = telegram.gesendet("sendMediaGroup")
    assert album["chat_id"] == ANNA and album["protect_content"] is True
    # Unbekanntes Gerät: verdeckt wie die Karte.
    assert [m["has_spoiler"] for m in album["media"]] == [True] * 3
    assert all(_ist_rot(b) for b in album["_dateien"].values())
    [k] = await _karten(aktion)
    assert len(k.weitere_ids) == 3
    await _tippen(karte, "frei")
    assert (await _post(post_id)).status == "freigegeben"


async def test_alle_aus_der_rueckfrage_bringt_die_karte_zurueck(aktion, an, telegram):
    await _beitrag(an, aktion, bilder=3)
    karte = await _karte(aktion, telegram)
    await _tippen(karte, "frei")
    await _tippen(karte, "alle")
    d = telegram.gesendet("editMessageCaption")[-1]
    assert "Pause am Tauern" in d["caption"] and "✅ Freigeben" in _knoepfe(d)
    [k] = await _karten(aktion)
    assert k.rueckfrage_bis is None


async def test_alle_zeigen_nur_einmal(aktion, an, telegram):
    geraet = await _geraet(an, aktion.convoy_id, bekannt=True)
    post_id = await _beitrag(an, aktion, bilder=3, geraet=geraet)
    karte = await _karte(aktion, telegram)
    await _tippen(karte, "alle")
    await _tippen(karte, "alle")
    [album] = telegram.gesendet("sendMediaGroup")
    assert [m["has_spoiler"] for m in album["media"]] == [False, False]
    # Kommt eins dazu, geht nur dieses.
    await _foto_dazu(post_id, 3)
    await _tippen(karte, "alle")
    assert len(telegram.gesendet("sendMediaGroup")) == 1 and len(telegram.gesendet("sendPhoto")) == 1


async def test_alle_nach_der_entscheidung_zeigt_nichts(aktion, an, telegram):
    post_id = await _beitrag(an, aktion, bilder=3)
    karte = await _karte(aktion, telegram)
    await _entscheiden(post_id, "ablehnen")
    await _tippen(karte, "alle")
    assert telegram.gesendet("sendMediaGroup") == [] and _quittung(telegram)["text"] == "Schon erledigt."


async def test_abgelehnt_waehrend_das_album_hochlaedt(aktion, an, telegram, monkeypatch):
    post_id = await _beitrag(an, aktion, bilder=3)
    karte = await _karte(aktion, telegram)

    async def dazwischen(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/sendMediaGroup"):
            await _entscheiden(post_id, "ablehnen")
            await _abgleich(aktion)
        return telegram(request)

    monkeypatch.setattr(tg, "transport", httpx.MockTransport(dazwischen))
    await _tippen(karte, "alle")
    [k] = await _karten(aktion)
    assert len(telegram.gesendet("deleteMessage")) == 2 and k.weitere_ids == []


async def test_karte_weg_waehrend_das_album_hochlaedt(aktion, an, telegram, monkeypatch):
    await _beitrag(an, aktion, bilder=3)
    karte = await _karte(aktion, telegram)

    async def dazwischen(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/sendMediaGroup"):
            async with AsyncSessionLocal() as db:
                await db.execute(delete(PublicTrackerPresseKarte))
                await db.commit()
        return telegram(request)

    monkeypatch.setattr(tg, "transport", httpx.MockTransport(dazwischen))
    await _tippen(karte, "alle")
    assert len(telegram.gesendet("deleteMessage")) == 2


async def test_album_kommt_nicht_an(aktion, an, telegram):
    await _beitrag(an, aktion, bilder=3)
    karte = await _karte(aktion, telegram)
    telegram.fehler["sendMediaGroup"] = (429, "Too Many Requests", 60)
    await _tippen(karte, "alle")
    assert "noch einmal" in _quittung(telegram)["text"]
    async with AsyncSessionLocal() as db:
        assert (await db.get(PublicTrackerPresse, (an, ANNA))).karten_faellig_ab is not None
    assert (await _karten(aktion))[0].weitere_ids == []


async def test_doch_freigeben_fragt_ohne_zu_zeigen(aktion, an, telegram):
    """Nach der Ablehnung stehen die Bilder nicht mehr im Chat und kommen auch
    nicht zurück, bevor jemand freigibt."""
    post_id = await _beitrag(an, aktion, bilder=3)
    karte = await _karte(aktion, telegram)
    await _tippen(karte, "alle")
    await _tippen(karte, "ablehnen")
    telegram.aufrufe.clear()
    await _tippen(karte, "frei")
    [d] = telegram.gesendet("editMessageCaption")
    assert d["caption"] == "Nicht alle Fotos sind hier zu sehen. Trotzdem freigeben?"
    assert _aktionen(d) == ["frei!2", "doch_nicht"]
    # Auch diese Frage verschwindet wieder von selbst.
    jetzt = datetime.now(timezone.utc)
    telegram.aufrufe.clear()
    assert await _abgleich(aktion, jetzt + timedelta(minutes=8)) == 0
    assert await _abgleich(aktion, jetzt + timedelta(minutes=11)) == 1
    assert "✅ Doch freigeben" in _knoepfe(telegram.gesendet("editMessageCaption")[0])
    await _tippen(karte, "frei")
    await _tippen(karte, "frei!2")
    assert (await _post(post_id)).status == "freigegeben"


async def test_video_zeigen_und_fehlende_datei(aktion, an, telegram, monkeypatch, tmp_path):
    monkeypatch.setattr(av, "VIDEOS_DIR", tmp_path)
    post_id = await _beitrag(an, aktion, video=True)
    karte = await _karte(aktion, telegram)
    await _tippen(karte, "video")
    assert _quittung(telegram)["text"] == "Dieses Video ist gerade nicht abrufbar."
    assert telegram.gesendet("sendVideo") == []
    await _tippen(karte, "frei")
    [d] = telegram.gesendet("editMessageCaption")
    assert d["caption"] == "Das Video hast du noch nicht gesehen. Trotzdem freigeben?"
    assert _aktionen(d) == ["video", "frei!1", "doch_nicht"]

    async with AsyncSessionLocal() as db:
        kennung = (await db.execute(
            select(PublicTrackerVideo.public_id).where(PublicTrackerVideo.post_id == post_id)
        )).scalar_one()
    av.ablegen(kennung, b"\0\0\0\x18ftypmp42film")
    await _tippen(karte, "video")
    await _tippen(karte, "video")
    [film] = telegram.gesendet("sendVideo")
    assert film["_dateien"]["video"] == b"\0\0\0\x18ftypmp42film"
    assert film["chat_id"] == ANNA and film["has_spoiler"] is True and film["protect_content"] is True
    assert kennung not in json.dumps({k: v for k, v in film.items() if k not in ("multipart", "_dateien")})
    assert (await _karten(aktion))[0].weitere_ids == [telegram.naechste_id]
    await _tippen(karte, "frei")
    assert (await _post(post_id)).status == "freigegeben"


# ── Text ───────────────────────────────────────────────────────────────────


async def test_text_aendern_im_privatchat(aktion, an, telegram):
    post_id = await _beitrag(an, aktion)
    karte = await _karte(aktion, telegram)
    await _tippen(karte, "text")
    [frage] = telegram.gesendet("sendMessage")
    assert frage["chat_id"] == ANNA and frage["reply_markup"]["force_reply"] is True
    assert frage["reply_parameters"]["message_id"] == karte.message_id
    bezug = {"message_id": telegram.naechste_id, "chat": {"id": ANNA}}

    def antwort(worte: str, auf=bezug) -> dict:
        return _nachricht(worte, chat=ANNA, von=ANNA, typ="private", reply_to_message=auf)

    await _update("message", antwort("Etwas anderes", {"message_id": 1}))
    assert (await _post(post_id)).text_public == "Pause am Tauern"
    await _update("message", antwort("/ab in den Süden"))
    post = await _post(post_id)
    assert post.text_public == "/ab in den Süden" and post.text_edited_by_presse is True
    assert "/ab in den Süden" in telegram.gesendet("editMessageCaption")[-1]["caption"]
    [eintrag] = await _protokoll(aktion, post_id)
    assert eintrag.action == tg.AUDIT_TEXT and eintrag.detail["telegram_user_id"] == ANNA
    # Einmal gefragt, einmal geantwortet.
    await _update("message", antwort("Noch einer"))
    assert (await _post(post_id)).text_public == "/ab in den Süden"


@pytest.mark.parametrize("was", ["ausgetragen", "schalter"])
async def test_text_nach_dem_austragen_zaehlt_nicht(aktion, an, telegram, was):
    post_id = await _beitrag(an, aktion)
    karte = await _karte(aktion, telegram)
    await _tippen(karte, "text")
    bezug = {"message_id": telegram.naechste_id, "chat": {"id": ANNA}}
    if was == "schalter":
        await _schalter(an, False)
    else:
        async with AsyncSessionLocal() as db:
            await db.delete(await db.get(PublicTrackerPresse, (an, ANNA)))
            await db.commit()
    await _update("message", _nachricht("Neu", chat=ANNA, von=ANNA, typ="private", reply_to_message=bezug))
    assert (await _post(post_id)).text_public == "Pause am Tauern"


async def test_textantwort_an_den_bot_einer_anderen_organisation(aktion, an, telegram):
    """Im Privatchat zählt jeder Bot seine Nachrichten selbst: Dieselbe Nummer
    beim zweiten Bot meint eine andere Nachricht."""
    post_id = await _beitrag(an, aktion)
    karte = await _karte(aktion, telegram)
    await _tippen(karte, "text")
    nachricht = _nachricht(
        "Neu", chat=ANNA, von=ANNA, typ="private", reply_to_message={"message_id": telegram.naechste_id}
    )
    async with AsyncSessionLocal() as db:
        fremd = PublicTrackerTelegram(organization_id=karte.id, bot_token_enc="x", bot_username="Fremd")
        api = tg.api_fuer(TOKEN)
        await tg.verarbeiten(db, fremd, await api.ich(), api, {"update_id": 1, "message": nachricht})
    assert (await _post(post_id)).text_public == "Pause am Tauern"


# ── Gerät sperren ──────────────────────────────────────────────────────────


async def test_geraet_sperren_mit_rueckfrage(aktion, an, telegram):
    geraet = await _geraet(an, aktion.convoy_id, bekannt=False)
    a = await _beitrag(an, aktion, geraet=geraet, alter=2)
    b = await _beitrag(an, aktion, geraet=geraet, alter=1)
    c = await _beitrag(an, aktion)
    await _abgleich(aktion)
    karte = next(k for k in await _karten(aktion) if k.post_id == a)
    telegram.aufrufe.clear()
    await _tippen(karte, "sperren")
    [d] = telegram.gesendet("editMessageCaption")
    assert d["caption"] == "Dieses Gerät sperren? Es kann dann nichts mehr schicken."
    assert _aktionen(d) == ["sperren!", "doch_nicht"]
    async with AsyncSessionLocal() as db:
        assert (await db.get(PublicTrackerFotoGeraet, geraet)).gesperrt_at is None
    await _tippen(karte, "sperren!")
    async with AsyncSessionLocal() as db:
        assert (await db.get(PublicTrackerFotoGeraet, geraet)).gesperrt_at is not None
    assert [(await _post(i)).status for i in (a, b, c)] == ["abgelehnt", "abgelehnt", "wartet"]
    assert (await _post(b)).reviewed_by_telegram_id == ANNA
    protokoll = await _protokoll(aktion)
    assert sorted((e.action, e.target_id) for e in protokoll) == sorted([
        ("org.aktionsseite.foto_geraet_gesperrt", str(a)),
        (tg.AUDIT_BEITRAG["ablehnen"], str(a)), (tg.AUDIT_BEITRAG["ablehnen"], str(b)),
    ])
    assert all(e.detail["telegram_user_id"] == ANNA for e in protokoll)
    assert "Abgelehnt" in telegram.gesendet("editMessageMedia")[-1]["media"]["caption"]


async def test_kein_geraet_kein_sperren(aktion, an, telegram):
    post_id = await _beitrag(an, aktion, quelle="whatsapp")
    karte = await _karte(aktion, telegram)
    for was in ("sperren", "sperren!"):
        await _tippen(karte, was)
        assert "Gerät" in _quittung(telegram)["text"]
    assert (await _post(post_id)).status == "wartet"


# ── Rückfrage und Gruppe ───────────────────────────────────────────────────


async def test_rueckfrage_ueberlebt_den_abgleich(aktion, an, telegram):
    await _beitrag(an, aktion, bilder=3)
    karte = await _karte(aktion, telegram)
    jetzt = datetime.now(timezone.utc)
    await _tippen(karte, "frei")
    telegram.aufrufe.clear()
    assert await _abgleich(aktion, jetzt + timedelta(seconds=30)) == 0
    assert await _abgleich(aktion, jetzt + timedelta(minutes=9)) == 0 and telegram.aufrufe == []
    assert await _abgleich(aktion, jetzt + timedelta(minutes=11)) == 1
    assert "✅ Freigeben" in _knoepfe(telegram.gesendet("editMessageCaption")[0])


async def test_rueckfrage_kommt_nicht_an_und_bleibt_nicht_stehen(aktion, an, telegram):
    """Ob Telegram sie trotz Zeitüberschreitung zeigt, weiß niemand."""
    await _beitrag(an, aktion, bilder=3)
    karte = await _karte(aktion, telegram)
    telegram.fehler["editMessageCaption"] = (0, "timeout")
    await _tippen(karte, "frei")
    telegram.fehler.clear()
    telegram.aufrufe.clear()
    assert await _abgleich(aktion, datetime.now(timezone.utc) + timedelta(minutes=11)) == 1
    assert "✅ Freigeben" in _knoepfe(telegram.gesendet("editMessageCaption")[0])


@pytest.mark.parametrize("was", ["schalter", "ausgetragen", "abbestellt", "geloescht"])
@pytest.mark.parametrize("alter", [0, 100])
async def test_offene_rueckfrage_haelt_das_entfernen_nicht_auf(aktion, an, telegram, was, alter):
    """Die Frist der Rückfrage ist keine Pause nach einer Störung."""
    post_id = await _beitrag(an, aktion, bilder=3)
    karte = await _karte(aktion, telegram)
    if alter:
        async with AsyncSessionLocal() as db:
            (await db.get(PublicTrackerPresseKarte, karte.id)).created_at -= timedelta(days=alter)
            await db.commit()
    await _tippen(karte, "frei")
    async with AsyncSessionLocal() as db:
        if was == "schalter":
            (await db.get(PublicTracker, an)).presse_karten_privat = False
        elif was == "ausgetragen":
            await db.delete(await db.get(PublicTrackerPresse, (an, ANNA)))
        elif was == "abbestellt":
            (await db.get(PublicTrackerPresse, (an, ANNA))).karten_aus = True
        else:
            await db.execute(delete(PublicTrackerPost).where(PublicTrackerPost.id == post_id))
        await db.commit()
    telegram.aufrufe.clear()
    jetzt = datetime.now(timezone.utc)
    if not alter:
        # Steht das Bild noch, gilt danach wieder die gewöhnliche Pause.
        telegram.fehler["editMessageMedia"] = (400, "Bad Request: canceled")
        telegram.fehler["deleteMessage"] = (400, "Bad Request: message can't be deleted")
        assert await _abgleich(aktion, jetzt) == 1
        [k] = await _karten(aktion)
        assert k.rueckfrage_bis is None and k.faellig_ab > jetzt and k.versuche == 1
        assert await _abgleich(aktion, jetzt + timedelta(seconds=30)) == 0
        telegram.fehler.clear()
        telegram.aufrufe.clear()
        jetzt += timedelta(hours=1)
    assert await _abgleich(aktion, jetzt) == 1
    [d] = telegram.gesendet("editMessageMedia")
    assert not _ist_rot(d["_dateien"]["bild"]) and _knoepfe({"reply_markup": d["reply_markup"]}) == []
    assert await _karten(aktion) == []


async def test_druck_trotz_offener_rueckfrage_raeumt_gleich(aktion, an, telegram):
    await _beitrag(an, aktion, bilder=3)
    karte = await _karte(aktion, telegram)
    await _tippen(karte, "frei")
    await _schalter(an, False)
    await _tippen(karte, "frei!2")
    assert len(telegram.gesendet("editMessageMedia")) == 1 and await _karten(aktion) == []


async def test_im_browser_abgelehnt_waehrend_die_rueckfrage_steht(aktion, an, telegram):
    post_id = await _beitrag(an, aktion, bilder=3)
    karte = await _karte(aktion, telegram)
    await _tippen(karte, "frei")
    await _entscheiden(post_id, "ablehnen")
    assert await _abgleich(aktion, datetime.now(timezone.utc)) == 1
    [d] = telegram.gesendet("editMessageMedia")
    assert not _ist_rot(d["_dateien"]["bild"]) and "Abgelehnt" in d["media"]["caption"]


@pytest.mark.parametrize("was", ["ablehnen", "sperren!", "text"])
async def test_protokoll_scheitert_karte_zieht_trotzdem_nach(aktion, an, telegram, monkeypatch, was):
    """``audit.record`` rollt dann zurück, und alle Objekte sind veraltet."""
    from app.services import audit

    geraet = await _geraet(an, aktion.convoy_id, bekannt=True)
    post_id = await _beitrag(an, aktion, geraet=geraet)
    karte = await _karte(aktion, telegram)

    # Erst die Datenbank lehnt ab: Nur dann gibt es etwas zurückzurollen.
    monkeypatch.setattr(audit, "eintrag", lambda *a, **kw: AuditLog(action=None))
    if was == "text":
        await _tippen(karte, "text")
        bezug = {"message_id": telegram.naechste_id, "chat": {"id": ANNA}}
        await _update("message", _nachricht("Neu", chat=ANNA, von=ANNA, typ="private", reply_to_message=bezug))
        assert "Neu" in telegram.gesendet("editMessageCaption")[-1]["caption"]
    else:
        await _tippen(karte, was)
        assert (await _post(post_id)).status == "abgelehnt"
        assert "Abgelehnt" in telegram.gesendet("editMessageMedia")[-1]["media"]["caption"]


async def test_protokoll_scheitert_gruppenkarte_zieht_trotzdem_nach(aktion, an, telegram, monkeypatch):
    from app.services import audit

    await _verbunden(aktion, an)
    await _update("message", _foto(caption="x"))
    async with AsyncSessionLocal() as db:
        post = (await db.execute(
            select(PublicTrackerPost).where(PublicTrackerPost.tracker_id == an)
        )).scalar_one()
    monkeypatch.setattr(audit, "eintrag", lambda *a, **kw: AuditLog(action=None))
    await _update("callback_query", _gruppen_knopf(post, "ablehnen", von=ANNA))
    assert _quittung(telegram)["text"] == "Abgelehnt."
    assert "Abgelehnt" in telegram.gesendet("editMessageText")[-1]["text"]


async def test_gleiche_nummer_bei_zwei_organisationen(aktion, an, telegram):
    """Zwei Aufforderungen mit derselben Nummer im selben Privatchat: Jeder Bot
    findet seine eigene."""
    post_id = await _beitrag(an, aktion)
    karte = await _karte(aktion, telegram)
    await _tippen(karte, "text")
    tg._eingabe_merken(uuid.uuid4(), ANNA, telegram.naechste_id, uuid.uuid4(), ANNA)
    await _update("message", _nachricht(
        "Neu", chat=ANNA, von=ANNA, typ="private", reply_to_message={"message_id": telegram.naechste_id}
    ))
    assert (await _post(post_id)).text_public == "Neu"


async def test_gruppenknopf_auf_gerade_geloeschtem_beitrag(aktion, an, telegram, monkeypatch):
    await _verbunden(aktion, an)
    await _update("message", _foto(caption="x"))
    async with AsyncSessionLocal() as db:
        post = (await db.execute(
            select(PublicTrackerPost).where(PublicTrackerPost.tracker_id == an)
        )).scalar_one()

    async def _loeschen():
        async with AsyncSessionLocal() as db:
            await db.execute(delete(PublicTrackerPost).where(PublicTrackerPost.id == post.id))
            await asyncio.sleep(0.7)
            await db.commit()

    weg = asyncio.create_task(_loeschen())
    await asyncio.sleep(0.3)
    await _update("callback_query", _gruppen_knopf(post, "frei", von=ANNA))
    await weg
    assert _quittung(telegram)["text"] == "Diesen Beitrag gibt es nicht mehr."


async def test_textkarte_wird_als_text_bearbeitet(aktion, an, telegram):
    post_id = await _beitrag(
        an, aktion, quelle="whatsapp", bilder=0,
        link_url="https://www.instagram.com/p/abc/", link_dienst="instagram",
    )
    karte = await _karte(aktion, telegram)
    await _tippen(karte, "frei")
    assert (await _post(post_id)).status == "freigegeben"
    assert "Freigegeben" in telegram.gesendet("editMessageText")[0]["text"]


async def test_gruppenkarte_unveraendert(aktion, an, telegram):
    await _verbunden(aktion, an)
    await _update("message", _foto(caption="x"))
    async with AsyncSessionLocal() as db:
        post = (await db.execute(
            select(PublicTrackerPost).where(PublicTrackerPost.tracker_id == an)
        )).scalar_one()
    telegram.aufrufe.clear()
    await _update("callback_query", _gruppen_knopf(post, "frei", von=ANNA))
    assert [m for m, _ in telegram.aufrufe] == ["getMe", "answerCallbackQuery", "editMessageText"]
    assert f"Freigegeben von Person{ANNA}" in telegram.gesendet("editMessageText")[0]["text"]
    assert (await _post(post.id)).reviewed_by_telegram_id == ANNA
    [eintrag] = await _protokoll(aktion, post.id)
    assert eintrag.detail == {"von": "wartet", "telegram_user_id": ANNA, "name": f"Person{ANNA}"}
