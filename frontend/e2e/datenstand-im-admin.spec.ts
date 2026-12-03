import { test, expect, type Page } from '@playwright/test';
import { GRUNDLAGE, BENUTZER, ORGS, mockApi, tab, type Aufruf } from './kontextmenue-attrappe';

// Datenstand veröffentlichen (`DatenstandVeroeffentlichen.svelte`, Hosting-Server).
// Die Zusagen:
//
// - **Vor dem Veröffentlichen steht, was sich ändert**, und ohne Änderung gibt es
//   nichts zu veröffentlichen.
// - **Veröffentlichen fragt nach** und schickt genau einen Aufruf.
// - **Eine nicht eingerichtete oder falsche Signatur fällt auf**, bevor Instanzen
//   den Stand ablehnen.
// - **Selbst gehostet (404) keine Karte**; dort zeigt der Abgleich den geprüften Stand.

const LEER = { anzahl: 0, namen: [] };
const ENTWURF = {
	neu: { anzahl: 1, namen: ['ILS Zugspitze'] },
	geaendert: { anzahl: 2, namen: ['ILS Oberland', 'ILS Allgäu'] },
	entfernt: LEER,
};
const OK = { privat_gesetzt: true, oeffentlich_im_code: true, passen: true };

function uebersicht(verlauf: unknown[], entwurf = ENTWURF, signatur = OK) {
	return { datensatz: 'leitstellen', label: 'Leitstellen', verlauf, entwurf, signatur };
}
const V1 = { version: 1, erstellt_at: '2026-12-01T10:00:00Z', erstellt_von: 'chef@example.org', anzahl: 212,
	aenderungen: { neu: { anzahl: 212, namen: [] }, geaendert: LEER, entfernt: LEER } };

async function admin(page: Page, stand: unknown, nachher?: unknown): Promise<Aufruf[]> {
	const antworten: Record<string, unknown> = {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/leitstellen/': [],
		'GET /api/leitstellen/geojson': { type: 'FeatureCollection', features: [] },
		'GET /api/leitstellen/abgleich': { aktiv: false, zentrale: null, ergebnis: null },
	};
	if (stand) {
		antworten['GET /api/admin/datenstaende'] = [{ name: 'leitstellen', label: 'Leitstellen', version: 1 }];
		antworten['GET /api/admin/datenstaende/leitstellen'] = stand;
		antworten['POST /api/admin/datenstaende/leitstellen'] = nachher ?? stand;
	}
	const aufrufe = await mockApi(page, antworten);
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await tab(page, 'Leitstellen').click();
	return aufrufe;
}

test('die Karte zeigt den aktuellen Stand und was ein Veröffentlichen ändert', async ({ page }) => {
	await admin(page, uebersicht([V1]));
	const karte = page.getByTestId('datenstand');
	await expect(karte).toContainText('Datenstand · Leitstellen');
	await expect(karte.getByTestId('datenstand-aktuell')).toContainText('Stand 1');
	await expect(karte.getByTestId('datenstand-entwurf')).toContainText('1 neu: ILS Zugspitze');
	await expect(karte.getByTestId('datenstand-entwurf')).toContainText('2 geändert: ILS Oberland, ILS Allgäu');
	await expect(karte.getByTestId('datenstand-signatur')).toHaveCount(0);
});

test('Veröffentlichen fragt nach und schickt genau einen Aufruf', async ({ page }) => {
	const nachher = uebersicht([{ ...V1, version: 2 }, V1], { neu: LEER, geaendert: LEER, entfernt: LEER });
	const aufrufe = await admin(page, uebersicht([V1]), nachher);
	let frage = '';
	page.once('dialog', (d) => { frage = d.message(); void d.accept(); });
	await page.getByRole('button', { name: '⬆ Stand veröffentlichen' }).click();
	await expect.poll(() => aufrufe.filter((a) => a.methode !== 'GET').map((a) => a.pfad)).toEqual(['/api/admin/datenstaende/leitstellen']);
	expect(frage).toContain('3 Änderungen als Stand 2');
	await expect(page.getByTestId('datenstand-aktuell')).toContainText('Stand 2');
	await expect(page.getByRole('button', { name: '⬆ Stand veröffentlichen' })).toBeDisabled();
});

test('ohne Änderung gibt es nichts zu veröffentlichen', async ({ page }) => {
	await admin(page, uebersicht([V1], { neu: LEER, geaendert: LEER, entfernt: LEER }));
	await expect(page.getByRole('button', { name: '⬆ Stand veröffentlichen' })).toBeDisabled();
	await expect(page.getByTestId('datenstand')).toContainText('Keine Änderung');
});

test('fehlender oder falscher Signaturschlüssel fällt auf', async ({ page }) => {
	await admin(page, uebersicht([], ENTWURF, { privat_gesetzt: false, oeffentlich_im_code: true, passen: false }));
	await expect(page.getByTestId('datenstand-signatur')).toContainText('DATENSTAND_SIGNATURSCHLUESSEL');
	await expect(page.getByTestId('datenstand')).toContainText('Noch kein Stand veröffentlicht');
});

test('Schlüssel passt nicht zum Code', async ({ page }) => {
	await admin(page, uebersicht([V1], ENTWURF, { privat_gesetzt: true, oeffentlich_im_code: true, passen: false }));
	await expect(page.getByTestId('datenstand-signatur')).toContainText('passt nicht');
});

test('selbst gehostet (404) keine Karte, der Abgleich nennt den geprüften Stand', async ({ page }) => {
	await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/leitstellen/': [],
		'GET /api/leitstellen/geojson': { type: 'FeatureCollection', features: [] },
		'GET /api/leitstellen/abgleich': {
			aktiv: true, zentrale: 'https://web.convoyplan.de',
			ergebnis: { zeit: '2026-12-02T10:00:00Z', fehler: null, lizenziert: true, stand: 7, katalog: 212, neu: 0,
				aktualisiert: 0, entfernt: 0, geloest: [], unveraendert: 212, konflikte: [], kollisionen: [] },
		},
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await tab(page, 'Leitstellen').click();
	await expect(page.getByTestId('abgleich-stand')).toContainText('Stand 7');
	await expect(page.getByTestId('datenstand')).toHaveCount(0);
});

test('je registriertem Datensatz eine eigene Karte, die genau ihren Datensatz veröffentlicht', async ({ page }) => {
	// Rastplätze haben einen eigenen Reiter; ihre Karte steht dort (rastplaetze-im-admin.spec.ts).
	const rast = { ...uebersicht([]), datensatz: 'rastplaetze', label: 'Rastplätze' };
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/leitstellen/': [],
		'GET /api/leitstellen/geojson': { type: 'FeatureCollection', features: [] },
		'GET /api/leitstellen/abgleich': { aktiv: false, zentrale: null, ergebnis: null },
		'GET /api/admin/datenstaende': [
			{ name: 'leitstellen', label: 'Leitstellen', version: 1 },
			{ name: 'rastplaetze', label: 'Rastplätze', version: null },
		],
		'GET /api/admin/datenstaende/leitstellen': uebersicht([V1]),
		'GET /api/admin/datenstaende/rastplaetze': rast,
		'POST /api/admin/datenstaende/rastplaetze': rast,
		'GET /api/admin/rastplaetze': { pflege: true, eintraege: [], abgleich: null, abgleich_aktiv: false },
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await tab(page, 'Leitstellen').click();
	await expect(page.getByTestId('datenstand')).toHaveCount(1);
	await tab(page, 'Rastplätze').click();
	const karte = page.locator('[data-datensatz="rastplaetze"]');
	await expect(karte).toContainText('Datenstand · Rastplätze');
	page.once('dialog', (d) => void d.accept());
	await karte.getByRole('button', { name: '⬆ Stand veröffentlichen' }).click();
	await expect.poll(() => aufrufe.filter((a) => a.methode !== 'GET').map((a) => a.pfad)).toEqual(['/api/admin/datenstaende/rastplaetze']);
});
