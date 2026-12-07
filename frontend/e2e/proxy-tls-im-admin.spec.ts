import { test, expect, type Page } from '@playwright/test';
import { mockApi, GRUNDLAGE, BENUTZER, ORGS } from './kontextmenue-attrappe';

/**
 * Die Zusagen der Karte „HTTPS-Zertifikat" im Admin-Portal (System):
 * - der TLS-Modus lässt sich nach der Einrichtung ändern; geschickt wird nur der
 *   Modus, beim eigenen Zertifikat dazu Zertifikat und Schlüssel;
 * - eingestellt Let's Encrypt, ausgeliefert die interne CA (der gemeldete Fall,
 *   2026-12-07) ist am Reiter „System" zu sehen, bevor ein Update das Portal
 *   unerreichbar macht;
 * - Let's Encrypt fragt vorher nach; abgelehnt geht nichts hinaus;
 * - eine Ablehnung des Backends steht mit Begründung in der Karte.
 */

const INTERN = {
	aussteller: 'Caddy Local Authority - ECC Intermediate',
	gueltig_bis: '2026-12-08T00:00:00+00:00',
	intern: true,
};

function stand(extra: Record<string, unknown> = {}) {
	return {
		domain: 'beta.intern.example', modus: 'letsencrypt', datei_modus: 'letsencrypt',
		installer_modus: 'internal', eigenes_zertifikat: false, ausgeliefert: INTERN,
		hinweise: ['Eingestellt ist Let\'s Encrypt, Caddy liefert aber ein Zertifikat seiner internen Zertifizierungsstelle aus.'],
		...extra,
	};
}

async function oeffnen(page: Page, antworten: Record<string, unknown> = {}) {
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/admin/proxy/tls': stand(),
		...antworten,
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	return aufrufe;
}

function karte(page: Page) {
	return page.locator('.section', { hasText: 'HTTPS-Zertifikat' });
}

async function systemReiter(page: Page) {
	await page.locator('.tab', { hasText: /^System(?!übersicht)/ }).click();
	await expect(karte(page)).toBeVisible();
	return karte(page);
}

test('der gemeldete Fall steht am Reiter, bevor jemand ihn öffnet', async ({ page }) => {
	await oeffnen(page);
	await expect(page.getByTestId('system-hinweis')).toHaveText('!');
	const k = await systemReiter(page);
	await expect(k.getByTestId('tls-kopf-status')).toHaveText('Zertifikat prüfen');
	await expect(k.getByTestId('tls-eingestellt')).toHaveText("Let's Encrypt");
	await expect(k.getByTestId('tls-ausgeliefert')).toContainText('Caddy Local Authority');
	await expect(k.getByTestId('tls-hinweis')).toHaveCount(1);
});

test('ohne Widerspruch kein Hinweis am Reiter', async ({ page }) => {
	await oeffnen(page, {
		'GET /api/admin/proxy/tls': stand({
			modus: 'internal', datei_modus: 'internal', hinweise: [],
		}),
	});
	const k = await systemReiter(page);
	await expect(k.getByTestId('tls-eingestellt')).toHaveText('Interne Zertifizierungsstelle (Caddy)');
	await expect(page.getByTestId('system-hinweis')).toHaveCount(0);
	await expect(k.getByTestId('tls-kopf-status')).toHaveCount(0);
});

test('auf die interne CA wechseln schickt nur den Modus', async ({ page }) => {
	const aufrufe = await oeffnen(page, {
		'PUT /api/admin/proxy/tls': stand({
			modus: 'internal', datei_modus: 'internal', hinweise: [], dauerhaft: true,
			meldung: 'Caddy verwendet jetzt die interne Zertifizierungsstelle.',
		}),
	});
	const k = await systemReiter(page);
	const knopf = k.getByRole('button', { name: 'Übernehmen' });
	await expect(knopf).toBeDisabled();
	await k.getByLabel('Interne Zertifizierungsstelle (Caddy)').check();
	await knopf.click();
	await expect(k.getByTestId('tls-meldung')).toContainText('interne Zertifizierungsstelle');
	expect(aufrufe.filter((a) => a.methode === 'PUT')).toEqual([
		{ methode: 'PUT', pfad: '/api/admin/proxy/tls', koerper: { modus: 'internal', cert_pem: '', key_pem: '' } },
	]);
	await expect(k.getByTestId('tls-eingestellt')).toHaveText('Interne Zertifizierungsstelle (Caddy)');
	await expect(page.getByTestId('system-hinweis')).toHaveCount(0);
});

test('eigenes Zertifikat schickt Zertifikat und Schlüssel mit', async ({ page }) => {
	const aufrufe = await oeffnen(page, {
		'PUT /api/admin/proxy/tls': stand({ modus: 'custom', datei_modus: 'custom', hinweise: [], dauerhaft: true }),
	});
	const k = await systemReiter(page);
	await k.getByLabel('Eigenes Zertifikat').check();
	await k.getByRole('textbox', { name: 'Zertifikat' }).fill('-----BEGIN CERTIFICATE-----\nAAA\n-----END CERTIFICATE-----');
	await k.getByRole('textbox', { name: 'Schlüssel' }).fill('-----BEGIN PRIVATE KEY-----\nBBB\n-----END PRIVATE KEY-----');
	await k.getByRole('button', { name: 'Übernehmen' }).click();
	await expect.poll(() => aufrufe.find((a) => a.methode === 'PUT')?.koerper).toEqual({
		modus: 'custom',
		cert_pem: '-----BEGIN CERTIFICATE-----\nAAA\n-----END CERTIFICATE-----',
		key_pem: '-----BEGIN PRIVATE KEY-----\nBBB\n-----END PRIVATE KEY-----',
	});
});

test("Let's Encrypt fragt nach; abgelehnt geht nichts hinaus", async ({ page }) => {
	const aufrufe = await oeffnen(page, {
		'GET /api/admin/proxy/tls': stand({ modus: 'internal', datei_modus: 'internal', hinweise: [], ausgeliefert: INTERN }),
	});
	const k = await systemReiter(page);
	await k.getByLabel("Let's Encrypt").check();
	page.once('dialog', (d) => d.dismiss());
	await k.getByRole('button', { name: 'Übernehmen' }).click();
	await page.waitForTimeout(200);
	expect(aufrufe.filter((a) => a.methode === 'PUT')).toEqual([]);
});

test('eine Ablehnung steht mit Begründung in der Karte', async ({ page }) => {
	await oeffnen(page);
	await page.route('**/api/admin/proxy/tls', (route) =>
		route.request().method() === 'PUT'
			? route.fulfill({ status: 422, json: { detail: 'Caddy hat die neue Konfiguration nicht übernommen. Geändert wurde nichts.' } })
			: route.fallback(),
	);
	const k = await systemReiter(page);
	await k.getByLabel('Interne Zertifizierungsstelle (Caddy)').check();
	await k.getByRole('button', { name: 'Übernehmen' }).click();
	await expect(k.getByTestId('tls-fehler')).toContainText('Geändert wurde nichts');
	await expect(k.getByTestId('tls-eingestellt')).toHaveText("Let's Encrypt");
});
