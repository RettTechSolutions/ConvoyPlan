import { test, expect, type Page } from '@playwright/test';
import { CONVOY, KONVOI, planung, tab, type Antwort } from './kontextmenue-attrappe';

// Halt über Haltezeit oder feste Abfahrt, an jedem Wegpunkt. Die Zusagen:
//  - ohne Startzeit oder Route ist die Abfahrtszeit gesperrt und sagt, warum;
//  - gewählt zeigt sie Ankunft und die Haltezeit, die daraus folgt;
//  - gespeichert geht die Uhrzeit hinaus, wie sie dasteht (Ortszeit, ohne Zone);
//    zurück auf Haltezeit geht `null` mit;
//  - danach zeigt der Zeitplan die neue Ankunft am Ziel ohne neue Berechnung;
//  - kommt der Verband zu spät, steht das in der Liste und im Zeitplan.

const ROUTE = {
	id: 'route-1', convoy_id: CONVOY, distance_m: 412_000, duration_s: 16_200, routing_params: null,
	kanalwechsel: [], durchfahrtshoehen: [], gewichtsgrenzen: [], bruecken: null, fuel_analysis: null,
	planned_departure: '2026-12-23T08:00:00', planned_arrival: '2026-12-24T09:30:00',
	geojson: { type: 'LineString', coordinates: [[9.93, 49.79], [11.03, 50.98], [12.37, 51.34]] },
};

const konvoi = (erfurt: Record<string, unknown> = {}) => ({
	...KONVOI, start_time: '2026-12-23T08:00:00',
	waypoints: KONVOI.waypoints.map((w) => w.id !== 'wp-erfurt' ? w : {
		...w, type: 'technical_stop', hold_duration_min: 660,
		planned_arrival: '2026-12-23T20:00:00', planned_departure: '2026-12-24T07:00:00', ...erfurt,
	}),
});

const lage = (k: unknown, route: Antwort = ROUTE): Record<string, Antwort> => ({
	'GET /api/convoys/': [k], [`GET /api/convoys/${CONVOY}`]: k, [`GET /api/convoys/${CONVOY}/route`]: route,
});

const zeile = (page: Page, name: string) => page.locator('.wp-item', { hasText: name });

async function bearbeiten(page: Page, name = 'WP Erfurt') {
	await tab(page, 'Wegpunkte').click();
	await zeile(page, name).getByTitle('Bearbeiten').click();
	return zeile(page, name);
}

test('Abfahrtszeit wählen, Haltezeit ablesen, speichern, Zeitplan zieht nach', async ({ page }) => {
	let gespeichert = false;
	const jetzt = () => gespeichert
		? konvoi({ abfahrt_fest: '2026-12-24T06:15:00', hold_duration_min: 615, planned_departure: '2026-12-24T06:15:00' })
		: konvoi();
	const aufrufe = await planung(page, {
		...lage(konvoi(), () => gespeichert ? { ...ROUTE, planned_arrival: '2026-12-24T08:45:00' } : ROUTE),
		[`GET /api/convoys/${CONVOY}`]: jetzt,
		[`PUT /api/convoys/${CONVOY}/waypoints/wp-erfurt`]: () => { gespeichert = true; return {}; },
	});
	const form = await bearbeiten(page);
	await expect(form.getByLabel('Haltezeit in Minuten')).toHaveValue('660');
	await form.getByLabel('Abfahrtszeit').check();
	// Vorbelegt mit dem, was die Haltezeit bisher ergab.
	await expect(form.getByLabel('Abfahrt', { exact: true })).toHaveValue('2026-12-24T07:00');
	await form.getByLabel('Abfahrt', { exact: true }).fill('2026-12-24T06:15');
	await expect(form.getByText('Ankunft 23.12. 20:00 → 10 h 15 min Haltezeit')).toBeVisible();
	await form.getByRole('button', { name: 'Speichern' }).click();

	await expect.poll(() => aufrufe.find((a) => a.methode === 'PUT')?.koerper).toMatchObject({ abfahrt_fest: '2026-12-24T06:15' });
	await expect(zeile(page, 'WP Erfurt').getByText('ab 24.12. 06:15')).toBeVisible();
	await tab(page, 'Zeitplan').click();
	await expect(page.locator('.schedule-table tr', { hasText: 'Ziel' })).toContainText('08:45');
	expect(aufrufe.filter((a) => a.pfad.endsWith('/calculate-route'))).toHaveLength(0);
});

test('zurück auf Haltezeit löst die feste Abfahrt', async ({ page }) => {
	const aufrufe = await planung(page, lage(konvoi({ abfahrt_fest: '2026-12-24T07:00:00' })));
	const form = await bearbeiten(page);
	await expect(form.getByLabel('Abfahrtszeit')).toBeChecked();
	await form.getByLabel('Haltezeit', { exact: true }).check();
	await form.getByLabel('Haltezeit in Minuten').fill('45');
	await form.getByRole('button', { name: 'Speichern' }).click();
	await expect.poll(() => aufrufe.find((a) => a.methode === 'PUT')?.koerper).toMatchObject({ abfahrt_fest: null, hold_duration_min: 45 });
});

test('ohne Eintrag wird nicht gespeichert', async ({ page }) => {
	const aufrufe = await planung(page, lage(konvoi()));
	const form = await bearbeiten(page, 'WP Fulda');
	await form.getByLabel('Abfahrtszeit').check();
	await expect(form.getByText('Die Haltezeit ergibt sich mit der Routenberechnung.')).toBeVisible();
	await form.getByRole('button', { name: 'Speichern' }).click();
	await expect(page.getByText('Abfahrtszeit eintragen oder')).toBeVisible();
	expect(aufrufe.filter((a) => a.methode === 'PUT')).toHaveLength(0);
});

test('zu späte Ankunft steht im Formular, in der Liste und im Zeitplan', async ({ page }) => {
	await planung(page, lage(konvoi({
		abfahrt_fest: '2026-12-23T19:00:00', hold_duration_min: 0, planned_departure: '2026-12-23T20:00:00',
	})));
	const form = await bearbeiten(page);
	await expect(form.getByText('zu spät', { exact: true })).toBeVisible();
	await expect(form.getByRole('status')).toHaveText('Ankunft erst 23.12. 20:00: Der Verband fährt ohne Halt weiter.');
	await tab(page, 'Zeitplan').click();
	await expect(page.locator('.schedule-table tr', { hasText: 'WP Erfurt' })).toContainText('zu spät');
});

for (const [was, k, route, grund] of [
	['Startzeit', { ...konvoi(), start_time: null }, ROUTE, 'erst mit einer Startzeit'],
	['Route', konvoi(), null, 'erst nach der Routenberechnung'],
] as const) {
	test(`ohne ${was} ist die Abfahrtszeit gesperrt`, async ({ page }) => {
		await planung(page, lage(k, route));
		const form = await bearbeiten(page, 'WP Fulda');
		await expect(form.getByLabel('Abfahrtszeit')).toBeDisabled();
		await expect(form.getByText(grund)).toBeVisible();
	});
}

test('beim Anlegen geht die Abfahrtszeit mit', async ({ page }) => {
	const aufrufe = await planung(page, lage(konvoi()));
	await tab(page, 'Plan').click();
	await page.getByRole('button', { name: '➕ Wegpunkt', exact: true }).click();
	const form = page.locator('.wp-quick-form');
	await form.getByPlaceholder('Name').fill('Nachtruhe');
	await form.getByLabel('Abfahrtszeit').check();
	await form.getByLabel('Abfahrt', { exact: true }).fill('2026-12-24T07:00');
	await page.locator('.maplibregl-canvas').first().click({ position: { x: 700, y: 120 } });
	await expect.poll(() => aufrufe.find((a) => a.pfad.endsWith('/waypoints'))?.koerper)
		.toMatchObject({ name: 'Nachtruhe', abfahrt_fest: '2026-12-24T07:00' });
});
