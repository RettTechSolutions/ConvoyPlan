import { test, expect, type Page } from '@playwright/test';
import { blockExternal } from './fixtures';

/**
 * Die Zusage: **der Demo-Einstieg ist ohne Anmeldung erreichbar.**
 *
 * Genau daran scheiterte er. Der Wächter im Wurzel-Layout schickt jeden
 * nicht angemeldeten Aufruf eines nicht-öffentlichen Pfades auf `/admin`, und
 * `/demo` stand nicht auf der Liste der öffentlichen Pfade. Wer die Demo
 * wollte, landete auf der Anmeldemaske — der einen Seite, an der er sich
 * mangels Zugang gerade nicht anmelden kann.
 *
 * Auffallen konnte das nirgends: die Demo-Seite selbst ist fehlerfrei, sie
 * wird nur nie erreicht. Sichtbar wird der Fehler erst im Zusammenspiel mit
 * dem Layout darüber — also genau so, wie dieser Test die Seite öffnet: als
 * echter Seitenaufbau einer Sitzung, die es nicht gibt.
 */

type Instanz = {
	/** Die Pfade, die das Hauptfenster angesteuert hat — `goto()` des Wächters
	 *  navigiert im selben Dokument und ist im Ergebnis nicht von einem
	 *  regulären Seitenwechsel zu unterscheiden. */
	pfade: string[];
	/** Ob der Wächter die Sitzung schon erfragt hat. Erst danach entscheidet er. */
	sitzungGeprueft: () => boolean;
};

/** Eine Instanz ohne jede Sitzung: `/api/auth/me` antwortet mit 401. */
async function ohneAnmeldung(page: Page, opts: { demoAn?: boolean } = {}): Promise<Instanz> {
	await blockExternal(page);
	await page.route('**/api/branding**', (route) => route.fulfill({ json: {} }));
	await page.route('**/api/setup/status', (route) => route.fulfill({ json: { setup_required: false } }));
	await page.route('**/api/auth/demo-status', (route) =>
		route.fulfill({ json: { enabled: opts.demoAn ?? true, session_hours: 24 } }),
	);
	await page.route('**/api/auth/demo-followup/unsubscribe', (route) =>
		route.fulfill({ json: { status: 'ok' } }),
	);

	let geprueft = false;
	await page.route('**/api/auth/me**', (route) => {
		geprueft = true;
		route.fulfill({ status: 401, json: { detail: 'Not authenticated' } });
	});

	const pfade: string[] = [];
	page.on('framenavigated', (frame) => {
		if (frame === page.mainFrame()) pfade.push(new URL(frame.url()).pathname);
	});

	return { pfade, sitzungGeprueft: () => geprueft };
}

/**
 * Wartet, bis der Wächter entschieden haben *kann*: Sitzungsprüfung beantwortet
 * plus Nachlauf. Ohne den Nachlauf liefe der Test dem Redirect davon und wäre
 * grün, obwohl er gleich käme.
 */
async function wächterHatEntschieden(instanz: Instanz) {
	await expect.poll(instanz.sitzungGeprueft).toBe(true);
	await new Promise((fertig) => setTimeout(fertig, 500));
}

test.describe('Demo-Einstieg ohne Anmeldung', () => {
	test('/demo zeigt das Formular statt der Anmeldemaske', async ({ page }) => {
		const instanz = await ohneAnmeldung(page);

		await page.goto('/demo', { waitUntil: 'domcontentloaded' });

		await expect(page.locator('.status')).toHaveText('Demo starten');
		await expect(page.locator('#demo-email')).toBeVisible();

		await wächterHatEntschieden(instanz);
		expect(instanz.pfade).not.toContain('/admin');
		expect(new URL(page.url()).pathname).toBe('/demo');
	});

	test('auch die abgeschaltete Demo sagt das, statt umzuleiten', async ({ page }) => {
		// Die Absage gehört der Demo-Seite. Wer hier auf /admin landete, wüsste
		// nicht einmal, woran er ist.
		const instanz = await ohneAnmeldung(page, { demoAn: false });

		await page.goto('/demo', { waitUntil: 'domcontentloaded' });

		await expect(page.locator('.error')).toContainText('nicht verfügbar');

		await wächterHatEntschieden(instanz);
		expect(instanz.pfade).not.toContain('/admin');
	});

	test('der Abmeldelink aus der E-Mail führt nicht auf die Anmeldung', async ({ page }) => {
		// Wer abbestellt, hat keine Sitzung — das ist der Normalfall dieses
		// Links und nicht die Ausnahme.
		const instanz = await ohneAnmeldung(page);

		await page.goto('/demo/abmelden?token=abc123', { waitUntil: 'domcontentloaded' });

		await expect(page.locator('.status')).toHaveText('Abgemeldet');

		await wächterHatEntschieden(instanz);
		expect(instanz.pfade).not.toContain('/admin');
	});
});

/**
 * Die Zusage: **eine Adresse, an die die Nachfrage-Mail nie ankäme, wird am
 * Formular korrigiert — nicht Tage später als Bounce im Absenderpostfach.**
 *
 * Abgewiesen wird im Backend (`services/email_plausibel.py`). Hier geht es um
 * das, was der Besucher davon hat: Er bleibt im Formular, sieht den Grund und
 * bei einem vermuteten Tippfehler den Vorschlag — und kann ihn ausschlagen,
 * denn `gnx.de` könnte echt sein.
 */
test.describe('Demo-Start mit unplausibler Adresse', () => {
	type Aufruf = { email: string; email_bestaetigt?: boolean };

	async function mitPruefung(page: Page): Promise<Aufruf[]> {
		await ohneAnmeldung(page);
		const aufrufe: Aufruf[] = [];
		await page.route('**/api/auth/demo-session', async (route) => {
			const body = route.request().postDataJSON() as Aufruf;
			aufrufe.push(body);
			if (body.email === 'max@gmial.com' || (body.email === 'max@gnx.de' && !body.email_bestaetigt)) {
				const vorschlag = body.email === 'max@gmial.com' ? 'max@gmail.com' : 'max@gmx.de';
				await route.fulfill({
					status: 422,
					json: {
						detail: {
							message: `Meintest du ${vorschlag}?`,
							reason: 'email',
							grund: 'tippfehler',
							vorschlag,
						},
					},
				});
				return;
			}
			if (body.email === 'max@test.de') {
				await route.fulfill({
					status: 422,
					json: {
						detail: {
							message: '„test.de“ ist eine Beispieldomain — dort kommt keine Mail an.',
							reason: 'email',
							grund: 'platzhalter',
							vorschlag: null,
						},
					},
				});
				return;
			}
			// Angenommen: Danach wäre die Demo offen — das Ziel interessiert hier nicht.
			await route.fulfill({ status: 503, json: { detail: 'angenommen' } });
		});
		await page.goto('/demo', { waitUntil: 'domcontentloaded' });
		await expect(page.locator('#demo-email')).toBeVisible();
		return aufrufe;
	}

	test('Tippfehler: Vorschlag übernehmen schickt die korrigierte Adresse', async ({ page }) => {
		const aufrufe = await mitPruefung(page);

		await page.fill('#demo-email', 'max@gmial.com');
		await page.click('.submit-btn');

		const hinweis = page.locator('#demo-email-fehler');
		await expect(hinweis).toContainText('Meintest du max@gmail.com?');
		// Im Formular geblieben, die Eingabe steht noch da.
		await expect(page.locator('#demo-email')).toHaveValue('max@gmial.com');
		await expect(page.locator('#demo-email')).toHaveAttribute('aria-invalid', 'true');

		await hinweis.getByRole('button', { name: 'Ja, max@gmail.com' }).click();

		await expect.poll(() => aufrufe.length).toBe(2);
		expect(aufrufe[1].email).toBe('max@gmail.com');
		expect(aufrufe[1].email_bestaetigt).toBeFalsy();
	});

	test('Tippfehler: „Nein, stimmt so“ schickt dieselbe Adresse mit Bestätigung', async ({ page }) => {
		const aufrufe = await mitPruefung(page);

		await page.fill('#demo-email', 'max@gnx.de');
		await page.click('.submit-btn');
		await page.getByRole('button', { name: 'Nein, stimmt so' }).click();

		await expect.poll(() => aufrufe.length).toBe(2);
		expect(aufrufe[1]).toMatchObject({ email: 'max@gnx.de', email_bestaetigt: true });
		await expect(page.locator('.error')).toContainText('angenommen');
	});

	test('Platzhalter: Grund am Feld, kein Vorschlag, Tippen räumt den Hinweis weg', async ({ page }) => {
		await mitPruefung(page);

		await page.fill('#demo-email', 'max@test.de');
		await page.click('.submit-btn');

		const hinweis = page.locator('#demo-email-fehler');
		await expect(hinweis).toContainText('Beispieldomain');
		await expect(hinweis.getByRole('button')).toHaveCount(0);

		await page.locator('#demo-email').pressSequentially('x');
		await expect(hinweis).toHaveCount(0);
	});
});

/**
 * Die Zusage: **die Absage sagt, wo es klemmt — und ist keine Sackgasse.**
 *
 * Gemeldet war „Demo konnte nicht gestartet werden. Bitte später nochmal
 * versuchen." ohne jeden Hinweis. Der Text stand für *jeden* Fehler ohne
 * Begründung, auch für eine Adresse ohne Endung (`max@gmx`): Der Browser
 * lässt sie durch, das Backend lehnt sie mit einer Feldliste ab, und
 * „später" ändert daran nichts.
 */
test.describe('Demo-Start: verständliche Absage', () => {
	async function mitAntwort(page: Page, antwort: (route: import('@playwright/test').Route) => Promise<void>) {
		await ohneAnmeldung(page);
		await page.route('**/api/auth/demo-session', antwort);
		await page.goto('/demo', { waitUntil: 'domcontentloaded' });
		await expect(page.locator('#demo-email')).toBeVisible();
	}

	test('unvollständige Adresse: Hinweis am Feld, das Formular bleibt', async ({ page }) => {
		await mitAntwort(page, (route) =>
			route.fulfill({
				status: 422,
				json: { detail: [{ loc: ['body', 'email'], msg: 'value is not a valid email address', type: 'value_error' }] },
			}),
		);
		await page.fill('#demo-email', 'max@gmx');
		await page.click('.submit-btn');

		await expect(page.locator('#demo-email-fehler')).toContainText('keine vollständige E-Mail-Adresse');
		await expect(page.locator('#demo-email')).toHaveValue('max@gmx');
		await expect(page.locator('.error')).toHaveCount(0);
	});

	test('Serverfehler: sagt es so und führt mit „Erneut versuchen" zurück ins Formular', async ({ page }) => {
		await mitAntwort(page, (route) => route.fulfill({ status: 500, body: 'Internal Server Error' }));
		await page.fill('#demo-email', 'max@feuerwehr.de');
		await page.click('.submit-btn');

		await expect(page.locator('.error')).toContainText('auf dem Server ein Fehler');
		await page.getByRole('button', { name: /Erneut versuchen/ }).click();
		await expect(page.locator('#demo-email')).toHaveValue('max@feuerwehr.de');
	});

	test('keine Verbindung: sagt es so', async ({ page }) => {
		await mitAntwort(page, (route) => route.abort('internetdisconnected'));
		await page.fill('#demo-email', 'max@feuerwehr.de');
		await page.click('.submit-btn');

		await expect(page.locator('.error')).toContainText('nicht erreichbar');
		await expect(page.getByRole('button', { name: /Erneut versuchen/ })).toBeVisible();
	});

	test('Karenzzeit: kein „Erneut versuchen", dafür der Zeitpunkt', async ({ page }) => {
		const ab = new Date(Date.now() + 3600_000).toISOString();
		await mitAntwort(page, (route) =>
			route.fulfill({
				status: 429,
				json: { detail: { message: 'Pro IP-Adresse ist alle 24 Stunden eine Demo-Sitzung möglich.', reason: 'ip_cooldown', retry_at: ab } },
			}),
		);
		await page.fill('#demo-email', 'max@feuerwehr.de');
		await page.click('.submit-btn');

		await expect(page.locator('.retry')).toContainText('Wieder möglich ab');
		await expect(page.getByRole('button', { name: /Erneut versuchen/ })).toHaveCount(0);
	});
});
