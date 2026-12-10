<!--
	Uhrzeit, Aufbewahrung und Verzeichnis der Sicherung (Admin → System → Sicherung).
	Zeitplan und Verzeichnis gehen als Auftrag an den Updater (PUT …/zeitplan, …/verzeichnis);
	das Verzeichnis verlangt vorher eine erneute Anmeldung (ErneutAnmelden). Liegt der Zeitplan
	noch beim systemd-Timer, ist das Verzeichnis gesperrt (der Timer nähme weiter das alte, das
	Backend antwortet 409 zeitplan_beim_timer): erst den Zeitplan übernehmen.
-->
<script lang="ts">
	import { onDestroy } from 'svelte';
	import { sicherungApi, type SicherungStand } from '$lib/api';
	import ErneutAnmelden from './ErneutAnmelden.svelte';
	import { auftragAbwarten, fehlerText, wegfallendeSicherungen } from './sicherung';

	let { stand, neuLaden }: { stand: SicherungStand; neuLaden: () => Promise<void> } = $props();

	const NACHFRAGEN_MS = 3_000;
	const HOECHSTENS_MS = 120_000;

	const plan = $derived(stand.zeitplan ?? null);
	const imUpdater = $derived(plan?.art === 'updater');
	/** Beim Timer, aber übernehmbar: dasselbe Formular, der Knopf übernimmt. */
	const uebernehmbar = $derived(!imUpdater && plan?.uebernehmbar === true);

	let uhrzeit = $state<string | null>(null);
	let tage = $state<string | null>(null);
	const uhrzeitWert = $derived(uhrzeit ?? plan?.uhrzeit ?? '');
	const tageWert = $derived(tage ?? String(plan?.aufbewahrung_tage ?? stand.aufbewahrung_tage ?? ''));
	const tageZahl = $derived(Number(tageWert));
	const tageGueltig = $derived(Number.isInteger(tageZahl) && tageZahl >= 1 && tageZahl <= 365);
	const zeitplanGeaendert = $derived(
		uhrzeitWert !== (plan?.uhrzeit ?? '') || tageWert !== String(plan?.aufbewahrung_tage ?? stand.aufbewahrung_tage ?? ''),
	);
	const aktuelleTage = $derived(plan?.aufbewahrung_tage ?? stand.aufbewahrung_tage ?? null);
	const wegfall = $derived(
		tageGueltig && (aktuelleTage == null || tageZahl < aktuelleTage)
			? wegfallendeSicherungen(stand.sicherungen, tageZahl, new Date())
			: null,
	);
	let zeitplanFehler = $state('');
	let zeitplanLaeuft = $state(false);
	let zeitplanOk = $state(false);

	let ziel = $state<string | null>(null);
	let mitnehmen = $state(true);
	const zielWert = $derived((ziel ?? stand.ziel ?? '').trim());
	const zielGeaendert = $derived(zielWert !== '' && zielWert !== (stand.ziel ?? ''));
	let anmeldung = $state(false);
	let verzeichnisFehler = $state('');
	let verzeichnisLaeuft = $state(false);
	let verzeichnisOk = $state(false);
	let abgebrochen = false;
	onDestroy(() => { abgebrochen = true; });

	/** Fehler aus dem Ergebnis eines Auftrags; `''`, wenn er ohne Fehler endete. */
	function ergebnisFehler(e: Awaited<ReturnType<typeof auftragAbwarten>>, vorgabe: string): string {
		if (e === 'zeitueberschreitung') return 'Das dauert länger als erwartet. Lade den Stand später neu.';
		if (e.status === 'verfallen') return 'Der Updater hat den Auftrag nicht rechtzeitig aufgenommen und verworfen. Läuft er?';
		if (e.ok === false) return e.meldung || vorgabe;
		return '';
	}

	async function zeitplanSpeichern() {
		zeitplanFehler = '';
		zeitplanOk = false;
		zeitplanLaeuft = true;
		try {
			const { auftrag } = await sicherungApi.zeitplan({ uhrzeit: uhrzeitWert, aufbewahrung_tage: tageZahl });
			const e = await auftragAbwarten(auftrag, { intervallMs: NACHFRAGEN_MS, hoechstensMs: HOECHSTENS_MS });
			if (abgebrochen) return;
			zeitplanFehler = ergebnisFehler(e, 'Der Zeitplan konnte nicht gesetzt werden.');
			if (!zeitplanFehler) { zeitplanOk = true; uhrzeit = null; tage = null; }
			try { await neuLaden(); } catch { /* Stand bleibt */ }
		} catch (err: unknown) {
			zeitplanFehler = fehlerText(err, 'Der Zeitplan konnte nicht gesetzt werden.');
		} finally {
			zeitplanLaeuft = false;
		}
	}

	async function verzeichnisSetzen(token: string) {
		anmeldung = false;
		verzeichnisFehler = '';
		verzeichnisOk = false;
		verzeichnisLaeuft = true;
		const neu = zielWert;
		try {
			const { auftrag } = await sicherungApi.verzeichnis({ ziel: neu, mitnehmen }, token);
			const e = await auftragAbwarten(auftrag, {
				intervallMs: NACHFRAGEN_MS,
				hoechstensMs: HOECHSTENS_MS,
				fertig: () => {
					if (abgebrochen) return true;
					neuLaden().catch(() => {});
					return (stand.ziel ?? '').replace(/\/+$/, '') === neu.replace(/\/+$/, '');
				},
			});
			if (abgebrochen) return;
			verzeichnisFehler = ergebnisFehler(e, 'Das Verzeichnis konnte nicht geändert werden.');
			if (!verzeichnisFehler) { verzeichnisOk = true; ziel = null; }
			try { await neuLaden(); } catch { /* Stand bleibt */ }
		} catch (err: unknown) {
			verzeichnisFehler = fehlerText(err, 'Das Verzeichnis konnte nicht geändert werden.');
		} finally {
			verzeichnisLaeuft = false;
		}
	}
</script>

<div class="verwaltung" data-testid="sicherung-verwaltung">
	<div class="block" data-testid="sicherung-zeitplan">
		<strong>Zeitplan</strong>
		{#if imUpdater || uebernehmbar}
			{#if uebernehmbar}
				<p class="hint" data-testid="zeitplan-uebernehmen-hinweis">
					Der Zeitplan liegt noch im systemd-Timer des Hosts. Mit „Zeitplan übernehmen“ führt ihn der Updater;
					danach lassen sich Uhrzeit, Aufbewahrung und Verzeichnis hier ändern.
				</p>
			{/if}
			<div class="zeile">
				<label class="feld">
					<span>Uhrzeit{plan?.tz ? ` (${plan.tz})` : ''}</span>
					<input type="time" value={uhrzeitWert} oninput={(e) => (uhrzeit = e.currentTarget.value)} data-testid="zeitplan-uhrzeit" />
				</label>
				<label class="feld">
					<span>Aufbewahrung (Tage)</span>
					<input type="number" min="1" max="365" step="1" value={tageWert}
						oninput={(e) => (tage = e.currentTarget.value)} data-testid="zeitplan-tage" />
				</label>
				<button class="btn-small" onclick={zeitplanSpeichern}
					disabled={zeitplanLaeuft || !uhrzeitWert || !tageGueltig || (!zeitplanGeaendert && !uebernehmbar)}>
					{zeitplanLaeuft ? 'Wird gesetzt …' : uebernehmbar ? 'Zeitplan übernehmen' : 'Zeitplan speichern'}
				</button>
			</div>
			{#if wegfall != null && wegfall > 0}
				<p class="hint warn" data-testid="zeitplan-vorschau">
					{wegfall === 1 ? 'Beim nächsten Lauf fällt etwa 1 Sicherung weg.' : `Beim nächsten Lauf fallen etwa ${wegfall} Sicherungen weg.`}
				</p>
			{/if}
			{#if zeitplanFehler}<p class="fehler" role="alert">{zeitplanFehler}</p>{/if}
			{#if zeitplanOk}<p class="hint" role="status">Zeitplan gesetzt.</p>{/if}
		{:else}
			<p class="hint" data-testid="zeitplan-host">
				Der Zeitplan liegt im systemd-Timer des Hosts und lässt sich hier nicht ändern.
				{#if plan?.uhrzeit}Aktuell: {plan.uhrzeit}{plan.tz ? ` (${plan.tz})` : ''}.{/if}
				{#if plan?.uebernehmbar === false}
					Das <code>backup.sh</code> auf dem Host ist zu alt, um ihn ans Portal abzugeben — den Installer erneut ausführen.
				{/if}
			</p>
		{/if}
	</div>

	<div class="block" data-testid="sicherung-verzeichnis">
		<strong>Verzeichnis</strong>
		<label class="feld">
			<span>Ziel der Sicherungen</span>
			<input type="text" value={ziel ?? stand.ziel ?? ''} oninput={(e) => (ziel = e.currentTarget.value)} disabled={!imUpdater}
				placeholder="/pfad/zum/ziel" autocomplete="off" spellcheck="false" data-testid="verzeichnis-ziel" />
		</label>
		<label class="haken">
			<input type="checkbox" bind:checked={mitnehmen} disabled={!imUpdater} data-testid="verzeichnis-mitnehmen" />
			<span>vorhandene Sicherungen mitnehmen</span>
		</label>
		{#if anmeldung}
			<ErneutAnmelden onBestaetigt={(token) => verzeichnisSetzen(token)} onAbbrechen={() => (anmeldung = false)} />
		{:else}
			{#if !imUpdater}
				<p class="hint" data-testid="verzeichnis-gesperrt">
					{uebernehmbar
						? 'Das Verzeichnis lässt sich erst ändern, wenn der Updater den Zeitplan führt — oben zuerst den Zeitplan übernehmen (Uhrzeit setzen).'
						: 'Das Verzeichnis lässt sich erst ändern, wenn der Updater den Zeitplan führt. Solange der systemd-Timer ihn hat, sicherte er weiter ins alte Verzeichnis.'}
				</p>
			{/if}
			<button class="btn-small" onclick={() => (anmeldung = true)} disabled={!imUpdater || !zielGeaendert || verzeichnisLaeuft}>
				{verzeichnisLaeuft ? 'Wird geändert … der Updater startet dabei neu.' : 'Verzeichnis ändern'}
			</button>
		{/if}
		{#if verzeichnisFehler}<p class="fehler" role="alert">{verzeichnisFehler}</p>{/if}
		{#if verzeichnisOk}<p class="hint" role="status">Verzeichnis geändert.</p>{/if}
	</div>
</div>

<style>
	.verwaltung { border-top: 1px solid var(--border); margin-top: .75rem; padding-top: .5rem; font-size: var(--text-sm); color: var(--text-1); }
	.block { margin: .5rem 0; }
	.zeile { display: flex; flex-wrap: wrap; gap: .75rem; align-items: flex-end; }
	.feld { display: flex; flex-direction: column; gap: .25rem; margin: .5rem 0; }
	.feld input { padding: .3rem .5rem; border: 1px solid var(--border); border-radius: 3px; background: var(--surface-1); color: var(--text-1); }
	.haken { display: flex; gap: .4rem; align-items: center; margin: .25rem 0 .5rem; }
	.btn-small { padding: .2rem .5rem; font-size: var(--text-xs); border-radius: 3px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-2); cursor: pointer; }
	.btn-small:disabled { opacity: .5; cursor: default; }
	.hint { color: var(--text-muted); }
	.warn, .fehler { color: var(--color-primary); }
</style>
