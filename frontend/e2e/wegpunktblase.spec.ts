import { test, expect } from '@playwright/test';
import { wegpunktZeilen } from '../src/lib/route/wegpunktblase';
import type { Waypoint } from '../src/lib/api';
import { CONVOY, GRUNDLAGE, mockApi, planung } from './kontextmenue-attrappe';
import { blockExternal, mockOrgPortal, trackPayload } from './fixtures';

// Die Blase an einem Wegpunkt auf der Karte. Vorher stand dort nur der Name und
// der rohe Typschlüssel („waypoint"). Zusagen:
//
// - Die Art steht auf Deutsch, mit Haltegrund und Platz in der Reihenfolge.
// - Ankunft, Abfahrt, Haltedauer und Bemerkung stehen da, wenn es sie gibt —
//   und fehlen ohne Lücke, wenn nicht.
// - Geht ein empfohlener Halt in dem Wegpunkt auf, steht der Vermerk aus der
//   Liste („zugleich Technischer Halt (WOLKE) …") auch in der Blase — Planung und Tracking-Ansicht aus der Route, Fahrer-, Lese- und
//   Share-Link vom Wegpunkt selbst (`zusammengelegt` in der Antwort des Links).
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

test('Halte-Vermerk mit empfohlener Dauer nur, wenn der Halt kürzer ist', () => {
	const th = { waypoint_id: 'w1', kind: 'tech' as const, duration_min: 30, faellig_km: 120 };
	const lp = { waypoint_id: 'w1', kind: 'break' as const, duration_min: 45, faellig_km: 300 };
	const zeilen = wegpunktZeilen(wegpunkt({ type: 'stop', hold_duration_min: 20 }), undefined, undefined, [th]);
	expect(zeilen.find((z) => z.hinweis)?.text).toBe('zugleich Technischer Halt (WOLKE), empfohlen 30 min');
	expect(wegpunktZeilen(wegpunkt({ hold_duration_min: 45 }), 1, 1, [th, lp]).find((z) => z.hinweis)?.text)
		.toBe('zugleich Technischer Halt (WOLKE); Lenkpause');
	expect(wegpunktZeilen(wegpunkt(), 1, 1, []).some((z) => z.hinweis)).toBe(false);
	expect(wegpunktZeilen(wegpunkt(), 1, 1).some((z) => z.hinweis)).toBe(false);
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
				  notes: '<img src=x onerror=alert(1)>',
				  zusammengelegt: [{ kind: 'tech', duration_min: 30 }] },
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
	// Halte-Vermerk vom Wegpunkt; 30 min geplant, also ohne „empfohlen".
	await expect(blase.locator('div.hinweis')).toHaveText('zugleich Technischer Halt (WOLKE)');

	// Ohne Vermerk (älterer Server) keine Zeile.
	await page.locator('.maplibregl-popup-close-button').click();
	await page.locator('.maplibregl-marker').filter({ hasText: 'Fulda' }).click();
	await expect(page.locator('.wp-blase strong')).toHaveText('Fulda');
	await expect(page.locator('.wp-blase div.hinweis')).toHaveCount(0);
});

test('in der Planung trägt die Blase den Halte-Vermerk der Route', async ({ page }) => {
	await planung(page, {
		[`GET /api/convoys/${CONVOY}/route`]: {
			id: 'route-1', convoy_id: CONVOY, distance_m: 412_000, duration_s: 16_200, routing_params: null,
			kanalwechsel: [], durchfahrtshoehen: [], gewichtsgrenzen: [], bruecken: null,
			geojson: { type: 'LineString', coordinates: [[9.68, 50.55], [11.03, 50.98], [11.59, 50.93]] },
			fuel_analysis: {
				vehicles_with_range: [], min_range_km: null, route_distance_km: 412, fuel_stop_needed: false,
				fuel_stop_km: null, fuel_stop_position: null, limiting_vehicle: null, has_default_values: false,
				vehicles_without_data: 0, recommended_stop_duration_min: null, duration_halt_needed: false,
				duration_halts: [], neu_verteilen: null, rest_needed: false,
				zusammengelegt: [{ waypoint_id: 'wp-erfurt', kind: 'tech', duration_min: 30, faellig_km: 150 }],
			},
		},
	});
	await page.locator('.maplibregl-marker').filter({ hasText: 'WP Erfurt' }).click();
	const blase = page.locator('.wp-blase');
	await expect(blase.locator('strong')).toHaveText('WP Erfurt');
	await expect(blase.locator('div.hinweis')).toHaveText(/^zugleich Technischer Halt \(WOLKE\)/);

	await page.locator('.maplibregl-popup-close-button').click();
	await page.locator('.maplibregl-marker').filter({ hasText: 'WP Fulda' }).click();
	await expect(page.locator('.wp-blase strong')).toHaveText('WP Fulda');
	await expect(page.locator('.wp-blase div.hinweis')).toHaveCount(0);
});

test('in der Tracking-Ansicht trägt die Blase den Halte-Vermerk ebenso', async ({ page }) => {
	await blockExternal(page);
	await page.routeWebSocket(/\/api\/ws\//, () => {});
	await mockOrgPortal(page, {
		slug: 'blase-wp', convoyId: 'c-wp', rolle: 'planer', fahrzeuge: [],
		wegpunkte: [
			{ id: 'w1', name: 'Rastplatz', type: 'stop', lat: 50.10, lon: 8.69, planned_arrival: null,
			  planned_departure: null, hold_duration_min: 20, halt_purpose: null, notes: null, order_index: 0 },
			{ id: 'w2', name: 'Kontrolle', type: 'checkpoint', lat: 50.15, lon: 8.69, planned_arrival: null,
			  planned_departure: null, hold_duration_min: 0, halt_purpose: null, notes: null, order_index: 1 },
		],
		route: {
			id: 'r1', convoy_id: 'c-wp', distance_m: 22_240, duration_s: 1800, routing_params: null,
			geojson: { type: 'LineString', coordinates: [[8.69, 50.0], [8.69, 50.1], [8.69, 50.2]] },
			fuel_analysis: {
				vehicles_with_range: [], min_range_km: null, route_distance_km: 22, fuel_stop_needed: false,
				fuel_stop_km: null, fuel_stop_position: null, limiting_vehicle: null, has_default_values: false,
				vehicles_without_data: 0, recommended_stop_duration_min: null, duration_halt_needed: false,
				duration_halts: [], neu_verteilen: null, rest_needed: false,
				zusammengelegt: [{ waypoint_id: 'w1', kind: 'tech', duration_min: 30, faellig_km: 11 }],
			},
		},
	});
	await page.goto('/o/blase-wp/tracking/c-wp', { waitUntil: 'domcontentloaded' });

	await page.locator('.maplibregl-marker').filter({ hasText: 'Rastplatz' }).click();
	const blase = page.locator('.wp-blase');
	await expect(blase.locator('strong')).toHaveText('Rastplatz');
	await expect(blase.locator('div.hinweis')).toHaveText('zugleich Technischer Halt (WOLKE), empfohlen 30 min');

	await page.locator('.maplibregl-popup-close-button').click();
	await page.locator('.maplibregl-marker').filter({ hasText: 'Kontrolle' }).click();
	await expect(page.locator('.wp-blase strong')).toHaveText('Kontrolle');
	await expect(page.locator('.wp-blase')).toContainText('Kontrollpunkt · 2 von 2');
	await expect(page.locator('.wp-blase div.hinweis')).toHaveCount(0);
});

for (const scope of ['driver', 'track'] as const) {
	test(`im ${scope === 'driver' ? 'Fahrer' : 'Lese'}-Link trägt die Blase den Vermerk vom Wegpunkt`, async ({ page }) => {
		await blockExternal(page);
		await page.routeWebSocket(/\/api\/ws\//, () => {});
		await page.route('**/api/track/*', (route) => route.fulfill({
			json: {
				...trackPayload(scope),
				geojson: { type: 'LineString', coordinates: [[8.69, 50.0], [8.69, 50.1], [8.69, 50.2]] },
				waypoints: [
					{ name: 'Tankhalt', type: 'technical_stop', lat: 50.1, lon: 8.69, planned_arrival: null,
					  planned_departure: null, halt_purpose: 'fuel', hold_duration_min: 20,
					  zusammengelegt: [{ kind: 'tech', duration_min: 30 }] },
					// Älterer Server: weder Haltedauer noch Vermerk.
					{ name: 'Kontrolle', type: 'checkpoint', lat: 50.15, lon: 8.69, planned_arrival: null,
					  planned_departure: null, halt_purpose: null },
				],
			},
		}));
		await page.goto('/track/abc123', { waitUntil: 'domcontentloaded' });

		await page.locator('.maplibregl-marker').filter({ hasText: 'Tankhalt' }).click();
		const blase = page.locator('.wp-blase');
		await expect(blase.locator('strong')).toHaveText('Tankhalt');
		await expect(blase).toContainText('Technischer Halt – Tanken · 1 von 2');
		await expect(blase).toContainText('Haltedauer 20 min');
		await expect(blase.locator('div.hinweis')).toHaveText('zugleich Technischer Halt (WOLKE), empfohlen 30 min');

		await page.locator('.maplibregl-popup-close-button').click();
		await page.locator('.maplibregl-marker').filter({ hasText: 'Kontrolle' }).click();
		await expect(page.locator('.wp-blase strong')).toHaveText('Kontrolle');
		await expect(page.locator('.wp-blase div.hinweis')).toHaveCount(0);
	});
}
