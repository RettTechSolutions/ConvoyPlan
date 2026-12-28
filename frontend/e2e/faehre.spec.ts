import { test, expect } from '@playwright/test';
import { CONVOY, planung, tab } from './kontextmenue-attrappe';

// Fähren im Reiter Route. Die Zusagen:
//  - jede Überfahrt steht mit Kilometer, Länge und Dauer da;
//  - sie sagt, als was sie für die Lenkzeiten zählt — und dass eine Tagesruhe
//    an Bord eine Schlafkabine braucht, denn das weiß die Planung nicht;
//  - eine geschätzte Dauer ist als solche erkennbar;
//  - ohne Fähre steht kein Block da.

function route(faehren: unknown) {
	return {
		id: 'route-1', convoy_id: CONVOY, distance_m: 1_590_000, duration_s: 90_000, routing_params: null,
		kanalwechsel: [], durchfahrtshoehen: [], gewichtsgrenzen: [], bruecken: null, faehren,
		geojson: { type: 'LineString', coordinates: [[9.93, 49.79], [11.03, 50.98], [12.37, 51.34]] },
		fuel_analysis: null,
	};
}

const faehre = (km: number, dauer_s: number, geschaetzt = false) => ({
	km, von_m: km * 1000, bis_m: km * 1000 + 230_000, laenge_km: 230, dauer_s,
	lat: 41.13, lon: 16.87, ziel_lat: 41.31, ziel_lon: 19.45, geschaetzt,
});

const block = (page: import('@playwright/test').Page) => page.getByRole('region', { name: 'Fähren' });

test('Überfahrt mit Dauer und Wertung für die Lenkzeiten', async ({ page }) => {
	await planung(page, {
		[`GET /api/convoys/${CONVOY}/route`]: route([faehre(1252, 9.5 * 3600), faehre(1500, 2 * 3600, true)]),
	});
	await tab(page, 'Route').click();
	const eintraege = block(page).getByRole('listitem');
	await expect(eintraege).toHaveCount(2);
	await expect(eintraege.nth(0)).toContainText('km 1252');
	await expect(eintraege.nth(0)).toContainText('230 km');
	await expect(eintraege.nth(0)).toContainText('9 h 30 min');
	await expect(eintraege.nth(0)).toContainText('zählt als Tagesruhe – nur mit Schlafkabine');
	await expect(eintraege.nth(1)).toContainText('2 h (geschätzt)');
	await expect(eintraege.nth(1)).toContainText('zählt als Lenkpause');
	await expect(block(page)).toContainText('Auf See vergeht Reisezeit, aber keine Lenkzeit.');
	await expect(block(page)).toContainText('mit 25 km/h geschätzt');
	await expect(eintraege.nth(0).getByRole('button', { name: 'Fähre bei km 1252 auf der Karte zeigen' })).toBeVisible();
});

test('Fahrplan der Überfahrt eintragen', async ({ page }) => {
	const f = faehre(1252, 9.5 * 3600);
	const zeile = {
		...f, nr: 0, linie: [[16.87, 41.13], [19.45, 41.31]], art: 'faehre', name: null, schiff: null, mmsi: null,
		ab_eingetragen: null, an_eingetragen: null, ab: '2026-12-28T22:00:00+01:00', an: '2026-12-29T07:30:00+01:00', ab_quelle: 'zeitplan',
	};
	const pfad = `/api/convoys/${CONVOY}/ueberfahrten`;
	const aufrufe = await planung(page, {
		[`GET /api/convoys/${CONVOY}/route`]: route([f]),
		[`GET ${pfad}`]: { ueberfahrten: [zeile], fahrzeuge: [], von_hand: {} },
		[`PUT ${pfad}`]: {
			ueberfahrten: [{ ...zeile, name: 'Bari–Durrës', schiff: 'MS Test', mmsi: '247000001', ab_quelle: 'eingetragen' }],
			fahrzeuge: [], von_hand: {},
		},
	});
	await tab(page, 'Route').click();
	const karte = page.getByTestId('ueberfahrt-0');
	await expect(karte).toContainText('Fähre bei km 1252');
	await expect(karte).toContainText('28.12., 22:00 – 29.12., 07:30 (laut Zeitplan)');
	await karte.getByRole('button', { name: 'Fahrplan eintragen' }).click();
	await karte.getByLabel('Name').fill('Bari–Durrës');
	await karte.getByLabel('Schiff').fill('MS Test');
	await karte.getByLabel('MMSI').fill('12345');
	await karte.getByRole('button', { name: 'Fahrplan speichern' }).click();
	await expect(karte.getByRole('alert')).toContainText('neun Ziffern');
	await karte.getByLabel('MMSI').fill('247000001');
	await karte.getByLabel('Abfahrt').fill('2026-12-28T22:30');
	await karte.getByRole('button', { name: 'Fahrplan speichern' }).click();
	await expect(karte).toContainText('Bari–Durrës (Fähre)');
	expect(aufrufe.filter((a) => a.pfad === pfad)).toEqual([{
		methode: 'PUT', pfad,
		koerper: [{ nr: 0, art: 'faehre', name: 'Bari–Durrës', schiff: 'MS Test', mmsi: '247000001', ab: '2026-12-28T22:30', an: null }],
	}]);
	await expect(karte.getByRole('link', { name: 'Schiffsposition ansehen' })).toHaveAttribute('href', /mmsi:247000001$/);
	await expect(block(page)).toContainText('Den Zeitplan ändert er nicht');
});

test('ohne Fähre kein Block', async ({ page }) => {
	await planung(page, { [`GET /api/convoys/${CONVOY}/route`]: route([]) });
	await tab(page, 'Route').click();
	await expect(page.getByText('Keine Höhenbeschränkung auf der Strecke bekannt.')).toBeAttached();
	await expect(block(page)).toHaveCount(0);
});
