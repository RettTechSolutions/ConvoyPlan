/**
 * Schnee, der auf waagrechten Kanten liegen bleibt: oben auf Karten, Knöpfen und
 * Feldern. Gezeichnet auf die Leinwand der Partikel, die Seite selbst wird nur
 * gelesen: kein Knoten, kein Stil, kein Klick ändert sich.
 *
 * Dieselbe Datei liegt in der App (`frontend/src/lib/saison/`) und auf der
 * Website (`src/scripts/saison/`). Wer eine ändert, zieht die andere mit.
 */

/** Abstand der Stützpunkte einer Schneedecke in px. */
const RASTER = 4;
/**
 * Zwei Zeitkonstanten: Eine erste Schicht liegt nach einer halben Minute, danach
 * wächst die Decke über gut zehn Minuten weiter bis zur vollen Höhe. Die ist
 * gedeckelt, weil über der Kante oft gleich Text oder der nächste Knopf steht.
 */
const ERSTE_SCHICHT = 0.4;
const TAU_ERSTE_MS = 15_000;
const TAU_WEITER_MS = 5 * 60_000;
/** So fein wird geprüft, wo eine Kante verdeckt ist. */
const ABSCHNITT = 24;
const MAX_ABSCHNITTE = 40;
/** Mehr Kanten zugleich zeichnet niemand mit Gewinn. */
const MAX_KANTEN = 80;
const SUCHE_MS = 600;
const SUCHE_BEIM_SCROLLEN_MS = 120;
/** Karte und Marker bleiben frei, ebenso was ausdrücklich keinen Schnee will. */
const OHNE_SCHNEE = '.maplibregl-map, [data-ohne-schnee]';

type Kante = {
	el: Element;
	/** Wie hoch hier höchstens Schnee liegt. */
	max: number;
	radiusL: number;
	radiusR: number;
	/** Von gelandeten Flocken, je Stützpunkt; `profil` macht die Decke uneben. */
	haufen: number[];
	profil: number[];
	/** Je Abschnitt: ist die Kante dort zu sehen? */
	offen: boolean[];
	/** Lage im laufenden Bild. */
	x: number; y: number; breite: number;
};

const durchsichtig = (farbe: string) => /^transparent$|[,/]\s*0(\.0+)?%?\)$/.test(farbe);

/** Der nächste gefärbte Grund hinter einem Element. */
function grund(el: Element | null): string {
	for (; el; el = el.parentElement) {
		const farbe = getComputedStyle(el).backgroundColor;
		if (!durchsichtig(farbe)) return farbe;
	}
	return '';
}

/** Hat das Element oben eine Kante, die man sieht? */
function hatKante(el: Element, stil: CSSStyleDeclaration): boolean {
	if (parseFloat(stil.borderTopWidth) > 0 && !durchsichtig(stil.borderTopColor)) return true;
	if (stil.backgroundClip === 'text') return false;
	if (!durchsichtig(stil.backgroundColor)) return stil.backgroundColor !== grund(el.parentElement);
	return stil.backgroundImage.includes('linear-gradient') && parseFloat(stil.borderTopLeftRadius) > 0;
}

export function schneedecke() {
	/** Seit wann es ein Element sichtbar gibt: ein frischer Dialog ist noch schneefrei. */
	const seit = new WeakMap<Element, number>();
	const bekannt = new WeakMap<Element, Kante>();
	let kanten: Kante[] = [];
	let naechsteSuche = 0;
	let gescrollt = false;

	const beimScrollen = () => (gescrollt = true);
	// Mit `capture`, weil Scrollereignisse innerer Bereiche nicht aufsteigen.
	window.addEventListener('scroll', beimScrollen, { capture: true, passive: true });

	/**
	 * Wo die Kante zu sehen ist. Unter einem Dialog, hinter der Kopfzeile, außerhalb
	 * des Rollbereichs liegt nichts; eine halb verdeckte Karte behält den Rest.
	 */
	function sichtbareAbschnitte(el: Element, r: DOMRect, radius: number): boolean[] {
		const n = Math.min(MAX_ABSCHNITTE, Math.max(1, Math.round(r.width / ABSCHNITT)));
		const einzug = Math.min(r.width / 2, radius + 1);
		return Array.from({ length: n }, (_, i) => {
			const x = r.left + Math.min(r.width - einzug, Math.max(einzug, ((i + 0.5) / n) * r.width));
			const oben = document.elementFromPoint(x, r.top + 2);
			return oben !== null && el.contains(oben);
		});
	}

	function suchen(jetzt: number) {
		const gefunden: Kante[] = [];
		for (const el of document.body.querySelectorAll('*')) {
			const r = el.getBoundingClientRect();
			if (r.width < 36 || r.height < 16) {
				seit.delete(el); // Zugeklappt oder ausgeblendet: danach fängt es neu an.
				continue;
			}
			if (!seit.has(el)) seit.set(el, jetzt);
			if (gefunden.length >= MAX_KANTEN) continue;
			// Am oberen Rand sähe man keinen Schnee; über die ganze Breite ist es ein
			// Seitenabschnitt und keine Kante.
			if (r.top < 8 || r.top > window.innerHeight) continue;
			if (r.left <= 0 && r.right >= window.innerWidth) continue;
			if (r.right < 0 || r.left > window.innerWidth) continue;
			const stil = getComputedStyle(el);
			if (stil.display === 'inline' || !hatKante(el, stil)) continue;
			if (el.closest(OHNE_SCHNEE) || !el.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;
			// Kopfzeile in der Karte, Knopf in der Hülle: eine Kante, eine Decke.
			if (gefunden.some((k) => Math.abs(k.y - r.top) <= 3 && k.el.contains(el))) continue;
			const radiusL = Math.min(parseFloat(stil.borderTopLeftRadius) || 0, r.width / 2, r.height / 2);
			const radiusR = Math.min(parseFloat(stil.borderTopRightRadius) || 0, r.width / 2, r.height / 2);
			const offen = sichtbareAbschnitte(el, r, Math.max(radiusL, radiusR));
			if (!offen.includes(true)) continue;

			const spalten = Math.max(2, Math.ceil(r.width / RASTER) + 1);
			let k = bekannt.get(el);
			if (!k || k.haufen.length !== spalten) {
				const a = Math.random() * 7;
				const b = Math.random() * 7;
				k = {
					el, max: 0, radiusL, radiusR, offen, x: 0, y: 0, breite: 0,
					haufen: new Array(spalten).fill(0),
					profil: Array.from({ length: spalten }, (_, i) => 0.78 + 0.14 * Math.sin(i / 5 + a) + 0.08 * Math.sin(i / 2.1 + b)),
				};
				bekannt.set(el, k);
			}
			// Auf einem Knopf liegt weniger als auf einer Karte.
			k.max = Math.min(18, Math.max(7, r.height / 7));
			Object.assign(k, { offen, radiusL, radiusR, x: r.left, y: r.top, breite: r.width });
			gefunden.push(k);
		}
		kanten = gefunden;
	}

	/** Wie weit die Oberkante an dieser Stelle wegen der runden Ecke tiefer liegt. */
	function ecke(k: Kante, dx: number): number {
		const r = dx < k.breite / 2 ? k.radiusL : k.radiusR;
		const rand = Math.min(dx, k.breite - dx);
		return rand >= r ? 0 : r - Math.sqrt(Math.max(0, r * r - (r - rand) ** 2));
	}

	const offenBei = (k: Kante, dx: number) =>
		k.offen[Math.min(k.offen.length - 1, Math.floor((dx / k.breite) * k.offen.length))];

	function hoehe(k: Kante, i: number, gewachsen: number): number {
		const dx = Math.min(i * RASTER, k.breite);
		if (!offenBei(k, dx)) return 0;
		const rand = Math.min(dx, k.breite - dx);
		const auslauf = Math.min(1, rand / 10) ** 0.6;
		// Auf dem steilen Teil einer Rundung hält sich nichts.
		const halt = Math.max(0, 1 - ecke(k, dx) / 8);
		return Math.min(k.max * 1.25, k.max * k.profil[i] * gewachsen + k.haufen[i]) * auslauf * halt;
	}

	/** Anteil der vollen Höhe, der bis jetzt gewachsen ist (0 bis 1). */
	function gewachsen(k: Kante, jetzt: number): number {
		const alter = Math.max(0, jetzt - (seit.get(k.el) ?? jetzt));
		return ERSTE_SCHICHT * (1 - Math.exp(-alter / TAU_ERSTE_MS)) + (1 - ERSTE_SCHICHT) * (1 - Math.exp(-alter / TAU_WEITER_MS));
	}

	return {
		/** Einmal je Bild, vor `landet` und `zeichnen`: sucht Kanten und liest ihre Lage. */
		vorbereiten(jetzt: number) {
			if (jetzt >= naechsteSuche || (gescrollt && naechsteSuche - jetzt < SUCHE_MS - SUCHE_BEIM_SCROLLEN_MS)) {
				gescrollt = false;
				naechsteSuche = jetzt + SUCHE_MS;
				suchen(jetzt);
				return;
			}
			for (const k of kanten) {
				const r = k.el.getBoundingClientRect();
				k.x = r.left;
				k.y = r.top;
				k.breite = r.width;
			}
		},

		/** Bleibt eine Flocke, die von `vorher` nach `y` gefallen ist, hier liegen? */
		landet(x: number, vorher: number, y: number, r: number): boolean {
			for (const k of kanten) {
				if (vorher >= k.y || y < k.y || x < k.x || x > k.x + k.breite || !offenBei(k, x - k.x)) continue;
				const mitte = Math.round((x - k.x) / RASTER);
				for (let d = -3; d <= 3; d++) {
					const i = mitte + d;
					if (i < 0 || i >= k.haufen.length) continue;
					k.haufen[i] = Math.min(k.max * 0.5, k.haufen[i] + r * 0.4 * Math.exp(-(d * d) / 3));
				}
				return true;
			}
			return false;
		},

		zeichnen(ctx: CanvasRenderingContext2D, jetzt: number, hell: boolean) {
			ctx.save();
			// Weiß auf Weiß sähe niemand: im hellen Theme ein kühles Blau mit Kontur.
			ctx.fillStyle = hell ? '#d3e2f4' : 'rgba(240, 246, 255, .94)';
			ctx.strokeStyle = 'rgba(148, 174, 210, .9)';
			ctx.lineWidth = 1;
			for (const k of kanten) {
				const g = gewachsen(k, jetzt);
				if (k.max * g < 0.3) continue;
				const letzte = Math.min(k.haufen.length - 1, Math.ceil(k.breite / RASTER));
				const liegt = Array.from({ length: letzte + 1 }, (_, i) => hoehe(k, i, g));
				const x = (i: number) => k.x + Math.min(i * RASTER, k.breite);
				const boden = (i: number) => k.y + ecke(k, Math.min(i * RASTER, k.breite)) + 1;
				// Je zusammenhängendem Stück: Über Verdecktem bliebe sonst ein Strich stehen.
				for (let von = 0; von <= letzte; von++) {
					if (!liegt[von]) continue;
					let bis = von;
					while (bis < letzte && liegt[bis + 1]) bis++;
					ctx.beginPath();
					ctx.moveTo(x(von), boden(von));
					for (let i = von; i <= bis; i++) ctx.lineTo(x(i), boden(i) - liegt[i]);
					ctx.lineTo(x(bis), boden(bis));
					if (hell) ctx.stroke();
					for (let i = bis - 1; i > von; i--) ctx.lineTo(x(i), boden(i));
					ctx.closePath();
					ctx.fill();
					von = bis;
				}
			}
			ctx.restore();
		},

		stoppen() {
			window.removeEventListener('scroll', beimScrollen, { capture: true });
			kanten = [];
		},
	};
}
