# Teilungen über Wegpunkte planen (Schritt 2a) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Teilungspunkt, Gruppen und Treffpunkt vor der Abfahrt planen, mit Route und Zeiten je Gruppe; am Punkt bestätigt ein Mensch.

**Architecture:** Die Gruppe ist bis zur Teilung ein Unterkonvoi ohne `geteilt_at` und ohne Fahrzeuge; `geplante_teilungen` verknüpft sie mit den Wegpunkten des Stamms. Start, Ziel und Abmarsch der Gruppe werden aus dem Stamm abgeleitet (`abgleichen`), nie doppelt gepflegt. Beim Teilen wird ihre Route aus beiden Stücken zusammengesetzt, ohne GraphHopper.

**Spec:** `docs/superpowers/specs/2026-12-28-konvoi-zusammenfuehren-und-planen-design.md` (Schritt 2; Automatik `auto_teilen` samt „Rückgängig“ einer Teilung kommt mit 2b)

## Global Constraints

- Sperre: erst Stamm (`gruppen.sperren`), dann Zuordnungen nach Fahrzeug-ID. Eine vorbereitete Gruppe gehört noch nicht zur Familie: gesperrt wird immer der Stamm aus dem Plan.
- Nur `admin`/`planer`, kein MCP-Werkzeug. Freigegebene Bilanz: 409.
- Der Stamm wird mit den Maßen aller geroutet, die in ihm fahren **oder zurückkommen**; die Gruppe mit denen ihrer vorgemerkten Fahrzeuge.
- Eine vorbereitete Gruppe geht nie auf die Aktionsseite, auch nicht mit Eintrag, und danach erst ab der Stichzeit.
- Wartezeit steht in `waypoints.wartezeit_min`, nie in `hold_duration_min`.

## Review Focus

- Treffpunkt und Teilung am selben Hafen: der Hinweis zum Zusammenführen kommt nicht sofort nach dem Teilen (Task 4).
- Mehrmaliges Nachziehen lässt weder Haltezeit noch Wartezeit wachsen (Task 2).
- Teilungspunkt löschen, umsortieren oder verschieben (Task 3).
- Rückweg nach der Teilung neu berechnet: die Maße der Rückkehrer zählen (Task 3).
- Doppelklick auf „Teilen“: einmal geteilt (Task 4).

## Tasks

1. **Datenmodell**: Migration `0110`, Modell `GeplanteTeilung`, `Waypoint.wartezeit_min`, Export.
2. **Zeitplan über die Familie**: `schedule.calculate_schedule(…, fruehestens)`, `zeitplan.nachziehen` rechnet Stamm → Gruppen → Treffpunkt; Leser der Haltezeit zählen die Wartezeit mit.
3. **Planen**: `services/geplante_teilung.py` (`pruefen` rein, `anlegen`, `aendern`, `entfernen`, `abgleichen`, `uebersicht`, `fahrzeuge_fuer_route`), Routen `…/teilungen`, Schutz an Wegpunkten, Status, Fahrzeugen und Löschen.
4. **Am Punkt**: `services/routen_verbund.py` (rein), `ausfuehren`, Erkennung im Takt (`punkte_loop`), Zusammenführen setzt den Plan mit; Aktionsseite.
5. **Ausdrucke**: Marschbefehl, Word-Vorlage (`teilungen`), Roadbook, GPX.
6. **Oberfläche**: Dialog, Wegpunktliste, Karte, Abzeichen, Hinweis in Planung und Tracking.
7. **Doku, Changelog, ganze Suite, unabhängige Prüfung, PR.**
