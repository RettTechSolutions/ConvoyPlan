"""Aktionsseite: Funklöcher des gezeigten Fahrzeugs füllen die anderen.

Ein Konvoi fährt gemeinsam. Reißt der Empfang des Fahrzeugs ab, das ihn
vertritt, wissen die übrigen, wo er war — für die Linie und für die Fotos.
Der Schutz eines Halts und die Verzögerung dürfen dabei nicht leiden.
"""
from datetime import datetime, timedelta, timezone

from app.services import aktionsseite as a
from app.services.positionsverlauf import abstand_m

T0 = datetime(2026, 12, 26, 8, 0, tzinfo=timezone.utc)
MIN = timedelta(minutes=1)
SCHLUESSEL = b"test-seite:test-konvoi"


def _ort(x: float) -> tuple[float, float]:
    """Kurvige Straße nach Osten, damit eine Gerade auffällt."""
    knick = x % 0.4
    return 48.5 + (knick if knick < 0.2 else 0.4 - knick), 12.0 + x


def _fahrt(minuten, versatz=0, halt_bei=None, halt_min=0, ab=0):
    """Ein Punkt je Minute; ``versatz`` Minuten hinter der Spitze."""
    punkte = []
    for m in range(ab, minuten):
        f = m - versatz
        if halt_bei is not None and f > halt_bei:
            f = max(halt_bei, f - halt_min)
        punkte.append(a.Punkt(T0 + m * MIN, *_ort(max(f, 0) * 0.01)))
    return punkte


def _ohne(punkte, von, bis):
    return [p for p in punkte if not T0 + von * MIN < p.t < T0 + bis * MIN]


def _kand(*verlaeufe):
    return [a.Kandidat(i == 0, i, v) for i, v in enumerate(verlaeufe)]


def _groesste_luecke(trail):
    return max(abstand_m(p[1], p[0], q[1], q[0]) for p, q in zip(trail, trail[1:]))


def _weg_von(punkte, wahr):
    return max(min(abstand_m(p.lat, p.lon, w.lat, w.lon) for w in wahr) for p in punkte)


def test_loch_wird_mit_dem_naechsten_fahrzeug_gefuellt():
    wahr = _fahrt(150)
    spitze = _ohne(wahr, 30, 100)
    stand = a.konvoi(_kand(spitze, _fahrt(150, versatz=4)), wahr[-1].t, None)
    assert stand["status"] == "unterwegs"
    assert stand["holes"] == [] and a.linie_mit_loechern(
        a.lage(_kand(spitze, _fahrt(150, versatz=4)), wahr[-1].t, None).punkte
    )[1] == []
    # Ohne das zweite Fahrzeug bleibt die Gerade.
    allein = a.konvoi(_kand(spitze), wahr[-1].t, None)
    assert _groesste_luecke(allein["trail"]) > 40_000
    assert stand["driven_km"] > allein["driven_km"]


def test_gefuellte_punkte_stehen_dort_wo_die_spitze_zu_dieser_zeit_war():
    """Der Zeitabstand der Fahrzeuge ist herausgerechnet, sonst läge ein Foto
    um die Länge der Kolonne daneben."""
    wahr = _fahrt(150)
    for versatz in (-12, 4, 12):
        lg = a.lage(_kand(_ohne(wahr, 30, 100), _fahrt(150, versatz=versatz)), wahr[-1].t, None)
        zeiten = [p.t for p in lg.punkte]
        assert zeiten == sorted(zeiten)
        je_zeit = {p.t: p for p in wahr}
        for p in lg.punkte:
            w = min(je_zeit, key=lambda t: abs(t - p.t))
            assert abstand_m(p.lat, p.lon, je_zeit[w].lat, je_zeit[w].lon) < 5_000


def test_foto_aus_dem_funkloch_liegt_wo_der_konvoi_war():
    wahr = _fahrt(150)
    kand = _kand(_ohne(wahr, 30, 100), _fahrt(150, versatz=4))
    pos = a.beitrag_position(kand, T0 + 70 * MIN, wahr[-1].t, None, jetzt=wahr[-1].t + 60 * MIN)
    assert pos["coarse"] is False
    assert abstand_m(pos["lat"], pos["lon"], wahr[70].lat, wahr[70].lon) < 5_000


def test_zwei_lueckige_fahrzeuge_ergaenzen_sich():
    wahr = _fahrt(150)
    b = _ohne(_fahrt(150, versatz=3), 60, 80)
    c = _ohne(_fahrt(150, versatz=6), 90, 104)
    lg = a.lage(_kand(_ohne(wahr, 30, 120), b, c), wahr[-1].t, None)
    assert a.linie_mit_loechern(lg.punkte)[1] == []


def test_wer_nicht_beide_enden_passiert_hat_fuellt_nicht():
    wahr = _fahrt(150)
    spitze = _ohne(wahr, 30, 100)
    woanders = [a.Punkt(p.t, p.lat + 1.0, p.lon) for p in wahr]
    zu_spaet = _fahrt(150, versatz=45)
    nur_anfang = _fahrt(60)
    for fremd in (woanders, zu_spaet, nur_anfang):
        lg = a.lage([a.Kandidat(True, 0, spitze), a.Kandidat(False, 1, fremd)], wahr[-1].t, None)
        assert lg.punkte == spitze


def test_wer_ohne_die_spitze_weiterfuhr_fuellt_nicht():
    """Die Spitze stand 25 Minuten mit abgeschaltetem Gerät, der andere fuhr
    durch. Seine Punkte machten aus dem Halt eine Fahrt."""
    spitze = _ohne(_fahrt(150, halt_bei=30, halt_min=25), 30, 62)
    stich = T0 + 63 * MIN
    lg = a.lage(_kand(spitze, _fahrt(150, versatz=2)), stich, None, jetzt=stich + 60 * MIN)
    assert lg.punkte == a.bis(spitze, stich)
    assert lg.halt is not None


def test_gemeinsamer_halt_im_funkloch_bleibt_geschuetzt():
    """Kurz nach dem Halt kommt der Empfang wieder. Bisher galt der Konvoi da
    als fahrend; aus dem anderen Verlauf ist der Halt bekannt."""
    wahr = _fahrt(200, halt_bei=60, halt_min=40)
    spitze = _ohne(wahr, 40, 103)
    stich = T0 + 105 * MIN
    for versatz in (-3, 0, 2):
        zweiter = _fahrt(200, versatz=versatz, halt_bei=60, halt_min=40)
        stand = a.konvoi(
            _kand(spitze, zweiter), stich, None, jetzt=stich + 90 * MIN, schluessel=SCHLUESSEL,
        )
        assert stand["status"] == "pause"
        assert stand["position"]["coarse"] is True
        halt = wahr[60]
        for lon, lat in stand["trail"]:
            assert abstand_m(lat, lon, halt.lat, halt.lon) >= a.LINIE_ABSTAND_ZUM_HALT_M


def test_versatz_eines_halts_haengt_nicht_am_zeitabstand():
    """Ein Halt aus einem fremden Verlauf ist zeitlich verschoben. Der Parkplatz
    richtet sich nach dem echten Stand, sonst spränge er beim Wechsel."""
    route = a.strecke([(12.0 + i * 0.05, 48.5) for i in range(61)])

    def gerade(punkte):
        return [a.Punkt(p.t, 48.5, p.lon) for p in punkte]

    zweiter = gerade(_fahrt(200, versatz=5, halt_bei=60, halt_min=40))
    spitze = _ohne(gerade(_fahrt(200, halt_bei=60, halt_min=40)), 40, 103)
    stich = T0 + 108 * MIN
    wie = {"jetzt": stich + 90 * MIN, "route": route, "schluessel": SCHLUESSEL}
    a_ = a.konvoi([a.Kandidat(True, 0, spitze), a.Kandidat(False, 1, zweiter)], stich, None, **wie)
    b_ = a.konvoi([a.Kandidat(False, 0, spitze[:41]), a.Kandidat(True, 1, zweiter)], stich, None, **wie)
    assert a_["status"] == b_["status"] == "pause"
    assert (a_["position"]["lat"], a_["position"]["lon"]) == (b_["position"]["lat"], b_["position"]["lon"])


def test_nichts_aus_der_zeit_nach_der_stichzeit():
    """Weder ein Loch, das zur Stichzeit noch offen ist, noch fremde Punkte, die
    jünger sind als die Verzögerung erlaubt."""
    wahr = _fahrt(200)
    kand = _kand(_ohne(wahr, 30, 100), _fahrt(200, versatz=6))
    for minute in range(31, 125):
        stich = T0 + minute * MIN
        lg = a.lage(kand, stich, None, jetzt=stich + 60 * MIN)
        gekuerzt = [a.Kandidat(k.spitze, k.reihenfolge, a.bis(k.punkte, stich)) for k in kand]
        ohne_zukunft = a.lage(gekuerzt, stich, None, jetzt=stich)
        if lg.halt is None and ohne_zukunft.halt is None:
            assert lg.punkte == ohne_zukunft.punkte
        gesendet = {(p.lat, p.lon) for k in gekuerzt for p in k.punkte}
        assert all((p.lat, p.lon) in gesendet for p in lg.punkte)


def test_ohne_loch_bleibt_alles_wie_es_ist():
    wahr = _fahrt(150)
    lg = a.lage(_kand(wahr, _fahrt(150, versatz=4)), wahr[-1].t, None)
    assert lg.punkte == wahr
