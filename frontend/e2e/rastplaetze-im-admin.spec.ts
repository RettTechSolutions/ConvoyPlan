import { test, expect, type Page } from '@playwright/test';
import { GRUNDLAGE, BENUTZER, ORGS, mockApi, tab, type Aufruf } from './kontextmenue-attrappe';

// Rastplätze für Großfahrzeuge im Superadmin-Portal (`RastplaetzeVerwaltung.svelte`).
// Die Zusagen:
//
// - **Auf dem Hosting-Server wird gepflegt**: Anlegen schickt genau die Felder des
//   Formulars, leere Zahlen als `null`, und die Datenstand-Karte der Rastplätze steht
//   in diesem Reiter (nicht unter Leitstellen) und lädt danach ihren Entwurf neu.
// - **Import** schickt die Features der Datei und nennt, was doppelt oder ungültig war.
// - **Selbst gehostet nur lesen**: keine Knöpfe zum Ändern, der geprüfte Stand steht da,
//   „Jetzt abgleichen" schickt genau einen Aufruf.

const RP = {
	id: 'rp-1', name: 'Autohof Süd', lat: 48.0027, lon: 11.6, art: 'autohof', stellplaetze_lkw: 40,
	max_laenge_m: null, fahrtrichtung_grad: null, richtung: null, versorgung: ['tanken', 'wc'], hinweis: null,
	aktualisiert_at: '2026-12-02T10:00:00Z',
};
const LEER = { anzahl: 0, namen: [] };
const STAND = {
	datensatz: 'rastplaetze', label: 'Rastplätze', verlauf: [],
	entwurf: { neu: { anzahl: 1, namen: ['Autohof Süd'] }, geaendert: LEER, entfernt: LEER },
	signatur: { privat_gesetzt: true, oeffentlich_im_code: true, passen: true },
};

async function admin(page: Page, antworten: Record<string, unknown>): Promise<Aufruf[]> {
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/leitstellen/': [],
		'GET /api/leitstellen/geojson': { type: 'FeatureCollection', features: [] },
		'GET /api/leitstellen/abgleich': { aktiv: false, zentrale: null, ergebnis: null },
		...antworten,
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	return aufrufe;
}

const HOSTING = {
	'GET /api/admin/rastplaetze': { pflege: true, eintraege: [RP], abgleich: null, abgleich_aktiv: false },
	'POST /api/admin/rastplaetze': RP,
	'POST /api/admin/rastplaetze/import': { angelegt: 1, doppelt: ['Autohof Süd'], ungueltig: ['#3'] },
	'GET /api/admin/datenstaende': [
		{ name: 'leitstellen', label: 'Leitstellen', version: null },
		{ name: 'rastplaetze', label: 'Rastplätze', version: null },
	],
	'GET /api/admin/datenstaende/leitstellen': { ...STAND, datensatz: 'leitstellen', label: 'Leitstellen' },
	'GET /api/admin/datenstaende/rastplaetze': STAND,
};

test('Hosting-Server: anlegen schickt die Felder, die Datenstand-Karte steht im eigenen Reiter', async ({ page }) => {
	// GET zählt mockApi nicht mit; die Karte soll ihren Entwurf nach dem Anlegen neu holen.
	let entwurfGeholt = 0;
	const aufrufe = await admin(page, {
		...HOSTING,
		'GET /api/admin/datenstaende/rastplaetze': () => { entwurfGeholt++; return STAND; },
	});
	await tab(page, 'Leitstellen').click();
	await expect(page.locator('[data-datensatz="leitstellen"]')).toBeVisible();
	await expect(page.locator('[data-datensatz="rastplaetze"]')).toHaveCount(0);

	await tab(page, 'Rastplätze').click();
	const v = page.getByTestId('rastplaetze-verwaltung');
	await expect(v.locator('[data-rastplatz="rp-1"]')).toContainText('Autohof Süd');
	await expect(page.locator('[data-datensatz="rastplaetze"]')).toContainText('Datenstand · Rastplätze');

	await v.getByRole('button', { name: '+ Rastplatz' }).click();
	const f = page.getByTestId('rastplatz-formular');
	await f.getByLabel('Name').fill('Rastanlage Nord');
	await f.getByLabel('Art').selectOption('rastanlage');
	await f.getByLabel('Breite').fill('48.1');
	await f.getByLabel('Länge', { exact: true }).fill('11.7');
	await f.getByLabel('Lkw-Stellplätze').fill('25');
	await f.getByLabel('Fahrtrichtung (°)').fill('90');
	await f.getByLabel('Dusche').check();
	await f.getByLabel('Tanken').check();
	const vorher = entwurfGeholt;
	await f.getByRole('button', { name: 'Speichern' }).click();

	await expect.poll(() => aufrufe.find((a) => a.methode === 'POST' && a.pfad === '/api/admin/rastplaetze')).toBeTruthy();
	const koerper = aufrufe.find((a) => a.methode === 'POST' && a.pfad === '/api/admin/rastplaetze')!.koerper;
	expect(koerper).toEqual({
		name: 'Rastanlage Nord', lat: 48.1, lon: 11.7, art: 'rastanlage', stellplaetze_lkw: 25, max_laenge_m: null,
		fahrtrichtung_grad: 90, richtung: null, versorgung: ['dusche', 'tanken'], hinweis: null,
	});
	await expect(f).toHaveCount(0);
	// Der Entwurf der Datenstand-Karte wird neu geholt.
	await expect.poll(() => entwurfGeholt).toBeGreaterThan(vorher);
});

test('Import schickt die Features und nennt Doppelte und Ungültige', async ({ page }) => {
	const aufrufe = await admin(page, HOSTING);
	await tab(page, 'Rastplätze').click();
	const features = [{ type: 'Feature', geometry: { type: 'Point', coordinates: [11.6, 48.0] }, properties: { name: 'X' } }];
	await page.getByTestId('rastplaetze-verwaltung').locator('input[type=file]').setInputFiles({
		name: 'rast.geojson', mimeType: 'application/geo+json',
		buffer: Buffer.from(JSON.stringify({ type: 'FeatureCollection', features })),
	});
	await expect(page.getByRole('status').filter({ hasText: 'angelegt' })).toContainText('1 angelegt · 1 schon vorhanden · 1 ungültig (#3)');
	const imp = aufrufe.find((a) => a.pfad === '/api/admin/rastplaetze/import')!;
	expect(imp.koerper).toEqual({ features });
});

test('selbst gehostet: nur lesen, geprüfter Stand, Abgleich auf Knopfdruck', async ({ page }) => {
	const spiegel = {
		pflege: false, eintraege: [RP], abgleich_aktiv: true,
		abgleich: { zeit: '2026-12-02T10:00:00Z', fehler: null, stand: 4, anzahl: 1, uebernommen: true },
	};
	const aufrufe = await admin(page, {
		'GET /api/admin/rastplaetze': spiegel,
		'POST /api/admin/rastplaetze/abgleich': { ...spiegel, abgleich: { ...spiegel.abgleich, stand: 5 } },
	});
	await tab(page, 'Rastplätze').click();
	const v = page.getByTestId('rastplaetze-verwaltung');
	await expect(v.getByTestId('rastplaetze-spiegel')).toBeVisible();
	await expect(v.getByTestId('rastplaetze-stand')).toContainText('Stand 4');
	await expect(v.getByRole('button', { name: '+ Rastplatz' })).toHaveCount(0);
	await expect(v.getByRole('button', { name: /bearbeiten|löschen/ })).toHaveCount(0);
	await expect(page.getByTestId('datenstand')).toHaveCount(0);

	await v.getByRole('button', { name: '↻ Jetzt abgleichen' }).click();
	await expect(v.getByTestId('rastplaetze-stand')).toContainText('Stand 5');
	expect(aufrufe.filter((a) => a.methode !== 'GET').map((a) => a.pfad)).toEqual(['/api/admin/rastplaetze/abgleich']);
});
