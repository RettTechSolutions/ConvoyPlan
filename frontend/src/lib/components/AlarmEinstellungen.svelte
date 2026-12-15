<!--
  „Alarme einschalten" und je Alarmart, wie laut er auf diesem Gerät ist.
  Steht im Alarmbereich von Fahrer-Link und Tracking-Ansicht. Die Regeln
  stehen in `$lib/tracking/alarme.ts`, Ton und Benachrichtigung in `notify.ts`.
-->
<script lang="ts">
	import {
		alarmEinstellung, alarmeAn, alarmeEntsperren, benachrichtigungZustand,
	} from '$lib/tracking/notify';
	import type { AlarmArt, SignalModus } from '$lib/tracking/alarme';

	let erlaubnis = $state(benachrichtigungZustand());

	async function einschalten() {
		await alarmeEntsperren();
		erlaubnis = benachrichtigungZustand();
	}

	function setzen(art: AlarmArt, e: Event) {
		const modus = (e.currentTarget as HTMLSelectElement).value as SignalModus;
		alarmEinstellung.update((alt) => ({ ...alt, [art]: modus }));
	}

	const ARTEN: { art: AlarmArt; label: string }[] = [
		{ art: 'breakdown', label: 'Signal bei Ausfall' },
		{ art: 'technical_halt', label: 'Signal bei Technischem Halt' },
	];
</script>

<div class="alarm-einstellungen" data-testid="alarm-einstellungen">
	{#if $alarmeAn}
		<span class="an" data-testid="alarme-an">🔔 Alarme an</span>
	{:else}
		<button type="button" class="einschalten" data-testid="alarme-einschalten" onclick={einschalten}>
			🔔 Alarme einschalten
		</button>
		<span class="hinweis">Erst danach kann dieser Browser einen Alarm hörbar machen.</span>
	{/if}
	<div class="modi">
		{#each ARTEN as { art, label } (art)}
			<label>
				<span>{label}</span>
				<select aria-label={label} value={$alarmEinstellung[art]} onchange={(e) => setzen(art, e)}>
					<option value="ton">Ton</option>
					<option value="vibration">Nur Vibration</option>
					<option value="aus">Aus</option>
				</select>
			</label>
		{/each}
	</div>
	{#if $alarmeAn && erlaubnis !== 'granted'}
		<span class="hinweis" data-testid="benachrichtigung-hinweis">
			Systembenachrichtigungen sind in diesem Browser nicht möglich – Ton und Banner bleiben.
		</span>
	{/if}
</div>

<style>
	.alarm-einstellungen { display: flex; flex-direction: column; gap: .4rem; margin-bottom: .6rem; font-size: var(--text-sm, .875rem); }
	.einschalten { align-self: flex-start; padding: .45rem .8rem; border-radius: 8px; border: none; background: #E23D28; color: #fff; font-weight: 600; cursor: pointer; }
	.an { color: var(--text-2); font-weight: 600; }
	.hinweis { color: var(--text-muted); font-size: var(--text-xs, .75rem); }
	.modi { display: flex; flex-wrap: wrap; gap: .4rem .9rem; }
	.modi label { display: flex; align-items: center; gap: .35rem; color: var(--text-2); font-size: var(--text-xs, .75rem); }
	.modi select { font-size: var(--text-xs, .75rem); }
</style>
