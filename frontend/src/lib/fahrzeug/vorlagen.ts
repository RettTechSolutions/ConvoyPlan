/**
 * Richtwerte für neue Fahrzeuge (`FahrzeugDialog.svelte`). Eine Vorlage füllt nur
 * Maße und Gewichte, alles bleibt änderbar. Gewählt sind eher große Werte ihrer
 * Klasse: Mit einem zu kleinen Maß führte die Route unter eine zu niedrige Brücke
 * oder in eine zu enge Baustelle, mit einem zu großen kostet sie höchstens Umweg.
 *
 * Die Breite ist die **mit Spiegeln** — so misst Zeichen 264. Ein Lkw mit 2,55 m
 * im Fahrzeugschein kommt damit auf rund 3 m.
 */
export interface Fahrzeugvorlage {
	id: string;
	name: string;
	/** Für wen sie gedacht ist, steht am Knopf. */
	hinweis: string;
	height_cm: number;
	width_cm: number;
	length_cm: number;
	weight_kg: number;
	axle_load_kg: number;
}

export const VORLAGEN: Fahrzeugvorlage[] = [
	{ id: 'pkw', name: 'Pkw', hinweis: 'Kombi, Kommandowagen', height_cm: 170, width_cm: 210, length_cm: 490, weight_kg: 2500, axle_load_kg: 1400 },
	{ id: 'minibus', name: 'Mini-Bus', hinweis: '9 Sitze, bis 3,5 t', height_cm: 280, width_cm: 245, length_cm: 600, weight_kg: 3500, axle_load_kg: 2250 },
	{ id: 'lkw7', name: '7,5 t', hinweis: 'leichter Lkw', height_cm: 340, width_cm: 290, length_cm: 850, weight_kg: 7500, axle_load_kg: 5600 },
	{ id: 'lkw16', name: '16 t', hinweis: 'Zweiachser, Löschfahrzeug', height_cm: 360, width_cm: 300, length_cm: 950, weight_kg: 16000, axle_load_kg: 11500 },
	{ id: 'lkw40', name: '40 t', hinweis: 'Sattel- oder Gliederzug', height_cm: 400, width_cm: 300, length_cm: 1875, weight_kg: 40000, axle_load_kg: 11500 },
];
