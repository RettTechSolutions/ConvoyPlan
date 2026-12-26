/**
 * Teilt eine Auswahl in Beiträge. Sonst lägen die Fotos eines ganzen Tages an
 * einer Stelle der Strecke.
 */

import type { Metadaten } from './exif';

export interface FotoInfo extends Metadaten {
	id: string;
	/** Ein Video ist immer ein eigener Beitrag. */
	video?: Blob;
}

/** Wie `BEITRAG_NAEHE` und `BILDER_JE_BEITRAG` im Backend. */
const ABSTAND_MS = 15 * 60_000;
const JE_GRUPPE = 10;

/** Nach Aufnahmezeit; Fotos ohne Zeit bilden eigene Gruppen am Ende. */
export function gruppieren(alle: FotoInfo[]): FotoInfo[][] {
	const fotos = alle.filter((f) => !f.video);
	const mitZeit = fotos.filter((f) => f.aufnahme !== null).sort((a, b) => a.aufnahme! - b.aufnahme!);
	const gruppen: FotoInfo[][] = [];
	for (const foto of mitZeit) {
		const gruppe = gruppen.at(-1);
		if (gruppe && gruppe.length < JE_GRUPPE && foto.aufnahme! - gruppe.at(-1)!.aufnahme! <= ABSTAND_MS) {
			gruppe.push(foto);
		} else {
			gruppen.push([foto]);
		}
	}
	const ohneZeit = fotos.filter((f) => f.aufnahme === null);
	for (let i = 0; i < ohneZeit.length; i += JE_GRUPPE) gruppen.push(ohneZeit.slice(i, i + JE_GRUPPE));
	// Videos trennen keine Fotos, die zusammengehören; sie stehen nur nach ihrer
	// Zeit dazwischen. Das Sortieren lässt Gleiches, wo es ist.
	const anfang = (g: FotoInfo[]) => g[0].aufnahme ?? Infinity;
	const videos = alle.filter((f) => f.video).map((f) => [f]);
	return [...gruppen, ...videos].sort((a, b) => (anfang(a) === anfang(b) ? 0 : anfang(a) - anfang(b)));
}

/** Ort und Zeit kommen vom selben Foto, sonst passten sie nicht zusammen. */
export function gruppenOrt(gruppe: FotoInfo[]): Metadaten {
	const foto = gruppe.find((f) => f.gps) ?? gruppe.find((f) => f.aufnahme !== null);
	return { aufnahme: foto?.aufnahme ?? null, gps: foto?.gps ?? null };
}
