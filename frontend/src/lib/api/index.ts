import { api, blobUrl, uploadFile, downloadFile, getStreamTicket, type Sitzung } from './client';
import type { Feature, Geometry, MultiPolygon } from 'geojson';
import type { AnmeldeOptionenJSON, ErstellOptionenJSON } from '$lib/passkey';
import type { ArtenAntwort } from '$lib/admin/sicherung';

export interface Point { lat: number; lon: number }

// 'bundesstrasse' / 'landstrasse' are legacy values still present on older
// convoys; the backend maps them to 'standard'.
export type RoadPreference = 'standard' | 'schnell' | 'kuerzeste' | 'bundesstrasse' | 'landstrasse';

export type Propulsion = 'combustion' | 'electric';

export interface Vehicle {
	id: string; name: string; callsign: string | null; license_plate: string | null;
	height_cm: number | null; weight_kg: number | null; length_cm: number | null; convoy_role: string | null;
	/** Größte Achslast einer Achse (kg), für Achslastgrenzen (Zeichen 263). */
	axle_load_kg?: number | null;
	/** Tatsächliche Breite mit Spiegeln (Zeichen 264), nicht die aus dem Fahrzeugschein. */
	width_cm?: number | null;
	propulsion: Propulsion;
	tank_capacity_l: number | null; fuel_consumption_l100km: number | null; current_fuel_l: number | null;
	battery_capacity_kwh: number | null; consumption_kwh_100km: number | null; current_charge_kwh: number | null;
	// Regelbesatzung (siehe $lib/tracking/staerke): mit wem das Fahrzeug
	// üblicherweise ausrückt. Beim Hinzufügen zu einem Konvoi übernimmt das
	// Backend sie als dessen Sollstärke; null heißt „nicht angegeben".
	staerke_soll_fuehrer: number | null;
	staerke_soll_unterfuehrer: number | null;
	staerke_soll_mannschaften: number | null;
	order_index: number; range_km: number | null; range_uses_defaults: boolean;
}

export interface FuelStopPosition { lat: number; lon: number; }
export interface VehicleRangeInfo { name: string; callsign: string | null; range_km: number; using_defaults: boolean; propulsion?: Propulsion; }
export type HaltKind = 'tech' | 'break' | 'daily_rest';
export interface DurationHalt {
	stop_km: number;
	stop_position: FuelStopPosition | null;
	duration_min: number;
	kind: HaltKind;
	is_rest: boolean;
	after_drive_s: number;
	covers_break: boolean;
	/** Rastplätze für Großfahrzeuge vor dem fälligen Punkt (backend/app/services/rastplatz_empfehlung.py). */
	rastplaetze?: RastplatzVorschlag[];
}
export type RastplatzArt = 'autohof' | 'rastanlage' | 'parkplatz' | 'sonstiges';
export type RastplatzVersorgung = 'tanken' | 'essen' | 'wc' | 'dusche' | 'werkstatt' | 'strom' | 'bewacht';
export interface RastplatzVorschlag {
	id: string;
	name: string;
	art: RastplatzArt;
	lat: number;
	lon: number;
	km: number;
	/** So weit vor dem fälligen Punkt — nie dahinter. */
	vor_km: number;
	abstand_m: number;
	stellplaetze_lkw: number | null;
	/** Lkw-Stellplätze ≥ Fahrzeuge im Verband; null = unbekannt. */
	reicht: boolean | null;
	richtung: string | null;
	versorgung: RastplatzVersorgung[];
	hinweis: string | null;
	/** 'osm': © OpenStreetMap-Mitwirkende, ODbL — die Oberfläche nennt die Quelle. */
	quelle?: 'redaktion' | 'osm';
	/** Enthält Daten aus dem Stellplatz-Informationsdienst von Toll Collect: Quelle nennen. */
	quelle_sid?: boolean;
}
/** Ein fälliger Halt, der in einem geplanten Wegpunkt aufgeht („Tankhalt + TH"). */
/** Was der Vermerk am Wegpunkt braucht — mehr gibt der Fahrer-Link nicht heraus. */
export type HaltVermerk = Pick<ZusammengelegterHalt, 'kind' | 'duration_min'>;

export interface ZusammengelegterHalt {
	waypoint_id: string | null;
	kind: HaltKind;
	/** Dauer, die der Halt für sich empfohlen hätte. */
	duration_min: number;
	faellig_km: number;
}
/** Übernommene Halte, die nach einer neuen Route nicht mehr passen. */
export interface NeuVerteilen {
	/** Wegpunkt-IDs der veralteten Vorschläge. */
	veraltet: string[];
	/** So viele Halte legt das Neuverteilen dafür an. */
	neu: number;
}
export interface FuelAnalysis {
	vehicles_with_range: VehicleRangeInfo[];
	min_range_km: number | null;
	route_distance_km: number;
	fuel_stop_needed: boolean;
	fuel_stop_km: number | null;
	fuel_stop_position: FuelStopPosition | null;
	limiting_vehicle: string | null;
	limiting_propulsion?: Propulsion;
	has_default_values: boolean;
	vehicles_without_data: number;
	recommended_stop_duration_min: number | null;
	duration_halt_needed: boolean;
	duration_halts: DurationHalt[];
	/** Fehlt bei Antworten älterer Backends. */
	zusammengelegt?: ZusammengelegterHalt[];
	/** null: alles passt; fehlt bei Antworten älterer Backends. */
	neu_verteilen?: NeuVerteilen | null;
	rest_needed: boolean;
}

export interface FuelStation {
	osm_id: number; lat: number; lon: number;
	name: string; brand: string | null; operator: string | null;
	opening_hours: string | null; distance_m: number;
}

export interface Waypoint {
	id: string; name: string; type: string;
	lat: number | null; lon: number | null;
	planned_arrival: string | null; planned_departure: string | null;
	hold_duration_min: number; halt_purpose: string | null;
	/** Feste Abfahrt (Ortszeit); `hold_duration_min` ist dann abgeleitet (Migration 0099). */
	abfahrt_fest?: string | null;
	/** Minuten, die der Konvoi hier auf eine Gruppe wartet, zusätzlich zur Haltezeit. */
	wartezeit_min?: number;
	notes: string | null; order_index: number;
	// Von der Anwendung vorgeschlagen und noch nicht einsortiert — die nächste
	// Routenberechnung gibt ihm seinen Platz entlang der Route.
	pending_placement?: boolean;
	// Aus der Halte-Empfehlung übernommen und seitdem unberührt (Backend:
	// `services/halte_vorschlag.py`). Nach einer neuen Route kann die Analyse
	// ihn als veraltet melden (`FuelAnalysis.neu_verteilen`).
	vorschlag_art?: HaltKind | null;
	/** Sondergenehmigung: Zufahrt über Gewichts-, Lkw- und Zufahrtssperren (Migration 0094). */
	zufahrt_ausnahme?: boolean;
	/**
	 * Halte der Empfehlung, die hier aufgehen — nur am Fahrer-/Lese-Link (`TrackWaypoint`);
	 * Planung und Tracking-Ansicht nehmen sie aus `fuel_analysis` der Route.
	 */
	zusammengelegt?: HaltVermerk[];
}

export interface ConvoyVehicleItem {
	vehicle: Vehicle; position: number; vehicle_status: string;
	status_level: string | null; status_note: string | null; status_changed_at: string | null;
	// Quittung des laufenden Alarms durch die Führung (Server, `alarm_quittung.py`).
	alarm_quittiert_at?: string | null; alarm_quittiert_von?: string | null;
	// Die Führung lässt für dieses Fahrzeug das Telefon statt des Trackers gelten.
	tracker_uebersteuert_at?: string | null; tracker_uebersteuert_von?: string | null;
	sonderfunktion: string | null; mobile_phone: string | null;
	// Mannschaftsstärke (siehe $lib/tracking/staerke): null heißt „nicht
	// angegeben", 0 heißt „niemand" — die beiden nie gleichsetzen.
	staerke_soll_fuehrer: number | null;
	staerke_soll_unterfuehrer: number | null;
	staerke_soll_mannschaften: number | null;
	staerke_ist_fuehrer: number | null;
	staerke_ist_unterfuehrer: number | null;
	staerke_ist_mannschaften: number | null;
	staerke_gemeldet_at: string | null;
	// Betriebsstofflage (siehe $lib/tracking/betriebsstoff) — null heißt
	// „nicht gemeldet", ein Füllstand 0 heißt „leer".
	betriebsstoff_verbrauch?: number | null;
	betriebsstoff_tank?: number | null;
	betriebsstoff_fuellstand?: number | null;
	betriebsstoff_gemeldet_at?: string | null;
}

export interface Convoy {
	id: string; name: string; organization: string | null;
	organization_id: string | null; parent_convoy_id: string | null;
	/** Gesetzt, wenn der Konvoi durch Teilen entstand: Er ist eine Gruppe von `parent_convoy_id`. */
	geteilt_at?: string | null;
	/** Geplante Teilungen am Punkt von selbst ausführen. */
	auto_teilen?: boolean;
	/** Geplante Gruppe: Ihre Fahrzeuge stehen bis zur Teilung im Stamm. */
	teilung_geplant?: boolean;
	/** Alle Fahrzeuge der Gruppe sind zurück im Stamm; sie bleibt mit ihrer Strecke stehen. */
	zusammengefuehrt_at?: string | null;
	/** Bis dahin geht „Rückgängig“, auch wenn erst ein Teil der Fahrzeuge zurück ist. */
	ruecknehmbar_bis?: string | null;
	/** Ob „Marschfolge wie vor der Teilung“ geht. */
	marschfolge_bekannt?: boolean;
	start_time: string | null; speed_urban_kmh: number; speed_rural_kmh: number;
	road_preference: RoadPreference;
	spacing_urban_m: number;
	spacing_rural_m: number;
	spacing_motorway_m: number;
	status: string; share_token: string; created_at: string;
	start_point: Point | null; end_point: Point | null;
	convoy_vehicles: ConvoyVehicleItem[]; waypoints: Waypoint[];
	lage: string | null; auftrag: string | null; marschform: string | null;
	ablaufpunkt: string | null; ablaufzeit: string | null; ablaufführer: string | null;
	versorgung: string | null; funkgruppe: string | null; anlagen: string | null;
	// FwDV 100, Anlage 4 (Migration 0076) — optional, damit ältere Antworten und Attrappen passen.
	abgangsort?: string | null;
	marschraum?: string | null;
	karte?: string | null;
	lage_eigene?: string | null;
	kraefte?: string | null;
	marschfuehrer?: string | null;
	einzelgruppen_fuehrer?: string | null;
	marschabstand?: string | null;
	beleuchtung?: string | null;
	marschueberwachung?: string | null;
	besonderes?: string | null;
	verpflegung?: string | null;
	betriebsstoff?: string | null;
	instandsetzung?: string | null;
	aerztliche_versorgung?: string | null;
	verbindungen?: string | null;
	platz_fuehrung?: string | null;
	verteiler?: string | null;
	unterschrift_name?: string | null;
	unterschrift_dienststellung?: string | null;
	/** Fahrtaufzeichnung an (Migration 0093); fehlt bei älteren Servern. */
	fahrt_aufzeichnen?: boolean;
	/** Zur Startzeit von selbst aktivieren (Migration 0100); fehlt bei älteren Servern. */
	auto_aktivieren?: boolean;
	/** Liegen aufgezeichnete Punkte vor? Steuert Kartenebene und Exporte. */
	fahrt_vorhanden?: boolean;
	/** Sondergenehmigung für die Zufahrt zu Start und Ziel (Migration 0094). */
	start_zufahrt_ausnahme?: boolean;
	ziel_zufahrt_ausnahme?: boolean;
	/** Kreuzungen, die jede Berechnung meidet (Migration 0095); fehlt bei älteren Servern. */
	gemiedene_kreuzungen?: KreuzungPunkt[];
}

/** Eine gemiedene Kreuzung (Backend: services/linksabbieger.py). */
export interface KreuzungPunkt {
	lat: number;
	lon: number;
	name: string;
}

/** Linksabbiegen über Gegenverkehr auf eine Hauptstraße (Backend: services/linksabbieger.py). */
export interface LinksabbiegerEntry {
	km: number;
	m: number;
	lat: number;
	lon: number;
	/** Straße, auf die abgebogen wird (Ref vor Name), sonst "". */
	strasse: string;
	von_strasse: string;
	/** offen: lässt sich meiden; nicht_umfahrbar: gemieden, aber ohne anderen Weg. */
	stufe: 'offen' | 'nicht_umfahrbar';
}

/**
 * Warum eine Route scheitert — `detail.diagnose` der 422 aus
 * `POST …/calculate-route` (Backend: `routing.diagnose`, `services/zufahrt.py`).
 */
export type ZufahrtUrsache = 'hoehe' | 'gewicht' | 'achslast' | 'lkw' | 'zufahrt' | 'gebiet' | 'mehrere';
export interface ZufahrtPunkt {
	art: 'start' | 'wegpunkt' | 'ziel';
	name: string;
	waypoint_id: string | null;
	text: string;
	ursache: ZufahrtUrsache | null;
	wert: number | string | null;
	/** Die Sperre, vor der der Verband stehen bleibt. */
	stelle: { lat: number; lon: number } | null;
	/** Die nächste regulär erreichbare Stelle. */
	vorschlag: { lat: number; lon: number } | null;
	/** Hilft eine Sondergenehmigung? Nicht bei Höhe und Kartengebiet. */
	ausnahme_moeglich: boolean;
	/** Schon gesetzt — reicht aber nicht. */
	ausnahme_gesetzt: boolean;
}
export interface ZufahrtAbschnitt {
	von: string; nach: string; text: string;
	ursache: ZufahrtUrsache | null;
	wert: number | string | null;
	stelle: { lat: number; lon: number } | null;
}
export interface ZufahrtDiagnose {
	punkte: ZufahrtPunkt[];
	abschnitte: ZufahrtAbschnitt[];
}

export interface KanalwechselEntry {
	km: number;
	lat: number;
	lon: number;
	leitstelle_id: string;
	leitstelle_name: string;
	anrufgruppe: string;
	/**
	 * "convoy_anmeldung" = Anmeldung des Verbands bei der Start-Leitstelle,
	 * "anmelden" = Wechsel zur neuen Leitstelle, "abmelden" = Abmeldung bei
	 * der alten (fehlt bei alten Routen).
	 */
	typ?: 'anmelden' | 'abmelden' | 'convoy_anmeldung';
	/** Weitere hinterlegte Funkgruppen der Leitstelle. */
	zusatz_kanaele?: { name?: string; kanal?: string }[];
}

/** Höhenbeschränkung entlang der Route (Backend: services/durchfahrtshoehe.py). */
export interface DurchfahrtshoeheEntry {
	km: number;
	/** Meter ab Start; fehlt bei Routen vor Migration 0056. */
	m?: number | null;
	lat: number;
	lon: number;
	laenge_m: number;
	/** Die Teilstrecke `[[lon, lat], …]`, ausgedünnt; fehlt bei älteren Routen. */
	linie?: number[][] | null;
	/** Angeschriebene Höhe aus OSM, im Graphen auf 0,1 m gerundet. */
	hoehe_m: number;
	/** Höhe minus höchstes Fahrzeug; null ohne erfasste Fahrzeughöhe. */
	spielraum_m: number | null;
	stufe: 'eng' | 'knapp' | 'frei' | 'unbekannt';
}

/** Eine Fährüberfahrt: Reisezeit ohne Lenkzeit, zählt als Halt (Backend: services/faehre.py). */
export interface FaehreEntry {
	km: number;
	von_m: number;
	bis_m: number;
	laenge_km: number;
	dauer_s: number;
	lat: number;
	lon: number;
	ziel_lat: number;
	ziel_lon: number;
	/** Dauer aus der Länge geschätzt, weil OpenStreetMap keine passende nennt. */
	geschaetzt: boolean;
}

/** Eine Überfahrt mit ihrem Fahrplan (Backend: services/ueberfahrt.py). */
export interface UeberfahrtZeile {
	nr: number;
	km: number;
	laenge_km: number;
	von_m: number;
	bis_m: number;
	lat: number;
	lon: number;
	ziel_lat: number;
	ziel_lon: number;
	/** Die Fährlinie, `[lon, lat]`. */
	linie: number[][];
	dauer_s: number;
	art: 'faehre' | 'autozug';
	name: string | null;
	schiff: string | null;
	mmsi: string | null;
	/** Wie eingetragen: deutsche Ortszeit ohne Zone. */
	ab_eingetragen: string | null;
	an_eingetragen: string | null;
	/** Was gilt: eingetragen, sonst aus dem Zeitplan. */
	ab: string | null;
	an: string | null;
	ab_quelle: 'eingetragen' | 'zeitplan' | null;
}

/** Was Fahrer- und Lese-Link davon bekommen (`GET /api/track/{slug}/ueberfahrten`). */
export type UeberfahrtImLink = Pick<UeberfahrtZeile,
	'nr' | 'km' | 'laenge_km' | 'von_m' | 'bis_m' | 'linie' | 'art' | 'name' | 'schiff' | 'ab' | 'an'>;

export type FahrzeugAnBordImLink = Omit<FahrzeugAnBord, 'quelle'>;

export interface UeberfahrtLinkAntwort {
	ueberfahrten: UeberfahrtImLink[];
	fahrzeuge: FahrzeugAnBordImLink[];
}

export interface UeberfahrtAngaben {
	nr: number;
	art: 'faehre' | 'autozug';
	name: string | null;
	schiff: string | null;
	mmsi: string | null;
	/** Deutsche Ortszeit ohne Zone. */
	ab: string | null;
	an: string | null;
}

export interface FahrzeugAnBord {
	vehicle_id: string;
	nr: number;
	ab: string;
	an: string;
	quelle: 'automatisch' | 'manuell';
	/** Falsch: Es sendet selbst, die echte Position gilt. */
	geschaetzt: boolean;
	ueberfaellig: boolean;
}

export interface UeberfahrtAntwort {
	ueberfahrten: UeberfahrtZeile[];
	fahrzeuge: FahrzeugAnBord[];
	/** Von Hand eingetragen: an Bord oder ausdrücklich nicht. */
	von_hand: Record<string, boolean>;
}

/** Gewichtsgrenze entlang der Route (Backend: services/gewichtsgrenzen.py). */
export interface GewichtsgrenzeEntry {
	km: number;
	m: number;
	lat: number;
	lon: number;
	laenge_m: number;
	/** Die Teilstrecke `[[lon, lat], …]`, ausgedünnt; fehlt bei älteren Routen. */
	linie?: number[][] | null;
	/** Grenze aus OSM (auch Lkw-Verbote), auf 0,1 t gerundet. */
	grenze_t: number;
	/** Grenze minus schwerstes Fahrzeug; null ohne erfasstes Gewicht. */
	reserve_t: number | null;
	/** "destination" (Anlieger frei), "delivery", "forestry" oder null. */
	ausnahme: string | null;
	stufe: 'ueberschritten' | 'knapp' | 'frei' | 'unbekannt';
	/** "gewicht" (maxweight) oder "achslast" (maxaxleload); fehlt bei älteren Routen. */
	art?: 'gewicht' | 'achslast';
}

/**
 * Lkw-Verbot oder Zufahrtsbeschränkung, durch die die Route trotzdem führt
 * (Backend: services/durchfahrtsverbote.py).
 */
export interface DurchfahrtsverbotEntry {
	km: number;
	m: number;
	lat: number;
	lon: number;
	laenge_m: number;
	/** Die Teilstrecke `[[lon, lat], …]`, ausgedünnt. */
	linie?: number[][] | null;
	/** "lkw": OSM hgv (Zeichen 253, über 3,5 t); "zufahrt": motor_vehicle/access. */
	art: 'lkw' | 'zufahrt';
	/** GraphHoppers Wert: "no", "destination", "delivery", "private" … */
	wert: string;
	/** betroffen: gilt für den Verband; unbekannt: kein Fahrzeuggewicht; frei: Verband bis 3,5 t. */
	stufe: 'betroffen' | 'unbekannt' | 'frei';
}

/** Brücke über der Route ohne Höhenangabe in OSM (Backend: services/bruecken.py). */
export interface BrueckeEntry {
	km: number;
	m: number;
	lat: number;
	lon: number;
	/** Eisenbahnbrücke, Straßenbrücke, Fuß-/Radwegbrücke … */
	art: string;
	name: string | null;
	osm_ids: number[];
	/** Auf Autobahn oder Kraftfahrstraße — gezählt, nicht gelistet. */
	schnellstrasse: boolean;
}

export interface BrueckenPruefung {
	geprueft_at: string;
	eintraege: BrueckeEntry[];
}

/** Autobahnbaustelle auf der Strecke, gegen den Verband geprüft (Backend: services/baustellen.py). */
export interface BaustelleEntry {
	km: number;
	m: number;
	lat: number;
	lon: number;
	laenge_m: number;
	linie?: number[][] | null;
	/** baustelle: mit Breite/Gewicht; alles andere ist gesperrt. Fehlt nur in alten Ergebnissen. */
	art?: 'baustelle' | 'sperrung' | 'auffahrt' | 'abfahrt' | 'rampe';
	titel: string;
	breite_m: number | null;
	gewicht_t: number | null;
	spielraum_m: number | null;
	reserve_t: number | null;
	/** pruefen: Meldung nicht eindeutig; zeit: Sperrung nahe der Durchfahrt oder ohne Startzeit. */
	stufe: 'gesperrt' | 'zeit' | 'pruefen' | 'knapp' | 'unbekannt' | 'frei';
	zeit_unklar: boolean;
	/** Ortszeit ohne Zone. */
	gilt_von: string | null;
	gilt_bis: string | null;
}

export interface BaustellenPruefung {
	/** Abruf der Meldungen, nicht der Klick. */
	geprueft_at: string;
	breite_m: number | null;
	gewicht_t: number | null;
	ohne_breite: number;
	abmarsch: string | null;
	eintraege: BaustelleEntry[];
	folgephasen: number;
	ausgefallen: string[];
}

export interface RouteResult {
	id: string; convoy_id: string; distance_m: number | null; duration_s: number | null;
	routing_params: Record<string, unknown> | null; geojson: Geometry | null;
	fuel_analysis: FuelAnalysis | null;
	kanalwechsel?: KanalwechselEntry[];
	/** null: Route vor der Auswertung berechnet oder importiert; []: keine bekannte Beschränkung. */
	durchfahrtshoehen?: DurchfahrtshoeheEntry[] | null;
	/** null: noch nicht gesucht (`convoysApi.findBridges`). */
	bruecken?: BrueckenPruefung | null;
	/** null: noch nicht geprüft (`convoysApi.checkRoadworks`). */
	baustellen?: BaustellenPruefung | null;
	/** null: nicht ermittelt (alte Route, Import, Graph ohne max_weight); []: keine bekannte Grenze. */
	gewichtsgrenzen?: GewichtsgrenzeEntry[] | null;
	/** null: nicht ermittelt (alte Route, Import, Graph ohne hgv/road_access); []: nichts auf der Strecke. */
	durchfahrtsverbote?: DurchfahrtsverbotEntry[] | null;
	/** null: nicht ermittelt (alte Route, Import); []: keine Stelle. */
	linksabbieger?: LinksabbiegerEntry[] | null;
	/** Fährüberfahrten (Backend: services/faehre.py); null: nicht ermittelt. duration_s enthält sie. */
	faehren?: FaehreEntry[] | null;
	/** Abmarschzeit (ISO), auf derselben Zeitbasis wie die Wegpunkt-Zeiten. */
	planned_departure?: string | null;
	/** Geplante Ankunft am Ziel (ISO); Abmarsch + Fahrzeit + Haltezeiten. */
	planned_arrival?: string | null;
}

export interface Organization {
	id: string; name: string; description: string | null;
	member_count: number; my_role: string;
}

export interface OrgMember {
	user_id: string; email: string; role: string;
	first_name: string | null; last_name: string | null;
}

export interface VehiclePosition {
	vehicle_id: string; lat: number; lon: number;
	speed_kmh: number | null; heading: number | null; recorded_at: string;
	// Woher die Position kam: 'tracker' für ein festes Ortungsgerät, sonst App
	// oder Fahrer-Link (`$lib/tracking/positionsquelle`). Fehlt auf älteren Servern.
	quelle?: 'tracker' | null;
	// Nur im Browser gesetzt (`$lib/tracking/ueberfahrt`): keine Meldung, sondern
	// nach Fahrplan geschätzt. `recorded_at` ist dann die letzte echte Position, oder leer.
	geschaetzt?: 'faehre' | 'autozug';
}

export interface WeatherCurrent {
	temp_c: number; windspeed_kmh: number; condition: string; is_day: boolean;
}
export interface WeatherForecastItem {
	time: string; temp_c: number; precip_pct: number; condition: string;
}
export interface WeatherResponse {
	current: WeatherCurrent;
	hourly_forecast: WeatherForecastItem[];
}

export interface ServiceCheck {
	status: 'ok' | 'busy' | 'error' | 'unknown';
	latency_ms: number | null;
	checked_at: string | null;
	/** Grund des letzten Fehlschlags (z. B. „HTTP 429", „ReadTimeout"). */
	detail?: string | null;
}

export interface StatusResponse {
	checked_at: string;
	backend: 'ok' | 'error';
	database: 'ok' | 'error';
	graphhopper: 'ok' | 'building' | 'offline';
	graphhopper_bbox: number[] | null;
	weather_api: ServiceCheck;
	overpass_api: ServiceCheck;
	autobahn_api: ServiceCheck;
	traffic_flow?: { provider: string | null };
}

// Öffentliche Statusseite: grobkörnig und ohne Betriebsinterna (keine Latenzen,
// keine Anbieter, keine Versionen) — siehe GET /api/status/public.
export type PublicComponentState = 'operational' | 'degraded' | 'down' | 'unknown';

export interface PublicStatusComponent {
	key: string;
	name: string;
	description: string;
	state: PublicComponentState;
	/** Warum die Funktion nicht (voll) nutzbar ist; null, wenn sie es ist. */
	reason?: string | null;
}

export interface PublicStatusResponse {
	checked_at: string;
	overall: PublicComponentState;
	components: PublicStatusComponent[];
}

export interface LoginResult {
	access_token: string | null;
	token_type: string;
	mfa_required: boolean;
	mfa_token: string | null;
}

// Auth

/** Kontaktangabe beim Demo-Start — die Adresse ist Pflicht, der Name nicht. */
export interface DemoContact {
	email: string;
	first_name?: string;
	last_name?: string;
	/** Tippfehler-Vorschlag gesehen und ausgeschlagen („stimmt so"). */
	email_bestaetigt?: boolean;
}

export interface DemoSessionResult {
    access_token: string;
    token_type: string;
    org_slug: string;
    expires_at: string;
    /** true = bestehende Sitzung fortgesetzt, keine neue angelegt. */
    resumed?: boolean;
}

/** Zweiter Faktor des Kontos (`backend/app/services/zweiter_faktor.py`). */
export interface ZweiterFaktor {
	vorhanden: boolean;
	totp: boolean;
	passkeys: number;
	/** Der Dialog „Konto absichern“ soll erscheinen. */
	hinweis_faellig: boolean;
}

export interface MeResult {
	user_id: string;
	email: string;
	is_superadmin: boolean;
	org_id: string | null;
	org_slug: string | null;
	org_name: string | null;
	role: string | null;
	is_demo: boolean;
	/** Fehlt bei einem älteren Server — dann kein Hinweis. */
	zweiter_faktor?: ZweiterFaktor;
}

export const authApi = {
	/**
	 * Wer gerade angemeldet ist — die Auskunft des Servers.
	 *
	 * Ersetzt das frühere Dekodieren des JWT im Browser. Wirft bei fehlender
	 * oder abgelaufener Sitzung (401); genau daran erkennen die Stores, dass
	 * zur Anmeldung geschickt werden muss.
	 */
	me: (sitzung: Sitzung = 'seite') => api.get<MeResult>('/api/auth/me', sitzung),
	/** „Später erinnern“ im Dialog „Konto absichern“: sieben Tage Ruhe. */
	zweiterFaktorSpaeter: () => api.post<void>('/api/auth/zweiter-faktor/spaeter', {}),
	/** Die Sitzung serverseitig beenden — ein HttpOnly-Cookie kann sich das
	 *  Portal nicht selbst wegnehmen. */
	logout: (sitzung: Sitzung = 'seite') =>
		api.post<{ status: string }>('/api/auth/logout', {}, sitzung),
	register: (email: string, password: string) => api.post('/api/auth/register', { email, password }),
	login: (email: string, password: string) =>
		api.post<LoginResult>('/api/auth/login', { email, password }),
	mfaVerify: (mfa_token: string, code: string) =>
		api.post<LoginResult>('/api/auth/mfa/verify', { mfa_token, code }),
	changePassword: (current_password: string, new_password: string) =>
		api.post<{ status: string; access_token?: string }>('/api/auth/password', { current_password, new_password }),
	requestPasswordReset: (email: string, org_slug?: string) =>
		api.post<{ status: string }>('/api/auth/password-reset', { email, org_slug }),
	createDemoSession: (contact: DemoContact) =>
		api.post<DemoSessionResult>('/api/auth/demo-session', contact),
	unsubscribeDemoFollowup: (token: string) =>
		api.post<{ status: string }>('/api/auth/demo-followup/unsubscribe', { token }),
	demoStatus: () => api.get<{ enabled: boolean; session_hours: number }>('/api/auth/demo-status'),
	demoSessionInfo: () => api.get<{ expires_at: string }>('/api/auth/demo-session/info'),
};

export const mfaApi = {
	status: () => api.get<{ mfa_enabled: boolean }>('/api/auth/mfa/status'),
	setup: () => api.post<{ secret: string; provisioning_uri: string }>('/api/auth/mfa/setup', {}),
	confirm: (code: string) => api.post<{ status: string }>('/api/auth/mfa/confirm', { code }),
	disable: (code: string) => api.post<{ status: string }>('/api/auth/mfa/disable', { code }),
};

// Passkeys — Regeln in backend/app/services/passkey.py, Browserseite in $lib/passkey.

export interface PasskeyInfo {
	id: string;
	name: string;
	created_at: string;
	last_used_at: string | null;
	/** Synchronisiert (Passwortmanager, Cloud-Schlüsselbund) statt an ein Gerät gebunden. */
	backed_up: boolean;
}

export interface PasskeyOptionen<T> {
	challenge_id: string;
	options: T;
}

export const passkeyApi = {
	list: () => api.get<PasskeyInfo[]>('/api/auth/passkeys'),
	/** Verlangt das Passwort noch einmal — ein Passkey ist ein Zugang, der bleibt. */
	registerOptions: (password: string) =>
		api.post<PasskeyOptionen<ErstellOptionenJSON>>('/api/auth/passkeys/register/options', { password }),
	register: (challenge_id: string, credential: Record<string, unknown>, name?: string) =>
		api.post<PasskeyInfo>('/api/auth/passkeys/register', { challenge_id, credential, name }),
	remove: (id: string) => api.delete<void>(`/api/auth/passkeys/${id}`),
	/** Ohne Organisation: Superadmin. Mit `org_slug`: Anmeldung in dieser Organisation. */
	loginOptions: (sitzung: Sitzung = 'seite') =>
		api.post<PasskeyOptionen<AnmeldeOptionenJSON>>('/api/auth/login/passkey/options', {}, sitzung),
	login: (challenge_id: string, credential: Record<string, unknown>, org_slug?: string, sitzung: Sitzung = 'seite') =>
		api.post<LoginResult>('/api/auth/login/passkey', { challenge_id, credential, org_slug }, sitzung),
};

// Anmeldung der Begleit-App über den Browser — backend/app/api/routes/app_oauth.py.

export interface AppAnfrage {
	org_slug: string;
	org_name: string;
	expires_at: string;
}

export const appOAuthApi = {
	/** Für welche Organisation die App anfragt; ohne Anmeldung lesbar. */
	anfrage: (request: string) =>
		api.get<AppAnfrage>(`/api/oauth/app/anfrage?request=${encodeURIComponent(request)}`),
	/**
	 * Code ausstellen lassen. 401 = nicht angemeldet, 409 = bestehende
	 * Sitzung, einmal bestätigen (`bestaetigt`). Die Entscheidung trifft der
	 * Server, nicht diese Seite.
	 */
	entscheiden: (request: string, weiter: { bestaetigt?: boolean; abbrechen?: boolean } = {}) =>
		api.post<{ redirect_url: string }>('/api/oauth/app/anfrage', { request, ...weiter }),
};

// Vehicles
export const vehiclesApi = {
	list: () => api.get<Vehicle[]>('/api/vehicles/'),
	create: (data: Partial<Vehicle>) => api.post<Vehicle>('/api/vehicles/', data),
	update: (id: string, data: Partial<Vehicle>) => api.put<Vehicle>(`/api/vehicles/${id}`, data),
	reorder: (items: { id: string; order_index: number }[]) => api.patch('/api/vehicles/reorder', items),
	delete: (id: string) => api.delete(`/api/vehicles/${id}`),
};

/** Körper von `POST …/teilen`; der Server lehnt jedes weitere Feld ab. */
export interface KonvoiTeilen {
	name: string;
	ziel: Point;
	vehicle_ids: string[];
	wegpunkt_ids: string[];
	/** Nur Org-Admin; ohne gewählte Seite fehlt das Feld. */
	aktionsseiten?: { tracker_id: string; display_name: string; destination_label: string | null; color: string | null }[];
}

/** Körper von `POST …/zusammenfuehren`. */
export interface KonvoiZusammenfuehren {
	vehicle_ids: string[];
	treffpunkt: (Point & { name: string }) | null;
	/** `null`: Das Ziel des Stamms bleibt. */
	ziel: 'start' | Point | null;
	marschfolge: 'hinten' | 'vorher';
}

/** Eine Aktionsseite, auf der der Stamm steht (`GET …/teilen/seiten`). */
export interface TeilenSeite {
	tracker_id: string;
	title: string;
	aktiv: boolean;
	display_name: string;
	destination_label: string | null;
	color: string | null;
	/** Warum die Gruppe dort nicht erscheinen kann. */
	gesperrt: string | null;
}

/** Eine geplante Teilung (`GET …/teilungen`, Backend: `services/geplante_teilung.py`). */
export interface Teilung {
	id: string;
	stamm_id: string;
	gruppe_id: string;
	name: string;
	/** Beide am Stamm; ohne Treffpunkt kommt die Gruppe nicht zurück. */
	wegpunkt_id: string;
	treffpunkt_id: string | null;
	ziel: (Point & { name: string }) | null;
	fahrzeuge: string[];
	/** Am Teilungspunkt bzw. am Ende der Gruppe, Ortszeit. */
	abfahrt: string | null;
	ankunft: string | null;
	/** Wer am Treffpunkt wie lange wartet. */
	warten: { name: string; minuten: number }[];
	hinweise: string[];
	route_veraltet: boolean;
	teilung_erreicht_at: string | null;
	geteilt_at: string | null;
	treffpunkt_erreicht_at: string | null;
	zusammengefuehrt_at: string | null;
	/** Bis wann „Rückgängig“ für die Teilung geht. */
	ruecknehmbar_bis?: string | null;
}

export interface TeilungDaten {
	name: string;
	fahrzeuge: string[];
	ziel: Point & { name: string };
	/** Ein späterer Wegpunkt, ein neuer Ort oder keiner. */
	treffpunkt: string | (Point & { name: string }) | null;
	/** Gilt für den ganzen Konvoi. */
	auto_teilen?: boolean;
}

/** Ein erreichter Punkt, an dem noch niemand entschieden hat, oder was dort von selbst geschah. */
export interface ErreichterPunkt {
	id: string;
	art: 'teilung' | 'treffpunkt' | 'geteilt' | 'zusammengefuehrt';
	stamm_id: string;
	stamm: string;
	gruppe_id: string;
	gruppe: string;
	ort: string;
	seit: string;
}

// Convoys
export const convoysApi = {
	list: () => api.get<Convoy[]>('/api/convoys/'),
	create: (data: Record<string, unknown>) => api.post<Convoy>('/api/convoys/', data),
	get: (id: string) => api.get<Convoy>(`/api/convoys/${id}`),
	update: (id: string, data: Record<string, unknown>) => api.put<Convoy>(`/api/convoys/${id}`, data),
	delete: (id: string) => api.delete(`/api/convoys/${id}`),
	addVehicle: (id: string, vehicleId: string, position: number, sonderfunktion?: string, mobile_phone?: string) =>
		api.post(`/api/convoys/${id}/vehicles`, { vehicle_id: vehicleId, position, sonderfunktion, mobile_phone }),
	/** Planungsangaben eines Fahrzeugs im Verband — nur genannte Felder ändern sich. */
	updateVehicleInConvoy: (
		id: string,
		vehicleId: string,
		data: {
			sonderfunktion?: string | null;
			mobile_phone?: string | null;
			staerke_soll_fuehrer?: number | null;
			staerke_soll_unterfuehrer?: number | null;
			staerke_soll_mannschaften?: number | null;
		},
	) => api.patch(`/api/convoys/${id}/vehicles/${vehicleId}`, data),
	removeVehicle: (id: string, vehicleId: string) =>
		api.delete(`/api/convoys/${id}/vehicles/${vehicleId}`),
	/** Welche Wegpunkte die gewählten Fahrzeuge schon hinter sich haben. */
	teilenVorschlag: (id: string, vehicle_ids: string[]) =>
		api.post<{ wegpunkte: string[] }>(`/api/convoys/${id}/teilen/vorschlag`, { vehicle_ids }),
	/** Nur Org-Admin (sonst 403). */
	teilenSeiten: (id: string, gruppe?: string) =>
		api.get<TeilenSeite[]>(`/api/convoys/${id}/teilen/seiten${gruppe ? `?gruppe=${gruppe}` : ''}`),
	teilungen: (id: string) => api.get<Teilung[]>(`/api/convoys/${id}/teilungen`),
	teilungenErreicht: () => api.get<ErreichterPunkt[]>('/api/convoys/teilungen/erreicht'),
	teilungAnlegen: (id: string, daten: TeilungDaten & { wegpunkt_id: string }) =>
		api.post<Teilung[]>(`/api/convoys/${id}/teilungen`, daten),
	teilungAendern: (id: string, plan: string, daten: TeilungDaten) =>
		api.put<Teilung[]>(`/api/convoys/${id}/teilungen/${plan}`, daten),
	teilungEntfernen: (id: string, plan: string) => api.delete(`/api/convoys/${id}/teilungen/${plan}`),
	/** Die Gruppe ist wieder nur geplant; die Antwort nennt den Stamm. */
	teilungRueckgaengig: (id: string, plan: string) =>
		api.post<{ konvoi: Convoy; hinweise: string[] }>(`/api/convoys/${id}/teilungen/${plan}/rueckgaengig`, {}),
	/** Die geplante Gruppe fährt los. */
	teilungAusfuehren: (id: string, plan: string, daten: { vehicle_ids: string[]; aktionsseiten?: KonvoiTeilen['aktionsseiten'] }) =>
		api.post<{ konvoi: Convoy; hinweise: string[] }>(`/api/convoys/${id}/teilungen/${plan}/teilen`, daten),
	teilen: (id: string, daten: KonvoiTeilen) =>
		api.post<{ konvoi: Convoy; hinweise: string[] }>(`/api/convoys/${id}/teilen`, daten),
	/** Die Gruppe `id` zurück in ihren Stamm; `konvoi` in der Antwort ist der Stamm. */
	zusammenfuehren: (id: string, daten: KonvoiZusammenfuehren) =>
		api.post<{ konvoi: Convoy; hinweise: string[] }>(`/api/convoys/${id}/zusammenfuehren`, daten),
	/** Geht eine Stunde lang, solange niemand die Planung geändert hat. */
	zusammenfuehrenRueckgaengig: (id: string) =>
		api.post<{ konvoi: Convoy; hinweise: string[] }>(`/api/convoys/${id}/zusammenfuehren/rueckgaengig`, {}),
	/** Ein Fahrzeug in eine andere Gruppe derselben Familie, `nach` ist deren Konvoi. */
	fahrzeugVerschieben: (id: string, vehicleId: string, nach: string) =>
		api.post<{ hinweise: string[] }>(`/api/convoys/${id}/vehicles/${vehicleId}/verschieben`, { nach }),
	reorderVehicles: (id: string, items: { vehicle_id: string; position: number }[]) =>
		api.patch<Convoy>(`/api/convoys/${id}/vehicles/reorder`, items),
	createWaypoint: (id: string, data: Record<string, unknown>) =>
		api.post<Waypoint>(`/api/convoys/${id}/waypoints`, data),
	updateWaypoint: (id: string, wpId: string, data: Record<string, unknown>) =>
		api.put<Waypoint>(`/api/convoys/${id}/waypoints/${wpId}`, data),
	deleteWaypoint: (id: string, wpId: string) =>
		api.delete(`/api/convoys/${id}/waypoints/${wpId}`),
	reorderWaypoints: (id: string, items: { id: string; order_index: number }[]) =>
		api.patch<Waypoint[]>(`/api/convoys/${id}/waypoints/reorder`, items),
	getRoute: (id: string) =>
		api.get<RouteResult | null>(`/api/convoys/${id}/route`),
	calculateRoute: (id: string) =>
		api.post<RouteResult>(`/api/convoys/${id}/calculate-route`, {}),
	/** Brücken über der gespeicherten Route ohne Höhenangabe suchen (Overpass, dauert). */
	/** Veraltete übernommene Halte durch die aktuelle Empfehlung ersetzen. */
	halteNeuVerteilen: (id: string) =>
		api.post<{ entfernt: number; hinzugefuegt: number }>(`/api/convoys/${id}/halte/neu-verteilen`, {}),
	findBridges: (id: string) =>
		api.post<BrueckenPruefung>(`/api/convoys/${id}/route/bruecken`, {}),
	/** Breite und Gewicht an Autobahnbaustellen gegen den Verband prüfen. */
	checkRoadworks: (id: string) =>
		api.post<BaustellenPruefung>(`/api/convoys/${id}/route/baustellen`, {}),
	findFuelStations: (id: string, lat: number, lon: number, radiusM = 3000) =>
		api.get<FuelStation[]>(`/api/convoys/${id}/fuel-stations?lat=${lat}&lon=${lon}&radius_m=${radiusM}`),
	listSubConvoys: (id: string) => api.get<Convoy[]>(`/api/convoys/${id}/sub-convoys`),
	createSubConvoy: (id: string, data: Record<string, unknown>) =>
		api.post<Convoy>(`/api/convoys/${id}/sub-convoys`, data),
	exportUrl: (id: string, format: 'gpx' | 'json' | 'pdf' | 'roadbook') =>
		`/api/convoys/${id}/export/${format}`,
	importFile: (id: string, format: 'gpx' | 'geojson', file: File, mode: 'add' | 'replace') =>
		uploadFile<{ waypoints_imported: number; route_stored: boolean }>(
			`/api/convoys/${id}/import/${format}?mode=${mode}`,
			file
		),
};

// Fahrtaufzeichnung: gefahrene Strecke je Fahrzeug neben dem Plan zur Fahrt
// (backend/app/api/routes/fahrt.py). Lesen nur admin/planer, Löschen nur admin.
/** Ein Punkt der gefahrenen Strecke: Länge, Breite, Zeit (ISO). */
export type FahrtPunkt = [number, number, string];
export interface FahrtFahrzeug {
	/** `null`, wenn das Fahrzeug inzwischen aus dem Pool gelöscht wurde. */
	vehicle_id: string | null;
	name: string;
	farbe: string | null;
	punkte: FahrtPunkt[];
	anfang: string;
	ende: string;
	strecke_m: number;
}
export interface FahrtAntwort {
	aufzeichnen: boolean;
	plaene: { gueltig_ab: string; geojson: Geometry }[];
	fahrzeuge: FahrtFahrzeug[];
	abweichungen: { vehicle_id: string | null; name: string; beginn: string; ende: string; max_abstand_m: number; km_plan: number | null }[];
	halte: { vehicle_id: string | null; name: string; beginn: string; dauer_s: number; lat: number; lon: number; wegpunkt: string | null }[];
	luecken: { vehicle_id: string | null; name: string; beginn: string; ende: string; in_gruppe?: string | null }[];
}
export interface FahrtEinstellung { aufbewahrung_tage: number }

export const fahrtApi = {
	fahrt: (convoyId: string) => api.get<FahrtAntwort>(`/api/convoys/${convoyId}/fahrt`),
	fahrtLoeschen: (convoyId: string) => api.delete(`/api/convoys/${convoyId}/fahrt`),
	/** Löschfrist der Organisation (Org-Admin), 7–730 Tage. */
	fahrtEinstellung: () => api.get<FahrtEinstellung>('/api/org/fahrtaufzeichnung'),
	fahrtEinstellungSetzen: (tage: number) =>
		api.put<FahrtEinstellung>('/api/org/fahrtaufzeichnung', { aufbewahrung_tage: tage }),
};

// V3: Tracking
/** Was `GET …/verbindung` je Ereignis liefert (backend/app/schemas/verbindung.py). Nie ein Ort. */
export interface VerbindungsEreignis {
	zeit: string;
	art: string;
	grund: string | null;
	dauer_s: number | null;
	geraet: number | null;
	app: string | null;
}
export interface VerbindungAntwort {
	aufbewahrung_tage: number;
	fahrzeuge: { vehicle_id: string; name: string; ereignisse: VerbindungsEreignis[] }[];
}

export const trackingApi = {
	getPositions: (convoyId: string) => api.get<VehiclePosition[]>(`/api/convoys/${convoyId}/positions`),
	// Akku und Empfang der Tracker an den Fahrzeugen dieses Konvois.
	getTracker: (convoyId: string, signal?: AbortSignal) =>
		api.get<TrackerAmFahrzeug[]>(`/api/convoys/${convoyId}/tracker`, 'seite', signal),
	/** Verbindungsprotokoll der Fahrzeuge; nur admin/planer. */
	getVerbindung: (convoyId: string, signal?: AbortSignal) =>
		api.get<VerbindungAntwort>(`/api/convoys/${convoyId}/verbindung`, 'seite', signal),
	/** Fähren und Autozüge: Fahrplan und wer an Bord ist. */
	getUeberfahrten: (convoyId: string, signal?: AbortSignal) =>
		api.get<UeberfahrtAntwort>(`/api/convoys/${convoyId}/ueberfahrten`, 'seite', signal),
	/** Fahrplan der genannten Überfahrten ersetzen; die übrigen bleiben. */
	setUeberfahrten: (convoyId: string, angaben: UeberfahrtAngaben[]) =>
		api.put<UeberfahrtAntwort>(`/api/convoys/${convoyId}/ueberfahrten`, angaben),
	/** „An Bord", „nicht an Bord" oder (`null`) wieder automatisch. */
	setAnBord: (convoyId: string, vehicleId: string, daten: { nr?: number; an_bord: boolean | null; ab?: string | null }) =>
		api.put<UeberfahrtAntwort>(`/api/convoys/${convoyId}/vehicles/${vehicleId}/ueberfahrt`, daten),
	// Tracker übersteuern (Führung): dann gilt für dieses Fahrzeug das Telefon.
	setPositionsquelle: (convoyId: string, vehicleId: string, trackerUebersteuern: boolean) =>
		api.patch<{ status: string; tracker_uebersteuert_at: string | null; tracker_uebersteuert_von: string | null }>(
			`/api/convoys/${convoyId}/vehicles/${vehicleId}/positionsquelle`,
			{ tracker_uebersteuern: trackerUebersteuern },
		),
	updatePosition: (convoyId: string, data: Omit<VehiclePosition, 'recorded_at'>) =>
		api.post(`/api/convoys/${convoyId}/positions`, data),
	updateVehicleStatus: (
		convoyId: string,
		vehicleId: string,
		vehicle_status: string,
		status_level: string | null = null,
		status_note: string | null = null,
	) =>
		api.patch(`/api/convoys/${convoyId}/vehicles/${vehicleId}/status`, {
			vehicle_status,
			status_level,
			status_note,
		}),
	/** Gemeldete Mannschaftsstärke setzen — für die Führung, die eine Funkmeldung nachträgt. */
	updateVehicleStaerke: (
		convoyId: string,
		vehicleId: string,
		staerke: { fuehrer: number; unterfuehrer: number; mannschaften: number },
	) => api.patch<{ status: string; gesamt: number }>(
		`/api/convoys/${convoyId}/vehicles/${vehicleId}/staerke`, staerke,
	),
	/**
	 * Betriebsstofflage setzen — für die Führung, die eine Funkmeldung
	 * nachträgt. Ersetzt die vorige Meldung ganz; `null` heißt „nicht bekannt".
	 */
	updateVehicleBetriebsstoff: (
		convoyId: string,
		vehicleId: string,
		lage: { verbrauch: number | null; tank: number | null; fuellstand: number | null },
	) => api.patch<{ status: string; gemeldet_at: string }>(
		`/api/convoys/${convoyId}/vehicles/${vehicleId}/betriebsstoff`, lage,
	),
	/** GPS-Freigabe eines Fahrzeugs beenden (Position löschen). suppress=false beim Selbst-Stopp. */
	clearVehiclePosition: (convoyId: string, vehicleId: string, suppress = true) =>
		api.delete(`/api/convoys/${convoyId}/vehicles/${vehicleId}/position?suppress=${suppress}`),
};

/** Derselbe Name, den der Server im Content-Disposition-Kopf vorschlägt. */
function exportDateiname(slug: string): string {
	return `convoyplan-${slug}-${new Date().toISOString().slice(0, 10)}.zip`;
}

// V2: Organizations
export const orgsApi = {
	list: () => api.get<Organization[]>('/api/organizations/'),
	create: (name: string, description?: string) =>
		api.post<Organization>('/api/organizations/', { name, description }),
	listMembers: (orgId: string) => api.get<OrgMember[]>(`/api/organizations/${orgId}/members`),
	addMember: (orgId: string, email: string, role: string) =>
		api.post(`/api/organizations/${orgId}/members`, { email, role }),
	updateMemberRole: (orgId: string, userId: string, role: string) =>
		api.patch(`/api/organizations/${orgId}/members/${userId}`, { role }),
	removeMember: (orgId: string, userId: string) =>
		api.delete(`/api/organizations/${orgId}/members/${userId}`),
	delete: (orgId: string) => api.delete(`/api/organizations/${orgId}`),
	/** Alle Daten der Organisation als ZIP (nur Admins, nur mit Anmeldung). */
	exportData: (orgId: string, slug: string) =>
		downloadFile(`/api/organizations/${orgId}/export`, exportDateiname(slug)),
	inviteMember: (
		orgId: string, email: string, password: string, firstName?: string, lastName?: string,
		emailBestaetigt?: boolean,
	) =>
		api.post(`/api/organizations/${orgId}/members/invite`, {
			email, password, first_name: firstName || undefined, last_name: lastName || undefined,
			email_bestaetigt: emailBestaetigt || undefined,
		}),
};

// V3: Wetter
export const weatherApi = {
	get: (lat: number, lon: number) =>
		api.get<WeatherResponse>(`/api/weather/?lat=${lat}&lon=${lon}`),
};

// V3: Status
export const statusApi = {
	get: () => api.get<StatusResponse>('/api/status'),
	// Ohne Anmeldung erreichbar — die Statusseite läuft auch dann noch, wenn
	// gerade niemand eingeloggt ist (oder das Login selbst hakt).
	getPublic: () => api.get<PublicStatusResponse>('/api/status/public'),
};

// V3: Online Users (SSE)
// Passes a short-lived stream ticket as a query param (EventSource cannot set
// headers) so the backend can dedupe by user — reloads/extra tabs don't inflate
// the count — without exposing the long-lived access token in the URL.
// Gezählt wird nur die Organisation aus dem Ticket; ohne Ticket antwortet das
// Backend 401 (keine instanzweite Zahl mehr).
export const usersApi = {
	onlineStream: async (): Promise<EventSource> => {
		const ticket = await getStreamTicket();
		const qs = ticket ? `?token=${encodeURIComponent(ticket)}` : '';
		return new EventSource(`/api/users/online${qs}`);
	},
};

// V3: Sperrungen
export const overpassApi = {
	getClosures: (lat: number, lon: number, radiusM = 15000) =>
		api.get<Record<string, unknown>>(`/api/overpass/closures?lat=${lat}&lon=${lon}&radius_m=${radiusM}`),
	// Sperrungen im Korridor entlang der Route (coordinates: GeoJSON [lon, lat])
	getClosuresForRoute: (coordinates: number[][], corridorM = 2000) =>
		api.post<Record<string, unknown>>('/api/overpass/closures/route', {
			coordinates,
			corridor_m: corridorM,
		}),
};

// Live-Verkehrslage (HERE/TomTom) — nur aktiv, wenn eine Installation einen
// eigenen API-Key hinterlegt hat (sonst liefert der Server leere Ergebnisse).
export const trafficApi = {
	flowStatus: () => api.get<{ provider: string | null }>('/api/traffic/flow/status'),
	getFlowForRoute: (coordinates: number[][], corridorM = 1000) =>
		api.post<Record<string, unknown>>('/api/traffic/flow/route', {
			coordinates,
			corridor_m: corridorM,
		}),
};

// Adresssuche (Geocoding) — serverseitig proxied. Nutzt HERE, wenn ein Key
// hinterlegt ist, sonst Photon. Der Aufruf erfolgt aus LocationSearch.svelte
// direkt per fetch (mit AbortController fürs Debouncing), daher hier nur die
// Typen als gemeinsame Referenz.
export interface GeocodeResult {
	lat: number;
	lon: number;
	primary: string;
	secondary: string;
}
export interface GeocodeResponse {
	/** `koordinate`: die Eingabe war selbst ein Punkt, kein Anbieter gefragt. */
	provider: 'here' | 'photon' | 'koordinate' | null;
	results: GeocodeResult[];
	/** Treffer außerhalb des Kartengebiets der Organisation, herausgefiltert. */
	ausgeblendet?: number;
	/** Namen der freigegebenen Länder; `null` = ganze Region. */
	kartengebiet?: string | null;
}

// Public share
export const shareApi = {
	get: (token: string) => api.get<{
		name: string; organization: string | null; start_time: string | null;
		waypoints: Waypoint[]; geojson: Geometry | null;
	}>(`/api/convoys/share/${token}`),
};

// ── Public tracking share-links ──────────────────────────────────────────────

export type ShareLinkPasswordMode = 'none' | 'generate' | 'set';
/** Link capability: read-only viewer or a driver that may send GPS / status. */
export type ShareLinkScope = 'track' | 'driver';

export interface ShareLink {
	id: string;
	slug: string;
	scope: string;
	requires_password: boolean;
	created_at: string;
	last_accessed_at: string | null;
	access_count: number;
	revoked: boolean;
	url: string;
}

export interface ShareLinkCreated extends ShareLink {
	password_plain: string | null;
}

export const shareLinksApi = {
	list: (convoyId: string) =>
		api.get<ShareLink[]>(`/api/convoys/${convoyId}/share-links`),
	create: (convoyId: string, body: { password_mode: ShareLinkPasswordMode; password?: string | null; scope?: ShareLinkScope }) =>
		api.post<ShareLinkCreated>(`/api/convoys/${convoyId}/share-links`, body),
	revoke: (convoyId: string, linkId: string) =>
		api.delete(`/api/convoys/${convoyId}/share-links/${linkId}`),
};

export interface TrackVehicle {
	id: string; name: string; callsign: string | null;
	// Der laufende Alarm und seine Quittung durch die Führung. Fehlen auf einem
	// älteren Server — deshalb optional.
	alarm_ts?: string | null; alarm_quittiert_at?: string | null; alarm_quittiert_von?: string | null;
	// Die Führung lässt für dieses Fahrzeug das Telefon statt des Trackers gelten.
	tracker_uebersteuert_at?: string | null;
	sonderfunktion: string | null; vehicle_status: string | null; position: number;
	// Mannschaftsstärke: Soll aus der Planung, Ist aus der Meldung unterwegs.
	staerke_soll_fuehrer: number | null;
	staerke_soll_unterfuehrer: number | null;
	staerke_soll_mannschaften: number | null;
	staerke_ist_fuehrer: number | null;
	staerke_ist_unterfuehrer: number | null;
	staerke_ist_mannschaften: number | null;
	propulsion?: string;
	tank_capacity_l?: number | null;
	fuel_consumption_l100km?: number | null;
	// E-Fahrzeug: Akku-Stammdaten in kWh bzw. kWh/100 km.
	battery_capacity_kwh?: number | null;
	consumption_kwh_100km?: number | null;
	betriebsstoff_verbrauch?: number | null;
	betriebsstoff_tank?: number | null;
	betriebsstoff_fuellstand?: number | null;
	betriebsstoff_gemeldet_at?: string | null;
	/** Gruppe, in der das Fahrzeug fährt; `null`, solange der Konvoi nie geteilt wurde. */
	gruppe?: TrackGruppe | null;
}
/** Eine Gruppe eines geteilten Konvois, auch der Stamm selbst. */
export interface TrackGruppe { id: string; name: string }
export interface TrackPosition {
	vehicle_id: string; lat: number; lon: number;
	speed_kmh: number | null; heading: number | null; recorded_at: string;
	// 'tracker' vom festen Ortungsgerät. Fehlt auf älteren Servern.
	quelle?: 'tracker' | null;
}
export interface TrackWaypointPublic {
	name: string; type: string;
	lat: number | null; lon: number | null;
	planned_arrival: string | null; planned_departure: string | null;
	halt_purpose: string | null;
	/** Fehlen auf älteren Servern. */
	hold_duration_min?: number;
	zusammengelegt?: HaltVermerk[];
}
/** Ein Abbiegehinweis der Route, auf die Linie gelegt (`services/route_steps.py`). */
export interface RouteStep {
	/** Meter ab Start entlang der `geojson`-Linie — vergleichbar mit `distanceAlongRoute()`. */
	m: number;
	/** GraphHopper-Vorzeichen: −3…3 abbiegen, 0 geradeaus, 4 Ziel, 5 Zwischenziel, 6 Kreisverkehr. */
	sign: number;
	text: string | null;
	street_name: string | null;
	exit_number: number | null;
}

export interface TrackPayload {
	name: string; organization: string | null; start_time: string | null;
	scope: ShareLinkScope;
	waypoints: TrackWaypointPublic[]; geojson: Geometry | null;
	distance_m: number | null;
	kanalwechsel?: KanalwechselEntry[];
	/** Fehlt bei Instanzen vor dieser Änderung. */
	route_steps?: RouteStep[];
	vehicles: TrackVehicle[]; positions: TrackPosition[];
	/** Zeichnet der Konvoi die Fahrt auf? Fehlt bei älteren Servern. */
	fahrt_aufzeichnen?: boolean;
	/** Führt die Route über Fähre oder Autozug? Fehlt bei älteren Servern. */
	hat_ueberfahrt?: boolean;
	/** Der gezeigte Konvoi, sobald er geteilt ist; `vehicles` nennt dann auch die anderen Gruppen. */
	gruppe?: TrackGruppe | null;
}
export interface TrackGate {
	requires_password: true;
	convoy_name: string;
	/** Rolle des Links — steht schon vor der Passworteingabe bereit. */
	scope?: ShareLinkScope;
}

async function trackRequest<T>(path: string, init: RequestInit = {}, sessionToken?: string): Promise<T> {
	const baseUrl = (import.meta.env.VITE_API_URL as string | undefined) ?? '';
	const headers: Record<string, string> = {
		'Content-Type': 'application/json',
		...(init.headers as Record<string, string>),
	};
	if (sessionToken) headers['X-Track-Token'] = sessionToken;
	const res = await fetch(`${baseUrl}${path}`, { ...init, headers });
	if (!res.ok) {
		const err = await res.json().catch(() => ({ detail: res.statusText }));
		throw new Error(err.detail ?? 'Request failed');
	}
	if (res.status === 204) return undefined as T;
	return res.json();
}

/** `fahrzeug` wählt nach dem Teilen die Gruppe, von der die Antwort handelt. */
const fuerFahrzeug = (fahrzeug?: string | null) => (fahrzeug ? `?${new URLSearchParams({ fahrzeug })}` : '');

export const trackApi = {
	get: (slug: string, sessionToken?: string, fahrzeug?: string | null) =>
		trackRequest<TrackPayload | TrackGate>(`/api/track/${slug}${fuerFahrzeug(fahrzeug)}`, {}, sessionToken),
	ueberfahrten: (slug: string, sessionToken?: string, signal?: AbortSignal, fahrzeug?: string | null) =>
		trackRequest<UeberfahrtLinkAntwort>(`/api/track/${slug}/ueberfahrten${fuerFahrzeug(fahrzeug)}`, { signal }, sessionToken),
	/**
	 * In welcher Gruppe das Fahrzeug fährt (`null` = nicht geteilt oder Fahrzeug unbekannt). Zählt nicht als Zugriff. `positions` nur, wenn es nicht der des Links ist.
	 */
	gruppe: (slug: string, sessionToken?: string, fahrzeug?: string | null) =>
		trackRequest<{ gruppe: TrackGruppe | null; positions: TrackPosition[] }>(
			`/api/track/${slug}/gruppe${fuerFahrzeug(fahrzeug)}`, {}, sessionToken),
	auth: (slug: string, password: string) =>
		trackRequest<{ token: string }>(`/api/track/${slug}/auth`, {
			method: 'POST',
			body: JSON.stringify({ password }),
		}),
};

export function isTrackGate(payload: TrackPayload | TrackGate): payload is TrackGate {
	return (payload as TrackGate).requires_password === true;
}

export interface AdminUser {
    id: string;
    email: string;
    first_name: string | null;
    last_name: string | null;
    is_active: boolean;
    is_superadmin: boolean;
    is_demo: boolean;
    mfa_enabled: boolean;
    created_at: string;
    orgs: { id: string; name: string; role: string }[];
}

export interface AdminUserCreate {
    email: string;
    /** Tippfehler-Vorschlag der Adressprüfung ausgeschlagen („trotzdem anlegen"). */
    email_bestaetigt?: boolean;
    /** Optional — when omitted the backend generates a strong random password. */
    password?: string;
    first_name?: string;
    last_name?: string;
    is_superadmin?: boolean;
    /** Optional org to assign the new user to on creation. */
    org_id?: string;
    org_role?: string;
}

export interface AdminUserUpdate {
    is_active?: boolean;
    is_superadmin?: boolean;
    email?: string;
    password?: string;
    first_name?: string;
    last_name?: string;
}

export interface AdminOrg {
    id: string;
    name: string;
    slug: string;
    owner_id: string | null;
    owner_email: string | null;
    member_count: number;
    is_demo: boolean;
}

export interface ApiKey {
    id: string;
    /** null for system-scoped keys — they belong to the instance, not a tenant. */
    organization_id: string | null;
    scope: 'organization' | 'system';
    name: string;
    prefix: string;
    role: string;
    created_at: string;
    last_used_at: string | null;
    expires_at: string | null;
    revoked: boolean;
}

export interface ApiKeyCreated extends ApiKey {
    /** Plaintext key — shown exactly once on creation. */
    key: string;
}

export interface ApiKeyCreate {
    name: string;
    role: string;
    expires_at?: string | null;
}

/** System keys carry no organization and no role — only a name and an expiry. */
export interface SystemApiKeyCreate {
    name: string;
    expires_at?: string | null;
}

export interface SmtpConfig {
    host: string;
    port: number;
    username: string;
    password: string;
    from_email: string;
    from_name: string;
    use_tls: 'starttls' | 'ssl' | 'false';
}

export interface SmtpConfigResponse {
    host: string;
    port: number;
    username: string;
    password_set: boolean;
    from_email: string;
    from_name: string;
    use_tls: string;
    configured: boolean;
}

/** IMAP-Zugang der Bounce-Auswertung (`services/bounces.py`). */
export interface ImapConfig {
    host: string;
    port: number;
    username: string;
    /** Leer = bisheriges behalten (ohne eigenes gilt das SMTP-Passwort). */
    password: string;
    use_tls: 'ssl' | 'starttls' | 'false';
    folder: string;
}

export interface ImapConfigResponse {
    host: string;
    port: number;
    username: string;
    password_set: boolean;
    use_tls: string;
    folder: string;
    configured: boolean;
    letzter_lauf: string | null;
    letzter_fehler: string | null;
    letzte_sperren: number | null;
}

/** Eine Adresse, die nach einem Rückläufer nichts mehr bekommt. */
export interface EmailSperre {
    id: string;
    email: string;
    status: string;
    diagnose: string | null;
    erstmals_at: string;
    zuletzt_at: string;
    anzahl: number;
}

/** Ein Rückläufer von vor der Kopfzeile `X-ConvoyPlan-Ref` (Vorschau, sperrt nichts). */
export interface AltbestandEintrag {
    email: string;
    status: string;
    diagnose: string | null;
    zuletzt: string | null;
    anzahl: number;
    /** Woher ConvoyPlan die Adresse kennt: `konto`, `demo`. */
    bekannt_als: string[];
    schon_gesperrt: boolean;
}

export const adminApi = {
    listUsers: () => api.get<AdminUser[]>('/api/admin/users'),
    createUser: (data: AdminUserCreate) => api.post<AdminUser>('/api/admin/users', data),
    updateUser: (id: string, data: AdminUserUpdate) => api.patch<AdminUser>(`/api/admin/users/${id}`, data),
    deleteUser: (id: string) => api.delete(`/api/admin/users/${id}`),
    addUserToOrg: (userId: string, orgId: string, role: string) =>
        api.post(`/api/admin/users/${userId}/orgs`, { org_id: orgId, role }),
    removeUserFromOrg: (userId: string, orgId: string) =>
        api.delete(`/api/admin/users/${userId}/orgs/${orgId}`),
    listOrgs: () => api.get<AdminOrg[]>('/api/admin/organizations'),
    createOrg: (data: { name: string; slug: string }) => api.post<AdminOrg>('/api/admin/organizations', data),
    updateOrg: (id: string, data: { owner_id: string }) => api.patch<AdminOrg>(`/api/admin/organizations/${id}`, data),
    deleteOrg: (id: string) => api.delete(`/api/admin/organizations/${id}`),
    /** Alle Daten einer Organisation als ZIP — Rückgabe bei Vertragsende. */
    exportOrg: (id: string, slug: string) =>
        downloadFile(`/api/admin/organizations/${id}/export`, exportDateiname(slug)),
    listApiKeys: (orgId: string) => api.get<ApiKey[]>(`/api/admin/organizations/${orgId}/api-keys`),
    createApiKey: (orgId: string, data: ApiKeyCreate) =>
        api.post<ApiKeyCreated>(`/api/admin/organizations/${orgId}/api-keys`, data),
    revokeApiKey: (orgId: string, keyId: string) =>
        api.delete(`/api/admin/organizations/${orgId}/api-keys/${keyId}`),
    listSystemApiKeys: () => api.get<ApiKey[]>('/api/admin/system-api-keys'),
    createSystemApiKey: (data: SystemApiKeyCreate) =>
        api.post<ApiKeyCreated>('/api/admin/system-api-keys', data),
    revokeSystemApiKey: (keyId: string) => api.delete(`/api/admin/system-api-keys/${keyId}`),
    getUpdateStatus: () => api.get<UpdateStatus>('/api/admin/update-status'),
    triggerUpdate: () => api.post<{ status: string }>('/api/admin/trigger-update', {}),
    getGithubTokenStatus: () => api.get<{ set: boolean; source: string | null }>('/api/admin/settings/github-token-set'),
    setGithubToken: (token: string) => api.put<void>('/api/admin/settings/github-token', { token }),
    getTrafficKeys: () => api.get<TrafficKeysResponse>('/api/admin/settings/traffic-keys'),
    setTrafficKeys: (data: { here_key?: string; tomtom_key?: string; provider?: string }) =>
        api.put<void>('/api/admin/settings/traffic-keys', data),
    getUpdateChannel: () => api.get<UpdateChannel>('/api/admin/settings/update-channel'),
    setUpdateChannel: (channel: UpdateChannelName) =>
        api.put<void>('/api/admin/settings/update-channel', { channel }),
    getUpdateMode: () => api.get<UpdateMode>('/api/admin/settings/update-mode'),
    setUpdateMode: (mode: 'auto' | 'notify', notify_on_auto?: boolean) =>
        api.put<void>('/api/admin/settings/update-mode',
            notify_on_auto === undefined ? { mode } : { mode, notify_on_auto }),
    getDemoSettings: () => api.get<DemoSettings>('/api/admin/settings/demo'),
    saveDemoSettings: (
        enabled: boolean,
        session_hours?: number,
        ip_cooldown_hours?: number,
        followup_enabled?: boolean,
    ) =>
        api.put<DemoSettings>('/api/admin/settings/demo', {
            enabled, session_hours, ip_cooldown_hours, followup_enabled,
        }),
    listDemoIpLocks: () => api.get<DemoIpLock[]>('/api/admin/demo-ip-locks'),
    releaseDemoIpLock: (ip: string) =>
        api.delete(`/api/admin/demo-ip-locks/${encodeURIComponent(ip)}`),
    listDemoIpAllowlist: () => api.get<DemoIpAllowlistEntry[]>('/api/admin/demo-ip-allowlist'),
    addDemoIpAllowlistEntry: (pattern: string, note?: string) =>
        api.post<DemoIpAllowlistEntry>('/api/admin/demo-ip-allowlist', { pattern, note }),
    removeDemoIpAllowlistEntry: (entryId: string) =>
        api.delete(`/api/admin/demo-ip-allowlist/${entryId}`),
    listDemoSessions: () => api.get<DemoSessionInfo[]>('/api/admin/demo-sessions'),
    getDemoStats: () => api.get<DemoStats>('/api/admin/demo-stats'),
    listDemoLeads: () => api.get<DemoLeadInfo[]>('/api/admin/demo-leads'),
    deleteDemoLead: (leadId: string) => api.delete(`/api/admin/demo-leads/${leadId}`),
    endDemoSession: (orgId: string) => api.delete(`/api/admin/demo-sessions/${orgId}`),
    extendDemoSession: (orgId: string, hours = 24) =>
        api.post<DemoSessionInfo>(`/api/admin/demo-sessions/${orgId}/extend`, { hours }),
    getSmtpSettings: () => api.get<SmtpConfigResponse>('/api/admin/settings/smtp'),
    saveSmtpSettings: (data: SmtpConfig) => api.put<void>('/api/admin/settings/smtp', data),
    testSmtp: () => api.post<{ status: string }>('/api/admin/settings/smtp/test', {}),
    getImapSettings: () => api.get<ImapConfigResponse>('/api/admin/settings/imap'),
    saveImapSettings: (data: ImapConfig) => api.put<void>('/api/admin/settings/imap', data),
    testImap: () => api.post<{ status: string }>('/api/admin/settings/imap/test', {}),
    imapAbrufen: () => api.post<{ gesperrt: number }>('/api/admin/settings/imap/abrufen', {}),
    imapAltbestand: () => api.post<AltbestandEintrag[]>('/api/admin/settings/imap/altbestand', {}),
    imapAltbestandSperren: (adressen: string[]) =>
        api.post<{ gesperrt: number; adressen: string[] }>('/api/admin/settings/imap/altbestand/sperren', { adressen }),
    listEmailSperren: () => api.get<EmailSperre[]>('/api/admin/email-sperren'),
    deleteEmailSperre: (id: string) => api.delete(`/api/admin/email-sperren/${id}`),
    sendUserPassword: (userId: string) => api.post<{ status: string; email: string }>(`/api/admin/users/${userId}/send-password`, {}),
    resetUserPassword: (userId: string) => api.post<{ password: string; email: string }>(`/api/admin/users/${userId}/reset-password`, {}),
    resetUserMfa: (userId: string) => api.post<{ status: string }>(`/api/admin/users/${userId}/reset-mfa`, {}),
    exportUserData: (userId: string) => api.get<Record<string, unknown>>(`/api/admin/users/${userId}/export`),
    eraseUserData: (userId: string) => api.delete(`/api/admin/users/${userId}/data`),
};

// stable = published releases; beta = numbered pre-releases (release
// candidates); nightly = every commit on main.
export type UpdateChannelName = 'stable' | 'beta' | 'nightly' | 'lts';

export interface UpdateStatus {
    deployed_sha: string | null;
    deployed_at: string | null;
    remote_sha: string | null;
    update_available: boolean;
    github_reachable: boolean;
    channel: UpdateChannelName;
    latest_release: string | null;   // (pre-)release tag the target resolves to (stable/beta/lts); null on nightly
    no_release: boolean;             // channel has no (pre-)release/build target yet
    ahead_of_release: boolean;       // deployed build is newer than the target tag (e.g. was on nightly)
    // Der Updater hält das automatische Update zurück, solange Nutzer angemeldet sind
    held_back?: { since: string; users: number; demo_users: number; drivers?: number; trackers?: number } | null;
}

export interface UpdateChannel {
    channel: UpdateChannelName;
    source: 'db' | 'env';
    env_channel: UpdateChannelName;
    lts_available: boolean;          // Lizenz schaltet LTS frei (lts_until nicht abgelaufen)
    lts_until: string | null;        // letzter Tag der LTS-Freigabe laut Lizenz
}

export interface TrafficKeyState {
    set: boolean;
    source: 'db' | 'env' | null;
}
export interface TrafficKeysResponse {
    here: TrafficKeyState;
    tomtom: TrafficKeyState;
    provider: string | null;
    forced: string;
}
export interface UpdateMode {
    mode: 'auto' | 'notify';
    source: 'db' | 'env';
    env_mode: 'auto' | 'notify';
    notify_on_auto: boolean;   // E-Mail an Superadmins nach automatischer Installation
}

export interface DemoSettings {
    enabled: boolean;
    source: 'db' | 'env';
    env_enabled: boolean;
    session_hours: number;
    /** Karenzzeit je IP-Adresse in Stunden; 0 = keine Sperre. */
    ip_cooldown_hours: number;
    /** Nachfrage-Mail nach Ablauf einer Sitzung. */
    followup_enabled: boolean;
    /** Ohne SMTP bleibt der Schalter oben wirkungslos. */
    smtp_configured: boolean;
}

export interface DemoIpLock {
    ip: string;
    last_created_at: string;
    blocked_until: string;
    sessions: number;
}

/** Dauerhaft von der Karenzzeit ausgenommene Adresse oder Netz (CIDR). */
export interface DemoIpAllowlistEntry {
    id: string;
    pattern: string;
    note: string | null;
    created_at: string;
    created_by: string | null;
}

export interface DemoSessionInfo {
    id: string;
    name: string;
    slug: string;
    created_at: string;
    expires_at: string;
    convoy_count: number;
    created_ip: string | null;
    created_location: string | null;
    /** Beim Start angegebene Kontaktdaten; null bei Sitzungen von vor der Abfrage. */
    contact_email: string | null;
    contact_name: string | null;
}

/** Kennzahlen für die Übersicht im Demo-Tab (in SQL gezählt, nicht aus den Listen). */
export interface DemoStats {
    sessions_open: number;
    sessions_expiring_24h: number;
    convoys_in_demo: number;
    leads_total: number;
    leads_last_7d: number;
    leads_last_30d: number;
    followups_sent: number;
    /** Sitzung abgelaufen, Mail steht im nächsten Durchgang an. */
    followups_due: number;
    /** Sitzung läuft noch — die Nachfrage kommt später. */
    followups_waiting: number;
    /** Nach drei Fehlversuchen aufgegeben. */
    followups_failed: number;
    unsubscribed: number;
    ip_locks_active: number;
    allowlist_entries: number;
}

/** Ein Interessent aus dem Demo-Start — bleibt über die Sitzung hinaus stehen. */
export interface DemoLeadInfo {
    id: string;
    email: string;
    first_name: string | null;
    last_name: string | null;
    org_slug: string;
    created_at: string;
    session_expires_at: string;
    /** false = die Demo-Umgebung ist bereits gelöscht. */
    session_active: boolean;
    followup_sent_at: string | null;
    followup_attempts: number;
    followup_error: string | null;
    unsubscribed_at: string | null;
}

// ── Regionswechsel ────────────────────────────────────────────────────────────

/** Aktuell aktive Kartenregion, gelesen aus `.region` (siehe backend/app/api/routes/region.py). */
export interface RegionCurrent {
    url: string;
    filename: string;
    java_opts: string;
    /**
     * Die Bestandteile der Karte als Geofabrik-Pfade, z. B.
     * `["europe/dach", "europe/italy"]`. Immer gefüllt — bei einer einzelnen
     * Region mit genau einem Eintrag. Nötig, weil eine zusammengesetzte Region
     * auf der Platte `merged-<hash>.osm.pbf` heißt: Der Name identifiziert die
     * Zusammensetzung, nennt sie aber nicht.
     */
    sources: string[];
}

/**
 * Ein Eintrag aus dem Geofabrik-Index (555 Regionen). `path` ist die
 * menschenlesbare Eltern-Kette, z. B. "Europe › Germany › Bayern" —
 * `size_bytes` liefert der Endpunkt bewusst nicht mit (immer `null` im
 * Backend, siehe geofabrik.list_regions()); Extract-Größen kommen
 * ausschließlich aus `preview()`.
 */
export interface RegionEntry {
    id: string;
    name: string;
    path: string;
    url: string;
}

/** Ergebnis der nebenwirkungsfreien Vorab-Rechnung (`POST /region/preview`). */
export interface RegionPreview {
    /** Regionspfade der Bestandteile, sortiert (z. B. "europe/germany"). */
    sources: string[];
    /** true bei mehr als einem Bestandteil. */
    composed: boolean;
    /** Paare (Oberregion, Unterregion) — erlaubt, aber verschwenderisch. */
    overlapping: [string, string][];
    extract_bytes: number;
    graph_bytes: number;
    ram_needed_bytes: number;
    ram_available_bytes: number;
    /**
     * Heap des laufenden GraphHopper, der im Wartungsmodus frei wird — sonst 0.
     * Ohne pausiertes Routing läuft GraphHopper während des Imports weiter und
     * gibt nichts her; früher wurde der Betrag trotzdem immer gutgeschrieben,
     * und das Panel meldete "knapp", wo der Updater mangels Speicher scheiterte.
     */
    ram_reclaimable_bytes: number;
    ram_effective_available_bytes: number;
    disk_needed_bytes: number;
    disk_free_bytes: number;
    duration_minutes: [number, number];
    verdict: 'ok' | 'knapp' | 'reicht nicht';
    reason: string;
}

/** Phasen aus docker/updater/switch-region.sh — Namen müssen exakt stimmen. */
export type RegionPhase =
    // 'queued': Die Anforderung liegt im geteilten Volume, der Updater hat sie
    // noch nicht aufgegriffen. Kommt nicht aus der Statusdatei des Updaters,
    // sondern leitet das Backend aus der Anforderung selbst ab — ohne diese
    // Phase zeigte das Panel zwischen Klick und Aufgreifen entweder nichts
    // oder das Ergebnis des vorigen Wechsels.
    //
    // 'scheduled': Die Anforderung trägt einen Zeitpunkt und wartet darauf —
    // womöglich stundenlang. Als 'queued' gemeldet stünde im Panel dauerhaft
    // "wartet auf den Updater", was nach Störung aussieht statt nach Plan.
    //
    // 'cancelled': Der Wechsel wurde vom Bediener abbestellt. Eigene Phase,
    // weil der Updater das frueher als 'failed' meldete — das Panel zeigte
    // einen roten Fehlerbalken ueber einer Aktion, die genau so gewollt war.
    | 'idle' | 'queued' | 'scheduled' | 'checking' | 'downloading' | 'merging'
    | 'importing' | 'switching' | 'cleaning' | 'done' | 'failed' | 'cancelled';

export interface RegionStatus {
    phase: RegionPhase;
    message?: string;
    at?: string;
    /** Nur bei phase === 'scheduled': ISO-Zeitpunkt des geplanten Starts. */
    scheduled_for?: string;
    /** Nur bei phase === 'scheduled': ob das Routing dabei pausiert wird. */
    pause_routing?: boolean;
    /**
     * Nur solange GraphHopper außerhalb eines Wechsels seinen Graphen baut
     * (nach Update oder Neustart) oder ein solcher Bau über der Frist hängt.
     */
    graph_build?: GraphBuild;
    /**
     * Fällig (ohne Termin oder Termin verstrichen), aber der Updater hält den
     * Wechsel zurück, bis GraphHopper seinen laufenden Graph-Aufbau beendet hat.
     */
    waiting_for_graph?: boolean;
    /**
     * Nur bei einer Endphase: Ein Superadmin hat genau diesen Endstatus mit
     * „Schließen" quittiert. Das Panel klappt ihn dann nicht wieder auf.
     */
    seen?: boolean;
}

export interface GraphBuild {
    phase: 'download' | 'import' | 'haengt';
    /** Beginn des Imports; beim Download unbekannt. */
    since: string | null;
    /** Ab wann ein Import als hängend gilt (dieselbe Frist wie im Updater). */
    grace_hours: number;
}

/** Optionen für Vorab-Rechnung und Wechsel. */
export interface RegionSwitchOptions {
    /**
     * Routing während des Imports anhalten. Macht den Heap des laufenden
     * GraphHopper für den Import frei — ohne das ist eine große kombinierte
     * Karte auf einer Maschine mit knappem Speicher nicht baubar. Preis: keine
     * Routenplanung, bis der Wechsel durch ist.
     */
    pauseRouting?: boolean;
    /** ISO-Zeitpunkt, zu dem der Updater starten soll. Ohne Angabe: sofort. */
    scheduledFor?: string;
}

export const regionApi = {
    current: () => api.get<RegionCurrent>('/api/admin/region'),
    list: () => api.get<RegionEntry[]>('/api/admin/regions'),
    preview: (urls: string[], opts: RegionSwitchOptions = {}) =>
        api.post<RegionPreview>('/api/admin/region/preview', {
            urls,
            pause_routing: opts.pauseRouting ?? false,
        }),
    switch: (urls: string[], opts: RegionSwitchOptions = {}) =>
        api.post<{ status: string }>('/api/admin/region', {
            urls,
            pause_routing: opts.pauseRouting ?? false,
            // Nur mitschicken, wenn wirklich ein Termin gewählt wurde: `null`
            // bedeutet serverseitig dasselbe wie "fehlt", aber ein leerer
            // String käme als Validierungsfehler zurück.
            ...(opts.scheduledFor ? { scheduled_for: opts.scheduledFor } : {}),
        }),
    status: () => api.get<RegionStatus>('/api/admin/region/status'),
    cancel: () => api.post<{ status: string }>('/api/admin/region/cancel', {}),
    /** Beendeten Wechsel quittieren — genau den, der angezeigt wurde (409 sonst). */
    seen: (phase: RegionPhase, at: string) =>
        api.post<void>('/api/admin/region/seen', { phase, at }),
    /**
     * SSE-Strom der Live-Ausgabe des Updaters (`region.log`) — inklusive der
     * Ausgabe des Import-Containers. Ohne ihn zeigte das Terminal nur die
     * fünf bis acht Phasenmeldungen aus `status()`, bei einem zweistündigen
     * Import also eine einzige Zeile.
     *
     * Kurzlebiges Stream-Ticket als Query-Parameter, weil EventSource keinen
     * Authorization-Header setzen kann (wie `usersApi.onlineStream` und das
     * Update-Log). `null`, wenn kein Ticket zu bekommen ist — der Aufrufer
     * entscheidet, was er dem Bediener dann anzeigt.
     */
    logStream: async (): Promise<EventSource | null> => {
        const ticket = await getStreamTicket();
        if (!ticket) return null;
        return new EventSource(`/api/admin/region/log?token=${encodeURIComponent(ticket)}`);
    },
};

// ── Systemübersicht ───────────────────────────────────────────────────────────

export interface DiskUsage {
    path: string;
    total_bytes: number;
    used_bytes: number;
    free_bytes: number;
    percent: number;
}

export interface ContainerInfo {
    name: string;
    image: string;
    /** running | exited | restarting | created | paused | dead */
    state: string;
    status: string;
    health: 'healthy' | 'unhealthy' | 'starting' | null;
    created_at: number | null;
    restart_count: number | null;
    cpu_percent: number | null;
    mem_bytes: number | null;
    mem_limit_bytes: number | null;
    mem_percent: number | null;
}

export interface DockerReport {
    available: boolean;
    reason: string | null;
    engine_version: string | null;
    total: number;
    running: number;
    unhealthy: number;
    containers: ContainerInfo[];
}

export interface HostMetrics {
    cpu_percent: number | null;
    cpu_count: number | null;
    load1: number | null;
    load5: number | null;
    load15: number | null;
    uptime_seconds: number | null;
    mem_total_bytes: number | null;
    mem_used_bytes: number | null;
    mem_available_bytes: number | null;
    mem_percent: number | null;
    swap_total_bytes: number | null;
    swap_used_bytes: number | null;
    disk_total_bytes: number | null;
    disk_used_bytes: number | null;
    disk_percent: number | null;
    disk_read_bytes_s: number | null;
    disk_write_bytes_s: number | null;
    disk_util_percent: number | null;
    /** PSI „some avg10" — Anteil der Zeit mit Wartezeit auf die Ressource. */
    psi_cpu_avg10: number | null;
    psi_mem_avg10: number | null;
    psi_io_avg10: number | null;
    psi_io_avg60: number | null;
    disks: DiskUsage[];
}

export interface SystemOverview {
    checked_at: string;
    collector: {
        enabled: boolean;
        interval_s: number;
        last_sample_at: string | null;
        raw_retention_days: number;
        daily_retention_days: number;
        /** Knoten, der geantwortet hat (`NODE_ID`, sonst Hostname). */
        node_id: string;
    };
    host: HostMetrics;
    docker: DockerReport;
    database: {
        size_bytes: number | null;
        connections: number | null;
        users: number | null;
        organizations: number | null;
        convoys: number | null;
    };
    /** Portalnutzung. `active_users`/`unique_users_today` zählen ausschließlich
     *  reguläre Portalnutzer — Demo-Besucher und Superadmins stehen daneben. */
    usage: {
        active_users: number;
        active_demo_users: number;
        active_admin_users: number;
        active_orgs: number;
        window_seconds: number;
        requests_since_flush: number;
        errors_since_flush: number;
        avg_response_ms: number | null;
        unique_users_today: number;
        unique_demo_users_today: number;
        unique_admin_users_today: number;
        logins_24h: number;
        /** Offene Tracking-WebSockets dieses Knotens. */
        live_connections: number;
    };
}

/** Ein Punkt der Zeitreihe. Feldnamen entsprechen den Metrik-Spalten; je nach
 *  Auflösung kommen aggregierte Zusatzfelder (…_max) dazu. */
export interface MetricPoint {
    t: string;
    [key: string]: number | string | null;
}

export interface MetricSeries {
    resolution: 'raw' | 'hour' | 'day';
    from: string;
    to: string;
    points: MetricPoint[];
}

/** Nutzung eines Tages, nach Gruppen getrennt: `users` sind reguläre
 *  Portalnutzer, `demo_users` Probesitzungen, `admin_users` Superadmins im
 *  Admin-Portal. */
export interface UsageDay {
    day: string;
    users: number;
    demo_users: number;
    admin_users: number;
    orgs: number;
    requests: number;
    demo_requests: number;
    admin_requests: number;
}

export interface UsageHistory {
    from: string;
    to: string;
    unique_users: number;
    unique_demo_users: number;
    unique_admin_users: number;
    days: UsageDay[];
}

export interface MonthlyReport {
    month: string;
    from: string;
    to: string;
    generated_at: string;
    days_covered: number;
    summary: Record<string, number | string | null>;
    days: MetricPoint[];
    usage_by_day: UsageDay[];
}

export type MetricRange = '1h' | '6h' | '24h' | '7d' | '30d' | '90d' | '365d';

export const systemApi = {
    overview: () => api.get<SystemOverview>('/api/admin/system/overview'),
    containers: (withStats = true) =>
        api.get<DockerReport>(`/api/admin/system/containers?with_stats=${withStats}`),
    history: (range: MetricRange, resolution: 'auto' | 'raw' | 'hour' | 'day' = 'auto') =>
        api.get<MetricSeries>(`/api/admin/system/history?range=${range}&resolution=${resolution}`),
    usage: (days = 30) => api.get<UsageHistory>(`/api/admin/system/usage?days=${days}`),
    reportMonths: () =>
        api.get<{ months: string[]; current: string }>('/api/admin/system/reports/months'),
    monthlyReport: (month: string) =>
        api.get<MonthlyReport>(`/api/admin/system/reports/monthly?month=${month}`),
    sampleNow: () =>
        api.post<{ status: string; captured_at: string }>('/api/admin/system/sample', {}),
    /** Monatsbericht als Datei herunterladen (der Endpunkt braucht den Token,
     *  ein einfacher Link würde ihn nicht mitschicken). */
    downloadReport: (month: string, format: 'csv' | 'pdf') =>
        downloadFile(
            `/api/admin/system/reports/monthly?month=${month}&format=${format}`,
            `convoyplan-systembericht-${month}.${format}`,
        ),
    downloadHistoryCsv: (range: MetricRange, resolution: 'auto' | 'raw' | 'hour' | 'day' = 'auto') =>
        downloadFile(
            `/api/admin/system/history?range=${range}&resolution=${resolution}&format=csv`,
            `convoyplan-verlauf-${range}.csv`,
        ),
};

export interface BrandingData {
    app_name: string;
    logo_main_url: string | null;
    logo_horizontal_url: string | null;
    color_primary: string;
    color_primary_hover: string;
    color_accent: string;
    color_bg: string;
    color_surface: string;
    color_nav_bg: string;
    color_nav_text: string;
    color_text: string;
    color_text_muted: string;
}

export interface BrandingUpdate {
    app_name: string;
    color_primary: string;
    color_primary_hover: string;
    color_accent: string;
    color_bg: string;
    color_surface: string;
    color_nav_bg: string;
    color_nav_text: string;
    color_text: string;
    color_text_muted: string;
}

export const brandingApi = {
    get: () => api.get<BrandingData>('/api/branding'),
    update: (data: BrandingUpdate) => api.put<BrandingData>('/api/branding', data),
    uploadLogo: (slot: 'main' | 'horizontal', file: File) =>
        uploadFile<BrandingData>(`/api/branding/logo/${slot}`, file),
};

// Org-scoped Branding: wirkt nur für die eigene Organisation (Org-Admin),
// nie plattformweit. reset() entfernt alle Overrides → Plattform-Branding.
export const orgBrandingApi = {
    get: () => api.get<BrandingData>('/api/org/branding'),
    update: (data: BrandingUpdate) => api.put<BrandingData>('/api/org/branding', data),
    uploadLogo: (slot: 'main' | 'horizontal', file: File) =>
        uploadFile<BrandingData>(`/api/org/branding/logo/${slot}`, file),
    reset: () => api.delete<BrandingData>('/api/org/branding'),
};

// Marschbefehl aus der Word-Vorlage der Organisation
// (backend/app/services/marschbefehl_vorlage.py).
export interface MarschbefehlVorlageStatus {
    eigene: boolean;
    dateiname: string | null;
    groesse: number | null;
    hochgeladen_at: string | null;
}

export interface VorlageFeld {
    name: string;
    beschreibung: string;
}

export interface VorlageFelder {
    gruppen: { name: string; titel: string; felder: VorlageFeld[] }[];
    listen: { name: string; titel: string; felder: VorlageFeld[] }[];
}

export const marschbefehlVorlageApi = {
    status: () => api.get<MarschbefehlVorlageStatus>('/api/org/marschbefehl-vorlage'),
    felder: () => api.get<VorlageFelder>('/api/org/marschbefehl-vorlage/felder'),
    beispiel: () => downloadFile('/api/org/marschbefehl-vorlage/beispiel', 'Marschbefehl-Vorlage.docx'),
    eigene: (dateiname: string) => downloadFile('/api/org/marschbefehl-vorlage/datei', dateiname),
    hochladen: (file: File) => uploadFile<MarschbefehlVorlageStatus>('/api/org/marschbefehl-vorlage', file),
    entfernen: () => api.delete<MarschbefehlVorlageStatus>('/api/org/marschbefehl-vorlage'),
};

export interface ZusatzKanal {
    name: string;
    kanal: string;
}

export type LeitstelleStatus = 'global' | 'local' | 'pending' | 'rejected';

export interface Leitstelle {
    id: string;
    name: string;
    anrufgruppe: string;
    zusatz_kanaele: ZusatzKanal[];
    has_geometry: boolean;
    district_codes: string[];
    org_id: string | null;
    org_name: string | null;
    status: LeitstelleStatus;
    proposed_by_org_id: string | null;
    proposed_by_org_name: string | null;
    review_note: string | null;
    /** Anpassung einer globalen Leitstelle durch die eigene Organisation: deren Kennung. */
    basis_id?: string | null;
    basis_name?: string | null;
    /** Die globale wurde geändert, seit die Anpassung von ihr abgeleitet ist. */
    basis_geaendert?: boolean;
    /** Nur an Änderungsvorschlägen: was sich gegenüber der globalen ändert. */
    aenderungen?: LeitstelleAenderung[] | null;
    /** Abgleich zwischen Instanzen: Kennung im zentralen Katalog, Stand der Übernahme. */
    zentral_id?: string | null;
    zentral_stand?: string | null;
    /** Einreichung beim Hersteller: offen, abgelehnt, erledigt. */
    zentral_einreichung?: 'offen' | 'abgelehnt' | 'erledigt' | null;
    zentral_hinweis?: string | null;
    /** Hosting-Server: Adresse der Instanz, von der ein Vorschlag kam. */
    herkunft?: string | null;
}

export interface LeitstellenAbgleichErgebnis {
    zeit: string;
    fehler: string | null;
    lizenziert?: boolean;
    /** Version des signierten Stands; null = unsignierter Katalog (älterer Hosting-Server). */
    stand?: number | null;
    katalog?: number;
    neu?: number;
    aktualisiert?: number;
    entfernt?: number;
    geloest?: string[];
    unveraendert?: number;
    konflikte?: { id: string; name: string; gruppen: ('gebiet' | 'funk')[]; zentral_name: string; zentral_stand: string }[];
    kollisionen?: { name: string; mit: string[] }[];
}

export interface LeitstellenAbgleichStatus {
    aktiv: boolean;
    zentrale: string | null;
    ergebnis: LeitstellenAbgleichErgebnis | null;
}

/** Datenbezug (Hosting-Server): wer gepflegte Daten geholt hat, Sperren. */
export interface DatenbezugLizenz {
    lizenz_fp: string;
    lizenz_id: string | null;
    kunde: string | null;
    instanzen: string[];
    abrufe: number;
    abgelehnt: number;
    ips: number;
    zuletzt: string;
    letztes_ergebnis: string;
    gesperrt: boolean;
}

export interface DatenbezugAbruf {
    zeit: string;
    datensatz: string;
    instanz: string | null;
    lizenz_fp: string | null;
    kunde: string | null;
    ip: string | null;
    ergebnis: string;
}

export interface DatenbezugSperre {
    id: string;
    art: 'lizenz' | 'instanz';
    wert: string;
    grund: string | null;
    seit: string;
    von: string | null;
}

export interface DatenbezugUebersicht {
    tage: number;
    lizenzen: DatenbezugLizenz[];
    abgelehnt: DatenbezugAbruf[];
    sperren: DatenbezugSperre[];
    gruende: Record<string, string>;
}

export const datenbezugApi = {
    /** 404 auf einer selbst gehosteten Instanz — dort gibt es nichts auszuliefern. */
    uebersicht: () => api.get<DatenbezugUebersicht>('/api/admin/datenbezug'),
    sperren: (art: 'lizenz' | 'instanz', wert: string, grund?: string) =>
        api.post<DatenbezugSperre>('/api/admin/datenbezug/sperren', { art, wert, grund: grund || null }),
    entsperren: (id: string) => api.delete(`/api/admin/datenbezug/sperren/${id}`),
};

/** Veröffentlichte Datenstände (Hosting-Server, backend/app/services/datenstand.py). */
export interface DatenstandAenderung {
    anzahl: number;
    namen: string[];
}

export interface DatenstandAenderungen {
    neu: DatenstandAenderung;
    geaendert: DatenstandAenderung;
    entfernt: DatenstandAenderung;
}

export interface DatenstandUebersicht {
    datensatz: string;
    label: string;
    verlauf: { version: number; erstellt_at: string; erstellt_von: string | null; anzahl: number; aenderungen: DatenstandAenderungen }[];
    entwurf: DatenstandAenderungen;
    signatur: { privat_gesetzt: boolean; oeffentlich_im_code: boolean; passen: boolean };
}

export const datenstandApi = {
    /** Alle registrierten Datensätze (backend/app/services/datensaetze.py); 404 selbst gehostet. */
    liste: () => api.get<{ name: string; label: string; version: number | null }[]>('/api/admin/datenstaende'),
    /** 404 auf einer selbst gehosteten Instanz. */
    uebersicht: (datensatz: string) => api.get<DatenstandUebersicht>(`/api/admin/datenstaende/${datensatz}`),
    veroeffentlichen: (datensatz: string) => api.post<DatenstandUebersicht>(`/api/admin/datenstaende/${datensatz}`, {}),
};

export interface RastplatzDaten {
    name: string;
    lat: number;
    lon: number;
    art: RastplatzArt;
    stellplaetze_lkw: number | null;
    max_laenge_m: number | null;
    /** Fahrtrichtung, in der die Anlage erreichbar ist (0 = Nord, 90 = Ost); null = beidseitig. */
    fahrtrichtung_grad: number | null;
    richtung: string | null;
    versorgung: RastplatzVersorgung[];
    hinweis: string | null;
}
export interface Rastplatz extends RastplatzDaten {
    id: string;
    aktualisiert_at: string | null;
    quelle: 'redaktion' | 'osm';
    osm_ref: string | null;
    /** Kennung im Stellplatz-Informationsdienst (nur Hosting-Server); angehängt oder eigen. */
    sid_ref?: string | null;
    /** Der Eintrag stammt ganz aus dem SID (nicht nur angehängt). */
    sid_eigen?: boolean;
}
export interface RastplatzOsmGruppe { anzahl: number; namen: string[]; }
/** Vorschau bzw. Ergebnis eines OSM-Imports (backend/app/services/rastplatz_osm.py). */
export interface RastplatzOsmPlan {
    land: string;
    neu: RastplatzOsmGruppe;
    aktualisiert: RastplatzOsmGruppe;
    unveraendert: number;
    von_hand: RastplatzOsmGruppe;
    entfernt: RastplatzOsmGruppe;
    neben_redaktion: RastplatzOsmGruppe;
    entfernen_ausgesetzt: boolean;
}
/** Hintergrundauftrag des OSM-Imports (`GET …/osm/auftrag`); höchstens einer je Instanz. */
export interface RastplatzOsmAuftrag {
    id: string;
    /** Fehlt bei Aufträgen von vor dem SID-Import: dann OSM. */
    quelle?: 'osm' | 'sid';
    art: 'vorschau' | 'uebernehmen';
    land: string;
    zustand: 'laeuft' | 'fertig' | 'fehler';
    gestartet: string;
    beendet: string | null;
    ergebnis: RastplatzOsmPlan | null;
    fehler: string | null;
}
export interface RastplatzAbgleich {
    zeit: string;
    fehler: string | null;
    stand: number | null;
    anzahl: number | null;
    uebernommen: boolean;
}
export interface RastplaetzeUebersicht {
    /** true auf dem Hosting-Server: hier wird gepflegt. Selbst gehostet nur lesend. */
    pflege: boolean;
    eintraege: Rastplatz[];
    abgleich: RastplatzAbgleich | null;
    abgleich_aktiv: boolean;
}
export interface RastplatzImport { angelegt: number; doppelt: string[]; ungueltig: string[]; }

export const rastplaetzeApi = {
    liste: () => api.get<RastplaetzeUebersicht>('/api/admin/rastplaetze'),
    anlegen: (d: RastplatzDaten) => api.post<Rastplatz>('/api/admin/rastplaetze', d),
    aendern: (id: string, d: RastplatzDaten) => api.put<Rastplatz>(`/api/admin/rastplaetze/${id}`, d),
    loeschen: (id: string) => api.delete<void>(`/api/admin/rastplaetze/${id}`),
    importieren: (geojson: { features: unknown[] }) => api.post<RastplatzImport>('/api/admin/rastplaetze/import', { features: geojson.features }),
    abgleichen: () => api.post<RastplaetzeUebersicht>('/api/admin/rastplaetze/abgleich', {}),
    osmLaender: () => api.get<{ code: string; name: string }[]>('/api/admin/rastplaetze/osm/laender'),
    osmVorschau: (land: string) => api.post<RastplatzOsmAuftrag>('/api/admin/rastplaetze/osm/vorschau', { land }),
    osmUebernehmen: (land: string) => api.post<RastplatzOsmAuftrag>('/api/admin/rastplaetze/osm/uebernehmen', { land }),
    osmAuftrag: () => api.get<RastplatzOsmAuftrag | null>('/api/admin/rastplaetze/osm/auftrag'),
    sidStand: () => api.get<RastplatzSidStand>('/api/admin/rastplaetze/sid'),
    sidVorschau: () => api.post<RastplatzSidAuftrag>('/api/admin/rastplaetze/sid/vorschau', {}),
    sidUebernehmen: () => api.post<RastplatzSidAuftrag>('/api/admin/rastplaetze/sid/uebernehmen', {}),
    sidFreigabe: (freigegeben: boolean) => api.put<RastplatzSidStand>('/api/admin/rastplaetze/sid/freigabe', { freigegeben }),
    sidEntfernen: () => api.post<RastplatzSidStand>('/api/admin/rastplaetze/sid/entfernen', {}),
    /** Der laufende oder letzte Auftrag — derselbe Abruf wie beim OSM-Import (`quelle`). */
    sidAuftrag: () => api.get<RastplatzSidAuftrag | null>('/api/admin/rastplaetze/osm/auftrag'),
};

/** Stellplatz-Informationsdienst von Toll Collect (backend/app/services/rastplatz_sid.py). */
export interface RastplatzSidStand {
    eingerichtet: boolean;
    freigegeben: boolean;
    eigene: number;
    angehaengt: number;
    quelle: string;
    hinweis: string;
}
export interface RastplatzSidPlan {
    neu: RastplatzOsmGruppe;
    angehaengt: RastplatzOsmGruppe;
    aktualisiert: RastplatzOsmGruppe;
    unveraendert: number;
    von_hand: RastplatzOsmGruppe;
    entfernt: RastplatzOsmGruppe;
    entfernen_ausgesetzt: boolean;
}
export interface RastplatzSidAuftrag extends Omit<RastplatzOsmAuftrag, 'ergebnis' | 'quelle'> {
    quelle?: 'osm' | 'sid';
    ergebnis: RastplatzSidPlan | RastplatzOsmPlan | null;
}

export interface LeitstelleAenderung {
    feld: 'name' | 'anrufgruppe' | 'zusatz_kanaele' | 'district_codes' | 'geometry' | string;
    vorher: unknown;
    nachher: unknown;
    hinzu?: unknown[] | null;
    entfernt?: unknown[] | null;
}

export interface LeistelleDetail extends Leitstelle {
    geometry_geojson: object | null;
}

export interface LeitstellePayload {
    name: string;
    anrufgruppe: string;
    zusatz_kanaele: ZusatzKanal[];
    district_codes?: string[] | null;
}

export interface LicenseStatus {
    valid: boolean;
    demo_mode: boolean;
    license_id: string | null;
    customer: string | null;
    email: string | null;
    issued: string | null;
    expires: string | null;
    /** Tage bis zum letzten gültigen Tag (0 = heute, negativ = abgelaufen); null ohne lesbares Datum. */
    expires_in_days: number | null;
    /** Ob Portal und Banner auf den nahen Ablauf hinweisen sollen (≤ 30 Tage, Schlüssel noch gültig). */
    expiry_warning: boolean;
    max_users: number | null;
    instance_id: string;
    key_source: string | null;
    error: string | null;
    /** Vertragsart aus dem Schlüssel; "legacy" bei Schlüsseln vor Payload v2. */
    contract: 'free' | 'wartung_basis' | 'wartung_plus' | 'hosting' | 'individuell' | 'legacy' | string | null;
    contract_until: string | null;
    contract_ended: boolean;
    /** Was der Schlüssel erlaubt; null = unbegrenzt. */
    max_orgs: number | null;
    /** Was fürs Anlegen gerade gilt (Vertragsende und Demo eingerechnet); null = unbegrenzt. */
    orgs_limit: number | null;
    orgs_count: number;
    /** Fassung des Schlüssels (1, 2 oder 3 = Lizenzserver). */
    license_version?: number;
    /** Kundennummer aus einer Lizenz v3. */
    kunde?: string | null;
    module?: string[];
    /** Vom Lizenzserver ausdrücklich widerrufen — nicht abgelaufen, nicht falsch. */
    revoked?: boolean;
    /** Hosting nur mit Lizenzmodul `hosting` (backend/app/services/betriebsart.py). */
    hosting?: {
        betriebsart: string;
        gewuenscht: string;
        hosting_erlaubt: boolean;
        hosting_grund: string;
        hosting_lizenz_abgelaufen: boolean;
    };
    /**
     * Der Instanzschlüssel wurde neu erzeugt, weil der alte nicht mehr lesbar war
     * (MFA_ENCRYPTION_KEY oder JWT_SECRET geändert). `lizenz_betroffen`: die
     * gespeicherte Lizenz v3 ist an den alten gebunden. null = nichts offen.
     */
    instanzschluessel_neu?: { seit: string; lizenz_betroffen: boolean } | null;
    /**
     * Der gespeicherte Instanzschlüssel lässt sich nicht entschlüsseln — meist fehlt
     * dem Backend die .env. Er bleibt unverändert; eine Lizenz v3 gilt bis zur Abhilfe
     * nicht (`lizenz_betroffen`). null = lesbar. Fehlt bei älteren Backends.
     */
    instanzschluessel_nicht_lesbar?: { meldung: string; hinweis: string; lizenz_betroffen: boolean } | null;
}

/** Ein Hinweis des Lizenzservers an die Superadmins dieser Instanz. */
export interface LizenzHinweis {
    id: string;
    stufe: 'info' | 'warnung' | 'dringend';
    text: string;
}

/** Stand der Meldung an den Lizenzserver (backend/app/api/routes/license.py). */
export interface LizenzMeldung {
    aktiv: boolean;
    lizenzserver: string | null;
    /** Ohne Lizenz darf die Instanz schweigen (LIZENZ_MELDUNG=false). */
    abschaltbar: boolean;
    abgeschaltet: boolean;
    seq: number;
    letzter_versuch: string | null;
    letzter_erfolg: string | null;
    letzter_fehler: string | null;
    naechste: string | null;
    /** false: angenommen, aber die Antwort war nicht prüfbar und bewirkt nichts. */
    geprueft: boolean | null;
    hinweise: LizenzHinweis[];
    lizenz_neu_umgebung: boolean;
    letzte_meldedatei: string | null;
    /** Genau das, was zuletzt hinausging. */
    letzte_nutzlast: Record<string, unknown> | null;
    /** Was die nächste Meldung enthielte. */
    vorschau: Record<string, unknown>;
}

/** Aktivierung per Code beim Lizenzserver (backend/app/services/lizenz_aktivierung_lauf.py). */
export interface LizenzAktivierung {
    lizenzserver: string | null;
    /** Ob es eine Anfrage gibt (eingelöst, abgeholt oder gescheitert). */
    anfrage: boolean;
    zustand: 'angefragt' | 'aktiviert' | 'ungueltig' | 'zurueckgezogen' | null;
    /** Die letzten vier Zeichen des eingelösten Codes — der Code selbst bleibt nirgends liegen. */
    code_ende: string | null;
    angefragt: string | null;
    ausgestellt: string | null;
    letzte_abfrage: string | null;
    letzter_fehler: string | null;
    /** Die Instanz fragt noch nach (im Hintergrund jede Minute). */
    offen: boolean;
    /** LICENSE_KEY aus der Umgebung schlägt die gespeicherte Lizenz. */
    umgebung: boolean;
    /** Name der ersten Organisation, als Vorschlag für den Betreiber. */
    betreiber_vorschlag: string;
}

/** Aktivierungsdatei für Instanzen ohne Verbindung (PROTOKOLL.md im Lizenzserver-Repo). */
export interface Aktivierungsdatei {
    v: number;
    art: 'convoyplan-aktivierung';
    zeit: string;
    koerper: string;
    signatur: string;
}

/** Plan, Nutzung und Hinweise einer Organisation (backend/app/api/routes/org_plans.py). */
export interface OrgPlanState {
    plan: string | null;
    label: string | null;
    max_vehicles: number | null;
    max_planners: number | null;
    max_trackers: number | null;
    valid_until: string | null;
    vehicles: number;
    planners: number;
    trackers: number;
    vehicles_over: boolean;
    planners_over: boolean;
    trackers_over: boolean;
    expired: boolean;
    locked: boolean;
    days_left: number | null;
    locked_from: string | null;
}

export interface AdminOrgPlanRow extends OrgPlanState {
    organization_id: string;
    organization_name: string;
    organization_slug: string;
    note: string | null;
    updated_at: string | null;
}

export interface OrgPlanCatalogEntry {
    plan: string;
    label: string;
    max_vehicles: number | null;
    max_planners: number | null;
    max_trackers: number | null;
    laufzeit_tage: number | null;
}

/** Fehlt ein Grenzwert, gilt der Katalog; ausdrücklich null heißt unbegrenzt. */
export interface OrgPlanSet {
    plan: string;
    max_vehicles?: number | null;
    max_planners?: number | null;
    max_trackers?: number | null;
    valid_until?: string | null;
    note?: string | null;
}

export interface McpScopeInfo {
    scope: string;
    label: string;
}

export interface McpOrgChoice {
    id: string;
    name: string;
    slug: string;
    role: string;
    /**
     * Ob die Organisation den Zugriff über die KI-Schnittstelle überhaupt
     * freigegeben hat. Standard ist nein — dann hilft auch die Rolle nicht,
     * und die Organisation steht nur als Erklärung in der Liste.
     */
    mcp_enabled: boolean;
    /**
     * Welche Ausschnitte der Fachdaten diese Organisation freigibt. Nicht
     * wählbar, sondern eine Einstellung der Organisation — steht dort, weil
     * es die Verbindung genauso begrenzt wie die Berechtigungen.
     */
    bereiche: { bereich: string; label: string }[];
    /** Welche der angefragten Berechtigungen diese Organisation hergibt. */
    grantable_scopes: string[];
    /**
     * Was die Rolle darüber hinaus hergäbe, das Programm aber nicht
     * angefragt hat. Anzukreuzen, nicht vorausgewählt — manche Clients
     * (ChatGPT etwa) fragen einmalig beim Verbinden und können später nicht
     * nachfordern.
     */
    optional_scopes: string[];
}

export interface McpConsentRequest {
    client_id: string;
    /** Selbstauskunft aus der Registrierung — siehe client_name_verified. */
    client_name: string;
    /**
     * Immer false. Der Name stammt aus der Client-Registrierung, und
     * registrieren darf sich jeder. Die Oberfläche muss ihn entsprechend
     * kennzeichnen; verlässlich ist nur redirect_host.
     */
    client_name_verified: boolean;
    /** Der überprüfte Host der registrierten Redirect-URI. */
    redirect_host: string;
    requested_scopes: McpScopeInfo[];
    /** Beschriftungen der Berechtigungen, die das Programm nicht angefragt hat. */
    optional_scopes: McpScopeInfo[];
    organizations: McpOrgChoice[];
    /** Wann die Anfrage verfällt (ISO-8601). */
    expires_at: string;
}

export const mcpApi = {
    readConsentRequest: (request: string) =>
        api.get<McpConsentRequest>(`/api/mcp/consent?request=${encodeURIComponent(request)}`),
    decide: (
        request: string,
        approve: boolean,
        organization_id: string | null,
        scopes: string[] | null = null
    ) =>
        api.post<{ redirect_url: string }>('/api/mcp/consent', {
            request,
            approve,
            organization_id,
            scopes,
        }),
};

/** Ein anzukreuzendes Kästchen samt Beschriftung, vom Server geliefert. */
export interface McpWahlmoeglichkeit {
    wert: string;
    label: string;
}

export interface OrgMcpPolicy {
    enabled: boolean;
    /** Ob der Betreiber das Modul „KI-Zugriff" freigeschaltet hat; sonst ist `enabled` false. */
    modul_freigegeben: boolean;
    scopes: string[];
    bereiche: string[];
    /** Ob je etwas eingestellt wurde — trennt „abgeschaltet" von „nie angefasst". */
    konfiguriert: boolean;
    /** Der Schalter des Betreibers. Ohne ihn nützt die eigene Freigabe nichts. */
    instanz_aktiv: boolean;
    verbindungs_url: string;
    verfuegbare_scopes: McpWahlmoeglichkeit[];
    verfuegbare_bereiche: McpWahlmoeglichkeit[];
    /** Steht nicht zur Wahl: ohne ihn käme keine Verbindung zustande. */
    basis_scope: string;
    aktive_verbindungen: number;
    updated_at: string | null;
}

export interface OrgMcpConnection {
    family_id: string;
    client_id: string;
    /** Selbstauskunft aus der Registrierung, ungeprüft. */
    client_name: string;
    user_id: string;
    user_email: string | null;
    scopes: string[];
    created_at: string;
    last_used_at: string | null;
    expires_at: string;
}

// ── Öffentliche Aktionsseiten ─────────────────────────────────────────────
// Verwaltung im Org-Admin. Ausgeliefert wird die Seite vom EventTracker
// (eigenes Repo), der `endpoint` mit dem Abruf-Token abholt.

export type AktionsseitenThema = 'neutral' | 'weihnachten';

export interface AktionsseiteKonvoi {
    convoy_id: string;
    display_name: string;
    destination_label: string | null;
    /** Eigener Zielpunkt; ohne ihn gilt das Ziel aus der Planung, sonst der letzte Wegpunkt. */
    destination_point: { lat: number; lon: number } | null;
    color: string | null;
}

export interface Aktionsseite {
    id: string;
    slug: string;
    title: string;
    subtitle: string | null;
    facts: string | null;
    theme: AktionsseitenThema;
    delay_minutes: number;
    show_destination: boolean;
    destination_exact?: boolean;
    show_sender: boolean;
    /** Zusatz unter Begrüßung und angehefteter Anleitung in Telegram — nur intern. */
    welcome_note: string | null;
    /** Wartende Fotos aus Foto-Link und WhatsApp der Presse privat in Telegram zeigen. */
    presse_karten_privat: boolean;
    valid_until: string | null;
    enabled: boolean;
    /** Eingeschaltet und nicht abgelaufen — so sieht es auch der Abruf. */
    active: boolean;
    /** Gesetzt: Die Seite zeigt die Bilanz statt des Live-Stands. */
    bilanz_freigegeben_at: string | null;
    endpoint: string;
    convoys: (AktionsseiteKonvoi & { convoy_name: string })[];
    created_at: string;
}

export interface AktionsseiteMitToken extends Aktionsseite {
    /** Nur direkt nach Anlegen oder Erneuern — gespeichert ist der Hash. */
    fetch_token: string;
}

export interface AktionsseiteDaten {
    title: string;
    subtitle: string | null;
    facts: string | null;
    theme: AktionsseitenThema;
    delay_minutes: number;
    show_destination: boolean;
    destination_exact?: boolean;
    show_sender: boolean;
    welcome_note: string | null;
    /** Wartende Fotos aus Foto-Link und WhatsApp der Presse privat in Telegram zeigen. */
    presse_karten_privat: boolean;
    valid_until: string | null;
    enabled: boolean;
    convoys: AktionsseiteKonvoi[];
}

export interface AktionsseiteVorschau {
    title: string;
    delay_minutes: number;
    as_of: string;
    generated_at: string;
    convoys: {
        key: string;
        name: string;
        status: 'vor_abfahrt' | 'unterwegs' | 'pause' | 'angekommen';
        position: { lat: number; lon: number; coarse: boolean; at: string } | null;
        driven_km: number;
        total_km: number | null;
    }[];
}

export interface AktionsseiteBilanzDaten {
    dank: string | null;
    /** Was ConvoyPlan nicht kennt: Päckchen, Helfer. */
    zahlen: { wert: string; bezeichnung: string }[];
    tage: number;
    konvois: { convoy_id: string; km: number; laender: string[] }[];
    beitraege: string[];
}

/** Bilanz nach der Rückkehr: gerechneter Vorschlag oder die freigegebene Fassung. */
export interface AktionsseiteBilanz {
    freigegeben_at: string | null;
    valid_until: string | null;
    /** Ab dann löscht die Aufbewahrungsfrist den Anfang der Fahrt. */
    daten_bis: string | null;
    /** Warum noch nicht veröffentlicht werden darf. */
    sperre: string | null;
    hinweise: string[];
    dank: string | null;
    zahlen: { wert: string; bezeichnung: string }[];
    tage: number;
    konvois: {
        convoy_id: string;
        name: string;
        km: number;
        km_quelle: 'verlauf' | 'fahrt' | 'gespeichert' | 'keine';
        fahrzeuge: number;
        /** Für die Summen: Wer aus einer Gruppe zurückkam, zählt nur einmal. */
        lkw: number;
        lkw_anteil: number;
        laender: string[];
    }[];
    beitraege: {
        id: string;
        convoy_id: string;
        at: string;
        text: string | null;
        bild_id: string | null;
        in_bilanz: boolean;
    }[];
}

export const aktionsseitenApi = {
    bilanz: (id: string) => api.get<AktionsseiteBilanz>(`/api/org/aktionsseiten/${id}/bilanz`),
    bilanzFreigeben: (id: string, daten: AktionsseiteBilanzDaten) =>
        api.put<AktionsseiteBilanz>(`/api/org/aktionsseiten/${id}/bilanz`, daten),
    bilanzZuruecknehmen: (id: string) => api.delete<void>(`/api/org/aktionsseiten/${id}/bilanz`),
    list: () => api.get<Aktionsseite[]>('/api/org/aktionsseiten'),
    create: (daten: AktionsseiteDaten) =>
        api.post<AktionsseiteMitToken>('/api/org/aktionsseiten', daten),
    update: (id: string, daten: AktionsseiteDaten) =>
        api.put<Aktionsseite>(`/api/org/aktionsseiten/${id}`, daten),
    rotateToken: (id: string) =>
        api.post<AktionsseiteMitToken>(`/api/org/aktionsseiten/${id}/token`, {}),
    delete: (id: string) => api.delete<void>(`/api/org/aktionsseiten/${id}`),
    preview: (id: string) => api.get<AktionsseiteVorschau>(`/api/org/aktionsseiten/${id}/vorschau`),
    /** Presse-Links der Seite (Entwurf 2026-12-10, Teil 1). */
    presseLinks: (id: string) => api.get<PresseLink[]>(`/api/org/aktionsseiten/${id}/presse-links`),
    presseLinkAnlegen: (id: string, daten: PresseLinkDaten) =>
        api.post<PresseLinkNeu>(`/api/org/aktionsseiten/${id}/presse-links`, daten),
    presseLinkSperren: (id: string, linkId: string) =>
        api.delete<void>(`/api/org/aktionsseiten/${id}/presse-links/${linkId}`),
    /** Foto-Links der Seite, je Konvoi (Entwurf 2026-12-25). */
    fotoLinks: (id: string) => api.get<FotoLink[]>(`/api/org/aktionsseiten/${id}/foto-links`),
    fotoLinkAnlegen: (id: string, daten: { convoy_id: string; name: string | null }) =>
        api.post<FotoLinkNeu>(`/api/org/aktionsseiten/${id}/foto-links`, daten),
    fotoLinkSperren: (id: string, linkId: string) =>
        api.delete<void>(`/api/org/aktionsseiten/${id}/foto-links/${linkId}`),
    /** Sperrt den alten und legt einen neuen an, auf Wunsch ohne das Wartende neuer Geräte. */
    fotoLinkErsetzen: (id: string, linkId: string, wartendeAblehnen: boolean) =>
        api.post<FotoLinkNeu>(`/api/org/aktionsseiten/${id}/foto-links/${linkId}/ersetzen`, {
            wartende_ablehnen: wartendeAblehnen,
        }),
};

export interface FotoLink {
    id: string;
    convoy_id: string;
    name: string;
    expires_at: string;
    revoked_at: string | null;
    created_at: string;
    gueltig: boolean;
    beitraege: number;
    /** Es warten so viele Beiträge neuer Geräte, dass der Link von ihnen nichts mehr annimmt. */
    voll: boolean;
}

/** Antwort auf Anlegen und Ersetzen: `link` steht nur hier, im Klartext. */
export interface FotoLinkNeu extends FotoLink {
    link: string;
}

export interface PresseLink {
    id: string;
    name: string;
    expires_at: string;
    revoked_at: string | null;
    emails: string[];
    created_at: string;
    gueltig: boolean;
}

export interface PresseLinkDaten {
    name: string;
    /** Ohne Angabe (`null`): so lange wie erlaubt. */
    expires_at: string | null;
    emails: string[];
}

/** Antwort auf das Anlegen: `link` steht nur hier, im Klartext. */
export interface PresseLinkNeu extends PresseLink {
    link: string;
}

/**
 * Die Presse-Seite hinter dem Link. Ohne Konto: das Token steht im Pfad, der
 * Aufruf hängt weder Organisation noch Sitzung an — und eine 404 heißt „gilt
 * nicht mehr", nie „anmelden".
 */
export interface PresseSeite {
    title: string;
    link_name: string;
    expires_at: string;
    /** `voll`: Ein Foto-Link des Konvois nimmt von neuen Geräten nichts mehr an, bis aufgeräumt ist. */
    konvois: { id: string; display_name: string; color: string | null; voll: boolean }[];
    wartend: number;
}

const presseWeg = (token: string) => `/api/presse/${encodeURIComponent(token)}`;

export const presseApi = {
    seite: (token: string) => api.get<PresseSeite>(presseWeg(token), null),
    beitraege: (token: string, status?: BeitragStatus) =>
        api.get<AktionsseiteBeitrag[]>(
            `${presseWeg(token)}/beitraege${status ? `?status=${status}` : ''}`,
            null
        ),
    aendern: (token: string, postId: string, aenderung: BeitragAenderung) =>
        api.put<AktionsseiteBeitrag>(`${presseWeg(token)}/beitraege/${postId}`, aenderung, null),
    strecke: (token: string, postId: string) =>
        api.get<BeitragStrecke>(`${presseWeg(token)}/beitraege/${postId}/strecke`, null),
    ortSetzen: (token: string, postId: string, ort: { lat: number; lon: number }) =>
        api.put<AktionsseiteBeitrag>(`${presseWeg(token)}/beitraege/${postId}/ort`, ort, null),
    bildLoeschen: (token: string, postId: string, photoId: string) =>
        api.delete<AktionsseiteBeitrag>(`${presseWeg(token)}/beitraege/${postId}/bilder/${photoId}`, null),
    /** Entsperren kann nur der Org-Admin. */
    geraetSperren: (token: string, postId: string) =>
        api.post<void>(`${presseWeg(token)}/beitraege/${postId}/geraet-sperre`, {}, null),
    /** Bilder und Videos lädt der Browser selbst: das Token im Pfad genügt. */
    bildUrl: (token: string, photoId: string, groesse: 'gross' | 'klein') =>
        `${presseWeg(token)}/bilder/${photoId}/${groesse}.webp`,
    videoUrl: (token: string, videoId: string) => `${presseWeg(token)}/videos/${videoId}.mp4`,
};

// Beiträge aus Telegram (Plan 2026-10-13, § 8.3/8.4): Bot einmal je
// Organisation, Gruppen und Presse je Aktionsseite. Den Bot-Token schickt nur
// `botSetzen`; zurück kommt er nie.

/** bereit · privat (sieht in Gruppen keine Fotos) · ungueltig · konflikt · fehler · ungeprueft */
export type TelegramBotStatus = 'bereit' | 'privat' | 'ungueltig' | 'konflikt' | 'fehler' | 'ungeprueft';

export interface TelegramBotStand {
    eingerichtet: boolean;
    bot_username?: string | null;
    status?: TelegramBotStatus | null;
    last_error?: string | null;
    checked_at?: string | null;
}

export interface TelegramCode {
    code: string;
    expires_at: string;
    /** Nur beim Presse-Code: Startlink zum Bot, *Starten* trägt ein. */
    link?: string | null;
}

export interface AktionsseiteTelegram {
    gruppen: { convoy_id: string; chat_title: string | null; thema: boolean }[];
    presse: {
        telegram_user_id: number;
        display_name: string;
        username: string | null;
        added_at: string;
        /** Private Freigabekarten. Fehlt bei einem älteren Server. */
        karten?: 'an' | 'aus' | 'nicht_gestartet';
    }[];
}

// WhatsApp (Entwurf 2026-12-10, Teil 2): Nummer einmal je Organisation, Link
// je Konvoi. Token und App-Secret schickt nur `setzen`; das Prüftoken kommt
// genau einmal zurück, in der Antwort auf das erste Einrichten.

export interface WhatsAppStand {
    eingerichtet: boolean;
    /** Aus (`WHATSAPP_ENABLED`): Einrichten geht, angenommen wird nichts. */
    aktiv?: boolean;
    phone_number_id?: string | null;
    anzeige_nummer?: string | null;
    /** ok · ungeprueft · ungueltig */
    status?: string | null;
    last_error?: string | null;
    checked_at?: string | null;
    webhook_url?: string | null;
    verify_token?: string | null;
}

export interface WhatsAppZugang {
    phone_number_id: string;
    waba_id: string;
    token: string;
    app_secret: string;
}

export interface WhatsAppCode {
    code: string;
    link: string;
    gueltig_bis: string;
}

export interface AktionsseiteWhatsApp {
    konvois: { convoy_id: string; verbunden: number }[];
}

export const aktionsseitenWhatsAppApi = {
    stand: () => api.get<WhatsAppStand>('/api/org/aktionsseiten/whatsapp'),
    setzen: (zugang: WhatsAppZugang) => api.put<WhatsAppStand>('/api/org/aktionsseiten/whatsapp', zugang),
    entfernen: () => api.delete<void>('/api/org/aktionsseiten/whatsapp'),
    seite: (id: string) => api.get<AktionsseiteWhatsApp>(`/api/org/aktionsseiten/${id}/whatsapp`),
    code: (id: string, convoyId: string) =>
        api.post<WhatsAppCode>(`/api/org/aktionsseiten/${id}/konvois/${convoyId}/whatsapp-code`, {}),
    trennen: (id: string, convoyId: string) =>
        api.delete<void>(`/api/org/aktionsseiten/${id}/konvois/${convoyId}/whatsapp`),
};

export const aktionsseitenTelegramApi = {
    bot: () => api.get<TelegramBotStand>('/api/org/aktionsseiten/telegram'),
    botSetzen: (token: string) => api.put<TelegramBotStand>('/api/org/aktionsseiten/telegram', { token }),
    botEntfernen: () => api.delete<void>('/api/org/aktionsseiten/telegram'),
    seite: (id: string) => api.get<AktionsseiteTelegram>(`/api/org/aktionsseiten/${id}/telegram`),
    verbindenCode: (id: string, convoyId: string) =>
        api.post<TelegramCode>(`/api/org/aktionsseiten/${id}/konvois/${convoyId}/telegram-code`, {}),
    trennen: (id: string, convoyId: string) =>
        api.delete<void>(`/api/org/aktionsseiten/${id}/konvois/${convoyId}/telegram`),
    presseCode: (id: string) => api.post<TelegramCode>(`/api/org/aktionsseiten/${id}/presse-code`, {}),
    presseEntfernen: (id: string, telegramUserId: number) =>
        api.delete<void>(`/api/org/aktionsseiten/${id}/presse/${telegramUserId}`),
    beitraege: (id: string) => api.get<AktionsseiteBeitrag[]>(`/api/org/aktionsseiten/${id}/beitraege`),
    beitragAendern: (id: string, postId: string, aenderung: BeitragAenderung) =>
        api.put<AktionsseiteBeitrag>(`/api/org/aktionsseiten/${id}/beitraege/${postId}`, aenderung),
    strecke: (id: string, postId: string) =>
        api.get<BeitragStrecke>(`/api/org/aktionsseiten/${id}/beitraege/${postId}/strecke`),
    ortSetzen: (id: string, postId: string, ort: { lat: number; lon: number }) =>
        api.put<AktionsseiteBeitrag>(`/api/org/aktionsseiten/${id}/beitraege/${postId}/ort`, ort),
    bildLoeschen: (id: string, postId: string, photoId: string) =>
        api.delete<AktionsseiteBeitrag>(`/api/org/aktionsseiten/${id}/beitraege/${postId}/bilder/${photoId}`),
    /** Vom Gerät dieses Beitrags nichts mehr annehmen; Wartendes davon wird abgelehnt. */
    geraetSperren: (id: string, postId: string) =>
        api.post<void>(`/api/org/aktionsseiten/${id}/beitraege/${postId}/geraet-sperre`, {}),
    geraetEntsperren: (id: string, postId: string) =>
        api.delete<void>(`/api/org/aktionsseiten/${id}/beitraege/${postId}/geraet-sperre`),
    /** Für `<img src>`: angemeldet über das Sitzungs-Cookie. */
    /** Als `blob:`-Adresse — ein `<img>` mit der Pfadadresse käme ohne Organisationssitzung an. */
    bild: (id: string, photoId: string, groesse: 'gross' | 'klein') =>
        blobUrl(`/api/org/aktionsseiten/${id}/bilder/${photoId}/${groesse}.webp`),
    /** Das Video eines Beitrags, auch wartend — zum Anhören vor der Freigabe. */
    video: (id: string, videoId: string) => blobUrl(`/api/org/aktionsseiten/${id}/videos/${videoId}.mp4`),
};

export type BeitragStatus = 'wartet' | 'freigegeben' | 'abgelehnt' | 'zurueckgezogen';

export interface AktionsseiteBeitrag {
    id: string;
    convoy_id: string;
    /** Von der Presse auf den Weg dieses Konvois gelegt. */
    gezeigt_bei?: string | null;
    taken_at: string;
    status: BeitragStatus;
    text_public: string | null;
    /** Was in Telegram stand — intern, geht nie hinaus. */
    text_raw: string | null;
    sender_name: string | null;
    reviewed_at: string | null;
    public_since: string | null;
    photos: { id: string; position: number; width: number; height: number }[];
    /** Link-Beitrag (Instagram & Co.) statt Bildern — bereinigt, wie er hinausgeht. */
    link_url?: string | null;
    link_dienst?: 'instagram' | 'youtube' | 'facebook' | 'tiktok' | null;
    /** Video-Beitrag: `photos` hält dann nur das Standbild. Der Ton geht mit hinaus. */
    video?: { id: string; width: number; height: number; seconds: number; sound: boolean } | null;
    /** Termin der Presse (`/ab`): nicht vor diesem Zeitpunkt. */
    not_before?: string | null;
    /** Wer entschieden hat: Name des Presse-Links, des Kontos oder „Telegram". */
    geprueft_von?: string | null;
    /** Woher der Beitrag kam — nur für Admin und Presse, geht nie hinaus. */
    quelle?: 'telegram' | 'whatsapp' | 'foto_link';
    /** Woher Zeit und Ort stammen: am Foto-Link, oder von der Presse geändert. */
    ort_quelle?: 'gps' | 'aufnahme' | 'eingang' | 'hand' | 'presse' | null;
    /** Foto-Link: Von diesem Gerät wurde noch nie etwas freigegeben. */
    neues_geraet?: boolean;
    geraet_gesperrt?: boolean;
}

/** Zum Verschieben eines Beitrags, alles als [lon, lat]: die Strecke bis jetzt, unverzögert. */
export interface BeitragStrecke {
    weg: [number, number][];
    /** Hier darf er liegen. */
    stellen: [number, number][];
    aktuell: [number, number] | null;
    /** Die Wege der übrigen Konvois der Seite: Auch dorthin darf er. */
    andere?: { name: string; color: string | null; weg: [number, number][]; stellen: [number, number][] }[];
}

export interface BeitragAenderung {
    aktion?: 'frei' | 'ablehnen' | 'zurueck';
    text_public?: string | null;
    /** Wie `/ab` in Telegram: später, nie früher; `null` nimmt den Termin weg. */
    not_before?: string | null;
}

// ── Ortungsgeräte (Tracker) ───────────────────────────────────────────────
//
// Feste Tracker im Fahrzeug (Repo ConvoyPlan-Tracker). Der Einmal-Code zum
// Einrichten steht genau einmal in der Antwort von `create` und `rotateCode`;
// gespeichert ist nur sein Hash.

export type TrackerKanal = 'stable' | 'beta' | 'nightly';

export interface Tracker {
    id: string;
    name: string;
    vehicle_id: string | null;
    vehicle_name: string | null;
    kanal: TrackerKanal;
    aktiv: boolean;
    eingerichtet: boolean;
    code_offen: boolean;
    hardware_id: string | null;
    hardware: string | null;
    firmware: string | null;
    zuletzt_gesehen: string | null;
    akku_prozent: number | null;
    extern: boolean | null;
    /** Seit wann ohne Bordnetz (Serverzeit der ersten Meldung `extern=false`), sonst null. */
    akku_seit: string | null;
    signal_dbm: number | null;
    /** Weg des letzten Aufrufs: wlan, mobil oder ble (über die Begleit-App); null = nie gemeldet. */
    netz: 'wlan' | 'mobil' | 'ble' | null;
    // Unter der Schwelle und nicht am Bordnetz — entschieden im Backend.
    akku_niedrig: boolean;
    unterbrochen_ab: string | null;
    gps_gestoert_ab: string | null;
    update_version: string | null;
    update_ergebnis: 'bestaetigt' | 'zurueckgerollt' | 'fehler' | null;
    update_meldung: string | null;
    update_at: string | null;
    // Version, die die Instanz dem Gerät auf seinem Kanal anbietet; null = keine.
    angebot_version: string | null;
    /** Hat das Gerät die Wurzeln übernommen, die die Instanz verteilt? null = sie verteilt keine. */
    wurzeln_aktuell: boolean | null;
    created_at: string;
}

/** Was die Konvoi-Ansicht vom Tracker eines Fahrzeugs sieht (GET /api/convoys/{id}/tracker). */
export interface TrackerAmFahrzeug {
    vehicle_id: string;
    zuletzt_gesehen: string | null;
    akku_prozent: number | null;
    extern: boolean | null;
    akku_seit: string | null;
    akku_niedrig: boolean;
    signal_dbm: number | null;
    /** Weg des letzten Aufrufs; Balken nur bei `mobil`. Ältere Backends: fehlt. */
    netz?: 'wlan' | 'mobil' | 'ble' | null;
    /** Ab hier „Verbindung unterbrochen" (zwei erwartete Bündel ausgeblieben); null: keins erwartet. */
    unterbrochen_ab: string | null;
    /** Ab hier „GPS gestört" (Bündel ohne plausiblen Fix); null: keins erwartet. */
    gps_gestoert_ab: string | null;
}

export interface TrackerMitCode extends Tracker {
    code: string;
    code_expires_at: string;
}

export interface TrackerDaten {
    name: string;
    vehicle_id: string | null;
    kanal: TrackerKanal;
    aktiv: boolean;
}

/** Sendetakt der Tracker einer Organisation (GET/PUT /api/org/geraete/takt). */
export interface TrackerTaktWahl {
    buendel_s: number;
    /** Geschätzt je Tracker und Fahrstunde, bei offener Verbindung. */
    kb_pro_stunde: number;
    /** Ebenso, wenn jeder Versand neu verbinden muss. */
    kb_pro_stunde_ohne_keepalive: number;
}

export interface TrackerTakt {
    buendel_s: number;
    standard_s: number;
    intervall_s: number;
    wahl: TrackerTaktWahl[];
}

export const geraeteApi = {
    list: (signal?: AbortSignal) => api.get<Tracker[]>('/api/org/geraete', 'seite', signal),
    takt: () => api.get<TrackerTakt>('/api/org/geraete/takt'),
    taktSetzen: (buendel_s: number) => api.put<TrackerTakt>('/api/org/geraete/takt', { buendel_s }),
    create: (daten: TrackerDaten) => api.post<TrackerMitCode>('/api/org/geraete', daten),
    update: (id: string, daten: TrackerDaten) => api.put<Tracker>(`/api/org/geraete/${id}`, daten),
    rotateCode: (id: string) => api.post<TrackerMitCode>(`/api/org/geraete/${id}/code`, {}),
    delete: (id: string) => api.delete<void>(`/api/org/geraete/${id}`),
};

export const orgMcpApi = {
    read: () => api.get<OrgMcpPolicy>('/api/org/mcp'),
    save: (policy: { enabled: boolean; scopes: string[]; bereiche: string[] }) =>
        api.put<OrgMcpPolicy>('/api/org/mcp', policy),
    listConnections: () => api.get<OrgMcpConnection[]>('/api/org/mcp/connections'),
    disconnect: (familyId: string) =>
        api.delete<void>(`/api/org/mcp/connections/${familyId}`),
};

export interface McpStatus {
    /** Der geltende Zustand: Einstellung aus der Datenbank schlägt Umgebung. */
    enabled: boolean;
    /** Woher er kommt — "db" (im Portal gesetzt) oder "env" (aus der .env). */
    source: 'db' | 'env';
    /** Was in MCP_ENABLED steht. Zeigt an, worauf ein Zurücksetzen fiele. */
    env_enabled: boolean;
    allow_dcr: boolean;
    /** Ob sich Programme per Metadatendokument ausweisen dürfen (CIMD). */
    allow_cimd: boolean;
    /** Woher dieser Zustand kommt — "db" (im Portal gesetzt) oder "env". */
    cimd_source: 'db' | 'env';
    /** Was in MCP_ALLOW_CIMD steht. Zeigt an, worauf ein Zurücksetzen fiele. */
    env_allow_cimd: boolean;
    /** Die Adresse, die ein Client als Remote-MCP-Server einträgt. */
    connection_url: string;
    issuer_url: string;
    access_token_ttl_minutes: number;
    refresh_token_ttl_days: number;
    tool_calls_per_minute: number;
    registered_clients: number;
    active_connections: number;
    /**
     * Wie viele Organisationen die Schnittstelle nutzen — und wie viele es
     * überhaupt gibt. Der Instanzschalter sagt darüber nichts: eingeschaltet
     * heißt nur, dass es `/mcp` gibt, nicht dass jemand teilnimmt.
     */
    organizations_enabled: number;
    organizations_total: number;
    /**
     * Ob der Reverse Proxy die MCP-Pfade ans Backend leitet.
     *
     * `null` heißt „nicht feststellbar" (Caddys Admin-API antwortet nicht) und
     * ist nicht dasselbe wie `false`. Ohne diese Angabe zeigte das Portal „An"
     * samt Verbindungsadresse, während von außen nichts erreichbar war — der
     * Schalter mountet nur die Routen im Backend.
     */
    proxy_routes_live: boolean | null;
    /** Ob sich das aus dem Portal heraus reparieren lässt. */
    proxy_repairable: boolean;
    /** Klartext für den Betreiber, oder null wenn alles passt. */
    proxy_hint: string | null;
    /** Was der Reparatur-Knopf erreicht hat — nur dessen Antwort trägt es. */
    proxy_repair_note?: string | null;
}

export interface McpClient {
    client_id: string;
    client_name: string;
    /** Immer false — siehe McpConsentRequest.client_name_verified. */
    name_verified: boolean;
    redirect_uris: string[];
    created_at: string;
    last_used_at: string | null;
    revoked: boolean;
    active_connections: number;
    /**
     * Ob „Verwaiste entfernen" diese Zeile mitnähme — keine Tokens, keine
     * Codes, alt genug. Das Portal zeigt damit vorher an, was der Knopf tut.
     */
    orphaned: boolean;
}

export interface McpConnection {
    family_id: string;
    client_id: string;
    client_name: string;
    user_id: string;
    user_email: string | null;
    organization_id: string;
    organization_name: string | null;
    scopes: string[];
    created_at: string;
    last_used_at: string | null;
    expires_at: string;
}

/** Was eine Organisation über die KI-Schnittstelle hergibt — nur zum Ansehen. */
export interface McpOrgPolicy {
    organization_id: string;
    name: string;
    slug: string;
    is_demo: boolean;
    enabled: boolean;
    scopes: string[];
    bereiche: string[];
    /** Ob je etwas eingestellt wurde — trennt „abgeschaltet" von „nie angefasst". */
    konfiguriert: boolean;
    active_connections: number;
    updated_at: string | null;
}

export type TlsModus = 'letsencrypt' | 'internal' | 'custom';

/** TLS-Modus des Reverse Proxy (backend/app/services/proxy_tls.py). */
export interface ProxyTlsStand {
    domain: string | null;
    /** Eingestellt (Datenbank); null ohne Ersteinrichtung. */
    modus: TlsModus | null;
    /** Was /certs/Caddyfile trägt; null ohne Datei. Weicht es ab, wurde sie von Hand geändert. */
    datei_modus: TlsModus | null;
    /** `internal`, wenn der Installer die interne CA gewählt hat (CADDY_TLS_MODE). */
    installer_modus: 'internal' | '';
    eigenes_zertifikat: boolean;
    /** Was Caddy gerade ausliefert; null, wenn nicht feststellbar. */
    ausgeliefert: { aussteller: string; gueltig_bis: string; intern: boolean } | null;
    hinweise: string[];
    /** Nur in der Antwort auf das Setzen. */
    meldung?: string | null;
    dauerhaft?: boolean | null;
}

export interface SicherungEintrag {
    ordner: string;
    beginn: string | null;
    ende: string | null;
    groesse_bytes: number | null;
    vollstaendig: boolean;
    pruefsummen_ok: boolean | null;
}

export interface SicherungLauf {
    ergebnis: string;
    meldung: string | null;
    ausloeser: string | null;
    beginn: string | null;
    ende: string | null;
}

export interface OffsiteLauf {
    ergebnis: string;
    beginn: string | null;
    ende: string | null;
    ordner_neu: number | null;
    bytes_neu: number | null;
    modus: 'anbieter' | 'server' | null;
    aufbewahrung_tage: number | null;
    anbieter: string | null;
    meldung: string | null;
    ausloeser: string | null;
    letzte_erfolgreiche: string | null;
}

export type OffsiteZustand = 'nicht_eingerichtet' | 'ok' | 'warnung' | 'fehler';
export type OffsiteZielArt = 's3' | 'webdav' | 'sftp' | 'onedrive' | 'rclone_typ';
export type OffsiteZielZustand = OffsiteZustand | 'pausiert' | 'wartend';

/** Ein Ziel der Kopie außer Haus (`offsite.ziele`); nie Zugangsdaten. */
export interface OffsiteZiel {
    id: string;
    name: string;
    /** `null` bei einer Art, die das Portal nicht kennt (z. B. ein von Hand gebautes rclone-Ziel). */
    art: OffsiteZielArt | 'rclone' | null;
    /** Eintrag des Registers (`OFFSITE_VORLAGE`); fehlt bei Zielen von vor dem Register. */
    vorlage?: string | null;
    modus: 'anbieter' | 'server' | null;
    aufbewahrung_tage: number | null;
    pausiert: boolean;
    aktiv_ab: string | null;
    aenderung_ab: string | null;
    hostkey: string | null;
    angelegt_von: string | null;
    zustand: OffsiteZielZustand;
    grund: string | null;
    letzter_lauf: OffsiteLauf | null;
    letzte_erfolgreiche: string | null;
    anbieter: string | null;
}

/** Was der Updater zum Einbinden meldet (`_EINBINDEN_FELDER`); nur bei `nicht_eingebunden` relevant. */
export interface SicherungEinbinden {
    moeglich: boolean;
    grund: string | null;
    installation: string | null;
    ziel: string | null;
    /** Woher das vorbelegte Ziel stammt (z. B. `.env`, systemd-Unit, Vorgabe). */
    ziel_quelle: string | null;
    skripte_veraltet: boolean;
    timer_gefunden: boolean;
    unit_ohne_ausloeser: boolean;
    /** Installer-Aufruf für den Host; kann fehlen. */
    befehl: string | null;
}

export interface SicherungZeitplan {
    art: string | null;
    uhrzeit: string | null;
    aufbewahrung_tage: number | null;
    tz: string | null;
    /** Liegt er beim Timer: kann das Portal ihn übernehmen (backup.sh kennt BACKUP_ZEITPLAN)? */
    uebernehmbar?: boolean | null;
}

/** Stand eines Auftrags an den Updater (`GET …/auftraege/{id}`). */
export interface AuftragStand {
    status: 'offen' | 'fertig' | 'verfallen';
    ok?: boolean;
    code?: string;
    meldung?: string;
    aktiv_ab?: string;
    hostkey?: string;
}

/** Kopie außer Haus: nur der Anbietertyp, nie Remote, Bucket oder Pfad. */
export interface OffsiteStand {
    zustand: OffsiteZustand;
    grund: string | null;
    laeuft: boolean;
    modus: 'anbieter' | 'server' | null;
    aufbewahrung_tage: number | null;
    anbieter: string | null;
    letzte_erfolgreiche: string | null;
    letzter_lauf: OffsiteLauf | null;
    /** Neue Typen halten sich an diese Liste; die flachen Felder oben bleiben übergangsweise. */
    ziele?: OffsiteZiel[];
}

export type SicherungZustand = 'nicht_eingebunden' | 'updater_alt' | 'ok' | 'warnung' | 'fehler';

export interface SicherungStand {
    zustand: SicherungZustand;
    grund: string | null;
    laeuft: boolean;
    letzter_lauf: SicherungLauf | null;
    sicherungen: SicherungEintrag[];
    ziel: string | null;
    aufbewahrung_tage: number | null;
    letzte_erfolgreiche: string | null;
    offsite?: OffsiteStand | null;
    einbinden?: SicherungEinbinden | null;
    zeitplan?: SicherungZeitplan | null;
    /** Kann das Portal selbst Mails schicken (Voraussetzung für Ziele ändern). */
    mailversand?: boolean;
    onedrive_verfuegbar?: boolean;
    /** „Skripte aktualisieren“: `angeboten` gilt nur bei eingebundener Sicherung (Backend entscheidet). */
    skripte?: SicherungSkripte;
}
export interface SicherungSkripte {
    angeboten: boolean;
    /** Schlüssel von Vorlagen (Register), die dem Skript auf dem Host fehlen; sortiert. */
    fehlende_typen: string[];
    veraltet: boolean;
}

/** Angaben zu einem Zugang; genau einer je Ziel (`schemas/sicherung.py`). */
export interface ZielZugang {
    s3?: { endpoint?: string | null; bucket: string; region?: string | null; access_key: string; secret_key: string };
    webdav?: { url: string; vendor: 'nextcloud' | 'owncloud' | 'other'; benutzer: string; passwort: string };
    sftp?: { host: string; port?: number; benutzer: string; passwort?: string; schluessel?: string; pfad?: string };
    onedrive?: { paket: string };
    /** Optionen der Vorlage als Text und der Ordner; beim Ändern heißt fehlend „bleibt“. */
    rclone_typ?: { felder: Record<string, string>; basis?: string };
}
export interface ZielAnlegenBody extends ZielZugang {
    name: string;
    art: OffsiteZielArt;
    vorlage: string;
    loeschen: 'anbieter' | 'server';
    aufbewahrung_tage?: number;
    crypt_passwort: string;
    crypt_salt: string;
}
export interface ZielAendernBody extends ZielZugang {
    name?: string;
    /** Mit jedem Zugang; bei `rclone_typ` die bisherige. */
    vorlage?: string;
    loeschen?: 'anbieter' | 'server';
    aufbewahrung_tage?: number;
}
export type BestaetigenBody =
    | { passwort: string; code?: string }
    | { challenge_id: string; credential: Record<string, unknown> };
export interface BestaetigungAntwort { bestaetigung: string; gueltig_bis: string }
export interface OnedriveStart {
    user_code: string; verification_uri: string; expires_in: number; interval: number; paket: string;
}
/** `paket` steht bei `wartet` nur, wenn die Frist langsamer gestellt wurde — dann das neue verwenden. */
export interface OnedrivePruefung {
    status: 'wartet' | 'fertig' | 'abgelaufen' | 'abgelehnt' | 'zustimmung' | 'fehler';
    interval?: number;
    paket?: string;
    meldung?: string;
    drive_type?: string;
    konto?: string;
}

const BESTAETIGUNG = 'X-Sicherung-Bestaetigung';
const kopf = (bestaetigung?: string) => (bestaetigung ? { [BESTAETIGUNG]: bestaetigung } : undefined);
const SV = '/api/admin/sicherung';

/** Instanz-Backup (Task 9): nur Anzeige und Anstoßen, nie ein Download. */
export const sicherungApi = {
    status: () => api.get<SicherungStand>(SV),
    /** Wirft mit der Begründung im `detail` bei 409 (läuft schon / nicht eingebunden) und 503. */
    jetzt: () => api.post<unknown>(`${SV}/jetzt`, undefined),
    /** Kopie außer Haus anstoßen; 409 mit Grund (läuft, offen, nicht eingerichtet), 503. */
    hochladen: () => api.post<unknown>(`${SV}/hochladen`, undefined),
    /** Ohne `ziel` nimmt der Updater das ermittelte. */
    einbinden: (ziel?: string) => api.post<{ auftrag: string }>(`${SV}/einbinden`, ziel ? { ziel } : {}),
    auftrag: (id: string) => api.get<AuftragStand>(`${SV}/auftraege/${encodeURIComponent(id)}`),
    /** Erneut anmelden; die Antwort geht als Bestätigung in die Folgeaufrufe. */
    bestaetigen: (body: BestaetigenBody) => api.post<BestaetigungAntwort>(`${SV}/bestaetigen`, body),
    bestaetigenPasskey: () =>
        api.post<{ challenge_id: string; options: Record<string, unknown> }>(`${SV}/bestaetigen/passkey`, {}),
    verzeichnis: (body: { ziel: string; mitnehmen?: boolean }, bestaetigung: string) =>
        api.put<{ auftrag: string }>(`${SV}/verzeichnis`, body, 'seite', kopf(bestaetigung)),
    /** Skripte auf dem Host vom Release neu laden; erneut anmelden, 409 `updater_zu_alt|beschaeftigt|nicht_moeglich`. */
    skripte: (bestaetigung: string) => api.post<{ auftrag: string }>(`${SV}/skripte`, {}, 'seite', kopf(bestaetigung)),
    zeitplan: (body: { uhrzeit: string; aufbewahrung_tage: number }) =>
        api.put<{ auftrag: string }>(`${SV}/zeitplan`, body),
    /** Register der Ziele für den Assistenten, mit `angeboten` je Eintrag. */
    offsiteArten: () => api.get<ArtenAntwort>(`${SV}/offsite/arten`),
    geheimnis: () => api.post<{ crypt_passwort: string; crypt_salt: string }>(`${SV}/offsite/geheimnis`, {}),
    zielAnlegen: (body: ZielAnlegenBody, bestaetigung: string) =>
        api.post<{ auftrag: string; ziel_id: string; aktiv_ab: string | null }>(
            `${SV}/offsite/ziele`, body, 'seite', kopf(bestaetigung)),
    zielAendern: (id: string, body: ZielAendernBody, bestaetigung?: string) =>
        api.patch<{ auftrag: string; wartend: boolean; aktiv_ab: string | null }>(
            `${SV}/offsite/ziele/${encodeURIComponent(id)}`, body, 'seite', kopf(bestaetigung)),
    zielPausieren: (id: string) =>
        api.post<{ auftrag: string }>(`${SV}/offsite/ziele/${encodeURIComponent(id)}/pausieren`, {}),
    zielFortsetzen: (id: string) =>
        api.post<{ auftrag: string }>(`${SV}/offsite/ziele/${encodeURIComponent(id)}/fortsetzen`, {}),
    zielAbbrechen: (id: string) =>
        api.post<{ auftrag: string }>(`${SV}/offsite/ziele/${encodeURIComponent(id)}/abbrechen`, {}),
    zielEntfernen: (id: string) =>
        api.delete<{ auftrag: string }>(`${SV}/offsite/ziele/${encodeURIComponent(id)}`),
    onedriveStart: () => api.post<OnedriveStart>(`${SV}/offsite/onedrive/start`, {}),
    onedrivePruefen: (paket: string) => api.post<OnedrivePruefung>(`${SV}/offsite/onedrive/pruefen`, { paket }),
};

export const proxyTlsApi = {
    stand: () => api.get<ProxyTlsStand>('/api/admin/proxy/tls'),
    /** Wirft mit der Begründung im `detail`; dann wurde nichts geändert. */
    setzen: (modus: TlsModus, cert_pem = '', key_pem = '') =>
        api.put<ProxyTlsStand>('/api/admin/proxy/tls', { modus, cert_pem, key_pem }),
};

export const mcpAdminApi = {
    status: () => api.get<McpStatus>('/api/admin/mcp/status'),
    /**
     * Alle Organisationen mit ihrem KI-Zugriff — auch die abgeschalteten.
     *
     * Rein lesend: einstellen kann es nur der Admin der Organisation. Wer die
     * Instanz betreibt, sieht *dass* eine Organisation teilnimmt und in
     * welchem Umfang, entscheidet aber nicht über ihre Einsatzdaten.
     */
    listOrganizations: () => api.get<McpOrgPolicy[]>('/api/admin/mcp/organizations'),
    /** Die Schnittstelle ein- oder ausschalten. Wirkt sofort, ohne Neustart. */
    setEnabled: (enabled: boolean) =>
        api.put<McpStatus>('/api/admin/settings/mcp', { enabled }),
    /**
     * Ausweis per Metadatendokument (CIMD) erlauben oder verbieten.
     *
     * Wirkt sofort. Eingeschaltet ruft die Instanz beim Verbinden eine
     * Adresse ab, die der Anfragende bestimmt — abgesichert in
     * `safe_fetch.py`, aber eine Fläche, die es ohne den Schalter nicht gibt.
     */
    setAllowCimd: (enabled: boolean) =>
        api.put<McpStatus>('/api/admin/settings/mcp/cimd', { enabled }),
    /**
     * Die MCP-Pfade im Reverse Proxy herstellen — ohne Zugriff auf den Server.
     *
     * Schreibt eine frische Proxy-Konfiguration und lädt sie sofort nach.
     * Wirft mit der Begründung im `detail`, wenn es nicht geht.
     */
    repairProxy: () => api.post<McpStatus>('/api/admin/mcp/proxy-repair', {}),
    listClients: () => api.get<McpClient[]>('/api/admin/mcp/clients'),
    /**
     * Verwaiste Registrierungen entfernen (`orphaned`).
     *
     * Entzieht keinen Zugang: eine Registrierung ist keiner. Was noch ein
     * Token oder einen Code trägt, bleibt stehen, ebenso alles aus der
     * letzten Stunde — ein laufender Verbindungsversuch soll den Knopf
     * überleben.
     */
    cleanupClients: () =>
        api.post<{ removed: number }>('/api/admin/mcp/clients/cleanup', {}),
    revokeClient: (clientId: string) =>
        api.delete(`/api/admin/mcp/clients/${encodeURIComponent(clientId)}`),
    listConnections: () => api.get<McpConnection[]>('/api/admin/mcp/connections'),
    disconnect: (familyId: string) =>
        api.delete(`/api/admin/mcp/connections/${encodeURIComponent(familyId)}`),
};

export const licenseApi = {
    /** `sitzung: null` nimmt ausdrücklich die Superadmin-Sitzung, auch unter `/o/<slug>/`. */
    getStatus: (sitzung: Sitzung = 'seite') => api.get<LicenseStatus>('/api/license/status', sitzung),
    activate: (license_key: string) =>
        api.post<LicenseStatus>('/api/license/activate', { license_key }),
    remove: () => api.delete<{ demo_mode: boolean }>('/api/license/'),
    instanzschluesselHinweisQuittieren: () =>
        api.delete<{ ok: boolean }>('/api/license/instanzschluessel-hinweis'),
    /** Einen nicht lesbaren Instanzschlüssel bewusst ersetzen (Bestätigung „NEU ERZEUGEN"). */
    instanzschluesselNeuErzeugen: (bestaetigung: string) =>
        api.post<{ ok: boolean; instance_pub: string }>('/api/license/instanzschluessel/neu', { bestaetigung }),
    meldung: () => api.get<LizenzMeldung>('/api/license/meldung'),
    jetztMelden: () =>
        api.post<LizenzMeldung & { ok: boolean; fehler: string | null }>('/api/license/meldung/jetzt', {}),
    meldedatei: () =>
        downloadFile('/api/license/meldedatei', `convoyplan-meldung-${new Date().toISOString().slice(0, 10)}.json`),
    aktivierung: () => api.get<LizenzAktivierung>('/api/license/aktivierung'),
    aktivieren: (code: string, betreiber: string) =>
        api.post<LizenzAktivierung>('/api/license/aktivierung', { code, betreiber }),
    aktivierungVerwerfen: () => api.delete<LizenzAktivierung>('/api/license/aktivierung'),
    /** POST statt Download-Link: Der Code gehört nicht in die Adresse. */
    aktivierungsdatei: (code: string, betreiber: string) =>
        api.post<Aktivierungsdatei>('/api/license/aktivierungsdatei', { code, betreiber }),
};

export const orgPlanAdminApi = {
    catalog: () => api.get<OrgPlanCatalogEntry[]>('/api/admin/plans/catalog'),
    list: () => api.get<AdminOrgPlanRow[]>('/api/admin/plans/organizations'),
    set: (orgId: string, data: OrgPlanSet) =>
        api.put<AdminOrgPlanRow>(`/api/admin/plans/organizations/${orgId}`, data),
    remove: (orgId: string) => api.delete<void>(`/api/admin/plans/organizations/${orgId}`),
};

export const orgPlanApi = {
    get: () => api.get<OrgPlanState>('/api/org/plan'),
};

/** Module, die der Betreiber je Organisation freischaltet (backend/app/services/org_module.py). */
export type OrgModul = 'tracker' | 'aktionsseiten' | 'branding' | 'ki';
export type OrgModule = Record<OrgModul, boolean>;

export interface OrgModulKatalog {
    module: { modul: OrgModul; label: string; beschreibung: string }[];
    /** Was ohne Entscheidung des Betreibers gilt (selbst gehostet frei, Hosting gesperrt). */
    standard: boolean;
    betriebsart: string;
}

export interface AdminOrgModulZeile {
    organization_id: string;
    organization_name: string;
    organization_slug: string;
    is_demo: boolean;
    module: OrgModule;
}

export const orgModuleAdminApi = {
    catalog: () => api.get<OrgModulKatalog>('/api/admin/modules/catalog'),
    list: () => api.get<AdminOrgModulZeile[]>('/api/admin/modules/organizations'),
    set: (orgId: string, werte: Partial<OrgModule>) =>
        api.put<AdminOrgModulZeile>(`/api/admin/modules/organizations/${orgId}`, werte),
};

/**
 * Welche Betreiberfunktionen diese Instanz zeigt (backend/app/services/saas_funktionen.py):
 * Pakete nur auf dem Hosting-Server, Module und Kartengebiet je Organisation dort
 * oder ab der zweiten Organisation.
 */
export interface OrgFunktionen {
    plaene: boolean;
    module: boolean;
    kartengebiet: boolean;
}

export interface Funktionen extends OrgFunktionen {
    betriebsart: 'selfhost' | 'hosting' | string;
    /** INSTANCE_MODE=hosting ohne Erlaubnis aus der Lizenz (oder abgelaufen): der Grund. */
    hosting_hinweis?: string | null;
    /** Hosting gewünscht und von der Lizenz erlaubt (Modul `hosting`). */
    hosting_erlaubt?: boolean;
}

export const funktionenApi = {
    portal: () => api.get<Funktionen>('/api/admin/funktionen'),
    org: () => api.get<OrgFunktionen>('/api/org/funktionen'),
};

export const orgModuleApi = {
    get: () => api.get<OrgModule>('/api/org/modules'),
};

/** Wiederherstellungspunkte der Organisation (backend/app/api/routes/org_wiederherstellung.py). */
export interface Wiederherstellungspunkt {
    id: string;
    erstellt_at: string;
    /** Zuletzt bestätigt, dass sich nichts geändert hat — sonst gleich `erstellt_at`. */
    geprueft_at: string;
    anlass: 'zeitplan' | 'manuell';
    erstellt_von_name: string | null;
    anzahl_konvois: number;
    anzahl_fahrzeuge: number;
    groesse_bytes: number;
}

/** Antwort auf „Jetzt Punkt anlegen": `unveraendert`, wenn kein neuer entstand. */
export type WiederherstellungspunktAngelegt = Wiederherstellungspunkt & { unveraendert?: boolean };

export interface FehlenderKonvoi {
    id: string;
    name: string;
    wegpunkte: number;
    fahrzeuge: number;
    /** Unterkonvois, die es heute noch gibt — sie bleiben eigenständig. */
    unterkonvois_heute: string[];
}

export interface FehlendesFahrzeug {
    id: string;
    name: string;
    war_in: { id: string; name: string; wird_eingeplant: boolean; grund: string | null }[];
}

export interface Fehlend {
    konvois: FehlenderKonvoi[];
    fahrzeuge: FehlendesFahrzeug[];
}

export interface WiederherstellungErgebnis {
    konvois: number;
    fahrzeuge: number;
    hinweise: string[];
}

export const wiederherstellungApi = {
    punkte: () => api.get<Wiederherstellungspunkt[]>('/api/org/wiederherstellung/punkte'),
    anlegen: () => api.post<WiederherstellungspunktAngelegt>('/api/org/wiederherstellung/punkte', null),
    fehlend: (id: string) => api.get<Fehlend>(`/api/org/wiederherstellung/punkte/${id}/fehlend`),
    wiederherstellen: (id: string, auswahl: { konvois: string[]; fahrzeuge: string[] }) =>
        api.post<WiederherstellungErgebnis>(`/api/org/wiederherstellung/punkte/${id}/wiederherstellen`, auswahl),
};

/** Kartengebiet je Organisation (backend/app/services/kartengebiet.py). */
export interface KartengebietLand {
    /** Geofabrik-Pfad, z. B. `europe/germany`. */
    pfad: string;
    name: string;
}

export interface KartengebietStand {
    /** `null` = ganze geladene Region. */
    laender: KartengebietLand[] | null;
    /** Ob der Betreiber entschieden hat; sonst gilt der Standard der Betriebsart. */
    entschieden: boolean;
}

export interface AdminKartengebietZeile extends KartengebietStand {
    organization_id: string;
    is_demo: boolean;
}

export interface KartengebietAuswahl {
    laender: KartengebietLand[];
    /** Standard ohne Entscheidung; `null` = ganze Region (selbst gehostet). */
    standard: KartengebietLand[] | null;
    betriebsart: string;
}

export interface OrgKartengebiet extends KartengebietStand {
    /** Umriss für die Kartenmaske; `null` = ganze Region oder nicht bestimmbar. */
    umriss: Feature<MultiPolygon> | null;
}

export const kartengebietAdminApi = {
    auswahl: () => api.get<KartengebietAuswahl>('/api/admin/kartengebiete/auswahl'),
    list: () => api.get<AdminKartengebietZeile[]>('/api/admin/kartengebiete/organizations'),
    /** `laender: null` = ganze Region, `standard: true` = zurück auf den Standard. */
    set: (orgId: string, werte: { laender?: string[] | null; standard?: boolean }) =>
        api.put<AdminKartengebietZeile>(`/api/admin/kartengebiete/organizations/${orgId}`, werte),
};

export const kartengebietApi = {
    get: () => api.get<OrgKartengebiet>('/api/org/kartengebiet'),
};

/** Kennung einer verwaltbaren Vorlage (siehe backend/app/api/routes/email_template.py). */
export type EmailTemplateKind = 'password' | 'demo_followup' | 'feedback_status';

export interface EmailTemplate {
    kind: EmailTemplateKind;
    label: string;
    description: string;
    subject: string;
    html: string;
    is_custom: boolean;
    /** Platzhalter, die in dieser Vorlage etwas bedeuten. */
    placeholders: string[];
}

export interface EmailTemplateSummary {
    kind: EmailTemplateKind;
    label: string;
    description: string;
    is_custom: boolean;
}

export interface EmailTemplateUpdate {
    subject: string;
    html: string;
}

export const emailTemplateApi = {
    list: () => api.get<EmailTemplateSummary[]>('/api/admin/email-templates'),
    get: (kind: EmailTemplateKind) =>
        api.get<EmailTemplate>(`/api/admin/email-templates/${kind}`),
    update: (kind: EmailTemplateKind, data: EmailTemplateUpdate) =>
        api.put<EmailTemplate>(`/api/admin/email-templates/${kind}`, data),
    reset: (kind: EmailTemplateKind) =>
        api.post<EmailTemplate>(`/api/admin/email-templates/${kind}/reset`, {}),
    /** Musterexemplar an die eigene Adresse; liefert den tatsächlichen Empfänger zurück. */
    sendTest: (kind: EmailTemplateKind) =>
        api.post<{ status: string; recipient: string }>(
            `/api/admin/email-templates/${kind}/test`, {},
        ),
    previewUrl: (kind: EmailTemplateKind) => `/api/admin/email-templates/${kind}/preview`,
};

export const leistellenApi = {
    list: () => api.get<Leitstelle[]>('/api/leitstellen/'),
    get: (id: string) => api.get<LeistelleDetail>(`/api/leitstellen/${id}`),
    geojson: () => api.get<GeoJSON.FeatureCollection>('/api/leitstellen/geojson'),
    create: (data: LeitstellePayload) =>
        api.post<Leitstelle>('/api/leitstellen/', data),
    update: (id: string, data: Partial<LeitstellePayload>) =>
        api.put<Leitstelle>(`/api/leitstellen/${id}`, data),
    delete: (id: string) => api.delete(`/api/leitstellen/${id}`),
    approve: (id: string) => api.post<Leitstelle>(`/api/leitstellen/${id}/approve`, {}),
    reject: (id: string, note?: string) => api.post<Leitstelle>(`/api/leitstellen/${id}/reject`, { note: note ?? null }),
    importBoundary: (id: string, file: File) =>
        uploadFile<Leitstelle>(`/api/leitstellen/${id}/boundary`, file),
    /** Fläche und Gebietsschlüssel entfernen — die Leitstelle fällt aus jedem Kanalwechsel. */
    removeBoundary: (id: string) => api.delete<LeistelleDetail>(`/api/leitstellen/${id}/boundary`),
    // Abgleich mit dem zentralen Katalog (selbst gehostet)
    abgleich: () => api.get<LeitstellenAbgleichStatus>('/api/leitstellen/abgleich'),
    abgleichStarten: () => api.post<LeitstellenAbgleichStatus>('/api/leitstellen/abgleich', {}),
    zentralUebernehmen: (id: string) => api.post<LeitstellenAbgleichStatus>(`/api/leitstellen/${id}/zentral-uebernehmen`, {}),
    zentralBehalten: (id: string) => api.post<LeitstellenAbgleichStatus>(`/api/leitstellen/${id}/zentral-behalten`, {}),
    zentralEinreichen: (id: string) => api.post<Leitstelle>(`/api/leitstellen/${id}/zentral-einreichen`, {}),
};

export const orgLeistellenApi = {
    list: () => api.get<Leitstelle[]>('/api/org/leitstellen/'),
    get: (id: string) => api.get<LeistelleDetail>(`/api/org/leitstellen/${id}`),
    geojson: () => api.get<GeoJSON.FeatureCollection>('/api/org/leitstellen/geojson'),
    create: (data: LeitstellePayload) =>
        api.post<Leitstelle>('/api/org/leitstellen/', data),
    update: (id: string, data: Partial<LeitstellePayload>) =>
        api.put<Leitstelle>(`/api/org/leitstellen/${id}`, data),
    delete: (id: string) => api.delete(`/api/org/leitstellen/${id}`),
    submit: (id: string) => api.post<Leitstelle>(`/api/org/leitstellen/${id}/submit`, {}),
    /** Globale Leitstelle für die eigene Organisation anpassen (optional gleich einreichen). */
    anpassen: (id: string, data: Partial<LeitstellePayload> & { einreichen?: boolean }) =>
        api.post<Leitstelle>(`/api/org/leitstellen/${id}/anpassen`, data),
    importBoundary: (id: string, file: File) =>
        uploadFile<Leitstelle>(`/api/org/leitstellen/${id}/boundary`, file),
    removeBoundary: (id: string) => api.delete<LeistelleDetail>(`/api/org/leitstellen/${id}/boundary`),
};

export interface OrgLookupResult {
    name: string;
    slug: string;
}

export const orgAuthApi = {
    lookup: (slug: string) => api.get<OrgLookupResult>(`/api/auth/org-lookup?slug=${encodeURIComponent(slug)}`),
    loginOrg: (email: string, password: string, org_slug: string) =>
        api.post<LoginResult>('/api/auth/login', { email, password, org_slug }),
    mfaVerify: (mfa_token: string, code: string) =>
        api.post<LoginResult>('/api/auth/mfa/verify', { mfa_token, code }),
    requestPasswordReset: (email: string, org_slug: string) =>
        api.post<{ status: string }>('/api/auth/password-reset', { email, org_slug }),
};

// ── Meldungen: Fehler und Wünsche ────────────────────────────────────────────

export type FeedbackKind = 'bug' | 'feature';
export type FeedbackSeverity = 'niedrig' | 'normal' | 'hoch' | 'kritisch';
export type FeedbackStatus =
	| 'neu'
	| 'gesichtet'
	| 'geplant'
	| 'in_arbeit'
	| 'erledigt'
	| 'abgelehnt'
	| 'duplikat';

export interface FeedbackPayload {
	kind: FeedbackKind;
	title: string;
	description: string;
	severity: FeedbackSeverity;
	page_url?: string | null;
	user_agent?: string | null;
	app_version?: string | null;
	viewport?: string | null;
	/** Data-URL (PNG, JPEG oder WebP) — siehe `FeedbackModal.svelte`. */
	screenshot?: string | null;
	/** Ob der Melder per Mail über den Stand informiert werden will. */
	benachrichtigen?: boolean;
}

export interface FeedbackSubmitted {
	id: string;
	kind: FeedbackKind;
	created_at: string;
}

export type FeedbackBenachrichtigung =
	| 'aus'
	| 'abbestellt'
	| 'keine_adresse'
	| 'vorgemerkt'
	| 'gesendet'
	| 'unzustellbar'
	| 'gesperrt'
	| 'aufgegeben'
	| 'keine';

export interface FeedbackReport {
	id: string;
	kind: FeedbackKind;
	title: string;
	description: string;
	severity: FeedbackSeverity;
	priority: FeedbackSeverity;
	status: FeedbackStatus;
	org_id: string | null;
	org_slug: string | null;
	org_name: string | null;
	org_vorhanden: boolean;
	user_id: string | null;
	reporter_email: string | null;
	reporter_name: string | null;
	reporter_role: string | null;
	is_demo: boolean;
	page_url: string | null;
	user_agent: string | null;
	app_version: string | null;
	viewport: string | null;
	has_screenshot: boolean;
	screenshot_bytes: number | null;
	/** Hosting-Server: Instanz, von der die Meldung weitergeleitet wurde. */
	herkunft: string | null;
	/** Selbst gehostet: Stand der Weiterleitung an den Hersteller. */
	weiterleitung: 'offen' | 'erledigt' | 'aufgegeben' | null;
	admin_note: string | null;
	/** Antwort an den Melder — geht per Mail hinaus, anders als `admin_note`. */
	antwort: string | null;
	/** Ob der Melder Mails über den Stand will. */
	benachrichtigen: boolean;
	/** Was mit der Mail an den Melder ist (`services/melder_benachrichtigung.zustand`). */
	benachrichtigung: FeedbackBenachrichtigung;
	benachrichtigung_faellig_at: string | null;
	benachrichtigt_at: string | null;
	handled_by_email: string | null;
	handled_at: string | null;
	created_at: string;
	updated_at: string;
}

export interface FeedbackStats {
	gesamt: number;
	offen: number;
	bugs_offen: number;
	features_offen: number;
	kritisch_offen: number;
	neu_7_tage: number;
	je_status: Record<string, number>;
}

export const feedbackApi = {
	submit: (data: FeedbackPayload) => api.post<FeedbackSubmitted>('/api/feedback', data),
	/** Ob die Meldung auch an den Hersteller geht — für den Hinweis im Dialog. */
	empfaenger: () =>
		api.get<{ hersteller: boolean; benachrichtigt: boolean }>('/api/feedback/empfaenger'),
};

export interface FeedbackFilter {
	kind?: FeedbackKind | '';
	status?: FeedbackStatus | '';
	offen?: boolean;
}

export const feedbackAdminApi = {
	list: (filter: FeedbackFilter = {}) => {
		const q = new URLSearchParams();
		if (filter.kind) q.set('kind', filter.kind);
		if (filter.status) q.set('status', filter.status);
		if (filter.offen) q.set('offen', 'true');
		const qs = q.toString();
		// Ausdrücklich die organisationslose Sitzung: das Adminportal liegt
		// außerhalb jeder Organisation, und ein mitgeschickter `X-Org-Slug`
		// zeigte dort auf ein Cookie, das es nicht gibt.
		return api.get<FeedbackReport[]>(`/api/admin/feedback${qs ? `?${qs}` : ''}`, null);
	},
	stats: () => api.get<FeedbackStats>('/api/admin/feedback/stats', null),
	update: (
		id: string,
		data: { status?: FeedbackStatus; priority?: FeedbackSeverity; admin_note?: string; antwort?: string }
	) => api.patch<FeedbackReport>(`/api/admin/feedback/${id}`, data, null),
	remove: (id: string) => api.delete(`/api/admin/feedback/${id}`, null),
	/** Die Adresse des Bildschirmfotos — hinter der Superadmin-Sitzung. */
	screenshotUrl: (id: string) => `/api/admin/feedback/${id}/screenshot`,
};
