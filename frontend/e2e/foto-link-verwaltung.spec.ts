import { test, expect, type Page } from '@playwright/test';
import { GRUNDLAGE, SLUG, mockApi, orgAdmin, type Antwort } from './kontextmenue-attrappe';
import { uebergaengeAbwarten, zuSchwach } from './kontrast';

// Foto-Link: Verwaltung im Org-Admin und Freigabe der Beiträge (Entwurf
// 2026-12-25). Zusagen, die man einem Bildschirmfoto nicht ansieht:
//
// - Der Link steht genau einmal da und bleibt nirgends liegen.
// - Der Ausdruck trägt nur öffentliche Namen: Er hängt im Lkw.
// - Bilder neuer Geräte lädt die Seite erst, wenn jemand sie sehen will.
// - Ein Gerät sperren kann auch die Presse, entsperren nur der Org-Admin.
// - Alles geht ohne Telegram-Bot und ohne WhatsApp.
//
// Verwaltung in der Hülle (`?k=aktion`), `$lib/api` gestubbt; dort ist kein Bot
// eingerichtet. Die Aufrufe selbst prüft der letzte Abschnitt an der echten App.

const HUELLE = 'http://localhost:4174/?k=aktion&mit_seite=1&foto=1';
const LINK = /^https:\/\/einsatz\.example\.de\/foto#tok_Foto_\d$/;

const aufrufe = async (page: Page) => (await page.evaluate(() => window.__fotoLinkAufrufe)) ?? [];
/** Was von den zwei Bildern des Beitrags `fp-neu` geladen wurde. */
const bilder = async (page: Page) =>
	((await page.evaluate(() => window.__telegramAufrufe)) ?? []).filter((a) => a[0] === 'bild' && ['fl-f1', 'fl-f2'].includes(a[2] as string));

async function oeffnen(page: Page, zusatz = '') {
	await page.goto(HUELLE + zusatz);
	const fotos = page.getByTestId('fotos-von-unterwegs');
	await fotos.locator('summary').click();
	return { fotos, links: fotos.getByTestId('foto-links'), bosnien: fotos.getByTestId('foto-links-c-bih') };
}

async function anlegen(page: Page, name = '') {
	const s = await oeffnen(page);
	if (name) await s.bosnien.getByLabel('Name', { exact: false }).fill(name);
	await s.bosnien.getByRole('button', { name: 'Foto-Link anlegen' }).click();
	return { ...s, neu: s.links.getByTestId('foto-link-neu') };
}

test.describe('Link im Org-Admin', () => {
	test('steht nach dem Anlegen einmal da, danach nirgends mehr', async ({ page }) => {
		const { bosnien, neu } = await anlegen(page, 'Fahrzeug 3');
		await expect(neu.getByTestId('foto-link-url')).toHaveText(LINK);
		await expect(neu.locator('img[alt^="QR-Code"]')).toBeVisible();
		await expect(neu.getByRole('button', { name: 'Link kopieren' })).toBeVisible();
		expect((await aufrufe(page)).filter((a) => a[0] === 'fotoLinkAnlegen')).toEqual([
			['fotoLinkAnlegen', 'a-1', { convoy_id: 'c-bih', name: 'Fahrzeug 3' }],
		]);

		await neu.getByRole('button', { name: 'Fertig' }).click();
		await expect(neu).toHaveCount(0);
		await expect(bosnien.getByTestId('foto-link-zeile')).toContainText('Fahrzeug 3');
		const rest = () => page.evaluate(() => document.documentElement.outerHTML + JSON.stringify(localStorage) + JSON.stringify(sessionStorage));
		expect(await rest()).not.toContain('tok_Foto');
		await page.reload();
		await page.getByTestId('fotos-von-unterwegs').locator('summary').click();
		await expect(page.getByTestId('foto-links-c-bih')).toBeVisible();
		expect(await rest()).not.toContain('tok_Foto');
	});

	test('zugeklappt und wieder aufgeklappt ist der Link weg', async ({ page }) => {
		const { fotos, links, neu } = await anlegen(page);
		await expect(neu).toBeVisible();
		await fotos.locator('summary').first().click();
		await expect(neu).toHaveCount(0);
		await fotos.locator('summary').first().click();
		await expect(links.getByTestId('foto-link-zeile')).toHaveCount(1);
		await expect(neu).toHaveCount(0);
	});

	test('zwei Links nacheinander: der erste bleibt stehen, bis „Fertig“ gedrückt ist', async ({ page }) => {
		const { fotos, neu } = await anlegen(page);
		await expect(neu).toHaveCount(1);
		await fotos.getByTestId('foto-links-c-rou').getByRole('button', { name: 'Foto-Link anlegen' }).click();
		await expect(neu).toHaveCount(2);
		await fotos.getByTestId('foto-links-c-rou').getByRole('button', { name: 'Fertig' }).click();
		await expect(neu).toHaveCount(1);
	});

	test('der Ausdruck nennt den öffentlichen Namen und die Anleitung, nichts Internes', async ({ page }) => {
		await page.addInitScript(() => { window.print = () => {}; });
		const { neu } = await anlegen(page, 'Intern: Los B');
		await neu.getByRole('button', { name: 'Drucken' }).click();
		const blatt = page.locator('.cp-print-sheet');
		await expect(blatt.locator('h1')).toContainText('Konvoi Bosnien');
		await expect(blatt).toContainText('Scannen, Fotos auswählen, abschicken');
		await expect(blatt).toContainText('/foto#tok_Foto');
		await expect(blatt).not.toContainText('Los B');
		await expect(blatt).not.toContainText('KV 3');
	});

	test('Sperren fragt nach', async ({ page }) => {
		let antwort = false;
		const fragen: string[] = [];
		page.on('dialog', (d) => { fragen.push(d.message()); return antwort ? d.accept() : d.dismiss(); });
		const { bosnien, neu } = await anlegen(page);
		const zeile = bosnien.getByTestId('foto-link-zeile');
		await zeile.getByRole('button', { name: 'Sperren' }).click();
		await expect(zeile).toContainText('gültig bis');
		antwort = true;
		await zeile.getByRole('button', { name: 'Sperren' }).click();
		await expect(zeile).toContainText('gesperrt am');
		await expect(zeile.getByRole('button')).toHaveCount(0);
		// Ein gesperrter Link soll nicht noch gedruckt werden.
		await expect(neu).toHaveCount(0);
		expect(fragen).toHaveLength(2);
		expect((await aufrufe(page)).filter((a) => a[0] === 'fotoLinkSperren')).toEqual([['fotoLinkSperren', 'a-1', 'fl-1']]);
	});

	for (const ablehnen of [true, false]) {
		test(`Ersetzen fragt nach und schickt die Wahl (${ablehnen ? 'mit' : 'ohne'} Ablehnen)`, async ({ page }) => {
			const { fotos, bosnien, neu } = await anlegen(page);
			await neu.getByRole('button', { name: 'Fertig' }).click();
			const listen = async () => ((await page.evaluate(() => window.__telegramAufrufe)) ?? []).filter((a) => a[0] === 'beitraege').length;
			const vorher = await listen();

			await bosnien.getByRole('button', { name: 'Ersetzen …' }).click();
			await bosnien.getByRole('button', { name: 'Abbrechen' }).click();
			await bosnien.getByRole('button', { name: 'Ersetzen …' }).click();
			expect((await aufrufe(page)).filter((a) => a[0] === 'fotoLinkErsetzen')).toEqual([]);

			const wahl = bosnien.getByRole('checkbox', { name: /neuer Geräte/ });
			await expect(wahl).not.toBeChecked();
			if (ablehnen) await wahl.check();
			await bosnien.getByRole('button', { name: 'Link ersetzen' }).click();
			await expect(neu.getByTestId('foto-link-url')).toHaveText(LINK);
			await expect(bosnien.getByTestId('foto-link-zeile')).toHaveCount(2);
			await expect(bosnien).toContainText('gesperrt am');
			expect((await aufrufe(page)).filter((a) => a[0] === 'fotoLinkErsetzen')).toEqual([
				['fotoLinkErsetzen', 'a-1', 'fl-1', ablehnen],
			]);
			// Was dabei abgelehnt wurde, steht auch in der Liste darunter so da.
			if (ablehnen) await expect.poll(listen).toBeGreaterThan(vorher);
			await expect(fotos.locator('[data-testid="beitrag"]', { hasText: 'Tauern bei Nacht' }))
				.toHaveAttribute('data-status', ablehnen ? 'abgelehnt' : 'wartet');
		});
	}

	test('schon gesperrt: die Meldung steht da, die Liste ist neu geladen', async ({ page }) => {
		const { bosnien, links, neu } = await anlegen(page);
		await expect(neu.locator('img[alt^="QR-Code"]')).toBeVisible();
		await bosnien.getByRole('button', { name: 'Ersetzen …' }).click();
		await page.evaluate(() => window.__fotoLinkAnderswoGesperrt!('fl-1'));
		await bosnien.getByRole('button', { name: 'Link ersetzen' }).click();
		await expect(links.getByRole('alert')).toHaveText('Dieser Link ist schon gesperrt. Lege einen neuen an.');
		await expect(bosnien.getByTestId('foto-link-zeile')).toContainText('gesperrt am');
		// Ein toter QR-Code darf nicht zum Drucken stehen bleiben.
		await expect(neu).toHaveCount(0);
	});

	const ablehnen = (page: Page, text: string) =>
		page.getByTestId('beitrag').filter({ hasText: text }).getByRole('button', { name: 'Ablehnen' }).click();

	test('eine überholte Antwort nimmt den neuen Link nicht wieder weg', async ({ page }) => {
		const { bosnien, links } = await oeffnen(page);
		await expect(bosnien).toContainText('Noch kein Link.');
		await page.evaluate(() => {
			window.__fotoLinkListe = (liste) => {
				window.__fotoLinkListe = undefined;
				return new Promise((r) => ((window as any).__loslassen = () => r(liste)));
			};
		});
		await ablehnen(page, 'Am Hafen');
		await expect.poll(() => page.evaluate(() => '__loslassen' in window)).toBe(true);
		await bosnien.getByRole('button', { name: 'Foto-Link anlegen' }).click();
		await expect(bosnien.getByTestId('foto-link-zeile')).toHaveCount(1);
		await page.evaluate(async () => {
			(window as any).__loslassen();
			await new Promise((r) => setTimeout(r, 100));
		});
		await expect(links.getByTestId('foto-link-neu')).toHaveCount(1);
		await expect(bosnien.getByTestId('foto-link-zeile')).toHaveCount(1);
	});

	test('ein Ladefehler geht, sobald das Laden wieder klappt; eine Absage bleibt', async ({ page }) => {
		await page.addInitScript(() => {
			window.__fotoLinkListe = () => { throw new Error('Server nicht erreichbar'); };
		});
		const { links, bosnien } = await oeffnen(page, '&seite_abgelaufen=1');
		const alert = links.getByRole('alert');
		await expect(alert).toHaveText('Server nicht erreichbar');
		await page.evaluate(() => { window.__fotoLinkListe = undefined; });
		await ablehnen(page, 'Am Hafen');
		await expect(bosnien.getByTestId('foto-link-zeile')).toHaveCount(1);
		await expect(alert).toHaveCount(0);

		await bosnien.getByRole('button', { name: 'Foto-Link anlegen' }).click();
		await expect(alert).toContainText('abgelaufen');
		const geladen = async () => (await aufrufe(page)).filter((a) => a[0] === 'fotoLinks').length;
		const vorher = await geladen();
		await ablehnen(page, 'Auf der Fähre');
		await expect.poll(geladen).toBeGreaterThan(vorher);
		await expect(alert).toContainText('abgelaufen');
	});

	test('abgelaufene Seite: die Meldung sagt, was zuerst zu tun ist', async ({ page }) => {
		const { links, bosnien } = await oeffnen(page, '&seite_abgelaufen=1');
		const meldung = links.getByRole('alert');
		await expect(bosnien.getByTestId('foto-link-zeile')).toContainText('abgelaufen am');
		await bosnien.getByRole('button', { name: 'Foto-Link anlegen' }).click();
		await expect(meldung).toHaveText('Die Aktionsseite ist abgelaufen. Verlängere sie zuerst.');
		await expect(links.getByTestId('foto-link-neu')).toHaveCount(0);

		// Nach dem Verlängern ist Ersetzen der Weg, deshalb gibt es den Knopf auch an einem abgelaufenen Link.
		await bosnien.getByRole('button', { name: 'Ersetzen …' }).click();
		await expect(meldung).toBeVisible();
		await bosnien.getByRole('button', { name: 'Link ersetzen' }).click();
		await expect.poll(async () => (await aufrufe(page)).some((a) => a[0] === 'fotoLinkErsetzen')).toBe(true);
		await expect(meldung).toHaveText('Die Aktionsseite ist abgelaufen. Verlängere sie zuerst.');
		await expect(links.getByTestId('foto-link-neu')).toHaveCount(0);
		await expect(bosnien.getByTestId('foto-link-zeile')).toHaveCount(1);
	});

	test('voller Link sagt, was zu tun ist', async ({ page }) => {
		const { bosnien } = await oeffnen(page, '&foto_voll=1');
		const zeile = bosnien.getByTestId('foto-link-zeile');
		await expect(zeile).toContainText('20 Beiträge');
		await expect(zeile).toContainText('Viele Beiträge neuer Geräte warten. Aufräumen oder den Link ersetzen.');
	});
});

test.describe('Beiträge im Org-Admin', () => {
	const karte = (page: Page, text: string) => page.locator('[data-testid="beitrag"]', { hasText: text });

	test('neues Gerät: Bilder verdeckt und nicht geladen, erst aufdecken, dann groß', async ({ page }) => {
		await oeffnen(page);
		const b = karte(page, 'Tauern bei Nacht');
		await expect(b).toContainText('neues Gerät');
		const erstes = b.getByRole('button', { name: /Verdeckt: Foto 1 von 2/ });
		await expect(erstes).toBeVisible();
		await expect(b.locator('img')).toHaveCount(0);
		expect(await bilder(page)).toEqual([]);

		let fenster = 0;
		page.on('popup', (p) => { fenster++; void p.close(); });
		await erstes.click();
		await expect(b.locator('img')).toHaveCount(1);
		await expect(b.locator('img')).toHaveAttribute('src', /^blob:/);
		expect(await bilder(page)).toEqual([['bild', 'a-1', 'fl-f1', 'klein']]);
		expect(fenster).toBe(0);
		// Das zweite Bild bleibt verdeckt: Das erste sagt nichts über das zweite.
		await expect(b.getByRole('button', { name: /Verdeckt: Foto 2 von 2/ })).toBeVisible();

		await b.getByRole('button', { name: 'Foto 1 von 2 groß ansehen' }).click();
		await expect.poll(() => fenster).toBe(1);
		expect(await bilder(page)).toContainEqual(['bild', 'a-1', 'fl-f1', 'gross']);
	});

	test('mit der Tastatur: Eingabe deckt auf, noch einmal öffnet groß', async ({ page }) => {
		await oeffnen(page);
		const b = karte(page, 'Tauern bei Nacht');
		await b.getByRole('button', { name: /Verdeckt: Foto 1 von 2/ }).focus();
		await page.keyboard.press('Enter');
		await expect(b.getByRole('button', { name: 'Foto 1 von 2 groß ansehen' })).toBeFocused();
		const neu = page.waitForEvent('popup');
		await page.keyboard.press('Enter');
		await (await neu).close();
	});

	test('Freigeben mit verdeckten Bildern fragt nach', async ({ page }) => {
		const fragen: string[] = [];
		page.on('dialog', (d) => { fragen.push(d.message()); return fragen.length > 1 ? d.accept() : d.dismiss(); });
		await oeffnen(page);
		const b = karte(page, 'Tauern bei Nacht');
		await b.getByRole('button', { name: /Verdeckt: Foto 1 von 2/ }).click();
		await b.getByRole('button', { name: 'Freigeben' }).click();
		await expect(b).toHaveAttribute('data-status', 'wartet');
		expect(fragen[0]).toContain('1 Foto ist noch verdeckt');
		await b.getByRole('button', { name: 'Freigeben' }).click();
		await expect(b).toHaveAttribute('data-status', 'freigegeben');
		// Freigegeben heißt bekannt: Auch der zweite Beitrag dieses Geräts ist jetzt offen.
		await expect(b).not.toContainText('neues Gerät');
		await expect(karte(page, 'Rast im Tal')).not.toContainText('neues Gerät');
	});

	test('alle Bilder angesehen: Freigeben fragt nicht', async ({ page }) => {
		page.on('dialog', () => { throw new Error('keine Frage erwartet'); });
		await oeffnen(page);
		const b = karte(page, 'Rast im Tal');
		await b.getByRole('button', { name: /Verdeckt/ }).click();
		await b.getByRole('button', { name: 'Freigeben' }).click();
		await expect(b).toHaveAttribute('data-status', 'freigegeben');
	});

	test('bekanntes Gerät: alle Bilder stehen offen da', async ({ page }) => {
		await oeffnen(page);
		const b = karte(page, 'Am Hafen');
		await expect(b.locator('img')).toHaveCount(3);
		await expect(b).not.toContainText('neues Gerät');
		await expect(b.getByRole('button', { name: /Verdeckt/ })).toHaveCount(0);
	});

	test('Herkunft und Ort stehen am Beitrag', async ({ page }) => {
		const { fotos } = await oeffnen(page);
		await expect(karte(page, 'Tauern bei Nacht').getByTestId('quelle')).toHaveText('Foto-Link');
		await expect(karte(page, 'Tauern bei Nacht').getByTestId('ort-quelle')).toHaveText('Ort aus GPS');
		await expect(karte(page, 'Rast im Tal').getByTestId('ort-quelle')).toHaveText('Ort aus Aufnahmezeit');
		await expect(karte(page, 'Am Hafen').getByTestId('ort-quelle')).toHaveText('Ort aus Sendezeit, bitte prüfen');
		await expect(karte(page, 'Auf der Fähre').getByTestId('ort-quelle')).toHaveText('Ort von Hand gesetzt');
		await expect(fotos.locator('[data-testid="beitrag"]', { hasText: 'Grenze geschafft' }).getByTestId('ort-quelle')).toHaveCount(0);
	});

	test('Gerät sperren und entsperren, die Liste zieht nach', async ({ page }) => {
		let antwort = false;
		page.on('dialog', (d) => (antwort ? d.accept() : d.dismiss()));
		const { fotos } = await oeffnen(page);
		const b = karte(page, 'Tauern bei Nacht');
		await b.getByRole('button', { name: 'Gerät sperren' }).click();
		await expect(b).toHaveAttribute('data-status', 'wartet');
		antwort = true;
		await b.getByRole('button', { name: 'Gerät sperren' }).click();
		// Alles Wartende dieses Geräts ist abgelehnt, das eines anderen bleibt.
		for (const text of ['Tauern bei Nacht', 'Rast im Tal']) {
			await expect(karte(page, text)).toHaveAttribute('data-status', 'abgelehnt');
			await expect(karte(page, text)).toContainText('Gerät gesperrt');
		}
		await expect(karte(page, 'Am Hafen')).toHaveAttribute('data-status', 'wartet');
		// Abgelehnt heißt nicht harmlos: verdeckt bleibt verdeckt.
		await expect(b.getByRole('button', { name: /Verdeckt/ })).toHaveCount(2);

		await b.getByRole('button', { name: 'Gerät entsperren' }).click();
		await expect(b.getByRole('button', { name: 'Gerät sperren' })).toBeVisible();
		await expect(b).toHaveAttribute('data-status', 'abgelehnt');
		expect((await aufrufe(page)).filter((a) => a[0].startsWith('geraet'))).toEqual([
			['geraetSperren', 'a-1', 'fp-neu'], ['geraetEntsperren', 'a-1', 'fp-neu'],
		]);
		// Aus Telegram und WhatsApp gibt es kein Gerät zu sperren.
		await expect(fotos.locator('[data-testid="beitrag"]', { hasText: 'Grenze geschafft' }).getByRole('button', { name: /Gerät/ })).toHaveCount(0);
	});

	test('ohne Bot und bei gestörtem Telegram geht der Foto-Link trotzdem', async ({ page }) => {
		const { fotos, bosnien } = await oeffnen(page, '&telegram_kaputt=1');
		await expect(page.getByTestId('telegram-bot')).not.toContainText('@AktionsBot');
		await expect(fotos.getByTestId('beitrag-zaehler')).toContainText('5 warten');
		await expect(karte(page, 'Am Hafen').getByRole('button', { name: 'Freigeben' })).toBeEnabled();
		await bosnien.getByRole('button', { name: 'Foto-Link anlegen' }).click();
		await expect(fotos.getByTestId('foto-link-url')).toHaveText(LINK);
		// Der Hinweis auf den Bot darf nicht behaupten, ohne ihn kämen gar keine Fotos.
		await expect(fotos).not.toContainText('ohne ihn kommen keine Fotos an');
	});
});

// ── Presse ───────────────────────────────────────────────────────────────

const TOKEN = 'tok_Zr8Qm2Lw5Xc9Vb3Nh7Kp_geheim';
const API = `/api/presse/${TOKEN}`;

function beitrag(id: string, mehr: Record<string, unknown> = {}) {
	return {
		id, convoy_id: 'c-alb', taken_at: '2026-12-27T13:03:00Z', status: 'wartet', text_public: id, text_raw: id,
		sender_name: null, reviewed_at: null, public_since: null, not_before: null, geprueft_von: null,
		photos: [{ id: `f-${id}`, position: 0, width: 1600, height: 1200 }, { id: `g-${id}`, position: 1, width: 1600, height: 1200 }],
		quelle: 'foto_link', ort_quelle: 'eingang', neues_geraet: true, geraet_gesperrt: false, ...mehr,
	};
}

async function presse(page: Page, liste = [beitrag('eins'), beitrag('zwei')], extra: Record<string, Antwort> = {}) {
	const geladen: string[] = [];
	const gesendet = await mockApi(page, {
		...GRUNDLAGE,
		[`GET ${API}`]: {
			title: 'Grenzkonvoi 2026', link_name: 'Pressestelle', expires_at: '2027-01-30T00:00:00Z',
			konvois: [{ id: 'c-alb', display_name: 'Konvoi Albanien', color: null }], wartend: liste.length,
		},
		[`GET ${API}/beitraege`]: () => liste,
		[`POST ${API}/beitraege/eins/geraet-sperre`]: () => {
			for (const b of liste) Object.assign(b, { status: 'abgelehnt', geraet_gesperrt: true });
			return {};
		},
		...extra,
	});
	await page.route(`**${API}/bilder/**`, (r) => {
		geladen.push(new URL(r.request().url()).pathname);
		return r.fulfill({ body: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'base64'), contentType: 'image/png' });
	});
	await page.goto(`/presse/${TOKEN}`);
	return { gesendet, geladen };
}

test.describe('Presse am Telefon', () => {
	test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

	test('verdeckt, Herkunft, Gerät sperren', async ({ page }) => {
		const fragen: string[] = [];
		page.on('dialog', (d) => { fragen.push(d.message()); return d.accept(); });
		const { gesendet, geladen } = await presse(page);
		const b = page.getByTestId('beitrag').filter({ hasText: '„eins"' });
		await expect(b.getByTestId('quelle')).toHaveText('Foto-Link');
		await expect(b.getByTestId('ort-quelle')).toHaveText('Ort aus Sendezeit, bitte prüfen');
		await expect(b).toContainText('neues Gerät');
		const decke = b.getByRole('button', { name: /Verdeckt: Foto 1 von 2/ });
		expect(geladen).toEqual([]);
		await decke.tap();
		await expect(b.locator('img')).toHaveAttribute('src', `${API}/bilder/f-eins/klein.webp`);
		await expect.poll(() => geladen).toEqual([`${API}/bilder/f-eins/klein.webp`]);
		const gross = page.waitForEvent('popup');
		await b.getByRole('button', { name: 'Foto 1 von 2 groß ansehen' }).tap();
		await (await gross).close();

		const sperren = b.getByRole('button', { name: 'Gerät sperren' });
		expect((await sperren.boundingBox())!.height).toBeGreaterThanOrEqual(44);
		await sperren.tap();
		expect(fragen).toHaveLength(1);
		// Der Beitrag bleibt trotz Filter „wartend“ stehen, sonst fehlte die Rückmeldung.
		await expect(b).toContainText('Gerät gesperrt');
		await expect(page.getByTestId('beitrag')).toHaveCount(1);
		await expect(page.getByTestId('presse-wartend')).toHaveText('0 warten');
		await expect(page.getByRole('button', { name: /entsperren/i })).toHaveCount(0);
		expect(gesendet.map((a) => [a.methode, a.pfad])).toEqual([['POST', `${API}/beitraege/eins/geraet-sperre`]]);
		expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
	});

	test('Video von einem neuen Gerät: erst aufdecken, dann abspielen; Freigeben fragt nach', async ({ page }) => {
		const fragen: string[] = [];
		page.on('dialog', (d) => { fragen.push(d.message()); return d.dismiss(); });
		const { geladen } = await presse(page, [beitrag('eins', {
			photos: [{ id: 'f-eins', position: 0, width: 1280, height: 720 }],
			video: { id: 'v-eins', width: 1280, height: 720, seconds: 42, sound: true },
		})]);
		const b = page.getByTestId('beitrag');
		const knopf = b.getByTestId('beitrag-video');
		await expect(knopf).toHaveAccessibleName(/Verdeckt: Video/);
		await expect(b.locator('img')).toHaveCount(0);
		expect(geladen).toEqual([]);
		await b.getByRole('button', { name: 'Freigeben' }).tap();
		expect(fragen[0]).toContain('Das Video ist noch verdeckt');

		await knopf.tap();
		await expect(b.locator('img')).toHaveAttribute('src', `${API}/bilder/f-eins/klein.webp`);
		const neu = page.waitForEvent('popup');
		await knopf.tap();
		await (await neu).close();
	});

	test('viele Bilder: die Reihe scrollt, nicht die Seite', async ({ page }) => {
		const photos = Array.from({ length: 6 }, (_, position) => ({ id: `f-${position}`, position, width: 800, height: 600 }));
		await presse(page, [beitrag('eins', { photos })]);
		await expect(page.getByRole('button', { name: /Verdeckt/ })).toHaveCount(6);
		expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
		const reihe = page.getByTestId('beitrag').locator('.bilder');
		expect(await reihe.evaluate((e) => e.clientWidth)).toBeLessThanOrEqual(390);
		expect(await reihe.evaluate((e) => e.scrollWidth > e.clientWidth)).toBe(true);
	});

	test('auch die Presse liest, dass der Ort von Hand gesetzt ist', async ({ page }) => {
		await presse(page, [beitrag('eins', { ort_quelle: 'hand' })]);
		await expect(page.getByTestId('ort-quelle')).toHaveText('Ort von Hand gesetzt');
	});

	test('Link währenddessen gesperrt: der Hinweis statt einer Fehlerzeile', async ({ page }) => {
		page.on('dialog', (d) => d.accept());
		await presse(page);
		await page.route(`**${API}/beitraege/eins/geraet-sperre`, (r) => r.fulfill({ status: 404, json: { detail: 'Dieser Link gilt nicht mehr' } }));
		await page.getByRole('button', { name: 'Gerät sperren' }).first().tap();
		await expect(page.getByRole('alert')).toContainText('Dieser Link gilt nicht mehr.');
	});

	test('eine Absage steht im Klartext da', async ({ page }) => {
		page.on('dialog', (d) => d.accept());
		const liste = [beitrag('eins'), beitrag('zwei')];
		await presse(page, liste);
		await expect(page.getByTestId('beitrag')).toHaveCount(2);
		// Inzwischen fiel ein Beitrag weg; das soll nach der Absage zu sehen sein.
		liste.pop();
		await page.route(`**${API}/beitraege/eins/geraet-sperre`, (r) =>
			r.fulfill({ status: 409, json: { detail: { grund: 'kein_geraet', meldung: 'Zu diesem Beitrag ist kein Gerät bekannt.' } } }));
		await page.getByRole('button', { name: 'Gerät sperren' }).first().tap();
		await expect(page.getByTestId('beitrag')).toHaveCount(1);
		await expect(page.getByRole('alert')).toHaveText('Zu diesem Beitrag ist kein Gerät bekannt.');
	});

	test('der Text zum Bild steht auch im Namen des Knopfes', async ({ page }) => {
		await presse(page, [beitrag('An der Grenze', { quelle: 'telegram', ort_quelle: null, neues_geraet: false })]);
		await expect(page.getByRole('button', { name: 'Foto 1 von 2 groß ansehen: An der Grenze' })).toBeVisible();
	});

	test('voller Konvoi: der Hinweis nennt ihn und geht nach dem Aufräumen', async ({ page }) => {
		const konvois = [
			{ id: 'c-alb', display_name: 'Konvoi Albanien', color: null, voll: true },
			{ id: 'c-kos', display_name: 'Konvoi Kosovo', color: null, voll: false },
		];
		await presse(page, [beitrag('eins')], {
			[`GET ${API}`]: () => ({ title: 'Grenzkonvoi 2026', link_name: 'Pressestelle', expires_at: '2027-01-30T00:00:00Z', konvois, wartend: 1 }),
			[`PUT ${API}/beitraege/eins`]: () => {
				konvois[0].voll = false;
				return beitrag('eins', { status: 'abgelehnt' });
			},
		});
		const hinweis = page.getByTestId('konvoi-voll');
		await expect(hinweis).toHaveCount(1);
		await expect(hinweis).toHaveText('Konvoi Albanien: Viele Beiträge neuer Geräte warten. Bitte aufräumen.');
		await page.getByRole('button', { name: 'Ablehnen' }).tap();
		await expect(hinweis).toHaveCount(0);
		await expect(page.getByTestId('beitrag')).toContainText('abgelehnt');
	});
});

// ── Die Aufrufe der echten App ───────────────────────────────────────────

test('Org-Admin schickt die Aufrufe an die richtigen Adressen, Reiterwechsel verwirft den Link', async ({ page }) => {
	page.on('dialog', (d) => d.accept());
	await orgAdmin(page);
	const org = '/api/org/aktionsseiten/a-1';
	const zeile = {
		id: 'fl-1', convoy_id: 'c-alb', name: 'Foto-Link', expires_at: '2027-03-01T00:00:00Z', revoked_at: null as string | null,
		created_at: '2026-12-27T18:00:00Z', gueltig: true, beitraege: 1, voll: false,
	};
	// Wie der Server: Jeder neue Link steht danach in der Liste, der ersetzte ist gesperrt.
	let liste = [zeile];
	const neuerLink = (n: number) => {
		const z = { ...zeile, id: `fl-${n}`, beitraege: 0 };
		liste = [z, ...liste];
		return { ...z, link: `https://x.example/foto#tok_Foto_${n}` };
	};
	const antworten: Record<string, Antwort> = {
		...GRUNDLAGE,
		'GET /api/org/aktionsseiten': [{
			id: 'a-1', slug: 's', title: 'Grenzkonvoi 2026', subtitle: null, facts: null, theme: 'neutral', delay_minutes: 120,
			show_destination: false, show_sender: true, welcome_note: null, valid_until: null, enabled: true, active: true,
			endpoint: 'https://x.example/api', created_at: '2026-12-01T00:00:00Z',
			convoys: [{ convoy_id: 'c-alb', convoy_name: 'KV 3 / Los B', display_name: 'Konvoi Albanien', destination_label: null, destination_point: null, color: null }],
		}],
		'GET /api/convoys/': [],
		'GET /api/org/aktionsseiten/telegram': { eingerichtet: false },
		'GET /api/org/aktionsseiten/whatsapp': { eingerichtet: false, aktiv: false },
		[`GET ${org}/telegram`]: { gruppen: [], presse: [] },
		[`GET ${org}/whatsapp`]: { konvois: [] },
		[`GET ${org}/presse-links`]: [],
		[`GET ${org}/foto-links`]: () => liste,
		[`GET ${org}/beitraege`]: [beitrag('eins')],
		[`POST ${org}/foto-links`]: () => neuerLink(2),
		[`POST ${org}/foto-links/fl-1/ersetzen`]: () => {
			const neu = neuerLink(3);
			Object.assign(zeile, { revoked_at: '2026-12-27T18:05:00Z', gueltig: false });
			return neu;
		},
	};
	await page.unrouteAll({ behavior: 'ignoreErrors' });
	const gesendet = await mockApi(page, antworten);
	await page.goto(`/o/${SLUG}/admin`, { waitUntil: 'domcontentloaded' });
	await page.locator('.tab', { hasText: 'Aktionsseiten' }).click();
	const fotos = page.getByTestId('fotos-von-unterwegs');
	await fotos.locator('summary').click();
	await fotos.getByRole('button', { name: 'Foto-Link anlegen' }).click();
	await expect(fotos.getByTestId('foto-link-url')).toHaveText('https://x.example/foto#tok_Foto_2');

	await page.locator('.tab', { hasText: 'Mitglieder' }).click();
	await expect(fotos).toHaveCount(0);
	await page.locator('.tab', { hasText: 'Aktionsseiten' }).click();
	await fotos.locator('summary').click();
	await expect(fotos.getByTestId('foto-link-zeile')).toHaveCount(2);
	await expect(fotos.getByTestId('foto-link-url')).toHaveCount(0);

	await fotos.getByRole('button', { name: 'Ersetzen …' }).last().click();
	await fotos.getByRole('button', { name: 'Link ersetzen' }).click();
	await expect(fotos.getByTestId('foto-link-url')).toHaveText('https://x.example/foto#tok_Foto_3');
	await expect(fotos.getByTestId('foto-link-zeile')).toHaveCount(3);
	await fotos.getByTestId('foto-link-zeile').first().getByRole('button', { name: 'Sperren' }).click();
	await fotos.getByRole('button', { name: 'Gerät sperren' }).click();
	await expect.poll(() => gesendet.length).toBe(4);
	expect(gesendet).toEqual([
		{ methode: 'POST', pfad: `${org}/foto-links`, koerper: { convoy_id: 'c-alb', name: null } },
		{ methode: 'POST', pfad: `${org}/foto-links/fl-1/ersetzen`, koerper: { wartende_ablehnen: false } },
		{ methode: 'DELETE', pfad: `${org}/foto-links/fl-3`, koerper: null },
		{ methode: 'POST', pfad: `${org}/beitraege/eins/geraet-sperre`, koerper: {} },
	]);
});

// ── Lesbar und am Telefon bedienbar ──────────────────────────────────────

for (const design of ['dark', 'light']) {
	test(`lesbar und ohne seitliches Scrollen (${design})`, async ({ page }) => {
		await page.setViewportSize({ width: 390, height: 844 });
		await page.addInitScript((d) => {
			localStorage.setItem('convoyplan-theme', d);
			localStorage.setItem('convoyplan.klappbar.aktionsseite-a-1', 'auf');
		}, design);
		const { fotos, bosnien } = await oeffnen(page, '&foto_voll=1');
		await bosnien.getByRole('button', { name: 'Foto-Link anlegen' }).click();
		await expect(fotos.getByTestId('foto-link-url')).toBeVisible();
		await bosnien.getByRole('button', { name: 'Ersetzen …' }).last().click();
		const messen = async (auswahl: string) => {
			await page.evaluate((d) => document.documentElement.setAttribute('data-theme', d), design);
			await uebergaengeAbwarten(page);
			return zuSchwach(page, auswahl, true);
		};
		const e = await messen('[data-testid="fotos-von-unterwegs"] *');
		expect(e.geprueft).toBeGreaterThan(30);
		expect(e.schwach).toEqual([]);
		expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);

		await presse(page, [beitrag('eins'), beitrag('zwei', { geraet_gesperrt: true, neues_geraet: false })]);
		await expect(page.getByTestId('beitrag')).toHaveCount(2);
		expect((await messen('.presse-seite *')).schwach).toEqual([]);
	});
}
