import { test, expect, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { GRUNDLAGE, mockApi } from './kontextmenue-attrappe';
import { ohneGeheimnis } from '../src/lib/server/schwaerzen';

// Der Presse-Link (Entwurf 2026-12-10, Teil 1). Zusagen, die man einem
// Bildschirmfoto nicht ansieht:
//
// - Die Presse-Seite braucht kein Konto: Ein ungültiger Link zeigt den Hinweis
//   und schickt nie auf die Anmeldung.
// - Sie lädt nichts von anderen Herkünften, sagt `noindex` und gibt keine
//   Herkunft weiter — das Token steht in der Adresse.
// - Der Org-Admin sieht einen neuen Link genau einmal.
//
// Die Presse-Seite läuft in der echten App mit abgefangener API; die
// Verwaltung in der Hülle (`e2e/harness/`, `?k=aktion`), `$lib/api` gestubbt.

const TOKEN = 'tok_Zr8Qm2Lw5Xc9Vb3Nh7Kp_geheim';
const API = `/api/presse/${TOKEN}`;
const HUELLE = 'http://localhost:4174/?k=aktion&mit_seite=1';

// 1×1 PNG — was hier zählt, ist, woher das Bild kommt.
const PNG = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==',
	'base64',
);

type Beitrag = Record<string, unknown>;
const foto = (id: string) => ({ id, position: 0, width: 1600, height: 1200 });

function beitraege(): Beitrag[] {
	return [
		{
			id: 'p-wartet', convoy_id: 'c-alb', taken_at: '2026-12-27T13:03:00Z', status: 'wartet',
			text_public: 'Grenze nach Kroatien geschafft', text_raw: null, sender_name: 'Jonas',
			reviewed_at: null, public_since: null, photos: [foto('f-1'), { ...foto('f-2'), position: 1 }],
			not_before: null, geprueft_von: null, quelle: 'whatsapp',
		},
		{
			id: 'p-frei', convoy_id: 'c-bih', taken_at: '2026-12-27T11:00:00Z', status: 'freigegeben',
			text_public: 'Rast in Zagreb', text_raw: null, sender_name: null,
			reviewed_at: '2026-12-27T11:30:00Z', public_since: '2026-12-27T13:30:00Z', photos: [foto('f-3')],
			not_before: null, geprueft_von: 'Pressestelle Kreisverband', quelle: 'telegram',
		},
	];
}

/** Die Presse-Seite mit gestellter API; `liste` ist der Stand, den PUT ändert. */
async function oeffnen(page: Page, liste = beitraege()) {
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		[`GET ${API}`]: {
			title: 'Grenzkonvoi Ukraine 2026', link_name: 'Pressestelle', expires_at: '2027-01-30T00:00:00Z',
			konvois: [
				{ id: 'c-alb', display_name: 'Konvoi Albanien', color: null },
				{ id: 'c-bih', display_name: 'Konvoi Bosnien', color: null },
			],
			wartend: 1,
		},
		[`GET ${API}/beitraege`]: () => liste,
		...Object.fromEntries(
			liste.map((b) => [
				`PUT ${API}/beitraege/${b.id}`,
				(req: import('@playwright/test').Request) => {
					const a = req.postDataJSON();
					if ('text_public' in a) b.text_public = a.text_public;
					if ('not_before' in a) b.not_before = a.not_before;
					if (a.aktion) {
						b.status = { frei: 'freigegeben', ablehnen: 'abgelehnt', zurueck: 'zurueckgezogen' }[a.aktion as string];
						b.geprueft_von = 'Pressestelle';
					}
					return b;
				},
			]),
		),
	});
	await page.route(`**${API}/bilder/**`, (route) => route.fulfill({ body: PNG, contentType: 'image/webp' }));
	await page.goto(`/presse/${TOKEN}`);
	return aufrufe;
}

test.describe('am Telefon', () => {
	test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

	test('Presse gibt am Telefon frei', async ({ page }) => {
		const aufrufe = await oeffnen(page);

		await expect(page.getByRole('heading', { level: 1 })).toHaveText('Grenzkonvoi Ukraine 2026 · Presse');
		await expect(page.getByTestId('presse-wartend')).toHaveText('1 warten');

		// Vorgabe „wartend“: der freigegebene Beitrag steht nicht da.
		const liste = page.getByTestId('beitrag');
		await expect(liste).toHaveCount(1);
		const karte = liste.first();
		await expect(karte).toContainText('Konvoi Albanien');
		await expect(karte).toContainText('„Grenze nach Kroatien geschafft"');
		await expect(karte).toContainText('von Jonas');
		// Woher der Beitrag kam, steht als Abzeichen da.
		await expect(karte.getByTestId('quelle')).toHaveText('WhatsApp');
		// Das Bild kommt von dieser Anwendung, mit dem Token im Pfad.
		await expect(karte.locator('img').first()).toHaveAttribute('src', new RegExp(`^${API}/bilder/f-1/klein\\.webp$`));
		// Bis zu 200 Beiträge mit je zehn Bildern am Telefon: erst laden, was ins Bild kommt.
		await expect(karte.locator('img').first()).toHaveAttribute('loading', 'lazy');

		// Große Knöpfe, eine Spalte, kein seitliches Scrollen.
		const knopf = karte.getByRole('button', { name: 'Freigeben' });
		expect((await knopf.boundingBox())!.height).toBeGreaterThanOrEqual(44);
		expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);

		await knopf.click();
		await expect(karte).toContainText('in der Warteschlange');
		await expect(karte).toContainText('geprüft von Pressestelle');
		await expect(page.getByTestId('presse-wartend')).toHaveText('0 warten');
		expect(aufrufe).toContainEqual({ methode: 'PUT', pfad: `${API}/beitraege/p-wartet`, koerper: { aktion: 'frei' } });

		// Der Filter zeigt auf Wunsch auch das Entschiedene — mit Namen dessen, der entschieden hat.
		await page.getByLabel('Status').selectOption('alle');
		const frei = page.locator('[data-testid="beitrag"]', { hasText: 'Rast in Zagreb' });
		await expect(frei).toContainText('geprüft von Pressestelle Kreisverband');
		await page.getByLabel('Konvoi').selectOption('c-alb');
		await expect(page.getByTestId('beitrag')).toHaveCount(1);
	});
});

test('Text ändern über den Link', async ({ page }) => {
	const aufrufe = await oeffnen(page);
	const karte = page.getByTestId('beitrag').first();
	await karte.getByRole('button', { name: 'Text ändern' }).click();
	await karte.getByLabel('Öffentlicher Text').fill('Unterwegs nach Süden');
	await karte.getByRole('button', { name: 'Text speichern' }).click();
	await expect(karte).toContainText('„Unterwegs nach Süden"');
	expect(aufrufe).toContainEqual({
		methode: 'PUT', pfad: `${API}/beitraege/p-wartet`, koerper: { text_public: 'Unterwegs nach Süden' },
	});
});

test('Prüfhinweise stehen beim ersten Besuch offen, danach zugeklappt', async ({ page }) => {
	await oeffnen(page);
	const hinweise = page.getByTestId('pruefhinweise');
	await expect(hinweise).toHaveJSProperty('open', true);
	await expect(hinweise).toContainText('Menschen im Bild');
	await hinweise.locator('summary').click();
	await page.reload();
	await expect(page.getByTestId('pruefhinweise')).toHaveJSProperty('open', false);
});

test('Ungültiger Link zeigt den Hinweis und schickt nicht zur Anmeldung', async ({ page }) => {
	// Unbekannte GET-Aufrufe beantwortet die Attrappe mit 404 — wie das Backend ein ungültiges Token.
	await mockApi(page, GRUNDLAGE);
	await page.goto(`/presse/${TOKEN}`);
	await expect(page.getByRole('alert')).toHaveText('Dieser Link gilt nicht mehr. Bitte bei der Organisation einen neuen holen.');
	await expect(page.getByTestId('beitrag')).toHaveCount(0);
	await page.waitForTimeout(500);
	expect(new URL(page.url()).pathname).toBe(`/presse/${TOKEN}`);
});

test('Presse-Seite lädt nichts von außen und sagt noindex', async ({ page }) => {
	const anfragen: string[] = [];
	page.on('request', (r) => anfragen.push(r.url()));
	await oeffnen(page);
	await expect(page.getByTestId('beitrag')).toHaveCount(1);
	await expect(page.locator('meta[name="robots"]')).toHaveAttribute('content', 'noindex');
	await expect(page.locator('meta[name="referrer"]')).toHaveAttribute('content', 'no-referrer');
	const fremd = anfragen.filter((u) => {
		const url = new URL(u);
		return !['localhost'].includes(url.hostname) && url.protocol !== 'data:' && url.protocol !== 'blob:';
	});
	expect(fremd).toEqual([]);
});

test('Das Token steht nicht im Log des Frontends', () => {
	// `hooks.server.ts` schreibt je Anfrage eine Zeile; `/presse/<token>` und die API
	// dahinter laufen beide hindurch.
	for (const pfad of [`/presse/${TOKEN}`, `${API}/beitraege`, `${API}/bilder/f-1/klein.webp`]) {
		expect(ohneGeheimnis(pfad)).not.toContain(TOKEN);
	}
	expect(ohneGeheimnis(`/presse/${TOKEN}`)).toBe('/presse/…');
	expect(ohneGeheimnis(`${API}/beitraege/p-1`)).toBe('/api/presse/…/beitraege/p-1');
	// Andere Pfade bleiben, wie sie sind.
	expect(ohneGeheimnis('/aktionsseiten/presse/x')).toBe('/aktionsseiten/presse/x');
	expect(ohneGeheimnis('/api/organizations/o-1')).toBe('/api/organizations/o-1');

	// Und jede Logzeile in den Hooks nimmt den Pfad nur geschwärzt: kein rohes
	// `${url}` und kein `${event.url.pathname}` ohne `ohneGeheimnis(...)`.
	const hooks = readFileSync(new URL('../src/hooks.server.ts', import.meta.url), 'utf8');
	const zeilen = [...hooks.matchAll(/console\.\w+\(([\s\S]*?)\);/g)].map((m) => m[1]);
	expect(zeilen.length).toBeGreaterThanOrEqual(2);
	for (const z of zeilen) {
		expect(z).not.toMatch(/\$\{url\}/);
		expect(z.replaceAll('ohneGeheimnis(event.url.pathname)', '')).not.toContain('event.url.pathname');
	}
});

test.describe('Org-Admin', () => {
	test('legt einen Link an und sieht ihn einmal', async ({ page }) => {
		page.on('dialog', (d) => d.accept());
		await page.goto(HUELLE);
		const fotos = page.getByTestId('fotos-von-unterwegs');
		await fotos.locator('summary').click();
		const bereich = fotos.getByTestId('presse-links');
		await expect(bereich).toContainText('Noch kein Link.');

		await bereich.getByRole('button', { name: 'Neuer Link' }).click();
		await bereich.getByLabel('Name', { exact: true }).fill('Pressestelle Kreisverband');
		await bereich.getByLabel('Gültig').selectOption('30');
		await bereich.getByLabel('Adressen für den Hinweis').fill('presse@example.org, desk@example.org');
		await bereich.getByRole('button', { name: 'Link anlegen' }).click();

		// Einmal sichtbar: der Link, ein QR-Code, ein Kopieren-Knopf.
		const neu = bereich.getByTestId('presse-link-neu');
		await expect(neu.getByTestId('presse-link-url')).toHaveText('https://einsatz.example.de/presse/tok_PresseNeu_1234');
		await expect(neu.locator('img[alt^="QR-Code"]')).toBeVisible();
		await expect(neu.getByRole('button', { name: 'Link kopieren' })).toBeVisible();

		await neu.getByRole('button', { name: 'Fertig' }).click();
		await expect(bereich.getByTestId('presse-link-neu')).toHaveCount(0);
		await expect(page.locator('body')).not.toContainText('tok_PresseNeu_1234');
		const zeile = bereich.getByTestId('presse-link-zeile');
		await expect(zeile).toContainText('Pressestelle Kreisverband');
		await expect(zeile).toContainText('presse@example.org, desk@example.org');

		await zeile.getByRole('button', { name: 'Sperren' }).click();
		await expect(zeile).toContainText('gesperrt');

		const gesendet = (await page.evaluate(() => window.__presseAufrufe)) ?? [];
		const anlegen = gesendet.find((a) => a[0] === 'presseLinkAnlegen')!;
		expect(anlegen[1]).toBe('a-1');
		expect(anlegen[2]).toMatchObject({
			name: 'Pressestelle Kreisverband', emails: ['presse@example.org', 'desk@example.org'],
		});
		expect(anlegen[2].expires_at).toMatch(/^\d{4}-\d\d-\d\dT.*Z$/);
		expect(gesendet.filter((a) => a[0] === 'presseLinkSperren')).toEqual([['presseLinkSperren', 'a-1', 'l-1']]);
	});

	test('eine Absage des Servers steht beim Formular, der Link bleibt aus', async ({ page }) => {
		await page.goto(`${HUELLE}&smtp_fehlt=1`);
		const fotos = page.getByTestId('fotos-von-unterwegs');
		await fotos.locator('summary').click();
		const bereich = fotos.getByTestId('presse-links');
		await bereich.getByRole('button', { name: 'Neuer Link' }).click();
		await bereich.getByLabel('Name', { exact: true }).fill('Desk');
		await bereich.getByLabel('Adressen für den Hinweis').fill('desk@example.org');
		await bereich.getByRole('button', { name: 'Link anlegen' }).click();
		await expect(bereich.getByRole('alert')).toContainText('SMTP');
		await expect(bereich.getByTestId('presse-link-neu')).toHaveCount(0);
	});

	test('die Liste der Beiträge zeigt, wer geprüft hat', async ({ page }) => {
		await page.goto(HUELLE);
		const fotos = page.getByTestId('fotos-von-unterwegs');
		await fotos.locator('summary').click();
		const frei = fotos.locator('[data-testid="beitrag"]', { hasText: 'Grenze geschafft' });
		await expect(frei).toContainText('geprüft von Pressestelle Kreisverband');
	});
});
