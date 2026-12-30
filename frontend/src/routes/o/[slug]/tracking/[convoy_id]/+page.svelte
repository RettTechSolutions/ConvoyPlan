<script lang="ts">
	import { onMount, onDestroy, tick, untrack } from 'svelte';
	import { page } from '$app/state';
	import { goto } from '$app/navigation';
	import MapView, { type KartenKontext } from '$lib/components/MapView.svelte';
	import { kontextmenue, oeffnen as menueOeffnen, kopieren, ortEintraege, koordinatenText, TRENNER, type Eintraege } from '$lib/kontextmenue/menue';
	import AppLogo from '$lib/components/AppLogo.svelte';
	import LiveIndicator from '$lib/components/LiveIndicator.svelte';
	import { convoysApi, fahrtApi, trackingApi, type Convoy, type FahrtAntwort, type FahrtPunkt, type VehiclePosition, type RouteResult, type TrackerAmFahrzeug, type UeberfahrtAntwort } from '$lib/api';
	import { ApiError } from '$lib/api/client';
	import {
		livePositions, vehicleStatuses, trackingAlerts, connectTracking, disconnectTracking,
		sendPosition, trackingActive, trackingConnection, gpsRevoked, acknowledgeAlert, dismissAlert,
		alarmQuittungen,
		acknowledgeAllAlerts, beiNeuemAlarm, alarmeVorbelegen, vehicleStaerken, vehicleBetriebsstoff, fremdBelegt, fremdVoll, belegungAbgelehnt,
		positionAbgelehnt, trackerUebersteuert, fahrtAufzeichnung,
		fahrzeugWaehlen, beiGruppen, kanalFolgt, meldungsStand, meldungZaehlen, type VehicleStatusInfo,
	} from '$lib/stores/tracking';
	import FahrtHinweis from '$lib/fahrt/FahrtHinweis.svelte';
	import { planFeatureCollection, zuFeatureCollection } from '$lib/fahrt/ebene';
	import { BELEGT_HINWEIS, belegtZusatz } from '$lib/tracking/belegung';
	import { TRACKER_HINWEIS, trackerHaeltPosition } from '$lib/tracking/positionsquelle';
	import BetriebsstoffBadge from '$lib/components/BetriebsstoffBadge.svelte';
	import BetriebsstoffForm from '$lib/components/BetriebsstoffForm.svelte';
	import StaerkeBadge from '$lib/components/StaerkeBadge.svelte';
	import TrackerZustand from '$lib/components/TrackerZustand.svelte';
	import AbmarschHinweis from '$lib/components/AbmarschHinweis.svelte';
	import TeilungHinweis from '$lib/components/TeilungHinweis.svelte';
	import { hatTeilung } from '$lib/konvoi/teilungen';
	import KonvoiStatusSchalter from '$lib/components/KonvoiStatusSchalter.svelte';
	import { betriebsstoffAus, mitStammdaten, type Betriebsstoff, type BetriebsstoffFelder } from '$lib/tracking/betriebsstoff';
	import StaerkeForm from '$lib/components/StaerkeForm.svelte';
	import { orgStore } from '$lib/stores/org';
	import { familie, istGruppe } from '$lib/konvoi/gruppen';
	import {
		formatStaerke, istAus, sollAus, verbandsStaerke, type Staerke, type StaerkeFelder,
	} from '$lib/tracking/staerke';
	import { fahrzeugBlase } from '$lib/tracking/fahrzeugblase';
	import { naechsterHalt, routenHalte } from '$lib/tracking/naechsterhalt';
	import {
		abrisse, abrissSeit, streckenstaende, vordermann, type Vordermann,
	} from '$lib/tracking/vordermann';
	import { funkstille, zuletztGehoert, type Gehoert } from '$lib/tracking/funkstille';
	import {
		STATUS_LABELS, STATUS_COLORS, STATUS_ICONS, HALT_LEVEL_LABELS, BREAKDOWN_LEVEL_LABELS,
		statusColor, statusSchrift, statusLabel, levelLabel, type HaltLevel, type BreakdownLevel,
	} from '$lib/tracking/status';
	import { routeCoords, haversine } from '$lib/tracking/eta';
	import { Prognose, type PrognosePunkt } from '$lib/tracking/prognose';
	import { ART_ICON, mitSchaetzung, staendeAnBord, ueberfahrtName } from '$lib/tracking/ueberfahrt';
	import AnBordForm from '$lib/components/AnBordForm.svelte';
	import UeberfahrtForm from '$lib/components/UeberfahrtForm.svelte';
	import VerbindungsprotokollDialog from '$lib/components/VerbindungsprotokollDialog.svelte';
	import { prefetchRouteTiles } from '$lib/tracking/tileCache';
	import { Fortschritt, restLinie } from '$lib/tracking/restroute';
	import { vermerkeJeWegpunkt } from '$lib/route/halte';
	import { buildRoutePoints, computeConvoyProgress, formatDistance, type RoutePoint } from '$lib/tracking/progress';
	import { notifySignal, alarmSignal, alarmBenachrichtigen, alarmEinstellung } from '$lib/tracking/notify';
	import { artText, signalFuer } from '$lib/tracking/alarme';
	import AlarmEinstellungen from '$lib/components/AlarmEinstellungen.svelte';
	import { reiterMerken } from '$lib/reiter-merken.svelte';

	// Der gezeigte Konvoi. Wechselt innerhalb der Seite (Umschalter, Umzug des eigenen
	// Fahrzeugs in eine Gruppe): Ein Neuaufbau beendete GPS und Belegung.
	let convoyId = $state(page.params.convoy_id!);

	// Radius (m) around the destination within which a vehicle auto-switches to "Angekommen".
	const ARRIVAL_RADIUS_M = 150;

	let convoy = $state<Convoy | null>(null);
	let route = $state<RouteResult | null>(null);
	let routeGeojson = $derived(route?.geojson ?? null);
	// Halte der Empfehlung, die in einem Wegpunkt aufgehen — für die Blase auf der Karte.
	const haltVermerke = $derived(vermerkeJeWegpunkt(route?.fuel_analysis));
	// Nur der Rest der Route, ab dem Schluss des Verbands: Die Führung sieht die
	// Strecke, auf der noch eigene Fahrzeuge unterwegs sind (`$lib/tracking/restroute`).
	// Abschaltbar im Kontextmenü der Karte, gemerkt im Browser.
	const GEFAHRENE_KEY = 'convoyplan-gefahrene-strecke-ausblenden';
	let gefahreneAusblenden = $state(true);
	try { gefahreneAusblenden = localStorage.getItem(GEFAHRENE_KEY) !== '0'; } catch { /* ignore */ }
	function gefahreneUmschalten() {
		gefahreneAusblenden = !gefahreneAusblenden;
		try { localStorage.setItem(GEFAHRENE_KEY, gefahreneAusblenden ? '1' : '0'); } catch { /* ignore */ }
	}
	let fortschritt = $state.raw(new Fortschritt());
	let routeAnzeige = $derived.by(() => {
		const coords = routeCoords(routeGeojson);
		const staende = fortschritt.aktualisieren(coords, $livePositions.values());
		if (!gefahreneAusblenden || !staende.size || coords.length < 2) return undefined;
		return restLinie(coords, Math.min(...staende.values()));
	});
	let myVehicleId = $state('');
	let transmitting = $state(false);
	let manualMode = $state(false);
	let activeTab = $state<'fahrzeuge' | 'status' | 'zeitplan'>('fahrzeuge');
	reiterMerken(['fahrzeuge', 'status', 'zeitplan'], () => activeTab, (r) => (activeTab = r));
	let sidebarOpen = $state(false);
	// Desktop/tablet: collapse the sidebar to a thin rail to free the map (landscape).
	let sidebarCollapsed = $state(false);
	let geoWatcher: number | null = null;
	// [lat, lon] — wird von onMapMove gesetzt.
	let mapCenter = $state<[number, number]>([50.7, 11.5]);
	let error = $state('');
	// Läuft der Erstabruf noch? Trennt „lädt gerade" von „ist fehlgeschlagen" —
	// beides stand vorher als „Laden…" da, auch dauerhaft.
	let loading = $state(true);
	let mapView = $state<ReturnType<typeof MapView>>();
	// When true, the map stays locked/centered on my vehicle as it moves.
	let followMyVehicle = $state(false);
	// Heading-up: rotate the map into the driving direction while following.
	let headingUp = $state(false);

	// Telefon hochkant: Die Kartenknöpfe stehen hinter einem „⋯"-Knopf, damit
	// sie die Karte nicht zudecken. Nach einer Wahl oder einem Tipp daneben
	// klappen sie wieder zu. Quer und am Schreibtisch hat der Zustand keine
	// Wirkung — dort sind die Knöpfe immer zu sehen (CSS).
	let kartenKnoepfeOffen = $state(false);

	function kartenKnoepfeSchliessen(node: HTMLElement) {
		const nachWahl = (e: Event) => {
			if ((e.target as Element | null)?.closest('.map-ctrl-btn')) kartenKnoepfeOffen = false;
		};
		const daneben = (e: Event) => {
			if (!node.contains(e.target as Node)) kartenKnoepfeOffen = false;
		};
		node.addEventListener('click', nachWahl);
		document.addEventListener('pointerdown', daneben);
		return {
			destroy() {
				node.removeEventListener('click', nachWahl);
				document.removeEventListener('pointerdown', daneben);
			},
		};
	}
	// In-flight sub-status picker ('technical_halt' | 'breakdown' | null).
	let pendingStatus = $state<'technical_halt' | 'breakdown' | null>(null);
	let pendingNote = $state('');
	// Guards a one-shot auto-arrival so we don't spam the status endpoint.
	let autoArrived = false;
	// Screen Wake Lock so the display stays on while tracking is open.
	let wakeLock: WakeLockSentinel | null = null;

	// --- Connectivity / offline handling -----------------------------------
	// Coarse browser signal (navigator.onLine).
	let netOnline = $state(true);
	// Becomes true once the live WebSocket has connected at least once, so we
	// don't flag the brief initial connect as "offline".
	let everConnected = $state(false);
	$effect(() => { if ($trackingActive) everConnected = true; });
	// True while actively tracking but the server is currently unreachable —
	// either no network at all, or the live WebSocket dropped (poor signal).
	// The GPS marker keeps moving on the cached map; positions are simply not
	// transmitted until we are back online.
	let offline = $derived(transmitting && (!netOnline || (everConnected && !$trackingActive)));
	// Transient "back online" confirmation toast.
	let backOnline = $state(false);
	let backOnlineTimer: ReturnType<typeof setTimeout> | null = null;

	function handleNet() {
		netOnline = navigator.onLine;
		if (netOnline) void trackerLaden();
	}

	// Fullscreen: let the map use the entire screen on mobile browsers that
	// support the Fullscreen API (Android/desktop/iPad). On iOS Safari the API
	// is unavailable — there the standalone "Zum Home-Bildschirm" PWA gives the
	// same full-screen experience, so the button is simply hidden.
	const fullscreenSupported = typeof document !== 'undefined' && !!document.fullscreenEnabled;
	let isFullscreen = $state(false);
	function handleFullscreenChange() { isFullscreen = !!document.fullscreenElement; }
	function toggleFullscreen() {
		if (!document.fullscreenElement) document.documentElement.requestFullscreen?.().catch(() => {});
		else document.exitFullscreen?.().catch(() => {});
	}

	// Announce the offline → online transition (vibration + in-app toast, plus a
	// system notification when already granted) so the driver knows transmission
	// resumed without staring at the screen.
	let wasOffline = false;
	$effect(() => {
		const off = offline;
		if (wasOffline && !off) announceBackOnline();
		wasOffline = off;
	});

	function announceBackOnline() {
		backOnline = true;
		try { navigator.vibrate?.(120); } catch { /* unsupported */ }
		try {
			if ('Notification' in window && Notification.permission === 'granted') {
				new Notification('Wieder online', { body: 'Deine Position wird wieder übertragen.' });
			}
		} catch { /* ignore */ }
		if (backOnlineTimer) clearTimeout(backOnlineTimer);
		backOnlineTimer = setTimeout(() => (backOnline = false), 4000);
	}

	// Mirror my own position into the live map locally so the marker keeps moving
	// on the (cached) map even while offline — independent of the server echo
	// that normally delivers positions back over the WebSocket.
	function recordMyPosition(lat: number, lon: number, speedKmh?: number, heading?: number) {
		if (!myVehicleId) return;
		const mine: VehiclePosition = {
			vehicle_id: myVehicleId, lat, lon,
			speed_kmh: speedKmh ?? null, heading: heading ?? null,
			recorded_at: new Date().toISOString(),
		};
		livePositions.update((m) => { m.set(myVehicleId, mine); return new Map(m); });
	}

	// Persist the active assignment per convoy so a page reload resumes it.
	const SESSION_KEY = $derived(`cp-tracking-session-${convoyId}`);
	// Capture the saved session synchronously at init, before the persistence
	// effect (which clears it while not transmitting) can run.
	const savedSessionRaw = typeof localStorage !== 'undefined' ? localStorage.getItem(`cp-tracking-session-${page.params.convoy_id}`) : null;

	const isSecure = typeof window !== 'undefined' && window.isSecureContext;

	// vehicle id → label for live markers on the map
	let vehicleNames = $derived(
		new Map((convoy?.convoy_vehicles ?? []).map((cv) => [cv.vehicle.id, cv.vehicle.callsign || cv.vehicle.name]))
	);

	// Effective status (live WebSocket value falls back to the stored convoy value).
	/** Stärkefelder eines Fahrzeugs, mit der neuesten Live-Meldung obenauf. */
	function staerkeVon(cv: StaerkeFelder & { vehicle: { id: string } }): StaerkeFelder {
		const live = $vehicleStaerken.get(cv.vehicle.id);
		if (!live) return cv;
		return {
			...cv,
			staerke_ist_fuehrer: live.fuehrer,
			staerke_ist_unterfuehrer: live.unterfuehrer,
			staerke_ist_mannschaften: live.mannschaften,
		};
	}

	/** Betriebsstofflage eines Fahrzeugs — die Live-Meldung vor dem geladenen Stand. */
	function betriebsstoffVon(
		cv: BetriebsstoffFelder & { vehicle: BetriebsstoffFelder & { id: string } },
	): Betriebsstoff | null {
		return mitStammdaten($vehicleBetriebsstoff.get(cv.vehicle.id) ?? betriebsstoffAus(cv), cv.vehicle);
	}

	/** Gesamtstärke des Verbands — Summe der Meldungen, dazu die Zahl der offenen. */
	const gesamtStaerke = $derived(
		verbandsStaerke((convoy?.convoy_vehicles ?? []).map((cv) => staerkeVon(cv)))
	);

	// Welche Fahrzeugzeile ihr Eingabefeld offen hat — höchstens eine.
	let staerkeOffenFuer = $state<string | null>(null);

	/**
	 * Darf hier gemeldet werden? `PATCH …/staerke` verlangt die Rolle `fahrer`;
	 * ein Beobachter bekäme 403 und soll den Knopf nicht erst gezeigt bekommen.
	 * Das hier ist Anzeige, nicht Schutz — der steht hinten (`guards.py`).
	 */
	// Wie `PUT /api/convoys/{id}`: ab Planer.
	function konvoiStandSetzen(c: Convoy) {
		if (convoy) convoy = { ...convoy, status: c.status, start_time: c.start_time, auto_aktivieren: c.auto_aktivieren };
	}
	const darfKonvoiStatus = $derived(['planer', 'admin'].includes($orgStore?.user_role ?? ''));
	/** Verbindungsprotokoll offen, mit dem Fahrzeug, für das es aufging. */
	let verbindungOffen = $state<{ vehicleId: string | null } | null>(null);

	// ── Fahrtaufzeichnung ────────────────────────────────────────────
	// Der Hinweis gilt für alle (auch Beobachter), die Ebene nur für Planer
	// und Admin — wie `GET …/fahrt` (`require="write"`). Aus heißt: nichts
	// geladen. An wächst die Linie mit den Live-Positionen, ohne neuen Abruf.
	const fahrtAn = $derived($fahrtAufzeichnung ?? convoy?.fahrt_aufzeichnen ?? false);
	const darfFahrt = $derived(darfKonvoiStatus);
	let zeigeFahrt = $state(false);
	let fahrt = $state<FahrtAntwort | null>(null);
	let fahrtLive = $state<Map<string, FahrtPunkt[]>>(new Map());
	// Stand der Positionen beim Einschalten: was schon da war, gehört nicht zur neuen Linie.
	let fahrtBasis = new Map<string, string | undefined>();
	// Der Knopf steht, wenn aufgezeichnet wird oder Punkte vorliegen (`fahrt_vorhanden`
	// beim Laden). War die Aufzeichnung in dieser Ansicht an, bleibt er auch nach dem
	// Ausschalten — inzwischen können Punkte entstanden sein, die das Laden nicht kannte.
	let fahrtWarAn = $state(false);
	$effect(() => { if (fahrtAn) fahrtWarAn = true; });
	const fahrtKnopf = $derived(
		darfFahrt && (fahrtAn || fahrtWarAn || zeigeFahrt || !!convoy?.fahrt_vorhanden),
	);
	const fahrtGeojson = $derived(zeigeFahrt && fahrt ? zuFeatureCollection(fahrt, fahrtLive) : null);
	// Der Plan zur Fahrt — die Route, die während der Fahrt galt, nicht die aktuelle.
	const fahrtPlanGeojson = $derived(zeigeFahrt && fahrt ? planFeatureCollection(fahrt) : null);

	async function fahrtUmschalten() {
		if (zeigeFahrt) { zeigeFahrt = false; return; }
		try {
			const fuer = convoyId;
			const antwort = await fahrtApi.fahrt(fuer);
			if (fuer !== convoyId) return;
			fahrt = antwort;
			fahrtBasis = new Map([...$livePositions.values()].map((p) => [p.vehicle_id, p.recorded_at]));
			fahrtLive = new Map();
			zeigeFahrt = true;
		} catch {
			error = 'Gefahrene Strecke konnte nicht geladen werden';
		}
	}

	$effect(() => {
		const positionen = $livePositions;
		if (!zeigeFahrt || !fahrtAn) return;
		untrack(() => {
			let geaendert = false;
			const next = new Map(fahrtLive);
			for (const p of positionen.values()) {
				if (!p.recorded_at || p.recorded_at === fahrtBasis.get(p.vehicle_id)) continue;
				const liste = next.get(p.vehicle_id) ?? [];
				if (liste.at(-1)?.[2] === p.recorded_at) continue;
				next.set(p.vehicle_id, [...liste, [p.lon, p.lat, p.recorded_at]]);
				geaendert = true;
			}
			if (geaendert) fahrtLive = next;
		});
	});
	const darfMelden = $derived($orgStore != null && $orgStore.user_role !== 'beobachter');

	/** Die eigene, bereits gemeldete Stärke — Ausgangsstand für eine Korrektur. */
	const meineStaerke = $derived.by(() => {
		const cv = (convoy?.convoy_vehicles ?? []).find((c) => c.vehicle.id === myVehicleId);
		return cv ? istAus(staerkeVon(cv)) : null;
	});

	/**
	 * Eine Stärkemeldung setzen — die eigene aus dem Reiter *Status* oder eine
	 * über Funk durchgegebene, die die Führung hier für ein fremdes Fahrzeug
	 * nachträgt. Derselbe Aufruf für beides: in der Meldung steht die Stärke,
	 * nicht wer sie getippt hat.
	 *
	 * Anders als im Fahrer-Link geht das **nicht** über den Live-Kanal: der
	 * trägt hier nur Positionen, und `PATCH …/staerke` schreibt die Zahlen fest
	 * und verteilt sie von sich aus an alle offenen Ansichten.
	 */
	async function meldeStaerke(vehicleId: string, werte: Staerke): Promise<boolean> {
		// Optimistisch wie beim Status — die Liste soll sofort stimmen.
		const vorher = $vehicleStaerken.get(vehicleId) ?? null;
		vehicleStaerken.update((m) => { m.set(vehicleId, werte); return new Map(m); });
		meldungZaehlen();
		try {
			await trackingApi.updateVehicleStaerke(convoyId, vehicleId, werte);
			staerkeOffenFuer = null;
			return true;
		} catch {
			// Zurücknehmen: eine Zahl, die nur auf diesem Schirm steht, ist
			// schlimmer als gar keine — die Führung hielte sie für gemeldet.
			vehicleStaerken.update((m) => {
				if (vorher) m.set(vehicleId, vorher); else m.delete(vehicleId);
				return new Map(m);
			});
			error = 'Stärke konnte nicht gemeldet werden';
			return false;
		} finally {
			meldungZaehlen();
		}
	}

	/**
	 * Eine per Funk durchgegebene Betriebsstofflage nachtragen. Derselbe Ablauf
	 * wie bei der Stärke: sofort in der Liste, bei einem Fehler zurückgenommen.
	 */
	async function meldeBetriebsstoff(vehicleId: string, lage: Betriebsstoff): Promise<boolean> {
		const vorher = $vehicleBetriebsstoff.get(vehicleId) ?? null;
		vehicleBetriebsstoff.update((m) => { m.set(vehicleId, lage); return new Map(m); });
		meldungZaehlen();
		try {
			await trackingApi.updateVehicleBetriebsstoff(convoyId, vehicleId, {
				verbrauch: lage.verbrauch, tank: lage.tank, fuellstand: lage.fuellstand,
			});
			staerkeOffenFuer = null;
			return true;
		} catch {
			vehicleBetriebsstoff.update((m) => {
				if (vorher) m.set(vehicleId, vorher); else m.delete(vehicleId);
				return new Map(m);
			});
			error = 'Betriebsstoff konnte nicht gemeldet werden';
			return false;
		} finally {
			meldungZaehlen();
		}
	}

	function statusOf(cv: { vehicle: { id: string }; vehicle_status: string; status_level?: string | null }): string {
		return $vehicleStatuses.get(cv.vehicle.id)?.status ?? cv.vehicle_status;
	}
	function levelOf(cv: { vehicle: { id: string }; status_level?: string | null }): string | null {
		return $vehicleStatuses.get(cv.vehicle.id)?.level ?? cv.status_level ?? null;
	}

	// vehicle id → status color so the map markers reflect the current status.
	let vehicleColors = $derived(
		new Map((convoy?.convoy_vehicles ?? []).map((cv) => [cv.vehicle.id, statusColor(statusOf(cv))]))
	);

	// My vehicle's current status (drives the "Mein Status" panel highlight).
	let myStatus = $derived.by(() => {
		const cv = (convoy?.convoy_vehicles ?? []).find((c) => c.vehicle.id === myVehicleId);
		if (!cv) return 'planned';
		return statusOf(cv);
	});

	// Was in eine andere Gruppe zog, meldet dort weiter; in der Liste bleibt es stehen.
	let activeAlerts = $derived($trackingAlerts.filter((a) => !a.acknowledged && !nebenan.has(a.vehicle_id)));

	// Hat die Führung den Alarm meines Fahrzeugs gesehen? Live aus dem Kanal,
	// sonst vom Fahrzeug selbst — dann aber nur, solange kein neuerer Status
	// kam: Der wäre ein neuer Alarm, und die alte Quittung gälte ihm nicht.
	let myQuittung = $derived.by(() => {
		if (myStatus !== 'technical_halt' && myStatus !== 'breakdown') return null;
		const live = $alarmQuittungen.get(myVehicleId);
		if (live) return { von: live.von, at: live.at };
		if ($vehicleStatuses.has(myVehicleId)) return null;
		const cv = (convoy?.convoy_vehicles ?? []).find((c) => c.vehicle.id === myVehicleId);
		return cv?.alarm_quittiert_von && cv.alarm_quittiert_at
			? { von: cv.alarm_quittiert_von, at: cv.alarm_quittiert_at }
			: null;
	});

	// Ein Fahrzeug, das ein anderes Gerät gewählt hat (App, Fahrer-Link, zweiter
	// Tab), steht im Wähler, lässt sich aber nicht nehmen. Früher entschied das
	// eine vorhandene Position — die bleibt aber liegen, wenn niemand mehr sendet.
	function belegtVonAnderem(vehicleId: string): boolean {
		return vehicleId !== myVehicleId && $fremdBelegt.has(vehicleId);
	}

	// Die Wahl belegt das Fahrzeug für dieses Gerät (`$lib/tracking/belegung`).
	// Ohne Fahrzeug gilt der gezeigte Konvoi, auch wenn gerade ein Umzug lief.
	$effect(() => {
		const meins = myVehicleId;
		untrack(() => {
			if (!meins) kanalFolgt(convoyId);
			fahrzeugWaehlen(meins);
		});
	});

	// Ein anderes Gerät war schneller: Wahl zurücknehmen, Senden beenden.
	$effect(() => {
		const abgelehnt = $belegungAbgelehnt;
		if (!abgelehnt) return;
		belegungAbgelehnt.set(null);
		if (abgelehnt !== myVehicleId) return;
		if (transmitting) stopTransmitting();
		myVehicleId = '';
		error = BELEGT_HINWEIS;
	});

	// Ein Tracker sendet für mein Fahrzeug: Die Position gehört ihm, der Rest
	// bleibt hier. „GPS senden" gibt es dann nicht (`trackerHaeltMeine`), und
	// ein laufendes Senden endet, sobald der Tracker übernimmt — ohne die
	// Position zu löschen, die ist ja seine. Fällt er aus, ist der Knopf nach
	// fünf Minuten (`VORRANG_MS`) wieder da.
	let trackerHaeltMeine = $derived.by(() => {
		if (!myVehicleId) return false;
		const cv = (convoy?.convoy_vehicles ?? []).find((c) => c.vehicle.id === myVehicleId);
		const uebersteuert = $trackerUebersteuert.has(myVehicleId) || !!cv?.tracker_uebersteuert_at;
		return trackerHaeltPosition($livePositions.get(myVehicleId), uebersteuert, trackerJetzt);
	});
	$effect(() => {
		if (!trackerHaeltMeine || !transmitting) return;
		untrack(() => { stopTransmitting(false); error = TRACKER_HINWEIS; });
	});
	$effect(() => {
		const abgelehnt = $positionAbgelehnt;
		if (!abgelehnt) return;
		positionAbgelehnt.set(null);
		if (abgelehnt !== myVehicleId) return;
		if (transmitting) stopTransmitting(false);
		error = TRACKER_HINWEIS;
	});

	// Tab zu: sofort freigeben, damit das Fahrzeug nicht fünf Minuten „belegt"
	// steht. Aus dem Zurück-Cache wiederhergestellt: wieder belegen.
	function freigebenBeimVerlassen() { fahrzeugWaehlen(''); }
	function belegenBeimZurueckkehren(e: PageTransitionEvent) {
		if (e.persisted) fahrzeugWaehlen(myVehicleId);
	}

	// An admin reset the GPS sharing for my vehicle → stop transmitting locally.
	$effect(() => {
		const revoked = $gpsRevoked;
		if (revoked && revoked === myVehicleId && transmitting) {
			stopTransmitting();
			error = 'Die GPS-Freigabe wurde von einem Admin zurückgesetzt.';
		}
		if (revoked) gpsRevoked.set(null);
	});

	// Release the follow lock if my vehicle is deselected or stops sending positions.
	$effect(() => {
		if (followMyVehicle && (!myVehicleId || !$livePositions.has(myVehicleId))) {
			followMyVehicle = false;
		}
	});

	// Obergrenze für den Erstabruf. `fetch` läuft ohne Zeitlimit: eine Anfrage,
	// die nie antwortet, hinterliess vorher eine Ansicht, die für immer „Laden…"
	// anzeigte — ohne Fehler, ohne zweiten Versuch.
	const LOAD_TIMEOUT_MS = 15000;

	function withTimeout<T>(promise: Promise<T>, ms = LOAD_TIMEOUT_MS): Promise<T> {
		return new Promise<T>((resolve, reject) => {
			const timer = setTimeout(() => reject(new Error('Zeitüberschreitung')), ms);
			promise.then(
				(value) => { clearTimeout(timer); resolve(value); },
				(err) => { clearTimeout(timer); reject(err); },
			);
		});
	}

	/**
	 * Stammdaten holen — jede Quelle für sich.
	 *
	 * Vorher hingen Konvoi, Route und Positionen in **einem** `Promise.all`, und
	 * daran hing auch der Live-Kanal. Eine einzige hakende Anfrage nahm damit
	 * alles mit: keine Fahrzeugliste, keine Verbindung, und in der Kopfzeile
	 * stand „Getrennt", obwohl gar nichts versucht worden war. Jetzt scheitert
	 * jede Quelle allein, und der Kanal hängt an keiner davon (siehe `onMount`).
	 */
	async function loadConvoyData() {
		const lauf = ++ladeLauf; // inzwischen ein anderer Konvoi gezeigt? Dann gilt nichts davon
		loading = true;
		error = '';
		const vorher = meldungsStand();
		const [convoyResult, routeResult, positionsResult] = await Promise.allSettled([
			withTimeout(convoysApi.get(convoyId)),
			withTimeout(convoysApi.getRoute(convoyId)).then(r => { if (lauf === ladeLauf) route = r ?? null; }),
			withTimeout(trackingApi.getPositions(convoyId)).then(positions => {
				if (lauf === ladeLauf) livePositions.set(new Map(positions.map(p => [p.vehicle_id, p])));
			}),
		]);
		if (lauf !== ladeLauf) return;
		loading = false;

		if (convoyResult.status !== 'fulfilled') {
			// Mit Begründung: „konnte nicht geladen werden" allein lässt im Einsatz
			// offen, ob die Sitzung abgelaufen ist, der Server klemmt oder das Netz.
			error = `Marschverband konnte nicht geladen werden${loadReason(convoyResult.reason)}`;
			return;
		}
		convoy = convoyResult.value;
		// Seed live status map from the loaded convoy so the picker reflects DB state.
		vehicleStatuses.set(new Map((convoy?.convoy_vehicles ?? []).map((cv): [string, VehicleStatusInfo] => [
			cv.vehicle.id, { status: cv.vehicle_status, level: cv.status_level, note: cv.status_note },
		])));
		alarmeAusKonvoi(convoy);
		// Kam währenddessen eine Meldung, ist die Antwort womöglich älter als sie.
		if (vorher !== meldungsStand()) nachladenPlanen(100);
		restoreSession();

		// Route und Positionen sind Beiwerk: ohne sie fehlt die Linie bzw. der
		// letzte gespeicherte Stand, der Live-Kanal liefert trotzdem. Gesagt wird
		// es trotzdem — eine Karte ohne Route ist sonst ein Rätsel.
		const fehlend = [
			routeResult.status === 'rejected' ? 'Route' : null,
			positionsResult.status === 'rejected' ? 'letzte Positionen' : null,
		].filter((x): x is string => x !== null);
		if (fehlend.length) error = `Nicht geladen: ${fehlend.join(' und ')}.`;
	}

	// ── Geteilter Konvoi: Stamm und Gruppen ──────────────────────────
	// Die Konvoiliste sagt, wer dazugehört und wo nebenan ein Alarm offen ist. Der Live-Kanal
	// kennt nur den gezeigten Konvoi, deshalb wird sie abgefragt — nur, wenn es Gruppen gibt.
	let gruppen = $state.raw<Convoy[]>([]);
	/** Hat der Konvoi geplante Teilungen? Dann fragt der Hinweis nach erreichten Punkten. */
	let mitTeilung = $state(false);
	const fahrzeugIds = (c: Convoy) => c.convoy_vehicles.map((cv) => cv.vehicle.id);
	const alarmOffen = (c: Convoy) => c.convoy_vehicles.some((cv) =>
		(cv.vehicle_status === 'technical_halt' || cv.vehicle_status === 'breakdown') && !cv.alarm_quittiert_von);
	const alarmNebenan = $derived(new Set(
		gruppen.filter((k) => k.id !== convoyId && k.status !== 'completed' && alarmOffen(k)).map((k) => k.id)));
	/** Fahrzeuge, die inzwischen in einer anderen Gruppe fahren. */
	const nebenan = $derived.by(() => {
		const hier = new Set((convoy?.convoy_vehicles ?? []).map((cv) => cv.vehicle.id));
		return new Set(gruppen.filter((k) => k.id !== convoyId).flatMap(fahrzeugIds).filter((id) => !hier.has(id)));
	});

	let ladeLauf = 0;
	let gruppenLauf = 0;
	let listeGeladen = false;
	/** In welche Gruppe das eigene Fahrzeug zog, solange ihr Stand noch nicht geladen ist. */
	let ziehtNach: string | null = null;
	/** Fahrzeug der gemerkten Sitzung, das hier nicht mehr steht — weiter geht es in seiner Gruppe. */
	let fortsetzen: string | null = null;
	let nachladeTimer: ReturnType<typeof setTimeout> | null = null;
	const FAHRZEUG_WEG = 'Dein Fahrzeug steht nicht mehr in diesem Konvoi.';

	/** Holt die Liste. `true`, wenn die Ansicht damit schon neu geladen ist oder umzieht. */
	async function gruppenLaden(): Promise<boolean> {
		const lauf = ++gruppenLauf;
		let liste: Convoy[];
		try { liste = await withTimeout(convoysApi.list(), TRACKER_FRIST_MS); } catch { return false; }
		if (lauf !== gruppenLauf || !Array.isArray(liste)) return false;
		listeGeladen = true;
		const stammId = gruppen.find((k) => !istGruppe(k))?.id;
		const meins = myVehicleId || fortsetzen;
		const hier = liste.find((k) => k.id === convoyId);
		// Teilung zurückgenommen: Die Gruppe gibt es noch, aber nur geplant und ohne Fahrzeuge.
		const zurueckgenommen = !!hier?.teilung_geplant && !!convoy?.geteilt_at && !!hier.parent_convoy_id;
		const verwandte = familie(liste, zurueckgenommen ? hier.parent_convoy_id! : hier ? convoyId : (stammId ?? convoyId));
		// Der Frame `gruppe` kann im Funkloch verloren gehen; die Liste sagt dasselbe.
		const ziel = meins && !(hier && fahrzeugIds(hier).includes(meins))
			? verwandte.find((k) => fahrzeugIds(k).includes(meins)) : undefined;
		if (!hier && !ziel && stammId && stammId !== convoyId && verwandte.length) {
			gruppeGeloescht(stammId);
			return true;
		}
		if (zurueckgenommen && !ziel) {
			gruppeGeloescht(hier.parent_convoy_id!, 'Die Teilung wurde zurückgenommen.');
			return true;
		}
		gruppen = verwandte;
		mitTeilung = hatTeilung(liste, convoyId);
		if (ziel) { void mitziehen(ziel.id); return true; }
		if (fortsetzen) {
			fortsetzen = null;
			try { localStorage.removeItem(SESSION_KEY); } catch { /* ignore */ }
		}
		if (!hier || !convoy) return false;
		if (fahrzeugIds(hier).sort().join() === fahrzeugIds(convoy).sort().join()) return false;
		void standLaden(!!myVehicleId && !fahrzeugIds(hier).includes(myVehicleId));
		return true;
	}

	/** Die gezeigte Gruppe gibt es nicht mehr: zurück zum Stamm. Ihre Fahrzeuge stehen nirgends. */
	function gruppeGeloescht(stammId: string, grund = 'Diese Gruppe gibt es nicht mehr.') {
		const meins = !!myVehicleId;
		stopTransmitting(false);
		konvoiWechseln(stammId);
		error = meins ? FAHRZEUG_WEG : grund;
		void goto(`/o/${page.params.slug}/tracking/${stammId}`, { replaceState: true });
	}

	/**
	 * Alle drei Teile eines Konvois; `null`, wenn er selbst nicht kam. Kam währenddessen eine
	 * Meldung, ist die Antwort womöglich älter als sie: noch einmal.
	 */
	async function standHolen(id: string, lauf: number) {
		for (;;) {
			const vorher = meldungsStand();
			const neu = await standAbrufen(id);
			if (!neu || lauf !== ladeLauf || vorher === meldungsStand()) return neu;
			await new Promise((weiter) => setTimeout(weiter, 100));
		}
	}
	async function standAbrufen(id: string) {
		const [c, r, p] = await Promise.allSettled([
			withTimeout(convoysApi.get(id)), withTimeout(convoysApi.getRoute(id)), withTimeout(trackingApi.getPositions(id)),
		]);
		if (c.status !== 'fulfilled') return null;
		return {
			konvoi: c.value,
			route: r.status === 'fulfilled' ? (r.value ?? null) : undefined,
			positionen: p.status === 'fulfilled' ? p.value : undefined,
		};
	}

	function standUebernehmen(neu: NonNullable<Awaited<ReturnType<typeof standHolen>>>) {
		const ids = new Set(fahrzeugIds(neu.konvoi));
		livePositions.update((alt) => {
			// Was der Kanal inzwischen brachte, ist jünger als die Antwort. Nennt sie ein Fahrzeug
			// nicht, bleibt sein letzter Stand — sonst endete auch seine Funkstille, ungemeldet.
			const m = new Map((neu.positionen ?? []).map((p): [string, VehiclePosition] => [p.vehicle_id, p]));
			for (const [id, p] of alt) {
				if (!ids.has(id)) continue;
				const vomServer = m.get(id);
				if (!neu.positionen || !vomServer || id === myVehicleId || Date.parse(p.recorded_at ?? '') > Date.parse(vomServer.recorded_at ?? '')) m.set(id, p);
			}
			return m;
		});
		if (neu.route !== undefined && JSON.stringify(neu.route) !== JSON.stringify(route)) route = neu.route;
		convoy = neu.konvoi;
		vehicleStatuses.set(new Map(neu.konvoi.convoy_vehicles.map((cv): [string, VehicleStatusInfo] => [
			cv.vehicle.id, { status: cv.vehicle_status, level: cv.status_level, note: cv.status_note },
		])));
		vehicleStaerken.set(new Map());
		vehicleBetriebsstoff.set(new Map());
		alarmeAusKonvoi(neu.konvoi);
	}

	/** Den gezeigten Konvoi neu holen, ohne Kanal, GPS, Belegung oder Meldungsliste anzufassen. */
	async function standLaden(fahrzeugWeg = false) {
		const lauf = ++ladeLauf;
		const neu = await standHolen(convoyId, lauf);
		if (lauf !== ladeLauf) return;
		loading = false;
		if (!neu) return;
		if (myVehicleId && !fahrzeugIds(neu.konvoi).includes(myVehicleId)) {
			// Es zieht gerade um: `gruppe` oder die Liste sagt, wohin. Oder es steht nirgends mehr.
			if (!fahrzeugWeg) return;
			stopTransmitting(false);
			myVehicleId = '';
			error = FAHRZEUG_WEG;
		}
		standUebernehmen(neu);
		restoreSession();
	}

	/** Das eigene Fahrzeug fährt jetzt in dieser Gruppe: Die Ansicht folgt, das Senden läuft weiter. */
	async function mitziehen(id: string) {
		if (id === convoyId || id === ziehtNach) return;
		ziehtNach = id;
		gruppenLauf++;
		const lauf = ++ladeLauf;
		// Mit Fahrzeug zog der Kanal schon um. Beim Fortsetzen erst, wenn die Ansicht folgt.
		if (myVehicleId) kanalFolgt(id);
		const neu = await standHolen(id, lauf);
		if (lauf !== ladeLauf) { if (ziehtNach === id) ziehtNach = null; return; }
		ziehtNach = null;
		loading = false;
		if (!myVehicleId && !fortsetzen) return; // inzwischen abgegeben: Die Ansicht bleibt
		// Im Funkloch bleibt der alte Stand stehen, bis der neue da ist.
		if (!neu) {
			error = UMZUG_OFFEN;
			if (nachladeTimer) clearTimeout(nachladeTimer);
			nachladeTimer = setTimeout(() => {
				nachladeTimer = null;
				if (myVehicleId || fortsetzen) void mitziehen(id);
			}, 5_000);
			return;
		}
		if (error === UMZUG_OFFEN) error = '';
		try { localStorage.removeItem(SESSION_KEY); } catch { /* ignore */ }
		kanalFolgt(id);
		anzeigeZuruecksetzen();
		convoyId = id;
		standUebernehmen(neu);
		if (neu.route === undefined) error = 'Nicht geladen: Route.';
		if (fortsetzen && !myVehicleId) {
			// Mit dem Belegen zieht der Server den Kanal nach.
			myVehicleId = fortsetzen;
			startTransmitting();
		}
		fortsetzen = null;
		void goto(`/o/${page.params.slug}/tracking/${id}`, { replaceState: true });
		void trackerLaden();
		void gruppenLaden();
	}
	const UMZUG_OFFEN = 'Dein Fahrzeug fährt jetzt in einer anderen Gruppe. Sie ließ sich nicht laden, ein neuer Versuch folgt.';

	/** `gruppe` und `gruppen_geaendert` kommen kurz nacheinander: einmal laden. */
	function nachladenPlanen(ms = 400) {
		if (nachladeTimer) clearTimeout(nachladeTimer);
		nachladeTimer = setTimeout(async () => {
			nachladeTimer = null;
			if (loading && !convoy) return nachladenPlanen(1_000); // der Erstabruf läuft noch
			const fuer = convoyId;
			if (!(await gruppenLaden()) && fuer === convoyId && !ziehtNach) void standLaden();
		}, ms);
	}
	onMount(() => beiGruppen((n) => {
		if (n.art === 'geaendert') { if (!ziehtNach) nachladenPlanen(); return; }
		if (n.vehicleId !== myVehicleId || n.konvoiId === convoyId) return;
		if (nachladeTimer) { clearTimeout(nachladeTimer); nachladeTimer = null; }
		void mitziehen(n.konvoiId);
	}));

	/** Alles, was am gezeigten Konvoi hängt — nicht Kanal, Senden, Fahrzeugwahl, Meldungsliste. */
	function anzeigeZuruecksetzen() {
		convoy = null;
		route = null;
		zeigeFahrt = false;
		fahrt = null;
		fahrtLive = new Map();
		fahrtBasis = new Map();
		fahrtWarAn = false;
		fahrtAufzeichnung.set(null);
		trackerZustand = new Map();
		trackerAbruf = false;
		trackerUebersteuert.set(new Set());
		ueberfahrt = KEINE_UEBERFAHRT;
		ueberfahrtLauf++;
		ueberfahrtOffen = null;
		abrissSeitMap = new Map();
		gehoert = new Map();
		meldungen = [];
		ausgeblendet = new Set();
		fortschritt = new Fortschritt();
		prognoseRechner = new Prognose();
		maxFrontM = 0;
		announcedIds = new Set();
		seededAnnouncements = false;
		pointEvent = null;
		staerkeOffenFuer = null;
		pendingStatus = null;
		autoArrived = false;
		vehicleStatuses.set(new Map());
		vehicleStaerken.set(new Map());
		vehicleBetriebsstoff.set(new Map());
		livePositions.update((m) => {
			const eigene = m.get(myVehicleId);
			return eigene ? new Map([[myVehicleId, eigene]]) : new Map();
		});
	}

	/** Einen anderen Konvoi zeigen (Umschalter, Zurück im Browser), mit eigenem Live-Kanal. */
	function konvoiWechseln(id: string) {
		const sendete = transmitting;
		if (sendete) stopTransmitting();
		fahrzeugWaehlen(''); // solange der alte Kanal steht
		myVehicleId = '';
		followMyVehicle = false;
		sessionRestored = true;
		if (nachladeTimer) { clearTimeout(nachladeTimer); nachladeTimer = null; }
		ziehtNach = null;
		fortsetzen = null;
		warVerbunden = warWeg = false;
		anzeigeZuruecksetzen();
		convoyId = id;
		if (!gruppen.some((k) => k.id === id)) gruppen = [];
		connectTracking(id);
		void loadConvoyData();
		void trackerLaden();
		void gruppenLaden();
		if (sendete) error = 'Das Senden wurde beendet, weil ein anderer Konvoi geöffnet ist.';
	}
	$effect(() => {
		const id = page.params.convoy_id;
		untrack(() => { if (id && id !== convoyId) konvoiWechseln(id); });
	});
	function gruppeZeigen(id: string) {
		sidebarOpen = false;
		if (id !== convoyId) void goto(`/o/${page.params.slug}/tracking/${id}`);
	}

	/** Begründung eines fehlgeschlagenen Abrufs, soweit vorzeigbar. */
	function loadReason(reason: unknown): string {
		if (reason instanceof ApiError) return `: ${reason.detail ?? `HTTP ${reason.status}`}`;
		if (reason instanceof Error && reason.message) return `: ${reason.message}`;
		return '';
	}

	/**
	 * Akku, Empfang und Störungen der Tracker, je Fahrzeug. Abgefragt statt über
	 * den Live-Kanal: der Store der angemeldeten Ansicht soll keinen neuen
	 * Nachrichtentyp lesen müssen. Fehlt der Aufruf (ältere Instanz), bleibt die
	 * Anzeige leer. Alle 15 s, weil „Verbindung unterbrochen" beim Standardtakt
	 * nach 45 s ohne Bündel gilt: eine Minute Abfrage käme zu spät — oder zeigte
	 * eine Störung, die das nächste Bündel schon behoben hat.
	 *
	 * Die Uhr, gegen die `unterbrochen_ab` verglichen wird, läuft eigenständig
	 * (`trackerJetzt`, im Takt der Verbandsmeldungen) und nicht erst nach einer
	 * gelungenen Abfrage: Blieb ein Abruf hängen — ohne Frist wartet `fetch`
	 * minutenlang —, stand die Uhr, und „Verbindung unterbrochen" erschien
	 * erst nach dem Neuladen. Deshalb auch die Frist je Abruf, kein zweiter,
	 * solange einer läuft, und ein frischer, sobald die Seite wieder sichtbar
	 * oder das Netz wieder da ist.
	 */
	let trackerZustand = $state<Map<string, TrackerAmFahrzeug>>(new Map());
	let trackerJetzt = $state(Date.now());
	let trackerTimer: ReturnType<typeof setInterval> | null = null;
	let trackerAbruf = false;
	const TRACKER_ABFRAGE_MS = 15_000;
	const TRACKER_FRIST_MS = 10_000;

	// Der Takt für alles, was auch ohne neue Position weiterläuft (alle 5 s).
	let meldungsUhr = $state(Date.now());

	// --- Fähre und Autozug (`$lib/tracking/ueberfahrt`) ----------------------
	// An Bord kommt kein GPS an. Wer das ist, sagt der Server, abgefragt im Takt
	// der Tracker und nur, wenn die Route über eine Fähre führt.
	const KEINE_UEBERFAHRT: UeberfahrtAntwort = { ueberfahrten: [], fahrzeuge: [], von_hand: {} };
	let ueberfahrt = $state.raw(KEINE_UEBERFAHRT);
	const darfUeberfahrt = $derived(darfKonvoiStatus && ueberfahrt.ueberfahrten.length > 0);
	let ueberfahrtOffen = $state<number | null>(null);
	// Eine Abfrage von vor dem Speichern darf dessen Antwort nicht überschreiben.
	let ueberfahrtLauf = 0;
	async function ueberfahrtLaden() {
		if (!route?.faehren?.length) return;
		const lauf = ++ueberfahrtLauf;
		try {
			const a = await trackingApi.getUeberfahrten(convoyId, AbortSignal.timeout(TRACKER_FRIST_MS));
			if (lauf === ueberfahrtLauf && a?.ueberfahrten) ueberfahrt = a;
		} catch { /* der letzte Stand rechnet weiter */ }
	}
	async function ueberfahrtSetzen(antwort: Promise<UeberfahrtAntwort>) {
		const a = await antwort;
		ueberfahrtLauf++;
		ueberfahrt = a;
	}
	$effect(() => { if (route?.faehren?.length) untrack(() => void ueberfahrtLaden()); });
	let anBord = $derived(new Map(ueberfahrt.fahrzeuge.map((f) => [f.vehicle_id, f])));
	let anzeigePositionen = $derived(mitSchaetzung($livePositions, ueberfahrt.fahrzeuge, ueberfahrt.ueberfahrten, meldungsUhr));
	let anBordStaende = $derived(staendeAnBord(ueberfahrt.fahrzeuge, ueberfahrt.ueberfahrten, meldungsUhr));
	const ueberfahrtVon = (nr: number) => ueberfahrt.ueberfahrten.find((u) => u.nr === nr);

	// Wegpunkte entlang der Route — einmal je Route, nicht je Position.
	let blasenLinie = $derived(routeCoords(route?.geojson));
	let blasenHalte = $derived(routenHalte(blasenLinie, convoy?.waypoints ?? [], route?.planned_arrival ?? null));

	let marschfolge = $derived(
		[...(convoy?.convoy_vehicles ?? [])].sort((a, b) => a.position - b.position)
			.map((cv) => ({ id: cv.vehicle.id, name: cv.vehicle.callsign || cv.vehicle.name }))
	);
	let blasenStaende = $derived(streckenstaende(
		blasenLinie,
		// An Bord gibt es keine Marschfolge, und die Position am Hafen ist alt.
		anBord.size ? new Map([...$livePositions].filter(([id]) => !anBord.has(id))) : $livePositions,
	));
	let vordermaenner = $derived(
		new Map<string, Vordermann | null>(marschfolge.map((f) => [f.id, vordermann(marschfolge, blasenStaende, f.id)]))
	);

	// --- Verbandsmeldungen: Abriss und Funkstille ---------------------------
	// Ein Banner, wenn ein Fahrzeug eine Minute lang mehr als 1 km hinter seinem
	// Vordermann liegt (`vordermann.ts`) oder fuhr und seit drei Minuten keine
	// Position mehr schickt (`funkstille.ts`). Der Takt sorgt dafür, dass beides
	// auch kommt, wenn keine neue Position eintrifft — bei Funkstille ist das
	// der Normalfall. Ausblenden gilt für diese Meldung auf diesem Gerät; endet
	// sie und kommt neu, erscheint sie wieder.
	// Auf der Fähre schweigen alle: gemeldet wird erst, wer nach der Ankunft stumm bleibt.
	type Meldung = { art: 'abriss' | 'funkstille' | 'faehre'; id: string; seit: number; kmh?: number };
	const meldungsKey = (m: Pick<Meldung, 'art' | 'id'>) => `${m.art}:${m.id}`;
	let meldungsTakt: ReturnType<typeof setInterval> | null = null;
	let abrissSeitMap = new Map<string, number>();
	let gehoert = new Map<string, Gehoert>();
	let meldungen = $state<Meldung[]>([]);
	let ausgeblendet = $state<ReadonlySet<string>>(new Set());
	let statusVon = $derived(new Map((convoy?.convoy_vehicles ?? []).map((cv) => [cv.vehicle.id, statusOf(cv)])));
	// Seit wann die eigene Verbindung steht — ohne sie schweigen alle (`funkstille.ts`).
	let verbundenSeit = $state<number | null>(null);
	$effect(() => {
		const offen = $trackingConnection === 'open';
		untrack(() => {
			if (offen && verbundenSeit === null) verbundenSeit = Date.now();
			else if (!offen) verbundenSeit = null;
		});
	});
	$effect(() => {
		void meldungsUhr;
		const jetzt = Date.now();
		abrissSeitMap = abrissSeit(abrissSeitMap, vordermaenner, jetzt);
		gehoert = zuletztGehoert(gehoert, $livePositions, jetzt);
		const status = statusVon;
		const neu: Meldung[] = [
			...abrisse(abrissSeitMap, jetzt).map((id) => ({ art: 'abriss' as const, id, seit: abrissSeitMap.get(id)! })),
			...funkstille(gehoert, $livePositions, (id) => status.get(id) ?? '', jetzt, verbundenSeit)
				.filter((f) => !anBord.has(f.id))
				.map((f) => ({ art: 'funkstille' as const, id: f.id, seit: f.seit, kmh: f.kmh })),
			...ueberfahrt.fahrzeuge.filter((f) => f.ueberfaellig && f.geschaetzt)
				.map((f) => ({ art: 'faehre' as const, id: f.vehicle_id, seit: Date.parse(f.an) })),
		].sort((x, y) => x.seit - y.seit);
		untrack(() => {
			const vorher = new Set(meldungen.map(meldungsKey));
			const jetztKeys = new Set(neu.map(meldungsKey));
			if ([...jetztKeys].some((k) => !vorher.has(k) && !ausgeblendet.has(k))) notifySignal(false);
			// Ausgeblendet bleibt nur, was noch andauert. Ein Abriss gilt schon ab
			// dem ersten Überschreiten als andauernd, nicht erst nach der Minute.
			const bleiben = [...ausgeblendet].filter((k) =>
				jetztKeys.has(k) || (k.startsWith('abriss:') && abrissSeitMap.has(k.slice(7))));
			if (bleiben.length !== ausgeblendet.size) ausgeblendet = new Set(bleiben);
			if ([...jetztKeys].join() !== [...vorher].join() || neu.some((m, i) => m.seit !== meldungen[i]?.seit)) meldungen = neu;
		});
	});
	let sichtbareMeldungen = $derived(meldungen.filter((m) => !ausgeblendet.has(meldungsKey(m))));
	let stilleSeit = $derived(new Map(meldungen.filter((m) => m.art === 'funkstille').map((m) => [m.id, m.seit])));
	function minutenSeit(t: number): number {
		return Math.max(1, Math.floor((meldungsUhr - t) / 60_000));
	}

	// vehicle id → Zeilen der Kartenblase: dieselben Angaben wie die Fahrzeugzeile.
	let vehicleInfo = $derived(
		new Map((convoy?.convoy_vehicles ?? []).map((cv) => {
			const st = statusOf(cv);
			const stufe = levelLabel(st, levelOf(cv));
			const felder = staerkeVon(cv);
			// Ein Live-Status ersetzt auch die Bemerkung — eine fehlende inklusive.
			const live = $vehicleStatuses.get(cv.vehicle.id);
			const pos = $livePositions.get(cv.vehicle.id);
			const bord = anBord.get(cv.vehicle.id);
			const abmarsch = route?.planned_departure ?? convoy?.start_time ?? null;
			return [cv.vehicle.id, fahrzeugBlase({
				name: cv.vehicle.callsign ? cv.vehicle.name : null,
				status: st,
				statusText: stufe ? `${statusLabel(st)} · ${stufe}` : statusLabel(st),
				bemerkung: live ? live.note : cv.status_note,
				soll: sollAus(felder),
				ist: istAus(felder),
				betriebsstoff: betriebsstoffVon(cv),
				tracker: trackerZustand.get(cv.vehicle.id) ?? null,
				anBord: bord ? {
					name: ueberfahrtName(ueberfahrtVon(bord.nr)!), an: formatTime(bord.an), ueberfaellig: bord.ueberfaellig,
				} : null,
				naechster: pos && !bord?.geschaetzt ? naechsterHalt(blasenLinie, blasenHalte, pos, abmarsch, Date.now()) : null,
				vordermann: vordermaenner.get(cv.vehicle.id) ?? null,
				stilleSeitMin: stilleSeit.has(cv.vehicle.id) ? minutenSeit(stilleSeit.get(cv.vehicle.id)!) : null,
			}, trackerJetzt)];
		}))
	);

	async function trackerLaden() {
		if (trackerAbruf) return;
		trackerAbruf = true;
		const fuer = convoyId;
		try {
			const liste = await trackingApi.getTracker(fuer, AbortSignal.timeout(TRACKER_FRIST_MS));
			if (fuer !== convoyId) return;
			trackerZustand = new Map(liste.map((t) => [t.vehicle_id, t]));
		} catch {
			/* keine Tracker-Anzeige — der Rest der Seite hängt nicht daran */
		} finally {
			if (fuer === convoyId) trackerAbruf = false;
		}
		trackerJetzt = Date.now();
	}

	onMount(() => {
		void trackerLaden();
		trackerTimer = setInterval(() => {
			void trackerLaden();
			void ueberfahrtLaden();
			if ((gruppen.length > 1 || !listeGeladen) && !ziehtNach) void gruppenLaden();
		}, TRACKER_ABFRAGE_MS);
		meldungsTakt = setInterval(() => (meldungsUhr = trackerJetzt = Date.now()), 5_000);
		requestWakeLock();
		document.addEventListener('visibilitychange', handleVisibility);
		netOnline = navigator.onLine;
		window.addEventListener('online', handleNet);
		window.addEventListener('offline', handleNet);
		document.addEventListener('fullscreenchange', handleFullscreenChange);
		window.addEventListener('pagehide', freigebenBeimVerlassen);
		window.addEventListener('pageshow', belegenBeimZurueckkehren);
		// Zuerst der Live-Kanal, unabhängig von den Stammdaten: er ist der Teil,
		// der im Einsatz zählt, und er braucht nichts von ihnen.
		connectTracking(convoyId);
		void loadConvoyData();
		void gruppenLaden();
	});

	onDestroy(() => {
		if (trackerTimer) clearInterval(trackerTimer);
		if (meldungsTakt) clearInterval(meldungsTakt);
		if (nachladeTimer) clearTimeout(nachladeTimer);
		ladeLauf++;
		gruppenLauf++;
		disconnectTracking();
		// Reload-safe stop: end the GPS watch but keep the saved session so a
		// page reload can resume; an explicit "stop" button press clears it.
		if (geoWatcher !== null) { navigator.geolocation.clearWatch(geoWatcher); geoWatcher = null; }
		releaseWakeLock();
		document.removeEventListener('visibilitychange', handleVisibility);
		window.removeEventListener('online', handleNet);
		window.removeEventListener('offline', handleNet);
		document.removeEventListener('fullscreenchange', handleFullscreenChange);
		window.removeEventListener('pagehide', freigebenBeimVerlassen);
		window.removeEventListener('pageshow', belegenBeimZurueckkehren);
		if (backOnlineTimer) { clearTimeout(backOnlineTimer); backOnlineTimer = null; }
	});

	// Route und Konvoi zeigen einen Überblick: Folgen und Fahrtrichtung enden
	// dabei, sonst zöge die nächste Position die Karte zurück aufs eigene
	// Fahrzeug. Erst die Effekte durchlaufen lassen — deren easeTo bräche den
	// Zoom sonst gleich wieder ab.
	async function ansichtFreigeben() {
		followMyVehicle = false;
		headingUp = false;
		await tick();
	}

	// Restore a previously active assignment after a reload. If the saved vehicle
	// is still part of the convoy, re-select it and resume transmitting.
	let sessionRestored = false;
	function restoreSession() {
		try {
			if (!savedSessionRaw || sessionRestored) return;
			sessionRestored = true;
			const saved = JSON.parse(savedSessionRaw) as { vehicleId: string };
			const known = (convoy?.convoy_vehicles ?? []).some((cv) => cv.vehicle.id === saved.vehicleId);
			if (!known) {
				// Womöglich fährt es inzwischen in einer Gruppe; das sagt die Liste. Bis dahin
				// bleibt die Sitzung gemerkt.
				fortsetzen = saved.vehicleId;
				localStorage.setItem(SESSION_KEY, savedSessionRaw);
				void gruppenLaden();
				return;
			}
			myVehicleId = saved.vehicleId;
			startTransmitting();
		} catch {
			localStorage.removeItem(SESSION_KEY);
		}
	}

	// Persist the active assignment while transmitting; clear it once stopped.
	$effect(() => {
		if (typeof localStorage === 'undefined') return;
		if (transmitting && myVehicleId) {
			localStorage.setItem(SESSION_KEY, JSON.stringify({ vehicleId: myVehicleId }));
		} else {
			localStorage.removeItem(SESSION_KEY);
		}
	});

	// Keep the screen awake while the tracking view is open. The lock is dropped
	// automatically when the tab is hidden, so we re-acquire it on return.
	async function requestWakeLock() {
		try {
			if ('wakeLock' in navigator) {
				wakeLock = await navigator.wakeLock.request('screen');
				wakeLock.addEventListener('release', () => { wakeLock = null; });
			}
		} catch { /* denied or unsupported – non-critical */ }
	}

	function releaseWakeLock() {
		wakeLock?.release().catch(() => {});
		wakeLock = null;
	}

	function handleVisibility() {
		if (document.visibilityState !== 'visible') return;
		if (wakeLock === null) requestWakeLock();
		// Im Hintergrund drosselt der Browser die Abfrage oder hält sie an.
		void trackerLaden();
	}

	function startTransmitting() {
		if (!myVehicleId) { error = 'Bitte zuerst ein Fahrzeug auswählen'; return; }
		if (trackerHaeltMeine) { error = TRACKER_HINWEIS; return; }
		error = '';
		autoArrived = false;
		// Selecting & sending a vehicle auto-advances it to "Unterwegs" (from Geplant).
		if (myStatus === 'planned') setStatus(myVehicleId, 'en_route');
		if (!isSecure) {
			manualMode = true;
			transmitting = true;
			return;
		}
		transmitting = true;
		manualMode = false;
		// Clear a possibly lingering watch so we never accumulate watchers.
		if (geoWatcher !== null) { navigator.geolocation.clearWatch(geoWatcher); geoWatcher = null; }
		geoWatcher = navigator.geolocation.watchPosition(
			(pos) => {
				// Guard against a queued callback firing after the user pressed stop.
				if (!transmitting) return;
				error = '';
				const { latitude: lat, longitude: lon, speed, heading } = pos.coords;
				const speedKmh = speed ? speed * 3.6 : undefined;
				// Always render my own marker locally so it keeps moving on the
				// cached map even when the network/WebSocket is down.
				recordMyPosition(lat, lon, speedKmh, heading ?? undefined);
				sendPosition(convoyId, myVehicleId, lat, lon, speedKmh, heading ?? undefined);
				maybeAutoArrive(lat, lon);
			},
			(e) => {
				if (e.code === e.PERMISSION_DENIED) {
					manualMode = true;
					error = '';
				} else {
					error = `GPS-Fehler: ${e.message}`;
				}
			},
			{ enableHighAccuracy: true, maximumAge: 5000 }
		);
	}

	// `positionLoeschen=false`, wenn der Tracker übernommen hat: Die gespeicherte
	// Position ist dann seine, und das Löschen nähme sie von der Karte.
	function stopTransmitting(positionLoeschen = true) {
		if (geoWatcher !== null) { navigator.geolocation.clearWatch(geoWatcher); geoWatcher = null; }
		const wasTransmitting = transmitting;
		transmitting = false;
		manualMode = false;
		// End the GPS sharing: remove our own position so we no longer show as LIVE
		// and the marker disappears (suppress=false → we may re-start immediately).
		// Drop the locally mirrored marker right away so it vanishes even offline.
		if (wasTransmitting && myVehicleId && positionLoeschen) {
			livePositions.update((m) => { m.delete(myVehicleId); return new Map(m); });
			trackingApi.clearVehiclePosition(convoyId, myVehicleId, false).catch(() => {});
		}
	}

	// ── Kontextmenüs ──────────────────────────────────────────────────
	function fahrzeugEintraege(vehicleId: string): Eintraege {
		const cv = (convoy?.convoy_vehicles ?? []).find((c) => c.vehicle.id === vehicleId);
		if (!cv) return [];
		const pos = $livePositions.get(vehicleId);
		const meins = vehicleId === myVehicleId;
		return [
			{ titel: cv.vehicle.callsign ? `${cv.vehicle.name} · ${cv.vehicle.callsign}` : cv.vehicle.name },
			{ label: 'Auf Karte zeigen', icon: '🔍', aus: pos ? false : 'Keine Position gemeldet', aktion: () => { sidebarOpen = false; mapView?.zeigeFahrzeug(vehicleId); } },
			meins && pos && { label: 'Karte folgt meinem Fahrzeug', art: 'schalter', an: followMyVehicle, aktion: () => (followMyVehicle = !followMyVehicle) },
			TRENNER,
			darfUeberfahrt && { label: 'Überfahrt eintragen', icon: '⛴', aktion: () => { activeTab = 'fahrzeuge'; sidebarOpen = true; staerkeOffenFuer = vehicleId; } },
			darfKonvoiStatus && { label: 'Verbindungsprotokoll', icon: '📶', aktion: () => { verbindungOffen = { vehicleId }; } },
			kopieren('Funkrufname kopieren', cv.vehicle.callsign),
			pos && kopieren('Position kopieren', koordinatenText(pos.lat, pos.lon)),
		];
	}

	function kartenMenue(ort: KartenKontext) {
		const { lat, lon, x, y, marker } = ort;
		const name = marker?.art === 'fahrzeug'
			? (convoy?.convoy_vehicles ?? []).find((c) => c.vehicle.id === marker.vehicleId)?.vehicle.name
			: marker?.art === 'start' ? 'Start' : marker?.art === 'ziel' ? 'Ziel' : marker?.art === 'wegpunkt' ? marker.wegpunkt.name : null;
		const eintraege: Eintraege = marker?.art === 'fahrzeug'
			? [...fahrzeugEintraege(marker.vehicleId), TRENNER, ...ortEintraege(lat, lon, name)]
			: [
				{ titel: marker?.art === 'start' ? 'Startpunkt' : marker?.art === 'ziel' ? 'Zielpunkt' : marker?.art === 'wegpunkt' ? marker.wegpunkt.name : koordinatenText(lat, lon) },
				transmitting && manualMode && myVehicleId && !marker && { label: 'Meine Position hierher', icon: '📍', aktion: () => handleMapTap(lat, lon) },
				routeGeojson && { label: 'Ganze Route zeigen', icon: '⤢', aktion: () => mapView?.showRoute() },
				routeGeojson && { label: 'Gefahrene Strecke ausblenden', art: 'schalter', an: gefahreneAusblenden, aktion: gefahreneUmschalten },
				mapView?.istGedreht() && { label: 'Karte einnorden', icon: '🧭', aktion: () => { headingUp = false; mapView?.resetNorth(); } },
				TRENNER,
				...ortEintraege(lat, lon, name),
			];
		menueOeffnen(x, y, eintraege);
	}

	function handleMapTap(lat: number, lon: number) {
		if (!transmitting || !manualMode || !myVehicleId) return;
		recordMyPosition(lat, lon);
		sendPosition(convoyId, myVehicleId, lat, lon, undefined, undefined);
		maybeAutoArrive(lat, lon);
	}

	// Auto-switch my vehicle to "Angekommen" once it enters the destination radius.
	function maybeAutoArrive(lat: number, lon: number) {
		if (autoArrived || !myVehicleId || !convoy?.end_point) return;
		// Only auto-advance from an underway status — never override a halt/breakdown.
		if (myStatus !== 'en_route' && myStatus !== 'planned') return;
		const d = haversine({ lat, lon }, { lat: convoy.end_point.lat, lon: convoy.end_point.lon });
		if (d <= ARRIVAL_RADIUS_M) {
			autoArrived = true;
			setStatus(myVehicleId, 'arrived');
		}
	}

	async function setStatus(vehicleId: string, status: string, level: string | null = null, note: string | null = null) {
		// Optimistic local update so the picker reacts instantly.
		vehicleStatuses.update((m) => { m.set(vehicleId, { status, level, note }); return new Map(m); });
		pendingStatus = null;
		pendingNote = '';
		meldungZaehlen();
		try {
			await trackingApi.updateVehicleStatus(convoyId, vehicleId, status, level, note);
		} catch {
			error = 'Status konnte nicht aktualisiert werden';
		} finally {
			meldungZaehlen();
		}
	}

	// A plain-status button (Geplant / Unterwegs / Angekommen) for my vehicle.
	function chooseStatus(status: string) {
		if (!myVehicleId) { error = 'Bitte zuerst ein Fahrzeug auswählen'; return; }
		if (status === 'technical_halt' || status === 'breakdown') {
			pendingStatus = pendingStatus === status ? null : status;
			pendingNote = '';
			return;
		}
		setStatus(myVehicleId, status);
	}

	function confirmPending(level: string) {
		if (!myVehicleId || !pendingStatus) return;
		setStatus(myVehicleId, pendingStatus, level, pendingNote.trim() || null);
	}

	function formatTime(iso: string | null) {
		if (!iso) return '-';
		return new Date(iso).toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });
	}

	// --- Prognose im Zeitplan (`$lib/tracking/prognose`) -------------------
	// Die Uhr (`meldungsUhr`, alle 5 s) rechnet mit: Auch ohne neue Position
	// wird eine überfällige Ankunft später.
	const KEINE_WEGPUNKTE: Convoy['waypoints'] = [];
	const uhrzeit = (ms: number) => formatTime(new Date(ms).toISOString());
	let prognoseRechner = $state.raw(new Prognose());
	let prognoseFaehren = $derived((route?.faehren ?? []).map((f, nr) => {
		const u = ueberfahrtVon(nr);
		return {
			...f, dauer_echt_s: u?.dauer_s ?? f.dauer_s,
			ab_echt: u?.ab_quelle === 'eingetragen' && u.ab ? Date.parse(u.ab) : null,
		};
	}));
	let prognosePositionen = $derived([...$livePositions.values()]);
	let prognose = $derived(prognoseRechner.berechnen({
		coords: blasenLinie,
		wegpunkte: convoy?.waypoints ?? KEINE_WEGPUNKTE,
		faehren: prognoseFaehren,
		anBord: anBordStaende,
		abmarsch: route?.planned_departure ?? convoy?.start_time ?? null,
		zielAnkunft: route?.planned_arrival ?? null,
		positionen: prognosePositionen,
		jetzt: Math.max(meldungsUhr, Date.now()),
	}));
	// Auch bei geschlossenem Reiter rechnen, sonst bliebe eine Ankunft unbemerkt.
	$effect(() => void prognose);
	let prognoseMin = $derived(prognose?.abweichungMs == null ? null : Math.round(prognose.abweichungMs / 60_000));
	let prognoseVon = $derived(new Map((prognose?.punkte ?? []).map((p) => [p.id, p])));
	let zielPrognose = $derived(prognoseVon.get(null) ?? null);

	let hasSchedule = $derived(!!convoy?.waypoints.some(w => w.planned_arrival));

	// Once the route is known, proactively warm the OSM tile cache along the whole
	// route corridor (while online) so the map and route stay visible offline even
	// in areas the driver hasn't panned to yet.
	$effect(() => {
		const geo = routeGeojson;
		if (!geo) return;
		const coords = routeCoords(geo);
		if (coords.length) prefetchRouteTiles(coords, convoyId);
	});

	// --- Alarme: Ton, Vibration, Benachrichtigung (`$lib/tracking/alarme`) ---
	// Nur für Alarme, die über den Kanal neu ankommen; vorbelegte schweigen.
	onMount(() => beiNeuemAlarm((neu) => {
		for (const a of neu) {
			const modus = signalFuer(a, $alarmEinstellung, myVehicleId || null);
			alarmSignal(modus, a.alert_type === 'breakdown');
			if (modus !== 'aus') {
				void alarmBenachrichtigen(`${artText(a.alert_type)} · ${a.vehicle_label ?? 'Fahrzeug'}`, a.note ?? '', `alarm-${a.vehicle_id}`);
			}
		}
	}));

	/** Laufende Alarme aus dem geladenen Konvoi ins Protokoll — ohne Signal. */
	function alarmeAusKonvoi(c: Convoy | null) {
		alarmeVorbelegen((c?.convoy_vehicles ?? []).map((cv) => ({
			vehicle_id: cv.vehicle.id, label: cv.vehicle.callsign || cv.vehicle.name,
			status: cv.vehicle_status, ts: cv.status_changed_at,
			level: cv.status_level, note: cv.status_note, quittiert_von: cv.alarm_quittiert_von,
		})));
	}

	// Nach einem Neuverbinden (Funkloch) den Konvoi neu holen.
	let warVerbunden = false;
	let warWeg = false;
	$effect(() => {
		const st = $trackingConnection;
		untrack(() => {
			if (st === 'open' || st === 'stale') {
				if (warVerbunden && warWeg) {
					// Status, Quittungen und eine Teilung aus dem Funkloch — ohne Signal.
					nachladenPlanen(0);
				}
				warVerbunden = true;
				warWeg = false;
			} else if (st === 'reconnecting' || st === 'offline') {
				warWeg = true;
			}
		});
	});

	// --- Route-point announcements (Wegpunkte / Leitstellenwechsel) --------
	// The convoy occupies the along-route interval [rear, front] of its live
	// vehicles; a point is announced once the front crosses it and considered
	// done once the rear (i.e. the whole convoy) has passed it too.
	const REACH_MARGIN_M = 40;

	let routePoints = $derived.by(() => {
		if (!route?.geojson) return [];
		const coords = routeCoords(route.geojson);
		if (coords.length < 2) return [];
		return buildRoutePoints(coords, route.kanalwechsel ?? [], convoy?.waypoints ?? []);
	});

	let progress = $derived.by(() => {
		if (!route?.geojson) return null;
		const coords = routeCoords(route.geojson);
		return computeConvoyProgress(coords, [...$livePositions.values()]);
	});

	// Monotonic front position + announced set so GPS jitter can't re-announce.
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
			// First fix after (re)load: everything already behind the front is
			// old news — don't replay past announcements.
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

	// Next point ahead of the convoy front.
	let nextPoint = $derived.by(() => {
		const prog = progress;
		if (!prog) return null;
		const p = routePoints.find((pt) => pt.m > prog.frontM + REACH_MARGIN_M);
		return p ? { point: p, aheadM: p.m - prog.frontM } : null;
	});

	// Cumulative view of the active announcement: how much of the convoy has
	// already passed the point, and is the whole convoy through?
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

	// Fall back to the vehicles tab whenever the schedule tab is hidden (no
	// waypoints with a planned arrival). `$derived:` is not a rune in runes mode
	// — a real $effect is needed for this to react to convoy changes.
	$effect(() => {
		// Erst mit geladenem Konvoi — sonst fiele ein gemerkter Zeitplan-Reiter
		// beim Neuladen zurück, bevor es einen Zeitplan geben kann.
		if (convoy && activeTab === 'zeitplan' && !hasSchedule) {
			activeTab = 'fahrzeuge';
		}
	});
</script>

{#snippet ankunft(p: PrognosePunkt | undefined)}
	{#if p?.erreicht}
		<span class="eta ontime">✓ {p.angekommen !== null ? uhrzeit(p.angekommen) : 'erreicht'}</span>
	{:else if p?.eta != null}
		{@const dm = Math.round((p.eta - p.plan) / 60_000)}
		<span class="eta" class:late={dm > 2} class:early={dm < -2} class:ontime={Math.abs(dm) <= 2}>
			{uhrzeit(p.eta)}
			{#if dm > 2}(+{dm}){:else if dm < -2}({dm}){/if}
		</span>
	{:else}–{/if}
{/snippet}

<div class="app">
	<!-- Mobile top bar -->
	<div class="topbar">
		<button class="hamburger" onclick={() => (sidebarOpen = !sidebarOpen)} aria-label={alarmNebenan.size ? 'Menü, offener Alarm in einer anderen Gruppe' : 'Menü'}>
			☰{#if alarmNebenan.size}<span class="gruppen-punkt"></span>{/if}
		</button>
		<span class="topbar-name">{convoy?.name ?? 'Tracking'}</span>
		<span class="topbar-live"><LiveIndicator state={$trackingConnection} dotOnly /></span>
	</div>

	<!-- Sidebar backdrop (mobile) -->
	{#if sidebarOpen}
		<button class="sidebar-backdrop" onclick={() => (sidebarOpen = false)} aria-label="Menü schließen"></button>
	{/if}

	<!-- Collapsed-sidebar opener (desktop/tablet) -->
	{#if sidebarCollapsed}
		<button class="rail-open" onclick={() => (sidebarCollapsed = false)} aria-label="Menü einblenden" title="Menü einblenden">›{#if alarmNebenan.size}<span class="gruppen-punkt"></span>{/if}</button>
	{/if}

	<!-- Sidebar -->
	<aside class="sidebar" class:open={sidebarOpen} class:collapsed={sidebarCollapsed}>
		<div class="sidebar-header">
			<div class="logo-wrap">
				<AppLogo width={null} />
				<div class="convoy-name">{convoy?.name ?? (loading ? 'Laden…' : 'Marschverband')}</div>
				{#if convoy?.organization}<div class="org-name">{convoy.organization}</div>{/if}
			</div>
			<div class="header-right">
				<LiveIndicator state={$trackingConnection} />
				<button class="collapse-btn" onclick={() => (sidebarCollapsed = true)} aria-label="Menü einklappen" title="Menü einklappen">‹</button>
			</div>
		</div>

		{#if gruppen.length > 1}
			<nav class="gruppen" aria-label="Gruppen">
				<div class="gruppen-knoepfe">
					{#each gruppen as k (k.id)}
						<button
							class="gruppe" class:aktiv={k.id === convoyId}
							aria-current={k.id === convoyId ? 'true' : undefined}
							aria-label={alarmNebenan.has(k.id) ? `${k.name}, offener Alarm` : k.name}
							disabled={transmitting && k.id !== convoyId}
							onclick={() => gruppeZeigen(k.id)}
						>
							<span class="gruppe-name">{k.name}</span>
							{#if alarmNebenan.has(k.id)}<span class="gruppen-punkt"></span>{/if}
						</button>
					{/each}
				</div>
				{#if transmitting}<p class="hint">Zum Umschalten erst das Senden stoppen.</p>{/if}
			</nav>
		{/if}

		{#if error}
			<div class="error-bar">
				<span>{error}</span>
				<button class="retry" onclick={() => loadConvoyData()} disabled={loading}>Erneut laden</button>
				<button onclick={() => (error = '')} aria-label="Meldung schließen">✕</button>
			</div>
		{/if}

		{#if convoy}
			<AbmarschHinweis konvois={[convoy]} darf={darfKonvoiStatus} onchange={konvoiStandSetzen} />
			<TeilungHinweis
				an={darfKonvoiStatus && mitTeilung}
				stammId={convoy.parent_convoy_id ?? convoy.id}
				istAdmin={$orgStore?.user_role === 'admin'}
				onGeteilt={() => nachladenPlanen()}
				onZusammengefuehrt={async (stamm) => {
					// Ein geändertes Ziel braucht eine neue Strecke; ohne sie bleibt es beim Zusammenführen.
					try { await convoysApi.calculateRoute(stamm.id); } catch { /* die Planung zeigt den Grund */ }
					nachladenPlanen();
				}}
				onZurueck={() => nachladenPlanen()}
				onVonSelbst={() => nachladenPlanen()}
			/>
			<div class="position-block">
				<KonvoiStatusSchalter {convoy} darf={darfKonvoiStatus} onchange={konvoiStandSetzen} />
			</div>
		{/if}

		<!-- Meine Position -->
		<div class="position-block">
			<div class="position-label">Meine Position</div>
			<!-- Die Beschriftung steht daneben, nicht als `label` daran — für alles,
			     was die Ansicht nicht sieht, muss sie trotzdem am Feld stehen. -->
			<select aria-label="Meine Position" bind:value={myVehicleId} disabled={transmitting}>
				<option value="">Fahrzeug wählen…</option>
				{#each convoy?.convoy_vehicles ?? [] as cv}
					<option value={cv.vehicle.id} disabled={belegtVonAnderem(cv.vehicle.id)}>
						{cv.vehicle.name}{cv.vehicle.callsign ? ` (${cv.vehicle.callsign})` : ''}{belegtZusatz(belegtVonAnderem(cv.vehicle.id), $fremdVoll.has(cv.vehicle.id))}
					</option>
				{/each}
			</select>
			{#if !transmitting}
				{#if !isSecure}
					<p class="hint">GPS benötigt HTTPS. Manuelle Positionierung via Karten-Tippen verfügbar.</p>
				{/if}
				<button class="btn-primary" onclick={startTransmitting} disabled={!myVehicleId || trackerHaeltMeine}>
					{isSecure ? '📡 GPS senden' : '📍 Manuell setzen'}
				</button>
				{#if trackerHaeltMeine && error !== TRACKER_HINWEIS}
					<p class="hint" data-testid="tracker-haelt-position">{TRACKER_HINWEIS}</p>
				{/if}
			{:else}
				{#if manualMode}
					<p class="hint hint-active">Tippe auf die Karte um deine Position zu setzen</p>
				{:else}
					<p class="hint hint-active">GPS aktiv – Position wird übertragen</p>
				{/if}
				<button class="btn-stop" onclick={() => stopTransmitting()}>⏹ Senden stoppen</button>
			{/if}
		</div>

		<!-- Tabs -->
		<div class="tabs">
			<button class="tab" class:active={activeTab === 'fahrzeuge'} onclick={() => (activeTab = 'fahrzeuge')}>Fahrzeuge</button>
			<button class="tab" class:active={activeTab === 'status'} onclick={() => (activeTab = 'status')}>
				Status
				{#if activeAlerts.length > 0}<span class="tab-badge">{activeAlerts.length}</span>{/if}
			</button>
			{#if hasSchedule}
				<button class="tab" class:active={activeTab === 'zeitplan'} onclick={() => (activeTab = 'zeitplan')}>Zeitplan</button>
			{/if}
		</div>

		<div class="tab-content">
			{#if activeTab === 'fahrzeuge'}
				<!-- Read-only vehicle list: marking stays, only the status colors change. -->
				<div class="section">
					{#if (convoy?.convoy_vehicles ?? []).length > 0}
						<div class="verbandsstaerke" data-testid="verbandsstaerke">
							<span class="vs-label">Verbandsstärke</span>
							<span class="vs-wert">
								{gesamtStaerke.offen === (convoy?.convoy_vehicles ?? []).length
									? '–/–/–'
									: formatStaerke(gesamtStaerke.gemeldet)}
							</span>
							{#if gesamtStaerke.offen > 0}
								<span class="vs-offen">{gesamtStaerke.offen} ohne Meldung</span>
							{/if}
						</div>
						{#if darfKonvoiStatus}
							<button class="link-btn" onclick={() => (verbindungOffen = { vehicleId: null })}>📶 Verbindungsprotokoll</button>
						{/if}
					{/if}
					{#each ueberfahrt.ueberfahrten as u (u.nr)}
						{@const bord = ueberfahrt.fahrzeuge.filter((f) => f.nr === u.nr)}
						<div class="ueberfahrt" data-testid="ueberfahrt-{u.nr}">
							<div class="ue-kopf">
								<strong>{ART_ICON[u.art]} {ueberfahrtName(u)}</strong>
								{#if darfUeberfahrt}
									<button class="link-btn" aria-expanded={ueberfahrtOffen === u.nr} onclick={() => (ueberfahrtOffen = ueberfahrtOffen === u.nr ? null : u.nr)}>Fahrplan</button>
								{/if}
							</div>
							{#if bord.length}
								<span>{bord.length} von {convoy?.convoy_vehicles.length ?? 0} an Bord · Ankunft etwa {formatTime(bord[0].an)}</span>
							{:else if u.ab && u.an}
								<span>Abfahrt {formatTime(u.ab)}{u.ab_quelle === 'zeitplan' ? ' (laut Zeitplan)' : ''} · Ankunft {formatTime(u.an)}</span>
							{:else}
								<span>Keine Abfahrtszeit bekannt</span>
							{/if}
							{#if ueberfahrtOffen === u.nr}
								<UeberfahrtForm
									{u}
									onSpeichern={async (angaben) => { await ueberfahrtSetzen(trackingApi.setUeberfahrten(convoyId, [angaben])); ueberfahrtOffen = null; }}
									onAbbrechen={() => (ueberfahrtOffen = null)}
								/>
							{/if}
						</div>
					{/each}
					{#each (convoy?.convoy_vehicles ?? []) as cv}
						{@const st = statusOf(cv)}
						{@const lvl = levelOf(cv)}
						{@const fzLabel = cv.vehicle.callsign || cv.vehicle.name}
						{@const offen = staerkeOffenFuer === cv.vehicle.id}
						<div class="vehicle-row" use:kontextmenue={() => fahrzeugEintraege(cv.vehicle.id)}>
							<div class="veh-left">
								<span class="status-dot" style="background:{statusColor(st)}"></span>
								<span class="vname">{cv.vehicle.name}</span>
								{#if cv.vehicle.callsign}<span class="tag">{cv.vehicle.callsign}</span>{/if}
								{#if anzeigePositionen.get(cv.vehicle.id)?.geschaetzt}
									<span class="live-badge geschaetzt" title="An Bord: Position nach Fahrplan geschätzt" data-testid="geschaetzt-{cv.vehicle.id}">
										{ART_ICON[anzeigePositionen.get(cv.vehicle.id)!.geschaetzt!]} geschätzt
									</span>
								{:else if $livePositions.has(cv.vehicle.id)}
									{@const vomTracker = $livePositions.get(cv.vehicle.id)?.quelle === 'tracker'}
									<span class="live-badge" class:tracker={vomTracker} title={vomTracker ? 'Position vom Fahrzeugtracker' : undefined}>
										{vomTracker ? 'TRACKER' : 'LIVE'}
									</span>
								{/if}
								{#if trackerZustand.has(cv.vehicle.id)}
									{@const tz = trackerZustand.get(cv.vehicle.id)!}
									<!-- Die Zahl nur, wenn sie zählt: ein schwacher Akku. -->
									<span data-testid="tracker-{cv.vehicle.id}">
										<TrackerZustand zustand={tz} prozent={tz.akku_niedrig} jetzt={trackerJetzt} />
									</span>
								{/if}
							</div>
							<div class="veh-right">
								<StaerkeBadge fahrzeugId={cv.vehicle.id} felder={staerkeVon(cv)} />
								<BetriebsstoffBadge fahrzeugId={cv.vehicle.id} lage={betriebsstoffVon(cv)} />
								{#if darfMelden}
									<!--
										Eigener Knopf statt eines anklickbaren Abzeichens: das
										Abzeichen steht auch im Fahrer-Link, wo es nichts zu
										klicken gibt, und eine Anzeige, die mal aufgeht und mal
										nicht, ist keine.
									-->
									<button
										class="staerke-edit"
										class:offen
										aria-expanded={offen}
										aria-label="Stärke und Betriebsstoff für {fzLabel} eintragen"
										title="Über Funk gemeldete Stärke und Betriebsstofflage für {fzLabel} eintragen"
										data-testid="staerke-edit-{cv.vehicle.id}"
										onclick={() => (staerkeOffenFuer = offen ? null : cv.vehicle.id)}
									>✎</button>
								{/if}
								<span class="status-chip" style="color:{statusSchrift(st)};border-color:{statusColor(st)}">
									{statusLabel(st)}{#if levelLabel(st, lvl)} · {levelLabel(st, lvl)}{/if}
								</span>
							</div>
						</div>
						{#if offen}
							<div class="staerke-panel">
								<StaerkeForm
									titel="Stärke {fzLabel} (Funkmeldung)"
									knopf="👥 Stärke eintragen"
									quittungstext="Stärke eingetragen"
									vorgabe={istAus(staerkeVon(cv))}
									testid="staerke-form-{cv.vehicle.id}"
									onMelden={(werte) => meldeStaerke(cv.vehicle.id, werte)}
								/>
								<!--
									Im selben Feld und nicht hinter einem zweiten Knopf: die
									Zeile trägt schon Name, Stärke, Betriebsstoff und Status,
									und ein weiteres Symbol hätte sie am Telefon gesprengt
									(e2e/fahrzeugzeile-passt-in-die-leiste.spec.ts).
								-->
								<BetriebsstoffForm
									titel="Betriebsstoff {fzLabel} (Funkmeldung)"
									knopf="⛽ Betriebsstoff eintragen"
									quittungstext="Betriebsstoff eingetragen"
									vorgabe={$vehicleBetriebsstoff.get(cv.vehicle.id) ?? betriebsstoffAus(cv)}
									stammTank={cv.vehicle.tank_capacity_l}
									stammVerbrauch={cv.vehicle.fuel_consumption_l100km}
									elektrisch={cv.vehicle.propulsion === 'electric'}
									testid="betriebsstoff-form-{cv.vehicle.id}"
									onMelden={(lage) => meldeBetriebsstoff(cv.vehicle.id, lage)}
								/>
								{#if darfUeberfahrt}
									<AnBordForm
										titel="Fähre/Autozug {fzLabel}"
										ueberfahrten={ueberfahrt.ueberfahrten}
										stand={anBord.get(cv.vehicle.id) ?? null}
										vonHand={ueberfahrt.von_hand[cv.vehicle.id]}
										testid="an-bord-form-{cv.vehicle.id}"
										onSetzen={(daten) => ueberfahrtSetzen(trackingApi.setAnBord(convoyId, cv.vehicle.id, daten))}
									/>
								{/if}
							</div>
						{/if}
					{/each}
					{#if (convoy?.convoy_vehicles ?? []).length === 0}
						<p class="hint">Keine Fahrzeuge im Verband</p>
					{/if}
				</div>

			{:else if activeTab === 'status'}
				<!-- Mein Status: Kurz-Stati zur Kommunikation mit der Konvoiführung -->
				<div class="section">
					<div class="section-title">Mein Status</div>
					{#if myVehicleId && (myStatus === 'technical_halt' || myStatus === 'breakdown')}
						<p class="alarm-quittung" class:offen={!myQuittung} data-testid="alarm-quittung">
							{#if myQuittung}
								✓ Von der Führung quittiert: {myQuittung.von}, {formatTime(myQuittung.at)}
							{:else}
								Noch nicht von der Führung quittiert.
							{/if}
						</p>
					{/if}
					{#if !myVehicleId}
						<p class="hint">Wähle oben unter „Meine Position“ ein Fahrzeug, um deinen Status zu melden.</p>
					{:else}
						<div class="status-grid">
							{#each ['planned', 'en_route', 'arrived'] as st}
								<button
									class="status-btn"
									class:active={myStatus === st}
									style="--c:{statusColor(st)}"
									onclick={() => chooseStatus(st)}
								>
									<span class="sb-icon">{STATUS_ICONS[st]}</span>{STATUS_LABELS[st]}
								</button>
							{/each}
							<button
								class="status-btn wide"
								class:active={myStatus === 'technical_halt'}
								class:expanded={pendingStatus === 'technical_halt'}
								style="--c:{statusColor('technical_halt')}"
								onclick={() => chooseStatus('technical_halt')}
							>
								<span class="sb-icon">{STATUS_ICONS.technical_halt}</span>Technischen Halt anfordern
							</button>
							{#if pendingStatus === 'technical_halt'}
								<div class="sub-panel">
									<div class="sub-label">Dringlichkeit wählen</div>
									{#each Object.entries(HALT_LEVEL_LABELS) as [val, label]}
										<button class="sub-btn lvl-{val}" onclick={() => confirmPending(val)}>{label}</button>
									{/each}
									<input class="note-input" placeholder="Grund (optional, z. B. Bio-Pause)" bind:value={pendingNote} maxlength="200" />
								</div>
							{/if}
							<button
								class="status-btn wide"
								class:active={myStatus === 'breakdown'}
								class:expanded={pendingStatus === 'breakdown'}
								style="--c:{statusColor('breakdown')}"
								onclick={() => chooseStatus('breakdown')}
							>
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
						{#if darfMelden}
							<!--
								Dieselbe Eingabe wie im Fahrer-Link — wer die Ansicht
								angemeldet offen hat, sitzt genauso in einem Fahrzeug.
								`#key`, damit ein Wechsel des Fahrzeugs die Felder neu
								aus dessen Meldung füllt statt die alten Zahlen zu behalten.
							-->
							{#key myVehicleId}
								<StaerkeForm
									vorgabe={meineStaerke}
									testid="staerke-form-eigen"
									onMelden={(werte) => meldeStaerke(myVehicleId, werte)}
								/>
							{/key}
						{/if}
					{/if}
				</div>

				<!-- Meldungen: eingehende TH-/Ausfall-Anforderungen für die Konvoiführung -->
				<div class="section">
					<div class="section-title">
						Meldungen
						{#if activeAlerts.length > 0}
							<button class="link-btn" onclick={acknowledgeAllAlerts}>Alle quittieren</button>
						{/if}
					</div>
					<AlarmEinstellungen />
					{#if $trackingAlerts.length === 0}
						<p class="hint">Keine aktiven Meldungen.</p>
					{:else}
						{#each $trackingAlerts as a (a.id)}
							<div class="alert-row" class:ack={a.acknowledged} class:breakdown={a.alert_type === 'breakdown'}>
								<div class="alert-main">
									<span class="alert-icon">{STATUS_ICONS[a.alert_type]}</span>
									<div class="alert-text">
										<strong>{a.vehicle_label ?? 'Fahrzeug'}</strong>
										<span class="alert-kind">
											{a.alert_type === 'breakdown' ? 'Ausfall/Störung' : 'Techn. Halt'}{#if levelLabel(a.alert_type, a.level)} · {levelLabel(a.alert_type, a.level)}{/if}
										</span>
										{#if a.note}<span class="alert-note">„{a.note}“</span>{/if}
										<span class="alert-time">{formatTime(a.ts)}</span>
										{#if a.quittiert_von}<span class="alert-time">Quittiert von {a.quittiert_von}</span>{/if}
									</div>
								</div>
								<div class="alert-actions">
									{#if !a.acknowledged}
										<button class="link-btn" onclick={() => acknowledgeAlert(a.id)}>Quittieren</button>
									{/if}
									<button class="link-btn dim" onclick={() => dismissAlert(a.id)} aria-label="Entfernen">✕</button>
								</div>
							</div>
						{/each}
					{/if}
				</div>

			{:else if activeTab === 'zeitplan'}
				<div class="section">
					{#if prognose}
						{#if prognoseMin === null}
							<div class="delay-banner ontime" data-testid="prognose-banner">✓ Ziel erreicht</div>
						{:else}
							<div class="delay-banner" data-testid="prognose-banner" class:late={prognoseMin > 2} class:early={prognoseMin < -2} class:ontime={Math.abs(prognoseMin) <= 2}>
								{#if prognoseMin > 2}⚠ Konvoi ca. {prognoseMin} Min hinter Plan
								{:else if prognoseMin < -2}⏩ Konvoi ca. {Math.abs(prognoseMin)} Min vor Plan
								{:else}✓ Konvoi im Plan{/if}
							</div>
						{/if}
						{@const alter = Math.max(0, Math.floor((meldungsUhr - prognose.stand) / 60_000))}
						<p class="hint" data-testid="prognose-stand">
							Spitze: {marschfolge.find((f) => f.id === prognose?.spitzeId)?.name ?? 'Fahrzeug'} · {#if prognose.geschaetzt}auf See, geschätzt nach Fahrplan{:else}Stand {alter < 1 ? 'gerade eben' : `vor ${alter} min`}{/if}
						</p>
					{:else}
						<p class="hint">Live-Prognose, sobald ein Fahrzeug auf der Route seine Position sendet.</p>
					{/if}
					<table class="schedule-table">
						<thead><tr><th>Wegpunkt</th><th>Plan</th><th>Prognose</th></tr></thead>
						<tbody>
							{#each (convoy?.waypoints ?? []) as wp}
								<tr>
									<td>{wp.name}</td>
									<td>{formatTime(wp.planned_arrival)}</td>
									<td>{@render ankunft(prognoseVon.get(wp.id))}</td>
								</tr>
							{/each}
							{#if zielPrognose}
								<tr>
									<td>{zielPrognose.name}</td>
									<td>{formatTime(route?.planned_arrival ?? null)}</td>
									<td>{@render ankunft(zielPrognose)}</td>
								</tr>
							{/if}
						</tbody>
					</table>
				</div>
			{/if}
		</div>
	</aside>

	<!-- Map -->
	<main class="map-area" class:cursor-crosshair={manualMode && transmitting}>
		{#if manualMode && transmitting}
			<div class="map-hint-bar">Tippe auf die Karte um Position zu senden</div>
		{/if}

		<!-- Connectivity banner: offline (poor signal) / back-online toast -->
		{#if offline}
			<div class="net-banner offline" role="status">
				<span class="nb-icon">📡</span>
				<div class="nb-text">
					<strong>Du bist offline</strong>
					<span>Deine Position wird auf der Karte angezeigt, aber nicht übertragen.</span>
				</div>
			</div>
		{:else if backOnline}
			<div class="net-banner online" role="status">
				<span class="nb-icon">✓</span>
				<div class="nb-text">
					<strong>Wieder online</strong>
					<span>Deine Position wird wieder übertragen.</span>
				</div>
			</div>
		{/if}

		<!-- In-app alert banner (TH / Ausfall) -->
		{#if activeAlerts.length > 0}
			{@const a = activeAlerts[0]}
			<div class="alert-banner" class:breakdown={a.alert_type === 'breakdown'} class:with-net={offline || backOnline}>
				<span class="ab-icon">{STATUS_ICONS[a.alert_type]}</span>
				<div class="ab-text">
					<strong>{a.vehicle_label ?? 'Fahrzeug'}</strong>
					· {a.alert_type === 'breakdown' ? 'Ausfall/Störung' : 'Technischer Halt angefordert'}{#if levelLabel(a.alert_type, a.level)} ({levelLabel(a.alert_type, a.level)}){/if}
					{#if a.note}<div class="ab-note">„{a.note}“</div>{/if}
				</div>
				<button class="ab-btn" onclick={() => { activeTab = 'status'; sidebarOpen = true; }}>Anzeigen</button>
				<button class="ab-btn dim" onclick={() => acknowledgeAlert(a.id)} aria-label="Quittieren">✕</button>
			</div>
		{/if}

		<!-- Abriss und Funkstille: unter TH/Ausfall, über den Wegpunkt-Ansagen -->
		{#if sichtbareMeldungen.length > 0 && activeAlerts.length === 0}
			{@const m = sichtbareMeldungen[0]}
			{@const vm = vordermaenner.get(m.id)}
			<div class="alert-banner {m.art}" class:with-net={offline || backOnline} data-testid="{m.art}-banner" role="alert">
				<span class="ab-icon">{m.art === 'abriss' ? '⛓️‍💥' : m.art === 'faehre' ? '⛴' : '📵'}</span>
				<div class="ab-text">
					{#if m.art === 'abriss'}
						<strong>Abriss: {vehicleNames.get(m.id) ?? 'Fahrzeug'}</strong>
						{#if vm?.abstandM != null} · {formatDistance(vm.abstandM)} hinter {vm.name}{/if}
					{:else if m.art === 'faehre'}
						<strong>Überfahrt überfällig: {vehicleNames.get(m.id) ?? 'Fahrzeug'}</strong>
						· kein Signal seit der Ankunft {formatTime(new Date(m.seit).toISOString())}
					{:else}
						<strong>Funkstille: {vehicleNames.get(m.id) ?? 'Fahrzeug'}</strong>
						· keine Position, zuletzt {Math.round(m.kmh ?? 0)} km/h
					{/if}
					<div class="ab-note">seit {minutenSeit(m.seit)} min{#if sichtbareMeldungen.length > 1} · {sichtbareMeldungen.length - 1} weitere{/if}</div>
				</div>
				<button class="ab-btn" onclick={() => mapView?.showVehicle(m.id)}>{m.art === 'funkstille' ? 'Letzte Position' : 'Zeigen'}</button>
				<button class="ab-btn dim" onclick={() => (ausgeblendet = new Set([...ausgeblendet, meldungsKey(m)]))} aria-label="Ausblenden">✕</button>
			</div>
		{/if}

		<!-- Route-point announcement (Leitstellenwechsel / Wegpunkt erreicht) -->
		{#if pointEvent && activeAlerts.length === 0 && sichtbareMeldungen.length === 0}
			<div class="point-banner" class:with-net={offline || backOnline} class:done={pointEventDone}>
				<span class="ab-icon">{pointEvent.kind === 'kanalwechsel' ? '📡' : '📍'}</span>
				<div class="ab-text">
					<strong>{pointEvent.label}</strong>
					{#if pointEvent.detail}<div class="ab-note">{pointEvent.detail}</div>{/if}
					{#if progress && progress.count > 1}
						<div class="ab-note">{pointEventDone ? '✓ Alle Fahrzeuge passiert' : `${pointEventPassed}/${progress.count} Fahrzeuge passiert`}</div>
					{/if}
				</div>
				<button class="ab-btn dim" onclick={() => (pointEvent = null)} aria-label="Schließen">✕</button>
			</div>
		{/if}

		<!-- Next upcoming route point (Wegpunkt / Leitstellenwechsel) -->
		{#if nextPoint && !pointEvent && activeAlerts.length === 0 && sichtbareMeldungen.length === 0}
			<div class="next-point" class:with-net={offline || backOnline}>
				<span class="np-icon">{nextPoint.point.kind === 'kanalwechsel' ? '📡' : '📍'}</span>
				<span class="np-text">In {formatDistance(nextPoint.aheadM)}: {nextPoint.point.label}</span>
			</div>
		{/if}

		{#if fahrtAn}<FahrtHinweis />{/if}

		<div class="map-controls" class:offen={kartenKnoepfeOffen} use:kartenKnoepfeSchliessen>
			<button
				class="ctrl-more"
				class:folgt={followMyVehicle || headingUp}
				onclick={() => (kartenKnoepfeOffen = !kartenKnoepfeOffen)}
				aria-expanded={kartenKnoepfeOffen}
				aria-label={kartenKnoepfeOffen ? 'Kartenknöpfe schließen' : 'Kartenknöpfe'}
				title={followMyVehicle ? 'Karte folgt dem Fahrzeug' : headingUp ? 'Karte in Fahrtrichtung' : 'Kartenknöpfe'}
			>{kartenKnoepfeOffen ? '✕' : '⋯'}</button>
			{#if fullscreenSupported}
				<button class="map-ctrl-btn" class:active={isFullscreen} onclick={toggleFullscreen} title={isFullscreen ? 'Vollbild verlassen' : 'Vollbild – gesamten Bildschirm nutzen'} aria-label={isFullscreen ? 'Vollbild aus' : 'Vollbild'}>
					<span aria-hidden="true">{isFullscreen ? '🔳' : '⛶'}</span><span class="ctrl-text">{isFullscreen ? 'Vollbild aus' : 'Vollbild'}</span>
				</button>
			{/if}
			{#if routeGeojson}
				<button
					class="map-ctrl-btn"
					onclick={async () => { await ansichtFreigeben(); mapView?.showRoute(); }}
					title="Gesamte Route anzeigen"
					aria-label="Route"
				>
					<span aria-hidden="true">🗺️</span><span class="ctrl-text">Route</span>
				</button>
			{/if}
			{#if $livePositions.size > 0}
				<button
					class="map-ctrl-btn"
					onclick={async () => { await ansichtFreigeben(); mapView?.showConvoy(); }}
					title="Auf alle Fahrzeuge des Konvois zoomen"
					aria-label="Konvoi"
				>
					<span aria-hidden="true">🚐</span><span class="ctrl-text">Konvoi</span>
				</button>
			{/if}
			{#if fahrtKnopf}
				<button
					class="map-ctrl-btn"
					class:active={zeigeFahrt}
					onclick={fahrtUmschalten}
					title={zeigeFahrt ? 'Gefahrene Strecke ausblenden' : 'Gefahrene Strecke neben der geplanten Route zeigen'}
					aria-label="Gefahrene Strecke"
					aria-pressed={zeigeFahrt}
				>
					<span aria-hidden="true">🛣️</span><span class="ctrl-text">Gefahrene Strecke</span>
				</button>
			{/if}
			<button class="map-ctrl-btn" onclick={() => { headingUp = false; mapView?.resetNorth(); }} title="Nach Norden ausrichten" aria-label="Norden">
				<span aria-hidden="true">🧭</span><span class="ctrl-text">Norden</span>
			</button>
			{#if myVehicleId && $livePositions.has(myVehicleId)}
				<button
					class="map-ctrl-btn"
					class:active={headingUp}
					onclick={() => { headingUp = !headingUp; if (headingUp) followMyVehicle = true; }}
					title="Karte in Fahrtrichtung ausrichten"
					aria-label="Fahrtrichtung"
				>
					<span aria-hidden="true">{headingUp ? '🧭' : '⬆️'}</span><span class="ctrl-text">Fahrtrichtung</span>
				</button>
				<button
					class="map-ctrl-btn"
					class:active={followMyVehicle}
					onclick={() => (followMyVehicle = !followMyVehicle)}
					title={followMyVehicle ? 'Folgen beenden' : 'Karte auf mein Fahrzeug locken'}
					aria-label={followMyVehicle ? 'Folgt Fahrzeug' : 'Mein Fahrzeug'}
				>
					<span aria-hidden="true">{followMyVehicle ? '🔒' : '🎯'}</span><span class="ctrl-text">{followMyVehicle ? 'Folgt Fahrzeug' : 'Mein Fahrzeug'}</span>
				</button>
			{/if}
		</div>
		<MapView
			bind:this={mapView}
			onKontextmenue={kartenMenue}
			startPoint={convoy?.start_point}
			endPoint={convoy?.end_point}
			waypoints={convoy?.waypoints ?? []}
			{haltVermerke}
			routeGeojson={routeGeojson}
			{routeAnzeige}
			fahrtGeojson={fahrtGeojson}
			fahrtPlanGeojson={fahrtPlanGeojson}
			livePositions={anzeigePositionen}
			vehicleNames={vehicleNames}
			vehicleColors={vehicleColors}
			vehicleInfo={vehicleInfo}
			headingUp={headingUp}
			focusVehicleId={myVehicleId || null}
			followVehicleId={followMyVehicle ? myVehicleId : null}
			onFollowEnd={() => { followMyVehicle = false; headingUp = false; }}
			clickEnabled={manualMode && transmitting}
			onMapClick={handleMapTap}
			onMapMove={(lat, lon) => (mapCenter = [lat, lon])}
		/>
	</main>
</div>

{#if verbindungOffen}
	<VerbindungsprotokollDialog {convoyId} vehicleId={verbindungOffen.vehicleId} onClose={() => (verbindungOffen = null)} />
{/if}

<style>
	:global(body) { margin: 0; font-family: system-ui, sans-serif; }
	.app { display: flex; height: 100vh; height: 100dvh; overflow: hidden; }

	/* Sidebar */
	.sidebar { width: 320px; min-width: 280px; background: var(--sidebar-bg); color: var(--text-1); display: flex; flex-direction: column; overflow: hidden; transition: width .2s ease, min-width .2s ease; }
	/* Collapsed rail (desktop/tablet): hide the sidebar to free the map. */
	.sidebar.collapsed { width: 0; min-width: 0; border-right: none; }
	.rail-open { position: absolute; top: 50%; left: 0; transform: translateY(-50%); z-index: 30; background: var(--color-primary); color: #fff; border: none; width: 26px; height: 52px; border-radius: 0 10px 10px 0; cursor: pointer; font-size: 1.1rem; box-shadow: 2px 0 8px rgba(0,0,0,.35); }
	.sidebar-header { display: flex; justify-content: space-between; align-items: flex-start; padding: 1rem; border-bottom: 1px solid var(--border); background: var(--sidebar-bg); }
	.logo-wrap { flex: 1; min-width: 0; }
	.logo { font-size: 1rem; font-weight: 700; }
	.convoy-name { font-size: var(--text-xs); color: var(--text-2); margin-top: .25rem; }
	.org-name { font-size: var(--text-xs); color: var(--text-muted); margin-top: .1rem; }
	.header-right { display: flex; flex-direction: column; align-items: flex-end; gap: .4rem; flex-shrink: 0; }
	.collapse-btn { background: var(--surface-2); color: var(--text-2); border: 1px solid var(--border); border-radius: 6px; width: 26px; height: 22px; cursor: pointer; line-height: 1; font-size: 1rem; }
	.collapse-btn:hover { color: var(--text-1); }

	/* Error bar */
	.error-bar { background: var(--color-primary-hover); color: white; padding: .4rem .75rem; font-size: var(--text-xs); margin: 0; display: flex; justify-content: space-between; align-items: flex-start; gap: .5rem; flex-shrink: 0; word-break: break-word; }
	.error-bar span { flex: 1; }
	.error-bar button { background: none; border: none; color: white; cursor: pointer; font-size: 1rem; flex-shrink: 0; line-height: 1; padding: 0; }
	.error-bar button.retry { font-size: var(--text-xs); text-decoration: underline; white-space: nowrap; }
	.error-bar button.retry:disabled { opacity: .6; cursor: default; }

	/* Position block */
	.position-block { padding: .75rem 1rem; border-bottom: 1px solid var(--border); display: flex; flex-direction: column; gap: .5rem; flex-shrink: 0; }
	.position-label { font-size: var(--text-xs); text-transform: uppercase; letter-spacing: .06em; color: var(--text-muted); }
	.position-block select { width: 100%; padding: .5rem; border-radius: 6px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-1); font-size: var(--text-sm); }
	.position-block select:disabled { opacity: .6; }

	.btn-primary { width: 100%; padding: .5rem 1rem; background: var(--color-primary); color: white; border: none; border-radius: 6px; font-weight: 600; cursor: pointer; font-size: var(--text-sm); }
	.btn-primary:disabled { opacity: .5; cursor: not-allowed; }
	.btn-primary:hover:not(:disabled) { background: var(--color-primary-hover); }
	.btn-stop { width: 100%; padding: .5rem 1rem; background: rgba(226,61,40,.3); border: 1px solid var(--color-primary); color: var(--text-1); border-radius: 6px; font-weight: 600; cursor: pointer; font-size: var(--text-sm); }

	.hint { font-size: var(--text-xs); color: var(--text-muted); font-style: italic; margin: 0; line-height: 1.4; }
	.hint.hint-active { color: var(--hinweis-gelb); font-style: normal; }

	/* Tabs */
	.tabs { display: flex; overflow-x: auto; scrollbar-width: none; border-bottom: 1px solid var(--border); padding: .25rem .5rem; gap: .25rem; flex-shrink: 0; }
	.tabs::-webkit-scrollbar { display: none; }
	.tab { flex: 0 0 auto; padding: .5rem .75rem; background: none; border: none; color: var(--text-2); font-size: var(--text-sm); cursor: pointer; white-space: nowrap; border-radius: 4px; display: inline-flex; align-items: center; gap: .35rem; }
	.tab.active { color: var(--text-1); background: var(--surface-2); font-weight: 600; }
	.gruppen { padding: .6rem 1rem; border-bottom: 1px solid var(--border); display: grid; gap: .4rem; }
	.gruppen-knoepfe { display: flex; flex-wrap: wrap; gap: .4rem; }
	.gruppe { position: relative; min-height: 40px; max-width: 100%; padding: .4rem .8rem; border: 1px solid var(--border); border-radius: 8px; background: none; color: var(--text-2); font-size: var(--text-sm); cursor: pointer; }
	.gruppe.aktiv { border-color: var(--marke-schrift); color: var(--marke-schrift); font-weight: 600; cursor: default; }
	.gruppe:disabled { color: var(--text-muted); border-style: dashed; cursor: not-allowed; }
	.gruppe-name { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
	.gruppen-punkt { position: absolute; top: -4px; right: -4px; width: 11px; height: 11px; border-radius: 50%; background: #E23D28; border: 2px solid var(--sidebar-bg); box-sizing: border-box; }
	.tab-badge { background: #E23D28; color: #fff; border-radius: 999px; font-size: 10px; font-weight: 700; min-width: 16px; height: 16px; padding: 0 4px; display: inline-flex; align-items: center; justify-content: center; }

	/* Tab content */
	.tab-content { flex: 1; overflow-y: auto; padding: .75rem 1rem; }
	.section { margin-bottom: 1rem; }
	.section-title { font-size: var(--text-xs); text-transform: uppercase; letter-spacing: .06em; color: var(--text-muted); margin-bottom: .5rem; display: flex; align-items: center; justify-content: space-between; }
	.link-btn { background: none; border: none; color: var(--marke-schrift); font-size: var(--text-xs); cursor: pointer; padding: 0 .15rem; }
	.link-btn.dim { color: var(--text-muted); }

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
	.verbandsstaerke { display: flex; align-items: baseline; gap: .45rem; padding: .3rem 0 .5rem; border-bottom: 1px solid var(--border); font-size: .8rem; }
	.vs-label { color: var(--text-muted); }
	.vs-wert { font-weight: 700; font-variant-numeric: tabular-nums; }
	.vs-offen { margin-left: auto; color: var(--text-muted); font-size: .75rem; }
	/* Stärke nachtragen: unauffällig, bis man sie braucht — die Liste ist
	   zuerst eine Lage und erst danach ein Formular. */
	.staerke-edit { background: none; border: none; color: var(--text-muted); cursor: pointer; padding: 0 .15rem; font-size: .8rem; line-height: 1; border-radius: 4px; }
	.staerke-edit:hover, .staerke-edit.offen { color: var(--marke-schrift); background: var(--bg-hover, rgba(255,255,255,.06)); }
	.staerke-panel { padding: 0 0 .5rem; border-bottom: 1px solid var(--border); }
	.veh-left { display: flex; flex-wrap: wrap; align-items: center; gap: .15rem .3rem; flex: 1 1 auto; min-width: 0; }
	.status-dot { width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }
	.vname { font-size: var(--text-sm); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
	.tag { display: inline-block; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding: .05rem .3rem; background: var(--surface-2); border-radius: 3px; font-size: var(--text-xs); flex-shrink: 0; color: var(--text-2); }
	.live-badge { background: #1b7a43; color: white; border-radius: 3px; padding: .05rem .3rem; font-size: var(--text-xs); font-weight: 700; flex-shrink: 0; animation: live 1.5s infinite; }
	.live-badge.geschaetzt { background: none; border: 1px dashed currentColor; color: var(--hinweis-blau); animation: none; }
	.ueberfahrt { display: flex; flex-direction: column; gap: .15rem; padding: .4rem 0; border-bottom: 1px solid var(--border); font-size: .8rem; color: var(--text-1); }
	.ue-kopf { display: flex; justify-content: space-between; gap: .5rem; }
	.live-badge.tracker { background: #1f6f8b; animation: none; }
	.status-chip { font-size: var(--text-xs); font-weight: 600; padding: .15rem .4rem; border: 1.5px solid; border-radius: 999px; white-space: nowrap; flex-shrink: 0; }

	/* Quittung der Führung für den eigenen Alarm */
	.alarm-quittung { margin: 0 0 .6rem; font-size: .85rem; color: var(--hinweis-gruen); }
	.alarm-quittung.offen { color: var(--hinweis-gelb); }

	/* Status tab — Mein Status */
	.status-grid { display: flex; flex-wrap: wrap; gap: .5rem; }
	.status-btn { flex: 1 1 calc(33% - .5rem); display: flex; flex-direction: column; align-items: center; gap: .25rem; padding: .6rem .4rem; background: var(--surface-2); color: var(--text-1); border: 2px solid var(--border); border-radius: 8px; cursor: pointer; font-size: var(--text-sm); font-weight: 600; text-align: center; }
	.status-btn.wide { flex-basis: 100%; flex-direction: row; justify-content: center; }
	.status-btn .sb-icon { color: var(--c); font-size: 1.1rem; }
	.status-btn:hover { border-color: var(--c); }
	.status-btn.active { border-color: var(--c); background: color-mix(in srgb, var(--c) 18%, var(--surface-2)); box-shadow: inset 0 0 0 1px var(--c); }
	.status-btn.expanded { border-color: var(--c); }
	.sub-panel { flex-basis: 100%; display: flex; flex-direction: column; gap: .4rem; padding: .6rem; background: var(--surface-2); border: 1px solid var(--border); border-radius: 8px; }
	.sub-label { font-size: var(--text-xs); color: var(--text-muted); }
	.sub-btn { padding: .5rem; border: none; border-radius: 6px; cursor: pointer; font-weight: 600; font-size: var(--text-sm); color: #1a1a1a; }
	.sub-btn.lvl-standard { background: #f7dc6f; }
	.sub-btn.lvl-dringend { background: #f1c40f; }
	.sub-btn.lvl-sehr_dringend { background: #e67e22; color: #fff; }
	.sub-btn.break-limited { background: #e67e22; color: #fff; }
	.sub-btn.break-total { background: #E23D28; color: #fff; }
	.note-input { padding: .45rem .5rem; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-1, var(--sidebar-bg)); color: var(--text-1); font-size: var(--text-sm); }

	/* Status tab — Meldungen */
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
	.alert-actions { display: flex; flex-direction: column; align-items: flex-end; gap: .2rem; flex-shrink: 0; }

	/* Schedule table */
	.schedule-table { width: 100%; border-collapse: collapse; font-size: var(--text-sm); }
	.schedule-table th, .schedule-table td { padding: .5rem; text-align: left; border-bottom: 1px solid var(--border); }
	.schedule-table th { color: var(--text-muted); font-size: var(--text-xs); text-transform: uppercase; letter-spacing: .04em; }
	.delay-banner { padding: .5rem .75rem; border-radius: 8px; font-size: var(--text-sm); font-weight: 600; margin-bottom: .6rem; }
	.delay-banner.late { background: rgba(226,61,40,.18); color: var(--hinweis-rot); }
	.delay-banner.early { background: rgba(52,152,219,.18); color: var(--hinweis-blau); }
	.delay-banner.ontime { background: rgba(39,174,96,.18); color: var(--hinweis-gruen); }
	.eta.late { color: var(--hinweis-rot); }
	.eta.early { color: var(--hinweis-blau); }
	.eta.ontime { color: var(--hinweis-gruen); }

	/* Map */
	.map-area { flex: 1; position: relative; }
	.map-area.cursor-crosshair :global(.maplibregl-canvas) { cursor: crosshair; }
	.map-hint-bar { position: absolute; top: 1rem; left: 50%; transform: translateX(-50%); z-index: 10; background: rgba(15,27,36,.9); color: white; padding: .5rem 1.2rem; border-radius: 20px; font-size: var(--text-sm); pointer-events: none; white-space: nowrap; }

	/* Map control buttons (Route / Mein Fahrzeug) */
	.map-controls { position: absolute; right: .75rem; bottom: calc(.75rem + env(safe-area-inset-bottom, 0px)); z-index: 10; display: flex; flex-direction: column; align-items: flex-end; gap: .5rem; max-width: calc(100% - 1.5rem); }
	.map-ctrl-btn { display: flex; align-items: center; gap: .4rem; background: var(--color-primary); color: white; border: none; padding: .55rem .9rem; border-radius: 22px; font-size: var(--text-sm); font-weight: 600; cursor: pointer; box-shadow: 0 2px 8px rgba(0,0,0,.35); white-space: nowrap; }
	.map-ctrl-btn:hover { background: var(--color-primary-hover); }
	.map-ctrl-btn.active { background: var(--gruen-flaeche); }
	.map-ctrl-btn.active:hover { background: var(--gruen-flaeche-hover); }

	/* In-app alert banner (map overlay) */
	.alert-banner { position: absolute; top: .75rem; left: 50%; transform: translateX(-50%); z-index: 20; display: flex; align-items: center; gap: .6rem; max-width: min(640px, calc(100% - 1.5rem)); padding: .6rem .8rem; border-radius: 12px; background: #f1c40f; color: #1a1a1a; box-shadow: 0 4px 16px rgba(0,0,0,.4); animation: alert-in .25s ease; }
	.alert-banner.breakdown { background: #E23D28; color: #fff; animation: alert-in .25s ease, flash 1s ease-in-out infinite alternate; }
	.ab-icon { font-size: 1.3rem; flex-shrink: 0; }
	.ab-text { font-size: var(--text-sm); min-width: 0; line-height: 1.3; }
	.ab-note { font-style: italic; font-size: var(--text-xs); }
	.ab-btn { background: rgba(0,0,0,.15); color: inherit; border: none; border-radius: 6px; padding: .35rem .6rem; font-weight: 600; cursor: pointer; font-size: var(--text-sm); flex-shrink: 0; }
	.alert-banner.breakdown .ab-btn { background: rgba(255,255,255,.25); }
	.alert-banner.abriss, .alert-banner.funkstille { background: #e67e22; color: #fff; }
	.alert-banner.funkstille { background: #8e44ad; }
	.alert-banner.faehre { background: #1f5f8b; color: #fff; }
	.alert-banner.faehre .ab-btn { background: rgba(255,255,255,.25); }
	.alert-banner.faehre .ab-btn.dim { background: transparent; }
	.alert-banner.abriss .ab-btn, .alert-banner.funkstille .ab-btn { background: rgba(255,255,255,.25); }
	.alert-banner.abriss .ab-btn.dim, .alert-banner.funkstille .ab-btn.dim { background: transparent; }
	.ab-btn.dim { background: transparent; }
	@keyframes alert-in { from { opacity: 0; transform: translate(-50%, -8px); } to { opacity: 1; transform: translate(-50%, 0); } }
	@keyframes flash { from { box-shadow: 0 4px 16px rgba(0,0,0,.4); } to { box-shadow: 0 0 0 4px rgba(226,61,40,.5), 0 4px 16px rgba(0,0,0,.4); } }

	/* Route-point announcement banner (Leitstellenwechsel / Wegpunkt) */
	.point-banner { position: absolute; top: .75rem; left: 50%; transform: translateX(-50%); z-index: 18; display: flex; align-items: center; gap: .6rem; max-width: min(640px, calc(100% - 1.5rem)); padding: .6rem .8rem; border-radius: 12px; background: #3498db; color: #fff; box-shadow: 0 4px 16px rgba(0,0,0,.4); animation: alert-in .25s ease; }
	.point-banner.done { background: var(--gruen-flaeche); }
	.point-banner.with-net { top: calc(.75rem + 3.6rem); }

	/* Next-upcoming-point pill */
	.next-point { position: absolute; top: .75rem; left: 50%; transform: translateX(-50%); z-index: 15; display: flex; align-items: center; gap: .45rem; max-width: min(560px, calc(100% - 1.5rem)); padding: .4rem .8rem; border-radius: 18px; background: rgba(15,27,36,.88); color: #fff; font-size: var(--text-sm); box-shadow: 0 2px 10px rgba(0,0,0,.35); pointer-events: none; }
	.next-point.with-net { top: calc(.75rem + 3.6rem); }
	.np-icon { flex-shrink: 0; }
	.np-text { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

	/* Connectivity banner (offline / back-online) */
	.net-banner { position: absolute; top: .75rem; left: 50%; transform: translateX(-50%); z-index: 19; display: flex; align-items: center; gap: .55rem; max-width: min(560px, calc(100% - 1.5rem)); padding: .55rem .8rem; border-radius: 12px; box-shadow: 0 4px 16px rgba(0,0,0,.4); animation: alert-in .25s ease; }
	.net-banner.offline { background: #4a5568; color: #fff; }
	.net-banner.online { background: var(--gruen-flaeche); color: #fff; }
	.nb-icon { font-size: 1.2rem; flex-shrink: 0; }
	.net-banner.offline .nb-icon { animation: pulse 1.5s infinite; }
	.nb-text { display: flex; flex-direction: column; line-height: 1.3; min-width: 0; }
	.nb-text strong { font-size: var(--text-sm); }
	.nb-text span { font-size: var(--text-xs); opacity: .9; }
	/* When a connectivity banner is visible, nudge the alert banner below it. */
	.alert-banner.with-net { top: calc(.75rem + 3.6rem); }

	/* Mobile topbar */
	.topbar { display: none; }
	.sidebar-backdrop { display: none; }

	/* Nur die Fläche pulsiert, die Schrift bleibt durchgehend lesbar. */
	@keyframes live { 50% { background: #14532d; } }
	@keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: .4; } }

	/* Phone & landscape: slide-out sidebar + topbar.
	   Triggered by a narrow viewport OR a short landscape one (phones/tablets held
	   sideways) so the map gets the full screen and the menu is collapsible. */
	@media (max-width: 700px), (orientation: landscape) and (max-height: 600px) {
		.topbar { display: flex; align-items: center; gap: .75rem; padding: .75rem 1rem; background: var(--sidebar-bg); color: var(--text-1); border-bottom: 1px solid var(--border); position: fixed; top: 0; left: 0; right: 0; z-index: 50; height: 48px; box-sizing: border-box; }
		.hamburger { position: relative; background: none; border: none; color: var(--text-1); font-size: 1.3rem; cursor: pointer; padding: 0; }
		.topbar-name { flex: 1; font-size: var(--text-sm); font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
		.topbar .topbar-live { margin-left: auto; display: flex; align-items: center; }

		.app { flex-direction: column; padding-top: 48px; }
		/* Breite der Schublade: `min(400px, 90vw)`. 320 px waren an einem
		   heutigen Telefon zu wenig — eine Fahrzeugzeile trägt Name,
		   Funkrufname, Sonderfunktion, „LIVE", Stärke und Status, und die
		   Leiste ist die Arbeitsfläche, nicht die Karte dahinter. Der
		   sichtbare Rest bleibt breit genug, um die Schublade durch Tippen
		   auf den Hintergrund wieder zu schließen. */
		.sidebar { position: fixed; top: 48px; left: 0; bottom: 0; z-index: 40; transform: translateX(-100%); transition: transform .25s ease; width: min(400px, 90vw); min-width: 0; overflow-y: hidden; }
		.sidebar.open { transform: translateX(0); box-shadow: 4px 0 24px rgba(0,0,0,.5); }
		/* The slide-out drawer ignores the desktop collapse state. */
		.sidebar.collapsed { transform: translateX(-100%); }
		.sidebar.collapsed.open { transform: translateX(0); }
		.rail-open { display: none; }
		.collapse-btn { display: none; }
		.sidebar-backdrop { display: block; position: fixed; inset: 0; top: 48px; background: rgba(0,0,0,.4); z-index: 39; border: none; cursor: pointer; }
		.map-area { flex: 1; }
		.net-banner { top: calc(48px + .5rem); }
		.alert-banner { top: calc(48px + .5rem); }
		.alert-banner.with-net { top: calc(48px + .5rem + 3.6rem); }
		.point-banner { top: calc(48px + .5rem); }
		.point-banner.with-net { top: calc(48px + .5rem + 3.6rem); }
		.next-point { top: calc(48px + .5rem); }
		.next-point.with-net { top: calc(48px + .5rem + 3.6rem); }

		/* Kopf der Schublade: Das Logo in voller Breite stand am Telefon über
		   allem, was im Einsatz gebraucht wird (Konvoistatus, eigenes Fahrzeug,
		   Liste); Name und Organisation darunter bleiben. */
		.sidebar-header { padding: .5rem .75rem; }
		.logo-wrap :global(img) { max-width: 150px; }
	}

	/* Telefon im Hochformat: Die Kartenknöpfe sind runde Symbole statt Pillen
	   mit Text. Sechs Pillen untereinander deckten ein Drittel der Karte zu und
	   lagen auf dem Kartenhinweis (OSM-Nennung). Der Text steht weiter in
	   `title` und `aria-label`. Quer bleibt die Zeile mit Text (unten). */
	/* Telefon im Hochformat: Die Kartenknöpfe stehen hinter „⋯". Sechs Pillen
	   untereinander deckten ein Drittel der Karte zu und lagen auf der
	   OSM-Nennung; nur als Symbole waren sie rätselhaft. Aufgeklappt sind es
	   wieder Pillen mit Text. Quer bleibt die Zeile, die immer zu sehen ist. */
	.ctrl-more { display: none; }
	@media (max-width: 700px) and (orientation: portrait) {
		/* 4rem: Die OSM-Nennung ist hochkant zweizeilig. */
		.map-controls { bottom: calc(4rem + env(safe-area-inset-bottom, 0px)); gap: .45rem; flex-direction: column-reverse; }
		.map-controls:not(.offen) .map-ctrl-btn { display: none; }
		.ctrl-more {
			display: flex; align-items: center; justify-content: center; position: relative;
			width: 48px; height: 48px; border-radius: 50%; border: none; cursor: pointer;
			background: var(--color-primary); color: white; font-size: 1.4rem; font-weight: 700; line-height: 1;
			box-shadow: 0 2px 8px rgba(0,0,0,.35);
		}
		.map-controls.offen .ctrl-more { background: var(--sidebar-bg); }
		/* Folgt die Karte gerade, soll man das auch zugeklappt sehen. */
		.ctrl-more.folgt::after {
			content: ''; position: absolute; top: 2px; right: 2px; width: 12px; height: 12px;
			border-radius: 50%; background: #27ae60; border: 2px solid white;
		}
	}

	/* Short landscape (phones held sideways): the stacked map control buttons
	   can exceed the limited height. Keep them compact, lift them above the iOS
	   home indicator, and let the column scroll so every button stays reachable
	   instead of being clipped behind the browser/system UI. */
	@media (orientation: landscape) and (max-height: 600px) {
		.map-controls {
			/* Use the wide landscape space: lay the controls out as a horizontal
			   row that wraps, anchored bottom-right, instead of a tall column that
			   clips on short screens. This keeps the buttons at a comfortable,
			   readable size rather than shrinking them to fit a single column. */
			flex-direction: row;
			flex-wrap: wrap;
			justify-content: flex-end;
			gap: .4rem;
			right: calc(.5rem + env(safe-area-inset-right, 0px));
			bottom: calc(.5rem + env(safe-area-inset-bottom, 0px));
			/* Leave room for the native zoom control (top-right) and attribution. */
			max-width: calc(100% - 4rem);
			max-height: calc(100% - 48px - 1rem);
			overflow-y: auto;
			scrollbar-width: none;
		}
		.map-controls::-webkit-scrollbar { display: none; }
		/* Keep a finger-friendly, legible target — don't shrink to tiny text. */
		.map-ctrl-btn { padding: .5rem .85rem; font-size: var(--text-sm); min-height: 40px; }
	}
</style>
