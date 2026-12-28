import { test, expect } from '@playwright/test';
import type { FahrzeugAnBord, UeberfahrtZeile, VehiclePosition } from '../src/lib/api';
import { anteil, mitSchaetzung, ortszeitWert, staendeAnBord, ueberfahrtName } from '../src/lib/tracking/ueberfahrt';

/** Die geschätzte Lage an Bord, reine Rechnung ohne Browser. */

const T0 = Date.parse('2026-12-28T20:00:00Z');
const H = 3_600_000;
const iso = (h: number) => new Date(T0 + h * H).toISOString();

const U = {
	nr: 0, km: 100, von_m: 100_000, bis_m: 300_000, linie: [[10, 0], [11, 0], [12, 0]], art: 'faehre', name: 'Bari–Durrës',
} as UeberfahrtZeile;
const BORD: FahrzeugAnBord = {
	vehicle_id: 'v1', nr: 0, ab: iso(0), an: iso(8), quelle: 'automatisch', geschaetzt: true, ueberfaellig: false,
};
const hafen: VehiclePosition = { vehicle_id: 'v1', lat: 0, lon: 10, speed_kmh: 8, heading: 90, recorded_at: iso(-1) };

test('wandert gleichmäßig die Fährlinie entlang und bleibt am Zielhafen stehen', () => {
	expect([anteil(BORD, T0 - H), anteil(BORD, T0 + 2 * H), anteil(BORD, T0 + 9 * H)]).toEqual([0, 0.25, 1]);
	const positionen = new Map([['v1', hafen], ['v2', { ...hafen, vehicle_id: 'v2' }]]);
	const p = mitSchaetzung(positionen, [BORD], [U], T0 + 2 * H);
	expect(p.get('v1')!.lon).toBeCloseTo(10.5, 3);
	expect(p.get('v1')).toMatchObject({ geschaetzt: 'faehre', speed_kmh: null, heading: null, recorded_at: iso(-1) });
	expect(p.get('v2')).toBe(positionen.get('v2'));
	// Gemeldet bleibt gemeldet: Die Schätzung steht nie im Store.
	expect(positionen.get('v1')).toBe(hafen);
	expect(mitSchaetzung(positionen, [BORD], [U], T0 + 20 * H).get('v1')!.lon).toBeCloseTo(12, 3);
});

test('eine frische echte Position gewinnt sofort, auch vor der nächsten Abfrage', () => {
	const positionen = new Map([['v1', { ...hafen, lon: 10.7, recorded_at: iso(2) }]]);
	expect(mitSchaetzung(positionen, [BORD], [U], T0 + 2 * H + 30_000)).toBe(positionen);
	expect(mitSchaetzung(positionen, [{ ...BORD, geschaetzt: false }], [U], T0 + 3 * H)).toBe(positionen);
});

test('wer nie gesendet hat, steht trotzdem auf See, wenn er an Bord ist', () => {
	expect(mitSchaetzung(new Map(), [BORD], [U], T0 + 4 * H).get('v1')!.lon).toBeCloseTo(11, 3);
});

test('Lage für die Prognose in Metern der Route', () => {
	expect(staendeAnBord([BORD], [U], T0 + 4 * H).get('v1')).toEqual({ von_m: 100_000, m: 200_000 });
});

test('Beschriftung und deutsche Ortszeit', () => {
	expect(ueberfahrtName(U)).toBe('Bari–Durrës (Fähre)');
	expect(ueberfahrtName({ art: 'autozug', name: null, km: 41.6 })).toBe('Autozug bei km 42');
	expect(ortszeitWert('2026-12-28T20:00:00Z')).toBe('2026-12-28T21:00');
	expect(ortszeitWert('2026-07-28T20:00:00Z')).toBe('2026-07-28T22:00');
});
