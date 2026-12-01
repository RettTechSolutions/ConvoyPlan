import { test, expect, type Page } from '@playwright/test';
import { GRUNDLAGE, ORG, SLUG, mockApi, tab, type Aufruf } from './kontextmenue-attrappe';
import { suchen, normalisieren } from '../src/lib/geo/gebietssuche';

// Die Eingabemaske einer Leitstelle (`LeitstelleDialog`, `LeitstelleAreaPicker`),
// gleich für Superadmin und Org-Admin. Die Zusagen:
//
// - **Nichts geht versehentlich verloren.** Ein Klick neben den Dialog schließt
//   ihn nicht; Escape und ✕ fragen, sobald etwas eingetragen ist.
// - **Gebiete findet man über die Suche** und sieht die Auswahl als Liste, nicht
//   nur als Zähler. Beim Bearbeiten steht die gespeicherte Auswahl wieder da —
//   wer einen Kreis ergänzt, schickt alle mit.
// - **Leere Rufgruppenzeilen landen nicht auf dem Server**, eine Bezeichnung ohne
//   Kanal hält das Speichern auf.
// - **Ein Fehler beim Speichern steht im Dialog**, nicht dahinter.
// - **Ein Gebiet lässt sich entfernen**, aber nur ausdrücklich: vorgemerkt mit
//   Hinweis und Rückgängig, entfernt erst beim Speichern (`DELETE …/boundary`).

const EIGEN_ID = 'ls-eigen';

function leitstelle(felder: Record<string, unknown> = {}) {
	return {
		id: EIGEN_ID, name: 'ILS Oberland', anrufgruppe: '468', zusatz_kanaele: [],
		has_geometry: true, district_codes: ['DE-09190'],
		org_id: ORG, org_name: null, status: 'local',
		proposed_by_org_id: null, proposed_by_org_name: null, review_note: null,
		basis_id: null, basis_name: null, basis_geaendert: false, aenderungen: null,
		...felder,
	};
}

const QUADRAT = { type: 'Polygon', coordinates: [[[11, 47.6], [11.3, 47.6], [11.3, 47.9], [11, 47.9], [11, 47.6]]] };

async function org(page: Page, extra: Record<string, unknown> = {}): Promise<Aufruf[]> {
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		[`GET /api/organizations/${ORG}/members`]: [],
		'GET /api/org/leitstellen/': [leitstelle()],
		'GET /api/org/leitstellen/geojson': { type: 'FeatureCollection', features: [] },
		[`GET /api/org/leitstellen/${EIGEN_ID}`]: { ...leitstelle(), geometry_geojson: QUADRAT },
		'POST /api/org/leitstellen/': leitstelle({ id: 'ls-neu' }),
		[`PUT /api/org/leitstellen/${EIGEN_ID}`]: leitstelle(),
		...extra,
	});
	await page.goto(`/o/${SLUG}/admin`, { waitUntil: 'domcontentloaded' });
	await tab(page, 'Leitstellen').click();
	return aufrufe;
}

const dialog = (page: Page) => page.getByRole('dialog');
const schreibend = (a: Aufruf[]) => a.filter((x) => x.methode !== 'GET' && x.pfad.startsWith('/api/org/leitstellen'));

test('ein Klick neben den Dialog verwirft nichts, Escape fragt nach', async ({ page }) => {
	await org(page);
	await page.getByRole('button', { name: '+ Neu' }).click();
	await dialog(page).getByLabel('Name').fill('ILS Zugspitze');

	await page.mouse.click(5, 5);
	await expect(dialog(page)).toBeVisible();

	let gefragt = '';
	page.once('dialog', (d) => { gefragt = d.message(); void d.dismiss(); });
	await page.keyboard.press('Escape');
	await expect.poll(() => gefragt).toBe('Änderungen verwerfen?');
	await expect(dialog(page)).toBeVisible();
	await expect(dialog(page).getByLabel('Name')).toHaveValue('ILS Zugspitze');
});

test('ohne Eingabe schließt Escape sofort', async ({ page }) => {
	await org(page);
	await page.getByRole('button', { name: '+ Neu' }).click();
	await expect(dialog(page)).toBeVisible();
	page.once('dialog', () => { throw new Error('keine Rückfrage erwartet'); });
	await page.keyboard.press('Escape');
	await expect(dialog(page)).toBeHidden();
});

test('Gebiet über die Suche wählen, als Liste sehen und wieder entfernen', async ({ page }) => {
	const aufrufe = await org(page);
	await page.getByRole('button', { name: '+ Neu' }).click();
	const d = dialog(page);
	await d.getByLabel('Name').fill('ILS Zugspitze');
	await d.getByLabel('Anrufgruppe').fill('470');

	const suche = d.getByLabel('Gebiet suchen');
	await expect(suche).toBeEnabled();
	await suche.fill('garmisch');
	await expect(d.getByRole('listbox', { name: 'Gefundene Gebiete' }).getByRole('option').first()).toContainText('Landkreis Garmisch-Partenkirchen');
	// Enter übernimmt den Treffer und schickt das Formular nicht ab.
	await suche.press('Enter');
	await expect(suche).toHaveValue('');
	expect(schreibend(aufrufe)).toEqual([]);

	await suche.fill('Bad Tölz');
	await d.getByRole('listbox', { name: 'Gefundene Gebiete' }).getByRole('option', { name: /Bad Tölz-Wolfratshausen/ }).click();

	const auswahl = d.getByLabel('Gewählte Gebiete');
	await expect(auswahl).toContainText('Landkreis Garmisch-Partenkirchen');
	await expect(auswahl).toContainText('Landkreis Bad Tölz-Wolfratshausen');
	await auswahl.getByRole('button', { name: 'Landkreis Bad Tölz-Wolfratshausen entfernen' }).click();
	await expect(auswahl).not.toContainText('Bad Tölz');

	await d.getByRole('button', { name: 'Speichern', exact: true }).click();
	await expect(d).toBeHidden();
	const post = schreibend(aufrufe).find((a) => a.methode === 'POST' && a.pfad === '/api/org/leitstellen/');
	expect(post?.koerper).toMatchObject({ name: 'ILS Zugspitze', anrufgruppe: '470', district_codes: ['DE-09180'] });
});

test('beim Bearbeiten steht die gespeicherte Auswahl wieder da', async ({ page }) => {
	const aufrufe = await org(page);
	await page.locator('tr', { hasText: 'ILS Oberland' }).last().getByRole('button', { name: '✎' }).click();
	const d = dialog(page);
	const auswahl = d.getByLabel('Gewählte Gebiete');
	await expect(auswahl).toContainText('Landkreis Weilheim-Schongau');

	await d.getByLabel('Gebiet suchen').fill('garmisch');
	await d.getByLabel('Gebiet suchen').press('Enter');
	await d.getByRole('button', { name: 'Speichern', exact: true }).click();
	await expect(d).toBeHidden();

	const put = schreibend(aufrufe).find((a) => a.methode === 'PUT');
	expect(put?.koerper).toMatchObject({ district_codes: ['DE-09190', 'DE-09180'] });
});

test('ohne Änderung am Gebiet bleibt es unangetastet', async ({ page }) => {
	const aufrufe = await org(page);
	await page.locator('tr', { hasText: 'ILS Oberland' }).last().getByRole('button', { name: '✎' }).click();
	const d = dialog(page);
	await d.getByLabel('Anrufgruppe').fill('469');
	await d.getByRole('button', { name: 'Speichern', exact: true }).click();
	await expect(d).toBeHidden();
	const put = schreibend(aufrufe).find((a) => a.methode === 'PUT');
	expect(put?.koerper).not.toHaveProperty('district_codes');
	// Und keine neue Grenze hochgeladen.
	expect(schreibend(aufrufe).some((a) => a.pfad.endsWith('/boundary'))).toBe(false);
});

test('Rufgruppen: Enter legt die nächste an, leere Zeilen gehen nicht mit, Lücken halten auf', async ({ page }) => {
	const aufrufe = await org(page);
	await page.getByRole('button', { name: '+ Neu' }).click();
	const d = dialog(page);
	await d.getByLabel('Name').fill('ILS Zugspitze');
	await d.getByLabel('Anrufgruppe').fill('470');

	await d.getByRole('button', { name: '+ Eigene Rufgruppe' }).click();
	await expect(d.getByLabel('Bezeichnung 1')).toBeFocused();
	await page.keyboard.type('Betrieb');
	await page.keyboard.press('Tab');
	await page.keyboard.type('471');
	await page.keyboard.press('Enter');
	await expect(d.getByLabel('Bezeichnung 2')).toBeFocused();

	// Bezeichnung ohne Kanal: Speichern gesperrt, mit Hinweis.
	await page.keyboard.type('Konvoi');
	const speichern = d.getByRole('button', { name: 'Speichern', exact: true });
	await expect(speichern).toBeDisabled();
	await expect(d.getByText('Bei einer Rufgruppe fehlt der Kanal.')).toBeVisible();

	// Zeile geleert: zählt nicht mehr.
	await d.getByLabel('Bezeichnung 2').fill('');
	await expect(speichern).toBeEnabled();
	await speichern.click();
	await expect(d).toBeHidden();

	const post = schreibend(aufrufe).find((a) => a.methode === 'POST');
	expect((post?.koerper as { zusatz_kanaele: unknown[] }).zusatz_kanaele).toEqual([{ name: 'Betrieb', kanal: '471' }]);
});

test('Standard-Rufgruppen per Schnellwahl: Zeile mit Bezeichnung, Fokus im Kanal, kein zweites Mal', async ({ page }) => {
	const aufrufe = await org(page);
	await page.getByRole('button', { name: '+ Neu' }).click();
	const d = dialog(page);
	await d.getByLabel('Name').fill('ILS Zugspitze');
	await d.getByLabel('Anrufgruppe').fill('470');

	const wahl = d.getByLabel('Standard-Rufgruppe hinzufügen');
	await wahl.selectOption('Feuerwehr');
	await expect(d.getByLabel('Bezeichnung 1')).toHaveValue('Feuerwehr');
	await expect(d.getByLabel('Rufgruppe 1', { exact: true })).toBeFocused();
	await page.keyboard.type('471');
	// Die Auswahl springt zurück, Feuerwehr ist vergeben.
	await expect(wahl).toHaveValue('');
	await expect(wahl.locator('option', { hasText: 'Feuerwehr' })).toBeDisabled();

	await wahl.selectOption('Rettungsdienst');
	await page.keyboard.type('472');
	await d.getByRole('button', { name: 'Speichern', exact: true }).click();
	await expect(d).toBeHidden();
	const post = schreibend(aufrufe).find((a) => a.methode === 'POST');
	expect((post?.koerper as { zusatz_kanaele: unknown[] }).zusatz_kanaele).toEqual([
		{ name: 'Feuerwehr', kanal: '471' },
		{ name: 'Rettungsdienst', kanal: '472' },
	]);
});

test('ein Fehler beim Speichern steht im Dialog, die Eingabe bleibt', async ({ page }) => {
	await org(page);
	await page.route('**/api/org/leitstellen/', (route) =>
		route.request().method() === 'POST'
			? route.fulfill({ status: 422, json: { detail: 'Anrufgruppe zu lang' } })
			: route.fallback(),
	);
	await page.getByRole('button', { name: '+ Neu' }).click();
	const d = dialog(page);
	await d.getByLabel('Name').fill('ILS Zugspitze');
	await d.getByLabel('Anrufgruppe').fill('470');
	await d.getByRole('button', { name: 'Speichern', exact: true }).click();
	await expect(d.getByRole('alert')).toContainText('Anrufgruppe zu lang');
	await expect(d.getByLabel('Name')).toHaveValue('ILS Zugspitze');
});

const oeffneEigene = (page: Page) =>
	page.locator('tr', { hasText: 'ILS Oberland' }).last().getByRole('button', { name: '✎' }).click();

test('„Gebiet entfernen" wird vorgemerkt und beim Speichern entfernt', async ({ page }) => {
	const aufrufe = await org(page);
	await oeffneEigene(page);
	const d = dialog(page);
	await expect(d.getByLabel('Gewählte Gebiete')).toContainText('Weilheim-Schongau');

	await d.getByRole('button', { name: 'Gebiet entfernen' }).click();
	await expect(d.getByRole('status')).toContainText('wird beim Speichern entfernt');
	await expect(d.getByLabel('Gewählte Gebiete')).toHaveCount(0);
	// Noch nichts geschehen.
	expect(schreibend(aufrufe)).toEqual([]);

	await d.getByRole('button', { name: 'Speichern', exact: true }).click();
	await expect(d).toBeHidden();
	const wege = schreibend(aufrufe).map((a) => `${a.methode} ${a.pfad}`);
	expect(wege).toEqual([`PUT /api/org/leitstellen/${EIGEN_ID}`, `DELETE /api/org/leitstellen/${EIGEN_ID}/boundary`]);
	expect(schreibend(aufrufe)[0].koerper).not.toHaveProperty('district_codes');
});

test('Rückgängig stellt das Gebiet wieder her und entfernt nichts', async ({ page }) => {
	const aufrufe = await org(page);
	await oeffneEigene(page);
	const d = dialog(page);
	await d.getByRole('button', { name: 'Gebiet entfernen' }).click();
	await d.getByRole('button', { name: 'Rückgängig' }).click();
	await expect(d.getByRole('status')).toHaveCount(0);
	await expect(d.getByLabel('Gewählte Gebiete')).toContainText('Weilheim-Schongau');

	await d.getByRole('button', { name: 'Speichern', exact: true }).click();
	await expect(d).toBeHidden();
	expect(schreibend(aufrufe).map((a) => a.methode)).toEqual(['PUT']);
});

test('ein neu gewähltes Gebiet hebt das Entfernen auf', async ({ page }) => {
	const aufrufe = await org(page);
	await oeffneEigene(page);
	const d = dialog(page);
	await d.getByRole('button', { name: 'Gebiet entfernen' }).click();
	await d.getByLabel('Gebiet suchen').fill('garmisch');
	await d.getByLabel('Gebiet suchen').press('Enter');
	await expect(d.getByRole('status')).toHaveCount(0);
	await d.getByRole('button', { name: 'Speichern', exact: true }).click();
	await expect(d).toBeHidden();
	const wege = schreibend(aufrufe).map((a) => `${a.methode} ${a.pfad}`);
	expect(wege).not.toContain(`DELETE /api/org/leitstellen/${EIGEN_ID}/boundary`);
	expect(schreibend(aufrufe)[0].koerper).toMatchObject({ district_codes: ['DE-09180'] });
});

test('bei einer neuen Leitstelle gibt es nichts zu entfernen', async ({ page }) => {
	await org(page);
	await page.getByRole('button', { name: '+ Neu' }).click();
	const d = dialog(page);
	await expect(d.getByLabel('Gebiet suchen')).toBeEnabled();
	await expect(d.getByRole('button', { name: 'Gebiet entfernen' })).toHaveCount(0);
});

test('Gebietssuche: Wortanfang vor Teilwort, Umlaute und ß egal, Bundesland hilft', () => {
	const g = (code: string, name: string, region: string | null = 'Bayern') =>
		({ code, name, country: 'DE' as const, region });
	const alle = [
		g('a', 'Landkreis Weilheim-Schongau'),
		g('b', 'Landkreis Bad Tölz-Wolfratshausen'),
		g('c', 'Kreisfreie Stadt Weiden i.d.OPf.'),
		g('d', 'Stadtkreis Heilbronn', 'Baden-Württemberg'),
		g('e', 'Landkreis Heilbronn', 'Baden-Württemberg'),
		g('f', 'Landkreis Gießen', 'Hessen'),
	];
	expect(normalisieren('Bad Tölz-Wolfratshausen')).toBe('bad tolz wolfratshausen');
	expect(suchen(alle, 'tolz').map((x) => x.code)).toEqual(['b']);
	expect(suchen(alle, 'giessen').map((x) => x.code)).toEqual(['f']);
	expect(suchen(alle, 'wei').map((x) => x.code)).toEqual(['a', 'c']);
	expect(suchen(alle, 'heilbronn baden').map((x) => x.code).sort()).toEqual(['d', 'e']);
	expect(suchen(alle, 'w')).toEqual([]);
});
