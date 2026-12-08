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
  Aufbewahrung kommen aus dem letzten Lauf, vor dem ersten aus ``offsite.env`` (Updater).
"""
from datetime import datetime, timedelta, timezone
from typing import Any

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
        "letzter_lauf": None,
    }
    r.update(kw)
    return r


def _offsite(spiegel: dict, jetzt: datetime) -> dict:
    off = spiegel.get("offsite")
    if not isinstance(off, dict):
        return _offsite_antwort(
            "nicht_eingerichtet",
            "Der Updater meldet keinen Stand für die Kopie außer Haus (Updater zu alt oder noch nicht aktualisiert).")
    if not off.get("eingerichtet"):
        grund = off.get("grund")
        return _offsite_antwort("nicht_eingerichtet",
                                grund if isinstance(grund, str) and grund else "Nicht eingerichtet.")
    st = off.get("status") if isinstance(off.get("status"), dict) else None
    if st is not None and st.get("ergebnis") == "nicht_eingerichtet":
        # offsite.sh schreibt das nur ohne offsite.env; sagt der Updater jetzt "eingerichtet",
        # ist der Stand von vor der Einrichtung — wie "noch kein Lauf".
        st = None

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
    if verwaist:
        zustand, grund = "fehler", ("Upload abgebrochen (der Vorgang läuft nicht mehr, etwa nach einem "
                                    "Update des Updaters). Der nächste Upload holt ihn nach.")
    elif abgebrochen:
        zustand, grund = "fehler", f"Upload abgebrochen (läuft seit über {_dauer(frist)} nicht mehr)."
    elif st and st.get("ergebnis") == "fehler":
        zustand = "fehler"
        meldung = st.get("meldung")
        grund = meldung if isinstance(meldung, str) and meldung else "Der letzte Upload ist fehlgeschlagen."
    elif ende is None:
        zustand, grund = "warnung", "Es wurde noch keine erfolgreiche Übertragung außer Haus gemeldet."
    elif jetzt - ende > timedelta(hours=WARN_STUNDEN):
        zustand = "warnung"
        grund = f"Die letzte erfolgreiche Übertragung außer Haus ist älter als {WARN_STUNDEN} Stunden."

    # Vor dem ersten Lauf (oder bei einem Stand ohne die Felder) aus offsite.env.
    modus = st.get("modus") if st and st.get("modus") is not None else off.get("modus")
    aufb = st.get("aufbewahrung_tage") if st and st.get("aufbewahrung_tage") is not None \
        else off.get("aufbewahrung_tage")
    anbieter = st.get("anbieter") if st else None
    return _offsite_antwort(
        zustand, grund, laeuft=laeuft,
        letzter_lauf={k: st[k] for k in _OFFSITE_FELDER if k in st} if st else None,
        modus=modus if modus in ("anbieter", "server") else None,
        aufbewahrung_tage=aufb if isinstance(aufb, int) and not isinstance(aufb, bool) else None,
        anbieter=anbieter if isinstance(anbieter, str) else None,
        letzte_erfolgreiche=_iso(ende) if ende else None,
    )


def status(spiegel: dict | None, jetzt: datetime) -> dict:
    r = _sicherung_status(spiegel, jetzt)
    if r["zustand"] in ("updater_alt", "nicht_eingebunden") or not isinstance(spiegel, dict):
        r["offsite"] = _offsite_antwort("nicht_eingerichtet", r["grund"])
    else:
        r["offsite"] = _offsite(spiegel, jetzt)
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
                        grund if isinstance(grund, str) and grund else "Die Sicherung ist nicht eingebunden.")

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
        ziel=index.get("ziel") if isinstance(index.get("ziel"), str) else None,
        aufbewahrung_tage=aufb if isinstance(aufb, int) and not isinstance(aufb, bool) else None,
        letzte_erfolgreiche=_iso(erfolgreiche) if erfolgreiche else None,
    )
