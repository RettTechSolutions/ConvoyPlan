"""Aktionsseite: der Bot richtet die Gruppe ein und holt die Leute ab.

Gegen die gestellte Bot-API aus ``test_aktionsseite_telegram.py``. Zusagen:

- Nach ``/verbinden`` stehen Beschreibung und Gruppenbild, die Anleitung ist
  angeheftet. Den Titel fasst der Bot nicht an, ein Thema richtet er nicht ein.
- Fehlen Rechte, sagt er welche, und holt es nach, sobald er Admin wird.
- Kommt er in eine fremde Gruppe, erklärt er, wie man ihn verbindet.
- Neue Mitglieder erfahren, was mit ihren Fotos geschieht — einmal, nicht bei
  jedem Beitritt, und die vorige Begrüßung verschwindet.
- Was die Organisation ihren Leuten sonst noch sagen will (``welcome_note``),
  steht unter Begrüßung und angehefteter Anleitung — darunter, nie statt des
  festen Textes, der sagt, dass Fotos öffentlich werden können.
- Ändert sich, was in der Anleitung steht (Zusatz, Titel, Verzögerung), zieht
  der Bot sie im nächsten Durchgang nach — einmal, mit Knopf. Drosselt
  Telegram, versucht er es wieder; ist die Nachricht weg, vergisst er sie.
- Die angeheftete Anleitung sagt denen, die posten, was sie tun können und was
  daraus wird; wer sich als Presse einträgt, bekommt seine Kurzanleitung gleich
  mit. Ausführlich: ``wiki/Telegram-Fotos-posten.md``, ``wiki/Telegram-Presse-Freigabe.md``.
- Anschreiben darf ein Bot nur, wer ihn gestartet hat. Begrüßung und angeheftete
  Anleitung tragen deshalb einen Knopf mit Startlink; ``/start anleitung`` schickt
  die Anleitung privat, ``/start presse-CODE`` trägt als Presse ein.
"""
import io
import re

from PIL import Image
from sqlalchemy import select, update

from app.database import AsyncSessionLocal
from app.models.public_tracker import PublicTracker, PublicTrackerChat
from app.services import aktionsseite_gruppe as gruppe
from app.services import aktionsseite_telegram as tg
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    h,
    reset_db_engine,
    seite_anlegen,
)
from tests.test_aktionsseite_telegram import (  # noqa: F401 — Fixtures und Helfer
    BOT,
    GRUPPE,
    _code,
    _nachricht,
    _presse,
    _update,
    _verbunden,
    seite,
    telegram,
)

KEINE_RECHTE = (400, "Bad Request: not enough rights to change chat description")

ZUSATZ = "Treffpunkt 6 Uhr am Bauhof.\nFunk: Kanal {7} — Fragen an Jens."


async def _zusatz_setzen(seite_id, text_: str | None) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(update(PublicTracker).where(PublicTracker.id == seite_id).values(welcome_note=text_))
        await db.commit()


def _mitglied(vorher: str, jetzt: str, chat: int = GRUPPE) -> dict:
    return {
        "chat": {"id": chat, "type": "supergroup", "title": "Weihnachtskonvoi 2026"},
        "from": {"id": 7, "is_bot": False, "first_name": "Person7"},
        "date": 0,
        "old_chat_member": {"status": vorher, "user": {"id": 42, "is_bot": True}},
        "new_chat_member": {"status": jetzt, "user": {"id": 42, "is_bot": True}},
    }


def _texte(telegram) -> list[str]:
    return [d["text"] for d in telegram.gesendet("sendMessage")]


# ── Ohne Telegram ──────────────────────────────────────────────────────────


def test_beschreibung_passt_auch_mit_langen_namen():
    text_ = gruppe.beschreibung("W" * 120, "K" * 100, 120)
    assert len(text_) <= gruppe.BESCHREIBUNG_MAX
    assert "mindestens 120 Minuten" in text_


def test_kuerzel_laesst_das_fuellwort_weg():
    assert gruppe.kuerzel("Konvoi Albanien") == "A"
    assert gruppe.kuerzel("Hilfskonvoi Rumänien Süd") == "RS"
    assert gruppe.kuerzel("Konvoi") == "K"
    assert gruppe.kuerzel("—") == "?"


def test_gruppenbild_ist_ein_quadrat_in_der_konvoifarbe():
    bild = Image.open(io.BytesIO(gruppe.gruppenbild("Konvoi Albanien", "#1E6FD9")))
    assert bild.format == "JPEG" and bild.size == (640, 640)
    r, g, b = bild.getpixel((10, 10))
    assert abs(r - 0x1E) < 8 and abs(g - 0x6F) < 8 and abs(b - 0xD9) < 8
    # Ungültige Farbe: die Vorgabe statt eines Fehlers.
    Image.open(io.BytesIO(gruppe.gruppenbild("X", "rot")))


# ── Beim Verbinden ─────────────────────────────────────────────────────────


async def test_verbinden_richtet_die_gruppe_ein(aktion, seite, telegram):
    await _verbunden(aktion, seite)
    [beschreibung] = telegram.gesendet("setChatDescription")
    assert beschreibung["chat_id"] == GRUPPE
    assert "Weihnachtskonvois 2026" in beschreibung["description"]
    [bild] = telegram.gesendet("setChatPhoto")
    assert b"\xff\xd8\xff" in bild["multipart"]  # ein JPEG, hochgeladen
    [anheften] = telegram.gesendet("pinChatMessage")
    anleitung = [m for m in telegram.gesendet("sendMessage") if m["text"].startswith("Verbunden mit")]
    assert anheften["disable_notification"] is True
    # Angeheftet wird die Anleitung, also die Antwort auf /verbinden.
    assert anheften["message_id"] == telegram.naechste_id and len(anleitung) == 1
    assert telegram.gesendet("setChatTitle") == []
    assert not any("Adminrechte" in t for t in _texte(telegram))


async def test_ein_thema_wird_nicht_eingerichtet(aktion, seite, telegram):
    await _verbunden(aktion, seite, thema=55)
    for methode in ("setChatDescription", "setChatPhoto", "pinChatMessage"):
        assert telegram.gesendet(methode) == []


async def test_ohne_rechte_sagt_er_welche_und_holt_es_als_admin_nach(aktion, seite, telegram):
    for methode in ("setChatDescription", "setChatPhoto"):
        telegram.fehler[methode] = KEINE_RECHTE
    telegram.fehler["pinChatMessage"] = (400, "Bad Request: not enough rights to manage pinned messages in the chat")
    await _verbunden(aktion, seite)
    hinweis = _texte(telegram)[-1]
    assert "Adminrechte (Gruppeninfo ändern, Nachrichten anheften)" in hinweis

    telegram.fehler.clear()
    await _update("my_chat_member", _mitglied("member", "administrator"))
    assert _texte(telegram)[-1].startswith("Verbunden mit")
    assert len(telegram.gesendet("setChatDescription")) == 2
    assert telegram.gesendet("pinChatMessage")[-1]["message_id"] == telegram.naechste_id


async def test_andere_fehler_halten_das_verbinden_nicht_auf(aktion, seite, telegram):
    telegram.fehler["setChatPhoto"] = (429, "Too Many Requests: retry after 5")
    await _verbunden(aktion, seite)
    assert any(t.startswith("Verbunden mit") for t in _texte(telegram))
    assert telegram.gesendet("pinChatMessage")
    assert not any("Adminrechte" in t for t in _texte(telegram))


async def test_admin_in_einer_unverbundenen_gruppe_aendert_nichts(aktion, seite, telegram):
    await _update("my_chat_member", _mitglied("member", "administrator", chat=-100999))
    assert telegram.gesendet("setChatDescription") == []
    assert telegram.gesendet("sendMessage") == []


# ── Abholen ────────────────────────────────────────────────────────────────


async def test_in_einer_neuen_gruppe_erklaert_er_das_verbinden(aktion, seite, telegram):
    telegram.liest_alles = False
    await _update("my_chat_member", _mitglied("left", "member", chat=-100999))
    [text_] = _texte(telegram)
    assert "/verbinden CODE" in text_ and "Org-Admin" in text_
    assert "/setprivacy" in text_


async def test_als_admin_hinzugefuegt_braucht_es_keinen_privacy_hinweis(aktion, seite, telegram):
    telegram.liest_alles = False
    await _update("my_chat_member", _mitglied("left", "administrator", chat=-100999))
    assert "/setprivacy" not in _texte(telegram)[-1]


async def test_neue_mitglieder_werden_begruesst_einmal_je_minute(aktion, seite, telegram):
    await _verbunden(aktion, seite)
    neu = [{"id": 11, "is_bot": False, "first_name": "Anna"}, {"id": 12, "is_bot": True, "first_name": "Bot"}]
    await _update("message", _nachricht(new_chat_members=neu))
    begruessung = _texte(telegram)[-1]
    assert begruessung.startswith("Willkommen, Anna!")
    assert "„Weihnachtskonvois 2026“" in begruessung and "Wer das nicht möchte" in begruessung
    erste = telegram.naechste_id

    vorher = len(_texte(telegram))
    await _update("message", _nachricht(new_chat_members=[{"id": 13, "is_bot": False, "first_name": "Ben"}]))
    assert len(_texte(telegram)) == vorher

    # Eine Minute später: neue Begrüßung, die alte verschwindet.
    zeit, mid = tg._willkommen[GRUPPE]
    tg._willkommen[GRUPPE] = (zeit - 61, mid)
    await _update("message", _nachricht(new_chat_members=[{"id": 14, "is_bot": False, "first_name": "Cem"}]))
    assert _texte(telegram)[-1].startswith("Willkommen, Cem!")
    assert telegram.gesendet("deleteMessage") == [{"chat_id": GRUPPE, "message_id": erste}]


async def test_ohne_verbindung_keine_begruessung(aktion, seite, telegram):
    await _update("message", _nachricht(new_chat_members=[{"id": 11, "is_bot": False, "first_name": "Anna"}]))
    assert telegram.gesendet("sendMessage") == []


# ── Zusatz der Organisation ────────────────────────────────────────────────


async def test_zusatz_steht_unter_begruessung_und_angehefteter_anleitung(aktion, seite, telegram):
    await _zusatz_setzen(seite, ZUSATZ)
    await _verbunden(aktion, seite)
    [anleitung] = [t for t in _texte(telegram) if t.startswith("Verbunden mit")]
    # Angehängt, und erst nach dem Einsetzen: {7} bleibt, wie es geschrieben wurde.
    assert anleitung.endswith("\n\n" + ZUSATZ)
    assert "postet hier keine Fotos" in anleitung

    await _update("message", _nachricht(new_chat_members=[{"id": 11, "is_bot": False, "first_name": "Anna"}]))
    begruessung = _texte(telegram)[-1]
    assert begruessung.startswith("Willkommen, Anna!") and begruessung.endswith("\n\n" + ZUSATZ)
    assert "Wer das nicht möchte, postet hier keine Fotos" in begruessung


async def test_ohne_zusatz_bleibt_die_begruessung_wie_sie_war(aktion, seite, telegram):
    await _verbunden(aktion, seite)
    await _update("message", _nachricht(new_chat_members=[{"id": 11, "is_bot": False, "first_name": "Anna"}]))
    assert _texte(telegram)[-1].endswith("schicke ich euch auf Knopfdruck privat.")


async def test_geaenderter_zusatz_gilt_ab_der_naechsten_begruessung(aktion, seite, telegram):
    await _verbunden(aktion, seite)
    await _zusatz_setzen(seite, "Neu: Abfahrt erst um 7.")
    await _update("message", _nachricht(new_chat_members=[{"id": 11, "is_bot": False, "first_name": "Anna"}]))
    assert _texte(telegram)[-1].endswith("Neu: Abfahrt erst um 7.")


async def _nachziehen(aktion) -> None:
    """Ein Abholdurchgang — an seinem Ende zieht der Bot Anleitungen nach."""
    assert await tg.einmal_abholen(aktion.org_id, warten=0, pause_bei_fehler=0) is True


async def _chat() -> PublicTrackerChat:
    async with AsyncSessionLocal() as db:
        return (await db.execute(select(PublicTrackerChat))).scalar_one()


async def test_geaenderter_zusatz_zieht_die_angeheftete_anleitung_nach(aktion, seite, telegram):
    await _verbunden(aktion, seite)
    [angeheftet] = telegram.gesendet("pinChatMessage")
    assert (await _chat()).anleitung_id == angeheftet["message_id"]

    await _nachziehen(aktion)
    assert telegram.gesendet("editMessageText") == []  # nichts geändert, nichts bearbeitet

    await _zusatz_setzen(seite, ZUSATZ)
    await _nachziehen(aktion)
    [bearbeitet] = telegram.gesendet("editMessageText")
    assert bearbeitet["chat_id"] == GRUPPE and bearbeitet["message_id"] == angeheftet["message_id"]
    assert bearbeitet["text"].startswith("Verbunden mit") and bearbeitet["text"].endswith("\n\n" + ZUSATZ)
    # Der Knopf bleibt: editMessageText ohne reply_markup nähme ihn weg.
    assert _knoepfe(bearbeitet) == [{"text": tg.KNOPF_ANLEITUNG, "url": ANLEITUNG_LINK}]

    await _nachziehen(aktion)
    assert len(telegram.gesendet("editMessageText")) == 1  # einmal, nicht in jedem Durchgang


async def test_auch_ein_neuer_titel_zieht_die_anleitung_nach(aktion, seite, telegram):
    await _verbunden(aktion, seite)
    async with AsyncSessionLocal() as db:
        await db.execute(update(PublicTracker).where(PublicTracker.id == seite).values(title="Osterkonvoi"))
        await db.commit()
    await _nachziehen(aktion)
    [bearbeitet] = telegram.gesendet("editMessageText")
    assert "„Osterkonvoi“" in bearbeitet["text"]


async def test_gedrosselt_versucht_er_es_wieder(aktion, seite, telegram):
    await _verbunden(aktion, seite)
    await _zusatz_setzen(seite, ZUSATZ)
    telegram.fehler["editMessageText"] = (429, "Too Many Requests: retry after 5")
    await _nachziehen(aktion)
    assert (await _chat()).anleitung_id is not None
    del telegram.fehler["editMessageText"]
    await _nachziehen(aktion)
    assert telegram.gesendet("editMessageText")[-1]["text"].endswith(ZUSATZ)


async def test_geloeschte_anleitung_vergisst_er(aktion, seite, telegram):
    await _verbunden(aktion, seite)
    await _zusatz_setzen(seite, ZUSATZ)
    telegram.fehler["editMessageText"] = (400, "Bad Request: message to edit not found")
    await _nachziehen(aktion)
    assert (await _chat()).anleitung_id is None
    await _nachziehen(aktion)
    assert len(telegram.gesendet("editMessageText")) == 1  # kein neuer Versuch


async def test_zusatz_im_org_admin(aktion, seite, client):
    url = f"/api/org/aktionsseiten/{seite}"
    [zeile] = (await client.get("/api/org/aktionsseiten", headers=h(aktion.admin))).json()
    assert zeile["welcome_note"] is None
    koerper = {k: zeile[k] for k in ("title", "theme", "delay_minutes", "convoys")}

    r = await client.put(url, json={**koerper, "welcome_note": "  " + ZUSATZ + "\n"}, headers=h(aktion.admin))
    assert r.status_code == 200, r.text
    assert r.json()["welcome_note"] == ZUSATZ

    # Nur Leerraum heißt: kein Zusatz — keine leere Zeile unter der Begrüßung.
    r = await client.put(url, json={**koerper, "welcome_note": " \n "}, headers=h(aktion.admin))
    assert r.json()["welcome_note"] is None

    r = await client.put(url, json={**koerper, "welcome_note": "x" * 1001}, headers=h(aktion.admin))
    assert r.status_code == 422


async def test_zusatz_geht_nicht_auf_die_oeffentliche_seite(aktion, seite, client):
    await _zusatz_setzen(seite, ZUSATZ)
    [zeile] = (await client.get("/api/org/aktionsseiten", headers=h(aktion.admin))).json()
    token = (await client.post(f"/api/org/aktionsseiten/{seite}/token", headers=h(aktion.admin))).json()
    r = await client.get(
        f"/api/public/aktion/{zeile['slug']}", headers={"Authorization": f"Bearer {token['fetch_token']}"}
    )
    assert r.status_code == 200, r.text
    assert "Bauhof" not in r.text


# ── Anleitungen ────────────────────────────────────────────────────────────


async def test_angeheftete_anleitung_erklaert_das_posten(aktion, seite, telegram):
    await _verbunden(aktion, seite)
    [anleitung] = [t for t in _texte(telegram) if t.startswith("Verbunden mit")]
    for zusage in (
        "Album",                 # mehrere Fotos = ein Beitrag
        "60 Sekunden",           # Grenze für Videos
        "Ton geht mit",          # wer filmt, soll das wissen
        "Nicht weiterleiten",    # nimmt der Bot nicht an
        "freigibt",              # nichts geht ohne Presse hinaus
        "Minuten verzögert",
        "GPS-Daten",
        "nicht wo ihr",          # der Text darf den Ort nicht verraten
        "Löschen in Telegram",   # nimmt nichts von der Seite
        "postet hier keine Fotos",
    ):
        assert zusage in anleitung, zusage
    assert len(anleitung) < 4096  # Grenze von Telegram


async def test_presse_bekommt_beim_eintragen_ihre_kurzanleitung(aktion, seite, telegram):
    await _presse(seite, von=301)
    antwort = _texte(telegram)[-1]
    assert antwort.startswith("Du gibst jetzt Beiträge für")
    for zusage in (
        "in den Telegram-Gruppen",  # nicht im Privatchat
        "Mitglied",
        "Freigeben", "Text ändern", "Ablehnen", "Zurückziehen",
        "/ab 18:00", "/ab -",
        "nie früher",
        "Löschen in Telegram",
        "Videos mit Ton",
    ):
        assert zusage in antwort, zusage


# ── Privat: Startlinks ─────────────────────────────────────────────────────

ANLEITUNG_LINK = f"https://t.me/{BOT}?start=anleitung"


def _knoepfe(nachricht: dict) -> list[dict]:
    return [k for zeile in (nachricht.get("reply_markup") or {}).get("inline_keyboard", []) for k in zeile]


async def test_begruessung_und_angeheftete_anleitung_tragen_den_startlink(aktion, seite, telegram):
    await _verbunden(aktion, seite)
    [anleitung] = [m for m in telegram.gesendet("sendMessage") if m["text"].startswith("Verbunden mit")]
    assert _knoepfe(anleitung) == [{"text": tg.KNOPF_ANLEITUNG, "url": ANLEITUNG_LINK}]

    await _update("message", _nachricht(new_chat_members=[{"id": 11, "is_bot": False, "first_name": "Anna"}]))
    begruessung = telegram.gesendet("sendMessage")[-1]
    assert begruessung["text"].startswith("Willkommen, Anna!")
    assert _knoepfe(begruessung) == [{"text": tg.KNOPF_ANLEITUNG, "url": ANLEITUNG_LINK}]


async def test_start_anleitung_schickt_die_anleitung_privat(aktion, seite, telegram):
    await _update("message", _nachricht("/start anleitung", chat=301, von=301, typ="private"))
    [antwort] = telegram.gesendet("sendMessage")
    assert antwort["chat_id"] == 301
    assert antwort["text"] == tg.TEXT_ANLEITUNG
    for zusage in ("Album", "60 Sekunden", "Nicht weiterleiten", "nicht wo ihr", "Löschen in Telegram",
                   "sage ich dir hier Bescheid"):
        assert zusage in tg.TEXT_ANLEITUNG, zusage
    assert len(tg.TEXT_ANLEITUNG) < 4096


async def test_start_ohne_anliegen_erklaert_den_bot(aktion, seite, telegram):
    await _update("message", _nachricht("/start", chat=301, von=301, typ="private"))
    assert telegram.gesendet("sendMessage")[-1]["text"] == tg.TEXT_HILFE


async def test_start_presse_code_traegt_ein(aktion, seite, client, telegram):
    code = await _code(seite, "presse")
    # So wie Telegram es nach dem Startlink schickt: Code samt Bindestrich.
    await _update("message", _nachricht(f"/start presse-{code}", chat=302, von=302, typ="private"))
    assert telegram.gesendet("sendMessage")[-1]["text"].startswith("Du gibst jetzt Beiträge für")
    stand = (await client.get(f"/api/org/aktionsseiten/{seite}/telegram", headers=h(aktion.admin))).json()
    assert [p["telegram_user_id"] for p in stand["presse"]] == [302]

    await _update("message", _nachricht("/start presse-ZZZ-ZZZ", chat=303, von=303, typ="private"))
    assert telegram.gesendet("sendMessage")[-1]["text"] == tg.TEXT_CODE_UNBEKANNT


async def test_presse_code_kommt_mit_startlink(aktion, seite, client, telegram):
    r = await client.post(f"/api/org/aktionsseiten/{seite}/presse-code", headers=h(aktion.admin))
    assert r.status_code == 200, r.text
    code = r.json()["code"]
    assert r.json()["link"] == f"https://t.me/{BOT}?start=presse-{code}"
    # Telegram nimmt im Startparameter nur A–Z a–z 0–9 _ - und höchstens 64 Zeichen.
    parameter = r.json()["link"].split("?start=", 1)[1]
    assert re.fullmatch(r"[A-Za-z0-9_-]{1,64}", parameter)
    # Der Verbinden-Code bleibt ohne: Er gehört in die Gruppe, nicht in einen Privatchat.
    r = await client.post(
        f"/api/org/aktionsseiten/{seite}/konvois/{aktion.convoy_id}/telegram-code", headers=h(aktion.admin)
    )
    assert r.json()["link"] is None
