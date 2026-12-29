<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import RastplatzVorschlaege from '$lib/route/RastplatzVorschlaege.svelte';
	import AppLogo from '$lib/components/AppLogo.svelte';
	import { klappbar } from '$lib/klappbar/klappbar';
	import MapView, { type KartenKontext } from '$lib/components/MapView.svelte';
	import {
		kontextmenue, oeffnen as menueOeffnen, kopieren, ortEintraege, reihenfolgeEintraege,
		koordinatenText, TRENNER, type Eintraege,
	} from '$lib/kontextmenue/menue';
	import PasskeyVerwaltung from '$lib/components/PasskeyVerwaltung.svelte';
	import TotpEinrichtung from '$lib/components/TotpEinrichtung.svelte';
	import LocationSearch from '$lib/components/LocationSearch.svelte';
	import InfoPill from '$lib/components/InfoPill.svelte';
	import ShareLinkModal from '$lib/components/ShareLinkModal.svelte';
	import ConvoyFormModal from '$lib/components/ConvoyFormModal.svelte';
	import KonvoiTeilenDialog from '$lib/components/KonvoiTeilenDialog.svelte';
	import ZusammenfuehrenDialog from '$lib/components/ZusammenfuehrenDialog.svelte';
	import TeilungDialog from '$lib/components/TeilungDialog.svelte';
	import TeilungHinweis from '$lib/components/TeilungHinweis.svelte';
	import { GRUPPEN_FARBEN, dauer, hatTeilung, wartetText } from '$lib/konvoi/teilungen';
	import GruppeWaehlen from '$lib/components/GruppeWaehlen.svelte';
	import { eingerueckt, familie, istGruppe, ruecknehmbar } from '$lib/konvoi/gruppen';
	import { get } from 'svelte/store';
	import { page } from '$app/state';
	import { orgStore } from '$lib/stores/org';
	import Ueberfahrten from '$lib/components/Ueberfahrten.svelte';
	import { activeConvoy, activeRoute, convoys } from '$lib/stores/convoy';
	import { mapMode } from '$lib/stores/map';
	import {
		convoysApi, vehiclesApi, orgsApi, overpassApi, trafficApi, authApi, kartengebietApi, fahrtApi,
		type Convoy, type Vehicle, type Organization, type FahrtAntwort,
		type FuelAnalysis, type FuelStation, type Waypoint, type RoadPreference,
		type KanalwechselEntry, type Teilung, type ConvoyVehicleItem, type ZufahrtDiagnose, type ZufahrtPunkt, type DurchfahrtshoeheEntry, type RouteResult, type BrueckenPruefung, type BaustellenPruefung, type GewichtsgrenzeEntry, type DurchfahrtsverbotEntry, type LinksabbiegerEntry, type KreuzungPunkt, type FaehreEntry,
	} from '$lib/api';
	import { MAX_JE_ROLLE, formatStaerke, gesamt, sollAus } from '$lib/tracking/staerke';
	import { loadPlanungsUmriss } from '$lib/map/region';
	import { planFeatureCollection, zuFeatureCollection } from '$lib/fahrt/ebene';

	// svelte-dnd-action keys items by a top-level `id`; ConvoyVehicleItem has none,
	// so we attach the vehicle id for the march-order drag list.
	type DndConvoyVehicle = ConvoyVehicleItem & { id: string };
	import { ApiError, authHeaders } from '$lib/api/client';
	import KeineVerbindung from '$lib/components/KeineVerbindung.svelte';
	import type { FeatureCollection, Geometry } from 'geojson';
	import { dndzone } from 'svelte-dnd-action';
	import { pwaStore } from '$lib/stores/pwa';
	import OnboardingTutorial from '$lib/components/OnboardingTutorial.svelte';
	import SidebarFooter from '$lib/components/SidebarFooter.svelte';
	import DurchfahrtsHoehen from '$lib/components/DurchfahrtsHoehen.svelte';
	import { haltegrundText } from '$lib/route/haltegrund';
	import AbmarschHinweis from '$lib/components/AbmarschHinweis.svelte';
	import { autoMoeglich } from '$lib/konvoi/abmarsch';
	import KonvoiStatusSchalter from '$lib/components/KonvoiStatusSchalter.svelte';
	import GewichtsGrenzen from '$lib/components/GewichtsGrenzen.svelte';
	import DurchfahrtsVerbote from '$lib/components/DurchfahrtsVerbote.svelte';
	import Baustellen from '$lib/components/Baustellen.svelte';
	import FahrzeugDialog from '$lib/components/FahrzeugDialog.svelte';
	import { ALT_NACH_MS, istVeraltet, verbandsmasse } from '$lib/route/baustellen';
	import Linksabbieger from '$lib/components/Linksabbieger.svelte';
	import { unterschiedText } from '$lib/route/linksabbieger';
	import RouteHinweisMarke from '$lib/components/RouteHinweisMarke.svelte';
	import { routeHinweise } from '$lib/route/hinweise';
	import { vermerkeJeWegpunkt, vermerkText } from '$lib/route/halte';
	import { einordnen, linienpunkte } from '$lib/route/einfuegen';
	import HaltVermerk from '$lib/components/HaltVermerk.svelte';
	import HaltFestlegen from '$lib/components/HaltFestlegen.svelte';
	import { zeitpunkt, zuSpaet } from '$lib/route/haltzeit';
	import { tutorialStore } from '$lib/stores/tutorial';
	import { reiterMerken } from '$lib/reiter-merken.svelte';

	// ── State ──────────────────────────────────────────────────────────
	let allVehicles = $state<Vehicle[]>([]);
	let convoyList = $state<Convoy[]>([]);
	let organizations = $state<Organization[]>([]);
	let selected = $state<Convoy | null>(null);
	// Route geojson is tracked in its own $state so Svelte 5 can reliably detect
	// changes on every recalculation (avoids issues with the `unknown` type not
	// being deeply proxied, which prevented the map from updating on re-clicks).
	let routeGeojson = $state<Geometry | null>(null);
	// Route ohne Verbindung: welcher Punkt, welche Sperre (Backend `routing.diagnose`).
	let routeDiagnose = $state<ZufahrtDiagnose | null>(null);
	let diagnoseArbeitet = $state(false);
	let route = $state<{ wegen_rueckkehr?: string[]; distance_m: number | null; duration_s: number | null; fuel_analysis: FuelAnalysis | null; kanalwechsel: KanalwechselEntry[]; durchfahrtshoehen: DurchfahrtshoeheEntry[] | null; bruecken: BrueckenPruefung | null; baustellen?: BaustellenPruefung | null; fahrzeughoehe_m: number | null; gewichtsgrenzen: GewichtsgrenzeEntry[] | null; durchfahrtsverbote: DurchfahrtsverbotEntry[] | null; linksabbieger?: LinksabbiegerEntry[] | null; faehren?: FaehreEntry[] | null; fahrzeuggewicht_t: number | null; achslast_t: number | null; planned_departure?: string | null; planned_arrival?: string | null } | null>(null);
	let fuelStations = $state<FuelStation[]>([]);
	let showFuelStations = $state(false);
	let fuelStationsLoading = $state(false);

	// Derived from actual waypoints so recalculating the route doesn't reset them
	let fuelStopExists = $derived(
		(selected?.waypoints ?? []).some(wp => wp.halt_purpose === 'fuel')
	);
	const routeHinweiseJetzt = $derived(routeHinweise(route, fuelStopExists));
	// Fällige Halte, die in einem geplanten Wegpunkt aufgehen („Tankhalt + TH").
	const haltVermerke = $derived(vermerkeJeWegpunkt(route?.fuel_analysis));
	let closures = $state<FeatureCollection | null>(null);
	let showClosures = $state(false);
	// Live-Verkehrslage (HERE/TomTom) — nur verfügbar, wenn eine Installation
	// einen eigenen API-Key hinterlegt hat.
	let flow = $state<FeatureCollection | null>(null);
	let showFlow = $state(false);
	let flowProvider = $state<string | null>(null);
	// Gefahrene Strecke (Fahrtaufzeichnung). Aus heißt: nichts geladen.
	let zeigeFahrt = $state(false);
	let fahrt = $state<FahrtAntwort | null>(null);
	const fahrtGeojson = $derived(zeigeFahrt && fahrt ? zuFeatureCollection(fahrt) : null);
	// Der Plan zur Fahrt — die Route, die während der Fahrt galt, nicht die aktuelle.
	const fahrtPlanGeojson = $derived(zeigeFahrt && fahrt ? planFeatureCollection(fahrt) : null);
	// [lat, lon] — wird von handleMapMove gesetzt und in fetchClosures gelesen.
	let mapCenter = $state<[number, number]>([50.7, 11.5]);
	const ROUTENWAHL: Record<string, string> = {
		standard: 'Standard', schnell: 'Schnellste', kuerzeste: 'Kürzeste',
		bundesstrasse: 'Standard (veraltet)', landstrasse: 'Standard (veraltet)',
	};
	let activeTab = $state<'convoy'|'route'|'fahrzeuge'|'wegpunkte'|'zeitplan'|'export'|'konto'>('convoy');
	reiterMerken(['convoy', 'route', 'fahrzeuge', 'wegpunkte', 'zeitplan', 'export', 'konto'], () => activeTab, (r) => (activeTab = r));
	let loading = $state(false);
	let dndWaypoints = $state<Waypoint[]>([]);
	let dndVehicles = $state<Vehicle[]>([]);
	let dndConvoyVehicles = $state<DndConvoyVehicle[]>([]);
	let editingWpId = $state<string | null>(null);
	let editWpForm = $state({ name: '', type: 'waypoint', hold_duration_min: 0, abfahrt_fest: null as string | null, halt_purpose: '', notes: '' });
	let sidebarOpen = $state(false);
	let error = $state('');
	let mapView = $state<ReturnType<typeof MapView>>();

	// Demo flag decoded from the JWT payload (null for regular sessions). The
	// displayed expiry comes from the server (demoExpiresAt) — the superadmin
	// can extend a session, so the token's exp claim is only a ceiling.
	const demoSession = $derived($orgStore?.is_demo ? { isDemo: true } : null);
	let demoExpiresAt = $state<Date | null>(null);
	// Der Demo-Start hat die noch laufende Sitzung zurückgegeben statt eine neue
	// angelegt (`?resumed=1`) — das Banner sagt es, sonst wundert sich der
	// Besucher über die Daten, die er beim letzten Mal angelegt hat.
	const demoResumed = $derived(page.url.searchParams.get('resumed') === '1');

	// Import state
	let importFile = $state<File | null>(null);
	let importFileInput = $state<HTMLInputElement | null>(null);
	let importMode = $state<'add' | 'replace'>('replace');
	let importResult = $state<{ waypoints_imported: number; route_stored: boolean } | null>(null);
	let importError = $state('');
	let importing = $state(false);

	// Forms
	/** Offener Fahrzeugdialog; `fahrzeug: null` legt neu an. */
	let fahrzeugDialog = $state<{ fahrzeug: Vehicle | null } | null>(null);
	let showConvoyForm = $state(false);
	let showEditConvoyForm = $state(false);
	let editConvoy = $state({ name:'', organization:'', organization_id:'', start_time:'', auto_aktivieren:false, speed_urban_kmh:40, speed_rural_kmh:65, road_preference:'standard' as RoadPreference, spacing_urban_m:15, spacing_rural_m:50, spacing_motorway_m:100 });
	let showBefehlModal = $state(false);
	let showShareLinkModal = $state(false);
	let showSubConvoyForm = $state(false);
	let newConvoy = $state(defaultConvoyForm());
	let newWpForm = $state({ name:'', type:'waypoint', hold_duration_min:0, abfahrt_fest: null as string | null, halt_purpose:'' });
	let pendingWpClick = $state(false);
	let wizardStep = $state<0 | 1 | 2 | 3>(0);
	let wizardWpName = $state('');

	function defaultConvoyForm() {
		return { name:'', organization:'', organization_id:'', start_time:'', auto_aktivieren:false, speed_urban_kmh:40, speed_rural_kmh:65, road_preference:'standard' as RoadPreference, spacing_urban_m:15, spacing_rural_m:50, spacing_motorway_m:100, lage:'', auftrag:'', marschform:'geschlossener_verband', ablaufpunkt:'', ablaufzeit:'', ablaufführer:'', versorgung:'', funkgruppe:'', anlagen:'' };
	}

	// ── Konto-Tab (Passwort & MFA) ─────────────────────────────────
	let pwForm = $state({ current: '', next: '', confirm: '' });
	let pwWorking = $state(false);
	let pwError = $state('');
	let pwSuccess = $state('');

	async function changePassword() {
		pwError = '';
		pwSuccess = '';
		if (!pwForm.current || !pwForm.next || !pwForm.confirm) {
			pwError = 'Bitte alle Felder ausfüllen';
			return;
		}
		if (pwForm.next !== pwForm.confirm) {
			pwError = 'Die neuen Passwörter stimmen nicht überein';
			return;
		}
		if (pwForm.next.length < 10) {
			pwError = 'Neues Passwort muss mindestens 10 Zeichen lang sein';
			return;
		}
		pwWorking = true;
		try {
			// Das Backend erhöht beim Passwortwechsel die Token-Version (alle
			// anderen Sitzungen sind damit ungültig) und erneuert im selben
			// Schritt das Sitzungs-Cookie dieser Sitzung. Hier ist deshalb
			// nichts mehr zu speichern.
			await authApi.changePassword(pwForm.current, pwForm.next);
			pwForm = { current: '', next: '', confirm: '' };
			pwSuccess = 'Passwort geändert.';
			setTimeout(() => { pwSuccess = ''; }, 4000);
		} catch (e: unknown) {
			pwError = e instanceof Error ? e.message : 'Fehler beim Ändern';
		} finally {
			pwWorking = false;
		}
	}

	function openKontoTab() {
		activeTab = 'konto';
	}

	// ── Init ──────────────────────────────────────────────────────────
	onMount(async () => {
		pwaStore.init();
		void loadFlowProvider();
		await loadData();
		if (demoSession) {
			try {
				const info = await authApi.demoSessionInfo();
				demoExpiresAt = new Date(info.expires_at);
			} catch { /* Banner zeigt dann keine Ablaufzeit */ }
		}
		// Erstbesucher (Org wie Demo) durch alle Bereiche führen.
		const slug = (page.params as Record<string, string>).slug;
		tutorialStore.openIfFirstVisit(slug);
	});

	async function loadData() {
		try {
			[allVehicles, convoyList, organizations] = await Promise.all([
				vehiclesApi.list(), convoysApi.list(), orgsApi.list(),
			]);
			dndVehicles = [...allVehicles];
			convoys.set(convoyList);
			if (!selected && convoyList.length) {
				const gemerkt = gemerkterKonvoi();
				selectConvoy(convoyList.find((c) => c.id === gemerkt) ?? convoyList[0]);
			}
		} catch { error = 'Fehler beim Laden'; }
	}

	// svelte-dnd-action keys march-order items by a stable top-level `id`.
	// ConvoyVehicleItem has none, so we stamp the vehicle id onto each row *once*
	// when convoy data arrives from the backend. Doing it here (rather than
	// re-mapping to fresh objects inside the $effect on every state change) keeps
	// the object identities stable across rebuilds — without that, dnd-action's
	// flip animation breaks and rows overlap / disappear while reordering.
	function withVehicleIds(c: Convoy): Convoy {
		for (const cv of c.convoy_vehicles) {
			if ((cv as Partial<DndConvoyVehicle>).id === undefined) {
				(cv as DndConvoyVehicle).id = cv.vehicle.id;
			}
		}
		return c;
	}

	// Wie der Reiter: ein Neuladen soll beim selben Konvoi landen, nicht beim ersten.
	const konvoiSchluessel = () => `convoyplan.konvoi:${location.pathname}`;
	function gemerkterKonvoi(): string | null {
		try { return sessionStorage.getItem(konvoiSchluessel()); } catch { return null; }
	}

	function selectConvoy(c: Convoy) {
		if (c.id !== selected?.id) gruppenHinweise = [];
		selected = withVehicleIds(c);
		try { sessionStorage.setItem(konvoiSchluessel(), c.id); } catch { /* ignore */ }
		activeConvoy.set(selected);
		route = null;
		routeGeojson = null;
		activeRoute.set(null);
		fuelStations = [];
		showFuelStations = false;
		zeigeFahrt = false;
		fahrt = null;
		loadStoredRoute(c.id);
		teilungen = [];
		gruppenRouten = [];
		void teilungenLaden();
	}

	// Load a previously calculated route from the backend so it survives
	// page reloads / app restarts. Each calculated route is persisted server-side.
	/** Die Höhe, mit der das Routing gesperrt hat — nicht die heutige Fahrzeugliste. */
	function fahrzeughoehe(r: RouteResult): number | null {
		const h = r.routing_params?.max_height_m;
		return typeof h === 'number' ? h : null;
	}
	/** Fahrzeuge, die erst am Treffpunkt wieder dazukommen und die Maße der Route bestimmen. */
	const rueckkehrer = (r: RouteResult) => (r.routing_params?.wegen_rueckkehr as string[] | undefined) ?? [];
	function fahrzeuggewicht(r: RouteResult): number | null {
		const t = r.routing_params?.max_weight_t;
		return typeof t === 'number' ? t : null;
	}
	function achslast(r: RouteResult): number | null {
		const t = r.routing_params?.max_axle_load_t;
		return typeof t === 'number' ? t : null;
	}

	async function loadStoredRoute(convoyId: string) {
		brueckenSucheZuruecksetzen();
		baustellenLauf++;
		baustellenSuche = 'idle';
		try {
			linksUnterschied = '';
			const r = await convoysApi.getRoute(convoyId);
			// Guard against a slow response after the user switched convoys
			if (!r || !r.geojson || get(activeConvoy)?.id !== convoyId) return;
			routeGeojson = r.geojson;
			route = {
				wegen_rueckkehr: rueckkehrer(r),
				distance_m: r.distance_m,
				duration_s: r.duration_s,
				fuel_analysis: r.fuel_analysis,
				kanalwechsel: r.kanalwechsel ?? [],
				durchfahrtshoehen: r.durchfahrtshoehen ?? null,
				bruecken: r.bruecken ?? null,
				baustellen: r.baustellen ?? null,
				fahrzeughoehe_m: fahrzeughoehe(r),
				gewichtsgrenzen: r.gewichtsgrenzen ?? null,
				durchfahrtsverbote: r.durchfahrtsverbote ?? null,
				linksabbieger: r.linksabbieger ?? null,
				faehren: r.faehren ?? null,
				fahrzeuggewicht_t: fahrzeuggewicht(r),
				achslast_t: achslast(r),
				planned_departure: r.planned_departure ?? null,
				planned_arrival: r.planned_arrival ?? null,
			};
			activeRoute.set(r);
			// Gesucht wird einmal je Linie; eine Route von vor Stufe 1 hat keine
			// bekannten Höhen zum Abgleich und bleibt ungesucht.
			if (r.bruecken == null && r.durchfahrtshoehen != null) void sucheBruecken(convoyId);
			// Baustellen wechseln, auch wenn die Route bleibt: beim Öffnen auffrischen.
			const alt = !r.baustellen || Date.now() - Date.parse(r.baustellen.geprueft_at) > ALT_NACH_MS;
			if (alt && get(activeConvoy)?.status !== 'completed') void pruefeBaustellen(convoyId);
		} catch { /* no stored route yet */ }
	}

	function konvoiStatusGeaendert(c: Convoy) {
		selected = withVehicleIds(c);
		convoyList = convoyList.map(x => x.id === c.id ? selected! : x);
		convoys.set(convoyList);
		activeConvoy.set(selected);
	}

	async function refreshConvoy() {
		if (!selected) return;
		const halteVorher = halteSignatur(selected);
		const frisch = withVehicleIds(await convoysApi.get(selected.id));
		// Inzwischen einen anderen gewählt: Die Antwort holt den vorigen nicht zurück.
		if (selected?.id !== frisch.id) return;
		selected = frisch;
		convoyList = convoyList.map(c => c.id === selected!.id ? selected! : c);
		convoys.set(convoyList);
		activeConvoy.set(selected);
		if (route && halteSignatur(selected) !== halteVorher) void halteNeuBewerten(selected.id);
		void teilungenLaden();
	}

	// Die empfohlenen Halte rechnet das Backend gegen die schon geplanten:
	// ein TH kurz vor dem Tankhalt geht in diesem auf, ein übernommener
	// Vorschlag verschwindet aus der Liste. Ändert sich ein Halt, wird die
	// Empfehlung deshalb neu geholt — ohne die Route neu zu berechnen. Mit ihr
	// kommen Abmarsch und Ankunft am Ziel, die am selben Halt hängen.
	function halteSignatur(k: Convoy): string {
		return (k.waypoints ?? [])
			.filter(wp => wp.hold_duration_min > 0 || wp.abfahrt_fest)
			.map(wp => `${wp.id}:${wp.lat}:${wp.lon}:${wp.hold_duration_min}:${wp.abfahrt_fest ?? ''}`)
			.sort()
			.concat(k.start_time ?? '')
			.join('|');
	}

	// Warum ein Halt gerade keine feste Abfahrt haben kann: ohne beides gibt es
	// keine Ankunft, aus der die Haltezeit folgt.
	const abfahrtGesperrt = $derived(
		!selected?.start_time ? 'Abfahrtszeit erst mit einer Startzeit des Konvois möglich.'
			: !route ? 'Abfahrtszeit erst nach der Routenberechnung möglich.' : null,
	);

	async function halteNeuBewerten(convoyId: string) {
		try {
			const r = await convoysApi.getRoute(convoyId);
			if (!r || !route || get(activeConvoy)?.id !== convoyId) return;
			route = { ...route, fuel_analysis: r.fuel_analysis, planned_departure: r.planned_departure ?? null, planned_arrival: r.planned_arrival ?? null };
		} catch { /* Empfehlung bleibt bis zur nächsten Berechnung stehen */ }
	}

	/**
	 * Sollstärke eines Fahrzeugs im Verband speichern.
	 *
	 * Geschrieben wird nur das Soll — die gemeldete Stärke gehört der Besatzung
	 * und kommt über den Tracking-Weg herein. Deshalb steht sie nicht im Rumpf.
	 */
	async function saveSollStaerke(vehicleId: string, feld: string, wert: string) {
		if (!selected) return;
		const zahl = wert.trim() === '' ? null : Math.min(Math.max(Math.round(Number(wert)), 0), MAX_JE_ROLLE);
		if (zahl !== null && !Number.isFinite(zahl)) return;
		try {
			await convoysApi.updateVehicleInConvoy(selected.id, vehicleId, { [feld]: zahl });
			await refreshConvoy();
		} catch { error = 'Sollstärke konnte nicht gespeichert werden'; }
	}

	// ── Convoy CRUD ─────────────────────────────────────────────────
	async function createConvoy() {
		try {
			const c = await convoysApi.create({
				name: newConvoy.name,
				organization: newConvoy.organization || undefined,
				organization_id: newConvoy.organization_id || undefined,
				start_time: newConvoy.start_time || undefined,
				auto_aktivieren: newConvoy.auto_aktivieren && autoMoeglich(newConvoy.start_time, Date.now()),
				speed_urban_kmh: newConvoy.speed_urban_kmh,
				speed_rural_kmh: newConvoy.speed_rural_kmh,
				road_preference: newConvoy.road_preference,
				spacing_urban_m: newConvoy.spacing_urban_m,
				spacing_rural_m: newConvoy.spacing_rural_m,
				spacing_motorway_m: newConvoy.spacing_motorway_m,
			});
			convoyList = [...convoyList, c];
			convoys.set(convoyList);
			selectConvoy(c);
			showConvoyForm = false;
			newConvoy = defaultConvoyForm();
			wizardStep = 1;
			mapMode.set('set-start');
		} catch { error = 'Konvoi konnte nicht erstellt werden'; }
	}

	function openEditConvoyForm() {
		if (!selected) return;
		editConvoy = {
			name: selected.name,
			organization: selected.organization || organizations.find(o => o.id === selected?.organization_id)?.name || '',
			organization_id: selected.organization_id ?? '',
			start_time: selected.start_time ? toDatetimeLocal(selected.start_time) : '',
			auto_aktivieren: !!selected.auto_aktivieren,
			speed_urban_kmh: selected.speed_urban_kmh,
			speed_rural_kmh: selected.speed_rural_kmh,
			road_preference: selected.road_preference as RoadPreference,
			spacing_urban_m: selected.spacing_urban_m,
			spacing_rural_m: selected.spacing_rural_m,
			spacing_motorway_m: selected.spacing_motorway_m,
		};
		showEditConvoyForm = true;
	}

	async function deleteConvoy() {
		if (!selected) return;
		if (!confirm(`Marschverband „${selected.name}" wirklich löschen? Alle Wegpunkte, Fahrzeuge und die Route werden unwiderruflich entfernt.`)) return;
		try {
			await convoysApi.delete(selected.id);
			convoyList = convoyList.filter(c => c.id !== selected!.id);
			selected = convoyList[0] ? withVehicleIds(convoyList[0]) : null;
			activeConvoy.set(selected);
			showEditConvoyForm = false;
			route = null;
			routeGeojson = null;
			activeRoute.set(null);
		} catch { error = 'Marschverband konnte nicht gelöscht werden'; }
	}

	async function saveConvoyEdit() {
		if (!selected) return;
		try {
			await convoysApi.update(selected.id, {
				name: editConvoy.name,
				organization: editConvoy.organization || undefined,
				organization_id: editConvoy.organization_id || undefined,
				// Bei einer geplanten Gruppe kommt sie aus dem Konvoi, auf die Sekunde.
				start_time: (!selected.teilung_geplant && editConvoy.start_time) || undefined,
				...(selected.status === 'planning' && !selected.teilung_geplant
					? { auto_aktivieren: editConvoy.auto_aktivieren && autoMoeglich(editConvoy.start_time, Date.now()) }
					: {}),
				speed_urban_kmh: editConvoy.speed_urban_kmh,
				speed_rural_kmh: editConvoy.speed_rural_kmh,
				road_preference: editConvoy.road_preference,
				spacing_urban_m: editConvoy.spacing_urban_m,
				spacing_rural_m: editConvoy.spacing_rural_m,
				spacing_motorway_m: editConvoy.spacing_motorway_m,
			});
			await refreshConvoy();
			showEditConvoyForm = false;
		} catch (e) { error = e instanceof ApiError && e.status === 409 ? e.message : 'Einstellungen konnten nicht gespeichert werden'; }
	}

	// ── Vehicles ─────────────────────────────────────────────────────
	/** Speichern aus dem Dialog; ein Fehler geht an ihn zurück, die Eingabe bleibt. */
	async function fahrzeugSpeichern(daten: Record<string, unknown>, inMarschfolge: boolean) {
		const alt = fahrzeugDialog?.fahrzeug;
		if (alt) {
			const neu = await vehiclesApi.update(alt.id, daten as never);
			allVehicles = allVehicles.map((v) => (v.id === alt.id ? neu : v));
		} else {
			const neu = await vehiclesApi.create(daten as never);
			allVehicles = [...allVehicles, neu];
			if (inMarschfolge && selected && !assignedIds.has(neu.id)) await addVehicleToConvoy(neu.id);
		}
		dndVehicles = [...allVehicles];
		fahrzeugDialog = null;
		error = '';
	}

	let vehicleSonderfunktion = $state<Record<string, string>>({});

	async function addVehicleToConvoy(vehicleId: string) {
		if (!selected) return;
		try {
			const sf = vehicleSonderfunktion[vehicleId] || undefined;
			await convoysApi.addVehicle(selected.id, vehicleId, selected.convoy_vehicles.length, sf);
			await refreshConvoy();
		} catch { error = 'Fehler beim Hinzufügen'; }
	}

	async function deleteVehicle(id: string) {
		if (!confirm('Fahrzeug wirklich löschen?')) return;
		try {
			await vehiclesApi.delete(id);
			allVehicles = allVehicles.filter(v => v.id !== id);
			dndVehicles = dndVehicles.filter(v => v.id !== id);
			if (selected?.convoy_vehicles.some(cv => cv.vehicle.id === id)) await refreshConvoy();
		} catch { error = 'Fahrzeug konnte nicht gelöscht werden'; }
	}

	async function removeVehicleFromConvoy(vehicleId: string) {
		if (!selected) return;
		try {
			await convoysApi.removeVehicle(selected.id, vehicleId);
			await refreshConvoy();
		} catch { error = 'Fehler beim Entfernen'; }
	}

	// ── Kontextmenüs ──────────────────────────────────────────────────
	// Jeder Eintrag ruft dieselbe Funktion wie der Knopf daneben — das Menü
	// ist eine Abkürzung, kein zweiter Weg mit eigenen Regeln.

	/** Auf dem Telefon liegt die Liste unter der Karte: erst die Leiste öffnen. */
	function zeigeImTab(tab: typeof activeTab) {
		activeTab = tab;
		sidebarOpen = true;
	}

	async function setzeEndpunkt(which: 'start_point' | 'end_point', lat: number, lon: number) {
		if (!selected) return;
		try {
			await convoysApi.update(selected.id, { [which]: { lat, lon } });
			await refreshConvoy();
		} catch (e) {
			error = e instanceof Error ? e.message : 'Punkt konnte nicht gesetzt werden';
		}
	}

	/** Wegpunkt an der Stelle anlegen und gleich zum Benennen öffnen. */
	async function wegpunktHier(lat: number, lon: number, type: 'waypoint' | 'stop') {
		if (!selected) return;
		try {
			const wp = await convoysApi.createWaypoint(selected.id, {
				name: `${type === 'stop' ? 'Halt' : 'WP'} ${selected.waypoints.length + 1}`,
				type,
				lat,
				lon,
				hold_duration_min: 0,
				order_index: selected.waypoints.length,
			});
			await refreshConvoy();
			zeigeImTab('wegpunkte');
			const neu = selected?.waypoints.find((w) => w.id === wp?.id);
			if (neu) startEditWp(neu);
		} catch (e) {
			error = e instanceof Error ? e.message : 'Wegpunkt konnte nicht angelegt werden';
		}
	}

	/** Eine Stelle aus Durchfahrtshöhen oder Gewichtsgrenzen auf der Karte zeigen. */
	function zeigeStelle(lat: number, lon: number, linie?: number[][]) {
		sidebarOpen = false;
		mapView?.zeigeStelle(lat, lon, linie);
	}

	// Route auf der Karte auf eine andere Straße gezogen: ein Wegpunkt dort, an
	// der Stelle der Liste, zwischen deren Nachbarn das gegriffene Stück lag
	// (`$lib/route/einfuegen.ts`), danach gleich die neue Route.
	const darfRouteZiehen = $derived($orgStore?.user_role !== 'beobachter');

	function routeEinordnen(griff: { lat: number; lon: number }) {
		return einordnen(
			linienpunkte(routeGeojson),
			selected?.waypoints ?? [],
			griff,
			selected?.start_point ?? null,
			selected?.end_point ?? null,
		);
	}

	async function routeGezogen(griff: { lat: number; lon: number }, ziel: { lat: number; lon: number }) {
		if (!selected) return;
		const { order_index } = routeEinordnen(griff);
		try {
			await convoysApi.createWaypoint(selected.id, {
				name: `WP ${selected.waypoints.length + 1}`,
				type: 'waypoint',
				lat: ziel.lat,
				lon: ziel.lon,
				hold_duration_min: 0,
				order_index,
			});
			await refreshConvoy();
		} catch (e) {
			error = e instanceof Error ? e.message : 'Wegpunkt konnte nicht angelegt werden';
			return;
		}
		await calculateRoute();
	}

	/**
	 * Start, Ziel oder Wegpunkt auf der Karte verschoben: speichern wie die
	 * Adresssuche, dann eine vorhandene Route neu berechnen. `false` lässt den
	 * Marker zurückspringen.
	 */
	async function punktGezogen(
		punkt: { art: 'start' } | { art: 'ziel' } | { art: 'wegpunkt'; wegpunkt: Waypoint },
		lat: number,
		lon: number,
	): Promise<boolean> {
		if (!selected) return false;
		try {
			if (punkt.art === 'wegpunkt') await convoysApi.updateWaypoint(selected.id, punkt.wegpunkt.id, { lat, lon });
			else await convoysApi.update(selected.id, punkt.art === 'start' ? { start_point: { lat, lon } } : { end_point: { lat, lon } });
		} catch (e) {
			error = e instanceof Error ? e.message : 'Punkt konnte nicht verschoben werden';
			return false;
		}
		const mitRoute = !!routeGeojson;
		await refreshConvoy();
		if (mitRoute) await calculateRoute({ reiterWechseln: false });
		return true;
	}

	function wegpunktEintraege(wp: Waypoint): Eintraege {
		const liste = dndWaypoints;
		const i = liste.findIndex((w) => w.id === wp.id);
		return [
			{ titel: wp.name },
			{ label: 'Bearbeiten', icon: '✎', aktion: () => { zeigeImTab('wegpunkte'); startEditWp(wp); } },
			wp.lat != null && wp.lon != null && { label: 'Auf Karte zeigen', icon: '🔍', aktion: () => { sidebarOpen = false; mapView?.zeigeOrt(wp.lat!, wp.lon!); } },
			darfTeilungPlanen && { label: 'Hier teilen…', icon: '⑂', aktion: () => (plantTeilung = { wegpunkt: wp }) },
			TRENNER,
			...(i >= 0 ? reihenfolgeEintraege(liste, i, speichereWegpunktReihenfolge) : []),
			TRENNER,
			...(wp.lat != null && wp.lon != null ? ortEintraege(wp.lat, wp.lon, wp.name) : []),
			TRENNER,
			{ label: 'Löschen', icon: '✕', gefahr: true, aktion: () => deleteWaypoint(wp.id) },
		];
	}

	/**
	 * Knopf 🗺 am Wegpunkt: dieselben Kartenlinks wie im Kontextmenü, als
	 * Auswahl unter dem Knopf — am Telefon findet niemand das lange Drücken.
	 */
	function kartenLinksOeffnen(e: MouseEvent, name: string, lat: number | null | undefined, lon: number | null | undefined) {
		if (lat == null || lon == null) return;
		const knopf = e.currentTarget as HTMLElement;
		const r = knopf.getBoundingClientRect();
		// detail 0: per Tastatur ausgelöst, dann steht der Fokus gleich im Menü.
		menueOeffnen(r.left, r.bottom, [{ titel: name }, ...ortEintraege(lat, lon, name)], knopf, e.detail === 0);
	}

	/** Menü für Start und Ziel — am Marker und an ihrer Zeile im Reiter Wegpunkte. */
	function endpunktEintraege(start: boolean, lat: number, lon: number): Eintraege {
		return [
			{ titel: start ? 'Startpunkt' : 'Zielpunkt' },
			{ label: start ? 'Start neu setzen…' : 'Ziel neu setzen…', icon: start ? '📍' : '🏁', aktion: () => mapMode.set(start ? 'set-start' : 'set-end') },
			TRENNER,
			...ortEintraege(lat, lon, start ? 'Start' : 'Ziel'),
		];
	}

	function kartenMenue(ort: KartenKontext) {
		const { lat, lon, x, y, marker } = ort;
		let eintraege: Eintraege;
		if (marker?.art === 'wegpunkt') {
			eintraege = wegpunktEintraege(marker.wegpunkt);
		} else if (marker?.art === 'start' || marker?.art === 'ziel') {
			eintraege = endpunktEintraege(marker.art === 'start', lat, lon);
		} else {
			const r = selected;
			eintraege = [
				{ titel: koordinatenText(lat, lon) },
				$mapMode !== 'idle' && { label: 'Setzen abbrechen', icon: '✕', aktion: () => mapMode.set('idle') },
				r && { label: 'Start hier setzen', icon: '📍', aktion: () => setzeEndpunkt('start_point', lat, lon) },
				r && { label: 'Ziel hier setzen', icon: '🏁', aktion: () => setzeEndpunkt('end_point', lat, lon) },
				r && { label: 'Wegpunkt hier anlegen', icon: '➕', aktion: () => wegpunktHier(lat, lon, 'waypoint') },
				r && { label: 'Halt hier anlegen', icon: '⏸', aktion: () => wegpunktHier(lat, lon, 'stop') },
				!r && { label: 'Neuer Marschverband…', icon: '＋', aktion: () => (showConvoyForm = true) },
				TRENNER,
				r && { label: 'Route berechnen', icon: '🗺', aus: !r.start_point || !r.end_point ? 'Start und Ziel fehlen noch' : loading, aktion: () => calculateRoute() },
				routeGeojson && { label: 'Ganze Route zeigen', icon: '⤢', aktion: () => mapView?.showRoute() },
				mapView?.istGedreht() && { label: 'Karte einnorden', icon: '🧭', aktion: () => mapView?.resetNorth() },
				TRENNER,
				r && { label: 'Sperrungen anzeigen', art: 'schalter', an: showClosures, aktion: toggleClosures },
				r && flowProvider && { label: 'Verkehrslage anzeigen', art: 'schalter', an: showFlow, aktion: toggleFlow },
				r && fahrtKnopf && { label: 'Gefahrene Strecke', art: 'schalter', an: zeigeFahrt, aktion: fahrtUmschalten },
				TRENNER,
				...ortEintraege(lat, lon),
			];
		}
		menueOeffnen(x, y, eintraege);
	}

	function fahrzeugEintraege(v: Vehicle): Eintraege {
		const imVerband = assignedIds.has(v.id);
		return [
			{ titel: v.callsign ? `${v.name} · ${v.callsign}` : v.name },
			{ label: 'Bearbeiten', icon: '✏️', aktion: () => (fahrzeugDialog = { fahrzeug: v }) },
			selected && !imVerband && { label: `Zu „${selected.name}" hinzufügen`, icon: '+', aktion: () => addVehicleToConvoy(v.id) },
			selected && imVerband && { label: 'Aus dem Verband nehmen', icon: '–', aktion: () => removeVehicleFromConvoy(v.id) },
			TRENNER,
			kopieren('Funkrufname kopieren', v.callsign),
			kopieren('Kennzeichen kopieren', v.license_plate),
			TRENNER,
			{ label: 'Löschen', icon: '🗑', gefahr: true, aktion: () => deleteVehicle(v.id) },
		];
	}

	function marschfolgeEintraege(cv: DndConvoyVehicle, i: number): Eintraege {
		const fz = allVehicles.find((v) => v.id === cv.vehicle.id);
		return [
			{ titel: `${i + 1}. ${cv.vehicle.name}` },
			...reihenfolgeEintraege(dndConvoyVehicles, i, speichereMarschfolge, {
				hoch: 'Eine Position vor', runter: 'Eine Position zurück', anfang: 'An die Spitze', ende: 'Ans Ende',
			}),
			TRENNER,
			fz && { label: 'Fahrzeug bearbeiten', icon: '✏️', aktion: () => (fahrzeugDialog = { fahrzeug: fz }) },
			andereGruppen.length > 0 && { label: 'In andere Gruppe verschieben…', icon: '⇄', aktion: () => (verschiebt = cv.vehicle) },
			kopieren('Funkrufname kopieren', cv.vehicle.callsign),
			TRENNER,
			{ label: 'Aus dem Verband nehmen', icon: '–', gefahr: true, aktion: () => removeVehicleFromConvoy(cv.vehicle.id) },
		];
	}

	function verbandEintraege(): Eintraege {
		const r = selected;
		if (!r) return [{ label: 'Neuer Marschverband…', icon: '＋', aktion: () => (showConvoyForm = true) }];
		return [
			{ titel: r.name },
			{ label: 'Bearbeiten…', icon: '✎', aktion: openEditConvoyForm },
			darfTeilen && { label: 'Konvoi teilen…', icon: '⑂', aktion: () => (zeigeTeilen = true) },
			offeneGruppen.length > 0 && { label: 'Gruppen zusammenführen…', icon: '⑃', aktion: () => (fuehrtZusammen = {}) },
			{ label: 'Route berechnen', icon: '🗺', aus: !r.start_point || !r.end_point ? 'Start und Ziel fehlen noch' : loading, aktion: () => calculateRoute() },
			{ label: 'Marschbefehl…', icon: '📋', aktion: openBefehlModal },
			{ label: 'Roadbook (PDF)', icon: '🧭', aus: routeGeojson ? false : 'Zuerst die Route berechnen', aktion: () => downloadExport('roadbook') },
			{ label: 'GPX herunterladen', icon: '📍', aktion: () => downloadExport('gpx') },
			fahrtKnopf && { label: 'Fahrt (GPX)', icon: '🛣️', aktion: () => downloadExport('fahrt.gpx') },
			fahrtKnopf && { label: 'Fahrtbericht (PDF)', icon: '📑', aktion: () => downloadExport('fahrtbericht.pdf') },
			TRENNER,
			{ label: 'Tracking-Ansicht öffnen', icon: '🔴', aktion: () => window.open(`/o/${page.params.slug}/tracking/${r.id}`, '_blank') },
			kopieren('Link kopieren', r.share_token ? `${window.location.origin}/share/${r.share_token}` : null, '🔗'),
			{ label: 'Öffentlich teilen…', icon: '🔗', aktion: () => (showShareLinkModal = true) },
			TRENNER,
			{ label: 'Neuer Marschverband…', icon: '＋', aktion: () => (showConvoyForm = true) },
		];
	}

	// ── Map Click Handler ─────────────────────────────────────────────
	async function handleMapClick(lat: number, lon: number) {
		if (!selected) { error = 'Kein Verband ausgewählt'; return; }
		const mode = get(mapMode);
		try {
			if (mode === 'set-start') {
				await convoysApi.update(selected.id, { start_point: { lat, lon } });
				mapMode.set('idle');
				if (wizardStep === 1) { wizardStep = 2; mapMode.set('set-end'); }
			} else if (mode === 'set-end') {
				await convoysApi.update(selected.id, { end_point: { lat, lon } });
				mapMode.set('idle');
				if (wizardStep === 2) { wizardStep = 3; mapMode.set('add-waypoint'); }
			} else if (mode === 'add-waypoint') {
				if (wizardStep !== 3 && newWpForm.abfahrt_fest === '') {
					error = 'Abfahrtszeit eintragen oder den Halt über die Haltezeit festlegen';
					return;
				}
				const name = wizardStep === 3
					? (wizardWpName.trim() || `WP ${(selected.waypoints.length + 1)}`)
					: (newWpForm.name || prompt('Wegpunktname:') || `WP ${(selected.waypoints.length + 1)}`);
				await convoysApi.createWaypoint(selected.id, {
					name,
					type: wizardStep === 3 ? 'waypoint' : newWpForm.type,
					lat,
					lon,
					hold_duration_min: wizardStep === 3 ? 0 : newWpForm.hold_duration_min,
					abfahrt_fest: wizardStep === 3 ? null : newWpForm.abfahrt_fest,
					halt_purpose: wizardStep === 3 ? undefined : (newWpForm.halt_purpose || undefined),
					order_index: selected.waypoints.length,
				});
				wizardWpName = '';
				// Eine Uhrzeit gilt für genau diesen Halt, nicht für den nächsten.
				newWpForm.abfahrt_fest = null;
				if (wizardStep !== 3) mapMode.set('idle');
			}
			await refreshConvoy();
		} catch (e) {
			console.error('handleMapClick error:', e);
			error = e instanceof Error ? e.message : 'Fehler beim Setzen des Punkts';
		}
	}

	function handleMapMove(lat: number, lon: number) {
		mapCenter = [lat, lon];
	}

	function wizardSetPoint(lat: number, lon: number, _label: string) {
		handleMapClick(lat, lon);
	}

	function wizardSkip() {
		if (wizardStep === 1) { wizardStep = 2; mapMode.set('set-end'); }
		else if (wizardStep === 2) { wizardStep = 3; mapMode.set('add-waypoint'); }
		else if (wizardStep === 3) { wizardStep = 0; mapMode.set('idle'); }
	}

	function wizardFinish() {
		wizardStep = 0;
		mapMode.set('idle');
	}

	// ── Waypoint ────────────────────────────────────────────────────
	async function deleteWaypoint(wpId: string) {
		if (!selected) return;
		try {
			await convoysApi.deleteWaypoint(selected.id, wpId);
			await refreshConvoy();
		} catch (e) {
			error = e instanceof Error && e.message ? e.message : 'Wegpunkt konnte nicht gelöscht werden';
		}
	}

	function handleVehicleDndConsider(e: CustomEvent) {
		dndVehicles = e.detail.items;
	}

	async function handleVehicleDndFinalize(e: CustomEvent) {
		const reordered: Vehicle[] = (e.detail.items as Vehicle[]).map((v, i) => ({ ...v, order_index: i }));
		dndVehicles = reordered;
		allVehicles = reordered;
		try {
			await vehiclesApi.reorder(reordered.map(v => ({ id: v.id, order_index: v.order_index })));
		} catch {
			// revert
			dndVehicles = [...allVehicles];
		}
	}

	// March order (Marschfolge) drag & drop — analogous to the waypoint list.
	function handleConvoyVehicleDndConsider(e: CustomEvent) {
		dndConvoyVehicles = e.detail.items;
	}

	async function handleConvoyVehicleDndFinalize(e: CustomEvent) {
		await speichereMarschfolge(e.detail.items as DndConvoyVehicle[]);
	}

	async function speichereMarschfolge(items: DndConvoyVehicle[]) {
		if (!selected) return;
		const prev = dndConvoyVehicles;
		const reordered = items.map((cv, i) => ({ ...cv, position: i }));
		dndConvoyVehicles = reordered;
		selected = { ...selected, convoy_vehicles: reordered };
		activeConvoy.set(selected);
		try {
			await convoysApi.reorderVehicles(
				selected.id,
				reordered.map((cv) => ({ vehicle_id: cv.vehicle.id, position: cv.position })),
			);
		} catch {
			dndConvoyVehicles = prev;
			selected = { ...selected!, convoy_vehicles: prev };
			activeConvoy.set(selected!);
			error = 'Reihenfolge konnte nicht gespeichert werden';
		}
	}

	function handleDndConsider(e: CustomEvent) {
    dndWaypoints = e.detail.items;
  }

  async function handleDndFinalize(e: CustomEvent) {
    await speichereWegpunktReihenfolge(e.detail.items as Waypoint[]);
  }

  /** Ziehen und Kontextmenü speichern die Reihenfolge auf demselben Weg. */
  async function speichereWegpunktReihenfolge(items: Waypoint[]) {
    const convoy = selected;
    if (!convoy) return;
    const reordered: Waypoint[] = items.map(
      (wp, i) => ({ ...wp, order_index: i })
    );
    dndWaypoints = reordered;
    const prevWaypoints = convoy.waypoints;
    selected = { ...convoy, waypoints: reordered };
    activeConvoy.set(selected);
    try {
      await convoysApi.reorderWaypoints(
        convoy.id,
        reordered.map((wp) => ({ id: wp.id, order_index: wp.order_index })),
      );
    } catch (e) {
      // Ohne Meldung sähe es aus, als sei die Zeile beim Loslassen nur
      // zurückgesprungen — gespeichert ist sie dann aber nicht.
      dndWaypoints = prevWaypoints;
      selected = { ...convoy, waypoints: prevWaypoints };
      activeConvoy.set(selected);
      error = e instanceof ApiError && e.status === 409 ? e.message : 'Reihenfolge konnte nicht gespeichert werden';
    }
  }

  function startEditWp(wp: Waypoint) {
    editingWpId = wp.id;
    editWpForm = {
      name: wp.name,
      type: wp.type,
      hold_duration_min: wp.hold_duration_min,
      abfahrt_fest: wp.abfahrt_fest?.slice(0, 16) ?? null,
      halt_purpose: wp.halt_purpose ?? '',
      notes: wp.notes ?? '',
    };
  }

  async function saveWp(wpId: string) {
    if (editWpForm.abfahrt_fest === '') {
      error = 'Abfahrtszeit eintragen oder den Halt über die Haltezeit festlegen';
      return;
    }
    try {
      await convoysApi.updateWaypoint(selected!.id, wpId, {
        name: editWpForm.name,
        type: editWpForm.type,
        hold_duration_min: editWpForm.hold_duration_min,
        abfahrt_fest: editWpForm.abfahrt_fest,
        halt_purpose: editWpForm.type === 'technical_stop' ? (editWpForm.halt_purpose || null) : null,
        notes: editWpForm.notes || null,
      });
      editingWpId = null;
      await refreshConvoy();
    } catch {
      error = 'Wegpunkt konnte nicht gespeichert werden';
    }
  }

  // Move a waypoint by typing an address instead of clicking the map.
  async function setWaypointFromAddress(wpId: string, lat: number, lon: number) {
    try {
      await convoysApi.updateWaypoint(selected!.id, wpId, { lat, lon });
      await refreshConvoy();
    } catch {
      error = 'Adresse konnte nicht übernommen werden';
    }
  }

  // Set start or end point by typing an address (alternative to map click).
  async function setEndpointFromAddress(which: 'start' | 'end', lat: number, lon: number) {
    if (!selected) return;
    try {
      await convoysApi.update(selected.id, which === 'start' ? { start_point: { lat, lon } } : { end_point: { lat, lon } });
      await refreshConvoy();
    } catch {
      error = which === 'start' ? 'Startpunkt konnte nicht gesetzt werden' : 'Zielpunkt konnte nicht gesetzt werden';
    }
  }

	// ── Route ────────────────────────────────────────────────────────
	/**
	 * `reiterWechseln: false` vom Knopf auf der Karte: wer im Reiter Wegpunkte
	 * umsortiert und neu berechnet, will dort weiterarbeiten. Hinweise sagt die
	 * Marke am Reiter Route trotzdem.
	 */
	/** `true`, wenn eine neue Route vorliegt; Fehler zeigt sie selbst an. */
	async function calculateRoute({ reiterWechseln = true }: { reiterWechseln?: boolean } = {}): Promise<boolean> {
		if (!selected) return false;
		loading = true; error = ''; routeDiagnose = null;
		linksUnterschied = '';
		try {
			const r = await convoysApi.calculateRoute(selected.id);
			routeGeojson = r.geojson;
			route = { wegen_rueckkehr: rueckkehrer(r), distance_m: r.distance_m, duration_s: r.duration_s, fuel_analysis: r.fuel_analysis, kanalwechsel: r.kanalwechsel ?? [], durchfahrtshoehen: r.durchfahrtshoehen ?? null, bruecken: null, baustellen: null, fahrzeughoehe_m: fahrzeughoehe(r), gewichtsgrenzen: r.gewichtsgrenzen ?? null, durchfahrtsverbote: r.durchfahrtsverbote ?? null, linksabbieger: r.linksabbieger ?? null, faehren: r.faehren ?? null, fahrzeuggewicht_t: fahrzeuggewicht(r), achslast_t: achslast(r), planned_departure: r.planned_departure ?? null, planned_arrival: r.planned_arrival ?? null };
			fuelStations = [];
			showFuelStations = false;
			activeRoute.set(r);
			await refreshConvoy();
			// Gibt es etwas zu tun (Tankstopp, Halte, enge Stellen), zuerst dorthin.
			if (reiterWechseln) activeTab = routeHinweiseJetzt.anzahl > 0 ? 'route' : 'zeitplan';

			// Fuel stations and closures use the public Overpass API which can be
			// very slow — run them in the background AFTER releasing the loading
			// state, otherwise the calculate button stays disabled for up to a
			// minute and appears broken.
			if (r.fuel_analysis?.fuel_stop_needed && r.fuel_analysis.fuel_stop_position) {
				void loadFuelStationsInBackground(selected.id, r.fuel_analysis.fuel_stop_position);
			}
			void loadClosuresInBackground();
			void loadFlowInBackground();
			void sucheBruecken(selected.id);
			void pruefeBaustellen(selected.id);
			if (!selected.teilung_geplant && !istGruppe(selected)) void gruppenRechnen(selected.id);
			return true;
		} catch (e: unknown) {
			const diagnose = e instanceof ApiError ? (e.data?.diagnose as ZufahrtDiagnose | undefined) : undefined;
			if (diagnose && (diagnose.punkte?.length || diagnose.abschnitte?.length)) {
				routeDiagnose = diagnose;
			} else {
				error = e instanceof Error ? e.message : 'Routing fehlgeschlagen';
			}
			return false;
		} finally { loading = false; }
	}

	// ── Unerreichbarer Punkt: verschieben oder Ausnahme, dann neu berechnen ──
	async function punktAendern(punkt: ZufahrtPunkt, daten: Record<string, unknown>, ausnahme: boolean) {
		if (!selected) return;
		diagnoseArbeitet = true;
		try {
			if (punkt.art === 'wegpunkt' && punkt.waypoint_id) {
				await convoysApi.updateWaypoint(selected.id, punkt.waypoint_id, ausnahme ? { zufahrt_ausnahme: true } : daten);
			} else if (ausnahme) {
				await convoysApi.update(selected.id, punkt.art === 'start' ? { start_zufahrt_ausnahme: true } : { ziel_zufahrt_ausnahme: true });
			} else {
				await convoysApi.update(selected.id, punkt.art === 'start' ? { start_point: daten } : { end_point: daten });
			}
			await refreshConvoy();
			await calculateRoute({ reiterWechseln: false });
		} catch (e: unknown) {
			error = e instanceof Error ? e.message : 'Punkt konnte nicht geändert werden';
		} finally {
			diagnoseArbeitet = false;
		}
	}

	function punktVerschieben(punkt: ZufahrtPunkt) {
		if (punkt.vorschlag) void punktAendern(punkt, { lat: punkt.vorschlag.lat, lon: punkt.vorschlag.lon }, false);
	}

	function ausnahmeSetzen(punkt: ZufahrtPunkt) {
		void punktAendern(punkt, {}, true);
	}

	// Ausnahme wieder entfernen (Liste der Wegpunkte, Start/Ziel im Plan).
	async function ausnahmeEntfernen(art: 'start' | 'ziel' | 'wegpunkt', wpId?: string) {
		if (!selected) return;
		try {
			if (art === 'wegpunkt' && wpId) await convoysApi.updateWaypoint(selected.id, wpId, { zufahrt_ausnahme: false });
			else await convoysApi.update(selected.id, art === 'start' ? { start_zufahrt_ausnahme: false } : { ziel_zufahrt_ausnahme: false });
			await refreshConvoy();
		} catch {
			error = 'Ausnahme konnte nicht entfernt werden';
		}
	}

	// Brücken ohne Höhenangabe: Overpass, dauert — wie die Tankstellen im Hintergrund.
	// Ein Lauf zählt nur, solange kein neuerer begonnen hat oder der Verband
	// gewechselt wurde — sonst stünde „Suche läuft" am falschen Konvoi.
	let brueckenSuche = $state<'idle' | 'laeuft' | 'fehler'>('idle');
	// 503 mit Grund (eigene OpenStreetMap-Instanz baut neu) statt „nicht erreichbar".
	let brueckenSucheFehler = $state<string | null>(null);
	let brueckenLauf = 0;
	// Die Suche speichert an der Route und braucht deshalb Schreibrecht.
	// Wie `PUT /api/convoys/{id}`: ab Planer.
	const darfKonvoiStatus = $derived(['planer', 'admin'].includes($orgStore?.user_role ?? ''));
	const darfBrueckenSuchen = $derived($orgStore?.user_role !== 'beobachter');

	// ── Fahrtaufzeichnung ────────────────────────────────────────────
	// Schalten, ansehen und exportieren wie `GET …/fahrt`: Planer und Admin.
	// Löschen nur Admin. Knopf und Exporte gibt es, wenn aufgezeichnet wird
	// oder Punkte vorliegen (`fahrt_vorhanden` vom Server) — auch bei einem
	// Konvoi, der wieder in Planung steht.
	const darfFahrt = $derived(darfKonvoiStatus);

	// ── Konvoi teilen ─────────────────────────────────────────────────
	let zeigeTeilen = $state(false);
	let verschiebt = $state<{ id: string; name: string } | null>(null);
	/** Was der Server nach Teilen oder Verschieben zu sagen hat, etwa eine fehlende Spitze. */
	let gruppenHinweise = $state<string[]>([]);
	const darfTeilen = $derived(
		darfKonvoiStatus && !!selected && !istGruppe(selected) && selected.status !== 'completed' && selected.convoy_vehicles.length >= 2
	);
	/** Wohin ein Fahrzeug des gewählten Konvois wechseln kann: Stamm und Gruppen, ohne ihn selbst. */
	const andereGruppen = $derived(
		darfKonvoiStatus && selected && selected.status !== 'completed'
			? familie(convoyList, selected.id).filter((k) => k.id !== selected!.id && k.status !== 'completed')
			: []
	);

	// ── Geplante Teilungen (services/geplante_teilung.py) ─────────────
	/** Am Stamm alle, an einer Gruppe ihre eigene. */
	let teilungen = $state.raw<Teilung[]>([]);
	let gruppenRouten = $state.raw<{ id: string; geojson: Geometry }[]>([]);
	let plantTeilung = $state<{ wegpunkt: Waypoint; teilung?: Teilung } | null>(null);
	let teiltGeplant = $state<Teilung | null>(null);
	const darfTeilungPlanen = $derived(
		darfKonvoiStatus && !!selected && !istGruppe(selected) && !selected.teilung_geplant && selected.status !== 'completed',
	);
	const eigeneTeilung = $derived(selected?.teilung_geplant ? teilungen.find((t) => t.gruppe_id === selected!.id) : undefined);
	const amStamm = $derived(teilungen.filter((t) => t.stamm_id === selected?.id));
	const anWegpunkt = (id: string) => amStamm.filter((t) => t.wegpunkt_id === id);
	const zurueckAn = (id: string) => amStamm.filter((t) => t.treffpunkt_id === id);
	const vorgemerkt = (vehicleId: string) => amStamm.filter((t) => !t.geteilt_at && t.fahrzeuge.includes(vehicleId));
	const gruppenGeojson = $derived<FeatureCollection | null>(gruppenRouten.length ? {
		type: 'FeatureCollection',
		features: gruppenRouten.map((g, i) => ({
			type: 'Feature', geometry: g.geojson, properties: { farbe: GRUPPEN_FARBEN[i % GRUPPEN_FARBEN.length] },
		})),
	} : null);
	const gruppenFarbe = (id: string) => {
		const i = gruppenRouten.findIndex((g) => g.id === id);
		return i < 0 ? undefined : GRUPPEN_FARBEN[i % GRUPPEN_FARBEN.length];
	};

	let teilungenLauf = 0;
	async function teilungenLaden() {
		const k = selected;
		const lauf = ++teilungenLauf;
		if (!k || !hatTeilung(convoyList, k.id)) { teilungen = []; gruppenRouten = []; return; }
		try {
			const liste = await convoysApi.teilungen(k.id);
			if (lauf !== teilungenLauf || !Array.isArray(liste)) return;
			teilungen = liste;
			const andere = [...new Set(liste.flatMap((t) => [t.stamm_id, t.gruppe_id]))].filter((id) => id !== k.id);
			const routen = await Promise.all(andere.map(async (id) => {
				try { return { id, geojson: (await convoysApi.getRoute(id))?.geojson }; } catch { return { id, geojson: null }; }
			}));
			if (lauf === teilungenLauf) gruppenRouten = routen.filter((r): r is { id: string; geojson: Geometry } => !!r.geojson);
		} catch { /* die Planung geht auch ohne die Anzeige */ }
	}

	/** Nach jeder Änderung: der Konvoi zuerst (er kennt den Treffpunkt), dann die Gruppen. */
	async function nachPlanen() {
		plantTeilung = null;
		await loadData();
		try { await refreshConvoy(); } catch { /* unten steht der Fehler der Berechnung */ }
		if (selected?.start_point && selected.end_point) await calculateRoute({ reiterWechseln: false });
	}

	/** Strecken der Gruppen rechnen, deren Anfang oder Ende sich bewegt hat. */
	async function gruppenRechnen(stammId: string) {
		if (!hatTeilung(convoyList, stammId)) return;
		const gescheitert: string[] = [];
		let veraltet: Teilung[];
		// Auch eine Gruppe, die schon fährt: Ihr Treffpunkt kann sich verschoben haben.
		try { veraltet = (await convoysApi.teilungen(stammId)).filter((t) => t.route_veraltet && !t.zusammengefuehrt_at); }
		catch {
			if (selected?.id === stammId) error = 'Die Strecken der Gruppen konnten nicht berechnet werden – bitte „Route berechnen“ noch einmal.';
			return;
		}
		for (const t of veraltet) {
			try { await convoysApi.calculateRoute(t.gruppe_id); }
			catch (e) { gescheitert.push(`Route von „${t.name}“: ${e instanceof Error ? e.message : 'fehlgeschlagen'}`); }
		}
		if (veraltet.length) {
			// Mit den Strecken der Gruppen steht fest, wer am Treffpunkt wartet.
			try {
				await loadData();
				if (selected?.id === stammId) { await refreshConvoy(); void halteNeuBewerten(stammId); }
			} catch { /* die Strecken stehen, die Anzeige kommt mit dem nächsten Laden */ }
		}
		if (gescheitert.length && selected?.id === stammId) error = gescheitert.join(' ');
	}

	async function teilungEntfernen(t: Teilung) {
		if (!selected || !confirm(`Teilung „${t.name}" entfernen? Die geplante Strecke der Gruppe geht verloren, der Konvoi bleibt.`)) return;
		try {
			await convoysApi.teilungEntfernen(t.stamm_id, t.id);
			await loadData();
			await refreshConvoy();
		} catch (e) {
			error = e instanceof Error && e.message ? e.message : 'Teilung konnte nicht entfernt werden';
		}
	}

	async function teilungZurueck(t: Teilung) {
		if (nimmtZurueck || !confirm(`Teilung „${t.name}" zurücknehmen? Die Fahrzeuge stehen wieder im Konvoi, die Gruppe ist wieder nur geplant.`)) return;
		nimmtZurueck = true;
		try {
			const antwort = await convoysApi.teilungRueckgaengig(t.stamm_id, t.id);
			await zumStamm(antwort.konvoi, antwort.hinweise);
		} catch (e) {
			error = e instanceof Error && e.message ? e.message : 'Rückgängig ging nicht';
		} finally {
			nimmtZurueck = false;
		}
	}

	/** Der Server hat geteilt oder zusammengeführt. Nur die Familie des gewählten Konvois lädt sich neu. */
	async function nachAutomatik(staemme: string[]) {
		await loadData();
		const id = selected?.id;
		if (!id || !staemme.includes(selected!.parent_convoy_id ?? id)) return;
		try {
			await refreshConvoy();
			await loadStoredRoute(id);
		} catch { /* der nächste Klick lädt neu */ }
	}

	async function autoTeilenSetzen(schalter: HTMLInputElement) {
		const k = selected;
		if (!k) return;
		const an = schalter.checked;
		try {
			const neu = await convoysApi.update(k.id, { auto_teilen: an });
			konvoiFelderSetzen(k.id, { auto_teilen: neu.auto_teilen });
		} catch (e) {
			schalter.checked = !an;
			error = e instanceof Error && e.message ? e.message : 'Einstellung konnte nicht gespeichert werden';
		}
	}

	async function nachGeplantTeilen(gruppe: Convoy, hinweise: string[]) {
		teiltGeplant = null;
		await loadData();
		selectConvoy(convoyList.find((c) => c.id === gruppe.id) ?? gruppe);
		gruppenHinweise = hinweise;
		// Die Strecke setzt der Server zusammen; nur ohne geplante Route fehlt sie.
		try { if (!(await convoysApi.getRoute(gruppe.id))) await calculateRoute(); } catch { /* der Reiter Route zeigt es */ }
	}

	// ── Gruppen zusammenführen ────────────────────────────────────────
	/** `fahrzeug`: Aufgegangen, weil jemand es in den Stamm verschieben wollte. */
	let fuehrtZusammen = $state<{ fahrzeug?: { id: string; name: string } } | null>(null);
	let nimmtZurueck = $state(false);
	/** Damit „wieder trennen" verschwindet, wenn seine Stunde um ist. */
	let uhr = $state(Date.now());
	$effect(() => {
		const takt = setInterval(() => (uhr = Date.now()), 30_000);
		return () => clearInterval(takt);
	});
	const stammKonvoi = $derived(selected ? familie(convoyList, selected.id).find((k) => !istGruppe(k)) : undefined);
	/** Was sich zurückholen lässt: an der Gruppe nur sie selbst, am Stamm alle. */
	const offeneGruppen = $derived(
		darfKonvoiStatus && selected && stammKonvoi && stammKonvoi.status !== 'completed'
			? familie(convoyList, selected.id).filter((k) => istGruppe(k) && k.status !== 'completed'
				&& (k.id === selected!.id || !istGruppe(selected!)) && k.convoy_vehicles.length > 0)
			: []
	);
	const ruecknehmbare = $derived(
		darfKonvoiStatus && selected
			? familie(convoyList, selected.id).filter((k) => istGruppe(k) && ruecknehmbar(k, uhr)
				&& (k.id === selected!.id || !istGruppe(selected!)))
			: []
	);

	async function zumStamm(stamm: Convoy, hinweise: string[]) {
		await loadData();
		selectConvoy(convoyList.find((c) => c.id === stamm.id) ?? stamm);
		gruppenHinweise = hinweise;
	}

	async function nachZusammenfuehren(stamm: Convoy, hinweise: string[]) {
		fuehrtZusammen = null;
		await zumStamm(stamm, hinweise);
		// Wie beim Teilen: Scheitert die Route, bleibt es beim Zusammenführen.
		await calculateRoute();
	}

	async function zuruecknehmen(gruppe: Convoy) {
		if (nimmtZurueck || !confirm(`„${gruppe.name}" wieder als eigene Gruppe führen? Ziel, Wegpunkte, Route und Marschfolge gelten wie vor dem Zusammenführen.`)) return;
		nimmtZurueck = true;
		try {
			const antwort = await convoysApi.zusammenfuehrenRueckgaengig(gruppe.id);
			await zumStamm(antwort.konvoi, antwort.hinweise);
		} catch (e) {
			error = e instanceof Error && e.message ? e.message : 'Rückgängig ging nicht';
		} finally {
			nimmtZurueck = false;
		}
	}

	async function nachTeilen(gruppe: Convoy, hinweise: string[]) {
		zeigeTeilen = false;
		await loadData();
		if (!convoyList.some((c) => c.id === gruppe.id)) convoyList = [...convoyList, gruppe];
		selectConvoy(convoyList.find((c) => c.id === gruppe.id)!);
		gruppenHinweise = hinweise;
		// Scheitert die Route, bleibt die Gruppe; die Meldung zeigt `calculateRoute` selbst.
		await calculateRoute();
	}

	async function nachVerschieben(hinweise: string[]) {
		verschiebt = null;
		gruppenHinweise = hinweise;
		await loadData();
		try { await refreshConvoy(); } catch { error = 'Fehler beim Laden'; }
	}
	const fahrtKnopf = $derived(
		darfFahrt && !!selected && (!!selected.fahrt_aufzeichnen || !!selected.fahrt_vorhanden || zeigeFahrt),
	);
	// ── Linksabbieger meiden (services/linksabbieger.py) ──────────────
	/** Einmal nach dem Meiden oder Zulassen gezeigt; jede andere Berechnung leert ihn. */
	let linksUnterschied = $state('');
	let kreuzungenSpeichern = $state(false);
	async function kreuzungenSetzen(liste: KreuzungPunkt[]) {
		if (!selected) return;
		const id = selected.id;
		const vorher = route ? { m: route.distance_m ?? 0, s: route.duration_s ?? 0 } : null;
		kreuzungenSpeichern = true;
		try {
			const antwort = await convoysApi.update(id, { gemiedene_kreuzungen: liste });
			konvoiFelderSetzen(id, { gemiedene_kreuzungen: antwort?.gemiedene_kreuzungen ?? liste });
			// Inzwischen ein anderer Konvoi gewählt: dessen Route bleibt, wie sie ist.
			// Der Punkt ist gespeichert und gilt bei der nächsten Berechnung von `id`.
			if (selected?.id !== id) return;
			const neu = await calculateRoute({ reiterWechseln: false });
			if (neu && vorher && route && selected?.id === id) {
				linksUnterschied = unterschiedText(vorher, { m: route.distance_m ?? 0, s: route.duration_s ?? 0 });
			}
		} catch (e) {
			error = e instanceof Error ? e.message : 'Kreuzung konnte nicht gespeichert werden';
		} finally {
			kreuzungenSpeichern = false;
		}
	}
	function kreuzungMeiden(e: LinksabbiegerEntry) {
		const bisher = selected?.gemiedene_kreuzungen ?? [];
		void kreuzungenSetzen([...bisher, { lat: e.lat, lon: e.lon, name: e.strasse }]);
	}
	function kreuzungZulassen(p: KreuzungPunkt) {
		const bisher = selected?.gemiedene_kreuzungen ?? [];
		void kreuzungenSetzen(bisher.filter((q) => q !== p && !(q.lat === p.lat && q.lon === p.lon)));
	}

	/** Einen Konvoi in der Liste ändern; `selected` nur, wenn er noch gewählt ist. */
	function konvoiFelderSetzen(id: string, felder: Partial<Convoy>) {
		convoyList = convoyList.map((x) => (x.id === id ? { ...x, ...felder } : x));
		convoys.set(convoyList);
		if (selected?.id === id) konvoiStatusGeaendert({ ...selected, ...felder });
	}
	let fahrtSchaltet = $state(false);
	async function fahrtAufzeichnenSetzen(schalter: HTMLInputElement) {
		if (!selected) return;
		// Vor dem Warten festhalten: wechselt die Auswahl währenddessen, gilt die
		// Antwort trotzdem dem Konvoi, an dem geschaltet wurde.
		const id = selected.id;
		const an = schalter.checked;
		fahrtSchaltet = true;
		try {
			const antwort = await convoysApi.update(id, { fahrt_aufzeichnen: an });
			konvoiFelderSetzen(id, {
				fahrt_aufzeichnen: an,
				...(antwort?.fahrt_vorhanden !== undefined ? { fahrt_vorhanden: antwort.fahrt_vorhanden } : {}),
			});
		} catch (e) {
			// Der Haken zeigt, was gilt — nicht den abgelehnten Wunsch.
			schalter.checked = !an;
			error = e instanceof Error ? e.message : 'Fahrtaufzeichnung konnte nicht geändert werden';
		} finally {
			fahrtSchaltet = false;
		}
	}
	async function fahrtUmschalten() {
		if (zeigeFahrt) { zeigeFahrt = false; return; }
		if (!selected) return;
		try {
			fahrt = await fahrtApi.fahrt(selected.id);
			zeigeFahrt = true;
		} catch {
			error = 'Gefahrene Strecke konnte nicht geladen werden';
		}
	}
	async function fahrtLoeschen() {
		if (!selected) return;
		if (!confirm(`Aufzeichnung von „${selected.name}" löschen? Gefahrene Strecken und Plan zur Fahrt gehen verloren.`)) return;
		const id = selected.id;
		try {
			await fahrtApi.fahrtLoeschen(id);
			fahrt = null;
			zeigeFahrt = false;
			konvoiFelderSetzen(id, { fahrt_vorhanden: false });
		} catch (e) {
			error = e instanceof Error ? e.message : 'Aufzeichnung konnte nicht gelöscht werden';
		}
	}
	function brueckenSucheZuruecksetzen() {
		brueckenLauf++;
		brueckenSuche = 'idle';
		brueckenSucheFehler = null;
	}
	async function sucheBruecken(convoyId: string) {
		if (!darfBrueckenSuchen) return;
		const lauf = ++brueckenLauf;
		brueckenSuche = 'laeuft';
		brueckenSucheFehler = null;
		try {
			const ergebnis = await convoysApi.findBridges(convoyId);
			if (lauf !== brueckenLauf) return;
			if (get(activeConvoy)?.id === convoyId && route) route = { ...route, bruecken: ergebnis };
			brueckenSuche = 'idle';
		} catch (e) {
			if (lauf !== brueckenLauf) return;
			brueckenSuche = 'fehler';
			brueckenSucheFehler = e instanceof ApiError && e.status === 503 && e.detail ? e.detail : null;
		}
	}

	// ── Autobahnbaustellen (services/baustellen.py) ──────────────────
	let baustellenSuche = $state<'idle' | 'laeuft' | 'fehler'>('idle');
	let baustellenLauf = 0;
	/** Heutige Fahrzeuge und Startzeit gegen die, mit denen geprüft wurde. */
	const baustellenVeraltet = $derived.by(() => {
		if (!route?.baustellen || !selected) return false;
		// Ein eben bearbeitetes Fahrzeug steht im Pool, der Verband hält noch die alte Fassung.
		const fahrzeuge = selected.convoy_vehicles.map((cv) => allVehicles.find((v) => v.id === cv.vehicle.id) ?? cv.vehicle);
		return istVeraltet(route.baustellen, verbandsmasse(fahrzeuge), selected.start_time);
	});
	async function pruefeBaustellen(convoyId: string) {
		if (!darfBrueckenSuchen) return;
		const lauf = ++baustellenLauf;
		baustellenSuche = 'laeuft';
		try {
			const ergebnis = await convoysApi.checkRoadworks(convoyId);
			if (lauf !== baustellenLauf) return;
			if (get(activeConvoy)?.id === convoyId && route) route = { ...route, baustellen: ergebnis };
			baustellenSuche = 'idle';
		} catch {
			if (lauf === baustellenLauf) baustellenSuche = 'fehler';
		}
	}

	async function loadFuelStationsInBackground(convoyId: string, pos: { lat: number; lon: number }) {
		fuelStationsLoading = true;
		try {
			fuelStations = await convoysApi.findFuelStations(convoyId, pos.lat, pos.lon, 8000);
			showFuelStations = fuelStations.length > 0;
		} catch { /* non-critical */ }
		finally { fuelStationsLoading = false; }
	}

	// Route-Koordinaten für die Sperrungsabfrage entlang des Korridors
	function routeCoordinates(): number[][] | null {
		const g = routeGeojson;
		if (!g) return null;
		if (g.type === 'LineString') return g.coordinates as number[][];
		if (g.type === 'MultiLineString') return (g.coordinates as number[][][]).flat();
		return null;
	}

	async function fetchClosures(): Promise<FeatureCollection> {
		const coords = routeCoordinates();
		if (coords && coords.length >= 2) {
			// Entlang der gesamten Route suchen, nicht nur um den Startpunkt
			return await overpassApi.getClosuresForRoute(coords) as unknown as FeatureCollection;
		}
		const lat = selected?.start_point?.lat ?? mapCenter[0];
		const lon = selected?.start_point?.lon ?? mapCenter[1];
		return await overpassApi.getClosures(lat, lon, 25000) as unknown as FeatureCollection;
	}

	async function loadClosuresInBackground() {
		try {
			closures = await fetchClosures();
			showClosures = closures.features.length > 0;
		} catch { /* closures optional */ }
	}

	// ── Live-Verkehrslage (HERE/TomTom) ──────────────────────────────
	async function loadFlowProvider() {
		try {
			flowProvider = (await trafficApi.flowStatus()).provider;
		} catch { flowProvider = null; }
	}

	async function fetchFlow(): Promise<FeatureCollection> {
		const coords = routeCoordinates();
		if (!coords || coords.length < 2) return { type: 'FeatureCollection', features: [] };
		return await trafficApi.getFlowForRoute(coords) as unknown as FeatureCollection;
	}

	async function loadFlowInBackground() {
		if (!flowProvider) return; // nur wenn ein Anbieter-Key konfiguriert ist
		try {
			flow = await fetchFlow();
			showFlow = flow.features.length > 0;
		} catch { /* Verkehrslage optional */ }
	}

	async function toggleFlow() {
		if (flow && showFlow) { showFlow = false; return; }
		showFlow = false;
		try {
			flow = await fetchFlow();
			showFlow = true;
		} catch { error = 'Verkehrslage nicht verfügbar'; }
	}

	// ── Fuel stations ────────────────────────────────────────────────
	async function searchFuelStations() {
		if (!selected || !route?.fuel_analysis?.fuel_stop_position) return;
		fuelStationsLoading = true;
		showFuelStations = false;
		try {
			const { lat, lon } = route.fuel_analysis.fuel_stop_position;
			fuelStations = await convoysApi.findFuelStations(selected.id, lat, lon, 5000);
			showFuelStations = true;
		} catch { error = 'Tankstellensuche fehlgeschlagen'; }
		finally { fuelStationsLoading = false; }
	}

	async function addFuelStopWaypoint(station: FuelStation) {
		if (!selected || !route?.fuel_analysis) return;
		const fa = route.fuel_analysis;
		const stopKm = fa.fuel_stop_km ?? 0;
		const holdMin = fa.recommended_stop_duration_min ?? 15;
		await convoysApi.createWaypoint(selected.id, {
			name: station.name,
			type: 'technical_stop',
			halt_purpose: 'fuel',
			lat: station.lat,
			lon: station.lon,
			hold_duration_min: holdMin,
			// Ans Ende gehängt, aber noch ohne Platz: der Stopp liegt mitten auf
			// der Strecke, und `order_index` sagt hier nur „zuletzt angelegt".
			// Die folgende Berechnung ordnet ihn entlang der Route ein.
			order_index: selected.waypoints.length,
			pending_placement: true,
			notes: `Tankstopp bei km ${stopKm} – ${station.brand ?? station.name}${station.opening_hours ? ' · ' + station.opening_hours : ''}`,
		});
		showFuelStations = false;
		fuelStations = [];
		await refreshConvoy();
		await calculateRoute();
	}

	async function doImport() {
		if (!importFile || !selected) return;
		const ext = importFile.name.split('.').pop()?.toLowerCase();
		const format = ext === 'gpx' ? 'gpx' : 'geojson';
		importing = true;
		importResult = null;
		importError = '';
		try {
			importResult = await convoysApi.importFile(selected.id, format, importFile, importMode);
			await refreshConvoy();
			if (importResult.route_stored) {
				await calculateRoute();
			}
		} catch (e: unknown) {
			importError = e instanceof Error ? e.message : 'Import fehlgeschlagen';
		} finally {
			importing = false;
			importFile = null;
			if (importFileInput) importFileInput.value = '';
		}
	}

	const HALT_ICON: Record<string, string> = { tech: '🔧', break: '☕', daily_rest: '🛏' };
	const HALT_LABEL: Record<string, string> = { tech: 'TH', break: 'Lenkpause', daily_rest: 'Tagesruhezeit' };
	const HALT_TAG: Record<string, string> = {
		tech: 'WOLKE',
		break: 'Lenkzeitunterbrechung',
		daily_rest: 'Fahrerwechsel / Tagesruhe'
	};
	const HALT_TAG_CLASS: Record<string, string> = {
		tech: 'th-tag',
		break: 'th-break-tag',
		daily_rest: 'th-rest-tag'
	};
	const HALT_NAME: Record<string, string> = { tech: 'Technischer Halt', break: 'Lenkpause', daily_rest: 'Tagesruhezeit' };

	function formatHaltDuration(min: number): string {
		if (min < 60) return `${min} min`;
		const h = Math.floor(min / 60);
		const m = min % 60;
		return m ? `${h} h ${m} min` : `${h} h`;
	}

	function formatDriveTime(seconds: number): string {
		const total = Math.round(seconds / 60);
		return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')} h`;
	}

	async function addTHStopWaypoint(halt: import('$lib/api').DurationHalt) {
		if (!selected) return;
		try {
			await convoysApi.createWaypoint(selected.id, {
				// Ohne Kilometer: der gälte nur für die Route von jetzt und stünde
				// nach jeder Umplanung falsch im Namen.
				name: HALT_NAME[halt.kind] ?? 'Technischer Halt',
				type: 'technical_stop',
				halt_purpose: halt.is_rest ? 'rest' : null,
				lat: halt.stop_position?.lat ?? null,
				lon: halt.stop_position?.lon ?? null,
				hold_duration_min: halt.duration_min,
				// Wie beim Tankstopp: angehängt, aber noch nicht einsortiert.
				order_index: selected.waypoints.length,
				pending_placement: true,
				// Herkunft: solange niemand ihn ändert, darf „Halte neu verteilen"
				// ihn nach einer neuen Route ersetzen.
				vorschlag_art: halt.kind,
			});
			await refreshConvoy();
		} catch { error = 'Fehler beim Hinzufügen des Halts'; }
	}

	/** „Hier halten": ein gewöhnlicher geplanter Halt am Rastplatz, kein Vorschlag —
	 *  er gehört dem Menschen, „Halte neu verteilen" fasst ihn nicht an. */
	async function addRastplatzHalt(halt: import('$lib/api').DurationHalt, platz: import('$lib/api').RastplatzVorschlag) {
		if (!selected) return;
		try {
			await convoysApi.createWaypoint(selected.id, {
				name: platz.name,
				type: 'technical_stop',
				halt_purpose: halt.is_rest ? 'rest' : null,
				lat: platz.lat,
				lon: platz.lon,
				hold_duration_min: halt.duration_min,
				order_index: selected.waypoints.length,
				pending_placement: true,
			});
			await refreshConvoy();
		} catch { error = 'Fehler beim Hinzufügen des Halts'; }
	}

	let neuVerteilenLaeuft = $state(false);
	async function halteNeuVerteilen() {
		if (!selected) return;
		neuVerteilenLaeuft = true;
		try {
			await convoysApi.halteNeuVerteilen(selected.id);
			await refreshConvoy();
			// Die neuen Halte hängen am Listenende; die Berechnung sortiert sie ein.
			await calculateRoute({ reiterWechseln: false });
		} catch { error = 'Halte konnten nicht neu verteilt werden'; }
		finally { neuVerteilenLaeuft = false; }
	}

	const veralteteHalte = $derived(new Set(route?.fuel_analysis?.neu_verteilen?.veraltet ?? []));

	// ── Closures ─────────────────────────────────────────────────────
	async function toggleClosures() {
		if (closures && showClosures) { showClosures = false; return; }
		showClosures = false;
		error = '';
		try {
			closures = await fetchClosures();
			showClosures = true;
		} catch { error = 'Sperrungsdaten nicht verfügbar'; }
	}

	// ── Helpers ─────────────────────────────────────────────────────
	function formatDuration(s: number | null) {
		if (!s) return '–';
		const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
		return h > 0 ? `${h} h ${m} min` : `${m} min`;
	}
	function formatTime(iso: string | null) {
		if (!iso) return '–';
		return new Date(iso).toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });
	}
	function kwAktion(typ?: string) {
		if (typ === 'abmelden') return 'Abmelden';
		if (typ === 'convoy_anmeldung') return 'Convoy Anmeldung';
		return 'Anmelden';
	}
	// Zusatzkanäle der Leitstelle: per Tap/Klick auf die Zeile aufklappbar
	// (funktioniert auf Touch-Geräten, wo es kein Hover gibt). Nur bei
	// Anmelde-Einträgen relevant. Separater Zustand je Tabelle.
	let kwExpanded = $state<number | null>(null);
	let kwBefehlExpanded = $state<number | null>(null);
	function kwHasZusatz(kw: KanalwechselEntry): boolean {
		return !!kw.zusatz_kanaele?.length && kw.typ !== 'abmelden';
	}
	async function logout() {
		const slug = (page.params as Record<string, string>).slug;
		await orgStore.logout();
		goto(`/o/${slug}/login`);
	}

	let assignedIds = $derived(new Set(selected?.convoy_vehicles.map(cv => cv.vehicle.id) ?? []));

	// Marschbefehl edit form (Export tab)
	// Freitextfelder des Marschbefehls nach FwDV 100, Anlage 4 (Migration 0076).
	// Laden und Speichern gehen über diese Liste; ein geleertes Feld geht als null
	// und wird im Backend gelöscht.
	const BEFEHL_FWDV = ['abgangsort', 'marschraum', 'karte', 'lage_eigene', 'kraefte', 'marschfuehrer', 'einzelgruppen_fuehrer', 'marschabstand', 'beleuchtung', 'marschueberwachung', 'besonderes', 'verpflegung', 'betriebsstoff', 'instandsetzung', 'aerztliche_versorgung', 'verbindungen', 'platz_fuehrung', 'verteiler', 'unterschrift_name', 'unterschrift_dienststellung'] as const;
	type BefehlFwdv = (typeof BEFEHL_FWDV)[number];
	const leereFwdv = () => Object.fromEntries(BEFEHL_FWDV.map((k) => [k, ''])) as Record<BefehlFwdv, string>;
	let befehlForm = $state({ marschform:'', ablaufpunkt:'', ablaufzeit:'', ablaufführer:'', lage:'', auftrag:'', versorgung:'', funkgruppe:'', anlagen:'', ...leereFwdv() });
	let befehlSaving = $state(false);
	let befehlSaved = $state(false);
	let befehlError = $state('');

	// Format a date/timestamp as the local "YYYY-MM-DDTHH:mm" value a
	// datetime-local input expects. The input is timezone-naive and shows local
	// wall-clock time, so we must NOT use toISOString() directly (that yields UTC
	// and shifts the displayed time by the timezone offset).
	function toDatetimeLocal(value: string | Date): string {
		const d = new Date(value);
		return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
	}

	function nowLocalDatetime(): string {
		return toDatetimeLocal(new Date());
	}

	function openBefehlModal() {
		befehlError = '';
		// Suggest the current date/time as Ablaufzeit when none is set yet, so the
		// field isn't left empty (a marching order without an Ablaufzeit makes the
		// schedule meaningless).
		if (!befehlForm.ablaufzeit) befehlForm.ablaufzeit = nowLocalDatetime();
		showBefehlModal = true;
	}

	let befehlVon: string | undefined;
	$effect(() => {
		if (selected) {
			// Ein Nachladen im Hintergrund überschreibt nicht, was gerade jemand eintippt.
			if (selected.id === befehlVon && untrack(() => showBefehlModal)) return;
			befehlVon = selected.id;
			befehlForm = {
				marschform: selected.marschform ?? '',
				ablaufpunkt: selected.ablaufpunkt ?? '',
				ablaufzeit: selected.ablaufzeit ? toDatetimeLocal(selected.ablaufzeit) : '',
				ablaufführer: selected.ablaufführer ?? '',
				lage: selected.lage ?? '',
				auftrag: selected.auftrag ?? '',
				versorgung: selected.versorgung ?? '',
				funkgruppe: selected.funkgruppe ?? '',
				anlagen: selected.anlagen ?? '',
				...(Object.fromEntries(BEFEHL_FWDV.map((k) => [k, selected?.[k] ?? ''])) as Record<BefehlFwdv, string>),
			};
		}
	});

	// Mandatory fields for a usable marching order — without them whole sections
	// would be blank in the generated document.
	function validateBefehlForm(): string | null {
		const missing: string[] = [];
		if (!befehlForm.lage.trim()) missing.push('Gefahren- / Schadenlage');
		if (!befehlForm.auftrag.trim()) missing.push('Erhaltener Auftrag');
		if (!befehlForm.ablaufpunkt.trim()) missing.push('Ablaufpunkt');
		if (!befehlForm.ablaufzeit) missing.push('Ablaufzeit');
		return missing.length ? `Bitte ausfüllen: ${missing.join(', ')}` : null;
	}

	async function saveBefehlForm(): Promise<boolean> {
		if (!selected) return false;
		befehlError = '';
		const validationError = validateBefehlForm();
		if (validationError) { befehlError = validationError; return false; }
		befehlSaving = true;
		befehlSaved = false;
		try {
			await convoysApi.update(selected.id, {
				marschform: befehlForm.marschform || null,
				ablaufpunkt: befehlForm.ablaufpunkt || null,
				ablaufzeit: befehlForm.ablaufzeit || null,
				ablaufführer: befehlForm.ablaufführer || null,
				lage: befehlForm.lage || null,
				auftrag: befehlForm.auftrag || null,
				versorgung: befehlForm.versorgung || null,
				funkgruppe: befehlForm.funkgruppe || null,
				anlagen: befehlForm.anlagen || null,
				...Object.fromEntries(BEFEHL_FWDV.map((k) => [k, befehlForm[k].trim() || null])),
			});
			await refreshConvoy();
			befehlSaved = true;
			setTimeout(() => (befehlSaved = false), 2000);
			return true;
		} catch { befehlError = 'Speichern fehlgeschlagen'; return false; }
		finally { befehlSaving = false; }
	}

	$effect(() => {
    if (selected) {
      dndWaypoints = [...selected.waypoints].sort((a, b) => a.order_index - b.order_index);
      // No re-mapping here: the rows already carry a stable `id` (see
      // withVehicleIds), so sorting preserves object identity for dnd-action.
      dndConvoyVehicles = [...(selected.convoy_vehicles as DndConvoyVehicle[])]
        .sort((a, b) => a.position - b.position);
    }
  });
	async function downloadExport(format: 'gpx' | 'json' | 'pdf' | 'docx' | 'roadbook' | 'fahrt.gpx' | 'fahrtbericht.pdf') {
		if (!selected) return;
		try {
			const res = await fetch(`/api/convoys/${selected.id}/export/${format}`, {
				credentials: 'same-origin',
				headers: authHeaders(),
			});
			if (!res.ok) {
				// Die Meldung des Backends sagt mehr als der Statuscode — etwa
				// „Noch keine Route berechnet" beim Roadbook.
				const detail = await res.json().then((b) => b?.detail).catch(() => null);
				error = typeof detail === 'string' ? detail : `Export fehlgeschlagen (${res.status})`;
				return;
			}
			const blob = await res.blob();
			const url = URL.createObjectURL(blob);
			const a = document.createElement('a');
			a.href = url;
			a.download =
				format === 'roadbook' ? `Roadbook ${selected.name}.pdf`
				: format === 'docx' ? `Marschbefehl ${selected.name}.docx`
				: format === 'fahrt.gpx' ? `Fahrt ${selected.name}.gpx`
				: format === 'fahrtbericht.pdf' ? `Fahrtbericht ${selected.name}.pdf`
				: `${selected.name}.${format}`;
			document.body.appendChild(a);
			a.click();
			document.body.removeChild(a);
			URL.revokeObjectURL(url);
		} catch { error = 'Export fehlgeschlagen'; }
	}

	const WP_TYPE_LABELS: Record<string, string> = {
		waypoint: 'Wegpunkt', stop: 'Halt',
		checkpoint: 'Kontrollpunkt', technical_stop: 'Techn. Halt',
	};
	const STATUS_LABELS: Record<string, string> = {
		planned: 'Geplant', en_route: 'Unterwegs',
		arrived: 'Angekommen', delayed: 'Verspätung',
	};
	const STATUS_COLORS: Record<string, string> = {
		planned: '#95a5a6', en_route: '#3498db',
		arrived: '#27ae60', delayed: '#E23D28',
	};
</script>

<div class="app" class:sidebar-open={sidebarOpen}>
	<!-- ── Mobile top bar (hidden on desktop via CSS) ── -->
	<div class="topbar">
		<button class="hamburger" onclick={() => (sidebarOpen = !sidebarOpen)} aria-expanded={sidebarOpen} aria-controls="sidebar" aria-label="Menü">☰</button>
		<span class="topbar-name">{selected?.name ?? 'ConvoyPlan'}</span>
		<div class="topbar-actions" data-tour="map-actions-mobile">
			<button class="btn-map" class:active={$mapMode === 'set-start'} onclick={() => mapMode.set($mapMode === 'set-start' ? 'idle' : 'set-start')} aria-label="Startpunkt setzen">📍</button>
			<button class="btn-map" class:active={$mapMode === 'set-end'} onclick={() => mapMode.set($mapMode === 'set-end' ? 'idle' : 'set-end')} aria-label="Zielpunkt setzen">🏁</button>
			<button class="btn-map" class:active={$mapMode === 'add-waypoint'} onclick={() => mapMode.set($mapMode === 'add-waypoint' ? 'idle' : 'add-waypoint')} aria-label="Wegpunkt hinzufügen">➕</button>
		</div>
	</div>

	<!-- ── Sidebar backdrop (mobile only, shown when sidebar is open) ── -->
	{#if sidebarOpen}
		<button class="sidebar-backdrop" onclick={() => (sidebarOpen = false)} aria-label="Menü schließen"></button>
	{/if}

	<!-- ── Sidebar ──────────────────────────────────────────────────── -->
	<aside id="sidebar" class="sidebar" class:open={sidebarOpen}>
		<div class="sidebar-header">
			<div class="logo-wrap saison-deko"><AppLogo width={null} /></div>
			<div style="display:flex;align-items:center;gap:.5rem">
				{#if $orgStore?.user_role === 'admin'}
					<a href="/o/{(page.params as Record<string, string>).slug}/admin" class="admin-link" data-tour="admin-link">⚙ Admin</a>
				{/if}
				<button class="logout-btn" onclick={logout} title="Abmelden">✕</button>
			</div>
		</div>

		{#if demoSession}
			<div class="demo-banner" data-tour="demo-banner">
				<span>{demoResumed ? 'Demo-Sitzung fortgesetzt' : 'Demo-Sitzung'}{#if demoExpiresAt}&nbsp;· Läuft ab {demoExpiresAt.toLocaleString('de-DE', { day:'2-digit', month:'2-digit', hour:'2-digit', minute:'2-digit' })} Uhr{/if}</span>
				<a href="https://convoyplan.de/#kontakt" target="_blank" rel="noopener" class="demo-banner-link">Vollversion anfragen →</a>
			</div>
		{/if}

		<!-- Convoy-Selektor -->
		<div class="convoy-selector" data-tour="convoy-selector" use:kontextmenue={verbandEintraege}>
			<select onchange={(e) => { const c = convoyList.find(x => x.id === (e.target as HTMLSelectElement).value); if (c) selectConvoy(c); }}>
				{#if convoyList.length === 0}<option value="">Kein Marschverband</option>{/if}
				{#each eingerueckt(convoyList) as { konvoi: c, tiefe } (c.id)}
					<option value={c.id} selected={selected?.id === c.id}>
						{'  '.repeat(tiefe)}{c.parent_convoy_id ? '↳ ' : ''}{c.name}{c.zusammengefuehrt_at ? ' (zusammengeführt)' : c.teilung_geplant ? ' (geplant)' : ''}
					</option>
				{/each}
			</select>
			<button class="btn-small" onclick={() => (showConvoyForm = true)}>+ Neu</button>
		</div>

		<!-- Alle Konvois, nicht nur der gewählte: vergessen wird gerade der andere. -->
		<AbmarschHinweis
			konvois={convoyList}
			darf={darfKonvoiStatus}
			onchange={(c) => konvoiFelderSetzen(c.id, { status: c.status, start_time: c.start_time, auto_aktivieren: c.auto_aktivieren })}
		/>

		<TeilungHinweis
			an={darfKonvoiStatus && convoyList.some((k) => k.teilung_geplant || (istGruppe(k) && (k.status !== 'completed' || ruecknehmbar(k, uhr))))}
			istAdmin={$orgStore?.user_role === 'admin'}
			onGeteilt={nachGeplantTeilen}
			onZusammengefuehrt={nachZusammenfuehren}
			onZurueck={zumStamm}
			onVonSelbst={nachAutomatik}
		/>

		{#if error}
			<div class="error-bar">
				<span>{error}</span>
				<button onclick={() => (error = '')}>✕</button>
			</div>
		{/if}
		{#if gruppenHinweise.length}
			<div class="gruppen-hinweise" role="status" data-testid="gruppen-hinweise">
				<ul>{#each gruppenHinweise as h}<li>{h}</li>{/each}</ul>
				<button onclick={() => (gruppenHinweise = [])} aria-label="Hinweise schließen">✕</button>
			</div>
		{/if}
		{#if routeDiagnose}
			<KeineVerbindung
				diagnose={routeDiagnose}
				arbeitet={diagnoseArbeitet || loading}
				darfAendern={darfRouteZiehen}
				onZeigen={(lat, lon) => zeigeStelle(lat, lon)}
				onVerschieben={punktVerschieben}
				onAusnahme={ausnahmeSetzen}
				onSchliessen={() => (routeDiagnose = null)}
			/>
		{/if}

		{#if wizardStep === 0}
			<!-- Primary planning tabs -->
			<div class="tabs">
				{#each [['convoy','Plan'],['route','Route'],['wegpunkte','Wegpunkte'],['zeitplan','Zeitplan']] as [tab, label]}
					<button class="tab" class:active={activeTab === tab} onclick={() => (activeTab = tab as typeof activeTab)}>{label}{#if tab === 'route'}<RouteHinweisMarke hinweise={routeHinweiseJetzt} />{/if}</button>
				{/each}
			</div>
			<!-- Zweite Reiterzeile: Fahrzeuge, Konto, Export -->
			<div class="tabs tabs-verwaltung">
				<button class="tab" class:active={activeTab === 'fahrzeuge'} onclick={() => (activeTab = 'fahrzeuge')}>Fahrzeuge</button>
				<button class="tab" class:active={activeTab === 'konto'} onclick={openKontoTab}>Konto</button>
				<button class="tab" class:active={activeTab === 'export'} onclick={() => (activeTab = 'export')}>Export</button>
			</div>

			<div class="tab-content">

				<!-- ── TAB: Plan ── -->
				{#if activeTab === 'convoy' && selected}
					<div class="section" data-tour="plan-params" use:kontextmenue={verbandEintraege}>
						<div class="section-header" style="margin-top:0">
							<span>Marschverband</span>
							<button class="btn-small" onclick={openEditConvoyForm}>✎ Bearbeiten</button>
						</div>
						{#if eigeneTeilung}
							<div class="teilung" data-testid="geplante-gruppe">
								<p>Diese Gruppe entsteht erst mit der Teilung. Fahrzeuge, Teilungs- und Treffpunkt änderst du im Konvoi; Halte und Strecke hier.</p>
								<button class="btn-small" onclick={() => { const s = convoyList.find((c) => c.id === eigeneTeilung!.stamm_id); if (s) selectConvoy(s); }}>Zum Konvoi</button>
							</div>
						{/if}
						{#if darfTeilen}
							<button class="btn-small teilen-knopf" onclick={() => (zeigeTeilen = true)}><span aria-hidden="true">⑂</span> Konvoi teilen</button>
						{/if}
						{#if offeneGruppen.length}
							<button class="btn-small teilen-knopf" onclick={() => (fuehrtZusammen = {})}><span aria-hidden="true">⑃</span> Gruppen zusammenführen</button>
						{/if}
						{#each ruecknehmbare as g (g.id)}
							<button class="btn-small teilen-knopf" disabled={nimmtZurueck} onclick={() => zuruecknehmen(g)}><span aria-hidden="true">↩</span> Rückgängig: „{g.name}“ wieder trennen</button>
						{/each}
						<p class="plan-kurz">
							{selected.start_time ? new Date(selected.start_time).toLocaleString('de-DE', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }) + ' Uhr' : 'Startzeit offen'}
							· {selected.speed_urban_kmh}/{selected.speed_rural_kmh} km/h
							· {ROUTENWAHL[selected.road_preference] ?? selected.road_preference}
							{#if selected.parent_convoy_id}<span class="tag-pill">{istGruppe(selected) ? 'Gruppe' : selected.teilung_geplant ? 'Geplante Gruppe' : 'Teilverband'}</span>{/if}
							{#if selected.zusammengefuehrt_at}· zusammengeführt am {new Date(selected.zusammengefuehrt_at).toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric' })}{/if}
						</p>
						<details class="plan-details">
							<summary>Alle Eckdaten</summary>
							<p><strong>Organisation:</strong> {selected.organization || organizations.find(o => o.id === selected?.organization_id)?.name || '–'}</p>
							<p><strong>Startzeit:</strong> {selected.start_time ? new Date(selected.start_time).toLocaleString('de-DE') : '–'}</p>
							<p><strong>Tempo:</strong> {selected.speed_urban_kmh} km/h (innerorts) / {selected.speed_rural_kmh} km/h (außerorts) · {ROUTENWAHL[selected.road_preference] ?? selected.road_preference}</p>
							<p><strong>Abstände:</strong> {selected.spacing_urban_m} m / {selected.spacing_rural_m} m / {selected.spacing_motorway_m} m (i/a/BAB)</p>
							{#if selected.marschform}<p><strong>Marschform:</strong> {({ geschlossener_verband:'Geschlossener Verband', einzelgruppen:'Einzelgruppen', individuell:'Individuelle Anreise' })[selected.marschform] ?? selected.marschform}</p>{/if}
							{#if selected.ablaufpunkt}<p><strong>Ablaufpunkt:</strong> {selected.ablaufpunkt}</p>{/if}
							{#if selected.ablaufführer}<p><strong>Ablaufführer:</strong> {selected.ablaufführer}</p>{/if}
							{#if selected.funkgruppe}<p><strong>Funkgruppe:</strong> {selected.funkgruppe}</p>{/if}
							{#if selected.lage}<details><summary><strong>Lage</strong></summary><p class="detail-text">{selected.lage}</p></details>{/if}
							{#if selected.auftrag}<details><summary><strong>Auftrag</strong></summary><p class="detail-text">{selected.auftrag}</p></details>{/if}
						</details>
					</div>
					{#if darfFahrt}
						<div class="fahrt-zeile">
							<label class="fahrt-schalter" title="Gefahrene Strecke jedes Fahrzeugs speichern, solange der Konvoi läuft. Wer fährt, sieht einen Hinweis.">
								<input
									type="checkbox"
									checked={!!selected.fahrt_aufzeichnen}
									disabled={fahrtSchaltet}
									onchange={(e) => fahrtAufzeichnenSetzen(e.currentTarget as HTMLInputElement)}
								/>
								Fahrt aufzeichnen
							</label>
							{#if fahrtKnopf}
								<button class="btn-map" class:active={zeigeFahrt} aria-pressed={zeigeFahrt} onclick={fahrtUmschalten}>🛣️ Gefahrene Strecke</button>
							{/if}
						</div>
						{#if zeigeFahrt && fahrt && fahrt.fahrzeuge.length === 0}
							<p class="hint">Noch keine Fahrt aufgezeichnet.</p>
						{/if}
					{/if}
					<div class="map-actions" data-tour="map-actions">
						<button class="btn-map" class:active={$mapMode === 'set-start'} onclick={() => mapMode.set($mapMode === 'set-start' ? 'idle' : 'set-start')}>📍 Start</button>
						<button class="btn-map" class:active={$mapMode === 'set-end'} onclick={() => mapMode.set($mapMode === 'set-end' ? 'idle' : 'set-end')}>🏁 Ziel</button>
						<button class="btn-map" class:active={$mapMode === 'add-waypoint'} onclick={() => mapMode.set($mapMode === 'add-waypoint' ? 'idle' : 'add-waypoint')}>➕ Wegpunkt</button>
					</div>
					{#if selected?.start_zufahrt_ausnahme || selected?.ziel_zufahrt_ausnahme}
						<p class="hint ausnahme-hinweis" data-testid="ausnahme-start-ziel">
							{#each [['start', 'Start', selected?.start_zufahrt_ausnahme], ['ziel', 'Ziel', selected?.ziel_zufahrt_ausnahme]] as [art, label, an]}
								{#if an}
									<span class="tag ausnahme" title="Zufahrt mit Sondergenehmigung: kürzester Weg hinein und hinaus">
										{label}: Ausnahme
										{#if darfRouteZiehen}<button class="tag-x" aria-label="Ausnahme für {label} entfernen" onclick={() => ausnahmeEntfernen(art as 'start' | 'ziel')}>✕</button>{/if}
									</span>
								{/if}
							{/each}
						</p>
					{/if}
					<details class="address-entry">
						<summary>⌨ Start/Ziel per Adresse eingeben</summary>
						<div class="address-entry-body">
							<span class="field-label">Startpunkt</span>
							<LocationSearch placeholder="Startadresse suchen…" onSelect={(lat, lon) => setEndpointFromAddress('start', lat, lon)} />
							<span class="field-label">Zielpunkt</span>
							<LocationSearch placeholder="Zieladresse suchen…" onSelect={(lat, lon) => setEndpointFromAddress('end', lat, lon)} />
						</div>
					</details>
					{#if $mapMode === 'add-waypoint'}
						<div class="wp-quick-form">
							<input placeholder="Name" bind:value={newWpForm.name} />
							<select bind:value={newWpForm.type}>
								<option value="waypoint">Wegpunkt</option>
								<option value="stop">Halt</option>
								<option value="checkpoint">Kontrollpunkt</option>
								<option value="technical_stop">Techn. Halt</option>
							</select>
							{#if newWpForm.type === 'technical_stop'}
								<select bind:value={newWpForm.halt_purpose}>
									<option value="">Grund wählen…</option>
									<option value="fuel">Tanken</option>
									<option value="rest">Pause</option>
									<option value="maintenance">Wartung</option>
									<option value="other">Sonstiges</option>
								</select>
							{/if}
							<HaltFestlegen bind:minuten={newWpForm.hold_duration_min} bind:abfahrt={newWpForm.abfahrt_fest} gesperrt={abfahrtGesperrt} />
							<p class="hint">Jetzt auf Karte klicken ↗</p>
						</div>
					{/if}
					<div class="route-actions" data-tour="route-actions">
						<button class="btn-primary" onclick={() => calculateRoute()} disabled={loading}>
							{loading ? 'Berechne…' : '🗺 Route berechnen'}
						</button>
						{#if route}
							<p class="route-info">{((route.distance_m ?? 0) / 1000).toFixed(1)} km · {formatDuration(route.duration_s)}</p>
							<button type="button" class="route-weiter" class:kritisch={routeHinweiseJetzt.kritisch} onclick={() => (activeTab = 'route')}>
								{routeHinweiseJetzt.anzahl === 0 ? 'Ergebnisse der Prüfung' : routeHinweiseJetzt.anzahl === 1 ? '⚠ 1 Hinweis zur Route' : `⚠ ${routeHinweiseJetzt.anzahl} Hinweise zur Route`} →
							</button>
						{/if}
					</div>

					<!-- V2: Teilverband -->
					<div class="section" style="margin-top:.75rem">
						<div class="section-header">
							<strong>Teilverbände</strong>
							<button class="btn-small" onclick={() => (showSubConvoyForm = !showSubConvoyForm)}>+ Neu</button>
						</div>
						{#if showSubConvoyForm}
							<form class="inline-form" onsubmit={async (e) => {
								e.preventDefault();
								if (!selected) return;
								await convoysApi.createSubConvoy(selected.id, { name: newConvoy.name, speed_urban_kmh: 40, speed_rural_kmh: 65 });
								await loadData();
								showSubConvoyForm = false;
								newConvoy = { ...newConvoy, name: '' };
							}}>
								<input placeholder="Name des Teilverbands *" bind:value={newConvoy.name} required />
								<button type="submit">Erstellen</button>
							</form>
						{/if}
						{#each convoyList.filter(c => c.parent_convoy_id === selected?.id) as sub}
							<div class="sub-convoy-item" onclick={() => selectConvoy(sub)} use:kontextmenue={() => [{ titel: sub.name }, { label: 'Öffnen', icon: '↳', aktion: () => selectConvoy(sub) }]}>
								↳ {sub.name}
							</div>
						{/each}
					</div>
				{/if}

				<!-- ── TAB: Route ── -->
				<!-- Was die Berechnung über die Strecke sagt. Liegt nicht mehr im Reiter
				     „Plan"; damit nichts davon übersehen wird, zählt die Marke am Reiter
				     ($lib/route/hinweise.ts), und nach der Berechnung geht es hierher,
				     sobald es etwas zu tun gibt. -->
				{#if activeTab === 'route' && selected}
					<div class="section">
						<div class="section-header" style="margin-top:0">
							<span>Route</span>
							<button class="btn-small" onclick={() => calculateRoute()} disabled={loading}>{loading ? 'Berechne…' : '↻ Neu berechnen'}</button>
						</div>
						{#if !route}
							<p class="hint">Noch keine Route berechnet. Start und Ziel setzen und im Reiter <strong>Plan</strong> auf „Route berechnen“.</p>
						{:else}
							<p class="route-info">{((route.distance_m ?? 0) / 1000).toFixed(1)} km · {formatDuration(route.duration_s)}</p>
							{#if route.fuel_analysis?.fuel_stop_needed && !fuelStopExists}
								{@const evStop = route.fuel_analysis.limiting_propulsion === 'electric'}
								<div class="fuel-warning">
									<p class="fuel-rec-title">{evStop ? '🔌 Ladestopp empfohlen' : '⛽ Tankstopp empfohlen'}</p>
									<p class="fuel-detail">
										<strong>{route.fuel_analysis.limiting_vehicle}</strong> erreicht das Ziel nicht ohne {evStop ? 'Nachladen' : 'Tanken'}:
										Reichweite <strong>{route.fuel_analysis.min_range_km} km</strong>,
										Routenlänge <strong>{route.fuel_analysis.route_distance_km} km</strong>.
									</p>
									<p class="fuel-detail">
										Empfohlener Stopp bei ca. <strong>km {route.fuel_analysis.fuel_stop_km}</strong>
										(80 % der Reichweite als Sicherheitspuffer) —
										geplante Haltezeit <strong>{route.fuel_analysis.recommended_stop_duration_min} min</strong>
										({selected?.convoy_vehicles.length ?? '?'} KFZ →
										{Math.ceil((selected?.convoy_vehicles.length ?? 1) / 3)} × 15 min).
									</p>
									{#if route.fuel_analysis.has_default_values}
										<p class="fuel-defaults-note">
											ℹ {route.fuel_analysis.vehicles_without_data === 1 ? '1 Fahrzeug' : `${route.fuel_analysis.vehicles_without_data} Fahrzeuge`}
											ohne hinterlegte Verbrauchsdaten – Berechnung mit Standardwerten
											(7,5 L/100 km, 70 L Tank).
										</p>
									{/if}
									{#if fuelStationsLoading}
										<p class="hint">Suche Tankstellen…</p>
									{/if}
									{#if showFuelStations && fuelStations.length}
										<ul class="fuel-station-list">
											{#each fuelStations as s}
												<li class="fuel-station-item">
													<div>
														<strong>{s.name}</strong>
														{#if s.brand && s.brand !== s.name}<span class="tag">{s.brand}</span>{/if}
														<span class="tag">{(s.distance_m / 1000).toFixed(1)} km</span>
														{#if s.opening_hours}<span class="tag">{s.opening_hours}</span>{/if}
													</div>
													<button class="btn-small" onclick={() => addFuelStopWaypoint(s)}>+ Halt</button>
												</li>
											{/each}
										</ul>
									{:else if showFuelStations}
										<p class="hint">Keine Tankstellen in der Nähe gefunden.</p>
									{/if}
								</div>
							{:else if route.fuel_analysis?.min_range_km && !fuelStopExists}
								<p class="fuel-ok">
									✅ Reichweite ausreichend — {route.fuel_analysis.min_range_km} km
									(Route: {route.fuel_analysis.route_distance_km} km)
									{#if route.fuel_analysis.has_default_values}
										<span class="fuel-defaults-inline"> · Standardwerte</span>
									{/if}
								</p>
							{:else if route.fuel_analysis && route.fuel_analysis.vehicles_with_range.length === 0 && allVehicles.length > 0}
								<p class="hint" style="margin-top:.4rem">⚠ Keine Fahrzeuge im Verband – gehe zu <strong>Fahrzeuge</strong> und füge sie mit + hinzu, um die Reichweitenanalyse zu nutzen.</p>
							{/if}
							{#if route.wegen_rueckkehr?.length}
								<p class="hint" data-testid="wegen-rueckkehr">Die Maße der Route bestimmt {route.wegen_rueckkehr.join(', ')}: Das Fahrzeug kommt am Treffpunkt wieder dazu. Bis dahin kann ein Umweg dabei sein, den der übrige Konvoi nicht bräuchte.</p>
							{/if}
							{#if route.fuel_analysis?.neu_verteilen}
								{@const nv = route.fuel_analysis.neu_verteilen}
								<div class="th-warning neu-verteilen" role="status">
									<p class="th-title">🔄 Übernommene Halte passen nicht mehr zur Route</p>
									<p class="th-detail">
										{nv.veraltet.length === 1 ? '1 übernommener Halt liegt' : `${nv.veraltet.length} übernommene Halte liegen`}
										noch dort, wo {nv.veraltet.length === 1 ? 'er' : 'sie'} für die vorherige Route fällig
										{nv.veraltet.length === 1 ? 'war' : 'waren'}. Neu verteilen ersetzt
										{nv.veraltet.length === 1 ? 'ihn' : 'sie'} durch die aktuelle Empfehlung
										({nv.neu === 1 ? '1 Halt' : `${nv.neu} Halte`}). Halte, die du selbst gesetzt oder
										geändert hast, bleiben stehen.
									</p>
									<button class="btn-small" onclick={halteNeuVerteilen} disabled={neuVerteilenLaeuft || loading}>
										{neuVerteilenLaeuft ? 'Verteile…' : 'Halte neu verteilen'}
									</button>
								</div>
							{/if}
							{#if route.fuel_analysis?.duration_halt_needed}
								{@const remaining = route.fuel_analysis.duration_halts}
								{#if remaining.length > 0}
									<div class="th-warning">
										<p class="th-title">🛑 Halte empfohlen</p>
										<p class="th-detail">Marschdauer &gt; 3 h — WOLKE-Prüfung{route.fuel_analysis.rest_needed ? ' + Lenk-/Ruhezeiten (VO (EG) 561/2006)' : ''} einplanen:</p>
										<ul class="th-list">
											{#each remaining as halt}
												<li class="th-item">
													<div>
														<strong>{HALT_ICON[halt.kind] ?? '🔧'} {HALT_LABEL[halt.kind] ?? 'TH'}</strong>
														bei ca. km <strong>{halt.stop_km}</strong>
														— <strong>{formatHaltDuration(halt.duration_min)}</strong>
														<span class="th-after">nach {formatDriveTime(halt.after_drive_s)} Lenkzeit</span>
														<span class="tag {HALT_TAG_CLASS[halt.kind] ?? 'th-tag'}">{HALT_TAG[halt.kind] ?? 'WOLKE'}</span>
														{#if halt.kind === 'tech' && halt.covers_break}<span class="tag th-break-tag">deckt Lenkpause ab</span>{/if}
													</div>
													<button class="btn-small" onclick={() => addTHStopWaypoint(halt)}>+ Halt</button>
												</li>
												{#if halt.rastplaetze?.length}
													<li class="th-rast">
														<RastplatzVorschlaege plaetze={halt.rastplaetze}
															fahrzeuge={selected?.convoy_vehicles?.length ?? 0}
															onwaehlen={(p) => addRastplatzHalt(halt, p)} />
													</li>
												{/if}
											{/each}
										</ul>
									</div>
								{/if}
							{/if}
							{#if route.fuel_analysis?.zusammengelegt?.length}
								<div class="th-warning zusammengelegt">
									<p class="th-title">🔗 Zusammengelegt</p>
									<ul class="th-list">
										{#each route.fuel_analysis.zusammengelegt as z}
											{@const wp = selected?.waypoints.find((w) => w.id === z.waypoint_id)}
											{#if wp}
												<li class="th-item">
													<div>
														<strong>{HALT_ICON[z.kind] ?? '🔧'} {HALT_NAME[z.kind] ?? 'Technischer Halt'}</strong>
														(fällig bei ca. km {z.faellig_km}) findet im Halt <strong>{wp.name}</strong> statt
														<span class="th-after">{vermerkText([z], wp.hold_duration_min)}</span>
													</div>
												</li>
											{/if}
										{/each}
									</ul>
								</div>
							{/if}
							{#if route.faehren?.length}
								<section class="th-warning faehren" aria-label="Fähren">
									<p class="th-title">⛴ {route.faehren.length === 1 ? 'Fähre' : 'Fähren'}</p>
									<ul class="th-list">
										{#each route.faehren as f}
											{@const min = Math.round(f.dauer_s / 60)}
											<li class="th-item">
												<div>
													<button type="button" class="faehre-zeigen" aria-label={`Fähre bei km ${f.km} auf der Karte zeigen`} onclick={() => zeigeStelle(f.lat, f.lon)}>📍 km {String(f.km).replace('.', ',')}</button>
													· {String(f.laenge_km).replace('.', ',')} km · <strong>{formatHaltDuration(min)}</strong>{f.geschaetzt ? ' (geschätzt)' : ''}
													<span class="th-after">
														{#if min >= 540}zählt als Tagesruhe – nur mit Schlafkabine (Art. 9 VO 561/2006){:else if min >= 45}zählt als Lenkpause{:else}zählt als Technischer Halt{/if}
													</span>
												</div>
											</li>
										{/each}
									</ul>
									<p class="th-detail">Auf See vergeht Reisezeit, aber keine Lenkzeit. Die Überfahrt ist im Zeitplan enthalten{route.faehren.some((f) => f.geschaetzt) ? '; ohne Fahrplandauer in OpenStreetMap ist sie mit 25 km/h geschätzt' : ''}.</p>
									{#if selected}<Ueberfahrten convoyId={selected.id} faehren={route.faehren} darfAendern={darfKonvoiStatus} />{/if}
								</section>
							{/if}
							<DurchfahrtsHoehen
								eintraege={route.durchfahrtshoehen}
								fahrzeughoeheM={route.fahrzeughoehe_m}
								ohneHoehe={selected?.convoy_vehicles.filter((cv) => !cv.vehicle.height_cm).length ?? 0}
								bruecken={route.bruecken}
								suche={brueckenSuche}
								sucheFehler={brueckenSucheFehler}
								onSuchen={darfBrueckenSuchen ? () => selected && sucheBruecken(selected.id) : undefined}
								onZeigen={zeigeStelle}
							/>
							<GewichtsGrenzen
								eintraege={route.gewichtsgrenzen}
								fahrzeuggewichtT={route.fahrzeuggewicht_t}
								achslastT={route.achslast_t}
								ohneGewicht={selected?.convoy_vehicles.filter((cv) => !cv.vehicle.weight_kg).length ?? 0}
								onZeigen={zeigeStelle}
							/>
							<DurchfahrtsVerbote
								eintraege={route.durchfahrtsverbote}
								fahrzeuggewichtT={route.fahrzeuggewicht_t}
								onZeigen={zeigeStelle}
							/>
							<Baustellen
								pruefung={route.baustellen}
								suche={baustellenSuche}
								veraltet={baustellenVeraltet}
								onPruefen={darfBrueckenSuchen ? () => selected && pruefeBaustellen(selected.id) : undefined}
								onZeigen={zeigeStelle}
							/>
							<Linksabbieger
								eintraege={route.linksabbieger}
								gemieden={selected?.gemiedene_kreuzungen ?? []}
								unterschied={linksUnterschied}
								beschaeftigt={kreuzungenSpeichern || loading}
								onZeigen={zeigeStelle}
								onMeiden={darfRouteZiehen ? kreuzungMeiden : undefined}
								onZulassen={darfRouteZiehen ? kreuzungZulassen : undefined}
							/>
						{/if}
					</div>
				{/if}

				<!-- ── TAB: Fahrzeuge ── -->
				{#if activeTab === 'fahrzeuge'}
					<div class="section" use:klappbar={{ id: 'plan-fahrzeuge', offen: !selected?.convoy_vehicles.length }}>
						<div class="section-header" data-tour="vehicles">
							<strong>Meine Fahrzeuge ({allVehicles.length})</strong>
							<button class="btn-small" onclick={() => (fahrzeugDialog = { fahrzeug: null })}>+ Neu</button>
						</div>
						<ul
							class="vehicle-list"
							use:dndzone={{ items: dndVehicles, flipDurationMs: 200, type: 'my-vehicles' }}
							onconsider={handleVehicleDndConsider}
							onfinalize={handleVehicleDndFinalize}
						>
							{#each dndVehicles as v (v.id)}
								{@const besatzung = sollAus(v)}
								<li class="vehicle-item" style="flex-direction:column;align-items:stretch;gap:.3rem" use:kontextmenue={() => fahrzeugEintraege(v)}>
									<div style="display:flex;justify-content:space-between;align-items:center">
										<div>
											<strong>{v.name}</strong>
											{#if v.callsign}<span class="tag">{v.callsign}</span>{/if}
											{#if v.license_plate}<span class="tag">{v.license_plate}</span>{/if}
											{#if v.propulsion === 'electric'}<span class="tag ev-tag" title="Elektrofahrzeug">🔋 E</span>{/if}
											{#if besatzung}<span class="tag" title="Regelbesatzung (Führer/Unterführer/Mannschaften)">👥 {formatStaerke(besatzung)}</span>{/if}
											{#if v.range_km != null}
												<span class="tag" class:fuel-tag={!v.range_uses_defaults} class:fuel-tag-default={v.range_uses_defaults} title={v.range_uses_defaults ? (v.propulsion === 'electric' ? 'Reichweite basiert auf Standardwerten (20 kWh/100km, 60 kWh)' : 'Reichweite basiert auf Standardwerten (7,5 l/100km, 70 l)') : ''}>{v.propulsion === 'electric' ? '🔌' : '⛽'} {v.range_uses_defaults ? '~' : ''}{v.range_km} km</span>
											{/if}
										</div>
										<div style="display:flex;gap:.3rem;align-items:center">
											<button class="btn-small" title="Bearbeiten" onclick={() => (fahrzeugDialog = { fahrzeug: v })}>✏️</button>
											<button class="btn-small danger" title="Löschen" onclick={() => deleteVehicle(v.id)}>🗑</button>
											{#if selected}
												{#if assignedIds.has(v.id)}
													<button class="btn-small danger" onclick={() => removeVehicleFromConvoy(v.id)}>–</button>
												{:else}
													<button class="btn-small" onclick={() => addVehicleToConvoy(v.id)}>+</button>
												{/if}
											{/if}
										</div>
									</div>
									{#if selected && !assignedIds.has(v.id)}
										<select class="sf-select" bind:value={vehicleSonderfunktion[v.id]}>
											<option value="">Sonderfunktion…</option>
											<option value="spitzenführer">Spitzenführer</option>
											<option value="schließender">Schließender (Ablaufführer)</option>
											<option value="sanitaet">Sanitätsdienstliche Absicherung</option>
											<option value="führungsfahrzeug">Führungsfahrzeug</option>
										</select>
									{/if}
								</li>
							{/each}
						</ul>
					</div>
					{#if selected?.convoy_vehicles.length}
						<div class="section" use:klappbar={{ id: 'plan-marschfolge', offen: true }}>
							<div class="section-header"><strong>Im Verband (Marschfolge)</strong></div>
							<ul
								class="vehicle-list"
								use:dndzone={{ items: dndConvoyVehicles, flipDurationMs: 200, type: 'march-order' }}
								onconsider={handleConvoyVehicleDndConsider}
								onfinalize={handleConvoyVehicleDndFinalize}
							>
								{#each dndConvoyVehicles as cv, i (cv.id)}
									<li class="vehicle-item convoy-vehicle-row" use:kontextmenue={() => marschfolgeEintraege(cv, i)}>
										<div class="veh-left">
											<span class="drag-handle" title="Ziehen zum Umsortieren">⠿</span>
											<span class="veh-pos">{i + 1}.</span>
											<div>
												<span>{cv.vehicle.name}</span>
												{#if cv.vehicle.callsign}<span class="tag">{cv.vehicle.callsign}</span>{/if}
												{#if cv.sonderfunktion}
													<span class="tag sonder">{({ spitzenführer:'Spitze', schließender:'Schließ.', sanitaet:'San.', ablaufführer:'Ablauf', führungsfahrzeug:'Führung' })[cv.sonderfunktion] ?? cv.sonderfunktion}</span>
												{/if}
												{#each vorgemerkt(cv.vehicle.id) as t (t.id)}<span class="tag" title="Biegt mit dieser Gruppe ab">⑂ {t.name}</span>{/each}
											</div>
										</div>
										<div class="veh-rechts">
											{#if andereGruppen.length}
												<button class="btn-small gruppe-wechseln" title="In andere Gruppe verschieben" aria-label="{cv.vehicle.name} in andere Gruppe verschieben" onclick={() => (verschiebt = cv.vehicle)}>⇄</button>
											{/if}
											<span class="status-dot" style="background:{STATUS_COLORS[cv.vehicle_status] ?? '#95a5a6'}" title={STATUS_LABELS[cv.vehicle_status] ?? cv.vehicle_status}></span>
										</div>
									</li>
								{/each}
							</ul>
							<p class="hint" style="margin-top:.4rem">Ziehen zum Umsortieren · Position 1 = Spitzenführer, letztes Fahrzeug = Schließender</p>

						</div>

						<!-- Sollstärke: bewusst außerhalb der Ziehliste. Zahlenfelder in einem
						     ziehbaren Element lassen sich am Telefon kaum treffen. -->
						<div class="section" use:klappbar={'plan-sollstaerke'}>
							<div class="section-header"><strong>Sollstärke (Führer/Unterführer/Mannschaften)</strong></div>
							<table class="soll-tabelle">
								<thead>
									<tr><th>Fahrzeug</th><th>F</th><th>U</th><th>M</th><th>Gesamt</th></tr>
								</thead>
								<tbody>
									{#each selected.convoy_vehicles as cv (cv.vehicle.id)}
										{@const soll = sollAus(cv)}
										<tr>
											<td class="soll-name">{cv.vehicle.callsign || cv.vehicle.name}</td>
											<td><input
												type="number" min="0" max={MAX_JE_ROLLE}
												aria-label="Führer {cv.vehicle.name}"
												value={cv.staerke_soll_fuehrer ?? ''}
												onchange={(e) => saveSollStaerke(cv.vehicle.id, 'staerke_soll_fuehrer', e.currentTarget.value)}
											/></td>
											<td><input
												type="number" min="0" max={MAX_JE_ROLLE}
												aria-label="Unterführer {cv.vehicle.name}"
												value={cv.staerke_soll_unterfuehrer ?? ''}
												onchange={(e) => saveSollStaerke(cv.vehicle.id, 'staerke_soll_unterfuehrer', e.currentTarget.value)}
											/></td>
											<td><input
												type="number" min="0" max={MAX_JE_ROLLE}
												aria-label="Mannschaften {cv.vehicle.name}"
												value={cv.staerke_soll_mannschaften ?? ''}
												onchange={(e) => saveSollStaerke(cv.vehicle.id, 'staerke_soll_mannschaften', e.currentTarget.value)}
											/></td>
											<td class="soll-gesamt">{soll ? gesamt(soll) : '–'}</td>
										</tr>
									{/each}
								</tbody>
							</table>
							<p class="hint" style="margin-top:.4rem">
								Gespeichert wird beim Verlassen des Feldes — es gibt keinen Knopf dafür.
								Leer heißt „nicht geplant“. Was die Besatzungen unterwegs melden, steht in der Tracking-Ansicht daneben.
							</p>
						</div>
					{/if}
				{/if}

				<!-- ── TAB: Konto ── -->
				{#if activeTab === 'konto'}
					{#if demoSession}
						<div class="section" data-tour="konto">
							<div class="demo-restrict-note">
								🔒 In der Demo sind Passwortänderung, Zwei-Faktor-Authentifizierung und Passkeys deaktiviert,
								da der Zugang von mehreren Personen geteilt wird.
								<a href="https://convoyplan.de/#kontakt" target="_blank" rel="noopener">Vollversion anfragen →</a>
							</div>
						</div>
					{:else}
					<div class="section" data-tour="konto" use:klappbar={'plan-passwort'}>
						<div class="section-header" style="margin-top:0">
							<strong>Passwort ändern</strong>
						</div>
						{#if pwError}
							<p class="error-bar">{pwError}</p>
						{/if}
						{#if pwSuccess}
							<p class="success-bar">{pwSuccess}</p>
						{/if}
						<form class="inline-form" onsubmit={(e) => { e.preventDefault(); changePassword(); }}>
							<input type="password" placeholder="Aktuelles Passwort" autocomplete="current-password" bind:value={pwForm.current} required />
							<input type="password" placeholder="Neues Passwort (min. 8 Zeichen)" autocomplete="new-password" bind:value={pwForm.next} required minlength="8" />
							<input type="password" placeholder="Neues Passwort bestätigen" autocomplete="new-password" bind:value={pwForm.confirm} required minlength="8" />
							<button type="submit" disabled={pwWorking}>{pwWorking ? '…' : 'Passwort ändern'}</button>
						</form>
					</div>

					<div class="section" use:klappbar={'plan-mfa'}>
						<div class="section-header">
							<strong>Zwei-Faktor-Authentifizierung (MFA)</strong>
						</div>
						<TotpEinrichtung />
					</div>

					<div class="section" use:klappbar={'plan-passkeys'}>
						<div class="section-header">
							<strong>Passkeys</strong>
						</div>
						<PasskeyVerwaltung />
					</div>
					{/if}
				{/if}

				<!-- ── TAB: Wegpunkte ── -->
				{#if activeTab === 'wegpunkte' && selected}
					<div class="section">
						<div class="section-header" data-tour="waypoints">
							<strong>Wegpunkte</strong>
							<button class="btn-small" class:active={$mapMode === 'add-waypoint'} onclick={() => mapMode.set($mapMode === 'add-waypoint' ? 'idle' : 'add-waypoint')}>
								+ Karte
							</button>
						</div>
						{#if amStamm.some((t) => !t.zusammengefuehrt_at)}
							<label class="auto-teilen">
								<input type="checkbox" checked={!!selected.auto_teilen} disabled={!darfTeilungPlanen}
									onchange={(e) => autoTeilenSetzen(e.currentTarget)} />
								Automatisch teilen und zusammenführen
							</label>
						{/if}
						{@render endpunktZeile(true, selected.start_point)}
						{#if !selected.waypoints.length}
							<p class="hint">Noch keine Wegpunkte.</p>
						{/if}
						<ul
							class="wp-list"
							use:dndzone={{ items: dndWaypoints, flipDurationMs: 200, type: 'waypoints' }}
							onconsider={handleDndConsider}
							onfinalize={handleDndFinalize}
						>
							{#each dndWaypoints as wp (wp.id)}
								<li class="wp-item" use:kontextmenue={() => wegpunktEintraege(wp)}>
									<div class="wp-main">
										<strong>{wp.name}</strong>
										<span class="tag">{WP_TYPE_LABELS[wp.type] ?? wp.type}</span>
										{#if wp.halt_purpose && wp.halt_purpose !== 'technical'}<span class="tag orange">{haltegrundText(wp.halt_purpose)}</span>{/if}
										{#if wp.hold_duration_min > 0}<span class="tag">{wp.hold_duration_min} min</span>{/if}
										{#if wp.wartezeit_min}<span class="tag" title="Bis die Gruppe da ist, zusätzlich zur Haltezeit">wartet {dauer(wp.wartezeit_min)}</span>{/if}
										{#if wp.abfahrt_fest}<span class="tag" title="Feste Abfahrt, die Haltezeit folgt aus der Ankunft">ab {zeitpunkt(wp.abfahrt_fest)}</span>{/if}
										{#if zuSpaet(wp)}<span class="tag veraltet" title="Ankunft nach der festen Abfahrt – der Verband fährt ohne Halt weiter">zu spät</span>{/if}
										<HaltVermerk eintraege={haltVermerke.get(wp.id)} haltMin={wp.hold_duration_min} />
										{#if veralteteHalte.has(wp.id)}<span class="tag veraltet" title="Für die vorherige Route übernommen – im Reiter Route neu verteilen">veraltet</span>{/if}
										{#if wp.zufahrt_ausnahme}
											<span class="tag ausnahme" data-testid="ausnahme-wegpunkt" title="Zufahrt mit Sondergenehmigung: kürzester Weg hinein und hinaus">
												Ausnahme
												{#if darfRouteZiehen}<button class="tag-x" aria-label="Ausnahme für {wp.name} entfernen" onclick={() => ausnahmeEntfernen('wegpunkt', wp.id)}>✕</button>{/if}
											</span>
										{/if}
									</div>
									<div class="wp-actions">
										<button class="btn-small" onclick={() => startEditWp(wp)} title="Bearbeiten">✎</button>
										{#if wp.lat != null && wp.lon != null}
											{#if darfTeilungPlanen}<button class="btn-small" onclick={() => (plantTeilung = { wegpunkt: wp })} title="Hier teilen" aria-label="An {wp.name} teilen">⑂</button>{/if}
											<button class="btn-small" onclick={(e) => kartenLinksOeffnen(e, wp.name, wp.lat, wp.lon)} title="In einer Karten-App öffnen" aria-label="In einer Karten-App öffnen" aria-haspopup="menu">🗺</button>
										{/if}
										<button class="btn-small danger" onclick={() => deleteWaypoint(wp.id)}>✕</button>
									</div>
									{#each anWegpunkt(wp.id) as t (t.id)}{@render teilungBlock(t)}{/each}
									{#each zurueckAn(wp.id) as t (t.id)}{@render treffpunktBlock(t)}{/each}
									{#if editingWpId === wp.id}
										<div class="wp-edit-form">
											<input bind:value={editWpForm.name} placeholder="Name" />
											<select bind:value={editWpForm.type}>
												<option value="waypoint">Wegpunkt</option>
												<option value="stop">Halt</option>
												<option value="checkpoint">Kontrollpunkt</option>
												<option value="technical_stop">Techn. Halt</option>
											</select>
											{#if editWpForm.type === 'technical_stop'}
												<select bind:value={editWpForm.halt_purpose}>
													<option value="">Zweck wählen…</option>
													<option value="fuel">Tanken</option>
													<option value="rest">Pause</option>
													<option value="maintenance">Wartung</option>
													<option value="other">Sonstiges</option>
												</select>
											{/if}
											<HaltFestlegen bind:minuten={editWpForm.hold_duration_min} bind:abfahrt={editWpForm.abfahrt_fest} ankunft={wp.planned_arrival} gesperrt={abfahrtGesperrt} />
											<input bind:value={editWpForm.notes} placeholder="Notiz (optional)" />
											<div class="wp-address-search">
												<span class="field-label" style="margin-bottom:.2rem">Position per Adresse ändern</span>
												<LocationSearch placeholder="Adresse eingeben…" onSelect={(lat, lon) => setWaypointFromAddress(wp.id, lat, lon)} />
											</div>
											<div class="wp-edit-actions">
												<button class="btn-small" onclick={() => saveWp(wp.id)}>Speichern</button>
												<button class="btn-small" onclick={() => (editingWpId = null)}>Abbrechen</button>
											</div>
										</div>
									{/if}
								</li>
							{/each}
						</ul>
						{@render endpunktZeile(false, selected.end_point)}
					</div>
				{/if}

				<!-- ── TAB: Zeitplan ── -->
				{#if activeTab === 'zeitplan' && selected}
					<div class="section" data-tour="schedule">
						<strong>Zeitplan</strong>
						{#if selected.waypoints.some(w => w.planned_arrival) || route?.planned_arrival}
							<table class="schedule-table">
								<thead><tr><th>Wegpunkt</th><th>Ankunft</th><th>Abfahrt</th></tr></thead>
								<tbody>
									{#if route?.planned_departure}
										<tr class="schedule-endpoint">
											<td>Abmarsch</td>
											<td>–</td>
											<td>{formatTime(route.planned_departure)}</td>
										</tr>
									{/if}
									{#each selected.waypoints as wp}
										<tr>
											<td>{wp.name} {#if wp.type === 'technical_stop'}<span class="tag orange">Techn.</span>{/if} <HaltVermerk eintraege={haltVermerke.get(wp.id)} haltMin={wp.hold_duration_min} />{#each anWegpunkt(wp.id) as t (t.id)} <span class="tag">⑂ {t.name}</span>{/each}{#each zurueckAn(wp.id) as t (t.id)} <span class="tag">⑃ {t.name}{t.ankunft ? ` an ${formatTime(t.ankunft)}` : ''}</span>{/each}{#if wp.wartezeit_min} <span class="tag">wartet {dauer(wp.wartezeit_min)}</span>{/if}{#if zuSpaet(wp)} <span class="tag veraltet" title="Feste Abfahrt {zeitpunkt(wp.abfahrt_fest!)}">zu spät</span>{/if}</td>
											<td>{formatTime(wp.planned_arrival)}</td>
											<td>{formatTime(wp.planned_departure)}</td>
										</tr>
									{/each}
									{#if route?.planned_arrival}
										<tr class="schedule-endpoint">
											<td>Ziel</td>
											<td>{formatTime(route.planned_arrival)}</td>
											<td>–</td>
										</tr>
									{/if}
								</tbody>
							</table>
						{:else}
							<p class="hint">Zeitplan wird nach Routenberechnung angezeigt.</p>
						{/if}
						{#if route?.kanalwechsel?.length}
							<div class="kw-section">
								<strong>Kanalwechsel</strong>
								<table class="schedule-table kw-table">
									<thead><tr><th>km</th><th>Aktion</th><th>Leitstelle</th><th>Anrufgruppe</th></tr></thead>
									<tbody>
										{#each route.kanalwechsel as kw, i}
											<tr
												class:kw-clickable={kwHasZusatz(kw)}
												onclick={() => { if (kwHasZusatz(kw)) kwExpanded = kwExpanded === i ? null : i; }}
											>
												<td>{kw.km.toFixed(1)}</td>
												<td><span class="kw-typ" class:abmelden={kw.typ === 'abmelden'} class:convoy={kw.typ === 'convoy_anmeldung'}>{kwAktion(kw.typ)}</span></td>
												<td>📡 {kw.leitstelle_name}{#if kwHasZusatz(kw)}<span class="kw-chevron" class:open={kwExpanded === i}>▸</span>{/if}</td>
												<td><code>{kw.anrufgruppe}</code></td>
											</tr>
											{#if kwExpanded === i && kwHasZusatz(kw)}
												<tr class="kw-detail">
													<td colspan="4">
														<span class="kw-detail-label">Zusatzkanäle:</span>
														{#each kw.zusatz_kanaele ?? [] as zk}
															<span class="kw-zk">{zk.name || 'Kanal'} <code>{zk.kanal}</code></span>
														{/each}
													</td>
												</tr>
											{/if}
										{/each}
									</tbody>
								</table>
							</div>
						{/if}
					</div>
				{/if}

				<!-- ── TAB: Export ── -->
				{#if activeTab === 'export' && selected}
					<div class="section">
						<strong>Exportieren</strong>
						<div class="export-grid" data-tour="export">
							<button class="btn-export" onclick={() => downloadExport('gpx')}>📍 GPX herunterladen</button>
							<button class="btn-export" onclick={() => downloadExport('json')}>📄 JSON herunterladen</button>
							<button class="btn-export" onclick={openBefehlModal}>📋 Marschbefehl</button>
							<button class="btn-export" onclick={() => downloadExport('roadbook')} disabled={!routeGeojson} title={routeGeojson ? 'Karte und alle Navigationsanweisungen als PDF zum Ausdrucken' : 'Zuerst die Route berechnen'}>🧭 Roadbook (PDF)</button>
							<button class="btn-export" onclick={() => navigator.clipboard.writeText(`${window.location.origin}/share/${selected?.share_token}`)}>🔗 Link kopieren</button>
						</div>
						{#if fahrtKnopf}
							<div class="section-header" style="margin-top:1rem"><strong>Fahrtaufzeichnung</strong></div>
							<div class="export-grid">
								<button class="btn-export" onclick={() => downloadExport('fahrt.gpx')} title="Gefahrene Strecke je Fahrzeug und die geplante Route als GPX">🛣️ Fahrt (GPX)</button>
								<button class="btn-export" onclick={() => downloadExport('fahrtbericht.pdf')} title="Karte geplant gegen gefahren, Zeiten, Halte und Abweichungen">📑 Fahrtbericht (PDF)</button>
								{#if $orgStore?.user_role === 'admin'}
									<button class="btn-export danger" onclick={fahrtLoeschen}>🗑 Aufzeichnung löschen</button>
								{/if}
							</div>
						{/if}
						<div data-tour="tracking">
							<div class="section-header" style="margin-top:1rem"><strong>Live-Tracking</strong></div>
							<div style="margin-bottom:.5rem">
								{#if !selected.teilung_geplant}<KonvoiStatusSchalter convoy={selected} darf={darfKonvoiStatus} onchange={konvoiStatusGeaendert} />{/if}
							</div>
							<div class="export-grid">
								<a class="btn-export" href="/o/{page.params.slug}/tracking/{selected.id}" target="_blank">🔴 Tracking-Ansicht öffnen</a>
								<button class="btn-export" onclick={() => (showShareLinkModal = true)}>🔗 Öffentlich teilen (QR / Passwort)</button>
							</div>
						</div>
						<div class="section-header" style="margin-top:1rem"><strong>Sperrungen & Baustellen</strong></div>
						<button class="btn-export" class:active={showClosures} onclick={toggleClosures}>
							{showClosures ? '🚧 Sperrungen ausblenden' : '🚧 Sperrungen laden'}
						</button>
						{#if flowProvider}
							<div class="section-header" style="margin-top:1rem"><strong>Live-Verkehrslage</strong></div>
							<button class="btn-export" class:active={showFlow} onclick={toggleFlow}>
								{showFlow ? '🚦 Verkehrslage ausblenden' : '🚦 Verkehrslage laden'}
							</button>
							<p style="font-size:.72rem;color:var(--text-muted,#8a97a3);margin:.3rem 0 0">
								Quelle: {flowProvider.toUpperCase()} · grün = frei, rot = Stau
							</p>
						{/if}
						<div class="section-header" style="margin-top:1rem"><strong>Import</strong></div>
						<div style="display:flex;flex-direction:column;gap:.5rem">
							<input
								type="file"
								accept=".gpx,.geojson,.json"
								bind:this={importFileInput}
								disabled={importing}
								onchange={(e) => { importFile = (e.target as HTMLInputElement).files?.[0] ?? null; importResult = null; importError = ''; }}
								style="font-size:.8rem"
							/>
							<fieldset style="border:none;padding:0;margin:0;display:flex;gap:1rem;font-size:.85rem">
								<legend style="float:left;font-size:.85rem;margin-right:.5rem;color:var(--text-2)">Modus:</legend>
								<label style="display:flex;gap:.3rem;align-items:center;cursor:pointer">
									<input type="radio" bind:group={importMode} value="replace" /> Ersetzen
								</label>
								<label style="display:flex;gap:.3rem;align-items:center;cursor:pointer">
									<input type="radio" bind:group={importMode} value="add" /> Hinzufügen
								</label>
							</fieldset>
							<button
								class="btn-export"
								onclick={doImport}
								disabled={!importFile || importing}
							>
								{importing ? 'Importiere…' : '⬆ Importieren'}
							</button>
							{#if importResult}
								<p role="status" aria-live="polite" style="font-size:.8rem;color:var(--hinweis-gruen);margin:0">
									{importResult.waypoints_imported} Wegpunkt{importResult.waypoints_imported !== 1 ? 'e' : ''} importiert
									{importResult.route_stored ? '· Route auf Karte geladen' : ''}
								</p>
							{/if}
							{#if importError}
								<p role="alert" aria-live="assertive" style="font-size:.8rem;color:var(--hinweis-rot);margin:0">{importError}</p>
							{/if}
						</div>
					</div>
				{/if}

			</div>
		{:else}
			<!-- Wizard -->
			<div class="wizard">
				<div class="wizard-steps">
					<span class:active={wizardStep === 1}>1</span>
					<span class="sep">›</span>
					<span class:active={wizardStep === 2}>2</span>
					<span class="sep">›</span>
					<span class:active={wizardStep === 3}>3</span>
				</div>

				{#if wizardStep === 1}
					<h3 class="wizard-title">Startpunkt setzen</h3>
					<LocationSearch
						placeholder="Startort suchen…"
						onSelect={wizardSetPoint}
					/>
					<p class="hint">oder direkt auf die Karte klicken ↗</p>
					<button class="btn-skip" onclick={wizardSkip}>Überspringen →</button>

				{:else if wizardStep === 2}
					<h3 class="wizard-title">Zielpunkt setzen</h3>
					<LocationSearch
						placeholder="Zielort suchen…"
						onSelect={wizardSetPoint}
					/>
					<p class="hint">oder direkt auf die Karte klicken ↗</p>
					<button class="btn-skip" onclick={wizardSkip}>Überspringen →</button>

				{:else if wizardStep === 3}
					<h3 class="wizard-title">Wegpunkte hinzufügen</h3>
					<input
						class="wp-name-input"
						placeholder="Name (optional)"
						bind:value={wizardWpName}
					/>
					<LocationSearch
						placeholder="Wegpunkt suchen…"
						onSelect={wizardSetPoint}
					/>
					<p class="hint">oder auf die Karte klicken ↗</p>
					{#if selected?.waypoints?.length}
						<ul class="wizard-wp-list">
							{#each selected.waypoints as wp}
								<li>📍 {wp.name}</li>
							{/each}
						</ul>
					{/if}
					<button class="btn-primary" onclick={wizardFinish}>Fertig ✓</button>
					<button class="btn-skip" onclick={wizardSkip}>Überspringen →</button>
				{/if}
			</div>
		{/if}
	<SidebarFooter />
	</aside>

	<!-- ── Karte ─────────────────────────────────────────────────────── -->
	<main class="map-area">
		<!-- FAB route button shown on mobile only -->
		<button class="fab-route" onclick={() => calculateRoute()} disabled={loading}>
			{loading ? 'Berechne…' : '🗺 Route'}
		</button>
		<!-- Am Schreibtisch: außerhalb des Reiters Plan, wo der große Knopf steht,
		     schwebt er links unten über der Karte. Am Telefon gilt der FAB oben. -->
		{#if wizardStep === 0 && selected && activeTab !== 'convoy'}
			{@const ohneEndpunkte = !selected.start_point || !selected.end_point}
			<button
				type="button"
				class="karte-route"
				onclick={() => calculateRoute({ reiterWechseln: false })}
				disabled={loading || ohneEndpunkte}
				title={ohneEndpunkte ? 'Start und Ziel fehlen noch' : undefined}
			>
				{loading ? 'Berechne…' : routeGeojson ? '↻ Route neu berechnen' : '🗺 Route berechnen'}
			</button>
		{/if}
		{#if $mapMode !== 'idle'}
			<div class="map-hint-bar">
				<div class="map-hint-row">
					<span class="map-hint-text">
						{#if $mapMode === 'set-start'}Start setzen – auf Karte klicken oder Adresse eingeben{/if}
						{#if $mapMode === 'set-end'}Ziel setzen – auf Karte klicken oder Adresse eingeben{/if}
						{#if $mapMode === 'add-waypoint'}Wegpunkt setzen – auf Karte klicken oder Adresse eingeben{/if}
					</span>
					<button onclick={() => mapMode.set('idle')}>Abbrechen</button>
				</div>
				<div class="map-hint-search">
					<!-- Re-key per mode so the input clears between Start → Ziel → Wegpunkt
					     instead of carrying the previous address text over. -->
					{#key $mapMode}
						<LocationSearch
							placeholder="Adresse eingeben…"
							onSelect={(lat, lon) => handleMapClick(lat, lon)}
						/>
					{/key}
				</div>
			</div>
		{/if}

		<InfoPill
			startPoint={selected?.start_point}
			closuresCount={closures?.features?.length ?? 0}
			onShowClosures={toggleClosures}
			zeigeNutzer={!demoSession}
		/>

		<MapView
			bind:this={mapView}
			onKontextmenue={kartenMenue}
			onRouteZiehen={darfRouteZiehen && routeGeojson && !loading ? routeGezogen : undefined}
			routeZiehenNachbarn={(griff) => routeEinordnen(griff)}
			onPunktZiehen={darfRouteZiehen && !loading ? punktGezogen : undefined}
			startPoint={selected?.start_point}
			endPoint={selected?.end_point}
			waypoints={selected?.waypoints ?? []}
			{haltVermerke}
			routeGeojson={routeGeojson}
			closuresGeojson={showClosures ? closures : null}
			flowGeojson={showFlow ? flow : null}
			fahrtGeojson={fahrtGeojson}
			fahrtPlanGeojson={fahrtPlanGeojson}
			gruppenGeojson={gruppenGeojson}
			onMapClick={handleMapClick}
			onMapMove={handleMapMove}
			umrissLaden={() => loadPlanungsUmriss(kartengebietApi.get)}
		/>
	</main>
</div>

<!--
  Start und Ziel als Zeile im Reiter Wegpunkte: oben und unten, außerhalb der
  Ziehliste (sie lassen sich nicht umsortieren), nur mit dem Knopf 🗺 — setzen
  geht weiter über 📍/🏁 im Reiter Plan und über das Menü.
-->
{#snippet teilungBlock(t: Teilung)}
	{@const gruppe = convoyList.find((c) => c.id === t.gruppe_id)}
	<div class="teilung" data-testid="teilung" style:border-left-color={gruppenFarbe(t.gruppe_id)}>
		<p><strong>⑂ {t.name}</strong>
			{#if t.geteilt_at}<span class="tag">{t.zusammengefuehrt_at ? 'zurück' : 'geteilt'}</span>{/if}
			{t.abfahrt ? `ab ${zeitpunkt(t.abfahrt)}` : ''} {t.ziel ? `→ ${t.ziel.name}` : ''}</p>
		{#if !t.geteilt_at}
			<p>{t.fahrzeuge.map((id) => selected?.convoy_vehicles.find((cv) => cv.vehicle.id === id)?.vehicle.name).filter(Boolean).join(', ') || 'Noch keine Fahrzeuge vorgemerkt'}</p>
		{/if}
		{#if gruppe?.waypoints.length && !t.geteilt_at}
			<ul>
				{#each [...gruppe.waypoints].sort((a, b) => a.order_index - b.order_index) as w (w.id)}
					<li>{w.name}{w.planned_arrival ? ` · an ${zeitpunkt(w.planned_arrival)}` : ''}{w.hold_duration_min ? ` · ${w.hold_duration_min} min` : ''}</li>
				{/each}
			</ul>
		{/if}
		{#if t.route_veraltet && !t.zusammengefuehrt_at}<p class="warnung">Strecke noch nicht berechnet – „Route berechnen“ rechnet sie mit.</p>{/if}
		{#if !t.treffpunkt_id}{#each t.hinweise as h}<p class="warnung">⚠ {h}</p>{/each}{/if}
		<div class="teilung-knoepfe">
			{#if gruppe}<button class="btn-small" onclick={() => selectConvoy(gruppe)}>Öffnen</button>{/if}
			{#if darfTeilungPlanen && !t.geteilt_at}
				<button class="btn-small" onclick={() => (plantTeilung = { wegpunkt: selected!.waypoints.find((w) => w.id === t.wegpunkt_id)!, teilung: t })}>Ändern</button>
				<button class="btn-small" onclick={() => (teiltGeplant = t)}>Jetzt teilen</button>
				<button class="btn-small danger" onclick={() => teilungEntfernen(t)}>Teilung entfernen</button>
			{:else if darfTeilungPlanen && t.ruecknehmbar_bis && uhr < Date.parse(t.ruecknehmbar_bis)}
				<button class="btn-small" disabled={nimmtZurueck} onclick={() => teilungZurueck(t)}>↩ Rückgängig</button>
			{/if}
		</div>
	</div>
{/snippet}

{#snippet treffpunktBlock(t: Teilung)}
	<div class="teilung" data-testid="treffpunkt" style:border-left-color={gruppenFarbe(t.gruppe_id)}>
		<p><strong>⑃ {t.name}</strong> {t.zusammengefuehrt_at ? 'ist zurück' : t.ankunft ? `kommt ${zeitpunkt(t.ankunft)} an` : 'kommt hier zurück'}{t.warten.length ? ` · ${wartetText(t)}` : ''}</p>
		{#each t.hinweise as h}<p class="warnung">⚠ {h}</p>{/each}
	</div>
{/snippet}

{#snippet endpunktZeile(start: boolean, punkt: { lat: number; lon: number } | null | undefined)}
	{#if punkt}
		<div class="wp-endpunkt" use:kontextmenue={() => endpunktEintraege(start, punkt.lat, punkt.lon)}>
			<div class="wp-main">
				<strong>{start ? '📍 Start' : '🏁 Ziel'}</strong>
				<span class="tag">{koordinatenText(punkt.lat, punkt.lon)}</span>
			</div>
			<div class="wp-actions">
				<button class="btn-small" onclick={(e) => kartenLinksOeffnen(e, start ? 'Start' : 'Ziel', punkt.lat, punkt.lon)} title="In einer Karten-App öffnen" aria-label="{start ? 'Start' : 'Ziel'} in einer Karten-App öffnen" aria-haspopup="menu">🗺</button>
			</div>
		</div>
	{/if}
{/snippet}

<!--
  Regelbesatzung im Fahrzeugformular — dieselben drei Felder beim Anlegen und
  beim Bearbeiten. Ein Schnipsel statt zweier Kopien: Beschriftung und Grenzen
  driften sonst auseinander, und was hier eingetragen wird, steht später als
  Sollstärke im Marschbefehl.
-->
<!-- ── Modal: Fahrzeug anlegen/bearbeiten ─────────────────────────── -->
{#if fahrzeugDialog}
	<FahrzeugDialog
		fahrzeug={fahrzeugDialog.fahrzeug}
		konvoiName={selected?.name ?? null}
		onSpeichern={fahrzeugSpeichern}
		onClose={() => (fahrzeugDialog = null)}
	/>
{/if}

<!-- ── Modal: Marschbefehl ausfüllen ──────────────────────────────── -->
{#if showBefehlModal}
	<div class="modal-backdrop befehl-backdrop" onclick={() => (showBefehlModal = false)}>
		<div class="modal befehl-modal" onclick={(e) => e.stopPropagation()}>
			<div class="befehl-modal-header">
				<h2>Marschbefehl</h2>
				<span class="befehl-convoy-name">{selected?.name}</span>
				<button class="modal-close" onclick={() => (showBefehlModal = false)}>✕</button>
			</div>

			<div class="befehl-modal-body">
				{#if befehlError}<p class="error-bar">{befehlError}</p>{/if}
				<p class="befehl-hint">Gegliedert nach dem Muster der FwDV 100, Anlage 4. Nicht zu jedem Punkt muss etwas angeordnet werden; leere Punkte stehen im PDF mit „-“. Pflichtfelder sind mit <span class="req-mark">*</span> markiert.</p>

				<!-- Kopf -->
				<div class="befehl-section">
					<div class="befehl-section-title">Kopf</div>
					<div class="befehl-row befehl-row-3">
						<label class="bf-label">
							<span class="bf-label-text">Abgangsort</span>
							<input type="text" placeholder="z.B. Musterstadt" bind:value={befehlForm.abgangsort} />
						</label>
						<label class="bf-label">
							<span class="bf-label-text">Marsch in den Raum</span>
							<input type="text" placeholder="leer = Marschziel" bind:value={befehlForm.marschraum} />
						</label>
						<label class="bf-label">
							<span class="bf-label-text">Karte</span>
							<input type="text" placeholder="z.B. TK 1:50 000" bind:value={befehlForm.karte} />
						</label>
					</div>
					<p class="befehl-hint">Befehlende Stelle ist die Organisation des Konvois; Abgangsdatum und -zeit setzt der Export.</p>
				</div>

				<!-- 1. Lage -->
				<div class="befehl-section">
					<div class="befehl-section-title">1. Lage</div>
					<label class="bf-label">
						<span class="bf-label-text">Gefahren- / Schadenlage <span class="req-mark">*</span></span>
						<textarea class="befehl-textarea" class:field-invalid={befehlError && !befehlForm.lage.trim()} rows="3" placeholder="Was am Zielort geschehen ist oder droht, soweit bekannt…" bind:value={befehlForm.lage}></textarea>
					</label>
					<label class="bf-label">
						<span class="bf-label-text">Eigene Lage</span>
						<textarea class="befehl-textarea" rows="2" placeholder="Eigene Kräfte und Mittel, Besonderheiten auf der Strecke…" bind:value={befehlForm.lage_eigene}></textarea>
					</label>
				</div>

				<!-- 2. Auftrag -->
				<div class="befehl-section">
					<div class="befehl-section-title">2. Auftrag</div>
					<label class="bf-label">
						<span class="bf-label-text">Zuteilung, Unterstellung und Abgabe von Kräften</span>
						<textarea class="befehl-textarea" rows="2" placeholder="Wer zum Verband gehört und wem er unterstellt wird…" bind:value={befehlForm.kraefte}></textarea>
					</label>
					<label class="bf-label">
						<span class="bf-label-text">Erhaltener Auftrag <span class="req-mark">*</span></span>
						<textarea class="befehl-textarea" class:field-invalid={befehlError && !befehlForm.auftrag.trim()} rows="3" placeholder="Wer, Was, Wann, Wo – wie von der anfordernden Stelle erhalten…" bind:value={befehlForm.auftrag}></textarea>
					</label>
				</div>

				<!-- 3. Durchführung -->
				<div class="befehl-section">
					<div class="befehl-section-title">3. Durchführung</div>
					<p class="befehl-hint">Marschziel, Marschweg, Marschentfernung, Marschfolge, Schließende/r, Fahrzeugabstand, Marschgeschwindigkeit und Marschpausen übernimmt ConvoyPlan aus Route, Fahrzeugen und Wegpunkten.</p>
					<div class="befehl-row">
						<label class="bf-label">
							<span class="bf-label-text">Marschform</span>
							<select bind:value={befehlForm.marschform}>
								<option value="">– nicht angegeben –</option>
								<option value="geschlossener_verband">Geschlossener Gesamtverband</option>
								<option value="einzelgruppen">Einzelgruppen</option>
								<option value="individuell">Individuelle Anreise</option>
							</select>
						</label>
					</div>
					<div class="befehl-row befehl-row-3">
						<label class="bf-label">
							<span class="bf-label-text">Ablaufpunkt (Ort) <span class="req-mark">*</span></span>
							<input type="text" class:field-invalid={befehlError && !befehlForm.ablaufpunkt.trim()} placeholder="z.B. Parkplatz Messehalle Nord" bind:value={befehlForm.ablaufpunkt} />
						</label>
						<label class="bf-label">
							<span class="bf-label-text">Ablaufzeit <span class="req-mark">*</span></span>
							<input type="datetime-local" class:field-invalid={befehlError && !befehlForm.ablaufzeit} bind:value={befehlForm.ablaufzeit} />
						</label>
						<label class="bf-label">
							<span class="bf-label-text">Ablaufführer</span>
							<input type="text" placeholder="Name / Rufname" bind:value={befehlForm.ablaufführer} />
						</label>
					</div>
					<div class="befehl-row">
						<label class="bf-label">
							<span class="bf-label-text">Marschführer/in</span>
							<input type="text" placeholder="Name / Rufname" bind:value={befehlForm.marschfuehrer} />
						</label>
						<label class="bf-label">
							<span class="bf-label-text">Marschabstand</span>
							<input type="text" placeholder="zwischen Marschgruppen, z.B. 5 min" bind:value={befehlForm.marschabstand} />
						</label>
					</div>
					<label class="bf-label">
						<span class="bf-label-text">Führer/innen der Einzelgruppen</span>
						<textarea class="befehl-textarea" rows="2" placeholder="Bei Gliederung in Marschgruppen…" bind:value={befehlForm.einzelgruppen_fuehrer}></textarea>
					</label>
					<label class="bf-label">
						<span class="bf-label-text">Beleuchtung</span>
						<textarea class="befehl-textarea" rows="2" placeholder="leer = Abblendlicht auch am Tag; Katastrophenschutz: blaues Blinklicht ohne Einsatzhorn" bind:value={befehlForm.beleuchtung}></textarea>
					</label>
					<label class="bf-label">
						<span class="bf-label-text">Marschüberwachung und Verkehrssicherung</span>
						<textarea class="befehl-textarea" rows="2" placeholder="Lotsen, Absicherung an Engstellen, Polizeibegleitung…" bind:value={befehlForm.marschueberwachung}></textarea>
					</label>
					<label class="bf-label">
						<span class="bf-label-text">Besondere Einzelheiten je nach Lage</span>
						<textarea class="befehl-textarea" rows="2" placeholder="Beflaggung, Durchlaufpunkte, Durchfahrtshöhen und Gewichtsgrenzen ergänzt ConvoyPlan." bind:value={befehlForm.besonderes}></textarea>
					</label>
				</div>

				<!-- 4. Versorgung -->
				<div class="befehl-section">
					<div class="befehl-section-title">4. Versorgung</div>
					<label class="bf-label">
						<span class="bf-label-text">Verpflegung</span>
						<textarea class="befehl-textarea" rows="2" placeholder="Mitgeführt oder an einem Halt…" bind:value={befehlForm.verpflegung}></textarea>
					</label>
					<label class="bf-label">
						<span class="bf-label-text">Betriebsstoff</span>
						<textarea class="befehl-textarea" rows="2" placeholder="leer = Alle Fahrzeuge vollgetankt am Ablaufpunkt" bind:value={befehlForm.betriebsstoff}></textarea>
					</label>
					<label class="bf-label">
						<span class="bf-label-text">Instandsetzungsdienst</span>
						<textarea class="befehl-textarea" rows="2" placeholder="Wer bei Pannen hilft oder abschleppt…" bind:value={befehlForm.instandsetzung}></textarea>
					</label>
					<label class="bf-label">
						<span class="bf-label-text">Ärztliche Versorgung</span>
						<textarea class="befehl-textarea" rows="2" placeholder="leer = Fahrzeuge mit Sonderfunktion Sanitätsdienst" bind:value={befehlForm.aerztliche_versorgung}></textarea>
					</label>
					{#if befehlForm.versorgung}
						<label class="bf-label">
							<span class="bf-label-text">Ergänzend (frühere Angabe „Versorgung“)</span>
							<textarea class="befehl-textarea" rows="2" bind:value={befehlForm.versorgung}></textarea>
						</label>
					{/if}
				</div>

				<!-- 5. Führung und Verbindung -->
				<div class="befehl-section">
					<div class="befehl-section-title">5. Führung und Verbindung</div>
					<div class="befehl-row">
						<label class="bf-label">
							<span class="bf-label-text">Funkgruppe</span>
							<input type="text" placeholder="z.B. KatS Bayern 1" bind:value={befehlForm.funkgruppe} />
						</label>
					</div>
					{#if route?.kanalwechsel?.length}
						<div class="kw-befehl-block">
							<span class="bf-label-text kw-befehl-caption">Kanalwechsel</span>
							<table class="kw-befehl-table">
								<thead><tr><th>km</th><th>Aktion</th><th>Leitstelle</th><th>Anrufgruppe</th></tr></thead>
								<tbody>
									{#each route.kanalwechsel as kw, i}
										<tr
											class:kw-clickable={kwHasZusatz(kw)}
											onclick={() => { if (kwHasZusatz(kw)) kwBefehlExpanded = kwBefehlExpanded === i ? null : i; }}
										>
											<td>{kw.km.toFixed(1)}</td>
											<td><span class="kw-typ" class:abmelden={kw.typ === 'abmelden'} class:convoy={kw.typ === 'convoy_anmeldung'}>{kwAktion(kw.typ)}</span></td>
											<td>📡 {kw.leitstelle_name}{#if kwHasZusatz(kw)}<span class="kw-chevron" class:open={kwBefehlExpanded === i}>▸</span>{/if}</td>
											<td><code>{kw.anrufgruppe}</code></td>
										</tr>
										{#if kwBefehlExpanded === i && kwHasZusatz(kw)}
											<tr class="kw-detail">
												<td colspan="4">
													<span class="kw-detail-label">Zusatzkanäle:</span>
													{#each kw.zusatz_kanaele ?? [] as zk}
														<span class="kw-zk">{zk.name || 'Kanal'} <code>{zk.kanal}</code></span>
													{/each}
												</td>
											</tr>
										{/if}
									{/each}
								</tbody>
							</table>
						</div>
					{/if}
					<label class="bf-label">
						<span class="bf-label-text">Sonstige Verbindungen, Lotsenstellen und Verkehrsleitpunkte</span>
						<textarea class="befehl-textarea" rows="2" placeholder="Verbindung zur Ablaufstelle, Lotsenstellen, Meldeköpfe…" bind:value={befehlForm.verbindungen}></textarea>
					</label>
					<label class="bf-label">
						<span class="bf-label-text">Platz der Führungskraft</span>
						<input type="text" placeholder="leer = Führungsfahrzeug aus der Marschfolge" bind:value={befehlForm.platz_fuehrung} />
					</label>
				</div>

				<!-- Anlagen, Verteiler, Unterschrift — in der FwDV ohne Hauptziffer -->
				<div class="befehl-section">
					<div class="befehl-section-title">Anlagen</div>
					<textarea class="befehl-textarea" rows="2" placeholder="Beigefügte Dokumente, Karten, Skizzen…" bind:value={befehlForm.anlagen}></textarea>
				</div>
				<div class="befehl-section">
					<div class="befehl-section-title">Verteiler</div>
					<textarea class="befehl-textarea" rows="2" placeholder="Wer eine Ausfertigung bekommt…" bind:value={befehlForm.verteiler}></textarea>
				</div>
				<div class="befehl-section">
					<div class="befehl-section-title">Unterschrift</div>
					<div class="befehl-row">
						<label class="bf-label">
							<span class="bf-label-text">Name</span>
							<input type="text" bind:value={befehlForm.unterschrift_name} />
						</label>
						<label class="bf-label">
							<span class="bf-label-text">Dienststellung</span>
							<input type="text" placeholder="z.B. Kreisbrandinspektor/in" bind:value={befehlForm.unterschrift_dienststellung} />
						</label>
					</div>
				</div>
			</div>

			<div class="befehl-modal-footer">
				<button class="modal-btn-secondary" onclick={() => (showBefehlModal = false)}>Abbrechen</button>
				<button class="modal-btn-primary" onclick={async () => { if (await saveBefehlForm()) showBefehlModal = false; }} disabled={befehlSaving}>
					{befehlSaved ? '✓ Gespeichert' : befehlSaving ? 'Speichert…' : 'Speichern & Schließen'}
				</button>
				<button class="modal-btn-export" onclick={async () => { if (await saveBefehlForm()) downloadExport('pdf'); }} disabled={befehlSaving}>
					🖨 Speichern & PDF
				</button>
				<button class="modal-btn-export" title="Aus der Word-Vorlage der Organisation (Org-Admin → Marschbefehl)" onclick={async () => { if (await saveBefehlForm()) downloadExport('docx'); }} disabled={befehlSaving}>
					📝 Speichern & Word
				</button>
			</div>
		</div>
	</div>
{/if}

<!-- ── Modal: Neuer Marschverband ─────────────────────────────────── -->
{#if showConvoyForm}
	<ConvoyFormModal
		modus="neu"
		form={newConvoy}
		onSubmit={createConvoy}
		onClose={() => (showConvoyForm = false)}
	/>
{/if}

{#if zeigeTeilen && selected}
	<KonvoiTeilenDialog konvoi={selected} istAdmin={$orgStore?.user_role === 'admin'} onGeteilt={nachTeilen} onClose={() => (zeigeTeilen = false)} />
{/if}

{#if plantTeilung && selected}
	<TeilungDialog konvoi={selected} wegpunkt={plantTeilung.wegpunkt} teilung={plantTeilung.teilung} onGespeichert={nachPlanen} onClose={() => (plantTeilung = null)} />
{/if}

{#if teiltGeplant && selected}
	<KonvoiTeilenDialog konvoi={selected} plan={teiltGeplant} istAdmin={$orgStore?.user_role === 'admin'} onGeteilt={nachGeplantTeilen} onClose={() => (teiltGeplant = null)} />
{/if}

{#if fuehrtZusammen && stammKonvoi && offeneGruppen.length}
	<ZusammenfuehrenDialog
		stamm={stammKonvoi}
		gruppen={offeneGruppen}
		fahrzeug={fuehrtZusammen.fahrzeug}
		onZusammengefuehrt={nachZusammenfuehren}
		onVerschoben={(h) => { fuehrtZusammen = null; void nachVerschieben(h); }}
		onClose={() => (fuehrtZusammen = null)}
	/>
{/if}

{#if verschiebt && selected}
	<GruppeWaehlen
		konvoiId={selected.id}
		fahrzeug={verschiebt}
		ziele={andereGruppen}
		onZusammenfuehren={() => { fuehrtZusammen = { fahrzeug: verschiebt! }; verschiebt = null; }}
		onVerschoben={nachVerschieben}
		onClose={() => (verschiebt = null)}
	/>
{/if}

{#if showShareLinkModal && selected}
	<ShareLinkModal convoyId={selected.id} convoyName={selected.name} onClose={() => (showShareLinkModal = false)} />
{/if}

<!-- ── Onboarding-Tutorial für Erstbesucher (Org & Demo) ──────────── -->
{#if $tutorialStore}
	<OnboardingTutorial
		slug={(page.params as Record<string, string>).slug}
		orgName={$orgStore?.org_name ?? ''}
		isDemo={!!demoSession}
		isAdmin={$orgStore?.user_role === 'admin'}
		onNavigate={(tab) => { if (wizardStep === 0) activeTab = tab; }}
		onSidebar={(open) => (sidebarOpen = open)}
	/>
{/if}

<!-- ── Modal: Marschverband bearbeiten ──────────────────────────── -->
{#if showEditConvoyForm}
	<ConvoyFormModal
		modus="bearbeiten"
		form={editConvoy}
		{organizations}
		zeigeAuto={selected?.status === 'planning' && !selected.teilung_geplant}
		zeigeStart={!selected?.teilung_geplant}
		onSubmit={saveConvoyEdit}
		onClose={() => (showEditConvoyForm = false)}
		onDelete={deleteConvoy}
	/>
{/if}

<style>
	:global(body) { margin: 0; font-family: system-ui, sans-serif; }
	.teilung { flex: 1 1 100%; margin: .35rem 0 0 .5rem; padding: .35rem .6rem; border-left: 3px solid var(--border); font-size: var(--text-xs); color: var(--text-2); }
	.teilung p { margin: 0 0 .2rem; overflow-wrap: anywhere; }
	.teilung ul { margin: 0 0 .2rem; padding-left: 1rem; }
	.teilung .warnung { color: var(--hinweis-gelb); }
	.auto-teilen { display: flex; align-items: center; gap: .5rem; min-height: 44px; font-size: var(--text-sm); color: var(--text-2); cursor: pointer; }
	.teilung-knoepfe { display: flex; flex-wrap: wrap; gap: .3rem; }
	.teilen-knopf { margin: .1rem 0 .4rem; }
	.veh-rechts { display: flex; align-items: center; gap: .5rem; flex-shrink: 0; }
	.gruppe-wechseln { min-width: 32px; min-height: 32px; }
	.gruppen-hinweise {
		display: flex; align-items: flex-start; gap: .5rem; flex-shrink: 0; padding: .5rem .75rem; font-size: var(--text-xs);
		color: var(--hinweis-gelb); background: rgba(212, 160, 23, .12); border-bottom: 1px solid rgba(212, 160, 23, .45);
	}
	.gruppen-hinweise ul { flex: 1; margin: 0; padding: 0; list-style: none; display: grid; gap: .25rem; }
	.gruppen-hinweise button { min-width: 32px; min-height: 32px; padding: 0; background: none; border: none; color: inherit; cursor: pointer; }
	/* 100dvh follows the iOS Safari URL bar so content (FAB, sidebar footer) stays reachable.
	   100vh kept as a fallback for browsers without dvh support. */
	.app { display: flex; height: 100vh; height: 100dvh; overflow: hidden; }

	.sidebar { width: 340px; min-width: 280px; background: var(--sidebar-bg); color: var(--text-1); display: flex; flex-direction: column; overflow: hidden; }
	.sidebar-header { display: flex; justify-content: space-between; align-items: center; padding: 1rem; border-bottom: 1px solid var(--border); background: var(--sidebar-bg); }
	.logo-wrap { flex: 1; min-width: 0; }
.logout-btn { background: none; border: none; color: var(--text-muted); cursor: pointer; font-size: 1rem; flex-shrink: 0; }
.admin-link { font-size: var(--text-xs); color: var(--text-muted); text-decoration: none; white-space: nowrap; }
.admin-link:hover { color: var(--text-2); }

	.demo-banner { display: flex; justify-content: space-between; align-items: center; padding: .4rem 1rem; background: #78350f; color: #fef3c7; font-size: var(--text-sm); gap: .5rem; }
	.demo-banner-link { color: #fde68a; font-weight: 600; white-space: nowrap; text-decoration: none; }
	.demo-banner-link:hover { text-decoration: underline; }
	.convoy-selector { display: flex; gap: .5rem; padding: .75rem 1rem; border-bottom: 1px solid var(--border); }
.convoy-selector select { flex: 1; padding: .5rem; border-radius: 6px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-1); font-size: var(--text-sm); }

	/* Beide Reiterzeilen müssen in 340 px passen — ein überlaufender Reiter
	   verschwindet hinter dem unsichtbaren Scrollbalken. Mit Inter gemessen:
	   Planung 320 px (mit Marke an „Route“), zweite Zeile samt Export 332 px. */
	.tabs { display: flex; overflow-x: auto; scrollbar-width: none; padding: .25rem .5rem; gap: .25rem; border-bottom: 1px solid var(--border); }
.tabs::-webkit-scrollbar { display: none; }
.tab { flex: 0 0 auto; padding: .5rem .6rem; background: none; border: none; color: var(--text-2); font-size: var(--text-sm); cursor: pointer; white-space: nowrap; border-radius: 4px; }
.tab.active { color: var(--text-1); background: var(--surface-2); font-weight: 600; }
.tabs-verwaltung { padding: .25rem .5rem; gap: .25rem; border-bottom: 1px solid var(--border); }
.tabs-verwaltung .tab { font-size: var(--text-sm); }
.tabs-verwaltung .tab.active { color: var(--text-1); background: var(--surface-2); }

	.tab-content { flex: 1; overflow-y: auto; padding: .75rem 1rem; }

.section { margin-bottom: .75rem; }
.section p { margin: .25rem 0; font-size: var(--text-sm); color: var(--text-2); }
.section-header { display: flex; justify-content: space-between; align-items: center; margin-top: 1.5rem; margin-bottom: .5rem; font-size: var(--text-xs); text-transform: uppercase; letter-spacing: .06em; color: var(--text-muted); }

	.map-actions { display: flex; flex-wrap: wrap; gap: .5rem; margin-bottom: .5rem; }
.btn-map { padding: .25rem .5rem; background: var(--surface-2); border: 1px solid var(--border); color: var(--text-2); border-radius: 4px; font-size: var(--text-xs); cursor: pointer; }
	.btn-map.active { background: var(--color-primary); border-color: var(--color-primary); }

	.btn-primary { width: 100%; padding: .5rem 1rem; background: var(--color-primary); color: white; border: none; border-radius: 6px; font-weight: 600; cursor: pointer; font-size: var(--text-sm); }
.btn-primary:disabled { opacity: .5; cursor: not-allowed; }
.btn-primary:hover:not(:disabled) { background: var(--color-primary-hover); }

	.btn-small { padding: .25rem .5rem; background: var(--surface-2); border: 1px solid var(--border); color: var(--text-2); border-radius: 4px; font-size: var(--text-xs); cursor: pointer; }
	.btn-small.danger { background: rgba(226,61,40,.3); border-color: var(--color-primary); }
	.btn-small.active { background: var(--color-primary); }

	.export-grid { display: flex; flex-direction: column; gap: .4rem; margin-top: .4rem; }
	/* Marschbefehl Modal. Der .modal-Prefix bleibt an den Selektoren: er hielt
	   früher die generischen .modal-Regeln ab und trennt heute die Regeln des
	   Befehlsdialogs sichtbar vom nackten Hintergrund. */
	.befehl-backdrop { align-items: flex-start; padding: 2rem 1rem; padding-bottom: calc(2rem + env(safe-area-inset-bottom)); overflow-y: auto; overscroll-behavior: contain; }
	.modal.befehl-modal { background: white; color: #1a1a1a; border-radius: 10px; width: 100%; max-width: 720px; margin: auto; padding: 0; display: flex; flex-direction: column; max-height: 100%; overflow: hidden; box-shadow: 0 12px 48px rgba(0,0,0,.45); }
	.befehl-modal-header { display: flex; align-items: center; gap: .75rem; padding: 1.1rem 1.5rem; background: #0F1B24; flex-shrink: 0; }
	.befehl-modal-header h2 { margin: 0; font-size: 1.15rem; color: white; }
	.befehl-convoy-name { flex: 1; font-size: .85rem; color: rgba(255,255,255,.65); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
	.modal-close { background: none; border: none; color: rgba(255,255,255,.7); cursor: pointer; font-size: 1.1rem; padding: .25rem; line-height: 1; }
	.modal-close:hover { color: white; }
	.befehl-modal-body { flex: 1; overflow-y: auto; padding: 1.25rem 1.5rem 1.5rem; display: flex; flex-direction: column; gap: 1.5rem; }
	.befehl-section { display: flex; flex-direction: column; gap: .6rem; }
	.befehl-section-title { font-size: .78rem; font-weight: 700; text-transform: uppercase; letter-spacing: .08em; color: #0F1B24; border-bottom: 2px solid #0F1B24; padding-bottom: .35rem; }
	.befehl-row { display: flex; gap: .75rem 1rem; flex-wrap: wrap; }
	.befehl-row-3 > * { flex: 1; min-width: 170px; }
	.befehl-row > * { flex: 1; }
	.modal.befehl-modal .bf-label { display: flex; flex-direction: column; gap: .3rem; margin-bottom: 0; font-size: .8rem; font-weight: 600; color: #333; }
	.bf-label-text { display: block; }
	.modal.befehl-modal .bf-label input, .modal.befehl-modal .bf-label select { padding: .5rem .65rem; border-radius: 5px; border: 1.5px solid #ccc; background: white; color: #111; --platzhalter: var(--platzhalter-auf-weiss); font-size: .9rem; font-family: inherit; width: 100%; box-sizing: border-box; }
	.modal.befehl-modal .bf-label input:focus, .modal.befehl-modal .bf-label select:focus { outline: none; border-color: var(--color-primary); box-shadow: 0 0 0 3px rgba(226,61,40,.12); }
	.befehl-textarea { padding: .55rem .7rem; border-radius: 5px; border: 1.5px solid #ccc; background: white; color: #111; --platzhalter: var(--platzhalter-auf-weiss); font-size: .9rem; font-family: inherit; resize: vertical; width: 100%; box-sizing: border-box; line-height: 1.5; }
	.befehl-textarea:focus { outline: none; border-color: var(--color-primary); box-shadow: 0 0 0 3px rgba(226,61,40,.12); }
	.befehl-modal-footer { display: flex; align-items: center; gap: .6rem; padding: 1rem 1.5rem; border-top: 1px solid #e5e5e5; flex-shrink: 0; background: #f8f9fa; }
	.befehl-modal-footer .modal-btn-secondary { margin-right: auto; }
	@media (max-width: 560px) {
		.befehl-backdrop { padding: .75rem .5rem; }
		.befehl-modal-footer { flex-direction: column-reverse; }
		.befehl-modal-footer button { width: 100%; }
		.befehl-modal-footer .modal-btn-secondary { margin-right: 0; }
	}
	.modal-btn-secondary { padding: .55rem 1.1rem; border-radius: 5px; border: 1.5px solid #ccc; background: white; color: #555; cursor: pointer; font-size: .88rem; }
	.modal-btn-secondary:hover { background: #f0f0f0; }
	.modal-btn-primary { padding: .55rem 1.1rem; border-radius: 5px; border: none; background: #0F1B24; color: white; cursor: pointer; font-size: .88rem; font-weight: 600; }
	.modal-btn-primary:hover { background: #1a2f42; }
	.modal-btn-primary:disabled { opacity: .5; cursor: not-allowed; }
	.modal-btn-export { padding: .55rem 1.1rem; border-radius: 5px; border: none; background: var(--color-primary); color: white; cursor: pointer; font-size: .88rem; font-weight: 600; }
	.modal-btn-export:hover { background: var(--color-primary-hover); }
	.modal-btn-export:disabled { opacity: .5; cursor: not-allowed; }
	.btn-export { display: block; padding: .45rem .75rem; background: var(--surface-2); border: 1px solid var(--border); color: var(--text-2); border-radius: 4px; font-size: var(--text-sm); text-decoration: none; cursor: pointer; text-align: left; }
	.btn-export.active { background: rgba(226,61,40,.3); border-color: var(--color-primary); }
	.btn-export:disabled { opacity: .5; cursor: not-allowed; }
	.btn-export.danger { color: var(--hinweis-rot); }
	.fahrt-zeile { display: flex; align-items: center; flex-wrap: wrap; gap: .5rem; margin: .5rem 0; }
	.fahrt-schalter { display: flex; align-items: center; gap: .35rem; font-size: var(--text-sm); cursor: pointer; }

	.route-actions { margin-top: .75rem; }
	.route-info { font-size: var(--text-sm); color: var(--text-2); margin: .4rem 0; }
	.route-weiter { display: block; width: 100%; text-align: left; padding: .4rem .6rem; background: var(--surface-2); border: 1px solid var(--border); border-radius: 6px; color: var(--text-2); font-size: var(--text-sm); cursor: pointer; }
	.route-weiter.kritisch { background: rgba(226,61,40,.15); border-color: rgba(226,61,40,.5); color: var(--text-1); }

	.hint { font-size: var(--text-xs); color: var(--text-muted); font-style: italic; margin: .25rem 0; }

	.vehicle-list { list-style: none; padding: 0; margin: 0; }
	.vehicle-item { display: flex; justify-content: space-between; align-items: center; padding: .35rem 0; border-bottom: 1px solid var(--border); font-size: var(--text-sm); }
	.status-dot { width: 10px; height: 10px; border-radius: 50%; flex-shrink: 0; }

	.tag { display: inline-block; padding: .1rem .3rem; background: var(--surface-2); border-radius: 3px; font-size: var(--text-xs); margin-left: .2rem; }
	.tag.orange { background: rgba(230,126,34,.4); }
	.tag.veraltet { background: rgba(241,196,15,.25); color: var(--hinweis-gelb); }

	.wp-list { list-style: none; padding: 0; margin: 0; }
	.wp-item { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; padding: .35rem 0; border-bottom: 1px solid var(--border); font-size: var(--text-sm); cursor: grab; }
	.wp-main { flex: 1; }
	/* Wie .wp-item, aber ohne Ziehgriff — und eine eigene Klasse, damit „die Wegpunkte“ weiter nur die Wegpunkte sind. */
	.wp-endpunkt { display: flex; justify-content: space-between; align-items: center; padding: .35rem 0; border-bottom: 1px solid var(--border); font-size: var(--text-sm); }
	.wp-actions { display: flex; gap: .25rem; }
	.wp-edit-form {
  width: 100%;
  display: flex; flex-direction: column; gap: .3rem;
  padding: .4rem .5rem;
  background: var(--surface-1);
  border-radius: 4px;
  margin-bottom: .25rem;
}
	.wp-edit-form input, .wp-edit-form select {
  padding: .3rem .4rem; border: 1px solid var(--border); border-radius: 3px;
  background: var(--surface-2); color: var(--text-1); font-size: var(--text-sm);
}
	.wp-edit-actions { display: flex; gap: .3rem; }

	.wp-quick-form { background: var(--surface-1); border-radius: 4px; padding: .5rem; margin-bottom: .5rem; display: flex; flex-direction: column; gap: .35rem; }
	.wp-quick-form input, .wp-quick-form select { padding: .3rem .4rem; border: 1px solid var(--border); border-radius: 3px; background: var(--surface-2); color: var(--text-1); font-size: var(--text-sm); }

	.schedule-table { width: 100%; border-collapse: collapse; font-size: .8rem; }
	.schedule-table th, .schedule-table td { padding: .3rem .4rem; text-align: left; border-bottom: 1px solid var(--border); color: var(--text-1); }
	.schedule-table th { color: var(--text-muted); font-weight: 600; }
	.schedule-table tr.schedule-endpoint td { font-weight: 600; color: var(--text-1); background: var(--surface-1); }

	.inline-form { display: flex; flex-direction: column; gap: .35rem; margin-bottom: .5rem; }
	.inline-form input { padding: .35rem .4rem; border-radius: 4px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-1); font-size: var(--text-sm); }
	.inline-form input::placeholder { color: var(--text-muted); }
	.inline-form button { padding: .35rem; background: var(--gruen-flaeche); color: white; border: none; border-radius: 4px; cursor: pointer; }

	.sub-convoy-item { padding: .3rem .4rem; background: var(--surface-1); border-radius: 4px; margin-bottom: .25rem; font-size: var(--text-sm); cursor: pointer; }
	.sub-convoy-item:hover { background: var(--surface-2); }

	.org-item { display: flex; justify-content: space-between; align-items: center; padding: .35rem 0; border-bottom: 1px solid var(--border); font-size: var(--text-sm); }

	.plan-kurz { display: flex; flex-wrap: wrap; align-items: center; gap: .1rem .35rem; }
	.plan-details > summary { cursor: pointer; font-size: var(--text-xs); color: var(--text-muted); margin: .15rem 0; }
	.plan-details[open] > summary { margin-bottom: .3rem; }
	.tag-pill { display: inline-block; background: rgba(52,152,219,.25); border: 1px solid var(--color-accent); border-radius: 12px; padding: .1rem .5rem; font-size: .72rem; color: var(--hinweis-blau); }

	.error-bar { background: var(--color-primary-hover); color: white; padding: .4rem .75rem; font-size: .8rem; margin: 0; display: flex; justify-content: space-between; align-items: flex-start; gap: .5rem; flex-shrink: 0; word-break: break-word; }
	.error-bar button { background: none; border: none; color: white; cursor: pointer; font-size: 1rem; flex-shrink: 0; line-height: 1; padding: 0; }
	.success-bar { background: rgba(39,174,96,.25); color: var(--hinweis-gruen); padding: .4rem .75rem; font-size: .8rem; margin: 0 0 .5rem 0; border-radius: 4px; }

	.map-area { flex: 1; position: relative; }
	/* Desktop defaults — these elements exist in DOM but are hidden */
	.topbar { display: none; }
	.sidebar-backdrop { display: none; }
	.fab-route { display: none; }
	/* Über der OSM-Nennung (MapLibre, links unten), nicht auf ihr. */
	.karte-route { position: absolute; left: 10px; bottom: 44px; z-index: 10; padding: .55rem 1rem; background: var(--color-primary); color: white; border: none; border-radius: 10px; font-size: .9rem; font-weight: 600; cursor: pointer; box-shadow: 0 4px 16px rgba(0,0,0,.35); }
	.karte-route:hover:not(:disabled) { filter: brightness(1.1); }
	.karte-route:disabled { opacity: .55; cursor: not-allowed; }
	.map-hint-bar { position: absolute; top: 1rem; left: 50%; transform: translateX(-50%); z-index: 10; background: rgba(15,27,36,.92); color: white; padding: .55rem .85rem; border-radius: 16px; display: flex; flex-direction: column; gap: .45rem; font-size: .85rem; width: min(420px, calc(100% - 2rem)); box-sizing: border-box; box-shadow: 0 4px 16px rgba(0,0,0,.35); }
	.map-hint-row { display: flex; align-items: center; gap: .75rem; }
	.map-hint-text { flex: 1; line-height: 1.3; }
	.map-hint-bar button { background: rgba(255,255,255,.2); border: none; color: white; border-radius: 12px; padding: .25rem .7rem; cursor: pointer; flex-shrink: 0; }
	/* The address search input already styles itself for a dark surface; drop its
	   default bottom margin so it sits flush inside the compact hint bar. */
	.map-hint-search :global(.search-wrap) { margin-bottom: 0; }

	/* Modal — hier bleibt nur der Hintergrund; der einzige Dialog dieser Seite
	   mit eigenem Aufbau ist der Marschbefehl (siehe .befehl-modal). Die Masken
	   „Neuer/Bearbeiten Marschverband" liegen in ConvoyFormModal.svelte.
	   `100dvh` statt `vh`: iOS Safari misst `vh` gegen die Anzeigefläche mit
	   eingefahrener Adressleiste, ein Dialog über die volle Höhe endet also
	   hinter der Leiste. `vh` bleibt als Rückfall. */
	.modal-backdrop { position: fixed; inset: 0; height: 100vh; height: 100dvh; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; z-index: 9100; }

	.convoy-vehicle-row { flex-direction: row; gap: .4rem; }
	.veh-left { display: flex; align-items: center; gap: .35rem; flex: 1; min-width: 0; }
	.veh-pos { font-size: var(--text-xs); color: var(--text-muted); flex-shrink: 0; }
	.tag.sonder { background: rgba(52,152,219,.25); color: var(--hinweis-blau); }

	.sf-select { width: 100%; padding: .25rem .35rem; border-radius: 3px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-2); font-size: var(--text-xs); }

	.detail-text { font-size: var(--text-sm); color: var(--text-2); margin: .25rem 0 0; white-space: pre-wrap; }
	details summary { cursor: pointer; font-size: var(--text-sm); color: var(--text-2); }

	.tag.fuel-tag { background: rgba(39,174,96,.25); color: var(--hinweis-gruen); }
	.tag.fuel-tag-default { background: rgba(180,150,30,.25); color: var(--hinweis-gelb); }

	.fuel-warning { background: rgba(226,61,40,.15); border: 1px solid rgba(226,61,40,.5); border-radius: 6px; padding: .65rem; margin-top: .5rem; display: flex; flex-direction: column; gap: .3rem; }
	.fuel-warning p { margin: 0; font-size: .83rem; }
	.fuel-warning p.hint { color: var(--hinweis-blass); }
	/* `p.` davor: sonst gewinnt `.section p` weiter oben, und die Farben greifen nicht. */
	p.fuel-rec-title { font-weight: 700; font-size: .88rem; color: var(--hinweis-rot); }
	p.fuel-detail { color: var(--text-1); }
	p.fuel-defaults-note { color: var(--hinweis-blass); font-size: .78rem; font-style: italic; border-top: 1px solid rgba(127,127,127,.25); padding-top: .3rem; margin-top: .1rem; }
	.fuel-actions { margin-top: .2rem; }
	.btn-fuel-search { width: 100%; padding: .4rem; background: #e67e22; color: white; border: none; border-radius: 4px; cursor: pointer; font-size: .82rem; font-weight: 600; }
	.btn-fuel-search:disabled { opacity: .5; cursor: not-allowed; }
	.fuel-defaults-inline { color: var(--hinweis-blass); font-size: .78rem; }

	.fuel-station-list { list-style: none; padding: 0; margin: .4rem 0 0; display: flex; flex-direction: column; gap: .3rem; }
	.fuel-station-item { display: flex; justify-content: space-between; align-items: flex-start; gap: .4rem; padding: .35rem; background: rgba(127,127,127,.1); border-radius: 4px; font-size: .8rem; }

	p.fuel-ok { font-size: .8rem; color: var(--hinweis-gruen); margin: .3rem 0 0; }

	.th-warning { background: rgba(52,152,219,.12); border: 1px solid rgba(52,152,219,.4); border-radius: 6px; padding: .65rem; margin-top: .5rem; display: flex; flex-direction: column; gap: .3rem; }
	/* Gelb wie „knapp": nichts ist falsch, aber es ist zu tun. */
	.th-warning.neu-verteilen { background: rgba(241,196,15,.12); border-color: rgba(241,196,15,.45); }
	.th-warning.neu-verteilen .btn-small { align-self: flex-start; }
	.faehre-zeigen { background: none; border: none; padding: 0; font: inherit; color: inherit; cursor: pointer; text-decoration: underline dotted; text-underline-offset: 2px; }
	.th-warning p { margin: 0; font-size: .83rem; }
	p.th-title { font-weight: 700; font-size: .88rem; color: var(--hinweis-blau); }
	p.th-detail { color: var(--text-1); }
	.th-list { list-style: none; padding: 0; margin: .2rem 0 0; display: flex; flex-direction: column; gap: .3rem; }
	.th-rast { list-style: none; padding: 0; }
	.th-item { display: flex; justify-content: space-between; align-items: center; gap: .4rem; padding: .35rem; background: rgba(127,127,127,.1); border-radius: 4px; font-size: .82rem; }
	.tag.th-tag { background: rgba(52,152,219,.25); color: var(--hinweis-blau); }
	.tag.th-rest-tag { background: rgba(155,89,182,.25); color: var(--hinweis-lila); }
	.tag.th-break-tag { background: rgba(241,196,15,.22); color: var(--hinweis-gelb); }
	.th-after { color: var(--hinweis-blass); font-size: .78rem; margin: 0 .35rem; }

	.wizard { flex: 1; overflow-y: auto; padding: .75rem 1rem; display: flex; flex-direction: column; gap: .5rem; }
	.wizard-steps { display: flex; align-items: center; gap: .3rem; font-size: .75rem; color: var(--text-muted); margin-bottom: .25rem; }
	.wizard-steps span.active { color: var(--text-1); font-weight: 700; }
	.wizard-steps .sep { color: var(--text-muted); }
	.wizard-title { margin: 0 0 .5rem; font-size: .95rem; font-weight: 600; color: var(--text-1); }
	.btn-skip { background: none; border: none; color: var(--text-muted); font-size: .78rem; cursor: pointer; padding: .2rem 0; text-align: left; }
	.btn-skip:hover { color: var(--text-2); }
	.tag.ausnahme { background: #7a4d00; color: #ffe2a8; display: inline-flex; align-items: center; gap: .25rem; }
	.tag-x { background: none; border: none; color: inherit; cursor: pointer; padding: 0; font-size: .75rem; line-height: 1; }
	.ausnahme-hinweis { display: flex; gap: .35rem; flex-wrap: wrap; }
	.wp-name-input { width: 100%; padding: .4rem .6rem; border-radius: 4px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-1); font-size: .85rem; box-sizing: border-box; }
	.wp-name-input::placeholder { color: var(--text-muted); }
	.wizard-wp-list { list-style: none; padding: 0; margin: 0; max-height: 120px; overflow-y: auto; }
	.wizard-wp-list li { font-size: .8rem; color: var(--text-2); padding: .2rem 0; border-bottom: 1px solid var(--border); }

	/* ── Mobile layout (≤ 768px) ─────────────────────────────────── */
	@media (max-width: 768px) {
		/* Show top bar, push content down */
		.topbar {
			display: flex;
			align-items: center;
			gap: .5rem;
			position: fixed;
			top: 0; left: 0; right: 0;
			height: calc(52px + env(safe-area-inset-top));
			padding-top: env(safe-area-inset-top);
			padding-left: max(.75rem, env(safe-area-inset-left));
			padding-right: max(.75rem, env(safe-area-inset-right));
			background: var(--sidebar-bg);
			border-bottom: 1px solid var(--border);
			/* Above sidebar (300) and backdrop (299) so the hamburger stays
			   visible and tappable while the sidebar is open. */
			z-index: 301;
			overflow: hidden;
		}

		/* Hide floating map overlays when the sidebar is open — they would
		   otherwise sit on top of the sidebar (InfoPill) or look stranded
		   along the visible edge of the map (route FAB). */
		.app.sidebar-open :global(.pill-wrap),
		.karte-route { display: none; }
		.app.sidebar-open .fab-route,
		.app.sidebar-open .map-hint-bar {
			display: none;
		}
		.hamburger {
			background: rgba(255,255,255,.1);
			border: none;
			color: white;
			border-radius: 8px;
			width: 40px;
			height: 40px;
			font-size: 1.2rem;
			cursor: pointer;
			flex-shrink: 0;
			display: flex;
			align-items: center;
			justify-content: center;
		}
		.topbar-name {
			flex: 1;
			/* min-width: 0 lets the flex item actually shrink past its text width;
			   without it, a long convoy name would push the action buttons offscreen. */
			min-width: 0;
			font-size: .9rem;
			font-weight: 600;
			color: white;
			white-space: nowrap;
			overflow: hidden;
			text-overflow: ellipsis;
		}
		.topbar-actions {
			display: flex;
			gap: .25rem;
			flex-shrink: 0;
		}
		.topbar-actions .btn-map {
			min-width: 40px;
			height: 40px;
			padding: 0 .5rem;
			font-size: .9rem;
			display: flex;
			align-items: center;
			justify-content: center;
		}

		/* Push the flex layout down to clear the fixed top bar (incl. notch). */
		.app {
			padding-top: calc(52px + env(safe-area-inset-top));
			box-sizing: border-box;
		}

		/* Sidebar becomes a fixed overlay from the left.
		   height uses dvh so the iOS Safari URL bar doesn't hide the bottom of
		   the panel — otherwise the route button & theme/version footer would
		   sit behind the address bar. */
		.sidebar {
			position: fixed;
			top: calc(52px + env(safe-area-inset-top));
			left: 0;
			bottom: auto;
			height: calc(100dvh - 52px - env(safe-area-inset-top));
			/* Dieselbe Breite wie die Schublade der Tracking-Ansicht: am Telefon
			   ist die Leiste die Arbeitsfläche, nicht der Rand der Karte. Der
			   sichtbare Rest bleibt breit genug, um sie durch Tippen auf den
			   Hintergrund wieder zu schließen.
			   `max-width: 100vw` fängt weiter ab, dass 90vw auf schmalen
			   Schirmen eine Teilpixel-Bildlaufleiste erzeugt. */
			width: min(400px, 90vw);
			min-width: 0;
			max-width: 100vw;
			z-index: 300;
			overflow-y: hidden;
			padding-bottom: env(safe-area-inset-bottom);
			padding-left: env(safe-area-inset-left);
			transform: translateX(-100%);
			transition: transform .25s ease;
		}
		.sidebar.open {
			transform: translateX(0);
		}

		/* Der Kopf der Schublade zeigt nur Logo und zwei Knöpfe — am Schreibtisch
		   Begrüßung, am Telefon aber ein Sechstel der Höhe, über den Reitern.
		   Den Namen des Verbands trägt ohnehin die Kopfleiste. */
		.sidebar-header { padding: .5rem .75rem; }
		.logo-wrap { flex: 0 1 150px; }

		/* Backdrop behind open sidebar */
		.sidebar-backdrop {
			display: block;
			position: fixed;
			inset: 0;
			background: rgba(0,0,0,.45);
			z-index: 299;
		}

		/* FAB route button floating over map. Sits above the iOS home indicator
		   and respects the URL bar via dvh on .app. */
		.fab-route {
			display: flex;
			align-items: center;
			gap: .4rem;
			position: fixed;
			bottom: calc(1.5rem + env(safe-area-inset-bottom));
			right: calc(1rem + env(safe-area-inset-right));
			z-index: 50;
			padding: .7rem 1.25rem;
			background: var(--color-primary);
			color: white;
			border: none;
			border-radius: 10px;
			font-size: .95rem;
			font-weight: 600;
			cursor: pointer;
			box-shadow: 0 4px 16px rgba(0,0,0,.35);
			min-height: 44px;
		}
		.fab-route:disabled {
			opacity: .55;
			cursor: not-allowed;
		}

		/* Marschbefehl-Dialog: bis an den Rand, mit sicherem Abstand. */
		.befehl-backdrop { padding: .75rem; padding-bottom: calc(.75rem + env(safe-area-inset-bottom)); }
		.modal.befehl-modal { max-width: 100%; }
	}

	.kw-section { margin-top: .75rem; }
	.kw-table td code { background: var(--surface-2); color: var(--text-1); padding: .1rem .3rem; border-radius: 3px; font-size: .8rem; }
	.kw-typ { display: inline-block; padding: .05rem .35rem; border-radius: 3px; font-size: var(--text-xs); background: rgba(39,174,96,.25); color: var(--hinweis-gruen); }
	.kw-typ.abmelden { background: rgba(230,126,34,.25); color: var(--hinweis-gelb); }
	.kw-typ.convoy { background: rgba(52,152,219,.25); color: var(--hinweis-blau); }
	tr.kw-clickable { cursor: pointer; }
	tr.kw-clickable:hover td { background: var(--surface-2); }
	.kw-chevron { display: inline-block; margin-left: .35rem; color: var(--text-muted); font-size: .75rem; transition: transform .15s ease; }
	.kw-chevron.open { transform: rotate(90deg); }
	tr.kw-detail td { font-size: var(--text-xs); color: var(--text-2); padding-top: .2rem; padding-bottom: .5rem; }
	.kw-detail-label { color: var(--text-muted); margin-right: .35rem; }
	.kw-zk { display: inline-block; margin-right: .6rem; white-space: nowrap; }
	.kw-zk code { background: var(--surface-2); color: var(--text-1); padding: .1rem .3rem; border-radius: 3px; }
	/* Kanalwechsel-Tabelle im (immer hellen) Marschbefehl-Modal — keine Theme-Variablen. */
	.kw-befehl-block { display: flex; flex-direction: column; gap: .3rem; }
	.kw-befehl-caption { font-size: .8rem; font-weight: 600; color: #333; }
	.kw-befehl-table { width: 100%; border-collapse: collapse; font-size: .82rem; margin-top: .3rem; }
	.kw-befehl-table th, .kw-befehl-table td { padding: .35rem .55rem; border: 1px solid #ddd; text-align: left; color: #222; }
	.kw-befehl-table th { background: #eef0f4; color: #555; font-weight: 600; }
	.kw-befehl-table td code { background: #eef0f4; color: #222; padding: .1rem .3rem; border-radius: 3px; }
	.kw-befehl-table .kw-typ { font-size: .72rem; background: #d9efe3; color: #17653f; }
	.kw-befehl-table .kw-typ.abmelden { background: #fbe6d4; color: #94460a; }
	.kw-befehl-table .kw-typ.convoy { background: #d8e9f7; color: #1c5d8f; }
	.kw-befehl-table tr.kw-clickable:hover td { background: #f4f6f9; }
	.kw-befehl-table .kw-chevron { color: #666; }
	.kw-befehl-table tr.kw-detail td { color: #444; }
	.kw-befehl-table .kw-detail-label { color: #666; }
	.kw-befehl-table .kw-zk code { background: #eef0f4; color: #222; }

	/* ── Feedback-driven additions ──────────────────────────────────── */
	.field-label { display: block; font-size: var(--text-xs); color: var(--text-muted); margin-bottom: .15rem; }
	.drag-handle { cursor: grab; color: var(--text-muted); font-size: 1rem; line-height: 1; flex-shrink: 0; user-select: none; }
	.wp-address-search { margin-top: .35rem; }
	.address-entry { margin: .4rem 0; font-size: var(--text-sm); }
	.address-entry summary { cursor: pointer; color: var(--text-2); padding: .25rem 0; }
	.address-entry-body { padding-top: .4rem; }
	/* Fixe Farben: das Modal ist immer hell, Theme-Variablen (Dark Mode) wären hier unsichtbar. */
	.befehl-hint { font-size: .82rem; color: #666; margin: 0; }
	.req-mark { color: #c23020; font-weight: 700; }
	.field-invalid { border-color: #E23D28 !important; outline: 1px solid #E23D28; }
	.demo-restrict-note { font-size: var(--text-sm); color: var(--text-2); background: var(--surface-2); border-radius: 6px; padding: .75rem; line-height: 1.5; }
	.demo-restrict-note a { color: var(--hinweis-blau); font-weight: 600; text-decoration: none; display: inline-block; margin-top: .35rem; }
	.demo-restrict-note a:hover { text-decoration: underline; }
	.ev-tag { background: var(--gruen-flaeche); color: #fff; }
	/* Sollstärke-Tabelle in der Planung */
	.soll-tabelle { width: 100%; border-collapse: collapse; font-size: .8rem; }
	.soll-tabelle th { text-align: center; font-weight: 600; color: var(--text-muted); padding: .2rem; }
	.soll-tabelle th:first-child { text-align: left; }
	.soll-tabelle td { padding: .15rem .2rem; border-top: 1px solid var(--border); }
	.soll-name { max-width: 10rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
	/* Ohne eigene Farben blieben die Felder browserweiß — im dunklen Design ein greller Block. */
	.soll-tabelle input { width: 3rem; padding: .2rem; text-align: center; font-variant-numeric: tabular-nums; border: 1px solid var(--border); border-radius: 3px; background: var(--surface-2); color: var(--text-1); }
	.soll-gesamt { text-align: center; font-weight: 700; font-variant-numeric: tabular-nums; }
	/* Regelbesatzung im Fahrzeugformular */
</style>
