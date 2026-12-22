/**
 * Das Fahrzeugformular ohne Oberfläche: Felder als Zeichenkette, wie sie in den
 * Eingaben stehen, Prüfung mit denselben Grenzen wie das Backend
 * (`schemas/vehicle.py`) und die Umrechnung für die API.
 */
import type { Vehicle } from '$lib/api';
import { MAX_JE_ROLLE } from '$lib/tracking/staerke';

const ZAHLEN = [
	'height_cm', 'width_cm', 'length_cm', 'weight_kg', 'axle_load_kg',
	'tank_capacity_l', 'fuel_consumption_l100km', 'current_fuel_l',
	'battery_capacity_kwh', 'consumption_kwh_100km', 'current_charge_kwh',
	'staerke_soll_fuehrer', 'staerke_soll_unterfuehrer', 'staerke_soll_mannschaften',
] as const;
type Zahlfeld = (typeof ZAHLEN)[number];
const TEXTE = ['name', 'callsign', 'license_plate', 'convoy_role'] as const;
type Textfeld = (typeof TEXTE)[number];

/** `<input type="number">` gibt eine Zahl oder `null` zurück, der Anfangswert ist Text. */
export type FahrzeugForm = Record<Textfeld, string> &
	Record<Zahlfeld, string | number | null> & { propulsion: 'combustion' | 'electric' };

export const zahl = (wert: string | number | null | undefined): number | null => {
	if (wert === '' || wert == null) return null;
	const n = Number(wert);
	return Number.isFinite(n) ? n : null;
};

export function formular(v?: Vehicle | null): FahrzeugForm {
	const quelle = (v ?? {}) as unknown as Record<string, unknown>;
	const text = (k: string) => (quelle[k] != null ? String(quelle[k]) : '');
	return {
		...(Object.fromEntries([...TEXTE, ...ZAHLEN].map((k) => [k, text(k)])) as Record<Textfeld | Zahlfeld, string>),
		propulsion: v?.propulsion === 'electric' ? 'electric' : 'combustion',
	};
}

const GRENZEN: [Zahlfeld, string, number, number, string][] = [
	['height_cm', 'Höhe', 100, 450, 'cm'],
	['width_cm', 'Breite', 100, 400, 'cm'],
	['length_cm', 'Länge', 100, 3000, 'cm'],
	['weight_kg', 'Gewicht', 100, 100000, 'kg'],
	['axle_load_kg', 'Größte Achslast', 1000, 20000, 'kg'],
	['tank_capacity_l', 'Tankvolumen', 0, 5000, 'Liter'],
	['fuel_consumption_l100km', 'Verbrauch', 0, 500, 'l/100 km'],
	['current_fuel_l', 'Füllstand', 0, 5000, 'Liter'],
	['battery_capacity_kwh', 'Akkukapazität', 0, 5000, 'kWh'],
	['consumption_kwh_100km', 'Verbrauch', 0, 1000, 'kWh/100 km'],
	['current_charge_kwh', 'Ladestand', 0, 5000, 'kWh'],
	// Dieselben Grenzen wie hinten (`staerke.MAX_JE_ROLLE`).
	['staerke_soll_fuehrer', 'Führer der Regelbesatzung', 0, MAX_JE_ROLLE, 'Personen'],
	['staerke_soll_unterfuehrer', 'Unterführer der Regelbesatzung', 0, MAX_JE_ROLLE, 'Personen'],
	['staerke_soll_mannschaften', 'Mannschaften der Regelbesatzung', 0, MAX_JE_ROLLE, 'Personen'],
];

/** Erstes Problem mit seinem Feld, oder `null`. Das Feld sagt dem Dialog, was er aufklappt. */
export function pruefen(form: FahrzeugForm): { feld: Textfeld | Zahlfeld; text: string } | null {
	if (!form.name.trim()) return { feld: 'name', text: 'Bitte einen Namen eintragen.' };
	const fremd = form.propulsion === 'electric'
		? ['tank_capacity_l', 'fuel_consumption_l100km', 'current_fuel_l']
		: ['battery_capacity_kwh', 'consumption_kwh_100km', 'current_charge_kwh'];
	for (const [feld, label, min, max, einheit] of GRENZEN) {
		if (fremd.includes(feld)) continue;
		const n = zahl(form[feld]);
		if (n != null && (n < min || n > max)) {
			return { feld, text: `${label} muss zwischen ${min} und ${max} ${einheit} liegen.` };
		}
	}
	return null;
}

/** Für die API: leer heißt `null`, die Felder der anderen Antriebsart werden geleert. */
export function nutzlast(form: FahrzeugForm) {
	const electric = form.propulsion === 'electric';
	const zahlen = Object.fromEntries(ZAHLEN.map((k) => [k, zahl(form[k])])) as Record<Zahlfeld, number | null>;
	return {
		name: form.name.trim(), callsign: form.callsign, license_plate: form.license_plate, convoy_role: form.convoy_role,
		propulsion: form.propulsion,
		...zahlen,
		...(electric
			? { tank_capacity_l: null, fuel_consumption_l100km: null, current_fuel_l: null }
			: { battery_capacity_kwh: null, consumption_kwh_100km: null, current_charge_kwh: null }),
	};
}
