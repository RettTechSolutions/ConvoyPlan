"""Wer ist an Bord, seit wann, und wo ist er ungefähr — die Regel ohne Datenbank.

Zusagen: ohne Beleg niemand an Bord, eine echte Position gewinnt immer, und eine
falsche Schätzung heilt mit der nächsten Position."""
from datetime import datetime, timedelta, timezone

import pytest

from app.services import ueberfahrt as u

# Route nach Osten: 0–1° Land, 1–3° See (~143 km), 3–4° Land.
COORDS = [[lon / 10, 50.0] for lon in range(0, 41)]
AB = datetime(2026, 12, 28, 20, 0, tzinfo=timezone.utc)
H = timedelta(hours=1)
M = timedelta(minutes=1)


def _faehre(von=10, bis=30, coords=COORDS):
    from app.services.faehre import _kumuliert

    cum = _kumuliert(coords)
    return {
        "km": round(cum[von] / 1000, 1), "von_m": round(cum[von]), "bis_m": round(cum[bis]),
        "laenge_km": round((cum[bis] - cum[von]) / 1000, 1), "dauer_s": 8 * 3600,
        "lat": coords[von][1], "lon": coords[von][0],
        "ziel_lat": coords[bis][1], "ziel_lon": coords[bis][0], "geschaetzt": False,
    }


def _ueberfahrten(ab=AB, dauer_s=8 * 3600):
    ue = u.aufbauen([_faehre()], COORDS, [], lambda m: None)
    ue[0].ab, ue[0].dauer_s = ab, dauer_s
    return ue


def _fix(t, lon, lat=50.0):
    return u.Fix(t, lat, lon)


def test_am_hafen_still_und_abfahrt_vorbei_ist_an_bord():
    st = u.stand(_ueberfahrten(), _fix(AB - 30 * M, 1.0), None, AB + 2 * H)
    assert st.nr == 0 and st.geschaetzt and st.quelle == "automatisch"
    assert (st.ab, st.an) == (AB, AB + 8 * H)
    assert st.anteil == pytest.approx(0.25)
    lat, lon = _ueberfahrten()[0].linie.bei(st.anteil)
    assert (lat, lon) == (pytest.approx(50.0), pytest.approx(1.5, abs=0.01))


@pytest.mark.parametrize("fix, jetzt", [
    (_fix(AB - 30 * M, 1.0), AB - M),              # noch nicht abgefahren
    (_fix(AB + H - M, 1.0), AB + H),               # sendet am Hafen: noch da
    (_fix(AB - H, 0.5), AB + H),                   # weit vor dem Hafen verstummt
    (_fix(AB + 9 * H, 3.0), AB + 10 * H),          # am Zielhafen
    (_fix(AB + 9 * H, 3.5), AB + 10 * H),          # dahinter an Land
    (_fix(AB - 30 * M, 1.0), AB + 21 * H),         # seit mehr als 12 h überfällig
    (None, AB + H),                                # nie gesendet
])
def test_nicht_an_bord(fix, jetzt):
    assert u.stand(_ueberfahrten(), fix, None, jetzt) is None


def test_position_am_hafen_nach_der_abfahrtszeit_schiebt_die_abfahrt():
    st = u.stand(_ueberfahrten(), _fix(AB + H, 1.0), None, AB + 3 * H)
    assert st.ab == AB + H and st.anteil == pytest.approx(0.25)


def test_position_auf_see_eicht_die_schaetzung():
    # Zur Hälfte nach 6 statt 4 Stunden: Das Schiff ist zwei Stunden später dran.
    st = u.stand(_ueberfahrten(), _fix(AB + 6 * H, 2.0), None, AB + 7 * H)
    assert st.geschaetzt
    assert abs(st.an - (AB + 10 * H)) < 5 * M


def test_frische_position_auf_see_ist_an_bord_aber_nicht_geschaetzt():
    st = u.stand(_ueberfahrten(ab=None), _fix(AB, 2.0), None, AB + M)
    assert st is not None and not st.geschaetzt


def test_kuestenstrasse_neben_der_faehrlinie_ist_nicht_auf_see():
    # Hinter dem Zielhafen führt die Route an der Küste zurück, 5 km neben der Linie.
    coords = [*COORDS[:31], *[[lon / 10, 50.045] for lon in range(30, 14, -1)]]
    ue = u.aufbauen([_faehre(coords=coords)], coords, [], lambda m: AB)
    assert u.stand(ue, _fix(AB + 12 * H, 2.0, 50.045), None, AB + 12 * H + M) is None


def test_ueberfaellig_erst_nach_einer_viertelstunde():
    fix = _fix(AB - M, 1.0)
    assert not u.stand(_ueberfahrten(), fix, None, AB + 8 * H + 10 * M).ueberfaellig
    st = u.stand(_ueberfahrten(), fix, None, AB + 8 * H + 20 * M)
    assert st.ueberfaellig and st.anteil == 1.0


def _von_hand(an_bord, ab=None):
    f = _faehre()
    return {**{k: f[k] for k in u.HAEFEN}, "an_bord": an_bord, "ab": ab}


def test_von_hand_an_bord_mit_eigener_abfahrt():
    # Weit vor dem Hafen verstummt — automatisch ginge das nicht. 23:00 deutscher Zeit = 22:00 UTC.
    st = u.stand(_ueberfahrten(), _fix(AB - H, 0.5), _von_hand(True, "2026-12-28T23:00"), AB + 4 * H)
    assert st.quelle == "manuell" and st.ab == AB + 2 * H and st.anteil == pytest.approx(0.25)


def test_von_hand_nicht_an_bord_schlaegt_die_automatik():
    assert u.stand(_ueberfahrten(), _fix(AB - M, 1.0), _von_hand(False), AB + 2 * H) is None


def test_position_an_land_dahinter_beendet_auch_die_eintragung_von_hand():
    fix = _fix(AB + 9 * H, 3.5)
    assert u.stand(_ueberfahrten(), fix, _von_hand(True, "2026-12-28T21:00"), AB + 9 * H + M) is None


def test_nach_der_rueckfahrt_nicht_wieder_an_bord_der_hinfahrt():
    hin = [[lon / 10, 50.0] for lon in range(0, 41)]
    coords = hin + hin[::-1]
    faehren = [_faehre(10, 30, coords), _faehre(51, 71, coords)]
    ab = {0: AB, 1: AB + 48 * H}
    ue = u.aufbauen(faehren, coords, [], lambda m: None)
    for x in ue:
        x.ab = ab[x.nr]
    # Zurück am ersten Hafen, dann still.
    fix = _fix(AB + 57 * H, 1.0)
    assert u.stand(ue, fix, None, AB + 58 * H) is None
    # Auf der Rückfahrt gilt die zweite Überfahrt.
    assert u.stand(ue, _fix(AB + 47 * H, 3.0), None, AB + 50 * H).nr == 1


def test_kurze_faehre_wird_nicht_geschaetzt():
    assert u.stand(_ueberfahrten(dauer_s=300), _fix(AB - M, 1.0), None, AB + 3 * M) is None


def test_angaben_finden_ihre_ueberfahrt_nach_neuer_route_wieder():
    f = _faehre()
    angabe = {**{k: f[k] for k in u.HAEFEN}, "art": "autozug", "name": "Sylt Shuttle",
              "ab": "2026-12-28T21:00", "an": "2026-12-28T22:00"}
    # Neue Route: Die Kantenpunkte liegen ein paar hundert Meter anders.
    neu = {**f, "lat": f["lat"] + 0.004, "von_m": f["von_m"] + 700}
    ue = u.aufbauen([neu], COORDS, [angabe], lambda m: None)
    assert (ue[0].art, ue[0].name, ue[0].dauer_s, ue[0].ab) == ("autozug", "Sylt Shuttle", 3600, AB)
    assert ue[0].ab_quelle == "eingetragen"
    # Eine andere Fähre bekommt sie nicht.
    ue = u.aufbauen([{**f, "ziel_lon": 9.0}], COORDS, [angabe], lambda m: AB)
    assert ue[0].name is None and ue[0].ab_quelle == "zeitplan"
