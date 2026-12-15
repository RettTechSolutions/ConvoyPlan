/**
 * Die Route, die noch zu fahren ist — für die Live-Karten (Tracking-Ansicht,
 * Fahrer-/Lese-Link, Karte der Begleit-App).
 *
 * `distanceAlongRoute` nimmt die nächste Stelle der ganzen Linie. Fährt die
 * Route ein Stück doppelt (Wendestelle, Hin und zurück zur Tankstelle), trifft
 * das die falsche Vorbeifahrt, und die Linie spränge vor oder zurück. `stand`
 * hat deshalb ein Gedächtnis: Unter den fast gleich nahen Stellen gewinnt die
 * erste ab dem bisherigen Stand (abzüglich `RUECKSPRUNG_M`), und der Stand
 * wandert nur vorwärts — GPS-Zittern zieht die Linie nicht zurück.
 *
 * Ohne DOM und ohne Uhr, geprüft von `e2e/restroute.spec.ts`.
 */
import { haversine, type LatLon } from './eta';

/** Weiter neben der Route steht das Fahrzeug nicht auf ihr (Umleitung, Parkplatz). */
export const ABSEITS_M = 500;
/** So viel weiter weg als die nächste Stelle gilt eine Stelle noch als „gleich nah". */
const GLEICH_NAH_M = 40;
/** So weit hinter dem bisherigen Stand darf eine Stelle liegen (Ausreißer, Rangieren). */
const RUECKSPRUNG_M = 300;
/** So knapp davor gilt ein Wegpunkt als erreicht — wie bei den Ansagen. */
const ERREICHT_M = 40;

function kumuliert(coords: number[][]): number[] {
	const cum = [0];
	for (let i = 1; i < coords.length; i++) {
		cum.push(cum[i - 1] + haversine(
			{ lon: coords[i - 1][0], lat: coords[i - 1][1] },
			{ lon: coords[i][0], lat: coords[i][1] },
		));
	}
	return cum;
}

/** Je Abschnitt der Linie: Abstand des Punkts und Meter seines Lots. */
function lote(coords: number[][], cum: number[], p: LatLon): { d: number; m: number }[] {
	const out: { d: number; m: number }[] = [];
	for (let i = 1; i < coords.length; i++) {
		const [ax, ay] = coords[i - 1];
		const [bx, by] = coords[i];
		const sx = Math.cos((ay * Math.PI) / 180);
		const vx = (bx - ax) * sx;
		const vy = by - ay;
		const len2 = vx * vx + vy * vy;
		const t = len2 > 0 ? Math.max(0, Math.min(1, (((p.lon - ax) * sx) * vx + (p.lat - ay) * vy) / len2)) : 0;
		const d = haversine(p, { lon: ax + (bx - ax) * t, lat: ay + (by - ay) * t });
		out.push({ d, m: cum[i - 1] + (cum[i] - cum[i - 1]) * t });
	}
	return out;
}

function standMit(coords: number[][], cum: number[], p: LatLon, bisher: number | null, rueck: number): number | null {
	if (coords.length < 2) return bisher;
	const alle = lote(coords, cum, p);
	const naechst = Math.min(...alle.map((l) => l.d));
	if (naechst > ABSEITS_M) return bisher;
	const untere = bisher == null ? -Infinity : bisher - rueck;
	const kandidaten = alle
		.filter((l) => l.d <= naechst + GLEICH_NAH_M && l.m >= untere)
		.map((l) => l.m);
	if (!kandidaten.length) return bisher;
	const m = Math.min(...kandidaten);
	return bisher == null ? m : Math.max(bisher, m);
}

/**
 * Meter entlang der Route, die das Fahrzeug an *p* erreicht hat — nie weniger
 * als *bisher*. `null`, solange es keinen Stand gibt (weit neben der Route).
 */
export function stand(coords: number[][], p: LatLon, bisher: number | null): number | null {
	return standMit(coords, kumuliert(coords), p, bisher, RUECKSPRUNG_M);
}

/**
 * Die Wegpunkte auf der Route, in ihrer Reihenfolge: jeder ab dem vorigen, so
 * landet ein Wegpunkt an einer doppelt befahrenen Stelle auf der richtigen
 * Vorbeifahrt. `null` für Wegpunkte ohne Lage oder weit neben der Route.
 */
export function wegpunktStaende(coords: number[][], punkte: { lat: number | null; lon: number | null }[]): (number | null)[] {
	const cum = kumuliert(coords);
	let bisher: number | null = null;
	return punkte.map((p) => {
		if (p.lat == null || p.lon == null) return null;
		const punkt = { lat: p.lat, lon: p.lon };
		if (coords.length < 2 || naechsteStelle(coords, cum, punkt) > ABSEITS_M) return null;
		bisher = standMit(coords, cum, punkt, bisher, 0);
		return bisher;
	});
}

function naechsteStelle(coords: number[][], cum: number[], p: LatLon): number {
	return Math.min(...lote(coords, cum, p).map((l) => l.d));
}

/** Der nächste Wegpunkt vor *standM*; dahinter das Ende der Route. */
export function naechsterWegpunktM(wegpunkte: (number | null)[], standM: number, endeM: number): number {
	const vor = wegpunkte
		.filter((m): m is number => m != null && m > standM + ERREICHT_M)
		.sort((a, b) => a - b);
	return vor[0] ?? endeM;
}

/** Länge der Linie (m). */
export function laenge(coords: number[][]): number {
	return coords.length < 2 ? 0 : kumuliert(coords)[coords.length - 1];
}

/**
 * Das Stück der Linie von *vonM* bis *bisM* (Meter entlang der Route), die
 * Enden auf die Linie gesetzt. `null`, wenn nichts davon übrig ist.
 */
export function teilLinie(coords: number[][], vonM: number, bisM = Infinity): number[][] | null {
	if (coords.length < 2) return null;
	const cum = kumuliert(coords);
	const ende = cum[cum.length - 1];
	const von = Math.max(0, vonM);
	const bis = Math.min(ende, bisM);
	if (von >= ende || bis - von < 1) return null;
	const an = (m: number): number[] => {
		let i = 1;
		while (i < cum.length - 1 && cum[i] < m) i++;
		const abschnitt = cum[i] - cum[i - 1];
		const t = abschnitt > 0 ? (m - cum[i - 1]) / abschnitt : 0;
		return [
			coords[i - 1][0] + (coords[i][0] - coords[i - 1][0]) * t,
			coords[i - 1][1] + (coords[i][1] - coords[i - 1][1]) * t,
		];
	};
	const linie = [an(von)];
	for (let i = 0; i < coords.length; i++) if (cum[i] > von && cum[i] < bis) linie.push(coords[i]);
	linie.push(an(bis));
	return linie;
}

/** Dieselbe Route nach erneutem Laden (neues Array) ist keine neue Route. */
function kennung(coords: number[][]): string {
	return coords.length ? `${coords.length}:${coords[0]}:${coords[coords.length >> 1]}:${coords[coords.length - 1]}` : '';
}

/**
 * Der Stand jedes Fahrzeugs, über die Fixes hinweg — das Gedächtnis von
 * `stand`. Eine neue Route fängt von vorn an; dieselbe, neu geladen, nicht.
 */
export class Fortschritt {
	private linie: number[][] | null = null;
	private cum: number[] = [];
	private staende = new Map<string, number>();

	/** Neue Fixes einrechnen; zurück kommt der Stand je Fahrzeug mit Fix. */
	aktualisieren(coords: number[][], positionen: Iterable<{ vehicle_id: string; lat: number; lon: number }>): Map<string, number> {
		if (coords !== this.linie && kennung(coords) !== (this.linie && kennung(this.linie))) {
			this.staende.clear();
		}
		if (coords !== this.linie) {
			this.linie = coords;
			this.cum = kumuliert(coords);
		}
		const jetzt = new Map<string, number>();
		for (const p of positionen) {
			const m = standMit(coords, this.cum, p, this.staende.get(p.vehicle_id) ?? null, RUECKSPRUNG_M);
			if (m == null) continue;
			this.staende.set(p.vehicle_id, m);
			jetzt.set(p.vehicle_id, m);
		}
		return jetzt;
	}
}

/** Die Restlinie als Geometrie für `MapView.routeAnzeige`. */
export function restLinie(coords: number[][], vonM: number, bisM = Infinity): { type: 'LineString'; coordinates: number[][] } | null {
	const linie = teilLinie(coords, vonM, bisM);
	return linie ? { type: 'LineString', coordinates: linie } : null;
}
