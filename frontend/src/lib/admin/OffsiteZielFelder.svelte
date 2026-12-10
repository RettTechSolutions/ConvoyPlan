<!--
	Die Felder eines Zugangs aus dem Register der Ziele (`Vorlage`): im Assistenten „Ziel
	hinzufügen“ und beim Zugang ändern. Es erscheinen nur die Felder der Vorlage, dazu bei
	`rclone_typ` der Ordner (`basis`). Beim Ändern heißt leer „bleibt, wie es ist“; Auswahl und
	Schalter bekommen dafür „unverändert“.
	Ein Feld vom Typ `token` zeigt den Befehl für `rclone authorize` zum Kopieren und nimmt dessen
	Ausgabe; `tokenFehler` steht am Feld (abgelaufenes Token). Eine halb ausgefüllte eigene OAuth-App
	(`paarFehler`) markiert beide Felder, die Meldung steht am leeren; sperren muss der Aufrufer.
	Die Werte gehören dem Aufrufer, der sie auch leert — diese Komponente merkt sich nichts.
-->
<script lang="ts">
	import { auswahlName, paarFehler, RCLONE_DOWNLOAD, tokenBefehl, type Vorlage, type VorlageFeld } from './sicherung';

	let { vorlage, werte = $bindable(), aendern = false, tokenFehler = '' }: {
		vorlage: Vorlage;
		werte: Record<string, string>;
		aendern?: boolean;
		tokenFehler?: string;
	} = $props();

	const felder = $derived<VorlageFeld[]>(vorlage.basis ? [...vorlage.felder, vorlage.basis] : vorlage.felder);
	const befehl = $derived(tokenBefehl(vorlage, werte));
	/** Eigene OAuth-App halb ausgefüllt: beide Felder ungültig, Meldung am leeren; sperren muss der Aufrufer. */
	const paar = $derived(paarFehler(vorlage, werte));
	let kopiert = $state(false);

	async function kopieren() {
		if (!befehl) return;
		try {
			await navigator.clipboard.writeText(befehl);
			kopiert = true;
			setTimeout(() => (kopiert = false), 2_000);
		} catch {
			/* ohne Zwischenablage bleibt der Befehl zum Markieren stehen */
		}
	}

	const zusatz = (f: VorlageFeld) => (aendern || f.pflicht ? '' : ' (optional)');
</script>

{#each felder as f (f.schluessel)}
	{#if f.typ === 'token'}
		<div class="feld" data-testid="token-block">
			<span>{f.label}{zusatz(f)}</span>
			{#if befehl}
				<p class="hint">
					Auf einem Rechner mit Browser und <a href={RCLONE_DOWNLOAD} target="_blank" rel="noopener noreferrer">rclone</a>
					ausführen, im Browser anmelden und die ganze Ausgabe hier einfügen:
				</p>
				<div class="befehl">
					<code data-testid="token-befehl">{befehl}</code>
					<button type="button" class="btn-small" onclick={kopieren} data-testid="token-kopieren">{kopiert ? 'Kopiert' : 'Kopieren'}</button>
				</div>
			{/if}
			<textarea rows="4" spellcheck="false" autocomplete="off" bind:value={werte[f.schluessel]}
				aria-label={f.label} aria-invalid={tokenFehler ? 'true' : undefined} data-testid={`feld-${f.schluessel}`}></textarea>
			{#if tokenFehler}<p class="fehler" role="alert" data-testid="token-fehler">{tokenFehler}</p>{/if}
		</div>
	{:else if f.typ === 'schalter' && !aendern}
		<label class="schalter">
			<input type="checkbox" checked={werte[f.schluessel] === 'true'}
				onchange={(e) => (werte[f.schluessel] = e.currentTarget.checked ? 'true' : 'false')}
				data-testid={`feld-${f.schluessel}`} />
			<span>{f.label}</span>
		</label>
		{#if f.hilfe}<p class="hint">{f.hilfe}</p>{/if}
	{:else}
		<label class="feld"><span>{f.label}{zusatz(f)}</span>
			{#if f.typ === 'schalter'}
				<select bind:value={werte[f.schluessel]} data-testid={`feld-${f.schluessel}`}>
					<option value="">unverändert</option>
					<option value="true">an</option>
					<option value="false">aus</option>
				</select>
			{:else if f.typ === 'auswahl'}
				<select bind:value={werte[f.schluessel]} data-testid={`feld-${f.schluessel}`}>
					{#if aendern}<option value="">unverändert</option>{/if}
					{#each f.optionen as o (o)}<option value={o}>{auswahlName(o)}</option>{/each}
				</select>
			{:else if f.typ === 'pem' || f.typ === 'textfeld'}
				<textarea rows="4" spellcheck="false" autocomplete="off" bind:value={werte[f.schluessel]}
					data-testid={`feld-${f.schluessel}`}></textarea>
			{:else}
				<input type={f.typ === 'passwort' ? 'password' : 'text'} inputmode={f.typ === 'zahl' ? 'numeric' : undefined}
					autocomplete="off" spellcheck="false" bind:value={werte[f.schluessel]} data-testid={`feld-${f.schluessel}`}
					aria-invalid={f.schluessel in paar ? 'true' : undefined} />
			{/if}
			{#if f.hilfe}<small class="hint">{f.hilfe}</small>{/if}
			{#if paar[f.schluessel]}<small class="fehler" role="alert" data-testid={`paar-fehler-${f.schluessel}`}>{paar[f.schluessel]}</small>{/if}
		</label>
	{/if}
{/each}

<style>
	.feld { display: flex; flex-direction: column; gap: .2rem; font-size: var(--text-xs); color: var(--text-muted); }
	.feld input, .feld select, .feld textarea { padding: .3rem .5rem; border: 1px solid var(--border); border-radius: 3px; background: var(--surface-1); color: var(--text-1); font-size: var(--text-sm); font-family: inherit; }
	.schalter { display: flex; align-items: center; gap: .4rem; font-size: var(--text-xs); color: var(--text-1); }
	.befehl { display: flex; flex-wrap: wrap; align-items: center; gap: .4rem; }
	code { background: var(--surface-1); padding: .1rem .3rem; border-radius: 3px; font-size: var(--text-xs); font-family: monospace; color: var(--text-1); word-break: break-all; user-select: all; }
	.btn-small { padding: .2rem .5rem; font-size: var(--text-xs); border-radius: 3px; border: 1px solid var(--border); background: var(--surface-1); color: var(--text-2); cursor: pointer; }
	.hint { color: var(--text-muted); margin: .1rem 0; font-size: var(--text-xs); }
	.hint a { color: inherit; text-decoration: underline; }
	.fehler { color: var(--color-primary); margin: .1rem 0; }
</style>
