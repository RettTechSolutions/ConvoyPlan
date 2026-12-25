import { test, expect, type Page } from '@playwright/test';
import { blockExternal, convoyPayload, mockOrgPortal } from './fixtures';
import { CONVOY, KONVOI, planung, tab } from './kontextmenue-attrappe';

// Abmarschzeit erreicht, Konvoi noch in Planung. Zusagen:
//
// - Die Erinnerung kommt in Planung und Tracking-Ansicht ohne Zutun, auch für einen
//   Konvoi, der gerade nicht gewählt ist, und nur bei dem, der aktivieren darf.
// - Sie widerspricht dem Server nicht: Hat ihn schon jemand aktiviert, erscheint sie nicht.
// - „Automatisch aktivieren" lässt sich beim Planen setzen und ist ohne künftige Startzeit gesperrt.

/** Startzeit wie vom Backend: Ortszeit ohne Zone. */
function inMinuten(min: number): string {
	const d = new Date(Date.now() + min * 60_000);
	return new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 19);
}
const hinweis = (page: Page) => page.getByTestId('abmarsch-hinweis');

async function plan(page: Page, felder: object, server: object = felder, weitere: object[] = []) {
	const amServer = { ...KONVOI, ...server };
	return planung(page, {
		'GET /api/convoys/': [{ ...KONVOI, ...felder }, ...weitere],
		[`GET /api/convoys/${CONVOY}`]: amServer,
		[`PUT /api/convoys/${CONVOY}`]: (req: { postDataJSON(): object }) => Object.assign(amServer, req.postDataJSON()),
	});
}
const puts = (aufrufe: { methode: string; koerper: unknown }[]) =>
	aufrufe.filter((a) => a.methode === 'PUT').map((a) => a.koerper);

test('Planung: nach der Startzeit erinnern, der Knopf aktiviert', async ({ page }) => {
	const aufrufe = await plan(page, { start_time: inMinuten(-5) });
	await expect(hinweis(page)).toContainText('Verlegung Nord');
	await hinweis(page).getByRole('button', { name: 'Konvoi aktivieren' }).click();
	await expect(hinweis(page)).toHaveCount(0);
	expect(puts(aufrufe)).toEqual([{ status: 'active' }]);
});

test('Planung: auch ein nicht gewählter Konvoi erinnert', async ({ page }) => {
	await plan(page, {}, {}, [{ ...KONVOI, id: 'c2', name: 'Verlegung Süd', start_time: inMinuten(-5) }]);
	await expect(hinweis(page)).toContainText('Verlegung Süd');
});

for (const [name, felder] of [
	['vor der Startzeit', { start_time: inMinuten(30) }],
	['nach über einem Tag', { start_time: inMinuten(-25 * 60) }],
	['bei aktivem Konvoi', { start_time: inMinuten(-5), status: 'active' }],
	['solange die Automatik noch dran ist', { start_time: inMinuten(0), auto_aktivieren: true }],
] as const) {
	test(`keine Erinnerung ${name}`, async ({ page }) => {
		await plan(page, felder);
		await page.waitForTimeout(500);
		await expect(hinweis(page)).toHaveCount(0);
	});
}

test('schon anderswo aktiviert: keine Erinnerung, der Status zieht nach', async ({ page }) => {
	await plan(page, { start_time: inMinuten(-5) }, { start_time: inMinuten(-5), status: 'active' });
	await tab(page, 'Export').click();
	await expect(page.getByTestId('konvoi-status')).toContainText('Aktiv');
	await expect(hinweis(page)).toHaveCount(0);
});

test('hat die Automatik nicht gegriffen, erinnert die Oberfläche', async ({ page }) => {
	await plan(page, { start_time: inMinuten(-5), auto_aktivieren: true });
	await expect(hinweis(page)).toBeVisible();
});

test('Automatik im Reiter Export schalten', async ({ page }) => {
	const aufrufe = await plan(page, { start_time: inMinuten(60) });
	await tab(page, 'Export').click();
	const haken = page.getByLabel(/Zur Startzeit automatisch aktivieren/);
	await haken.check();
	await expect(haken).toBeChecked();
	expect(puts(aufrufe)).toEqual([{ auto_aktivieren: true }]);
});

test('ohne Startzeit ist die Automatik gesperrt', async ({ page }) => {
	await plan(page, {});
	await tab(page, 'Export').click();
	await expect(page.getByLabel(/Zur Startzeit automatisch aktivieren/)).toBeDisabled();
});

test('beim Anlegen wählbar, sobald eine künftige Startzeit steht', async ({ page }) => {
	const aufrufe = await plan(page, {});
	await page.locator('.convoy-selector').getByRole('button', { name: '+ Neu' }).click();
	const dialog = page.getByRole('dialog', { name: 'Neuer Marschverband' });
	const haken = dialog.getByLabel('Zur Startzeit automatisch aktivieren');
	await expect(haken).toBeDisabled();
	await dialog.getByLabel('Name *').fill('Verlegung Ost');
	const start = inMinuten(24 * 60).slice(0, 16);
	await dialog.getByLabel('Startzeit (optional)').fill(start);
	await haken.check();
	await dialog.getByRole('button', { name: /Erstellen/ }).click();
	await expect.poll(() => aufrufe.find((a) => a.methode === 'POST' && a.pfad === '/api/convoys/')?.koerper)
		.toMatchObject({ start_time: start, auto_aktivieren: true });
});

test('Bearbeiten behält den gesetzten Haken', async ({ page }) => {
	const aufrufe = await plan(page, { start_time: inMinuten(60), auto_aktivieren: true });
	await page.getByRole('button', { name: '✎ Bearbeiten' }).click();
	const dialog = page.getByRole('dialog', { name: 'Marschverband bearbeiten' });
	await expect(dialog.getByLabel('Zur Startzeit automatisch aktivieren')).toBeChecked();
	await dialog.getByRole('button', { name: 'Speichern' }).click();
	await expect.poll(() => puts(aufrufe)[0]).toMatchObject({ auto_aktivieren: true });
});

for (const rolle of ['planer', 'beobachter'] as const) {
	test(`Tracking-Ansicht: ${rolle} ${rolle === 'planer' ? 'wird erinnert' : 'sieht keine Erinnerung'}`, async ({ page }) => {
		await blockExternal(page);
		await page.routeWebSocket(/\/api\/ws\//, () => {});
		await mockOrgPortal(page, { slug: 'ab-org', convoyId: 'c-ab', rolle });
		await page.route('**/api/convoys/c-ab', (route) => route.fulfill({
			json: { ...convoyPayload('c-ab'), status: 'planning', start_time: inMinuten(-5) },
		}));
		await page.goto('/o/ab-org/tracking/c-ab', { waitUntil: 'domcontentloaded' });
		await expect(page.getByTestId('konvoi-status')).toContainText('In Planung');
		if (rolle === 'planer') await expect(hinweis(page)).toBeVisible();
		else { await page.waitForTimeout(500); await expect(hinweis(page)).toHaveCount(0); }
	});
}
