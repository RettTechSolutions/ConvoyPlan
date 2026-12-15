import { test, expect, type Page } from '@playwright/test';
import { blockExternal, fahrzeug, mockTrack, position, trackPayload } from './fixtures';

// Die Kartenansicht für die Begleit-App (`/track/<slug>/karte`). Die App zeigt
// sie in einem WebView neben ihrem eigenen Live-Kanal. Zusagen, die man der
// Karte nicht ansieht:
//
// - **Sie liest nur.** Keine Gerätekennung am Kanal und kein einziger
//   gesendeter Frame — sonst belegte der WebView das Fahrzeug, das die App
//   gerade belegt („ein Fahrzeug, ein Gerät").
// - **Das Token kommt aus dem `sessionStorage`**, wohin die App es legt, und
//   steht nirgends in der Adresse der Seite.
// - **Ohne Token keine Passwortmaske**, nur ein Satz.
// - **„Mein Fahrzeug" nur für ein Fahrzeug des Konvois.**

const SLUG = 'Qat9zBYn';
const LINIE = { type: 'LineString', coordinates: [[13.4, 52.5], [13.5, 52.6]] };

type Kanal = { url: string; gesendet: unknown[]; senden: (n: unknown) => void };

async function kanal(page: Page): Promise<() => Kanal> {
	let k: Kanal | null = null;
	await page.routeWebSocket(`**/api/ws/track/${SLUG}**`, (ws) => {
		const gesendet: unknown[] = [];
		ws.onMessage((roh) => gesendet.push(String(roh)));
		k = { url: ws.url(), gesendet, senden: (n) => ws.send(JSON.stringify(n)) };
	});
	return () => {
		if (!k) throw new Error('Kein Kanal');
		return k;
	};
}

const FAHRZEUGE = [
	fahrzeug({ id: 'v1', name: 'HLF 20', callsign: 'Florian 1/46', vehicle_status: 'en_route' }),
	fahrzeug({ id: 'v2', name: 'MTW', callsign: 'Florian 1/19', position: 2 }),
];

async function oeffnen(page: Page, adresse = `/track/${SLUG}/karte`, positionen = [position('v1')]) {
	await blockExternal(page);
	await page.route('**/api/track/*', (route) =>
		route.fulfill({ json: { ...trackPayload('driver', FAHRZEUGE, positionen), geojson: LINIE } }),
	);
	const k = await kanal(page);
	await page.goto(adresse, { waitUntil: 'domcontentloaded' });
	await expect(page.getByRole('button', { name: 'Ganze Route' })).toBeVisible();
	await expect.poll(() => { try { return k().url; } catch { return ''; } }).not.toBe('');
	return k;
}

test('liest nur: keine Gerätekennung am Kanal, kein gesendeter Frame', async ({ page }) => {
	const k = await oeffnen(page, `/track/${SLUG}/karte?fahrzeug=v1`);
	expect(new URL(k().url).searchParams.has('client')).toBe(false);

	// Was die Track-Seite auf eine Belegungsliste hin tut, ist ein `belegen` —
	// hier darf es keines geben, auch nicht nach Positionen und Status.
	k().senden({ type: 'belegungen', vehicle_ids: ['v1'] });
	k().senden({ type: 'position', vehicle_id: 'v2', lat: 52.55, lon: 13.45, speed_kmh: 40, heading: 90 });
	k().senden({ type: 'status_update', vehicle_id: 'v1', vehicle_status: 'technical_halt' });
	await page.getByRole('button', { name: 'Mein Fahrzeug' }).click();
	await page.getByRole('button', { name: 'Ganzer Konvoi' }).click();
	await page.getByRole('button', { name: 'Nur bis nächsten Wegpunkt' }).click();
	await page.waitForTimeout(500);
	expect(k().gesendet).toEqual([]);
});

test('zeigt Positionen live, so wie der Server sie sendet (`type: \'position\'`)', async ({ page }) => {
	// Ohne Position beim Laden gibt es keinen Konvoi-Knopf. Erst die Position
	// aus dem Kanal bringt ihn — in der Form, die `track.py`, `geraete.py` und
	// `tracking.py` senden. Ein Frame ohne `type` gibt es vom Server nicht.
	const k = await oeffnen(page, `/track/${SLUG}/karte`, []);
	await expect(page.getByRole('button', { name: 'Ganzer Konvoi' })).toHaveCount(0);
	k().senden({ type: 'position', vehicle_id: 'v2', lat: 52.55, lon: 13.45, speed_kmh: 40, heading: 90 });
	await expect(page.getByRole('button', { name: 'Ganzer Konvoi' })).toBeVisible();
});

test('zeigt „Mein Fahrzeug" nur für ein Fahrzeug des Konvois', async ({ page }) => {
	await oeffnen(page, `/track/${SLUG}/karte?fahrzeug=v1`);
	await expect(page.getByRole('button', { name: 'Ganzer Konvoi' })).toBeVisible();
	await expect(page.getByRole('button', { name: 'Mein Fahrzeug' })).toBeVisible();

	await oeffnen(page, `/track/${SLUG}/karte`);
	await expect(page.getByRole('button', { name: 'Mein Fahrzeug' })).toHaveCount(0);

	await oeffnen(page, `/track/${SLUG}/karte?fahrzeug=fremd`);
	await expect(page.getByRole('button', { name: 'Ganzer Konvoi' })).toBeVisible();
	await expect(page.getByRole('button', { name: 'Mein Fahrzeug' })).toHaveCount(0);
});

test('nimmt das Token aus dem sessionStorage und nie aus der Adresse', async ({ page }) => {
	await page.addInitScript(([slug]) => sessionStorage.setItem(`track_token_${slug}`, 'sitzung-aus-der-app'), [SLUG]);
	const kopf: (string | null)[] = [];
	page.on('request', (r) => { if (r.url().includes(`/api/track/${SLUG}`)) kopf.push(r.headers()['x-track-token'] ?? null); });

	const k = await oeffnen(page);
	expect(kopf).toContain('sitzung-aus-der-app');
	expect(new URL(k().url).searchParams.get('token')).toBe('sitzung-aus-der-app');
	expect(page.url()).not.toContain('sitzung-aus-der-app');
});

test('ein Passwortlink ohne Token zeigt einen Satz und keine Maske', async ({ page }) => {
	await blockExternal(page);
	await mockTrack(page, { scope: 'track', password: 'geheim' });
	await page.goto(`/track/${SLUG}/karte`, { waitUntil: 'domcontentloaded' });
	await expect(page.getByTestId('karte-hinweis')).toContainText('in der App neu');
	await expect(page.locator('input')).toHaveCount(0);
});
