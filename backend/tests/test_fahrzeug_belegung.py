"""Ein Fahrzeug sendet von genau einem Gerät (services/belegung.py).

Gemeldet war: den KdoW in der App gewählt, und im Browser ließ er sich noch
einmal wählen. Geprüft wird die Entscheidung ohne Netz und mit gestellter Uhr —
und die Zusage, die man der Oberfläche nicht ansieht: ältere Clients, die keine
Kennung mitschicken, werden nie abgewiesen und bekommen nie einen Nachrichtentyp
zu sehen, den sie nicht kennen.
"""

import pytest

from app.services import belegung as belegung_modul
from app.services.belegung import ABLAUF_S, RESERVE_LUECKE_S, UEBERNAHME_S, Belegungen, kennung_pruefen
from app.services.tracking import TrackingManager

KONVOI = "k1"
KDOW = "v-kdow"
ELW = "v-elw"
APP = "app-geraet-1"
WEB = "web-tab-0001"


class Uhr:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def uhr():
    return Uhr()


@pytest.fixture
def b(uhr):
    return Belegungen(uhr=uhr)


def test_wer_zuerst_waehlt_haelt_das_fahrzeug(b):
    assert b.beanspruchen(KONVOI, KDOW, APP) == "neu"
    assert b.beanspruchen(KONVOI, KDOW, WEB) == "fremd"


def test_das_eigene_geraet_erneuert_statt_abgewiesen_zu_werden(b):
    b.beanspruchen(KONVOI, KDOW, APP)
    assert b.beanspruchen(KONVOI, KDOW, APP) == "erneuert"


def test_andere_fahrzeuge_bleiben_waehlbar(b):
    b.beanspruchen(KONVOI, KDOW, APP)
    assert b.beanspruchen(KONVOI, ELW, WEB) == "neu"


def test_belegung_gilt_je_verband(b):
    b.beanspruchen(KONVOI, KDOW, APP)
    assert b.beanspruchen("k2", KDOW, WEB) == "neu"


def test_ein_funkloch_kuerzer_als_der_ablauf_macht_nicht_frei(b, uhr):
    b.beanspruchen(KONVOI, KDOW, APP)
    uhr.t += ABLAUF_S - 1
    assert b.beanspruchen(KONVOI, KDOW, WEB) == "fremd"


def test_jeder_frame_verlaengert_die_belegung(b, uhr):
    b.beanspruchen(KONVOI, KDOW, APP)
    uhr.t += ABLAUF_S - 1
    b.beanspruchen(KONVOI, KDOW, APP)
    uhr.t += ABLAUF_S - 1
    assert b.beanspruchen(KONVOI, KDOW, WEB) == "fremd"


def test_ein_verstummtes_geraet_blockiert_nicht_fuer_immer(b, uhr):
    b.beanspruchen(KONVOI, KDOW, APP)
    uhr.t += ABLAUF_S + 1
    assert b.beanspruchen(KONVOI, KDOW, WEB) == "neu"


def test_ablaufen_nennt_die_frei_gewordenen_fahrzeuge(b, uhr):
    b.beanspruchen(KONVOI, KDOW, APP)
    uhr.t += 10
    b.beanspruchen(KONVOI, ELW, WEB)
    uhr.t += ABLAUF_S - 5
    assert b.ablaufen(KONVOI) == [(KDOW, 0)]
    assert b.belegte(KONVOI) == [ELW]


def test_abwaehlen_gibt_sofort_frei(b):
    b.beanspruchen(KONVOI, KDOW, APP)
    assert b.freigeben(KONVOI, KDOW, APP) is True
    assert b.beanspruchen(KONVOI, KDOW, WEB) == "neu"


def test_ein_fremdes_geraet_kann_nichts_freigeben(b):
    """Sonst reichte ein ``freigeben``-Frame, um jemandem sein Fahrzeug wegzunehmen."""
    b.beanspruchen(KONVOI, KDOW, APP)
    assert b.freigeben(KONVOI, KDOW, WEB) is False
    assert b.beanspruchen(KONVOI, KDOW, WEB) == "fremd"


def test_die_fuehrung_gibt_ohne_ansehen_des_halters_frei(b):
    b.beanspruchen(KONVOI, KDOW, APP)
    assert b.freigeben(KONVOI, KDOW, None) is True
    assert b.belegte(KONVOI) == []


def test_der_stand_verschweigt_die_eigenen_belegungen(b):
    """Nach einem Neuladen ist das eigene Fahrzeug wählbar, nicht „belegt"."""
    b.beanspruchen(KONVOI, KDOW, APP)
    b.beanspruchen(KONVOI, ELW, WEB)
    assert b.belegte(KONVOI, ausser=APP) == [ELW]
    assert b.belegte(KONVOI, ausser=WEB) == [KDOW]


@pytest.mark.parametrize("roh", [None, "", "kurz", "x" * 65, "mit leerzeichen!", "a/b/c/d/e/f"])
def test_unbrauchbare_kennung_gilt_als_aelterer_client(roh):
    assert kennung_pruefen(roh) is None


def test_brauchbare_kennung_bleibt_wie_sie_ist():
    assert kennung_pruefen("0f3c2a1b-7d9e-4c2a-9b1e-5a6d7c8e9f00") == "0f3c2a1b-7d9e-4c2a-9b1e-5a6d7c8e9f00"


# ── Durchsetzen und Melden (mit gestellten Verbindungen) ─────────────────────


class FakeWs:
    def __init__(self):
        self.gesendet: list[dict] = []

    async def accept(self):
        pass

    async def send_json(self, data):
        self.gesendet.append(data)


@pytest.fixture
def verbunden(monkeypatch, uhr):
    manager = TrackingManager()
    monkeypatch.setattr(belegung_modul, "tracking_manager", manager)
    monkeypatch.setattr(belegung_modul, "belegungen", Belegungen(uhr=uhr))
    return manager


async def test_ein_fremder_frame_wird_verworfen_und_nur_dem_absender_gemeldet(verbunden):
    app, web = FakeWs(), FakeWs()
    await verbunden.connect(KONVOI, app, mit_kennung=True)
    await verbunden.connect(KONVOI, web, mit_kennung=True)

    assert await belegung_modul.pruefen(KONVOI, KDOW, APP, app, durchsetzen=True) is True
    web.gesendet.clear()
    app.gesendet.clear()

    assert await belegung_modul.pruefen(KONVOI, KDOW, WEB, web, durchsetzen=True) is False
    assert web.gesendet == [{"type": "belegung_abgelehnt", "vehicle_id": KDOW}]
    assert app.gesendet == []


async def test_eine_neue_belegung_erfahren_alle_mit_kennung(verbunden):
    app, web = FakeWs(), FakeWs()
    await verbunden.connect(KONVOI, app, mit_kennung=True)
    await verbunden.connect(KONVOI, web, mit_kennung=True)

    await belegung_modul.pruefen(KONVOI, KDOW, APP, app, durchsetzen=True)
    meldung = {"type": "belegung", "vehicle_id": KDOW, "belegt": True, "geraete": 1}
    assert meldung in web.gesendet

    await belegung_modul.freigeben(KONVOI, KDOW, APP)
    assert web.gesendet[-1] == {"type": "belegung", "vehicle_id": KDOW, "belegt": False, "geraete": 0}


async def test_ein_aelterer_client_wird_nie_abgewiesen(verbunden):
    """Eine App aus dem Store, die noch nicht aktualisiert ist, sendet im Einsatz weiter."""
    app, alt = FakeWs(), FakeWs()
    await verbunden.connect(KONVOI, app, mit_kennung=True)
    await verbunden.connect(KONVOI, alt, mit_kennung=False)
    await belegung_modul.pruefen(KONVOI, KDOW, APP, app, durchsetzen=True)

    assert await belegung_modul.pruefen(KONVOI, KDOW, "alt-1", alt, durchsetzen=False) is True
    assert alt.gesendet == []


async def test_was_ein_aelterer_client_sendet_belegt_das_fahrzeug(verbunden):
    alt, web = FakeWs(), FakeWs()
    await verbunden.connect(KONVOI, alt, mit_kennung=False)
    await verbunden.connect(KONVOI, web, mit_kennung=True)

    await belegung_modul.pruefen(KONVOI, KDOW, "alt-1", alt, durchsetzen=False)
    assert await belegung_modul.pruefen(KONVOI, KDOW, WEB, web, durchsetzen=True) is False


async def test_ein_aelterer_client_bekommt_keinen_unbekannten_nachrichtentyp(verbunden):
    """Die angemeldete Weboberfläche las früher jede unbekannte Nachricht als Position."""
    app, alt = FakeWs(), FakeWs()
    await verbunden.connect(KONVOI, app, mit_kennung=True)
    await verbunden.connect(KONVOI, alt, mit_kennung=False)

    await belegung_modul.pruefen(KONVOI, KDOW, APP, app, durchsetzen=True)
    await belegung_modul.freigeben(KONVOI, KDOW, APP)
    assert alt.gesendet == []


async def test_eine_neue_verbindung_bekommt_den_stand_ohne_die_eigenen(verbunden):
    app, web = FakeWs(), FakeWs()
    await verbunden.connect(KONVOI, app, mit_kennung=True)
    await belegung_modul.pruefen(KONVOI, KDOW, APP, app, durchsetzen=True)
    await belegung_modul.pruefen(KONVOI, ELW, WEB, None, durchsetzen=True)

    await belegung_modul.stand_senden(KONVOI, WEB, web)
    assert web.gesendet == [{"type": "belegungen", "vehicle_ids": [KDOW], "voll": []}]


async def test_abgelaufene_belegung_wird_als_frei_gemeldet(verbunden, uhr):
    app, web = FakeWs(), FakeWs()
    await verbunden.connect(KONVOI, app, mit_kennung=True)
    await verbunden.connect(KONVOI, web, mit_kennung=True)
    await belegung_modul.pruefen(KONVOI, KDOW, APP, app, durchsetzen=True)

    uhr.t += ABLAUF_S + 1
    assert await belegung_modul.pruefen(KONVOI, ELW, WEB, web, durchsetzen=True) is True
    assert {"type": "belegung", "vehicle_id": KDOW, "belegt": False, "geraete": 0} in app.gesendet


def test_zweites_geraet_mit_kennzeichen_bekommt_platz_zwei(b):
    assert b.beanspruchen(KONVOI, KDOW, APP) == "neu"
    assert b.beanspruchen(KONVOI, KDOW, "app-geraet-2", teilen=True) == "geteilt"
    assert b.geraete(KONVOI, KDOW) == 2


def test_ohne_kennzeichen_bleibt_es_beim_alten(b):
    b.beanspruchen(KONVOI, KDOW, APP)
    assert b.beanspruchen(KONVOI, KDOW, WEB) == "fremd"


def test_ein_drittes_geraet_wird_abgewiesen(b):
    b.beanspruchen(KONVOI, KDOW, APP)
    b.beanspruchen(KONVOI, KDOW, "app-geraet-2", teilen=True)
    assert b.beanspruchen(KONVOI, KDOW, "app-geraet-3", teilen=True) == "fremd"


def test_wer_geteilt_hat_laesst_den_ohne_kennzeichen_wieder_herein(b):
    # Neustart: die Reserve meldet sich zuerst, mit Kennzeichen
    assert b.beanspruchen(KONVOI, KDOW, "app-geraet-2", teilen=True) == "neu"
    assert b.beanspruchen(KONVOI, KDOW, WEB) == "geteilt"


def test_voll_nennt_nur_fahrzeuge_mit_zwei_fremden_geraeten(b):
    b.beanspruchen(KONVOI, KDOW, APP)
    b.beanspruchen(KONVOI, KDOW, "app-geraet-2", teilen=True)
    b.beanspruchen(KONVOI, ELW, WEB)
    assert b.voll(KONVOI) == [KDOW]
    assert b.voll(KONVOI, ausser=APP) == []


def test_freigeben_des_ersten_laesst_den_zweiten_aufruecken(b):
    b.beanspruchen(KONVOI, KDOW, APP)
    b.beanspruchen(KONVOI, KDOW, "app-geraet-2", teilen=True)
    assert b.freigeben(KONVOI, KDOW, APP) is True
    assert b.geraete(KONVOI, KDOW) == 1
    assert b.letzter_halter(KONVOI, KDOW) == "app-geraet-2"


def test_plaetze_laufen_einzeln_ab(b, uhr):
    b.beanspruchen(KONVOI, KDOW, APP)
    b.beanspruchen(KONVOI, KDOW, "app-geraet-2", teilen=True)
    uhr.t += ABLAUF_S - 10
    b.beanspruchen(KONVOI, KDOW, "app-geraet-2", teilen=True)
    uhr.t += 20
    assert b.ablaufen(KONVOI) == [(KDOW, 1)]


def test_die_fuehrung_gibt_beide_frei(b):
    b.beanspruchen(KONVOI, KDOW, APP)
    b.beanspruchen(KONVOI, KDOW, "app-geraet-2", teilen=True)
    assert b.freigeben(KONVOI, KDOW, None) is True
    assert b.geraete(KONVOI, KDOW) == 0


def test_erneuern_ohne_kennzeichen_nimmt_das_einverstaendnis_nicht_zurueck(b):
    assert b.beanspruchen(KONVOI, KDOW, "app-geraet-2", teilen=True) == "neu"
    assert b.beanspruchen(KONVOI, KDOW, "app-geraet-2") == "erneuert"
    assert b.beanspruchen(KONVOI, KDOW, WEB) == "geteilt"


# --- Positionshalter und Übernahme ---------------------------------------------------------


def _zwei(b):
    b.beanspruchen(KONVOI, KDOW, APP)
    b.beanspruchen(KONVOI, KDOW, "app-geraet-2", teilen=True)


def test_erstgeraet_ist_halter(b):
    _zwei(b)
    assert b.position(KONVOI, KDOW, APP) == "erster"
    assert b.position(KONVOI, KDOW, "app-geraet-2") == "reserve"


def test_reserve_uebernimmt_nach_einer_minute_eigener_punkte(b, uhr):
    _zwei(b)
    b.position(KONVOI, KDOW, APP)
    uhr.t += 5
    assert b.position(KONVOI, KDOW, "app-geraet-2") == "reserve"
    for _ in range(11):  # alle 5 s ein Punkt, ohne Lücke
        uhr.t += 5
        assert b.position(KONVOI, KDOW, "app-geraet-2") == "reserve"
    uhr.t += UEBERNAHME_S - 56
    assert b.position(KONVOI, KDOW, "app-geraet-2") == "reserve"
    uhr.t += 1
    assert b.position(KONVOI, KDOW, "app-geraet-2") == "uebernommen"
    assert b.positionshalter(KONVOI, KDOW) == "app-geraet-2"
    assert b.position(KONVOI, KDOW, APP) == "reserve"


def test_nach_halt_bleibt_der_halter(b, uhr):
    _zwei(b)
    b.position(KONVOI, KDOW, APP)
    uhr.t += 600  # Halt, keine Punkte; Keepalives hielten die Plätze (hier über beanspruchen)
    b.beanspruchen(KONVOI, KDOW, APP)
    b.beanspruchen(KONVOI, KDOW, "app-geraet-2", teilen=True)
    assert b.position(KONVOI, KDOW, "app-geraet-2") == "reserve"
    uhr.t += 3
    assert b.position(KONVOI, KDOW, APP) == "annehmen"
    uhr.t += UEBERNAHME_S
    assert b.position(KONVOI, KDOW, "app-geraet-2") == "reserve"  # Uhr der Reserve neu gestartet


def test_ohne_zweites_geraet_gilt_jeder_punkt(b):
    b.beanspruchen(KONVOI, KDOW, APP)
    assert b.position(KONVOI, KDOW, APP) == "erster"
    assert b.position(KONVOI, KDOW, APP) == "annehmen"


def test_freigabe_des_halters_macht_die_reserve_sofort_zum_halter(b):
    _zwei(b)
    b.position(KONVOI, KDOW, APP)
    b.freigeben(KONVOI, KDOW, APP)
    assert b.position(KONVOI, KDOW, "app-geraet-2") == "uebernommen"
    assert b.position(KONVOI, KDOW, "app-geraet-2") == "annehmen"


def test_ablauf_des_halters_macht_die_reserve_zum_halter(b, uhr):
    _zwei(b)
    b.position(KONVOI, KDOW, APP)
    uhr.t += ABLAUF_S - 1
    b.beanspruchen(KONVOI, KDOW, "app-geraet-2", teilen=True)
    uhr.t += 2
    b.ablaufen(KONVOI)
    assert b.positionshalter(KONVOI, KDOW) is None
    assert b.position(KONVOI, KDOW, "app-geraet-2") == "uebernommen"


def test_halter_ohne_aktiven_platz_gilt_als_abwesend(b, uhr):
    _zwei(b)
    b.position(KONVOI, KDOW, APP)
    uhr.t += ABLAUF_S + 1
    b.beanspruchen(KONVOI, KDOW, "app-geraet-2", teilen=True)
    assert b.position(KONVOI, KDOW, "app-geraet-2") == "uebernommen"


def test_die_fuehrung_raeumt_den_halter_mit_ab(b):
    _zwei(b)
    b.position(KONVOI, KDOW, APP)
    b.freigeben(KONVOI, KDOW, None)
    assert b.positionshalter(KONVOI, KDOW) is None


def test_wer_keinen_platz_haelt_aendert_den_halter_nicht(b):
    _zwei(b)
    b.position(KONVOI, KDOW, APP)
    assert b.position(KONVOI, KDOW, "alt-fremd") == "annehmen"
    assert b.positionshalter(KONVOI, KDOW) == APP
    assert b.position(KONVOI, KDOW, "app-geraet-2") == "reserve"


def test_ein_gerat_ohne_platz_neben_einem_einzelnen_halter_aendert_nichts(b):
    b.beanspruchen(KONVOI, KDOW, APP)
    b.position(KONVOI, KDOW, APP)
    b.beanspruchen(KONVOI, KDOW, "alt-fremd")  # fremd
    assert b.position(KONVOI, KDOW, "alt-fremd") == "annehmen"
    assert b.positionshalter(KONVOI, KDOW) == APP
    b.beanspruchen(KONVOI, KDOW, "app-geraet-2", teilen=True)
    assert b.position(KONVOI, KDOW, "app-geraet-2") == "reserve"


def test_erster_halter_ist_keine_uebernahme_erfaehrt_es_aber(b):
    """Wer zuerst Halter wird, muss es erfahren: Ein Telefon, das sich für die Reserve hält, kommt
    sonst nie aus dem Reserve-Modus (Start im Depot, Neustart des Servers, Freigabe der Führung)."""
    b.beanspruchen(KONVOI, KDOW, APP)
    assert b.position(KONVOI, KDOW, APP) == "erster"
    assert b.position(KONVOI, KDOW, APP) == "annehmen"


def test_im_depot_wird_halter_wer_zuerst_sendet_und_erfaehrt_es(b):
    _zwei(b)
    assert b.position(KONVOI, KDOW, "app-geraet-2") == "erster"
    assert b.position(KONVOI, KDOW, APP) == "reserve"
    assert b.positionshalter(KONVOI, KDOW) == "app-geraet-2"


def test_nach_der_freigabe_der_fuehrung_erfaehrt_der_neue_erste_halter_es(b):
    _zwei(b)
    b.position(KONVOI, KDOW, APP)
    b.freigeben(KONVOI, KDOW, None)
    b.beanspruchen(KONVOI, KDOW, "app-geraet-2", teilen=True)
    assert b.position(KONVOI, KDOW, "app-geraet-2") == "erster"


def test_ein_vereinzelter_reserve_punkt_im_halt_startet_keine_uebernahme(b, uhr):
    """Ein verirrter Punkt der Reserve im Halt und der erste beim Anfahren sind keine Minute
    Positionen: Nach einer Lücke von mehr als RESERVE_LUECKE_S beginnt die Spanne neu."""
    _zwei(b)
    b.position(KONVOI, KDOW, APP)
    uhr.t += 10
    assert b.position(KONVOI, KDOW, "app-geraet-2") == "reserve"
    uhr.t += 290  # Halt; Keepalives halten die Plätze
    b.beanspruchen(KONVOI, KDOW, APP)
    b.beanspruchen(KONVOI, KDOW, "app-geraet-2", teilen=True)
    assert b.position(KONVOI, KDOW, "app-geraet-2") == "reserve"
    for _ in range(11):
        uhr.t += 5
        assert b.position(KONVOI, KDOW, "app-geraet-2") == "reserve"
    uhr.t += 5
    assert b.position(KONVOI, KDOW, "app-geraet-2") == "uebernommen"


def test_eine_luecke_bis_zur_grenze_haelt_die_spanne(b, uhr):
    _zwei(b)
    b.position(KONVOI, KDOW, APP)
    uhr.t += 1
    assert b.position(KONVOI, KDOW, "app-geraet-2") == "reserve"
    uhr.t += RESERVE_LUECKE_S
    assert b.position(KONVOI, KDOW, "app-geraet-2") == "reserve"
    uhr.t += UEBERNAHME_S - RESERVE_LUECKE_S
    assert b.position(KONVOI, KDOW, "app-geraet-2") == "uebernommen"


def test_auch_der_alte_halter_holt_sich_die_position_erst_nach_einer_minute_zurueck(b, uhr):
    """Die Gegenrichtung: der überholte Halter ist jetzt Reserve und gewinnt nur nach derselben Regel."""
    _zwei(b)
    b.position(KONVOI, KDOW, APP)
    uhr.t += 1
    b.position(KONVOI, KDOW, "app-geraet-2")
    for _ in range(12):
        uhr.t += 5
        ergebnis = b.position(KONVOI, KDOW, "app-geraet-2")
    assert ergebnis == "uebernommen"
    uhr.t += 5
    assert b.position(KONVOI, KDOW, APP) == "reserve"
    uhr.t += 100  # Lücke
    assert b.position(KONVOI, KDOW, APP) == "reserve"
    for _ in range(11):
        uhr.t += 5
        assert b.position(KONVOI, KDOW, APP) == "reserve"
    uhr.t += 5
    assert b.position(KONVOI, KDOW, APP) == "uebernommen"


def test_kann_reserve_ist_klebrig(b):
    b.beanspruchen(KONVOI, KDOW, APP, kann_reserve=True)
    assert b.kann_reserve(KONVOI, KDOW, APP)
    b.beanspruchen(KONVOI, KDOW, APP)
    assert b.kann_reserve(KONVOI, KDOW, APP)
    assert not b.kann_reserve(KONVOI, KDOW, "app-geraet-2")
