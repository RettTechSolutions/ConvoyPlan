import { test, expect, type Page } from '@playwright/test';
import { GRUNDLAGE, MITGLIEDER, ORG, ORGS, SLUG, BENUTZER, mockApi, tab } from './kontextmenue-attrappe';

// Betreiberfunktionen nach Betriebsart (backend/app/services/saas_funktionen.py).
// Die Zusagen:
//
// - **Selbst gehostet mit einer Organisation** gibt es weder den Reiter „Pläne"
//   noch die Spalten „Module" und „Kartengebiet" — und das Portal fragt deren
//   APIs gar nicht erst an (dort wären sie 404).
// - **Ab der zweiten Organisation** (nur mit Lizenz) kommen Module und
//   Kartengebiet zurück, Pakete bleiben dem Hosting-Server vorbehalten.
// - **Der Org-Admin** sieht den Reiter „Kartengebiet" nur, wo er etwas bedeutet.
// - **Ohne Auskunft** (älteres Backend) bleibt alles sichtbar — das prüfen
//   org-module.spec.ts und kartengebiet.spec.ts, die /api/*/funktionen nicht stellen.

const EIGEN = { betriebsart: 'selfhost', plaene: false, module: false, kartengebiet: false };
const MEHRERE = { betriebsart: 'selfhost', plaene: false, module: true, kartengebiet: true };

async function portal(page: Page, funktionen: object): Promise<string[]> {
	const angefragt: string[] = [];
	page.on('request', (r) => angefragt.push(new URL(r.url()).pathname));
	await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/funktionen': funktionen,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/admin/modules/catalog': { module: [], standard: true, betriebsart: 'selfhost' },
		'GET /api/admin/modules/organizations': [],
		'GET /api/admin/kartengebiete/organizations': [],
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await tab(page, 'Organisationen').click();
	await expect(page.getByRole('row', { name: /THW OV Musterstadt/ })).toBeVisible();
	return angefragt;
}

test('selbst gehostet mit einer Organisation: keine Pläne, keine Modul- und Gebietsspalten', async ({ page }) => {
	const angefragt = await portal(page, EIGEN);
	await expect(page.locator('.tab', { hasText: 'Pläne' })).toHaveCount(0);
	const kopf = page.locator('table.user-table thead').last();
	await expect(kopf).not.toContainText('Module');
	await expect(kopf).not.toContainText('Kartengebiet');
	expect(angefragt.filter((p) => /^\/api\/admin\/(modules|kartengebiete|plans)/.test(p))).toEqual([]);
});

test('ab der zweiten Organisation: Module und Kartengebiet, aber keine Pläne', async ({ page }) => {
	const angefragt = await portal(page, MEHRERE);
	await expect(page.locator('.tab', { hasText: 'Pläne' })).toHaveCount(0);
	const kopf = page.locator('table.user-table thead').last();
	await expect(kopf).toContainText('Module');
	await expect(kopf).toContainText('Kartengebiet');
	expect(angefragt).toContain('/api/admin/modules/organizations');
	expect(angefragt.filter((p) => p.startsWith('/api/admin/plans'))).toEqual([]);
});

test('Hosting-Server: der Reiter „Pläne" ist da', async ({ page }) => {
	await portal(page, { betriebsart: 'hosting', plaene: true, module: true, kartengebiet: true });
	await expect(page.locator('.tab', { hasText: 'Pläne' })).toHaveCount(1);
});

// Hosting nur mit Lizenzmodul `hosting` (backend/app/services/betriebsart.py): Ist
// INSTANCE_MODE=hosting gesetzt, die Lizenz erlaubt es aber nicht, läuft die Instanz
// still als selbst gehostet — das Portal muss das oben sagen, nicht erst im Reiter.
test('Hosting gewünscht, aber nicht lizenziert: Hinweis oben mit Grund', async ({ page }) => {
	await portal(page, { ...EIGEN, hosting_hinweis: 'Die Lizenz enthält das Modul hosting nicht', hosting_erlaubt: false });
	const hinweis = page.getByTestId('hosting-hinweis');
	await expect(hinweis).toContainText('INSTANCE_MODE=hosting');
	await expect(hinweis).toContainText('Die Lizenz enthält das Modul hosting nicht');
	await expect(page.locator('.tab', { hasText: 'Pläne' })).toHaveCount(0);
});

test('Hosting erlaubt: kein Hinweis', async ({ page }) => {
	await portal(page, { betriebsart: 'hosting', plaene: true, module: true, kartengebiet: true, hosting_hinweis: null, hosting_erlaubt: true });
	await expect(page.getByTestId('hosting-hinweis')).toHaveCount(0);
});

test('Org-Admin: ohne Kartengebiet je Organisation kein Reiter', async ({ page }) => {
	await mockApi(page, {
		...GRUNDLAGE,
		[`GET /api/organizations/${ORG}/members`]: MITGLIEDER,
		'GET /api/org/funktionen': { plaene: false, module: false, kartengebiet: false },
	});
	await page.goto(`/o/${SLUG}/admin`, { waitUntil: 'domcontentloaded' });
	await expect(page.getByRole('cell', { name: 'anna@example.org' })).toBeVisible();
	await expect(tab(page, 'Mitglieder')).toBeVisible();
	await expect(page.locator('.tab', { hasText: 'Kartengebiet' })).toHaveCount(0);
});

test('Org-Admin: mit Kartengebiet je Organisation bleibt der Reiter', async ({ page }) => {
	await mockApi(page, {
		...GRUNDLAGE,
		[`GET /api/organizations/${ORG}/members`]: MITGLIEDER,
		'GET /api/org/funktionen': { plaene: true, module: true, kartengebiet: true },
	});
	await page.goto(`/o/${SLUG}/admin`, { waitUntil: 'domcontentloaded' });
	await expect(page.getByRole('cell', { name: 'anna@example.org' })).toBeVisible();
	await expect(page.locator('.tab', { hasText: 'Kartengebiet' })).toHaveCount(1);
});
