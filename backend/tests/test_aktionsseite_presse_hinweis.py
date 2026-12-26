"""Aktionsseite: E-Mail an die Presse, wenn Beiträge warten.

Die Mail nennt nur Seitentitel und Zahlen je Konvoi — nie Link, Token, Text
oder Absender (Spec Teil 1 „E-Mail-Hinweis“).
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models.public_tracker import PublicTracker, PublicTrackerPost, PublicTrackerPresseLink
from app.services import aktionsseite_presse as presse
from app.services import email as email_svc
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    h,
    reset_db_engine,
    seite_anlegen,
)

T0 = datetime.now(timezone.utc).replace(microsecond=0)


@pytest.fixture
def versand(monkeypatch):
    gesendet: list[tuple[str, str, str]] = []
    fehler: dict[str, Exception] = {}

    async def _send(db, empfaenger, betreff, html_body, app_name="ConvoyPlan"):
        if empfaenger in fehler:
            raise fehler[empfaenger]
        gesendet.append((empfaenger, betreff, html_body))

    monkeypatch.setattr(email_svc, "_send_html_email", _send)
    return gesendet, fehler


async def _link(seite_id: str, emails=("presse@example.org",), **kw) -> tuple[uuid.UUID, str]:
    async with AsyncSessionLocal() as db:
        seite = await db.get(PublicTracker, uuid.UUID(seite_id))
        zeile, token = await presse.anlegen(
            db, seite, name="Redaktion", expires_at=None, emails=list(emails), von=None, jetzt=T0,
        )
        for k, v in kw.items():
            setattr(zeile, k, v)
        await db.commit()
        return zeile.id, token


async def _beitrag(seite_id: str, convoy_id, wann: datetime, status="wartet", **kw) -> uuid.UUID:
    async with AsyncSessionLocal() as db:
        p = PublicTrackerPost(
            tracker_id=uuid.UUID(seite_id), convoy_id=convoy_id, public_id=uuid.uuid4().hex,
            taken_at=wann, created_at=wann, status=status, **kw,
        )
        db.add(p)
        await db.commit()
        return p.id


async def _hinweis_at(link_id):
    async with AsyncSessionLocal() as db:
        return (await db.get(PublicTrackerPresseLink, link_id)).hinweis_at


async def test_ein_hinweis_je_pause(client, aktion, versand):
    gesendet, _ = versand
    seite = await seite_anlegen(client, aktion)
    await _link(seite["id"])
    for _i in range(3):
        await _beitrag(seite["id"], aktion.convoy_id, T0)
    assert await presse.hinweise_senden(T0 + timedelta(seconds=1)) == 1
    assert len(gesendet) == 1
    assert gesendet[0][1].startswith("„3 Beiträge warten auf Freigabe – ")
    await _beitrag(seite["id"], aktion.convoy_id, T0 + timedelta(minutes=5))
    assert await presse.hinweise_senden(T0 + timedelta(minutes=6)) == 0
    assert await presse.hinweise_senden(T0 + timedelta(minutes=16)) == 1
    assert len(gesendet) == 2
    assert "„4 Beiträge" in gesendet[1][1]
    # Nichts Neues seitdem: keine weitere Mail.
    assert await presse.hinweise_senden(T0 + timedelta(minutes=40)) == 0


async def test_mail_ohne_link_und_token(client, aktion, versand):
    gesendet, _ = versand
    seite = await seite_anlegen(client, aktion)
    _lid, token = await _link(seite["id"])
    await _beitrag(seite["id"], aktion.convoy_id, T0)
    await presse.hinweise_senden(T0 + timedelta(seconds=1))
    _an, betreff, html = gesendet[0]
    for text in (betreff, html):
        assert "/presse/" not in text and token not in text and "http" not in text
    assert "Öffne deinen Presse-Link (Lesezeichen oder QR-Code)" in html
    assert "Abbestellen: beim Org-Admin melden." in html


async def test_zahl_je_konvoi(client, aktion, versand):
    from app.models.convoy import Convoy

    gesendet, _ = versand
    async with AsyncSessionLocal() as db:
        zwei = Convoy(name="Intern 2", owner_id=aktion.users[0], organization_id=aktion.org_id)
        db.add(zwei)
        await db.commit()
        zwei_id = zwei.id
    seite = await seite_anlegen(client, aktion, convoys=[
        {"convoy_id": str(aktion.convoy_id), "display_name": "Konvoi Albanien"},
        {"convoy_id": str(zwei_id), "display_name": "Konvoi <Kosovo>"},
    ])
    await _link(seite["id"])
    await _beitrag(seite["id"], aktion.convoy_id, T0)
    await _beitrag(seite["id"], aktion.convoy_id, T0)
    await _beitrag(seite["id"], zwei_id, T0)
    await presse.hinweise_senden(T0 + timedelta(seconds=1))
    html = gesendet[0][2]
    assert "Konvoi Albanien: 2" in html
    assert "Konvoi &lt;Kosovo&gt;: 1" in html and "<Kosovo>" not in html
    async with AsyncSessionLocal() as db:
        from app.models.convoy import Convoy as C
        await db.delete(await db.get(C, zwei_id))
        await db.commit()


async def test_kein_hinweis_wenn_schon_entschieden(client, aktion, versand):
    gesendet, _ = versand
    seite = await seite_anlegen(client, aktion)
    lid, _t = await _link(seite["id"])
    await _beitrag(seite["id"], aktion.convoy_id, T0, status="freigegeben")
    await _beitrag(seite["id"], aktion.convoy_id, T0, status="abgelehnt")
    assert await presse.hinweise_senden(T0 + timedelta(minutes=20)) == 0
    assert gesendet == []
    assert await _hinweis_at(lid) is None


async def test_gesperrte_adresse_uebersprungen(client, aktion, versand):
    gesendet, fehler = versand
    seite = await seite_anlegen(client, aktion)
    lid, _t = await _link(seite["id"], emails=("weg@example.org", "da@example.org"))
    fehler["weg@example.org"] = email_svc.AdresseGesperrt("weg@example.org", "bounced")
    await _beitrag(seite["id"], aktion.convoy_id, T0)
    assert await presse.hinweise_senden(T0 + timedelta(seconds=1)) == 1
    assert [g[0] for g in gesendet] == ["da@example.org"]
    assert await _hinweis_at(lid) is not None


async def test_smtp_ausfall_versucht_es_noch_einmal(client, aktion, versand):
    gesendet, fehler = versand
    seite = await seite_anlegen(client, aktion)
    lid, _t = await _link(seite["id"])
    fehler["presse@example.org"] = RuntimeError("SMTP down")
    await _beitrag(seite["id"], aktion.convoy_id, T0)
    assert await presse.hinweise_senden(T0 + timedelta(seconds=1)) == 0
    assert await _hinweis_at(lid) is None
    fehler.clear()
    assert await presse.hinweise_senden(T0 + timedelta(seconds=61)) == 1


async def test_gesperrter_link_bekommt_nichts(client, aktion, versand):
    gesendet, _ = versand
    seite = await seite_anlegen(client, aktion)
    await _link(seite["id"], revoked_at=T0)
    await _link(seite["id"], expires_at=T0 - timedelta(hours=1))
    await _beitrag(seite["id"], aktion.convoy_id, T0)
    assert await presse.hinweise_senden(T0 + timedelta(minutes=20)) == 0
    assert gesendet == []


async def test_link_ohne_adressen_bekommt_nichts(client, aktion, versand):
    gesendet, _ = versand
    seite = await seite_anlegen(client, aktion)
    lid, _t = await _link(seite["id"], emails=())
    await _beitrag(seite["id"], aktion.convoy_id, T0)
    assert await presse.hinweise_senden(T0 + timedelta(minutes=20)) == 0
    assert await _hinweis_at(lid) is None


async def test_kein_text_raw_und_kein_absender_in_mail(client, aktion, versand):
    gesendet, _ = versand
    seite = await seite_anlegen(client, aktion)
    await _link(seite["id"])
    await _beitrag(
        seite["id"], aktion.convoy_id, T0, text_raw="GEHEIMER-ROHTEXT",
        text_public="OEFFENTLICHER-TEXT", sender_name="Fahrer Hans Muster",
    )
    await presse.hinweise_senden(T0 + timedelta(seconds=1))
    _an, betreff, html = gesendet[0]
    for verboten in ("GEHEIMER-ROHTEXT", "OEFFENTLICHER-TEXT", "Hans", "Muster"):
        assert verboten not in html and verboten not in betreff


def test_hinweis_mail_escaped_titel():
    seite = PublicTracker(title="A <b>&</b>")
    betreff, html = presse.hinweis_mail(seite, {"K <i>": 1})
    assert "<b>" not in html and "<i>" not in html
    assert betreff.startswith("„1 Beitrag wartet auf Freigabe – ")


def test_hinweis_mail_einzahl_und_mehrzahl():
    seite = PublicTracker(title="Seite")
    betreff, html = presse.hinweis_mail(seite, {"Konvoi A": 1})
    assert betreff == "„1 Beitrag wartet auf Freigabe – Seite“"
    assert "Konvoi A: 1" in html and "um ihn freizugeben" in html
    betreff, html = presse.hinweis_mail(seite, {"Konvoi A": 1, "Konvoi B": 1})
    assert betreff == "„2 Beiträge warten auf Freigabe – Seite“"
    assert "um sie freizugeben" in html


async def test_schleife_ueberlebt_datenbankfehler(monkeypatch):
    import asyncio

    aufrufe = {"connect": 0, "senden": 0}

    class _Kaputt:
        def connect(self):
            aufrufe["connect"] += 1
            raise OSError("DB weg")

    monkeypatch.setattr(presse, "engine", _Kaputt())

    async def _senden(jetzt=None):
        aufrufe["senden"] += 1
        return 0

    monkeypatch.setattr(presse, "hinweise_senden", _senden)
    task = asyncio.create_task(presse.presse_hinweis_schleife(intervall=0.01))
    await asyncio.sleep(0.1)
    assert not task.done()
    assert aufrufe["connect"] >= 2
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_schleife_sendet_nach_einmaligem_fehler(monkeypatch):
    import asyncio

    from app.database import engine as echt

    aufrufe = {"connect": 0, "senden": 0}

    class _Einmal:
        def connect(self):
            aufrufe["connect"] += 1
            if aufrufe["connect"] == 1:
                raise OSError("DB-Schluckauf")
            return echt.connect()

    monkeypatch.setattr(presse, "engine", _Einmal())

    async def _senden(jetzt=None):
        aufrufe["senden"] += 1
        return 0

    monkeypatch.setattr(presse, "hinweise_senden", _senden)
    task = asyncio.create_task(presse.presse_hinweis_schleife(intervall=0.01))
    await asyncio.sleep(0.3)
    assert aufrufe["senden"] >= 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_foto_link_waehrend_der_bildverarbeitung_nicht_verschluckt(client, aktion, versand):
    gesendet, _ = versand
    seite = await seite_anlegen(client, aktion)
    await _link(seite["id"])
    await _beitrag(seite["id"], aktion.convoy_id, T0 - timedelta(minutes=10))
    assert await presse.hinweise_senden(T0) == 1
    # Eingang vor der Mail, sichtbar erst danach.
    await _beitrag(seite["id"], aktion.convoy_id, T0 - timedelta(minutes=1), quelle="foto_link")
    assert await presse.hinweise_senden(T0 + timedelta(minutes=16)) == 1
    assert "„2 Beiträge" in gesendet[1][1]


async def test_foto_link_marge_wiederholt_nicht_endlos(client, aktion, versand):
    seite = await seite_anlegen(client, aktion)
    await _link(seite["id"])
    await _beitrag(seite["id"], aktion.convoy_id, T0 - timedelta(seconds=30), quelle="foto_link")
    verschickt = [await presse.hinweise_senden(T0 + timedelta(minutes=16 * i)) for i in range(5)]
    # Einmal die Mail, höchstens eine zusätzliche wegen der Marge, dann Ruhe.
    assert verschickt == [1, 1, 0, 0, 0]


async def test_marge_gilt_nur_fuer_foto_link(client, aktion, versand):
    seite = await seite_anlegen(client, aktion)
    await _link(seite["id"])
    await _beitrag(seite["id"], aktion.convoy_id, T0 - timedelta(seconds=30))
    assert await presse.hinweise_senden(T0) == 1
    assert await presse.hinweise_senden(T0 + timedelta(minutes=16)) == 0
