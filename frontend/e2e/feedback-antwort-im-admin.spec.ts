import { test, expect, type Page } from '@playwright/test';
import { mockApi, GRUNDLAGE, BENUTZER, ORGS } from './kontextmenue-attrappe';

/**
 * Die Antwort an den Melder im Admin-Portal (Reiter „Meldungen"):
 * - sie ist ein eigenes Feld und geht als `antwort` hinaus — nie als interne
 *   Notiz, und die Notiz nie mit ihr (`services/melder_benachrichtigung.py`);
 * - das Portal sagt, was mit der Mail ist (vorgemerkt, gesendet, abbestellt …);
 * - selbst gehostet mailt niemand: dann gibt es weder Feld noch Zustand.
 */

function meldung(extra: Record<string, unknown> = {}) {
	return {
		id: 'm-1', kind: 'bug', title: 'Route rechnet nicht neu',
		description: 'Nach dem Speichern bleibt die alte Route stehen.',
		severity: 'normal', priority: 'normal', status: 'neu',
		org_id: null, org_slug: 'ff', org_name: 'FF Musterstadt', org_vorhanden: true,
		user_id: null, reporter_email: 'melder@example.org', reporter_name: 'Max Melder', reporter_role: 'planer',
		is_demo: false, page_url: null, user_agent: null, app_version: null, viewport: null,
		has_screenshot: false, screenshot_bytes: null, herkunft: null, weiterleitung: null,
		admin_note: 'intern', antwort: null, benachrichtigen: true, benachrichtigung: 'keine',
		benachrichtigung_faellig_at: null, benachrichtigt_at: null,
		handled_by_email: null, handled_at: null,
		created_at: '2026-12-01T09:00:00Z', updated_at: '2026-12-01T09:00:00Z',
		...extra,
	};
}

const STATS = { gesamt: 1, offen: 1, bugs_offen: 1, features_offen: 0, kritisch_offen: 0, neu_7_tage: 1, je_status: { neu: 1 } };

async function meldungOeffnen(page: Page, m: Record<string, unknown>, nachPatch: Record<string, unknown> = m) {
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/admin/feedback': [m],
		'GET /api/admin/feedback/stats': STATS,
		'PATCH /api/admin/feedback/m-1': nachPatch,
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await page.locator('.tab', { hasText: 'Meldungen' }).click();
	await page.locator('.meldungs-zeile', { hasText: 'Route rechnet nicht neu' }).click();
	return aufrufe;
}

test('Antwort geht als eigenes Feld hinaus, nicht als Notiz', async ({ page }) => {
	const aufrufe = await meldungOeffnen(page, meldung(), meldung({ antwort: 'Behoben in 2026.12', benachrichtigung: 'vorgemerkt', benachrichtigung_faellig_at: '2026-12-04T10:05:00Z' }));
	await page.getByLabel('Antwort an den Melder').fill('Behoben in 2026.12');
	await page.getByRole('button', { name: 'Antwort speichern' }).click();
	await expect.poll(() => aufrufe.filter((a) => a.methode === 'PATCH').map((a) => a.koerper)).toEqual([
		{ antwort: 'Behoben in 2026.12' },
	]);
	await expect(page.locator('[data-benachrichtigung]')).toHaveAttribute('data-benachrichtigung', 'vorgemerkt');
});

test('die Notiz geht ohne die Antwort hinaus', async ({ page }) => {
	const aufrufe = await meldungOeffnen(page, meldung());
	await page.getByLabel('Antwort an den Melder').fill('noch nicht gespeichert');
	await page.getByRole('button', { name: 'Notiz speichern' }).click();
	await expect.poll(() => aufrufe.filter((a) => a.methode === 'PATCH').map((a) => a.koerper)).toEqual([
		{ admin_note: 'intern' },
	]);
});

test('Zustand der Benachrichtigung wird genannt', async ({ page }) => {
	await meldungOeffnen(page, meldung({ benachrichtigung: 'vorgemerkt', benachrichtigung_faellig_at: '2026-12-04T10:05:00Z' }));
	await expect(page.locator('[data-benachrichtigung]')).toContainText('Mail geht um');

	await page.goto('about:blank');
	await meldungOeffnen(page, meldung({ benachrichtigung: 'abbestellt', benachrichtigen: false }));
	await expect(page.locator('[data-benachrichtigung]')).toContainText('möchte keine E-Mail');
});

test('selbst gehostet kein Antwortfeld', async ({ page }) => {
	await meldungOeffnen(page, meldung({ benachrichtigung: 'aus' }));
	await expect(page.getByText('Interne Notiz')).toBeVisible();
	await expect(page.getByLabel('Antwort an den Melder')).toHaveCount(0);
	await expect(page.locator('[data-benachrichtigung]')).toHaveCount(0);
});

test('aufgegeben ist ein Versandproblem, keine falsche Adresse', async ({ page }) => {
	// Nach einer Woche SMTP-Fehlern aufgegeben: die Adresse kann stimmen.
	await meldungOeffnen(page, meldung({ benachrichtigung: 'aufgegeben' }));
	const zeile = page.locator('[data-benachrichtigung]');
	await expect(zeile).toContainText('Mailserver');
	await expect(zeile).not.toContainText('nicht zustellbar');

	await page.goto('about:blank');
	await meldungOeffnen(page, meldung({ benachrichtigung: 'unzustellbar' }));
	await expect(page.locator('[data-benachrichtigung]')).toContainText('nicht zustellbar');
});

test('ungespeicherte Antwort: Hinweis, und Schließen fragt nach', async ({ page }) => {
	await meldungOeffnen(page, meldung());
	await expect(page.locator('[data-ungespeichert]')).toHaveCount(0);
	await page.getByLabel('Antwort an den Melder').fill('Wird behoben');
	await expect(page.locator('[data-ungespeichert]')).toBeVisible();

	// Abbrechen: alles bleibt, wie es war.
	page.once('dialog', (d) => d.dismiss());
	await page.getByTitle('Schließen').click();
	await expect(page.getByLabel('Antwort an den Melder')).toHaveValue('Wird behoben');

	// Bestätigen: verworfen.
	page.once('dialog', (d) => d.accept());
	await page.getByTitle('Schließen').click();
	await expect(page.getByLabel('Antwort an den Melder')).toHaveCount(0);
});

test('ungespeicherte Antwort: Wechsel zu einer anderen Meldung fragt nach', async ({ page }) => {
	const zweite = meldung({ id: 'm-2', title: 'Karte bleibt grau' });
	await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/admin/feedback': [meldung(), zweite],
		'GET /api/admin/feedback/stats': STATS,
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await page.locator('.tab', { hasText: 'Meldungen' }).click();
	await page.locator('.meldungs-zeile', { hasText: 'Route rechnet nicht neu' }).click();
	await page.getByLabel('Antwort an den Melder').fill('Halb geschrieben');

	let frage = '';
	page.once('dialog', (d) => { frage = d.message(); d.dismiss(); });
	await page.locator('.meldungs-zeile', { hasText: 'Karte bleibt grau' }).click();
	expect(frage).toContain('nicht gespeichert');
	await expect(page.locator('.d-kopf h3')).toContainText('Route rechnet nicht neu');
	await expect(page.getByLabel('Antwort an den Melder')).toHaveValue('Halb geschrieben');
});

test('gespeicherte Antwort: kein Hinweis, Schließen ohne Rückfrage', async ({ page }) => {
	await meldungOeffnen(page, meldung(), meldung({ antwort: 'Behoben', benachrichtigung: 'vorgemerkt', benachrichtigung_faellig_at: '2026-12-04T10:05:00Z' }));
	await page.getByLabel('Antwort an den Melder').fill('Behoben');
	await page.getByRole('button', { name: 'Antwort speichern' }).click();
	await expect(page.locator('[data-benachrichtigung]')).toHaveAttribute('data-benachrichtigung', 'vorgemerkt');
	await expect(page.locator('[data-ungespeichert]')).toHaveCount(0);

	let gefragt = false;
	page.on('dialog', (d) => { gefragt = true; d.accept(); });
	await page.getByTitle('Schließen').click();
	await expect(page.getByLabel('Antwort an den Melder')).toHaveCount(0);
	expect(gefragt).toBe(false);
});

// Der Wortlaut der Mail an den Melder ist eine Vorlage wie die übrigen
// (`feedback_status`, routes/email_template.py) — und steht nur dort, wo gemailt wird.
async function meldungenMitBetriebsart(page: Page, betriebsart: string) {
	await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/admin/feedback': [meldung()],
		'GET /api/admin/feedback/stats': STATS,
		'GET /api/admin/funktionen': { betriebsart, plaene: betriebsart === 'hosting', module: true, kartengebiet: true },
		'GET /api/admin/email-templates/feedback_status': {
			kind: 'feedback_status', label: 'Stand einer Meldung', description: 'Geht an den Melder.',
			subject: 'Ihre Meldung: {titel}', html: '<p>{gruss}</p>', is_custom: false,
			placeholders: ['gruss', 'titel', 'status_block', 'antwort_block', 'kennung'],
		},
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await page.locator('.tab', { hasText: 'Meldungen' }).click();
	await expect(page.locator('.meldungs-zeile', { hasText: 'Route rechnet nicht neu' })).toBeVisible();
}

test('Hosting-Server: die Vorlage der Melder-Mail steht im Reiter Meldungen', async ({ page }) => {
	await meldungenMitBetriebsart(page, 'hosting');
	await expect(page.getByText('E-Mail-Vorlage: Stand einer Meldung')).toBeVisible();
});

test('selbst gehostet: keine Vorlage für eine Mail, die nie verschickt wird', async ({ page }) => {
	await meldungenMitBetriebsart(page, 'selfhost');
	await expect(page.getByText('E-Mail-Vorlage: Stand einer Meldung')).toHaveCount(0);
});
