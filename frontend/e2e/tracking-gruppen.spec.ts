import { test, expect, type Page, type WebSocketRoute } from '@playwright/test';
import { blockExternal, konvoiFahrzeug, mockOrgPortal, position, toene, tonZaehler } from './fixtures';

// Ein geteilter Konvoi in der Tracking-Ansicht: Stamm und Gruppen haben je ihre eigene
// Ansicht, dazwischen wechselt man oben in der Seitenleiste. Wer für ein Fahrzeug sendet,
// zieht mit ihm um — ohne dass Senden, Belegung oder Meldungsliste abreißen. Wer nur
// zusieht, bleibt, wo er ist.

const SLUG = 'thw-musterstadt';
const STAMM = '22222222-2222-2222-2222-222222222222';
const GRUPPE = '33333333-3333-3333-3333-333333333333';
const LF = { id: 'v1', name: 'LF 10', callsign: 'Florian 1/44' };
const ELW = { id: 'v2', name: 'ELW 1', callsign: 'Florian 1/11' };

type Fz = ReturnType<typeof konvoiFahrzeug>;
const konvoi = (id: string, fahrzeuge: Fz[]) => ({
	id, name: id === STAMM ? 'Verlegung Nord' : 'Gruppe Ost', organization: 'THW OV Musterstadt',
	start_time: '2026-09-18T14:00:00Z', status: 'active', waypoints: [], convoy_vehicles: fahrzeuge,
	parent_convoy_id: id === STAMM ? null : STAMM,
	geteilt_at: id === STAMM ? null : '2026-09-18T15:00:00Z',
});

async function oeffnen(page: Page, start: { stamm: Fz[]; gruppe?: Fz[] }) {
	const stand = { ...start };
	const verbindungen: { url: string; ws: WebSocketRoute }[] = [];
	const frames: Record<string, unknown>[] = [];
	const aufrufe: string[] = [];
	await tonZaehler(page);
	await page.context().grantPermissions(['geolocation']);
	await page.context().setGeolocation({ latitude: 50.15, longitude: 8.66 });
	await page.routeWebSocket(/\/api\/ws\/tracking\//, (ws) => {
		verbindungen.push({ url: ws.url(), ws });
		ws.onMessage((roh) => {
			const n = JSON.parse(String(roh));
			if (n.type === 'ping') ws.send(JSON.stringify({ type: 'pong' }));
			else frames.push(n);
		});
		ws.send(JSON.stringify({ type: 'belegungen', vehicle_ids: [] }));
	});
	await blockExternal(page);
	await mockOrgPortal(page, { slug: SLUG, convoyId: STAMM, rolle: 'planer' });
	await page.route(/\/api\/convoys(\/.*)?$/, (route) => {
		const pfad = new URL(route.request().url()).pathname.replace(/\/$/, '');
		aufrufe.push(`${route.request().method()} ${pfad}`);
		if (pfad === '/api/convoys') {
			return route.fulfill({ json: [konvoi(STAMM, stand.stamm), ...(stand.gruppe ? [konvoi(GRUPPE, stand.gruppe)] : [])] });
		}
		const id = pfad.split('/')[3]!;
		const hier = id === STAMM ? stand.stamm : stand.gruppe ?? [];
		if (pfad.endsWith('/route')) return route.fulfill({ json: null });
		if (pfad.endsWith('/tracker')) return route.fulfill({ json: [] });
		if (pfad.endsWith('/positions')) return route.fulfill({ json: hier.map((f) => position(f.vehicle.id)) });
		if (route.request().method() !== 'GET') return route.fulfill({ json: { status: 'ok' } });
		return route.fulfill({ json: konvoi(id, hier) });
	});
	await page.goto(`/o/${SLUG}/tracking/${STAMM}`, { waitUntil: 'domcontentloaded' });
	await expect.poll(() => verbindungen.length).toBe(1);
	await expect(page.locator('.vehicle-row').first()).toBeAttached();
	return {
		stand, frames, aufrufe, verbindungen,
		senden: (n: unknown) => verbindungen.at(-1)!.ws.send(JSON.stringify(n)),
	};
}

const umschalter = (page: Page) => page.getByRole('navigation', { name: 'Gruppen' });
const zeilen = (page: Page) => page.locator('.vehicle-row');
const meine = (page: Page) => page.getByLabel('Meine Position');
const name = (page: Page) => page.locator('.convoy-name');

test('ohne Teilung gibt es keinen Umschalter', async ({ page }) => {
	const g = await oeffnen(page, { stamm: [konvoiFahrzeug({ vehicle: LF })] });
	await expect.poll(() => g.aufrufe.includes('GET /api/convoys')).toBe(true);
	await expect(umschalter(page)).toHaveCount(0);
});

test('wechselt zur Gruppe und zurück', async ({ page }) => {
	const g = await oeffnen(page, {
		stamm: [konvoiFahrzeug({ vehicle: LF })], gruppe: [konvoiFahrzeug({ vehicle: ELW })],
	});
	await expect(umschalter(page).getByRole('button', { name: 'Verlegung Nord' })).toHaveAttribute('aria-current', 'true');

	await umschalter(page).getByRole('button', { name: 'Gruppe Ost' }).click();
	await expect(page).toHaveURL(new RegExp(`/tracking/${GRUPPE}$`));
	await expect(name(page)).toHaveText('Gruppe Ost');
	await expect(zeilen(page)).toHaveCount(1);
	await expect(zeilen(page)).toContainText('ELW 1');
	// Der Live-Kanal ist der der Gruppe.
	await expect.poll(() => g.verbindungen.at(-1)!.url).toContain(GRUPPE);

	await umschalter(page).getByRole('button', { name: 'Verlegung Nord' }).click();
	await expect(zeilen(page)).toContainText('LF 10');
	await expect.poll(() => g.verbindungen.at(-1)!.url).toContain(STAMM);

	// Und mit der Zurück-Taste des Browsers.
	await page.goBack();
	await expect(zeilen(page)).toContainText('ELW 1');
});

test('Punkt bei offenem Alarm nebenan, weg nach Quittung', async ({ page }) => {
	await page.clock.install();
	const defekt = { vehicle: ELW, vehicle_status: 'breakdown', status_changed_at: '2026-09-18T15:30:00Z' };
	const g = await oeffnen(page, { stamm: [konvoiFahrzeug({ vehicle: LF })], gruppe: [konvoiFahrzeug(defekt)] });
	const nebenan = umschalter(page).getByRole('button', { name: 'Gruppe Ost, offener Alarm' });
	await expect(nebenan).toBeVisible();

	g.stand.gruppe = [konvoiFahrzeug({ ...defekt, alarm_quittiert_von: 'Zugführer', alarm_quittiert_at: '2026-09-18T15:31:00Z' })];
	await page.clock.runFor(16_000);
	await expect(umschalter(page).getByRole('button', { name: 'Gruppe Ost', exact: true })).toBeVisible();
	await expect(nebenan).toHaveCount(0);
});

test('am Telefon steht der Punkt am geschlossenen Menü, umschalten geht dort auch', async ({ page }) => {
	await page.setViewportSize({ width: 390, height: 844 });
	await oeffnen(page, {
		stamm: [konvoiFahrzeug({ vehicle: LF })],
		gruppe: [konvoiFahrzeug({ vehicle: ELW, vehicle_status: 'technical_halt' })],
	});
	await page.getByRole('button', { name: 'Menü, offener Alarm in einer anderen Gruppe' }).click();
	const knopf = umschalter(page).getByRole('button', { name: /Gruppe Ost/ });
	expect((await knopf.boundingBox())!.height).toBeGreaterThanOrEqual(40);
	await knopf.click();
	await expect(page.locator('.topbar-name')).toHaveText('Gruppe Ost');
});

test('sendendes Gerät wechselt mit', async ({ page }) => {
	const lfAlarm = konvoiFahrzeug({ vehicle: LF, vehicle_status: 'breakdown', status_changed_at: '2026-09-18T15:30:00Z' });
	const g = await oeffnen(page, { stamm: [lfAlarm, konvoiFahrzeug({ position: 2, vehicle: ELW, vehicle_status: 'en_route' })] });
	await meine(page).selectOption('v2');
	await page.getByRole('button', { name: /GPS senden/ }).click();
	await expect(page.getByText('GPS aktiv – Position wird übertragen')).toBeVisible();

	// Geteilt: Der ELW fährt in der Gruppe. Beide Frames kommen kurz hintereinander.
	g.stand.stamm = [lfAlarm];
	g.stand.gruppe = [konvoiFahrzeug({ vehicle: ELW, vehicle_status: 'en_route' })];
	g.aufrufe.length = 0;
	g.senden({ type: 'gruppen_geaendert' });
	g.senden({ type: 'gruppe', vehicle_id: 'v2', gruppe: { id: GRUPPE, name: 'Gruppe Ost' } });

	await expect(page).toHaveURL(new RegExp(`/tracking/${GRUPPE}$`));
	await expect(name(page)).toHaveText('Gruppe Ost');
	await expect(zeilen(page)).toHaveCount(1);
	await expect(umschalter(page)).toBeVisible();

	// Senden, Belegung und Kanal laufen weiter.
	await expect(meine(page)).toHaveValue('v2');
	await expect(page.getByText('GPS aktiv – Position wird übertragen')).toBeVisible();
	await page.context().setGeolocation({ latitude: 50.16, longitude: 8.67 });
	await expect.poll(() => g.frames.filter((f) => f.lat === 50.16 && f.vehicle_id === 'v2').length).toBeGreaterThan(0);
	expect(g.verbindungen).toHaveLength(1);
	expect(g.frames.filter((f) => f.type === 'freigeben')).toHaveLength(0);
	expect(g.aufrufe.filter((a) => a.startsWith('DELETE'))).toHaveLength(0);
	// Trotz zweier Frames nur einmal geladen.
	expect(g.aufrufe.filter((a) => a === `GET /api/convoys/${GRUPPE}`)).toHaveLength(1);

	// Umschalten nähme dem Fahrzeug das Senden — dafür erst stoppen.
	await expect(umschalter(page).getByRole('button', { name: /Verlegung Nord/ })).toBeDisabled();

	// Die Meldungsliste bleibt stehen, und nichts hat getönt.
	await page.getByRole('button', { name: /^Status/ }).click();
	await expect(page.locator('.alert-row')).toHaveCount(1);
	expect(await toene(page)).toBe(0);
});

test('nach dem Umzug verbindet sich das Gerät mit seiner Gruppe neu', async ({ page }) => {
	const g = await oeffnen(page, { stamm: [konvoiFahrzeug({ vehicle: LF }), konvoiFahrzeug({ position: 2, vehicle: ELW, vehicle_status: 'en_route' })] });
	await meine(page).selectOption('v2');
	g.stand.stamm = [konvoiFahrzeug({ vehicle: LF })];
	g.stand.gruppe = [konvoiFahrzeug({ vehicle: ELW, vehicle_status: 'en_route' })];
	g.senden({ type: 'gruppe', vehicle_id: 'v2', gruppe: { id: GRUPPE, name: 'Gruppe Ost' } });
	await expect(name(page)).toHaveText('Gruppe Ost');
	await g.verbindungen[0]!.ws.close();
	await expect.poll(() => g.verbindungen.length, { timeout: 10_000 }).toBe(2);
	expect(g.verbindungen[1]!.url).toContain(GRUPPE);
	await expect.poll(() => g.frames.filter((f) => f.type === 'belegen').at(-1)?.vehicle_id).toBe('v2');
});

test('Fahrzeug nach dem Umzug abgegeben: die Ansicht bleibt bei der Gruppe und hört sie weiter', async ({ page }) => {
	const g = await oeffnen(page, { stamm: [konvoiFahrzeug({ vehicle: LF }), konvoiFahrzeug({ position: 2, vehicle: ELW, vehicle_status: 'en_route' })] });
	await meine(page).selectOption('v2');
	g.stand.stamm = [konvoiFahrzeug({ vehicle: LF })];
	g.stand.gruppe = [konvoiFahrzeug({ vehicle: ELW, vehicle_status: 'en_route' })];
	g.senden({ type: 'gruppe', vehicle_id: 'v2', gruppe: { id: GRUPPE, name: 'Gruppe Ost' } });
	await expect(name(page)).toHaveText('Gruppe Ost');
	await meine(page).selectOption('');
	await expect.poll(() => g.verbindungen.at(-1)!.url).toContain(GRUPPE);
	await expect(name(page)).toHaveText('Gruppe Ost');
});

test('ein Umzug eines anderen Fahrzeugs betrifft dieses Gerät nicht', async ({ page }) => {
	const g = await oeffnen(page, {
		stamm: [konvoiFahrzeug({ vehicle: LF })], gruppe: [konvoiFahrzeug({ vehicle: ELW })],
	});
	await meine(page).selectOption('v1');
	g.senden({ type: 'gruppe', vehicle_id: 'v2', gruppe: { id: GRUPPE, name: 'Gruppe Ost' } });
	g.senden({ type: 'status_update', vehicle_id: 'v1', vehicle_status: 'arrived' });
	await page.waitForTimeout(700);
	await expect(name(page)).toHaveText('Verlegung Nord');
	await expect(page).toHaveURL(new RegExp(`/tracking/${STAMM}$`));
});

test('Neuladen nach dem Teilen: das Gerät sendet in der Gruppe weiter', async ({ page }) => {
	await page.addInitScript((key) => {
		if (sessionStorage.getItem('gesetzt')) return;
		localStorage.setItem(key, JSON.stringify({ vehicleId: 'v2' }));
		sessionStorage.setItem('gesetzt', '1');
	}, `cp-tracking-session-${STAMM}`);
	await oeffnen(page, {
		stamm: [konvoiFahrzeug({ vehicle: LF })], gruppe: [konvoiFahrzeug({ vehicle: ELW, vehicle_status: 'en_route' })],
	});
	await expect(name(page)).toHaveText('Gruppe Ost');
	await expect(page.getByText('GPS aktiv – Position wird übertragen')).toBeVisible();
	await expect(meine(page)).toHaveValue('v2');
});

test('Zuschauer bleibt', async ({ page }) => {
	const g = await oeffnen(page, {
		stamm: [konvoiFahrzeug({ vehicle: LF }), konvoiFahrzeug({ position: 2, vehicle: ELW })],
	});
	await expect(zeilen(page)).toHaveCount(2);
	g.stand.stamm = [konvoiFahrzeug({ vehicle: LF })];
	g.stand.gruppe = [konvoiFahrzeug({ vehicle: ELW })];
	g.senden({ type: 'gruppen_geaendert' });

	await expect(zeilen(page)).toHaveCount(1);
	await expect(zeilen(page)).toContainText('LF 10');
	await expect(umschalter(page).getByRole('button', { name: 'Gruppe Ost' })).toBeVisible();
	await expect(page).toHaveURL(new RegExp(`/tracking/${STAMM}$`));
	await expect(page.locator('.maplibregl-marker', { hasText: 'Florian 1/11' })).toHaveCount(0);
	expect(await toene(page)).toBe(0);
});
