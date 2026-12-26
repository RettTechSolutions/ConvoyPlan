<script lang="ts">
	/**
	 * Karte zum Antippen des Orts. Am Foto-Link zeigt sie nur, was die Fahrerin
	 * selbst mitbringt: weder Route noch Konvoi, und auch nicht die geladene
	 * Kartenregion. Sonst wäre der Foto-Link eine Ortung für jeden, der ihn hat.
	 *
	 * Mit `strecke` (Presse, „Ort ändern“) kommt die schon öffentliche Strecke
	 * dazu, und jeder Tipp rastet auf ihrer nächsten Stelle ein.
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

	let { start, fertig, strecke = null }: {
		start: Gps | null;
		strecke?: Pick<BeitragStrecke, 'weg' | 'stellen'> | null;
		/** null: abgebrochen */
		fertig: (punkt: Gps | null) => void;
	} = $props();

	/** Ohne Ort im Foto: Deutschland. Näher dran verriete, wo der Konvoi unterwegs ist. */
	const UEBERSICHT = { center: [10.4, 51.1] as [number, number], zoom: 4.6 };
	const NAH = 13;
	/** Darüber hat das Telefon nur ungefähr Auskunft gegeben (Einstellung am iPhone). */
	const UNGENAU_M = 1000;

	let dialog: HTMLDialogElement;
	let flaeche: HTMLElement;
	let karte: Karte | null = null;
	let neueMarke: (() => Marker) | null = null;
	let marke: Marker | null = null;
	let zu = false;

	let bereit = $state(false);
	let fehler = $state('');
	let sucht = $state(false);
	let hinweis = $state('');
	// svelte-ignore state_referenced_locally
	let punkt = $state.raw<Gps | null>(start);

	function markieren(p: Gps) {
		punkt = p;
		marke ??= neueMarke!();
		marke.setLngLat([p.lon, p.lat]).addTo(karte!);
	}

	function setzen(ort: { lat: number; lng: number }) {
		// Sechs Stellen sind rund zehn Zentimeter, mehr weiß kein Finger.
		const rund = (n: number) => Math.round(n * 1e6) / 1e6;
		markieren(strecke ? naechste(ort) : { lat: rund(ort.lat), lon: rund(ort.lng) });
		sucht = false;
		hinweis = 'Ort markiert.';
	}

	function naechste(ort: { lat: number; lng: number }): Gps {
		const schmal = Math.cos((ort.lat * Math.PI) / 180);
		const weit = ([lon, lat]: [number, number]) => Math.hypot((lon - ort.lng) * schmal, lat - ort.lat);
		const [lon, lat] = strecke!.stellen.reduce((a, b) => (weit(b) < weit(a) ? b : a));
		return { lat, lon };
	}

	function streckeZeichnen() {
		if (karte!.getSource('strecke')) return;
		karte!.addSource('strecke', {
			type: 'geojson',
			data: { type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: strecke!.weg } },
		});
		const linie = { type: 'line', source: 'strecke', layout: { 'line-cap': 'round', 'line-join': 'round' } } as const;
		karte!.addLayer({ ...linie, id: 'strecke-rand', paint: { 'line-color': '#fff', 'line-width': 8 } });
		karte!.addLayer({ ...linie, id: 'strecke', paint: { 'line-color': '#1565c0', 'line-width': 5 } });
	}

	/** Die ganze Strecke im Bild: Wohin der Beitrag gehört, kann weit weg sein. */
	function rahmen(): [[number, number], [number, number]] {
		const [x, y] = [0, 1].map((i) => strecke!.weg.map((p) => p[i]));
		const min = (n: number[]) => n.reduce((a, b) => Math.min(a, b));
		const max = (n: number[]) => n.reduce((a, b) => Math.max(a, b));
		return [[min(x), min(y)], [max(x), max(y)]];
	}

	function meinStandort() {
		sucht = true;
		hinweis = 'Standort wird gesucht …';
		const nichts = (satz: string) => {
			if (zu || !sucht) return;
			sucht = false;
			hinweis = `${satz} Tipp den Ort auf der Karte an.`;
		};
		if (!navigator.geolocation) return nichts('Dein Telefon gibt keinen Standort her.');
		navigator.geolocation.getCurrentPosition(
			({ coords }) => {
				// Wer inzwischen selbst getippt hat, meint das.
				if (zu || !sucht) return;
				setzen({ lat: coords.latitude, lng: coords.longitude });
				const ungenau = coords.accuracy > UNGENAU_M;
				hinweis = ungenau ? 'Dein Standort ist nur ungefähr. Tipp die genaue Stelle an.' : 'Dein Standort ist markiert.';
				karte!.jumpTo({ center: [coords.longitude, coords.latitude], zoom: ungenau ? 10 : NAH });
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
				...(strecke ? { bounds: rahmen(), fitBoundsOptions: { padding: 40, maxZoom: NAH } } : start ? { center: [start.lon, start.lat] as [number, number], zoom: NAH } : UEBERSICHT),
				maxZoom: 19,
				attributionControl: false,
				// Gedreht oder gekippt träfe der Finger leichter daneben.
				dragRotate: false,
				pitchWithRotate: false,
				touchPitch: false,
				locale: { 'NavigationControl.ZoomIn': 'Vergrößern', 'NavigationControl.ZoomOut': 'Verkleinern', 'Map.Title': 'Karte', 'Marker.Title': 'Markierter Ort' },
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
		neueMarke = () => new maplibregl.Marker({ color: '#c62828' });
		karte.on('click', (e) => setzen(e.lngLat.wrap()));
		karte.on('error', (e) => {
			if ('sourceId' in e) hinweis ||= 'Die Kartenbilder laden gerade nicht.';
		});
		wennStilBereit(karte, () => {
			applyMapTheme(karte!, get(themeStore));
			if (strecke && strecke.weg.length > 1) streckeZeichnen();
		});
		if (punkt) markieren(punkt);
		bereit = true;
	}

	onMount(() => {
		dialog.showModal();
		starten();
		return () => {
			zu = true;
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
					Tipp auf die Strecke, wo der Beitrag liegen soll. Zu sehen ist nur, was schon öffentlich ist.
				{:else}
					Tipp auf die Karte, wo die Fotos entstanden sind.
				{/if}
			</p>
		{/if}
	</div>
	<div class={{ mitte: true, weg: fehler }}>
		<div class="flaeche" bind:this={flaeche}></div>
		{#if bereit}<span class="kreuz" aria-hidden="true"></span>{/if}
	</div>
	<div class="unten">
		{#if fehler}
			<button onclick={() => schliessen(null)}>Schließen</button>
		{:else}
			<p role="status">{hinweis}</p>
			<div class="paar" class:drei={strecke}>
				{#if !strecke}<button disabled={!bereit || sucht} onclick={meinStandort}>Mein Standort</button>{/if}
				<button disabled={!bereit} aria-label="Kartenmitte markieren" onclick={() => setzen(karte!.getCenter().wrap())}>Kartenmitte</button>
				<button onclick={() => schliessen(null)}>Abbrechen</button>
				<button class="fertig" disabled={!bereit || !punkt || (!!strecke && punkt === start)} onclick={() => schliessen(punkt)}>Übernehmen</button>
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
	/* Zeigt, was „Kartenmitte“ meint. Weiß umrandet, damit es auf jeder Kachel zu sehen ist. */
	.kreuz { position: absolute; top: 50%; left: 50%; pointer-events: none; }
	.kreuz::before, .kreuz::after {
		content: '';
		position: absolute;
		background: #222;
		box-shadow: 0 0 0 1px #fff;
		transform: translate(-50%, -50%);
	}
	.kreuz::before { width: 18px; height: 2px; }
	.kreuz::after { width: 2px; height: 18px; }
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
		.paar { grid-template-columns: repeat(4, 1fr); }
		.paar.drei { grid-template-columns: repeat(3, 1fr); }
		.drei .fertig { grid-column: auto; }
		.unten button { min-height: 44px; }
	}
	.unten button:disabled { color: var(--text-muted); }
	.unten button:focus-visible { outline: 3px solid var(--marke-schrift); outline-offset: 2px; }
	.unten .fertig:not(:disabled) { background: var(--gruen-flaeche); border-color: transparent; color: #fff; }
</style>
