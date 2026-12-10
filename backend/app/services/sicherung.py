"""Instanz-Sicherung im Portal: Zustand aus dem Spiegel des Updaters.

Rein: ``status`` liest nichts und kennt keine Uhr. Die Route liest
``/update_status/sicherung.json`` (der Updater spiegelt dort Index, letzten Lauf und
``.laeuft`` aus ``BACKUP_DIR``, das das Backend nicht lesen darf) und reicht das
geparste Dict samt ``jetzt`` herein.

Regeln:

* Kein Spiegel, ein unlesbarer oder einer, dessen ``gespiegelt_at`` älter als
  ``SPIEGEL_ALT_S`` ist: ``updater_alt`` — der Updater spiegelt gerade nicht (läuft nicht,
  ist alt oder arbeitet an einem Update/Regionswechsel), jede andere Aussage wäre geraten.
* ``.laeuft`` trägt ``beginn`` (UTC). Älter als die Frist oder ohne lesbaren ``beginn``:
  abgebrochen — ``laeuft`` false, Zustand ``fehler``. Sonst zeigte das Portal „läuft" für
  immer. Die Frist schickt der Updater mit (``hold_max_s``, sein ``BACKUP_HOLD_MAX``),
  damit beide mit derselben Zahl rechnen; ``HOLD_MAX_S`` gilt nur ohne sie (älterer
  Updater) oder bei einem unplausiblen Wert.
* ``letzte_erfolgreiche`` kommt aus ``ende`` (UTC) der vollständigen Einträge und aus
  einem ``letzter_lauf`` mit Ergebnis ok — nie aus Ordnernamen (Ortszeit des Hosts bzw.
  UTC des Updaters). Ordner ohne ``status.json`` (``beginn``/``ende`` null, von vor dem
  Backup-Portal) stehen in der Liste, zählen aber nicht und sind kein Fehler; gibt es nur
  solche, ist es eine Warnung (Alter unbekannt).
* Kopie außer Haus (``offsite``): ein Block neben der Sicherung, vom Updater unter
  ``spiegel["offsite"]`` gespiegelt. Er trägt nie Ziel, Bucket oder Zugang — ``anbieter``
  ist nur der Typ aus ``offsite.json``. ``.offsite-laeuft`` älter als die Frist (``hold_max_s``
  im Block, sonst ``OFFSITE_HOLD_MAX_S``) oder vom Updater als ``verwaist`` gemeldet (die
  Marke liegt, aber kein Upload hält die Sperre — der Lauf ist gestorben): abgebrochen
  (``fehler``). Letzter Lauf ``fehler``: ``fehler``. Keine erfolgreiche Übertragung oder
  älter als ``WARN_STUNDEN``: ``warnung``. ``nicht_eingerichtet`` ist kein Fehler. Modus und
  Aufbewahrung kommen aus der Konfiguration des Ziels.
* Mehrere Ziele (``offsite.ziele`` = Konfiguration aus ``ziel.env``, Laufstand je Ziel in
  ``status.ziele`` unter derselben ``id``): je Ziel ``ok``/``warnung``/``fehler``/``pausiert``/
  ``wartend`` (``aktiv_ab`` in der Zukunft). Gesamt zählt der schlechteste **aktive** Zustand;
  pausierte und wartende zählen nicht. Keine Ziele oder nur wartende: ``nicht_eingerichtet``;
  alle aktiven pausiert: ``warnung``. Abbruch/verwaist gilt am Gesamtblock. Ein Spiegel ohne
  ``ziele`` (älterer Updater) ergibt ein Ziel ``standard`` aus dem bisherigen Block. Die flachen
  Felder (``modus``, ``anbieter``, ``letzter_lauf`` …) beschreiben das erste aktive Ziel.
* ``einbinden`` und ``zeitplan`` (nur Positivlisten) stehen außer bei ``updater_alt`` im Status,
  ``ziel`` kommt vor dem Index aus dem Spiegel. ``zeitplan.art`` ist ``updater`` nur, wenn der
  Updater den Zeitplan wirklich führt (``.env`` **und** ``backup.sh`` neu genug);
  ``uebernehmbar``: das Portal kann ihn ihm geben. ``auftraege`` nennt die Auftragsarten, die
  der Updater ausführt (``None`` = älterer Updater, der das Feld nicht kennt).
* Register (``services/offsite_register``): je Ziel ``vorlage`` (Registerschlüssel oder
  ``None``), ``offsite.typen`` = die ``rclone_typ``-Schlüssel, die das Skript auf dem Host kennt
  (``None`` = unbekannt). ``skripte`` sagt, ob die Karte „Skripte aktualisieren“ anbietet:
  bei ``einbinden.skripte_veraltet`` oder Vorlagen, die in ``typen`` fehlen — nur, wenn der
  Updater den Auftrag ``skripte`` kennt, ``einbinden.moeglich`` ist und die Sicherung
  eingebunden ist (vorher lädt das Einbinden dieselben Skripte).
"""
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from app.services import offsite_register

SPIEGEL = "/update_status/sicherung.json"
TRIGGER = "/update_status/backup-trigger"
WARN_STUNDEN = 48
SPIEGEL_ALT_S = 600
# Vorgaben, falls der Updater keine Frist mitschickt (aelter als hold_max_s im Spiegel).
HOLD_MAX_S = 7200  # Vorgabe von BACKUP_HOLD_MAX (docker/updater/sicherung.sh)
OFFSITE_TRIGGER = "/update_status/offsite-trigger"
OFFSITE_HOLD_MAX_S = 21600  # Vorgabe von OFFSITE_HOLD_MAX (sicherung.sh, docker-compose.yml)
# Was als Frist aus dem Spiegel gilt; darausserhalb ist es ein Tippfehler in der .env.
_FRIST_MIN_S = 60
_FRIST_MAX_S = 7 * 86400


def _frist(wert: Any, vorgabe: int) -> int:
    if isinstance(wert, int) and not isinstance(wert, bool) and _FRIST_MIN_S <= wert <= _FRIST_MAX_S:
        return wert
    return vorgabe


def _dauer(sekunden: int) -> str:
    if sekunden % 3600 == 0:
        h = sekunden // 3600
        return "1 Stunde" if h == 1 else f"{h} Stunden"
    m = sekunden // 60
    return "1 Minute" if m == 1 else f"{m} Minuten"


def _zeit(wert: Any) -> datetime | None:
    if not isinstance(wert, str):
        return None
    try:
        t = datetime.fromisoformat(wert.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _dict(x: Any) -> dict:
    return x if isinstance(x, dict) else {}


def _antwort(zustand: str, grund: str | None, **kw: Any) -> dict:
    r: dict[str, Any] = {
        "zustand": zustand, "grund": grund, "laeuft": False, "letzter_lauf": None,
        "sicherungen": [], "ziel": None, "aufbewahrung_tage": None, "letzte_erfolgreiche": None,
    }
    r.update(kw)
    return r


# Nur diese Felder aus offsite.json gehen hinaus; nie Ziel, Bucket, Pfad.
_OFFSITE_FELDER = ("ergebnis", "beginn", "ende", "ordner_neu", "bytes_neu", "modus",
                   "aufbewahrung_tage", "anbieter", "meldung", "ausloeser", "letzte_erfolgreiche")
_UHR_TOLERANZ_S = 300


def _offsite_antwort(zustand: str, grund: str | None, **kw: Any) -> dict:
    r: dict[str, Any] = {
        "zustand": zustand, "grund": grund, "laeuft": False, "modus": None,
        "aufbewahrung_tage": None, "anbieter": None, "letzte_erfolgreiche": None,
        "letzter_lauf": None, "ziele": [], "typen": None,
    }
    r.update(kw)
    return r


_ZIEL_FELDER = ("id", "name", "art", "modus", "aufbewahrung_tage", "pausiert", "aktiv_ab",
                "aenderung_ab", "hostkey", "angelegt_von", "vorlage")
ZIEL_ID = re.compile(r"^[a-z0-9-]{1,32}$")
ZIEL_ARTEN = ("s3", "rclone", "webdav", "sftp", "onedrive", "rclone_typ")
# Registerschlüssel (Vorlage eines Ziels, Typen des Skripts): wie _rc_schluessel_gueltig im Updater.
REGISTER_SCHLUESSEL = re.compile(r"^[a-z0-9_]{1,32}$")
_EINBINDEN_FELDER = ("moeglich", "grund", "installation", "ziel", "ziel_quelle",
                     "skripte_veraltet", "timer_gefunden", "unit_ohne_ausloeser", "befehl")
_SCHLECHT = {"ok": 0, "warnung": 1, "fehler": 2}


def _str_oder_none(x: Any) -> str | None:
    return x if isinstance(x, str) else None


def _zahl_oder_none(x: Any) -> int | None:
    return x if isinstance(x, int) and not isinstance(x, bool) else None


def _einbinden(spiegel: dict) -> dict | None:
    e = spiegel.get("einbinden")
    if not isinstance(e, dict):
        return None
    return {k: e[k] for k in _EINBINDEN_FELDER if k in e}


def _zeitplan(spiegel: dict) -> dict | None:
    z = spiegel.get("zeitplan")
    if not isinstance(z, dict):
        return None
    return {"art": _str_oder_none(z.get("art")), "uebernehmbar": z.get("uebernehmbar") is True,
            "uhrzeit": _str_oder_none(z.get("uhrzeit")),
            "aufbewahrung_tage": _zahl_oder_none(z.get("aufbewahrung_tage")),
            "tz": _str_oder_none(z.get("tz"))}


# Auftragsarten, die es gibt (wie ``sicherung_auftrag.ARTEN``; hier ohne Import, das Modul bleibt rein).
_AUFTRAG_ARTEN = ("einbinden", "skripte", "verzeichnis", "zeitplan", "ziel_anlegen", "ziel_aendern",
                  "ziel_pausieren", "ziel_fortsetzen", "ziel_entfernen", "ziel_abbrechen")


def _auftraege(spiegel: dict) -> list[str] | None:
    """Arten, die der Updater ausführt; ``None``, wenn er sie nicht nennt (älterer Updater)."""
    a = spiegel.get("auftraege")
    if not isinstance(a, list):
        return None
    return [x for x in _AUFTRAG_ARTEN if x in a]


def _ziel_konfig(z: Any) -> dict | None:
    """Ein Ziel aus dem Spiegel, nur die Positivliste und mit geprüften Typen."""
    if not isinstance(z, dict) or not isinstance(z.get("id"), str) or not ZIEL_ID.fullmatch(z["id"]):
        return None
    name = z.get("name")
    modus = z.get("modus")
    return {
        "id": z["id"], "name": name if isinstance(name, str) and name else z["id"],
        "art": z.get("art") if z.get("art") in ZIEL_ARTEN else None,
        "modus": modus if modus in ("anbieter", "server") else None,
        "aufbewahrung_tage": _zahl_oder_none(z.get("aufbewahrung_tage")),
        "pausiert": z.get("pausiert") is True,
        "aktiv_ab": _str_oder_none(z.get("aktiv_ab")),
        "aenderung_ab": _str_oder_none(z.get("aenderung_ab")),
        "hostkey": _str_oder_none(z.get("hostkey")),
        "angelegt_von": _str_oder_none(z.get("angelegt_von")),
        "vorlage": _register_schluessel(z.get("vorlage")),
    }


def _register_schluessel(x: Any) -> str | None:
    return x if isinstance(x, str) and REGISTER_SCHLUESSEL.fullmatch(x) else None


def _typen(spiegel: dict) -> list[str] | None:
    """Typen der Art ``rclone_typ``, die das Skript auf dem Host kennt (``offsite.typen``).

    ``None``: unbekannt (älterer Updater, altes Skript oder keine Liste)."""
    off = spiegel.get("offsite")
    t = off.get("typen") if isinstance(off, dict) else None
    if not isinstance(t, list):
        return None
    return [x for x in t if _register_schluessel(x) is not None]


def _skripte(einbinden: dict | None, auftraege: list[str] | None, typen: list[str] | None, *,
             eingebunden: bool) -> dict:
    """Knopf „Skripte aktualisieren“: bei veralteten Skripten oder Typen, die dem Skript fehlen.

    Nur bei eingebundener Sicherung — vorher lädt das Einbinden dieselben Skripte."""
    fehlend = [k for k, v in offsite_register.VORLAGEN.items()
               if v.weg == "rclone_typ" and k not in (typen or ())]
    veraltet = bool(einbinden and einbinden.get("skripte_veraltet") is True)
    moeglich = bool(einbinden and einbinden.get("moeglich") is True)
    return {"angeboten": (veraltet or bool(fehlend)) and "skripte" in (auftraege or ()) and moeglich
            and eingebunden,
            "fehlende_typen": sorted(fehlend), "veraltet": veraltet}


def _ab_text(ab: str | None) -> str:
    t = _zeit(ab)
    if t is None or t.year >= 9999:
        return "Das Ziel ist noch nicht aktiv."
    try:
        from zoneinfo import ZoneInfo
        lokal = t.astimezone(ZoneInfo("Europe/Berlin"))
        return f"Ziel wird am {lokal:%d.%m.%Y um %H:%M} Uhr aktiv."
    except Exception:  # noqa: BLE001 - keine Zeitzonendaten: UTC nennen
        return f"Ziel wird am {t.astimezone(timezone.utc):%d.%m.%Y um %H:%M} Uhr (UTC) aktiv."


def _ziel_zustand(ziel: dict, lauf: dict | None, jetzt: datetime) -> dict:
    """Zustand eines Ziels aus Konfiguration und letztem Lauf (Eintrag aus ``status.ziele``)."""
    if ziel.get("pausiert"):
        return {"zustand": "pausiert", "grund": "Das Ziel ist pausiert.",
                "letzter_lauf": None, "letzte_erfolgreiche": None, "anbieter": None}
    ab = ziel.get("aktiv_ab")
    if ab is not None and (_zeit(ab) is None or _zeit(ab) > jetzt):
        return {"zustand": "wartend", "grund": _ab_text(ab),
                "letzter_lauf": None, "letzte_erfolgreiche": None, "anbieter": None}
    st = lauf
    if st is not None and st.get("ergebnis") == "nicht_eingerichtet":
        # offsite.sh schreibt das nur ohne Ziel; sagt der Updater jetzt "eingerichtet",
        # ist der Stand von vor der Einrichtung — wie "noch kein Lauf".
        st = None
    if st is not None and st.get("ergebnis") is None and st.get("letzte_erfolgreiche") is None:
        st = None  # Ziel ohne bisherigen Lauf (offsite.json trägt dann nur Nullen)

    # offsite.sh traegt die letzte gelungene Uebertragung ueber Fehler hinweg mit
    # (letzte_erfolgreiche); aeltere Fassungen kennen das Feld nicht: dann nur ein ok-Lauf.
    ende = None
    if st:
        kandidaten = [_zeit(st.get("letzte_erfolgreiche"))]
        if st.get("ergebnis") == "ok":
            kandidaten.append(_zeit(st.get("ende")))
        # Zukunft (Uhrenabweichung) gilt als unbekannt, sonst bliebe es ewig ok.
        for k in kandidaten:
            if k is not None and (k - jetzt).total_seconds() <= _UHR_TOLERANZ_S:
                ende = k
                break
    zustand, grund = "ok", None
    if st and st.get("ergebnis") == "fehler":
        zustand = "fehler"
        meldung = st.get("meldung")
        grund = meldung if isinstance(meldung, str) and meldung else "Der letzte Upload ist fehlgeschlagen."
    elif ende is None:
        zustand, grund = "warnung", "Es wurde noch keine erfolgreiche Übertragung außer Haus gemeldet."
    elif jetzt - ende > timedelta(hours=WARN_STUNDEN):
        zustand = "warnung"
        grund = f"Die letzte erfolgreiche Übertragung außer Haus ist älter als {WARN_STUNDEN} Stunden."
    anbieter = st.get("anbieter") if st else None
    return {
        "zustand": zustand, "grund": grund,
        "letzter_lauf": {k: st[k] for k in _OFFSITE_FELDER if k in st} if st else None,
        "letzte_erfolgreiche": _iso(ende) if ende else None,
        "anbieter": anbieter if isinstance(anbieter, str) else None,
    }


def _ziele_lesen(off: dict) -> list[tuple[dict, dict | None]]:
    """(Konfiguration, Laufstand) je Ziel. Ohne ``ziele`` (älterer Updater): ein Ziel ``standard``."""
    st = off.get("status") if isinstance(off.get("status"), dict) else None
    if "ziele" not in off:
        modus = st.get("modus") if st and st.get("modus") is not None else off.get("modus")
        tage = st.get("aufbewahrung_tage") if st and st.get("aufbewahrung_tage") is not None \
            else off.get("aufbewahrung_tage")
        konfig = _ziel_konfig({"id": "standard", "name": "standard", "modus": modus,
                               "aufbewahrung_tage": tage})
        return [(konfig, st)]
    laeufe: dict[str, dict] = {}
    if st and isinstance(st.get("ziele"), list):
        for e in st["ziele"]:
            if isinstance(e, dict) and isinstance(e.get("id"), str):
                # Der Auslöser gehört zum ganzen Lauf, nicht zum Eintrag.
                laeufe[e["id"]] = {**e, "ausloeser": e.get("ausloeser", st.get("ausloeser"))} \
                    if st.get("ausloeser") is not None else e
    roh = off["ziele"] if isinstance(off["ziele"], list) else []
    out = []
    for z in roh:
        k = _ziel_konfig(z)
        if k is not None:
            out.append((k, laeufe.get(k["id"])))
    return out


def _offsite(spiegel: dict, jetzt: datetime) -> dict:
    r = _offsite_ohne_typen(spiegel, jetzt)
    r["typen"] = _typen(spiegel)
    return r


def _offsite_ohne_typen(spiegel: dict, jetzt: datetime) -> dict:
    off = spiegel.get("offsite")
    if not isinstance(off, dict):
        return _offsite_antwort(
            "nicht_eingerichtet",
            "Der Updater meldet keinen Stand für die Kopie außer Haus (Updater zu alt oder noch nicht aktualisiert).")
    if not off.get("eingerichtet"):
        grund = off.get("grund")
        return _offsite_antwort("nicht_eingerichtet",
                                grund if isinstance(grund, str) and grund else "Nicht eingerichtet.")

    frist = _frist(off.get("hold_max_s"), OFFSITE_HOLD_MAX_S)
    laeuft = abgebrochen = verwaist = False
    if off.get("laeuft") is not None:
        beginn = _zeit(_dict(off["laeuft"]).get("beginn"))
        if off.get("verwaist") is True:
            # Marke liegt, Sperre frei: der Lauf ist gestorben (z. B. Updater ersetzt).
            abgebrochen = verwaist = True
        elif beginn is None or (jetzt - beginn).total_seconds() > frist:
            abgebrochen = True
        else:  # auch Beginn in der Zukunft (Uhrenabweichung) gilt als laufend
            laeuft = True

    ziele = []
    for konfig, lauf in _ziele_lesen(off):
        ziele.append({**konfig, **_ziel_zustand(konfig, lauf, jetzt)})
    aktive = [z for z in ziele if z["zustand"] not in ("pausiert", "wartend")]
    if not ziele:
        return _offsite_antwort("nicht_eingerichtet", "Nicht eingerichtet.", ziele=ziele)

    if aktive:
        schlechtester = max(aktive, key=lambda z: _SCHLECHT.get(z["zustand"], 0))
        zustand, grund = schlechtester["zustand"], schlechtester["grund"]
    elif any(z["zustand"] == "pausiert" for z in ziele):
        zustand, grund = "warnung", "Alle Ziele sind pausiert — es wird nichts außer Haus kopiert."
    else:
        zustand, grund = "nicht_eingerichtet", ziele[0]["grund"]
    if verwaist:
        zustand, grund = "fehler", ("Upload abgebrochen (der Vorgang läuft nicht mehr, etwa nach einem "
                                    "Update des Updaters). Der nächste Upload holt ihn nach.")
    elif abgebrochen:
        zustand, grund = "fehler", f"Upload abgebrochen (läuft seit über {_dauer(frist)} nicht mehr)."

    # Die flachen Felder (Karte vor der Zielliste) beschreiben das erste aktive Ziel.
    haupt = (aktive or ziele)[0]
    return _offsite_antwort(
        zustand, grund, laeuft=laeuft, ziele=ziele,
        letzter_lauf=haupt["letzter_lauf"], modus=haupt["modus"],
        aufbewahrung_tage=haupt["aufbewahrung_tage"], anbieter=haupt["anbieter"],
        letzte_erfolgreiche=haupt["letzte_erfolgreiche"],
    )


def status(spiegel: dict | None, jetzt: datetime) -> dict:
    r = _sicherung_status(spiegel, jetzt)
    if r["zustand"] in ("updater_alt", "nicht_eingebunden") or not isinstance(spiegel, dict):
        r["offsite"] = _offsite_antwort("nicht_eingerichtet", r["grund"])
        if r["zustand"] == "nicht_eingebunden" and isinstance(spiegel, dict):
            r["offsite"]["typen"] = _typen(spiegel)
    else:
        r["offsite"] = _offsite(spiegel, jetzt)
    if r["zustand"] != "updater_alt" and isinstance(spiegel, dict):
        r["einbinden"] = _einbinden(spiegel)
        r["zeitplan"] = _zeitplan(spiegel)
        r["auftraege"] = _auftraege(spiegel)
    else:
        r["einbinden"] = None
        r["zeitplan"] = None
        r["auftraege"] = None
    r["skripte"] = _skripte(r["einbinden"], r["auftraege"], r["offsite"]["typen"],
                            eingebunden=r["zustand"] not in ("updater_alt", "nicht_eingebunden"))
    return r


def _sicherung_status(spiegel: dict | None, jetzt: datetime) -> dict:
    if not isinstance(spiegel, dict):
        return _antwort("updater_alt", "Der Updater meldet gerade keinen Sicherungsstand "
                        "(Statusdatei fehlt oder ist unlesbar).")
    gespiegelt = _zeit(spiegel.get("gespiegelt_at"))
    if gespiegelt is None or (jetzt - gespiegelt).total_seconds() > SPIEGEL_ALT_S:
        # Auch ein Updater mitten in einem Update oder Regionswechsel spiegelt nicht:
        # neutral bleiben, keine Aussage über seine Version.
        return _antwort("updater_alt", "Der Updater meldet gerade keinen Sicherungsstand "
                        f"(seit über {SPIEGEL_ALT_S // 60} Minuten keine Aktualisierung).")
    if not spiegel.get("eingebunden"):
        grund = spiegel.get("grund")
        return _antwort("nicht_eingebunden",
                        grund if isinstance(grund, str) and grund else "Die Sicherung ist nicht eingebunden.",
                        ziel=_str_oder_none(spiegel.get("ziel")))

    index = _dict(spiegel.get("index"))
    eintraege = [e for e in (index.get("sicherungen") or []) if isinstance(e, dict)] \
        if isinstance(index.get("sicherungen"), list) else []
    letzter = spiegel.get("letzter_lauf") if isinstance(spiegel.get("letzter_lauf"), dict) else None

    # läuft / abgebrochen
    frist = _frist(spiegel.get("hold_max_s"), HOLD_MAX_S)
    laeuft = False
    abgebrochen = False
    if spiegel.get("laeuft") is not None:
        beginn = _zeit(_dict(spiegel["laeuft"]).get("beginn"))
        if beginn is not None and 0 <= (jetzt - beginn).total_seconds() <= frist:
            laeuft = True
        elif beginn is None or (jetzt - beginn).total_seconds() > frist:
            abgebrochen = True
        else:  # Beginn in der Zukunft (Uhrenabweichung): als laufend behandeln
            laeuft = True

    # letzte erfolgreiche Sicherung (UTC-Zeiten, nie Ordnernamen)
    kandidaten = [_zeit(e.get("ende")) for e in eintraege if e.get("vollstaendig") is True]
    if letzter and letzter.get("ergebnis") == "ok":
        kandidaten.append(_zeit(letzter.get("ende")))
    kandidaten = [k for k in kandidaten if k is not None]
    erfolgreiche = max(kandidaten) if kandidaten else None
    nur_altbestand = erfolgreiche is None and any(
        e.get("beginn") is None and e.get("ende") is None for e in eintraege)

    zustand, grund = "ok", None
    if abgebrochen:
        zustand, grund = "fehler", f"Die letzte Sicherung wurde abgebrochen (läuft seit über {_dauer(frist)} nicht mehr)."
    elif letzter and letzter.get("ergebnis") == "fehler":
        zustand = "fehler"
        meldung = letzter.get("meldung")
        grund = meldung if isinstance(meldung, str) and meldung else "Die letzte Sicherung ist fehlgeschlagen."
    elif erfolgreiche is None:
        zustand = "warnung"
        grund = ("Es gibt nur Sicherungen aus der Zeit vor dem Backup-Portal; ihr Alter ist unbekannt."
                 if nur_altbestand else "Es wurde noch keine erfolgreiche Sicherung gefunden.")
    elif jetzt - erfolgreiche > timedelta(hours=WARN_STUNDEN):
        zustand = "warnung"
        grund = f"Die letzte erfolgreiche Sicherung ist älter als {WARN_STUNDEN} Stunden."

    aufb = index.get("aufbewahrung_tage")
    return _antwort(
        zustand, grund, laeuft=laeuft, letzter_lauf=letzter, sicherungen=eintraege,
        ziel=_str_oder_none(spiegel.get("ziel")) or _str_oder_none(index.get("ziel")),
        aufbewahrung_tage=aufb if isinstance(aufb, int) and not isinstance(aufb, bool) else None,
        letzte_erfolgreiche=_iso(erfolgreiche) if erfolgreiche else None,
    )
