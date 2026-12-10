import { test, expect, type Page } from '@playwright/test';

/**
 * Die TOTP-Einrichtung (`TotpEinrichtung.svelte`) steht im Konto-Reiter der
 * Planung, im Admin-Portal und im Dialog „Konto absichern“ — eine Komponente,
 * früher zwei Kopien. Zwei Zusagen:
 *  - wer einrichtet, sieht QR-Code und Geheimnis, und der eingegebene Code geht
 *    unverändert an `POST /api/auth/mfa/confirm`;
 *  - mit `nurEinrichten` (im Dialog) gibt es keinen Weg zum Deaktivieren.
 */

const HUELLE = 'http://localhost:4174/?k=totp';

const aufrufe = (page: Page) =>
	page.evaluate(() => (window as unknown as { __mfaAufrufe?: { name: string; body: unknown }[] }).__mfaAufrufe ?? []);

test('einrichten zeigt QR und Geheimnis und aktiviert mit dem Code', async ({ page }) => {
	await page.goto(HUELLE);
	await page.getByRole('button', { name: 'MFA einrichten' }).click();
	await expect(page.getByRole('img', { name: 'QR-Code für die Authenticator-App' })).toBeVisible();
	await expect(page.getByText('JBSWY3DPEHPK3PXP')).toBeVisible();
	await page.getByPlaceholder('000000').fill('123456');
	await page.getByRole('button', { name: 'Bestätigen' }).click();
	await expect(page.getByText('MFA erfolgreich aktiviert.')).toBeVisible();
	expect(await aufrufe(page)).toContainEqual({ name: 'confirm', body: { code: '123456' } });
	await expect(page.getByTestId('totp-aktiviert-gemeldet')).toHaveText('1');
});

test('aktives MFA lässt sich in der Kontoverwaltung deaktivieren', async ({ page }) => {
	await page.goto(`${HUELLE}&aktiv=1`);
	await expect(page.getByText('Aktiv ✓')).toBeVisible();
	await expect(page.getByRole('button', { name: 'Deaktivieren' })).toBeVisible();
});

test('nurEinrichten bietet kein Deaktivieren', async ({ page }) => {
	await page.goto(`${HUELLE}&aktiv=1&nur=1`);
	await expect(page.getByText('Aktiv ✓')).toBeVisible();
	await expect(page.getByRole('button', { name: 'Deaktivieren' })).toHaveCount(0);
});

test('ist MFA inzwischen anderswo aktiviert, zeigt die Karte den neuen Stand', async ({ page }) => {
	// Im Admin-Portal liegt die Karte unter dem Dialog „Konto absichern“ und hat
	// ihren Status vor dessen Einrichtung geladen. Der Server antwortet dann 409.
	await page.goto(`${HUELLE}&anderswo=1`);
	await expect(page.getByText('Nicht aktiv')).toBeVisible();
	await page.getByRole('button', { name: 'MFA einrichten' }).click();
	await expect(page.getByText('Aktiv ✓')).toBeVisible();
	await expect(page.getByRole('button', { name: 'MFA einrichten' })).toHaveCount(0);
});
