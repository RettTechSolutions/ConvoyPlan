/**
 * Die Prognose im Zeitplan der Tracking-Ansicht: wann der Konvoi jeden noch
 * offenen Wegpunkt erreicht.
 *
 * Gerechnet wird den Plan entlang, nicht mit einer Abweichung für alle: Von der
 * Spitze bis zum nächsten Wegpunkt zählt der Rest des geplanten Teilstücks, dort
 * die geplante Haltezeit, dann das nächste Teilstück. Vorher wurde die seit dem
 * Abmarsch vergangene Zeit mit der reinen Fahrzeit verglichen — jeder Halt galt
 * danach als Verspätung, und ein Vorsprung lief durch feste Abfahrten hindurch.
 *
 * - **Feste Abfahrt:** Wer zu früh kommt, wartet; wer zu spät kommt, holt die
 *   Wartezeit auf.
 * - **Fähre:** legt nicht vor der geplanten Zeit ab. Ob eine Verspätung die
 *   Überfahrt kostet, weiß niemand hier; gerechnet wird, als führe die nächste
 *   gleich. Eine eingetragene Abfahrt (`ab_echt`) und Dauer (`dauer_echt_s`) gehen vor.
 * - **An Bord** (`anBord`, geschätzt nach Fahrplan, `ueberfahrt.ts`) zählt die Lage
 *   auf See statt der letzten Position am Hafen — aber nie als erreichter Wegpunkt
 *   und nie im `Fortschritt`: Der läuft nur vorwärts, und eine falsche Schätzung bliebe.
 * - **Am Halt** zählt die Haltezeit ab der Ankunft, wenn dieser Browser sie
 *   mitbekommen hat, sonst gilt die geplante Abfahrt — frühestens aber jetzt.
 * - **Spitze** ist das vorderste Fahrzeug, dessen Position höchstens `FRISCH_MS`
 *   älter ist als die jüngste im Verband. Verglichen wird untereinander, nicht
 *   mit der Uhr: Schweigen nachts alle, bleibt der letzte Stand gültig.
 *
 * Ohne DOM und ohne eigene Uhr, geprüft von `e2e/prognose.spec.ts`.
 */
import { projectOnRoute } from './eta';
import { Fortschritt, laenge, wegpunktStaende } from './restroute';
import type { AnBordStand } from './ueberfahrt';

/** So viel älter als die jüngste Position darf die der Spitze sein. */
const FRISCH_MS = 10 * 60_000;
/** Positionen von so lange vor dem Abmarsch gehören zu einer anderen Fahrt. */
const VOR_ABMARSCH_MS = 12 * 3_600_000;
/** So nah gilt ein Wegpunkt als erreicht — Rastanlagen liegen neben der Fahrbahn. */
const AM_HALT_M = 300;
/** Nach einer längeren Lücke ist die Ankunftszeit nicht mehr zu bestimmen. */
const LUECKE_MS = 10 * 60_000;
/** Liegt der letzte Wegpunkt so nah am Ende, steht das Ziel nicht doppelt da. */
const ZIEL_AB_M = 100;

interface WegpunktEingabe {
	id: string;
	name: string;
	lat: number | null;
	lon: number | null;
	planned_arrival: string | null;
	planned_departure: string | null;
	abfahrt_fest?: string | null;
}

export interface PrognoseEingabe {
	coords: number[][];
	wegpunkte: WegpunktEingabe[];
	faehren: {
		von_m: number;
		bis_m: number;
		/** Dauer im Plan. */
		dauer_s: number;
		/** Eingetragene Abfahrt (ms) und tatsächliche Dauer. */
		ab_echt?: number | null;
		dauer_echt_s?: number;
	}[] | null | undefined;
	/** Fahrzeuge auf See, geschätzt. */
	anBord?: ReadonlyMap<string, AnBordStand>;
	abmarsch: string | null;
	zielAnkunft: string | null;
	positionen: { vehicle_id: string; lat: number; lon: number; recorded_at: string }[];
	jetzt: number;
}

export interface PrognosePunkt {
	/** Kennung des Wegpunkts, `null` für das Ziel. */
	id: string | null;
	name: string;
	/** Geplante Ankunft (ms). */
	plan: number;
	/** Erwartete Ankunft (ms); `null`, wenn erreicht. */
	eta: number | null;
	erreicht: boolean;
	/** Beobachtete Ankunft (ms), wenn dieser Browser sie mitbekommen hat. */
	angekommen: number | null;
}

export interface PrognoseErgebnis {
	/** Alle geplanten Punkte in Fahrtreihenfolge, am Ende das Ziel. */
	punkte: PrognosePunkt[];
	/** Abweichung vom Plan am nächsten Punkt bzw. bei der Abfahrt vom Halt; `null` am Ziel. */
	abweichungMs: number | null;
	spitzeId: string;
	/** Zeitpunkt der Position, auf der alles beruht (ms). */
	stand: number;
	/** Die Spitze ist auf See, ihre Lage nach Fahrplan geschätzt. */
	geschaetzt: boolean;
}

interface Halt {
	id: string | null;
	name: string;
	m: number;
	an: number;
	ab: number;
	fest: number | null;
}

const zeit = (wert: string | null | undefined): number | null => {
	if (!wert) return null;
	const t = new Date(wert).getTime();
	return Number.isNaN(t) ? null : t;
};

function halteAus(e: PrognoseEingabe): Halt[] {
	const staende = wegpunktStaende(e.coords, e.wegpunkte);
	const halte: Halt[] = [];
	let bisher = 0;
	e.wegpunkte.forEach((w, i) => {
		const an = zeit(w.planned_arrival);
		if (an === null || w.lat == null || w.lon == null) return;
		// Weit neben der Route: trotzdem ein Platz, sonst fehlte seine Haltezeit.
		bisher = Math.max(bisher, staende[i] ?? projectOnRoute(e.coords, { lat: w.lat, lon: w.lon })?.along ?? 0);
		halte.push({
			id: w.id, name: w.name, m: bisher, an,
			ab: Math.max(an, zeit(w.planned_departure) ?? an), fest: zeit(w.abfahrt_fest),
		});
	});
	const ziel = zeit(e.zielAnkunft);
	const ende = laenge(e.coords);
	if (ziel !== null && ende - bisher > ZIEL_AB_M) {
		halte.push({ id: null, name: 'Ziel', m: ende, an: ziel, ab: ziel, fest: null });
	}
	return halte;
}

/**
 * Von *vonM* bis zum Halt *nach* fahren, los um *t*. *vorM* und *vorAb* sind Lage
 * und geplante Abfahrt des Punkts davor; dazwischen verteilt sich die geplante
 * Fahrzeit gleichmäßig auf die Straße, die Überfahrt hat ihre eigene Dauer
 * (wie `faehre.Zeitachse` im Backend).
 */
function fahren(t: number, vonM: number, vorM: number, vorAb: number, nach: Halt, faehren: PrognoseEingabe['faehren']): number {
	const geplant = Math.max(0, nach.an - vorAb);
	const see = (faehren ?? [])
		.filter((f) => f.bis_m > f.von_m)
		.map((f) => ({ von: Math.max(vorM, f.von_m), bis: Math.min(nach.m, f.bis_m), 
			jeM: (f.dauer_s * 1000) / (f.bis_m - f.von_m),
			echtJeM: ((f.dauer_echt_s ?? f.dauer_s) * 1000) / (f.bis_m - f.von_m),
			ab: f.ab_echt ?? null,
		}))
		.filter((f) => f.bis > f.von)
		.sort((a, b) => a.von - b.von);
	const seeM = see.reduce((s, f) => s + f.bis - f.von, 0);
	const seeMs = see.reduce((s, f) => s + (f.bis - f.von) * f.jeM, 0);
	const strasseM = nach.m - vorM - seeM;
	const jeM = strasseM > 0 ? Math.max(0, geplant - seeMs) / strasseM : 0;

	let ort = vonM;
	let planOrt = vorM;
	let plan = vorAb;
	for (const f of see) {
		plan += (f.von - planOrt) * jeM;
		if (ort < f.von) {
			t = Math.max(t + (f.von - ort) * jeM, f.ab ?? plan);
			ort = f.von;
		}
		if (ort < f.bis) {
			t += (f.bis - ort) * f.echtJeM;
			ort = f.bis;
		}
		plan += (f.bis - f.von) * f.jeM;
		planOrt = f.bis;
	}
	return t + Math.max(0, nach.m - ort) * jeM;
}

/** Hält den Fortschritt der Fahrzeuge und beobachtete Ankünfte über die Aufrufe hinweg. */
export class Prognose {
	private fortschritt = new Fortschritt();
	private staende = new Map<string, number>();
	private halte: Halt[] = [];
	private letzte: Pick<PrognoseEingabe, 'coords' | 'wegpunkte' | 'positionen' | 'zielAnkunft'> | null = null;
	private angekommen = new Map<string | null, number>();
	/** Letzter Stand der Spitze — belegt, dass eine Ankunft beobachtet wurde. */
	private vorher: { m: number; t: number } | null = null;

	berechnen(e: PrognoseEingabe): PrognoseErgebnis | null {
		const abmarsch = zeit(e.abmarsch);
		if (abmarsch === null || e.coords.length < 2) return null;
		const l = this.letzte;
		if (l?.coords !== e.coords || l.wegpunkte !== e.wegpunkte || l.zielAnkunft !== e.zielAnkunft) this.halte = halteAus(e);
		const gueltig = e.positionen.filter((p) => (zeit(p.recorded_at) ?? -Infinity) >= abmarsch - VOR_ABMARSCH_MS);
		// Der Takt der Uhr allein braucht keine neue Projektion auf die Route.
		if (l?.coords !== e.coords || l.positionen !== e.positionen) this.staende = this.fortschritt.aktualisieren(e.coords, gueltig);
		this.letzte = e;
		const { halte } = this;

		const fixe = gueltig
			.filter((p) => this.staende.has(p.vehicle_id) && !e.anBord?.has(p.vehicle_id))
			.map((p) => ({ id: p.vehicle_id, m: this.staende.get(p.vehicle_id)!, t: zeit(p.recorded_at)!, seeAb: null as number | null }));
		const juengste = Math.max(...fixe.map((f) => f.t));
		const kandidaten = fixe.filter((f) => juengste - f.t <= FRISCH_MS);
		// An Bord gilt die Schätzung für jetzt, egal wie alt die letzte Position ist.
		for (const [id, s] of e.anBord ?? []) kandidaten.push({ id, m: s.m, t: e.jetzt, seeAb: s.von_m });
		if (!kandidaten.length || !halte.length) return null;
		const spitze = kandidaten.reduce((a, b) => (b.m > a.m ? b : a));
		const aufSee = spitze.seeAb !== null;

		// Der letzte erreichte Punkt; -1 heißt: noch vor dem ersten.
		// Auf See endet das am Abfahrtshafen: Am Zielhafen ist erst, wer dort sendet.
		const i = halte.findLastIndex((h) => (spitze.seeAb ?? spitze.m) >= h.m - AM_HALT_M);
		const v = this.vorher;
		if (v && !aufSee && spitze.t > v.t && spitze.t - v.t <= LUECKE_MS) {
			for (const h of halte.slice(0, i + 1)) {
				if (v.m < h.m - AM_HALT_M && !this.angekommen.has(h.id)) this.angekommen.set(h.id, spitze.t);
			}
		}
		this.vorher = aufSee ? null : { m: spitze.m, t: spitze.t };

		const punkte: PrognosePunkt[] = halte.map((h, k) => ({
			id: h.id, name: h.name, plan: h.an, eta: null, erreicht: k <= i,
			angekommen: k <= i ? this.angekommen.get(h.id) ?? null : null,
		}));
		const ergebnis = { punkte, abweichungMs: null as number | null, spitzeId: spitze.id, stand: spitze.t, geschaetzt: aufSee };
		if (i === halte.length - 1) return ergebnis;

		const vor = i >= 0 ? { m: halte[i].m, ab: halte[i].ab } : { m: 0, ab: abmarsch };
		const steht = !aufSee && spitze.m <= vor.m + AM_HALT_M;
		let t: number;
		if (steht) {
			t = i >= 0 ? this.abfahrt(halte[i], e.jetzt) : Math.max(e.jetzt, abmarsch);
			ergebnis.abweichungMs = t - vor.ab;
		} else {
			t = spitze.t;
		}
		let vonM = steht ? vor.m : Math.max(vor.m, spitze.m);
		let { m: vorM, ab: vorAb } = vor;
		for (let k = i + 1; k < halte.length; k++) {
			const h = halte[k];
			// Überfällig ist er frühestens jetzt da — nie in der Vergangenheit.
			t = Math.max(fahren(t, vonM, vorM, vorAb, h, e.faehren), e.jetzt);
			punkte[k].eta = t;
			ergebnis.abweichungMs ??= t - h.an;
			t = h.fest !== null ? Math.max(t, h.fest) : t + (h.ab - h.an);
			vonM = vorM = h.m;
			vorAb = h.ab;
		}
		return ergebnis;
	}

	private abfahrt(h: Halt, jetzt: number): number {
		if (h.fest !== null) return Math.max(jetzt, h.fest);
		const dauer = h.ab - h.an;
		if (dauer <= 0) return jetzt; // nur ein Durchlaufpunkt
		const an = this.angekommen.get(h.id);
		return Math.max(jetzt, an === undefined ? h.ab : an + dauer);
	}
}
