<script lang="ts">
	// Verbindungsprotokoll der Fahrzeuge, für Planer und Admin. Nur Anzeige.
	import { onMount } from 'svelte';
	import '$lib/konvoi/dialog.css';
	import { trackingApi, type VerbindungAntwort } from '$lib/api';
	import { zeile, zusammenfassung } from '$lib/tracking/verbindung';

	let { convoyId, vehicleId = null, onClose }: {
		convoyId: string;
		/** Dieses Fahrzeug steht aufgeklappt oben. */
		vehicleId?: string | null;
		onClose: () => void;
	} = $props();

	let daten = $state.raw<VerbindungAntwort | null>(null);
	let fehler = $state(false);
	let laedt = $state(false);
	let jetzt = $state(Date.now());
	let zu: HTMLButtonElement | undefined;

	async function laden() {
		laedt = true;
		fehler = false;
		try {
			daten = await trackingApi.getVerbindung(convoyId, AbortSignal.timeout(15_000));
			jetzt = Date.now();
		} catch {
			fehler = true;
		} finally {
			laedt = false;
		}
	}
	onMount(() => { zu?.focus(); void laden(); });

	const fahrzeuge = $derived(
		[...(daten?.fahrzeuge ?? [])].sort((a, b) => Number(b.vehicle_id === vehicleId) - Number(a.vehicle_id === vehicleId)),
	);
	const zeit = (iso: string) =>
		new Date(iso).toLocaleString('de-DE', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' });
	const mehrereGeraete = (geraete: (number | null)[]) => new Set(geraete.filter((g) => g !== null)).size > 1;
</script>

<svelte:window onkeydown={(e) => { if (e.key === 'Escape' && !e.defaultPrevented) onClose(); }} />

<div class="kt-hintergrund">
	<div class="kt-dialog" role="dialog" aria-modal="true" aria-label="Verbindungsprotokoll">
		<header class="kt-kopf">
			<h2>Verbindungsprotokoll</h2>
			<button type="button" class="kt-zu" aria-label="Schließen" bind:this={zu} onclick={onClose}>✕</button>
		</header>
		<div class="kt-rumpf">
			<p class="kt-text">
				Wann ein Fahrzeug über den Fahrer-Link verbunden war und warum zwischendurch keine Position kam. Ohne Orte{#if daten}, gespeichert für {daten.aufbewahrung_tage} Tage{/if}.
			</p>
			{#if fehler}
				<p class="kt-fehler" role="alert">Das Protokoll konnte nicht geladen werden.</p>
			{:else if daten && fahrzeuge.length === 0}
				<p class="kt-hinweis">Noch keine Einträge. Sie entstehen, sobald ein Fahrer-Link für ein Fahrzeug verbunden ist.</p>
			{:else if !daten}
				<p class="kt-hinweis">Lädt…</p>
			{/if}
			{#each fahrzeuge as f (f.vehicle_id)}
				{@const mehrere = mehrereGeraete(f.ereignisse.map((e) => e.geraet))}
				<details open={f.vehicle_id === vehicleId || fahrzeuge.length === 1} data-testid="verbindung-{f.vehicle_id}">
					<summary><strong>{f.name}</strong> <span>{zusammenfassung(f.ereignisse, jetzt)}</span></summary>
					<ol>
						{#each f.ereignisse as e, i (i)}
							{@const z = zeile(e)}
							{#if z}
								<li class={z.ton}>
									<time datetime={e.zeit}>{zeit(e.zeit)}</time>
									<span>{z.text}{#if (mehrere && e.geraet) || e.app}<small>{[mehrere && e.geraet ? `Gerät ${e.geraet}` : '', e.app ?? ''].filter(Boolean).join(' · ')}</small>{/if}</span>
								</li>
							{/if}
						{/each}
					</ol>
				</details>
			{/each}
		</div>
		<footer class="kt-fuss">
			<button type="button" onclick={laden} disabled={laedt}>Aktualisieren</button>
			<button type="button" class="kt-haupt" onclick={onClose}>Schließen</button>
		</footer>
	</div>
</div>

<style>
	details { border: 1px solid #e0e0e0; border-radius: 6px; flex-shrink: 0; }
	summary { padding: .7rem .85rem; cursor: pointer; font-size: .9rem; overflow-wrap: anywhere; }
	summary span { color: #555; font-size: .8rem; margin-left: .35rem; }
	ol { list-style: none; margin: 0; padding: 0 .85rem .6rem; }
	li { display: flex; gap: .75rem; padding: .4rem 0 .4rem .6rem; border-left: 3px solid #bbb; font-size: .82rem; margin-top: .3rem; }
	li.schlecht { border-color: #b91c1c; }
	li.gut { border-color: #166534; }
	time { flex: 0 0 7.2rem; color: #555; font-variant-numeric: tabular-nums; }
	li span { min-width: 0; overflow-wrap: anywhere; }
	small { display: block; color: #666; font-size: .75rem; }
	@media (max-width: 560px) { li { flex-direction: column; gap: .1rem; } time { flex: none; } }
</style>
