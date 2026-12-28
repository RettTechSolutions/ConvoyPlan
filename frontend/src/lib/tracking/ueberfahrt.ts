/**
 * Fahrzeuge auf Fähre und Autozug: die geschätzte Lage für Karte und Prognose.
 *
 * Wer an Bord ist und seit wann, sagt der Server (`services/ueberfahrt.py`,
 * abgefragt alle 15 s). Hier wird dazwischen nur die Uhr weitergedreht:
 * gleichmäßig von der Abfahrt bis zur Ankunft, entlang der Fährlinie der Route.
 * Geschätzt ist nie gemeldet — es geht weder in den Store der Positionen noch
 * an den Server, und die Karte zeigt es blasser und mit ⛴.
 *
 * Ohne DOM und ohne eigene Uhr, geprüft von `e2e/ueberfahrt.spec.ts`.
 */
import type { FahrzeugAnBord, FahrzeugAnBordImLink, UeberfahrtZeile, VehiclePosition } from '$lib/api';
import { laenge, teilLinie } from './restroute';

export type Art = UeberfahrtZeile['art'];

export const ART_TEXT: Record<Art, string> = { faehre: 'Fähre', autozug: 'Autozug' };
export const ART_ICON: Record<Art, string> = { faehre: '⛴', autozug: '🚆' };

/** „Bari–Durrës (Fähre)", ohne Namen „Fähre bei km 1252". */
export function ueberfahrtName(u: Pick<UeberfahrtZeile, 'art' | 'name' | 'km'>): string {
	return u.name ? `${u.name} (${ART_TEXT[u.art]})` : `${ART_TEXT[u.art]} bei km ${Math.round(u.km)}`;
}

/** Wie viel der Überfahrt vorbei ist, 0 bis 1. */
export function anteil(f: Pick<FahrzeugAnBord, 'ab' | 'an'>, jetzt: number): number {
	const ab = Date.parse(f.ab);
	const an = Date.parse(f.an);
	return an > ab ? Math.min(1, Math.max(0, (jetzt - ab) / (an - ab))) : 1;
}

/** Stelle auf der Fährlinie, `[lon, lat]`. */
function stelle(linie: number[][], x: number): number[] {
	return teilLinie(linie, 0, laenge(linie) * x)?.at(-1) ?? linie[0];
}

/**
 * Die Positionen für die Karte: Wer an Bord schweigt, steht auf See. Ohne
 * Schätzung kommt dieselbe Map zurück, damit nichts neu gezeichnet wird.
 */
export function mitSchaetzung(
	positionen: Map<string, VehiclePosition>,
	fahrzeuge: FahrzeugAnBordImLink[],
	ueberfahrten: Pick<UeberfahrtZeile, 'nr' | 'linie' | 'art'>[],
	jetzt: number,
): Map<string, VehiclePosition> {
	const je = new Map(ueberfahrten.map((u) => [u.nr, u]));
	let out = positionen;
	for (const f of fahrzeuge) {
		const u = je.get(f.nr);
		if (!f.geschaetzt || !u) continue;
		// Seit der letzten Abfrage kam eine echte Position: Die gilt.
		const echt = positionen.get(f.vehicle_id);
		if (echt && jetzt - Date.parse(echt.recorded_at) < SCHWEIGEN_MS) continue;
		const [lon, lat] = stelle(u.linie, anteil(f, jetzt));
		if (out === positionen) out = new Map(positionen);
		out.set(f.vehicle_id, {
			vehicle_id: f.vehicle_id, lat, lon, speed_kmh: null, heading: null,
			recorded_at: echt?.recorded_at ?? '', geschaetzt: u.art,
		});
	}
	return out;
}

/** Wie `ueberfahrt.SCHWEIGEN_S` im Backend. */
const SCHWEIGEN_MS = 120_000;

/** Lage an Bord für `prognose.ts`, in Metern entlang der Route. */
export interface AnBordStand {
	m: number;
	von_m: number;
}

export function staendeAnBord(
	fahrzeuge: FahrzeugAnBord[], ueberfahrten: UeberfahrtZeile[], jetzt: number,
): Map<string, AnBordStand> {
	const je = new Map(ueberfahrten.map((u) => [u.nr, u]));
	const out = new Map<string, AnBordStand>();
	for (const f of fahrzeuge) {
		const u = je.get(f.nr);
		if (u) out.set(f.vehicle_id, { von_m: u.von_m, m: u.von_m + (u.bis_m - u.von_m) * anteil(f, jetzt) });
	}
	return out;
}

/** Ein Zeitpunkt als Wert für `datetime-local`, in deutscher Zeit wie überall gespeichert. */
export function ortszeitWert(t: string | number): string {
	return new Date(t).toLocaleString('sv-SE', {
		timeZone: 'Europe/Berlin', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
	}).replace(' ', 'T');
}
