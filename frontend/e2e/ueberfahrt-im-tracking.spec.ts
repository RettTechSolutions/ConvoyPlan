import { test, expect, type Page } from '@playwright/test';
import { blockExternal, konvoiFahrzeug, mockOrgPortal, position } from './fixtures';

// Fähre und Autozug in der Tracking-Ansicht. Die Zusagen:
//  - an Bord steht ein Fahrzeug auf See und nicht am Hafen, erkennbar geschätzt;
//  - es löst keine Funkstille aus, aber einen Hinweis, wenn es nach der Ankunft stumm bleibt;
//  - die Führung kann „an Bord", „nicht an Bord" und den Fahrplan eintragen, ein Beobachter nicht.

const MIN = 60_000;
const LINIE = [[8.6, 50.0], [8.8, 50.0]];

function lage(teil: { bord?: object[]; vonHand?: Record<string, boolean>; ab?: number; an?: number } = {}) {
	const iso = (min: number) => new Date(Date.now() + min * MIN).toISOString();
	const ab = iso(teil.ab ?? -60);
	const an = iso(teil.an ?? 60);
	return {
		ueberfahrten: [{
			nr: 0, km: 7, laenge_km: 14, von_m: 7150, bis_m: 21_450, lat: 50, lon: 8.6, ziel_lat: 50, ziel_lon: 8.8,
			linie: LINIE, dauer_s: 7200, art: 'faehre', name: 'Bari–Durrës', schiff: null, mmsi: null,
			ab_eingetragen: null, an_eingetragen: null, ab, an, ab_quelle: 'zeitplan',
		}],
		fahrzeuge: teil.bord ?? [{ vehicle_id: 'v1', nr: 0, ab, an, quelle: 'automatisch', geschaetzt: true, ueberfaellig: false }],
		von_hand: teil.vonHand ?? {},
	};
}

async function oeffnen(
	page: Page, ueberfahrten: (e: { pfad: string; koerper: unknown } | null) => object, rolle: 'planer' | 'beobachter' = 'planer',
) {
	await blockExternal(page);
	await page.routeWebSocket(/\/api\/ws\//, (ws) => {
		ws.onMessage((roh) => { if (String(roh).includes('"ping"')) ws.send(JSON.stringify({ type: 'pong' })); });
	});
	const iso = (min: number) => new Date(Date.now() + min * MIN).toISOString();
	await mockOrgPortal(page, {
		slug: 'see-org', convoyId: 'c-see', rolle, ueberfahrten,
		fahrzeuge: [
			konvoiFahrzeug({ position: 1, vehicle_status: 'en_route', vehicle: { id: 'v1', name: 'ELW', callsign: 'Akkon 10/1' } }),
			konvoiFahrzeug({ position: 2, vehicle_status: 'en_route', vehicle: { id: 'v2', name: 'GW', callsign: 'Akkon 10/2' } }),
		],
		positionen: [
			{ ...position('v1', { recorded_at: iso(-65) }), lat: 50, lon: 8.6 },
			{ ...position('v2', { recorded_at: iso(0) }), lat: 50, lon: 8.52 },
		],
		route: {
			id: 'r1', convoy_id: 'c-see', distance_m: 28_600, duration_s: 9000, routing_params: null, fuel_analysis: null,
			geojson: { type: 'LineString', coordinates: [[8.5, 50.0], ...LINIE, [8.9, 50.0]] },
			faehren: [{ km: 7, von_m: 7150, bis_m: 21_450, laenge_km: 14, dauer_s: 7200, lat: 50, lon: 8.6, ziel_lat: 50, ziel_lon: 8.8, geschaetzt: false }],
			planned_departure: iso(-80), planned_arrival: iso(75),
		},
	});
	await page.goto('/o/see-org/tracking/c-see', { waitUntil: 'domcontentloaded' });
	await expect(page.locator('.vehicle-row')).toHaveCount(2);
}

test('an Bord: geschätzt auf See, ohne Funkstille', async ({ page }) => {
	await page.clock.install({ time: new Date() });
	await oeffnen(page, () => lage());
	await expect(page.getByTestId('geschaetzt-v1')).toContainText('geschätzt');
	await expect(page.getByTestId('geschaetzt-v2')).toHaveCount(0);
	await expect(page.getByTestId('ueberfahrt-0')).toContainText('1 von 2 an Bord · Ankunft etwa');

	const marke = page.locator('.maplibregl-marker.geschaetzt');
	await expect(marke).toHaveCount(1);
	await expect(marke).toContainText('⛴ Akkon 10/1 · geschätzt');
	await marke.dispatchEvent('click');
	const blase = page.locator('.maplibregl-popup');
	await expect(blase).toContainText('Position geschätzt nach Fahrplan · zuletzt gemeldet');
	await expect(blase).toContainText('An Bord: Bari–Durrës (Fähre) · Ankunft etwa');

	// Beide zuletzt mit 42 km/h und dann still: Gemeldet wird nur der GW an Land.
	for (let t = 0; t < 4 * MIN; t += 2_000) await page.clock.runFor(2_000);
	const banner = page.getByTestId('funkstille-banner');
	await expect(banner).toContainText('Akkon 10/2');
	await expect(banner).not.toContainText('weitere');
	await expect(page.getByTestId('faehre-banner')).toHaveCount(0);
});

test('nach der Ankunft stumm: Hinweis statt Funkstille', async ({ page }) => {
	const iso = (min: number) => new Date(Date.now() + min * MIN).toISOString();
	await oeffnen(page, () => lage({
		// Eine halbe Minute Abstand: Genau auf der Grenze stünde mal 19, mal 20 min da.
		ab: -140, an: -20.5,
		bord: [{ vehicle_id: 'v1', nr: 0, ab: iso(-140), an: iso(-20.5), quelle: 'automatisch', geschaetzt: true, ueberfaellig: true }],
	}));
	await expect(page.getByTestId('faehre-banner')).toContainText('Überfahrt überfällig: Akkon 10/1');
	await expect(page.getByTestId('faehre-banner')).toContainText('seit 20 min');
});

test('die Führung trägt an Bord und Fahrplan ein', async ({ page }) => {
	const eintraege: { pfad: string; koerper: unknown }[] = [];
	let stand = lage({ bord: [] });
	await oeffnen(page, (e) => {
		if (e) eintraege.push(e);
		if (e?.pfad.endsWith('/v2/ueberfahrt')) stand = lage({ bord: [], vonHand: { v2: false } });
		return stand;
	});
	await expect(page.getByTestId('ueberfahrt-0')).toContainText('(laut Zeitplan)');
	await expect(page.getByTestId('geschaetzt-v1')).toHaveCount(0);

	await page.getByTestId('staerke-edit-v2').click();
	const form = page.getByTestId('an-bord-form-v2');
	await expect(form).toContainText('Automatisch: nicht an Bord');
	await form.getByLabel('Tatsächliche Abfahrt').fill('2026-12-28T22:15');
	await form.getByRole('button', { name: 'An Bord', exact: true }).click();
	await expect.poll(() => eintraege.at(-1)).toEqual({
		pfad: '/api/convoys/c-see/vehicles/v2/ueberfahrt', koerper: { nr: 0, an_bord: true, ab: '2026-12-28T22:15' },
	});
	await expect(form).toContainText('Von Hand: nicht an Bord');
	await form.getByRole('button', { name: 'Automatisch' }).click();
	await expect.poll(() => eintraege.at(-1)?.koerper).toEqual({ an_bord: null });

	const karte = page.getByTestId('ueberfahrt-0');
	await karte.getByRole('button', { name: 'Fahrplan', exact: true }).click();
	await karte.getByLabel('Abfahrt').fill('2026-12-28T22:00');
	await karte.getByLabel('Ankunft').fill('2026-12-28T21:00');
	await karte.getByRole('button', { name: 'Fahrplan speichern' }).click();
	await expect(karte.getByRole('alert')).toContainText('nach der Abfahrt');
	expect(eintraege).toHaveLength(2);
	await karte.getByLabel('Ankunft').fill('2026-12-29T07:00');
	await karte.getByRole('button', { name: 'Fahrplan speichern' }).click();
	await expect.poll(() => eintraege.at(-1)).toEqual({
		pfad: '/api/convoys/c-see/ueberfahrten',
		koerper: [{ nr: 0, art: 'faehre', name: 'Bari–Durrës', schiff: null, mmsi: null, ab: '2026-12-28T22:00', an: '2026-12-29T07:00' }],
	});
	await expect(karte.getByRole('button', { name: 'Fahrplan speichern' })).toHaveCount(0);
});

test('ein Beobachter sieht die Schätzung, trägt aber nichts ein', async ({ page }) => {
	await oeffnen(page, () => lage(), 'beobachter');
	await expect(page.getByTestId('geschaetzt-v1')).toBeVisible();
	await expect(page.getByTestId('ueberfahrt-0').getByRole('button')).toHaveCount(0);
});
