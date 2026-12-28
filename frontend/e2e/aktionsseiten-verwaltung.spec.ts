import { test, expect } from '@playwright/test';

// Die Verwaltung der öffentlichen Aktionsseiten im Org-Admin. Zusagen, die man
// einem Bildschirmfoto nicht ansieht:
//
// - Das Abruf-Token steht genau einmal da — nach dem Anlegen, mit dem fertigen
//   Eintrag für den EventTracker — und ist nach dem Neuladen weg.
// - Unter einer Stunde Verzögerung lässt sich nichts einstellen.
// - Der interne Konvoiname geht nicht als öffentlicher Name hinaus: Ohne
//   eigenen Namen lässt sich ein gewählter Konvoi nicht speichern.
// - Der Zusatz zur Telegram-Begrüßung geht so mit, wie er geschrieben ist,
//   ohne Leerraum drumherum.
//
// Gemountet in der Hülle (`e2e/harness/`, `?k=aktion`), `$lib/api` gestubbt.

const HUELLE = 'http://localhost:4174/?k=aktion';

test('Anlegen zeigt das Token einmal, mit dem Eintrag für den EventTracker', async ({ page }) => {
	await page.goto(HUELLE);
	await page.getByRole('button', { name: '+ Neue Aktionsseite' }).click();

	const form = page.getByRole('form', { name: 'Aktionsseite' });
	await form.getByLabel('Titel', { exact: true }).fill('Weihnachtskonvois 2026');
	await form.getByLabel('Gestaltung').selectOption('weihnachten');
	await form.getByLabel('KV 3 / Los B Ladeliste').check();

	// Gewählt, aber ohne öffentlichen Namen: nicht speicherbar.
	const anlegen = form.getByRole('button', { name: 'Anlegen' });
	await expect(anlegen).toBeDisabled();
	await form.getByLabel('Öffentlicher Name').fill('Konvoi Bosnien');
	await form.getByLabel('Ziel optional').fill('Tuzla');
	await form.getByLabel('Zusatz zur Begrüßung in Telegram').fill('  Treffpunkt 6 Uhr am Bauhof.\n');
	await anlegen.click();

	const box = page.getByTestId('neues-token');
	await expect(box).toContainText('nur jetzt');
	const eintrag = JSON.parse((await box.locator('pre').textContent()) ?? '{}');
	expect(eintrag).toEqual({
		pfad: 'weihnachtskonvois-2026',
		slug: 'Hq3vT8kLm2Pw',
		token: 'tok_Zr8Qm2Lw5Xc9Vb3Nh7Kp',
		convoyplan: 'https://einsatz.example.de',
	});

	// Was abgeschickt wurde: der öffentliche Name, nicht der interne.
	const gesendet = await page.evaluate(() => window.__aktionAngelegt);
	expect(gesendet?.convoys).toEqual([
		{
			convoy_id: 'c-bih', display_name: 'Konvoi Bosnien', destination_label: 'Tuzla',
			destination_point: null, color: null,
		},
	]);
	expect(gesendet?.delay_minutes).toBe(120);
	// Absender nennen ist der Standard, wie bisher.
	expect(gesendet?.show_sender).toBe(true);
	expect(gesendet?.welcome_note).toBe('Treffpunkt 6 Uhr am Bauhof.');

	// Bestätigt: Box weg, die Seite steht in der Liste — ohne Token.
	await box.getByRole('button', { name: 'Ich habe es übernommen' }).click();
	await expect(box).toHaveCount(0);
	const seite = page.getByTestId('aktionsseite');
	await expect(seite).toContainText('Weihnachtskonvois 2026');
	await expect(seite).toContainText('Konvoi Bosnien');
	await expect(page.locator('body')).not.toContainText('tok_Zr8Qm2Lw5Xc9Vb3Nh7Kp');
});

test('der Zielpunkt kommt aus der Ortssuche, nicht aus der Planung', async ({ page }) => {
	// Geplant ist oft nur bis zur Fähre. Gesucht wird über dieselbe
	// Ortssuche wie in der Planung; was gewählt ist, geht als Punkt mit.
	await page.route('**/api/geocode/search**', (r) =>
		r.fulfill({
			json: {
				provider: 'photon',
				results: [{ lat: 42.0683, lon: 19.5126, primary: 'Shkodër', secondary: 'Albanien' }],
			},
		}),
	);
	await page.goto(HUELLE);
	await page.getByRole('button', { name: '+ Neue Aktionsseite' }).click();
	const form = page.getByRole('form', { name: 'Aktionsseite' });
	await form.getByLabel('Titel', { exact: true }).fill('Albanien');
	await form.getByLabel('KV 3 / Los B Ladeliste').check();
	await form.getByLabel('Öffentlicher Name').fill('Konvoi Albanien');

	const ziel = form.getByTestId('zielpunkt');
	await expect(ziel).toContainText('Ohne: das Ziel aus der Planung, sonst der letzte Wegpunkt');
	await ziel.getByRole('combobox').fill('Shkod');
	await page.getByRole('option', { name: /Shkodër/ }).click();
	await expect(ziel).toContainText('42.0683, 19.5126');
	// Ein leeres Zielfeld bekommt den Ortsnamen.
	await expect(form.getByLabel('Ziel optional')).toHaveValue('Shkodër');

	await form.getByRole('button', { name: 'Anlegen' }).click();
	const gesendet = await page.evaluate(() => window.__aktionAngelegt);
	expect(gesendet?.convoys[0].destination_point).toEqual({ lat: 42.0683, lon: 19.5126 });
	expect(gesendet?.convoys[0].destination_label).toBe('Shkodër');
});

test('das Ziel genau zeigen: aus, bis man es will, und nur zusammen mit dem Punkt', async ({ page }) => {
	await page.goto(HUELLE);
	await page.getByRole('button', { name: '+ Neue Aktionsseite' }).click();
	const form = page.getByRole('form', { name: 'Aktionsseite' });
	await form.getByLabel('Titel', { exact: true }).fill('Albanien');
	const punkt = form.getByLabel(/Zielort als Punkt/);
	const genau = form.getByLabel(/Ziel genau zeigen/);
	await expect(genau).toHaveCount(0);
	await punkt.check();
	await expect(genau).not.toBeChecked();
	await expect(form).toContainText('nicht für Lager oder Privatadressen');
	await genau.check();

	// Ohne Punkt auf der Karte gibt es auch nichts genau zu zeigen.
	await punkt.uncheck();
	await expect(genau).toHaveCount(0);
	await punkt.check();
	await form.getByRole('button', { name: 'Anlegen' }).click();
	const gesendet = await page.evaluate(() => window.__aktionAngelegt);
	expect(gesendet?.show_destination).toBe(true);
	expect(gesendet?.destination_exact).toBe(true);
});

test('eine Koordinate als Zielpunkt wird nicht zum öffentlichen Zielnamen', async ({ page }) => {
	// Der Name eines Treffers füllt das leere Zielfeld, und das steht auf der
	// öffentlichen Seite. „42.08748" ist kein Ort.
	await page.route('**/api/geocode/search**', (r) =>
		r.fulfill({
			json: {
				provider: 'koordinate',
				results: [{ lat: 42.08748, lon: 19.50783, primary: '42.08748, 19.50783', secondary: 'Koordinate' }],
			},
		}),
	);
	await page.goto(HUELLE);
	await page.getByRole('button', { name: '+ Neue Aktionsseite' }).click();
	const form = page.getByRole('form', { name: 'Aktionsseite' });
	await form.getByLabel('KV 3 / Los B Ladeliste').check();
	const ziel = form.getByTestId('zielpunkt');
	await ziel.getByRole('combobox').fill('42.08748, 19.50783');
	await page.getByRole('option', { name: /42\.08748, 19\.50783/ }).click();
	await expect(ziel).toContainText('42.0875, 19.5078');
	await expect(form.getByLabel('Ziel optional')).toHaveValue('');
});

test('Hin- und Rückfahrt in einem Konvoi: der Hinweis, dass die Ankunft erst daheim zählt', async ({ page }) => {
	await page.route('**/api/geocode/search**', (r) =>
		r.fulfill({ json: { provider: 'photon', results: [{ lat: 45.7983, lon: 24.1256, primary: 'Sibiu', secondary: 'Rumänien' }] } })
	);
	await page.goto(HUELLE);
	await page.getByRole('button', { name: '+ Neue Aktionsseite' }).click();
	const form = page.getByRole('form', { name: 'Aktionsseite' });
	const warnung = form.getByTestId('rundfahrt-hinweis');

	// Ziel woanders: kein Hinweis.
	await form.getByLabel('KV 3 / Los B Ladeliste').check();
	await expect(form.getByTestId('zielpunkt')).toBeVisible();
	await expect(warnung).toHaveCount(0);
	await form.getByLabel('KV 3 / Los B Ladeliste').uncheck();

	await form.getByLabel('KV 1 Sibiu').check();
	await expect(warnung).toContainText('„Angekommen“ steht deshalb erst nach der Rückkehr da');
	// Der Startort als Zielort: nur, wenn er überhaupt auf die Karte kommt.
	await expect(warnung).not.toContainText('auf der Karte');
	await form.getByLabel(/Zielort als Punkt/).check();
	await expect(warnung).toContainText('auf der Karte');

	// Mit eigenem Zielpunkt ist es entschieden.
	await form.getByTestId('zielpunkt').getByRole('combobox').fill('Sibiu');
	await page.getByRole('option', { name: /Sibiu/ }).click();
	await expect(warnung).toHaveCount(0);
});

test('unter einer Stunde Verzögerung gibt es nicht zur Auswahl', async ({ page }) => {
	await page.goto(HUELLE);
	await page.getByRole('button', { name: '+ Neue Aktionsseite' }).click();
	const werte = await page
		.getByLabel('Verzögerung')
		.locator('option')
		.evaluateAll((o) => o.map((x) => Number((x as HTMLOptionElement).value)));
	expect(Math.min(...werte)).toBeGreaterThanOrEqual(60);
	await expect(page.getByLabel('Verzögerung')).toHaveValue('120');
});

test('die Vorschau sagt, dass der Ort einer Pause nicht der echte ist', async ({ page }) => {
	await page.goto(HUELLE);
	await page.getByRole('button', { name: '+ Neue Aktionsseite' }).click();
	const form = page.getByRole('form', { name: 'Aktionsseite' });
	await form.getByLabel('Titel', { exact: true }).fill('Test');
	await form.getByRole('button', { name: 'Anlegen' }).click();
	await page.getByRole('button', { name: 'Ich habe es übernommen' }).click();

	await page.getByRole('button', { name: 'Vorschau', exact: true }).click();
	const v = page.getByTestId('vorschau');
	await expect(v).toContainText('Konvoi Bosnien');
	await expect(v).toContainText('nicht der echte Ort');
	await expect(v).toContainText('120 Min. verzögert');
});

// ── WhatsApp (Entwurf 2026-12-10, Teil 2) ────────────────────────────────────

const WA_HUELLE = `${HUELLE}&mit_seite=1`;
const WA_TOKEN = 'EAAG-NUR-TEST-kein-echtes-Systemnutzer-Token';
const WA_SECRET = 'nurtestkeinechtesappsecret1234';

async function waEinrichten(page: import('@playwright/test').Page) {
	const karte = page.getByTestId('whatsapp-karte');
	await karte.getByLabel('Telefonnummer-ID').fill('109876543210987');
	await karte.getByLabel('WhatsApp-Business-Konto-ID').fill('208765432109876');
	await karte.getByLabel('Systemnutzer-Token').fill(WA_TOKEN);
	await karte.getByLabel('App-Secret').fill(WA_SECRET);
	await karte.getByRole('button', { name: 'Prüfen und speichern' }).click();
	return karte;
}

test('WhatsApp: Token und App-Secret stehen nach dem Speichern nirgends, das Prüftoken nur einmal', async ({ page }) => {
	await page.goto(WA_HUELLE);
	const karte = await waEinrichten(page);

	await expect(karte).toContainText('+49 171 5550123');
	await expect(karte.getByTestId('wa-webhook-url')).toHaveText(/\/api\/whatsapp\/webhook\/SCHLUESSEL/);
	await expect(karte.getByTestId('wa-pruefung-token')).toHaveText('PRUEFTOKEN-nur-test');
	await expect(karte).toContainText('messages');

	for (const geheim of [WA_TOKEN, WA_SECRET]) {
		await expect(page.locator('body')).not.toContainText(geheim);
		expect(await page.content()).not.toContain(geheim);
	}
	const werte = await page.locator('input').evaluateAll((els) => els.map((e) => (e as HTMLInputElement).value));
	expect(werte).not.toContain(WA_TOKEN);
	expect(werte).not.toContain(WA_SECRET);

	// „Fertig“ nimmt das Prüftoken weg, und es kommt nicht wieder.
	await karte.getByRole('button', { name: 'Fertig' }).click();
	await expect(karte.getByTestId('wa-pruefung-token')).toHaveCount(0);
	await expect(page.locator('body')).not.toContainText('PRUEFTOKEN-nur-test');
});

test('WhatsApp: ausgeschaltet auf dem Server sagt die Karte es', async ({ page }) => {
	await page.goto(`${WA_HUELLE}&wa_aus=1`);
	await expect(page.getByTestId('wa-aus')).toContainText('WHATSAPP_ENABLED');
});

test('WhatsApp: Link mit QR-Code je Konvoi, Zahl verbundener Nummern, alle trennen', async ({ page }) => {
	page.on('dialog', (d) => d.accept());
	await page.goto(WA_HUELLE);
	const fotos = page.getByTestId('fotos-von-unterwegs');
	await fotos.locator('summary').click();
	await expect(fotos).toContainText('Erst oben WhatsApp einrichten');
	await expect(fotos.getByTestId('wa-c-bih').getByRole('button', { name: 'WhatsApp-Link' })).toBeDisabled();

	await waEinrichten(page);
	const bosnien = fotos.getByTestId('wa-c-bih');
	const rumaenien = fotos.getByTestId('wa-c-rou');
	await expect(bosnien.getByTestId('wa-zahl')).toHaveText('0 Nummern verbunden');
	await expect(rumaenien.getByTestId('wa-zahl')).toHaveText('2 Nummern verbunden');
	// Nie eine Nummer, nur die Zahl.
	await expect(fotos).not.toContainText('4915');

	await bosnien.getByRole('button', { name: 'WhatsApp-Link' }).click();
	const link = bosnien.getByTestId('wa-link');
	await expect(link).toHaveAttribute('href', 'https://wa.me/491715550123?text=verbinden%20K7Q-2MX');
	await expect(link).toHaveAttribute('rel', /noopener/);
	await expect(bosnien.locator('img')).toBeVisible();

	await rumaenien.getByRole('button', { name: 'alle trennen' }).click();
	await expect(rumaenien.getByTestId('wa-zahl')).toHaveText('0 Nummern verbunden');

	const gesendet = (await page.evaluate(() => window.__telegramAufrufe)) ?? [];
	expect(gesendet.filter((a) => a[0] === 'waCode' || a[0] === 'waTrennen')).toEqual([
		['waCode', 'a-1', 'c-bih'],
		['waTrennen', 'a-1', 'c-rou'],
	]);
});

test('WhatsApp: ein Link verschwindet bei seinem Ablauf, ohne Neuladen', async ({ page }) => {
	await page.goto(`${WA_HUELLE}&code_s=2`);
	const fotos = page.getByTestId('fotos-von-unterwegs');
	await fotos.locator('summary').click();
	await waEinrichten(page);
	const bosnien = fotos.getByTestId('wa-c-bih');
	await bosnien.getByRole('button', { name: 'WhatsApp-Link' }).click();
	await expect(bosnien.getByTestId('wa-link')).toBeVisible();
	await expect(bosnien.getByTestId('wa-link')).toHaveCount(0, { timeout: 5000 });
});
