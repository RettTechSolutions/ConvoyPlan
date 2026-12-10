<!--
	Assistent „Ziel hinzufügen“ für die Kopie außer Haus (Admin → System → Sicherung):
	Art → Daten → Schlüssel sichern → erneut anmelden → Probe → wartend.
	Arten und Felder kommen aus dem Register (`GET …/offsite/arten`): Kacheln je Gruppe, beliebte
	zuerst, mit Suche; was der Host noch nicht kann, steht ausgegraut mit Grund da. Hinaus gehen nur
	die Felder der gewählten Vorlage (`zielBody`), immer mit `vorlage`.
	Geprüft wird hier nur grob; die Wahrheit ist die 422 des Backends (`fehlerText`).
	Alles Geheime (Zugangsfelder, crypt-Werte, Bestätigung) lebt nur im Zustand dieser
	Komponente: nie in Storage, Adresse oder Konsole, und es wird geleert, sobald die
	Anfrage angenommen ist, beim Scheitern der Probe und beim Schließen.
	OneDrive ersetzt das Eingeben der Zugangsdaten durch die Anmeldung per Gerätecode (`OnedriveAnmeldung`);
	das Zugangspaket gehört zum Geheimen und geht nur als `onedrive: {paket}` an `zielAnlegen`.
-->
<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { sicherungApi, type ZielAnlegenBody } from '$lib/api';
	import ErneutAnmelden from './ErneutAnmelden.svelte';
	import OffsiteZielFelder from './OffsiteZielFelder.svelte';
	import OnedriveAnmeldung from './OnedriveAnmeldung.svelte';
	import {
		auftragAbwarten, fehlerGrund, fehlerText, GRUND_NICHT_ANGEBOTEN, letzteVierPassen, SCHUTZ_TEXT,
		startWerte, zielBody, type ArtenAntwort, type Vorlage, type VorlageGruppe,
	} from './sicherung';

	let { neuLaden, schliessen, onKeinMailversand, onedriveVerfuegbar = false }: {
		neuLaden: () => Promise<void>;
		schliessen: () => void;
		/** Das Backend lehnt wegen fehlendem Mailversand ab: die Liste zeigt dann ihren Hinweis. */
		onKeinMailversand: () => void;
		/** `onedrive_verfuegbar` aus dem Status; ohne Client-ID gibt es die Kachel nicht. */
		onedriveVerfuegbar?: boolean;
	} = $props();

	const NACHFRAGEN_MS = 3_000;
	const HOECHSTENS_MS = 120_000;

	type Schritt = 'art' | 'daten' | 'schluessel' | 'anmelden' | 'probe' | 'wartend' | 'unklar';
	const SCHRITTE: { id: Schritt; label: string }[] = [
		{ id: 'art', label: 'Art' }, { id: 'daten', label: 'Daten' }, { id: 'schluessel', label: 'Schlüssel' },
		{ id: 'anmelden', label: 'Anmelden' }, { id: 'probe', label: 'Probe' }, { id: 'wartend', label: 'Fertig' },
	];

	/** Feste Reihenfolge der Gruppen; die Namen kommen aus der Antwort, sonst diese. */
	const GRUPPEN: { schluessel: VorlageGruppe; name: string }[] = [
		{ schluessel: 'objekt', name: 'Objektspeicher (S3 & Co.)' },
		{ schluessel: 'laufwerk', name: 'Cloud-Laufwerke' },
		{ schluessel: 'eigen', name: 'Eigener Server & NAS' },
		{ schluessel: 'protokoll', name: 'Server-Protokolle' },
	];
	/** Gründe der Ablehnung, die zum eingefügten Token gehören: die Meldung steht dort. */
	const TOKEN_GRUENDE = ['token_abgelaufen', 'onedrive', 'onedrive_laufwerk'];

	let schritt = $state<Schritt>('art');
	let arten = $state<ArtenAntwort | null>(null);
	let artenFehler = $state('');
	let suche = $state('');
	let vorlage = $state<Vorlage | null>(null);
	let name = $state('');
	let tage = $state('30');
	let loeschen = $state<'anbieter' | 'server'>('server');
	let werte = $state<Record<string, string>>({});
	let tokenFehler = $state('');
	/** OneDrive: Zugangspaket aus der Gerätecode-Anmeldung (Geheimes) und das Konto dazu. */
	let onedrivePaket = '';
	let onedriveKonto = $state<{ konto: string | null; driveType: string | null } | null>(null);

	let modus = $state<'neu' | 'vorhanden' | null>(null);
	let cryptPasswort = $state('');
	let cryptSalt = $state('');
	let bestaetigungEingabe = $state('');
	let ladeSchluessel = $state(false);
	let token = $state('');
	/** Nach einer abgelaufenen Bestätigung wurde schon einmal erneut angemeldet (höchstens einmal je Absenden). */
	let neuAngemeldet = false;

	let fehler = $state('');
	let ergebnis = $state<{ aktivAb: string | null; hostkey: string | null } | null>(null);
	let weg = false;
	onDestroy(() => { weg = true; geheimesLeeren(); });

	const schrittNr = $derived(SCHRITTE.findIndex((s) => s.id === schritt));
	const art = $derived(vorlage?.weg ?? null);

	async function artenLaden() {
		artenFehler = '';
		try {
			const a = await sicherungApi.offsiteArten();
			if (!weg) arten = a;
		} catch (e: unknown) {
			if (!weg) artenFehler = fehlerText(e, 'Die Liste der Ziele konnte nicht geladen werden.');
		}
	}
	onMount(artenLaden);

	/** Gruppen in fester Reihenfolge, darin beliebte zuerst; gefiltert nach der Suche (Name, Beschreibung). */
	const gruppen = $derived.by(() => {
		if (!arten) return [];
		const q = suche.trim().toLocaleLowerCase('de');
		const passend = arten.vorlagen.filter((v) =>
			(v.weg !== 'onedrive' || onedriveVerfuegbar)
			&& (!q || `${v.name} ${v.beschreibung}`.toLocaleLowerCase('de').includes(q)));
		return GRUPPEN.map((g) => ({
			schluessel: g.schluessel,
			name: arten!.gruppen.find((x) => x.schluessel === g.schluessel)?.name ?? g.name,
			vorlagen: passend.filter((v) => v.gruppe === g.schluessel)
				.sort((a, b) => Number(b.beliebt) - Number(a.beliebt)),
		})).filter((g) => g.vorlagen.length > 0);
	});

	function artWaehlen(v: Vorlage) {
		if (!v.angeboten || vorlage?.schluessel === v.schluessel) return;
		geheimesLeeren();
		vorlage = v;
		werte = startWerte(v);
		tokenFehler = '';
		loeschen = 'server';
	}

	function onedriveVergessen() {
		onedrivePaket = '';
		onedriveKonto = null;
	}

	/** Zugangsfelder mit `geheim`, crypt-Werte und Bestätigung; Name, Art und Ziel-Angaben bleiben für einen neuen Versuch. */
	function geheimesLeeren() {
		if (vorlage) {
			for (const f of vorlage.felder) if (f.geheim) werte[f.schluessel] = '';
		}
		cryptPasswort = '';
		cryptSalt = '';
		bestaetigungEingabe = '';
		token = '';
		modus = null;
		onedriveVergessen();
	}

	function zahlGueltig(w: string, von: number, bis: number): boolean {
		const n = Number(w);
		return w.trim() !== '' && Number.isInteger(n) && n >= von && n <= bis;
	}

	const datenGueltig = $derived.by(() => {
		const v = vorlage;
		if (!v) return false;
		if (!name.trim() || name.length > 60 || !zahlGueltig(tage, 1, 3650)) return false;
		for (const f of v.basis ? [...v.felder, v.basis] : v.felder) {
			const w = (werte[f.schluessel] ?? '').trim();
			if (f.pflicht && !w) return false;
			if (f.typ === 'zahl' && w && !zahlGueltig(w, 1, 65535)) return false;
		}
		if (art === 'onedrive' && !onedriveKonto) return false;
		if (art === 'webdav' && !(werte.url ?? '').trim().startsWith('https://')) return false;
		if (art === 'sftp' && !!(werte.passwort ?? '') === !!(werte.schluessel ?? '').trim()) return false;
		return true;
	});

	const schluesselGueltig = $derived(
		modus === 'neu'
			? letzteVierPassen(cryptPasswort, bestaetigungEingabe)
			: modus === 'vorhanden'
				? cryptPasswort.trim().length >= 16 && cryptSalt.trim().length >= 16
				: false,
	);

	async function neuenSchluesselHolen() {
		modus = 'neu';
		bestaetigungEingabe = '';
		fehler = '';
		if (cryptPasswort && cryptSalt) return;
		ladeSchluessel = true;
		try {
			const g = await sicherungApi.geheimnis();
			if (weg) return;
			cryptPasswort = g.crypt_passwort;
			cryptSalt = g.crypt_salt;
		} catch (e: unknown) {
			modus = null;
			fehler = fehlerText(e, 'Der Schlüssel konnte nicht erzeugt werden.');
		} finally {
			ladeSchluessel = false;
		}
	}

	function vorhandenWaehlen() {
		modus = 'vorhanden';
		cryptPasswort = '';
		cryptSalt = '';
		bestaetigungEingabe = '';
		fehler = '';
	}

	function body(): ZielAnlegenBody {
		const v = vorlage!;
		const zugang = zielBody(v, werte, v.basis ? werte[v.basis.schluessel] : undefined);
		return {
			name: name.trim(),
			...zugang,
			loeschen: v.weg === 's3' ? loeschen : 'server',
			aufbewahrung_tage: Number(tage),
			crypt_passwort: cryptPasswort.trim(),
			crypt_salt: cryptSalt.trim(),
			...(v.weg === 'onedrive' ? { onedrive: { paket: onedrivePaket } } : {}),
		};
	}

	async function anlegen(bestaetigung: string) {
		fehler = '';
		schritt = 'probe';
		let auftrag: string;
		let aktivAb: string | null;
		try {
			const antwort = await sicherungApi.zielAnlegen(body(), bestaetigung);
			auftrag = antwort.auftrag;
			aktivAb = antwort.aktiv_ab;
		} catch (e: unknown) {
			if (weg) return;
			const status = (e as { status?: number } | null)?.status;
			if (fehlerGrund(e) === 'kein_mailversand') {
				onKeinMailversand();
				geheimesLeeren();
				schliessen();
				return;
			}
			// Nur 401 und 403 mit `bestaetigung_noetig` heißen „Bestätigung abgelaufen“, und das einmal je Absenden.
			if ((status === 401 || (status === 403 && fehlerGrund(e) === 'bestaetigung_noetig')) && !neuAngemeldet) {
				neuAngemeldet = true;
				token = '';
				fehler = 'Die Bestätigung ist abgelaufen. Bitte erneut anmelden.';
				schritt = 'anmelden';
				return;
			}
			// Das Token taugt nicht (abgelaufen, Laufwerk nicht lesbar, Microsoft nicht erreichbar):
			// gefragt wurde vor dem Auftrag, angelegt ist nichts. Neu einfügen, die Meldung steht am Feld.
			const grund = fehlerGrund(e);
			if (grund && TOKEN_GRUENDE.includes(grund) && vorlage?.felder.some((f) => f.typ === 'token')) {
				token = '';
				for (const f of vorlage.felder) if (f.typ === 'token') werte[f.schluessel] = '';
				tokenFehler = fehlerText(e, 'Das Token wurde nicht angenommen.');
				schritt = 'daten';
				return;
			}
			// Kein Status (Netzabbruch) oder 5xx: der Server kann schon angelegt haben.
			if (status === undefined || status >= 500) {
				unklar();
				return;
			}
			// Abgewiesen (401/403/409/422 …): nichts wurde angelegt, die Eingaben bleiben für einen neuen Versuch.
			token = '';
			// Ein abgewiesenes Paket taugt nicht noch einmal: neu bei Microsoft anmelden.
			if (art === 'onedrive' && status === 422 && fehlerGrund(e) === 'onedrive_paket') onedriveVergessen();
			fehler = fehlerText(e, 'Das Ziel konnte nicht angelegt werden.');
			schritt = 'daten';
			return;
		}
		// Die Anfrage ist angenommen: was geheim war, wird nicht mehr gebraucht.
		geheimesLeeren();
		try {
			const e = await auftragAbwarten(auftrag, { intervallMs: NACHFRAGEN_MS, hoechstensMs: HOECHSTENS_MS });
			if (weg) return;
			if (e === 'zeitueberschreitung') {
				unklar();
			} else if (e.status === 'verfallen' || e.ok === false) {
				fehler = e.meldung || 'Die Probe am Ziel ist gescheitert.';
				schritt = 'daten';
			} else {
				ergebnis = { aktivAb: e.aktiv_ab ?? aktivAb, hostkey: e.hostkey ?? null };
				schritt = 'wartend';
			}
		} catch {
			if (weg) return;
			unklar();
		}
		try { await neuLaden(); } catch { /* Stand bleibt */ }
	}

	/** Endzustand: ob angelegt wurde, ist offen. Geheimes ist geleert, es gibt nur „Schließen“. */
	function unklar() {
		geheimesLeeren();
		fehler = '';
		schritt = 'unklar';
	}

	function schliesse() {
		geheimesLeeren();
		schliessen();
	}

	function zeit(iso: string | null | undefined): string {
		if (!iso) return 'unbekannt';
		const d = new Date(iso);
		return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('de-DE', { dateStyle: 'medium', timeStyle: 'short' });
	}

	function zurueck() {
		fehler = '';
		if (schritt === 'daten') schritt = 'art';
		else if (schritt === 'schluessel') schritt = 'daten';
		else if (schritt === 'anmelden') schritt = 'schluessel';
	}
</script>

<div class="assistent" data-testid="ziel-assistent" role="group" aria-label="Ziel hinzufügen">
	<ol class="schritte" aria-label="Schritte">
		{#each SCHRITTE as s, i (s.id)}
			<li class:aktiv={i === schrittNr} class:getan={i < schrittNr}>{s.label}</li>
		{/each}
	</ol>

	{#if fehler && schritt !== 'schluessel'}
		<p class="fehler" role="alert" data-testid="probe-fehler">{fehler}</p>
	{/if}

	{#if schritt === 'art'}
		<p class="hint">Wohin soll die verschlüsselte Kopie gehen?</p>
		{#if artenFehler}
			<p class="fehler" role="alert" data-testid="arten-fehler">{artenFehler}</p>
			<button type="button" class="btn-small" onclick={artenLaden}>Erneut versuchen</button>
		{:else if !arten}
			<p class="hint" role="status">Die Ziele werden geladen …</p>
		{:else}
			<label class="feld"><span>Suchen</span>
				<input type="search" bind:value={suche} autocomplete="off" placeholder="z. B. Hetzner, Nextcloud, Dropbox"
					data-testid="art-suche" /></label>
			{#each gruppen as g (g.schluessel)}
				<section class="gruppe" data-testid={`gruppe-${g.schluessel}`}>
					<h4>{g.name}</h4>
					<div class="arten">
						{#each g.vorlagen as v (v.schluessel)}
							<button type="button" class="art" class:gewaehlt={vorlage?.schluessel === v.schluessel}
								aria-pressed={vorlage?.schluessel === v.schluessel} disabled={!v.angeboten}
								onclick={() => artWaehlen(v)} data-testid={`art-${v.schluessel}`}>
								<strong>{v.name}</strong>
								<span>{v.beschreibung}</span>
								{#if !v.angeboten}<span class="grund" data-testid="art-grund">{v.grund || GRUND_NICHT_ANGEBOTEN}</span>{/if}
							</button>
						{/each}
					</div>
				</section>
			{:else}
				<p class="hint" data-testid="art-keine">Kein Ziel passt zur Suche.</p>
			{/each}
		{/if}
		<div class="knoepfe">
			<button type="button" class="btn-small" disabled={!vorlage} onclick={() => (schritt = 'daten')} data-testid="assistent-weiter">Weiter</button>
			<button type="button" class="btn-small" onclick={schliesse} data-testid="assistent-abbrechen">Abbrechen</button>
		</div>

	{:else if schritt === 'daten' && vorlage}
		<div class="felder">
			<p class="hint" data-testid="vorlage-name"><strong>{vorlage.name}</strong></p>
			{#if vorlage.hilfe}<p class="hint" data-testid="vorlage-hilfe">{vorlage.hilfe}</p>{/if}
			<label class="feld"><span>Name</span>
				<input type="text" maxlength="60" bind:value={name} autocomplete="off" data-testid="feld-name" /></label>
			{#if art === 'onedrive'}
				{#if onedriveKonto}
					<div data-testid="onedrive-konto">
						<p>Angemeldet bei Microsoft{onedriveKonto.konto ? `: ${onedriveKonto.konto}` : ''}{onedriveKonto.driveType ? ` (${onedriveKonto.driveType})` : ''}</p>
						<button type="button" class="btn-small" onclick={onedriveVergessen} data-testid="onedrive-anderes">Anderes Konto</button>
					</div>
				{:else}
					<OnedriveAnmeldung onFertig={(e) => { onedrivePaket = e.paket; onedriveKonto = { konto: e.konto, driveType: e.driveType }; }} />
				{/if}
			{/if}
			<OffsiteZielFelder {vorlage} bind:werte {tokenFehler} />
			<label class="feld"><span>Aufbewahrung (Tage)</span>
				<input type="text" inputmode="numeric" bind:value={tage} data-testid="feld-aufbewahrung" /></label>
			{#if art === 's3'}
				<label class="feld"><span>Löschen</span>
					<select bind:value={loeschen} data-testid="feld-loeschen">
						<option value="server">durch den Server</option>
						<option value="anbieter">durch den Anbieter</option>
					</select></label>
			{:else}
				<p class="hint" data-testid="loeschen-fest">Löschen: durch den Server (bei {vorlage.name} nicht anders möglich).</p>
			{/if}
			<p class="hint" data-testid="schutz">Schutz: {SCHUTZ_TEXT[art === 's3' ? loeschen : 'server']}</p>
		</div>
		<div class="knoepfe">
			<button type="button" class="btn-small" onclick={zurueck} data-testid="assistent-zurueck">Zurück</button>
			<button type="button" class="btn-small" disabled={!datenGueltig} onclick={() => { fehler = ''; tokenFehler = ''; schritt = 'schluessel'; }} data-testid="assistent-weiter">Weiter</button>
			<button type="button" class="btn-small" onclick={schliesse} data-testid="assistent-abbrechen">Abbrechen</button>
		</div>

	{:else if schritt === 'schluessel'}
		<p class="hint">
			Die Kopie wird vor dem Hochladen mit einem Passwort und einem Salt verschlüsselt. Ohne beide Werte ist sie wertlos —
			und sie liegen nur auf diesem Server.
		</p>
		{#if fehler}<p class="fehler" role="alert">{fehler}</p>{/if}
		<div class="knoepfe">
			<button type="button" class="btn-small" class:gewaehlt={modus === 'neu'} aria-pressed={modus === 'neu'}
				onclick={neuenSchluesselHolen} disabled={ladeSchluessel} data-testid="schluessel-neu">Neuen Schlüssel erzeugen</button>
			<button type="button" class="btn-small" class:gewaehlt={modus === 'vorhanden'} aria-pressed={modus === 'vorhanden'}
				onclick={vorhandenWaehlen} data-testid="schluessel-vorhanden">Vorhandene Kopie weiter nutzen</button>
		</div>
		{#if ladeSchluessel}<p class="hint">Schlüssel wird erzeugt …</p>{/if}
		{#if modus === 'neu' && cryptPasswort}
			<div class="schluessel">
				<p class="hint warn">Jetzt an einem sicheren Ort aufbewahren, getrennt vom Server. Die Werte werden nicht noch einmal angezeigt.</p>
				<p>Passwort: <code data-testid="schluessel-passwort">{cryptPasswort}</code></p>
				<p>Salt: <code data-testid="schluessel-salt">{cryptSalt}</code></p>
				<label class="feld"><span>Zur Bestätigung: die letzten vier Zeichen des Passworts</span>
					<input type="text" maxlength="4" autocomplete="off" spellcheck="false" bind:value={bestaetigungEingabe}
						data-testid="schluessel-bestaetigung" /></label>
			</div>
		{:else if modus === 'vorhanden'}
			<div class="schluessel">
				<p class="hint">Das crypt-Passwort und der Salt der bestehenden Kopie. Stimmen sie nicht, bleibt die alte Kopie unlesbar.</p>
				<label class="feld"><span>crypt-Passwort</span>
					<input type="password" autocomplete="off" spellcheck="false" bind:value={cryptPasswort} data-testid="schluessel-eingabe-passwort" /></label>
				<label class="feld"><span>crypt-Salt</span>
					<input type="password" autocomplete="off" spellcheck="false" bind:value={cryptSalt} data-testid="schluessel-eingabe-salt" /></label>
			</div>
		{/if}
		<div class="knoepfe">
			<button type="button" class="btn-small" onclick={zurueck} data-testid="assistent-zurueck">Zurück</button>
			<button type="button" class="btn-small" disabled={!schluesselGueltig} onclick={() => { fehler = ''; neuAngemeldet = false; schritt = 'anmelden'; }} data-testid="assistent-weiter">Weiter</button>
			<button type="button" class="btn-small" onclick={schliesse} data-testid="assistent-abbrechen">Abbrechen</button>
		</div>

	{:else if schritt === 'anmelden'}
		<p class="hint">Ein neues Ziel bringt Daten aus dem Haus. Zur Sicherheit bitte erneut anmelden.</p>
		<ErneutAnmelden
			onBestaetigt={(t) => { token = t; anlegen(t); }}
			onAbbrechen={() => { token = ''; fehler = ''; schritt = 'schluessel'; }} />

	{:else if schritt === 'probe'}
		<p class="hint" role="status" data-testid="probe-laeuft">Der Zugang wird geprüft: Probe-Upload und -Download am Ziel … (bis zu zwei Minuten)</p>

	{:else if schritt === 'unklar'}
		<p class="fehler" role="alert" data-testid="unklar">Ob das Ziel angelegt wurde, ist unklar — bitte die Liste prüfen, bevor du es erneut versuchst.</p>
		<div class="knoepfe">
			<button type="button" class="btn-small" onclick={schliesse} data-testid="assistent-schliessen">Schließen</button>
		</div>

	{:else if schritt === 'wartend' && ergebnis}
		<div data-testid="wartend">
			<p><strong>Das Ziel ist eingerichtet.</strong></p>
			<p>Es wird wirksam ab {zeit(ergebnis.aktivAb)}. Bis dahin lädt es nichts hoch; alle Superadmins bekommen eine Mail und können es in dieser Zeit abbrechen.</p>
			{#if ergebnis.hostkey}
				<p class="hint">Host-Key des Servers — mit dem eigenen Wert vergleichen:</p>
				<p><code data-testid="wartend-hostkey">{ergebnis.hostkey}</code></p>
			{/if}
		</div>
		<div class="knoepfe">
			<button type="button" class="btn-small" onclick={schliesse} data-testid="assistent-fertig">Fertig</button>
		</div>
	{/if}
</div>

<style>
	.assistent { border: 1px solid var(--border); border-radius: 6px; padding: .75rem; margin: .5rem 0; background: var(--surface-2); font-size: var(--text-sm); color: var(--text-1); display: flex; flex-direction: column; gap: .5rem; }
	.schritte { display: flex; flex-wrap: wrap; gap: .25rem .75rem; list-style: none; margin: 0; padding: 0; font-size: var(--text-xs); color: var(--text-muted); }
	.schritte .aktiv { color: var(--text-1); font-weight: 600; }
	.schritte .getan { color: var(--text-2); }
	.arten { display: flex; flex-direction: column; gap: .4rem; }
	.art { text-align: left; display: flex; flex-direction: column; gap: .15rem; padding: .5rem; border: 1px solid var(--border); border-radius: 4px; background: var(--surface-1); color: var(--text-1); cursor: pointer; }
	.art span { color: var(--text-muted); font-size: var(--text-xs); }
	.art:disabled { opacity: .6; cursor: default; }
	.art .grund { color: var(--color-primary); }
	.gruppe h4 { margin: .4rem 0 .25rem; font-size: var(--text-xs); color: var(--text-2); font-weight: 600; }
	.art.gewaehlt, .btn-small.gewaehlt { border-color: var(--color-primary); }
	.felder, .schluessel { display: flex; flex-direction: column; gap: .4rem; }
	.feld { display: flex; flex-direction: column; gap: .2rem; font-size: var(--text-xs); color: var(--text-muted); }
	.feld input, .feld select { padding: .3rem .5rem; border: 1px solid var(--border); border-radius: 3px; background: var(--surface-1); color: var(--text-1); font-size: var(--text-sm); font-family: inherit; }
	.knoepfe { display: flex; flex-wrap: wrap; gap: .5rem; margin-top: .25rem; }
	.btn-small { padding: .2rem .5rem; font-size: var(--text-xs); border-radius: 3px; border: 1px solid var(--border); background: var(--surface-1); color: var(--text-2); cursor: pointer; }
	.btn-small:disabled { opacity: .5; cursor: default; }
	.hint { color: var(--text-muted); margin: .15rem 0; }
	.warn { color: var(--color-primary); }
	.fehler { color: var(--color-primary); margin: .15rem 0; }
	p { margin: .15rem 0; }
	code { background: var(--surface-1); padding: .1rem .3rem; border-radius: 3px; font-size: var(--text-xs); font-family: monospace; color: var(--text-1); word-break: break-all; user-select: all; }
</style>
