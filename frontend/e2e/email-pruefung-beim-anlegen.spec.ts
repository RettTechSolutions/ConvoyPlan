import { test, expect, type Page, type Route } from '@playwright/test';
import { adminBereich, orgAdmin, ORG } from './kontextmenue-attrappe';

/**
 * Die Zusage: **ein Konto an einer Adresse, an die nichts ankommt, wird beim
 * Anlegen bemerkt — nicht als Bounce nach der Einladung.**
 *
 * Geprüft wird im Backend (`services/email_plausibel.py`, dieselbe Prüfung wie
 * beim Demo-Start). Hier geht es um das Formular: Der Hinweis steht am Feld
 * statt in der Fehlerleiste, der Vorschlag lässt sich übernehmen, und „trotzdem"
 * schickt dieselbe Adresse mit `email_bestaetigt` — eine ähnlich klingende
 * Domain kann echt sein.
 */

type Koerper = { email: string; email_bestaetigt?: boolean };

/** Beantwortet POST auf `pfad`: Tippfehler bei gmial.com, sonst angenommen. */
async function pruefendesBackend(page: Page, pfad: string, angelegt: unknown): Promise<Koerper[]> {
	const koerper: Koerper[] = [];
	await page.route(`**${pfad}`, async (route: Route) => {
		if (route.request().method() !== 'POST') return route.fallback();
		const body = route.request().postDataJSON() as Koerper;
		koerper.push(body);
		if (body.email.endsWith('@gmial.com') && !body.email_bestaetigt) {
			return route.fulfill({
				status: 422,
				json: {
					detail: {
						message: `Meintest du ${body.email.replace('gmial', 'gmail')}?`,
						reason: 'email',
						grund: 'tippfehler',
						vorschlag: body.email.replace('gmial', 'gmail'),
					},
				},
			});
		}
		return route.fulfill({ status: 201, json: angelegt });
	});
	return koerper;
}

const NEU = {
	id: 'u-neu', email: 'max@gmail.com', first_name: null, last_name: null, is_active: true,
	is_superadmin: false, is_demo: false, mfa_enabled: false, created_at: '2026-12-01T08:00:00Z', orgs: [],
};

test.describe('Superadmin · Benutzer anlegen', () => {
	async function formular(page: Page) {
		await adminBereich(page);
		const koerper = await pruefendesBackend(page, '/api/admin/users', NEU);
		await page.getByRole('button', { name: '+ Neu' }).click();
		await page.fill('#neuer-benutzer-email', 'max@gmial.com');
		await page.getByRole('button', { name: 'Anlegen', exact: true }).click();
		const hinweis = page.locator('#neuer-benutzer-email-hinweis');
		await expect(hinweis).toContainText('Meintest du max@gmail.com?');
		await expect(page.locator('#neuer-benutzer-email')).toHaveAttribute('aria-invalid', 'true');
		// Nicht in der allgemeinen Fehlerleiste.
		await expect(page.locator('.error-bar')).toHaveCount(0);
		return { koerper, hinweis };
	}

	test('Vorschlag übernehmen legt mit der korrigierten Adresse an', async ({ page }) => {
		const { koerper, hinweis } = await formular(page);
		await hinweis.getByRole('button', { name: 'Ja, max@gmail.com' }).click();
		await expect.poll(() => koerper.length).toBe(2);
		expect(koerper[1].email).toBe('max@gmail.com');
		expect(koerper[1].email_bestaetigt).toBeFalsy();
		await expect(hinweis).toHaveCount(0);
	});

	test('„Nein, trotzdem anlegen" schickt dieselbe Adresse bestätigt', async ({ page }) => {
		const { koerper, hinweis } = await formular(page);
		await hinweis.getByRole('button', { name: 'Nein, trotzdem anlegen' }).click();
		await expect.poll(() => koerper.length).toBe(2);
		expect(koerper[1]).toMatchObject({ email: 'max@gmial.com', email_bestaetigt: true });
	});
});

test.describe('Org-Admin · Mitglied einladen', () => {
	test('Hinweis am Feld, Vorschlag übernehmen lädt mit der korrigierten Adresse ein', async ({ page }) => {
		await orgAdmin(page);
		const koerper = await pruefendesBackend(page, `/api/organizations/${ORG}/members/invite`, NEU);

		await page.getByRole('button', { name: '+ Einladen' }).click();
		await page.fill('#einladen-email', 'max@gmial.com');
		await page.locator('.invite-row input[type="password"]').fill('ein-langes-passwort-123');
		await page.locator('.invite-row').getByRole('button', { name: 'Einladen', exact: true }).click();

		const hinweis = page.locator('#einladen-email-hinweis');
		await expect(hinweis).toContainText('Meintest du max@gmail.com?');
		await expect(page.locator('.error-bar')).toHaveCount(0);

		await hinweis.getByRole('button', { name: 'Ja, max@gmail.com' }).click();
		await expect.poll(() => koerper.length).toBe(2);
		expect(koerper[1].email).toBe('max@gmail.com');
	});

	test('„Nein, trotzdem einladen" schickt dieselbe Adresse bestätigt', async ({ page }) => {
		await orgAdmin(page);
		const koerper = await pruefendesBackend(page, `/api/organizations/${ORG}/members/invite`, NEU);

		await page.getByRole('button', { name: '+ Einladen' }).click();
		await page.fill('#einladen-email', 'max@gmial.com');
		await page.locator('.invite-row input[type="password"]').fill('ein-langes-passwort-123');
		await page.locator('.invite-row').getByRole('button', { name: 'Einladen', exact: true }).click();
		await page.getByRole('button', { name: 'Nein, trotzdem einladen' }).click();

		await expect.poll(() => koerper.length).toBe(2);
		expect(koerper[1]).toMatchObject({ email: 'max@gmial.com', email_bestaetigt: true });
	});
});
