import { test, expect } from '@playwright/test';
import { wegpunktZeilen } from '../src/lib/route/wegpunktblase';
import type { Waypoint } from '../src/lib/api';
import { GRUNDLAGE, mockApi } from './kontextmenue-attrappe';

// Die Blase an einem Wegpunkt auf der Karte. Vorher stand dort nur der Name und
// der rohe Typschlüssel („waypoint"). Zusagen:
//
// - Die Art steht auf Deutsch, mit Haltegrund und Platz in der Reihenfolge.
// - Ankunft, Abfahrt, Haltedauer und Bemerkung stehen da, wenn es sie gibt —
//   und fehlen ohne Lücke, wenn nicht.
// - Namen und Bemerkungen kommen als Text an, nie als Markup (Share-Link ist öffentlich).

function wegpunkt(teil: Partial<Waypoint> = {}): Waypoint {
	return {
		id: 'w1', name: 'Kindergarten Fuchstal', type: 'waypoint', lat: 47.93712, lon: 10.84123,
		planned_arrival: null, planned_departure: null, hold_duration_min: 0, halt_purpose: null,
		notes: null, order_index: 0, ...teil,
	};
}

test('ohne Angaben: Art, Platz und Koordinaten', () => {
	expect(wegpunktZeilen(wegpunkt(), 2, 5).map((z) => z.text)).toEqual([
		'Wegpunkt · 2 von 5',
		'47.93712, 10.84123',
	]);
});

test('Technischer Halt mit Zeiten, Dauer, Bemerkung und Hinweisen', () => {
	const zeilen = wegpunktZeilen(wegpunkt({
		type: 'technical_stop', halt_purpose: 'fuel', hold_duration_min: 75,
		planned_arrival: '2026-10-21T07:10:00', planned_departure: '2026-10-21T08:25:00',
		notes: '  Zufahrt über Hof  ', zufahrt_ausnahme: true, pending_placement: true,
	}));
	expect(zeilen.map((z) => z.text)).toEqual([
		'Technischer Halt – Tanken',
		'Ankunft 21.10. 07:10 · Abfahrt 21.10. 08:25',
		'Haltedauer 1 h 15 min',
		'Zufahrt über Hof',
		'Zufahrt mit Ausnahmegenehmigung',
		'Vorschlag – wird bei der nächsten Routenberechnung eingeordnet',
		'47.93712, 10.84123',
	]);
	expect(zeilen.filter((z) => z.leise).length).toBe(2);
});

test('gleiche Ankunft und Abfahrt stehen einmal da, unbekannte Art roh', () => {
	const zeilen = wegpunktZeilen(wegpunkt({
		type: 'neu', planned_arrival: '2026-10-21T07:10:00', planned_departure: '2026-10-21T07:10:00',
		hold_duration_min: 45, lat: null, lon: null,
	}));
	expect(zeilen.map((z) => z.text)).toEqual(['neu', 'Ankunft 21.10. 07:10', 'Haltedauer 45 min']);
});

test('auf der Karte des Share-Links: Klick zeigt die Angaben, Markup bleibt Text', async ({ page }) => {
	const TOKEN = 'blase1';
	await mockApi(page, {
		...GRUNDLAGE,
		[`GET /api/convoys/share/${TOKEN}`]: {
			name: 'Verlegung Süd',
			organization: 'THW OV Musterstadt',
			start_time: '2026-10-21T06:00:00Z',
			waypoints: [
				{ id: 'a', name: 'Fulda', lat: 50.55, lon: 9.68, type: 'checkpoint', order_index: 0,
				  planned_arrival: null, planned_departure: null, hold_duration_min: 0, notes: null },
				{ id: 'b', name: '<b>Erfurt</b>', lat: 50.98, lon: 11.03, type: 'stop', order_index: 1,
				  planned_arrival: null, planned_departure: null, hold_duration_min: 30,
				  notes: '<img src=x onerror=alert(1)>' },
			],
			geojson: { type: 'LineString', coordinates: [[9.68, 50.55], [11.03, 50.98]] },
		},
	});
	await page.goto(`/share/${TOKEN}`);
	await expect(page.locator('.share-map .maplibregl-canvas')).toBeVisible();

	await page.locator('.maplibregl-marker').filter({ hasText: '<b>Erfurt</b>' }).click();
	const blase = page.locator('.wp-blase');
	await expect(blase).toBeVisible();
	await expect(blase.locator('strong')).toHaveText('<b>Erfurt</b>');
	await expect(blase).toContainText('Halt · 2 von 2');
	await expect(blase).toContainText('Haltedauer 30 min');
	await expect(blase).toContainText('<img src=x onerror=alert(1)>');
	await expect(blase.locator('img, b')).toHaveCount(0);
	await expect(blase).not.toContainText('waypoint');
});
