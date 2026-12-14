import { test, expect, type Page, type Request, type WebSocketRoute } from '@playwright/test';
import { blockExternal, fahrzeug, konvoiFahrzeug, mockOrgPortal, mockTrack, position } from './fixtures';
import { CONVOY, KONVOI, SLUG, ich, orgAdmin, planung, tab, eintrag, menue } from './kontextmenue-attrappe';

// Fahrtaufzeichnung (Spec `2026-12-14-fahrtaufzeichnung-design.md`). Zusagen,
// die man einem Bildschirmfoto nicht ansieht:
//
// - **Kein stilles Bewegungsprofil.** Wer fährt, sieht „Fahrt wird
//   aufgezeichnet", solange aufgezeichnet wird — auch wenn die Führung erst
//   während der Fahrt einschaltet (Frame `fahrt_aufzeichnung`).
// - **Nur Planer und Admin** schalten, sehen die Ebene und exportieren.
// - **Aus heißt nichts geladen**: Ohne Klick auf „Gefahrene Strecke" fragt die
//   Seite `…/fahrt` gar nicht erst.

const HINWEIS = 'Fahrt wird aufgezeichnet';

/** Vor *min* Minuten, als ISO — die Live-Position kommt mit der echten Uhr dazu. */
const vorMin = (min: number) => new Date(Date.now() - min * 60_000).toISOString();

/** Antwort von `GET …/fahrt` mit zwei Fahrzeugen; das zweite hat eine Lücke über 10 min. */
const FAHRT = {
	aufzeichnen: true,
	// Der Plan zur Fahrt — absichtlich nicht die Route des Konvois: die Karte zeigt ihn eigens.
	plaene: [{ gueltig_ab: vorMin(70), geojson: { type: 'LineString', coordinates: [[9.9, 49.78], [10.02, 49.88]] } }],
	fahrzeuge: [
		{
			vehicle_id: 'v-hlf', name: 'HLF 20', farbe: null,
			// Jünger als 10 min: die Live-Position setzt die Linie fort, statt nach einer Lücke neu anzufangen.
			punkte: [[9.93, 49.79, vorMin(7)], [9.95, 49.81, vorMin(6)], [9.97, 49.83, vorMin(5)]],
			anfang: vorMin(7), ende: vorMin(5), strecke_m: 5300,
		},
		{
			vehicle_id: null, name: 'MTW (gelöscht)', farbe: null,
			punkte: [[9.93, 49.79, vorMin(62)], [9.94, 49.80, vorMin(61)], [9.99, 49.85, vorMin(32)], [10.0, 49.86, vorMin(31)]],
			anfang: vorMin(62), ende: vorMin(31), strecke_m: 9000,
		},
	],
	abweichungen: [], halte: [], luecken: [],
};

// ── Fahrer-Link ─────────────────────────────────────────────────────────

test.describe('Fahrer-Link', () => {
	async function oeffnen(page: Page, fahrtAufzeichnen: boolean) {
		let kanal: WebSocketRoute | null = null;
		await page.routeWebSocket(/\/api\/ws\/track\//, (ws) => {
			kanal = ws;
			ws.onMessage(() => {});
			ws.send(JSON.stringify({ type: 'belegungen', vehicle_ids: [] }));
		});
		await blockExternal(page);
		await mockTrack(page, { scope: 'driver', fahrzeuge: [fahrzeug()], fahrtAufzeichnen });
		await page.goto('/track/fAhRtAuFzEiChNuNg', { waitUntil: 'domcontentloaded' });
		await expect.poll(() => kanal !== null).toBe(true);
		await expect(page.getByLabel('Fahrzeug')).toBeVisible();
		return (n: unknown) => kanal!.send(JSON.stringify(n));
	}

	test('wird aufgezeichnet, steht der Hinweis da', async ({ page }) => {
		await oeffnen(page, true);
		await expect(page.getByText(HINWEIS)).toBeVisible();
	});

	test('ohne Aufzeichnung kein Hinweis — der Frame schaltet ihn ohne Neuladen ein und aus', async ({ page }) => {
		const senden = await oeffnen(page, false);
		await expect(page.getByText(HINWEIS)).toHaveCount(0);

		senden({ type: 'fahrt_aufzeichnung', an: true });
		await expect(page.getByText(HINWEIS)).toBeVisible();

		senden({ type: 'fahrt_aufzeichnung', an: false });
		await expect(page.getByText(HINWEIS)).toHaveCount(0);
	});
});

// ── Tracking-Ansicht ────────────────────────────────────────────────────

test.describe('Tracking-Ansicht', () => {
	const ORG = 'fahrt-org';
	const KONVOI_ID = 'c-fahrt';

	async function oeffnen(page: Page, rolle: 'planer' | 'beobachter', fahrtAufzeichnen = false) {
		let kanal: WebSocketRoute | null = null;
		const fahrtAbrufe: string[] = [];
		await blockExternal(page);
		await page.routeWebSocket(/\/api\/ws\//, (ws) => { kanal = ws; ws.onMessage(() => {}); });
		await mockOrgPortal(page, {
			slug: ORG, convoyId: KONVOI_ID, rolle,
			fahrzeuge: [konvoiFahrzeug({ vehicle_status: 'en_route', vehicle: { id: 'v-hlf', name: 'HLF 20', callsign: 'Florian 1/46' } })],
			positionen: [position('v-hlf')],
		});
		// Später angemeldet, also vor `mockOrgPortal` gefragt.
		await page.route(`**/api/convoys/${KONVOI_ID}`, (route) => route.fulfill({
			json: {
				id: KONVOI_ID, name: 'Verlegung Nord', organization: 'THW OV Musterstadt', status: 'running',
				start_time: null, waypoints: [], fahrt_aufzeichnen: fahrtAufzeichnen,
				convoy_vehicles: [konvoiFahrzeug({ vehicle_status: 'en_route', vehicle: { id: 'v-hlf', name: 'HLF 20', callsign: 'Florian 1/46' } })],
			},
		}));
		await page.route(`**/api/convoys/${KONVOI_ID}/fahrt`, (route) => {
			fahrtAbrufe.push(route.request().method());
			return route.fulfill({ json: FAHRT });
		});
		await page.goto(`/o/${ORG}/tracking/${KONVOI_ID}`, { waitUntil: 'domcontentloaded' });
		await expect.poll(() => kanal !== null).toBe(true);
		await expect(page.getByLabel('Meine Position')).toBeVisible();
		return { senden: (n: unknown) => kanal!.send(JSON.stringify(n)), fahrtAbrufe: () => fahrtAbrufe };
	}

	const ebene = (page: Page) => page.locator('.map[data-fahrt-linien]');

	test('der Hinweis folgt dem Frame', async ({ page }) => {
		const { senden } = await oeffnen(page, 'beobachter');
		await expect(page.getByText(HINWEIS)).toHaveCount(0);
		senden({ type: 'fahrt_aufzeichnung', an: true });
		await expect(page.getByText(HINWEIS)).toBeVisible();
	});

	test('Planer: „Gefahrene Strecke" lädt erst auf Klick, die Linie wächst mit der Live-Position', async ({ page }) => {
		const { senden, fahrtAbrufe } = await oeffnen(page, 'planer', true);
		await expect(page.getByText(HINWEIS)).toBeVisible();
		const knopf = page.getByRole('button', { name: 'Gefahrene Strecke' });
		await expect(knopf).toBeVisible();
		await expect(ebene(page)).toHaveAttribute('data-fahrt-linien', '0');
		expect(fahrtAbrufe()).toEqual([]);

		await knopf.click();
		await expect.poll(() => fahrtAbrufe()).toEqual(['GET']);
		await expect(ebene(page)).toHaveAttribute('data-fahrt-linien', '2');
		await expect(ebene(page)).toHaveAttribute('data-fahrt-plaene', '1');
		const punkte = Number(await ebene(page).getAttribute('data-fahrt-punkte'));

		senden({ type: 'position', vehicle_id: 'v-hlf', lat: 49.9, lon: 10.1, speed_kmh: 60, heading: 0 });
		await expect.poll(async () => Number(await ebene(page).getAttribute('data-fahrt-punkte'))).toBe(punkte + 1);
		expect(fahrtAbrufe()).toEqual(['GET']);

		await page.getByRole('button', { name: 'Gefahrene Strecke' }).click();
		await expect(ebene(page)).toHaveAttribute('data-fahrt-linien', '0');
	});

	test('Beobachter: keine Ebene, auch bei laufender Aufzeichnung', async ({ page }) => {
		const { fahrtAbrufe } = await oeffnen(page, 'beobachter', true);
		await expect(page.getByText(HINWEIS)).toBeVisible();
		await expect(page.getByRole('button', { name: 'Gefahrene Strecke' })).toHaveCount(0);
		expect(fahrtAbrufe()).toEqual([]);
	});
});

// ── Planung ─────────────────────────────────────────────────────────────

/** Die Sitzung in der Organisation mit einer anderen Rolle als `admin`. */
function alsRolle(rolle: string) {
	return (req: Request) => ({ ...(ich(req) as object), ...(req.headers()['x-org-slug'] === SLUG ? { role: rolle } : {}) });
}

function getAbrufe(page: Page): string[] {
	const pfade: string[] = [];
	page.on('request', (r) => { if (r.method() === 'GET') pfade.push(new URL(r.url()).pathname); });
	return pfade;
}

test.describe('Planung', () => {
	test('Planer: der Schalter schickt `fahrt_aufzeichnen` über das Speichern des Konvois', async ({ page }) => {
		const aufrufe = await planung(page, { 'GET /api/auth/me': alsRolle('planer') });
		const schalter = page.getByRole('checkbox', { name: 'Fahrt aufzeichnen' });
		await expect(schalter).not.toBeChecked();
		await schalter.check();
		await expect.poll(() => aufrufe.find((a) => a.pfad === `/api/convoys/${CONVOY}`)).toEqual({
			methode: 'PUT', pfad: `/api/convoys/${CONVOY}`, koerper: { fahrt_aufzeichnen: true },
		});
	});

	test('Beobachter: kein Schalter, keine Ebene', async ({ page }) => {
		await planung(page, {
			'GET /api/auth/me': alsRolle('beobachter'),
			[`GET /api/convoys/${CONVOY}`]: { ...KONVOI, fahrt_aufzeichnen: true },
			'GET /api/convoys/': [{ ...KONVOI, fahrt_aufzeichnen: true }],
		});
		await expect(page.locator('.section', { hasText: 'Marschverband' }).first()).toBeVisible();
		await expect(page.getByRole('checkbox', { name: 'Fahrt aufzeichnen' })).toHaveCount(0);
		await expect(page.getByRole('button', { name: /Gefahrene Strecke/ })).toHaveCount(0);
		await tab(page, 'Export').click();
		await expect(page.getByRole('button', { name: /Fahrtbericht/ })).toHaveCount(0);
	});

	test('„Gefahrene Strecke": aus nichts geladen, an Linien je Fahrzeug, an Lücken getrennt', async ({ page }) => {
		const abrufe = getAbrufe(page);
		await planung(page, {
			[`GET /api/convoys/${CONVOY}`]: { ...KONVOI, status: 'running', fahrt_aufzeichnen: true },
			'GET /api/convoys/': [{ ...KONVOI, status: 'running', fahrt_aufzeichnen: true }],
			[`GET /api/convoys/${CONVOY}/fahrt`]: FAHRT,
		});
		const ebene = page.locator('.map[data-fahrt-linien]');
		await expect(ebene).toHaveAttribute('data-fahrt-linien', '0');
		expect(abrufe.filter((p) => p.endsWith('/fahrt'))).toEqual([]);

		await expect(ebene).toHaveAttribute('data-fahrt-plaene', '0');
		await page.getByRole('button', { name: /Gefahrene Strecke/ }).click();
		await expect(ebene).toHaveAttribute('data-fahrt-linien', '2');
		// Zwei Stücke beim MTW (Lücke von 29 min), eins beim HLF.
		await expect(ebene).toHaveAttribute('data-fahrt-stuecke', '3');
		// Der Plan zur Fahrt als eigene Linie, neben der aktuellen Route.
		await expect(ebene).toHaveAttribute('data-fahrt-plaene', '1');
		expect(abrufe.filter((p) => p.endsWith('/fahrt'))).toEqual([`/api/convoys/${CONVOY}/fahrt`]);

		await page.getByRole('button', { name: /Gefahrene Strecke/ }).click();
		await expect(ebene).toHaveAttribute('data-fahrt-linien', '0');
		await expect(ebene).toHaveAttribute('data-fahrt-plaene', '0');
	});

	test('ohne Aufzeichnung und ohne Punkte: keine Ebene, keine Exporte — auch abgeschlossen', async ({ page }) => {
		await planung(page, {
			[`GET /api/convoys/${CONVOY}`]: { ...KONVOI, status: 'completed', fahrt_aufzeichnen: false, fahrt_vorhanden: false },
			'GET /api/convoys/': [{ ...KONVOI, status: 'completed', fahrt_aufzeichnen: false, fahrt_vorhanden: false }],
		});
		await expect(page.getByRole('checkbox', { name: 'Fahrt aufzeichnen' })).toBeVisible();
		await expect(page.getByRole('button', { name: /Gefahrene Strecke/ })).toHaveCount(0);
		await tab(page, 'Export').click();
		await expect(page.getByRole('button', { name: /Fahrtbericht \(PDF\)/ })).toHaveCount(0);
		await expect(page.getByRole('button', { name: /Aufzeichnung löschen/ })).toHaveCount(0);
	});

	test('wieder in Planung, aber Punkte vorhanden: Ebene und Exporte bleiben', async ({ page }) => {
		await planung(page, {
			[`GET /api/convoys/${CONVOY}`]: { ...KONVOI, status: 'planning', fahrt_aufzeichnen: false, fahrt_vorhanden: true },
			'GET /api/convoys/': [{ ...KONVOI, status: 'planning', fahrt_aufzeichnen: false, fahrt_vorhanden: true }],
		});
		await expect(page.getByRole('button', { name: /Gefahrene Strecke/ })).toBeVisible();
		await tab(page, 'Export').click();
		await expect(page.getByRole('button', { name: /Fahrtbericht \(PDF\)/ })).toBeVisible();
	});

	test('Exporte: Knöpfe und Kontextmenü rufen GPX und Fahrtbericht', async ({ page }) => {
		const abrufe = getAbrufe(page);
		await planung(page, {
			[`GET /api/convoys/${CONVOY}`]: { ...KONVOI, status: 'completed', fahrt_aufzeichnen: false, fahrt_vorhanden: true },
			'GET /api/convoys/': [{ ...KONVOI, status: 'completed', fahrt_aufzeichnen: false, fahrt_vorhanden: true }],
			[`GET /api/convoys/${CONVOY}/export/fahrt.gpx`]: {},
			[`GET /api/convoys/${CONVOY}/export/fahrtbericht.pdf`]: {},
		});
		const exporte = () => abrufe.filter((p) => p.includes('/export/'));
		await tab(page, 'Export').click();
		await page.getByRole('button', { name: /Fahrt \(GPX\)/ }).click();
		await expect.poll(exporte).toEqual([`/api/convoys/${CONVOY}/export/fahrt.gpx`]);
		await page.getByRole('button', { name: /Fahrtbericht \(PDF\)/ }).click();
		await expect.poll(exporte).toEqual([
			`/api/convoys/${CONVOY}/export/fahrt.gpx`, `/api/convoys/${CONVOY}/export/fahrtbericht.pdf`,
		]);

		await page.locator('.convoy-selector').click({ button: 'right', position: { x: 8, y: 8 } });
		await eintrag(page, 'Fahrtbericht (PDF)').click();
		await expect.poll(() => exporte().length).toBe(3);
		expect(exporte()[2]).toBe(`/api/convoys/${CONVOY}/export/fahrtbericht.pdf`);
		await page.locator('.convoy-selector').click({ button: 'right', position: { x: 8, y: 8 } });
		await expect(menue(page).getByRole('menuitem', { name: 'Fahrt (GPX)', exact: true })).toBeVisible();
	});

	test('Admin: „Aufzeichnung löschen" fragt nach und schickt DELETE', async ({ page }) => {
		const aufrufe = await planung(page, {
			[`GET /api/convoys/${CONVOY}`]: { ...KONVOI, status: 'completed', fahrt_aufzeichnen: false, fahrt_vorhanden: true },
			'GET /api/convoys/': [{ ...KONVOI, status: 'completed', fahrt_aufzeichnen: false, fahrt_vorhanden: true }],
		});
		await tab(page, 'Export').click();
		page.once('dialog', (d) => d.dismiss());
		await page.getByRole('button', { name: /Aufzeichnung löschen/ }).click();
		page.once('dialog', (d) => d.accept());
		await page.getByRole('button', { name: /Aufzeichnung löschen/ }).click();
		await expect.poll(() => aufrufe.filter((a) => a.methode === 'DELETE')).toEqual([
			{ methode: 'DELETE', pfad: `/api/convoys/${CONVOY}/fahrt`, koerper: null },
		]);
		// Gelöscht und nicht eingeschaltet: nichts mehr da, also auch keine Exporte.
		await expect(page.getByRole('button', { name: /Fahrtbericht \(PDF\)/ })).toHaveCount(0);
		await expect(page.getByRole('button', { name: /Aufzeichnung löschen/ })).toHaveCount(0);
	});

	test('Planer: kein „Aufzeichnung löschen"', async ({ page }) => {
		await planung(page, {
			'GET /api/auth/me': alsRolle('planer'),
			[`GET /api/convoys/${CONVOY}`]: { ...KONVOI, status: 'completed', fahrt_vorhanden: true },
			'GET /api/convoys/': [{ ...KONVOI, status: 'completed', fahrt_vorhanden: true }],
		});
		await tab(page, 'Export').click();
		await expect(page.getByRole('button', { name: /Fahrtbericht \(PDF\)/ })).toBeVisible();
		await expect(page.getByRole('button', { name: /Aufzeichnung löschen/ })).toHaveCount(0);
	});
});

// ── Org-Admin ───────────────────────────────────────────────────────────

test('Org-Admin: die Löschfrist wird gespeichert', async ({ page }) => {
	const aufrufe = await orgAdmin(page);
	// Nach `orgAdmin` angemeldet, also vor dessen Attrappe gefragt; geladen wird erst mit dem Reiter.
	await page.route('**/api/org/fahrtaufzeichnung', async (route) => {
		if (route.request().method() === 'GET') return route.fulfill({ json: { aufbewahrung_tage: 90 } });
		return route.fallback();
	});
	await page.locator('.tab', { hasText: 'GPS-Freigaben' }).click();
	const feld = page.getByLabel('Aufbewahrung in Tagen');
	await expect(feld).toHaveValue('90');
	await feld.fill('30');
	await page.getByRole('button', { name: 'Löschfrist speichern' }).click();
	await expect.poll(() => aufrufe.find((a) => a.pfad === '/api/org/fahrtaufzeichnung')).toEqual({
		methode: 'PUT', pfad: '/api/org/fahrtaufzeichnung', koerper: { aufbewahrung_tage: 30 },
	});
});

// ── Am Telefon ──────────────────────────────────────────────────────────

test.describe('am Telefon', () => {
	test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

	function ueberlappen(a: { x: number; y: number; width: number; height: number }, b: typeof a) {
		return a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
	}

	async function pruefen(page: Page, knoepfe: string) {
		const hinweis = (await page.getByTestId('fahrt-hinweis').boundingBox())!;
		const nennung = (await page.locator('.maplibregl-ctrl-attrib').boundingBox())!;
		expect(ueberlappen(hinweis, nennung), 'Hinweis liegt auf der OSM-Nennung').toBe(false);
		const k = page.locator(knoepfe);
		for (let i = 0; i < (await k.count()); i++) {
			const b = await k.nth(i).boundingBox();
			if (b) expect(ueberlappen(hinweis, b), 'Hinweis liegt auf einem Kartenknopf').toBe(false);
		}
	}

	test('Fahrer-Link: der Hinweis verdeckt weder Kartenknöpfe noch OSM-Nennung', async ({ page }) => {
		await blockExternal(page);
		await mockTrack(page, {
			scope: 'driver', fahrtAufzeichnen: true,
			fahrzeuge: [fahrzeug({ id: 'v1', name: 'HLF 20', callsign: 'Florian 1/46', vehicle_status: 'en_route' })],
			positionen: [position('v1')],
		});
		await page.goto('/track/fAhRtAmTeLeFoN', { waitUntil: 'domcontentloaded' });
		await expect(page.locator('.map-ctrl-btn').first()).toBeVisible();
		await expect(page.getByTestId('fahrt-hinweis')).toBeVisible();
		await pruefen(page, '.map-ctrl-btn');
	});

	test('Tracking-Ansicht: der Hinweis verdeckt weder „⋯" noch die aufgeklappten Knöpfe', async ({ page }) => {
		await blockExternal(page);
		await page.routeWebSocket(/\/api\/ws\//, (ws) => ws.onMessage(() => {}));
		await mockOrgPortal(page, {
			slug: 'fahrt-org', convoyId: 'c-fahrt', rolle: 'planer',
			fahrzeuge: [konvoiFahrzeug({ vehicle_status: 'en_route', vehicle: { id: 'v1', name: 'HLF 20', callsign: 'Florian 1/46' } })],
			positionen: [position('v1')],
		});
		await page.route('**/api/convoys/c-fahrt', (route) => route.fulfill({
			json: {
				id: 'c-fahrt', name: 'Verlegung Nord', status: 'running', start_time: null, waypoints: [], fahrt_aufzeichnen: true,
				convoy_vehicles: [konvoiFahrzeug({ vehicle_status: 'en_route', vehicle: { id: 'v1', name: 'HLF 20', callsign: 'Florian 1/46' } })],
			},
		}));
		await page.goto('/o/fahrt-org/tracking/c-fahrt', { waitUntil: 'domcontentloaded' });
		await expect(page.getByTestId('fahrt-hinweis')).toBeVisible();
		await pruefen(page, '.ctrl-more');
		await page.locator('.ctrl-more').tap();
		// Die Ebene steht im „⋯"-Menü.
		await expect(page.getByRole('button', { name: 'Gefahrene Strecke' })).toBeVisible();
		await pruefen(page, '.ctrl-more, .map-ctrl-btn');
	});
});
