<script lang="ts" module>
	import type { Waypoint as KartenWegpunkt } from '$lib/api';

	/** Worauf rechts geklickt wurde, wenn nicht auf die leere Karte. */
	export type KartenMarker =
		| { art: 'start' }
		| { art: 'ziel' }
		| { art: 'wegpunkt'; wegpunkt: KartenWegpunkt }
		| { art: 'fahrzeug'; vehicleId: string };
	export type KartenKontext = { lat: number; lon: number; x: number; y: number; marker?: KartenMarker };
</script>

<script lang="ts">
	import { tileUrlTemplate } from '$lib/map/tiles';
	import { onMount, onDestroy, untrack } from 'svelte';
	import * as maplibregl from '$lib/map/maplibre';
	import 'maplibre-gl/dist/maplibre-gl.css';
	import { get } from 'svelte/store';
	import { mapMode } from '$lib/stores/map';
	import { themeStore } from '$lib/stores/theme';
	import { addRegionMask, applyMapTheme } from '$lib/map/region';
	import { wennStilBereit } from '$lib/map/stilBereit';
	import { konvoiAusschnitt } from '$lib/map/konvoiAusschnitt';
	import { wegpunktZeilen, type WegpunktZeile } from '$lib/route/wegpunktblase';
	import { blasenLinks } from '$lib/kontextmenue/menue';
	import type { Waypoint, VehiclePosition, ZusammengelegterHalt } from '$lib/api';
	import type { Geometry, Feature, FeatureCollection, MultiPolygon } from 'geojson';
	import { positionsZeile, type BlasenZeile } from '$lib/tracking/fahrzeugblase';
	import { ART_ICON } from '$lib/tracking/ueberfahrt';

	interface Props {
		startPoint?: { lat: number; lon: number } | null;
		endPoint?: { lat: number; lon: number } | null;
		waypoints?: Waypoint[];
		/** Je Wegpunkt-ID die Halte, die in ihm aufgehen (`vermerkeJeWegpunkt`) — nur die Planung kennt sie. */
		haltVermerke?: Map<string, ZusammengelegterHalt[]>;
		routeGeojson?: Geometry | null;
		/**
		 * Was von der Route gezeichnet wird, wenn es nicht die ganze ist (Live-Karten:
		 * nur der Rest, `$lib/tracking/restroute`). `undefined` = die ganze Route;
		 * `null` = nichts mehr. Eingepasst wird weiter auf `routeGeojson`, und eine
		 * neue Anzeige verschiebt die Karte nicht.
		 */
		routeAnzeige?: Geometry | null;
		livePositions?: Map<string, VehiclePosition>;
		closuresGeojson?: FeatureCollection | null;
		/** Live-Verkehrslage (HERE/TomTom): LineStrings mit jamFactor 0–10. */
		flowGeojson?: FeatureCollection | null;
		/**
		 * Gefahrene Strecke (`$lib/fahrt/ebene`): je Fahrzeug eine Linie mit
		 * `properties.farbe`, gestrichelt über der geplanten Route.
		 */
		fahrtGeojson?: FeatureCollection | null;
		/**
		 * Plan zur Fahrt (`planFeatureCollection`): die Fassungen der Route, die
		 * während der Fahrt galten — grau gepunktet, neben der Live-Route.
		 */
		fahrtPlanGeojson?: FeatureCollection | null;
		/** Strecken der übrigen Gruppen eines geteilten Konvois, je mit `properties.farbe`; nur zum Ansehen. */
		gruppenGeojson?: FeatureCollection | null;
		onMapClick?: (lat: number, lon: number) => void;
		onMapMove?: (lat: number, lon: number) => void;
		/** When true, every map click fires onMapClick regardless of mapMode */
		clickEnabled?: boolean;
		/** Vehicle to zoom to once on selection (e.g. the user's own vehicle) */
		focusVehicleId?: string | null;
		/** Vehicle to continuously keep centered ("follow" lock). null = no follow. */
		followVehicleId?: string | null;
		/** Called when the follow lock is released by a manual map pan. */
		onFollowEnd?: () => void;
		/** Optional vehicle id → display name map for live marker labels */
		vehicleNames?: Map<string, string>;
		/** Optional vehicle id → marker color (status color). Defaults to red. */
		vehicleColors?: Map<string, string>;
		/** Heading-up: rotate the map so the followed vehicle's heading points up. */
		headingUp?: boolean;
		/** Optional vehicle id → Zeilen für die Blase (Status, Stärke, …), siehe `fahrzeugblase.ts`. */
		vehicleInfo?: Map<string, BlasenZeile[]>;
		/**
		 * Rechtsklick (bzw. langes Drücken) auf Karte oder Marker. Ohne Angabe
		 * bleibt es beim Verhalten des Browsers.
		 */
		onKontextmenue?: (ort: KartenKontext) => void;
		/** Umriss für die Maske statt der Region (Planung: Kartengebiet der Organisation). */
		umrissLaden?: () => Promise<Feature<MultiPolygon>>;
		/**
		 * Route mit der Maus greifen und auf eine andere Straße ziehen, wie bei
		 * Google Maps: *griff* ist die Stelle auf der Linie, *ziel* die, an der
		 * losgelassen wurde. Die Vorschau bleibt stehen, bis das Versprechen
		 * erfüllt ist. Ohne Angabe ist die Linie nicht greifbar.
		 */
		onRouteZiehen?: (griff: { lat: number; lon: number }, ziel: { lat: number; lon: number }) => Promise<void> | void;
		/**
		 * Start, Ziel und Wegpunkte mit Maus oder Finger verschieben. Nur mit
		 * Angabe sind die Marker greifbar. Gibt das Versprechen `false`, springt
		 * der Marker an seine alte Stelle zurück (Server lehnte ab).
		 */
		onPunktZiehen?: (marker: Exclude<KartenMarker, { art: 'fahrzeug' }>, lat: number, lon: number) => Promise<boolean>;
		/** Die Nachbarn des Griffs auf der Strecke — die Enden des Gummibands in der Vorschau. */
		routeZiehenNachbarn?: (griff: { lat: number; lon: number }) => { vor: { lat: number; lon: number } | null; nach: { lat: number; lon: number } | null };
	}

	let {
		startPoint = null,
		endPoint = null,
		waypoints = [],
		haltVermerke,
		routeGeojson = null,
		routeAnzeige = undefined,
		livePositions = new Map(),
		closuresGeojson = null,
		flowGeojson = null,
		fahrtGeojson = null,
		fahrtPlanGeojson = null,
		gruppenGeojson = null,
		onMapClick,
		onMapMove,
		clickEnabled = false,
		focusVehicleId = null,
		followVehicleId = null,
		onFollowEnd,
		vehicleNames = new Map(),
		vehicleColors = new Map(),
		headingUp = false,
		vehicleInfo = new Map(),
		onKontextmenue,
		onRouteZiehen,
		routeZiehenNachbarn,
		onPunktZiehen,
		umrissLaden,
	}: Props = $props();

	const DEFAULT_MARKER_COLOR = '#e74c3c';

	/** Zoom level the map locks to when following a vehicle. */
	const FOLLOW_ZOOM = 15;

	let mapContainer: HTMLDivElement;
	let map: maplibregl.Map;
	let ready = $state(false);
	let startMarker: maplibregl.Marker | null = null;
	let endMarker: maplibregl.Marker | null = null;
	let waypointMarkers: maplibregl.Marker[] = [];

	/** A live vehicle marker plus the bits we need to update it in place. */
	interface LiveMarker {
		marker: maplibregl.Marker;
		arrow: HTMLDivElement | null;
		svg: SVGPolygonElement | null;
		hasHeading: boolean;
		heading: number;
		label: string | undefined;
		color: string;
		geschaetzt: VehiclePosition['geschaetzt'];
		/** Inhalt der Blase — bleibt dasselbe Element und wird bei jeder Änderung neu gefüllt. */
		popup: HTMLDivElement;
	}
	let trackingMarkers = new Map<string, LiveMarker>();

	/**
	 * Rotate an arrow marker so it points along the vehicle's true heading,
	 * compensating for the current map bearing — i.e. the arrow always shows the
	 * real driving direction even when the map itself is rotated. The label flag
	 * stays screen-upright because only the inner arrow element is rotated.
	 */
	function applyArrowRotation(lm: LiveMarker) {
		if (!lm.arrow || !lm.hasHeading) return;
		const bearing = map ? map.getBearing() : 0;
		lm.arrow.style.transform = `rotate(${lm.heading - bearing}deg)`;
	}

	onMount(() => {
		map = new maplibregl.Map({
			container: mapContainer,
			style: {
				version: 8,
				sources: {
					osm: {
						type: 'raster',
						tiles: [tileUrlTemplate()],
						tileSize: 256,
						attribution: '© OpenStreetMap contributors',
					},
				},
				layers: [
					{ id: 'osm', type: 'raster', source: 'osm' },
				],
			},
			center: [11.5, 50.7],
			zoom: 5.7,
			attributionControl: false,
		});

		map.addControl(new maplibregl.NavigationControl());
		// Attribution to the left so the bottom-right stays free for map control buttons.
		map.addControl(new maplibregl.AttributionControl({ compact: true }), 'bottom-left');

		map.on('click', (e) => {
			const mode = get(mapMode);
			if (onMapClick && (clickEnabled || mode !== 'idle')) {
				onMapClick(e.lngLat.lat, e.lngLat.lng);
			}
		});

		// MapLibre liefert `contextmenu` auch für langes Drücken (iOS kennt es
		// nativ nicht) und unterdrückt es nach dem Drehen mit rechts gedrückter
		// Maustaste — deshalb sein Ereignis und nicht das des Browsers.
		map.on('contextmenu', (e) => {
			if (!onKontextmenue) return;
			e.preventDefault();
			e.originalEvent.preventDefault();
			const r = mapContainer.getBoundingClientRect();
			const x = e.originalEvent.clientX || r.left + e.point.x;
			const y = e.originalEvent.clientY || r.top + e.point.y;
			onKontextmenue({ lat: e.lngLat.lat, lon: e.lngLat.lng, x, y });
		});

		// Cursor: crosshair in placing mode, default otherwise
		mapMode.subscribe((mode) => {
			if (map) map.getCanvas().style.cursor = mode !== 'idle' ? 'crosshair' : '';
		});

		map.on('moveend', () => {
			const c = map.getCenter();
			onMapMove?.(c.lat, c.lng);
		});

		// Keep arrow markers pointing along the true heading while the map rotates.
		map.on('rotate', () => trackingMarkers.forEach(applyArrowRotation));

		// A manual pan releases the follow lock. `dragstart` only fires for real
		// user gestures (originalEvent set); our own easeTo/flyTo do not trigger it,
		// and wheel/pinch zoom keeps the lock active.
		map.on('dragstart', (e) => {
			if (e.originalEvent && followVehicleId) onFollowEnd?.();
		});

		wennStilBereit(map, () => {
			// Regionsfokus: alles außerhalb der aktiv geladenen Kartenregion wird
			// abgedunkelt, weil die Routenberechnung nur dort möglich ist. Der
			// Umriss kommt vom Backend und folgt damit einem Regionswechsel im
			// Admin-Panel (siehe $lib/map/region). Zuerst hinzugefügt, damit
			// Route, Sperrungen und Marker darüber liegen.
			addRegionMask(map, get(themeStore), umrissLaden);
			applyMapTheme(map, get(themeStore));

			// Live-Verkehrslage (Flow) — zuunterst, damit Route und Sperrungen
			// darüber sichtbar bleiben. Ampelfarbe nach jamFactor (0 = frei,
			// 10 = Stillstand); nur befüllt, wenn ein Anbieter-Key gesetzt ist.
			map.addSource('flow', { type: 'geojson', data: empty() });
			map.addLayer({
				id: 'flow-line',
				type: 'line',
				source: 'flow',
				layout: { 'line-join': 'round', 'line-cap': 'round' },
				paint: {
					'line-color': [
						'interpolate', ['linear'], ['to-number', ['get', 'jamFactor'], 0],
						0, '#2ecc71', 3, '#f1c40f', 6, '#e67e22', 10, '#c0392b',
					],
					'line-width': 6,
					'line-opacity': 0.7,
				},
			});

			// Strecken der anderen Gruppen, unter der eigenen.
			map.addSource('gruppen', { type: 'geojson', data: empty() });
			map.addLayer({
				id: 'gruppen-line',
				type: 'line',
				source: 'gruppen',
				layout: { 'line-join': 'round', 'line-cap': 'round' },
				paint: { 'line-color': ['get', 'farbe'], 'line-width': 4, 'line-opacity': 0.85 },
			});

			// Route layer
			map.addSource('route', { type: 'geojson', data: empty() });
			map.addLayer({
				id: 'route-line',
				type: 'line',
				source: 'route',
				layout: { 'line-join': 'round', 'line-cap': 'round' },
				paint: { 'line-color': '#e74c3c', 'line-width': 4 },
			});
			// Unsichtbar und breiter als die Linie: die Fläche, an der man sie greift.
			map.addLayer({
				id: 'route-griff',
				type: 'line',
				source: 'route',
				layout: { 'line-join': 'round', 'line-cap': 'round' },
				paint: { 'line-color': '#000', 'line-width': 18, 'line-opacity': 0 },
			});
			// Vorschau beim Ziehen: Gummiband zu den Nachbarn und der Punkt unter dem Zeiger.
			map.addSource('route-ziehen', { type: 'geojson', data: empty() });
			map.addLayer({
				id: 'route-ziehen-linie',
				type: 'line',
				source: 'route-ziehen',
				filter: ['==', '$type', 'LineString'],
				paint: { 'line-color': '#e74c3c', 'line-width': 3, 'line-dasharray': [2, 1.5], 'line-opacity': 0.85 },
			});
			map.addLayer({
				id: 'route-ziehen-punkt',
				type: 'circle',
				source: 'route-ziehen',
				filter: ['==', '$type', 'Point'],
				paint: { 'circle-radius': 6, 'circle-color': '#fff', 'circle-stroke-color': '#e74c3c', 'circle-stroke-width': 2.5 },
			});
			routeZiehenVerdrahten();

			// Gefahrene Strecke — über der geplanten Route, schmaler und gestrichelt,
			// damit beide Linien nebeneinander lesbar bleiben.
			// Plan zur Fahrt: dünn, grau, gepunktet — keine Fahrzeugfarbe und nicht das
			// Blau der Live-Route. Unter den gefahrenen Linien.
			map.addSource('fahrt-plan', { type: 'geojson', data: empty() });
			map.addLayer({
				id: 'fahrt-plan-line',
				type: 'line',
				source: 'fahrt-plan',
				layout: { 'line-join': 'round', 'line-cap': 'round' },
				paint: { 'line-color': '#475569', 'line-width': 2.5, 'line-dasharray': [0.1, 2], 'line-opacity': 0.9 },
			});
			map.addSource('fahrt', { type: 'geojson', data: empty() });
			map.addLayer({
				id: 'fahrt-line',
				type: 'line',
				source: 'fahrt',
				layout: { 'line-join': 'round', 'line-cap': 'round' },
				paint: { 'line-color': ['get', 'farbe'], 'line-width': 3, 'line-dasharray': [2, 1.5] },
			});

			// Sperrungen layer — Farbe nach Schweregrad: rot = Voll-/Sperrung,
			// gelb = Verkehrswarnung (Unfall/Hindernis), orange = Baustelle.
			// Speist sich aus mehreren Quellen (Overpass + Autobahn-API); die
			// `service`/`isBlocked`-Properties liefern beide Quellen mit.
			map.addSource('closures', { type: 'geojson', data: empty() });
			map.addLayer({
				id: 'closures-line',
				type: 'line',
				source: 'closures',
				paint: {
					'line-color': [
						'case',
						['any', ['==', ['get', 'isBlocked'], 'true'], ['==', ['get', 'service'], 'closure']], '#e74c3c',
						['==', ['get', 'service'], 'warning'], '#f1c40f',
						'#f39c12',
					],
					'line-width': 3,
					'line-dasharray': [4, 2],
				},
			});
			map.addLayer({
				id: 'closures-circle',
				type: 'circle',
				source: 'closures',
				filter: ['==', '$type', 'Point'],
				paint: {
					'circle-color': [
						'case',
						['any', ['==', ['get', 'isBlocked'], 'true'], ['==', ['get', 'service'], 'closure']], '#e74c3c',
						['==', ['get', 'service'], 'warning'], '#f1c40f',
						'#f39c12',
					],
					'circle-radius': 6,
					'circle-stroke-color': '#fff',
					'circle-stroke-width': 1.5,
				},
			});

			ready = true;
		});
	});

	onDestroy(() => {
		ziehenAbbrechen();
		map?.remove();
	});

	// ── Route ziehen ────────────────────────────────────────────────────
	// Nur mit der Maus: am Telefon ist dieselbe Geste das Verschieben der
	// Karte. Dort bleibt „Wegpunkt hier anlegen" im Kontextmenü (langes Drücken).

	type Ort = { lat: number; lon: number };
	let ziehen: { griff: Ort; x: number; y: number; vor: Ort | null; nach: Ort | null; bewegt: boolean } | null = null;
	/** Zwischen Loslassen und erfülltem `onRouteZiehen` — kein zweiter Griff. */
	let ziehenLaeuft = false;

	/**
	 * Ereignisse von Markern laufen bis zur Karte durch; liegt ein Wegpunkt auf
	 * der Linie, griffe man sonst mit dem Marker zugleich die Route und legte
	 * beim Verschieben einen zweiten Punkt an.
	 */
	function aufMarker(e: { originalEvent: Event }): boolean {
		const t = e.originalEvent.target;
		return t instanceof Element && !!t.closest('.maplibregl-marker');
	}

	function routeGreifbar(): boolean {
		return !!onRouteZiehen && !ziehenLaeuft && get(mapMode) === 'idle';
	}

	function zeigeZiehen(zeiger: Ort | null) {
		const src = map?.getSource('route-ziehen') as maplibregl.GeoJSONSource | undefined;
		if (!src) return;
		const features: Feature[] = [];
		if (zeiger) {
			const pt = (o: Ort) => [o.lon, o.lat];
			if (ziehen?.bewegt) {
				const band = [ziehen.vor, zeiger, ziehen.nach].filter((o): o is Ort => !!o).map(pt);
				if (band.length < 2) band.unshift(pt(ziehen.griff));
				features.push({ type: 'Feature', geometry: { type: 'LineString', coordinates: band }, properties: {} });
			}
			features.push({ type: 'Feature', geometry: { type: 'Point', coordinates: pt(zeiger) }, properties: {} });
		}
		src.setData({ type: 'FeatureCollection', features });
	}

	function ortUnterZeiger(e: MouseEvent): Ort {
		const r = map.getCanvas().getBoundingClientRect();
		const ll = map.unproject([e.clientX - r.left, e.clientY - r.top]);
		return { lat: ll.lat, lon: ll.lng };
	}

	function ziehenBewegen(e: MouseEvent) {
		if (!ziehen) return;
		if (!ziehen.bewegt && Math.hypot(e.clientX - ziehen.x, e.clientY - ziehen.y) < 5) return;
		ziehen.bewegt = true;
		zeigeZiehen(ortUnterZeiger(e));
	}

	async function ziehenEnde(e: MouseEvent) {
		const z = ziehen;
		ziehen = null;
		ziehenLoesen();
		if (!z?.bewegt || !onRouteZiehen) { ziehenAbbrechen(); return; }
		ziehenLaeuft = true;
		try {
			await onRouteZiehen(z.griff, ortUnterZeiger(e));
		} finally {
			ziehenLaeuft = false;
			zeigeZiehen(null);
		}
	}

	function ziehenTaste(e: KeyboardEvent) {
		if (e.key === 'Escape') ziehenAbbrechen();
	}

	function ziehenLoesen() {
		window.removeEventListener('mousemove', ziehenBewegen);
		window.removeEventListener('mouseup', ziehenEnde);
		window.removeEventListener('keydown', ziehenTaste);
		if (map) map.getCanvas().style.cursor = '';
	}

	function ziehenAbbrechen() {
		ziehenLoesen();
		ziehen = null;
		zeigeZiehen(null);
	}

	function routeZiehenVerdrahten() {
		// Über der Linie: Hand und ein Punkt, an dem man anfasst.
		map.on('mousemove', 'route-griff', (e) => {
			if (ziehen || !routeGreifbar()) return;
			if (aufMarker(e)) { zeigeZiehen(null); return; }
			map.getCanvas().style.cursor = 'grab';
			zeigeZiehen({ lat: e.lngLat.lat, lon: e.lngLat.lng });
		});
		map.on('mouseleave', 'route-griff', () => {
			if (ziehen || ziehenLaeuft) return;
			map.getCanvas().style.cursor = get(mapMode) !== 'idle' ? 'crosshair' : '';
			zeigeZiehen(null);
		});
		map.on('mousedown', 'route-griff', (e) => {
			if (!routeGreifbar() || e.originalEvent.button !== 0 || aufMarker(e)) return;
			// Hält MapLibre davon ab, mit derselben Bewegung die Karte zu verschieben.
			e.preventDefault();
			const griff = { lat: e.lngLat.lat, lon: e.lngLat.lng };
			const nachbarn = routeZiehenNachbarn?.(griff) ?? { vor: null, nach: null };
			ziehen = { griff, x: e.originalEvent.clientX, y: e.originalEvent.clientY, ...nachbarn, bewegt: false };
			map.getCanvas().style.cursor = 'grabbing';
			// Am Fenster, nicht an der Karte: losgelassen wird auch mal daneben.
			window.addEventListener('mousemove', ziehenBewegen);
			window.addEventListener('mouseup', ziehenEnde);
			window.addEventListener('keydown', ziehenTaste);
		});
	}

	function empty(): FeatureCollection {
		return { type: 'FeatureCollection', features: [] };
	}

	// A small "flag" that floats above the marker, connected to it by a short stem.
	// It is absolutely positioned, so it does NOT shift the marker's anchor — the
	// dot stays exactly on its coordinate (MapLibre gives the marker element
	// position:absolute, which is the positioning context for this child).
	function labelEl(text: string): HTMLDivElement {
		const wrap = document.createElement('div');
		wrap.style.cssText =
			'position:absolute;left:50%;bottom:100%;transform:translateX(-50%);' +
			'display:flex;flex-direction:column;align-items:center;pointer-events:none';
		const bubble = document.createElement('span');
		bubble.textContent = text;
		bubble.style.cssText =
			'background:rgba(15,27,36,.85);color:#fff;padding:1px 6px;border-radius:4px;' +
			'font:600 11px/1.4 system-ui,sans-serif;white-space:nowrap;box-shadow:0 1px 3px rgba(0,0,0,.4)';
		const stem = document.createElement('div');
		stem.style.cssText = 'width:2px;height:7px;background:rgba(15,27,36,.85)';
		wrap.appendChild(bubble);
		wrap.appendChild(stem);
		return wrap;
	}

	/**
	 * Blase, die beim Öffnen das ✕ fokussiert. MapLibre nähme den ersten Link,
	 * und „Apple Karten" sähe aus wie vorausgewählt — ein Enter schickte weg.
	 */
	function blasenPopup(offset: number, inhalt: HTMLElement): maplibregl.Popup {
		const popup = new maplibregl.Popup({ offset, maxWidth: '280px', focusAfterOpen: false }).setDOMContent(inhalt);
		popup.on('open', () => popup.getElement()?.querySelector<HTMLElement>('.maplibregl-popup-close-button')?.focus());
		return popup;
	}

	/**
	 * Knöpfe „Apple Karten" / „Google Maps" unten in einer Blase. Rechtsklick und
	 * langes Drücken können dasselbe, aber am Telefon findet das niemand. Echte
	 * Links, kein `window.open`: Die Begleit-App reicht sie ans System weiter.
	 * Steht die Zeile schon da, ändern sich nur die Adressen — ein neuer Knoten
	 * je Position nähme einem Tippen das Ziel weg.
	 */
	function setzeKartenKnoepfe(node: HTMLElement, lat: number, lon: number) {
		const links = blasenLinks(lat, lon);
		let zeile = node.querySelector<HTMLDivElement>('.karten-apps');
		if (!zeile) {
			zeile = document.createElement('div');
			zeile.className = 'karten-apps';
			for (const l of links) {
				const a = document.createElement('a');
				a.textContent = l.label;
				a.target = '_blank';
				a.rel = 'noopener noreferrer';
				zeile.appendChild(a);
			}
			node.appendChild(zeile);
		}
		zeile.querySelectorAll('a').forEach((a, i) => { a.href = links[i].url; });
	}

	/**
	 * Blase eines Wegpunkts, Zeilen aus `$lib/route/wegpunktblase.ts`. Gebaut per
	 * DOM (textContent) statt setHTML, damit Namen und Bemerkungen nie Markup
	 * einschleusen — Share- und Fahrer-Link sind öffentlich.
	 */
	function wegpunktBlase(title: string, zeilen: WegpunktZeile[], lat: number, lon: number): HTMLDivElement {
		const node = document.createElement('div');
		node.className = 'wp-blase';
		const strong = document.createElement('strong');
		strong.textContent = title;
		node.appendChild(strong);
		for (const z of zeilen) {
			const div = document.createElement('div');
			div.textContent = z.text;
			if (z.leise) div.className = 'leise';
			if (z.hinweis) div.className = 'hinweis';
			node.appendChild(div);
		}
		setzeKartenKnoepfe(node, lat, lon);
		return node;
	}

	/**
	 * Blase eines Live-Fahrzeugs. Neu gefüllt bei jeder Position und jeder
	 * Änderung der Angaben — vorher entstand sie einmal mit der Marke, und das
	 * Tempo darin blieb stehen, während das Fahrzeug weiterfuhr.
	 */
	function fuelleFahrzeugBlase(node: HTMLDivElement, title: string, pos: VehiclePosition, zeilen: BlasenZeile[]) {
		node.className = 'fz-blase';
		// Alles außer den Knöpfen neu — die bleiben stehen (`setzeKartenKnoepfe`).
		const knoepfe = node.querySelector('.karten-apps');
		for (const kind of [...node.children]) if (kind !== knoepfe) kind.remove();
		const strong = document.createElement('strong');
		strong.textContent = title;
		node.insertBefore(strong, knoepfe);
		for (const z of [{ text: positionsZeile(pos) }, ...zeilen] as BlasenZeile[]) {
			const div = document.createElement('div');
			div.textContent = z.text;
			if (z.warnung) div.className = 'warnung';
			node.insertBefore(div, knoepfe);
		}
		setzeKartenKnoepfe(node, pos.lat, pos.lon);
	}

	/**
	 * Rechtsklick auf einen Marker: eigenes Menü statt dem der Karte. Das
	 * Ereignis endet hier, sonst öffnete MapLibre danach das Kartenmenü.
	 */
	function markerKontext(m: maplibregl.Marker, ziel: () => KartenMarker): maplibregl.Marker {
		m.getElement().addEventListener('contextmenu', (e) => {
			if (!onKontextmenue || e.shiftKey) return;
			e.preventDefault();
			e.stopPropagation();
			const p = m.getLngLat();
			onKontextmenue({ lat: p.lat, lon: p.lng, x: e.clientX, y: e.clientY, marker: ziel() });
		});
		return m;
	}

	/**
	 * Marker greifbar machen (`onPunktZiehen`). Gelesen wird der Callback beim
	 * Loslassen, nicht beim Anlegen; ob gezogen werden darf, steht in `ziehbar`.
	 */
	function markerZiehen(
		m: maplibregl.Marker,
		ziel: () => Exclude<KartenMarker, { art: 'fahrzeug' }>,
		ziehbar: boolean,
	): maplibregl.Marker {
		if (!ziehbar) return m;
		m.setDraggable(true);
		m.getElement().style.cursor = 'grab';
		// Die Lage vor dem Griff, beim Drücken gemerkt. Nicht aus `dragstart`:
		// das kommt erst nach der ersten Bewegung, der Marker stünde beim
		// Zurückspringen schon daneben.
		let vorher = m.getLngLat();
		m.getElement().addEventListener('pointerdown', () => { vorher = m.getLngLat(); });
		m.on('dragend', async () => {
			const p = m.getLngLat();
			const alt = vorher;
			try {
				if (onPunktZiehen && (await onPunktZiehen(ziel(), p.lat, p.lng))) return;
			} catch { /* wie abgelehnt */ }
			m.setLngLat(alt);
		});
		return m;
	}

	function makeMarker(color: string, size = 20, label?: string): maplibregl.Marker {
		const el = document.createElement('div');
		el.style.cssText = `width:${size}px;height:${size}px;border-radius:50%;background:${color};border:3px solid white;box-shadow:0 2px 6px rgba(0,0,0,.4);cursor:pointer`;
		if (label) el.appendChild(labelEl(label));
		return new maplibregl.Marker({ element: el });
	}

	/**
	 * Build a live vehicle marker: a rotatable arrow when a heading is known,
	 * otherwise a dot, plus an optional label flag. The inner arrow element is
	 * returned so the rotation can be updated in place on later positions; the
	 * marker is only rebuilt when its kind (arrow vs dot) or label changes.
	 */
	function makeLiveMarker(pos: VehiclePosition, label?: string, color = DEFAULT_MARKER_COLOR): LiveMarker {
		const hasHeading = pos.heading != null;
		const heading = pos.heading ?? 0;
		let arrow: HTMLDivElement | null = null;
		let svg: SVGPolygonElement | null = null;
		let el: HTMLDivElement;
		if (hasHeading) {
			el = document.createElement('div');
			el.style.cssText = 'cursor:pointer';
			arrow = document.createElement('div');
			arrow.style.cssText = `width:38px;height:38px;filter:drop-shadow(0 2px 4px rgba(0,0,0,.55));`;
			arrow.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 38 38" width="38" height="38"><polygon points="19,4 31,32 19,25 7,32" fill="${color}" stroke="white" stroke-width="2.5" stroke-linejoin="round"/></svg>`;
			svg = arrow.querySelector('polygon');
			el.appendChild(arrow);
		} else {
			el = document.createElement('div');
			el.style.cssText = `width:18px;height:18px;border-radius:50%;background:${color};border:3px solid white;box-shadow:0 2px 6px rgba(0,0,0,.4);cursor:pointer`;
		}
		if (label) el.appendChild(labelEl(pos.geschaetzt ? `${ART_ICON[pos.geschaetzt]} ${label} · geschätzt` : label));
		if (pos.geschaetzt) {
			// Blasser und gestrichelt: Das ist keine Meldung.
			el.classList.add('geschaetzt');
			el.style.opacity = '.7';
			el.style.borderStyle = 'dashed';
		}
		const popup = document.createElement('div');
		const lm: LiveMarker = { marker: new maplibregl.Marker({ element: el }), arrow, svg, hasHeading, heading, label, color, geschaetzt: pos.geschaetzt, popup };
		applyArrowRotation(lm);
		return lm;
	}

	function flyToPosition(pos: VehiclePosition) {
		map.flyTo({ center: [pos.lon, pos.lat], zoom: 15, duration: 800 });
	}

	/** Einen Ort heranholen (Kontextmenü „Auf Karte zeigen"). */
	export function zeigeOrt(lat: number, lon: number, zoom = 15) {
		map?.flyTo({ center: [lon, lat], zoom: Math.max(zoom, map.getZoom()), duration: 800 });
	}

	/**
	 * Eine Stelle an der Route heranholen und markieren (enge Durchfahrt,
	 * Gewichtsgrenze). Ohne Markierung sähe man bei Zoom 16 nur Straße — welche
	 * der Unterführungen gemeint ist, sagte die Karte nicht. Die Markierung
	 * bleibt bis zur nächsten Stelle; ein Klick auf sie nimmt sie weg.
	 *
	 * Gilt die Beschränkung über einen Abschnitt (`linie`, siehe
	 * `$lib/route/abschnitt.ts`), liegt der Ring an dessen Anfang und die
	 * Teilstrecke ist hervorgehoben; die Karte zeigt den ganzen Abschnitt.
	 * Sonst stand der Ring allein am Anfang, und der war einmal eine Brücke.
	 */
	let stellenMarker: maplibregl.Marker | null = null;
	function stelleEntfernen() {
		stellenMarker?.remove();
		stellenMarker = null;
		(map?.getSource('stelle-abschnitt') as maplibregl.GeoJSONSource | undefined)?.setData(empty());
	}
	export function zeigeStelle(lat: number, lon: number, linie?: number[][]) {
		if (!map) return;
		stelleEntfernen();
		const el = document.createElement('div');
		el.className = 'stellen-marker';
		el.title = 'Markierung entfernen';
		el.addEventListener('click', stelleEntfernen);
		stellenMarker = new maplibregl.Marker({ element: el }).setLngLat([lon, lat]).addTo(map);
		if (!linie || linie.length < 2) {
			map.flyTo({ center: [lon, lat], zoom: Math.max(16, map.getZoom()), duration: 800 });
			return;
		}
		const daten: Feature = { type: 'Feature', geometry: { type: 'LineString', coordinates: linie }, properties: {} };
		const quelle = map.getSource('stelle-abschnitt') as maplibregl.GeoJSONSource | undefined;
		if (quelle) quelle.setData(daten);
		else {
			map.addSource('stelle-abschnitt', { type: 'geojson', data: daten });
			map.addLayer({
				id: 'stelle-abschnitt-linie',
				type: 'line',
				source: 'stelle-abschnitt',
				layout: { 'line-join': 'round', 'line-cap': 'round' },
				paint: { 'line-color': '#ffd23f', 'line-width': 9, 'line-opacity': 0.85 },
			}, map.getLayer('route-line') ? 'route-line' : undefined);
		}
		const lons = linie.map((c) => c[0]);
		const lats = linie.map((c) => c[1]);
		map.fitBounds(
			[[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]],
			{ padding: 80, maxZoom: 16, duration: 800 },
		);
	}

	/** Ein Fahrzeug mit Position heranholen; `false`, wenn es keine gibt. */
	export function zeigeFahrzeug(vehicleId: string): boolean {
		const pos = livePositions.get(vehicleId);
		if (!pos || !map) return false;
		flyToPosition(pos);
		return true;
	}

	/** Die Karte gerade drehen — für das Kontextmenü, wenn sie gedreht ist. */
	export function istGedreht(): boolean {
		return !!map && (map.getBearing() !== 0 || map.getPitch() !== 0);
	}

	function fitRoute(duration = 800, bearing?: number) {
		if (!map || !routeGeojson) return;
		const coords: number[][] =
			routeGeojson.type === 'LineString' ? routeGeojson.coordinates as number[][]
			: routeGeojson.type === 'MultiLineString' ? (routeGeojson.coordinates as number[][][]).flat()
			: [];
		if (coords.length < 2) return;
		const lons = coords.map(c => c[0]);
		const lats = coords.map(c => c[1]);
		map.fitBounds(
			[[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]],
			{ padding: 60, duration, ...(bearing != null && { bearing, pitch: 0 }) }
		);
	}

	/**
	 * Fit the whole route into view again (used by the "Route" button), north-up.
	 * Wie bei showConvoy() löst der Aufrufer einen Folgen-Modus vorher.
	 */
	export function showRoute() {
		fitRoute(800, 0);
	}

	/**
	 * Zoom so that every vehicle of the convoy is in view (the "Konvoi" button).
	 * Nordet dabei ein; einen Folgen-Modus muss der Aufrufer vorher lösen, sonst
	 * zieht die nächste Position die Karte wieder auf das eigene Fahrzeug.
	 */
	export function showConvoy() {
		const ausschnitt = konvoiAusschnitt(livePositions.values());
		if (!map || !ausschnitt) return;
		map.fitBounds(ausschnitt, { padding: 80, maxZoom: FOLLOW_ZOOM, bearing: 0, pitch: 0, duration: 800 });
	}

	/** Wie `zeigeFahrzeug`, dazu die Blase öffnen (z. B. aus dem Abriss-Banner). */
	export function showVehicle(vehicleId: string) {
		if (!zeigeFahrzeug(vehicleId)) return;
		const marker = trackingMarkers.get(vehicleId)?.marker;
		if (marker && !marker.getPopup()?.isOpen()) marker.togglePopup();
	}

	/** Reset the map orientation to north-up (and level). */
	export function resetNorth() {
		map?.easeTo({ bearing: 0, pitch: 0, duration: 400 });
	}

	// Start marker
	$effect(() => {
		if (!map) return;
		startMarker?.remove();
		startMarker = null;
		const ziehbar = !!onPunktZiehen;
		if (startPoint) {
			startMarker = markerZiehen(markerKontext(makeMarker('#27ae60', 20, 'Start'), () => ({ art: 'start' })), () => ({ art: 'start' }), ziehbar)
				.setLngLat([startPoint.lon, startPoint.lat]).addTo(map);
		}
	});

	// End marker
	$effect(() => {
		if (!map) return;
		endMarker?.remove();
		endMarker = null;
		const ziehbar = !!onPunktZiehen;
		if (endPoint) {
			endMarker = markerZiehen(markerKontext(makeMarker('#e74c3c', 20, 'Ziel'), () => ({ art: 'ziel' })), () => ({ art: 'ziel' }), ziehbar)
				.setLngLat([endPoint.lon, endPoint.lat]).addTo(map);
		}
	});

	// Waypoint markers
	$effect(() => {
		if (!map) return;
		waypointMarkers.forEach((m) => m.remove());
		const typeColors: Record<string, string> = {
			waypoint: '#3498db', stop: '#9b59b6',
			checkpoint: '#1abc9c', technical_stop: '#e67e22',
		};
		const reihenfolge = [...waypoints].sort((a, b) => a.order_index - b.order_index);
		const ziehbar = !!onPunktZiehen;
		waypointMarkers = waypoints
			.filter((w) => w.lat && w.lon)
			.map((w) => {
				const color = typeColors[w.type] ?? '#3498db';
				const nr = reihenfolge.indexOf(w) + 1;
				const ziel = () => ({ art: 'wegpunkt' as const, wegpunkt: w });
				return markerZiehen(markerKontext(makeMarker(color, 16, w.name), ziel), ziel, ziehbar)
					.setLngLat([w.lon!, w.lat!])
					.setPopup(
						blasenPopup(12, wegpunktBlase(w.name, wegpunktZeilen(w, nr, reihenfolge.length, haltVermerke?.get(w.id)), w.lat!, w.lon!))
					)
					.addTo(map);
			});
	});

	// Route geojson — eingepasst wird nur, wenn sich die Route selbst ändert.
	$effect(() => {
		if (!ready) return;
		void routeGeojson;
		untrack(() => fitRoute());
	});
	$effect(() => {
		if (!ready) return;
		const src = map.getSource('route') as maplibregl.GeoJSONSource | undefined;
		if (!src) return;
		const linie = routeAnzeige === undefined ? routeGeojson : routeAnzeige;
		src.setData(linie ? { type: 'Feature', geometry: linie, properties: {} } : empty());
		// Was gezeichnet ist, am Container — für die Tests, wie bei der Fahrt.
		const c = linie?.type === 'LineString' ? (linie.coordinates as number[][]) : [];
		const lage = (p?: number[]) => (p ? `${p[0].toFixed(4)},${p[1].toFixed(4)}` : '');
		routeStand = { anfang: lage(c[0]), ende: lage(c[c.length - 1]) };
	});
	let routeStand = $state({ anfang: '', ende: '' });

	// Live tracking markers
	let following: string | null = null;
	$effect(() => {
		if (!map) return;
		const seen = new Set<string>();
		livePositions.forEach((pos, vehicleId) => {
			seen.add(vehicleId);
			const label = vehicleNames.get(vehicleId);
			const color = vehicleColors.get(vehicleId) ?? DEFAULT_MARKER_COLOR;
			const hasHeading = pos.heading != null;
			const existing = trackingMarkers.get(vehicleId);
			// Reuse the marker when its kind and label are unchanged — just move it,
			// recolor it and update the heading rotation. Rebuild when the kind flips
			// (a dot gains a heading) or the label arrives (the convoy names often load
			// after the first position on a fresh page load / reconnect).
			let lm = existing;
			if (lm && lm.hasHeading === hasHeading && lm.label === label && lm.geschaetzt === pos.geschaetzt) {
				lm.marker.setLngLat([pos.lon, pos.lat]);
				if (lm.color !== color) {
					lm.color = color;
					if (lm.svg) lm.svg.setAttribute('fill', color);
					else lm.marker.getElement().style.background = color;
				}
				if (hasHeading) {
					lm.heading = pos.heading ?? lm.heading;
					applyArrowRotation(lm);
				}
			} else {
				existing?.marker.remove();
				lm = makeLiveMarker(pos, label, color);
				markerKontext(lm.marker, () => ({ art: 'fahrzeug', vehicleId }));
				lm.marker
					.setLngLat([pos.lon, pos.lat])
					.setPopup(blasenPopup(14, lm.popup))
					.addTo(map);
				trackingMarkers.set(vehicleId, lm);
			}
		});
		// Remove stale markers
		trackingMarkers.forEach((lm, id) => {
			if (!seen.has(id)) { lm.marker.remove(); trackingMarkers.delete(id); }
		});

		// Follow lock: keep the followed vehicle centered as new positions arrive.
		// Locking on (following changed) zooms in once; afterwards we only re-center,
		// preserving whatever zoom the user has chosen meanwhile. In heading-up mode
		// the map bearing tracks the vehicle heading so the route ahead points up.
		if (followVehicleId) {
			const pos = livePositions.get(followVehicleId);
			if (pos) {
				const bearing = headingUp && pos.heading != null ? pos.heading : undefined;
				if (following !== followVehicleId) {
					following = followVehicleId;
					map.flyTo({ center: [pos.lon, pos.lat], zoom: FOLLOW_ZOOM, bearing, duration: 800 });
				} else {
					map.easeTo({ center: [pos.lon, pos.lat], bearing, duration: 600 });
				}
			}
		} else {
			following = null;
		}
	});

	// Blaseninhalt — eigener Effekt, damit eine geänderte Angabe (Tracker-Abfrage
	// jede Minute, Stärkemeldung) nicht auch das Nachführen der Karte auslöst.
	// Läuft nach dem Effekt oben, die Marken gibt es also schon.
	$effect(() => {
		livePositions.forEach((pos, vehicleId) => {
			const lm = trackingMarkers.get(vehicleId);
			if (!lm) return;
			const title = vehicleNames.get(vehicleId) ?? `${vehicleId.slice(0, 8)}…`;
			fuelleFahrzeugBlase(lm.popup, title, pos, vehicleInfo.get(vehicleId) ?? []);
		});
	});

	// Leaving heading-up mode snaps the map back to north so it isn't left tilted.
	let prevHeadingUp = false;
	$effect(() => {
		if (!map) return;
		if (prevHeadingUp && !headingUp) map.easeTo({ bearing: 0, duration: 400 });
		prevHeadingUp = headingUp;
	});

	// Zoom once to the focused vehicle as soon as a position is available for it.
	// The user can pan freely afterwards; re-focusing only happens via recenterOnVehicle().
	let focusedVehicle: string | null = null;
	$effect(() => {
		if (!map) return;
		if (!focusVehicleId) { focusedVehicle = null; return; }
		const pos = livePositions.get(focusVehicleId);
		if (pos && focusedVehicle !== focusVehicleId) {
			focusedVehicle = focusVehicleId;
			flyToPosition(pos);
		}
	});

	// Lage layers (dynamic sources)
	// Closures layer
	$effect(() => {
		if (!ready) return;
		const src = map.getSource('closures') as maplibregl.GeoJSONSource | undefined;
		if (!src) return;
		src.setData((closuresGeojson as FeatureCollection) ?? empty());
	});

	// Live-Verkehrslage layer
	$effect(() => {
		if (!ready) return;
		const src = map.getSource('flow') as maplibregl.GeoJSONSource | undefined;
		if (!src) return;
		src.setData((flowGeojson as FeatureCollection) ?? empty());
	});

	// Gefahrene Strecke. Was in der Quelle steht, steht auch am Container
	// (Linien, Stücke, Punkte) — das liest der E2E-Test, ohne an die Karte zu müssen.
	let fahrtStand = $state({ linien: 0, stuecke: 0, punkte: 0 });
	$effect(() => {
		if (!ready) return;
		const src = map.getSource('fahrt') as maplibregl.GeoJSONSource | undefined;
		if (!src) return;
		const fc = (fahrtGeojson as FeatureCollection) ?? empty();
		src.setData(fc);
		let stuecke = 0;
		let punkte = 0;
		for (const f of fc.features) {
			if (f.geometry.type !== 'MultiLineString') continue;
			stuecke += f.geometry.coordinates.length;
			for (const teil of f.geometry.coordinates) punkte += teil.length;
		}
		fahrtStand = { linien: fc.features.length, stuecke, punkte };
	});

	/** Zahl der Strecken am Container, für Tests wie bei `fahrtPlaene`. */
	let gruppenLinien = $state(0);
	$effect(() => {
		if (!ready) return;
		const fc = gruppenGeojson ?? empty();
		(map.getSource('gruppen') as maplibregl.GeoJSONSource | undefined)?.setData(fc);
		gruppenLinien = fc.features.length;
	});

	// Plan zur Fahrt; Zahl der Fassungen am Container wie bei den Linien.
	let fahrtPlaene = $state(0);
	$effect(() => {
		if (!ready) return;
		const src = map.getSource('fahrt-plan') as maplibregl.GeoJSONSource | undefined;
		if (!src) return;
		const fc = (fahrtPlanGeojson as FeatureCollection) ?? empty();
		src.setData(fc);
		fahrtPlaene = fc.features.length;
	});

	// Karte folgt dem Hell-/Dunkel-Design der App
	$effect(() => {
		const theme = $themeStore;
		if (!ready) return;
		applyMapTheme(map, theme);
	});
</script>

<div
	bind:this={mapContainer}
	class="map"
	data-fahrt-linien={fahrtStand.linien}
	data-fahrt-stuecke={fahrtStand.stuecke}
	data-fahrt-punkte={fahrtStand.punkte}
	data-fahrt-plaene={fahrtPlaene}
	data-gruppen-linien={gruppenLinien}
	data-route-anfang={routeStand.anfang}
	data-route-ende={routeStand.ende}
></div>

<style>
	.map { width: 100%; height: 100%; }
	/* Ring statt Punkt: die Straße darunter muss zu sehen bleiben. */
	.map :global(.stellen-marker) { width: 34px; height: 34px; border-radius: 50%; border: 3px solid #e23d28; box-shadow: 0 0 0 3px rgba(255,255,255,.85), 0 0 12px rgba(226,61,40,.7); cursor: pointer; animation: stelle-puls 1.4s ease-out 3; }
	@keyframes stelle-puls { 0% { transform: scale(1.8); opacity: .3; } 100% { transform: scale(1); opacity: 1; } }
	/* Die Blase hängt maplibre an den Kartencontainer, außerhalb dieser Komponente. */
	.map :global(.fz-blase) { font: 13px/1.45 system-ui, sans-serif; color: #1f2d3a; }
	.map :global(.fz-blase strong) { display: block; margin-bottom: .15rem; padding-right: 1rem; }
	.map :global(.fz-blase .warnung) { color: #8a5a00; font-weight: 600; }
	.map :global(.wp-blase) { font: 13px/1.45 system-ui, sans-serif; color: #1f2d3a; }
	.map :global(.wp-blase strong) { display: block; margin-bottom: .15rem; padding-right: 1rem; }
	.map :global(.wp-blase .leise) { color: #5f6977; font-size: 12px; }
	.map :global(.wp-blase .hinweis) { color: #1f6fa8; font-weight: 600; }
	.map :global(.karten-apps) { display: flex; flex-wrap: wrap; gap: .4rem; margin-top: .5rem; }
	/* 44 px hoch: getippt wird mit dem Daumen, auch im Fahrzeug. */
	.map :global(.karten-apps a) { flex: 1; display: flex; align-items: center; justify-content: center; min-height: 44px; box-sizing: border-box; padding: 0 .7rem; border: 1px solid #c3ccd5; border-radius: 8px; background: #f3f6f8; color: #1f2d3a; font-weight: 600; text-decoration: none; white-space: nowrap; }
</style>
