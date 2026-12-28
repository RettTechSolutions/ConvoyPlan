<script lang="ts">
	// Nur die Karte eines Tracking-Links — für den Reiter „Karte" der Begleit-App,
	// die sie in einem WebView zeigt (Repo Convoyplan-Companion).
	//
	// Eine eigene Route und kein Modus der Track-Seite daneben: Die trägt die
	// ganze Fahrer-Logik (Belegung, GPS senden, Status), und ein vergessenes `if`
	// dort belegte aus dem WebView heraus das Fahrzeug, das die App selbst gerade
	// belegt — „ein Fahrzeug, ein Gerät" (`services/belegung.py`). Diese Seite
	// **liest nur**: kein `client=` am Kanal (ohne Kennung bekommt sie keine
	// Belegungsnachrichten) und kein einziger gesendeter Frame (wer nichts
	// sendet, belegt nichts). `frontend/e2e/track-karte.spec.ts` hält das fest.
	//
	// Das Sitzungstoken eines Passwortlinks legt die App vor dem Laden in den
	// `sessionStorage` (derselbe Schlüssel wie die Track-Seite) — nie in die
	// Adresse. Fehlt es, gibt es hier keine Eingabemaske: Das Passwort gehört in
	// die App, nicht in einen WebView ohne Tastaturführung.
	import { onDestroy, onMount } from 'svelte';
	import { page } from '$app/state';
	import MapView from '$lib/components/MapView.svelte';
	import { trackApi, isTrackGate, type TrackPayload, type TrackPosition, type VehiclePosition, type Waypoint } from '$lib/api';
	import { koordinatenText, oeffnen as menueOeffnen, ortEintraege } from '$lib/kontextmenue/menue';
	import { statusColor } from '$lib/tracking/status';
	import { routeCoords } from '$lib/tracking/eta';
	import { Fortschritt, laenge, naechsterWegpunktM, restLinie, wegpunktStaende } from '$lib/tracking/restroute';
	import { LinkGruppe } from '$lib/tracking/link-gruppe';
	import { mitSchaetzung } from '$lib/tracking/ueberfahrt';
	import { linkUeberfahrten } from '$lib/tracking/link-ueberfahrten.svelte';
	import { createLiveSocket, CLOSE_UNAUTHORIZED, type LiveSocket } from '$lib/tracking/socket';

	const slug = $derived(page.params.slug!);
	/** Das eigene Fahrzeug der App, für „Mein Fahrzeug". */
	const eigenesFahrzeug = $derived(page.url.searchParams.get('fahrzeug'));

	let data = $state<TrackPayload | null>(null);
	let hinweis = $state('');
	let livePositions = $state<Map<string, VehiclePosition>>(new Map());
	let liveStatuses = $state<Map<string, string>>(new Map());
	let folgen = $state<string | null>(null);
	let mapView = $state<ReturnType<typeof MapView>>();
	let live: LiveSocket | null = null;

	/** Nach dem Teilen nennt die Antwort auch die anderen Gruppen; gezeigt wird nur die eigene. */
	const fremde = $derived(new Set(
		(data?.vehicles ?? []).filter((v) => v.gruppe && data?.gruppe && v.gruppe.id !== data.gruppe.id).map((v) => v.id)
	));
	const vehicleNames = $derived(new Map((data?.vehicles ?? []).map((v) => [v.id, v.callsign || v.name])));
	const vehicleColors = $derived(
		new Map((data?.vehicles ?? []).map((v) => [v.id, statusColor(liveStatuses.get(v.id) ?? v.vehicle_status ?? 'planned')]))
	);
	/** Nur ein Fahrzeug, das im Konvoi steht — sonst folgte der Knopf ins Leere. */
	const meinFahrzeug = $derived(
		eigenesFahrzeug && (data?.vehicles ?? []).some((v) => v.id === eigenesFahrzeug) ? eigenesFahrzeug : null
	);

	// Nur der Rest der Route: ab dem eigenen Fahrzeug der App, sonst ab dem
	// Schluss des Verbands (`$lib/tracking/restroute`, wie der Fahrer-Link).
	let fortschritt = $state.raw(new Fortschritt());
	const routeLinie = $derived(routeCoords(data?.geojson));
	// „Nur bis nächsten Wegpunkt" wie im Fahrer-Link, nur mit eigenem Fahrzeug.
	// Eine reine Anzeigewahl im `localStorage` des WebViews — sie sendet nichts.
	const NUR_NAECHSTER_KEY = 'convoyplan-route-nur-naechster';
	let nurNaechster = $state(false);
	try { nurNaechster = localStorage.getItem(NUR_NAECHSTER_KEY) === '1'; } catch { /* ignore */ }
	function nurNaechsterUmschalten() {
		nurNaechster = !nurNaechster;
		try { localStorage.setItem(NUR_NAECHSTER_KEY, nurNaechster ? '1' : '0'); } catch { /* ignore */ }
	}
	const wegpunktMeter = $derived(wegpunktStaende(routeLinie, data?.waypoints ?? []));
	const routeEndeM = $derived(laenge(routeLinie));
	const routeAnzeige = $derived.by(() => {
		const staende = fortschritt.aktualisieren(routeLinie, livePositions.values());
		const eigen = meinFahrzeug ? staende.get(meinFahrzeug) : undefined;
		const von = eigen ?? (staende.size ? Math.min(...staende.values()) : null);
		if (von == null || routeLinie.length < 2) return undefined;
		const bis = nurNaechster && eigen != null ? naechsterWegpunktM(wegpunktMeter, eigen, routeEndeM) : Infinity;
		return restLinie(routeLinie, von, bis);
	});

	function gespeichertesToken(): string | undefined {
		try { return sessionStorage.getItem(`track_token_${slug}`) ?? undefined; } catch { return undefined; }
	}

	// Fähre und Autozug: An Bord kommt kein GPS an, die Lage ist dann nach Fahrplan
	// geschätzt. Nur für die Marker; die Restroute rechnet weiter mit echten Positionen.
	const ueberfahrt = linkUeberfahrten(() => slug, gespeichertesToken, () => eigenesFahrzeug);
	let uhr = $state(Date.now());
	let uhrTakt: ReturnType<typeof setInterval> | null = null;
	const anzeigePositionen = $derived(
		mitSchaetzung(livePositions, ueberfahrt.stand.fahrzeuge, ueberfahrt.stand.ueberfahrten, uhr)
	);

	function alsPosition(p: TrackPosition): VehiclePosition {
		return {
			vehicle_id: p.vehicle_id, lat: p.lat, lon: p.lon,
			speed_kmh: p.speed_kmh, heading: p.heading,
			recorded_at: p.recorded_at, quelle: p.quelle ?? null,
		};
	}

	async function laden() {
		hinweis = '';
		try {
			const result = await trackApi.get(slug, gespeichertesToken(), eigenesFahrzeug);
			if (isTrackGate(result)) {
				data = null;
				hinweis = 'Dieser Link ist mit einem Passwort geschützt. Öffne ihn in der App neu.';
				return;
			}
			data = result;
			livePositions = new Map(result.positions.map((p) => [p.vehicle_id, alsPosition(p)]));
			liveStatuses = new Map();
			ueberfahrt.starten(result.hat_ueberfahrt);
			verbinden();
			nachladenPlanen(result.gruppe ? NACHLADEN_IN_GRUPPE_MS : NACHLADEN_MS);
		} catch (e) {
			hinweis = (e as Error).message || 'Tracking-Link nicht erreichbar.';
		}
	}

	// Wird der Konvoi geteilt, zieht nur die Verbindung der App um: Diese hier hat keine
	// Kennung, sendet nichts und bleibt deshalb im Raum des Stamms, ohne vom Teilen zu
	// erfahren. Die Gruppe des eigenen Fahrzeugs fragt sie darum selbst nach, in einer
	// Gruppe öfter: Deren Positionen kommen nur so an. Den ganzen Stand lädt sie erst, wenn
	// sich die Gruppe ändert — jeder solche Abruf zählt als Zugriff auf den Link.
	const NACHLADEN_MS = 30_000;
	const NACHLADEN_IN_GRUPPE_MS = 10_000;
	let nachladeTimer: ReturnType<typeof setTimeout> | null = null;
	let zu = false;
	/**
	 * Die letzte Antwort, für die der ganze Stand geladen ist. Nicht `data.gruppe`: Für ein
	 * unbekanntes Fahrzeug ist sie `null`, während der Stand den Stamm als Gruppe nennt.
	 */
	let gemeldeteGruppe: string | null | undefined;
	function nachladenPlanen(ms: number) {
		if (nachladeTimer) clearTimeout(nachladeTimer);
		nachladeTimer = eigenesFahrzeug && !zu ? setTimeout(() => void nachladen(), ms) : null;
	}
	async function nachladen() {
		nachladeTimer = null;
		try {
			if (data && document.visibilityState !== 'hidden') {
				const { gruppe, positions } = await trackApi.gruppe(slug, gespeichertesToken(), eigenesFahrzeug);
				// Eine Position von nebenan: Das Fahrzeug wechselte in die eigene Gruppe.
				const id = gruppe?.id ?? null;
				if (id !== (gemeldeteGruppe === undefined ? (data.gruppe?.id ?? null) : gemeldeteGruppe) || positions.some((p) => fremde.has(p.vehicle_id))) {
					const neu = await trackApi.get(slug, gespeichertesToken(), eigenesFahrzeug);
					if (!isTrackGate(neu) && data) {
						gemeldeteGruppe = id;
						standUebernehmen(neu, await linkGruppe.gewechselt(data, neu, () => trackApi.get(slug, gespeichertesToken())));
					}
				} else if (positions.length) {
					livePositions = new Map(positions.map((p) => [p.vehicle_id, alsPosition(p)]));
				}
			}
		} catch { /* beim nächsten Mal */ }
		if (!nachladeTimer) nachladenPlanen(data?.gruppe ? NACHLADEN_IN_GRUPPE_MS : NACHLADEN_MS);
	}
	const linkGruppe = new LinkGruppe();
	function standUebernehmen(neu: TrackPayload, gewechselt: boolean) {
		const alt = data;
		if (!alt) return;
		const positionen = new Map(neu.positions.map((p) => [p.vehicle_id, alsPosition(p)]));
		if (!gewechselt) {
			for (const [id, p] of livePositions) {
				const vomServer = positionen.get(id);
				if (vomServer && Date.parse(p.recorded_at) > Date.parse(vomServer.recorded_at)) positionen.set(id, p);
			}
		}
		// Dieselbe Linie behalten: Ein neues Objekt passte den Kartenausschnitt neu ein.
		data = JSON.stringify(neu.geojson) === JSON.stringify(alt.geojson) ? { ...neu, geojson: alt.geojson } : neu;
		livePositions = positionen;
		liveStatuses = new Map();
		if (gewechselt) fortschritt = new Fortschritt();
		if (gewechselt || !!alt.hat_ueberfahrt !== !!neu.hat_ueberfahrt) ueberfahrt.starten(neu.hat_ueberfahrt, gewechselt);
	}

	function verbinden() {
		live?.close();
		live = createLiveSocket({
			url: () => {
				const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
				// Bewusst ohne `client=`: siehe oben.
				const token = gespeichertesToken();
				const query = token ? `?${new URLSearchParams({ token })}` : '';
				return `${proto}//${window.location.host}/api/ws/track/${slug}${query}`;
			},
			onState: () => {},
			onFatal: (code) => {
				ueberfahrt.stoppen();
				data = null;
				hinweis = code === CLOSE_UNAUTHORIZED
					? 'Die Sitzung ist abgelaufen. Öffne den Link in der App neu.'
					: 'Dieser Tracking-Link ist nicht mehr gültig.';
			},
			onMessage: (raw) => {
				const msg = raw as Record<string, unknown>;
				if (msg.type === 'gruppen_geaendert' || msg.type === 'gruppe') { nachladenPlanen(300); return; }
				if (msg.type === 'status_update') {
					if (typeof msg.vehicle_id === 'string' && typeof msg.vehicle_status === 'string') {
						liveStatuses = new Map(liveStatuses).set(msg.vehicle_id, msg.vehicle_status);
					}
					return;
				}
				if (msg.type === 'position_cleared') {
					if (typeof msg.vehicle_id === 'string') {
						const next = new Map(livePositions);
						next.delete(msg.vehicle_id);
						livePositions = next;
					}
					return;
				}
				// Positionen kommen als `type: 'position'` (Fahrer-Link, Tracker, Leitstelle).
				// Alles andere mit `type` (Belegung, Quittung, Stärke …) geht die Karte nichts an.
				if (msg.type !== undefined && msg.type !== 'position') return;
				if (typeof msg.vehicle_id !== 'string' || typeof msg.lat !== 'number' || typeof msg.lon !== 'number') return;
				if (fremde.has(msg.vehicle_id)) return;
				livePositions = new Map(livePositions).set(msg.vehicle_id, {
					vehicle_id: msg.vehicle_id, lat: msg.lat, lon: msg.lon,
					speed_kmh: typeof msg.speed_kmh === 'number' ? msg.speed_kmh : null,
					heading: typeof msg.heading === 'number' ? msg.heading : null,
					recorded_at: new Date().toISOString(),
					quelle: msg.quelle === 'tracker' ? 'tracker' : null,
				});
			},
		});
		live.connect();
	}

	function zeigeRoute() { folgen = null; mapView?.showRoute(); }
	function zeigeKonvoi() { folgen = null; mapView?.showConvoy(); }
	function folgeMir() { if (meinFahrzeug) folgen = meinFahrzeug; }

	/**
	 * Langes Drücken auf eine beliebige Stelle. Wegpunkte und Fahrzeuge haben
	 * dieselben Ziele als Knöpfe in ihrer Blase. Ohne Namen, wie dort.
	 */
	function kartenMenue({ lat, lon, x, y }: { lat: number; lon: number; x: number; y: number }) {
		menueOeffnen(x, y, [{ titel: koordinatenText(lat, lon) }, ...ortEintraege(lat, lon)]);
	}

	onMount(() => {
		void laden();
		uhrTakt = setInterval(() => (uhr = Date.now()), 5_000);
	});
	onDestroy(() => {
		zu = true;
		if (nachladeTimer) clearTimeout(nachladeTimer);
		live?.close();
		if (typeof document !== 'undefined') ueberfahrt.stoppen();
		if (uhrTakt) clearInterval(uhrTakt);
	});
</script>

<svelte:head>
	<title>Karte · {data?.name ?? 'ConvoyPlan'}</title>
	<meta name="robots" content="noindex" />
</svelte:head>

<div class="karte">
	{#if data}
		<MapView
			bind:this={mapView}
			waypoints={data.waypoints as unknown as Waypoint[]}
			routeGeojson={data.geojson}
			{routeAnzeige}
			livePositions={anzeigePositionen}
			{vehicleNames}
			{vehicleColors}
			followVehicleId={folgen}
			onFollowEnd={() => (folgen = null)}
			onKontextmenue={kartenMenue}
		/>
		<div class="knoepfe">
			{#if data.geojson}
				<button class="knopf" aria-label="Ganze Route" onclick={zeigeRoute}>🗺️ Route</button>
			{/if}
			{#if anzeigePositionen.size > 0}
				<button class="knopf" aria-label="Ganzer Konvoi" onclick={zeigeKonvoi}>🚐 Konvoi</button>
			{/if}
			{#if meinFahrzeug}
				<button class="knopf" class:aktiv={folgen === meinFahrzeug} aria-label="Mein Fahrzeug" aria-pressed={folgen === meinFahrzeug} onclick={folgeMir}>📍 Ich</button>
				{#if data.geojson}
					<button class="knopf" class:aktiv={nurNaechster} aria-label="Nur bis nächsten Wegpunkt" aria-pressed={nurNaechster} onclick={nurNaechsterUmschalten} data-testid="nur-naechster">🏁 Bis Wegpunkt</button>
				{/if}
			{/if}
		</div>
	{:else if hinweis}
		<p class="hinweis" data-testid="karte-hinweis">{hinweis}</p>
	{/if}
</div>

<style>
	:global(body) { margin: 0; }
	.karte { position: fixed; inset: 0; background: var(--bg); }
	.knoepfe {
		position: absolute; z-index: 5; display: flex; flex-wrap: wrap; gap: .5rem; justify-content: center;
		left: max(.75rem, env(safe-area-inset-left)); right: max(.75rem, env(safe-area-inset-right));
		/* Über der OSM-Nennung, die am Telefon zweizeilig ist. */
		bottom: calc(max(.75rem, env(safe-area-inset-bottom)) + 2.5rem);
	}
	.knopf {
		background: var(--color-primary); color: white; border: none; padding: .55rem .9rem;
		border-radius: 22px; font-size: var(--text-sm); font-weight: 600; cursor: pointer;
		box-shadow: 0 2px 8px rgba(0,0,0,.35); white-space: nowrap;
	}
	.knopf.aktiv { outline: 2px solid white; outline-offset: -4px; }
	.hinweis { margin: 0; padding: 2rem 1.25rem; color: var(--text-2); text-align: center; font-family: system-ui, sans-serif; }
</style>
