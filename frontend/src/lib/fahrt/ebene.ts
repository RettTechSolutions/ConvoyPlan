/**
 * Kartenebene „Gefahrene Strecke" — ohne DOM und ohne Karte.
 *
 * Aus der Antwort von `GET /api/convoys/{id}/fahrt` wird je Fahrzeug eine
 * (Multi-)Linie. Eine Lücke von mehr als `LUECKE_S` ohne Punkt wird nicht
 * überbrückt: die Linie bricht dort ab, wie im Fahrtbericht („keine Daten").
 */
import type { Feature, FeatureCollection, Geometry, MultiLineString } from 'geojson';
import type { FahrtAntwort, FahrtPunkt } from '$lib/api';

/** Wie `fahrtaufzeichnung.LUECKE_S` im Backend: länger ohne Punkt ist eine Lücke. */
export const LUECKE_S = 600;

/**
 * Fahrzeuge haben keine Farbe; vergeben wird nach Index. Dieselben Werte in
 * derselben Reihenfolge wie `PALETTE` in `backend/app/services/fahrtbericht.py`,
 * damit Karte und Bericht einem Fahrzeug dieselbe Farbe geben. Wer eine ändert,
 * zieht die andere mit.
 */
export const FAHRT_FARBEN = [
	'#dc2626', '#16a34a', '#d97706', '#9333ea',
	'#0891b2', '#db2777', '#65a30d', '#52525b',
] as const;

export type FahrtLinie = Feature<MultiLineString, { vehicle_id: string | null; name: string; farbe: string }>;

function zeit(p: FahrtPunkt): number {
	return Date.parse(p[2]);
}

/** Teilt eine zeitlich sortierte Punktfolge an Lücken; Stücke unter zwei Punkten fallen weg. */
export function stuecke(punkte: readonly FahrtPunkt[]): [number, number][][] {
	const ergebnis: [number, number][][] = [];
	let aktuell: [number, number][] = [];
	let vorher: number | null = null;
	for (const p of punkte) {
		const t = zeit(p);
		if (vorher !== null && t - vorher > LUECKE_S * 1000) {
			if (aktuell.length >= 2) ergebnis.push(aktuell);
			aktuell = [];
		}
		aktuell.push([p[0], p[1]]);
		vorher = t;
	}
	if (aktuell.length >= 2) ergebnis.push(aktuell);
	return ergebnis;
}

/**
 * Je Fahrzeug eine Linie in seiner Farbe.
 *
 * *livePunkte* (Tracking-Ansicht) hängt neue Positionen an, ohne die
 * Aufzeichnung erneut abzurufen — nur solche, die jünger sind als der letzte
 * geladene Punkt des Fahrzeugs. Ein Fahrzeug, das erst nach dem Laden zu
 * senden begann, bekommt die nächste freie Farbe.
 */
export function zuFeatureCollection(
	antwort: Pick<FahrtAntwort, 'fahrzeuge'>,
	livePunkte?: ReadonlyMap<string, readonly FahrtPunkt[]>,
): FeatureCollection<MultiLineString, FahrtLinie['properties']> {
	const features: FahrtLinie[] = [];
	const bekannt = new Set<string>();
	const linie = (i: number, vehicle_id: string | null, name: string, farbe: string | null, punkte: FahrtPunkt[]) => {
		const teile = stuecke(punkte);
		if (teile.length === 0) return;
		features.push({
			type: 'Feature',
			geometry: { type: 'MultiLineString', coordinates: teile },
			properties: { vehicle_id, name, farbe: farbe ?? FAHRT_FARBEN[i % FAHRT_FARBEN.length] },
		});
	};

	antwort.fahrzeuge.forEach((fz, i) => {
		let punkte = fz.punkte;
		if (fz.vehicle_id && livePunkte) {
			bekannt.add(fz.vehicle_id);
			const letzte = punkte.length ? zeit(punkte[punkte.length - 1]) : -Infinity;
			const neu = (livePunkte.get(fz.vehicle_id) ?? []).filter((p) => zeit(p) > letzte);
			if (neu.length) punkte = [...punkte, ...neu];
		}
		linie(i, fz.vehicle_id, fz.name, fz.farbe, punkte);
	});

	let i = antwort.fahrzeuge.length;
	for (const [vehicle_id, punkte] of livePunkte ?? []) {
		if (bekannt.has(vehicle_id)) continue;
		linie(i++, vehicle_id, '', null, [...punkte]);
	}
	return { type: 'FeatureCollection', features };
}

/**
 * Die Fassungen des Plans zur Fahrt (`plaene[].geojson`) als eigene Linien.
 *
 * Verglichen wird mit der Route, die während der Fahrt galt — nicht mit der
 * aktuellen, die danach neu berechnet worden sein kann. Die Karte zeigt sie
 * deshalb neben der Live-Route; `gueltig_ab` steht an jeder Linie.
 */
export function planFeatureCollection(
	antwort: Pick<FahrtAntwort, 'plaene'>,
): FeatureCollection<Geometry, { gueltig_ab: string; fassung: number }> {
	return {
		type: 'FeatureCollection',
		features: antwort.plaene
			.filter((p) => p.geojson && (p.geojson.type === 'LineString' || p.geojson.type === 'MultiLineString'))
			.map((p, i) => ({
				type: 'Feature',
				geometry: p.geojson,
				properties: { gueltig_ab: p.gueltig_ab, fassung: i },
			})),
	};
}
