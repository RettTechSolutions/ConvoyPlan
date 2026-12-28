import { test, expect, type Page } from '@playwright/test';
import {
	CONVOY, ELW, HLF, KEINE_BAUSTELLE, KONVOI, MTW, eintrag, imVerband, menue, planung, tab, type Antwort, type Aufruf,
} from './kontextmenue-attrappe';

// Konvoi teilen in der Planung (`KonvoiTeilenDialog.svelte`): Ein Teil der Fahrzeuge
// fährt zu einem anderen Ziel. Geprüft wird, was beim Server ankommt — die Körper
// lehnen dort jedes Feld zu viel ab.

const GRUPPE = 'g1';
const NAME = 'Verlegung Nord – Ost';
const gruppe = (fahrzeuge = [imVerband(MTW, 0)]) => ({
	...KONVOI, id: GRUPPE, name: NAME, parent_convoy_id: CONVOY, geteilt_at: '2026-12-28T09:00:00Z',
	convoy_vehicles: fahrzeuge, waypoints: [],
});
const ROUTE = {
	distance_m: 120000, duration_s: 7200, fuel_analysis: null,
	geojson: { type: 'LineString', coordinates: [[9.93, 49.79], [11, 50.5], [13.7, 51.05]] },
};

const knopf = (page: Page) => page.getByRole('button', { name: 'Konvoi teilen' });
const dialog = (page: Page) => page.getByRole('dialog', { name: 'Konvoi teilen' });
const an = (aufrufe: Aufruf[], ende: string) => aufrufe.filter((a) => a.pfad.endsWith(ende));

/** Nach dem Teilen nennt die Liste auch die Gruppe — zuerst, weil sie jünger ist. */
async function oeffnen(page: Page, extra: Record<string, Antwort> = {}) {
	let geteilt = false;
	const stammDanach = { ...KONVOI, convoy_vehicles: [imVerband(HLF, 0), imVerband(ELW, 1)] };
	const aufrufe = await planung(page, {
		'GET /api/convoys/': () => (geteilt ? [gruppe(), stammDanach] : [KONVOI]),
		[`GET /api/convoys/${CONVOY}`]: () => (geteilt ? stammDanach : KONVOI),
		[`GET /api/convoys/${GRUPPE}`]: () => gruppe(),
		[`GET /api/convoys/${GRUPPE}/route`]: null,
		[`POST /api/convoys/${CONVOY}/teilen/vorschlag`]: { wegpunkte: ['wp-fulda'] },
		[`POST /api/convoys/${CONVOY}/teilen`]: () => {
			geteilt = true;
			return { konvoi: gruppe(), hinweise: ['„Verlegung Nord“ hat keinen Spitzenführer mehr.'] };
		},
		[`POST /api/convoys/${GRUPPE}/calculate-route`]: ROUTE,
		[`POST /api/convoys/${GRUPPE}/route/baustellen`]: KEINE_BAUSTELLE,
		'GET /api/geocode/search': { results: [{ lat: 51.05, lon: 13.74, primary: 'Dresden', secondary: 'Sachsen' }] },
		...extra,
	});
	return aufrufe;
}

async function ausfuellen(page: Page) {
	const d = dialog(page);
	await d.getByLabel('Name der neuen Gruppe').fill(NAME);
	await d.getByPlaceholder('Zieladresse suchen…').fill('Dresden');
	await d.getByRole('option', { name: /Dresden/ }).click();
	await d.getByRole('checkbox', { name: /MTW/ }).check();
	await expect(d.getByRole('checkbox', { name: 'WP Fulda' })).toBeChecked();
}

test('teilt den Konvoi', async ({ page }) => {
	const aufrufe = await oeffnen(page);
	await knopf(page).click();
	await ausfuellen(page);
	await dialog(page).getByRole('checkbox', { name: 'WP Erfurt' }).check();
	await dialog(page).getByRole('button', { name: 'Teilen', exact: true }).click();

	await expect.poll(() => an(aufrufe, '/teilen')).toHaveLength(1);
	expect(an(aufrufe, '/teilen')[0].koerper).toEqual({
		name: NAME, ziel: { lat: 51.05, lon: 13.74 }, vehicle_ids: ['v-mtw'], wegpunkt_ids: ['wp-fulda', 'wp-erfurt'],
	});
	expect(an(aufrufe, '/vorschlag').at(-1)!.koerper).toEqual({ vehicle_ids: ['v-mtw'] });
	// Die Route der Gruppe, nicht die des Stamms.
	await expect.poll(() => an(aufrufe, '/calculate-route').map((a) => a.pfad)).toEqual([`/api/convoys/${GRUPPE}/calculate-route`]);

	// Die Gruppe ist gewählt und steht eingerückt unter ihrem Stamm.
	const wahl = page.locator('.convoy-selector select');
	await expect(wahl).toHaveValue(GRUPPE);
	await expect(wahl.locator('option')).toHaveText([/^\s*Verlegung Nord\s*$/, /↳ Verlegung Nord – Ost/]);
	await expect(page.getByTestId('gruppen-hinweise')).toContainText('keinen Spitzenführer');
	// Der Hinweis gehört zu diesem Teilen, nicht zum nächsten Konvoi, den jemand ansieht.
	await wahl.selectOption(CONVOY);
	await expect(page.getByTestId('gruppen-hinweise')).toHaveCount(0);
	await expect(dialog(page)).toHaveCount(0);
});

test('das Kontextmenü öffnet denselben Dialog', async ({ page }) => {
	await oeffnen(page);
	await page.locator('.convoy-selector').click({ button: 'right', position: { x: 4, y: 4 } });
	await eintrag(page, 'Konvoi teilen…').click();
	await expect(dialog(page)).toBeVisible();
});

test('scheitert die Route, bleibt die Gruppe und die Meldung erscheint', async ({ page }) => {
	await oeffnen(page);
	await page.route(`**/api/convoys/${GRUPPE}/calculate-route`, (r) =>
		r.fulfill({ status: 422, json: { detail: 'Zwischen Start und Ziel gibt es keine Verbindung.' } }));
	await knopf(page).click();
	await ausfuellen(page);
	await dialog(page).getByRole('button', { name: 'Teilen', exact: true }).click();
	await expect(page.locator('.error-bar')).toContainText('keine Verbindung');
	await expect(page.locator('.convoy-selector select')).toHaveValue(GRUPPE);
});

test('lehnt der Server ab, bleibt der Dialog mit seinem Grund und der Eingabe offen', async ({ page }) => {
	await oeffnen(page);
	await page.route(`**/api/convoys/${CONVOY}/teilen`, (r) =>
		r.fulfill({ status: 409, json: { detail: 'Der Konvoi ist inzwischen abgeschlossen.' } }));
	await knopf(page).click();
	await ausfuellen(page);
	await dialog(page).getByRole('button', { name: 'Teilen', exact: true }).click();
	await expect(dialog(page).getByRole('alert')).toContainText('inzwischen abgeschlossen');
	await expect(dialog(page).getByLabel('Name der neuen Gruppe')).toHaveValue(NAME);
});

test('eine späte Antwort überschreibt keine Wahl von Hand', async ({ page }) => {
	await oeffnen(page);
	let freigeben = () => {};
	await page.route(`**/api/convoys/${CONVOY}/teilen/vorschlag`, async (r) => {
		await new Promise<void>((ok) => (freigeben = ok));
		await r.fulfill({ json: { wegpunkte: ['wp-fulda', 'wp-erfurt'] } });
	});
	await knopf(page).click();
	const d = dialog(page);
	const anfrage = page.waitForRequest('**/teilen/vorschlag');
	await d.getByRole('checkbox', { name: /MTW/ }).check();
	await anfrage;
	await d.getByRole('checkbox', { name: 'WP Jena' }).check();
	const antwort = page.waitForResponse('**/teilen/vorschlag');
	freigeben();
	await antwort;
	await expect(d.getByRole('checkbox', { name: 'WP Fulda' })).not.toBeChecked();
	await expect(d.getByRole('checkbox', { name: 'WP Jena' })).toBeChecked();
});

test.describe('Knopf fehlt bei completed und bei nur einem Fahrzeug', () => {
	const faelle: [string, object][] = [
		['abgeschlossen', { status: 'completed' }],
		['ein Fahrzeug', { convoy_vehicles: [imVerband(HLF, 0)] }],
		['schon eine Gruppe', { parent_convoy_id: 'c0', geteilt_at: '2026-12-28T09:00:00Z' }],
	];
	for (const [name, teil] of faelle) {
		test(name, async ({ page }) => {
			const k = { ...KONVOI, ...teil };
			await planung(page, { 'GET /api/convoys/': [k], [`GET /api/convoys/${CONVOY}`]: k });
			await expect(page.getByRole('button', { name: '✎ Bearbeiten' })).toBeVisible();
			await expect(knopf(page)).toHaveCount(0);
			await page.locator('.convoy-selector').click({ button: 'right', position: { x: 4, y: 4 } });
			await expect(menue(page)).toBeVisible();
			await expect(eintrag(page, 'Konvoi teilen…')).toHaveCount(0);
		});
	}
});

test('Teilen gesperrt, solange kein Fahrzeug bleibt', async ({ page }) => {
	await oeffnen(page);
	await knopf(page).click();
	await ausfuellen(page);
	const d = dialog(page);
	const teilen = d.getByRole('button', { name: 'Teilen', exact: true });
	await expect(teilen).toBeEnabled();
	await d.getByRole('checkbox', { name: /HLF/ }).check();
	await d.getByRole('checkbox', { name: /ELW/ }).check();
	await expect(teilen).toBeDisabled();
	await expect(d).toContainText('Mindestens ein Fahrzeug muss bleiben');
	for (const n of [/HLF/, /ELW/, /MTW/]) await d.getByRole('checkbox', { name: n }).uncheck();
	await expect(teilen).toBeDisabled();
});

test.describe('In andere Gruppe verschieben', () => {
	async function mitGruppe(page: Page) {
		const aufrufe = await planung(page, {
			'GET /api/convoys/': [KONVOI, gruppe([])],
			[`GET /api/convoys/${GRUPPE}`]: gruppe([]),
			[`POST /api/convoys/${CONVOY}/vehicles/v-mtw/verschieben`]: { hinweise: ['Route der Gruppe neu berechnen.'] },
		});
		await tab(page, 'Fahrzeuge').click();
		return aufrufe;
	}
	const zeile = (page: Page) => page.locator('.convoy-vehicle-row', { hasText: 'MTW' });

	for (const weg of ['Knopf', 'Kontextmenü']) {
		test(`per ${weg}`, async ({ page }) => {
			const aufrufe = await mitGruppe(page);
			if (weg === 'Knopf') await zeile(page).getByRole('button', { name: 'MTW in andere Gruppe verschieben' }).click();
			else {
				await zeile(page).click({ button: 'right' });
				await eintrag(page, 'In andere Gruppe verschieben…').click();
			}
			await page.getByRole('dialog', { name: 'In andere Gruppe verschieben' }).getByRole('button', { name: NAME }).click();
			await expect.poll(() => an(aufrufe, '/verschieben')).toEqual([
				{ methode: 'POST', pfad: `/api/convoys/${CONVOY}/vehicles/v-mtw/verschieben`, koerper: { nach: GRUPPE } },
			]);
			await expect(page.getByTestId('gruppen-hinweise')).toContainText('neu berechnen');
		});
	}

	test('ohne Gruppe gibt es nichts zu verschieben', async ({ page }) => {
		// Ein Teilverband ist keine Gruppe: Er entstand nicht durch Teilen.
		await planung(page, { 'GET /api/convoys/': [KONVOI, { ...gruppe([]), geteilt_at: null }] });
		await tab(page, 'Fahrzeuge').click();
		await expect(zeile(page)).toBeVisible();
		await expect(page.getByRole('button', { name: /in andere Gruppe verschieben/ })).toHaveCount(0);
	});
});

test.describe('Aktionsseite', () => {
	const SEITE = {
		tracker_id: 't1', title: 'Weihnachtstrucker 2026', aktiv: true, display_name: 'Konvoi Albanien',
		destination_label: 'Shkodra', color: '#aa3300', gesperrt: null as string | null,
	};
	const mitSeiten = (page: Page, seiten: object[], extra: Record<string, Antwort> = {}) =>
		oeffnen(page, { [`GET /api/convoys/${CONVOY}/teilen/seiten`]: seiten, ...extra });
	const haken = (page: Page, titel = SEITE.title) => dialog(page).getByRole('checkbox', { name: `Auf „${titel}“ zeigen` });

	test('der Admin veröffentlicht mit: Haken bei aktiver Seite gesetzt', async ({ page }) => {
		const aufrufe = await mitSeiten(page, [SEITE, { ...SEITE, tracker_id: 't2', title: 'Sommeraktion', aktiv: false }]);
		await knopf(page).click();
		await expect(haken(page)).toBeChecked();
		await expect(haken(page, 'Sommeraktion')).not.toBeChecked();
		await ausfuellen(page);
		const d = dialog(page);
		await expect(d.getByLabel('Anzeigename')).toHaveValue('Konvoi Albanien');
		// Das neue Ziel ersetzt den Zielnamen des Stamms, solange ihn niemand anfasst.
		await expect(d.getByLabel('Zielname')).toHaveValue('Dresden');
		await d.getByLabel('Anzeigename').fill('Konvoi Sachsen');
		await d.getByRole('button', { name: 'Teilen', exact: true }).click();
		await expect.poll(() => an(aufrufe, '/teilen')).toHaveLength(1);
		expect(an(aufrufe, '/teilen')[0].koerper).toEqual({
			name: NAME, ziel: { lat: 51.05, lon: 13.74 }, vehicle_ids: ['v-mtw'], wegpunkt_ids: ['wp-fulda'],
			aktionsseiten: [{ tracker_id: 't1', display_name: 'Konvoi Sachsen', destination_label: 'Dresden', color: '#aa3300' }],
		});
	});

	test('ohne Haken geht das Feld gar nicht mit', async ({ page }) => {
		const aufrufe = await mitSeiten(page, [SEITE]);
		await knopf(page).click();
		await haken(page).uncheck();
		await ausfuellen(page);
		await dialog(page).getByRole('button', { name: 'Teilen', exact: true }).click();
		await expect.poll(() => an(aufrufe, '/teilen')).toHaveLength(1);
		expect(Object.keys(an(aufrufe, '/teilen')[0].koerper as object).sort()).toEqual(['name', 'vehicle_ids', 'wegpunkt_ids', 'ziel']);
	});

	test('eine gesperrte Seite nennt den Grund und lässt sich nicht wählen', async ({ page }) => {
		await mitSeiten(page, [{ ...SEITE, gesperrt: 'Die Bilanz ist freigegeben.' }]);
		await knopf(page).click();
		await expect(dialog(page)).toContainText('Die Bilanz ist freigegeben.');
		await expect(haken(page)).toBeDisabled();
		await expect(haken(page)).not.toBeChecked();
	});

	test('solange die Aktionsseiten laden, steht da, warum „Teilen" noch gesperrt ist', async ({ page }) => {
		await mitSeiten(page, [SEITE]);
		let los = () => {};
		const halten = new Promise<void>((r) => (los = r));
		await page.route('**/teilen/seiten', async (route) => { await halten; await route.fallback(); });
		await knopf(page).click();
		await ausfuellen(page);
		await expect(dialog(page)).toContainText('Aktionsseiten werden geladen');
		await expect(dialog(page).getByRole('button', { name: 'Teilen' })).toBeDisabled();
		los();
		await expect(haken(page)).toBeChecked();
		await expect(dialog(page)).not.toContainText('Aktionsseiten werden geladen');
		await expect(dialog(page).getByRole('button', { name: 'Teilen' })).toBeEnabled();
	});

	test('der Planer sieht den Hinweis statt des Blocks, und niemand fragt die Seiten ab', async ({ page }) => {
		const gefragt: string[] = [];
		page.on('request', (r) => { if (r.url().includes('/teilen/seiten')) gefragt.push(r.url()); });
		await mitSeiten(page, [SEITE], {
			'GET /api/auth/me': {
				user_id: 'u2', email: 'planer@example.org', is_superadmin: false, org_id: 'o1', org_slug: 'km-plan',
				org_name: 'THW OV Musterstadt', role: 'planer', is_demo: false,
			},
		});
		await knopf(page).click();
		await expect(dialog(page)).toContainText('muss ein Admin die neue Gruppe dort ergänzen');
		await ausfuellen(page);
		await expect(haken(page)).toHaveCount(0);
		expect(gefragt).toEqual([]);
	});
});

test.describe('am Telefon', () => {
	test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });
	test('Dialog passt und lässt sich bedienen', async ({ page }) => {
		const aufrufe = await oeffnen(page);
		await page.getByRole('button', { name: /Menü/ }).first().click();
		await knopf(page).click();
		await ausfuellen(page);
		const teilen = dialog(page).getByRole('button', { name: 'Teilen', exact: true });
		const b = (await teilen.boundingBox())!;
		expect(b.y + b.height).toBeLessThanOrEqual(844);
		expect(b.height).toBeGreaterThanOrEqual(44);
		expect(await dialog(page).evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
		await teilen.click();
		await expect.poll(() => an(aufrufe, '/teilen')).toHaveLength(1);
	});
});
