<script lang="ts">
	/**
	 * Der Foto-Link (Entwurf 2026-12-25): Fahrer schicken Fotos zur Aktionsseite,
	 * mit nichts als einem QR-Code. Bedient wird sie am Lkw, oft bei schlechtem
	 * Netz. Deshalb große Ziele, wenige Worte und kein „angekommen“, das der
	 * Server nicht bestätigt hat.
	 *
	 * Von Fahrer-Link und Begleit-App führt bewusst kein Weg hierher: Einsatz
	 * und Öffentlichkeit bleiben getrennt.
	 */
	import { onMount, tick } from 'svelte';
	import { exifLesen } from '$lib/foto/exif';
	import { alsFeld, angabenVon, fruehestens, ORT_TEXT, uhrzeit, zeitLesen, zeitText, type AngabenFoto, type Gps } from '$lib/foto/angaben';
	import { gruppieren } from '$lib/foto/gruppen';
	import OrtWaehlen from '$lib/foto/OrtWaehlen.svelte';
	import { istEndgueltig, wartezeit } from '$lib/foto/senden';
	import { verkleinern } from '$lib/foto/bild';
	import { FotoFehler, fotoApi, geraeteKennung, neueUploadId, type FotoSeite } from '$lib/foto/api';

	interface Foto extends AngabenFoto {
		/** Verkleinert; das Original wird nach dem Einlesen nicht mehr gebraucht. */
		bild: Blob;
		vorschau: string;
	}

	const HOECHSTENS = 30;
	const TEXT_MAX = 500;
	const VORSCHAU_KANTE = 320;
	/** EXIF steht am Anfang; so liegt nie ein ganzes Original im Speicher. */
	const KOPF_BYTES = 512 * 1024;
	/** Länger braucht die kleine Antwort beim Laden nur, wenn die Verbindung hängt. */
	const LADEFRIST_MS = 15_000;
	/** Ab hier bietet die Seite einen neuen Versuch an. Von selbst bricht sie noch nicht ab: Langsam ist nicht tot. */
	const LANGSAM_MS = 20_000;
	/**
	 * Der Server nimmt einen Upload höchstens zehn Minuten lang an. Danach kann
	 * dieser Versuch nicht mehr gelingen, auch wenn die Leitung ihn nie beendet.
	 */
	const SENDEFRIST_MS = 11 * 60_000;
	/** Manche Telefone öffnen trotz `capture` die Galerie. Älter heißt: nicht eben aufgenommen. */
	const EBEN_MS = 5 * 60_000;

	/** 402 kommt vom Lizenzwächter, sein Text richtet sich an den Betreiber. */
	const OHNE_LIZENZ = 'Die Seite nimmt gerade keine Fotos an. Bitte sag deiner Organisation Bescheid.';

	let api: ReturnType<typeof fotoApi>;
	let seite = $state<FotoSeite | null>(null);
	let ungueltig = $state(false);
	let ladefehler = $state('');

	let fotos = $state.raw<Foto[]>([]);
	/** Text je Foto statt je Gruppe: Gruppen ändern sich mit jedem Foto. */
	let texte = $state<Record<string, string>>({});
	/** Von Hand gesetzt, ebenfalls je Foto. Die Aufteilung bleibt bei den Zeiten aus den Fotos. */
	let zeitHand = $state<Record<string, number>>({});
	let ortHand = $state<Record<string, Gps>>({});
	/** Offene Eingabe der Uhrzeit, gemerkt an einem Foto der Gruppe. */
	let zeitEingabe = $state<{ foto: string; vorher: string; wert: string; fehler: string } | null>(null);
	/** Ebenso: Während die Karte offen ist, können vorbereitete Fotos dazukommen. */
	let karteFuer = $state.raw<{ foto: string; start: Gps | null } | null>(null);
	let name = $state('');
	let vorbereitet = $state<{ nr: number; von: number } | null>(null);
	let hinweise = $state<string[]>([]);

	let phase = $state<'wahl' | 'sendet' | 'wartet' | 'fertig'>('wahl');
	let netzFehlt = $state(false);
	let langsam = $state(false);
	let angekommen = $state(0);
	/** Fotos, die der letzte Lauf übrig gelassen hat. Später gewählte gehören nicht dazu. */
	let uebrig = $state.raw(new Set<string>());
	/**
	 * Beiträge ohne Antwort, je Kennung ihre Fotos: Sie könnten doch da sein. Das
	 * gilt über neue Anläufe hinweg, bis der Server genau diese Kennung klärt.
	 */
	let ungewiss = $state.raw(new Map<string, string[]>());
	/** Absage, die alles Weitere betrifft. */
	let absage = $state('');
	/** Absage zu einer Gruppe, nach der Kennung ihres ersten Fotos. */
	let gruppenAbsage = $state<Record<string, string>>({});

	let standZeile = $state<HTMLElement>();
	let galerieFeld = $state<HTMLInputElement>();

	const gruppen = $derived(gruppieren(fotos) as Foto[][]);
	const reihenfolge = $derived(gruppen.flat());
	const bezeichnung = (f: Foto) => `Foto ${reihenfolge.indexOf(f) + 1}`;
	const unterwegs = $derived(phase === 'sendet' || phase === 'wartet');
	const nFotos = (n: number) => (n === 1 ? '1 Foto' : `${n} Fotos`);
	const angekommenText = $derived(`${nFotos(angekommen)} angekommen, ${angekommen === 1 ? 'liegt' : 'liegen'} bei der Presse`);

	const restText = $derived.by(() => {
		const rest = fotos.filter((f) => uebrig.has(f.id));
		const offen = new Set([...ungewiss.values()].flat());
		const vielleicht = rest.filter((f) => offen.has(f.id)).length;
		const sicher = rest.length - vielleicht;
		return [
			sicher && `${nFotos(sicher)} ${sicher === 1 ? 'wurde' : 'wurden'} nicht gesendet.`,
			vielleicht && `${nFotos(vielleicht)} ${vielleicht === 1 ? 'ist' : 'sind'} vielleicht nicht angekommen.`,
		].filter(Boolean).join(' ');
	});

	const frist = (min: number) =>
		min === 60 ? 'einer Stunde' : min % 60 === 0 ? `${min / 60} Stunden` : `${min} Minuten`;

	const gruppenText = (g: Foto[]) => g.map((f) => texte[f.id]).filter(Boolean).join('\n').slice(0, TEXT_MAX);
	function textSetzen(g: Foto[], wert: string) {
		for (const f of g) delete texte[f.id];
		texte[g[0].id] = wert;
	}

	const angaben = (g: Foto[]) => angabenVon(g, vonHand(zeitHand, g), vonHand(ortHand, g));
	/** Treffen zwei Gruppen mit eigener Angabe zusammen, gilt die des früheren Fotos. */
	const vonHand = <T,>(werte: Record<string, T>, g: Foto[]) => g.map((f) => werte[f.id]).find((w) => w !== undefined);
	function handSetzen<T>(werte: Record<string, T>, g: Foto[], wert: T | undefined) {
		// Allen Fotos: So bleibt die Angabe, wenn eins geht oder die Gruppe sich teilt.
		for (const f of g) {
			if (wert === undefined) delete werte[f.id];
			else werte[f.id] = wert;
		}
		// Die Absage galt der alten Angabe.
		delete gruppenAbsage[g[0].id];
	}

	const gleich = (a: Gps | null, b: Gps | null) => a?.lat === b?.lat && a?.lon === b?.lon;
	const zeitOffen = (g: Foto[]) => zeitEingabe !== null && g.some((f) => f.id === zeitEingabe!.foto);

	/** Für die Grenzen des Felds. Geprüft wird beim Übernehmen, mit der Zeit von dann. */
	let jetzt = $state(Date.now());
	const zeitFeldOffen = $derived(zeitEingabe !== null);
	$effect(() => {
		if (!zeitFeldOffen) return;
		const uhr = setInterval(() => { jetzt = Date.now(); }, 10_000);
		return () => clearInterval(uhr);
	});

	async function zeitOeffnen(g: Foto[]) {
		jetzt = Date.now();
		const wert = alsFeld(angaben(g).aufnahme ?? jetzt);
		zeitEingabe = { foto: g[0].id, vorher: angaben(g).aufnahme === null ? '' : wert, wert, fehler: '' };
		await tick();
		document.getElementById('foto-zeitfeld')?.focus();
	}

	async function zeitSchliessen(g: Foto[], uebernehmen: boolean) {
		if (uebernehmen && zeitEingabe!.wert !== zeitEingabe!.vorher) {
			const ms = zeitLesen(zeitEingabe!.wert, Date.now());
			if (typeof ms === 'string') {
				zeitEingabe!.fehler = ms;
				return;
			}
			handSetzen(zeitHand, g, ms);
		}
		zeitEingabe = null;
		await zumKnopf('zeit', g);
	}

	/** Der gedrückte Knopf ist weg; die Tastatur soll an der Angabe bleiben. */
	async function zumKnopf(art: 'zeit' | 'ort', g: Foto[]) {
		await tick();
		document.getElementById(`${art}-${g[0].id}`)?.focus();
	}

	function zuruecksetzen(art: 'zeit' | 'ort', g: Foto[]) {
		handSetzen<unknown>(art === 'zeit' ? zeitHand : ortHand, g, undefined);
		zumKnopf(art, g);
	}

	function karteFertig(punkt: Gps | null) {
		const { foto, start } = karteFuer!;
		const gruppe = gruppen.find((g) => g.some((f) => f.id === foto))!;
		if (punkt && !gleich(punkt, start)) handSetzen(ortHand, gruppe, punkt);
		karteFuer = null;
		zumKnopf('ort', gruppe);
	}

	async function hinzufuegen(feld: HTMLInputElement, kamera: boolean) {
		// Vor allem anderen: Fotos direkt aus der Kamera tragen am iPhone weder
		// Zeit noch Ort, für sie gilt dieser Moment.
		const moment = Date.now();
		const auswahl = [...(feld.files ?? [])];
		// Sonst meldet das Feld dasselbe Foto kein zweites Mal.
		feld.value = '';
		if (!auswahl.length || vorbereitet || phase !== 'wahl') return;
		hinweise = [];
		const platz = HOECHSTENS - fotos.length;
		const dabei = auswahl.slice(0, platz);
		if (auswahl.length > platz) {
			const zuViel = auswahl.length - platz;
			hinweise.push(`Höchstens ${HOECHSTENS} auf einmal. ${nFotos(zuViel)} ${zuViel === 1 ? 'ist' : 'sind'} nicht dabei, schick ${zuViel === 1 ? 'es' : 'sie'} danach.`);
		}
		for (const [i, datei] of dabei.entries()) {
			vorbereitet = { nr: i + 1, von: dabei.length };
			try {
				const meta = exifLesen(await datei.slice(0, KOPF_BYTES).arrayBuffer());
				const bild = await verkleinern(datei);
				const vorschau = URL.createObjectURL(await verkleinern(bild, VORSCHAU_KANTE));
				if (beendet) return URL.revokeObjectURL(vorschau);
				const ausKamera = kamera && Math.abs(moment - (meta.aufnahme ?? moment)) < EBEN_MS;
				fotos = [...fotos, { id: neueUploadId(), aufnahme: meta.aufnahme ?? (kamera ? moment : null), gps: meta.gps, bild, vorschau, ausKamera }];
			} catch {
				hinweise.push(`Foto ${i + 1} von ${dabei.length} (${datei.name}) kann dieses Telefon nicht lesen. Es wird nicht mitgeschickt.`);
			}
		}
		vorbereitet = null;
	}

	/** Nimmt Fotos aus der Auswahl und gibt ihre Vorschaubilder frei. */
	function wegnehmen(weg: Foto[]) {
		for (const f of weg) {
			URL.revokeObjectURL(f.vorschau);
			delete texte[f.id];
			delete zeitHand[f.id];
			delete ortHand[f.id];
		}
		fotos = fotos.filter((f) => !weg.includes(f));
	}

	async function entfernen(foto: Foto, gruppe: Foto[]) {
		const nr = reihenfolge.indexOf(foto);
		// Text und Gruppe bleiben, auch wenn ihr erstes Foto geht. Die Absage
		// dagegen galt der alten Zusammenstellung.
		const text = gruppenText(gruppe);
		const rest = gruppe.filter((f) => f !== foto);
		// Später dazugekommene Fotos kennen die Angaben der Gruppe noch nicht.
		handSetzen(zeitHand, gruppe, vonHand(zeitHand, gruppe));
		handSetzen(ortHand, gruppe, vonHand(ortHand, gruppe));
		if (zeitOffen(gruppe)) zeitEingabe = rest.length ? { ...zeitEingabe!, foto: rest[0].id } : null;
		delete gruppenAbsage[gruppe[0].id];
		wegnehmen([foto]);
		if (rest.length && text) textSetzen(rest, text);
		await tick();
		// Der Knopf ist weg; ohne Ziel begänne die Tastatur wieder ganz oben.
		const knoepfe = document.querySelectorAll<HTMLElement>('.weg');
		(knoepfe[Math.min(nr, knoepfe.length - 1)] ?? galerieFeld)?.focus();
	}

	// ── Senden ───────────────────────────────────────────────────────────

	let beendet = false;
	/** Läuft gerade ein Versuch, bricht das hier ihn ab. */
	let laufend: AbortController | null = null;
	/** Wartet die Seite auf den nächsten Versuch, beendet das hier die Pause. */
	let weiter: (() => void) | null = null;
	let ohnePause = false;

	/** Ein Versuch, abbrechbar und spätestens nach `frist` beendet. Nach LANGSAM_MS läuft `beiLangsam`. */
	async function versuchen<T>(aufruf: (signal: AbortSignal) => Promise<T>, frist: number, beiLangsam = () => {}): Promise<T> {
		const abbruch = new AbortController();
		const uhren = [setTimeout(beiLangsam, LANGSAM_MS), setTimeout(() => abbruch.abort(), frist)];
		laufend = abbruch;
		ohnePause = false;
		try {
			return await aufruf(abbruch.signal);
		} finally {
			uhren.forEach(clearTimeout);
			laufend = null;
		}
	}

	function warten(versuch: number): Promise<void> {
		if (ohnePause) return Promise.resolve();
		return new Promise((fertig) => {
			const uhr = setTimeout(() => weiter?.(), wartezeit(versuch) * 1000);
			weiter = () => {
				clearTimeout(uhr);
				weiter = null;
				fertig();
			};
		});
	}

	/**
	 * Sofort neu versuchen. Einen laufenden Versuch abzubrechen ist ungefährlich:
	 * War er doch durch, erkennt der Server die Wiederholung an ihrer Kennung.
	 */
	function jetztVersuchen() {
		if (weiter) weiter();
		else if (laufend) {
			ohnePause = true;
			laufend.abort();
		} else if (ladefehler) laden();
	}

	async function laden() {
		if (laufend || weiter) return;
		for (let versuch = 1; ; versuch++) {
			try {
				seite = await versuchen((s) => api.seite(s), LADEFRIST_MS);
				ladefehler = '';
				return;
			} catch (e) {
				const { status, grund, meldung } = e as FotoFehler;
				if (beendet) return;
				if (status === 404) {
					ungueltig = true;
					return;
				}
				if (istEndgueltig(status, grund)) {
					ladefehler = meldung ?? (status === 402 ? OHNE_LIZENZ : `Die Seite lässt sich nicht laden (Fehler ${status}).`);
					return;
				}
				ladefehler = `${status === null ? 'Kein Netz.' : 'Der Server antwortet gerade nicht.'} Ich versuche es weiter.`;
				await warten(versuch);
				if (beendet) return;
			}
		}
	}

	/** Kennung je Inhalt: Wer dieselben Fotos nach einer Absage noch einmal schickt, soll keine Dublette erzeugen. */
	const kennungen = new Map<string, string>();
	function kennungFuer(inhalt: unknown): string {
		const schluessel = JSON.stringify(inhalt);
		const da = kennungen.get(schluessel) ?? neueUploadId();
		kennungen.set(schluessel, da);
		return da;
	}

	/** Versucht es, bis der Server zusagt oder endgültig ablehnt. */
	async function zustellen(gruppe: Foto[], geraet: string, pruefungTelegram: boolean): Promise<number | FotoFehler> {
		const gilt = angaben(gruppe);
		const text = gruppenText(gruppe).trim();
		const absender = seite?.name_erfragen ? name.trim() : '';
		const beitrag = {
			geraet,
			uploadId: kennungFuer([gruppe.map((f) => f.id), text, absender, vonHand(zeitHand, gruppe), vonHand(ortHand, gruppe)]),
			bilder: gruppe.map((f) => f.bild),
			angaben: gilt,
			text,
			name: absender,
			pruefungTelegram,
		};
		for (let versuch = 1; ; versuch++) {
			phase = 'sendet';
			langsam = false;
			try {
				return await versuchen((s) => api.senden(beitrag, s), SENDEFRIST_MS, () => { langsam = true; });
			} catch (e) {
				const fehler = e as FotoFehler;
				if (beendet) return fehler;
				if (istEndgueltig(fehler.status, fehler.grund)) {
					// Ging vorher eine Antwort verloren, können die Fotos trotzdem da
					// sein. Eine Absage mit Grund schließt das aus, denn eine
					// Wiederholung erkennt der Server vorher, außer der Link gilt nicht mehr.
					if (fehler.status !== 404 && fehler.grund) {
						ungewiss = new Map([...ungewiss].filter(([id]) => id !== beitrag.uploadId));
					}
					return fehler;
				}
				if (fehler.status === null || fehler.status >= 500) {
					ungewiss = new Map(ungewiss).set(beitrag.uploadId, gruppe.map((f) => f.id));
				}
				netzFehlt = fehler.status === null;
				phase = 'wartet';
				await warten(versuch);
				if (beendet) return fehler;
			}
		}
	}

	async function abschicken() {
		if (phase !== 'wahl' || vorbereitet || zeitEingabe || !fotos.length) return;
		absage = '';
		gruppenAbsage = {};
		angekommen = 0;
		uebrig = new Set(fotos.map((f) => f.id));
		const geraet = geraeteKennung();
		// Es zählt, was beim Drücken dastand, auch für spätere Versuche.
		const hinweisGesehen = !!seite?.pruefung_telegram;
		phase = 'sendet';
		zeigen();
		for (const gruppe of [...gruppen]) {
			const ergebnis = await zustellen(gruppe, geraet, hinweisGesehen);
			if (beendet) return;
			if (typeof ergebnis === 'number') {
				angekommen += ergebnis;
				wegnehmen(gruppe);
				continue;
			}
			if (ergebnis.status === 404) {
				ungueltig = true;
				phase = 'wahl';
				return;
			}
			const satz = ergebnis.meldung ?? (ergebnis.status === 402 ? OHNE_LIZENZ : `Der Server hat die Fotos nicht angenommen (Fehler ${ergebnis.status}).`);
			// Diese Absagen gelten dem Beitrag. Alle anderen (Gerät, Link, Seite)
			// träfen auch den nächsten, den zu senden kostete nur Datenvolumen.
			if ([400, 413, 422].includes(ergebnis.status!)) {
				gruppenAbsage[gruppe[0].id] = satz;
			} else {
				absage = satz;
				break;
			}
		}
		phase = fotos.length ? 'wahl' : 'fertig';
		zeigen();
	}

	/** Der gedrückte Knopf verschwindet; das Ergebnis soll im Bild sein und vorgelesen werden. */
	async function zeigen() {
		await tick();
		standZeile?.focus();
	}

	async function weitere() {
		phase = 'wahl';
		angekommen = 0;
		hinweise = [];
		await tick();
		galerieFeld?.focus();
	}

	// Solange Fotos da sind, die nur dieser Tab hat. Auf iOS fragt der Browser
	// nicht verlässlich, deshalb steht der Stand auch auf der Seite. Gilt der Link
	// nicht mehr, ist nichts mehr zu retten.
	let verwerfen = $state(false);
	const zuVerlieren = $derived(!ungueltig && !verwerfen && (fotos.length > 0 || vorbereitet !== null));
	$effect(() => {
		if (!zuVerlieren) return;
		const fragen = (e: BeforeUnloadEvent) => e.preventDefault();
		window.addEventListener('beforeunload', fragen);
		return () => window.removeEventListener('beforeunload', fragen);
	});

	/** Wer einen zweiten QR-Code im selben Tab öffnet, ändert nur das Fragment. */
	async function neuerLink() {
		if (location.hash.slice(1) === token) return;
		if (zuVerlieren && !confirm('Hier sind noch Fotos, die nicht angekommen sind. Trotzdem den neuen Link öffnen? Die Fotos gehen dann verloren.')) {
			// Die Adresse soll zu dem Link gehören, für den die Fotos gedacht sind.
			history.replaceState(history.state, '', `#${token}`);
			return;
		}
		verwerfen = true;
		// Erst muss die Rückfrage des Browsers weg sein, sonst käme sie noch dazu.
		await tick();
		location.reload();
	}

	let token = '';
	onMount(() => {
		// Bleibt in der Adresse stehen, damit Neuladen geht. Sonst kommt es
		// nirgends hin: nicht in eine Adresse, einen Speicher oder ein Log.
		token = location.hash.slice(1);
		api = fotoApi(token);
		// Fremde Zeichen ließen schon den Kopf scheitern und sähen dann aus wie „kein Netz“.
		if (/^[A-Za-z0-9_-]+$/.test(token)) laden();
		else ungueltig = true;
		return () => {
			beendet = true;
			laufend?.abort();
			weiter?.();
			wegnehmen(fotos);
		};
	});
</script>

<svelte:window ononline={jetztVersuchen} onhashchange={neuerLink} />

<svelte:head>
	<title>{seite ? `${seite.title} · Fotos` : 'Fotos schicken'}</title>
	<meta name="robots" content="noindex" />
	<meta name="referrer" content="no-referrer" />
</svelte:head>

<main>
	{#if ungueltig}
		<div class="kasten" role="alert">
			<p>Dieser Link gilt nicht mehr. Bitte bei deiner Organisation einen neuen holen.</p>
			{#if angekommen}<p>{angekommenText}.</p>{/if}
			{#if restText}<p>{restText}</p>{/if}
		</div>
	{:else if ladefehler}
		<p class="kasten" role="alert">{ladefehler}</p>
		<button class="knopf" onclick={jetztVersuchen}>Jetzt versuchen</button>
	{:else if !seite}
		<p class="leise" role="status">Lade …</p>
	{:else}
		<header>
			<h1>{seite.title}</h1>
			<p class="konvoi">{seite.konvoi}</p>
		</header>

		{#if !seite.annahme}
			<p class="kasten" role="status">{seite.meldung ?? 'Gerade werden keine Fotos angenommen.'}</p>
			<button class="knopf" onclick={laden}>Noch einmal nachsehen</button>
		{:else}
			{#if phase === 'wahl'}
				<div class="quellen">
					<label class={{ wahl: true, gesperrt: vorbereitet }}>
						<input type="file" accept="image/*" capture="environment" disabled={!!vorbereitet}
							onchange={(e) => hinzufuegen(e.currentTarget, true)} />
						<span aria-hidden="true">📷</span> Foto aufnehmen
					</label>
					<label class={{ wahl: true, gesperrt: vorbereitet }}>
						<input type="file" accept="image/*" multiple disabled={!!vorbereitet} bind:this={galerieFeld}
							onchange={(e) => hinzufuegen(e.currentTarget, false)} />
						<span aria-hidden="true">🖼️</span> Aus Galerie wählen
					</label>
				</div>
			{/if}

			<div role="status">
				{#if vorbereitet}<p class="leise">Foto {vorbereitet.nr} von {vorbereitet.von} wird vorbereitet …</p>{/if}
				{#if hinweise.length}
					<ul class="kasten gelb" data-testid="foto-hinweis">
						{#each hinweise as h (h)}<li>{h}</li>{/each}
					</ul>
				{/if}
			</div>

			{#if gruppen.length > 1 && phase === 'wahl'}
				<p class="leise">Die Fotos sind nach Uhrzeit aufgeteilt. Zu jedem Teil kannst du etwas schreiben.</p>
			{/if}
			{#each gruppen as gruppe (gruppe[0].id)}
				{const gilt = $derived(angaben(gruppe))}
				<fieldset disabled={unterwegs}>
					<legend class={{ 'nur-vorlesen': gruppen.length === 1 }}>
						{gilt.aufnahme === null ? 'Ohne Uhrzeit' : uhrzeit(gilt.aufnahme)}
					</legend>
					<ul class="bilder">
						{#each gruppe as foto (foto.id)}
							<li>
								<img src={foto.vorschau} alt={bezeichnung(foto)} />
								{#if phase === 'wahl'}
									<button class="weg" aria-label="{bezeichnung(foto)} entfernen" onclick={() => entfernen(foto, gruppe)}>
										<span aria-hidden="true">✕</span>
									</button>
								{/if}
							</li>
						{/each}
					</ul>
					<div class="angabe" data-testid="foto-zeit">
						<p aria-live="polite"><span aria-hidden="true">🕐</span> <span>{zeitText(gilt)}</span></p>
						{#if phase === 'wahl' && !zeitOffen(gruppe)}
							<button id="zeit-{gruppe[0].id}" class="klein" aria-label="Uhrzeit ändern" disabled={!!zeitEingabe} onclick={() => zeitOeffnen(gruppe)}>Ändern</button>
							{#if gilt.zeitQuelle === 'hand'}
								<button class="klein" aria-label="Uhrzeit zurücksetzen" onclick={() => zuruecksetzen('zeit', gruppe)}>Zurücksetzen</button>
							{/if}
						{/if}
					</div>
					{#if phase === 'wahl' && zeitEingabe && zeitOffen(gruppe)}
						<form class="eingabe" novalidate onsubmit={(e) => { e.preventDefault(); zeitSchliessen(gruppe, true); }}>
							<label class="feld">
								Wann war das?
								<input id="foto-zeitfeld" type="datetime-local" min={alsFeld(fruehestens(jetzt))} max={alsFeld(jetzt)}
									aria-invalid={!!zeitEingabe.fehler} aria-describedby="foto-zeitfehler"
									bind:value={zeitEingabe.wert} oninput={() => { zeitEingabe!.fehler = ''; }} />
							</label>
							{#if zeitEingabe.fehler}<p class="fehler" id="foto-zeitfehler" role="alert">{zeitEingabe.fehler}</p>{/if}
							<div class="paar">
								<button class="klein" type="button" onclick={() => zeitSchliessen(gruppe, false)}>Abbrechen</button>
								<button class="klein fertig" type="submit">Übernehmen</button>
							</div>
						</form>
					{/if}
					<div class="angabe" data-testid="foto-ort">
						<p aria-live="polite"><span aria-hidden="true">📍</span> <span>{ORT_TEXT[gilt.ortQuelle]}</span></p>
						{#if phase === 'wahl'}
							<button id="ort-{gruppe[0].id}" class="klein" onclick={() => { karteFuer = { foto: gruppe[0].id, start: gilt.gps }; }}>{gilt.gps ? 'Karte ansehen' : 'Ort wählen'}</button>
							{#if gilt.ortQuelle === 'hand'}
								<button class="klein" aria-label="Ort zurücksetzen" onclick={() => zuruecksetzen('ort', gruppe)}>Zurücksetzen</button>
							{/if}
						{/if}
					</div>
					{#if gruppenAbsage[gruppe[0].id]}
						<p class="kasten rot" role="alert">{gruppenAbsage[gruppe[0].id]}</p>
					{/if}
					<label class="feld">
						Text (optional)
						<textarea rows="2" maxlength={TEXT_MAX} placeholder="Was ist zu sehen?"
							value={gruppenText(gruppe)} oninput={(e) => textSetzen(gruppe, e.currentTarget.value)}></textarea>
					</label>
				</fieldset>
			{/each}

			{#if seite.name_erfragen && fotos.length}
				<label class="feld">
					Name (optional)
					<input type="text" maxlength="80" autocomplete="given-name" disabled={unterwegs} bind:value={name} />
				</label>
			{/if}

			{#if absage}<p class="kasten rot" role="alert">{absage}</p>{/if}

			<div class="stand" role="status" tabindex="-1" data-testid="foto-stand" bind:this={standZeile}>
				{#if angekommen}
					<p class="kasten gruen"><span aria-hidden="true">✓</span> {angekommenText}</p>
				{/if}
				{#if phase === 'sendet'}
					<p class={['kasten', langsam && 'gelb']}>
						{langsam ? 'Das dauert länger. Seite offen lassen.' : 'Wird gesendet … Seite offen lassen'}
					</p>
				{:else if phase === 'wartet'}
					<p class="kasten gelb">
						{netzFehlt ? 'Kein Netz.' : 'Der Server nimmt gerade nichts an.'} Ich versuche es weiter, Seite offen lassen.
					</p>
				{:else if restText}
					<p>{restText}</p>
				{/if}
			</div>

			{#if seite.pruefung_telegram}
				<p class="kasten">Zur Prüfung geht das Foto über Telegram an die Pressestelle.</p>
			{/if}

			{#if phase === 'wartet' || (phase === 'sendet' && langsam)}
				<button class="knopf" onclick={jetztVersuchen}>Jetzt versuchen</button>
			{:else if phase === 'fertig'}
				<button class="knopf" onclick={weitere}>Weitere schicken</button>
			{:else if phase === 'wahl' && fotos.length}
				{#if zeitEingabe}<p class="leise">Erst die Uhrzeit übernehmen oder abbrechen.</p>{/if}
				<button class="knopf senden" disabled={!!vorbereitet || !!zeitEingabe} onclick={abschicken}>{nFotos(fotos.length)} abschicken</button>
			{/if}

			<p class="leise">
				Die Pressestelle prüft jedes Foto. Öffentlich wird es frühestens nach {frist(seite.verzoegerung_min)}.
				Schick nur, was alle sehen dürfen.
			</p>
			<p class="leise">
				Ort und Uhrzeit nutzen wir nur, um das Foto an der Strecke einzuordnen.
			</p>
		{/if}
	{/if}
</main>

{#if karteFuer}
	<OrtWaehlen start={karteFuer.start} fertig={karteFertig} />
{/if}

<style>
	main {
		max-width: 34rem;
		margin: 0 auto;
		padding: max(1rem, env(safe-area-inset-top)) max(1rem, env(safe-area-inset-right))
			max(2rem, env(safe-area-inset-bottom)) max(1rem, env(safe-area-inset-left));
		color: var(--text-1);
		line-height: 1.45;
	}
	h1 { margin: 0; font-size: 1.4rem; line-height: 1.2; overflow-wrap: anywhere; hyphens: auto; }
	.konvoi { margin: .15rem 0 1rem; font-size: 1.05rem; color: var(--text-2); overflow-wrap: anywhere; }
	.leise { margin: .75rem 0; color: var(--text-2); }

	.quellen { display: grid; gap: .75rem; }
	.wahl, .knopf {
		display: flex;
		align-items: center;
		justify-content: center;
		gap: .6rem;
		width: 100%;
		min-height: 60px;
		padding: .5rem 1rem;
		border: 1px solid var(--border);
		border-radius: 12px;
		background: var(--surface-2);
		color: var(--text-1);
		font: inherit;
		font-size: 1.1rem;
		font-weight: 600;
		cursor: pointer;
	}
	.wahl { position: relative; }
	.knopf { margin-top: 1rem; }
	/* Über dem ganzen Knopf und nur durchsichtig: So bleibt es für Tastatur und Vorleser ein Feld. */
	.wahl input { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; cursor: pointer; }
	.wahl:focus-within { outline: 3px solid var(--marke-schrift); outline-offset: 2px; }
	.gesperrt { color: var(--text-muted); }
	.senden { background: var(--gruen-flaeche); border-color: transparent; color: #fff; }
	.senden:hover { background: var(--gruen-flaeche-hover); }
	.senden:disabled { opacity: .6; }
	.knopf:focus-visible, .weg:focus-visible { outline: 3px solid var(--marke-schrift); outline-offset: 2px; }

	.kasten {
		margin: .75rem 0;
		padding: .75rem 1rem;
		border: 1px solid var(--border);
		border-radius: 10px;
		background: var(--surface-2);
		overflow-wrap: anywhere;
	}
	div.kasten p { margin: .25rem 0; }
	ul.kasten { list-style: none; }
	.gelb { background: color-mix(in srgb, #d9a900 15%, var(--surface-1)); color: var(--hinweis-gelb); }
	.rot { background: color-mix(in srgb, #e23d28 15%, var(--surface-1)); color: var(--hinweis-rot); }
	.gruen { background: color-mix(in srgb, #3fa56a 18%, var(--surface-1)); color: var(--hinweis-gruen); font-weight: 600; }

	fieldset {
		min-width: 0;
		margin: 1rem 0;
		padding: .75rem;
		border: 1px solid var(--border);
		border-radius: 12px;
		background: var(--surface-1);
	}
	legend { padding: 0 .4rem; font-weight: 600; }
	.nur-vorlesen { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
	.bilder { display: grid; grid-template-columns: repeat(auto-fill, minmax(88px, 1fr)); gap: .5rem; margin: 0; padding: 0; list-style: none; }
	.bilder li { position: relative; aspect-ratio: 1; }
	.bilder img { display: block; width: 100%; height: 100%; object-fit: cover; border-radius: 8px; background: var(--surface-2); }
	/* Zum Treffen groß, zu sehen nur der kleine Kreis. */
	.weg { position: absolute; top: 0; right: 0; width: 44px; height: 44px; padding: 0; border: 0; border-radius: 8px; background: none; cursor: pointer; }
	.weg span {
		position: absolute;
		top: 4px;
		right: 4px;
		width: 28px;
		border-radius: 50%;
		background: rgba(0, 0, 0, .75);
		color: #fff;
		font-size: 1rem;
		line-height: 28px;
	}

	.angabe { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: .25rem .5rem; margin-top: .5rem; }
	.angabe p { display: flex; flex: 1 1 13rem; gap: .5rem; margin: 0; overflow-wrap: anywhere; }
	.klein {
		min-height: 44px;
		padding: .25rem .9rem;
		border: 1px solid var(--border);
		border-radius: 8px;
		background: var(--surface-2);
		color: var(--text-1);
		font: inherit;
		font-weight: 600;
		cursor: pointer;
	}
	.klein:disabled { color: var(--text-muted); }
	.klein:focus-visible { outline: 3px solid var(--marke-schrift); outline-offset: 2px; }
	.fertig { background: var(--gruen-flaeche); border-color: transparent; color: #fff; }
	.eingabe { margin: .25rem 0 .75rem; }
	.fehler { margin: .5rem 0 0; color: var(--hinweis-rot); }
	.paar { display: grid; grid-template-columns: 1fr 1fr; gap: .5rem; margin-top: .75rem; }
	.paar .klein { padding-inline: .25rem; }

	.feld { display: block; margin-top: .75rem; font-weight: 600; }
	.feld textarea, .feld input {
		display: block;
		width: 100%;
		min-height: 48px;
		margin-top: .25rem;
		padding: .6rem .75rem;
		border: 1px solid var(--border);
		border-radius: 8px;
		background: var(--bg);
		color: var(--text-1);
		font: inherit;
		font-size: 1rem;
		font-weight: 400;
		resize: vertical;
	}
	/* Sonst ist das Kalendersymbol im dunklen Design schwarz auf schwarz. */
	input[type='datetime-local'] { color-scheme: dark; }
	:global([data-theme='light']) input[type='datetime-local'] { color-scheme: light; }
	.stand { outline: none; scroll-margin-bottom: 6rem; }
</style>
