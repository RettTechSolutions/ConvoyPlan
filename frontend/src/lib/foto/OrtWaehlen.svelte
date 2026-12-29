<script lang="ts">
	/**
	 * Karte zum Wählen des Orts: Die Nadel steht fest in der Mitte, geschoben wird
	 * die Karte darunter. Was die Nadel zeigt, gilt; ein eigener Schritt zum
	 * Markieren entfällt.
	 *
	 * Zwei Aufrufer, beide sehen die echte Strecke bis jetzt, auch die der übrigen
	 * Konvois der Seite. Die Fahrerin (`laden`) sieht dazu, wo der Konvoi zur Uhrzeit
	 * des Fotos war; die Wahl der Presse (`strecke`) rastet auf der Strecke ein.
	 *
	 * MapLibre lädt erst hier, denn die meisten brauchen die Karte nie.
	 */
	import { onMount } from 'svelte';
	import { get } from 'svelte/store';
	import type { Map as Karte, Marker } from 'maplibre-gl';
	import { applyMapTheme } from '$lib/map/region';
	import { wennStilBereit } from '$lib/map/stilBereit';
	import { TILE_ATTRIBUTION, tileUrlTemplate } from '$lib/map/tiles';
	import { themeStore } from '$lib/stores/theme';
	import type { BeitragStrecke } from '$lib/api';
	import type { Gps } from './angaben';
	import type { FotoStrecke } from './api';

	let { start, fertig, strecke = null, laden, hinweisOrt = null, hierText = '' }: {
		/** Was gerade gilt. Dort beginnt die Karte. */
		start: Gps | null;
		strecke?: Pick<BeitragStrecke, 'weg' | 'stellen' | 'andere'> | null;
		laden?: (signal: AbortSignal) => Promise<FotoStrecke>;
		/** Der Ort aus dem Foto. Ohne ihn steht der Hinweis dort, wo der Konvoi war. */
		hinweisOrt?: { punkt: Gps; text: string } | null;
		hierText?: string;
		/** null: abgebrochen oder nichts geändert */
		fertig: (punkt: Gps | null) => void;
	} = $props();

	type Rahmen = [[number, number], [number, number]];

	const UEBERSICHT = { center: [10.4, 51.1] as [number, number], zoom: 4.6 };
	const NAH = 13;
	/** Weiter weg deckt die Nadel Kilometer ab, und der Server sucht nur zwei weit. */
	const FEIN = 9;
	/** Darüber hat das Telefon nur ungefähr Auskunft gegeben (Einstellung am iPhone). */
	const UNGENAU_M = 1000;
	const STRECKE_FRIST_MS = 20_000;

	let dialog: HTMLDialogElement;
	let flaeche: HTMLElement;
	let karte: Karte | null = null;
	let neueMarke: ((text: string, art: string) => Marker) | null = null;
	let rast: Marker | null = null;
	/** Wohin ein Tipp die Karte gerade schiebt: Das gilt, auch wenn sie noch unterwegs ist. */
	let ziel: { lat: number; lng: number } | null = null;
	/** Der Vorschlag unter der Nadel. Steht sie noch dort, ändert sich nichts. */
	// svelte-ignore state_referenced_locally
	let anker: Gps | null = strecke ? null : start;
	let angefasst = false;
	let zu = false;

	let bereit = $state(false);
	let fehler = $state('');
	let sucht = $state(false);
	let hinweis = $state('');
	let gewaehlt = $state(false);
	let fein = $state(false);
	let hatAnker = $state(false);
	/** Der andere Konvoi, auf dessen Weg die Nadel gerade einrastet. */
	let andererKonvoi = $state('');

	const zuWeit = $derived(gewaehlt && !fein && !strecke);
	const uebernehmbar = $derived(bereit && !sucht && (gewaehlt ? !zuWeit : hatAnker));

	/** So nah beieinander bleibt der Beitrag bei seinem Konvoi, wie am Server (300 m, in Grad). */
	const GLEICH_NAH = 300 / 111_320;

	function naechste(ort: { lat: number; lng: number }): Gps & { konvoi: string } {
		const schmal = Math.cos((ort.lat * Math.PI) / 180);
		const weit = ([lon, lat]: [number, number]) => Math.hypot((lon - ort.lng) * schmal, lat - ort.lat);
		let beste: { weit: number; punkt: [number, number]; konvoi: string } | null = null;
		for (const w of [{ name: '', stellen: strecke!.stellen }, ...(strecke!.andere ?? [])]) {
			if (!w.stellen.length) continue;
			const punkt = w.stellen.reduce((a, b) => (weit(b) < weit(a) ? b : a));
			const vorsprung = beste && !beste.konvoi ? GLEICH_NAH : 0;
			if (!beste || weit(punkt) < beste.weit - vorsprung) beste = { weit: weit(punkt), punkt, konvoi: w.name };
		}
		const [lon, lat] = beste!.punkt;
		return { lat, lon, konvoi: beste!.konvoi };
	}

	function unterDerNadel(): Gps {
		const { lat, lng } = ziel ?? karte!.getCenter().wrap();
		if (strecke) {
			const p = naechste({ lat, lng });
			return { lat: p.lat, lon: p.lon };
		}
		// Sechs Stellen sind rund zehn Zentimeter, mehr weiß kein Finger.
		const rund = (n: number) => Math.round(n * 1e6) / 1e6;
		return { lat: rund(lat), lon: rund(lng) };
	}

	function nachsehen() {
		fein = karte!.getZoom() >= FEIN;
		hatAnker = !!anker;
		if (!angefasst) return void (gewaehlt = false);
		if (strecke) {
			const p = naechste(ziel ?? karte!.getCenter().wrap());
			andererKonvoi = p.konvoi;
			rast ??= neueMarke!('Neuer Ort', 'rast');
			rast.setLngLat([p.lon, p.lat]).addTo(karte!);
			gewaehlt = p.lat !== start?.lat || p.lon !== start?.lon;
			return;
		}
		if (!anker) return void (gewaehlt = true);
		const da = karte!.project([anker.lon, anker.lat]);
		const mitte = karte!.project(karte!.getCenter());
		gewaehlt = Math.hypot(da.x - mitte.x, da.y - mitte.y) > 2;
	}

	function anfassen() {
		angefasst = true;
		// Wer selbst schiebt, meint das, nicht den Standort, der noch gesucht wird.
		sucht = false;
		hinweis = '';
	}

	function hinschieben(ort: { lat: number; lng: number }) {
		anfassen();
		const zoom = karte!.getZoom();
		// Aus der Übersicht getippt: gleich näher heran, dort lässt es sich genau schieben.
		karte!.easeTo({ center: [ort.lng, ort.lat], zoom: zoom < FEIN ? FEIN + 1 : zoom, duration: 300 });
		ziel = ort;
		nachsehen();
	}

	function linieZeichnen(weg: [number, number][], id = 'strecke', farbe = '#1565c0') {
		if (weg.length < 2) return;
		const breit = id === 'strecke' ? 5 : 3;
		wennStilBereit(karte!, () => {
			if (zu || karte!.getSource(id)) return;
			karte!.addSource(id, {
				type: 'geojson',
				data: { type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: weg } },
			});
			const linie = { type: 'line', source: id, layout: { 'line-cap': 'round', 'line-join': 'round' } } as const;
			karte!.addLayer({ ...linie, id: `${id}-rand`, paint: { 'line-color': '#fff', 'line-width': breit + 3 } });
			karte!.addLayer({ ...linie, id, paint: { 'line-color': farbe, 'line-width': breit } });
		});
	}

	/** Vor der eigenen Linie zeichnen, die liegt obenauf. Der Name steht am Ende des Wegs. */
	function andereZeichnen(wege: FotoStrecke['andere'] = []) {
		wege.forEach((w, i) => {
			if (!w.weg.length) return;
			const farbe = w.color ?? '#6a1b9a';
			linieZeichnen(w.weg, `andere-${i}`, farbe);
			const marke = neueMarke!(w.name, 'konvoi').setLngLat(w.weg[w.weg.length - 1]).addTo(karte!);
			marke.getElement().style.background = farbe;
		});
	}

	/** Die ganze Strecke im Bild: Wohin der Beitrag gehört, kann weit weg sein. */
	function rahmen(weg: [number, number][]): Rahmen {
		const [x, y] = [0, 1].map((i) => weg.map((p) => p[i]));
		const min = (n: number[]) => n.reduce((a, b) => Math.min(a, b));
		const max = (n: number[]) => n.reduce((a, b) => Math.max(a, b));
		return [[min(x), min(y)], [max(x), max(y)]];
	}
	const IM_BILD = { padding: 40, maxZoom: NAH };

	/** Die Karte wartet nicht darauf: Im Funkloch lässt sich der Ort auch so wählen. */
	async function streckeHolen() {
		const abbruch = new AbortController();
		beenden = () => abbruch.abort();
		const uhr = setTimeout(beenden, STRECKE_FRIST_MS);
		let da: FotoStrecke;
		try {
			da = await laden!(abbruch.signal);
		} catch {
			if (!zu) hinweis ||= 'Die Strecke lädt gerade nicht. Den Ort kannst du trotzdem wählen.';
			return;
		} finally {
			clearTimeout(uhr);
		}
		if (zu) return;
		andereZeichnen(da.andere);
		linieZeichnen(da.weg);
		const alles = [da, ...(da.andere ?? [])].flatMap((w) => w.weg);
		if (da.hier && !hinweisOrt) neueMarke!(hierText, 'hinweis').setLngLat(da.hier).addTo(karte!);
		// Wer schon schiebt oder einen Ort hat, dem springt die Karte nicht weg.
		if (angefasst || sucht || start) return;
		if (da.hier) {
			anker = { lat: da.hier[1], lon: da.hier[0] };
			karte!.jumpTo({ center: da.hier, zoom: NAH });
		} else {
			if (alles.length) karte!.fitBounds(rahmen(alles), { ...IM_BILD, duration: 0 });
			hinweis ||= da.weg.length ? 'Für diese Uhrzeit fehlt die Position des Konvois.' : 'Vom Konvoi gibt es noch keine Strecke.';
		}
		nachsehen();
	}
	let beenden = () => {};

	function meinStandort() {
		sucht = true;
		hinweis = 'Standort wird gesucht …';
		const nichts = (satz: string) => {
			if (zu || !sucht) return;
			sucht = false;
			hinweis = `${satz} Schieb die Karte an die Stelle.`;
		};
		if (!navigator.geolocation) return nichts('Dein Telefon gibt keinen Standort her.');
		navigator.geolocation.getCurrentPosition(
			({ coords }) => {
				// Wer inzwischen selbst geschoben hat, meint das.
				if (zu || !sucht) return;
				anfassen();
				const ungenau = coords.accuracy > UNGENAU_M;
				hinweis = ungenau ? 'Dein Standort ist nur ungefähr. Schieb die Karte an die genaue Stelle.' : 'Die Nadel steht an deinem Standort.';
				karte!.jumpTo({ center: [coords.longitude, coords.latitude], zoom: ungenau ? 10 : NAH });
				nachsehen();
			},
			(e) => nichts(e.code === e.PERMISSION_DENIED ? 'Dein Standort ist nicht freigegeben.' : 'Dein Standort ist gerade nicht zu finden.'),
			{ enableHighAccuracy: true, timeout: 20_000, maximumAge: 30_000 },
		);
	}

	function schliessen(p: Gps | null) {
		if (zu) return;
		zu = true;
		dialog.close();
		fertig(p);
	}

	async function starten() {
		let maplibregl: typeof import('$lib/map/maplibre');
		try {
			[maplibregl] = await Promise.all([import('$lib/map/maplibre'), import('maplibre-gl/dist/maplibre-gl.css')]);
		} catch {
			fehler = 'Die Karte lässt sich gerade nicht laden.';
			return;
		}
		if (zu) return;
		try {
			karte = new maplibregl.Map({
				container: flaeche,
				style: {
					version: 8,
					sources: { osm: { type: 'raster', tiles: [tileUrlTemplate()], tileSize: 256, maxzoom: 19, attribution: TILE_ATTRIBUTION } },
					layers: [{ id: 'osm', type: 'raster', source: 'osm' }],
				},
				...(strecke ? { bounds: rahmen([strecke, ...(strecke.andere ?? [])].flatMap((w) => [...w.weg, ...w.stellen])), fitBoundsOptions: IM_BILD } : start ? { center: [start.lon, start.lat] as [number, number], zoom: NAH } : UEBERSICHT),
				maxZoom: 19,
				attributionControl: false,
				// Zoomen darf die Stelle unter der Nadel nicht verschieben.
				scrollZoom: { around: 'center' },
				touchZoomRotate: { around: 'center' },
				doubleClickZoom: false,
				// Gedreht oder gekippt träfe der Finger leichter daneben.
				dragRotate: false,
				pitchWithRotate: false,
				touchPitch: false,
				locale: { 'NavigationControl.ZoomIn': 'Vergrößern', 'NavigationControl.ZoomOut': 'Verkleinern', 'Map.Title': 'Karte' },
			});
		} catch {
			// Kein WebGL: ältere Telefone, manche Energiesparmodi.
			fehler = 'Die Karte startet auf diesem Telefon nicht.';
			return;
		}
		karte.touchZoomRotate.disableRotation();
		karte.keyboard.disableRotation();
		karte.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right');
		karte.addControl(new maplibregl.AttributionControl({ compact: false }), 'bottom-left');
		neueMarke = (text, art) => {
			const element = document.createElement('div');
			element.className = `ort-marke ${art}`;
			element.append(Object.assign(document.createElement('span'), { textContent: text }));
			const marke = new maplibregl.Marker({ element });
			element.setAttribute('aria-label', text);
			return marke;
		};
		karte.on('click', (e) => hinschieben(e.lngLat.wrap()));
		karte.on('movestart', (e) => {
			if (!(e as { originalEvent?: Event }).originalEvent) return;
			ziel = null;
			anfassen();
		});
		karte.on('move', nachsehen);
		karte.on('moveend', () => { ziel = null; nachsehen(); });
		karte.on('error', (e) => {
			if ('sourceId' in e) hinweis ||= 'Die Kartenbilder laden gerade nicht.';
		});
		wennStilBereit(karte, () => applyMapTheme(karte!, get(themeStore)));
		if (strecke) {
			andereZeichnen(strecke.andere);
			linieZeichnen(strecke.weg);
			if (start) neueMarke('Bisher', 'hinweis').setLngLat([start.lon, start.lat]).addTo(karte);
		} else if (hinweisOrt) {
			neueMarke(hinweisOrt.text, 'hinweis').setLngLat([hinweisOrt.punkt.lon, hinweisOrt.punkt.lat]).addTo(karte);
		}
		nachsehen();
		bereit = true;
		if (laden) streckeHolen();
	}

	onMount(() => {
		dialog.showModal();
		starten();
		return () => {
			zu = true;
			beenden();
			karte?.remove();
		};
	});
</script>

<dialog bind:this={dialog} aria-labelledby="ort-titel" oncancel={(e) => { e.preventDefault(); schliessen(null); }}>
	<div class="oben">
		<h2 id="ort-titel">{strecke ? 'Ort ändern' : 'Wo war das?'}</h2>
		{#if fehler}
			<p role="alert">{fehler}{strecke ? '' : ' Deine Fotos kannst du trotzdem abschicken.'}</p>
		{:else}
			<p>
				{#if !bereit}
					Karte lädt …
				{:else if strecke}
					Schieb die Karte, bis die Nadel am richtigen Ort steht. Er rastet auf der Strecke ein{strecke.andere?.length ? ', auch auf der eines anderen Konvois' : ''}. Auf der Seite erscheint er dort erst, wenn sie so weit ist.
				{:else}
					Schieb die Karte, bis die Nadel dort steht, wo die Fotos entstanden sind.
				{/if}
			</p>
		{/if}
	</div>
	<div class={{ mitte: true, weg: fehler }}>
		<div class="flaeche" bind:this={flaeche}></div>
		{#if bereit}
			<svg class="nadel" viewBox="0 0 30 42" aria-hidden="true">
				<path d="M15 41C15 41 28 24 28 14.5A13 13 0 0 0 2 14.5C2 24 15 41 15 41Z" fill="#c62828" stroke="#fff" stroke-width="2" />
				<circle cx="15" cy="14.5" r="5" fill="#fff" />
			</svg>
		{/if}
	</div>
	<div class="unten">
		{#if fehler}
			<button onclick={() => schliessen(null)}>Schließen</button>
		{:else}
			<p role="status">{zuWeit ? 'Zoom näher heran, damit die Nadel genau sitzt.' : gewaehlt && andererKonvoi ? `Der Beitrag steht dann bei „${andererKonvoi}“.` : hinweis}</p>
			<div class="paar" class:drei={!strecke}>
				{#if !strecke}<button disabled={!bereit || sucht} onclick={meinStandort}>Mein Standort</button>{/if}
				<button onclick={() => schliessen(null)}>Abbrechen</button>
				<button class="fertig" disabled={!uebernehmbar} onclick={() => schliessen(gewaehlt ? unterDerNadel() : null)}>Übernehmen</button>
			</div>
		{/if}
	</div>
</dialog>

<style>
	dialog {
		width: 100%;
		max-width: 44rem;
		height: 100dvh;
		max-height: none;
		margin: 0 auto;
		padding: env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left);
		border: 0;
		background: var(--surface-1);
		color: var(--text-1);
		line-height: 1.4;
		overscroll-behavior: contain;
	}
	dialog[open] { display: flex; flex-direction: column; }
	dialog::backdrop { background: rgba(0, 0, 0, .6); }
	.oben, .unten { padding: .75rem 1rem; }
	h2 { margin: 0; font-size: 1.15rem; }
	p { margin: .15rem 0 0; color: var(--text-2); }
	p[role='alert'] { color: var(--hinweis-rot); }
	p[role='status'] { min-height: 1.4em; margin: 0 0 .5rem; color: var(--text-1); }

	.mitte { position: relative; flex: 1; min-height: 0; background: var(--surface-2); }
	.weg { visibility: hidden; }
	.flaeche { position: absolute; inset: 0; }
	/* Die Spitze steht genau in der Mitte. */
	.nadel {
		position: absolute;
		top: 50%;
		left: 50%;
		width: 30px;
		height: 42px;
		transform: translate(-50%, -41px);
		pointer-events: none;
		filter: drop-shadow(0 2px 2px rgba(0, 0, 0, .4));
	}
	/* Unter der Spitze der Nadel beschriftet, damit beides zu lesen ist, wenn sie dort steht. */
	.flaeche :global(.ort-marke) {
		width: 16px;
		height: 16px;
		box-sizing: border-box;
		border: 3px solid #fff;
		border-radius: 50%;
		background: #1565c0;
		box-shadow: 0 0 0 1px #222;
		pointer-events: none;
	}
	.flaeche :global(.ort-marke.rast) { background: #c62828; }
	.flaeche :global(.ort-marke span) {
		position: absolute;
		top: 16px;
		left: 50%;
		transform: translateX(-50%);
		padding: .1rem .4rem;
		border-radius: 6px;
		background: #fff;
		color: #222;
		font-size: .8rem;
		font-weight: 600;
		white-space: nowrap;
		box-shadow: 0 0 0 1px #222;
	}
	/* MapLibre lädt sein Stylesheet nach diesem hier, daher die längeren Selektoren. */
	.flaeche :global(.maplibregl-ctrl-group button.maplibregl-ctrl-zoom-in),
	.flaeche :global(.maplibregl-ctrl-group button.maplibregl-ctrl-zoom-out) { width: 44px; height: 44px; }
	/* Der Grund ist in beiden Designs hell. */
	.flaeche :global(.maplibregl-ctrl.maplibregl-ctrl-attrib) { background: #fff; color: #333; }
	.flaeche :global(canvas:focus-visible) { outline: 3px solid var(--marke-schrift); outline-offset: -3px; }

	.paar { display: grid; grid-template-columns: 1fr 1fr; gap: .5rem; }
	.drei .fertig { grid-column: 1 / -1; }
	.unten button {
		width: 100%;
		min-height: 48px;
		padding: .25rem;
		border: 1px solid var(--border);
		border-radius: 10px;
		background: var(--surface-2);
		color: var(--text-1);
		font: inherit;
		font-weight: 600;
		cursor: pointer;
	}
	/* Quer bleibt sonst kaum Karte übrig. */
	@media (max-height: 480px) and (orientation: landscape) {
		.oben { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 1rem; padding-block: .35rem; }
		.oben p { margin: 0; }
		.unten { padding-block: .25rem .5rem; }
		p[role='status'] { margin-bottom: .25rem; }
		.paar.drei { grid-template-columns: repeat(3, 1fr); }
		.drei .fertig { grid-column: auto; }
		.unten button { min-height: 44px; }
	}
	.unten button:disabled { color: var(--text-muted); }
	.unten button:focus-visible { outline: 3px solid var(--marke-schrift); outline-offset: 2px; }
	.unten .fertig:not(:disabled) { background: var(--gruen-flaeche); border-color: transparent; color: #fff; }
</style>
