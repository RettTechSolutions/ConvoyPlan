"""Aktionsseite: ein stehender Konvoi wird vergröbert, ein fahrender nicht.

Die Verzögerung schützt einen fahrenden Konvoi. Einen parkenden nicht — zwei
Stunden nach dem Abstellen zeigte die Seite sonst den Autohof metergenau, die
ganze Nacht. Das ist der wichtigste Schutz der Aktionsseite, deshalb steht er
hier ohne Datenbank und Uhr.
"""
from datetime import datetime, timedelta, timezone

from app.services import aktionsseite as a
from app.services.positionsverlauf import abstand_m

T0 = datetime(2026, 12, 27, 18, 0, tzinfo=timezone.utc)


def _fahrt(minuten: int, start=(48.5, 12.1), schritt_grad=0.01) -> list[a.Punkt]:
    """Ein Punkt pro Minute nach Osten, ~0,74 km je Minute (~44 km/h)."""
    return [
        a.Punkt(T0 + timedelta(minutes=i), start[0], start[1] + i * schritt_grad)
        for i in range(minuten)
    ]


def _stand(bei: a.Punkt, ab: datetime, minuten: int) -> list[a.Punkt]:
    """Fünfminütlich am selben Ort, wie es der Verlauf beim Stehen aufzeichnet."""
    return [a.Punkt(ab + timedelta(minutes=m), bei.lat, bei.lon) for m in range(5, minuten + 1, 5)]


# ── Stehen erkennen ────────────────────────────────────────────────────────


def test_fahrender_konvoi_steht_nicht():
    punkte = _fahrt(60)
    assert not a.steht(punkte, punkte[-1].t)


def test_nach_zwanzig_minuten_am_selben_ort_steht_er():
    fahrt = _fahrt(60)
    halt = fahrt[-1]
    punkte = fahrt + _stand(halt, halt.t, 20)
    assert a.steht(punkte, punkte[-1].t)


def test_kurzer_ampelhalt_ist_kein_stehen():
    fahrt = _fahrt(60)
    halt = fahrt[-1]
    punkte = fahrt + _stand(halt, halt.t, 10)
    assert not a.steht(punkte, punkte[-1].t)


def test_ohne_daten_gilt_er_als_stehend():
    """Ein Handy, das nichts mehr sendet, liegt oft im geparkten Fahrzeug."""
    punkte = _fahrt(30)
    assert a.steht(punkte, punkte[-1].t + timedelta(minutes=25))
    assert a.steht([], T0)


# ── Vergröbern ─────────────────────────────────────────────────────────────


def test_vergroebern_legt_auf_eine_feste_zelle():
    """Fest gerastert, nicht verrauscht: ein Versatz ließe sich herausmitteln."""
    lat, lon = 48.5432, 12.1234
    assert a.vergroebern(lat, lon) == a.vergroebern(lat, lon)
    # Zwei Punkte im selben Feld ergeben dieselbe Zelle — ein paar hundert Meter
    # Bewegung auf dem Parkplatz verraten nichts.
    assert a.vergroebern(48.5432, 12.1234) == a.vergroebern(48.5461, 12.1251)


def test_vergroebert_ist_kilometer_weg_vom_echten_ort_aber_nicht_beliebig():
    lat, lon = 48.5432, 12.1234
    glat, glon = a.vergroebern(lat, lon)
    assert abstand_m(lat, lon, glat, glon) < 12_000


def test_stehender_konvoi_wird_vergroebert_fahrender_nicht():
    fahrt = _fahrt(60)
    stand_konvoi = a.konvoi(
        [a.Kandidat(spitze=True, reihenfolge=0, punkte=fahrt + _stand(fahrt[-1], fahrt[-1].t, 30))],
        fahrt[-1].t + timedelta(minutes=30),
        None,
    )
    assert stand_konvoi["status"] == "pause"
    assert stand_konvoi["position"]["coarse"] is True
    assert (stand_konvoi["position"]["lat"], stand_konvoi["position"]["lon"]) == a.vergroebern(
        fahrt[-1].lat, fahrt[-1].lon
    )

    fahrend = a.konvoi([a.Kandidat(True, 0, fahrt)], fahrt[-1].t, None)
    assert fahrend["status"] == "unterwegs"
    assert fahrend["position"]["coarse"] is False
    assert fahrend["position"]["lon"] == round(fahrt[-1].lon, 5)


def test_linie_endet_vor_dem_halt():
    fahrt = _fahrt(120)
    halt = fahrt[-1]
    stand = a.konvoi(
        [a.Kandidat(True, 0, fahrt + _stand(halt, halt.t, 30))],
        halt.t + timedelta(minutes=30),
        None,
    )
    ende_lon, ende_lat = stand["trail"][-1]
    assert abstand_m(ende_lat, ende_lon, halt.lat, halt.lon) >= a.LINIE_ABSTAND_ZUM_HALT_M


# ── Parken entlang der Route ───────────────────────────────────────────────

# Eine Route nach Osten auf 48,5° N, 12° bis 14° E (~148 km) — die Fahrt aus
# ``_fahrt`` liegt darauf.
ROUTE = a.strecke([(12.0 + i * 0.05, 48.5) for i in range(41)])
SCHLUESSEL = b"test-seite:test-konvoi"


def _halt_fahrt(vorher=120, halt_min=90, nachher=120):
    """Fahrt nach Osten, ``halt_min`` Minuten Halt, weiter nach Osten."""
    fahrt = _fahrt(vorher)
    halt = fahrt[-1]
    stand = _stand(halt, halt.t, halt_min)
    weiter_ab = stand[-1].t
    weiter = [
        a.Punkt(weiter_ab + timedelta(minutes=i), halt.lat, halt.lon + i * 0.01)
        for i in range(1, nachher + 1)
    ]
    return fahrt + stand + weiter, halt


def _zeig(punkte, stich, jetzt=None, route=ROUTE, schluessel=SCHLUESSEL):
    return a.konvoi(
        [a.Kandidat(True, 0, punkte)],
        stich,
        None,
        jetzt=jetzt or stich + timedelta(hours=1),
        route=route,
        schluessel=schluessel,
    )


def test_haltender_konvoi_parkt_auf_der_route_vor_oder_hinter_dem_halt():
    punkte, halt = _halt_fahrt()
    stand = _zeig(punkte, halt.t + timedelta(minutes=45))
    assert stand["status"] == "pause"
    pos = stand["position"]
    assert pos["coarse"] is True
    # Auf der Route, nicht irgendwo daneben …
    assert abs(pos["lat"] - 48.5) < 0.001
    # … und 10 bis 25 km vom Halt weg, nicht drumherum.
    weg = abstand_m(pos["lat"], pos["lon"], halt.lat, halt.lon)
    assert a.PARKEN_MIN_M * 0.95 <= weg <= a.PARKEN_MAX_M * 1.05


def test_der_parkplatz_bleibt_fuer_den_ganzen_halt_derselbe():
    """Ein Versatz je Abruf ließe sich über viele Abrufe herausmitteln."""
    punkte, halt = _halt_fahrt()
    orte = {
        (s["position"]["lat"], s["position"]["lon"])
        for m in range(0, 90, 5)
        for s in [_zeig(punkte, halt.t + timedelta(minutes=m))]
    }
    assert len(orte) == 1


def test_jede_seite_parkt_woanders():
    punkte, halt = _halt_fahrt()
    stich = halt.t + timedelta(minutes=45)
    orte = {
        (s["position"]["lat"], s["position"]["lon"])
        for k in range(12)
        for s in [_zeig(punkte, stich, schluessel=f"seite-{k}".encode())]
    }
    assert len(orte) > 6
    # Mal davor, mal dahinter.
    assert min(lon for _, lon in orte) < halt.lon < max(lon for _, lon in orte)


def test_der_halt_zeigt_sich_nicht_erst_nach_zwanzig_minuten():
    """Die ersten zwanzig Minuten stand der Konvoi früher metergenau auf der
    Seite, bevor er als stehend galt. Die Verzögerung erlaubt den Blick nach
    vorn: Was nach der Stichzeit kam, sagt, dass er hier stehen bleibt."""
    punkte, halt = _halt_fahrt()
    for m in (0, 1, 5, 19):
        stand = _zeig(punkte, halt.t + timedelta(minutes=m))
        assert stand["status"] == "pause", m
        assert (stand["position"]["lat"], stand["position"]["lon"]) != (
            round(halt.lat, 5),
            round(halt.lon, 5),
        )


def test_schon_auf_der_anfahrt_und_noch_nach_der_abfahrt_haltend():
    """Sonst läge der Halt kurz vor der letzten genauen Position vor der
    Pause oder kurz hinter der ersten danach."""
    punkte, halt = _halt_fahrt()
    # 5 km vor dem Halt (~7 Minuten Fahrt)
    assert _zeig(punkte, halt.t - timedelta(minutes=7))["status"] == "pause"
    # 5 km danach
    abfahrt = halt.t + timedelta(minutes=90)
    assert _zeig(punkte, abfahrt + timedelta(minutes=7))["status"] == "pause"
    # Weit davor und weit danach wieder genau.
    assert _zeig(punkte, halt.t - timedelta(minutes=60))["status"] == "unterwegs"
    weit = _zeig(punkte, abfahrt + timedelta(minutes=60))
    assert weit["status"] == "unterwegs"
    assert weit["position"]["coarse"] is False


def test_vorschau_reicht_nur_so_weit_wie_die_daten():
    """Ohne Punkte nach der Stichzeit gilt, was bis dahin war: Ein Konvoi,
    der gerade erst angehalten hat, fährt aus Sicht der Seite noch."""
    fahrt = _fahrt(60)
    stand = _zeig(fahrt, fahrt[-1].t, jetzt=fahrt[-1].t)
    assert stand["status"] == "unterwegs"


def test_linie_endet_vor_halt_und_parkplatz():
    punkte, halt = _halt_fahrt()
    for k in range(8):
        stand = _zeig(punkte, halt.t + timedelta(minutes=45), schluessel=f"s{k}".encode())
        pos = stand["position"]
        ende_lon, ende_lat = stand["trail"][-1]
        assert abstand_m(ende_lat, ende_lon, halt.lat, halt.lon) >= a.LINIE_ABSTAND_ZUM_HALT_M
        assert abstand_m(ende_lat, ende_lon, pos["lat"], pos["lon"]) >= a.LINIE_ABSTAND_ZUM_HALT_M
        # Nach Osten gefahren: die Linie reicht nicht über den Parkplatz hinaus.
        assert ende_lon < min(pos["lon"], halt.lon)


def test_nach_der_abfahrt_reicht_die_linie_nicht_ueber_den_halt():
    """Auch ohne Route: Solange er als haltend gilt, zeigt die Linie nicht,
    wie weit er schon wieder ist."""
    punkte, halt = _halt_fahrt()
    abfahrt = halt.t + timedelta(minutes=90)
    for route in (ROUTE, None):
        stand = _zeig(punkte, abfahrt + timedelta(minutes=15), route=route)
        assert stand["status"] == "pause"
        assert max(lon for lon, _ in stand["trail"]) < halt.lon


def test_gefahrene_kilometer_passen_zum_parkplatz():
    punkte, halt = _halt_fahrt()
    stand = _zeig(punkte, halt.t + timedelta(minutes=45))
    bis_halt = a.strecke_km(punkte[:120])
    pos = stand["position"]
    versatz_km = abstand_m(pos["lat"], pos["lon"], halt.lat, halt.lon) / 1000
    erwartet = bis_halt + (versatz_km if pos["lon"] > halt.lon else -versatz_km)
    assert stand["driven_km"] == float(round(stand["driven_km"]))
    assert abs(stand["driven_km"] - erwartet) <= 2


def test_ohne_route_bleibt_es_beim_raster():
    punkte, halt = _halt_fahrt()
    stand = _zeig(punkte, halt.t + timedelta(minutes=45), route=None)
    assert (stand["position"]["lat"], stand["position"]["lon"]) == a.vergroebern(halt.lat, halt.lon)


# ── Die Lücke zwischen Linie und Parkplatz ─────────────────────────────────


def test_luecke_verbindet_linie_und_parkplatz_entlang_der_route():
    punkte, halt = _halt_fahrt()
    for k in range(8):
        stand = _zeig(punkte, halt.t + timedelta(minutes=45), schluessel=f"s{k}".encode())
        pos = stand["position"]
        assert stand["gap"][0] == stand["trail"][-1]
        assert stand["gap"][-1] == [pos["lon"], pos["lat"]]
        assert all(abs(lat - 48.5) < 0.001 for _, lat in stand["gap"])


def test_luecke_folgt_den_kurven_der_route():
    """Keine Gerade quer durchs Gelände: dafür ist sie da."""
    route = a.strecke([(12.0, 48.5), (12.5, 48.5), (12.5, 48.8)])
    luecke = a.luecke([12.4, 48.5], (48.7, 12.5), route)
    assert min(abstand_m(lat, lon, 48.5, 12.5) for lon, lat in luecke) < 300


def test_luecke_nur_waehrend_der_pause():
    punkte, halt = _halt_fahrt()
    assert _zeig(punkte, halt.t - timedelta(minutes=60))["gap"] == []
    am_ziel = a.konvoi(
        [a.Kandidat(True, 0, punkte)], halt.t + timedelta(minutes=45), (halt.lat, halt.lon),
        jetzt=halt.t + timedelta(minutes=80), route=ROUTE, schluessel=SCHLUESSEL,
    )
    assert am_ziel["status"] == "angekommen"
    assert am_ziel["gap"] == []


def test_ohne_route_oder_ohne_linie_keine_luecke():
    punkte, halt = _halt_fahrt()
    assert _zeig(punkte, halt.t + timedelta(minutes=45), route=None)["gap"] == []
    # Halt kurz nach dem Start: Es gibt keine Linie, an die sie anschließt.
    kurz, halt = _halt_fahrt(vorher=8)
    stand = _zeig(kurz, halt.t + timedelta(minutes=45))
    assert (stand["trail"], stand["gap"]) == ([], [])


def test_luecke_verraet_keinen_abstecher_zum_geplanten_halt():
    """Der Halt ist oft ein Wegpunkt: Die Route fährt von der Autobahn ab, zum
    Autohof und zurück. Dieser Zacken wäre der Rastplatz auf der Karte."""
    for tiefe in (0.002, 0.01, 0.03):  # ~200 m, 1 km, 3 km
        hof = (12.4, 48.5 + tiefe)
        route = a.strecke([(12.0, 48.5), (12.4, 48.5), hof, (12.401, 48.5), (13.0, 48.5)])
        luecke = a.luecke([12.2, 48.5], (48.5, 12.6), route)
        assert len(luecke) >= 2
        assert max(lat for _, lat in luecke) < 48.5 + 0.0005, tiefe


def test_luecke_nur_wo_der_konvoi_auf_der_route_faehrt():
    """Fährt er eine andere Strecke als geplant, wäre das Stück gelogen."""
    assert a.luecke([12.2, 48.6], (48.5, 12.5), ROUTE) == []


def test_luecke_gibt_nie_ein_langes_stueck_der_route_preis():
    """Hin und zurück auf derselben Straße: Der Parkplatz kann auf dem Rückweg
    liegen, und dazwischen steht die ganze restliche Route."""
    assert a.luecke([12.1, 48.5], (48.5, 13.9), ROUTE) == []
    # Und nie rückwärts.
    assert a.luecke([12.6, 48.5], (48.5, 12.4), ROUTE) == []


# ── Funklöcher in der gefahrenen Linie ─────────────────────────────────────

# Statt geradeaus biegt die Straße zwischen 12,5 und 12,8 nach Norden aus.
BOGEN = a.strecke([(12.0, 48.5), (12.5, 48.5), (12.65, 48.6), (12.8, 48.5), (14.5, 48.5)])


MITTEN = T0 + timedelta(minutes=150)


def _mit_funkloch():
    """Fahrt mit einem Punkt je Minute, aber keinem zwischen 12,5 und 12,8.
    Danach weit genug, dass die Stille nicht mehr als Halt gilt."""
    return [p for p in _fahrt(230) if not 12.501 < p.lon < 12.799]


def test_funkloch_folgt_der_route_statt_einer_geraden():
    punkte = _mit_funkloch()
    stand = _zeig(punkte, MITTEN, route=BOGEN)
    assert stand["status"] == "unterwegs"
    [loch] = stand["holes"]
    i, weg = loch["after"], loch["route"]
    assert [weg[0], weg[-1]] == stand["trail"][i : i + 2] == [[12.5, 48.5], [12.8, 48.5]]
    assert max(lat for _, lat in weg) > 48.59


def test_funkloch_bleibt_auch_in_der_pause_gefuellt():
    fahrt = _mit_funkloch()
    halt = fahrt[-1]
    stand = _zeig(fahrt + _stand(halt, halt.t, 90), halt.t + timedelta(minutes=45), route=BOGEN)
    assert stand["status"] == "pause"
    assert [stand["trail"][x["after"]] for x in stand["holes"]] == [[12.5, 48.5]]


def test_ohne_funkloch_oder_passende_route_wird_nichts_ergaenzt():
    voll, punkte = _fahrt(230), _mit_funkloch()
    assert _zeig(voll, MITTEN, route=BOGEN)["holes"] == []
    assert _zeig(punkte, MITTEN, route=None)["holes"] == []
    # Woanders gefahren, in Gegenrichtung geplant, oder mit einem Umweg, den
    # niemand in der Zeit gefahren wäre.
    for route in (
        [(12.0, 48.9), (14.5, 48.9)],
        [(14.5, 48.5), (12.8, 48.5), (12.65, 48.6), (12.5, 48.5), (12.0, 48.5)],
        [(12.0, 48.5), (12.5, 48.5), (12.65, 49.5), (12.8, 48.5), (14.5, 48.5)],
    ):
        stand = _zeig(punkte, MITTEN, route=a.strecke(route))
        assert stand["holes"] == []
        assert len(stand["trail"]) >= 2


def test_funkloch_zeigt_keinen_abstecher_zum_geplanten_halt():
    hof = (12.65, 48.62)
    route = a.strecke(
        [(12.0, 48.5), (12.5, 48.5), (12.65, 48.6), hof, (12.651, 48.6), (12.8, 48.5), (14.5, 48.5)]
    )
    punkte = _mit_funkloch()
    [loch] = _zeig(punkte, MITTEN, route=route)["holes"]
    assert min(abstand_m(lat, lon, hof[1], hof[0]) for lon, lat in loch["route"]) > 1_500


def test_mehrere_loecher_nacheinander_behalten_ihre_stelle():
    """Auch ein einzelner Punkt zwischen zwei Löchern bleibt stehen."""
    punkte = [p for p in _fahrt(230) if not (12.501 < p.lon < 12.799 and abs(p.lon - 12.65) > 0.001)]
    punkte = [a.Punkt(p.t, 48.6 if abs(p.lon - 12.65) < 0.001 else p.lat, p.lon) for p in punkte]
    kurven = a.strecke(
        [(12.0, 48.5), (12.5, 48.5), (12.53, 48.58), (12.65, 48.6), (12.77, 48.58), (12.8, 48.5), (14.5, 48.5)]
    )
    stand = _zeig(punkte, MITTEN, route=kurven)
    assert len(stand["holes"]) == 2
    for x in stand["holes"]:
        assert [x["route"][0], x["route"][-1]] == stand["trail"][x["after"] : x["after"] + 2]


# ── Ein Halt, mehrere Fahrzeuge ────────────────────────────────────────────


def _kolonne_haelt():
    """Alle auf demselben Rastplatz: Die Spitze kommt an, 25 Minuten später
    geht ihr Handy aus. Das Schlussfahrzeug kam drei Minuten danach 150 m
    dahinter zum Stehen und sendet weiter."""
    fahrt = _fahrt(120)
    halt = fahrt[-1]
    spitze = a.Kandidat(True, 0, fahrt + _stand(halt, halt.t, 25))
    dahinter = [a.Punkt(p.t + timedelta(minutes=3), p.lat, p.lon - 0.002) for p in fahrt]
    schluss = a.Kandidat(False, 1, dahinter + _stand(dahinter[-1], dahinter[-1].t, 300))
    return [spitze, schluss], halt


def _kolonne_zeig(kandidaten, stich, schluessel, route=ROUTE):
    return a.konvoi(
        kandidaten, stich, None, jetzt=stich + timedelta(hours=1), route=route, schluessel=schluessel
    )


def test_der_parkplatz_springt_nicht_wenn_ein_anderes_fahrzeug_uebernimmt():
    """Zwei Plätze für denselben Halt grenzten ihn ein — und die Seite zeigte
    einen Konvoi, der rückwärts fährt (live am 2026-12-26, 24 km)."""
    kandidaten, halt = _kolonne_haelt()
    vorher, nachher = halt.t + timedelta(minutes=30), halt.t + timedelta(minutes=60)
    # Der Wechsel findet wirklich statt.
    for stich, spitze in ((vorher, True), (nachher, False)):
        bis_stich = [a.Kandidat(k.spitze, k.reihenfolge, a.bis(k.punkte, stich)) for k in kandidaten]
        assert a.vertreter(bis_stich).spitze is spitze
    for route in (ROUTE, None):
        for k in range(12):
            eins = _kolonne_zeig(kandidaten, vorher, f"s{k}".encode(), route)
            zwei = _kolonne_zeig(kandidaten, nachher, f"s{k}".encode(), route)
            for feld in ("lat", "lon"):
                assert eins["position"][feld] == zwei["position"][feld], k
            assert abs(eins["driven_km"] - zwei["driven_km"]) <= 1, k


def test_auch_ein_foto_vom_halt_bleibt_beim_fahrzeugwechsel_liegen():
    kandidaten, halt = _kolonne_haelt()
    aufnahme = halt.t + timedelta(minutes=10)
    for k in range(12):
        orte = [
            a.beitrag_position(
                kandidaten, aufnahme, stich, None, jetzt=stich + timedelta(hours=1),
                route=ROUTE, schluessel=f"s{k}".encode(),
            )
            for stich in (halt.t + timedelta(minutes=30), halt.t + timedelta(minutes=60))
        ]
        assert orte[0] == orte[1], k


def test_wer_woanders_haelt_hat_seinen_eigenen_parkplatz():
    """15 km weiter hinten ist nicht derselbe Halt: Der Abstand muss dort
    zum Fahrzeug stimmen, das gezeigt wird."""
    kandidaten, halt = _kolonne_haelt()
    allein = [kandidaten[0]]
    hinten = _fahrt(100)
    kandidaten[1] = a.Kandidat(False, 1, hinten + _stand(hinten[-1], hinten[-1].t, 300))
    stich = halt.t + timedelta(minutes=30)
    for k in range(12):
        s = f"s{k}".encode()
        assert _kolonne_zeig(kandidaten, stich, s)["position"] == _kolonne_zeig(allein, stich, s)["position"]


def test_derselbe_ort_an_einem_anderen_tag_ist_ein_anderer_halt():
    t = T0
    gestern = a.Stand(t, t + timedelta(hours=2), 48.5, 12.1)
    heute = a.Stand(t + timedelta(days=1), t + timedelta(days=1, hours=1), 48.5, 12.1)
    assert a.gemeinsamer_stand(heute, [gestern, heute]) == heute


def test_wer_nacheinander_ankommt_haelt_gemeinsam():
    """Auch über ein Fahrzeug dazwischen: Sonst nähme jedes ein anderes zum
    Maßstab, und der Platz spränge doch."""
    staende = [
        a.Stand(T0 + timedelta(minutes=5 * i), T0 + timedelta(hours=2), 48.5, 12.1 + i * 0.02)
        for i in range(3)
    ]
    assert {a.gemeinsamer_stand(s, staende) for s in staende} == {staende[0]}


def test_wer_auf_dem_rastplatz_umparkt_springt_nicht():
    """Langsames Rangieren: Kein Punkt ist zwanzig Minuten lang der alte,
    trotzdem steht der Konvoi — an einem Platz, nicht an jedem Punkt einem
    neuen."""
    fahrt = _fahrt(120)
    h = fahrt[-1]
    versatz = {5: 0.0, 10: 0.0033, 15: 0.0033, 20: 0.0066, 25: 0.0066, 30: 0.0066, 35: 0.0066}
    rangiert = [a.Punkt(h.t + timedelta(minutes=m), h.lat, h.lon + d) for m, d in versatz.items()]
    los = rangiert[-1]
    weiter = [a.Punkt(los.t + timedelta(minutes=i), h.lat, los.lon + i * 0.01) for i in range(1, 91)]
    punkte = fahrt + rangiert + weiter
    orte = {
        (s["position"]["lon"])
        for m in range(30, 38)
        for s in [_zeig(punkte, h.t + timedelta(minutes=m))]
        if s["status"] == "pause"
    }
    assert len(orte) == 1


# ── Wer den Konvoi vertritt ────────────────────────────────────────────────


def test_spitzenfahrzeug_vertritt_den_konvoi():
    spitze = a.Kandidat(True, 0, _fahrt(30, start=(48.0, 12.0)))
    hinten = a.Kandidat(False, 5, _fahrt(31, start=(47.0, 12.0)))
    assert a.vertreter([hinten, spitze]) is spitze


def test_faellt_die_spitze_aus_nimmt_die_seite_das_frischeste_fahrzeug():
    spitze = a.Kandidat(True, 0, _fahrt(10))
    hinten = a.Kandidat(False, 5, _fahrt(60, start=(47.0, 12.0)))
    assert a.vertreter([spitze, hinten]) is hinten


def _bei(km: float, vor_min: int = 0, spitze=False, nr=1) -> a.Kandidat:
    """Ein Fahrzeug, das zuletzt ``km`` weit auf ``ROUTE`` war."""
    lat, lon = ROUTE.bei(km * 1000)
    return a.Kandidat(spitze, nr, [a.Punkt(T0 - timedelta(minutes=vor_min), lat, lon)])


def test_ohne_spitze_das_vorderste_der_marschfolge_nicht_das_zuletzt_sendende():
    """Sonst wechselte die Seite jede Minute das Fahrzeug."""
    zwei, drei = _bei(50, vor_min=3, nr=2), _bei(48, nr=3)
    assert a.vertreter([drei, zwei], ROUTE) is zwei
    assert a.vertreter([_bei(52, vor_min=16, nr=2), drei], ROUTE) is drei


def test_abgehaengte_spitze_vertritt_den_konvoi_nicht():
    """Live am 2026-12-26: Die Spitze meldete sich 35 km hinter den anderen
    zurück, und der Konvoi fuhr auf der Seite rückwärts."""
    spitze = _bei(40, spitze=True, nr=0)
    vorn = [_bei(75, vor_min=2, nr=1), _bei(74, nr=2)]
    assert a.vertreter([spitze, *vorn], ROUTE) is vorn[0]
    # Auch wenn die vorderen gerade schweigen; irgendwann zählt es nicht mehr.
    still = [_bei(75, vor_min=60, nr=1), _bei(74, vor_min=70, nr=2)]
    assert a.vertreter([spitze, *still], ROUTE) is still[0]
    lange_still = [_bei(75, vor_min=130, nr=1), _bei(74, vor_min=140, nr=2)]
    assert a.vertreter([spitze, *lange_still], ROUTE) is spitze


def test_ein_voraustrupp_haengt_die_spitze_nicht_ab():
    spitze = _bei(40, spitze=True, nr=0)
    assert a.vertreter([spitze, _bei(90, nr=1), _bei(38, nr=2), _bei(37, nr=3)], ROUTE) is spitze
    # Wer weit neben der Route steht, sagt nichts darüber, wo der Konvoi ist.
    daneben = a.Kandidat(False, 1, [a.Punkt(T0, 49.5, 13.5)])
    assert a.vertreter([spitze, daneben], ROUTE) is spitze
    assert a.vertreter([spitze, _bei(49, nr=1), _bei(48, nr=2)], ROUTE) is spitze


def _weg(bis_km: int, ab_km: int | None = None, bis_min: int = 0, **wie) -> a.Kandidat:
    """Fuhr auf ``ROUTE`` bis ``bis_km``, einen Kilometer je Minute, mit ``ab_km``
    von dort quer von ihr weg; der letzte Punkt liegt ``bis_min`` vor ``T0``."""
    orte = [ROUTE.bei(km * 1000) for km in range(ab_km or bis_km)]
    if ab_km is not None:
        lat, lon = ROUTE.bei(ab_km * 1000)
        orte += [(lat - i * 0.009, lon) for i in range(bis_km - ab_km)]
    ende = T0 - timedelta(minutes=bis_min)
    punkte = [
        a.Punkt(ende - timedelta(minutes=len(orte) - 1 - i), *ort) for i, ort in enumerate(orte)
    ]
    return a.Kandidat(wie.get("spitze", False), wie.get("nr", 1), punkte)


def test_abgebogene_spitze_vertritt_den_konvoi_nicht():
    """Live am 2026-12-28: Die Spitze bog hinter Durrës nach Osten ab, der andere
    fuhr nach Shkodra — die Seite zeigte die Spitze."""
    spitze = _weg(120, 40, spitze=True, nr=0)
    am_ziel = _weg(100, bis_min=10)
    assert a.vertreter([spitze, am_ziel], ROUTE) is am_ziel
    # Auch wenn er dort seit Stunden schweigt ...
    lange_da = _weg(100, bis_min=15)
    weit = _weg(400, 40, spitze=True, nr=0, bis_min=-280)
    assert a.vertreter([weit, lange_da], ROUTE) is lange_da
    # ... oder von dort aus noch Orte abseits der Route anfährt.
    verteilt = _weg(130, 100)
    assert a.vertreter([spitze, verteilt], ROUTE) is verteilt


def test_einer_am_ziel_schlaegt_mehrere_abgebogene():
    """Zwei bogen ab, einer fuhr nach Shkodra: Dort ist der Konvoi angekommen."""
    ende = round(ROUTE.linie.length / 1000)
    am_ziel = _weg(ende, bis_min=10)
    spitze, zweiter = _weg(120, 40, spitze=True, nr=0), _weg(118, 40, nr=2)
    assert a.vertreter([spitze, zweiter, am_ziel], ROUTE) is am_ziel
    # Auch einer, der erst abseits der Route zu senden begann.
    neu = a.Kandidat(False, 2, _weg(118, 40).punkte[-15:])
    assert a.vertreter([spitze, neu, am_ziel], ROUTE) is am_ziel
    # Bei einer Rundfahrt liegt das Ende am Start: Wer dort steht, ist nicht da.
    hin = [(12.0 + i * 0.05, 48.5) for i in range(41)]
    rund = a.strecke([*hin, *((lon, 48.8) for lon, _ in reversed(hin)), hin[0]])
    lat, lon = rund.bei(rund.linie.length - 5000)
    hof = a.Kandidat(False, 1, [a.Punkt(T0 - timedelta(minutes=m), lat, lon) for m in (10, 5, 0)])
    assert a.vertreter([spitze, zweiter, hof], rund) is spitze


def test_eine_umleitung_ist_kein_abbiegen():
    spitze = _weg(120, 40, spitze=True, nr=0)
    # Alle fahren sie, nur ein Voraustrupp ist schon durch.
    assert a.vertreter([spitze, _weg(118, 40, nr=2), _weg(100, nr=3)], ROUTE) is spitze
    # Der andere ist noch nicht weiter als bis zum Abzweig.
    assert a.vertreter([spitze, _weg(45)], ROUTE) is spitze
    # Der Voraustrupp kam lange vor dem Abzweig durch und schweigt seither.
    assert a.vertreter([spitze, _weg(100, bis_min=90)], ROUTE) is spitze


def test_ein_ausreisser_des_gps_ist_kein_abbiegen():
    spitze = _weg(60, spitze=True, nr=0)
    spitze.punkte[-1] = a.Punkt(T0, 47.5, 12.5)
    spitze.punkte[-2:-1] = []
    assert a.vertreter([spitze, _weg(80)], ROUTE) is spitze


def test_der_konvoi_faehrt_nicht_rueckwaerts_wenn_die_spitze_zurueckkommt():
    """Die ganze Antwort: Die Spitze steht mit Panne, die anderen fahren weiter;
    ihr Gerät meldet sich erst nach einer Stunde wieder."""
    panne = _fahrt(50)
    wieder = _stand(panne[-1], panne[-1].t + timedelta(minutes=60), 60)
    kand = [
        a.Kandidat(True, 0, panne + wieder),
        a.Kandidat(False, 1, [a.Punkt(p.t + timedelta(minutes=2), p.lat, p.lon) for p in _fahrt(190)]),
    ]
    weit = [
        a.konvoi(kand, T0 + timedelta(minutes=m), None, jetzt=T0 + timedelta(minutes=m + 60), route=ROUTE,
                 schluessel=SCHLUESSEL)["position"]["lon"]
        for m in range(90, 170, 5)
    ]
    assert weit == sorted(weit)


def test_ohne_jede_position_vor_abfahrt():
    stand = a.konvoi([a.Kandidat(True, 0, [])], T0, None)
    assert stand == {"status": "vor_abfahrt", "position": None, "trail": [], "holes": [], "gap": [], "returning": False, "driven_km": 0.0}


def test_am_ziel_angekommen():
    fahrt = _fahrt(60)
    ziel = (fahrt[-1].lat, fahrt[-1].lon + 0.01)
    stand = a.konvoi(
        [a.Kandidat(True, 0, fahrt + _stand(fahrt[-1], fahrt[-1].t, 30))],
        fahrt[-1].t + timedelta(minutes=30),
        ziel,
    )
    assert stand["status"] == "angekommen"
    # Auch am Ziel bleibt der Standort grob: die Lagerhalle steht nicht auf der Seite.
    assert stand["position"]["coarse"] is True
