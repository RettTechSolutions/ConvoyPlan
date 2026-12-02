import { test, expect, type Page } from '@playwright/test';
import { GRUNDLAGE, BENUTZER, ORGS, mockApi, tab, type Aufruf } from './kontextmenue-attrappe';

// Abgleich der Leitstellen mit dem zentralen Katalog — die Oberfläche im
// Superadmin-Portal (`LeitstellenAbgleich.svelte`). Die Zusagen:
//
// - **Konflikte werden nicht still aufgelöst.** Je Konflikt zwei Knöpfe, und jeder
//   schickt genau seinen Aufruf.
// - **Die Karte sagt, dass der Katalog nur mit Lizenz kommt**, und eine Ablehnung des
//   Hosting-Servers steht mit seinem Grund da (`services/datenbezug.py`).
// - **Einreichen fragt nach und nennt die Dienstgebrauch-Frage**, und es gibt den
//   Knopf nur an globalen Leitstellen, die nicht schon eingereicht sind.
// - **Übernommene Einträge sind als „zentral" erkennbar.**
// - **Ohne Gegenstelle keine Karte.**

function leitstelle(id: string, felder: Record<string, unknown> = {}) {
	return {
		id, name: 'ILS Oberland', anrufgruppe: '468', zusatz_kanaele: [], has_geometry: true, district_codes: [],
		org_id: null, org_name: null, status: 'global', proposed_by_org_id: null, proposed_by_org_name: null,
		review_note: null, basis_id: null, basis_name: null, basis_geaendert: false, aenderungen: null,
		zentral_id: null, zentral_stand: null, zentral_einreichung: null, zentral_hinweis: null, herkunft: null,
		...felder,
	};
}

const ERGEBNIS = {
	zeit: '2026-12-01T10:00:00Z', fehler: null, lizenziert: true, katalog: 212, neu: 3, aktualisiert: 1,
	entfernt: 0, geloest: [], unveraendert: 208,
	konflikte: [{ id: 'ls-z', name: 'ILS Zugspitze', gruppen: ['funk'], zentral_name: 'ILS Zugspitze', zentral_stand: '2026-11-30T08:00:00Z' }],
	kollisionen: [{ name: 'ILS Allgäu', mit: ['ILS Kempten (eigen)'] }],
};

async function admin(page: Page, abgleich: unknown, liste: unknown[]): Promise<Aufruf[]> {
	// Wie der Server: Nach einem Lauf liefert auch die Abfrage den neuen Stand —
	// die Seite lädt ihn nach jedem Knopfdruck noch einmal.
	let stand = abgleich;
	const nach = (neu: unknown) => () => (stand = neu);
	const ohneKonflikt = { aktiv: true, zentrale: 'https://web.convoyplan.de', ergebnis: { ...ERGEBNIS, konflikte: [] } };
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/leitstellen/': liste,
		'GET /api/leitstellen/geojson': { type: 'FeatureCollection', features: [] },
		'GET /api/leitstellen/abgleich': () => stand,
		'POST /api/leitstellen/abgleich': nach({ ...ohneKonflikt, ergebnis: { ...ohneKonflikt.ergebnis, kollisionen: [] } }),
		'POST /api/leitstellen/ls-z/zentral-uebernehmen': nach(ohneKonflikt),
		'POST /api/leitstellen/ls-z/zentral-behalten': nach(ohneKonflikt),
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await tab(page, 'Leitstellen').click();
	return aufrufe;
}

const AKTIV = { aktiv: true, zentrale: 'https://web.convoyplan.de', ergebnis: ERGEBNIS };
const schreibend = (a: Aufruf[]) => a.filter((x) => x.methode !== 'GET').map((x) => `${x.methode} ${x.pfad}`);

test('die Karte zeigt den letzten Lauf, Konflikte und was nicht übernommen wurde', async ({ page }) => {
	await admin(page, AKTIV, [leitstelle('ls-z', { name: 'ILS Zugspitze', zentral_id: 'z-1', zentral_stand: '2026-11-01T00:00:00Z' })]);
	const karte = page.getByTestId('leitstellen-abgleich');
	await expect(karte).toContainText('https://web.convoyplan.de');
	await expect(karte).toContainText('212 im Katalog');
	await expect(karte).toContainText('nur mit gültigem Lizenzschlüssel und laufendem Wartungsvertrag');
	await expect(karte).toContainText('ILS Zugspitze · Funkangaben');
	await expect(karte).toContainText('ILS Allgäu · überschneidet ILS Kempten (eigen)');
	await expect(page.getByTestId('leitstelle-zentral')).toHaveText('zentral');
});

test('jeder Konfliktknopf schickt genau seinen Aufruf', async ({ page }) => {
	const aufrufe = await admin(page, AKTIV, []);
	const karte = page.getByTestId('leitstellen-abgleich');
	await karte.getByRole('button', { name: 'Eigenen behalten' }).click();
	await expect.poll(() => schreibend(aufrufe)).toEqual(['POST /api/leitstellen/ls-z/zentral-behalten']);
	await expect(karte.getByRole('button', { name: 'Eigenen behalten' })).toHaveCount(0);
});

test('„Jetzt abgleichen" startet einen Lauf', async ({ page }) => {
	const aufrufe = await admin(page, AKTIV, []);
	await page.getByRole('button', { name: '↻ Jetzt abgleichen' }).click();
	await expect.poll(() => schreibend(aufrufe)).toEqual(['POST /api/leitstellen/abgleich']);
	await expect(page.getByTestId('leitstellen-abgleich')).not.toContainText('Konflikte');
});

test('ein Fehler des letzten Laufs steht in der Karte', async ({ page }) => {
	await admin(page, { ...AKTIV, ergebnis: { zeit: '2026-12-01T10:00:00Z', fehler: 'Zentraler Server nicht erreichbar (ConnectError).' } }, []);
	await expect(page.getByTestId('leitstellen-abgleich').getByRole('alert')).toContainText('nicht erreichbar');
});

test('eine Ablehnung des Hosting-Servers steht mit Grund in der Karte', async ({ page }) => {
	const fehler = 'Der zentrale Server lehnt ab: Der Wartungsvertrag ist abgelaufen; gepflegte Daten gibt es erst nach Verlängerung.';
	await admin(page, { ...AKTIV, ergebnis: { zeit: '2026-12-01T10:00:00Z', fehler } }, []);
	await expect(page.getByTestId('leitstellen-abgleich').getByRole('alert')).toContainText('Wartungsvertrag ist abgelaufen');
});

test('ohne Gegenstelle gibt es keine Karte und kein Einreichen', async ({ page }) => {
	await admin(page, { aktiv: false, zentrale: null, ergebnis: null }, [leitstelle('ls-a')]);
	await expect(page.locator('tr', { hasText: 'ILS Oberland' }).last()).toBeVisible();
	await expect(page.getByTestId('leitstellen-abgleich')).toHaveCount(0);
	await expect(page.getByRole('button', { name: '📤' })).toHaveCount(0);
});

test('Einreichen fragt nach, nennt den Dienstgebrauch und schickt den Aufruf', async ({ page }) => {
	const aufrufe = await admin(page, AKTIV, [
		leitstelle('ls-a'),
		leitstelle('ls-b', { name: 'ILS Schon eingereicht', zentral_einreichung: 'offen' }),
		leitstelle('ls-c', { name: 'ILS Org-eigen', status: 'local', org_id: 'o1' }),
	]);
	await expect(page.locator('tr', { hasText: 'ILS Schon eingereicht' }).last()).toContainText('beim Hersteller eingereicht');
	await expect(page.locator('tr', { hasText: 'ILS Schon eingereicht' }).last().getByRole('button', { name: '📤' })).toHaveCount(0);
	await expect(page.locator('tr', { hasText: 'ILS Org-eigen' }).last().getByRole('button', { name: '📤' })).toHaveCount(0);

	let frage = '';
	page.once('dialog', (d) => { frage = d.message(); void d.accept(); });
	await page.locator('tr', { hasText: 'ILS Oberland' }).last().getByRole('button', { name: '📤' }).click();
	await expect.poll(() => schreibend(aufrufe)).toEqual(['POST /api/leitstellen/ls-a/zentral-einreichen']);
	expect(frage).toContain('Dienstgebrauch');
});

test('ein Vorschlag einer anderen Instanz nennt ihre Herkunft', async ({ page }) => {
	await admin(page, { aktiv: false, zentrale: null, ergebnis: null }, [
		leitstelle('ls-p', { name: 'ILS Eingereicht', status: 'pending', herkunft: 'https://ff-beispiel.test' }),
	]);
	await expect(page.locator('tr', { hasText: 'ILS Eingereicht' }).first()).toContainText('Instanz https://ff-beispiel.test');
});
