import { test, expect, type Page, type Request } from '@playwright/test';
import { CONVOY, ELW, GRUNDLAGE, HLF, KONVOI, MTW, SLUG, ich, mockApi } from './kontextmenue-attrappe';

// Wegpunkte, Start und Ziel auf der Planungskarte greifen und verschieben.
// Die Zusagen: Loslassen speichert die neue Lage über denselben Aufruf wie die
// Adresssuche und rechnet eine vorhandene Route neu; lehnt der Server ab,
// steht der Punkt wieder, wo er war; ein bloßer Klick ändert nichts; wer nur
// beobachtet, kann nichts ziehen.

const ROUTE = {
	id: 'r1', convoy_id: CONVOY, distance_m: 250_000, duration_s: 10_800, routing_params: {},
	geojson: { type: 'LineString', coordinates: [[9.93, 49.79], [11.03, 50.98], [12.37, 51.34]] },
	fuel_analysis: null, kanalwechsel: [], durchfahrtshoehen: null, bruecken: null, gewichtsgrenzen: null,
};

async function planung(page: Page, { rolle = 'admin', route = ROUTE as typeof ROUTE | null } = {}) {
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/auth/me': (req: Request) => ({ ...(ich(req) as object), role: rolle }),
		'GET /api/vehicles/': [HLF, MTW, ELW],
		'GET /api/convoys/': [KONVOI],
		[`GET /api/convoys/${CONVOY}`]: KONVOI,
		[`GET /api/convoys/${CONVOY}/route`]: route,
		[`POST /api/convoys/${CONVOY}/calculate-route`]: ROUTE,
		'GET /api/organizations/': [],
	});
	await page.addInitScript((slug) => localStorage.setItem(`cp_tutorial_seen_v1__${slug}`, '1'), SLUG);
	await page.goto(`/o/${SLUG}/plan`, { waitUntil: 'domcontentloaded' });
	await expect(page.locator('.maplibregl-marker', { hasText: 'WP Erfurt' })).toBeAttached();
	// Die Karte fliegt erst noch auf die Route; gezogen wird, wenn sie steht.
	await steht(page, 'WP Erfurt');
	return aufrufe;
}

const marker = (page: Page, text: string) => page.locator('.map-area .maplibregl-marker', { hasText: text }).first();

/** Mitte des Punktes (ohne Beschriftung). */
async function mitte(page: Page, text: string) {
	const b = (await marker(page, text).boundingBox())!;
	return { x: b.x + 8, y: b.y + 8 };
}

/** Warten, bis der Punkt still steht (Karte eingepasst, Neuberechnung durch). */
async function steht(page: Page, text: string) {
	let zuletzt = '';
	await expect.poll(async () => {
		const b = await marker(page, text).boundingBox();
		const jetzt = b ? `${Math.round(b.x)},${Math.round(b.y)}` : '';
		const still = jetzt !== '' && jetzt === zuletzt;
		zuletzt = jetzt;
		return still;
	}, { intervals: [400], timeout: 10_000 }).toBe(true);
}

async function ziehe(page: Page, text: string, dx: number, dy: number) {
	const p = await mitte(page, text);
	await page.mouse.move(p.x, p.y);
	await page.mouse.down();
	await page.mouse.move(p.x + dx / 2, p.y + dy / 2, { steps: 5 });
	await page.mouse.move(p.x + dx, p.y + dy, { steps: 5 });
	await page.mouse.up();
	return p;
}

type Aufrufe = Awaited<ReturnType<typeof mockApi>>;
const geschrieben = (aufrufe: Aufrufe) => aufrufe.filter((a) => a.methode === 'PUT');
const berechnet = (aufrufe: Aufrufe) => aufrufe.some((a) => a.pfad === `/api/convoys/${CONVOY}/calculate-route`);

test('Wegpunkt gezogen: neue Lage gespeichert, Route neu berechnet', async ({ page }) => {
	const aufrufe = await planung(page);
	await ziehe(page, 'WP Erfurt', 0, 80);

	await expect.poll(() => geschrieben(aufrufe).length).toBe(1);
	const a = geschrieben(aufrufe)[0];
	expect(a.pfad).toBe(`/api/convoys/${CONVOY}/waypoints/wp-erfurt`);
	const k = a.koerper as { lat: number; lon: number };
	expect(Object.keys(k).sort()).toEqual(['lat', 'lon']);
	// Nach unten gezogen: südlich von Erfurt (50,98).
	expect(k.lat).toBeLessThan(50.9);
	expect(Math.abs(k.lon - 11.03)).toBeLessThan(0.1);

	await expect.poll(() => berechnet(aufrufe)).toBe(true);
	// Erfurt liegt auf der Route: gezogen wurde der Punkt, nicht die Linie.
	expect(aufrufe.filter((x) => x.methode === 'POST' && x.pfad.endsWith('/waypoints'))).toHaveLength(0);
});

test('Start und Ziel gezogen: als start_point bzw. end_point gespeichert', async ({ page }) => {
	const aufrufe = await planung(page);
	await ziehe(page, 'Start', 60, 0);
	await expect.poll(() => geschrieben(aufrufe).length).toBe(1);
	expect(geschrieben(aufrufe)[0].pfad).toBe(`/api/convoys/${CONVOY}`);
	const s = (geschrieben(aufrufe)[0].koerper as { start_point: { lat: number; lon: number } }).start_point;
	expect(s.lon).toBeGreaterThan(9.93 + 0.05);
	expect(Math.abs(s.lat - 49.79)).toBeLessThan(0.1);

	await expect.poll(() => berechnet(aufrufe)).toBe(true);
	// Erst wenn die Berechnung durch ist, ist der Punkt wieder greifbar.
	await steht(page, 'Ziel');
	await ziehe(page, 'Ziel', -60, 0);
	await expect.poll(() => geschrieben(aufrufe).length).toBe(2);
	const z = geschrieben(aufrufe)[1].koerper as Record<string, unknown>;
	expect(Object.keys(z)).toEqual(['end_point']);
});

test('Server lehnt ab: der Punkt steht wieder, wo er war, und die Meldung erscheint', async ({ page }) => {
	const aufrufe = await planung(page);
	await page.route(`**/api/convoys/${CONVOY}/waypoints/wp-erfurt`, (route) =>
		route.fulfill({ status: 422, json: { detail: 'Der Punkt liegt außerhalb des Kartengebiets.' } }));

	// Gemessen gegen Jena: die Fehlerleiste verschiebt die ganze Karte.
	const abstand = async () => Math.round((await mitte(page, 'WP Erfurt')).y - (await mitte(page, 'WP Jena')).y);
	const vorher = await abstand();
	await ziehe(page, 'WP Erfurt', 0, 80);

	await expect(page.getByText('Der Punkt liegt außerhalb des Kartengebiets.')).toBeVisible();
	await expect.poll(abstand).toBe(vorher);
	expect(berechnet(aufrufe)).toBe(false);
	expect(aufrufe.filter((x) => x.methode === 'POST' && x.pfad.endsWith('/waypoints'))).toHaveLength(0);
});

test('Ein Klick auf den Punkt verschiebt nichts', async ({ page }) => {
	const aufrufe = await planung(page);
	const p = await mitte(page, 'WP Erfurt');
	await page.mouse.click(p.x, p.y);
	await page.waitForTimeout(500);
	expect(geschrieben(aufrufe)).toHaveLength(0);
});

test('Ohne Route: gespeichert, aber nicht berechnet', async ({ page }) => {
	const aufrufe = await planung(page, { route: null });
	await ziehe(page, 'WP Erfurt', 0, 80);
	await expect.poll(() => geschrieben(aufrufe).length).toBe(1);
	await page.waitForTimeout(500);
	expect(berechnet(aufrufe)).toBe(false);
});

test('Beobachter können keinen Punkt ziehen', async ({ page }) => {
	const aufrufe = await planung(page, { rolle: 'beobachter' });
	// Der Griff verschiebt hier die Karte, nicht den Punkt.
	await ziehe(page, 'WP Erfurt', 0, 80);
	await page.waitForTimeout(500);
	expect(geschrieben(aufrufe)).toHaveLength(0);
});
