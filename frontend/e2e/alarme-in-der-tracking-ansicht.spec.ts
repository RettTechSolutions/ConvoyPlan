import { test, expect, type Page, type WebSocketRoute } from '@playwright/test';
import { blockExternal, konvoiFahrzeug, mockOrgPortal, toene, tonZaehler } from './fixtures';

// Die Meldungsliste der Tracking-Ansicht übersteht Neuladen und Funkloch: sie
// wird aus dem Fahrzeugzustand vorbelegt, ohne zu tönen. Dieselben Regeln wie
// im Fahrer-Link (`$lib/tracking/alarme.ts`).

const SLUG_ORG = 'thw-musterstadt';
const CONVOY = '22222222-2222-2222-2222-222222222222';
const ALARM_TS = '2026-09-23T09:12:44.123456+00:00';

async function oeffnen(page: Page, lfStatus: Record<string, unknown> = {}) {
	await tonZaehler(page);
	let verbindung: WebSocketRoute | null = null;
	await page.routeWebSocket(/\/api\/ws\/tracking\//, (ws) => {
		verbindung = ws;
		ws.send(JSON.stringify({ type: 'belegungen', vehicle_ids: [] }));
	});
	await blockExternal(page);
	await mockOrgPortal(page, {
		slug: SLUG_ORG, convoyId: CONVOY,
		fahrzeuge: [
			konvoiFahrzeug({ position: 1, vehicle: { id: 'v1', name: 'LF 10', callsign: 'Florian 1/44' }, ...lfStatus }),
			konvoiFahrzeug({ position: 2, vehicle: { id: 'v2', name: 'ELW 1', callsign: 'Florian 1/11' } }),
		],
	});
	await page.goto(`/o/${SLUG_ORG}/tracking/${CONVOY}`, { waitUntil: 'domcontentloaded' });
	await expect.poll(() => verbindung !== null).toBe(true);
	await page.getByRole('button', { name: /^Status/ }).click();
	return (n: unknown) => verbindung!.send(JSON.stringify(n));
}

const zeilen = (page: Page) => page.locator('.alert-row');
const ausfall = (ts: string) => ({
	type: 'alert', alert_type: 'breakdown', vehicle_id: 'v1', vehicle_label: 'Florian 1/44',
	level: 'total', note: 'Kupplung', ts,
});

test('ein Alarm von vor dem Öffnen steht in der Meldungsliste und tönt nicht', async ({ page }) => {
	await oeffnen(page, { vehicle_status: 'breakdown', status_note: 'Kupplung', status_changed_at: ALARM_TS });
	await page.getByTestId('alarme-einschalten').click();
	await expect(zeilen(page)).toHaveCount(1);
	await expect(zeilen(page)).toContainText('Kupplung');
	expect(await toene(page)).toBe(0);
});

test('derselbe Alarm live kommt nicht doppelt und tönt nicht', async ({ page }) => {
	const senden = await oeffnen(page, { vehicle_status: 'breakdown', status_changed_at: ALARM_TS });
	await page.getByTestId('alarme-einschalten').click();
	senden(ausfall('2026-09-23T11:12:44.123456+02:00'));
	senden({ type: 'status_update', vehicle_id: 'v2', vehicle_status: 'en_route' });
	await expect(zeilen(page)).toHaveCount(1);
	expect(await toene(page)).toBe(0);
});

test('Signal aus unterdrückt den Ton, Ton tönt', async ({ page }) => {
	const senden = await oeffnen(page);
	await page.getByTestId('alarme-einschalten').click();
	await page.getByLabel('Signal bei Ausfall').selectOption('aus');
	senden(ausfall(ALARM_TS));
	await expect(zeilen(page)).toHaveCount(1);
	expect(await toene(page)).toBe(0);

	senden({
		type: 'alert', alert_type: 'technical_halt', vehicle_id: 'v2', vehicle_label: 'Florian 1/11',
		level: null, note: null, ts: '2026-09-23T09:20:00Z',
	});
	await expect(zeilen(page)).toHaveCount(2);
	await expect.poll(() => toene(page)).toBeGreaterThan(0);
});

test('ein Alarm aus dem Funkloch steht nach dem Neuverbinden in der Liste, ohne Ton', async ({ page }) => {
	await tonZaehler(page);
	const verbindungen: WebSocketRoute[] = [];
	await page.routeWebSocket(/\/api\/ws\/tracking\//, (ws) => {
		verbindungen.push(ws);
		ws.send(JSON.stringify({ type: 'belegungen', vehicle_ids: [] }));
	});
	await blockExternal(page);
	const fahrzeuge = (lf: Record<string, unknown>) => [
		konvoiFahrzeug({ position: 1, vehicle: { id: 'v1', name: 'LF 10', callsign: 'Florian 1/44' }, ...lf }),
		konvoiFahrzeug({ position: 2, vehicle: { id: 'v2', name: 'ELW 1', callsign: 'Florian 1/11' } }),
	];
	await mockOrgPortal(page, { slug: SLUG_ORG, convoyId: CONVOY, fahrzeuge: fahrzeuge({}) });
	await page.goto(`/o/${SLUG_ORG}/tracking/${CONVOY}`, { waitUntil: 'domcontentloaded' });
	await expect.poll(() => verbindungen.length).toBe(1);
	await page.getByRole('button', { name: /^Status/ }).click();
	await page.getByTestId('alarme-einschalten').click();
	await expect(zeilen(page)).toHaveCount(0);

	await mockOrgPortal(page, {
		slug: SLUG_ORG, convoyId: CONVOY,
		fahrzeuge: fahrzeuge({ vehicle_status: 'breakdown', status_note: 'Kupplung', status_changed_at: ALARM_TS }),
	});
	await verbindungen[0].close();

	await expect.poll(() => verbindungen.length, { timeout: 15_000 }).toBeGreaterThan(1);
	await expect(zeilen(page)).toHaveCount(1);
	await expect(zeilen(page)).toContainText('Kupplung');
	expect(await toene(page)).toBe(0);
});

test('im Funkloch quittiert: nach dem Neuverbinden steht die Quittung da, das Banner ist weg', async ({ page }) => {
	await tonZaehler(page);
	const verbindungen: WebSocketRoute[] = [];
	await page.routeWebSocket(/\/api\/ws\/tracking\//, (ws) => {
		verbindungen.push(ws);
		ws.send(JSON.stringify({ type: 'belegungen', vehicle_ids: [] }));
	});
	await blockExternal(page);
	const fahrzeuge = (lf: Record<string, unknown>) => [
		konvoiFahrzeug({ position: 1, vehicle: { id: 'v1', name: 'LF 10', callsign: 'Florian 1/44' }, ...lf }),
		konvoiFahrzeug({ position: 2, vehicle: { id: 'v2', name: 'ELW 1', callsign: 'Florian 1/11' } }),
	];
	const laufend = { vehicle_status: 'breakdown', status_note: 'Kupplung', status_changed_at: ALARM_TS };
	await mockOrgPortal(page, { slug: SLUG_ORG, convoyId: CONVOY, fahrzeuge: fahrzeuge(laufend) });
	await page.goto(`/o/${SLUG_ORG}/tracking/${CONVOY}`, { waitUntil: 'domcontentloaded' });
	await expect.poll(() => verbindungen.length).toBe(1);
	await page.getByRole('button', { name: /^Status/ }).click();
	await expect(zeilen(page)).toHaveCount(1);
	await expect(page.locator('.alert-banner')).toBeVisible();

	await mockOrgPortal(page, {
		slug: SLUG_ORG, convoyId: CONVOY,
		fahrzeuge: fahrzeuge({ ...laufend, alarm_quittiert_at: '2026-09-23T09:13:10Z', alarm_quittiert_von: 'Anna Zugführer' }),
	});
	await verbindungen[0].close();

	await expect.poll(() => verbindungen.length, { timeout: 15_000 }).toBeGreaterThan(1);
	await expect(zeilen(page)).toContainText('Quittiert von Anna Zugführer');
	await expect(page.locator('.alert-banner')).toHaveCount(0);
});
