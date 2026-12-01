import { test, expect, type Page } from '@playwright/test';
import { GRUNDLAGE, ORG, SLUG, ORGS, BENUTZER, mockApi, tab, type Aufruf } from './kontextmenue-attrappe';

// Globale Leitstellen je Organisation anpassen und Änderungen vorschlagen
// (`services/leitstellen_anpassung.py`). Die Zusagen an der Oberfläche:
//
// - **Eine globale Leitstelle wird nie direkt geändert.** „Anpassen" legt eine
//   eigene Fassung an (`POST …/anpassen`) — kein `PUT` auf die globale.
// - **Speichern und Vorschlagen sind zwei Entscheidungen.** „Für uns speichern"
//   schickt `einreichen: false`, „Speichern & vorschlagen" `true`, und die neue
//   Rufgruppe steht im Körper.
// - **Die eigene Fassung lässt sich verwerfen**, und der Knopf dafür löscht die
//   Anpassung, nicht die globale.
// - **Der Betreiber sieht, was sich ändert**, nicht nur, dass etwas eingereicht wurde.
// - **Vergebene Gebiete sind im Gebietspicker sichtbar**, auch die ohne
//   Gebietsschlüssel (gezeichnet oder importiert) — ohne gewählten Modus.

const GLOBAL_ID = 'ls-global';
const EIGEN_ID = 'ls-eigen';
const GEZEICHNET_ID = 'ls-gezeichnet';

function leitstelle(id: string, felder: Record<string, unknown> = {}) {
	return {
		id, name: 'ILS Oberland', anrufgruppe: '468',
		zusatz_kanaele: [{ name: 'Betrieb', kanal: '469' }],
		has_geometry: true, district_codes: ['DE-09190'],
		org_id: null, org_name: null, status: 'global',
		proposed_by_org_id: null, proposed_by_org_name: null, review_note: null,
		basis_id: null, basis_name: null, basis_geaendert: false, aenderungen: null,
		...felder,
	};
}

function flaeche(id: string, name: string, x: number) {
	return {
		type: 'Feature',
		geometry: { type: 'Polygon', coordinates: [[[x, 47.5], [x + 0.5, 47.5], [x + 0.5, 48], [x, 48], [x, 47.5]]] },
		properties: { id, name, anrufgruppe: '1', status: 'global', org_name: null },
	};
}

const KARTE = {
	type: 'FeatureCollection',
	features: [flaeche(GLOBAL_ID, 'ILS Oberland', 11), flaeche(GEZEICHNET_ID, 'ILS Gezeichnet', 12)],
};

async function orgLeitstellen(page: Page, liste: unknown[]): Promise<Aufruf[]> {
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		[`GET /api/organizations/${ORG}/members`]: [],
		'GET /api/org/leitstellen/': liste,
		'GET /api/org/leitstellen/geojson': KARTE,
		[`GET /api/org/leitstellen/${GLOBAL_ID}`]: { ...leitstelle(GLOBAL_ID), geometry_geojson: KARTE.features[0].geometry },
		[`POST /api/org/leitstellen/${GLOBAL_ID}/anpassen`]: leitstelle(EIGEN_ID, { org_id: ORG, status: 'local', basis_id: GLOBAL_ID }),
	});
	await page.goto(`/o/${SLUG}/admin`, { waitUntil: 'domcontentloaded' });
	await tab(page, 'Leitstellen').click();
	return aufrufe;
}

const zeile = (page: Page, text: string) => page.locator('tr', { hasText: text }).last();

test('„Anpassen" legt eine eigene Fassung an und schickt die neue Rufgruppe mit', async ({ page }) => {
	const aufrufe = await orgLeitstellen(page, [leitstelle(GLOBAL_ID)]);
	await zeile(page, 'ILS Oberland').getByRole('button', { name: '✎ Anpassen' }).click();

	const dialog = page.locator('.modal');
	await expect(dialog.getByRole('heading')).toHaveText('„ILS Oberland" anpassen');
	await expect(dialog.getByLabel('Anrufgruppe')).toHaveValue('468');
	// Kein Import direkt in die globale.
	await expect(dialog.getByText('GeoJSON/KML')).toHaveCount(0);

	await dialog.getByRole('button', { name: '+ Eigene Rufgruppe' }).click();
	await dialog.getByLabel('Bezeichnung 2').fill('Konvoi');
	await dialog.getByLabel('Rufgruppe 2', { exact: true }).fill('471');
	await dialog.getByRole('button', { name: 'Speichern & vorschlagen' }).click();
	await expect(dialog).toBeHidden();

	const schreibend = aufrufe.filter((a) => a.methode !== 'GET');
	expect(schreibend.map((a) => `${a.methode} ${a.pfad}`)).toEqual([`POST /api/org/leitstellen/${GLOBAL_ID}/anpassen`]);
	expect(schreibend[0].koerper).toMatchObject({
		einreichen: true,
		anrufgruppe: '468',
		zusatz_kanaele: [{ name: 'Betrieb', kanal: '469' }, { name: 'Konvoi', kanal: '471' }],
	});
});

test('„Für uns speichern" reicht nichts ein', async ({ page }) => {
	const aufrufe = await orgLeitstellen(page, [leitstelle(GLOBAL_ID)]);
	await zeile(page, 'ILS Oberland').getByRole('button', { name: '✎ Anpassen' }).click();
	const dialog = page.locator('.modal');
	await dialog.getByLabel('Anrufgruppe').fill('470');
	await dialog.getByRole('button', { name: 'Für uns speichern' }).click();
	await expect(dialog).toBeHidden();
	const post = aufrufe.find((a) => a.pfad.endsWith('/anpassen'));
	expect(post?.koerper).toMatchObject({ einreichen: false, anrufgruppe: '470' });
});

test('die eigene Fassung zeigt ihre Herkunft und lässt sich verwerfen', async ({ page }) => {
	const aufrufe = await orgLeitstellen(page, [
		leitstelle(EIGEN_ID, {
			org_id: ORG, status: 'local', anrufgruppe: '470',
			basis_id: GLOBAL_ID, basis_name: 'ILS Oberland', basis_geaendert: true,
		}),
	]);
	const z = zeile(page, 'ILS Oberland');
	await expect(z.getByTestId('leitstelle-anpassung')).toHaveText(/Anpassung von „ILS Oberland"\s*· zentral geändert/);
	await expect(z.getByRole('button', { name: '📤 Vorschlagen' })).toBeVisible();

	page.once('dialog', (d) => {
		expect(d.message()).toContain('Danach gilt wieder der zentrale Stand');
		void d.accept();
	});
	await z.getByRole('button', { name: '↺' }).click();
	await expect.poll(() => aufrufe.map((a) => `${a.methode} ${a.pfad}`)).toContain(`DELETE /api/org/leitstellen/${EIGEN_ID}`);
	expect(aufrufe.some((a) => a.pfad.includes(GLOBAL_ID))).toBe(false);
});

test('der Gebietspicker zeigt vergebene Flächen, auch gezeichnete, ohne Modus', async ({ page }) => {
	await orgLeitstellen(page, [leitstelle(GLOBAL_ID), leitstelle(GEZEICHNET_ID, { name: 'ILS Gezeichnet', district_codes: [] })]);

	await page.getByRole('button', { name: '+ Neu' }).click();
	const karte = page.getByTestId('leitstelle-gebiet-karte');
	await expect(karte).toHaveAttribute('data-vergeben', '2');
	await expect(page.getByText('grau gestrichelt = bereits vergeben (2 Leitstellen)')).toBeVisible();
	await page.locator('.modal-header button').click();

	// Beim Anpassen ist die Vorlage selbst nicht „vergeben" — sie wird ja ersetzt.
	await zeile(page, 'ILS Oberland').getByRole('button', { name: '✎ Anpassen' }).click();
	await expect(page.getByTestId('leitstelle-gebiet-karte')).toHaveAttribute('data-vergeben', '1');
});

test('der Betreiber sieht, was ein Änderungsvorschlag ändert', async ({ page }) => {
	await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/leitstellen/': [
			leitstelle(GLOBAL_ID),
			leitstelle(EIGEN_ID, {
				org_id: ORG, status: 'pending', anrufgruppe: '470',
				proposed_by_org_id: ORG, proposed_by_org_name: 'THW OV Musterstadt',
				basis_id: GLOBAL_ID, basis_name: 'ILS Oberland',
				aenderungen: [
					{ feld: 'anrufgruppe', vorher: '468', nachher: '470' },
					{ feld: 'zusatz_kanaele', vorher: [], nachher: [], hinzu: [{ name: 'Konvoi', kanal: '471' }], entfernt: [] },
					{ feld: 'geometry', vorher: null, nachher: 'entfernt' },
				],
			}),
		],
		'GET /api/leitstellen/geojson': KARTE,
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await tab(page, 'Leitstellen').click();

	const art = page.getByTestId('leitstelle-vorschlag-art');
	await expect(art).toContainText('Änderung an „ILS Oberland"');
	await expect(art).toContainText('Anrufgruppe: 468 → 470');
	await expect(art).toContainText('Zusatzkanäle: + Konvoi (471)');
	await expect(art).toContainText('Fläche entfernt — keine Kanalwechsel mehr');
});
