import { test, expect } from '@playwright/test';
import {
	stand, teilLinie, wegpunktStaende, naechsterWegpunktM, Fortschritt, ABSEITS_M,
} from '../src/lib/tracking/restroute';

/**
 * Wie weit auf der Route ein Fahrzeug ist und welches Stück noch zu zeigen ist.
 * Reine Rechnung ohne Browser.
 *
 * Die Strecke: 0,01° nach Osten (≈ 680 m bei 52°), dann zurück auf derselben
 * Straße und danach 0,01° nach Norden — der Abschnitt nach Osten wird also
 * doppelt befahren, wie an einer Wendestelle.
 */
const HIN: number[][] = [[13.0, 52.0], [13.01, 52.0]];
const WENDE: number[][] = [...HIN, [13.0, 52.0], [13.0, 52.01]];
const pkt = (lon: number, lat: number) => ({ lon, lat });

test('ohne bisherigen Stand gilt die erste Vorbeifahrt', () => {
	const m = stand(WENDE, pkt(13.005, 52.0), null)!;
	expect(m).toBeGreaterThan(300);
	expect(m).toBeLessThan(400);
});

test('auf dem doppelt befahrenen Stück springt der Stand nicht zurück auf die Hinfahrt', () => {
	// Bisher 800 m: kurz nach der Wende, schon auf der Rückfahrt.
	const zurueck = stand(WENDE, pkt(13.005, 52.0), 800)!;
	expect(zurueck).toBeGreaterThan(900); // Rückfahrt (≈ 1020 m), nicht Hinfahrt (≈ 340 m)
});

test('auf dem doppelt befahrenen Stück springt der Stand nicht voraus auf die Rückfahrt', () => {
	const hin = stand(WENDE, pkt(13.006, 52.0), 300)!;
	expect(hin).toBeLessThan(500);
});

test('der Stand wandert nur vorwärts — GPS-Zittern zieht ihn nicht zurück', () => {
	expect(stand(HIN, pkt(13.004, 52.0), 400)).toBe(400);
});

test('ein Fix weit neben der Route ändert nichts', () => {
	const weit = 52.0 + (ABSEITS_M * 2) / 111_000;
	expect(stand(HIN, pkt(13.008, weit), 100)).toBe(100);
	expect(stand(HIN, pkt(13.008, weit), null)).toBeNull();
});

test('teilLinie schneidet an den Metern und setzt die Enden auf die Linie', () => {
	const linie = teilLinie(HIN, 170, 510)!;
	expect(linie.length).toBe(2);
	expect(linie[0][0]).toBeCloseTo(13.0025, 3);
	expect(linie[1][0]).toBeCloseTo(13.0075, 3);
	expect(teilLinie(HIN, 0)!.length).toBe(2);
	expect(teilLinie(HIN, 10_000)).toBeNull();
	// Stützpunkte dazwischen bleiben erhalten.
	const lang = teilLinie(WENDE, 100, 1500)!;
	expect(lang.length).toBe(4);
});

test('Wegpunkte werden in Reihenfolge auf die Route gelegt, jeder ab dem vorigen', () => {
	// Erst die Wende im Osten, dann der Ausgangspunkt nach der Rückfahrt.
	const ms = wegpunktStaende(WENDE, [pkt(13.01, 52.0), pkt(13.0, 52.0)]);
	expect(ms[0]).toBeGreaterThan(600);
	expect(ms[1]!).toBeGreaterThan(ms[0]!);
});

test('der nächste Wegpunkt liegt vor dem Stand; dahinter kommt das Ende der Route', () => {
	expect(naechsterWegpunktM([200, 700, null], 300, 1500)).toBe(700);
	expect(naechsterWegpunktM([200, 700], 690, 1500)).toBe(1500); // in Reichweite gilt als erreicht
	expect(naechsterWegpunktM([], 0, 1500)).toBe(1500);
});

test('Fortschritt merkt sich den Stand je Fahrzeug und fängt nur bei neuer Route von vorn an', () => {
	const f = new Fortschritt();
	f.aktualisieren(WENDE, [{ vehicle_id: 'a', lon: 13.009, lat: 52.0 }]);
	f.aktualisieren(WENDE, [{ vehicle_id: 'a', lon: 13.008, lat: 52.0 }]); // zurück um 70 m: GPS-Zittern, bleibt stehen
	const s = f.aktualisieren(WENDE, [{ vehicle_id: 'a', lon: 13.003, lat: 52.0 }]);
	expect(s.get('a')!).toBeGreaterThan(600);
	// Dieselbe Route, neu geladen: der Stand bleibt.
	expect(f.aktualisieren([...WENDE], [{ vehicle_id: 'a', lon: 13.003, lat: 52.0 }]).get('a')!).toBeGreaterThan(600);
	// Eine andere Route: von vorn.
	const neu = f.aktualisieren([...WENDE, [13.01, 52.01]], [{ vehicle_id: 'a', lon: 13.003, lat: 52.0 }]);
	expect(neu.get('a')!).toBeLessThan(300);
});
