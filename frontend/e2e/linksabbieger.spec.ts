import { test, expect, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { CONVOY, KONVOI, ich, planung, tab } from './kontextmenue-attrappe';

// Linksabbiegen über Gegenverkehr in der Planung. Gemeldet: an der Römerkesselstraße
// bog der Verband links über die Gegenspur auf die B 17, ein paar hundert Meter
// weiter gab es das Kreuz mit Abbiegespur. Die Route war kürzer, aber nicht
// entspannter. Die Zusagen (Backend: services/linksabbieger.py):
//  - jede solche Stelle steht mit Kilometer und Straße da;
//  - „Meiden" schickt genau diesen Punkt an den Konvoi und rechnet neu, ohne den
//    Reiter zu wechseln — und danach steht einmal, was die neue Route kostet;
//  - „Wieder zulassen" nimmt genau einen Punkt heraus;
//  - was sich nicht umfahren ließ, steht rot da und bietet kein „Meiden" mehr an;
//  - eine alte Route ohne Liste zeigt keinen Block (nicht ermittelt ≠ keine Stelle);
//  - der Text ist wörtlich derselbe wie im Marschbefehl.

const STELLE = { km: 4.1, m: 4100, lat: 47.9569, lon: 10.86201, strasse: 'B 17', von_strasse: 'St 2055', stufe: 'offen' };
const UMGANGEN = { lat: 47.9569, lon: 10.86201, name: 'B 17' };
const ANDERER = { lat: 47.95, lon: 10.84, name: 'B 472' };

function route(linksabbieger: unknown, distance_m = 5011, duration_s = 274) {
	return {
		id: 'route-1', convoy_id: CONVOY, distance_m, duration_s, routing_params: null,
		kanalwechsel: [], durchfahrtshoehen: [], gewichtsgrenzen: [], durchfahrtsverbote: [], bruecken: null,
		linksabbieger,
		geojson: { type: 'LineString', coordinates: [[10.83, 47.94], [10.86, 47.957], [10.857, 47.971]] },
		fuel_analysis: null,
	};
}

const block = (page: Page) => page.getByRole('region', { name: 'Linksabbiegen' });
const eintraege = (page: Page) =>
	block(page).getByRole('list', { name: 'Linksabbiegen über Gegenverkehr an der Route' }).getByRole('listitem');

async function oeffnen(page: Page, extra: Record<string, unknown>) {
	const aufrufe = await planung(page, extra);
	await tab(page, 'Route').click();
	return aufrufe;
}

test('eine Stelle steht mit Straße und Kilometer da', async ({ page }) => {
	await oeffnen(page, { [`GET /api/convoys/${CONVOY}/route`]: route([STELLE]) });
	await expect(block(page).locator('summary')).toContainText('1 Stelle');
	await expect(eintraege(page)).toHaveCount(1);
	await expect(eintraege(page).first()).toContainText('km 4,1');
	await expect(eintraege(page).first()).toContainText('Linksabbiegen über Gegenverkehr auf B 17');
});

test('Meiden schickt den Punkt und rechnet neu', async ({ page }) => {
	const aufrufe = await oeffnen(page, {
		[`GET /api/convoys/${CONVOY}/route`]: route([STELLE]),
		[`PUT /api/convoys/${CONVOY}`]: { ...KONVOI, gemiedene_kreuzungen: [UMGANGEN] },
		[`POST /api/convoys/${CONVOY}/calculate-route`]: route([], 6516, 350),
	});
	await eintraege(page).first().getByRole('button', { name: 'Meiden' }).click();
	const relevant = /\/convoys\/c1(\/calculate-route)?$/;
	await expect
		.poll(() => aufrufe.filter((a) => a.methode !== 'GET' && relevant.test(a.pfad)).map((a) => `${a.methode} ${a.pfad}`))
		.toEqual([`PUT /api/convoys/${CONVOY}`, `POST /api/convoys/${CONVOY}/calculate-route`]);
	const put = aufrufe.find((a) => a.methode === 'PUT')!;
	expect(put.koerper).toEqual({ gemiedene_kreuzungen: [UMGANGEN] });
	await expect(tab(page, 'Route')).toHaveClass(/active/);
});

test('der Unterschied zur alten Route wird genannt', async ({ page }) => {
	await oeffnen(page, {
		[`GET /api/convoys/${CONVOY}/route`]: route([STELLE]),
		[`PUT /api/convoys/${CONVOY}`]: { ...KONVOI, gemiedene_kreuzungen: [UMGANGEN] },
		[`POST /api/convoys/${CONVOY}/calculate-route`]: route([], 6516, 350),
	});
	await eintraege(page).first().getByRole('button', { name: 'Meiden' }).click();
	await expect(block(page)).toContainText('Neue Route: +1,5 km, +1 min');
});

test('Wieder zulassen nimmt genau diesen Punkt heraus', async ({ page }) => {
	const konvoi = { ...KONVOI, gemiedene_kreuzungen: [UMGANGEN, ANDERER] };
	const aufrufe = await oeffnen(page, {
		'GET /api/convoys/': [konvoi],
		[`GET /api/convoys/${CONVOY}`]: konvoi,
		[`GET /api/convoys/${CONVOY}/route`]: route([]),
		[`PUT /api/convoys/${CONVOY}`]: { ...KONVOI, gemiedene_kreuzungen: [ANDERER] },
		[`POST /api/convoys/${CONVOY}/calculate-route`]: route([]),
	});
	const gemieden = block(page).getByRole('list', { name: 'Gemiedene Kreuzungen' }).getByRole('listitem');
	await expect(gemieden).toHaveCount(2);
	await gemieden.filter({ hasText: 'B 17' }).getByRole('button', { name: 'Wieder zulassen' }).click();
	await expect.poll(() => aufrufe.find((a) => a.methode === 'PUT')?.koerper).toEqual({ gemiedene_kreuzungen: [ANDERER] });
	await expect.poll(() => aufrufe.some((a) => a.pfad.endsWith('/calculate-route'))).toBe(true);
});

test('nicht umfahrbar steht rot da und hat keinen Meiden-Knopf', async ({ page }) => {
	await oeffnen(page, { [`GET /api/convoys/${CONVOY}/route`]: route([{ ...STELLE, stufe: 'nicht_umfahrbar' }]) });
	await expect(block(page).locator('summary')).toContainText('1 nicht umfahrbar');
	await expect(eintraege(page).first()).toContainText('ließ sich nicht umfahren');
	await expect(eintraege(page).first().getByRole('button', { name: 'Meiden' })).toHaveCount(0);
	const rot = await block(page).evaluate((el) => getComputedStyle(el).borderTopColor);
	expect(rot).toBe('rgba(226, 61, 40, 0.5)');
});

test('eine alte Route ohne Liste zeigt keinen Block', async ({ page }) => {
	await oeffnen(page, { [`GET /api/convoys/${CONVOY}/route`]: route(null) });
	await expect(page.getByRole('region', { name: 'Lkw-Verbote und Zufahrtsbeschränkungen' })).toBeVisible();
	await expect(block(page)).toHaveCount(0);
});

test('der Text steht wörtlich wie im Backend', () => {
	const backend = readFileSync('../backend/app/services/linksabbieger.py', 'utf8');
	const frontend = readFileSync('src/lib/route/linksabbieger.ts', 'utf8');
	for (const satz of ['Linksabbiegen über Gegenverkehr auf ', '"Linksabbiegen über Gegenverkehr"']) {
		expect(backend).toContain(satz);
		expect(frontend).toContain(satz.replaceAll('"', "'"));
	}
});

test('scheitert die Neuberechnung, steht kein Unterschied da', async ({ page }) => {
	await oeffnen(page, {
		[`GET /api/convoys/${CONVOY}/route`]: route([STELLE]),
		[`PUT /api/convoys/${CONVOY}`]: { ...KONVOI, gemiedene_kreuzungen: [UMGANGEN] },
	});
	await page.route(`**/api/convoys/${CONVOY}/calculate-route`, (r) =>
		r.fulfill({ status: 504, json: { detail: 'Routing hat zu lange gedauert' } }),
	);
	await eintraege(page).first().getByRole('button', { name: 'Meiden' }).click();
	await expect(page.getByText('Routing hat zu lange gedauert')).toBeVisible();
	await expect(block(page)).not.toContainText('Neue Route');
});

test('wer während des Speicherns den Konvoi wechselt, rechnet den anderen nicht neu', async ({ page }) => {
	const ZWEITER = { ...KONVOI, id: 'c2', name: 'Verlegung Süd' };
	const aufrufe = await oeffnen(page, {
		'GET /api/convoys/': [KONVOI, ZWEITER],
		'GET /api/convoys/c2': ZWEITER,
		[`GET /api/convoys/${CONVOY}/route`]: route([STELLE]),
		'GET /api/convoys/c2/route': null,
	});
	let freigeben = () => {};
	const gehalten = new Promise<void>((r) => (freigeben = r));
	await page.route(`**/api/convoys/${CONVOY}`, async (r) => {
		if (r.request().method() !== 'PUT') return r.fallback();
		await gehalten;
		await r.fulfill({ json: { ...KONVOI, gemiedene_kreuzungen: [UMGANGEN] } });
	});
	await eintraege(page).first().getByRole('button', { name: 'Meiden' }).click();
	await page.locator('.convoy-selector select').selectOption('c2');
	freigeben();
	await page.waitForTimeout(500);
	expect(aufrufe.filter((a) => a.pfad.endsWith('/calculate-route')).map((a) => a.pfad)).toEqual([]);
});

test('Beobachter sehen Stellen und gemiedene Kreuzungen, aber keine Knöpfe', async ({ page }) => {
	const konvoi = { ...KONVOI, gemiedene_kreuzungen: [ANDERER] };
	await oeffnen(page, {
		'GET /api/auth/me': (req: Parameters<typeof ich>[0]) => ({ ...(ich(req) as object), role: 'beobachter' }),
		'GET /api/convoys/': [konvoi],
		[`GET /api/convoys/${CONVOY}`]: konvoi,
		[`GET /api/convoys/${CONVOY}/route`]: route([STELLE]),
	});
	await expect(eintraege(page)).toHaveCount(1);
	await expect(block(page).getByRole('list', { name: 'Gemiedene Kreuzungen' })).toContainText('B 472');
	await expect(block(page).getByRole('button', { name: 'Meiden' })).toHaveCount(0);
	await expect(block(page).getByRole('button', { name: 'Wieder zulassen' })).toHaveCount(0);
});
