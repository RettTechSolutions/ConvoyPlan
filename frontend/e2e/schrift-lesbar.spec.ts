import { test, expect, type Page } from '@playwright/test';
import { blockExternal, fahrzeug, konvoiFahrzeug, mockOrgPortal, mockTrack, position } from './fixtures';
import { CONVOY as PLAN_KONVOI, GRUNDLAGE, KONVOI, adminBereich, mockApi, orgAdmin, planung } from './kontextmenue-attrappe';
import { uebergaengeAbwarten, zuSchwach } from './kontrast';

// Schrift ist in beiden Designs lesbar: in jedem Reiter von Planung, Org-Admin, Admin und
// Tracking hat graue und farbige Schrift (Hinweise, Status, Abzeichen, Fehler, Links)
// mindestens 4,5:1. Vorher lagen Grau bei 2,2 und die hellen Töne im hellen Design unter 2.
// Weiße Schrift zählt auf grünen Flächen mit, auf gefüllten Knöpfen in Markenfarbe nicht.

const HUELLE = 'http://localhost:4174';
const CONVOY = '11111111-1111-1111-1111-111111111111';

async function messen(page: Page, design: string, wo: string, auswahl = 'body *') {
	await page.evaluate((d) => {
		document.documentElement.setAttribute('data-theme', d);
		for (const x of document.querySelectorAll('details')) x.open = true;
	}, design);
	await uebergaengeAbwarten(page);
	const { schwach, geprueft } = await zuSchwach(page, auswahl, true);
	return { schwach: schwach.map((s) => `${wo}: ${s}`), geprueft };
}

/** Alle Reiter nacheinander öffnen und messen; Klappkarten stehen am Schreibtisch offen. */
async function reiter(page: Page, design: string, mindestens: number) {
	const alle = page.locator('.tab');
	const schwach: string[] = [];
	const n = await alle.count();
	expect(n).toBeGreaterThanOrEqual(mindestens);
	for (let i = 0; i < n; i++) {
		const name = (await alle.nth(i).innerText()).trim();
		await alle.nth(i).click();
		await page.waitForLoadState('networkidle');
		const e = await messen(page, design, name);
		expect(e.geprueft, name).toBeGreaterThan(5);
		schwach.push(...e.schwach);
	}
	return schwach;
}

for (const design of ['dark', 'light']) {
	test.describe(design === 'dark' ? 'dunkel' : 'hell', () => {
		test.beforeEach(({ page }) => page.addInitScript((d) => localStorage.setItem('convoyplan-theme', d), design));

		test('Planung', async ({ page }) => {
			// Startzeit gerade erreicht: Die Erinnerung steht über den Reitern und wird mitgemessen.
			const vorhin = new Date(Date.now() - 5 * 60_000);
			const start_time = new Date(vorhin.getTime() - vorhin.getTimezoneOffset() * 60_000).toISOString().slice(0, 19);
			const konvoi = { ...KONVOI, start_time };
			await planung(page, { 'GET /api/convoys/': [konvoi], [`GET /api/convoys/${PLAN_KONVOI}`]: konvoi });
			await expect(page.getByTestId('abmarsch-hinweis')).toBeVisible();
			expect(await reiter(page, design, 5)).toEqual([]);
		});

		test('Org-Admin', async ({ page }) => {
			await orgAdmin(page);
			expect(await reiter(page, design, 8)).toEqual([]);
		});

		test('Admin-Portal', async ({ page }) => {
			await adminBereich(page);
			expect(await reiter(page, design, 10)).toEqual([]);
		});

		test('Tracking-Ansicht', async ({ page }) => {
			await blockExternal(page);
			await mockOrgPortal(page, {
				slug: 'thw-musterstadt', convoyId: CONVOY,
				fahrzeuge: [konvoiFahrzeug({ vehicle_status: 'en_route', vehicle: { id: 'v1', name: 'HLF 20', callsign: 'Florian 1/46' } })],
				positionen: [position('v1')],
			});
			await page.goto(`/o/thw-musterstadt/tracking/${CONVOY}`, { waitUntil: 'domcontentloaded' });
			await page.getByLabel('Meine Position').selectOption('v1');
			expect(await reiter(page, design, 2)).toEqual([]);
		});

		test('Fahrer-Link', async ({ page }) => {
			await blockExternal(page);
			await mockTrack(page, {
				scope: 'driver', fahrzeuge: [fahrzeug({ id: 'v1', name: 'HLF 20', callsign: 'Florian 1/46', vehicle_status: 'en_route' })], positionen: [position('v1')],
			});
			await page.goto('/track/6dA4KrUG', { waitUntil: 'domcontentloaded' });
			await page.locator('.sidebar select').first().selectOption('v1');
			expect((await messen(page, design, 'Fahrer-Link')).schwach).toEqual([]);
		});

		test('Anmeldung, Status, Handbücher und Einzelkarten', async ({ page }) => {
			const { 'GET /api/auth/me': _sitzung, ...ohneSitzung } = GRUNDLAGE;
			await mockApi(page, ohneSitzung);
			const schwach: string[] = [];
			for (const pfad of ['/', '/admin', '/demo', '/o/km-plan/login', '/status', '/handbuecher', '/gibt-es-nicht']) {
				await page.goto(pfad, { waitUntil: 'networkidle' });
				schwach.push(...(await messen(page, design, pfad)).schwach);
			}
			for (const k of ['tracker', 'aktion', 'passkey', 'totp', 'feedback', 'region', 'konvoi']) {
				await page.goto(`${HUELLE}/?k=${k}`, { waitUntil: 'networkidle' });
				schwach.push(...(await messen(page, design, `Karte ${k}`, 'body *:not(.filler)')).schwach);
			}
			expect(schwach).toEqual([]);
		});
	});
}

// Viele farbige Texte stehen nur in einem Zustand da (Fehler, Erfolg, Verspätung), den der
// Rundgang oben nicht herstellt. Alle nehmen diese Variablen; sie halten auf jeder Fläche.
test('Farbvariablen halten auf jeder Fläche, getönt und in jeder Saison', async ({ page }) => {
	await blockExternal(page);
	await page.goto('/handbuecher', { waitUntil: 'networkidle' });
	const schwach: string[] = [];
	for (const design of ['dark', 'light']) {
		for (const saison of ['', 'halloween', 'advent', 'winter', 'fasching', 'ostern']) {
			await page.evaluate(({ design, saison }) => {
				const html = document.documentElement;
				html.setAttribute('data-theme', design);
				if (saison) html.setAttribute('data-saison', saison); else html.removeAttribute('data-saison');
				document.getElementById('probe')?.remove();
				const probe = document.body.appendChild(Object.assign(document.createElement('div'), { id: 'probe' }));
				const toene = { rot: '226,61,40', gelb: '210,120,30', gruen: '39,174,96', blau: '52,152,219' };
				for (const flaeche of ['bg', 'surface-1', 'surface-2', 'sidebar-bg']) {
					for (const [name, rgb] of [...Object.entries(toene), ['marke', '']]) {
						const grund = probe.appendChild(document.createElement('div'));
						grund.style.background = `var(--${flaeche})`;
						const text = grund.appendChild(document.createElement('span'));
						text.textContent = `${design} ${saison} ${name} auf ${flaeche}`;
						text.style.color = `var(--${name === 'marke' ? 'marke-schrift' : `hinweis-${name}`})`;
						if (rgb) text.style.background = `rgba(${rgb},.25)`;
					}
				}
				// Grüne Knöpfe und Banner, die Zweitzeile der Banner steht auf 90 % Deckkraft.
				for (const flaeche of ['gruen-flaeche', 'gruen-flaeche-hover']) {
					const grund = probe.appendChild(document.createElement('div'));
					grund.style.background = `var(--${flaeche})`;
					const text = grund.appendChild(document.createElement('span'));
					text.textContent = `${design} ${saison} weiß auf ${flaeche}`;
					text.style.cssText = 'color: #fff; opacity: .9';
				}
			}, { design, saison });
			const e = await zuSchwach(page, '#probe span');
			expect(e.geprueft).toBe(22);
			schwach.push(...e.schwach);
		}
	}
	expect(schwach).toEqual([]);
});
