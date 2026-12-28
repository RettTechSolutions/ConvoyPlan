import { test, expect } from '@playwright/test';
import { haversine } from '../src/lib/tracking/eta';
import { Prognose, type PrognoseEingabe } from '../src/lib/tracking/prognose';

/**
 * Die Zeitplan-Prognose, reine Rechnung ohne Browser.
 *
 * Die Strecke läuft nach Norden: Treffpunkt bei 60 km, Rast bei 120 km, Ziel
 * bei 180 km. Geplant ist 1 km je Minute, 30 min Halt am Treffpunkt und 60 min
 * an der Rast. Alle Zeiten in Minuten ab Abmarsch.
 */
const GRAD_JE_KM = 1 / (haversine({ lat: 0, lon: 11 }, { lat: 1, lon: 11 }) / 1000);
const lat = (km: number) => km * GRAD_JE_KM;
const T0 = new Date(2026, 11, 26, 8, 0).getTime();
const min = (m: number) => T0 + m * 60_000;
const iso = (m: number) => new Date(min(m)).toISOString();
const COORDS = Array.from({ length: 181 }, (_, km) => [11, lat(km)]);

const wp = (id: string, km: number, an: number, ab: number, fest: number | null = null) => ({
	id, name: id, lat: lat(km), lon: 11,
	planned_arrival: iso(an), planned_departure: iso(ab), abfahrt_fest: fest === null ? null : iso(fest),
});
const WEGPUNKTE = [wp('treff', 60, 60, 90), wp('rast', 120, 150, 210)];

const fix = (km: number, t: number, id = 'v1', lon = 11) => ({ vehicle_id: id, lat: lat(km), lon, recorded_at: iso(t) });

function rechne(positionen: PrognoseEingabe['positionen'], jetzt: number, mehr: Partial<PrognoseEingabe> = {}, p = new Prognose()) {
	const e = p.berechnen({
		coords: COORDS, wegpunkte: WEGPUNKTE, faehren: [], abmarsch: iso(0), zielAnkunft: iso(270),
		positionen, jetzt: min(jetzt), ...mehr,
	});
	const eta = (i: number) => {
		const t = e?.punkte[i].eta;
		return t == null ? null : Math.round((t - T0) / 60_000);
	};
	return { e, eta, abw: e?.abweichungMs == null ? null : Math.round(e.abweichungMs / 60_000) };
}

test('im Plan: jede Ankunft wie geplant, das Ziel steht am Ende', () => {
	const { e, eta, abw } = rechne([fix(30, 30)], 30);
	expect([eta(0), eta(1), eta(2)]).toEqual([60, 150, 270]);
	expect(e!.punkte.map((p) => p.name)).toEqual(['treff', 'rast', 'Ziel']);
	expect(abw).toBe(0);
});

test('Haltezeiten sind keine Verspätung', () => {
	const { e, eta, abw } = rechne([fix(90, 120)], 120);
	expect(e!.punkte[0]).toMatchObject({ erreicht: true, eta: null });
	expect([eta(1), eta(2)]).toEqual([150, 270]);
	expect(abw).toBe(0);
});

test('eine Verspätung geht durch alle folgenden Halte', () => {
	const { eta, abw } = rechne([fix(30, 50)], 50);
	expect([eta(0), eta(1), eta(2)]).toEqual([80, 170, 290]);
	expect(abw).toBe(20);
});

test('feste Abfahrt: zu früh wird gewartet, zu spät holt die Wartezeit auf', () => {
	const wegpunkte = [wp('treff', 60, 60, 90, 90), WEGPUNKTE[1]];
	const frueh = rechne([fix(50, 5)], 5, { wegpunkte });
	expect([frueh.eta(0), frueh.eta(1)]).toEqual([15, 150]);
	const spaet = rechne([fix(30, 50)], 50, { wegpunkte });
	expect([spaet.eta(0), spaet.eta(1)]).toEqual([80, 150]);
	const zuSpaet = rechne([fix(30, 80)], 80, { wegpunkte });
	expect([zuSpaet.eta(0), zuSpaet.eta(1)]).toEqual([110, 170]);
});

test('eine Fähre legt nicht früher ab als geplant', () => {
	// Km 150 bis 170 auf See, 40 min; Rast bis Ziel dauert damit 80 min.
	const mehr = { faehren: [{ von_m: 150_000, bis_m: 170_000, dauer_s: 2400 }], zielAnkunft: iso(290) };
	expect(rechne([fix(30, 30)], 30, mehr).eta(2)).toBe(290);
	expect(rechne([fix(30, 10)], 10, mehr).eta(2)).toBe(290);
	expect(rechne([fix(30, 50)], 50, mehr).eta(2)).toBe(310);
	// Mitten auf See: halbe Überfahrt und 10 min Straße.
	expect(rechne([fix(160, 260)], 260, mehr).eta(2)).toBe(290);
});

test('am Halt: ohne beobachtete Ankunft gilt die geplante Abfahrt, danach jetzt', () => {
	expect(rechne([fix(60, 70)], 70).eta(1)).toBe(150);
	const { eta, abw } = rechne([fix(60, 70)], 100);
	expect(eta(1)).toBe(160);
	expect(abw).toBe(10);
});

test('am Halt: eine beobachtete Ankunft bestimmt die Abfahrt', () => {
	const p = new Prognose();
	rechne([fix(55, 75)], 75, {}, p);
	const { e, eta } = rechne([fix(60, 80)], 80, {}, p);
	expect(e!.punkte[0].angekommen).toBe(min(80));
	expect(eta(1)).toBe(170);
	expect(rechne([fix(60, 100)], 100, {}, p).eta(1)).toBe(170);
});

test('am Halt nach langer Lücke: die Ankunftszeit ist unbekannt', () => {
	const p = new Prognose();
	rechne([fix(20, 20)], 20, {}, p);
	const { e, eta } = rechne([fix(60, 85)], 85, {}, p);
	expect(e!.punkte[0].angekommen).toBeNull();
	expect(eta(1)).toBe(150);
});

test('ohne neue Position bleibt die Ankunft, bis sie überfällig ist', () => {
	expect(rechne([fix(50, 50)], 55).eta(0)).toBe(60);
	const { eta, abw } = rechne([fix(50, 50)], 70);
	expect(eta(0)).toBe(70);
	expect(eta(1)).toBe(160);
	expect(abw).toBe(10);
});

test('Spitze ist das vorderste Fahrzeug mit aktueller Position auf der Route', () => {
	const { e, eta } = rechne([
		fix(30, 30, 'v1'), fix(25, 30, 'v2'),
		fix(100, 5, 'verstummt'), fix(140, 30, 'abseits', 11.5),
	], 30);
	expect(e!.spitzeId).toBe('v1');
	expect(e!.stand).toBe(min(30));
	expect(eta(0)).toBe(60);
	expect(rechne([fix(140, 30, 'abseits', 11.5)], 30).e).toBeNull();
	expect(rechne([], 30).e).toBeNull();
});

test('Positionen von einer früheren Fahrt zählen nicht', () => {
	expect(rechne([fix(170, -24 * 60)], 5).e).toBeNull();
});

test('vor dem Abmarsch am Start: der Plan gilt, danach zählt jede Minute', () => {
	expect(rechne([fix(0, -30)], -30).eta(0)).toBe(60);
	expect(rechne([fix(0, 15)], 15).eta(0)).toBe(75);
});

test('am Ziel ist alles erreicht, eine Abweichung gibt es nicht mehr', () => {
	const { e, abw } = rechne([fix(180, 270)], 270);
	expect(e!.punkte.every((p) => p.erreicht)).toBe(true);
	expect(abw).toBeNull();
});

// Km 150 bis 170 auf See, 40 min; geplante Abfahrt der Fähre bei 240, Ziel bei 290.
const SEE = { von_m: 150_000, bis_m: 170_000, dauer_s: 2400 };

test('eingetragene Abfahrt und Dauer der Fähre gehen vor', () => {
	const mehr = (ab: number, dauer: number) => ({
		faehren: [{ ...SEE, ab_echt: min(ab), dauer_echt_s: dauer * 60 }], zielAnkunft: iso(290),
	});
	expect(rechne([fix(30, 30)], 30, mehr(300, 40)).eta(2)).toBe(350);
	expect(rechne([fix(30, 30)], 30, mehr(300, 60)).eta(2)).toBe(370);
});

test('an Bord zählt die Schätzung statt der alten Position am Hafen', () => {
	const mehr = (km: number) => ({
		faehren: [SEE], zielAnkunft: iso(290), anBord: new Map([['v1', { von_m: 150_000, m: km * 1000 }]]),
	});
	const { e, eta, abw } = rechne([fix(150, 230)], 260, mehr(160));
	expect(e).toMatchObject({ geschaetzt: true, spitzeId: 'v1' });
	expect(eta(2)).toBe(290);
	expect(abw).toBe(0);
	// Eine Stunde später abgelegt.
	expect(rechne([fix(150, 230)], 320, mehr(160)).abw).toBe(60);
	// Am Ziel angekommen ist nur, wer dort sendet.
	const amEnde = { ...mehr(180), faehren: [{ ...SEE, bis_m: 180_000 }] };
	expect(rechne([fix(150, 230)], 400, amEnde).e!.punkte[2]).toMatchObject({ erreicht: false, eta: min(400) });
});

test('nach einer falschen Schätzung gilt wieder die echte, weiter hinten liegende Position', () => {
	const p = new Prognose();
	const see = { faehren: [SEE], zielAnkunft: iso(290) };
	rechne([fix(150, 230)], 270, { ...see, anBord: new Map([['v1', { von_m: 150_000, m: 169_000 }]]) }, p);
	const { e, eta } = rechne([fix(150, 300)], 300, see, p);
	expect(e!.geschaetzt).toBe(false);
	expect(eta(2)).toBe(350);
});
