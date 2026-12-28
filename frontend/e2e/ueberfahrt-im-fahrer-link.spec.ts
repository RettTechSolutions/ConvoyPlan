import { test, expect, type Page, type WebSocketRoute } from '@playwright/test';
import { blockExternal, fahrzeug, position, trackPayload } from './fixtures';

// Fähre und Autozug im Fahrer-Link und in der Karte der Begleit-App. Die Zusagen:
//  - an Bord steht ein Fahrzeug auf See und nicht am Hafen, erkennbar geschätzt;
//  - es löst keine Funkstille aus, und eine Schätzung geht nie an den Server;
//  - 15 min nach der Ankunft noch stumm: „Überfahrt überfällig" statt Stille,
//    nicht für das eigene Fahrzeug, und eine echte Position beendet es;
//  - ohne Überfahrt auf der Route (oder mit altem Server) fragt niemand danach.

const MIN = 60_000;
const SLUG = 'Qat9zBYn';
const LINIE = [[8.6, 50.0], [8.8, 50.0]];
const iso = (min: number) => new Date(Date.now() + min * MIN).toISOString();

async function oeffnen(page: Page, adresse: string, opts: { hat?: boolean; scope?: 'track' | 'driver'; fehler?: () => boolean; ueberfaellig?: boolean } = {}) {
	await blockExternal(page);
	const gesendet: Record<string, unknown>[] = [];
	let kanal: WebSocketRoute | null = null;
	await page.routeWebSocket(`**/api/ws/track/${SLUG}**`, (ws) => {
		kanal = ws;
		ws.onMessage((roh) => gesendet.push(JSON.parse(String(roh))));
	});
	await page.route('**/api/track/*', (route) => route.fulfill({
		json: {
			...trackPayload(opts.scope ?? 'driver', [
				fahrzeug({ id: 'v1', name: 'ELW', callsign: 'Akkon 10/1', vehicle_status: 'en_route' }),
				fahrzeug({ id: 'v2', name: 'GW', callsign: 'Akkon 10/2', position: 2, vehicle_status: 'en_route' }),
				fahrzeug({ id: 'v3', name: 'MTW', callsign: 'Akkon 10/3', position: 3, vehicle_status: 'en_route' }),
			], [
				{ ...position('v1', { recorded_at: iso(-65) }), lat: 50, lon: 8.6 },
				{ ...position('v2', { recorded_at: iso(0) }), lat: 50, lon: 8.52 },
			]),
			geojson: { type: 'LineString', coordinates: [[8.5, 50.0], ...LINIE, [8.9, 50.0]] },
			...(opts.hat === undefined ? {} : { hat_ueberfahrt: opts.hat }),
		},
	}));
	const abfragen: string[] = [];
	const ab = iso(-60);
	const an = iso(opts.ueberfaellig ? -20.5 : 60);
	await page.route('**/api/track/*/ueberfahrten*', (route) => {
		abfragen.push(route.request().method());
		if (opts.fehler?.()) return route.abort();
		return route.fulfill({ json: {
			ueberfahrten: [{
				nr: 0, km: 7, laenge_km: 14, von_m: 7150, bis_m: 21_450, linie: LINIE,
				art: 'faehre', name: 'Bari–Durrës', schiff: null, ab, an,
			}],
			fahrzeuge: [{ vehicle_id: 'v1', nr: 0, ab, an, geschaetzt: true, ueberfaellig: !!opts.ueberfaellig }],
		} });
	});
	await page.goto(adresse, { waitUntil: 'domcontentloaded' });
	const senden = (id: string, lon: number) =>
		kanal!.send(JSON.stringify({ type: 'position', vehicle_id: id, lat: 50, lon, speed_kmh: 42, heading: 90 }));
	return { abfragen, gesendet, senden };
}

for (const scope of ['driver', 'track'] as const) {
	test(`an Bord: geschätzt auf See, ohne Funkstille (${scope})`, async ({ page }) => {
		await page.clock.install({ time: new Date() });
		let weg = false;
		const { abfragen, gesendet, senden } = await oeffnen(page, `/track/${SLUG}`, { hat: true, scope, fehler: () => weg });
		await expect(page.getByTestId('geschaetzt-v1')).toContainText('⛴ geschätzt');
		await expect(page.getByTestId('geschaetzt-v2')).toHaveCount(0);
		await expect(page.getByTestId('ueberfahrt-0')).toContainText('Bari–Durrës (Fähre)');
		await expect(page.getByTestId('ueberfahrt-0')).toContainText('1 von 3 an Bord · Ankunft etwa');

		const marke = page.locator('.maplibregl-marker.geschaetzt');
		await expect(marke).toHaveCount(1);
		await marke.dispatchEvent('click');
		await expect(page.locator('.maplibregl-popup')).toContainText('Position geschätzt nach Fahrplan');
		await expect(page.locator('.maplibregl-popup')).toContainText('An Bord: Bari–Durrës (Fähre)');

		// An Bord bricht das Netz weg: Der letzte Stand gilt weiter. Beide fuhren und
		// schweigen; gemeldet wird nur der GW an Land (der MTW hält den Kanal am Leben).
		weg = true;
		const vorher = abfragen.length;
		senden('v1', 8.6);
		senden('v2', 8.52);
		for (let t = 0; t < 4 * MIN; t += 5_000) {
			senden('v3', 8.51);
			await page.clock.runFor(5_000);
		}
		expect(abfragen.length).toBeGreaterThan(vorher + 3);
		await expect(page.getByTestId('geschaetzt-v1')).toBeVisible();
		const banner = page.getByTestId('funkstille-banner');
		await expect(banner).toContainText('Akkon 10/2');
		await expect(banner).not.toContainText('weitere');
		// Nur lesen: keine Position ging hinaus.
		expect(gesendet.filter((f) => 'lat' in f)).toEqual([]);
	});
}

for (const scope of ['driver', 'track'] as const) {
	test(`nach der Ankunft weiter stumm: überfällig, bis eine Position kommt (${scope})`, async ({ page }) => {
		await page.clock.install({ time: new Date() });
		const { senden } = await oeffnen(page, `/track/${SLUG}`, { hat: true, scope, ueberfaellig: true });
		const banner = page.getByTestId('faehre-banner');
		await expect(banner).toContainText('Überfahrt überfällig: Akkon 10/1');
		await expect(banner).toContainText('kein Signal seit der Ankunft');
		await expect(banner).toContainText('seit 20 min');
		await expect(page.getByTestId('ueberfahrt-0')).toContainText('überfällig');
		await expect(page.getByTestId('ueberfahrt-0')).not.toContainText('Ankunft etwa');

		// Ausgeblendet bleibt es weg, auch nach der nächsten Abfrage.
		await banner.getByRole('button', { name: 'Ausblenden' }).click();
		await page.clock.runFor(35_000);
		await expect(banner).toHaveCount(0);

		// Es meldet sich: sofort keine Überfälligkeit mehr, auch vor der nächsten Abfrage.
		senden('v1', 8.8);
		await page.clock.runFor(5_000);
		await expect(page.getByTestId('ueberfahrt-0')).not.toContainText('überfällig');
	});
}

test('eine echte Position beendet die Meldung vor der nächsten Abfrage', async ({ page }) => {
	await page.clock.install({ time: new Date() });
	const { senden, abfragen } = await oeffnen(page, `/track/${SLUG}`, { hat: true, ueberfaellig: true });
	await expect(page.getByTestId('faehre-banner')).toBeVisible();
	const vorher = abfragen.length;
	senden('v1', 8.8);
	await page.clock.runFor(5_000);
	await expect(page.getByTestId('faehre-banner')).toHaveCount(0);
	expect(abfragen.length).toBe(vorher);
});

test('das eigene Fahrzeug meldet sich nicht selbst als überfällig', async ({ page }) => {
	await page.addInitScript((k) => sessionStorage.setItem(k, 'v1'), `cp-track-driver-${SLUG}`);
	await oeffnen(page, `/track/${SLUG}`, { hat: true, ueberfaellig: true });
	await expect(page.getByTestId('ueberfahrt-0')).toContainText('überfällig');
	await expect(page.getByTestId('faehre-banner')).toHaveCount(0);
});

test('die Karte der Begleit-App zeigt die Schätzung und sendet nichts', async ({ page }) => {
	const { gesendet } = await oeffnen(page, `/track/${SLUG}/karte?fahrzeug=v1`, { hat: true });
	await expect(page.locator('.maplibregl-marker.geschaetzt')).toContainText('⛴ Akkon 10/1 · geschätzt');
	expect(gesendet).toEqual([]);
});

for (const hat of [false, undefined]) {
	test(`ohne Überfahrt wird nicht gefragt (hat_ueberfahrt: ${hat})`, async ({ page }) => {
		const { abfragen } = await oeffnen(page, `/track/${SLUG}`, { hat });
		await expect(page.getByText('LIVE', { exact: true }).first()).toBeVisible();
		await expect(page.locator('.maplibregl-marker.geschaetzt')).toHaveCount(0);
		expect(abfragen).toEqual([]);
	});
}
