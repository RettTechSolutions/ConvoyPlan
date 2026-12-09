<!--
	Assistent „Sicherung einbinden“ (Admin → System → Sicherung, solange sie nicht eingebunden ist).
	Das Backend legt nur einen Auftrag ab; ausgeführt wird er vom Updater auf dem Host
	(backend/app/api/routes/sicherung_verwaltung.py, POST /einbinden). Schritt 1 erklärt und
	fragt das Ziel, Schritt 2 bestätigt, danach fragt die Karte nach, bis die Sicherung
	eingebunden ist oder der Auftrag scheitert.
-->
<script lang="ts">
	import { onDestroy } from 'svelte';
	import { sicherungApi, type SicherungStand } from '$lib/api';
	import { auftragAbwarten, fehlerText } from './sicherung';

	let { stand, neuLaden, schliessen }: {
		stand: SicherungStand;
		neuLaden: () => Promise<void>;
		schliessen: () => void;
	} = $props();

	const NACHFRAGEN_MS = 3_000;
	const HOECHSTENS_MS = 120_000;

	const info = $derived(stand.einbinden ?? null);
	let schritt = $state<1 | 2 | 3>(1);
	let eingabe = $state<string | null>(null);
	let fehler = $state('');
	let zeitueberschreitung = $state(false);
	let abgebrochen = false;

	const ziel = $derived((eingabe ?? info?.ziel ?? '').trim());
	// Nur ein geänderter Wert geht mit; sonst nimmt der Updater das ermittelte Ziel.
	const geaendert = $derived(ziel !== '' && ziel !== (info?.ziel ?? ''));

	onDestroy(() => { abgebrochen = true; });

	function nochNichtEingebunden(): boolean {
		return stand.zustand === 'nicht_eingebunden';
	}

	async function einbinden() {
		fehler = '';
		zeitueberschreitung = false;
		schritt = 3;
		let auftrag: string;
		try {
			auftrag = (await sicherungApi.einbinden(geaendert ? ziel : undefined)).auftrag;
		} catch (e: unknown) {
			fehler = fehlerText(e, 'Das Einbinden konnte nicht gestartet werden.');
			schritt = 2;
			try { await neuLaden(); } catch { /* Stand bleibt, die Meldung steht */ }
			return;
		}
		const ergebnis = await auftragAbwarten(auftrag, {
			intervallMs: NACHFRAGEN_MS,
			hoechstensMs: HOECHSTENS_MS,
			// Jede Runde den Stand neu holen; entschieden wird mit dem der Runde davor.
			fertig: () => {
				if (abgebrochen) return true;
				neuLaden().catch(() => {});
				return !nochNichtEingebunden();
			},
		});
		if (abgebrochen) return;
		if (ergebnis === 'zeitueberschreitung') {
			zeitueberschreitung = true;
		} else if (ergebnis.status === 'verfallen') {
			fehler = 'Der Updater hat den Auftrag nicht aufgenommen. Läuft er?';
		} else if (ergebnis.ok === false) {
			fehler = ergebnis.meldung || 'Das Einbinden ist fehlgeschlagen.';
		}
		try { await neuLaden(); } catch { /* der Stand der Karte bleibt */ }
		if (fehler || zeitueberschreitung) schritt = 3;
	}
</script>

<div class="assistent" data-testid="einbinden-assistent">
	{#if schritt === 1}
		<p><strong>Schritt 1 von 2: Was passiert</strong></p>
		<ul class="hint">
			<li>Das Installationsverzeichnis wird dem Updater nur lesend eingebunden, das Ziel der Sicherungen beschreibbar.</li>
			<li>Die Skripte <code>backup.sh</code> und <code>offsite.sh</code> werden auf den Stand des Updaters gebracht.</li>
			<li>Der Updater startet dabei neu; das Portal meldet sich kurz nicht.</li>
			<li>Der Zeitplan der Sicherung geht an den Updater (bisher der systemd-Timer des Hosts).</li>
		</ul>
		{#if info?.skripte_veraltet}<p class="hint warn">Die Skripte auf dem Host sind veraltet und werden ersetzt.</p>{/if}
		<label class="feld">
			<span>Ziel der Sicherungen</span>
			<input
				type="text" value={eingabe ?? info?.ziel ?? ''}
				oninput={(e) => (eingabe = e.currentTarget.value)}
				placeholder="/pfad/zum/ziel" autocomplete="off" spellcheck="false"
				data-testid="einbinden-ziel"
			/>
		</label>
		{#if info?.ziel_quelle}
			<p class="hint" data-testid="einbinden-quelle">Vorbelegt aus: {info.ziel_quelle}. Du kannst es ändern.</p>
		{/if}
		<div class="knoepfe">
			<button class="btn-small" onclick={() => (schritt = 2)} disabled={!ziel}>Weiter</button>
			<button class="btn-small" onclick={schliessen}>Abbrechen</button>
		</div>
	{:else if schritt === 2}
		<p><strong>Schritt 2 von 2: Bestätigen</strong></p>
		<p class="hint">
			Die Sicherung wird mit dem Ziel <code>{ziel}</code> eingebunden. Der Updater startet dafür einmal neu.
		</p>
		{#if fehler}<p class="fehler" role="alert">{fehler}</p>{/if}
		<div class="knoepfe">
			<button class="btn-small" onclick={einbinden} data-testid="einbinden-los">Jetzt einbinden</button>
			<button class="btn-small" onclick={() => (schritt = 1)}>Zurück</button>
		</div>
	{:else}
		{#if fehler}
			<p class="fehler" role="alert">{fehler}</p>
			<div class="knoepfe">
				<button class="btn-small" onclick={() => { fehler = ''; schritt = 2; }}>Zurück</button>
				<button class="btn-small" onclick={schliessen}>Schließen</button>
			</div>
		{:else if zeitueberschreitung}
			<p class="hint warn" role="status" data-testid="einbinden-zeit">
				Das Einbinden dauert länger als erwartet. Es kann noch laufen — lade den Stand später neu.
				Bleibt die Karte bei „nicht eingebunden“, führe den Installer auf dem Host aus.
			</p>
			<div class="knoepfe"><button class="btn-small" onclick={schliessen}>Schließen</button></div>
		{:else}
			<p class="hint" role="status" data-testid="einbinden-laeuft">Wird eingebunden … der Updater startet dabei neu.</p>
		{/if}
	{/if}
</div>

<style>
	.assistent { border: 1px solid var(--border); border-radius: 6px; padding: .75rem; margin: .5rem 0; background: var(--surface-2); font-size: var(--text-sm); color: var(--text-1); }
	.feld { display: flex; flex-direction: column; gap: .25rem; margin: .5rem 0; }
	.feld input { padding: .3rem .5rem; border: 1px solid var(--border); border-radius: 3px; background: var(--surface-1); color: var(--text-1); font-family: monospace; }
	.knoepfe { display: flex; gap: .5rem; margin-top: .5rem; }
	.btn-small { padding: .2rem .5rem; font-size: var(--text-xs); border-radius: 3px; border: 1px solid var(--border); background: var(--surface-1); color: var(--text-2); cursor: pointer; }
	.btn-small:disabled { opacity: .5; cursor: default; }
	code { background: var(--surface-1); padding: .1rem .3rem; border-radius: 3px; font-size: var(--text-xs); font-family: monospace; color: var(--text-1); }
	.hint { color: var(--text-muted); }
	ul.hint { padding-left: 1.2rem; margin: .25rem 0; }
	.warn, .fehler { color: var(--color-primary); }
</style>
