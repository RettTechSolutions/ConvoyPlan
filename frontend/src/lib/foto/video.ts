/**
 * Länge, Aufnahmezeit und Ort aus einem Handyvideo (MP4/MOV), ohne es ganz zu
 * lesen: Das Verzeichnis `moov` steht bei Telefonen am Ende der Datei, der Weg
 * dorthin geht von Box zu Box.
 */

import type { Metadaten } from './exif';

export interface VideoInfo extends Metadaten {
	sekunden: number;
}

/** Wie `MAX_SEKUNDEN` und `MAX_DATEI` im Backend. */
export const VIDEO_SEKUNDEN = 300;
export const VIDEO_BYTES = 200 * 1024 * 1024;

const MOOV_HOECHSTENS = 16 * 1024 * 1024;
/** Sekunden von 1904, womit die Uhr der Datei beginnt, bis 1970. */
const SEIT_1904 = 2_082_844_800;

interface Box { typ: string; inhalt: number; ende: number }

/** Kopf der Box an `ab`; null, wenn dort keine steht. */
function boxLesen(d: DataView, ab: number, gesamt: number): Box | null {
	if (d.byteLength < 8) return null;
	const typ = String.fromCharCode(d.getUint8(4), d.getUint8(5), d.getUint8(6), d.getUint8(7));
	let laenge = d.getUint32(0);
	let kopf = 8;
	if (laenge === 1) {
		if (d.byteLength < 16) return null;
		laenge = d.getUint32(8) * 2 ** 32 + d.getUint32(12);
		kopf = 16;
	} else if (laenge === 0) laenge = gesamt - ab;
	return laenge < kopf ? null : { typ, inhalt: ab + kopf, ende: ab + laenge };
}

const plausibel = (ms: number) => Number.isFinite(ms) && ms > Date.UTC(2000, 0, 1);

/** Wirft, wenn die Datei kein lesbares Video ist. */
export async function videoLesen(datei: Blob): Promise<VideoInfo> {
	for (let ab = 0, boxen = 0; ab < datei.size && boxen < 1000; boxen++) {
		const kopf = new DataView(await datei.slice(ab, ab + 16).arrayBuffer());
		const box = boxLesen(kopf, ab, datei.size);
		if (!box) break;
		if (box.typ === 'moov') {
			if (box.ende > datei.size || box.ende - box.inhalt > MOOV_HOECHSTENS) break;
			return moovLesen(await datei.slice(box.inhalt, box.ende).arrayBuffer());
		}
		ab = box.ende;
	}
	throw new Error('Kein lesbares Video');
}

function moovLesen(puffer: ArrayBuffer): VideoInfo {
	for (let ab = 0; ab < puffer.byteLength; ) {
		const box = boxLesen(new DataView(puffer, ab), ab, puffer.byteLength);
		if (!box) break;
		if (box.typ === 'mvhd') {
			const d = new DataView(puffer, box.inhalt);
			const gross = d.getUint8(0) === 1;
			const lang = (bei: number) => d.getUint32(bei) * 2 ** 32 + d.getUint32(bei + 4);
			const erstellt = gross ? lang(4) : d.getUint32(4);
			const takt = d.getUint32(gross ? 20 : 12);
			const dauer = gross ? lang(24) : d.getUint32(16);
			if (!takt || !dauer) break;
			const text = new TextDecoder('latin1').decode(puffer);
			// Vom iPhone: bleibt auch nach dem Kürzen der Moment der Aufnahme.
			const datum = text.match(/\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:Z|[+-]\d\d:?\d\d)/)?.[0].replace(/([+-]\d\d)(\d\d)$/, '$1:$2');
			const aufnahme = [datum ? Date.parse(datum) : NaN, (erstellt - SEIT_1904) * 1000].find(plausibel);
			return { sekunden: dauer / takt, aufnahme: aufnahme ?? null, gps: ortLesen(text) };
		}
		ab = box.ende;
	}
	throw new Error('Kein lesbares Video');
}

/** ISO 6709, so schreiben es iPhone und Android: `+48.1374+011.5755/`. */
function ortLesen(text: string): Metadaten['gps'] {
	const m = text.match(/([+-]\d\d\.\d{2,})([+-]\d{3}\.\d{2,})(?:[+-]\d+(?:\.\d+)?)?(?:CRS[\w]+)?\//);
	if (!m) return null;
	const [lat, lon] = [Number(m[1]), Number(m[2])];
	// 0/0 schreibt, wer keinen Empfang hatte.
	return Math.abs(lat) <= 90 && Math.abs(lon) <= 180 && (lat || lon) ? { lat, lon } : null;
}
