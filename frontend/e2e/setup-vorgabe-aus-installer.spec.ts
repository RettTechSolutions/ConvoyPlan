import { test, expect, type Page } from '@playwright/test';
import { mockApi } from './kontextmenue-attrappe';

// Der Setup-Assistent übernimmt, was der Installer abgefragt hat
// (`vorgabe` in `GET /api/setup/status`). Zusagen:
//
// - **Die interne CA bleibt gewählt.** Wer im Installer „Server ohne Internet"
//   angab, bekam im Assistenten Let's Encrypt vorausgewählt; ein Klick auf
//   „Weiter" hieß: kein Zertifikat, Instanz nicht erreichbar.
// - **Abgeschickt wird, was dasteht** — Domain und Modus aus dem Installer
//   landen im Körper von `POST /api/setup`.
// - **Ein Vorschlag, kein Zwang.** Was der Mensch ändert, gilt.

const VORGABE = {
	setup_required: true,
	vorgabe: { domain: 'convoy.intern.example', acme_email: 'it@example.org', tls_mode: 'internal' },
};

async function zumServerSchritt(page: Page) {
	await page.getByPlaceholder('admin@example.com').first().fill('admin@example.org');
	await page.getByPlaceholder('Mindestens 8 Zeichen').fill('geheim-und-lang-genug');
	await page.getByPlaceholder('Passwort wiederholen').fill('geheim-und-lang-genug');
	await page.getByRole('button', { name: 'Weiter →' }).click();
	await expect(page.getByRole('heading', { name: 'Server konfigurieren' })).toBeVisible();
}

test('Domain und interne CA aus dem Installer stehen im Assistenten', async ({ page }) => {
	const aufrufe = await mockApi(page, {
		'GET /api/setup/status': VORGABE,
		'POST /api/setup': {},
	});
	const status = page.waitForResponse((r) => new URL(r.url()).pathname === '/api/setup/status');
	await page.goto('/setup');
	await status;
	await zumServerSchritt(page);

	await expect(page.getByPlaceholder('convoy.example.com')).toHaveValue('convoy.intern.example');
	const intern = page.locator('input[type=radio][value=internal]');
	await expect(intern).toBeChecked();
	await expect(page.getByTestId('tls-vorgabe')).toContainText('interne Zertifizierungsstelle');
	// Der Hinweis sagt, woher die Wurzel kommt — sonst warnt jeder Browser ohne Ausweg.
	await expect(page.getByText('/data/caddy/pki/authorities/local/root.crt')).toBeVisible();

	await page.getByRole('button', { name: 'Weiter →' }).click();
	// Schritt 3 (Branding) lässt sich mit den Vorgaben abschicken.
	await page.getByRole('button', { name: 'Überspringen' }).click();
	await expect.poll(() => aufrufe.find((a) => a.pfad === '/api/setup')?.koerper).toMatchObject({
		domain: 'convoy.intern.example',
		tls_mode: 'internal',
		acme_email: 'it@example.org',
	});
});

test('eine andere Wahl im Assistenten gilt', async ({ page }) => {
	await mockApi(page, { 'GET /api/setup/status': VORGABE });
	const status = page.waitForResponse((r) => new URL(r.url()).pathname === '/api/setup/status');
	await page.goto('/setup');
	await status;
	await zumServerSchritt(page);

	await page.locator('input[type=radio][value=letsencrypt]').check();
	await expect(page.locator('input[type=radio][value=letsencrypt]')).toBeChecked();
	// Der Hinweis auf die Wahl im Installer bleibt, damit die Abweichung auffällt.
	await expect(page.getByTestId('tls-vorgabe')).toBeVisible();
});

test('ohne Vorgabe bleibt es bei Let\'s Encrypt und leerer Domain', async ({ page }) => {
	await mockApi(page, { 'GET /api/setup/status': { setup_required: true } });
	const status = page.waitForResponse((r) => new URL(r.url()).pathname === '/api/setup/status');
	await page.goto('/setup');
	await status;
	await zumServerSchritt(page);

	await expect(page.getByPlaceholder('convoy.example.com')).toHaveValue('');
	await expect(page.locator('input[type=radio][value=letsencrypt]')).toBeChecked();
	await expect(page.getByTestId('tls-vorgabe')).toHaveCount(0);
});
