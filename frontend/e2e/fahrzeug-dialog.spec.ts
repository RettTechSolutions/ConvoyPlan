import { test, expect, type Page } from '@playwright/test';
import { VORLAGEN } from '../src/lib/fahrzeug/vorlagen';
import { CONVOY, HLF, MTW, fahrzeug, planung, tab } from './kontextmenue-attrappe';

// Fahrzeug anlegen und bearbeiten im Dialog. Die Zusagen:
//  - eine Vorlage füllt Maße und Gewicht, sagt „nachmessen" und lässt sich ändern;
//    Name und Kennzeichen fasst sie nicht an;
//  - geschickt wird, was dasteht: geleert heißt `null`;
//  - ein Fehler in einem zugeklappten Abschnitt klappt ihn auf;
//  - scheitert das Speichern, bleibt die Eingabe; verwerfen geht nur mit Rückfrage.

const dialog = (page: Page, name = 'Neues Fahrzeug') => page.getByRole('dialog', { name });
async function neu(page: Page, extra: Record<string, unknown> = {}) {
	const aufrufe = await planung(page, { 'POST /api/vehicles/': fahrzeug('v-neu', 'WLF', null, 3), ...extra });
	await tab(page, 'Fahrzeuge').click();
	await page.locator('.section', { hasText: 'Meine Fahrzeuge' }).getByRole('button', { name: '+ Neu' }).click();
	await expect(dialog(page).getByLabel('Name *')).toBeFocused();
	return aufrufe;
}
const schreibend = (a: { methode: string; pfad: string; koerper: unknown }[]) => a.filter((x) => x.pfad.includes('vehicles'));

test('Vorlage wählen, Breite anpassen, speichern', async ({ page }) => {
	const aufrufe = await neu(page);
	const d = dialog(page);
	await d.getByLabel('Name *').fill('WLF');
	await d.getByRole('button', { name: /^16 t/ }).click();
	await expect(d.getByRole('button', { name: /^16 t/ })).toHaveAttribute('aria-pressed', 'true');
	await expect(d).toContainText('Höhe und Breite bitte nachmessen');
	await expect(d.getByLabel('Name *')).toHaveValue('WLF');
	await d.getByLabel('Breite mit Spiegeln (cm)').fill('298');
	await d.getByLabel('Länge (cm)').fill('');
	await d.getByRole('button', { name: 'Speichern' }).click();
	await expect(d).toHaveCount(0);

	await expect.poll(() => schreibend(aufrufe).length).toBe(2);
	const [anlegen, zuordnen] = schreibend(aufrufe);
	expect(anlegen).toMatchObject({ methode: 'POST', pfad: '/api/vehicles/' });
	expect(anlegen.koerper).toMatchObject({
		name: 'WLF', height_cm: 360, width_cm: 298, length_cm: null, weight_kg: 16000, axle_load_kg: 11500,
		propulsion: 'combustion', tank_capacity_l: null, staerke_soll_fuehrer: null,
	});
	// „Direkt zur Marschfolge" ist an, solange ein Konvoi gewählt ist.
	expect(zuordnen.pfad).toBe(`/api/convoys/${CONVOY}/vehicles`);
});

test('jede Vorlage besteht die eigene Prüfung', async ({ page }) => {
	expect(VORLAGEN.map((v) => v.name)).toEqual(['Pkw', 'Mini-Bus', '7,5 t', '16 t', '40 t']);
	for (const v of VORLAGEN) {
		const aufrufe = await neu(page);
		await dialog(page).getByLabel('Name *').fill(v.name);
		await dialog(page).getByRole('button', { name: new RegExp(`^${v.name}`) }).click();
		await dialog(page).getByRole('button', { name: 'Speichern' }).click();
		await expect(dialog(page)).toHaveCount(0);
		expect(schreibend(aufrufe)[0].koerper).toMatchObject({ width_cm: v.width_cm, weight_kg: v.weight_kg });
	}
});

test('ein Fehler im zugeklappten Abschnitt klappt ihn auf und schickt nichts', async ({ page }) => {
	const aufrufe = await neu(page);
	const d = dialog(page);
	await d.getByLabel('Name *').fill('WLF');
	await d.getByText('Antrieb und Verbrauch').click();
	await d.getByLabel('Verbrauch (l/100 km)').fill('900');
	await d.getByText('Antrieb und Verbrauch').click();
	await expect(d.getByLabel('Verbrauch (l/100 km)')).toBeHidden();
	await d.getByRole('button', { name: 'Speichern' }).click();
	await expect(d.getByRole('alert')).toHaveText('Verbrauch muss zwischen 0 und 500 l/100 km liegen.');
	await expect(d.getByLabel('Verbrauch (l/100 km)')).toBeFocused();
	expect(schreibend(aufrufe)).toEqual([]);
});

test('scheitert das Speichern, bleibt die Eingabe; verwerfen fragt nach', async ({ page }) => {
	await neu(page);
	await page.route('**/api/vehicles/', (r) => r.fulfill({ status: 422, json: { detail: 'geht nicht' } }));
	const d = dialog(page);
	await d.getByLabel('Name *').fill('WLF');
	await d.getByRole('button', { name: 'Speichern' }).click();
	await expect(d.getByRole('alert')).toBeVisible();
	await expect(d.getByLabel('Name *')).toHaveValue('WLF');

	page.once('dialog', (f) => f.dismiss());
	await page.keyboard.press('Escape');
	await expect(d).toBeVisible();
	page.once('dialog', (f) => f.accept());
	await page.keyboard.press('Escape');
	await expect(d).toHaveCount(0);
});

test('Bearbeiten zeigt die Werte, ein geleertes Feld wird null', async ({ page }) => {
	const voll = { ...HLF, width_cm: 300, weight_kg: 16000, staerke_soll_fuehrer: 0, staerke_soll_unterfuehrer: 1, staerke_soll_mannschaften: 8 };
	const aufrufe = await planung(page, { 'GET /api/vehicles/': [voll, MTW], 'PUT /api/vehicles/v-hlf': voll });
	await tab(page, 'Fahrzeuge').click();
	// Der Pool ist zugeklappt, weil der Verband Fahrzeuge hat: über das Menü der Marschfolge.
	await page.locator('.vehicle-item', { hasText: 'HLF 20' }).last().click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Fahrzeug bearbeiten' }).click();
	const d = dialog(page, 'Fahrzeug bearbeiten');
	await expect(d.getByRole('button', { name: /^16 t/ })).toHaveCount(0);
	await expect(d.getByLabel('Breite mit Spiegeln (cm)')).toHaveValue('300');
	await expect(d.getByTestId('regelbesatzung')).toContainText('9');
	await d.getByLabel('Breite mit Spiegeln (cm)').fill('');
	await d.getByRole('button', { name: 'Speichern' }).click();
	await expect(d).toHaveCount(0);
	expect(schreibend(aufrufe)).toHaveLength(1);
	expect(schreibend(aufrufe)[0].koerper).toMatchObject({ width_cm: null, weight_kg: 16000, staerke_soll_fuehrer: 0, staerke_soll_mannschaften: 8 });
});
