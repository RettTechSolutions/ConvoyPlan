import { test, expect, type WebSocketRoute } from '@playwright/test';
import { blockExternal, konvoiFahrzeug, mockOrgPortal } from './fixtures';

// Der Reiter Zeitplan in der Tracking-Ansicht: Die Prognose folgt den
// Positionen, eine feste Abfahrt fängt den Vorsprung ab, Erreichtes steht als
// erreicht da — auch wenn der Reiter bei der Ankunft gar nicht offen war.
// Die Rechnung selbst prüft `prognose.spec.ts`.

const ROUTE = { type: 'LineString', coordinates: [[8.5, 50.0], [8.6, 50.0], [8.7, 50.0], [8.8, 50.0], [8.9, 50.0]] };

test('Prognose folgt den Positionen, die feste Abfahrt fängt den Vorsprung ab', async ({ page }) => {
	const t0 = Date.now();
	const iso = (min: number) => new Date(t0 + min * 60_000).toISOString();
	const wp = (id: string, name: string, lon: number, an: number, ab: number, fest: boolean, i: number) => ({
		id, name, type: 'stop', lat: 50.0, lon, planned_arrival: iso(an), planned_departure: iso(ab),
		hold_duration_min: ab - an, abfahrt_fest: fest ? iso(ab) : null, halt_purpose: null, notes: null, order_index: i,
	});
	let kanal: WebSocketRoute | null = null;
	await blockExternal(page);
	await page.routeWebSocket(/\/api\/ws\//, (ws) => {
		kanal = ws;
		ws.onMessage((roh) => { if (String(roh).includes('"ping"')) ws.send(JSON.stringify({ type: 'pong' })); });
	});
	// Abmarsch vor 60 min, je 0,1° eine Stunde Fahrt; 60 min fester Halt am Treffpunkt.
	await mockOrgPortal(page, {
		slug: 'plan-org', convoyId: 'c-plan', rolle: 'planer',
		fahrzeuge: [konvoiFahrzeug({ position: 1, vehicle_status: 'en_route', vehicle: { id: 'v1', name: 'ELW', callsign: 'Akkon 10/1' } })],
		wegpunkte: [wp('w1', 'Treffpunkt', 8.7, 60, 120, true, 0), wp('w2', 'Rast', 8.8, 180, 180, false, 1)],
		route: {
			id: 'r1', convoy_id: 'c-plan', distance_m: 28_000, duration_s: 4 * 3600, routing_params: null, fuel_analysis: null,
			geojson: ROUTE, faehren: [], planned_departure: iso(-60), planned_arrival: iso(240),
		},
	});
	await page.goto('/o/plan-org/tracking/c-plan', { waitUntil: 'domcontentloaded' });
	const reiter = (name: string) => page.getByRole('button', { name, exact: true });
	await reiter('Zeitplan').click();
	const zeile = (name: string) => page.locator('.schedule-table tr', { hasText: name });
	await expect(zeile('Treffpunkt').locator('td').last()).toHaveText('–');
	await expect.poll(() => kanal !== null).toBe(true);
	const senden = (lon: number, inMin = 0) => kanal!.send(JSON.stringify({
		vehicle_id: 'v1', lat: 50.0, lon, speed_kmh: 60, heading: 90, recorded_at: new Date(Date.now() + inMin * 60_000).toISOString(),
	}));

	senden(8.65);
	const banner = page.getByTestId('prognose-banner');
	await expect(banner).toContainText('30 Min vor Plan');
	await expect(page.getByTestId('prognose-stand')).toContainText('Akkon 10/1');
	await expect(zeile('Treffpunkt')).toContainText('(-30)');
	// Abfahrt steht fest: Der Vorsprung kommt an der Rast und am Ziel nicht an.
	await expect(zeile('Rast')).not.toContainText('(');
	await expect(zeile('Ziel')).not.toContainText('(');

	// Die nächste Position ändert die Prognose, ohne Neuladen.
	senden(8.68);
	await expect(banner).toContainText('48 Min vor Plan');

	// Ankunft bei geschlossenem Reiter: Die Uhrzeit ist trotzdem da.
	await reiter('Fahrzeuge').click();
	senden(8.7);
	await page.waitForTimeout(300);
	// Lange danach der nächste Fix: Wer erst beim Öffnen rechnet, sieht nur die Lücke.
	senden(8.7, 11);
	await page.waitForTimeout(300);
	await reiter('Zeitplan').click();
	await expect(zeile('Treffpunkt').locator('td').last()).toHaveText(/✓ \d\d:\d\d/);
	await expect(banner).toContainText('Konvoi im Plan');
});
