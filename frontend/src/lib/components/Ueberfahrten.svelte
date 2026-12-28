<script lang="ts">
	/**
	 * Fahrplan der Fähren und Autozüge auf der Route, im Reiter Route unter „Fähren".
	 * Die Überfahrten selbst kommen aus der Route; hier steht, was sie nicht weiß.
	 */
	import { trackingApi, type FaehreEntry, type UeberfahrtAngaben, type UeberfahrtZeile } from '$lib/api';
	import { ART_ICON, ueberfahrtName } from '$lib/tracking/ueberfahrt';
	import UeberfahrtForm from './UeberfahrtForm.svelte';

	let { convoyId, faehren, darfAendern }: {
		convoyId: string;
		/** Nur als Auslöser: Nach jeder Berechnung können es andere sein. Nicht die ganze
		 * Route, sonst schlösse eine nachgereichte Baustellenprüfung das offene Formular. */
		faehren: FaehreEntry[];
		darfAendern: boolean;
	} = $props();

	let liste = $state<UeberfahrtZeile[]>([]);
	let offen = $state<number | null>(null);
	let fehler = $state(false);

	$effect(() => {
		void faehren;
		const id = convoyId;
		let gilt = true;
		offen = null;
		trackingApi.getUeberfahrten(id).then(
			(a) => { if (gilt) { liste = a.ueberfahrten ?? []; fehler = false; } },
			() => { if (gilt) { liste = []; fehler = true; } },
		);
		return () => (gilt = false);
	});

	async function speichern(angaben: UeberfahrtAngaben) {
		const id = convoyId;
		const a = await trackingApi.setUeberfahrten(id, [angaben]);
		if (id !== convoyId) return;
		liste = a.ueberfahrten;
		offen = null;
	}

	const zeit = (t: string) => new Date(t).toLocaleString('de-DE', {
		timeZone: 'Europe/Berlin', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit',
	});
</script>

{#if fehler}
	<p class="klein">Der Fahrplan der Überfahrten konnte nicht geladen werden.</p>
{/if}
{#each liste as u (u.nr)}
	<div class="ueberfahrt" data-testid="ueberfahrt-{u.nr}">
		<strong>{ART_ICON[u.art]} {ueberfahrtName(u)}</strong>
		{#if u.ab && u.an}
			<span>{zeit(u.ab)} – {zeit(u.an)}{u.ab_quelle === 'zeitplan' ? ' (laut Zeitplan)' : ''}</span>
		{:else}
			<span>Keine Abfahrtszeit bekannt</span>
		{/if}
		{#if u.schiff || u.mmsi}
			<span>
				{u.schiff ?? 'Schiff'}
				{#if u.mmsi}· <a href="https://www.marinetraffic.com/en/ais/details/ships/mmsi:{u.mmsi}" target="_blank" rel="noopener noreferrer">Schiffsposition ansehen</a>{/if}
			</span>
		{/if}
		{#if offen === u.nr}
			<UeberfahrtForm {u} onSpeichern={speichern} onAbbrechen={() => (offen = null)} />
		{:else if darfAendern}
			<button type="button" onclick={() => (offen = u.nr)}>Fahrplan eintragen</button>
		{/if}
	</div>
{/each}
{#if liste.length}
	<p class="klein">
		Auf See und im Autozug kommt kein GPS an. Das Tracking zeigt die Fahrzeuge dann geschätzt nach diesem Fahrplan. Den
		Zeitplan ändert er nicht – dafür am Hafen einen Wegpunkt mit fester Abfahrt setzen.
	</p>
{/if}

<style>
	.ueberfahrt { display: flex; flex-direction: column; gap: .15rem; padding-top: .4rem; border-top: 1px solid var(--border); font-size: .83rem; color: var(--text-1); }
	.ueberfahrt a { color: var(--marke-schrift); }
	button { align-self: flex-start; margin-top: .2rem; padding: .3rem .6rem; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-2); color: var(--text-1); font-size: .8rem; cursor: pointer; }
	.klein { margin: 0; font-size: .83rem; color: var(--text-1); }
</style>
