"""Private Freigabekarte: senden, nachziehen, entfernen.

Zusagen: Ohne Schalter geht kein Bild und kein Text zu Telegram, eine Karte nur
an gestartete Presse **dieser** Seite, nie in eine Gruppe. Jede Entscheidung
wirkt auf alle Karten, gleich wo sie fiel, und was nicht hinaus soll,
verschwindet auch aus dem Chat.
Spec: docs/superpowers/specs/2026-12-26-private-presse-karte-design.md.
"""
import io
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from PIL import Image
from sqlalchemy import delete, event, select, text, update

from app.database import AsyncSessionLocal, engine
from app.models.public_tracker import (
    PublicTracker,
    PublicTrackerFotoGeraet,
    PublicTrackerFotoLink,
    PublicTrackerPhoto,
    PublicTrackerPhotoData,
    PublicTrackerPost,
    PublicTrackerPresse,
    PublicTrackerPresseKarte,
    PublicTrackerTelegram,
    PublicTrackerVideo,
    PublicTrackerWaAbsender,
)
from app.services import aktionsseite_freigabe as freigabe
from app.services import aktionsseite_presse as presse_links
from app.services import aktionsseite_presse_karte as pk
from app.services import aktionsseite_telegram as tg
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    h,
    reset_db_engine,
    seite_anlegen,
)
from tests.test_aktionsseite_telegram import (  # noqa: F401 — Fixtures und Helfer
    GRUPPE,
    TOKEN,
    _nachricht,
    _presse,
    _update,
    _verbunden,
    seite,
    telegram,
)

JETZT = datetime.now(timezone.utc).replace(microsecond=0)
ANNA, BERND = 901, 902
MIT_INHALT = ("sendPhoto", "sendMediaGroup", "editMessageMedia", "editMessageCaption")


def _webp(farbe) -> bytes:
    puffer = io.BytesIO()
    Image.new("RGB", (64, 48), farbe).save(puffer, format="WEBP")
    return puffer.getvalue()


ROT = _webp((220, 20, 20))


def _farbe(jpeg: bytes) -> tuple[int, int, int]:
    bild = Image.open(io.BytesIO(jpeg))
    assert bild.format == "JPEG" and not bild.getexif()
    return bild.convert("RGB").getpixel((5, 5))


def _ist_rot(jpeg: bytes) -> bool:
    r, g, b = _farbe(jpeg)
    return r > 180 and g < 80 and b < 80


async def _schalter(seite_id, an: bool = True) -> None:
    async with AsyncSessionLocal() as db:
        s = await db.get(PublicTracker, seite_id)
        s.presse_karten_privat, s.presse_karten_seit = an, JETZT - timedelta(days=1) if an else None
        await db.commit()


@pytest.fixture
async def an(seite, telegram):
    """Die Seite mit eingeschaltetem Schalter und Anna als Presse."""
    await _schalter(seite)
    await _presse(seite, ANNA)
    telegram.aufrufe.clear()
    return seite


async def _geraet(seite_id, convoy_id, bekannt: bool) -> uuid.UUID:
    async with AsyncSessionLocal() as db:
        link = PublicTrackerFotoLink(
            tracker_id=seite_id, convoy_id=convoy_id, name="Fahrer", token_hash=secrets.token_hex(32),
            expires_at=JETZT + timedelta(days=3),
        )
        db.add(link)
        await db.flush()
        g = PublicTrackerFotoGeraet(
            link_id=link.id, kennung_hash=secrets.token_hex(32), freigegeben_at=JETZT if bekannt else None
        )
        db.add(g)
        await db.commit()
        return g.id


async def _beitrag(
    seite_id, aktion, *, geraet=None, bilder=1, quelle="foto_link", text_="Pause am Tauern",
    alter=0, video=False, **mehr,
) -> uuid.UUID:
    async with AsyncSessionLocal() as db:
        link_id = (await db.get(PublicTrackerFotoGeraet, geraet)).link_id if geraet else None
        p = PublicTrackerPost(
            public_id=secrets.token_urlsafe(16), tracker_id=seite_id, convoy_id=aktion.convoy_id,
            quelle=quelle, text_raw=text_, text_public=text_, foto_geraet_id=geraet, foto_link_id=link_id,
            **{"taken_at": JETZT, "created_at": JETZT - timedelta(minutes=alter), "status": "wartet", "ort_quelle": "gps" if quelle == "foto_link" else None,
               "ohne_telegram": False, **mehr},
        )
        db.add(p)
        await db.flush()
        for i in range(bilder):
            f = PublicTrackerPhoto(
                post_id=p.id, position=i, public_id=secrets.token_urlsafe(16), width=64, height=48
            )
            db.add(f)
            await db.flush()
            db.add(PublicTrackerPhotoData(photo_id=f.id, gross=ROT, klein=ROT))
        if video:
            db.add(PublicTrackerVideo(
                post_id=p.id, public_id=secrets.token_urlsafe(16), width=720, height=1280,
                seconds=42.4, sound=True, bytes=1000,
            ))
        await db.commit()
        return p.id


async def _abgleich(aktion, jetzt=JETZT, **kw) -> int:
    async with AsyncSessionLocal() as db:
        return await pk.abgleichen(db, tg.api_fuer(TOKEN), aktion.org_id, jetzt, **kw)


async def _entscheiden(post_id, aktion_: str) -> None:
    """Wie Browser und Org-Admin: über die eine Stelle für Übergänge."""
    async with AsyncSessionLocal() as db:
        post = await db.get(PublicTrackerPost, post_id)
        s = await db.get(PublicTracker, post.tracker_id)
        freigabe.aendern(
            post, s, aktion=aktion_, text_public=freigabe.LEER, not_before=freigabe.LEER,
            wer=freigabe.Pruefer(), jetzt=JETZT,
        )
        await db.commit()


async def _karten(aktion) -> list[PublicTrackerPresseKarte]:
    async with AsyncSessionLocal() as db:
        return list((await db.execute(
            select(PublicTrackerPresseKarte)
            .where(PublicTrackerPresseKarte.organization_id == aktion.org_id)
            .order_by(PublicTrackerPresseKarte.created_at)
        )).scalars())


async def _karte_setzen(karten_id, **werte) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(PublicTrackerPresseKarte).where(PublicTrackerPresseKarte.id == karten_id).values(**werte)
        )
        await db.commit()


async def _eintraege(seite_id) -> list[PublicTrackerPresse]:
    async with AsyncSessionLocal() as db:
        return list((await db.execute(
            select(PublicTrackerPresse).where(PublicTrackerPresse.tracker_id == seite_id)
        )).scalars())


def _knoepfe(d: dict) -> list[str]:
    return [k["text"] for reihe in (d.get("reply_markup") or {}).get("inline_keyboard", []) for k in reihe]


# ── Wer eine Karte bekommt ─────────────────────────────────────────────────


async def test_schalter_aus_kein_aufruf(aktion, seite, telegram):
    await _presse(seite, ANNA)
    await _beitrag(seite, aktion)
    telegram.aufrufe.clear()
    assert await _abgleich(aktion) == 0
    assert telegram.aufrufe == []


async def test_nur_gestartete_presse_dieser_seite(aktion, an, client, telegram):
    andere = uuid.UUID((await seite_anlegen(client, aktion))["id"])
    await _schalter(andere)
    await _presse(andere, BERND)
    await _presse(an, 903)
    await _presse(an, 904)
    async with AsyncSessionLocal() as db:
        (await db.get(PublicTrackerPresse, (an, 903))).privat_seit = None
        (await db.get(PublicTrackerPresse, (an, 904))).karten_aus = True
        await db.commit()
    await _beitrag(an, aktion)
    telegram.aufrufe.clear()
    assert await _abgleich(aktion) == 1
    [karte] = telegram.gesendet("sendPhoto")
    assert karte["chat_id"] == ANNA and karte["protect_content"] is True
    assert _ist_rot(karte["_dateien"]["photo"])
    # Kein zweites Mal, und ohne Änderung kein weiterer Aufruf.
    assert await _abgleich(aktion) == 0
    assert len(telegram.aufrufe) == 1


async def test_nie_in_die_gruppe(aktion, an, telegram):
    await _verbunden(aktion, an)
    # Beiträge aus Telegram behalten ihre Karte in der Gruppe und bekommen keine private.
    await _beitrag(an, aktion, quelle="telegram", chat_id=GRUPPE, message_id=1)
    telegram.aufrufe.clear()
    assert await _abgleich(aktion) == 0
    await _beitrag(an, aktion)
    await _beitrag(an, aktion, quelle="whatsapp")
    await _abgleich(aktion)
    assert len(telegram.gesendet("sendPhoto")) == 2
    assert {d["chat_id"] for _, d in telegram.aufrufe} == {ANNA}


async def test_beitrag_von_vor_dem_einschalten_bekommt_keine_karte(aktion, an, telegram):
    """Wer vorher hochgeladen hat, hat den Hinweis auf Telegram nie gesehen."""
    for i in range(12):
        await _beitrag(an, aktion, text_=f"alt {i}", alter=25 * 60 + i)
    await _beitrag(an, aktion, text_="neu")
    telegram.aufrufe.clear()
    assert await _abgleich(aktion) == 1
    [d] = telegram.gesendet("sendPhoto")
    # Auch weder gezählt noch einen Platz belegt.
    assert "neu" in d["caption"] and "weitere" not in d["caption"]


async def test_ohne_angabe_keine_karte(aktion, an, telegram):
    """Ein älteres Backend (nach einem Rollback) kennt die Spalte nicht und hat
    niemandem etwas von Telegram gesagt."""
    async with AsyncSessionLocal() as db:
        await db.execute(text(
            "INSERT INTO public_tracker_posts"
            " (id, public_id, tracker_id, convoy_id, quelle, taken_at, status, ort_quelle)"
            " VALUES (gen_random_uuid(), 'alt', :t, :c, 'foto_link', now(), 'wartet', 'gps')"
        ), {"t": an, "c": aktion.convoy_id})
        await db.commit()
    assert PublicTrackerPost.__table__.c.ohne_telegram.default.arg is True
    assert await _abgleich(aktion, datetime.now(timezone.utc)) == 0 and telegram.aufrufe == []


async def test_ohne_telegram_heisst_keine_karte(aktion, an, telegram):
    for i in range(12):
        await _beitrag(an, aktion, text_=f"ohne {i}", alter=20 - i, ohne_telegram=True)
    await _beitrag(an, aktion, text_="mit")
    telegram.aufrufe.clear()
    assert await _abgleich(aktion) == 1
    [d] = telegram.gesendet("sendPhoto")
    assert "mit" in d["caption"] and "weitere" not in d["caption"]


async def test_alte_karte_belegt_keinen_platz(aktion, an, telegram):
    """Aus- und eingeschaltet, bevor der Bot die Karten zurücknehmen konnte."""
    for i in range(10):
        await _beitrag(an, aktion, alter=60 + i)
    await _abgleich(aktion)
    async with AsyncSessionLocal() as db:
        (await db.get(PublicTracker, an)).presse_karten_seit = JETZT - timedelta(minutes=30)
        await db.commit()
    await _beitrag(an, aktion, text_="danach")
    telegram.aufrufe.clear()
    assert await _abgleich(aktion) == 1
    assert "danach" in telegram.gesendet("sendPhoto")[0]["caption"]


async def test_aus_und_wieder_an_holt_nichts_zurueck(aktion, seite, client, telegram):
    await _presse(seite, ANNA)
    weg = f"/api/org/aktionsseiten/{seite}"
    [zeile] = [z for z in (await client.get(
        "/api/org/aktionsseiten", headers=h(aktion.admin))).json() if z["id"] == str(seite)]
    assert "presse_karten_seit" not in zeile

    async def _stellen(an_: bool) -> datetime | None:
        daten = {
            "title": zeile["title"], "delay_minutes": zeile["delay_minutes"], "presse_karten_privat": an_,
            "convoys": [{"convoy_id": c["convoy_id"], "display_name": c["display_name"]}
                        for c in zeile["convoys"]],
        }
        r = await client.put(weg, json=daten, headers=h(aktion.admin))
        assert r.status_code == 200, r.text
        assert "presse_karten_seit" not in r.json()
        async with AsyncSessionLocal() as db:
            return (await db.get(PublicTracker, seite)).presse_karten_seit

    async def _hochladen(text_: str) -> None:
        await _beitrag(seite, aktion, text_=text_, created_at=datetime.now(timezone.utc))

    seit = await _stellen(True)
    assert seit is not None and await _stellen(True) == seit
    await _hochladen("erster")
    assert await _stellen(False) is None
    await _hochladen("dazwischen")
    assert await _stellen(True) > seit
    await _hochladen("danach")
    telegram.aufrufe.clear()
    await _abgleich(aktion, datetime.now(timezone.utc))
    [d] = telegram.gesendet("sendPhoto")
    assert "danach" in d["caption"]


async def test_schon_beim_anlegen_eingeschaltet(aktion, client):
    s = await seite_anlegen(client, aktion, presse_karten_privat=True)
    async with AsyncSessionLocal() as db:
        assert (await db.get(PublicTracker, uuid.UUID(s["id"]))).presse_karten_seit is not None


async def test_abgelaufene_seite_bekommt_keine_neuen_karten(aktion, an, telegram):
    await _beitrag(an, aktion)
    async with AsyncSessionLocal() as db:
        (await db.get(PublicTracker, an)).valid_until = JETZT - timedelta(hours=1)
        await db.commit()
    assert await _abgleich(aktion) == 0 and telegram.aufrufe == []


# ── Inhalt ─────────────────────────────────────────────────────────────────


async def test_karte_nennt_was_die_presse_braucht(aktion, an, telegram):
    geraet = await _geraet(an, aktion.convoy_id, bekannt=False)
    post_id = await _beitrag(an, aktion, geraet=geraet, bilder=4, sender_name="Jonas")
    await _abgleich(aktion)
    [d] = telegram.gesendet("sendPhoto")
    zeit = JETZT.astimezone(tg.ZEITZONE).strftime("%d.%m., %H:%M Uhr")
    assert d["caption"] == (
        "Konvoi Bosnien · Foto-Link · neues Gerät · von Jonas\n"
        f"{zeit} · Ort aus GPS\n„Pause am Tauern“\n1 von 4 Fotos\n\n⏳ Wartet auf Presse"
    )
    assert _knoepfe(d) == ["🖼 Alle 4 zeigen", "✅ Freigeben", "❌ Ablehnen", "✏️ Text", "🚫 Gerät sperren"]
    [karte] = await _karten(aktion)
    daten = [k["callback_data"] for r in d["reply_markup"]["inline_keyboard"] for k in r]
    assert [pk.callback_lesen(x) for x in daten] == [
        (karte.id, a) for a in ("alle", "frei", "ablehnen", "text", "sperren")
    ]
    assert all(len(x.encode()) <= 64 and tg.callback_lesen(x) is None for x in daten)
    assert karte.post_id == post_id and karte.message_id == telegram.naechste_id
    assert pk.callback_lesen(tg.callback(post_id, "frei")) is None
    assert pk.callback_lesen("k:unsinn:frei") is None and pk.callback_lesen(None) is None


async def test_neues_geraet_verdeckt_bekanntes_offen(aktion, an, telegram):
    neu = await _geraet(an, aktion.convoy_id, bekannt=False)
    alt = await _geraet(an, aktion.convoy_id, bekannt=True)
    erster = await _beitrag(an, aktion, geraet=neu, alter=4)
    await _beitrag(an, aktion, geraet=alt, alter=3)
    await _beitrag(an, aktion, alter=2)  # Gerät inzwischen unbekannt: wie neu
    await _beitrag(an, aktion, geraet=neu, alter=1)
    await _abgleich(aktion)
    karten = telegram.gesendet("sendPhoto")
    assert [d.get("has_spoiler", False) for d in karten] == [True, False, True, True]
    assert ["neues Gerät" in d["caption"] for d in karten] == [True, False, True, True]
    # Einmal freigegeben, ist das Gerät bekannt: Auch der andere wartende wird offen.
    telegram.aufrufe.clear()
    await _entscheiden(erster, "frei")
    await _abgleich(aktion)
    medien = telegram.gesendet("editMessageMedia")
    assert [d["media"]["has_spoiler"] for d in medien] == [False, False]
    assert all("neues Gerät" not in d["media"]["caption"] for d in medien)


async def test_neuer_whatsapp_absender_verdeckt(aktion, an, telegram):
    async with AsyncSessionLocal() as db:
        absender = [
            PublicTrackerWaAbsender(
                organization_id=aktion.org_id, tracker_id=an, convoy_id=aktion.convoy_id,
                wa_hash=secrets.token_hex(32), wa_enc="x",
            ) for _ in range(2)
        ]
        db.add_all(absender)
        await db.commit()
        neu, bekannt = (a.id for a in absender)
    await _beitrag(an, aktion, quelle="whatsapp", sender_wa_id=bekannt, status="freigegeben", reviewed_at=JETZT)
    await _beitrag(an, aktion, quelle="whatsapp", sender_wa_id=neu, status="abgelehnt", reviewed_at=JETZT)
    await _beitrag(an, aktion, quelle="whatsapp", sender_wa_id=neu, alter=2)
    await _beitrag(an, aktion, quelle="whatsapp", sender_wa_id=bekannt, alter=1)
    await _abgleich(aktion)
    a, b = telegram.gesendet("sendPhoto")
    assert a["has_spoiler"] is True and "WhatsApp · neuer Absender" in a["caption"]
    assert "has_spoiler" not in b and "neuer Absender" not in b["caption"]
    assert "🚫 Gerät sperren" not in _knoepfe(a)


async def test_bekannter_absender_gilt_auf_allen_seiten(aktion, an, client, telegram):
    """Sonst kippte die Karte, je nachdem, von welchen Seiten ein Durchgang
    gerade Beiträge anfasst."""
    andere = uuid.UUID((await seite_anlegen(client, aktion))["id"])
    async with AsyncSessionLocal() as db:
        wa = PublicTrackerWaAbsender(
            organization_id=aktion.org_id, tracker_id=andere, convoy_id=aktion.convoy_id,
            wa_hash=secrets.token_hex(32), wa_enc="x",
        )
        db.add(wa)
        await db.commit()
        wa_id = wa.id
    await _beitrag(
        andere, aktion, quelle="whatsapp", sender_wa_id=wa_id, status="freigegeben", reviewed_at=JETZT
    )
    await _beitrag(an, aktion, quelle="whatsapp", sender_wa_id=wa_id)
    telegram.aufrufe.clear()
    await _abgleich(aktion)
    [d] = telegram.gesendet("sendPhoto")
    assert not d.get("has_spoiler")


async def test_langer_text_wird_gekuerzt(aktion, an, telegram):
    # Telegram zählt UTF-16: Ein Emoji sind zwei Zeichen.
    await _beitrag(an, aktion, text_="😀" * 500, sender_name="N" * 255, bilder=3)
    await _abgleich(aktion)
    [d] = telegram.gesendet("sendPhoto")
    assert len(d["caption"].encode("utf-16-le")) // 2 <= pk.TEXT_MAX
    assert "😀…“" in d["caption"]
    assert "1 von 3 Fotos" in d["caption"] and "⏳ Wartet auf Presse" in d["caption"]


async def test_link_ohne_bild_und_video_mit_standbild(aktion, an, telegram):
    link = await _beitrag(
        an, aktion, quelle="whatsapp", bilder=0, alter=2,
        link_url="https://www.instagram.com/p/abc/", link_dienst="instagram",
    )
    await _beitrag(an, aktion, video=True, alter=1)
    await _abgleich(aktion)
    [text_] = telegram.gesendet("sendMessage")
    assert "Instagram" in text_["text"] and "https://www.instagram.com/p/abc/" in text_["text"]
    assert "✅ Freigeben" in _knoepfe(text_)
    [film] = telegram.gesendet("sendPhoto")
    assert "0:42" in film["caption"] and "mit Ton" in film["caption"]
    assert _knoepfe(film)[0] == "▶️ Video zeigen"
    # Eine Karte ohne Bild wird als Text bearbeitet.
    await _entscheiden(link, "ablehnen")
    telegram.aufrufe.clear()
    await _abgleich(aktion)
    assert [m for m, _ in telegram.aufrufe] == ["editMessageText"]
    assert "Abgelehnt" in telegram.aufrufe[0][1]["text"]


async def test_abgelehntes_bild_kommt_als_text_mit_hinweis(aktion, an, telegram):
    telegram.fehler["sendPhoto"] = (400, "Bad Request: PHOTO_INVALID_DIMENSIONS")
    await _beitrag(an, aktion)
    await _abgleich(aktion)
    [d] = telegram.gesendet("sendMessage")
    assert "im Browser" in d["text"]
    telegram.aufrufe.clear()
    assert await _abgleich(aktion) == 0 and telegram.aufrufe == []


async def test_album_ab_zwei_bildern_eines_als_foto(telegram):
    api = tg.api_fuer(TOKEN)
    assert await api.album_senden(ANNA, [b"a"], verdeckt=True) == [telegram.naechste_id]
    [d] = telegram.gesendet("sendPhoto")
    assert d["has_spoiler"] is True and "reply_markup" not in d
    nummern = await api.album_senden(ANNA, [b"a", b"b"], verdeckt=True)
    assert nummern == [telegram.naechste_id - 1, telegram.naechste_id]
    [d] = telegram.gesendet("sendMediaGroup")
    assert d["protect_content"] is True and [m["has_spoiler"] for m in d["media"]] == [True, True]
    assert {m["media"].removeprefix("attach://"): d["_dateien"][m["media"][9:]] for m in d["media"]} == {
        "bild0": b"a", "bild1": b"b",
    }


async def test_kaputtes_bild_haelt_die_anderen_nicht_auf(aktion, an, telegram):
    post_id = await _beitrag(an, aktion, alter=2)
    await _beitrag(an, aktion, alter=1)
    async with AsyncSessionLocal() as db:
        [foto] = (await db.execute(
            select(PublicTrackerPhoto).where(PublicTrackerPhoto.post_id == post_id)
        )).scalars()
        (await db.get(PublicTrackerPhotoData, foto.id)).gross = b"kein bild"
        await db.commit()
    assert await _abgleich(aktion) == 2
    assert "im Browser" in telegram.gesendet("sendMessage")[0]["text"]
    assert len(telegram.gesendet("sendPhoto")) == 1


async def test_keine_koordinate_und_keine_kennung(aktion, an, telegram):
    geraet = await _geraet(an, aktion.convoy_id, bekannt=False)
    post_id = await _beitrag(an, aktion, geraet=geraet, upload_id=uuid.uuid4())
    await _abgleich(aktion)
    [d] = telegram.gesendet("sendPhoto")
    async with AsyncSessionLocal() as db:
        post = await db.get(PublicTrackerPost, post_id)
        g = await db.get(PublicTrackerFotoGeraet, geraet)
    assert set(d) - {"multipart"} == {
        "_dateien", "chat_id", "caption", "reply_markup", "has_spoiler", "protect_content",
    }
    inhalt = json.dumps({k: v for k, v in d.items() if k not in ("multipart", "_dateien")})
    for geheim in (post_id, post.public_id, post.upload_id, geraet, g.kennung_hash, g.link_id):
        assert str(geheim) not in inhalt
        assert getattr(geheim, "hex", str(geheim)) not in inhalt
    _farbe(d["_dateien"]["photo"])  # prüft: neu kodiert, ohne EXIF


async def test_name_nur_wenn_die_seite_ihn_zeigt(aktion, an, telegram):
    async with AsyncSessionLocal() as db:
        (await db.get(PublicTracker, an)).show_sender = False
        await db.commit()
    await _beitrag(an, aktion, sender_name="Jonas")
    await _abgleich(aktion)
    assert "Jonas" not in telegram.gesendet("sendPhoto")[0]["caption"]


# ── Nachziehen ─────────────────────────────────────────────────────────────


async def test_freigabe_im_browser_aendert_alle_karten(aktion, an, client, telegram):
    await _presse(an, BERND)
    geraet = await _geraet(an, aktion.convoy_id, bekannt=True)
    post_id = await _beitrag(an, aktion, geraet=geraet)
    await _abgleich(aktion)
    telegram.aufrufe.clear()
    r = await client.put(
        f"/api/org/aktionsseiten/{an}/beitraege/{post_id}", json={"aktion": "frei"}, headers=h(aktion.admin)
    )
    assert r.status_code == 200, r.text
    telegram.aufrufe.clear()
    await _abgleich(aktion)
    karten = telegram.gesendet("editMessageCaption")
    assert {d["chat_id"] for d in karten} == {ANNA, BERND} and len(telegram.aufrufe) == 2
    for d in karten:
        assert "✅ Freigegeben von ConvoyPlan" in d["caption"] and "erscheint frühestens" in d["caption"]
        assert _knoepfe(d) == ["✏️ Text", "↩️ Zurückziehen"]
    assert await _abgleich(aktion) == 0
    # Was danach am Beitrag geschieht, zieht auch bei entschiedenen noch nach.
    async with AsyncSessionLocal() as db:
        (await db.get(PublicTrackerPost, post_id)).public_since = JETZT
        await db.commit()
    telegram.aufrufe.clear()
    await _abgleich(aktion)
    assert ["Öffentlich seit" in d["caption"] for d in telegram.gesendet("editMessageCaption")] == [True, True]


async def test_ablehnung_ersetzt_das_bild_und_raeumt_das_album(aktion, an, telegram):
    post_id = await _beitrag(an, aktion, bilder=3)
    await _abgleich(aktion)
    [karte] = await _karten(aktion)
    await _karte_setzen(karte.id, weitere_ids=[71, 72])
    await _entscheiden(post_id, "ablehnen")
    # 72 ist älter als 48 Stunden: löschen geht nicht, ersetzen schon.
    telegram.fehler["deleteMessage"] = (400, "Bad Request: message can't be deleted for everyone")
    telegram.aufrufe.clear()
    await _abgleich(aktion)
    medien = telegram.gesendet("editMessageMedia")
    assert [d["message_id"] for d in medien] == [karte.message_id, 71, 72]
    assert not any(_ist_rot(d["_dateien"]["bild"]) for d in medien)
    assert "❌ Abgelehnt" in medien[0]["media"]["caption"]
    assert _knoepfe(medien[0]) == ["✅ Doch freigeben"]
    [karte] = await _karten(aktion)
    assert karte.weitere_ids == [] and karte.bild == "neutral"
    assert await _abgleich(aktion) == 0


async def test_wieder_freigegeben_zeigt_das_bild(aktion, an, telegram):
    post_id = await _beitrag(an, aktion)
    await _abgleich(aktion)
    for aktion_ in ("ablehnen", "frei", "zurueck"):
        telegram.aufrufe.clear()
        await _entscheiden(post_id, aktion_)
        await _abgleich(aktion)
        [d] = telegram.gesendet("editMessageMedia")
        assert _ist_rot(d["_dateien"]["bild"]) is (aktion_ == "frei"), aktion_
        assert d["media"]["has_spoiler"] is False


async def test_wieder_zeigen_scheitert_text_stimmt_trotzdem(aktion, an, telegram):
    post_id = await _beitrag(an, aktion)
    await _abgleich(aktion)
    await _entscheiden(post_id, "ablehnen")
    await _abgleich(aktion)
    await _entscheiden(post_id, "frei")
    telegram.fehler["editMessageMedia"] = (400, "Bad Request: failed to get HTTP URL content")
    telegram.aufrufe.clear()
    await _abgleich(aktion)
    [d] = telegram.gesendet("editMessageCaption")
    assert "Freigegeben" in d["caption"] and _knoepfe(d)
    [k] = await _karten(aktion)
    assert k.bild == "neutral"
    telegram.aufrufe.clear()
    await _abgleich(aktion)
    assert telegram.aufrufe == []


async def test_unveraendert_ist_kein_fehler(aktion, an, telegram):
    post_id = await _beitrag(an, aktion)
    await _abgleich(aktion)
    await _entscheiden(post_id, "ablehnen")
    telegram.fehler["editMessageMedia"] = (400, "Bad Request: message is not modified")
    await _abgleich(aktion)
    assert telegram.gesendet("deleteMessage") == []
    [k] = await _karten(aktion)
    assert k.bild == "neutral"


@pytest.mark.parametrize("beitrag_weg", [False, True])
async def test_bild_bleibt_stehen_wird_gemeldet_und_begrenzt_wiederholt(
    aktion, an, telegram, caplog, beitrag_weg
):
    post_id = await _beitrag(an, aktion)
    await _abgleich(aktion)
    if beitrag_weg:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(PublicTrackerPost).where(PublicTrackerPost.id == post_id))
            await db.commit()
    else:
        await _entscheiden(post_id, "ablehnen")
    telegram.fehler["editMessageMedia"] = (400, "Bad Request: message can't be edited")
    telegram.fehler["deleteMessage"] = (400, "Bad Request: message can't be deleted")
    telegram.aufrufe.clear()
    await _abgleich(aktion)
    [k] = await _karten(aktion)
    assert k.bild in ("offen", "verdeckt")
    warnungen = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    # Ohne die Karten-ID: Eine zufällige UUID enthält manchmal zufällig die Chat-Nummer.
    [warnung] = [w.replace(str(k.id), "") for w in warnungen]
    assert "Tauern" not in warnung and str(ANNA) not in warnung
    await _abgleich(aktion)
    assert len(telegram.gesendet("editMessageMedia")) == 1  # erst nach der Pause
    for h_ in range(1, 48):
        await _abgleich(aktion, JETZT + timedelta(hours=h_))
    assert len(telegram.gesendet("editMessageMedia")) == pk.ENTFERNEN_VERSUCHE
    assert len(await _karten(aktion)) == (0 if beitrag_weg else 1)


async def test_bild_geht_beim_zweiten_versuch(aktion, an, telegram):
    post_id = await _beitrag(an, aktion)
    await _abgleich(aktion)
    await _entscheiden(post_id, "ablehnen")
    telegram.fehler["editMessageMedia"] = (400, "Bad Request: message can't be edited")
    telegram.fehler["deleteMessage"] = (400, "Bad Request: message can't be deleted")
    await _abgleich(aktion)
    telegram.fehler.clear()
    telegram.aufrufe.clear()
    await _abgleich(aktion, JETZT + timedelta(hours=2))
    [d] = telegram.gesendet("editMessageMedia")
    assert not _ist_rot(d["_dateien"]["bild"]) and "Abgelehnt" in d["media"]["caption"]
    [k] = await _karten(aktion)
    assert (k.bild, k.versuche, k.faellig_ab) == ("neutral", 0, None)


async def test_album_nach_der_ablehnung_wird_geraeumt(aktion, an, telegram):
    """Abgelehnt, während „Alle zeigen“ noch hochlädt: Die Karte steht schon auf
    dem Stand, das Album kommt erst danach."""
    post_id = await _beitrag(an, aktion, bilder=3)
    await _abgleich(aktion)
    await _entscheiden(post_id, "ablehnen")
    await _abgleich(aktion)
    [k] = await _karten(aktion)
    async with AsyncSessionLocal() as db:
        assert await pk.album_merken(db, k.id, [7001]) is True
        assert await pk.album_merken(db, k.id, [7002]) is True
        assert await pk.album_merken(db, uuid.uuid4(), [7003]) is False
    telegram.aufrufe.clear()
    await _abgleich(aktion, datetime.now(timezone.utc))
    assert [(m, d["message_id"]) for m, d in telegram.aufrufe] == [("deleteMessage", 7001), ("deleteMessage", 7002)]
    [k] = await _karten(aktion)
    assert (k.weitere_ids, k.faellig_ab) == ([], None)


async def test_album_bei_wartendem_beitrag_bleibt(aktion, an, telegram):
    await _beitrag(an, aktion, bilder=3)
    await _abgleich(aktion)
    [k] = await _karten(aktion)
    async with AsyncSessionLocal() as db:
        await pk.album_merken(db, k.id, [7001])
    telegram.aufrufe.clear()
    await _abgleich(aktion, datetime.now(timezone.utc))
    assert telegram.aufrufe == []
    [k] = await _karten(aktion)
    assert k.weitere_ids == [7001]


async def test_karte_nennt_den_presse_link_als_pruefer(aktion, an, telegram):
    post_id = await _beitrag(an, aktion)
    await _abgleich(aktion)
    async with AsyncSessionLocal() as db:
        link, _ = await presse_links.anlegen(
            db, await db.get(PublicTracker, an), name="Redaktion", expires_at=None, emails=[], von=None,
            jetzt=JETZT,
        )
        await db.flush()
        post = await db.get(PublicTrackerPost, post_id)
        post.status, post.reviewed_by_presse_link_id = "abgelehnt", link.id
        await db.commit()
    await _abgleich(aktion)
    [d] = telegram.gesendet("editMessageMedia")
    assert "❌ Abgelehnt von Redaktion (Presse-Link)" in d["media"]["caption"]


async def test_gleiche_sitzung_sieht_aenderungen_anderer(aktion, an, telegram):
    """In der Bot-Schleife ist die Sitzung älter als der Stand."""
    geraet = await _geraet(an, aktion.convoy_id, bekannt=False)
    post_id = await _beitrag(an, aktion, geraet=geraet)
    async with AsyncSessionLocal() as db:
        post = await db.get(PublicTrackerPost, post_id)  # hält Beitrag und Gerät in der Sitzung
        api = tg.api_fuer(TOKEN)
        await pk.abgleichen(db, api, aktion.org_id, JETZT)
        async with AsyncSessionLocal() as andere:
            (await andere.get(PublicTrackerFotoGeraet, geraet)).freigegeben_at = JETZT
            await andere.commit()
        assert await pk.abgleichen(db, api, aktion.org_id, JETZT) == 1
        assert post.foto_geraet.freigegeben_at == JETZT
    assert telegram.gesendet("editMessageMedia")[0]["media"]["has_spoiler"] is False


async def test_eine_rueckfrage_bleibt_stehen_bis_sie_ablaeuft(aktion, an, telegram):
    await _beitrag(an, aktion, alter=5)
    post_id = await _beitrag(an, aktion)
    await _abgleich(aktion)
    karte = (await _karten(aktion))[-1]
    telegram.aufrufe.clear()
    await _karte_setzen(karte.id, rueckfrage_bis=JETZT + timedelta(minutes=10))
    assert await _abgleich(aktion, JETZT + timedelta(minutes=9)) == 0
    assert await _abgleich(aktion, JETZT + timedelta(minutes=11)) == 1
    [d] = telegram.gesendet("editMessageCaption")
    assert d["message_id"] == karte.message_id and "✅ Freigeben" in _knoepfe(d)
    # Entscheidet jemand anderes, ist die Frage hinfällig.
    await _karte_setzen(karte.id, rueckfrage_bis=JETZT + timedelta(minutes=30))
    await _entscheiden(post_id, "ablehnen")
    assert await _abgleich(aktion, JETZT + timedelta(minutes=12)) == 1
    assert (await _karten(aktion))[-1].rueckfrage_bis is None


async def test_nur_eine_karte_nachziehen(aktion, an, telegram):
    """Nach einem Knopfdruck zieht der Bot genau diese Karte gleich nach."""
    a, b = await _beitrag(an, aktion, alter=2), await _beitrag(an, aktion, alter=1)
    await _abgleich(aktion)
    await _entscheiden(a, "frei")
    await _entscheiden(b, "frei")
    await _beitrag(an, aktion)
    karte = next(k for k in await _karten(aktion) if k.post_id == b)
    telegram.aufrufe.clear()
    assert await _abgleich(aktion, nur=karte.id) == 1
    assert [d["message_id"] for _, d in telegram.aufrufe] == [karte.message_id]


async def test_geloeschte_nachricht_bekommt_keine_zweite_karte(aktion, an, telegram):
    post_id = await _beitrag(an, aktion)
    await _abgleich(aktion)
    await _entscheiden(post_id, "frei")
    telegram.fehler["editMessageCaption"] = telegram.fehler["editMessageMedia"] = (
        400, "Bad Request: message to edit not found",
    )
    await _abgleich(aktion)
    telegram.aufrufe.clear()
    assert await _abgleich(aktion) == 0 and telegram.aufrufe == []
    assert len(await _karten(aktion)) == 1


# ── Menge und Ton ──────────────────────────────────────────────────────────


async def test_elf_beitraege_zehn_karten_und_eine_zeile(aktion, an, telegram):
    ids = [await _beitrag(an, aktion, alter=20 - i, text_=f"Nr {i}.") for i in range(12)]
    await _abgleich(aktion)
    karten = telegram.gesendet("sendPhoto")
    assert [f"Nr {i}." in d["caption"] for i, d in enumerate(karten)] == [True] * pk.KARTEN_OFFEN
    assert ["warten im Browser" in d["caption"] for d in karten] == [False] * 9 + [True]
    assert "… und 2 weitere warten im Browser." in karten[-1]["caption"]
    telegram.aufrufe.clear()
    await _entscheiden(ids[11], "ablehnen")
    assert await _abgleich(aktion) == 1
    [d] = telegram.gesendet("editMessageCaption")
    assert "… und 1 weiterer wartet im Browser." in d["caption"]


async def test_erledigt_rueckt_nach(aktion, an, telegram):
    ids = [await _beitrag(an, aktion, alter=20 - i, text_=f"Nr {i}.") for i in range(12)]
    await _abgleich(aktion)
    telegram.aufrufe.clear()
    await _entscheiden(ids[3], "ablehnen")
    await _abgleich(aktion)
    [neu] = telegram.gesendet("sendPhoto")
    assert "Nr 10." in neu["caption"] and "… und 1 weiterer" in neu["caption"]
    # Die bisher jüngste trägt die Zeile nicht mehr.
    [alt] = telegram.gesendet("editMessageCaption")
    assert "Nr 9." in alt["caption"] and "im Browser" not in alt["caption"]
    assert await _abgleich(aktion) == 0


async def test_zweite_karte_kommt_stumm(aktion, an, telegram):
    await _presse(an, BERND)
    await _beitrag(an, aktion, alter=2)
    await _beitrag(an, aktion, alter=1)
    telegram.aufrufe.clear()
    await _abgleich(aktion)
    stumm = {ANNA: [], BERND: []}
    for d in telegram.gesendet("sendPhoto"):
        stumm[d["chat_id"]].append(d.get("disable_notification", False))
    assert stumm == {ANNA: [False, True], BERND: [False, True]}
    telegram.aufrufe.clear()
    await _beitrag(an, aktion)
    await _abgleich(aktion, JETZT + timedelta(minutes=16))
    assert ["disable_notification" in d for d in telegram.gesendet("sendPhoto")] == [False, False]


async def test_ohne_aenderung_billig(aktion, an, telegram):
    """Alle 25 Sekunden: keine Bilddaten, gleich viele Abfragen bei mehr Beiträgen."""
    async def _zaehlen() -> int:
        befehle: list[str] = []

        def _merken(conn, cursor, statement, *_):
            befehle.append(statement)

        event.listen(engine.sync_engine, "before_cursor_execute", _merken)
        try:
            assert await _abgleich(aktion) == 0
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", _merken)
        assert not any("public_tracker_photo_data" in b for b in befehle)
        return len(befehle)

    ids = [await _beitrag(an, aktion, alter=9)]
    await _abgleich(aktion)
    wenige = await _zaehlen()
    for i in range(8):
        ids.append(await _beitrag(an, aktion, alter=i))
    await _abgleich(aktion)
    for i in ids[:4]:
        await _entscheiden(i, "frei")
    await _abgleich(aktion)
    assert await _zaehlen() <= wenige
    await _schalter(an, False)
    async with AsyncSessionLocal() as db:
        await db.execute(delete(PublicTrackerPresseKarte))
        await db.commit()
    assert await _zaehlen() <= 2


# ── Fehler ─────────────────────────────────────────────────────────────────


async def test_403_haelt_niemanden_auf(aktion, an, telegram):
    await _presse(an, BERND)
    await _beitrag(an, aktion, alter=1)
    await _beitrag(an, aktion)
    telegram.fehler_chat[ANNA] = (403, "Forbidden: bot was blocked by the user")
    telegram.aufrufe.clear()
    await _abgleich(aktion)
    assert [d["chat_id"] for d in telegram.gesendet("sendPhoto")] == [ANNA, BERND, BERND]
    async with AsyncSessionLocal() as db:
        assert (await db.get(PublicTrackerPresse, (an, ANNA))).privat_seit is None
        assert (await db.get(PublicTrackerPresse, (an, BERND))).privat_seit is not None
    telegram.aufrufe.clear()
    assert await _abgleich(aktion) == 0 and telegram.aufrufe == []


async def test_stoerung_bei_einer_person_haelt_niemanden_auf(aktion, an, telegram):
    await _presse(an, BERND)
    await _beitrag(an, aktion)
    telegram.fehler_chat[ANNA] = (500, "Internal Server Error")
    telegram.aufrufe.clear()
    await _abgleich(aktion)
    assert [d["chat_id"] for d in telegram.gesendet("sendPhoto")] == [ANNA, BERND]
    telegram.fehler_chat.clear()
    telegram.aufrufe.clear()
    await _abgleich(aktion)
    assert telegram.aufrufe == []
    await _abgleich(aktion, JETZT + timedelta(minutes=1))
    assert [d["chat_id"] for d in telegram.gesendet("sendPhoto")] == [ANNA]
    [anna] = [e for e in await _eintraege(an) if e.telegram_user_id == ANNA]
    assert (anna.karten_fehler, anna.karten_faellig_ab) == (0, None)


async def test_429_beendet_und_holt_nach(aktion, an, telegram):
    await _presse(an, BERND)
    post_id = await _beitrag(an, aktion, geraet=await _geraet(an, aktion.convoy_id, bekannt=True))
    telegram.fehler["sendPhoto"] = (429, "Too Many Requests: retry after 600", 600)
    telegram.aufrufe.clear()
    await _abgleich(aktion)
    assert len(telegram.aufrufe) == 1
    telegram.fehler.clear()
    # Die Drossel gilt dem Bot: Auch Bernd bekommt vorher nichts.
    for minuten in (0, 5, 9):
        await _abgleich(aktion, JETZT + timedelta(minutes=minuten))
    assert len(telegram.aufrufe) == 1
    spaeter = JETZT + timedelta(minutes=11)
    await _abgleich(aktion, spaeter)
    assert len(await _karten(aktion)) == 2
    # Beim Bearbeiten: aus dem dann gültigen Stand, nicht aus dem gedrosselten.
    await _entscheiden(post_id, "ablehnen")
    telegram.fehler["editMessageMedia"] = (429, "Too Many Requests: retry after 5", 5)
    telegram.aufrufe.clear()
    await _abgleich(aktion, spaeter)
    await _abgleich(aktion, spaeter)
    assert len(telegram.aufrufe) == 1
    telegram.fehler.clear()
    await _entscheiden(post_id, "frei")
    telegram.aufrufe.clear()
    await _abgleich(aktion, spaeter + timedelta(minutes=1))
    assert telegram.gesendet("editMessageMedia") == []  # das Bild stand ja noch da
    assert ["Freigegeben" in d["caption"] for d in telegram.gesendet("editMessageCaption")] == [True, True]


async def test_ausbleibende_antwort_schickt_nicht_endlos(aktion, an, telegram):
    """Telegram stellt zu, die Antwort kommt nie an: Jeder Versuch hinterlässt ein
    Bild im Chat, das niemand mehr zurücknimmt."""
    await _presse(an, BERND)
    await _beitrag(an, aktion)
    telegram.fehler_chat[ANNA] = (0, "Zeit um")
    telegram.aufrufe.clear()
    await _abgleich(aktion)
    # Vierzig Sekunden Warten reichen: Der Durchgang endet, Bernd kommt gleich danach.
    assert [d["chat_id"] for d in telegram.gesendet("sendPhoto")] == [ANNA]
    for n in range(1, 24 * 60 * 2):  # ein Tag, alle 30 Sekunden
        if n % 4 == 1 or n < 40:
            await _abgleich(aktion, JETZT + timedelta(seconds=30 * n))
    an_anna = [m for m, d in telegram.aufrufe if d["chat_id"] == ANNA]
    assert an_anna.count("sendPhoto") == pk.BILD_VERSUCHE  # danach ohne Bild
    assert len(an_anna) < 35
    assert len([d for d in telegram.gesendet("sendPhoto") if d["chat_id"] == BERND]) == 1


async def test_ein_durchgang_hat_eine_frist(aktion, an, telegram, monkeypatch):
    for i in range(4):
        await _beitrag(an, aktion, alter=9 - i)
    uhr = [0.0]
    monkeypatch.setattr(pk, "_uhr", lambda: uhr[0])
    echt = tg.TelegramApi.foto_senden

    async def _langsam(self, *a, **kw):
        uhr[0] += 35
        return await echt(self, *a, **kw)

    monkeypatch.setattr(tg.TelegramApi, "foto_senden", _langsam)
    assert await _abgleich(aktion) == 2
    assert await _abgleich(aktion) == 2


async def test_unzustellbarer_beitrag_haelt_die_naechsten_nicht_auf(aktion, an, telegram, monkeypatch):
    schlecht = await _beitrag(an, aktion, text_="kaputt", alter=5, bilder=0)
    await _beitrag(an, aktion, text_="gut", alter=1, bilder=0)
    echt = tg.TelegramApi.senden

    async def _senden(self, chat, text_, **kw):
        if "kaputt" in text_:
            telegram.aufrufe.append(("abgelehnt", {}))
            raise tg.TelegramFehler(400, "Bad Request: BUTTON_DATA_INVALID")
        return await echt(self, chat, text_, **kw)

    monkeypatch.setattr(tg.TelegramApi, "senden", _senden)
    telegram.aufrufe.clear()
    for _ in range(3):
        await _abgleich(aktion)
    assert [m for m, _ in telegram.aufrufe] == ["abgelehnt", "sendMessage"]
    # Entschieden: Es gibt keine Nachricht, die zu bearbeiten wäre.
    await _entscheiden(schlecht, "frei")
    await _abgleich(aktion)
    assert len(telegram.aufrufe) == 2


async def test_blockiert_und_wieder_gestartet_zieht_nach(aktion, an, telegram):
    post_id = await _beitrag(an, aktion)
    await _abgleich(aktion)
    await _entscheiden(post_id, "ablehnen")
    telegram.fehler_chat[ANNA] = (403, "Forbidden: bot was blocked by the user")
    await _abgleich(aktion)
    telegram.aufrufe.clear()
    for _ in range(3):
        assert await _abgleich(aktion) == 0
    assert telegram.aufrufe == []
    telegram.fehler_chat.clear()
    await _update("message", _nachricht("/start", chat=ANNA, von=ANNA, typ="private"))
    telegram.aufrufe.clear()
    await _abgleich(aktion)
    [d] = telegram.gesendet("editMessageMedia")
    assert "Abgelehnt" in d["media"]["caption"] and not _ist_rot(d["_dateien"]["bild"])


async def test_beitrag_faellt_waehrend_des_sendens_weg(aktion, an, telegram, monkeypatch):
    """Die Nachricht ist draußen, aber es gibt keine Zeile mehr dafür: Der Bot
    nimmt sie gleich wieder zurück, später fände er sie nicht."""
    post_id = await _beitrag(an, aktion)
    echt = tg.TelegramApi.foto_senden

    async def _senden(self, *a, **kw):
        async with AsyncSessionLocal() as db:
            await db.execute(delete(PublicTrackerPost).where(PublicTrackerPost.id == post_id))
            await db.commit()
        return await echt(self, *a, **kw)

    monkeypatch.setattr(tg.TelegramApi, "foto_senden", _senden)
    await _abgleich(aktion)
    [weg] = telegram.gesendet("deleteMessage")
    assert (weg["chat_id"], weg["message_id"]) == (ANNA, telegram.naechste_id)
    assert await _karten(aktion) == []


async def test_beim_senden_ist_keine_transaktion_offen(aktion, an, telegram, monkeypatch):
    post_id = await _beitrag(an, aktion)
    offen: list[bool] = []
    async with AsyncSessionLocal() as db:
        api = tg.api_fuer(TOKEN)
        echt = api.aufruf

        async def _aufruf(*a, **kw):
            offen.append(db.in_transaction())
            return await echt(*a, **kw)

        monkeypatch.setattr(api, "aufruf", _aufruf)
        await pk.abgleichen(db, api, aktion.org_id, JETZT)
        [karte] = await _karten(aktion)
        await _karte_setzen(karte.id, weitere_ids=[71])
        await _entscheiden(post_id, "ablehnen")
        await pk.abgleichen(db, api, aktion.org_id, JETZT)
    assert offen == [False, False, False]


# ── Entfernen ──────────────────────────────────────────────────────────────


def _zurueckgenommen(telegram, chat: int) -> None:
    [d] = [d for d in telegram.gesendet("editMessageMedia") if d["chat_id"] == chat]
    assert d["media"]["caption"] == "Diese Karte gilt nicht mehr."
    assert _knoepfe(d) == [] and not _ist_rot(d["_dateien"]["bild"])


async def test_geloeschter_beitrag_nimmt_das_bild_heraus(aktion, an, telegram):
    post_id = await _beitrag(an, aktion)
    await _abgleich(aktion)
    [karte] = await _karten(aktion)
    await _karte_setzen(karte.id, weitere_ids=[71])
    async with AsyncSessionLocal() as db:
        await db.execute(delete(PublicTrackerPost).where(PublicTrackerPost.id == post_id))
        await db.commit()
    telegram.aufrufe.clear()
    await _abgleich(aktion)
    _zurueckgenommen(telegram, ANNA)
    assert [d["message_id"] for d in telegram.gesendet("deleteMessage")] == [71]
    assert await _karten(aktion) == []


async def test_schalter_aus_nimmt_karten_zurueck(aktion, an, telegram):
    wartet, fertig = await _beitrag(an, aktion, alter=1), await _beitrag(an, aktion)
    await _abgleich(aktion)
    await _entscheiden(fertig, "frei")
    await _abgleich(aktion)
    await _schalter(an, False)
    telegram.aufrufe.clear()
    assert await _abgleich(aktion) == 2
    assert {m for m, _ in telegram.aufrufe} == {"editMessageMedia"}
    assert not any(_ist_rot(d["_dateien"]["bild"]) for d in telegram.gesendet("editMessageMedia"))
    assert await _karten(aktion) == []
    # Wieder an: Was noch wartet, kommt als neue Karte.
    await _schalter(an)
    telegram.aufrufe.clear()
    await _abgleich(aktion)
    assert [k.post_id for k in await _karten(aktion)] == [wartet]


async def test_ausgetragen_nimmt_karten_zurueck(aktion, an, client, telegram):
    await _presse(an, BERND)
    await _beitrag(an, aktion)
    await _abgleich(aktion)
    async with AsyncSessionLocal() as db:
        await db.delete(await db.get(PublicTrackerPresse, (an, ANNA)))
        await db.commit()
    telegram.aufrufe.clear()
    assert await _abgleich(aktion) == 1
    _zurueckgenommen(telegram, ANNA)
    await _update("message", _nachricht("/karten aus", chat=BERND, von=BERND, typ="private"))
    telegram.aufrufe.clear()
    assert await _abgleich(aktion) == 1
    _zurueckgenommen(telegram, BERND)
    assert await _karten(aktion) == []


async def test_ausgetragen_und_blockiert_fragt_nur_taeglich(aktion, an, telegram):
    await _beitrag(an, aktion, alter=1)
    await _beitrag(an, aktion)
    await _abgleich(aktion)
    async with AsyncSessionLocal() as db:
        await db.delete(await db.get(PublicTrackerPresse, (an, ANNA)))
        await db.commit()
    telegram.fehler_chat[ANNA] = (403, "Forbidden: bot was blocked by the user")
    telegram.aufrufe.clear()
    for minuten in (0, 1, 60):
        await _abgleich(aktion, JETZT + timedelta(minutes=minuten))
    assert len(telegram.aufrufe) == 1
    telegram.fehler_chat.clear()
    await _abgleich(aktion, JETZT + timedelta(hours=25))
    assert await _karten(aktion) == []


async def test_presse_zweier_seiten(aktion, an, client, telegram):
    zweite = uuid.UUID((await seite_anlegen(client, aktion, title="Zweite"))["id"])
    await _schalter(zweite)
    await _presse(zweite, ANNA)
    for i in range(6):
        await _beitrag(an, aktion, alter=i)
        await _beitrag(zweite, aktion, alter=i)
    telegram.aufrufe.clear()
    # Die Grenze gilt je Seite, der Ton auch.
    assert await _abgleich(aktion) == 12
    karten = telegram.gesendet("sendPhoto")
    assert [d.get("disable_notification", False) for d in karten].count(False) == 2
    assert not any("im Browser" in d["caption"] for d in karten)
    # Eine Seite aus: Nur deren Karten gehen.
    await _schalter(zweite, False)
    assert await _abgleich(aktion) == 6
    assert {k.tracker_id for k in await _karten(aktion)} == {an}


async def test_bot_schleife_gleicht_ab(aktion, an, telegram):
    await _beitrag(an, aktion)
    assert await tg.einmal_abholen(aktion.org_id, warten=0) is True
    assert [d["chat_id"] for d in telegram.gesendet("sendPhoto")] == [ANNA]


# ── Bot entfernt oder ersetzt ──────────────────────────────────────────────

NEUER_TOKEN = "999:neuer-token-des-anderen-bots"


@pytest.mark.parametrize("erst_entfernen", [True, False])
async def test_anderer_bot_nimmt_bilder_mit_dem_alten_token_zurueck(
    aktion, an, client, telegram, erst_entfernen
):
    wege = "/api/org/aktionsseiten/telegram"
    bekannt = await _geraet(an, aktion.convoy_id, bekannt=True)
    await _beitrag(an, aktion, geraet=bekannt, bilder=2, alter=5)
    await _beitrag(an, aktion, bilder=0, alter=1)
    await _abgleich(aktion)
    mit_bild, ohne_bild = await _karten(aktion)
    await _karte_setzen(mit_bild.id, weitere_ids=[7001])
    telegram.mit_token.clear()
    if erst_entfernen:
        assert (await client.delete(wege, headers=h(aktion.admin))).status_code == 204
        assert await _karten(aktion) == []
        [e] = await _eintraege(an)
        assert e.privat_seit is None
    else:
        async with AsyncSessionLocal() as db:
            (await db.get(PublicTrackerTelegram, aktion.org_id)).bot_username = "AlterBot"
            await db.commit()
    r = await client.put(wege, json={"token": NEUER_TOKEN}, headers=h(aktion.admin))
    assert r.status_code == 200, r.text

    alt = [(m, d["message_id"]) for t, m, d in telegram.mit_token if t == TOKEN and "message_id" in d]
    assert sorted(alt) == sorted([
        ("editMessageMedia", mit_bild.message_id), ("deleteMessage", 7001),
        ("editMessageText", ohne_bild.message_id),
    ])
    [bild] = telegram.gesendet("editMessageMedia")
    assert not _ist_rot(bild["_dateien"]["bild"]) and not _knoepfe(bild)
    assert bild["media"]["caption"] == pk.TEXT_ENTFERNT
    assert not any("message_id" in d for t, _, d in telegram.mit_token if t == NEUER_TOKEN)

    # Vor dem Start nichts, danach neue Karten vom neuen Bot.
    telegram.aufrufe.clear()
    assert await _abgleich(aktion) == 0 and telegram.aufrufe == []
    await _update("message", _nachricht("/start", chat=ANNA, von=ANNA, typ="private"))
    assert await _abgleich(aktion) == 2


async def test_alter_bot_antwortet_nicht_neuer_gilt_trotzdem(aktion, an, client, telegram, monkeypatch):
    for i in range(3):
        await _beitrag(an, aktion, alter=i)
    await _abgleich(aktion)
    telegram.fehler["editMessageMedia"] = (401, "Unauthorized")
    telegram.aufrufe.clear()
    r = await client.delete("/api/org/aktionsseiten/telegram", headers=h(aktion.admin))
    assert r.status_code == 204 and len(telegram.aufrufe) == 1
    assert await _karten(aktion) == []


async def test_zuruecknehmen_ist_befristet(aktion, telegram, monkeypatch):
    import asyncio

    async def _haengt(self, *a, **kw):
        await asyncio.sleep(30)

    monkeypatch.setattr(tg.TelegramApi, "foto_ersetzen", _haengt)
    monkeypatch.setattr(pk, "EINZIEHEN_S", 0.05)
    await asyncio.wait_for(pk.einziehen(TOKEN, [pk.Verschickt(ANNA, 1, "offen", [])]), 5)


async def test_bot_entfernt_waehrend_eine_karte_hinausgeht(aktion, an, client, telegram, monkeypatch):
    """Der Durchgang läuft mit dem alten Token weiter. Seine Karte darf keine
    Zeile hinterlassen, die der nächste Bot für seine hielte."""
    await _beitrag(an, aktion, alter=5)
    await _beitrag(an, aktion, alter=1)
    echt = tg.TelegramApi.foto_senden

    async def _senden(self, *a, **kw):
        await client.delete("/api/org/aktionsseiten/telegram", headers=h(aktion.admin))
        return await echt(self, *a, **kw)

    monkeypatch.setattr(tg.TelegramApi, "foto_senden", _senden)
    telegram.aufrufe.clear()
    await _abgleich(aktion)
    assert [m for m, _ in telegram.aufrufe] == ["sendPhoto", "deleteMessage"]
    assert await _karten(aktion) == []
