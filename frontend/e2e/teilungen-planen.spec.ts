import { test, expect, type Page } from '@playwright/test';
import {
	CONVOY, ELW, HLF, KEINE_BAUSTELLE, KONVOI, MTW, eintrag, imVerband, planung, tab, type Antwort, type Aufruf,
} from './kontextmenue-attrappe';

// Teilungen vor der Abfahrt planen (`TeilungDialog.svelte`) und am Punkt bestätigen
// (`TeilungHinweis.svelte`). Geprüft wird, was beim Server ankommt, und was der Planer sieht.

const GRUPPE = 'g1';
const PLAN = 't1';
const wp = (id: string, name: string, order_index: number, teil: object = {}) => ({
	id, name, type: 'waypoint', lat: 50 + order_index / 10, lon: 10, planned_arrival: `2026-12-28T1${order_index}:00:00`,
	planned_departure: `2026-12-28T1${order_index}:20:00`, hold_duration_min: 20, halt_purpose: null, notes: null, order_index, ...teil,
});
const WEGE = [wp('w0', 'WP Erfurt', 0), wp('w1', 'Hafen Durrës', 1), wp('w2', 'Grenze', 2, { wartezeit_min: 80 })];
const stamm = (teil: object = {}) => ({
	...KONVOI, waypoints: WEGE, convoy_vehicles: [imVerband(HLF, 0), imVerband(MTW, 1), imVerband(ELW, 2)], ...teil,
});
const gruppe = (teil: object = {}) => ({
	...KONVOI, id: GRUPPE, name: 'Ost', parent_convoy_id: CONVOY, geteilt_at: null, teilung_geplant: true,
	convoy_vehicles: [], waypoints: [wp('z1', 'Schule Pogradec', 0)], ...teil,
});
const teilung = (teil: object = {}) => ({
	id: PLAN, stamm_id: CONVOY, gruppe_id: GRUPPE, name: 'Ost', wegpunkt_id: 'w1', treffpunkt_id: 'w2',
	ziel: { name: 'Schule Pogradec', lat: 40.9, lon: 20.6 }, fahrzeuge: ['v-mtw'],
	abfahrt: '2026-12-28T11:20:00', ankunft: '2026-12-28T13:20:00', warten: [{ name: KONVOI.name, minuten: 80 }],
	hinweise: [], route_veraltet: false, teilung_erreicht_at: null, geteilt_at: null, treffpunkt_erreicht_at: null,
	zusammengefuehrt_at: null, ...teil,
});
const ROUTE = {
	distance_m: 120000, duration_s: 7200, fuel_analysis: null,
	geojson: { type: 'LineString', coordinates: [[9.93, 49.79], [11, 50.5], [13.7, 51.05]] },
};
const an = (aufrufe: Aufruf[], methode: string, ende: string) =>
	aufrufe.filter((a) => a.methode === methode && a.pfad.endsWith(ende));
const dialog = (page: Page) => page.getByRole('dialog', { name: 'Teilung planen' });

async function oeffnen(page: Page, { geplant = false, extra = {} }: { geplant?: boolean; extra?: Record<string, Antwort> } = {}) {
	let da = geplant;
	const aufrufe = await planung(page, {
		'GET /api/convoys/': () => (da ? [stamm(), gruppe()] : [stamm()]),
		[`GET /api/convoys/${CONVOY}`]: () => stamm(),
		[`GET /api/convoys/${GRUPPE}`]: () => gruppe(),
		[`GET /api/convoys/${CONVOY}/teilungen`]: () => (da ? [teilung({ route_veraltet: !geplant })] : []),
		[`GET /api/convoys/${GRUPPE}/teilungen`]: () => [teilung()],
		[`GET /api/convoys/${GRUPPE}/route`]: ROUTE,
		'GET /api/convoys/teilungen/erreicht': [],
		[`POST /api/convoys/${CONVOY}/teilungen`]: () => { da = true; return [teilung({ route_veraltet: true })]; },
		[`PUT /api/convoys/${CONVOY}/teilungen/${PLAN}`]: () => [teilung()],
		[`DELETE /api/convoys/${CONVOY}/teilungen/${PLAN}`]: () => { da = false; return []; },
		[`POST /api/convoys/${CONVOY}/calculate-route`]: ROUTE,
		[`POST /api/convoys/${GRUPPE}/calculate-route`]: ROUTE,
		[`POST /api/convoys/${CONVOY}/route/baustellen`]: KEINE_BAUSTELLE,
		'GET /api/geocode/search': { results: [{ lat: 40.9, lon: 20.6, primary: 'Pogradec', secondary: 'Albanien' }] },
		...extra,
	});
	return aufrufe;
}

test('plant eine Teilung und rechnet Konvoi und Gruppe', async ({ page }) => {
	const aufrufe = await oeffnen(page);
	await tab(page, 'Wegpunkte').click();
	await page.getByRole('button', { name: 'An Hafen Durrës teilen' }).click();
	const d = dialog(page);
	await d.getByLabel('Name der Gruppe').fill('Ost');
	await d.getByRole('checkbox', { name: /MTW/ }).check();
	await d.getByPlaceholder('Zieladresse suchen…').fill('Pogradec');
	await d.getByRole('option', { name: /Pogradec/ }).click();
	// Nur, was danach kommt: Ein Treffpunkt vor der Teilung ergäbe keinen Sinn.
	await expect(d.getByLabel('Treffpunkt').locator('option')).toHaveText([/keiner/, 'Grenze', /anderer Ort/]);
	await d.getByLabel('Treffpunkt').selectOption('w2');
	await d.getByRole('button', { name: 'Speichern' }).click();
	await expect.poll(() => an(aufrufe, 'POST', '/teilungen')).toHaveLength(1);
	expect(an(aufrufe, 'POST', '/teilungen')[0].koerper).toEqual({
		name: 'Ost', wegpunkt_id: 'w1', fahrzeuge: ['v-mtw'], ziel: { name: 'Pogradec', lat: 40.9, lon: 20.6 }, treffpunkt: 'w2',
	});
	// Erst der Konvoi, dann die Gruppe: Ihr Start hängt an seiner Zeit.
	await expect.poll(() => an(aufrufe, 'POST', '/calculate-route').map((a) => a.pfad)).toEqual([
		`/api/convoys/${CONVOY}/calculate-route`, `/api/convoys/${GRUPPE}/calculate-route`,
	]);
	await expect(page.getByTestId('teilung')).toContainText('Ost');
});

test('neuer Treffpunkt, und nicht alle Fahrzeuge dürfen gehen', async ({ page }) => {
	const aufrufe = await oeffnen(page);
	await tab(page, 'Wegpunkte').click();
	await page.locator('.wp-item', { hasText: 'Hafen Durrës' }).click({ button: 'right' });
	await eintrag(page, 'Hier teilen…').click();
	const d = dialog(page);
	await d.getByLabel('Name der Gruppe').fill('Ost');
	await d.getByPlaceholder('Zieladresse suchen…').fill('Pogradec');
	await d.getByRole('option', { name: /Pogradec/ }).click();
	for (const f of [/HLF/, /MTW/, /ELW/]) await d.getByRole('checkbox', { name: f }).check();
	await expect(d).toContainText('Mindestens ein Fahrzeug muss bleiben');
	await expect(d.getByRole('button', { name: 'Speichern' })).toBeDisabled();
	await d.getByRole('checkbox', { name: /HLF/ }).uncheck();
	await d.getByLabel('Treffpunkt').selectOption('neu');
	await expect(d.getByRole('button', { name: 'Speichern' })).toBeDisabled();
	await d.getByPlaceholder('Treffpunkt suchen…').fill('Pogradec');
	await d.getByRole('option', { name: /Pogradec/ }).click();
	await d.getByRole('button', { name: 'Speichern' }).click();
	await expect.poll(() => an(aufrufe, 'POST', '/teilungen').map((a) => (a.koerper as { treffpunkt: unknown }).treffpunkt))
		.toEqual([{ name: 'Pogradec', lat: 40.9, lon: 20.6 }]);
});

test('lehnt der Server ab, bleibt der Dialog mit seinem Grund offen', async ({ page }) => {
	await oeffnen(page, { geplant: true });
	await page.route(`**/api/convoys/${CONVOY}/teilungen/${PLAN}`, (r) =>
		r.fulfill({ status: 409, json: { detail: 'Ein Fahrzeug wäre gleichzeitig in „Ost“ und „West“.' } }));
	await tab(page, 'Wegpunkte').click();
	await page.getByTestId('teilung').getByRole('button', { name: 'Ändern' }).click();
	await expect(dialog(page).getByLabel('Name der Gruppe')).toHaveValue('Ost');
	await expect(dialog(page).getByRole('checkbox', { name: /MTW/ })).toBeChecked();
	await expect(dialog(page).getByLabel('Treffpunkt')).toHaveValue('w2');
	await dialog(page).getByRole('button', { name: 'Speichern' }).click();
	await expect(dialog(page).getByRole('alert')).toContainText('gleichzeitig');
});

test('Liste, Zeitplan, Marschfolge und Karte zeigen die Teilung', async ({ page }) => {
	const aufrufe = await oeffnen(page, { geplant: true });
	await tab(page, 'Wegpunkte').click();
	const ab = page.locator('.wp-item', { hasText: 'Hafen Durrës' }).getByTestId('teilung');
	await expect(ab).toContainText('→ Schule Pogradec');
	await expect(ab).toContainText('MTW');
	await expect(ab.locator('li')).toContainText('Schule Pogradec');
	const treff = page.locator('.wp-item', { hasText: 'Grenze' });
	await expect(treff.getByTestId('treffpunkt')).toContainText(`„${KONVOI.name}“ wartet 1 h 20`);
	await expect(treff).toContainText('wartet 1 h 20');
	await expect(page.locator('[data-gruppen-linien]')).toHaveAttribute('data-gruppen-linien', '1');
	await tab(page, 'Zeitplan').click();
	await expect(page.locator('.schedule-table')).toContainText('⑂ Ost');
	await tab(page, 'Fahrzeuge').click();
	await expect(page.locator('.convoy-vehicle-row', { hasText: 'MTW' })).toContainText('⑂ Ost');
	await expect(page.locator('.convoy-vehicle-row', { hasText: 'HLF' })).not.toContainText('⑂');
	await tab(page, 'Wegpunkte').click();
	page.on('dialog', (d) => d.accept());
	await ab.getByRole('button', { name: 'Teilung entfernen' }).click();
	await expect.poll(() => an(aufrufe, 'DELETE', `/teilungen/${PLAN}`)).toHaveLength(1);
	await expect(page.getByTestId('teilung')).toHaveCount(0);
});

test('Die geplante Gruppe selbst: kein Teilen, kein Aktivieren, Weg zum Konvoi', async ({ page }) => {
	await oeffnen(page, { geplant: true });
	const wahl = page.locator('.convoy-selector select');
	await expect(wahl.locator('option').nth(1)).toHaveText(/Ost \(geplant\)/);
	await wahl.selectOption(GRUPPE);
	await expect(page.getByTestId('geplante-gruppe')).toBeVisible();
	await expect(page.locator('.plan-kurz')).toContainText('Geplante Gruppe');
	await tab(page, 'Wegpunkte').click();
	await expect(page.getByRole('button', { name: /^An .* teilen$/ })).toHaveCount(0);
	await tab(page, 'Export').click();
	await expect(page.getByRole('button', { name: /aktivieren/i })).toHaveCount(0);
	await tab(page, 'Plan').click();
	await page.getByRole('button', { name: 'Zum Konvoi' }).click();
	await expect(wahl).toHaveValue(CONVOY);
});

test('Einstellungen der geplanten Gruppe gehen ohne ihre abgeleitete Abfahrt hinaus', async ({ page }) => {
	const aufrufe = await oeffnen(page, { geplant: true, extra: {
		[`GET /api/convoys/${GRUPPE}`]: gruppe({ start_time: '2026-12-28T10:23:47' }),
		[`PUT /api/convoys/${GRUPPE}`]: gruppe(),
	} });
	await page.locator('.convoy-selector select').selectOption(GRUPPE);
	await page.getByRole('button', { name: '✎ Bearbeiten' }).click();
	await expect(page.getByText('Startzeit (optional)')).toHaveCount(0);
	await page.getByRole('button', { name: 'Speichern', exact: true }).click();
	await expect.poll(() => an(aufrufe, 'PUT', GRUPPE)).toHaveLength(1);
	expect(an(aufrufe, 'PUT', GRUPPE)[0].koerper).not.toHaveProperty('start_time');
});

const punkt = (art: string) => ({
	id: PLAN, art, stamm_id: CONVOY, stamm: KONVOI.name, gruppe_id: GRUPPE, gruppe: 'Ost', ort: 'Hafen Durrës', seit: '2026-12-28T10:00:00Z',
});

test('am Teilungspunkt: bestätigen, mit anderen Fahrzeugen als geplant', async ({ page }) => {
	const fertig = gruppe({ geteilt_at: '2026-12-28T11:00:00Z', teilung_geplant: false, status: 'active', convoy_vehicles: [imVerband(ELW, 0)] });
	const aufrufe = await oeffnen(page, { geplant: true, extra: {
		'GET /api/convoys/teilungen/erreicht': [punkt('teilung')],
		[`GET /api/convoys/${CONVOY}/teilen/seiten`]: [],
		[`POST /api/convoys/${CONVOY}/teilungen/${PLAN}/teilen`]: { konvoi: fertig, hinweise: ['„Verlegung Nord“ hat keinen Spitzenführer mehr.'] },
	} });
	await page.getByTestId('teilung-hinweis').getByRole('button', { name: 'Teilen' }).click();
	const d = page.getByRole('dialog', { name: 'Konvoi teilen' });
	await expect(d).toContainText('fährt ab jetzt eigenständig nach Schule Pogradec');
	await expect(d.getByLabel('Name der neuen Gruppe')).toHaveCount(0);
	await d.getByRole('checkbox', { name: /MTW/ }).uncheck();
	await d.getByRole('checkbox', { name: /ELW/ }).check();
	await d.getByRole('button', { name: 'Teilen', exact: true }).click();
	await expect.poll(() => an(aufrufe, 'POST', `/teilungen/${PLAN}/teilen`).map((a) => a.koerper)).toEqual([{ vehicle_ids: ['v-elw'] }]);
	await expect(page.getByTestId('gruppen-hinweise')).toContainText('Spitzenführer');
	await expect(page.getByTestId('teilung-hinweis')).toHaveCount(0);
	// Die Strecke setzt der Server zusammen: Am Punkt wird nicht geroutet.
	expect(an(aufrufe, 'POST', '/calculate-route')).toEqual([]);
});

test('„Später“ gilt auch nach dem Neuladen', async ({ page }) => {
	await oeffnen(page, { geplant: true, extra: { 'GET /api/convoys/teilungen/erreicht': [punkt('teilung')] } });
	await page.getByTestId('teilung-hinweis').getByRole('button', { name: 'Später' }).click();
	await expect(page.getByTestId('teilung-hinweis')).toHaveCount(0);
	const antwort = page.waitForResponse('**/api/convoys/teilungen/erreicht');
	await page.reload();
	await antwort;
	await expect(page.getByTestId('teilung-hinweis')).toHaveCount(0);
	await page.evaluate(() => { for (const k of Object.keys(localStorage)) if (k.startsWith('convoyplan-teilung')) localStorage.setItem(k, '1'); });
	await page.reload();
	await expect(page.getByTestId('teilung-hinweis')).toBeVisible();
});

test('am Treffpunkt: das Ziel des Konvois bleibt vorausgewählt', async ({ page }) => {
	const unterwegs = gruppe({ geteilt_at: '2026-12-28T11:00:00Z', teilung_geplant: false, status: 'active', convoy_vehicles: [imVerband(MTW, 0)] });
	const aufrufe = await oeffnen(page, { geplant: true, extra: {
		'GET /api/convoys/teilungen/erreicht': [punkt('treffpunkt')],
		[`GET /api/convoys/${GRUPPE}`]: unterwegs,
		[`POST /api/convoys/${GRUPPE}/zusammenfuehren`]: { konvoi: stamm(), hinweise: [] },
	} });
	await page.getByTestId('teilung-hinweis').getByRole('button', { name: 'Zusammenführen' }).click();
	await page.getByRole('dialog', { name: 'Gruppen zusammenführen' }).getByRole('button', { name: 'Zusammenführen', exact: true }).click();
	await expect.poll(() => an(aufrufe, 'POST', '/zusammenfuehren').map((a) => a.koerper)).toEqual([
		{ vehicle_ids: ['v-mtw'], treffpunkt: null, ziel: null, marschfolge: 'hinten' },
	]);
});

test('von selbst geteilt: der Hinweis sagt es und nimmt es zurück', async ({ page }) => {
	const aufrufe = await oeffnen(page, { geplant: true, extra: {
		'GET /api/convoys/teilungen/erreicht': [punkt('geteilt')],
		[`POST /api/convoys/${CONVOY}/teilungen/${PLAN}/rueckgaengig`]: { konvoi: stamm(), hinweise: ['Fahrer-Links gesperrt.'] },
	} });
	const hinweis = page.getByTestId('teilung-hinweis');
	await expect(hinweis).toContainText('Automatisch geteilt');
	await hinweis.getByRole('button', { name: 'Rückgängig' }).click();
	await expect.poll(() => an(aufrufe, 'POST', '/rueckgaengig').map((a) => a.pfad)).toEqual([`/api/convoys/${CONVOY}/teilungen/${PLAN}/rueckgaengig`]);
	await expect(hinweis).toHaveCount(0);
	await expect(page.getByTestId('gruppen-hinweise')).toContainText('Fahrer-Links');
});

test('von selbst zusammengeführt: OK blendet es aus, Rückgängig nimmt das Zusammenführen zurück', async ({ page }) => {
	// Die letzte Gruppe ist abgeschlossen: Der Hinweis muss trotzdem erscheinen.
	const zurueck = gruppe({
		status: 'completed', teilung_geplant: false, geteilt_at: '2026-12-28T09:00:00Z',
		ruecknehmbar_bis: new Date(Date.now() + 1_800_000).toISOString(),
	});
	const aufrufe = await oeffnen(page, { geplant: true, extra: {
		'GET /api/convoys/': [stamm(), zurueck],
		'GET /api/convoys/teilungen/erreicht': [punkt('zusammengefuehrt'), { ...punkt('zusammengefuehrt'), id: 't2', gruppe_id: 'g2', gruppe: 'West' }],
		'POST /api/convoys/g2/zusammenfuehren/rueckgaengig': { konvoi: stamm(), hinweise: [] },
	} });
	const hinweis = (name: string) => page.getByTestId('teilung-hinweis').filter({ hasText: `„${name}“ ist seit` });
	await hinweis('Ost').getByRole('button', { name: 'OK' }).click();
	await expect(hinweis('Ost')).toHaveCount(0);
	await hinweis('West').getByRole('button', { name: 'Rückgängig' }).click();
	await expect.poll(() => an(aufrufe, 'POST', '/rueckgaengig').map((a) => a.pfad)).toEqual(['/api/convoys/g2/zusammenfuehren/rueckgaengig']);
});

test('Schalter für die Automatik und Rückgängig stehen auch in der Wegpunktliste', async ({ page }) => {
	page.on('dialog', (d) => d.accept());
	const aufrufe = await oeffnen(page, { geplant: true, extra: {
		[`GET /api/convoys/${CONVOY}/teilungen`]: [teilung({
			geteilt_at: '2026-12-28T11:00:00Z', ruecknehmbar_bis: new Date(Date.now() + 1_800_000).toISOString(),
		})],
		[`PUT /api/convoys/${CONVOY}`]: (r: { postDataJSON: () => object }) => stamm(r.postDataJSON()),
		[`POST /api/convoys/${CONVOY}/teilungen/${PLAN}/rueckgaengig`]: { konvoi: stamm(), hinweise: [] },
	} });
	await tab(page, 'Wegpunkte').click();
	const schalter = page.getByRole('checkbox', { name: 'Automatisch teilen und zusammenführen' });
	await schalter.check();
	await expect.poll(() => an(aufrufe, 'PUT', CONVOY).map((a) => a.koerper)).toEqual([{ auto_teilen: true }]);
	await expect(schalter).toBeChecked();
	await page.getByTestId('teilung').getByRole('button', { name: 'Rückgängig' }).click();
	await expect.poll(() => an(aufrufe, 'POST', '/rueckgaengig')).toHaveLength(1);
});

test('teilt es sich im Hintergrund, bleibt der halb getippte Marschbefehl stehen', async ({ page }) => {
	await page.clock.install();
	let geschehen = false;
	let geladen = 0;
	await oeffnen(page, { geplant: true, extra: {
		[`GET /api/convoys/${CONVOY}`]: () => { geladen++; return stamm(); },
		'GET /api/convoys/teilungen/erreicht': () => (geschehen ? [punkt('geteilt')] : []),
	} });
	await tab(page, 'Export').click();
	await page.getByRole('button', { name: '📋 Marschbefehl' }).click();
	const feld = page.locator('.befehl-backdrop textarea').first();
	await feld.fill('Hochwasser an der Save');
	const vorher = geladen;
	geschehen = true;
	await page.clock.runFor(60_000);
	await expect(page.getByTestId('teilung-hinweis')).toContainText('Automatisch geteilt');
	await expect.poll(() => geladen).toBeGreaterThan(vorher);
	await expect(feld).toHaveValue('Hochwasser an der Save');
});

test('ohne Gruppen fragt niemand nach Teilungen', async ({ page }) => {
	const aufrufe = await oeffnen(page);
	await tab(page, 'Wegpunkte').click();
	await expect(page.locator('.wp-item')).toHaveCount(3);
	expect(aufrufe.filter((a) => a.pfad.includes('teilungen'))).toEqual([]);
});
