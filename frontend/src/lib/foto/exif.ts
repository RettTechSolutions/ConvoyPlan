/**
 * Aufnahmezeit und GPS aus einem JPEG, bevor das Verkleinern sie verwirft.
 *
 * Die Datei ist fremd: Jede Länge, jeder Zähler und jeder Zeiger wird gegen
 * die Dateigröße geprüft, und eine unplausible Angabe zählt wie eine fehlende.
 * Ein falscher Ort wäre schlimmer als keiner, denn ohne nimmt der Server die
 * Sendezeit und sagt der Presse das auch.
 *
 * Nur JPEG: Die Probe am iPhone hat ergeben, dass Galeriefotos so ankommen.
 */

export interface Metadaten {
	/** ms seit 1970 */
	aufnahme: number | null;
	gps: { lat: number; lon: number } | null;
}

const ASCII = 2;
const LONG = 4;
const RATIONAL = 5;
const IFD = 13;
/** Bytes je Wert, nur für die Typen, die hier gelesen werden. */
const GROESSE: Record<number, number> = { [ASCII]: 1, [LONG]: 4, [RATIONAL]: 8, [IFD]: 4 };

interface Eintrag {
	typ: number;
	anzahl: number;
	/** Lage der Werte im TIFF-Block, bereits gegen dessen Ende geprüft. */
	bei: number;
}

type Verzeichnis = Map<number, Eintrag>;

/** Der TIFF-Block im ersten Exif-APP1-Segment eines JPEG. */
function exifBlock(datei: DataView): DataView | null {
	if (datei.byteLength < 4 || datei.getUint16(0) !== 0xffd8) return null;
	let pos = 2;
	// Jeder Durchgang rückt mindestens ein Byte vor.
	while (pos + 4 <= datei.byteLength) {
		if (datei.getUint8(pos) !== 0xff) return null;
		const marke = datei.getUint8(pos + 1);
		if (marke === 0xff) {
			pos += 1; // Füllbyte
			continue;
		}
		if (marke === 0x01 || (marke >= 0xd0 && marke <= 0xd8)) {
			pos += 2; // Marken ohne Länge
			continue;
		}
		// Ab den Bilddaten kommen keine Metadaten mehr.
		if (marke === 0xda || marke === 0xd9) return null;
		const laenge = datei.getUint16(pos + 2);
		const ende = pos + 2 + laenge;
		if (laenge < 2 || ende > datei.byteLength) return null;
		// "Exif\0\0"; ein APP1 kann auch XMP tragen.
		if (marke === 0xe1 && laenge >= 16 && datei.getUint32(pos + 4) === 0x45786966 && datei.getUint16(pos + 8) === 0) {
			return new DataView(datei.buffer, pos + 10, ende - pos - 10);
		}
		pos = ende;
	}
	return null;
}

function verzeichnis(t: DataView, le: boolean, bei: number): Verzeichnis {
	const liste: Verzeichnis = new Map();
	if (bei < 8 || bei + 2 > t.byteLength) return liste;
	const anzahl = t.getUint16(bei, le);
	if (bei + 2 + anzahl * 12 > t.byteLength) return liste;
	for (let i = 0; i < anzahl; i++) {
		const e = bei + 2 + i * 12;
		const typ = t.getUint16(e + 2, le);
		const werte = t.getUint32(e + 4, le);
		const bytes = werte * (GROESSE[typ] ?? 0);
		if (!bytes) continue;
		const lage = bytes <= 4 ? e + 8 : t.getUint32(e + 8, le);
		if (lage + bytes > t.byteLength) continue;
		liste.set(t.getUint16(e, le), { typ, anzahl: werte, bei: lage });
	}
	return liste;
}

function unterverzeichnis(t: DataView, le: boolean, liste: Verzeichnis, tag: number): Verzeichnis {
	const e = liste.get(tag);
	if (!e || (e.typ !== LONG && e.typ !== IFD)) return new Map();
	return verzeichnis(t, le, t.getUint32(e.bei, le));
}

function zeichen(t: DataView, liste: Verzeichnis, tag: number): string | null {
	const e = liste.get(tag);
	// Die hier gelesenen Texte sind höchstens 20 Zeichen lang.
	if (!e || e.typ !== ASCII || e.anzahl > 64) return null;
	let s = '';
	for (let i = 0; i < e.anzahl; i++) {
		const c = t.getUint8(e.bei + i);
		if (c === 0) break;
		s += String.fromCharCode(c);
	}
	return s;
}

/** Grad, Minuten und Sekunden als Dezimalgrad. */
function winkel(t: DataView, le: boolean, liste: Verzeichnis, tag: number): number | null {
	const e = liste.get(tag);
	if (!e || e.typ !== RATIONAL || e.anzahl !== 3) return null;
	const [grad, minuten, sekunden] = [0, 1, 2].map((i) => {
		const nenner = t.getUint32(e.bei + i * 8 + 4, le);
		return nenner ? t.getUint32(e.bei + i * 8, le) / nenner : NaN;
	});
	// Negiert geschrieben, damit NaN durchfällt. 60 ist als Rundung erlaubt.
	if (!(minuten <= 60 && sekunden <= 60)) return null;
	const wert = grad + minuten / 60 + sekunden / 3600;
	return Number.isFinite(wert) ? wert : null;
}

function ort(t: DataView, le: boolean, liste: Verzeichnis): Metadaten['gps'] {
	const breiteRef = zeichen(t, liste, 0x0001);
	const laengeRef = zeichen(t, liste, 0x0003);
	const lat = winkel(t, le, liste, 0x0002);
	const lon = winkel(t, le, liste, 0x0004);
	if (lat === null || lon === null || lat > 90 || lon > 180) return null;
	if ((breiteRef !== 'N' && breiteRef !== 'S') || (laengeRef !== 'E' && laengeRef !== 'W')) return null;
	// 0/0 schreiben Geräte ohne Empfang.
	if (lat === 0 && lon === 0) return null;
	return { lat: breiteRef === 'S' ? -lat : lat, lon: laengeRef === 'W' ? -lon : lon };
}

/** `2026:12:24 16:51:26`, mit `+01:00` oder ohne in der Zeitzone des Telefons. */
function zeitpunkt(datum: string | null, offset: string | null): number | null {
	const d = datum?.match(/^(\d{4}):(\d\d):(\d\d) (\d\d):(\d\d):(\d\d)$/);
	if (!d) return null;
	const [jahr, monat, tag, stunde, minute, sekunde] = d.slice(1).map(Number);
	if (jahr < 2000) return null;
	// Date rechnet den 30. Februar stillschweigend in den März.
	const utc = Date.UTC(jahr, monat - 1, tag, stunde, minute, sekunde);
	if (new Date(utc).toISOString().slice(0, 19) !== `${d[1]}-${d[2]}-${d[3]}T${d[4]}:${d[5]}:${d[6]}`) return null;
	const o = offset?.match(/^([+-])(\d\d):([0-5]\d)$/);
	if (o && Number(o[2]) <= 14) {
		const minuten = Number(o[2]) * 60 + Number(o[3]);
		return utc - (o[1] === '-' ? -minuten : minuten) * 60_000;
	}
	return new Date(jahr, monat - 1, tag, stunde, minute, sekunde).getTime();
}

/** Wirft nie: Was nicht lesbar ist, fehlt. */
export function exifLesen(bytes: ArrayBuffer): Metadaten {
	const nichts: Metadaten = { aufnahme: null, gps: null };
	try {
		const t = exifBlock(new DataView(bytes));
		if (!t) return nichts;
		const ordnung = t.getUint16(0);
		if (ordnung !== 0x4949 && ordnung !== 0x4d4d) return nichts;
		const le = ordnung === 0x4949;
		if (t.getUint16(2, le) !== 42) return nichts;
		const haupt = verzeichnis(t, le, t.getUint32(4, le));
		const exif = unterverzeichnis(t, le, haupt, 0x8769);
		return {
			aufnahme: zeitpunkt(zeichen(t, exif, 0x9003), zeichen(t, exif, 0x9011)),
			gps: ort(t, le, unterverzeichnis(t, le, haupt, 0x8825)),
		};
	} catch {
		// Netz für eine übersehene Grenze: Das Foto geht trotzdem hoch.
		return nichts;
	}
}
