"""Aktionsseite: welches Ziel gilt, und wann „angekommen" stimmt.

Das 🏁 Ziel aus der Planung zählte lange nicht: Ohne eigenen Zielpunkt galt der
letzte Wegpunkt. War das ein Tankhalt, stand dort „angekommen" und am echten
Ziel „Pause"; ohne Wegpunkte kam „angekommen" nie.
"""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import selectinload

from app.database import AsyncSessionLocal
from app.models.convoy import Convoy
from app.models.public_tracker import PublicTracker
from app.models.waypoint import Waypoint
from app.services import aktionsseite as a
from app.services import geometry as geo_svc
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    fahrt,
    h,
    reset_db_engine,
    seite_anlegen,
    verlauf,
)

# ── Welches Ziel gilt ──────────────────────────────────────────────────────

ENDE = (48.5, 12.69)  # hier endet ``fahrt`` mit 60 Punkten
WOANDERS = (47.0, 15.0)


async def _planen(aktion, *, ziel=None, wegpunkt=None):
    async with AsyncSessionLocal() as db:
        if ziel:
            await db.execute(
                update(Convoy).where(Convoy.id == aktion.convoy_id)
                .values(end_point=geo_svc.point_to_wkt(*ziel))
            )
        if wegpunkt:
            db.add(Waypoint(
                convoy_id=aktion.convoy_id, name="Tankhalt", type="fuel_stop", order_index=0,
                location=geo_svc.point_to_wkt(*wegpunkt),
            ))
        await db.commit()


@pytest.mark.parametrize(
    ("ziel", "wegpunkt", "eigener", "status"),
    [
        (ENDE, None, None, "angekommen"),  # nur das Ziel der Planung
        (ENDE, WOANDERS, None, "angekommen"),  # es schlägt den letzten Wegpunkt
        (WOANDERS, ENDE, None, "pause"),  # am Tankhalt ist niemand angekommen
        (None, ENDE, None, "angekommen"),  # ohne Ziel weiter der letzte Wegpunkt
        (ENDE, None, WOANDERS, "pause"),  # der eigene Zielpunkt schlägt beides
        (None, None, None, "pause"),
    ],
)
async def test_welches_ziel_gilt(aktion, client, ziel, wegpunkt, eigener, status):  # noqa: F811
    await _planen(aktion, ziel=ziel, wegpunkt=wegpunkt)
    ende = datetime.now(timezone.utc) - timedelta(minutes=150)
    punkte = fahrt(aktion.spitze, ende, 60)
    stehen = [(aktion.spitze, ende + timedelta(minutes=m), *ENDE) for m in range(5, 146, 5)]
    await verlauf(aktion, punkte + stehen)
    konvoi = {"convoy_id": str(aktion.convoy_id), "display_name": "Konvoi Bosnien"}
    if eigener:
        konvoi["destination_point"] = {"lat": eigener[0], "lon": eigener[1]}
    seite = await seite_anlegen(client, aktion, convoys=[konvoi], show_destination=True)
    r = await client.get(f"/api/public/aktion/{seite['slug']}", headers=h(seite["fetch_token"]))
    stand = r.json()["convoys"][0]
    assert stand["status"] == status

    # Auf der Karte steht dasselbe Ziel, grob.
    gilt = eigener or ziel or wegpunkt
    grob = a.vergroebern(*gilt) if gilt else None
    assert stand["destination_point"] == (grob and {"lat": grob[0], "lon": grob[1]})


# ── Rundfahrt: das Ziel ist der Hof, an dem es losgeht ─────────────────────

T0 = datetime(2026, 12, 18, 6, 0, tzinfo=timezone.utc)
HOF = (48.5, 12.0)
RUNDE = a.strecke([(12.0, 48.5), (13.0, 48.5), (13.0, 48.6), (12.0, 48.6), (12.0, 48.5)])


def _stehen(ab: datetime, minuten: int, wo=HOF) -> list[a.Punkt]:
    return [a.Punkt(ab + timedelta(minutes=m), *wo) for m in range(0, minuten + 1, 5)]


def _runde() -> list[a.Punkt]:
    hof = _stehen(T0, 60)
    los = hof[-1].t
    weg = [a.Punkt(los + timedelta(minutes=i), 48.5, 12.0 + i * 0.01) for i in range(1, 61)]
    heim = [a.Punkt(weg[-1].t + timedelta(minutes=i), 48.5, 12.6 - i * 0.01) for i in range(1, 60)]
    return hof + weg + heim + _stehen(heim[-1].t + timedelta(minutes=1), 60)


def _status(punkte, stich, route=RUNDE):
    return a.konvoi(
        [a.Kandidat(True, 0, punkte)], stich, HOF, jetzt=punkte[-1].t, route=route, schluessel=b"x"
    )["status"]


def test_rundfahrt_ist_vor_der_abfahrt_nicht_angekommen():
    hof = _stehen(T0, 60)
    assert _status(hof, hof[-1].t) == "pause"


def test_rundfahrt_auf_den_ersten_metern_nicht_angekommen():
    los = [a.Punkt(T0 + timedelta(minutes=i), 48.5, 12.0 + i * 0.01) for i in range(3)]
    assert _status(los, los[-1].t) == "unterwegs"


def test_rundfahrt_nach_der_rueckkehr_angekommen():
    punkte = _runde()
    assert _status(punkte, T0 + timedelta(minutes=150)) == "unterwegs"
    assert _status(punkte, punkte[-1].t) == "angekommen"


def test_ohne_rundfahrt_reicht_ein_verlauf_der_erst_am_ziel_beginnt():
    """Sendet das Fahrzeug erst am Ziel wieder, ist es trotzdem angekommen."""
    hin = a.strecke([(10.0, 48.5), (12.0, 48.5)])
    da = _stehen(T0, 60)
    assert _status(da, da[-1].t, hin) == "angekommen"


def test_foto_vom_hof_liegt_wo_der_konvoi_zu_sehen_war():
    """Vor der Abfahrt auf dem Parkplatz, nach der Rückkehr am Ziel. Zwei
    verschiedene Orte für denselben Halt grenzten ihn ein."""
    punkte = _runde()
    k = [a.Kandidat(True, 0, punkte)]
    ende = punkte[-1].t
    wie = dict(route=RUNDE, schluessel=b"x")
    vorher = a.konvoi(k, T0 + timedelta(minutes=40), HOF, jetzt=ende, **wie)["position"]
    foto = a.beitrag_position(k, T0 + timedelta(minutes=30), ende, HOF, jetzt=ende, **wie)
    assert (foto["lat"], foto["lon"]) == (vorher["lat"], vorher["lon"])
    danach = a.beitrag_position(k, ende - timedelta(minutes=10), ende, HOF, jetzt=ende, **wie)
    assert (danach["lat"], danach["lon"]) == a.vergroebern(*HOF)


def test_rundfahrt_anfahrt_zum_hof_ist_keine_rueckkehr():
    """Nach dem Aktivieren von der Wache zum Hof: 7 km, die Runde geht 74 km weit."""
    hof = _stehen(T0, 60)
    an = [a.Punkt(T0 - timedelta(minutes=20 - i), 48.5, 11.9 + i * 0.005) for i in range(20)]
    assert _status(an + hof, hof[-1].t) == "pause"


def test_rundfahrt_ein_ausreisser_ist_keine_rueckkehr():
    hof = _stehen(T0, 60)
    weit_weg = a.Punkt(T0 + timedelta(minutes=17), 48.5, 12.9)
    assert _status(hof[:4] + [weit_weg] + hof[4:], hof[-1].t) == "pause"


def test_kurze_rundfahrt_kommt_auch_an():
    runde = a.strecke([(12.0, 48.5), (12.08, 48.5), (12.0, 48.5)])  # knapp 6 km weit
    los = _stehen(T0, 10)
    weg = [a.Punkt(T0 + timedelta(minutes=10 + i), 48.5, 12.0 + min(i, 16 - i) * 0.01) for i in range(1, 16)]
    da = _stehen(weg[-1].t + timedelta(minutes=1), 60)
    assert _status(los + weg + da, da[-1].t, runde) == "angekommen"


async def test_rundfahrt_ohne_route_erkennt_den_startpunkt(aktion, client):  # noqa: F811
    """Ohne berechnete Route sagt der Startpunkt der Planung, dass es eine Rundfahrt ist."""
    await _planen(aktion, ziel=ENDE)
    jetzt = datetime.now(timezone.utc)
    await verlauf(aktion, [(aktion.spitze, jetzt - timedelta(minutes=m), *ENDE) for m in range(240, 0, -5)])
    seite = await seite_anlegen(
        client, aktion, convoys=[{"convoy_id": str(aktion.convoy_id), "display_name": "Konvoi Bosnien"}]
    )

    async def status():
        async with AsyncSessionLocal() as db:
            tracker = await db.scalar(
                select(PublicTracker).where(PublicTracker.slug == seite["slug"])
                .options(selectinload(PublicTracker.convoys))
            )
            return (await a.nutzlast(db, tracker))["convoys"][0]["status"]

    assert await status() == "angekommen"  # Start unbekannt: wie bisher
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(Convoy).where(Convoy.id == aktion.convoy_id).values(start_point=geo_svc.point_to_wkt(*ENDE))
        )
        await db.commit()
    assert await status() == "pause"


# ── Ziel genau zeigen ──────────────────────────────────────────────────────

PLATZ = (42.08752, 19.50779)


@pytest.mark.parametrize(
    ("felder", "eigener", "erwartet"),
    [
        ({"show_destination": True}, True, "grob"),  # Standard
        ({"show_destination": True, "destination_exact": True}, True, "genau"),
        # Das Ziel der Planung ist oft das Lager: nie genau.
        ({"show_destination": True, "destination_exact": True}, False, "grob"),
        ({"show_destination": False, "destination_exact": True}, True, None),
    ],
)
async def test_ziel_genau_nur_auf_wunsch_und_nur_der_eigene_punkt(
    aktion, client, felder, eigener, erwartet  # noqa: F811
):
    await _planen(aktion, ziel=PLATZ)
    konvoi = {"convoy_id": str(aktion.convoy_id), "display_name": "Konvoi Albanien"}
    if eigener:
        konvoi["destination_point"] = {"lat": PLATZ[0], "lon": PLATZ[1]}
    seite = await seite_anlegen(client, aktion, convoys=[konvoi], **felder)
    # Ohne Punkt auf der Karte bleibt der Haken nicht heimlich gesetzt.
    assert seite["destination_exact"] is (felder["show_destination"] and "destination_exact" in felder)
    r = await client.get(f"/api/public/aktion/{seite['slug']}", headers=h(seite["fetch_token"]))
    punkt = {"grob": a.vergroebern(*PLATZ), "genau": PLATZ, None: None}[erwartet]
    assert r.json()["convoys"][0]["destination_point"] == (
        punkt and {"lat": punkt[0], "lon": punkt[1]}
    )


@pytest.mark.parametrize("genau", [True, False])
async def test_nach_der_ankunft_steht_der_konvoi_am_stern(aktion, client, genau):  # noqa: F811
    """Am genau gezeigten Ziel, nie am echten Halt ein paar hundert Meter weiter."""
    ende = datetime.now(timezone.utc) - timedelta(minutes=150)
    stehen = [(aktion.spitze, ende + timedelta(minutes=m), *ENDE) for m in range(5, 146, 5)]
    await verlauf(aktion, fahrt(aktion.spitze, ende, 60) + stehen)
    stern = (ENDE[0] + 0.01, ENDE[1])
    seite = await seite_anlegen(
        client, aktion, show_destination=True, destination_exact=genau,
        convoys=[{
            "convoy_id": str(aktion.convoy_id), "display_name": "Konvoi Albanien",
            "destination_point": {"lat": stern[0], "lon": stern[1]},
        }],
    )
    r = await client.get(f"/api/public/aktion/{seite['slug']}", headers=h(seite["fetch_token"]))
    k = r.json()["convoys"][0]
    assert k["status"] == "angekommen"
    wo = (k["position"]["lat"], k["position"]["lon"])
    assert wo == (pytest.approx(stern) if genau else a.vergroebern(*ENDE))
    assert wo != ENDE
    # Weiter „ungefähr": Es ist das Ziel, nicht der Standort der Lkw.
    assert k["position"]["coarse"] is True


def test_nur_am_ziel_zaehlt_der_stern():
    """Eine Pause unterwegs bleibt auf ihrem Parkplatz, ein Foto vom Ziel liegt am Stern."""
    hin = a.strecke([(12.0, 48.5), (14.0, 48.5)])
    stern = (48.51, 13.0)
    weg = [a.Punkt(T0 + timedelta(minutes=i), 48.5, 12.0 + i * 0.01) for i in range(51)]
    rast = _stehen(weg[-1].t, 60, (48.5, 12.5))
    weiter = [a.Punkt(rast[-1].t + timedelta(minutes=i), 48.5, 12.5 + i * 0.01) for i in range(1, 51)]
    punkte = weg + rast + weiter + _stehen(weiter[-1].t + timedelta(minutes=1), 60, (48.5, 13.0))
    k = [a.Kandidat(True, 0, punkte)]
    ende = punkte[-1].t
    wie = dict(jetzt=ende, route=hin, schluessel=b"x")

    pause = rast[-1].t - timedelta(minutes=10)
    mit, ohne = (
        a.konvoi(k, pause, stern, lg=a.lage(k, pause, stern, stern=s, **wie), **wie) for s in (stern, None)
    )
    assert mit == ohne and mit["status"] == "pause"

    lg = a.lage(k, ende, stern, stern=stern, **wie)
    foto = a.beitrag_position(k, ende - timedelta(minutes=5), ende, stern, lg=lg, **wie)
    assert foto == {"lat": stern[0], "lon": stern[1], "coarse": True}
    unterwegs = a.beitrag_position(k, pause, ende, stern, lg=lg, **wie)
    assert (unterwegs["lat"], unterwegs["lon"]) == (mit["position"]["lat"], mit["position"]["lon"])


# ── Die letzten Kilometer zum genau gezeigten Ziel ─────────────────────────

HIN = a.strecke([(12.0, 48.5), (14.0, 48.5)])


def _ankunft(halt_lon=12.8, stern=(48.505, 12.81), route=HIN, ohne=(), mit_stern=True):
    """Fahrt nach Osten bis ``halt_lon`` und Stand dort. ``ohne``: Funkloch (von, bis) in Grad."""
    n = round((halt_lon - 12.0) * 100)
    weg = [a.Punkt(T0 + timedelta(minutes=i), 48.5, 12.0 + i * 0.01) for i in range(n + 1)]
    if ohne:
        weg = [p for p in weg if not ohne[0] < p.lon < ohne[1]]
    punkte = weg + _stehen(weg[-1].t, 90, (48.5, halt_lon))
    k = [a.Kandidat(True, 0, punkte)]
    wie = dict(jetzt=punkte[-1].t, route=route, schluessel=b"x")
    stich = punkte[-1].t - timedelta(minutes=10)
    lg = a.lage(k, stich, stern, stern=stern if mit_stern else None, **wie)
    return a.konvoi(k, stich, stern, lg=lg, **wie), stern


@pytest.mark.parametrize("route", [HIN, None])
def test_am_genauen_ziel_fehlt_die_strecke_nicht(route):
    """Gemeldet: angekommen, aber die Linie endete zehn Kilometer davor."""
    stand, stern = _ankunft(route=route)
    assert stand["status"] == "angekommen"
    lon, lat = stand["trail"][-1]
    assert a.LINIE_ABSTAND_ZUM_STERN_M < a.abstand_m(lat, lon, *stern) < 6_000
    assert stand["gap"] == [stand["trail"][-1], [stern[1], stern[0]]]


def test_die_linie_zum_ziel_verraet_den_halt_nicht():
    """Wo im Umkreis die Lkw wirklich stehen, ändert an der Karte nichts."""
    bilder = [_ankunft(halt_lon=lon)[0] for lon in (12.78, 12.80, 12.84)]
    assert len({str((b["trail"], b["gap"], b["position"]["lat"], b["position"]["lon"])) for b in bilder}) == 1


def test_ohne_genaues_ziel_endet_die_linie_weiter_zehn_kilometer_davor():
    stand, _ = _ankunft(mit_stern=False)
    lon, lat = stand["trail"][-1]
    assert a.abstand_m(lat, lon, 48.5, 12.8) >= a.LINIE_ABSTAND_ZUM_HALT_M
    assert stand["gap"] == []


def test_funkloch_vor_dem_ziel_folgt_der_route_oder_bleibt_leer():
    """Eine lange Gerade behauptete eine Straße."""
    bogen = a.strecke([(12.0, 48.5), (12.45, 48.5), (12.6, 48.6), (12.75, 48.5), (14.0, 48.5)])
    stand, stern = _ankunft(route=bogen, ohne=(12.4, 12.795))
    assert stand["gap"][0] == stand["trail"][-1] and stand["gap"][-1] == [stern[1], stern[0]]
    assert max(lat for _, lat in stand["gap"]) > 48.59
    # Bis zum Kreis um den Zielpunkt, nicht weiter: Dahinter liegt oft das Lager.
    assert all(a.abstand_m(lat, lon, *stern) > 3_900 for lon, lat in stand["gap"][:-1])
    assert _ankunft(route=None, ohne=(12.4, 12.795))[0]["gap"] == []


def test_pause_kurz_vor_dem_ziel_bleibt_geschuetzt():
    """Rast acht Kilometer davor, dann weiter ans Ziel: Solange ihr
    Schutzbereich gilt, endet die Linie vor ihr."""
    rast = (48.5, 12.7)
    weg = [a.Punkt(T0 + timedelta(minutes=i), 48.5, 12.0 + i * 0.01) for i in range(71)]
    pause = _stehen(weg[-1].t, 60, rast)
    weiter = [a.Punkt(pause[-1].t + timedelta(minutes=i), 48.5, 12.7 + i * 0.01) for i in range(1, 11)]
    punkte = weg + pause + weiter + _stehen(weiter[-1].t, 60, (48.5, 12.8))
    k, stern = [a.Kandidat(True, 0, punkte)], (48.505, 12.81)
    wie = dict(jetzt=punkte[-1].t, route=HIN, schluessel=b"x")
    stich = punkte[-1].t - timedelta(minutes=10)
    lg = a.lage(k, stich, stern, stern=stern, **wie)
    assert lg.halt.lon == rast[1], "sonst prüft der Test nichts"
    stand = a.konvoi(k, stich, stern, lg=lg, **wie)
    lon, lat = stand["trail"][-1]
    assert a.abstand_m(lat, lon, *rast) >= a.LINIE_ABSTAND_ZUM_HALT_M
    assert stand["gap"] == []
