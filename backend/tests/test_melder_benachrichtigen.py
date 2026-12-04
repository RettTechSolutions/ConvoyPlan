"""Der Melder erfährt per Mail, was aus seiner Meldung wird.

Regeln ohne Datenbank und SMTP zuerst (``services/melder_benachrichtigung.py``),
danach durch die App mit echter Datenbank und gestelltem Versand.
Design: docs/superpowers/specs/2026-12-04-melder-benachrichtigen-design.md
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.config import settings
from app.models.feedback import FeedbackReport
from app.services import melder_benachrichtigung as mb

JETZT = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def hosting(monkeypatch):
    monkeypatch.setattr(settings, "instance_mode", "hosting")


@pytest.fixture
def selfhost(monkeypatch):
    monkeypatch.setattr(settings, "instance_mode", "selfhost")


def _bericht(**felder) -> FeedbackReport:
    werte = dict(
        id=uuid.uuid4(),
        kind="bug",
        title="Route rechnet nicht neu",
        description="Nach dem Speichern bleibt die alte Route stehen.",
        status="neu",
        reporter_email="melder@feuerwehr-beispiel.de",
        benachrichtigen=True,
    )
    werte.update(felder)
    return FeedbackReport(**werte)


# ── Regeln ───────────────────────────────────────────────────────────────────


def test_relevanter_stand_gesichtet_ohne_antwort_ist_none():
    assert mb.relevanter_stand("gesichtet", None) is None
    assert mb.relevanter_stand("neu", "  ") is None


def test_relevanter_stand_erledigt():
    assert mb.relevanter_stand("erledigt", None) == "erledigt:-"


def test_antwort_allein_reicht():
    stand = mb.relevanter_stand("gesichtet", "Danke!")
    assert stand is not None and stand.startswith("-:")
    assert stand != mb.relevanter_stand("gesichtet", "Danke, erledigt!")


def test_alle_relevanten_status():
    assert mb.MELDEN_BEI == ("geplant", "in_arbeit", "erledigt", "abgelehnt", "duplikat")


def test_vormerken_setzt_wartezeit(hosting):
    b = _bericht(status="geplant", benachrichtigung_fehler="gesperrt")
    mb.vormerken(b, JETZT)
    assert b.benachrichtigung_faellig_at == JETZT + timedelta(minutes=5)
    assert b.benachrichtigung_fehler is None
    assert mb.zustand(b) == "vorgemerkt"


def test_vormerken_gleicher_stand_nicht(hosting):
    b = _bericht(status="geplant", benachrichtigt_stand=mb.relevanter_stand("geplant", None))
    mb.vormerken(b, JETZT)
    assert b.benachrichtigung_faellig_at is None


def test_vormerken_zurueck_auf_neu_hebt_auf(hosting):
    b = _bericht(status="geplant")
    mb.vormerken(b, JETZT)
    b.status = "neu"
    mb.vormerken(b, JETZT)
    assert b.benachrichtigung_faellig_at is None


def test_abbestellt_und_ohne_adresse(hosting):
    a = _bericht(status="erledigt", benachrichtigen=False)
    mb.vormerken(a, JETZT)
    assert a.benachrichtigung_faellig_at is None
    assert mb.zustand(a) == "abbestellt"

    o = _bericht(status="erledigt", reporter_email=None)
    mb.vormerken(o, JETZT)
    assert o.benachrichtigung_faellig_at is None
    assert mb.zustand(o) == "keine_adresse"


def test_selfhost_merkt_nichts_vor(selfhost):
    b = _bericht(status="erledigt")
    mb.vormerken(b, JETZT)
    assert b.benachrichtigung_faellig_at is None
    assert mb.zustand(b) == "aus"


def test_zustand_gesendet_und_fehler(hosting):
    assert mb.zustand(_bericht(benachrichtigt_at=JETZT)) == "gesendet"
    assert mb.zustand(_bericht(benachrichtigt_at=JETZT, benachrichtigung_fehler="unzustellbar")) == "unzustellbar"
    assert mb.zustand(_bericht()) == "keine"


# ── Durch die App: Portal merkt vor, die Schleife versendet ───────────────────

from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import delete, select  # noqa: E402

from app.database import AsyncSessionLocal, engine  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services import email as email_svc  # noqa: E402
from tests.aktionsseite_fixtures import _token, h  # noqa: E402


@pytest.fixture
async def portal():
    """Superadmin, Client und eine gespeicherte Meldung; danach aufgeräumt."""
    from app.main import app

    # Verbindungen aus einem früheren Test hängen an dessen Event-Loop.
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        admin = User(email=f"mb-su-{uuid.uuid4().hex[:8]}@test.invalid", hashed_password="x", is_superadmin=True)
        bericht = _bericht(admin_note="intern: Kunde nervt")
        db.add_all([admin, bericht])
        await db.commit()
        token = _token(admin.id, admin.token_version, is_superadmin=True)
        ids = (admin.id, bericht.id)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client, h(token), ids[1]
    async with AsyncSessionLocal() as db:
        await db.execute(delete(FeedbackReport).where(FeedbackReport.id == ids[1]))
        await db.execute(delete(User).where(User.id == ids[0]))
        await db.commit()
    await engine.dispose()


@pytest.fixture
def versand(monkeypatch):
    """Stellt `_send_html_email`; sammelt (Empfänger, Betreff, HTML)."""
    gesendet: list[tuple[str, str, str]] = []
    fehler: list[Exception] = []

    async def _send(db, empfaenger, betreff, html_body, app_name="ConvoyPlan"):
        if fehler:
            raise fehler[0]
        gesendet.append((empfaenger, betreff, html_body))

    monkeypatch.setattr(email_svc, "_send_html_email", _send)
    return gesendet, fehler


async def _patch(portal, **koerper) -> dict:
    client, kopf, bid = portal
    resp = await client.patch(f"/api/admin/feedback/{bid}", json=koerper, headers=kopf)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _versenden(minuten: float) -> int:
    async with AsyncSessionLocal() as db:
        return await mb.versenden_faellige(db, jetzt=datetime.now(timezone.utc) + timedelta(minutes=minuten))


async def _zeile(bid) -> FeedbackReport:
    async with AsyncSessionLocal() as db:
        return (await db.execute(select(FeedbackReport).where(FeedbackReport.id == bid))).scalar_one()


async def test_patch_merkt_vor(hosting, portal, versand):
    daten = await _patch(portal, status="geplant")
    assert daten["benachrichtigung"] == "vorgemerkt"
    assert daten["benachrichtigung_faellig_at"]
    assert versand[0] == []


async def test_versenden_nach_wartezeit(hosting, portal, versand):
    await _patch(portal, status="geplant")
    assert await _versenden(6) == 1
    (empfaenger, betreff, html_body), = versand[0]
    assert empfaenger == "melder@feuerwehr-beispiel.de"
    assert "Route rechnet nicht neu" in betreff
    assert "eingeplant" in html_body
    assert "Kunde nervt" not in html_body
    assert "<a " not in html_body
    assert "nicht gelesen" in html_body
    zeile = await _zeile(portal[2])
    assert mb.zustand(zeile) == "gesendet"


async def test_vor_wartezeit_nichts(hosting, portal, versand):
    await _patch(portal, status="geplant")
    assert await _versenden(4) == 0
    assert versand[0] == []


async def test_umklicken_ergibt_eine_mail(hosting, portal, versand):
    await _patch(portal, status="geplant")
    await _patch(portal, status="neu")
    await _patch(portal, status="geplant")
    assert await _versenden(6) == 1
    assert len(versand[0]) == 1 and "eingeplant" in versand[0][0][2]


async def test_zurueckgestellt_mailt_nicht(hosting, portal, versand):
    await _patch(portal, status="erledigt")
    await _patch(portal, status="gesichtet")
    assert await _versenden(6) == 0


async def test_notiz_allein_mailt_nicht(hosting, portal, versand):
    await _patch(portal, status="erledigt")
    await _versenden(6)
    daten = await _patch(portal, admin_note="noch eine Notiz")
    assert daten["benachrichtigung"] == "gesendet"
    assert await _versenden(12) == 0
    assert len(versand[0]) == 1


async def test_antwort_wird_gemailt(hosting, portal, versand):
    daten = await _patch(portal, status="gesichtet", antwort="  Behoben in 2026.12  ")
    assert daten["antwort"] == "Behoben in 2026.12"
    await _versenden(6)
    assert "Behoben in 2026.12" in versand[0][0][2]


async def test_antwort_wird_escaped(hosting, portal, versand):
    await _patch(portal, antwort="<script>x</script>")
    await _versenden(6)
    assert "<script>" not in versand[0][0][2]


async def test_leere_antwort_loescht(hosting, portal, versand):
    await _patch(portal, antwort="Hallo")
    daten = await _patch(portal, antwort="")
    assert daten["antwort"] is None


async def test_gesperrte_adresse(hosting, portal, versand):
    versand[1].append(email_svc.AdresseGesperrt("melder@feuerwehr-beispiel.de", "hart"))
    await _patch(portal, status="erledigt")
    assert await _versenden(6) == 0
    zeile = await _zeile(portal[2])
    assert mb.zustand(zeile) == "gesperrt"
    versand[1].clear()
    assert await _versenden(60) == 0


async def test_unzustellbare_adresse(hosting, portal, versand, monkeypatch):
    from app.services import email_plausibel

    async def _nein(adresse):
        return email_plausibel.Befund(ok=False, grund="kein_mx")

    monkeypatch.setattr(email_plausibel, "zustellbar", _nein)
    await _patch(portal, status="erledigt")
    assert await _versenden(6) == 0
    assert mb.zustand(await _zeile(portal[2])) == "unzustellbar"


async def test_smtp_fehler_bleibt_vorgemerkt(hosting, portal, versand):
    versand[1].append(ValueError("SMTP nicht konfiguriert"))
    await _patch(portal, status="erledigt")
    assert await _versenden(6) == 0
    assert mb.zustand(await _zeile(portal[2])) == "vorgemerkt"


async def test_nach_frist_aufgegeben(hosting, portal, versand):
    versand[1].append(ValueError("SMTP nicht konfiguriert"))
    await _patch(portal, status="erledigt")
    assert await _versenden(8 * 24 * 60) == 0
    assert mb.zustand(await _zeile(portal[2])) == "aufgegeben"


async def test_selfhost_patch_ohne_vormerkung(selfhost, portal, versand):
    daten = await _patch(portal, status="erledigt")
    assert daten["benachrichtigung"] == "aus"
    assert await _versenden(6) == 0


# ── Nachbesserungen aus dem Review ───────────────────────────────────────────


@pytest.mark.parametrize(
    "adresse",
    ["a@x.de, b@y.de", "a@x.de;b@y.de", "Max <a@x.de>", "a@x.de b@y.de", "a@b@x.de", "ohne-at", "a@x.de\nBcc: b@y.de"],
)
def test_nur_eine_einzelne_adresse(adresse):
    assert mb.einzelne_adresse(adresse) is False


def test_einzelne_adresse_ok():
    assert mb.einzelne_adresse("melder@feuerwehr-beispiel.de") is True


async def test_mehrere_empfaenger_werden_nicht_angeschrieben(hosting, portal, versand):
    async with AsyncSessionLocal() as db:
        zeile = (await db.execute(select(FeedbackReport).where(FeedbackReport.id == portal[2]))).scalar_one()
        zeile.reporter_email = "a@x.de, b@y.de"
        await db.commit()
    await _patch(portal, status="abgelehnt")
    assert await _versenden(6) == 0
    assert versand[0] == []
    assert mb.zustand(await _zeile(portal[2])) == "unzustellbar"


def test_status_zurueck_nach_gemailter_antwort_mailt_nicht(hosting):
    b = _bericht(status="geplant", antwort="H")
    b.benachrichtigt_stand = mb.zu_melden(b.status, b.antwort, None)
    for status, antwort in (("gesichtet", "H"), ("neu", "H"), ("geplant", "H"), ("geplant", None), ("geplant", "  H ")):
        b.status, b.antwort = status, antwort
        mb.vormerken(b, JETZT)
        assert b.benachrichtigung_faellig_at is None, (status, antwort)


def test_neuer_status_oder_neue_antwort_mailt(hosting):
    b = _bericht(status="geplant", antwort="H")
    b.benachrichtigt_stand = mb.zu_melden(b.status, b.antwort, None)
    b.status = "erledigt"
    mb.vormerken(b, JETZT)
    assert b.benachrichtigung_faellig_at is not None
    b.status, b.antwort = "geplant", "Neu"
    mb.vormerken(b, JETZT)
    assert b.benachrichtigung_faellig_at is not None


async def test_antwort_dann_gesichtet_eine_mail(hosting, portal, versand):
    await _patch(portal, status="geplant", antwort="H")
    await _versenden(6)
    await _patch(portal, status="gesichtet")
    assert await _versenden(12) == 0
    assert len(versand[0]) == 1


def test_demo_meldung_wird_nicht_angeschrieben(hosting):
    b = _bericht(status="erledigt", is_demo=True, reporter_email="demo-ab12@demo.local")
    mb.vormerken(b, JETZT)
    assert b.benachrichtigung_faellig_at is None
    assert mb.zustand(b) == "keine_adresse"


async def test_jede_mail_wird_einzeln_festgeschrieben(hosting, portal, versand, monkeypatch):
    """Ein Abbruch nach der ersten Mail darf sie beim nächsten Lauf nicht wiederholen."""
    await _patch(portal, status="erledigt")
    async with AsyncSessionLocal() as db:
        zweite = _bericht(status="erledigt", title="Zweite Meldung")
        zweite.benachrichtigung_faellig_at = datetime.now(timezone.utc)
        db.add(zweite)
        await db.commit()
        zweite_id = zweite.id
    try:
        echt = mb._senden_ergebnis_schreiben
        aufrufe = []

        async def _nach_erster_abbrechen(*a, **k):
            await echt(*a, **k)
            aufrufe.append(1)
            if len(aufrufe) == 1:
                raise RuntimeError("Neustart mitten im Stapel")

        monkeypatch.setattr(mb, "_senden_ergebnis_schreiben", _nach_erster_abbrechen)
        with pytest.raises(RuntimeError):
            await _versenden(6)
        monkeypatch.setattr(mb, "_senden_ergebnis_schreiben", echt)
        await _versenden(6 + 15)
        # Je Meldung genau eine Mail, keine doppelt.
        assert sorted(e[1] for e in versand[0]) == sorted(
            ["Ihre Meldung: Route rechnet nicht neu", "Ihre Meldung: Zweite Meldung"]
        )
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(FeedbackReport).where(FeedbackReport.id == zweite_id))
            await db.commit()


async def test_versand_haelt_keine_zeilensperre(hosting, portal, versand, monkeypatch):
    """Während die Mail hinausgeht, kann der Admin speichern (keine Sperre über SMTP)."""
    await _patch(portal, status="erledigt")
    gespeichert = []

    async def _langsam(db, empfaenger, betreff, html_body, app_name="ConvoyPlan"):
        import asyncio

        async with AsyncSessionLocal() as andere:
            zeile = (
                await andere.execute(
                    select(FeedbackReport).where(FeedbackReport.id == portal[2]).with_for_update(nowait=True)
                )
            ).scalar_one()
            zeile.admin_note = "während des Versands"
            await andere.commit()
            gespeichert.append(True)
        await asyncio.sleep(0)

    monkeypatch.setattr(email_svc, "_send_html_email", _langsam)
    assert await _versenden(6) == 1
    assert gespeichert == [True]


def test_meldedatum_in_deutscher_ortszeit():
    """Kurz nach Mitternacht gemeldet: UTC wäre noch der Vortag."""
    from datetime import datetime, timezone

    from app.services.email import _meldedatum

    # 23:30 UTC im Winter = 00:30 MEZ, im Sommer 22:30 UTC = 00:30 MESZ
    assert _meldedatum(datetime(2026, 12, 3, 23, 30, tzinfo=timezone.utc)) == "04.12.2026"
    assert _meldedatum(datetime(2026, 7, 3, 22, 30, tzinfo=timezone.utc)) == "04.07.2026"
    assert _meldedatum(datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)) == "04.12.2026"


# ── Escaping: Titel, Name, Kennung und Antwort kommen vom Melder ────────────
# Über /api/feedback/eingang sogar von einer fremden Instanz, ohne Anmeldung.

BOESE = '<img src=x onerror="alert(1)">'


async def _rendern(monkeypatch, vorlage: tuple[str, str] | None = None, **werte):
    async def kein_branding(db):
        return {}

    async def vorlage_holen(db, subject_key, html_key, default_subject, default_html):
        return vorlage or (default_subject, default_html)

    monkeypatch.setattr(email_svc, "_get_branding_settings", kein_branding)
    monkeypatch.setattr(email_svc, "get_template", vorlage_holen)
    argumente = dict(
        recipient_name=None, titel="Titel", kennung="abc", status="erledigt",
        antwort=None, gemeldet_am=None,
    )
    argumente.update(werte)
    return await email_svc._render_feedback_status_email_async(None, **argumente)


@pytest.mark.parametrize("feld", ["recipient_name", "titel", "kennung", "antwort"])
async def test_jedes_feld_des_melders_wird_escaped(monkeypatch, feld):
    _, html_body = await _rendern(monkeypatch, **{feld: BOESE})
    assert "<img" not in html_body
    assert "&lt;img src=x onerror=&quot;alert(1)&quot;&gt;" in html_body


async def test_betreff_ohne_zeilenumbruch(monkeypatch):
    """Ein Umbruch im Titel ließe den Versand an HeaderParseError scheitern —
    sieben Tage Wiederholung, dann aufgegeben. Injizieren lässt sich nichts."""
    from email.mime.multipart import MIMEMultipart

    betreff, _ = await _rendern(monkeypatch, titel="Route\r\nBcc: opfer@example.org\n  weg")
    assert "\n" not in betreff and "\r" not in betreff
    assert betreff == "Ihre Meldung: Route Bcc: opfer@example.org weg"
    msg = MIMEMultipart("alternative")
    msg["Subject"] = betreff
    msg.as_string()  # wirft nicht


# ── Frist: läuft ab der ersten offenen Vormerkung ───────────────────────────


async def _vormerkung_zurueckdatieren(bid, tage: int) -> None:
    async with AsyncSessionLocal() as db:
        zeile = (await db.execute(select(FeedbackReport).where(FeedbackReport.id == bid))).scalar_one()
        zeile.benachrichtigung_vorgemerkt_at -= timedelta(days=tage)
        await db.commit()


async def test_speichern_waehrend_stoerung_verlaengert_die_frist_nicht(hosting, portal, versand):
    """Sechs Tage Mailserver-Störung, dann eine Notiz: aufgegeben wird trotzdem nach
    sieben Tagen ab der ersten Vormerkung, nicht sieben Tage ab der Notiz."""
    versand[1].append(ValueError("SMTP nicht konfiguriert"))
    await _patch(portal, status="erledigt")
    assert await _versenden(6) == 0
    await _vormerkung_zurueckdatieren(portal[2], 6)

    await _patch(portal, admin_note="intern, ändert nichts an der Mail")
    assert await _versenden(2 * 24 * 60) == 0
    assert mb.zustand(await _zeile(portal[2])) == "aufgegeben"


async def test_nach_dem_aufgeben_startet_eine_aenderung_neu(hosting, portal, versand):
    versand[1].append(ValueError("SMTP nicht konfiguriert"))
    await _patch(portal, status="erledigt")
    await _versenden(8 * 24 * 60)
    assert mb.zustand(await _zeile(portal[2])) == "aufgegeben"

    versand[1].clear()
    daten = await _patch(portal, antwort="Jetzt aber")
    assert daten["benachrichtigung"] == "vorgemerkt"
    assert await _versenden(6) == 1


# ── Vorlage: im Editor des Superadmins anpassbar (M-7) ──────────────────────


async def test_hinterlegte_vorlage_wird_benutzt(monkeypatch):
    betreff, html_body = await _rendern(
        monkeypatch,
        vorlage=("[{app_name}] {titel}", "<p>{gruss}</p><h1>{titel}</h1>{status_block}{antwort_block}<i>{kennung}</i>"),
        recipient_name="Max", titel="Karte <grau>", kennung="k-1", antwort="Behoben",
    )
    assert betreff == "[ConvoyPlan] Karte <grau>"  # Betreff ist Text, kein HTML
    assert "<h1>Karte &lt;grau&gt;</h1>" in html_body
    assert "Hallo Max," in html_body
    assert "ist erledigt." in html_body
    assert "Behoben" in html_body and "<i>k-1</i>" in html_body


async def test_vorlage_betreff_bleibt_einzeilig(monkeypatch):
    betreff, _ = await _rendern(monkeypatch, vorlage=("{titel}", "x"), titel="a\r\nBcc: b@example.org")
    assert "\n" not in betreff and "\r" not in betreff


async def test_wert_mit_platzhalter_wird_nicht_erneut_ersetzt(monkeypatch):
    """Der Titel kommt vom Melder; ein „{kennung}" darin bleibt Text."""
    _, html_body = await _rendern(monkeypatch, titel="{kennung}", kennung="geheim-nicht")
    assert "{kennung}" in html_body


# ── Dauerhaft abgelehnter Empfänger: nicht sieben Tage wiederholen (M-1) ─────


def _abgelehnt(code: int) -> Exception:
    import aiosmtplib

    return aiosmtplib.SMTPRecipientsRefused(
        [aiosmtplib.SMTPRecipientRefused(code, "mailbox unavailable", "melder@feuerwehr-beispiel.de")]
    )


async def test_empfaenger_dauerhaft_abgelehnt_ist_unzustellbar(hosting, portal, versand):
    versand[1].append(_abgelehnt(550))
    await _patch(portal, status="erledigt")
    assert await _versenden(6) == 0
    assert mb.zustand(await _zeile(portal[2])) == "unzustellbar"
    versand[1].clear()
    assert await _versenden(60) == 0  # nicht wiederholt


async def test_empfaenger_voruebergehend_abgelehnt_wird_wiederholt(hosting, portal, versand):
    versand[1].append(_abgelehnt(450))
    await _patch(portal, status="erledigt")
    assert await _versenden(6) == 0
    assert mb.zustand(await _zeile(portal[2])) == "vorgemerkt"
    versand[1].clear()
    assert await _versenden(60) == 1


async def test_anmeldung_am_mailserver_gescheitert_wird_wiederholt(hosting, portal, versand):
    """Ein Fehler der eigenen Instanz behebt der Admin — die Adresse stimmt."""
    import aiosmtplib

    versand[1].append(aiosmtplib.SMTPAuthenticationError(535, "authentication failed"))
    await _patch(portal, status="erledigt")
    assert await _versenden(6) == 0
    assert mb.zustand(await _zeile(portal[2])) == "vorgemerkt"
