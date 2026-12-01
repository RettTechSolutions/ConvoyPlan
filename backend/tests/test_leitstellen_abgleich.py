"""Leitstellen-Abgleich zwischen Instanzen — die Entscheidungen, ohne Netz und Datenbank.

Die Zusagen (`services/leitstellen_abgleich.py`):

- Neues aus dem Katalog wird angelegt, außer es überschneidet sich mit einer
  lokalen Leitstelle — dann gewinnt die lokale, und es wird gemeldet.
- Zentral geändert, lokal nicht: überschrieben. Lokal auch geändert: Konflikt,
  nichts überschrieben — getrennt nach Gebiet und Funkangaben.
- Ohne Lizenz kommen keine Funkangaben; was die Instanz selbst einträgt, hält
  spätere Gebietsänderungen der Zentrale **nicht** auf.
- Zentral entfernt: lokal entfernt, außer lokal geändert (dann gelöst, nicht gelöscht).
- Ein leerer Katalog entfernt nichts.
"""
import uuid
from datetime import datetime, timedelta, timezone

from app.services import leitstellen_abgleich as ab

T0 = datetime(2026, 11, 1, tzinfo=timezone.utc)
FLAECHE = {"type": "Polygon", "coordinates": [[[11.0, 47.5], [11.5, 47.5], [11.5, 48.0], [11.0, 47.5]]]}


def zentral(zid=None, *, t=T0, name="ILS Oberland", codes=("DE-09190",), funk=True, anruf="468", kanaele=None):
    return ab.ZentralEintrag(
        zentral_id=zid or uuid.uuid4(), aktualisiert_at=t, name=name, district_codes=list(codes),
        geometry=FLAECHE, anrufgruppe=anruf if funk else None,
        zusatz_kanaele=(kanaele if kanaele is not None else [{"name": "Betrieb", "kanal": "469"}]) if funk else None,
    )


def lokal_aus(z: ab.ZentralEintrag, *, mit_funk=None, **aenderung) -> ab.LokalEintrag:
    """Ein lokaler Eintrag, wie ihn der letzte Abgleich aus `z` angelegt hat — dann `aenderung`."""
    mit_funk = z.mit_funk if mit_funk is None else mit_funk
    inhalt = ab.Inhalt(
        name=z.name, district_codes=z.district_codes, geometry=z.geometry,
        anrufgruppe=(z.anrufgruppe or "") if mit_funk else "",
        zusatz_kanaele=list(z.zusatz_kanaele or []) if mit_funk else [],
    )
    h = ab.hash_von(inhalt, mit_funk)
    inhalt = ab.Inhalt(**{**inhalt.__dict__, **aenderung})
    return ab.LokalEintrag(id=uuid.uuid4(), name=inhalt.name, inhalt=inhalt, zentral_id=z.zentral_id,
                           zentral_stand=z.aktualisiert_at, zentral_hash=h)


def neuer(z: ab.ZentralEintrag, **felder) -> ab.ZentralEintrag:
    return ab.ZentralEintrag(**{**z.__dict__, "aktualisiert_at": z.aktualisiert_at + timedelta(days=1), **felder})


# ── Neu und Kollision ────────────────────────────────────────────────────


def test_neues_wird_angelegt():
    z = zentral()
    plan = ab.planen([], [z])
    assert [type(a) for a in plan.aktionen] == [ab.Neu]


def test_ueberschneidung_mit_lokaler_wird_ausgelassen():
    z = zentral()
    plan = ab.planen([], [z], kollisionen={z.zentral_id: ["ILS Weilheim (eigen)"]})
    (k,) = plan.aktionen
    assert isinstance(k, ab.Kollision) and k.mit == ("ILS Weilheim (eigen)",)
    assert plan.von(ab.Neu) == []


# ── Unverändert, aktualisiert, Konflikt ──────────────────────────────────


def test_gleicher_stand_tut_nichts():
    z = zentral()
    plan = ab.planen([lokal_aus(z)], [z])
    assert plan.aktionen == [] and plan.unveraendert == 1


def test_zentral_geaendert_lokal_nicht_wird_ueberschrieben():
    z = zentral()
    plan = ab.planen([lokal_aus(z)], [neuer(z, anrufgruppe="470")])
    (a,) = plan.aktionen
    assert isinstance(a, ab.Aktualisieren) and a.gebiet and a.funk


def test_lokal_geaenderte_funkangaben_bleiben_gebiet_kommt_trotzdem():
    z = zentral()
    lokal = lokal_aus(z, anrufgruppe="EIGEN")
    plan = ab.planen([lokal], [neuer(z, name="ILS Oberland Süd", anrufgruppe="470")])
    (akt,) = plan.von(ab.Aktualisieren)
    assert akt.gebiet and not akt.funk
    (k,) = plan.von(ab.Konflikt)
    assert k.gruppen == ("funk",)


def test_lokal_geaendertes_gebiet_bleibt():
    z = zentral()
    lokal = lokal_aus(z, district_codes=["DE-09190", "DE-09180"])
    plan = ab.planen([lokal], [neuer(z, name="Neu")])
    (k,) = plan.von(ab.Konflikt)
    assert k.gruppen == ("gebiet",)
    # Funk unverändert auf beiden Seiten: übernommen wird er trotzdem (idempotent), Gebiet nicht.
    assert all(not a.gebiet for a in plan.von(ab.Aktualisieren))


def test_erzwingen_ueberschreibt_alles():
    z = zentral()
    lokal = lokal_aus(z, anrufgruppe="EIGEN", name="Umbenannt")
    plan = ab.planen([lokal], [z], erzwingen={lokal.id})
    (a,) = plan.aktionen
    assert isinstance(a, ab.Aktualisieren) and a.gebiet and a.funk


# ── Ohne Lizenz ──────────────────────────────────────────────────────────


def test_ohne_lizenz_eigene_anrufgruppe_haelt_gebiet_nicht_auf():
    z = zentral(funk=False)
    lokal = lokal_aus(z, anrufgruppe="468", zusatz_kanaele=[{"name": "Betrieb", "kanal": "469"}])
    plan = ab.planen([lokal], [neuer(z, name="ILS Oberland Nord")])
    (a,) = plan.aktionen
    assert isinstance(a, ab.Aktualisieren) and a.gebiet and not a.funk
    assert plan.von(ab.Konflikt) == []


def test_lizenz_kommt_dazu_leere_funkangaben_werden_gefuellt():
    z_ohne = zentral(funk=False)
    lokal = lokal_aus(z_ohne)  # Anrufgruppe leer
    z_mit = ab.ZentralEintrag(**{**z_ohne.__dict__, "anrufgruppe": "468", "zusatz_kanaele": []})
    (a,) = ab.planen([lokal], [z_mit]).aktionen
    assert isinstance(a, ab.Aktualisieren) and a.funk and not a.gebiet


def test_lizenz_kommt_dazu_selbst_eingetragene_funkangaben_sind_konflikt():
    z_ohne = zentral(funk=False)
    lokal = lokal_aus(z_ohne, anrufgruppe="EIGEN")
    z_mit = ab.ZentralEintrag(**{**z_ohne.__dict__, "anrufgruppe": "468", "zusatz_kanaele": []})
    plan = ab.planen([lokal], [z_mit])
    assert plan.von(ab.Aktualisieren) == []
    (k,) = plan.von(ab.Konflikt)
    assert k.gruppen == ("funk",)


# ── Entfernt ─────────────────────────────────────────────────────────────


def test_zentral_entfernt_lokal_unberuehrt_wird_entfernt():
    z, bleibt = zentral(), zentral()
    lokal = lokal_aus(z)
    plan = ab.planen([lokal, lokal_aus(bleibt)], [bleibt])
    assert [a.lokal_id for a in plan.von(ab.Entfernen)] == [lokal.id]


def test_zentral_entfernt_lokal_geaendert_wird_geloest():
    z, bleibt = zentral(), zentral()
    lokal = lokal_aus(z, anrufgruppe="EIGEN")
    plan = ab.planen([lokal, lokal_aus(bleibt)], [bleibt])
    assert [a.lokal_id for a in plan.von(ab.Loesen)] == [lokal.id]
    assert plan.von(ab.Entfernen) == []


def test_leerer_katalog_entfernt_nichts():
    plan = ab.planen([lokal_aus(zentral())], [])
    assert plan.fehler and plan.aktionen == []


def test_frisch_verknuepft_wird_ohne_konflikt_uebernommen():
    """Nach Freigabe einer eigenen Einreichung: verknüpft, aber nie übernommen."""
    z = zentral()
    lokal = ab.LokalEintrag(
        id=uuid.uuid4(), name="Eingereicht", zentral_id=z.zentral_id,
        inhalt=ab.Inhalt(name="Eingereicht", district_codes=[], geometry=None, anrufgruppe="1", zusatz_kanaele=[]),
    )
    (a,) = ab.planen([lokal], [z]).aktionen
    assert isinstance(a, ab.Aktualisieren) and a.gebiet and a.funk


# ── Prüfwerte ────────────────────────────────────────────────────────────


def test_pruefwert_unempfindlich_fuer_rundung_und_reihenfolge():
    g1 = ab.gebiet_hash("ILS", ["B", "A"], {"type": "Point", "coordinates": [11.0000001, 47.0]})
    g2 = ab.gebiet_hash("ILS ", ["A", "B"], {"type": "Point", "coordinates": [11.0, 47.0000000004]})
    assert g1 == g2


def test_neuer_hash_behaelt_nicht_uebernommene_gruppe():
    i = ab.Inhalt(name="A", district_codes=None, geometry=None, anrufgruppe="EIGEN", zusatz_kanaele=[])
    alt = f"{ab.gebiet_hash('alt', None, None)}:{ab.NIE}"
    h = ab.neuer_hash(alt, i, gebiet=True, funk=False)
    assert h.endswith(":" + ab.NIE)
    assert h.startswith(ab.gebiet_hash("A", None, None))
