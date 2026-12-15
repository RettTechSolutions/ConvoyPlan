import { test, expect, type Page, type WebSocketRoute } from '@playwright/test';
import { blockExternal, fahrzeug, konvoiFahrzeug, mockOrgPortal, mockTrack, trackPayload } from './fixtures';

// Die Live-Karte zeigt nur, was noch zu fahren ist. Zusagen, die man einem
// Bildschirmfoto nicht ansieht:
//
// - Ohne Position steht die ganze Route da.
// - Im Fahrer-Link mit eigenem Fahrzeug beginnt sie am eigenen Fahrzeug, nicht
//   an der Spitze — das Schlusslicht behält seine Linie.
// - Ohne eigenes Fahrzeug (Lese-Link) beginnt sie am Schluss des Verbands.
// - „Nur bis nächsten Wegpunkt" endet am nächsten Wegpunkt und bleibt gemerkt.
//
// Die Strecke läuft von Westen nach Osten auf 50,0° N, Wegpunkte bei 8,6 und 8,8.

const ROUTE = { type: 'LineString', coordinates: [[8.5, 50.0], [8.6, 50.0], [8.7, 50.0], [8.8, 50.0], [8.9, 50.0]] };
const WEGPUNKTE = [
	{ name: 'Start', type: 'start', lat: 50.0, lon: 8.5, planned_arrival: null, planned_departure: null, halt_purpose: null },
	{ name: 'Rast', type: 'stop', lat: 50.0, lon: 8.6, planned_arrival: null, planned_departure: null, halt_purpose: null },
	{ name: 'Tanken', type: 'stop', lat: 50.0, lon: 8.8, planned_arrival: null, planned_departure: null, halt_purpose: null },
];
const SPITZE = fahrzeug({ id: 'v1', name: 'ELW', callsign: 'Akkon 10/1', vehicle_status: 'en_route', position: 1 });
const SCHLUSS = fahrzeug({ id: 'v2', name: 'MTW', callsign: 'Akkon 14/1', vehicle_status: 'en_route', position: 2 });

async function oeffnen(page: Page, scope: 'track' | 'driver') {
	let kanal: WebSocketRoute | null = null;
	await blockExternal(page);
	await page.routeWebSocket(/\/api\/ws\/track\//, (ws) => {
		kanal = ws;
		ws.onMessage(() => { /* Belegung — hier ohne Antwort */ });
		ws.send(JSON.stringify({ type: 'belegungen', vehicle_ids: [] }));
	});
	await mockTrack(page, { scope, fahrzeuge: [SPITZE, SCHLUSS] });
	// Nach `mockTrack`: die zuletzt eingehängte Route gewinnt — mit Linie und Wegpunkten.
	await page.route('**/api/track/*', (r) => r.fulfill({
		json: { ...trackPayload(scope, [SPITZE, SCHLUSS]), geojson: ROUTE, waypoints: WEGPUNKTE },
	}));
	await page.goto('/track/rEsTrOuTe', { waitUntil: 'domcontentloaded' });
	const karte = page.locator('.map-area .map');
	await expect(karte).toHaveAttribute('data-route-anfang', '8.5000,50.0000');
	await expect(karte).toHaveAttribute('data-route-ende', '8.9000,50.0000');
	await expect.poll(() => kanal !== null).toBe(true);
	// Nach einem Neuladen öffnet die Seite einen neuen Kanal; `senden` nimmt den jüngsten.
	const senden = (id: string, lon: number) => kanal!.send(JSON.stringify({
		vehicle_id: id, lat: 50.0, lon, speed_kmh: 60, heading: 90, recorded_at: new Date().toISOString(),
	}));
	return { karte, senden, kanal: () => kanal };
}

test('Fahrer-Link: die Route beginnt am eigenen Fahrzeug, nicht an der Spitze', async ({ page }) => {
	const { karte, senden } = await oeffnen(page, 'driver');
	await page.getByLabel('Fahrzeug').selectOption('v2');
	senden('v1', 8.75);
	senden('v2', 8.65);
	await expect(karte).toHaveAttribute('data-route-anfang', '8.6500,50.0000');
	await expect(karte).toHaveAttribute('data-route-ende', '8.9000,50.0000');
	// Zurückzittern zieht die Linie nicht zurück.
	senden('v2', 8.649);
	senden('v2', 8.66);
	await expect(karte).toHaveAttribute('data-route-anfang', '8.6600,50.0000');
});

test('Lese-Link: die Route beginnt am Schluss des Verbands', async ({ page }) => {
	const { karte, senden } = await oeffnen(page, 'track');
	senden('v1', 8.75);
	senden('v2', 8.62);
	await expect(karte).toHaveAttribute('data-route-anfang', '8.6200,50.0000');
	await expect(page.getByTestId('nur-naechster')).toHaveCount(0);
});

test('„Nur bis nächsten Wegpunkt" endet am nächsten Wegpunkt und bleibt nach dem Neuladen', async ({ page }) => {
	const { karte, senden, kanal } = await oeffnen(page, 'driver');
	const knopf = page.getByTestId('nur-naechster');
	await expect(knopf).toHaveCount(0); // ohne eigenes Fahrzeug kein Knopf
	await page.getByLabel('Fahrzeug').selectOption('v1');
	senden('v1', 8.65);
	await expect(knopf).toHaveAttribute('aria-pressed', 'false');
	await knopf.click();
	await expect(knopf).toHaveAttribute('aria-pressed', 'true');
	await expect(karte).toHaveAttribute('data-route-anfang', '8.6500,50.0000');
	await expect(karte).toHaveAttribute('data-route-ende', '8.8000,50.0000');
	// Hinter dem letzten Wegpunkt geht sie bis zum Ziel.
	senden('v1', 8.85);
	await expect(karte).toHaveAttribute('data-route-ende', '8.9000,50.0000');

	await page.reload({ waitUntil: 'domcontentloaded' });
	await page.getByLabel('Fahrzeug').selectOption('v1');
	await expect.poll(() => kanal()).not.toBeNull();
	await expect(karte).toHaveAttribute('data-route-anfang', '8.5000,50.0000');
	senden('v1', 8.65);
	await expect(page.getByTestId('nur-naechster')).toHaveAttribute('aria-pressed', 'true');
	await expect(karte).toHaveAttribute('data-route-ende', '8.8000,50.0000');
});

test('Konvoi-Ansicht: ab dem Schluss des Verbands, im Kontextmenü zurück auf die ganze Route', async ({ page }) => {
	let kanal: WebSocketRoute | null = null;
	await blockExternal(page);
	await page.routeWebSocket(/\/api\/ws\//, (ws) => {
		kanal = ws;
		ws.onMessage((roh) => { if (String(roh).includes('"ping"')) ws.send(JSON.stringify({ type: 'pong' })); });
	});
	await mockOrgPortal(page, {
		slug: 'rest-org', convoyId: 'c-rest', rolle: 'planer',
		fahrzeuge: [
			konvoiFahrzeug({ position: 1, vehicle_status: 'en_route', vehicle: { id: 'v1', name: 'ELW', callsign: 'Akkon 10/1' } }),
			konvoiFahrzeug({ position: 2, vehicle_status: 'en_route', vehicle: { id: 'v2', name: 'MTW', callsign: 'Akkon 14/1' } }),
		],
		route: {
			id: 'r1', convoy_id: 'c-rest', distance_m: 28_000, duration_s: 1800,
			routing_params: null, fuel_analysis: null, geojson: ROUTE,
		},
	});
	await page.goto('/o/rest-org/tracking/c-rest', { waitUntil: 'domcontentloaded' });
	const karte = page.locator('.map-area .map');
	await expect(karte).toHaveAttribute('data-route-anfang', '8.5000,50.0000');
	await expect.poll(() => kanal !== null).toBe(true);
	const senden = (id: string, lon: number) => kanal!.send(JSON.stringify({
		vehicle_id: id, lat: 50.0, lon, speed_kmh: 60, heading: 90, recorded_at: new Date().toISOString(),
	}));
	senden('v1', 8.75);
	senden('v2', 8.62);
	await expect(karte).toHaveAttribute('data-route-anfang', '8.6200,50.0000');

	await page.locator('.map-area .maplibregl-canvas').click({ button: 'right', position: { x: 50, y: 50 } });
	await page.getByRole('menuitemcheckbox', { name: 'Gefahrene Strecke ausblenden' }).click();
	await expect(karte).toHaveAttribute('data-route-anfang', '8.5000,50.0000');
	expect(await page.evaluate(() => localStorage.getItem('convoyplan-gefahrene-strecke-ausblenden'))).toBe('0');
});

test('Karte der Begleit-App: ab dem eigenen Fahrzeug, „Nur bis nächsten Wegpunkt" ohne gesendeten Frame', async ({ page }) => {
	let kanal: WebSocketRoute | null = null;
	const gesendet: string[] = [];
	await blockExternal(page);
	await page.routeWebSocket(/\/api\/ws\/track\//, (ws) => {
		kanal = ws;
		ws.onMessage((m) => gesendet.push(String(m)));
	});
	await page.route('**/api/track/*', (r) => r.fulfill({
		json: { ...trackPayload('driver', [SPITZE, SCHLUSS]), geojson: ROUTE, waypoints: WEGPUNKTE },
	}));
	await page.goto('/track/rEsTrOuTe/karte?fahrzeug=v2', { waitUntil: 'domcontentloaded' });
	const karte = page.locator('.karte .map');
	await expect(karte).toHaveAttribute('data-route-anfang', '8.5000,50.0000');
	await expect.poll(() => kanal !== null).toBe(true);
	const senden = (id: string, lon: number) => kanal!.send(JSON.stringify({
		vehicle_id: id, lat: 50.0, lon, speed_kmh: 60, heading: 90,
	}));

	senden('v1', 8.75);
	senden('v2', 8.65);
	await expect(karte).toHaveAttribute('data-route-anfang', '8.6500,50.0000');
	await expect(karte).toHaveAttribute('data-route-ende', '8.9000,50.0000');

	const knopf = page.getByRole('button', { name: 'Nur bis nächsten Wegpunkt' });
	await knopf.click();
	await expect(knopf).toHaveAttribute('aria-pressed', 'true');
	await expect(karte).toHaveAttribute('data-route-ende', '8.8000,50.0000');
	expect(gesendet).toEqual([]);

	// Ohne eigenes Fahrzeug gibt es den Knopf nicht, die Linie beginnt am Schluss.
	await page.goto('/track/rEsTrOuTe/karte', { waitUntil: 'domcontentloaded' });
	await expect(page.getByRole('button', { name: 'Ganze Route' })).toBeVisible();
	await expect(page.getByRole('button', { name: 'Nur bis nächsten Wegpunkt' })).toHaveCount(0);
});
