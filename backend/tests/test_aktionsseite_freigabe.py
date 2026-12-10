"""Aktionsseite: Freigabe als Dienst — dieselben Regeln für Admin und Presse-Link.

Reine Logik auf Objekten im Speicher, ohne Datenbank.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.models.public_tracker import PublicTracker, PublicTrackerPost
from app.services import aktionsseite_freigabe as fg
from app.services import aktionsseite_telegram as tg

JETZT = datetime(2026, 12, 27, 15, 0, tzinfo=timezone.utc)
U = uuid.uuid4()


def _post(**kw) -> PublicTrackerPost:
    werte = dict(status="wartet", taken_at=JETZT - timedelta(minutes=5), public_since=None,
                 not_before=None, reviewed_by_telegram_id=42)
    werte.update(kw)
    return PublicTrackerPost(**werte)


def _seite(delay: int = 30) -> PublicTracker:
    return PublicTracker(delay_minutes=delay)


def _aendern(post, **kw):
    kw.setdefault("aktion", None)
    kw.setdefault("text_public", fg.LEER)
    kw.setdefault("not_before", fg.LEER)
    kw.setdefault("wer", fg.Pruefer(user_id=U))
    return fg.aendern(post, _seite(), jetzt=JETZT, **kw)


def test_freigeben_setzt_pruefer_und_leert_telegram():
    post = _post()
    ereignisse = _aendern(post, aktion="frei")
    assert post.status == "freigegeben"
    assert post.reviewed_by_user_id == U
    assert post.reviewed_by_telegram_id is None
    assert post.reviewed_at == JETZT
    assert ereignisse == [(tg.AUDIT_BEITRAG["frei"], {"von": "wartet"})]


def test_zweimal_freigeben_ist_409():
    post = _post()
    _aendern(post, aktion="frei")
    with pytest.raises(fg.FreigabeFehler) as e:
        _aendern(post, aktion="frei")
    assert e.value.status == 409
    assert e.value.detail == "Schon erledigt"


def test_termin_nach_oeffentlich_ist_409():
    post = _post(public_since=JETZT)
    with pytest.raises(fg.FreigabeFehler) as e:
        _aendern(post, not_before=JETZT + timedelta(hours=2))
    assert e.value.status == 409


def test_termin_ohne_zeitzone_ist_422():
    with pytest.raises(fg.FreigabeFehler) as e:
        _aendern(_post(), not_before=datetime(2026, 12, 28, 18, 0))
    assert e.value.status == 422


def test_termin_ueber_sieben_tage_ist_422():
    with pytest.raises(fg.FreigabeFehler) as e:
        _aendern(_post(), not_before=JETZT + timedelta(days=8))
    assert e.value.status == 422


def test_termin_vor_regelzeit_wird_none():
    post = _post(not_before=JETZT + timedelta(hours=3))
    ereignisse = _aendern(post, not_before=JETZT - timedelta(minutes=1))
    assert post.not_before is None
    assert ereignisse == [(tg.AUDIT_TERMIN, {"not_before": None})]


def test_termin_spaeter_wird_gesetzt_und_none_loescht():
    post = _post()
    spaeter = JETZT + timedelta(hours=3)
    _aendern(post, not_before=spaeter)
    assert post.not_before == spaeter
    _aendern(post, not_before=None)
    assert post.not_before is None


def test_text_setzt_edited_flag():
    post = _post()
    ereignisse = _aendern(post, text_public="Hallo")
    assert post.text_public == "Hallo"
    assert post.text_edited_by_presse is True
    assert ereignisse == [(tg.AUDIT_TEXT, {})]


def test_ablehnen_leert_public_since():
    post = _post(public_since=JETZT)
    _aendern(post, aktion="ablehnen")
    assert post.status == "abgelehnt"
    assert post.public_since is None


def test_nichts_uebergeben_aendert_nichts():
    post = _post()
    assert _aendern(post) == []
    assert post.status == "wartet"


def test_freigeben_durch_presse_link_setzt_nur_den_link():
    link = uuid.uuid4()
    post = _post(reviewed_by_user_id=U)
    _aendern(post, aktion="frei", wer=fg.Pruefer(presse_link_id=link))
    assert post.reviewed_by_presse_link_id == link
    assert post.reviewed_by_user_id is None
    assert post.reviewed_by_telegram_id is None


def test_freigeben_durch_konto_leert_den_link():
    post = _post(reviewed_by_presse_link_id=uuid.uuid4())
    _aendern(post, aktion="frei")
    assert post.reviewed_by_user_id == U
    assert post.reviewed_by_presse_link_id is None
