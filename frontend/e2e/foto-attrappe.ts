import { test, expect, type Browser, type Page, type Request } from '@playwright/test';
import { blockExternal } from './fixtures';
import { GRUNDLAGE } from './kontextmenue-attrappe';

/** Bilder und gestellter Server für die Specs der Seite `/foto`. */

export const TOKEN = 'tok_Foto8Qm2Lw5Xc9Vb3Nh7Kp_geheim';
export const JETZT = new Date('2026-12-27T14:00:00Z');

// ── Bilder ─────────────────────────────────────────────────────────────

export let roh: Buffer;

/** Ein echtes JPEG ohne Metadaten, 2000 × 1000. Kommt aus dem Browser, weil Node keins erzeugen kann. */
async function jpegErzeugen(browser: Browser): Promise<Buffer> {
	const page = await browser.newPage();
	const base64 = await page.evaluate(() => {
		const c = document.createElement('canvas');
		c.width = 2000;
		c.height = 1000;
		const ctx = c.getContext('2d')!;
		ctx.fillStyle = '#2f6f4f';
		ctx.fillRect(0, 0, 2000, 1000);
		ctx.fillStyle = '#e8c15a';
		ctx.fillRect(0, 0, 700, 500);
		return c.toDataURL('image/jpeg', 0.6).split(',')[1];
	});
	await page.close();
	return Buffer.from(base64, 'base64');
}
/** In jeder Spec oben aufrufen: Die Bilder unten bauen auf `roh` auf. */
export const vorlageErzeugen = () => test.beforeAll(async ({ browser }) => { roh = await jpegErzeugen(browser); });

const u16 = (n: number) => { const b = Buffer.alloc(2); b.writeUInt16LE(n); return b; };
const u32 = (n: number) => { const b = Buffer.alloc(4); b.writeUInt32LE(n); return b; };
const brueche = (werte: number[]) => Buffer.concat(werte.flatMap((w) => [u32(Math.round(w * 100)), u32(100)]));

/** Setzt EXIF vor die Bilddaten: Aufnahmezeit (UTC), GPS 48,5° N 11,25° O und Drehung. */
export function mitExif({ zeit, gps = false, drehung = 1 }: { zeit?: Date; gps?: boolean; drehung?: number }): Buffer {
	type Feld = [tag: number, typ: number, anzahl: number, daten: Buffer];
	const text = (tag: number, s: string): Feld => [tag, 2, s.length + 1, Buffer.from(s + '\0')];
	const exif: Feld[] = zeit
		? [text(0x9003, zeit.toISOString().slice(0, 19).replaceAll('-', ':').replace('T', ' ')), text(0x9011, '+00:00')]
		: [];
	const ort: Feld[] = gps
		? [text(1, 'N'), [2, 5, 3, brueche([48, 30, 0])], text(3, 'E'), [4, 5, 3, brueche([11, 15, 0])]]
		: [];
	const groesse = (n: number) => 6 + n * 12;
	const exifBei = 8 + groesse(3);
	const ortBei = exifBei + groesse(exif.length);
	let frei = ortBei + groesse(ort.length);
	const hinten: Buffer[] = [];
	const verzeichnis = (felder: Feld[]) => Buffer.concat([
		u16(felder.length),
		...felder.flatMap(([tag, typ, anzahl, daten]) => {
			let wert = Buffer.concat([daten, Buffer.alloc(4)]).subarray(0, 4);
			if (daten.length > 4) { wert = u32(frei); hinten.push(daten); frei += daten.length; }
			return [u16(tag), u16(typ), u32(anzahl), wert];
		}),
		u32(0),
	]);
	const tiff = Buffer.concat([
		Buffer.from('II'), u16(42), u32(8),
		verzeichnis([[0x0112, 3, 1, u16(drehung)], [0x8769, 4, 1, u32(exifBei)], [0x8825, 4, 1, u32(ortBei)]]),
		verzeichnis(exif), verzeichnis(ort), ...hinten,
	]);
	const laenge = Buffer.alloc(2);
	laenge.writeUInt16BE(tiff.length + 8);
	return Buffer.concat([roh.subarray(0, 2), Buffer.from([0xff, 0xe1]), laenge, Buffer.from('Exif\0\0'), tiff, roh.subarray(2)]);
}

export const vor = (minuten: number) => new Date(JETZT.getTime() - minuten * 60_000);
export const datei = (name: string, buffer: Buffer) => ({ name, mimeType: 'image/jpeg', buffer });
export const foto = (name: string, minuten: number, gps = false) => datei(name, mitExif({ zeit: vor(minuten), gps }));

// ── Seite und Server ───────────────────────────────────────────────────

interface Upload { felder: Record<string, string>; bilder: Buffer[]; koepfe: Record<string, string> }

/** Zerlegt `multipart/form-data` in Felder und Dateien. */
function zerlegen(req: Request): Upload {
	const grenze = req.headers()['content-type'].match(/boundary=(.+)$/)![1];
	const felder: Record<string, string> = {};
	const bilder: Buffer[] = [];
	for (const teil of req.postDataBuffer()!.toString('latin1').split(`--${grenze}`).slice(1, -1)) {
		const bruch = teil.indexOf('\r\n\r\n');
		const kopf = teil.slice(0, bruch);
		const inhalt = Buffer.from(teil.slice(bruch + 4, -2), 'latin1');
		const name = kopf.match(/ name="([^"]+)"/)![1];
		if (kopf.includes('filename=')) { expect(name).toBe('bilder'); bilder.push(inhalt); }
		else felder[name] = inhalt.toString('utf8');
	}
	return { felder, bilder, koepfe: req.headers() };
}

type Antwort = { status: number; json?: unknown } | 'kein Netz' | Promise<{ status: number; json?: unknown }>;
export const abgelehnt = (status: number, grund: string, meldung: string) => ({ status, json: { detail: { grund, meldung } } });

export const SEITE = {
	title: 'Grenzkonvoi 2026', konvoi: 'Konvoi Albanien', verzoegerung_min: 120,
	name_erfragen: false, annahme: true, meldung: null as string | null,
	pruefung_telegram: false as boolean | undefined,
	videos: false as boolean | undefined,
};

type Weg = [number, number][];
type Strecke = { weg: Weg; hier: [number, number] | null; andere?: { name: string; color: string | null; weg: Weg }[] };

/**
 * Öffnet die Seite mit gestelltem Server. `antwort` bekommt die Nummer des
 * Versuchs ab 0; ohne Angabe wird alles angenommen.
 */
export async function oeffnen(
	page: Page,
	opts: { seite?: Partial<typeof SEITE>; antwort?: (nr: number, u: Upload) => Antwort; adresse?: string; strecke?: Strecke | 'kein Netz' | Promise<Strecke> } = {},
) {
	const uploads: Upload[] = [];
	const anfragen: Request[] = [];
	page.on('request', (r) => anfragen.push(r));
	await page.clock.install({ time: JETZT });
	await blockExternal(page);
	await page.route('**/api/**', async (route) => {
		const req = route.request();
		const pfad = `${req.method()} ${new URL(req.url()).pathname}`;
		if (pfad === 'GET /api/foto') {
			if (req.headers().authorization !== `Bearer ${TOKEN}`) return route.fulfill({ status: 404, json: {} });
			return route.fulfill({ json: { ...SEITE, ...opts.seite } });
		}
		if (pfad === 'GET /api/foto/strecke') {
			expect(req.headers().authorization).toBe(`Bearer ${TOKEN}`);
			expect(req.headers()['x-foto-geraet']).toMatch(/^[A-Za-z0-9_-]{43}$/);
			const s = await (opts.strecke ?? { weg: [], hier: null });
			return s === 'kein Netz' ? route.abort('internetdisconnected') : route.fulfill({ json: s });
		}
		if (pfad === 'POST /api/foto/beitraege') {
			const u = zerlegen(req);
			uploads.push(u);
			const a = await (opts.antwort?.(uploads.length - 1, u) ?? { status: 201, json: { bilder: u.bilder.length } });
			return a === 'kein Netz' ? route.abort('internetdisconnected') : route.fulfill(a);
		}
		// Ohne Sitzung: So kommt die Fahrerin hier an.
		if (pfad === 'GET /api/setup/status') return route.fulfill({ json: GRUNDLAGE['GET /api/setup/status'] });
		return route.fulfill({ status: pfad === 'GET /api/auth/me' ? 401 : 404, json: { detail: 'nicht im Test' } });
	});
	await page.goto(opts.adresse ?? `/foto#${TOKEN}`);
	return { uploads, anfragen };
}

export const galerie = (page: Page) => page.getByLabel('Aus Galerie wählen');
export const kamera = (page: Page) => page.getByLabel('Foto aufnehmen');
export const absenden = (page: Page, name = /^\d+ Fotos? abschicken$/) => page.getByRole('button', { name });
/** Woran der Server eine Wiederholung erkennt, noch bevor er den Körper liest. */
export const kennung = (u: Upload) => u.koepfe['x-foto-upload'];
export const stand = (page: Page) => page.getByTestId('foto-stand');
