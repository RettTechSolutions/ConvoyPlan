// Lage auf der Route: Abstände und Projektion auf die Linie. Die Prognose im
// Zeitplan steht in `prognose.ts`.

import type { Geometry } from 'geojson';

export interface LatLon {
	lat: number;
	lon: number;
}

/** Haversine distance in meters. */
export function haversine(a: LatLon, b: LatLon): number {
	const R = 6371000;
	const dLat = ((b.lat - a.lat) * Math.PI) / 180;
	const dLon = ((b.lon - a.lon) * Math.PI) / 180;
	const lat1 = (a.lat * Math.PI) / 180;
	const lat2 = (b.lat * Math.PI) / 180;
	const h =
		Math.sin(dLat / 2) ** 2 + Math.cos(lat1) * Math.cos(lat2) * Math.sin(dLon / 2) ** 2;
	return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
}

/** Flatten a route Geometry into an ordered list of [lon, lat] coordinates. */
export function routeCoords(geo: Geometry | null | undefined): number[][] {
	if (!geo) return [];
	if (geo.type === 'LineString') return geo.coordinates as number[][];
	if (geo.type === 'MultiLineString') return (geo.coordinates as number[][][]).flat();
	return [];
}

/** Cumulative along-route distance (m) at each coordinate index. */
function cumulativeDistances(coords: number[][]): number[] {
	const cum = [0];
	for (let i = 1; i < coords.length; i++) {
		const prev = { lon: coords[i - 1][0], lat: coords[i - 1][1] };
		const cur = { lon: coords[i][0], lat: coords[i][1] };
		cum.push(cum[i - 1] + haversine(prev, cur));
	}
	return cum;
}

/**
 * Project a point onto the route polyline and return how far along the route
 * (in meters) the nearest point lies. Returns null if the route is too short.
 */
export function distanceAlongRoute(coords: number[][], point: LatLon): number | null {
	return projectOnRoute(coords, point)?.along ?? null;
}

/**
 * Wie `distanceAlongRoute`, dazu der Abstand des Punkts zur Linie (m) — wer
 * weit neben der Route steht, hat keinen sinnvollen Platz auf ihr.
 */
export function projectOnRoute(coords: number[][], point: LatLon): { along: number; offset: number } | null {
	if (coords.length < 2) return null;
	const cum = cumulativeDistances(coords);
	let best = { dist: Infinity, along: 0 };
	for (let i = 1; i < coords.length; i++) {
		const ax = coords[i - 1][0];
		const ay = coords[i - 1][1];
		const bx = coords[i][0];
		const by = coords[i][1];
		// Work in a local equirectangular projection (good enough at convoy scale).
		const latRef = (ay * Math.PI) / 180;
		const sx = Math.cos(latRef);
		const px = (point.lon - ax) * sx;
		const py = point.lat - ay;
		const vx = (bx - ax) * sx;
		const vy = by - ay;
		const segLen2 = vx * vx + vy * vy;
		const t = segLen2 > 0 ? Math.max(0, Math.min(1, (px * vx + py * vy) / segLen2)) : 0;
		const projLon = ax + ((bx - ax) * t);
		const projLat = ay + ((by - ay) * t);
		const d = haversine(point, { lon: projLon, lat: projLat });
		if (d < best.dist) {
			best = { dist: d, along: cum[i - 1] + (cum[i] - cum[i - 1]) * t };
		}
	}
	return { along: best.along, offset: best.dist };
}

/** Länge der Linie (m). */
export function routeLength(coords: number[][]): number {
	return coords.length < 2 ? 0 : cumulativeDistances(coords)[coords.length - 1];
}
