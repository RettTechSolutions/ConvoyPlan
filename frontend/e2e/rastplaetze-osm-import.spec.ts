import { test, expect, type Page } from '@playwright/test';
import { GRUNDLAGE, BENUTZER, ORGS, mockApi, tab, type Aufruf } from './kontextmenue-attrappe';

// Rastplätze aus OpenStreetMap übernehmen (`RastplaetzeOsmImport.svelte`, Hosting-Server).
// Die Zusagen:
//  - erst die Vorschau, sie schreibt nichts; „Übernehmen" fragt nach und schickt **nur
//    das Land** — den Plan rechnet der Server selbst neu;
//  - die Vorschau nennt, was von Hand geändert ist und bleibt, und warnt, wenn wegen
//    einer verdächtig kleinen Antwort nichts entfernt wird;
//  - OSM-Einträge tragen in der Liste ihre Quelle; ohne Pflegerecht (selbst gehostet)
//    gibt es den Import nicht.

const G = (anzahl: number, namen: string[] = []) => ({ anzahl, namen });
const VORSCHAU = {
	land: 'AT', neu: G(2, ['Rastanlage Ansfelden', 'Autohof Wels']), aktualisiert: G(1, ['Parkplatz Haag']),
	unveraendert: 40, von_hand: G(1, ['Rastanlage Mondsee']), entfernt: G(0),
	neben_redaktion: G(0), entfernen_ausgesetzt: true,
};
const OSM_RP = {
	id: 'rp-osm', name: 'Rastanlage Mondsee', lat: 47.85, lon: 13.35, art: 'rastanlage', stellplaetze_lkw: 30,
	max_laenge_m: null, fahrtrichtung_grad: 270, richtung: null, versorgung: [], hinweis: null,
	aktualisiert_at: null, quelle: 'osm', osm_ref: 'way/42',
};

async function admin(page: Page, pflege = true): Promise<Aufruf[]> {
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/leitstellen/': [],
		'GET /api/leitstellen/geojson': { type: 'FeatureCollection', features: [] },
		'GET /api/leitstellen/abgleich': { aktiv: false, zentrale: null, ergebnis: null },
		'GET /api/admin/rastplaetze': { pflege, eintraege: [OSM_RP], abgleich: null, abgleich_aktiv: false },
		'GET /api/admin/rastplaetze/osm/laender': [{ code: 'DE', name: 'Deutschland' }, { code: 'AT', name: 'Österreich' }],
		'POST /api/admin/rastplaetze/osm/vorschau': VORSCHAU,
		'POST /api/admin/rastplaetze/osm/uebernehmen': { ...VORSCHAU },
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await tab(page, 'Rastplätze').click();
	return aufrufe;
}

test('Vorschau, dann Übernehmen mit nur dem Land', async ({ page }) => {
	const aufrufe = await admin(page);
	const box = page.getByTestId('rastplaetze-osm');
	await expect(box).toContainText('ODbL');
	await box.getByLabel('Land').selectOption('AT');
	await box.getByRole('button', { name: '🔍 Vorschau' }).click();

	const v = page.getByTestId('osm-vorschau');
	await expect(v.locator('[data-gruppe="neu"]')).toContainText('2 neu: Rastanlage Ansfelden, Autohof Wels');
	await expect(v.locator('[data-gruppe="von_hand"]')).toContainText('Rastanlage Mondsee');
	await expect(v).toContainText('40 unverändert');
	await expect(page.getByTestId('osm-entfernen-ausgesetzt')).toBeVisible();
	expect(aufrufe.filter((a) => a.pfad.endsWith('/uebernehmen'))).toHaveLength(0);

	let frage = '';
	page.once('dialog', (d) => { frage = d.message(); void d.accept(); });
	await v.getByRole('button', { name: 'Übernehmen' }).click();
	await expect(page.getByTestId('osm-ergebnis')).toContainText('2 neu, 1 aktualisiert, 0 entfernt');
	expect(frage).toContain('3 Änderungen aus OpenStreetMap (Österreich)');
	const ueb = aufrufe.filter((a) => a.pfad === '/api/admin/rastplaetze/osm/uebernehmen');
	expect(ueb.map((a) => a.koerper)).toEqual([{ land: 'AT' }]);
});

test('OSM-Einträge tragen ihre Quelle; selbst gehostet kein Import', async ({ page }) => {
	await admin(page, false);
	await expect(page.locator('[data-rastplatz="rp-osm"] .osm')).toHaveText('OSM');
	await expect(page.getByTestId('rastplaetze-osm')).toHaveCount(0);
});
