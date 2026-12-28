import { test, expect, type Page } from '@playwright/test';
import {
	CONVOY, ELW, HLF, KEINE_BAUSTELLE, KONVOI, MTW, eintrag, imVerband, planung, tab, type Antwort, type Aufruf,
} from './kontextmenue-attrappe';

// Eine Gruppe zurück in den Konvoi holen (`ZusammenfuehrenDialog.svelte`). Geprüft wird,
// was beim Server ankommt — er lehnt jedes Feld zu viel ab.

const GRUPPE = 'g1';
const NAME = 'Verlegung Nord – Ost';
const stamm = (teil: object = {}) => ({ ...KONVOI, status: 'active', convoy_vehicles: [imVerband(HLF, 0)], ...teil });
const gruppe = (teil: object = {}) => ({
	...KONVOI, id: GRUPPE, name: NAME, status: 'active', parent_convoy_id: CONVOY, geteilt_at: '2026-12-28T09:00:00Z',
	marschfolge_bekannt: true, waypoints: [], convoy_vehicles: [imVerband(MTW, 0), imVerband(ELW, 1)], ...teil,
});
const ROUTE = {
	distance_m: 120000, duration_s: 7200, fuel_analysis: null,
	geojson: { type: 'LineString', coordinates: [[9.93, 49.79], [11, 50.5], [13.7, 51.05]] },
};
const inEinerStunde = () => new Date(Date.now() + 3_600_000).toISOString();
const HINWEIS = '„MTW“ ist nicht mehr Spitzenführer: Der Konvoi hat schon einen.';

const knopf = (page: Page) => page.getByRole('button', { name: 'Gruppen zusammenführen' });
const dialog = (page: Page) => page.getByRole('dialog', { name: 'Gruppen zusammenführen' });
const ab = (page: Page) => dialog(page).getByRole('button', { name: 'Zusammenführen', exact: true }).click();
const an = (aufrufe: Aufruf[], ende: string) => aufrufe.filter((a) => a.pfad.endsWith(ende));
const wahl = (page: Page) => page.locator('.convoy-selector select');

async function oeffnen(page: Page, extra: Record<string, Antwort> = {}, g = gruppe()) {
	let zurueck = false;
	const danach = () => stamm({ convoy_vehicles: [imVerband(HLF, 0), imVerband(MTW, 1), imVerband(ELW, 2)] });
	const leer = () => gruppe({ status: 'completed', convoy_vehicles: [], zusammengefuehrt_at: new Date().toISOString(), ruecknehmbar_bis: inEinerStunde() });
	const s = () => (zurueck ? danach() : stamm());
	return planung(page, {
		'GET /api/convoys/': () => [s(), zurueck ? leer() : g],
		[`GET /api/convoys/${CONVOY}`]: s,
		[`GET /api/convoys/${GRUPPE}`]: () => (zurueck ? leer() : g),
		[`POST /api/convoys/${GRUPPE}/zusammenfuehren`]: () => { zurueck = true; return { konvoi: danach(), hinweise: [HINWEIS] }; },
		[`POST /api/convoys/${GRUPPE}/zusammenfuehren/rueckgaengig`]: () => { zurueck = false; return { konvoi: stamm(), hinweise: [] }; },
		[`POST /api/convoys/${CONVOY}/calculate-route`]: ROUTE,
		[`POST /api/convoys/${CONVOY}/route/baustellen`]: KEINE_BAUSTELLE,
		'GET /api/geocode/search': { results: [{ lat: 41.31, lon: 19.45, primary: 'Durrës', secondary: 'Albanien' }] },
		...extra,
	});
}

test('holt die Gruppe zurück und rechnet die Route des Konvois', async ({ page }) => {
	const aufrufe = await oeffnen(page);
	await knopf(page).click();
	await expect(dialog(page).getByRole('checkbox', { name: /MTW/ })).toBeChecked();
	await ab(page);
	await expect.poll(() => an(aufrufe, '/zusammenfuehren')).toHaveLength(1);
	expect(an(aufrufe, '/zusammenfuehren')[0]).toEqual({
		methode: 'POST', pfad: `/api/convoys/${GRUPPE}/zusammenfuehren`,
		koerper: { vehicle_ids: ['v-mtw', 'v-elw'], treffpunkt: null, ziel: 'start', marschfolge: 'hinten' },
	});
	await expect.poll(() => an(aufrufe, '/calculate-route').map((a) => a.pfad)).toEqual([`/api/convoys/${CONVOY}/calculate-route`]);
	await expect(dialog(page)).toHaveCount(0);
	await expect(page.getByTestId('gruppen-hinweise')).toContainText('nicht mehr Spitzenführer');
	await expect(wahl(page).locator('option').nth(1)).toHaveText(/Verlegung Nord – Ost \(zusammengeführt\)/);
	await expect(knopf(page)).toHaveCount(0);
});

test('Treffpunkt, eigenes Ziel, alte Marschfolge und nur ein Teil der Fahrzeuge', async ({ page }) => {
	const aufrufe = await oeffnen(page);
	await knopf(page).click();
	const d = dialog(page);
	await d.getByRole('checkbox', { name: /ELW/ }).uncheck();
	await expect(d).toContainText('bleibt mit den übrigen Fahrzeugen bestehen');
	await d.getByPlaceholder('Treffpunkt suchen…').fill('Durrës');
	await d.getByRole('option', { name: /Durrës/ }).click();
	await d.getByRole('radio', { name: 'anderes Ziel' }).check();
	// Ohne gewähltes Ziel geht es nicht weiter.
	await expect(d.getByRole('button', { name: 'Zusammenführen', exact: true })).toBeDisabled();
	await d.getByPlaceholder('Zieladresse suchen…').fill('Durrës');
	await d.getByRole('option', { name: /Durrës/ }).click();
	await d.getByRole('radio', { name: 'wie vor der Teilung' }).check();
	await ab(page);
	await expect.poll(() => an(aufrufe, '/zusammenfuehren')).toHaveLength(1);
	expect(an(aufrufe, '/zusammenfuehren')[0].koerper).toEqual({
		vehicle_ids: ['v-mtw'], treffpunkt: { name: 'Durrës', lat: 41.31, lon: 19.45 },
		ziel: { lat: 41.31, lon: 19.45 }, marschfolge: 'vorher',
	});
});

test('eine Gruppe von vor dem Update kennt die alte Marschfolge nicht', async ({ page }) => {
	await oeffnen(page, {}, gruppe({ marschfolge_bekannt: false }));
	await knopf(page).click();
	await expect(dialog(page).getByRole('radio', { name: 'wie vor der Teilung' })).toBeDisabled();
});

test('auch an der Gruppe und per Kontextmenü', async ({ page }) => {
	await oeffnen(page);
	await wahl(page).selectOption(GRUPPE);
	await expect(knopf(page)).toBeVisible();
	await page.locator('.convoy-selector').click({ button: 'right', position: { x: 4, y: 4 } });
	await eintrag(page, 'Gruppen zusammenführen…').click();
	await expect(dialog(page)).toContainText('Zurück in Verlegung Nord');
	await ab(page);
	await expect(wahl(page)).toHaveValue(CONVOY);
});

test('lehnt der Server ab, bleibt der Dialog mit seinem Grund offen', async ({ page }) => {
	await oeffnen(page);
	await page.route(`**/api/convoys/${GRUPPE}/zusammenfuehren`, (r) =>
		r.fulfill({ status: 409, json: { detail: 'Die Bilanz ist freigegeben.' } }));
	await knopf(page).click();
	await ab(page);
	await expect(dialog(page).getByRole('alert')).toContainText('Bilanz ist freigegeben');
});

test('rückgängig', async ({ page }) => {
	const aufrufe = await oeffnen(page);
	await knopf(page).click();
	await ab(page);
	// Nach der Berechnung steht der Reiter „Route“ offen.
	await expect.poll(() => an(aufrufe, '/calculate-route')).toHaveLength(1);
	page.on('dialog', (d) => d.accept());
	await tab(page, 'Plan').click();
	await page.getByRole('button', { name: `Rückgängig: „${NAME}“` }).click();
	await expect.poll(() => an(aufrufe, '/rueckgaengig').map((a) => a.pfad)).toEqual([`/api/convoys/${GRUPPE}/zusammenfuehren/rueckgaengig`]);
	await expect(knopf(page)).toBeVisible();
	await expect(page.getByRole('button', { name: /^Rückgängig/ })).toHaveCount(0);
});

test('nach einer Stunde kein Rückgängig, und aktivieren lässt sie sich nicht', async ({ page }) => {
	const alt = gruppe({ status: 'completed', convoy_vehicles: [], zusammengefuehrt_at: '2026-01-02T12:00:00Z' });
	await oeffnen(page, {}, alt);
	await wahl(page).selectOption(GRUPPE);
	await expect(page.locator('.plan-kurz')).toContainText('zusammengeführt am 02.01.2026');
	await expect(page.getByRole('button', { name: /^Rückgängig/ })).toHaveCount(0);
	await tab(page, 'Export').click();
	await expect(page.getByRole('button', { name: 'Konvoi wieder aktivieren' })).toHaveCount(0);
});

test('auch ein Teil lässt sich eine Stunde lang zurücknehmen', async ({ page }) => {
	await oeffnen(page, {}, gruppe({ convoy_vehicles: [imVerband(MTW, 0)], ruecknehmbar_bis: inEinerStunde() }));
	await expect(page.getByRole('button', { name: `Rückgängig: „${NAME}“` })).toBeVisible();
	await expect(knopf(page)).toBeVisible();
});

test.describe('ein Fahrzeug der Gruppe in den Konvoi verschieben', () => {
	async function bisDialog(page: Page) {
		const aufrufe = await oeffnen(page, { [`POST /api/convoys/${GRUPPE}/vehicles/v-mtw/verschieben`]: { hinweise: [] } });
		await wahl(page).selectOption(GRUPPE);
		await tab(page, 'Fahrzeuge').click();
		await page.getByRole('button', { name: 'MTW in andere Gruppe verschieben' }).click();
		await page.getByRole('dialog', { name: 'In andere Gruppe verschieben' }).getByRole('button', { name: KONVOI.name, exact: true }).click();
		await expect(dialog(page)).toContainText('Kommt „MTW“ von der Fahrt');
		await expect(dialog(page).getByRole('checkbox', { name: /ELW/ })).not.toBeChecked();
		expect(an(aufrufe, '/verschieben')).toEqual([]);
		return aufrufe;
	}

	test('fragt nach und führt zusammen', async ({ page }) => {
		const aufrufe = await bisDialog(page);
		await ab(page);
		await expect.poll(() => an(aufrufe, '/zusammenfuehren').map((a) => (a.koerper as { vehicle_ids: string[] }).vehicle_ids)).toEqual([['v-mtw']]);
		expect(an(aufrufe, '/verschieben')).toEqual([]);
	});

	test('oder verschiebt nur', async ({ page }) => {
		const aufrufe = await bisDialog(page);
		await dialog(page).getByRole('button', { name: 'Nur verschieben' }).click();
		await expect.poll(() => an(aufrufe, '/verschieben').map((a) => a.koerper)).toEqual([{ nach: CONVOY }]);
		expect(an(aufrufe, '/zusammenfuehren')).toEqual([]);
		await expect(dialog(page)).toHaveCount(0);
	});
});
