import { test, expect } from '@playwright/test';
import { exifLesen } from '../src/lib/foto/exif';
import { gruppieren, gruppenOrt, type FotoInfo } from '../src/lib/foto/gruppen';
import { istEndgueltig, wartezeit } from '../src/lib/foto/senden';

/**
 * Metadaten, Aufteilen und Wiederholen des Foto-Links. Reine Rechnung ohne
 * Browser: Die JPEGs werden hier Byte für Byte gebaut, weil nur so beide
 * Byte-Reihenfolgen und kaputte Angaben sicher vorkommen.
 */

const ASCII = 2;
const LONG = 4;
const RATIONAL = 5;

type Eintrag = { tag: number; typ: number; anzahl: number; daten: number[] };
type Bruch = [number, number];

interface Angaben {
	le?: boolean;
	datum?: string;
	offset?: string;
	gps?: { breite: Bruch[]; breiteRef?: string; laenge: Bruch[]; laengeRef?: string };
}

const zahl = (w: number, breite: number, le: boolean) => {
	const b = Array.from({ length: breite }, (_, i) => Math.floor(w / 256 ** i) % 256);
	return le ? b : b.reverse();
};
const text = (s: string) => [...Buffer.from(s + '\0', 'latin1')];
const ascii = (tag: number, s: string): Eintrag => ({ tag, typ: ASCII, anzahl: s.length + 1, daten: text(s) });
const bruch = (tag: number, werte: Bruch[], le: boolean): Eintrag => ({
	tag,
	typ: RATIONAL,
	anzahl: werte.length,
	daten: werte.flatMap(([z, n]) => [...zahl(z, 4, le), ...zahl(n, 4, le)]),
});

/** TIFF mit IFD0, Exif-IFD und GPS-IFD; lange Werte liegen hinter den IFDs. */
function tiff({ le = true, datum, offset, gps }: Angaben): number[] {
	const exif: Eintrag[] = [];
	if (datum) exif.push(ascii(0x9003, datum));
	if (offset) exif.push(ascii(0x9011, offset));
	const gpsEintraege: Eintrag[] = [];
	if (gps) {
		if (gps.breiteRef) gpsEintraege.push(ascii(0x0001, gps.breiteRef));
		gpsEintraege.push(bruch(0x0002, gps.breite, le));
		if (gps.laengeRef) gpsEintraege.push(ascii(0x0003, gps.laengeRef));
		gpsEintraege.push(bruch(0x0004, gps.laenge, le));
	}
	const groesse = (n: number) => 2 + n * 12 + 4;
	const exifBei = 8 + groesse(2);
	const gpsBei = exifBei + groesse(exif.length);
	let datenBei = gpsBei + groesse(gpsEintraege.length);
	const daten: number[] = [];
	const ifd = (eintraege: Eintrag[]) => [
		...zahl(eintraege.length, 2, le),
		...eintraege.flatMap((e) => {
			let wert = [...e.daten, 0, 0, 0, 0].slice(0, 4);
			if (e.daten.length > 4) {
				wert = zahl(datenBei, 4, le);
				datenBei += e.daten.length;
				daten.push(...e.daten);
			}
			return [...zahl(e.tag, 2, le), ...zahl(e.typ, 2, le), ...zahl(e.anzahl, 4, le), ...wert];
		}),
		...zahl(0, 4, le),
	];
	const zeiger = (tag: number, ziel: number): Eintrag => ({ tag, typ: LONG, anzahl: 1, daten: zahl(ziel, 4, le) });
	return [
		...(le ? [0x49, 0x49] : [0x4d, 0x4d]),
		...zahl(42, 2, le),
		...zahl(8, 4, le),
		...ifd([zeiger(0x8769, exifBei), zeiger(0x8825, gpsBei)]),
		...ifd(exif),
		...ifd(gpsEintraege),
		...daten,
	];
}

const segment = (marker: number, inhalt: number[]) => [0xff, marker, ...zahl(inhalt.length + 2, 2, false), ...inhalt];
const exifSegment = (t: number[]) => segment(0xe1, [...text('Exif'), 0, ...t]);
const jpegAus = (...segmente: number[][]) =>
	new Uint8Array([0xff, 0xd8, ...segmente.flat(), 0xff, 0xda, 0, 2, 0xff, 0xd9]).buffer;
const jpeg = (a: Angaben) => jpegAus(segment(0xe0, text('JFIF')), exifSegment(tiff(a)));

const muenchen = {
	breite: [[48, 1], [8, 1], [1500, 100]] as Bruch[],
	breiteRef: 'N',
	laenge: [[11, 1], [34, 1], [3000, 100]] as Bruch[],
	laengeRef: 'E',
};
const LEER = { aufnahme: null, gps: null };

for (const le of [true, false]) {
	const art = le ? 'Little Endian' : 'Big Endian';

	test(`Aufnahmezeit mit Zeitzone, ${art}`, () => {
		const m = exifLesen(jpeg({ le, datum: '2026:12:24 16:51:26', offset: '+01:00' }));
		expect(m).toEqual({ aufnahme: Date.UTC(2026, 11, 24, 15, 51, 26), gps: null });
		const west = exifLesen(jpeg({ le, datum: '2026:12:24 16:51:26', offset: '-03:30' }));
		expect(west.aufnahme).toBe(Date.UTC(2026, 11, 24, 20, 21, 26));
	});

	test(`Aufnahmezeit ohne Zeitzone gilt in der Zeitzone des Browsers, ${art}`, () => {
		// Die CI läuft in UTC: Dort fiele nicht auf, wenn die Ortszeit ignoriert würde.
		const vorher = process.env.TZ;
		process.env.TZ = 'Europe/Berlin';
		try {
			const m = exifLesen(jpeg({ le, datum: '2026:07:01 08:30:00' }));
			expect(m.aufnahme).toBe(Date.UTC(2026, 6, 1, 6, 30, 0));
		} finally {
			// Zuweisen von undefined ergäbe die Zeichenkette "undefined".
			if (vorher === undefined) delete process.env.TZ;
			else process.env.TZ = vorher;
		}
	});

	test(`GPS Nord/Ost und Süd/West, ${art}`, () => {
		const no = exifLesen(jpeg({ le, gps: muenchen })).gps!;
		expect(no.lat).toBeCloseTo(48 + 8 / 60 + 15 / 3600, 8);
		expect(no.lon).toBeCloseTo(11 + 34 / 60 + 30 / 3600, 8);
		const sw = exifLesen(jpeg({ le, gps: { ...muenchen, breiteRef: 'S', laengeRef: 'W' } })).gps!;
		expect(sw.lat).toBeCloseTo(-no.lat, 8);
		expect(sw.lon).toBeCloseTo(-no.lon, 8);
	});
}

test('unbrauchbares GPS zählt als keins, die Zeit bleibt', () => {
	const null0: Bruch[] = [[0, 1], [0, 1], [0, 1]];
	const faelle = [
		{ ...muenchen, breite: null0, laenge: null0 },
		{ ...muenchen, breite: [[91, 1], [0, 1], [0, 1]] as Bruch[] },
		{ ...muenchen, laenge: [[181, 1], [0, 1], [0, 1]] as Bruch[] },
		{ ...muenchen, breite: [[48, 0], [8, 1], [0, 1]] as Bruch[] },
		{ ...muenchen, breite: [[48, 1], [75, 1], [0, 1]] as Bruch[] },
		{ ...muenchen, breite: [[48, 1]] as Bruch[] },
		// Ohne Himmelsrichtung wäre die Hälfte der Erde geraten.
		{ ...muenchen, breiteRef: undefined },
		{ ...muenchen, laengeRef: 'X' },
	];
	for (const gps of faelle) {
		const m = exifLesen(jpeg({ datum: '2026:12:24 16:51:26', offset: '+01:00', gps }));
		expect(m.gps, JSON.stringify(gps)).toBeNull();
		expect(m.aufnahme).not.toBeNull();
	}
});

test('unmögliche Daten und Jahre vor 2000 zählen als keine Zeit', () => {
	for (const datum of [
		'0000:00:00 00:00:00',
		'1999:12:31 23:59:59',
		'2026:02:30 12:00:00',
		'2026:13:01 12:00:00',
		'2026:12:24 24:00:00',
		'2026:12:24 12:61:00',
		'    :  :     :  :  ',
		'gestern',
	]) {
		expect(exifLesen(jpeg({ datum, offset: '+01:00' })).aufnahme, datum).toBeNull();
	}
});

test('eine unbrauchbare Zeitzone zählt wie keine', () => {
	const vorher = process.env.TZ;
	process.env.TZ = 'Europe/Berlin';
	try {
		for (const offset of ['+15:00', '-99:00', '+01:60', '      ', '+1:00', 'Z']) {
			const m = exifLesen(jpeg({ datum: '2026:12:24 16:51:26', offset }));
			expect(m.aufnahme, offset).toBe(Date.UTC(2026, 11, 24, 15, 51, 26));
		}
	} finally {
		if (vorher === undefined) delete process.env.TZ;
		else process.env.TZ = vorher;
	}
});

test('ein anderes APP1-Segment davor stört nicht', () => {
	const xmp = segment(0xe1, text('http://ns.adobe.com/xap/1.0/'));
	const m = exifLesen(jpegAus(xmp, exifSegment(tiff({ gps: muenchen }))));
	expect(m.gps).not.toBeNull();
});

test('PNG, HEIC, leere und fremde Dateien ergeben nichts', () => {
	const png = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 13]).buffer;
	const heic = new Uint8Array([0, 0, 0, 24, ...Buffer.from('ftypheic'), 0, 0, 0, 0, ...tiff({ gps: muenchen })]).buffer;
	for (const datei of [png, heic, new ArrayBuffer(0), new Uint8Array([0xff, 0xd8]).buffer]) {
		expect(exifLesen(datei)).toEqual(LEER);
	}
});

test('eine abgeschnittene Datei ergibt an jeder Stelle nichts Falsches und wirft nie', () => {
	const ganz = jpeg({ datum: '2026:12:24 16:51:26', offset: '+01:00', gps: muenchen });
	const soll = exifLesen(ganz);
	// Die letzten sechs Bytes gehören nicht mehr zum EXIF-Segment.
	for (let n = 0; n < ganz.byteLength - 6; n++) {
		expect(exifLesen(ganz.slice(0, n)), `${n} Bytes`).toEqual(LEER);
	}
	expect(exifLesen(ganz.slice(0, ganz.byteLength - 6))).toEqual(soll);
});

test('verfälschte Längen, Zähler und Zeiger werfen nie', () => {
	const ganz = new Uint8Array(jpeg({ datum: '2026:12:24 16:51:26', offset: '+01:00', gps: muenchen }));
	for (let i = 0; i < ganz.length; i++) {
		for (const wert of [0x00, 0x01, 0x7f, 0xff]) {
			const kaputt = ganz.slice();
			kaputt[i] = wert;
			const m = exifLesen(kaputt.buffer);
			if (m.aufnahme !== null) expect(Number.isFinite(m.aufnahme)).toBe(true);
			if (m.gps) {
				expect(Math.abs(m.gps.lat)).toBeLessThanOrEqual(90);
				expect(Math.abs(m.gps.lon)).toBeLessThanOrEqual(180);
			}
		}
	}
});

test('zeigt das GPS über das Ende des TIFF-Blocks, fällt nur das GPS weg', () => {
	const t = tiff({ datum: '2026:12:24 16:51:26', offset: '+01:00', gps: muenchen });
	// Am Ende liegen Breite und Länge (je 24 Bytes). Das Segment selbst ist stimmig,
	// erst die Prüfung je Eintrag bemerkt den Zeiger ins Leere.
	for (const fehlt of [1, 24, 48]) {
		const m = exifLesen(jpegAus(exifSegment(t.slice(0, -fehlt))));
		expect(m, `${fehlt} Bytes fehlen`).toEqual({ aufnahme: Date.UTC(2026, 11, 24, 15, 51, 26), gps: null });
	}
});

const um = (h: number, min = 0, s = 0) => new Date(2026, 11, 24, h, min, s).getTime();
const foto = (id: string, aufnahme: number | null, gps: FotoInfo['gps'] = null): FotoInfo => ({ id, aufnahme, gps });
const ids = (g: FotoInfo[][]) => g.map((x) => x.map((f) => f.id));

test('neue Gruppe nach mehr als 15 Minuten, nach Aufnahmezeit sortiert', () => {
	const fotos = [foto('c', um(18)), foto('a', um(12)), foto('b', um(12, 10))];
	expect(ids(gruppieren(fotos))).toEqual([['a', 'b'], ['c']]);
	expect(fotos.map((f) => f.id)).toEqual(['c', 'a', 'b']);
});

test('genau 15 Minuten bleiben zusammen, der Abstand zählt zum vorigen Foto', () => {
	const fotos = [foto('a', um(12)), foto('b', um(12, 15)), foto('c', um(12, 30)), foto('d', um(12, 45, 1))];
	expect(ids(gruppieren(fotos))).toEqual([['a', 'b', 'c'], ['d']]);
});

test('höchstens 10 Bilder je Gruppe', () => {
	const fotos = Array.from({ length: 11 }, (_, i) => foto(String(i), um(12, 0, i)));
	expect(gruppieren(fotos).map((g) => g.length)).toEqual([10, 1]);
});

test('Fotos ohne Zeit stehen in eigenen Gruppen am Ende, auch höchstens 10', () => {
	const fotos = [foto('ohne', null), foto('a', um(12)), ...Array.from({ length: 10 }, (_, i) => foto(`o${i}`, null))];
	const g = gruppieren(fotos);
	expect(g.map((x) => x.length)).toEqual([1, 10, 1]);
	expect(g[0][0].id).toBe('a');
	expect(g[1][0].id).toBe('ohne');
	expect(gruppieren([])).toEqual([]);
});

test('der Ort der Gruppe: erstes GPS samt dessen Zeit, sonst erste Zeit', () => {
	const hier = { lat: 48.1, lon: 11.5 };
	const dort = { lat: 47.0, lon: 11.0 };
	expect(gruppenOrt([foto('a', um(12)), foto('b', um(12, 5), hier), foto('c', um(12, 6), dort)])).toEqual({
		aufnahme: um(12, 5),
		gps: hier,
	});
	expect(gruppenOrt([foto('a', null), foto('b', um(12, 5))])).toEqual({ aufnahme: um(12, 5), gps: null });
	expect(gruppenOrt([foto('a', null)])).toEqual(LEER);
});

test('wiederholt wird nach 5, 15, 30 und dann alle 60 Sekunden', () => {
	expect([1, 2, 3, 4, 5, 50].map(wartezeit)).toEqual([5, 15, 30, 60, 60, 60]);
});

test('endgültig sind die 4xx, nicht Netzfehler, 429 und 5xx', () => {
	for (const s of [400, 401, 403, 404, 409, 413, 415, 422]) expect(istEndgueltig(s), String(s)).toBe(true);
	// 408: Ein Proxy gibt bei langsamem Hochladen im Mobilfunk auf.
	for (const s of [null, 408, 429, 500, 502, 503]) expect(istEndgueltig(s), String(s)).toBe(false);
});

test('die Tagesgrenze ist auch als 429 endgültig', () => {
	expect(istEndgueltig(429, 'tagesgrenze')).toBe(true);
	expect(istEndgueltig(429, 'zu_schnell')).toBe(false);
	expect(istEndgueltig(503, 'tagesgrenze')).toBe(false);
});
