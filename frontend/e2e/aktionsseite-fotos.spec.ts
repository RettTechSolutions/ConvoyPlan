import { test, expect } from '@playwright/test';

// Telegram-Bot, Gruppen und Presse im Reiter Aktionsseiten (Plan 2026-10-13,
// § 8.4). Zusagen, die man einem Bildschirmfoto nicht ansieht:
//
// - Der Bot-Token steht nach dem Speichern nirgends mehr auf der Seite, auch
//   nicht im Wert eines Felds, und geht nur an den einen Aufruf, der ihn setzt.
// - Ein Code steht nur bis zu seinem Ablauf da und verschwindet ohne Neuladen.
// - Die Knöpfe schicken die Aufrufe aus § 8.3 — mit der Seite und dem Konvoi,
//   an dem sie stehen.
//
// Gemountet in der Hülle (`e2e/harness/`, `?k=aktion`), `$lib/api` gestubbt.

const HUELLE = 'http://localhost:4174/?k=aktion&mit_seite=1';
// Erfunden, und bewusst nicht im Format eines echten Bot-Tokens (Ziffern, ":",
// 35 Zeichen): das hielt GitHubs Secret Scanning für einen geleakten Token.
const TOKEN = '000000:NUR-TEST-kein-echter-Bot-Token';

async function aufrufe(page: import('@playwright/test').Page) {
	return (await page.evaluate(() => window.__telegramAufrufe)) ?? [];
}

test('der Bot-Token steht nach dem Speichern nirgends mehr', async ({ page }) => {
	await page.goto(HUELLE);
	const karte = page.getByTestId('telegram-bot');
	const feld = karte.getByLabel('Bot-Token');
	await feld.fill(TOKEN);
	await karte.getByRole('button', { name: 'Prüfen und speichern' }).click();

	await expect(karte).toContainText('@AktionsBot');
	await expect(karte).toContainText('bereit');
	await expect(page.locator('body')).not.toContainText(TOKEN);
	// Auch kein Feld trägt ihn noch als Wert.
	const werte = await page.locator('input').evaluateAll((els) => els.map((e) => (e as HTMLInputElement).value));
	expect(werte).not.toContain(TOKEN);
	expect(await page.content()).not.toContain(TOKEN);

	// Genau ein Aufruf trägt ihn: der, der ihn setzt.
	const mitToken = (await aufrufe(page)).filter((a) => JSON.stringify(a).includes(TOKEN));
	expect(mitToken).toEqual([['botSetzen', TOKEN]]);
});

test('sieht der Bot keine Fotos, sagt die Karte, was bei BotFather zu tun ist', async ({ page }) => {
	await page.goto(`${HUELLE}&privat=1`);
	const karte = page.getByTestId('telegram-bot');
	await karte.getByLabel('Bot-Token').fill(TOKEN);
	await karte.getByRole('button', { name: 'Prüfen und speichern' }).click();
	const hinweis = karte.getByTestId('privacy-hinweis');
	await expect(hinweis).toContainText('keine Fotos');
	await expect(hinweis).toContainText('/setprivacy');
});

test('ohne Bot gibt es keine Codes', async ({ page }) => {
	await page.goto(HUELLE);
	const fotos = page.getByTestId('fotos-von-unterwegs');
	await fotos.locator('summary').click();
	await expect(fotos).toContainText('Erst oben einen Telegram-Bot eintragen');
	await expect(fotos.getByRole('button', { name: 'Code erzeugen', exact: true })).toBeDisabled();
	await expect(fotos.getByRole('button', { name: 'Presse-Code erzeugen' })).toBeDisabled();
});

test('Gruppen und Presse: die Knöpfe schicken die Aufrufe der Seite und des Konvois', async ({ page }) => {
	page.on('dialog', (d) => d.accept());
	await page.goto(HUELLE);
	const karte = page.getByTestId('telegram-bot');
	await karte.getByLabel('Bot-Token').fill(TOKEN);
	await karte.getByRole('button', { name: 'Prüfen und speichern' }).click();
	await expect(karte).toContainText('@AktionsBot');

	const fotos = page.getByTestId('fotos-von-unterwegs');
	await fotos.locator('summary').click();
	await expect(fotos).toContainText('1 von 2 Konvois verbunden · 1 Presse');

	// Konvoi Rumänien hängt schon an einem Thema, Bosnien an nichts.
	const rumaenien = fotos.getByTestId('gruppe-c-rou');
	await expect(rumaenien).toContainText('Thema in „Weihnachtskonvoi 2026"');
	const bosnien = fotos.getByTestId('gruppe-c-bih');
	await bosnien.getByRole('button', { name: 'Code erzeugen', exact: true }).click();
	await expect(bosnien.getByTestId('verbinden-code')).toHaveText('/verbinden K7Q-2MX');

	await rumaenien.getByRole('button', { name: 'trennen' }).click();
	await expect(fotos.getByTestId('gruppe-c-rou')).toContainText('nicht verbunden');

	await fotos.getByRole('button', { name: 'Presse-Code erzeugen' }).click();
	await expect(fotos.getByTestId('presse-code')).toHaveText('/presse 4TR-8LK');
	await expect(fotos).toContainText('privat');
	// Ein Tipp statt Abtippen: Der Startlink öffnet den Bot, *Starten* trägt ein.
	const link = fotos.getByTestId('presse-link');
	await expect(link).toHaveAttribute('href', 'https://t.me/AktionsBot?start=presse-4TR-8LK');
	await expect(link).toHaveAttribute('rel', /noopener/);

	await fotos.getByRole('button', { name: 'entfernen' }).click();
	await expect(fotos).toContainText('Noch niemand.');

	const gesendet = (await aufrufe(page)).filter((a) => !['seite', 'waSeite', 'beitraege', 'botSetzen', 'bild'].includes(a[0]));
	expect(gesendet).toEqual([
		['verbindenCode', 'a-1', 'c-bih'],
		['trennen', 'a-1', 'c-rou'],
		['presseCode', 'a-1'],
		['presseEntfernen', 'a-1', 55],
	]);
});

test('ein Code verschwindet bei seinem Ablauf, ohne Neuladen', async ({ page }) => {
	await page.goto(`${HUELLE}&code_s=2`);
	const karte = page.getByTestId('telegram-bot');
	await karte.getByLabel('Bot-Token').fill(TOKEN);
	await karte.getByRole('button', { name: 'Prüfen und speichern' }).click();
	const fotos = page.getByTestId('fotos-von-unterwegs');
	await fotos.locator('summary').click();
	const bosnien = fotos.getByTestId('gruppe-c-bih');
	await bosnien.getByRole('button', { name: 'Code erzeugen', exact: true }).click();
	await expect(bosnien.getByTestId('verbinden-code')).toBeVisible();
	await expect(bosnien.getByTestId('verbinden-code')).toHaveCount(0, { timeout: 5000 });
	await expect(bosnien.getByRole('button', { name: 'Code erzeugen', exact: true })).toBeEnabled();
});

test('Beiträge: Zähler auch zugeklappt, Aktionen wie die Knöpfe in Telegram', async ({ page }) => {
	await page.goto(HUELLE);
	const fotos = page.getByTestId('fotos-von-unterwegs');
	// Zugeklappt steht schon da, was wartet — und fällt auf.
	const zaehler = fotos.getByTestId('beitrag-zaehler');
	await expect(zaehler).toContainText('1 warten');
	await expect(zaehler).toContainText('0 in der Warteschlange · 1 öffentlich');
	await expect(zaehler.locator('.auffaellig')).toHaveText('1 warten');

	await fotos.locator('summary').click();
	const wartend = fotos.locator('[data-testid="beitrag"][data-status="wartet"]');
	await expect(wartend).toContainText('von Jonas');
	await expect(wartend.locator('.anzahl')).toHaveText('2');
	// Das Vorschaubild kommt über den API-Client (mit X-Org-Slug), nicht als
	// <img src> mit dem Pfad: das schickte nur das Cookie, und das Backend wiese ab.
	await expect(wartend.locator('img')).toHaveAttribute('src', /^blob:/);
	expect((await aufrufe(page)).filter((a) => a[0] === 'bild')).toContainEqual(['bild', 'a-1', 'f-1', 'klein']);

	await wartend.getByRole('button', { name: 'Text ändern' }).click();
	await wartend.getByLabel('Öffentlicher Text').fill('Unterwegs nach Süden');
	await wartend.getByRole('button', { name: 'Text speichern' }).click();
	await expect(wartend).toContainText('„Unterwegs nach Süden"');
	await expect(wartend).toContainText('in Telegram: „Wir stehen an der A3 bei Würzburg"');
	await wartend.getByRole('button', { name: 'Freigeben' }).click();

	const frei = fotos.locator('[data-testid="beitrag"]', { hasText: 'Grenze geschafft' });
	await expect(frei).toContainText('öffentlich seit');
	await frei.getByRole('button', { name: 'Zurückziehen' }).click();
	await expect(frei).toContainText('zurückgezogen');

	// Ein Link-Beitrag zeigt, wohin er führt — statt eines Vorschaubilds.
	const link = fotos.locator('[data-testid="beitrag"]', { hasText: 'Unser Reel' }).getByTestId('beitrag-link');
	await expect(link).toHaveText(/Instagram/);
	await expect(link).toHaveAttribute('href', 'https://www.instagram.com/reel/XyZ/');
	await expect(link).toHaveAttribute('rel', /noopener noreferrer/);
	// Mit Vorschaubild des Dienstes: Das Bild gehört zum Link, nicht in die Großansicht.
	const video = fotos.locator('[data-testid="beitrag"]', { hasText: 'Im Fernsehen' }).getByTestId('beitrag-link');
	await expect(video).toHaveText(/YouTube/);
	await expect(video).toHaveAttribute('href', 'https://youtu.be/dQw4w9WgXcQ');
	await expect(video.locator('img')).toHaveAttribute('src', /^blob:/);

	// Ein Video zeigt sein Standbild, Länge und dass Ton drin ist — und öffnet über den API-Client.
	const film = fotos.locator('[data-testid="beitrag"]', { hasText: 'Über den Tauern' }).getByTestId('beitrag-video');
	await expect(film).toContainText('0:42 · 🔊');
	await expect(film).toHaveAttribute('title', /vor dem Freigeben anhören/);
	const neu = page.waitForEvent('popup');
	await film.click();
	await (await neu).close();
	expect((await aufrufe(page)).filter((a) => a[0] === 'video')).toEqual([['video', 'a-1', 'v-1']]);

	const gesendet = (await aufrufe(page)).filter((a) => a[0] === 'beitragAendern');
	expect(gesendet).toEqual([
		['beitragAendern', 'a-1', 'p-wartet', { text_public: 'Unterwegs nach Süden' }],
		['beitragAendern', 'a-1', 'p-wartet', { aktion: 'frei' }],
		['beitragAendern', 'a-1', 'p-frei', { aktion: 'zurueck' }],
	]);
});

test.describe('Termin der Presse', () => {
	// `datetime-local` rechnet in der Zeitzone des Browsers — die Pressestelle sitzt in Deutschland.
	test.use({ timezoneId: 'Europe/Berlin' });

	test('„Erst ab …" schickt den Zeitpunkt mit Zeitzone und zeigt ihn an', async ({ page }) => {
		await page.goto(HUELLE);
		const fotos = page.getByTestId('fotos-von-unterwegs');
		await fotos.locator('summary').click();
		const wartend = fotos.locator('[data-testid="beitrag"][data-status="wartet"]');
		await wartend.getByRole('button', { name: 'Erst ab …' }).click();
		await wartend.getByLabel('Erst ab').fill('2026-12-27T19:30');
		await wartend.getByRole('button', { name: 'Termin speichern' }).click();
		await expect(wartend.getByTestId('termin')).toContainText('27.12., 19:30');
		await wartend.getByRole('button', { name: 'Erst ab …' }).click();
		await wartend.getByRole('button', { name: 'Termin entfernen' }).click();
		await expect(wartend.getByTestId('termin')).toHaveCount(0);
		// Öffentlich ist öffentlich: dort gibt es keinen Termin mehr, nur Zurückziehen.
		const frei = fotos.locator('[data-testid="beitrag"]', { hasText: 'Grenze geschafft' });
		await expect(frei.getByRole('button', { name: 'Erst ab …' })).toHaveCount(0);

		const gesendet = (await aufrufe(page)).filter((a) => a[0] === 'beitragAendern');
		expect(gesendet).toEqual([
			['beitragAendern', 'a-1', 'p-wartet', { not_before: '2026-12-27T18:30:00.000Z' }],
			['beitragAendern', 'a-1', 'p-wartet', { not_before: null }],
		]);
	});
});

// ── Private Freigabekarten (Entwurf 2026-12-26) ──────────────────────────────

const SCHALTER = 'Fotos aus Foto-Link und WhatsApp der Presse privat in Telegram zeigen';

async function botEintragen(page: import('@playwright/test').Page) {
	const karte = page.getByTestId('telegram-bot');
	await karte.getByLabel('Bot-Token').fill(TOKEN);
	await karte.getByRole('button', { name: 'Prüfen und speichern' }).click();
	await expect(karte).toContainText('@AktionsBot');
}

async function bearbeiten(page: import('@playwright/test').Page) {
	await page.getByTestId('aktionsseite').getByRole('button', { name: 'Bearbeiten' }).click();
	return page.getByRole('form', { name: 'Aktionsseite' });
}

test('private Karten sind aus, gehen mit Bot an, und der Schalter geht beim Speichern mit', async ({ page }) => {
	await page.goto(HUELLE);
	await botEintragen(page);
	let form = await bearbeiten(page);
	const schalter = form.getByRole('checkbox', { name: SCHALTER });
	await expect(schalter).not.toBeChecked();
	await expect(form).toContainText('Auch ungeprüfte Fotos gehen dann über Telegram. Die Fahrer sehen das vor dem Abschicken.');
	await expect(form.getByTestId('karten-ohne-bot')).toHaveCount(0);
	await schalter.check();
	await form.getByRole('button', { name: 'Speichern' }).click();
	form = await bearbeiten(page);
	await expect(form.getByRole('checkbox', { name: SCHALTER })).toBeChecked();
});

test('ohne Bot ist der Schalter ausgegraut und sagt warum', async ({ page }) => {
	await page.goto(HUELLE);
	const form = await bearbeiten(page);
	await expect(form.getByRole('checkbox', { name: SCHALTER })).toBeDisabled();
	await expect(form.getByTestId('karten-ohne-bot')).toContainText('Erst oben einen Telegram-Bot eintragen');
});

test('ein gesetzter Schalter lässt sich auch ohne Bot ausschalten', async ({ page }) => {
	await page.goto(`${HUELLE}&karten=1`);
	let form = await bearbeiten(page);
	const schalter = form.getByRole('checkbox', { name: SCHALTER });
	await expect(schalter).toBeChecked();
	await schalter.uncheck();
	await form.getByRole('button', { name: 'Speichern' }).click();
	form = await bearbeiten(page);
	await expect(form.getByRole('checkbox', { name: SCHALTER })).not.toBeChecked();
});

test('wer ohne Bot abwählt, behält den Fokus und kann es zurücknehmen', async ({ page }) => {
	await page.goto(`${HUELLE}&karten=1`);
	const form = await bearbeiten(page);
	const schalter = form.getByRole('checkbox', { name: SCHALTER });
	await schalter.focus();
	await page.keyboard.press('Space');
	await expect(schalter).not.toBeChecked();
	await expect(schalter).toBeEnabled();
	await expect(schalter).toBeFocused();
	await page.keyboard.press('Space');
	await expect(schalter).toBeChecked();
});

test('die Presseliste sagt je Person, wer Karten bekommt', async ({ page }) => {
	await page.goto(`${HUELLE}&karten=1`);
	const fotos = page.getByTestId('fotos-von-unterwegs');
	await fotos.locator('summary').click();
	const person = (name: string) => fotos.getByRole('listitem').filter({ hasText: name });
	await expect(person('Anna Presse')).toContainText('bekommt Karten');
	await expect(person('Bernd Presse')).toContainText('Karten abgeschaltet');
	await expect(person('Clara Presse')).toContainText('Bot noch nicht gestartet');
});

test('ohne den Schalter steht an der Presse nichts über Karten', async ({ page }) => {
	await page.goto(HUELLE);
	const fotos = page.getByTestId('fotos-von-unterwegs');
	await fotos.locator('summary').click();
	await expect(fotos.getByRole('listitem').filter({ hasText: 'Anna Presse' })).toBeVisible();
	await expect(fotos).not.toContainText('bekommt Karten');
});
