<script lang="ts">
	import { onMount, onDestroy, untrack } from 'svelte';
	import { page } from '$app/state';
	import MapView from '$lib/components/MapView.svelte';
	import AppLogo from '$lib/components/AppLogo.svelte';
	import LiveIndicator from '$lib/components/LiveIndicator.svelte';
	import TrackingPwaHead from '$lib/components/TrackingPwaHead.svelte';
	import QrShare from '$lib/components/QrShare.svelte';
	import BetriebsstoffBadge from '$lib/components/BetriebsstoffBadge.svelte';
	import StaerkeBadge from '$lib/components/StaerkeBadge.svelte';
	import { betriebsstoffAus, mitStammdaten, type Betriebsstoff, type BetriebsstoffFelder } from '$lib/tracking/betriebsstoff';
	import StaerkeForm from '$lib/components/StaerkeForm.svelte';
	import { istAus, sollAus, type Staerke, type StaerkeFelder } from '$lib/tracking/staerke';
	import { fahrzeugBlase } from '$lib/tracking/fahrzeugblase';
	import { naechsterHalt, routenHalte } from '$lib/tracking/naechsterhalt';
	import { streckenstaende, vordermann } from '$lib/tracking/vordermann';
	import { funkstille, zuletztGehoert, type Gehoert } from '$lib/tracking/funkstille';
	import {
		trackApi, isTrackGate,
		type TrackPayload, type TrackGate, type TrackPosition, type VehiclePosition,
		type Waypoint,
	} from '$lib/api';
	import {
		STATUS_LABELS, STATUS_COLORS, STATUS_ICONS, HALT_LEVEL_LABELS, BREAKDOWN_LEVEL_LABELS,
		statusColor, statusSchrift, statusLabel,
	} from '$lib/tracking/status';
	import { distanceAlongRoute, routeCoords } from '$lib/tracking/eta';
	import { prefetchRouteTiles } from '$lib/tracking/tileCache';
	import { Fortschritt, laenge, naechsterWegpunktM, restLinie, wegpunktStaende } from '$lib/tracking/restroute';
	import { maneuverFrom, stepRows } from '$lib/tracking/maneuver';
	import { buildRoutePoints, computeConvoyProgress, formatDistance, type RoutePoint } from '$lib/tracking/progress';
	import { notifySignal, alarmSignal, alarmBenachrichtigen, alarmEinstellung } from '$lib/tracking/notify';
	import {
		alarmAusFrame, artText, offeneAlarme, quittiertAnwenden, signalFuer, zusammenfuehren,
		ALARM_ARTEN, type Alarm, type AlarmArt,
	} from '$lib/tracking/alarme';
	import AlarmEinstellungen from '$lib/components/AlarmEinstellungen.svelte';
	import type { ConnectionState } from '$lib/tracking/connection';
	import { ART_ICON, mitSchaetzung, ueberfahrtName } from '$lib/tracking/ueberfahrt';
	import { linkUeberfahrten } from '$lib/tracking/link-ueberfahrten.svelte';
	import { createLiveSocket, CLOSE_UNAUTHORIZED, type LiveSocket } from '$lib/tracking/socket';
	import { createBelegung, geraeteKennung, BELEGT_HINWEIS, belegtZusatz } from '$lib/tracking/belegung';
	import { TRACKER_HINWEIS, istPositionAbgelehnt, istPositionsquelle, trackerHaeltPosition } from '$lib/tracking/positionsquelle';
	import { reiterMerken } from '$lib/reiter-merken.svelte';
	import FahrtHinweis from '$lib/fahrt/FahrtHinweis.svelte';

	const slug = $derived(page.params.slug!);

	let data = $state<TrackPayload | null>(null);
	// Fahrtaufzeichnung: der letzte Frame `fahrt_aufzeichnung` gilt vor dem
	// Stand beim Laden — so erscheint der Hinweis, sobald die Führung einschaltet.
	let fahrtLive = $state<boolean | null>(null);
	const fahrtAufgezeichnet = $derived(fahrtLive ?? data?.fahrt_aufzeichnen ?? false);
	let gate = $state<TrackGate | null>(null);
	let error = $state('');
	let loading = $state(true);

	let pwInput = $state('');
	let pwBusy = $state(false);
	// Ob dieser Link ein Passwort verlangt: entweder stand die Maske da, oder es
	// liegt ein Sitzungstoken vor — das gibt es nur nach einer Eingabe. Nach dem
	// Öffnen verrät die Nutzlast selbst nichts mehr darüber.
	let hasPassword = $state(false);

	// Weitergabe an Mitfahrer. Die Adresse ohne Query und Fragment — das
	// Sitzungstoken steht im sessionStorage und gehört in keinen QR-Code.
	let shareOpen = $state(false);
	let trackUrl = $derived(
		typeof window === 'undefined' ? '' : `${window.location.origin}/track/${slug}`
	);

	let activeTab = $state<'fahrzeuge' | 'zeitplan' | 'route'>('fahrzeuge');
	reiterMerken(['fahrzeuge', 'zeitplan', 'route'], () => activeTab, (r) => (activeTab = r));
	let sidebarOpen = $state(false);
	let wsState = $state<ConnectionState>('idle');

	let livePositions = $state<Map<string, VehiclePosition>>(new Map());
	// Live vehicle status overrides received via WebSocket (vehicle_id → status).
	let liveStatuses = $state<Map<string, string>>(new Map());
	/**
	 * Quittungen der Führung aus dem Kanal (`alarm_quittiert`), je Fahrzeug. Ein
	 * neuer Status räumt sie ab — er ist ein neuer Alarm oder keiner mehr.
	 */
	let liveQuittungen = $state<Map<string, { von: string; at: string }>>(new Map());
	// Stärkemeldungen, die während der geöffneten Ansicht hereinkommen —
	// sie schlagen die Zahlen aus der Nutzlast beim Laden.
	let liveStaerken = $state<Map<string, Staerke>>(new Map());
	let liveBetriebsstoff = $state<Map<string, Betriebsstoff>>(new Map());
	// Was die Führung seit dem Laden an der Positionsquelle umgestellt hat
	// (`positionsquelle`); fehlt ein Fahrzeug hier, gilt der Stand aus dem Laden.
	let liveUebersteuert = $state<Map<string, boolean>>(new Map());
	let live: LiveSocket | null = null;
	let mapView = $state<ReturnType<typeof MapView>>();

	// ── Driver mode (scope === 'driver'): pick a vehicle & send GPS/status ──
	const isSecure = typeof window !== 'undefined' && window.isSecureContext;
	let isDriver = $derived(data?.scope === 'driver');
	let myVehicleId = $state('');
	let transmitting = $state(false);
	let manualMode = $state(false);
	let geoWatcher: number | null = null;
	let driverError = $state('');
	let pendingStatus = $state<'technical_halt' | 'breakdown' | null>(null);
	let pendingNote = $state('');
	let wakeLock: WakeLockSentinel | null = null;
	const SESSION_KEY = $derived(`cp-track-driver-${slug}`);

	// Fahrzeuge, die ein anderes Gerät gewählt hat — App, zweiter Tab, angemeldete
	// Ansicht. Der Server führt die Liste (`$lib/tracking/belegung`); sie stehen
	// im Wähler, lassen sich aber nicht nehmen.
	let fremdBelegt = $state<ReadonlySet<string>>(new Set());
	let fremdVoll = $state<ReadonlySet<string>>(new Set());
	const belegung = createBelegung({
		send: (frame) => live?.send(frame) ?? false,
		onChange: (fremd, voll) => { fremdBelegt = fremd; fremdVoll = voll; },
		onAbgelehnt: () => {
			stopTransmitting();
			myVehicleId = '';
			driverError = BELEGT_HINWEIS;
		},
	});
	$effect(() => { if (isDriver) belegung.waehlen(myVehicleId); });
	// ── Geteilter Konvoi (`services/gruppen.py`) ─────────────────────────────
	// Der Link gilt für Stamm und Gruppen; gezeigt wird die Gruppe des eigenen
	// Fahrzeugs. Die Fahrzeuge der anderen stehen nur in der Auswahl: Ihre Änderungen
	// hört diese Verbindung nicht, also zählen sie nirgends mit.
	let fremde = $derived(new Set(
		(data?.vehicles ?? []).filter((v) => v.gruppe && data?.gruppe && v.gruppe.id !== data.gruppe.id).map((v) => v.id)
	));
	let gezeigte = $derived(fremde.size ? (data?.vehicles ?? []).filter((v) => !fremde.has(v.id)) : (data?.vehicles ?? []));
	/** Für die Auswahl: je Gruppe ihre Fahrzeuge, in der Reihenfolge der Antwort (die eigene zuerst). */
	let auswahl = $derived.by(() => {
		const je = new Map<string, { name: string | null; fahrzeuge: TrackPayload['vehicles'] }>();
		for (const v of data?.vehicles ?? []) {
			const g = data?.gruppe ? v.gruppe : null;
			const eintrag = je.get(g?.id ?? '') ?? { name: g?.name ?? null, fahrzeuge: [] };
			eintrag.fahrzeuge.push(v);
			je.set(g?.id ?? '', eintrag);
		}
		return [...je.values()];
	});
	/** Name der Gruppe, in die das eigene Fahrzeug gerade zog. */
	let neueGruppe = $state<string | null>(null);
	$effect(() => {
		if (!neueGruppe) return;
		const t = setTimeout(() => (neueGruppe = null), 60_000);
		return () => clearTimeout(t);
	});
	let nachladeTimer: ReturnType<typeof setTimeout> | null = null;
	/** Zählt Meldungen (Status, Alarm, Stärke …): Kam während des Ladens eine, ist die Antwort schon alt. */
	let meldungenGezaehlt = 0;

	/** `gruppe` und `gruppen_geaendert` kommen kurz nacheinander: einmal laden. */
	function nachladenPlanen(ms = 300) {
		if (nachladeTimer) clearTimeout(nachladeTimer);
		nachladeTimer = setTimeout(() => { nachladeTimer = null; void nachladen(); }, ms);
	}

	/**
	 * Den Stand neu holen, ohne den Kanal anzufassen: GPS, Belegung und
	 * Alarmprotokoll laufen weiter, und nichts davon tönt.
	 */
	async function nachladen() {
		const fuer = myVehicleId;
		const vorher = meldungenGezaehlt;
		try {
			const result = await trackApi.get(slug, loadStoredToken(), fuer);
			if (isTrackGate(result)) return;
			if (nachladeTimer) return; // inzwischen kam noch etwas: die nächste Antwort gilt
			if (fuer !== myVehicleId || vorher !== meldungenGezaehlt) return nachladenPlanen(100);
			standUebernehmen(result);
		} catch {
			// Im Funkloch: noch einmal, der alte Stand zeigte die falsche Gruppe. Gilt der Link
			// nicht mehr (`error` aus dem Kanal), hört es auf.
			if (!nachladeTimer && !error) nachladenPlanen(5_000);
		}
	}

	function standUebernehmen(neu: TrackPayload) {
		const alt = data;
		if (!alt) return;
		const gewechselt = alt.gruppe ? alt.gruppe.id !== neu.gruppe?.id : alt.name !== neu.name;
		const fremd = new Set(neu.vehicles.filter((v) => v.gruppe && neu.gruppe && v.gruppe.id !== neu.gruppe.id).map((v) => v.id));
		// Was der Kanal inzwischen brachte, ist jünger als die Antwort.
		const positionen = new Map(neu.positions.map((p) => [p.vehicle_id, positionToVehicle(p)]));
		for (const [id, p] of livePositions) {
			const vomServer = positionen.get(id);
			if (fremd.has(id) || !neu.vehicles.some((v) => v.id === id)) continue;
			if (id === myVehicleId || (vomServer && Date.parse(p.recorded_at) > Date.parse(vomServer.recorded_at))) positionen.set(id, p);
		}
		// Dieselbe Linie behalten: Ein neues Objekt passte den Kartenausschnitt neu ein.
		data = JSON.stringify(neu.geojson) === JSON.stringify(alt.geojson) ? { ...neu, geojson: alt.geojson } : neu;
		livePositions = positionen;
		liveStatuses = new Map();
		liveQuittungen = new Map();
		liveStaerken = new Map();
		liveBetriebsstoff = new Map();
		liveUebersteuert = new Map();
		fahrtLive = null;
		alarmeVorbelegen(neu);
		ueberfahrt.starten(neu.hat_ueberfahrt, gewechselt);
		if (myVehicleId && !neu.vehicles.some((v) => v.id === myVehicleId)) {
			// Mit der gelöschten Gruppe aus dem Konvoi gefallen: Der Server verwirft, was es sendet.
			stopTransmitting();
			myVehicleId = '';
			driverError = 'Dein Fahrzeug steht nicht mehr in diesem Konvoi.';
		}
		if (!gewechselt) return;
		fortschritt = new Fortschritt();
		maxFrontM = 0;
		announcedIds = new Set();
		seededAnnouncements = false;
		pointEvent = null;
		neueGruppe = myVehicleId ? (neu.gruppe?.name ?? neu.name) : null;
	}

	// Ein Fahrzeug der anderen Gruppe gewählt: Dann gilt deren Route.
	$effect(() => {
		if (myVehicleId && fremde.has(myVehicleId)) untrack(() => nachladenPlanen());
	});
	// Fahrzeug abgegeben: Der Server stellt die Verbindung ohne `gruppe`-Frame zurück auf
	// den Konvoi des Links, also gilt wieder dessen Stand.
	let hatteFahrzeug = false;
	$effect(() => {
		const hat = !!myVehicleId;
		if (hatteFahrzeug && !hat) untrack(() => { if (data?.gruppe) nachladenPlanen(); });
		hatteFahrzeug = hat;
	});

	let myStatus = $derived.by(() => {
		const v = (data?.vehicles ?? []).find((x) => x.id === myVehicleId);
		return v ? statusOf(v) : 'planned';
	});

	// Hat die Führung meinen Alarm gesehen? Live aus dem Kanal, sonst aus dem
	// Abruf — der aber nur, solange seither kein neuer Status kam.
	let myQuittung = $derived.by(() => {
		if (myStatus !== 'technical_halt' && myStatus !== 'breakdown') return null;
		const live = liveQuittungen.get(myVehicleId);
		if (live) return live;
		if (liveStatuses.has(myVehicleId)) return null;
		const v = (data?.vehicles ?? []).find((x) => x.id === myVehicleId);
		return v?.alarm_quittiert_von && v.alarm_quittiert_at
			? { von: v.alarm_quittiert_von, at: v.alarm_quittiert_at }
			: null;
	});

	// ── Alarme anderer Fahrzeuge (Technischer Halt, Ausfall) ──
	// Regeln in `$lib/tracking/alarme.ts`. Das Protokoll wird aus dem geladenen
	// Stand vorbelegt (ohne Signal — das ist keine Neuigkeit) und nach jedem
	// Neuverbinden noch einmal, damit ein Alarm aus dem Funkloch nicht fehlt.
	let alarme = $state<Alarm[]>([]);
	let alarmSeq = 0;
	let alarmAusgeblendet = $state<ReadonlySet<string>>(new Set());
	const neueAlarmId = () => `a${++alarmSeq}`;

	function alarmeAus(p: TrackPayload): Alarm[] {
		return offeneAlarme(p.vehicles.map((v) => ({
			vehicle_id: v.id, label: v.callsign || v.name, status: v.vehicle_status,
			ts: v.alarm_ts, quittiert_von: v.alarm_quittiert_von,
		})), neueAlarmId);
	}

	function alarmeVorbelegen(p: TrackPayload) {
		alarme = zusammenfuehren(alarme, alarmeAus(p)).liste;
	}

	/** Ein Alarm aus dem Kanal: ins Protokoll, und nur ein neuer tönt. */
	function alarmEingang(a: Alarm) {
		if (fremde.has(a.vehicle_id)) return;
		// Der Alarm ist zugleich der Status — der Server schickt `status_update`
		// davor, aber auf die Reihenfolge verlässt sich die Ansicht nicht.
		liveStatuses = new Map(liveStatuses).set(a.vehicle_id, a.alert_type);
		const r = zusammenfuehren(alarme, [a]);
		alarme = r.liste;
		for (const neu of r.hinzu) {
			const modus = signalFuer(neu, $alarmEinstellung, myVehicleId || null);
			alarmSignal(modus, neu.alert_type === 'breakdown');
			if (modus !== 'aus') {
				const label = neu.vehicle_label ?? vehicleNames.get(neu.vehicle_id) ?? 'Fahrzeug';
				void alarmBenachrichtigen(`${artText(neu.alert_type)} · ${label}`, neu.note ?? '', `alarm-${neu.vehicle_id}`);
			}
		}
	}

	/** Quittieren am Server — nur Fahrer-Links; Lese-Links lehnt der Server ab. */
	function alarmQuittieren(a: Alarm) {
		if (!isDriver || a.acknowledged) return;
		// Nur, was hinausging, gilt hier als quittiert — sonst glaubte der
		// Fahrer-Link es, und am Server und bei der Besatzung käme nichts an.
		if (!live?.send({ type: 'alarm_quittieren', vehicle_id: a.vehicle_id, alarm_ts: a.ts })) {
			driverError = 'Keine Verbindung – Alarm nicht quittiert';
			return;
		}
		alarme = alarme.map((x) => (x.id === a.id ? { ...x, acknowledged: true } : x));
	}

	/** Läuft der Alarm noch? Der aktuelle Status des Fahrzeugs entscheidet. */
	function alarmLaeuft(a: Alarm): boolean {
		const v = (data?.vehicles ?? []).find((x) => x.id === a.vehicle_id);
		const status = v ? statusOf(v) : a.alert_type;
		if (!ALARM_ARTEN.includes(status as AlarmArt)) return false;
		// Nur der jüngste Alarm eines Fahrzeugs kann noch laufen.
		const juengster = alarme.find((x) => x.vehicle_id === a.vehicle_id);
		return juengster?.id === a.id;
	}

	/** Das Protokoll ohne Fahrzeuge, die inzwischen in einer anderen Gruppe fahren. */
	let gezeigteAlarme = $derived(fremde.size ? alarme.filter((a) => !fremde.has(a.vehicle_id)) : alarme);
	let bannerAlarm = $derived(
		gezeigteAlarme.find((a) => !a.acknowledged && !alarmAusgeblendet.has(a.id) && a.vehicle_id !== myVehicleId && alarmLaeuft(a)) ?? null
	);

	// Nach einem Neuverbinden (Funkloch) den Stand neu holen — nur die Alarme.
	let warVerbunden = false;
	let warWeg = false;
	$effect(() => {
		const st = wsState;
		untrack(() => {
			if (st === 'open' || st === 'stale') {
				if (warVerbunden && warWeg) void alarmeNachladen();
				warVerbunden = true;
				warWeg = false;
			} else if (st === 'reconnecting' || st === 'offline') {
				warWeg = true;
			}
		});
	});

	async function alarmeNachladen() {
		try {
			const result = await trackApi.get(slug, loadStoredToken(), myVehicleId);
			if (isTrackGate(result)) return;
			// Im Funkloch geteilt: Der Frame ging verloren, der Stand sagt es.
			if (result.gruppe || data?.gruppe) return standUebernehmen(result);
			// Was im Funkloch geschah, steht nur im Stand des Servers: Status und
			// Quittung je Fahrzeug übernehmen, sonst hinge das Banner am alten Stand.
			const statuses = new Map(liveStatuses);
			const quittungen = new Map(liveQuittungen);
			for (const v of result.vehicles) {
				statuses.set(v.id, v.vehicle_status ?? 'planned');
				if (v.alarm_quittiert_von && v.alarm_quittiert_at) {
					quittungen.set(v.id, { von: v.alarm_quittiert_von, at: v.alarm_quittiert_at });
				} else {
					quittungen.delete(v.id);
				}
			}
			liveStatuses = statuses;
			liveQuittungen = quittungen;
			alarmeVorbelegen(result);
		} catch { /* beim nächsten Mal */ }
	}

	function alarmZeit(iso: string): string {
		return new Date(iso).toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });
	}

	// vehicle id → label for live markers on the map
	let vehicleNames = $derived(
		new Map(gezeigte.map((v) => [v.id, v.callsign || v.name]))
	);
	// vehicle id → status color so the map markers reflect the current status.
	let vehicleColors = $derived(
		new Map(gezeigte.map((v) => [v.id, statusColor(statusOf(v))]))
	);

	// Wegpunkte entlang der Route — einmal je Route, nicht je Position. Eine
	// geplante Ankunft am Ziel kennt der Fahrer-Link nicht; dort bleibt es bei
	// der Entfernung, sofern kein Wegpunkt am Ende steht.
	let blasenLinie = $derived(routeCoords(data?.geojson));
	let blasenHalte = $derived(routenHalte(blasenLinie, data?.waypoints ?? []));

	let marschfolge = $derived(
		[...gezeigte].sort((a, b) => a.position - b.position)
			.map((v) => ({ id: v.id, name: v.callsign || v.name }))
	);
	let blasenStaende = $derived(streckenstaende(blasenLinie, livePositions));

	// --- Funkstille ------------------------------------------------------------
	// Wie in der Konvoi-Ansicht (`funkstille.ts`): ein Fahrzeug, das fuhr und
	// seit drei Minuten keine Position schickt. Auch hier, weil die Besatzung
	// dahinter als Erste merkt, wenn der Vordermann fehlt. Das eigene Fahrzeug
	// zählt nicht — dessen Ausfall zeigt die Verbindungsanzeige.
	let stilleUhr = $state(Date.now());
	let stilleTakt: ReturnType<typeof setInterval> | null = null;
	let gehoert = new Map<string, Gehoert>();
	// Dazu, wer nach der Ankunft von Fähre oder Autozug stumm bleibt: An Bord gilt
	// keine Funkstille, ohne diese Meldung fiele er niemandem auf.
	type Stille = { art: 'funkstille' | 'faehre'; id: string; seit: number; kmh?: number };
	const stilleKey = (f: Stille) => `${f.art}:${f.id}`;
	let stillen = $state<Stille[]>([]);
	let stilleAusgeblendet = $state<ReadonlySet<string>>(new Set());
	// Der öffentliche Kanal beantwortet keine Pings (`socket.ts`): Ob er lebt
	// oder nur alle schweigen, sieht man ihm erst nach drei Minuten an — genau
	// der Frist hier. Verbunden heißt deshalb: offen (oder „still") und in der
	// letzten Minute irgendeine Nachricht, z. B. die Position eines anderen
	// Fahrzeugs. Schweigt der ganze Kanal, gibt es keine Meldung; dann lässt
	// sich die eigene Funkstille nicht von der der anderen trennen.
	const LEBENSZEICHEN_MS = 60_000;
	let letzteNachricht = 0;
	let verbundenSeit = $state<number | null>(null);

	// --- Fähre und Autozug (`$lib/tracking/ueberfahrt`) -----------------------
	// An Bord kommt kein GPS an. Die geschätzte Lage ist nur Anzeige: Ansagen,
	// Restroute und Abbiegehinweis rechnen weiter mit echten Positionen, und
	// gesendet wird sie nie.
	const ueberfahrt = linkUeberfahrten(() => slug, loadStoredToken, () => myVehicleId || null);
	let anBord = $derived(new Map(ueberfahrt.stand.fahrzeuge.map((f) => [f.vehicle_id, f])));
	let anzeigePositionen = $derived(
		mitSchaetzung(livePositions, ueberfahrt.stand.fahrzeuge, ueberfahrt.stand.ueberfahrten, stilleUhr)
	);
	// Überfällig, solange auch seit der letzten Abfrage keine echte Position kam.
	let ueberfaellige = $derived(ueberfahrt.stand.fahrzeuge
		.filter((f) => f.ueberfaellig && anzeigePositionen.get(f.vehicle_id)?.geschaetzt));
	const ueberfahrtVon = (nr: number) => ueberfahrt.stand.ueberfahrten.find((u) => u.nr === nr);

	$effect(() => {
		const offen = wsState === 'open' || wsState === 'stale';
		untrack(() => {
			if (offen && verbundenSeit === null) verbundenSeit = Date.now();
			else if (!offen) verbundenSeit = null;
		});
	});
	let statusVon = $derived(new Map(gezeigte.map((v) => [v.id, statusOf(v)])));
	$effect(() => {
		void stilleUhr; // der Takt: bei Funkstille trifft ja gerade nichts ein
		const jetzt = Date.now();
		gehoert = zuletztGehoert(gehoert, livePositions, jetzt);
		const status = statusVon;
		const eigenes = isDriver ? myVehicleId : '';
		const lebt = jetzt - letzteNachricht < LEBENSZEICHEN_MS;
		const neu: Stille[] = [
			...funkstille(gehoert, livePositions, (id) => status.get(id) ?? '', jetzt, lebt ? verbundenSeit : null)
				.filter((f) => !anBord.has(f.id))
				.map((f) => ({ art: 'funkstille' as const, ...f })),
			...ueberfaellige.map((f) => ({ art: 'faehre' as const, id: f.vehicle_id, seit: Date.parse(f.an) })),
		].filter((f) => f.id !== eigenes).sort((a, b) => a.seit - b.seit);
		untrack(() => {
			const vorher = new Set(stillen.map(stilleKey));
			if (neu.some((f) => !vorher.has(stilleKey(f)) && !stilleAusgeblendet.has(stilleKey(f)))) notifySignal(false);
			const bleiben = [...stilleAusgeblendet].filter((k) => neu.some((f) => stilleKey(f) === k));
			if (bleiben.length !== stilleAusgeblendet.size) stilleAusgeblendet = new Set(bleiben);
			if (neu.map((f) => `${stilleKey(f)}@${f.seit}`).join() !== stillen.map((f) => `${stilleKey(f)}@${f.seit}`).join()) stillen = neu;
		});
	});
	let sichtbareStillen = $derived(stillen.filter((f) => !stilleAusgeblendet.has(stilleKey(f))));
	let stilleSeit = $derived(new Map(stillen.filter((f) => f.art === 'funkstille').map((f) => [f.id, f.seit])));
	function minutenSeit(t: number): number {
		return Math.max(1, Math.floor((stilleUhr - t) / 60_000));
	}

	// vehicle id → Zeilen der Kartenblase: dieselben Angaben wie die Fahrzeugzeile.
	let vehicleInfo = $derived(
		new Map(gezeigte.map((v) => {
			const st = statusOf(v);
			const felder = staerkeVon(v);
			const pos = livePositions.get(v.id);
			const bord = anBord.get(v.id);
			const schiff = bord && ueberfahrtVon(bord.nr);
			return [v.id, fahrzeugBlase({
				name: v.callsign ? v.name : null,
				status: st,
				statusText: STATUS_LABELS[st] ?? st,
				soll: sollAus(felder),
				ist: istAus(felder),
				betriebsstoff: betriebsstoffVon(v),
				anBord: bord && schiff ? { name: ueberfahrtName(schiff), an: fmtTime(bord.an), ueberfaellig: ueberfaellige.includes(bord) } : null,
				naechster: pos && !bord?.geschaetzt ? naechsterHalt(blasenLinie, blasenHalte, pos, data?.start_time ?? null, Date.now()) : null,
				vordermann: vordermann(marschfolge, blasenStaende, v.id),
				stilleSeitMin: stilleSeit.has(v.id) ? minutenSeit(stilleSeit.get(v.id)!) : null,
			}, Date.now())];
		}))
	);

	// Only offer the schedule tab when at least one waypoint has a planned time.
	let hasSchedule = $derived((data?.waypoints ?? []).some((w) => w.planned_arrival));
	// Erst mit geladenen Daten — sonst fiele ein gemerkter Reiter beim Neuladen zurück.
	$effect(() => { if (data && !hasSchedule && activeTab === 'zeitplan') activeTab = 'fahrzeuge'; });

	// Die Abbiegehinweise als Liste — für alle, auch für Beobachter. Der Stand
	// bezieht sich auf die Verbandsspitze und sagt das dazu.
	let hasSteps = $derived((data?.route_steps ?? []).length > 0);
	$effect(() => { if (data && !hasSteps && activeTab === 'route') activeTab = 'fahrzeuge'; });

	function statusOf(v: { id: string; vehicle_status: string | null }): string {
		return liveStatuses.get(v.id) ?? v.vehicle_status ?? 'planned';
	}

	/** Die Stärkefelder eines Fahrzeugs, mit der neuesten Live-Meldung obenauf. */
	function staerkeVon(v: StaerkeFelder & { id: string }): StaerkeFelder {
		const live = liveStaerken.get(v.id);
		if (!live) return v;
		return {
			...v,
			staerke_ist_fuehrer: live.fuehrer,
			staerke_ist_unterfuehrer: live.unterfuehrer,
			staerke_ist_mannschaften: live.mannschaften,
		};
	}

	/** Betriebsstofflage eines Fahrzeugs — die Live-Meldung vor dem geladenen Stand. */
	function betriebsstoffVon(v: BetriebsstoffFelder & { id: string }): Betriebsstoff | null {
		return mitStammdaten(liveBetriebsstoff.get(v.id) ?? betriebsstoffAus(v), v);
	}

	function tokenStorageKey(s: string) { return `track_token_${s}`; }

	function loadStoredToken(): string | undefined {
		if (typeof sessionStorage === 'undefined') return undefined;
		return sessionStorage.getItem(tokenStorageKey(slug)) ?? undefined;
	}

	function storeToken(token: string) {
		try { sessionStorage.setItem(tokenStorageKey(slug), token); } catch { /* ignore */ }
	}

	function clearToken() {
		try { sessionStorage.removeItem(tokenStorageKey(slug)); } catch { /* ignore */ }
	}

	async function load() {
		loading = true;
		error = '';
		try {
			const token = loadStoredToken();
			const result = await trackApi.get(slug, token, myVehicleId || gemerktesFahrzeug());
			if (isTrackGate(result)) {
				gate = result;
				data = null;
				hasPassword = true;
			} else {
				gate = null;
				data = result;
				hasPassword = !!token;
				const initial = new Map<string, VehiclePosition>();
				for (const p of result.positions) initial.set(p.vehicle_id, positionToVehicle(p));
				livePositions = initial;
				liveStatuses = new Map();
				liveQuittungen = new Map();
				liveStaerken = new Map();
				liveBetriebsstoff = new Map();
				alarmeVorbelegen(result);
				ueberfahrt.starten(result.hat_ueberfahrt);
				connectWs(token);
				restoreDriverSession();
			}
		} catch (e) {
			error = (e as Error).message || 'Tracking-Link nicht erreichbar.';
		} finally {
			loading = false;
		}
	}

	async function submitPassword() {
		pwBusy = true;
		error = '';
		try {
			const { token } = await trackApi.auth(slug, pwInput);
			storeToken(token);
			pwInput = '';
			await load();
		} catch (e) {
			error = (e as Error).message || 'Falsches Passwort';
			clearToken();
		} finally {
			pwBusy = false;
		}
	}

	function positionToVehicle(p: TrackPosition): VehiclePosition {
		return {
			vehicle_id: p.vehicle_id,
			lat: p.lat, lon: p.lon,
			speed_kmh: p.speed_kmh, heading: p.heading,
			recorded_at: p.recorded_at,
			quelle: p.quelle ?? null,
		};
	}

	function connectWs(token?: string) {
		if (typeof window === 'undefined') return;
		live?.close();
		live = createLiveSocket({
			// Bei jedem Versuch neu gebildet: nach einer Passworteingabe steht ein
			// neues Sitzungs-Token im `sessionStorage`, und der Neuaufbau soll es
			// benutzen statt des abgelaufenen aus dem ersten Aufruf.
			url: () => {
				const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
				const current = loadStoredToken() ?? token;
				const params = new URLSearchParams({ client: geraeteKennung() });
				if (current) params.set('token', current);
				return `${proto}//${window.location.host}/api/ws/track/${slug}?${params}`;
			},
			onState: (state) => { wsState = state; },
			onFatal: (code) => {
				// 4001: die Sitzung des Passwortlinks ist abgelaufen — zurück zur
				// Abfrage statt endlos gegen eine geschlossene Tür zu klopfen.
				if (code === CLOSE_UNAUTHORIZED) { clearToken(); void load(); return; }
				ueberfahrt.stoppen();
				error = 'Dieser Tracking-Link ist nicht mehr gültig.';
			},
			onMessage: (raw) => {
				letzteNachricht = Date.now();
				if (belegung.handle(raw)) return;
				// Ein Tracker sendet für mein Fahrzeug: Position verworfen, Meldungen
				// bleiben möglich. Nur der Absender bekommt das.
				if (istPositionAbgelehnt(raw)) {
					if (raw.vehicle_id !== myVehicleId) return;
					if (transmitting) stopTransmitting();
					driverError = TRACKER_HINWEIS;
					return;
				}
				if (istPositionsquelle(raw)) {
					meldungenGezaehlt++;
					liveUebersteuert = new Map(liveUebersteuert).set(raw.vehicle_id, raw.tracker_uebersteuert);
					return;
				}
				const msg = raw as Record<string, unknown> & { type?: string; vehicle_id?: unknown; lat?: unknown };
				if (msg.type !== undefined && !msg.type.startsWith('position')) meldungenGezaehlt++;
				if (msg.type === 'gruppen_geaendert') { nachladenPlanen(); return; }
				if (msg.type === 'gruppe') {
					// Schon gezeigt (nach dem Neuladen zieht die Verbindung erst nach): nichts zu tun.
					const id = (msg.gruppe as { id?: unknown } | null)?.id;
					if (msg.vehicle_id === myVehicleId && id !== data?.gruppe?.id) nachladenPlanen();
					return;
				}
				if (msg.type === 'fahrt_aufzeichnung') {
					if (typeof msg.an === 'boolean') fahrtLive = msg.an;
					return;
				}
				const alarm = alarmAusFrame(raw, neueAlarmId());
				if (alarm) {
					alarmEingang(alarm);
					return;
				}
				if (msg.type === 'status_update') {
					if (typeof msg.vehicle_id === 'string' && typeof msg.vehicle_status === 'string') {
						const next = new Map(liveStatuses);
						next.set(msg.vehicle_id, msg.vehicle_status);
						liveStatuses = next;
						if (liveQuittungen.has(msg.vehicle_id)) {
							const ohne = new Map(liveQuittungen);
							ohne.delete(msg.vehicle_id);
							liveQuittungen = ohne;
						}
					}
					return;
				}
				if (msg.type === 'alarm_quittiert') {
					if (
						typeof msg.vehicle_id === 'string' && typeof msg.quittiert_von === 'string' &&
						typeof msg.quittiert_at === 'string'
					) {
						liveQuittungen = new Map(liveQuittungen).set(msg.vehicle_id, {
							von: msg.quittiert_von, at: msg.quittiert_at,
						});
						if (typeof msg.alarm_ts === 'string') {
							alarme = quittiertAnwenden(alarme, msg.vehicle_id, msg.alarm_ts, msg.quittiert_von);
						}
					}
					return;
				}
				if (msg.type === 'staerke_update') {
					if (
						typeof msg.vehicle_id === 'string' && typeof msg.fuehrer === 'number' &&
						typeof msg.unterfuehrer === 'number' && typeof msg.mannschaften === 'number'
					) {
						const next = new Map(liveStaerken);
						next.set(msg.vehicle_id, {
							fuehrer: msg.fuehrer, unterfuehrer: msg.unterfuehrer, mannschaften: msg.mannschaften,
						});
						liveStaerken = next;
					}
					return;
				}
				if (msg.type === 'betriebsstoff_update') {
					if (typeof msg.vehicle_id === 'string') {
						const num = (x: unknown) => (typeof x === 'number' ? x : null);
						const next = new Map(liveBetriebsstoff);
						next.set(msg.vehicle_id, {
							verbrauch: num(msg.verbrauch), tank: num(msg.tank), fuellstand: num(msg.fuellstand),
						});
						liveBetriebsstoff = next;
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
				if (typeof msg.vehicle_id !== 'string' || typeof msg.lat !== 'number' || fremde.has(msg.vehicle_id)) return;
				const next = new Map(livePositions);
				next.set(msg.vehicle_id, {
					vehicle_id: msg.vehicle_id,
					lat: msg.lat, lon: msg.lon as number,
					speed_kmh: (msg.speed_kmh as number | null) ?? null,
					heading: (msg.heading as number | null) ?? null,
					recorded_at: new Date().toISOString(),
					quelle: msg.quelle === 'tracker' ? 'tracker' : null,
				});
				livePositions = next;
			},
		});
		live.connect();
	}

	function fmtTime(iso: string | null) {
		if (!iso) return '–';
		return new Date(iso).toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });
	}

	// ── Driver actions ──────────────────────────────────────────────────────
	function wsReady(): boolean {
		return live?.canSend() ?? false;
	}

	function sendDriverPosition(lat: number, lon: number, speedKmh?: number, heading?: number) {
		if (!wsReady() || !myVehicleId) return;
		live!.send({ vehicle_id: myVehicleId, lat, lon, speed_kmh: speedKmh, heading });
		// Optimistic local marker so the driver sees themselves immediately.
		const next = new Map(livePositions);
		next.set(myVehicleId, { vehicle_id: myVehicleId, lat, lon, speed_kmh: speedKmh ?? null, heading: heading ?? null, recorded_at: new Date().toISOString() });
		livePositions = next;
	}

	// Sendet der Tracker für mein Fahrzeug, gehört ihm die Position: kein „GPS
	// senden", und ein laufendes Senden endet, sobald er übernimmt. Status und
	// Meldungen bleiben hier. Fällt er aus, ist der Knopf nach fünf Minuten
	// (`VORRANG_MS`) wieder da.
	let trackerHaeltMeine = $derived.by(() => {
		if (!myVehicleId) return false;
		const v = data?.vehicles.find((x) => x.id === myVehicleId);
		const uebersteuert = liveUebersteuert.get(myVehicleId) ?? !!v?.tracker_uebersteuert_at;
		return trackerHaeltPosition(livePositions.get(myVehicleId), uebersteuert, stilleUhr);
	});
	$effect(() => {
		if (!trackerHaeltMeine || !transmitting) return;
		untrack(() => { stopTransmitting(); driverError = TRACKER_HINWEIS; });
	});

	function startTransmitting() {
		if (!myVehicleId) { driverError = 'Bitte zuerst ein Fahrzeug auswählen'; return; }
		if (trackerHaeltMeine) { driverError = TRACKER_HINWEIS; return; }
		driverError = '';
		try { sessionStorage.setItem(SESSION_KEY, myVehicleId); } catch { /* ignore */ }
		requestWakeLock();
		if (!isSecure) { manualMode = true; transmitting = true; return; }
		transmitting = true;
		manualMode = false;
		if (geoWatcher !== null) { navigator.geolocation.clearWatch(geoWatcher); geoWatcher = null; }
		geoWatcher = navigator.geolocation.watchPosition(
			(pos) => {
				if (!transmitting) return;
				driverError = '';
				const { latitude, longitude, speed, heading } = pos.coords;
				sendDriverPosition(latitude, longitude, speed ? speed * 3.6 : undefined, heading ?? undefined);
			},
			(e) => {
				if (e.code === e.PERMISSION_DENIED) { manualMode = true; driverError = ''; }
				else driverError = `GPS-Fehler: ${e.message}`;
			},
			{ enableHighAccuracy: true, maximumAge: 5000 }
		);
	}

	function stopTransmitting() {
		if (geoWatcher !== null) { navigator.geolocation.clearWatch(geoWatcher); geoWatcher = null; }
		transmitting = false;
		manualMode = false;
		releaseWakeLock();
		try { sessionStorage.removeItem(SESSION_KEY); } catch { /* ignore */ }
	}

	function handleMapTap(lat: number, lon: number) {
		if (!transmitting || !manualMode || !myVehicleId) return;
		sendDriverPosition(lat, lon);
	}

	/**
	 * Die eigene Stärke melden. Die Eingabe steckt in `StaerkeForm`, hier steht
	 * nur der Weg: der Fahrer-Link spricht über seinen WebSocket, nicht über die
	 * angemeldete API — er hat keine Sitzung.
	 *
	 * Gibt `false` zurück, wenn nichts hinausging; dann bleibt die Quittung im
	 * Formular aus, statt einen Versand zu bestätigen, den es nicht gab.
	 */
	function sendDriverStaerke(werte: Staerke): boolean {
		if (!myVehicleId) { driverError = 'Bitte zuerst ein Fahrzeug auswählen'; return false; }
		if (!wsReady()) { driverError = 'Keine Verbindung – Stärke nicht gesendet'; return false; }
		driverError = '';
		meldungenGezaehlt++;
		live!.send({ type: 'staerke', vehicle_id: myVehicleId, ...werte });
		// Optimistisch: die eigene Meldung steht sofort in der eigenen Liste.
		const next = new Map(liveStaerken);
		next.set(myVehicleId, werte);
		liveStaerken = next;
		return true;
	}

	function sendDriverStatus(status: string, level: string | null = null, note: string | null = null) {
		if (!wsReady() || !myVehicleId) { driverError = 'Keine Verbindung – Status nicht gesendet'; return; }
		meldungenGezaehlt++;
		live!.send({ type: 'status', vehicle_id: myVehicleId, vehicle_status: status, status_level: level, status_note: note });
		// Optimistic local update.
		const next = new Map(liveStatuses);
		next.set(myVehicleId, status);
		liveStatuses = next;
		pendingStatus = null;
		pendingNote = '';
	}

	function chooseStatus(status: string) {
		if (!myVehicleId) { driverError = 'Bitte zuerst ein Fahrzeug auswählen'; return; }
		if (status === 'technical_halt' || status === 'breakdown') {
			pendingStatus = pendingStatus === status ? null : status;
			pendingNote = '';
			return;
		}
		sendDriverStatus(status);
	}

	function confirmPending(level: string) {
		if (pendingStatus) sendDriverStatus(pendingStatus, level, pendingNote.trim() || null);
	}

	async function requestWakeLock() {
		try {
			if ('wakeLock' in navigator) {
				wakeLock = await navigator.wakeLock.request('screen');
				wakeLock.addEventListener('release', () => { wakeLock = null; });
			}
		} catch { /* non-critical */ }
	}
	function releaseWakeLock() { wakeLock?.release().catch(() => {}); wakeLock = null; }

	function gemerktesFahrzeug(): string | null {
		try { return sessionStorage.getItem(SESSION_KEY); } catch { return null; }
	}

	// Resume a previously picked vehicle after a reload (driver links only).
	function restoreDriverSession() {
		if (!isDriver) return;
		try {
			const saved = sessionStorage.getItem(SESSION_KEY);
			if (saved && (data?.vehicles ?? []).some((v) => v.id === saved)) {
				myVehicleId = saved;
				startTransmitting();
			}
		} catch { /* ignore */ }
	}

	// ── Route-point announcements (Wegpunkte / Leitstellenwechsel) ─────────
	// Same model as the internal tracking view: the convoy occupies the
	// along-route interval [rear, front] of its live vehicles; a point is
	// announced once the front crosses it and done once the rear passed it.
	const REACH_MARGIN_M = 40;

	let routePoints = $derived.by(() => {
		if (!data?.geojson) return [];
		const coords = routeCoords(data.geojson);
		if (coords.length < 2) return [];
		return buildRoutePoints(coords, data.kanalwechsel ?? [], data.waypoints ?? []);
	});

	let progress = $derived.by(() => {
		if (!data?.geojson) return null;
		const coords = routeCoords(data.geojson);
		return computeConvoyProgress(coords, [...livePositions.values()]);
	});

	let maxFrontM = 0;
	let announcedIds = new Set<string>();
	let seededAnnouncements = false;
	let pointEvent = $state<RoutePoint | null>(null);

	$effect(() => {
		const prog = progress;
		const points = routePoints;
		if (!prog || !points.length) return;
		maxFrontM = Math.max(maxFrontM, prog.frontM);
		if (!seededAnnouncements) {
			for (const p of points) if (p.m <= maxFrontM + REACH_MARGIN_M) announcedIds.add(p.id);
			seededAnnouncements = true;
			return;
		}
		for (const p of points) {
			if (announcedIds.has(p.id)) continue;
			if (maxFrontM >= p.m + REACH_MARGIN_M) {
				announcedIds.add(p.id);
				pointEvent = p;
				notifySignal(false);
			}
		}
	});

	let nextPoint = $derived.by(() => {
		const prog = progress;
		if (!prog) return null;
		const p = routePoints.find((pt) => pt.m > prog.frontM + REACH_MARGIN_M);
		return p ? { point: p, aheadM: p.m - prog.frontM } : null;
	});

	// ── Abbiegehinweis (nur Fahrer-Link, nur ab der eigenen Position) ────────
	// Gegen die Verbandsspitze gerechnet hieße „In 300 m rechts" für das
	// Schlusslicht etwas Falsches, und einen Pfeil befolgt man. Ohne gewähltes
	// Fahrzeug mit bekannter Position steht deshalb keiner da — auch nicht für
	// Beobachter. Die Rechnung ist dieselbe wie in der Companion-App.
	let routeLine = $derived(data?.geojson ? routeCoords(data.geojson) : []);

	// ── Restroute: nur zeigen, was noch zu fahren ist ─────────────────────────
	// Ab dem eigenen Fahrzeug, sonst ab dem Schluss des Verbands — nie ab der
	// Spitze, sonst verlöre das Schlusslicht seine Linie. Mit „Nur bis nächsten
	// Wegpunkt" endet sie am nächsten Wegpunkt, damit sich eine Route, die eine
	// Straße doppelt fährt, nicht übereinander malt (`$lib/tracking/restroute`).
	const NUR_NAECHSTER_KEY = 'convoyplan-route-nur-naechster';
	let nurNaechster = $state(false);
	try { nurNaechster = localStorage.getItem(NUR_NAECHSTER_KEY) === '1'; } catch { /* ignore */ }
	function nurNaechsterUmschalten() {
		nurNaechster = !nurNaechster;
		try { localStorage.setItem(NUR_NAECHSTER_KEY, nurNaechster ? '1' : '0'); } catch { /* ignore */ }
	}
	let fortschritt = $state.raw(new Fortschritt());
	let wegpunktMeter = $derived(wegpunktStaende(routeLine, data?.waypoints ?? []));
	let routeEndeM = $derived(laenge(routeLine));
	let eigenerStand = $derived.by(() => {
		const staende = fortschritt.aktualisieren(routeLine, livePositions.values());
		const eigen = isDriver && myVehicleId ? staende.get(myVehicleId) : undefined;
		if (eigen != null) return { vonM: eigen, eigen: true };
		return staende.size ? { vonM: Math.min(...staende.values()), eigen: false } : null;
	});
	let nurNaechsterMoeglich = $derived(!!eigenerStand?.eigen);
	let routeAnzeige = $derived.by(() => {
		const st = eigenerStand;
		if (!st || routeLine.length < 2) return undefined;
		const bis = nurNaechster && st.eigen ? naechsterWegpunktM(wegpunktMeter, st.vonM, routeEndeM) : Infinity;
		return restLinie(routeLine, st.vonM, bis);
	});

	// Den Kachelkorridor der Route vorladen, solange Netz da ist: Im Funkloch liefert
	// ihn der Service Worker aus `osm-tiles`. Ohne das hatte der Fahrer-Link offline nur
	// die Übersicht, die er gerade angezeigt hatte, und beim Hineinzoomen nichts als
	// hochgezogene Übersichtskacheln. Nur mit Fahrerrechten (`driver`): Ein reiner
	// Lese-Link sitzt selten im Fahrzeug, und das Vorladen kostet Mobilfunkvolumen
	// (wie viel, sagt der Server über `/api/tiles/config`).
	$effect(() => {
		if (!isDriver || routeLine.length === 0) return;
		const coords = routeLine;
		untrack(() => prefetchRouteTiles(coords, `track:${slug}`));
	});
	let maneuver = $derived.by(() => {
		const steps = data?.route_steps;
		if (!isDriver || !myVehicleId || !steps?.length || routeLine.length < 2) return null;
		const own = livePositions.get(myVehicleId);
		if (!own) return null;
		const at = { lat: own.lat, lon: own.lon };
		return maneuverFrom(steps, routeLine, at, distanceAlongRoute(routeLine, at));
	});

	let stepList = $derived(
		stepRows(data?.route_steps ?? [], progress && progress.count > 0 ? progress.frontM : null)
	);

	/** Rollt das nächste Manöver beim Öffnen des Reiters ins Bild — einmal, nicht bei jeder Meldung. */
	function scrollIfNext(node: HTMLElement, isNext: boolean) {
		if (isNext) node.scrollIntoView({ block: 'center' });
	}

	let pointEventPassed = $derived(
		pointEvent && progress ? progress.alongM.filter((m) => m >= pointEvent!.m).length : 0
	);
	let pointEventDone = $derived(
		!!pointEvent && !!progress && progress.count > 0 && progress.rearM >= pointEvent.m + REACH_MARGIN_M
	);
	$effect(() => {
		if (pointEvent && pointEventDone) {
			const t = setTimeout(() => (pointEvent = null), 8000);
			return () => clearTimeout(t);
		}
	});

	// Netz zurück oder Seite wieder im Vordergrund: sofort neu verbinden, statt
	// die Backoff-Wartezeit abzusitzen. Genau das sind die Momente nach einem
	// Tunnel oder nach dem Entsperren des Telefons.
	function wakeSocket() { live?.wake(); }
	// Die Bildschirmsperre gibt der Browser beim Verstecken der Seite selbst frei
	// (App-Wechsel, Anruf, kurz entsperrt) und holt sie nicht von allein zurück.
	// Ohne neue Anforderung geht das Display danach aus, und mit ihm die Ortung —
	// stundenlang, wenn das Handy in der Halterung liegt.
	function handleVisible() {
		if (document.visibilityState !== 'visible') return;
		wakeSocket();
		if (transmitting && wakeLock === null) requestWakeLock();
	}

	// Seite zu oder weg: das Fahrzeug sofort freigeben, damit es in der App
	// nicht fünf Minuten lang „belegt" steht. Ein Neuladen belegt es wieder.
	function freigebenBeimVerlassen() { belegung.stop(); }
	// Aus dem Zurück-Cache wiederhergestellt: die Wahl steht noch da, die Belegung
	// nicht mehr.
	function belegenBeimZurueckkehren(e: PageTransitionEvent) {
		if (e.persisted && isDriver) belegung.waehlen(myVehicleId);
	}

	onMount(() => {
		window.addEventListener('online', wakeSocket);
		window.addEventListener('pagehide', freigebenBeimVerlassen);
		window.addEventListener('pageshow', belegenBeimZurueckkehren);
		document.addEventListener('visibilitychange', handleVisible);
		void load();
		stilleTakt = setInterval(() => (stilleUhr = Date.now()), 5_000);
	});
	onDestroy(() => {
		if (geoWatcher !== null) navigator.geolocation.clearWatch(geoWatcher);
		releaseWakeLock();
		belegung.stop();
		if (stilleTakt) clearInterval(stilleTakt);
		if (nachladeTimer) clearTimeout(nachladeTimer);
		if (typeof window !== 'undefined') {
			ueberfahrt.stoppen();
			window.removeEventListener('online', wakeSocket);
			window.removeEventListener('pagehide', freigebenBeimVerlassen);
			window.removeEventListener('pageshow', belegenBeimZurueckkehren);
			document.removeEventListener('visibilitychange', handleVisible);
		}
		live?.close();
	});
</script>

<TrackingPwaHead />

<div class="app">
	<!-- Mobile top bar -->
	<div class="topbar">
		<button class="hamburger" onclick={() => (sidebarOpen = !sidebarOpen)} aria-label="Menü">☰</button>
		<span class="topbar-name">{data?.name ?? gate?.convoy_name ?? 'Tracking'}</span>
		<span class="topbar-live"><LiveIndicator state={wsState} dotOnly /></span>
	</div>

	<!-- Sidebar backdrop (mobile) -->
	{#if sidebarOpen}
		<button class="sidebar-backdrop" onclick={() => (sidebarOpen = false)} aria-label="Menü schließen"></button>
	{/if}

	<!-- Sidebar -->
	<aside class="sidebar" class:open={sidebarOpen}>
		<div class="sidebar-header">
			<div class="logo-wrap">
				<AppLogo width={null} />
				<div class="convoy-name">{data?.name ?? gate?.convoy_name ?? 'Laden…'}</div>
				{#if data?.organization}<div class="org-name">{data.organization}</div>{/if}
			</div>
			{#if data}
				<LiveIndicator state={wsState} />
			{/if}
		</div>

		<!-- Ein widerrufener Link schliesst den Kanal endgültig. Ohne Hinweis
		     stünde nur „Getrennt" da, und die Karte zeigte den letzten Stand
		     weiter, als wäre er aktuell. -->
		{#if data && error}
			<div class="link-error">{error}</div>
		{/if}

		{#if loading}
			<div class="tab-content"><p class="hint">Lade…</p></div>
		{:else if gate}
			<div class="gate">
				<p class="hint">
					{gate.scope === 'driver'
						? 'Fahrer-Anmeldung – dieser Link ist passwortgeschützt.'
						: 'Dieser Tracking-Link ist passwortgeschützt.'}
				</p>
				<form onsubmit={(e) => { e.preventDefault(); submitPassword(); }}>
					<input
						type="password"
						placeholder="Passwort"
						bind:value={pwInput}
						autocomplete="current-password"
						required
					/>
					<button type="submit" class="btn-primary" disabled={pwBusy || !pwInput}>
						{pwBusy ? 'Prüfe…' : 'Öffnen'}
					</button>
				</form>
				{#if error}<p class="error-text">{error}</p>{/if}
			</div>
		{:else if data}
			{#if data.start_time}
				<div class="info-block">
					<span class="info-label">Start</span>
					<span class="info-value">{new Date(data.start_time).toLocaleString('de-DE')}</span>
				</div>
			{/if}

			{#if isDriver}
				<!-- Driver link: pick a vehicle and send position / status without login -->
				<div class="driver-block">
					<div class="info-label">Meine Position (Fahrer)</div>
					{#if driverError}<p class="error-text">{driverError}</p>{/if}
					<select aria-label="Fahrzeug" bind:value={myVehicleId} disabled={transmitting}>
						<option value="">Fahrzeug wählen…</option>
						{#snippet wahl(v: TrackPayload['vehicles'][number])}
							<option value={v.id} disabled={v.id !== myVehicleId && fremdBelegt.has(v.id)}>
								{v.name}{v.callsign ? ` (${v.callsign})` : ''}{belegtZusatz(v.id !== myVehicleId && fremdBelegt.has(v.id), fremdVoll.has(v.id))}
							</option>
						{/snippet}
						{#each auswahl as g}
							{#if g.name}
								<optgroup label={g.name}>{#each g.fahrzeuge as v (v.id)}{@render wahl(v)}{/each}</optgroup>
							{:else}
								{#each g.fahrzeuge as v (v.id)}{@render wahl(v)}{/each}
							{/if}
						{/each}
					</select>
					{#if !transmitting}
						{#if !isSecure}<p class="hint">GPS benötigt HTTPS – Position kann per Karten-Tippen gesetzt werden.</p>{/if}
						<button class="btn-primary" onclick={startTransmitting} disabled={!myVehicleId || trackerHaeltMeine}>
							{isSecure ? '📡 GPS senden' : '📍 Manuell setzen'}
						</button>
						{#if trackerHaeltMeine && driverError !== TRACKER_HINWEIS}
							<p class="hint" data-testid="tracker-haelt-position">{TRACKER_HINWEIS}</p>
						{/if}
					{:else}
						<p class="hint hint-active">{manualMode ? 'Tippe auf die Karte, um deine Position zu setzen' : 'GPS aktiv – Position wird übertragen'}</p>
						<button class="btn-stop" onclick={stopTransmitting}>⏹ Senden stoppen</button>
					{/if}

					{#if myVehicleId && (myStatus === 'technical_halt' || myStatus === 'breakdown')}
						<p class="alarm-quittung" class:offen={!myQuittung} data-testid="alarm-quittung">
							{#if myQuittung}
								✓ Von der Führung quittiert: {myQuittung.von}, {fmtTime(myQuittung.at)}
							{:else}
								Noch nicht von der Führung quittiert.
							{/if}
						</p>
					{/if}
					{#if myVehicleId}
						<div class="status-grid">
							{#each ['planned', 'en_route', 'arrived'] as st}
								<button class="status-btn" class:active={myStatus === st} style="--c:{statusColor(st)}" onclick={() => chooseStatus(st)}>
									<span class="sb-icon">{STATUS_ICONS[st]}</span>{STATUS_LABELS[st]}
								</button>
							{/each}
							<button class="status-btn wide" class:active={myStatus === 'technical_halt'} class:expanded={pendingStatus === 'technical_halt'} style="--c:{statusColor('technical_halt')}" onclick={() => chooseStatus('technical_halt')}>
								<span class="sb-icon">{STATUS_ICONS.technical_halt}</span>Technischen Halt anfordern
							</button>
							{#if pendingStatus === 'technical_halt'}
								<div class="sub-panel">
									<div class="sub-label">Dringlichkeit wählen</div>
									{#each Object.entries(HALT_LEVEL_LABELS) as [val, label]}
										<button class="sub-btn lvl-{val}" onclick={() => confirmPending(val)}>{label}</button>
									{/each}
									<input class="note-input" placeholder="Grund (optional)" bind:value={pendingNote} maxlength="200" />
								</div>
							{/if}
							<button class="status-btn wide" class:active={myStatus === 'breakdown'} class:expanded={pendingStatus === 'breakdown'} style="--c:{statusColor('breakdown')}" onclick={() => chooseStatus('breakdown')}>
								<span class="sb-icon">{STATUS_ICONS.breakdown}</span>Ausfall / Technische Störung
							</button>
							{#if pendingStatus === 'breakdown'}
								<div class="sub-panel">
									<div class="sub-label">Schweregrad wählen</div>
									{#each Object.entries(BREAKDOWN_LEVEL_LABELS) as [val, label]}
										<button class="sub-btn break-{val}" onclick={() => confirmPending(val)}>{label}</button>
									{/each}
									<input class="note-input" placeholder="Beschreibung (optional)" bind:value={pendingNote} maxlength="200" />
								</div>
							{/if}
						</div>

						<!--
							Die Eingabe steht in derselben Komponente wie in der
							Tracking-Ansicht der Führung — eine Meldung sieht an beiden
							Stellen gleich aus, weil sie dieselbe ist.
						-->
						<StaerkeForm onMelden={sendDriverStaerke} testid="staerke-form-fahrer" />
					{/if}

				</div>
			{/if}

			<!-- Weitergabe: der Link, den man ohnehin offen hat, als QR zum
			     Abscannen vom Nachbargerät. Für beide Rollen — was der Code
			     bedeutet, unterscheidet sich, nicht ob es ihn gibt. -->
			<div class="share-block">
				<button class="btn-ghost" onclick={() => (shareOpen = !shareOpen)} aria-expanded={shareOpen}>
					{shareOpen ? '▾' : '▸'} 📱 {isDriver ? 'Link für Mitfahrer (QR)' : 'Link weitergeben (QR)'}
				</button>
				{#if shareOpen}
					{#if isDriver}
						<p class="hint hint-warn">
							Wer diesen Code scannt, kann ebenfalls ein Fahrzeug wählen und Position
							und Status senden. Nur an die eigene Besatzung weitergeben.
						</p>
					{:else}
						<p class="hint">
							Wer diesen Code scannt, sieht denselben Verband live — Positionen, Status
							und Zeitplan. Senden kann er nichts.
						</p>
					{/if}
					{#if hasPassword}
						<p class="hint">Zusätzlich wird das Passwort gebraucht — getrennt mitteilen, nicht neben den Code schreiben.</p>
					{/if}
					<QrShare
						url={trackUrl}
						filename="tracking-{slug}"
						printTitle="{data.name} — Live-Tracking"
						printSubtitle={isDriver
							? 'Fahrer-Link: Fahrzeug wählen, Position und Status senden'
							: 'Nur ansehen: Verband live verfolgen'}
						printNote={hasPassword
							? 'Dieser Zugang ist passwortgeschützt. Das Passwort wird getrennt mitgeteilt — es steht nicht auf diesem Blatt und nicht im QR-Code.'
							: 'Dieser Zugang ist ohne Passwort erreichbar. Blatt entsprechend behandeln.'}
						size={180}
						dark
					/>
				{/if}
			</div>

			<!-- Tabs -->
			<div class="tabs">
				<button class="tab" class:active={activeTab === 'fahrzeuge'} onclick={() => (activeTab = 'fahrzeuge')}>Fahrzeuge</button>
				{#if hasSchedule}
					<button class="tab" class:active={activeTab === 'zeitplan'} onclick={() => (activeTab = 'zeitplan')}>Zeitplan</button>
				{/if}
				{#if hasSteps}
					<button class="tab" class:active={activeTab === 'route'} onclick={() => (activeTab = 'route')}>Route</button>
				{/if}
			</div>

			<div class="tab-content">
				{#if activeTab === 'fahrzeuge'}
					<div class="section" data-testid="alarm-protokoll">
						<h3 class="alarm-titel">Alarme</h3>
						<AlarmEinstellungen />
						{#if gezeigteAlarme.length === 0}
							<p class="alarm-leer">Keine Alarme.</p>
						{/if}
						{#each gezeigteAlarme as a (a.id)}
							<div class="alert-row" class:ack={a.acknowledged} class:breakdown={a.alert_type === 'breakdown'}>
								<div class="alert-main">
									<span class="alert-icon">{STATUS_ICONS[a.alert_type]}</span>
									<div class="alert-text">
										<strong>{a.vehicle_label ?? vehicleNames.get(a.vehicle_id) ?? 'Fahrzeug'}</strong>
										<span class="alert-kind">{artText(a.alert_type)}</span>
										{#if a.note}<span class="alert-note">„{a.note}“</span>{/if}
										<span class="alert-time">{alarmZeit(a.ts)}{#if a.quittiert_von} · Quittiert von {a.quittiert_von}{:else if a.acknowledged} · Quittiert{/if}</span>
									</div>
								</div>
								{#if isDriver && !a.acknowledged}
									<button class="link-btn" onclick={() => alarmQuittieren(a)}>Quittieren</button>
								{/if}
							</div>
						{/each}
					</div>
					<div class="section">
						{#each ueberfahrt.stand.ueberfahrten as u (u.nr)}
							{@const bord = ueberfahrt.stand.fahrzeuge.filter((f) => f.nr === u.nr)}
							<div class="ueberfahrt" data-testid="ueberfahrt-{u.nr}">
								<strong>{ART_ICON[u.art]} {ueberfahrtName(u)}</strong>
								{#if bord.length}
									<span>{bord.length} von {gezeigte.length} an Bord · {#if bord.some((f) => ueberfaellige.includes(f))}überfällig, kein Signal seit der Ankunft {fmtTime(bord[0].an)}{:else}Ankunft etwa {fmtTime(bord[0].an)}{/if}</span>
									{#if bord.some((f) => f.geschaetzt)}
										<span>Position nach Fahrplan geschätzt, solange an Bord kein GPS ankommt.</span>
									{/if}
								{:else if u.ab && u.an}
									<span>Abfahrt {fmtTime(u.ab)} · Ankunft {fmtTime(u.an)}</span>
								{:else}
									<span>Keine Abfahrtszeit bekannt</span>
								{/if}
							</div>
						{/each}
						{#each gezeigte as v}
							<div class="vehicle-row">
								<div class="veh-left">
									<span class="status-dot" style="background:{STATUS_COLORS[statusOf(v)] ?? '#95a5a6'}"></span>
									<span class="vname">{v.name}</span>
									{#if v.callsign}<span class="tag">{v.callsign}</span>{/if}
									{#if v.sonderfunktion}<span class="tag">{v.sonderfunktion}</span>{/if}
									{#if anzeigePositionen.get(v.id)?.geschaetzt}
										<span class="live-badge geschaetzt" title="An Bord: Position nach Fahrplan geschätzt" data-testid="geschaetzt-{v.id}">
											{ART_ICON[anzeigePositionen.get(v.id)!.geschaetzt!]} geschätzt
										</span>
									{:else if livePositions.has(v.id)}<span class="live-badge">LIVE</span>{/if}
								</div>
								<div class="veh-right">
									<StaerkeBadge fahrzeugId={v.id} felder={staerkeVon(v)} />
									<BetriebsstoffBadge fahrzeugId={v.id} lage={betriebsstoffVon(v)} />
									<span class="status-label" style="color:{statusSchrift(statusOf(v))}">
										{STATUS_LABELS[statusOf(v)] ?? statusOf(v)}
									</span>
								</div>
							</div>
						{/each}
						{#if gezeigte.length === 0}
							<p class="hint">Keine Fahrzeuge im Verband</p>
						{/if}
					</div>
				{:else if activeTab === 'route'}
					<div class="section">
						{#if progress && progress.count > 0}
							<p class="hint">Stand ab der Verbandsspitze</p>
						{:else}
							<p class="hint">Noch keine Live-Position — ohne Stand</p>
						{/if}
						<ol class="step-list" data-testid="hinweisliste">
							{#each stepList as row}
								<li
									class="step-row"
									class:passed={row.state === 'passed'}
									class:next={row.state === 'next'}
									aria-current={row.state === 'next' ? 'step' : undefined}
									use:scrollIfNext={row.state === 'next'}
								>
									<span class="step-arrow" aria-hidden="true">{row.arrow}</span>
									<div class="step-body">
										<span class="step-text">{row.text}</span>
										<span class="step-meta">
											{row.km}
											{#if row.state === 'next' && row.aheadM !== null}
												· <strong>Spitze in {formatDistance(row.aheadM)}</strong>
											{:else if row.state === 'passed'}
												· passiert
											{/if}
										</span>
									</div>
								</li>
							{/each}
						</ol>
					</div>
				{:else if activeTab === 'zeitplan'}
					<div class="section">
						<table class="schedule-table">
							<thead><tr><th>Wegpunkt</th><th>Ankunft</th><th>Abfahrt</th></tr></thead>
							<tbody>
								{#each data.waypoints as wp}
									<tr>
										<td>{wp.name}</td>
										<td>{fmtTime(wp.planned_arrival)}</td>
										<td>{fmtTime(wp.planned_departure)}</td>
									</tr>
								{/each}
							</tbody>
						</table>
					</div>
				{/if}
			</div>
		{:else if error}
			<div class="tab-content"><p class="error-text">{error}</p></div>
		{/if}
	</aside>

	<!-- Map -->
	<main class="map-area" class:cursor-crosshair={isDriver && manualMode && transmitting}>
		{#if data}
			<div class="map-controls">
				{#if data.geojson}
					<button class="map-ctrl-btn" onclick={() => mapView?.showRoute()} title="Gesamte Route anzeigen">
						🗺️ Route
					</button>
				{/if}
				{#if nurNaechsterMoeglich}
					<button class="map-ctrl-btn" class:aus={!nurNaechster} aria-pressed={nurNaechster} onclick={nurNaechsterUmschalten} title="Route nur bis zum nächsten Wegpunkt zeigen" data-testid="nur-naechster">
						📍 Nur bis nächsten Wegpunkt
					</button>
				{/if}
				{#if anzeigePositionen.size > 0}
					<button class="map-ctrl-btn" onclick={() => mapView?.showConvoy()} title="Auf alle Fahrzeuge des Konvois zoomen">
						🚐 Konvoi
					</button>
				{/if}
			</div>
			{#if isDriver && manualMode && transmitting}
				<div class="map-hint-bar">Tippe auf die Karte, um deine Position zu senden</div>
			{/if}
			{#if fahrtAufgezeichnet}<FahrtHinweis />{/if}

			<!-- Oben mittig übereinander: erst das eigene Manöver, darunter die
			     Ankündigung des nächsten Streckenpunkts. -->
			<div class="top-stack">
			{#if neueGruppe}
				<div class="gruppen-hinweis" role="status" data-testid="gruppen-hinweis">
					<span>Du fährst jetzt in <strong>„{neueGruppe}“</strong>. Route und Zeitplan gelten für diese Gruppe.</span>
					<button class="pb-btn dim" onclick={() => (neueGruppe = null)} aria-label="Schließen">✕</button>
				</div>
			{/if}
			{#if maneuver}
				<div class="maneuver" class:far={maneuver.far} data-testid="manoever" role="status">
					<span class="mv-arrow" aria-hidden="true">{maneuver.arrow}</span>
					<div class="mv-body">
						<strong class="mv-distance">{maneuver.distance}{maneuver.direct ? ' Luftlinie' : ''}</strong>
						<span class="mv-text">{maneuver.text}</span>
					</div>
				</div>
			{/if}
			{#if bannerAlarm}
				{@const a = bannerAlarm}
				<div class="alarm-banner" class:breakdown={a.alert_type === 'breakdown'} data-testid="alarm-banner" role="alert">
					<span class="pb-icon">{STATUS_ICONS[a.alert_type]}</span>
					<div class="pb-text">
						<strong>{a.vehicle_label ?? vehicleNames.get(a.vehicle_id) ?? 'Fahrzeug'}</strong>
						· {artText(a.alert_type)}
						{#if a.note}<div class="pb-note">„{a.note}“</div>{/if}
					</div>
					{#if isDriver}<button class="pb-btn" onclick={() => alarmQuittieren(a)}>Quittieren</button>{/if}
					<button class="pb-btn dim" onclick={() => (alarmAusgeblendet = new Set([...alarmAusgeblendet, a.id]))} aria-label="Ausblenden">✕</button>
				</div>
			{/if}
			{#if sichtbareStillen.length > 0}
				{@const f = sichtbareStillen[0]}
				<div class="stille-banner" data-testid="{f.art}-banner" role="alert">
					<span class="pb-icon">{f.art === 'faehre' ? '⛴' : '📵'}</span>
					<div class="pb-text">
						{#if f.art === 'faehre'}
							<strong>Überfahrt überfällig: {vehicleNames.get(f.id) ?? 'Fahrzeug'}</strong>
							· kein Signal seit der Ankunft {fmtTime(new Date(f.seit).toISOString())}
						{:else}
							<strong>Funkstille: {vehicleNames.get(f.id) ?? 'Fahrzeug'}</strong>
							· keine Position, zuletzt {Math.round(f.kmh ?? 0)} km/h
						{/if}
						<div class="pb-note">seit {minutenSeit(f.seit)} min{#if sichtbareStillen.length > 1} · {sichtbareStillen.length - 1} weitere{/if}</div>
					</div>
					<button class="pb-btn" onclick={() => mapView?.showVehicle(f.id)}>{f.art === 'faehre' ? 'Zeigen' : 'Letzte Position'}</button>
					<button class="pb-btn dim" onclick={() => (stilleAusgeblendet = new Set([...stilleAusgeblendet, stilleKey(f)]))} aria-label="Ausblenden">✕</button>
				</div>
			{/if}
			<!-- Route-point announcement (Leitstellenwechsel / Wegpunkt erreicht) -->
			{#if pointEvent}
				<div class="point-banner" class:done={pointEventDone}>
					<span class="pb-icon">{pointEvent.kind === 'kanalwechsel' ? '📡' : '📍'}</span>
					<div class="pb-text">
						<strong>{pointEvent.label}</strong>
						{#if pointEvent.detail}<div class="pb-note">{pointEvent.detail}</div>{/if}
						{#if progress && progress.count > 1}
							<div class="pb-note">{pointEventDone ? '✓ Alle Fahrzeuge passiert' : `${pointEventPassed}/${progress.count} Fahrzeuge passiert`}</div>
						{/if}
					</div>
					<button class="pb-btn" onclick={() => (pointEvent = null)} aria-label="Schließen">✕</button>
				</div>
			{:else if nextPoint}
				<!-- Next upcoming route point -->
				<div class="next-point">
					<span class="np-icon">{nextPoint.point.kind === 'kanalwechsel' ? '📡' : '📍'}</span>
					<span class="np-text">In {formatDistance(nextPoint.aheadM)}: {nextPoint.point.label}</span>
				</div>
			{/if}
			</div>
			<MapView
				bind:this={mapView}
				waypoints={data.waypoints as unknown as Waypoint[]}
				routeGeojson={data.geojson}
				{routeAnzeige}
				livePositions={anzeigePositionen}
				vehicleNames={vehicleNames}
				vehicleColors={vehicleColors}
				vehicleInfo={vehicleInfo}
				clickEnabled={isDriver && manualMode && transmitting}
				onMapClick={handleMapTap}
			/>
		{/if}
	</main>
</div>

<style>
	:global(body) { margin: 0; font-family: system-ui, sans-serif; }
	.app { display: flex; height: 100vh; height: 100dvh; overflow: hidden; }

	/* Sidebar */
	.sidebar { width: 320px; min-width: 280px; background: var(--sidebar-bg); color: var(--text-1); display: flex; flex-direction: column; overflow: hidden; }
	.sidebar-header { display: flex; justify-content: space-between; align-items: flex-start; padding: 1rem; border-bottom: 1px solid var(--border); background: var(--sidebar-bg); }
	.logo-wrap { flex: 1; min-width: 0; }
	.convoy-name { font-size: var(--text-xs); color: var(--text-2); margin-top: .25rem; }
	.org-name { font-size: var(--text-xs); color: var(--text-muted); margin-top: .1rem; }

	/* WS indicator */

	/* Info block (start time) */
	.info-block { padding: .75rem 1rem; border-bottom: 1px solid var(--border); display: flex; flex-direction: column; gap: .15rem; flex-shrink: 0; }
	.info-label { font-size: var(--text-xs); text-transform: uppercase; letter-spacing: .06em; color: var(--text-muted); }
	.info-value { font-size: var(--text-sm); color: var(--text-2); }

	/* Gate (password) */
	.gate { padding: .75rem 1rem; }
	.gate form { display: flex; flex-direction: column; gap: .5rem; margin-top: .75rem; }
	.gate input { padding: .55rem .7rem; border-radius: 6px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-1); font-size: var(--text-sm); }
	.error-text { color: var(--hinweis-rot); font-size: var(--text-sm); margin-top: .5rem; }
	.link-error { background: var(--color-primary-hover); color: #fff; padding: .4rem .75rem; font-size: var(--text-xs); flex-shrink: 0; word-break: break-word; }

	.btn-primary { width: 100%; padding: .5rem 1rem; background: var(--color-primary); color: white; border: none; border-radius: 6px; font-weight: 600; cursor: pointer; font-size: var(--text-sm); }
	.btn-primary:disabled { opacity: .5; cursor: not-allowed; }
	.btn-primary:hover:not(:disabled) { background: var(--color-primary-hover); }
	.btn-stop { width: 100%; padding: .5rem 1rem; background: rgba(226,61,40,.3); border: 1px solid var(--color-primary); color: var(--text-1); border-radius: 6px; font-weight: 600; cursor: pointer; font-size: var(--text-sm); }

	/* Driver block (driver-scope share links) */
	.driver-block { padding: .75rem 1rem; border-bottom: 1px solid var(--border); display: flex; flex-direction: column; gap: .5rem; flex-shrink: 0; }
	.driver-block select { width: 100%; padding: .5rem; border-radius: 6px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-1); font-size: var(--text-sm); }
	.driver-block select:disabled { opacity: .6; }
	.hint.hint-active { color: var(--hinweis-gelb); font-style: normal; }
	.status-grid { display: flex; flex-wrap: wrap; gap: .5rem; margin-top: .25rem; }
	.status-btn { flex: 1 1 calc(33% - .5rem); display: flex; flex-direction: column; align-items: center; gap: .25rem; padding: .55rem .4rem; background: var(--surface-2); color: var(--text-1); border: 2px solid var(--border); border-radius: 8px; cursor: pointer; font-size: var(--text-xs); font-weight: 600; text-align: center; }
	.status-btn.wide { flex-basis: 100%; flex-direction: row; justify-content: center; font-size: var(--text-sm); }
	.status-btn .sb-icon { color: var(--c); font-size: 1.05rem; }
	.status-btn:hover { border-color: var(--c); }
	.status-btn.active { border-color: var(--c); box-shadow: inset 0 0 0 1px var(--c); }
	.sub-panel { flex-basis: 100%; display: flex; flex-direction: column; gap: .4rem; padding: .6rem; background: var(--surface-2); border: 1px solid var(--border); border-radius: 8px; }
	.sub-label { font-size: var(--text-xs); color: var(--text-muted); }
	.sub-btn { padding: .5rem; border: none; border-radius: 6px; cursor: pointer; font-weight: 600; font-size: var(--text-sm); color: #1a1a1a; }
	.sub-btn.lvl-standard { background: #f7dc6f; }
	.sub-btn.lvl-dringend { background: #f1c40f; }
	.sub-btn.lvl-sehr_dringend { background: #e67e22; color: #fff; }
	.sub-btn.break-limited { background: #e67e22; color: #fff; }
	.sub-btn.break-total { background: #E23D28; color: #fff; }
	.note-input { padding: .45rem .5rem; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-2); color: var(--text-1); font-size: var(--text-sm); }
	.map-hint-bar { position: absolute; top: 1rem; left: 50%; transform: translateX(-50%); z-index: 10; background: rgba(15,27,36,.9); color: white; padding: .5rem 1.2rem; border-radius: 20px; font-size: var(--text-sm); pointer-events: none; white-space: nowrap; }

	.hint { font-size: var(--text-xs); color: var(--text-muted); font-style: italic; margin: 0; line-height: 1.4; }
	.hint.hint-warn { color: var(--hinweis-gelb); font-style: normal; }

	/* Weitergabe des Links (beide Rollen) */
	.share-block {
		display: flex; flex-direction: column; gap: .5rem; flex-shrink: 0;
		padding: .75rem 1rem; border-bottom: 1px solid var(--border);
	}
	.btn-ghost {
		align-self: flex-start; padding: .35rem .6rem; background: none;
		border: 1px solid var(--border); border-radius: 6px; color: var(--text-1);
		font-size: var(--text-xs); font-weight: 600; cursor: pointer; font-family: inherit;
	}
	.btn-ghost:hover { border-color: var(--color-primary); }

	/* Tabs */
	.tabs { display: flex; overflow-x: auto; scrollbar-width: none; border-bottom: 1px solid var(--border); padding: .25rem .5rem; gap: .25rem; flex-shrink: 0; }
	.tabs::-webkit-scrollbar { display: none; }
	.tab { flex: 0 0 auto; padding: .5rem .75rem; background: none; border: none; color: var(--text-2); font-size: var(--text-sm); cursor: pointer; white-space: nowrap; border-radius: 4px; }
	.tab.active { color: var(--text-1); background: var(--surface-2); font-weight: 600; }

	/* Tab content */
	.tab-content { flex: 1; overflow-y: auto; padding: .75rem 1rem; }
	.section { margin-bottom: .75rem; }

	/* Vehicle rows */
	/*
	   Die Zeile darf umbrechen. Am Telefon ist die Leiste `min(400px, 90vw)`
	   breit; Name, Funkrufname, Sonderfunktion, „LIVE", Stärke und Status
	   passen dort nicht nebeneinander. Ohne Umbruch schrumpfte allein
	   `.vname` — alles dahinter steht auf `flex-shrink: 0`, lief über und
	   legte sich über die rechte Hälfte (das „LIVE"-Abzeichen mitten in der
	   Stärke). `flex: 1 1 auto` statt `flex: 1` lässt der linken Seite ihre
	   Inhaltsbreite, damit die rechte **als Ganzes** in die zweite Zeile
	   rutscht statt einzelne Abzeichen abzuschneiden; `margin-left: auto`
	   hält sie dort rechtsbündig. Geprüft in
	   `e2e/fahrzeugzeile-passt-in-die-leiste.spec.ts`. */
	.vehicle-row { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; padding: .35rem 0; border-bottom: 1px solid var(--border); gap: .15rem .4rem; }
	.veh-right { display: flex; align-items: center; gap: .45rem; flex-shrink: 0; margin-left: auto; }
	.veh-left { display: flex; flex-wrap: wrap; align-items: center; gap: .15rem .3rem; flex: 1 1 auto; min-width: 0; }
	.status-dot { width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }
	.vname { font-size: var(--text-sm); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
	.tag { display: inline-block; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding: .05rem .3rem; background: var(--surface-2); border-radius: 3px; font-size: var(--text-xs); flex-shrink: 0; color: var(--text-2); }
	.live-badge { background: #1b7a43; color: white; border-radius: 3px; padding: .05rem .3rem; font-size: var(--text-xs); font-weight: 700; flex-shrink: 0; animation: live 1.5s infinite; }
	.live-badge.geschaetzt { background: none; border: 1px dashed currentColor; color: var(--hinweis-blau); animation: none; }
	.ueberfahrt { display: flex; flex-direction: column; gap: .15rem; padding: .4rem 0; border-bottom: 1px solid var(--border); font-size: .8rem; color: var(--text-1); }
	.status-label { font-size: var(--text-xs); font-weight: 600; white-space: nowrap; flex-shrink: 0; }

	/* Schedule table */
	/* Hinweisliste (Reiter „Route") */
	.step-list { list-style: none; margin: 0; padding: 0; }
	.step-row { display: flex; align-items: flex-start; gap: .6rem; padding: .5rem .25rem; border-bottom: 1px solid var(--border); font-size: var(--text-sm); }
	.step-row.passed .step-arrow { opacity: .55; }
	.step-row.passed .step-text { color: var(--text-muted); }
	.step-row.next { background: var(--surface-2); border-left: 3px solid var(--color-primary); padding-left: .4rem; }
	.step-arrow { font-size: 1.2rem; line-height: 1.2; min-width: 1.4rem; text-align: center; flex-shrink: 0; }
	.step-body { display: flex; flex-direction: column; min-width: 0; }
	.step-text { color: var(--text-1); overflow-wrap: anywhere; }
	.step-meta { color: var(--text-muted); font-size: var(--text-xs); }

	.schedule-table { width: 100%; border-collapse: collapse; font-size: var(--text-sm); }
	.schedule-table th, .schedule-table td { padding: .5rem; text-align: left; border-bottom: 1px solid var(--border); }
	.schedule-table th { color: var(--text-muted); font-size: var(--text-xs); text-transform: uppercase; letter-spacing: .04em; }

	/* Map */
	.map-area { flex: 1; position: relative; }
	.map-area.cursor-crosshair :global(.maplibregl-canvas) { cursor: crosshair; }

	/* Oben mittig: Manöver, darunter Banner bzw. nächster Streckenpunkt */
	.top-stack { position: absolute; top: .75rem; left: 50%; transform: translateX(-50%); z-index: 18; display: flex; flex-direction: column; align-items: center; gap: .4rem; width: max-content; max-width: min(640px, calc(100% - 1.5rem)); pointer-events: none; }
	.top-stack > * { pointer-events: auto; max-width: 100%; box-sizing: border-box; }

	/* Nächstes Manöver (Fahrer-Link) */
	.maneuver { display: flex; align-items: center; gap: .7rem; padding: .5rem .9rem; border-radius: 12px; background: var(--color-primary); color: #fff; box-shadow: 0 4px 16px rgba(0,0,0,.4); }
	.maneuver.far { background: rgba(15,27,36,.92); }
	.mv-arrow { font-size: 2rem; line-height: 1; font-weight: 700; flex-shrink: 0; min-width: 2rem; text-align: center; }
	.mv-body { display: flex; flex-direction: column; min-width: 0; line-height: 1.25; }
	.mv-distance { font-size: var(--text-base, 1rem); }
	.mv-text { font-size: var(--text-sm); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

	/* Route-point announcement banner (Leitstellenwechsel / Wegpunkt) */
	.gruppen-hinweis { display: flex; align-items: center; gap: .6rem; max-width: min(640px, calc(100% - 1.5rem)); box-sizing: border-box; padding: .6rem .8rem; border-radius: 12px; background: #1d4ed8; color: #fff; font-size: var(--text-sm); box-shadow: 0 4px 16px rgba(0,0,0,.4); }
	.point-banner { display: flex; align-items: center; gap: .6rem; max-width: min(640px, calc(100% - 1.5rem)); padding: .6rem .8rem; border-radius: 12px; background: #3498db; color: #fff; box-shadow: 0 4px 16px rgba(0,0,0,.4); animation: banner-in .25s ease; }
	.point-banner.done { background: var(--gruen-flaeche); }
	/* Funkstille: dieselbe Farbe wie in der Konvoi-Ansicht */
	.stille-banner { display: flex; align-items: center; gap: .6rem; max-width: min(640px, calc(100% - 1.5rem)); padding: .6rem .8rem; border-radius: 12px; background: #8e44ad; color: #fff; box-shadow: 0 4px 16px rgba(0,0,0,.4); animation: banner-in .25s ease; }
	.stille-banner .pb-btn { background: rgba(255,255,255,.25); }
	/* Alarm: dieselben Farben wie in der Tracking-Ansicht */
	.alarm-banner { display: flex; align-items: center; gap: .6rem; max-width: min(640px, calc(100% - 1.5rem)); padding: .6rem .8rem; border-radius: 12px; background: #f1c40f; color: #1a1a1a; box-shadow: 0 4px 16px rgba(0,0,0,.4); animation: banner-in .25s ease; }
	.alarm-banner.breakdown { background: #E23D28; color: #fff; }
	.alarm-banner .pb-btn { background: rgba(0,0,0,.15); color: inherit; }
	.alarm-banner.breakdown .pb-btn { background: rgba(255,255,255,.25); }
	.alarm-banner .pb-btn.dim { background: transparent; }
	.alarm-titel { margin: 0 0 .4rem; font-size: var(--text-sm); color: var(--text-2); }
	.alarm-leer { margin: .2rem 0; color: var(--text-muted); font-size: var(--text-xs); }
	.alert-row { display: flex; align-items: flex-start; justify-content: space-between; gap: .5rem; padding: .5rem; border-radius: 8px; border-left: 4px solid #f1c40f; background: var(--surface-2); margin-bottom: .4rem; }
	.alert-row.breakdown { border-left-color: #E23D28; }
	/* Quittiert: tritt zurück, bleibt aber lesbar. */
	.alert-row.ack { border-left-color: var(--border); background: none; }
	.alert-row.ack .alert-icon { opacity: .55; }
	.alert-row.ack .alert-text { color: var(--text-muted); }
	.alert-main { display: flex; gap: .5rem; min-width: 0; }
	.alert-icon { font-size: 1.1rem; }
	.alert-text { display: flex; flex-direction: column; gap: .1rem; min-width: 0; font-size: var(--text-sm); }
	.alert-kind { color: var(--text-2); font-size: var(--text-xs); }
	.alert-note { font-style: italic; color: var(--text-2); font-size: var(--text-xs); }
	.alert-time { color: var(--text-muted); font-size: var(--text-xs); }
	.alert-row .link-btn { flex-shrink: 0; background: none; border: none; color: var(--marke-schrift); cursor: pointer; font-size: var(--text-xs); padding: .2rem; }
	.stille-banner .pb-btn.dim { background: transparent; }
	.pb-icon { font-size: 1.3rem; flex-shrink: 0; }
	.pb-text { font-size: var(--text-sm); min-width: 0; line-height: 1.3; }
	.pb-note { font-size: var(--text-xs); opacity: .95; }
	.pb-btn { background: rgba(0,0,0,.15); color: inherit; border: none; border-radius: 6px; padding: .35rem .6rem; font-weight: 600; cursor: pointer; font-size: var(--text-sm); flex-shrink: 0; }
	@keyframes banner-in { from { opacity: 0; transform: translateY(-8px); } to { opacity: 1; transform: translateY(0); } }

	/* Next-upcoming-point pill */
	.next-point { display: flex; align-items: center; gap: .45rem; max-width: min(560px, calc(100% - 1.5rem)); padding: .4rem .8rem; border-radius: 18px; background: rgba(15,27,36,.88); color: #fff; font-size: var(--text-sm); box-shadow: 0 2px 10px rgba(0,0,0,.35); pointer-events: none; }
	.np-icon { flex-shrink: 0; }
	.np-text { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

	/* Map control buttons (Route) */
	.map-controls { position: absolute; right: .75rem; bottom: calc(.75rem + env(safe-area-inset-bottom, 0px)); z-index: 10; display: flex; flex-direction: column; align-items: flex-end; gap: .5rem; max-width: calc(100% - 1.5rem); }
	.map-ctrl-btn { display: flex; align-items: center; gap: .4rem; background: var(--color-primary); color: white; border: none; padding: .55rem .9rem; border-radius: 22px; font-size: var(--text-sm); font-weight: 600; cursor: pointer; box-shadow: 0 2px 8px rgba(0,0,0,.35); white-space: nowrap; }
	.map-ctrl-btn:hover { background: var(--color-primary-hover); }
	.map-ctrl-btn.aus { background: rgba(15,27,36,.88); }

	/* Mobile topbar */
	.topbar { display: none; }
	.sidebar-backdrop { display: none; }

	/* Nur die Fläche pulsiert, die Schrift bleibt durchgehend lesbar. */
	@keyframes live { 50% { background: #14532d; } }
	@keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: .4; } }

	@media (max-width: 700px) {
		.topbar { display: flex; align-items: center; gap: .75rem; padding: .75rem 1rem; background: var(--sidebar-bg); color: var(--text-1); border-bottom: 1px solid var(--border); position: fixed; top: 0; left: 0; right: 0; z-index: 50; height: 48px; box-sizing: border-box; }
		.hamburger { background: none; border: none; color: var(--text-1); font-size: 1.3rem; cursor: pointer; padding: 0; }
		.topbar-name { flex: 1; font-size: var(--text-sm); font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
		.topbar .topbar-live { margin-left: auto; display: flex; align-items: center; }

		.app { flex-direction: column; padding-top: 48px; }
		/* Breite der Schublade: `min(400px, 90vw)`. 320 px waren an einem
		   heutigen Telefon zu wenig — eine Fahrzeugzeile trägt Name,
		   Funkrufname, Sonderfunktion, „LIVE", Stärke und Status, und die
		   Leiste ist die Arbeitsfläche, nicht die Karte dahinter. Der
		   sichtbare Rest bleibt breit genug, um die Schublade durch Tippen
		   auf den Hintergrund wieder zu schließen. */
		.sidebar { position: fixed; top: 48px; left: 0; bottom: 0; z-index: 40; transform: translateX(-100%); transition: transform .25s ease; width: min(400px, 90vw); overflow-y: hidden; }
		.sidebar.open { transform: translateX(0); box-shadow: 4px 0 24px rgba(0,0,0,.5); }
		.sidebar-backdrop { display: block; position: fixed; inset: 0; top: 48px; background: rgba(0,0,0,.4); z-index: 39; border: none; cursor: pointer; }
		.map-area { flex: 1; }
		/* Rechts bleibt Platz für die Zoomknöpfe der Karte — sonst läge das
		   Manöver genau über „−". */
		.top-stack { top: calc(48px + .5rem); left: .75rem; right: 3.5rem; transform: none; width: auto; max-width: none; align-items: flex-start; }

		/* Kopf der Schublade: Das Logo in voller Breite stand über allem, was
		   die Besatzung braucht (eigenes Fahrzeug, Status, Stärke). */
		.sidebar-header { padding: .5rem .75rem; }
		.logo-wrap :global(img) { max-width: 150px; }
		/* Über der OSM-Nennung, die am Telefon zweizeilig ist — vorher lag
		   „Konvoi" darauf. Nur zwei Knöpfe, deshalb kein „⋯" wie im Tracking. */
		.map-controls { bottom: calc(4rem + env(safe-area-inset-bottom, 0px)); }
	}
	/* Quittung der Führung für den eigenen Alarm */
	.alarm-quittung { margin: .4rem 0; font-size: .85rem; color: var(--hinweis-gruen); }
	.alarm-quittung.offen { color: var(--hinweis-gelb); }
</style>
