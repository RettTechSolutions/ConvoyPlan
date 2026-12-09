import { test, expect, type Page, type Request } from '@playwright/test';
import { BENUTZER, CONVOY, ELW, GRUNDLAGE, HLF, KONVOI, MTW, ORGS, SLUG, ich, mockApi, planung, type Aufruf } from './kontextmenue-attrappe';
import { konvoiFahrzeug, mockOrgPortal } from './fixtures';

/**
 * Der Dialog „Konto absichern“ (`ZweiterFaktorDialog.svelte`): Konten ohne TOTP
 * und ohne Passkey bekommen ihn nach dem Login. Ob er fällig ist, sagt der
 * Server in `/api/auth/me` (`zweiter_faktor.hinweis_faellig`,
 * `backend/app/services/zweiter_faktor.py`). Zusagen, die man einem
 * Bildschirmfoto nicht ansieht:
 *  - er erscheint nur in Planung, Org-Admin und Admin — nie in der
 *    Tracking-Ansicht, dort schaut jemand im Einsatz drauf;
 *  - ohne das Feld (älterer Server) erscheint nichts;
 *  - nur „Später erinnern“ stellt am Server zurück, Escape und ✕ nicht —
 *    und ein gescheitertes Zurückstellen hält den Dialog nicht fest.
 */

const FAELLIG = { vorhanden: false, totp: false, passkeys: 0, hinweis_faellig: true };
const SPAETER = '/api/auth/zweiter-faktor/spaeter';

const mitFaktor = (zf: object | undefined) => (req: Request) => {
	const me = ich(req) as Record<string, unknown>;
	return zf ? { ...me, zweiter_faktor: zf } : me;
};

const dialog = (page: Page) => page.getByRole('dialog', { name: 'Konto absichern' });
const spaeter = (aufrufe: Aufruf[]) => aufrufe.filter((a) => a.pfad === SPAETER);

test('erscheint in der Planung, wenn der Hinweis fällig ist', async ({ page }) => {
	await planung(page, { 'GET /api/auth/me': mitFaktor(FAELLIG) });
	await expect(dialog(page)).toBeVisible();
	await expect(dialog(page)).toContainText('nur mit einem Passwort');
});

test('erscheint auch im Admin-Bereich', async ({ page }) => {
	await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/auth/me': mitFaktor(FAELLIG),
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await expect(dialog(page)).toBeVisible();
});

test('erscheint nicht ohne das Feld (älterer Server)', async ({ page }) => {
	await planung(page);
	await expect(dialog(page)).toHaveCount(0);
});

test('erscheint nicht, wenn der Hinweis nicht fällig ist', async ({ page }) => {
	await planung(page, { 'GET /api/auth/me': mitFaktor({ ...FAELLIG, vorhanden: true, totp: true, hinweis_faellig: false }) });
	await expect(dialog(page)).toHaveCount(0);
});

test('erscheint nicht in der Tracking-Ansicht', async ({ page }) => {
	const SLUG = 'zf-org';
	await page.routeWebSocket(/\/api\/ws\//, () => {});
	await mockOrgPortal(page, {
		slug: SLUG, convoyId: 'c-zf', zweiterFaktor: FAELLIG,
		fahrzeuge: [konvoiFahrzeug({ position: 1, vehicle: { id: 'v1', name: 'LF 10' } })],
	});
	await page.goto(`/o/${SLUG}/tracking/c-zf`, { waitUntil: 'domcontentloaded' });
	await expect(page.getByRole('combobox', { name: 'Meine Position' })).toBeVisible();
	await expect(dialog(page)).toHaveCount(0);
});

test('„Später erinnern“ stellt am Server zurück und schließt', async ({ page }) => {
	const aufrufe = await planung(page, { 'GET /api/auth/me': mitFaktor(FAELLIG) });
	await dialog(page).getByRole('button', { name: 'Später erinnern' }).click();
	await expect(dialog(page)).toHaveCount(0);
	expect(spaeter(aufrufe)).toHaveLength(1);
	expect(spaeter(aufrufe)[0].methode).toBe('POST');
});

test('Escape schließt nur für diese Sitzung, ohne Aufruf', async ({ page }) => {
	const aufrufe = await planung(page, { 'GET /api/auth/me': mitFaktor(FAELLIG) });
	await expect(dialog(page)).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(dialog(page)).toHaveCount(0);
	expect(spaeter(aufrufe)).toHaveLength(0);
});

test('✕ schließt ebenfalls ohne Aufruf', async ({ page }) => {
	const aufrufe = await planung(page, { 'GET /api/auth/me': mitFaktor(FAELLIG) });
	await dialog(page).getByRole('button', { name: 'Schließen' }).click();
	await expect(dialog(page)).toHaveCount(0);
	expect(spaeter(aufrufe)).toHaveLength(0);
});

test('scheitert das Zurückstellen, schließt der Dialog trotzdem', async ({ page }) => {
	await planung(page, { 'GET /api/auth/me': mitFaktor(FAELLIG) });
	await page.route(`**${SPAETER}`, (r) => r.fulfill({ status: 500, json: { detail: 'kaputt' } }));
	await dialog(page).getByRole('button', { name: 'Später erinnern' }).click();
	await expect(dialog(page)).toHaveCount(0);
});

test('Authenticator-App im Dialog einrichten, dann „Fertig“', async ({ page }) => {
	const aufrufe = await planung(page, {
		'GET /api/auth/me': mitFaktor(FAELLIG),
		'GET /api/auth/mfa/status': { mfa_enabled: false },
		'POST /api/auth/mfa/setup': {
			secret: 'JBSWY3DPEHPK3PXP',
			provisioning_uri: 'otpauth://totp/ConvoyPlan:admin@example.org?secret=JBSWY3DPEHPK3PXP&issuer=ConvoyPlan',
		},
		'POST /api/auth/mfa/confirm': { status: 'MFA aktiviert' },
	});
	const d = dialog(page);
	await d.getByRole('button', { name: /Authenticator-App/ }).click();
	await d.getByRole('button', { name: 'MFA einrichten' }).click();
	await expect(d.getByRole('img', { name: 'QR-Code für die Authenticator-App' })).toBeVisible();
	await d.getByPlaceholder('000000').fill('654321');
	await d.getByRole('button', { name: 'Bestätigen' }).click();
	await expect(d).toContainText('Dein Konto ist jetzt abgesichert');
	await d.getByRole('button', { name: 'Fertig' }).click();
	await expect(d).toHaveCount(0);
	expect(aufrufe.find((a) => a.pfad === '/api/auth/mfa/confirm')?.koerper).toEqual({ code: '654321' });
	expect(spaeter(aufrufe)).toHaveLength(0);
});

test('ohne Passkey-Unterstützung im Browser nur die Authenticator-App', async ({ page }) => {
	await page.addInitScript(() => {
		// @ts-expect-error — der Browser kennt hier keine Passkeys
		delete window.PublicKeyCredential;
	});
	await planung(page, { 'GET /api/auth/me': mitFaktor(FAELLIG) });
	await expect(dialog(page).getByRole('button', { name: /Authenticator-App/ })).toBeVisible();
	await expect(dialog(page).getByRole('button', { name: /Passkey/ })).toHaveCount(0);
});

test('mit Passkey-Unterstützung wird der Passkey empfohlen', async ({ page }) => {
	await planung(page, { 'GET /api/auth/me': mitFaktor(FAELLIG) });
	await expect(dialog(page).getByRole('button', { name: /Passkey \(empfohlen\)/ })).toBeVisible();
});

test('beim ersten Besuch wartet er, bis das Einführungs-Tutorial zu ist', async ({ page }) => {
	// Ohne `planung()`: die setzt das Tutorial als gesehen.
	await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/auth/me': mitFaktor(FAELLIG),
		'GET /api/vehicles/': [HLF, MTW, ELW],
		'GET /api/convoys/': [KONVOI],
		[`GET /api/convoys/${CONVOY}`]: KONVOI,
		[`GET /api/convoys/${CONVOY}/route`]: null,
		'GET /api/organizations/': [],
	});
	await page.goto(`/o/${SLUG}/plan`, { waitUntil: 'domcontentloaded' });
	const tour = page.getByRole('button', { name: 'Überspringen ✕' });
	await expect(tour).toBeVisible();
	await expect(dialog(page)).toHaveCount(0);
	await tour.click();
	await expect(dialog(page)).toBeVisible();
});
