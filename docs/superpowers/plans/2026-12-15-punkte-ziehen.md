# Punkte ziehen Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Wegpunkt-, Start- und Zielmarker der Planungskarte ziehbar; Loslassen speichert und rechnet neu.
**Architecture:** `MapView` bekommt `onPunktZiehen(marker, lat, lon) => Promise<boolean>`; nur mit Callback sind Marker `draggable`. Bei `false` springt der Marker zurück. Die Planung speichert über die Aufrufe der Adresssuche und rechnet bei vorhandener Route neu.
**Tech Stack:** Svelte 5, MapLibre GL, Playwright.
**Spec:** `docs/superpowers/specs/2026-12-15-punkte-ziehen-design.md`

## Global Constraints
- Kein Callback = nicht ziehbar (Tracking, Fahrer-, Lese-, Share-Link unverändert).
- Callback nur bei `darfRouteZiehen && !loading` — damit startet während einer Berechnung keine zweite.

## Review Focus
- Klick ohne Bewegung: Popup öffnet, kein Speichern (Test).
- Server lehnt ab (422 Kartengebiet): Marker zurück, Meldung sichtbar (Test).
- Beobachter: nicht ziehbar (Test).
- Ohne Route: speichern, keine Berechnung (Test).
- Ziehen eines Markers löst keinen Kartenklick aus (Punkt setzen) — durch den Test „genau ein PUT“ mit abgedeckt.

### Task 1: Ziehen in MapView und Planung
**Files:** Modify `frontend/src/lib/components/MapView.svelte`, `frontend/src/routes/o/[slug]/plan/+page.svelte`; Create `frontend/e2e/punkte-ziehen.spec.ts`; Doku `wiki/Konvoi-Planung.md`, `CLAUDE.md`.
- [ ] Tests schreiben: Wegpunkt ziehen → `PUT /api/convoys/{id}/waypoints/{wp}` mit `lat`/`lon` → `calculate-route`; Start ziehen → `PUT /api/convoys/{id}` mit `start_point`; Ablehnung → Marker an alter Stelle, Fehlertext; Klick → kein PUT; Beobachter → kein PUT; ohne Route → keine Berechnung.
- [ ] Laufen lassen, schlagen fehl.
- [ ] `onPunktZiehen` in MapView, `punktGezogen` in der Planung.
- [ ] Tests grün, `npm run check`, Commit.
