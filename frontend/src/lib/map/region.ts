/**
 * Regionsfokus für alle Karten — der Umriss der aktiv geladenen Kartenregion.
 *
 * ConvoyPlan berechnet Routen nur innerhalb der Region, die im
 * GraphHopper-Graph steckt. Damit das auf der Karte sofort sichtbar ist, legen
 * wir eine halbtransparente Maske über alles außerhalb und zeichnen die
 * Außengrenze selbst als dünne Linie.
 *
 * Die Maske ist ein einziges Polygon, das die ganze Welt abdeckt und die
 * Region als Loch (inner ring) ausspart — dadurch braucht es keinen Verschnitt
 * zur Laufzeit und keine zusätzliche Geometrie-Bibliothek.
 *
 * Der Umriss kommt vom Backend (`GET /api/region/outline`), das ihn aus der
 * aktiven Region in `.region` und dem Geofabrik-Index ableitet. Vorher war er
 * eine mitgelieferte Datei (`static/geo/dach.geojson`) — die bekam den
 * Regionswechsel im Admin-Panel nicht mit: Nach einem Wechsel behauptete die
 * Karte weiterhin DACH, während GraphHopper längst etwas anderes geladen
 * hatte. Routen rechneten dann sichtbar in den abgedunkelten Bereich hinein.
 *
 * Die Geometrie bleibt reine Anzeige — verbindlich ist allein, welche Daten
 * GraphHopper geladen hat. Ist der Umriss nicht zu bekommen (Backend oder
 * Geofabrik-Index nicht erreichbar), bleibt die Karte ohne Maske voll
 * nutzbar; das ist der ehrlichere Ausgang als eine Maske aus veralteten
 * Daten.
 *
 * Farben und die Helligkeit der Rasterkacheln richten sich nach dem Hell-/
 * Dunkel-Design der App (`themeStore`), damit die Karte nicht als heller Block
 * in der dunklen Oberfläche steht.
 */
import type { Feature, FeatureCollection, MultiPolygon, Position } from 'geojson';
import { getBaseUrl } from '$lib/api/client';
import type * as maplibregl from './maplibre';

/** Pfad des Umriss-Endpunkts, ohne Basis — die kommt aus `getBaseUrl()`. */
export const REGION_URL = '/api/region/outline';
// Der Umriss stammt aus dem Geofabrik-Index, dessen Geometrien aus OSM-Daten
// abgeleitet sind. Anders als bei der früheren DACH-Datei hängt die
// Namensnennung nicht mehr an der Region — die Quelle ist immer dieselbe,
// egal welche Region geladen ist. Sie steht deshalb hier und nicht in der
// Antwort des Backends: MapLibre nimmt sie nur beim Anlegen der Quelle
// entgegen, also bevor der Umriss geladen ist.
export const REGION_ATTRIBUTION = '© Geofabrik · © OpenStreetMap-Mitwirkende';

const MASK_SOURCE = 'region-mask';
const BORDER_SOURCE = 'region-border';
export const MASK_FILL_LAYER = 'region-mask-fill';
export const BORDER_LINE_LAYER = 'region-border-line';

export type MapTheme = 'dark' | 'light';

/**
 * Maskenfarbe je Design. Dunkel wird abgedunkelt, hell entsättigt-vergraut —
 * in beiden Fällen bleibt das Umland erkennbar (Orientierung an Nachbarstädten),
 * tritt aber deutlich hinter der Region zurück.
 */
const MASK_STYLE: Record<MapTheme, { fill: string; fillOpacity: number; border: string; borderOpacity: number }> = {
	dark:  { fill: '#03070c', fillOpacity: 0.68, border: '#7fa8c9', borderOpacity: 0.9 },
	light: { fill: '#8b98a6', fillOpacity: 0.45, border: '#41556b', borderOpacity: 0.75 },
};

/**
 * Rasterkacheln (OSM) je Design. Wir tönen die vorhandenen Kacheln statt einen
 * zweiten, dunklen Kachel-Anbieter einzubinden: keine weitere Abhängigkeit,
 * keine zusätzliche Lizenz-/Attributionsfrage. Vektor-Overlays (Route,
 * Sperrungen, Marker) bleiben unberührt und damit kontraststark.
 */
interface RasterStyle {
	brightnessMax: number;
	saturation: number;
	contrast: number;
}

const RASTER_STYLE: Record<MapTheme, RasterStyle> = {
	dark:  { brightnessMax: 0.72, saturation: -0.18, contrast: 0 },
	light: { brightnessMax: 1, saturation: 0, contrast: 0 },
};

/** Weltring (im Uhrzeigersinn), aus dem die Region ausgestanzt wird. */
const WORLD_RING: Position[] = [
	[-180, -85], [180, -85], [180, 85], [-180, 85], [-180, -85],
];

const EMPTY: FeatureCollection = { type: 'FeatureCollection', features: [] };

let _outline: Feature<MultiPolygon> | null = null;
let _pending: Promise<Feature<MultiPolygon>> | null = null;

/** Lädt den Regionsumriss einmalig und cacht ihn für die Lebensdauer der Seite. */
export function loadRegionOutline(): Promise<Feature<MultiPolygon>> {
	if (_outline) return Promise.resolve(_outline);
	if (_pending) return _pending;
	// Ueber `getBaseUrl()` statt als nackter Pfad: Steht VITE_API_URL (Backend
	// auf einem anderen Ursprung, etwa in der Entwicklung), ginge ein
	// relatives `/api/...` an den Frontend-Server und liefe ins Leere.
	_pending = fetch(`${getBaseUrl()}${REGION_URL}`)
		.then((res) => {
			if (!res.ok) throw new Error('Regionsgrenze konnte nicht geladen werden');
			return res.json() as Promise<Feature<MultiPolygon>>;
		})
		.then((f) => {
			_outline = f;
			return f;
		});
	_pending.catch(() => { _pending = null; });
	return _pending;
}

/**
 * Baut aus der Regionsgrenze das Gegenstück: Welt minus Region.
 *
 * Jeder äußere Ring der Region (Festland + Inseln) wird zum Loch im
 * Weltpolygon. Löcher im Umriss selbst — fremdstaatliche Enklaven wie Campione
 * d'Italia — gehören nicht zur Region und werden deshalb als eigene Polygone
 * wieder maskiert.
 *
 * Dass die Löcher einander nicht schneiden, ist die Zusage des Backends: Es
 * vereinigt die Bestandteile, bevor es den Umriss ausliefert. Darauf ist diese
 * Funktion angewiesen, denn MapLibre trianguliert Flächen mit earcut, und
 * earcut setzt disjunkte Löcher voraus. Als der Umriss die Ringe nur
 * aneinanderhängte, zerfiel die Triangulierung und warf schwarze Keile quer
 * über die Karte (mit earcuts `deviation()` nachgemessen: 0 bei disjunkten,
 * 5.4 % bei überlappenden Löchern).
 */
export function buildMask(outline: Feature<MultiPolygon>): FeatureCollection {
	const holes: Position[][] = [];
	const enclaves: Position[][][] = [];
	for (const polygon of outline.geometry.coordinates) {
		const [outer, ...inner] = polygon;
		if (outer) holes.push(outer);
		for (const ring of inner) enclaves.push([ring]);
	}
	const geometry: MultiPolygon = {
		type: 'MultiPolygon',
		coordinates: [[WORLD_RING, ...holes], ...enclaves],
	};
	return { type: 'FeatureCollection', features: [{ type: 'Feature', properties: {}, geometry }] };
}

/**
 * Umriss für die Planungskarte: das Kartengebiet der Organisation, wenn der
 * Betreiber sie auf bestimmte Länder beschränkt hat
 * (backend/app/services/kartengebiet.py), sonst die ganze Region. Außerhalb
 * lehnt das Backend Wegpunkte und Routen ab — die Maske zeigt das vorher.
 * Tracking-, Share- und Fahrer-Ansicht bleiben beim Regionsumriss: Ein
 * Fahrzeug darf überall fahren.
 */
export async function loadPlanungsUmriss(
	kartengebiet: () => Promise<{ umriss: Feature<MultiPolygon> | null }>,
): Promise<Feature<MultiPolygon>> {
	try {
		const { umriss } = await kartengebiet();
		if (umriss) return umriss;
	} catch {
		// Kein Kartengebiet abrufbar — dann wenigstens die Region zeigen.
	}
	return loadRegionOutline();
}

/**
 * Legt Maske und Grenzlinie auf die Karte. `umrissLaden` ersetzt den
 * Regionsumriss (Planung: Kartengebiet der Organisation). Die Layer werden sofort (leer)
 * angelegt und erst danach befüllt — so liegen alle später hinzugefügten Layer
 * (Route, Sperrungen, Leitstellen) garantiert darüber.
 *
 * Schlägt das Laden fehl, bleibt die Karte ohne Maske voll nutzbar.
 */
export function addRegionMask(
	map: maplibregl.Map,
	theme: MapTheme,
	umrissLaden: () => Promise<Feature<MultiPolygon>> = loadRegionOutline,
): void {
	const style = MASK_STYLE[theme];
	map.addSource(MASK_SOURCE, { type: 'geojson', data: EMPTY });
	map.addLayer({
		id: MASK_FILL_LAYER,
		type: 'fill',
		source: MASK_SOURCE,
		paint: { 'fill-color': style.fill, 'fill-opacity': style.fillOpacity },
	});
	// Namensnennung an die Quelle hängen: MapLibres AttributionControl sammelt
	// sie automatisch ein, sodass die Herkunft des Umrisses neben der
	// OSM-Nennung der Kacheln erscheint — ohne eigenes UI.
	map.addSource(BORDER_SOURCE, {
		type: 'geojson',
		data: EMPTY,
		attribution: REGION_ATTRIBUTION,
	});
	map.addLayer({
		id: BORDER_LINE_LAYER,
		type: 'line',
		source: BORDER_SOURCE,
		layout: { 'line-join': 'round', 'line-cap': 'round' },
		paint: {
			'line-color': style.border,
			'line-opacity': style.borderOpacity,
			'line-width': ['interpolate', ['linear'], ['zoom'], 4, 1, 10, 2.5],
		},
	});

	umrissLaden()
		.then((outline) => {
			// Die Karte kann zwischenzeitlich zerstört worden sein (Seitenwechsel).
			const mask = map.getSource(MASK_SOURCE) as maplibregl.GeoJSONSource | undefined;
			const border = map.getSource(BORDER_SOURCE) as maplibregl.GeoJSONSource | undefined;
			mask?.setData(buildMask(outline));
			border?.setData(outline);
		})
		.catch(() => {
			// Ohne Maske ist die Karte weiterhin bedienbar — kein Blocker.
		});
}

/**
 * Färbt Maske, Grenze und Rasterkacheln auf das aktuelle Design um.
 * `rasterLayer` ist die id des Basemap-Rasterlayers (überall 'osm').
 */
export function applyMapTheme(map: maplibregl.Map, theme: MapTheme, rasterLayer = 'osm'): void {
	const style = MASK_STYLE[theme];
	if (map.getLayer(MASK_FILL_LAYER)) {
		map.setPaintProperty(MASK_FILL_LAYER, 'fill-color', style.fill);
		map.setPaintProperty(MASK_FILL_LAYER, 'fill-opacity', style.fillOpacity);
	}
	if (map.getLayer(BORDER_LINE_LAYER)) {
		map.setPaintProperty(BORDER_LINE_LAYER, 'line-color', style.border);
		map.setPaintProperty(BORDER_LINE_LAYER, 'line-opacity', style.borderOpacity);
	}
	if (map.getLayer(rasterLayer)) {
		const raster = RASTER_STYLE[theme];
		map.setPaintProperty(rasterLayer, 'raster-brightness-max', raster.brightnessMax);
		map.setPaintProperty(rasterLayer, 'raster-saturation', raster.saturation);
		map.setPaintProperty(rasterLayer, 'raster-contrast', raster.contrast);
	}
}
