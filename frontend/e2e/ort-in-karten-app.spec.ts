import { test, expect, type Page, type WebSocketRoute } from '@playwright/test';
import { blockExternal, fahrzeug, position, trackPayload } from './fixtures';

// Einen Punkt der Karte in Apple Karten oder Google Maps öffnen. Zusagen:
//
// - Die Knöpfe stehen in der Blase, nicht nur im Kontextmenü: Am Telefon und in
//   der Begleit-App gibt es keinen Rechtsklick, und langes Drücken findet niemand.
// - Übergeben werden nur Koordinaten. Kein Name, kein Funkrufname, keine Route,
//   kein Navigationsstart: Die fremde App kennt die geplante Route nicht.
// - Der Knopf am Fahrzeug zeigt auf die aktuelle Position und bleibt derselbe
//   Knoten, wenn eine neue eintrifft — sonst ginge ein Tippen ins Leere.
// - Auf Android gibt es keinen Knopf für Apple Karten.
// - Auf der Karte der Begleit-App öffnet Drücken auf eine freie Stelle das Menü.

const SLUG = 'Qat9zBYn';

async function karte(page: Page): Promise<() => WebSocketRoute> {
	let kanal: WebSocketRoute | null = null;
	await blockExternal(page);
	await page.routeWebSocket(/\/api\/ws\//, (ws) => { kanal = ws; });
	await page.route('**/api/track/*', (route) => route.fulfill({
		json: {
			...trackPayload('driver', [fahrzeug({ id: 'v1', name: 'HLF 20', callsign: 'Florian 1/46' })], [position('v1')]),
			geojson: { type: 'LineString', coordinates: [[8.69, 50.0], [8.69, 50.1], [8.69, 50.2]] },
			waypoints: [{
				name: 'Tagesruhezeit', type: 'technical_stop', lat: 50.1, lon: 8.69, planned_arrival: null,
				planned_departure: null, halt_purpose: null, hold_duration_min: 20,
			}],
		},
	}));
	await page.goto(`/track/${SLUG}/karte`, { waitUntil: 'domcontentloaded' });
	await expect(page.locator('.maplibregl-marker').filter({ hasText: 'Tagesruhezeit' })).toBeVisible();
	await expect.poll(() => kanal !== null).toBe(true);
	return () => kanal!;
}

test('die Blase am Wegpunkt öffnet den Punkt in beiden Karten-Apps, nur mit Koordinaten', async ({ page }) => {
	await karte(page);
	await page.locator('.maplibregl-marker').filter({ hasText: 'Tagesruhezeit' }).dispatchEvent('click');
	const blase = page.locator('.wp-blase');
	const google = new URL((await blase.getByRole('link', { name: 'Google Maps' }).getAttribute('href'))!);
	expect(google.origin + google.pathname).toBe('https://www.google.com/maps/search/');
	expect(google.searchParams.get('query')).toBe('50.1,8.69');
	const apple = new URL((await blase.getByRole('link', { name: 'Apple Karten' }).getAttribute('href'))!);
	expect(apple.origin).toBe('https://maps.apple.com');
	expect(apple.searchParams.get('ll')).toBe('50.1,8.69');
	for (const u of [google, apple]) {
		expect(u.href).not.toContain('Tagesruhezeit');
		// Keine Zielführung: `daddr`/`dir` starteten eine.
		expect(u.href).not.toMatch(/daddr|\/dir\//);
	}
	await expect(blase.getByRole('link').first()).toHaveAttribute('rel', 'noopener noreferrer');
	await expect(blase.getByRole('link').first()).toHaveAttribute('target', '_blank');
	// Vorausgewählt ist das ✕, nicht ein Knopf, der nach draußen führt.
	await expect(page.locator('.maplibregl-popup-close-button')).toBeFocused();
});

test('am Fahrzeug folgt der Knopf der Position und bleibt derselbe', async ({ page }) => {
	const kanal = await karte(page);
	await page.locator('.maplibregl-marker').filter({ hasText: 'Florian 1/46' }).dispatchEvent('click');
	const google = page.locator('.fz-blase').getByRole('link', { name: 'Google Maps' });
	await expect(google).toBeVisible();
	const knoten = await google.elementHandle();

	kanal().send(JSON.stringify({ type: 'position', vehicle_id: 'v1', lat: 50.15, lon: 8.7, speed_kmh: 40, heading: 90 }));
	await expect.poll(async () => new URL((await google.getAttribute('href'))!).searchParams.get('query')).toBe('50.15,8.7');
	expect(await knoten!.evaluate((el) => el.isConnected)).toBe(true);
	expect(await google.getAttribute('href')).not.toContain('Florian');
});

test('Drücken auf eine freie Stelle der Karte öffnet das Menü', async ({ page }) => {
	await karte(page);
	await page.locator('.maplibregl-canvas').click({ button: 'right', position: { x: 60, y: 200 } });
	const menue = page.getByRole('menu');
	await expect(menue.getByRole('menuitem', { name: 'Koordinaten kopieren' })).toBeVisible();
	await expect(menue.getByRole('menuitem', { name: 'In Google Maps öffnen' })).toBeVisible();
	await expect(menue.getByRole('menuitem', { name: 'In Apple Maps öffnen' })).toBeVisible();
});

test.describe('am Telefon', () => {
	test.use({ hasTouch: true, viewport: { width: 390, height: 700 } });

	test('langes Drücken mit dem Finger öffnet das Menü', async ({ page }) => {
		await karte(page);
		const cdp = await page.context().newCDPSession(page);
		await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: 60, y: 200 }] });
		await expect(page.getByRole('menu')).toBeVisible();
		await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
		// Das Loslassen schließt es nicht gleich wieder.
		await page.waitForTimeout(300);
		await expect(page.getByRole('menuitem', { name: 'In Google Maps öffnen' })).toBeVisible();
	});
});

test.describe('auf Android', () => {
	test.use({ userAgent: 'Mozilla/5.0 (Linux; Android 16; Pixel 10) AppleWebKit/537.36 Chrome/140.0 Mobile Safari/537.36' });

	test('steht kein Knopf für Apple Karten', async ({ page }) => {
		await karte(page);
		await page.locator('.maplibregl-marker').filter({ hasText: 'Tagesruhezeit' }).dispatchEvent('click');
		await expect(page.locator('.wp-blase').getByRole('link')).toHaveText(['Google Maps']);
	});
});
