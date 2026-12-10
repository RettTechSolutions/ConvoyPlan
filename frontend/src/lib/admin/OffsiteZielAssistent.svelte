<!--
	Assistent „Ziel hinzufügen“ für die Kopie außer Haus (Admin → System → Sicherung):
	Art → Daten → Schlüssel sichern → erneut anmelden → Probe → wartend.
	Geprüft wird hier nur grob; die Wahrheit ist die 422 des Backends (`fehlerText`).
	Alles Geheime (Zugangsfelder, crypt-Werte, Bestätigung) lebt nur im Zustand dieser
	Komponente: nie in Storage, Adresse oder Konsole, und es wird geleert, sobald die
	Anfrage angenommen ist, beim Scheitern der Probe und beim Schließen.
	OneDrive ersetzt das Eingeben der Zugangsdaten durch die Anmeldung per Gerätecode (`OnedriveAnmeldung`);
	das Zugangspaket gehört zum Geheimen und geht nur als `onedrive: {paket}` an `zielAnlegen`.
-->
<script lang="ts">
	import { onDestroy } from 'svelte';
	import { sicherungApi, type ZielAnlegenBody } from '$lib/api';
	import ErneutAnmelden from './ErneutAnmelden.svelte';
	import OnedriveAnmeldung from './OnedriveAnmeldung.svelte';
	import {
		auftragAbwarten, fehlerGrund, fehlerText, letzteVierPassen, SCHUTZ_TEXT, ZIEL_ARTEN,
		type AssistentArt,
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

	let schritt = $state<Schritt>('art');
	let art = $state<AssistentArt | null>(null);
	let name = $state('');
	let tage = $state('30');
	let loeschen = $state<'anbieter' | 'server'>('server');
	let werte = $state<Record<string, string>>({});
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

	const def = $derived(art ? ZIEL_ARTEN[art] : null);
	const schrittNr = $derived(SCHRITTE.findIndex((s) => s.id === schritt));

	function artWaehlen(a: AssistentArt) {
		if (art === a) return;
		art = a;
		werte = Object.fromEntries(ZIEL_ARTEN[a].felder.map((f) => [f.schluessel, f.vorgabe ?? '']));
		loeschen = 'server';
		onedriveVergessen();
	}

	function onedriveVergessen() {
		onedrivePaket = '';
		onedriveKonto = null;
	}

	/** Zugangsfelder mit `geheim`, crypt-Werte und Bestätigung; Name, Art und Ziel-Angaben bleiben für einen neuen Versuch. */
	function geheimesLeeren() {
		if (art) {
			for (const f of ZIEL_ARTEN[art].felder) if (f.geheim) werte[f.schluessel] = '';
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
		if (!art || !def) return false;
		if (!name.trim() || name.length > 60 || !zahlGueltig(tage, 1, 3650)) return false;
		for (const f of def.felder) {
			const w = (werte[f.schluessel] ?? '').trim();
			if (!f.optional && !w) return false;
			if (f.schluessel === 'port' && !zahlGueltig(w, 1, 65535)) return false;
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
		const a = art!;
		const zugang: Record<string, unknown> = {};
		for (const f of ZIEL_ARTEN[a].felder) {
			const roh = werte[f.schluessel] ?? '';
			const w = f.typ === 'passwort' || f.typ === 'pem' ? roh : roh.trim();
			if (f.optional && !w.trim()) continue;
			zugang[f.schluessel] = f.typ === 'zahl' ? Number(w) : w;
		}
		return {
			name: name.trim(),
			art: a,
			loeschen: a === 's3' ? loeschen : 'server',
			aufbewahrung_tage: Number(tage),
			crypt_passwort: cryptPasswort.trim(),
			crypt_salt: cryptSalt.trim(),
			[a]: a === 'onedrive' ? { paket: onedrivePaket } : zugang,
		} as ZielAnlegenBody;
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
		<div class="arten">
			{#each Object.entries(ZIEL_ARTEN).filter(([id]) => id !== 'onedrive' || onedriveVerfuegbar) as [id, a] (id)}
				<button type="button" class="art" class:gewaehlt={art === id} aria-pressed={art === id}
					onclick={() => artWaehlen(id as AssistentArt)} data-testid={`art-${id}`}>
					<strong>{a.label}</strong>
					<span>{a.hilfe}</span>
				</button>
			{/each}
		</div>
		<div class="knoepfe">
			<button type="button" class="btn-small" disabled={!art} onclick={() => (schritt = 'daten')} data-testid="assistent-weiter">Weiter</button>
			<button type="button" class="btn-small" onclick={schliesse} data-testid="assistent-abbrechen">Abbrechen</button>
		</div>

	{:else if schritt === 'daten' && def}
		<div class="felder">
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
			{#each def.felder as f (f.schluessel)}
				<label class="feld"><span>{f.label}{f.optional ? ' (optional)' : ''}</span>
					{#if f.typ === 'auswahl'}
						<select bind:value={werte[f.schluessel]} data-testid={`feld-${f.schluessel}`}>
							{#each f.optionen ?? [] as o (o.wert)}<option value={o.wert}>{o.label}</option>{/each}
						</select>
					{:else if f.typ === 'pem'}
						<textarea rows="4" spellcheck="false" autocomplete="off" bind:value={werte[f.schluessel]}
							data-testid={`feld-${f.schluessel}`}></textarea>
					{:else}
						<input type={f.typ === 'passwort' ? 'password' : 'text'} inputmode={f.typ === 'zahl' ? 'numeric' : undefined}
							autocomplete="off" spellcheck="false" bind:value={werte[f.schluessel]} data-testid={`feld-${f.schluessel}`} />
					{/if}
				</label>
			{/each}
			<label class="feld"><span>Aufbewahrung (Tage)</span>
				<input type="text" inputmode="numeric" bind:value={tage} data-testid="feld-aufbewahrung" /></label>
			{#if art === 's3'}
				<label class="feld"><span>Löschen</span>
					<select bind:value={loeschen} data-testid="feld-loeschen">
						<option value="server">durch den Server</option>
						<option value="anbieter">durch den Anbieter</option>
					</select></label>
			{:else}
				<p class="hint" data-testid="loeschen-fest">Löschen: durch den Server (bei {def.label} nicht anders möglich).</p>
			{/if}
			<p class="hint" data-testid="schutz">Schutz: {SCHUTZ_TEXT[art === 's3' ? loeschen : 'server']}</p>
		</div>
		<div class="knoepfe">
			<button type="button" class="btn-small" onclick={zurueck} data-testid="assistent-zurueck">Zurück</button>
			<button type="button" class="btn-small" disabled={!datenGueltig} onclick={() => { fehler = ''; schritt = 'schluessel'; }} data-testid="assistent-weiter">Weiter</button>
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
	.art.gewaehlt, .btn-small.gewaehlt { border-color: var(--color-primary); }
	.felder, .schluessel { display: flex; flex-direction: column; gap: .4rem; }
	.feld { display: flex; flex-direction: column; gap: .2rem; font-size: var(--text-xs); color: var(--text-muted); }
	.feld input, .feld select, .feld textarea { padding: .3rem .5rem; border: 1px solid var(--border); border-radius: 3px; background: var(--surface-1); color: var(--text-1); font-size: var(--text-sm); font-family: inherit; }
	.knoepfe { display: flex; flex-wrap: wrap; gap: .5rem; margin-top: .25rem; }
	.btn-small { padding: .2rem .5rem; font-size: var(--text-xs); border-radius: 3px; border: 1px solid var(--border); background: var(--surface-1); color: var(--text-2); cursor: pointer; }
	.btn-small:disabled { opacity: .5; cursor: default; }
	.hint { color: var(--text-muted); margin: .15rem 0; }
	.warn { color: var(--color-primary); }
	.fehler { color: var(--color-primary); margin: .15rem 0; }
	p { margin: .15rem 0; }
	code { background: var(--surface-1); padding: .1rem .3rem; border-radius: 3px; font-size: var(--text-xs); font-family: monospace; color: var(--text-1); word-break: break-all; user-select: all; }
</style>
