import { test, expect } from '@playwright/test';
import { GRUNDLAGE, MITGLIEDER, ORG, ORGS, SLUG, BENUTZER, mockApi, planung, tab } from './kontextmenue-attrappe';

// Kartengebiet je Organisation (backend/app/services/kartengebiet.py): der
// Betreiber schaltet Länder frei, die Planungskarte maskiert alles andere.
//
// Die Zusagen, die man einem Bildschirmfoto nicht ansieht:
// - der Dialog schickt genau die Wahl: Länderliste, `laender: null` für die
//   ganze Region oder `standard: true` — drei verschiedene Dinge;
// - die Länder der Region (Geofabrik-Index) holt das Portal erst beim Öffnen,
//   nicht mit jeder Liste;
// - die Planungskarte nimmt den Umriss des Kartengebiets und nicht den der
//   Region, solange es einen gibt — und fällt sonst auf die Region zurück.

const DE = { pfad: 'europe/germany', name: 'Deutschland' };
const AT = { pfad: 'europe/austria', name: 'Österreich' };
const CH = { pfad: 'europe/switzerland', name: 'Schweiz' };

function zeile(laender: typeof DE[] | null, entschieden: boolean) {
	return { organization_id: ORG, is_demo: false, laender, entschieden };
}

async function portal(page: import('@playwright/test').Page, angefragt: string[]) {
	let stand = zeile([DE], false);
	page.on('request', (r) => angefragt.push(new URL(r.url()).pathname));
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/admin/kartengebiete/organizations': () => [stand],
		'GET /api/admin/kartengebiete/auswahl': { laender: [DE, AT, CH], standard: [DE], betriebsart: 'hosting' },
		[`PUT /api/admin/kartengebiete/organizations/${ORG}`]: (req: { postDataJSON: () => { laender?: string[] | null; standard?: boolean } }) => {
			const k = req.postDataJSON();
			const alle = [DE, AT, CH];
			stand = k.standard
				? zeile([DE], false)
				: zeile(k.laender === null || k.laender === undefined ? null : alle.filter((l) => k.laender!.includes(l.pfad)), true);
			return stand;
		},
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await tab(page, 'Organisationen').click();
	return aufrufe;
}

test('Adminportal: Länder freischalten schickt genau die Auswahl', async ({ page }) => {
	const angefragt: string[] = [];
	const aufrufe = await portal(page, angefragt);
	const zelle = page.getByTestId(`kartengebiet-${ORGS[0].slug}`);
	await expect(zelle).toContainText('Deutschland');
	await expect(zelle).toContainText('(Standard)');
	expect(angefragt).not.toContain('/api/admin/kartengebiete/auswahl');

	await zelle.getByRole('button').click();
	const dialog = page.getByRole('dialog', { name: 'Kartengebiet' });
	await expect(dialog.getByLabel('Standard dieser Instanz')).toBeChecked();
	await dialog.getByLabel('Nur diese Länder:').check();
	// Aus dem Standard heraus ist dessen Land schon angehakt.
	await expect(dialog.getByRole('checkbox', { name: 'Deutschland' })).toBeChecked();
	await dialog.getByRole('checkbox', { name: 'Österreich' }).check();
	await dialog.getByRole('button', { name: 'Speichern' }).click();

	await expect.poll(() => aufrufe).toEqual([
		{
			methode: 'PUT',
			pfad: `/api/admin/kartengebiete/organizations/${ORG}`,
			koerper: { laender: ['europe/germany', 'europe/austria'] },
		},
	]);
	await expect(dialog).toBeHidden();
	await expect(zelle).toContainText('Deutschland, Österreich');
	await expect(zelle).not.toContainText('(Standard)');
});

test('Adminportal: ganze Region und zurück auf den Standard', async ({ page }) => {
	const aufrufe = await portal(page, []);
	const zelle = page.getByTestId(`kartengebiet-${ORGS[0].slug}`);
	const dialog = page.getByRole('dialog', { name: 'Kartengebiet' });

	await zelle.getByRole('button').click();
	await dialog.getByLabel('Ganze geladene Region').check();
	// Ohne „Nur diese Länder" sind die Kästchen nicht bedienbar.
	await expect(dialog.getByRole('checkbox', { name: 'Schweiz' })).toBeDisabled();
	await dialog.getByRole('button', { name: 'Speichern' }).click();
	await expect(zelle).toContainText('ganze Region');

	await zelle.getByRole('button').click();
	await dialog.getByLabel('Standard dieser Instanz').check();
	await dialog.getByRole('button', { name: 'Speichern' }).click();
	await expect(zelle).toContainText('(Standard)');

	expect(aufrufe.map((a) => a.koerper)).toEqual([{ laender: null }, { standard: true }]);
});

test('Adminportal: leere Länderauswahl lässt sich nicht speichern', async ({ page }) => {
	await portal(page, []);
	await page.getByTestId(`kartengebiet-${ORGS[0].slug}`).getByRole('button').click();
	const dialog = page.getByRole('dialog', { name: 'Kartengebiet' });
	await dialog.getByLabel('Nur diese Länder:').check();
	await dialog.getByRole('checkbox', { name: 'Deutschland' }).uncheck();
	await expect(dialog.getByRole('button', { name: 'Speichern' })).toBeDisabled();
});

const UMRISS = {
	type: 'Feature',
	properties: { name: 'Deutschland' },
	geometry: { type: 'MultiPolygon', coordinates: [[[[5.9, 47.3], [15, 47.3], [15, 55], [5.9, 55], [5.9, 47.3]]]] },
};

test('Planung: die Karte zeigt das Kartengebiet statt der Region', async ({ page }) => {
	const angefragt: string[] = [];
	page.on('request', (r) => angefragt.push(new URL(r.url()).pathname));
	await planung(page, {
		'GET /api/org/kartengebiet': { laender: [DE], entschieden: false, umriss: UMRISS },
	});
	await expect.poll(() => angefragt).toContain('/api/org/kartengebiet');
	expect(angefragt).not.toContain('/api/region/outline');
});

test('Planung: ohne Beschränkung bleibt es beim Regionsumriss', async ({ page }) => {
	const angefragt: string[] = [];
	page.on('request', (r) => angefragt.push(new URL(r.url()).pathname));
	await planung(page, {
		'GET /api/org/kartengebiet': { laender: null, entschieden: false, umriss: null },
	});
	await expect.poll(() => angefragt).toContain('/api/region/outline');
});

// Adresssuche: das Backend filtert nach Kartengebiet und sagt, wie viel es
// weggelassen hat. Ohne Hinweis sähe ein Ort im Nachbarland aus, als gäbe es
// ihn nicht.
const SUCHE = 'http://localhost:4174/?k=adresse';

async function suche(page: import('@playwright/test').Page, antwort: unknown) {
	await page.route('**/api/geocode/search**', (route) => route.fulfill({ json: antwort }));
	await page.goto(SUCHE);
	await page.getByPlaceholder('Startort suchen…').fill('Salzburg');
}

test('Adresssuche: ausgeblendete Treffer werden genannt', async ({ page }) => {
	await suche(page, {
		provider: 'photon',
		results: [{ lat: 47.8, lon: 12.9, primary: 'Salzburgring', secondary: 'Freilassing' }],
		ausgeblendet: 2,
		kartengebiet: 'Deutschland',
	});
	await expect(page.getByRole('option', { name: /Salzburgring/ })).toBeVisible();
	await expect(page.getByTestId('ausgeblendet')).toHaveText(
		'2 Treffer außerhalb des Kartengebiets (Deutschland) ausgeblendet',
	);
});

test('Adresssuche: nur Treffer außerhalb heißt nicht „keine Treffer"', async ({ page }) => {
	await suche(page, { provider: 'photon', results: [], ausgeblendet: 3, kartengebiet: 'Deutschland' });
	await expect(page.getByTestId('ausgeblendet')).toContainText('liegen nur außerhalb des Kartengebiets (Deutschland)');
	await expect(page.getByText('Keine Treffer')).toHaveCount(0);
});

test('Adresssuche: ohne Kartengebiet kein Hinweis', async ({ page }) => {
	await suche(page, {
		provider: 'photon',
		results: [{ lat: 47.8, lon: 13.04, primary: 'Salzburg', secondary: 'Österreich' }],
	});
	await expect(page.getByRole('option', { name: /Salzburg/ })).toBeVisible();
	await expect(page.getByTestId('ausgeblendet')).toHaveCount(0);
});

// Org-Admin: der Reiter zeigt, was gilt — ändern kann es nur der Betreiber.
async function orgAdmin(page: import('@playwright/test').Page, stand: unknown) {
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		[`GET /api/organizations/${ORG}/members`]: MITGLIEDER,
		'GET /api/org/kartengebiet': stand,
	});
	await page.goto(`/o/${SLUG}/admin`, { waitUntil: 'domcontentloaded' });
	await expect(page.getByRole('cell', { name: 'anna@example.org' })).toBeVisible();
	await tab(page, 'Kartengebiet').click();
	return aufrufe;
}

test('Org-Admin: freigeschaltete Länder stehen im Reiter Kartengebiet', async ({ page }) => {
	const aufrufe = await orgAdmin(page, { laender: [AT, DE], entschieden: true, umriss: UMRISS });
	const stand = page.getByTestId('kartengebiet-stand');
	await expect(stand).toContainText('Österreich');
	await expect(stand).toContainText('Deutschland');
	await expect(page.getByText('Festgelegt vom Betreiber dieser Instanz.')).toBeVisible();
	// Nur Anzeige: kein Knopf, kein schreibender Aufruf.
	await expect(page.locator('.section', { has: stand }).getByRole('button', { name: /speichern|ändern/i })).toHaveCount(0);
	expect(aufrufe).toEqual([]);
});

test('Org-Admin: Standard und ganze Region werden so genannt', async ({ page }) => {
	await orgAdmin(page, { laender: null, entschieden: false, umriss: null });
	await expect(page.getByTestId('kartengebiet-stand')).toContainText('Ganze Kartenregion');
	await expect(page.getByText(/Standard dieser Instanz/)).toBeVisible();
});
