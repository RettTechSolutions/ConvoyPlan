<script lang="ts">
	/**
	 * Was die Hülle zeigt, steht in `?k=` — ohne Angabe der Teilen-Dialog.
	 *
	 * Ein Schalter statt einer zweiten Hülle: die Testgegenstände brauchen
	 * denselben Stub und dieselbe lange Seite darunter, und eine zweite
	 * `index.html` hieße einen dritten Server in `playwright.config.ts`.
	 */
	import ShareLinkModal from '$lib/components/ShareLinkModal.svelte';
	import FeedbackModal from '$lib/components/FeedbackModal.svelte';
	import ConvoyFormModal from '$lib/components/ConvoyFormModal.svelte';
	import SidebarFooter from '$lib/components/SidebarFooter.svelte';
	import AktionsseitenVerwaltung from '$lib/components/AktionsseitenVerwaltung.svelte';
	import TrackerVerwaltung from '$lib/components/TrackerVerwaltung.svelte';
	import PasskeyVerwaltung from '$lib/components/PasskeyVerwaltung.svelte';
	import TotpEinrichtung from '$lib/components/TotpEinrichtung.svelte';
	import DurchfahrtsHoehen from '$lib/components/DurchfahrtsHoehen.svelte';
	import GewichtsGrenzen from '$lib/components/GewichtsGrenzen.svelte';
	import DurchfahrtsVerbote from '$lib/components/DurchfahrtsVerbote.svelte';
	import RouteHinweisMarke from '$lib/components/RouteHinweisMarke.svelte';
	import { routeHinweise } from '$lib/route/hinweise';
	import HaltVermerk from '$lib/components/HaltVermerk.svelte';
	import RegionCard from '$lib/components/RegionCard.svelte';
	import InfoPill from '$lib/components/InfoPill.svelte';
	import LocationSearch from '$lib/components/LocationSearch.svelte';
	import type { BrueckenPruefung, DurchfahrtshoeheEntry, DurchfahrtsverbotEntry, FuelAnalysis, GewichtsgrenzeEntry } from '$lib/api';
	import { feedbackStore } from '$lib/stores/feedback';
	import { orgStore } from '$lib/stores/org';
	import Kontextmenue from '$lib/kontextmenue/Kontextmenue.svelte';
	import { kontextmenue, kopieren, reihenfolgeEintraege, TRENNER } from '$lib/kontextmenue/menue';

	const welche = new URLSearchParams(location.search).get('k') ?? 'share';
	if (welche === 'feedback') {
		feedbackStore.open('bug');
		// Wie im Org-Layout: die Sitzung ist geladen, bevor jemand meldet.
		orgStore.load('ff');
	}

	/** Ein Verband, wie ihn die Planungsseite zum Bearbeiten hineinreicht. */
	const konvoi = $state({
		name: 'Marschverband Peißenberg – Nürnberg',
		organization: 'Johanniter Peißenberg',
		organization_id: 'o1',
		start_time: '',
		speed_urban_kmh: 40,
		speed_rural_kmh: 65,
		road_preference: 'standard' as const,
		spacing_urban_m: 15,
		spacing_rural_m: 50,
		spacing_motorway_m: 100,
	});
	let konvoiOffen = $state(true);

	/** TOTP-Einrichtung: `?k=totp`, `&nur=1` wie im Dialog „Konto absichern“. */
	const totpNur = new URLSearchParams(location.search).get('nur') === '1';
	let totpAktiviert = $state(0);

	/** Kontextmenü: `?k=kontextmenue` — eine Liste wie die Wegpunkte der Planung. */
	let punkte = $state(['Abmarsch', 'Rastplatz Irschenberg', 'Ziel']);
	let geloescht = $state<string[]>([]);
	let zeilenKlicks = $state(0);

	/** Durchfahrtshöhen: `?k=hoehen&fall=…`, die Fälle stehen im Test. */
	const fall = new URLSearchParams(location.search).get('fall') ?? 'gemischt';
	const stelle = (km: number, hoehe_m: number, spielraum_m: number | null, stufe: DurchfahrtshoeheEntry['stufe']) =>
		({ km, lat: 47 + km / 100, lon: 11.1, laenge_m: 40, hoehe_m, spielraum_m, stufe });
	const bruecke = (km: number, art: string, name: string | null, osm: number, schnellstrasse = false) =>
		({ km, m: km * 1000, lat: 47 + km / 100, lon: 11.1, art, name, osm_ids: [osm], schnellstrasse });
	const GESUCHT: BrueckenPruefung = {
		geprueft_at: '2026-10-09T10:00:00Z',
		eintraege: [
			bruecke(5.2, 'Eisenbahnbrücke', 'Ammertalbahn', 101),
			bruecke(20.4, 'Straßenbrücke', null, 102, true),
			bruecke(22.0, 'Fuß-/Radwegbrücke', 'Steg', 103, true),
		],
	};
	let suche = $state<'idle' | 'laeuft' | 'fehler'>(
		fall === 'suche_fehler' || fall === 'suche_neuaufbau' ? 'fehler' : fall === 'suche_laeuft' ? 'laeuft' : 'idle'
	);
	const sucheFehler =
		fall === 'suche_neuaufbau'
			? 'Die eigene OpenStreetMap-Instanz baut gerade neu auf. Bitte danach erneut versuchen.'
			: null;
	let gesucht = $state<BrueckenPruefung | null>(
		fall === 'gemischt' ? GESUCHT : fall === 'leer' || fall === 'alle_frei' ? { geprueft_at: '2026-10-09T10:00:00Z', eintraege: [] } : null,
	);
	let suchenGeklickt = $state(0);
	/** „Auf der Karte zeigen“: die zuletzt übergebene Stelle. */
	let gezeigt = $state('');
	const zeigen = (lat: number, lon: number, linie?: number[][]) =>
		(gezeigt = `${lat.toFixed(3)}, ${lon.toFixed(3)}` + (linie ? ` · Abschnitt mit ${linie.length} Punkten` : ''));
	const HOEHEN: Record<string, { eintraege: DurchfahrtshoeheEntry[] | null; hoehe: number | null; ohne: number }> = {
		gemischt: {
			eintraege: [stelle(12.4, 3.7, 0.05, 'eng'), stelle(30.1, 4.5, 0.85, 'frei'), stelle(48.9, 3.9, 0.25, 'knapp'), stelle(60, 4.2, 0.55, 'frei')],
			hoehe: 3.65, ohne: 1,
		},
		alle_frei: { eintraege: [stelle(30.1, 4.5, 0.85, 'frei')], hoehe: 3.65, ohne: 0 },
		// Mautzufahrt Karawankentunnel: `maxheight=4` ab dem Brückenende, gut ein Kilometer.
		abschnitt: {
			eintraege: [
				{ ...stelle(12.4, 4.0, 0, 'eng'), laenge_m: 1090, linie: [[14.029, 46.5237], [14.0301, 46.5284], [14.0306, 46.5331]] },
				{ ...stelle(20.2, 3.9, -0.1, 'eng'), laenge_m: 450, linie: [[11.1, 47.2], [11.1, 47.204]] },
			],
			hoehe: 4.0, ohne: 0,
		},
		ohne_hoehe: { eintraege: [stelle(12.4, 3.5, null, 'unbekannt')], hoehe: null, ohne: 3 },
		leer: { eintraege: [], hoehe: 3.2, ohne: 0 },
		alt: { eintraege: null, hoehe: 3.2, ohne: 0 },
		suche_fehler: { eintraege: [], hoehe: 3.2, ohne: 0 },
		suche_neuaufbau: { eintraege: [], hoehe: 3.2, ohne: 0 },
		suche_laeuft: { eintraege: [], hoehe: 3.2, ohne: 0 },
		ungesucht: { eintraege: [], hoehe: 3.2, ohne: 0 },
		ohne_knopf: { eintraege: [], hoehe: 3.2, ohne: 0 },
		ohne_karte: { eintraege: [stelle(12.4, 3.7, 0.05, 'eng')], hoehe: 3.65, ohne: 0 },
	};
	const hoehen = HOEHEN[fall];

	/** Gewichtsgrenzen: `?k=gewicht&fall=…`, die Fälle stehen im Test. */
	const grenze = (km: number, grenze_t: number, reserve_t: number | null, stufe: GewichtsgrenzeEntry['stufe'], ausnahme: string | null = null, art: 'gewicht' | 'achslast' = 'gewicht') =>
		({ km, m: km * 1000, lat: 47 + km / 100, lon: 11.1, laenge_m: 300, grenze_t, reserve_t, ausnahme, stufe, art });
	const GEWICHT: Record<string, { eintraege: GewichtsgrenzeEntry[] | null; gewicht: number | null; achse?: number; ohne: number }> = {
		gemischt: {
			eintraege: [
				grenze(3.1, 7.5, -18.5, 'ueberschritten', 'destination'), grenze(9.4, 40, 14, 'frei'),
				grenze(15.0, 28, 2 - 0.5, 'knapp'), grenze(17.2, 10, 0.5, 'knapp', null, 'achslast'),
			],
			gewicht: 26, achse: 9.5, ohne: 2,
		},
		alle_frei: { eintraege: [grenze(9.4, 40, 14, 'frei')], gewicht: 26, ohne: 0 },
		ohne_gewicht: { eintraege: [grenze(3.1, 7.5, null, 'unbekannt')], gewicht: null, ohne: 3 },
		leer: { eintraege: [], gewicht: 12, ohne: 0 },
		alt: { eintraege: null, gewicht: 12, ohne: 0 },
		ohne_karte: { eintraege: [grenze(3.1, 7.5, -18.5, 'ueberschritten')], gewicht: 26, ohne: 0 },
	};
	const gewicht = GEWICHT[fall] ?? GEWICHT.gemischt;

	/** Lkw-Verbote und Zufahrt: `?k=verbote&fall=…`, die Fälle stehen im Test. */
	const verbot = (km: number, art: DurchfahrtsverbotEntry['art'], wert: string, stufe: DurchfahrtsverbotEntry['stufe'], laenge_m = 300) =>
		({ km, m: km * 1000, lat: 47 + km / 100, lon: 11.2, laenge_m, art, wert, stufe });
	const VERBOTE: Record<string, { eintraege: DurchfahrtsverbotEntry[] | null; gewicht: number | null }> = {
		lkw: {
			eintraege: [verbot(35.6, 'zufahrt', 'destination', 'betroffen', 120), verbot(112.3, 'lkw', 'no', 'betroffen', 1400)],
			gewicht: 12,
		},
		mtw: { eintraege: [verbot(35.6, 'zufahrt', 'destination', 'betroffen', 120), verbot(112.3, 'lkw', 'no', 'frei')], gewicht: 3.5 },
		ohne_gewicht: { eintraege: [verbot(112.3, 'lkw', 'no', 'unbekannt')], gewicht: null },
		leer: { eintraege: [], gewicht: 12 },
		alt: { eintraege: null, gewicht: 12 },
	};
	const verbote = VERBOTE[fall] ?? VERBOTE.lkw;

	/** Marke am Reiter „Route": `?k=route&fall=…`, die Fälle stehen im Test. */
	const halt = (stop_km: number) => ({ stop_km, stop_position: null, duration_min: 30, kind: 'tech' as const, is_rest: false, after_drive_s: 7200, covers_break: false });
	const analyse = (tank: boolean, halte: number): FuelAnalysis => ({
		vehicles_with_range: [], min_range_km: 400, route_distance_km: 300, fuel_stop_needed: tank, fuel_stop_km: tank ? 240 : null,
		fuel_stop_position: null, limiting_vehicle: tank ? 'MTW' : null, has_default_values: false, vehicles_without_data: 0,
		recommended_stop_duration_min: tank ? 15 : null, duration_halt_needed: halte > 0,
		duration_halts: Array.from({ length: halte }, (_, i) => halt(120 * (i + 1))), rest_needed: false,
	});
	const ROUTE: Record<string, [Parameters<typeof routeHinweise>[0], boolean]> = {
		keine: [{ fuel_analysis: analyse(false, 0), durchfahrtshoehen: [stelle(30.1, 4.5, 0.85, 'frei')], gewichtsgrenzen: [grenze(9.4, 40, 14, 'frei')] }, false],
		halte: [{ fuel_analysis: analyse(false, 2), durchfahrtshoehen: [], gewichtsgrenzen: [] }, false],
		// Einer der beiden steht schon als Wegpunkt: das Backend nennt nur noch den anderen.
		halte_teils_gesetzt: [{ fuel_analysis: analyse(false, 1), durchfahrtshoehen: [], gewichtsgrenzen: [] }, false],
		eng: [{ fuel_analysis: null, durchfahrtshoehen: [stelle(12.4, 3.7, 0.05, 'eng')], gewichtsgrenzen: [grenze(15, 28, 1.5, 'knapp')] }, false],
		knapp: [{ fuel_analysis: null, durchfahrtshoehen: [stelle(48.9, 3.9, 0.25, 'knapp')], gewichtsgrenzen: null }, false],
		tankstopp: [{ fuel_analysis: analyse(true, 0), durchfahrtshoehen: null, gewichtsgrenzen: null }, false],
		tankstopp_gesetzt: [{ fuel_analysis: analyse(true, 0), durchfahrtshoehen: null, gewichtsgrenzen: null }, true],
		lkw_verbot: [{ fuel_analysis: null, durchfahrtshoehen: [], gewichtsgrenzen: [], durchfahrtsverbote: [verbot(112.3, 'lkw', 'no', 'betroffen')] }, false],
		lkw_verbot_mtw: [{ fuel_analysis: null, durchfahrtshoehen: [], gewichtsgrenzen: [], durchfahrtsverbote: [verbot(112.3, 'lkw', 'no', 'frei')] }, false],
		// Ein Linksabbieger ist ein Hinweis, keine Sperre — auch wenn er sich nicht umfahren ließ.
		linksabbieger: [{ fuel_analysis: null, durchfahrtshoehen: [], gewichtsgrenzen: [], linksabbieger: [
			{ km: 4.1, m: 4100, lat: 47.95, lon: 10.86, strasse: 'B 17', von_strasse: 'St 2055', stufe: 'nicht_umfahrbar' },
		] }, false],
		ohne_route: [null, false],
	};
	const routeFall = ROUTE[fall] ?? ROUTE.keine;
</script>

{#if welche === 'fuss'}
	<!-- Die Seitenleiste der Planung, nur so viel davon wie die Fußzeile sieht:
	     feste Breite und `overflow: hidden` — daran schnitt der überlaufende
	     Versionstext vorher ab. -->
	<div class="leiste" data-theme="dark">
		<div class="leiste-inhalt">Inhalt der Planung (steht für Listen und Formulare)</div>
		<SidebarFooter />
	</div>
{:else if welche === 'gewicht'}
	<div class="leiste" data-theme="dark">
		<div class="leiste-inhalt">
			<p>Route berechnet.</p>
			<GewichtsGrenzen eintraege={gewicht.eintraege} fahrzeuggewichtT={gewicht.gewicht} achslastT={gewicht.achse ?? null} ohneGewicht={gewicht.ohne} onZeigen={fall === 'ohne_karte' ? undefined : zeigen} />
			<p class="geklickt">Gezeigt: {gezeigt}</p>
		</div>
	</div>
{:else if welche === 'verbote'}
	<div class="leiste" data-theme="dark">
		<div class="leiste-inhalt">
			<p>Route berechnet.</p>
			<DurchfahrtsVerbote eintraege={verbote.eintraege} fahrzeuggewichtT={verbote.gewicht} onZeigen={zeigen} />
			<p class="geklickt">Gezeigt: {gezeigt}</p>
		</div>
	</div>
{:else if welche === 'route'}
	<div class="leiste" data-theme="dark">
		<nav aria-label="Reiter"><button type="button">Route<RouteHinweisMarke hinweise={routeHinweise(...routeFall)} /></button></nav>
	</div>
{:else if welche === 'hoehen'}
	<!-- Breite der Seitenleiste der Planung, in der der Block steht. -->
	<div class="leiste" data-theme="dark">
		<div class="leiste-inhalt">
			<p>Route berechnet.</p>
			<DurchfahrtsHoehen
				eintraege={hoehen.eintraege}
				fahrzeughoeheM={hoehen.hoehe}
				ohneHoehe={hoehen.ohne}
				bruecken={gesucht}
				{suche}
				{sucheFehler}
				onSuchen={fall === 'ohne_knopf' ? undefined : () => { suchenGeklickt++; suche = 'laeuft'; }}
				onZeigen={fall === 'ohne_karte' ? undefined : zeigen}
			/>
			<p class="geklickt">Suchen geklickt: {suchenGeklickt}</p>
			<p class="geklickt">Gezeigt: {gezeigt}</p>
		</div>
	</div>
{:else if welche === 'aktion'}
	<div class="admin-flaeche"><AktionsseitenVerwaltung /></div>
{:else if welche === 'tracker'}
	<div class="admin-flaeche"><TrackerVerwaltung /></div>
{:else if welche === 'passkey'}
	<div class="admin-flaeche"><PasskeyVerwaltung /></div>
{:else if welche === 'totp'}
	<div class="admin-flaeche">
		<TotpEinrichtung nurEinrichten={totpNur} onAktiviert={() => totpAktiviert++} />
		<span data-testid="totp-aktiviert-gemeldet">{totpAktiviert}</span>
	</div>
{:else if welche === 'feedback'}
	<FeedbackModal />
{:else if welche === 'vermerk'}
	<!-- Wegpunktliste der Planung: Tankhalt, in dem ein TH aufgeht, und ein
	     Kontrollpunkt ohne Vermerk. -->
	<div class="leiste" data-theme="dark">
		<ul class="leiste-inhalt">
			<li data-testid="tankhalt">Tankhalt – Raststätte Pfefferhöhe <HaltVermerk eintraege={[{ waypoint_id: 't', kind: 'tech', duration_min: 30, faellig_km: 123.3 }]} haltMin={20} /></li>
			<li data-testid="pause">Rastanlage <HaltVermerk eintraege={[{ waypoint_id: 'p', kind: 'break', duration_min: 45, faellig_km: 288 }]} haltMin={45} /></li>
			<li data-testid="kontrollpunkt">KP 2 – Kirchheimer Dreieck <HaltVermerk eintraege={undefined} haltMin={0} /></li>
		</ul>
	</div>
{:else if welche === 'infopill'}
	<!-- Systemstatus der Planung; `&demo=1` wie in einer Demo-Organisation. -->
	<InfoPill zeigeNutzer={new URLSearchParams(location.search).get('demo') !== '1'} />
{:else if welche === 'adresse'}
	<!-- Adresssuche der Planung; die Antwort stellt der Test an /api/geocode/search. -->
	<div style="max-width:320px;background:#162447;padding:1rem">
		<LocationSearch placeholder="Startort suchen…" onSelect={() => {}} />
	</div>
{:else if welche === 'region'}
	<div class="admin-flaeche"><RegionCard /></div>
{:else if welche === 'konvoi'}
	{#if konvoiOffen}
		<ConvoyFormModal
			modus="bearbeiten"
			form={konvoi}
			organizations={[{ id: 'o1', name: 'Johanniter Peißenberg', description: null, member_count: 3, my_role: 'admin' }]}
			onSubmit={() => {}}
			onClose={() => (konvoiOffen = false)}
			onDelete={() => {}}
		/>
	{/if}
{:else if welche === 'kontextmenue'}
	<div class="admin-flaeche">
		<ul class="punkte">
			{#each punkte as p, i (p)}
				<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
				<li
					tabindex="0"
					data-testid="punkt-{i}"
					onclick={() => zeilenKlicks++}
					onkeydown={() => {}}
					use:kontextmenue={() => [
						false,
						TRENNER,
						{ titel: p },
						...reihenfolgeEintraege(punkte, i, (neu) => (punkte = neu)),
						TRENNER,
						TRENNER,
						kopieren('Namen kopieren', p),
						{ label: 'Gesperrt', aus: 'Geht hier nicht', aktion: () => geloescht.push('GESPERRT') },
						TRENNER,
						{ label: 'Löschen', icon: '✕', gefahr: true, aktion: () => { geloescht.push(p); punkte = punkte.filter((x) => x !== p); } },
						TRENNER,
					]}
				>
					{p} <input aria-label="Notiz zu {p}" /> <a href="#{i}">Link</a>
				</li>
			{/each}
		</ul>
		<p class="geloescht">Gelöscht: {geloescht.join(', ') || '–'}</p>
		<p class="klicks">Zeilenklicks: {zeilenKlicks}</p>
		<p class="ohne" use:kontextmenue={() => [false, TRENNER, { titel: 'Nur ein Titel' }]}>Ohne Einträge</p>
	</div>
	<Kontextmenue />
{:else}
	<ShareLinkModal convoyId="demo" convoyName="THW OV Musterstadt – Verlegung Nord" onClose={() => {}} />
{/if}

<style>
	/* Maße aus `plan/+page.svelte`: .sidebar */
	.leiste {
		width: 340px;
		height: 420px;
		background: var(--sidebar-bg);
		color: var(--text-1);
		display: flex;
		flex-direction: column;
		overflow: hidden;
	}
	/* Breite des Org-Admins (`--admin-width`). */
	.admin-flaeche { max-width: var(--admin-width); margin: 1rem auto; padding: 0 1rem; color: var(--text-1); }
	.leiste-inhalt { flex: 1; padding: 1rem; font-size: .85rem; color: var(--text-2); }
</style>
