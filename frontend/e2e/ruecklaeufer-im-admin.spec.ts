import { test, expect, type Page } from '@playwright/test';
import { mockApi, GRUNDLAGE, BENUTZER, ORGS } from './kontextmenue-attrappe';

/**
 * Die Zusagen der Karte „Rückläufer (IMAP)" im Admin-Portal:
 * - man sieht, welche Adressen gesperrt sind und warum, und kann eine entsperren;
 * - man sieht, wann zuletzt gelesen wurde — und ob es scheiterte;
 * - das Passwort geht nur mit, wenn jemand eines eintippt (leer = behalten);
 * - ältere Rückläufer (ohne Kennzeichen) sperrt erst die Auswahl nach der Vorschau,
 *   nie das Durchsuchen selbst, und eine schon gesperrte Adresse geht nicht mit.
 */

const SPERRE = {
	id: 's-1', email: 'max.musterman@gmail.com', status: '5.1.1',
	diagnose: 'The email account that you tried to reach does not exist.',
	erstmals_at: '2026-11-22T09:00:00Z', zuletzt_at: '2026-11-22T09:00:00Z', anzahl: 2,
};

function imap(extra: Record<string, unknown> = {}) {
	return {
		host: 'imap.example.org', port: 993, username: '', password_set: false, use_tls: 'ssl',
		folder: 'INBOX', configured: true, letzter_lauf: '2026-12-01T09:00:00Z', letzter_fehler: null,
		letzte_sperren: 0, ...extra,
	};
}

async function systemReiter(page: Page, antworten: Record<string, unknown> = {}) {
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/admin/settings/imap': imap(),
		'GET /api/admin/email-sperren': [SPERRE],
		...antworten,
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	// „System" und nicht „Systemübersicht".
	await page.locator('.tab', { hasText: /^System(?!übersicht)/ }).click();
	const karte = page.locator('.section', { hasText: 'Rückläufer (IMAP)' });
	await expect(karte).toBeVisible();
	// Am Telefon startet die Karte zu; hier am Schreibtisch offen.
	return { aufrufe, karte };
}

test('gesperrte Adresse mit Grund, Entsperren fragt nach und schickt DELETE', async ({ page }) => {
	const { aufrufe, karte } = await systemReiter(page);

	await expect(karte.locator('.kopf-status')).toHaveText('1 gesperrt');
	const zeile = karte.getByRole('row', { name: /max\.musterman@gmail\.com/ });
	await expect(zeile).toContainText('5.1.1');
	await expect(zeile).toContainText('does not exist');
	await expect(zeile).toContainText('(2×)');

	page.once('dialog', (d) => d.dismiss());
	await zeile.getByRole('button', { name: 'Entsperren' }).click();
	expect(aufrufe.filter((a) => a.methode === 'DELETE')).toEqual([]);

	page.once('dialog', (d) => d.accept());
	await zeile.getByRole('button', { name: 'Entsperren' }).click();
	await expect.poll(() => aufrufe.filter((a) => a.methode === 'DELETE')).toEqual([
		{ methode: 'DELETE', pfad: '/api/admin/email-sperren/s-1', koerper: null },
	]);
	await expect(zeile).toHaveCount(0);
});

test('ein gescheiterter Abruf steht in der Karte', async ({ page }) => {
	const { karte } = await systemReiter(page, {
		'GET /api/admin/settings/imap': imap({ letzter_fehler: 'IMAP: [AUTHENTICATIONFAILED] Invalid credentials' }),
	});
	await expect(karte.locator('.imap-stand')).toContainText('fehlgeschlagen');
	await expect(karte.locator('.imap-stand')).toContainText('AUTHENTICATIONFAILED');
});

test('„Jetzt abrufen" sagt, was es gefunden hat', async ({ page }) => {
	const { karte } = await systemReiter(page, {
		'POST /api/admin/settings/imap/abrufen': { gesperrt: 3 },
	});
	await karte.getByRole('button', { name: 'Jetzt abrufen' }).click();
	await expect(karte.locator('.success-bar')).toContainText('3 Adressen gesperrt');
});

test('Speichern ohne neues Passwort schickt es leer — das Backend behält das alte', async ({ page }) => {
	const { aufrufe, karte } = await systemReiter(page, {
		'GET /api/admin/settings/imap': imap({ password_set: true, username: 'postfach' }),
	});
	await karte.locator('#imap-host').fill('imap.neu.example');
	await karte.getByRole('button', { name: 'Speichern' }).click();
	await expect.poll(() => aufrufe.find((a) => a.methode === 'PUT')?.koerper).toEqual({
		host: 'imap.neu.example', port: 993, username: 'postfach', password: '', use_tls: 'ssl', folder: 'INBOX',
	});
});

test('Altbestand: Durchsuchen sperrt nichts, gesperrt wird nur die Auswahl', async ({ page }) => {
	const { aufrufe, karte } = await systemReiter(page, {
		'POST /api/admin/settings/imap/altbestand': [
			{ email: 'konto.tippfehler@gmail.com', status: '5.1.1', diagnose: 'user unknown',
			  zuletzt: '2026-11-22T09:00:00Z', anzahl: 2, bekannt_als: ['konto'], schon_gesperrt: false },
			{ email: 'demo@gmx.example', status: '5.1.1', diagnose: null,
			  zuletzt: '2026-11-12T09:00:00Z', anzahl: 1, bekannt_als: ['demo'], schon_gesperrt: false },
			{ email: SPERRE.email, status: '5.1.1', diagnose: null,
			  zuletzt: '2026-10-03T09:00:00Z', anzahl: 1, bekannt_als: ['demo'], schon_gesperrt: true },
		],
		'POST /api/admin/settings/imap/altbestand/sperren': { gesperrt: 1, adressen: ['konto.tippfehler@gmail.com'] },
	});
	const bereich = karte.getByTestId('altbestand');
	await bereich.locator('summary').click();
	await bereich.getByRole('button', { name: 'Postfach durchsuchen' }).click();

	await expect(bereich.getByRole('row', { name: /konto\.tippfehler/ })).toContainText('Konto');
	await expect(bereich.getByRole('row', { name: /demo@gmx/ })).toContainText('Demo-Anfrage');
	await expect(bereich.getByRole('checkbox', { name: `${SPERRE.email} sperren` })).toBeDisabled();
	expect(aufrufe.filter((a) => a.pfad.endsWith('/altbestand/sperren'))).toEqual([]);

	await bereich.getByRole('checkbox', { name: 'demo@gmx.example sperren' }).uncheck();
	await bereich.getByRole('button', { name: 'Ausgewählte sperren' }).click();
	await expect.poll(() => aufrufe.find((a) => a.pfad.endsWith('/altbestand/sperren'))?.koerper).toEqual({
		adressen: ['konto.tippfehler@gmail.com'],
	});
	await expect(karte.locator('.success-bar')).toContainText('1 Adresse aus dem Altbestand gesperrt');
});
