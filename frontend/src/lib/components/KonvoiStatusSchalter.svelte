<script lang="ts">
	// Schaltet einen Konvoi aktiv bzw. schließt ihn ab. Was „aktiv" bewirkt,
	// steht in `$lib/konvoi/status`.
	import { convoysApi, type Convoy } from '$lib/api';
	import { abmarschText, autoMoeglich } from '$lib/konvoi/abmarsch';
	import { istAktiv, statusLabel, type KonvoiStatus } from '$lib/konvoi/status';

	let {
		convoy,
		darf = true,
		onchange,
	}: {
		convoy: Convoy;
		/** Nur Planer und Admins dürfen den Status setzen (Backend: `require="write"`). */
		darf?: boolean;
		onchange?: (c: Convoy) => void;
	} = $props();

	let busy = $state(false);
	let fehler = $state('');

	const aktiv = $derived(istAktiv(convoy.status));

	async function setzen(status: KonvoiStatus) {
		// Wer einen aktiven Konvoi verlässt, lässt seine Tracker verstummen — das fragt nach.
		if (aktiv && status === 'completed' && !confirm(`„${convoy.name}" abschließen? Tracker in diesem Konvoi hören dann auf zu senden.`)) return;
		if (aktiv && status === 'planning' && !confirm(`„${convoy.name}" zurück in die Planung? Tracker in diesem Konvoi hören dann auf zu senden.`)) return;
		busy = true;
		fehler = '';
		try {
			onchange?.(await convoysApi.update(convoy.id, { status }));
		} catch (e) {
			fehler = e instanceof Error ? e.message : 'Status konnte nicht gesetzt werden';
		} finally {
			busy = false;
		}
	}

	async function autoSetzen(schalter: HTMLInputElement) {
		const an = schalter.checked;
		busy = true;
		fehler = '';
		try {
			onchange?.(await convoysApi.update(convoy.id, { auto_aktivieren: an }));
		} catch (e) {
			// Der Haken zeigt, was gilt — nicht den abgelehnten Wunsch.
			schalter.checked = !an;
			fehler = e instanceof Error ? e.message : 'Automatik konnte nicht geändert werden';
		} finally {
			busy = false;
		}
	}
</script>

<div class="konvoi-status" data-testid="konvoi-status">
	<div class="zeile">
		<span class="label">Konvoi</span>
		<span class="pill" class:aktiv class:fertig={convoy.status === 'completed'} data-status={convoy.status}>
			{statusLabel(convoy.status)}
		</span>
	</div>
	{#if convoy.zusammengefuehrt_at}
		<p class="hint">Die Fahrzeuge fahren wieder im ursprünglichen Konvoi.</p>
	{:else if darf}
		{#if aktiv}
			<button class="btn btn-stop" onclick={() => setzen('completed')} disabled={busy}>⏹ Konvoi abschließen</button>
		{:else}
			<button class="btn btn-go" onclick={() => setzen('active')} disabled={busy}>
				▶ {convoy.status === 'completed' ? 'Konvoi wieder aktivieren' : 'Konvoi aktivieren'}
			</button>
			<p class="hint">Fest eingebaute Tracker senden erst, wenn der Konvoi aktiv ist.
				{#if convoy.status === 'planning'}Auf einer öffentlichen Aktionsseite gilt er bis dahin als noch nicht losgefahren.{/if}</p>
			{#if convoy.status === 'planning'}
				{@const moeglich = autoMoeglich(convoy.start_time, Date.now())}
				<label class="auto">
					<input
						type="checkbox"
						checked={!!convoy.auto_aktivieren}
						disabled={busy || (!moeglich && !convoy.auto_aktivieren)}
						onchange={(e) => autoSetzen(e.currentTarget as HTMLInputElement)}
					/>
					<span>Zur Startzeit automatisch aktivieren
						{#if !convoy.start_time}(erst mit Startzeit möglich){:else if moeglich}({abmarschText(convoy.start_time)}){:else}(Startzeit ist vorbei){/if}</span>
				</label>
			{/if}
		{/if}
		{#if convoy.status !== 'planning'}
			<button class="btn-zurueck" onclick={() => setzen('planning')} disabled={busy}>↩ Zurück in Planung</button>
		{/if}
	{/if}
	{#if fehler}<p class="fehler" role="alert">{fehler}</p>{/if}
</div>

<style>
	.konvoi-status { display: flex; flex-direction: column; gap: .4rem; }
	.zeile { display: flex; align-items: center; justify-content: space-between; gap: .5rem; }
	.label { font-size: var(--text-xs); color: var(--text-muted); text-transform: uppercase; letter-spacing: .04em; }
	.pill { font-size: var(--text-xs); font-weight: 600; padding: .1rem .5rem; border-radius: 999px; background: var(--surface-2); border: 1px solid var(--border); color: var(--text-2); }
	.pill.aktiv { background: rgba(46, 204, 113, .18); border-color: #2ecc71; color: var(--text-1); }
	.pill.fertig { color: var(--text-muted); }
	.btn { width: 100%; padding: .5rem 1rem; border-radius: 6px; font-weight: 600; cursor: pointer; font-size: var(--text-sm); }
	.btn:disabled { opacity: .5; cursor: not-allowed; }
	.btn-go { background: var(--gruen-flaeche); color: white; border: none; }
	.btn-go:hover:not(:disabled) { background: var(--gruen-flaeche-hover); }
	.btn-stop { background: rgba(226, 61, 40, .3); border: 1px solid var(--color-primary); color: var(--text-1); }
	.btn-zurueck { align-self: flex-start; padding: .2rem 0; background: none; border: none; color: var(--text-muted); font-size: var(--text-xs); cursor: pointer; text-decoration: underline; }
	.btn-zurueck:hover:not(:disabled) { color: var(--text-1); }
	.btn-zurueck:disabled { opacity: .5; cursor: not-allowed; }
	.auto { display: flex; align-items: flex-start; gap: .4rem; font-size: var(--text-sm); color: var(--text-2); line-height: 1.4; }
	.auto input { margin-top: .2rem; flex: none; }
	.hint { font-size: var(--text-xs); color: var(--text-muted); margin: 0; line-height: 1.4; }
	.fehler { font-size: var(--text-xs); color: var(--hinweis-rot); margin: 0; }
</style>
