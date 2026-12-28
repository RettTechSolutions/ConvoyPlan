<script lang="ts">
	// Ein Teil der Fahrzeuge fährt zu einem anderen Ziel. Die Teilung selbst macht der
	// Server in einem Zug (`services/konvoi_teilen.py`); lehnt er ab, bleibt der Dialog
	// samt Eingabe offen und nennt seinen Grund.
	import { onDestroy, onMount } from 'svelte';
	import LocationSearch from '$lib/components/LocationSearch.svelte';
	import { convoysApi, type Convoy } from '$lib/api';

	let {
		konvoi,
		onGeteilt,
		onClose,
	}: {
		konvoi: Convoy;
		onGeteilt: (gruppe: Convoy, hinweise: string[]) => void;
		onClose: () => void;
	} = $props();

	// Der Dialog gilt für den Konvoi, mit dem er aufging.
	// svelte-ignore state_referenced_locally
	const stamm = konvoi;
	const fahrzeuge = [...stamm.convoy_vehicles].sort((a, b) => a.position - b.position).map((cv) => cv.vehicle);
	const wegpunkte = [...stamm.waypoints].sort((a, b) => a.order_index - b.order_index);

	let name = $state('');
	let ziel = $state<{ lat: number; lon: number; label: string } | null>(null);
	let gehen = $state<string[]>([]);
	let gemeinsam = $state<string[]>([]);
	/** Von Hand gewählt: Ein Vorschlag überschreibt das nicht mehr. */
	let vonHand = false;
	let fehler = $state('');
	let laeuft = $state(false);
	let namensfeld: HTMLInputElement | undefined;
	onMount(() => namensfeld?.focus());

	const alleGehen = $derived(gehen.length === fahrzeuge.length);
	const bereit = $derived(!!name.trim() && !!ziel && gehen.length > 0 && !alleGehen);

	let lauf = 0;
	let timer: ReturnType<typeof setTimeout> | undefined;
	onDestroy(() => { lauf++; clearTimeout(timer); });

	/** Vorauswahl: was die gewählten Fahrzeuge auf der Route schon hinter sich haben. */
	function vorschlagen() {
		clearTimeout(timer);
		const dieser = ++lauf;
		if (vonHand) return;
		if (!gehen.length || alleGehen) { gemeinsam = []; return; }
		timer = setTimeout(async () => {
			try {
				const { wegpunkte: ids } = await convoysApi.teilenVorschlag(stamm.id, [...gehen]);
				if (dieser === lauf && !vonHand) gemeinsam = ids;
			} catch { /* nur eine Vorauswahl; gewählt werden kann trotzdem */ }
		}, 200);
	}

	async function teilen() {
		if (!bereit || !ziel || laeuft) return;
		laeuft = true;
		fehler = '';
		try {
			const antwort = await convoysApi.teilen(stamm.id, {
				name: name.trim(),
				ziel: { lat: ziel.lat, lon: ziel.lon },
				vehicle_ids: fahrzeuge.filter((f) => gehen.includes(f.id)).map((f) => f.id),
				wegpunkt_ids: wegpunkte.filter((w) => gemeinsam.includes(w.id)).map((w) => w.id),
			});
			onGeteilt(antwort.konvoi, antwort.hinweise);
		} catch (e) {
			fehler = e instanceof Error && e.message ? e.message : 'Teilen fehlgeschlagen';
			laeuft = false;
		}
	}
</script>

<svelte:window onkeydown={(e) => { if (e.key === 'Escape' && !e.defaultPrevented && !laeuft) onClose(); }} />

<!-- Kein Schließen per Klick daneben, wie beim Fahrzeug: die Eingabe wäre weg. -->
<div class="kt-hintergrund">
	<div class="kt-dialog" role="dialog" aria-modal="true" aria-label="Konvoi teilen">
		<header class="kt-kopf">
			<h2>Konvoi teilen</h2>
			<button type="button" class="kt-zu" aria-label="Schließen" onclick={onClose} disabled={laeuft}>✕</button>
		</header>
		<form novalidate onsubmit={(e) => { e.preventDefault(); void teilen(); }}>
			<div class="kt-rumpf">
				<label class="kt-feld">Name der neuen Gruppe
					<input bind:value={name} bind:this={namensfeld} maxlength="100" placeholder="z. B. {stamm.name} – Ost" />
				</label>

				<div class="kt-feld" role="group" aria-label="Ziel">
					<span>Ziel</span>
					<LocationSearch placeholder="Zieladresse suchen…" onSelect={(lat, lon, label) => (ziel = { lat, lon, label })} />
					{#if ziel}<small class="kt-ziel">✓ {ziel.label}</small>{/if}
				</div>

				<fieldset>
					<legend>Fahrzeuge <small>die in die neue Gruppe gehen</small></legend>
					<div class="kt-liste">
						{#each fahrzeuge as f (f.id)}
							<label class="kt-haken">
								<input type="checkbox" value={f.id} bind:group={gehen} onchange={vorschlagen} />
								<span>{f.name}{f.callsign ? ` (${f.callsign})` : ''}</span>
							</label>
						{/each}
					</div>
					{#if alleGehen}<p class="kt-fehlt">Mindestens ein Fahrzeug muss bleiben.</p>{/if}
				</fieldset>

				{#if wegpunkte.length}
					<fieldset>
						<legend>Gemeinsame Wegpunkte <small>die auch zur Route der neuen Gruppe gehören</small></legend>
						<div class="kt-liste">
							{#each wegpunkte as w (w.id)}
								<label class="kt-haken">
									<input type="checkbox" value={w.id} bind:group={gemeinsam} onchange={() => (vonHand = true)} />
									<span>{w.name}</span>
								</label>
							{/each}
						</div>
						<p class="kt-hinweis">Vorausgewählt ist, was die gewählten Fahrzeuge schon hinter sich haben.</p>
					</fieldset>
				{/if}

				<p class="kt-hinweis">Der Fahrer-Link gilt für alle weiter.</p>
			</div>
			<footer class="kt-fuss">
				{#if fehler}<p class="kt-fehler" role="alert">{fehler}</p>{/if}
				<button type="button" onclick={onClose} disabled={laeuft}>Abbrechen</button>
				<button type="submit" class="kt-haupt" disabled={!bereit || laeuft} aria-busy={laeuft}>Teilen</button>
			</footer>
		</form>
	</div>
</div>

<style>
	/* Wie der Fahrzeug-Dialog: über Schublade und Installationsbanner, Fuß immer sichtbar. */
	.kt-hintergrund {
		position: fixed; inset: 0; z-index: 9100; box-sizing: border-box;
		height: 100vh; height: 100dvh;
		display: flex; align-items: center; justify-content: center;
		padding: 1rem; padding-bottom: calc(1rem + env(safe-area-inset-bottom));
		background: rgba(0, 0, 0, .5);
	}
	.kt-dialog {
		width: 100%; max-width: 560px; max-height: 100%;
		display: flex; flex-direction: column; overflow: hidden;
		background: white; color: #333; border-radius: 8px; box-shadow: 0 12px 48px rgba(0, 0, 0, .45);
		/* Fest weißer Grund in beiden Designs: Die Adresssuche nimmt sonst die Farben der Leiste. */
		--surface-2: white; --text-1: #111; --text-muted: #666; --border: #ccc; --platzhalter: var(--platzhalter-auf-weiss);
	}
	.kt-kopf { display: flex; align-items: center; gap: .75rem; padding: .75rem 1.5rem; border-bottom: 1px solid #e5e5e5; flex-shrink: 0; }
	.kt-kopf h2 { margin: 0; flex: 1; font-size: 1.15rem; }
	.kt-zu { min-width: 44px; min-height: 44px; padding: .25rem; border: none; background: none; color: #666; font-size: 1.1rem; cursor: pointer; }
	form { display: flex; flex-direction: column; min-height: 0; flex: 1; }
	.kt-rumpf { flex: 1; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 1rem 1.5rem; display: flex; flex-direction: column; gap: 1rem; }
	.kt-feld { display: flex; flex-direction: column; gap: .25rem; font-size: .85rem; font-weight: 600; min-width: 0; }
	.kt-feld :global(input) {
		width: 100%; box-sizing: border-box; padding: .5rem; border: 1px solid #ccc; border-radius: 4px;
		font: inherit; font-size: 1rem; font-weight: 400; background: white; color: #111;
	}
	.kt-feld :global(input:focus) { outline: none; border-color: var(--color-primary); box-shadow: 0 0 0 3px rgba(226, 61, 40, .12); }
	.kt-feld :global(.search-wrap) { margin-bottom: 0; font-weight: 400; }
	.kt-ziel { font-weight: 400; font-size: .8rem; color: #166534; }
	fieldset { margin: 0; padding: 0; border: none; min-width: 0; }
	legend { padding: 0; margin-bottom: .25rem; font-size: .85rem; font-weight: 600; }
	legend small { font-weight: 400; color: #666; }
	.kt-liste { display: grid; grid-template-columns: 1fr 1fr; gap: 0 .9rem; }
	.kt-haken { display: flex; align-items: center; gap: .5rem; min-height: 40px; min-width: 0; font-size: .9rem; cursor: pointer; }
	.kt-haken input { width: 18px; height: 18px; flex: 0 0 auto; margin: 0; }
	.kt-haken span { min-width: 0; overflow-wrap: anywhere; }
	.kt-hinweis { margin: .25rem 0 0; font-size: .8rem; color: #666; }
	.kt-fehlt { margin: .25rem 0 0; font-size: .85rem; font-weight: 600; color: #8a5a00; }
	.kt-fuss { display: flex; justify-content: flex-end; align-items: center; flex-wrap: wrap; gap: .5rem; flex-shrink: 0; padding: .85rem 1.5rem; border-top: 1px solid #e5e5e5; background: #f8f9fa; }
	.kt-fuss button { min-height: 44px; padding: .5rem 1rem; border: 1px solid #ccc; border-radius: 4px; background: white; color: #333; font-size: .88rem; cursor: pointer; }
	.kt-fuss .kt-haupt { background: #0F1B24; border-color: #0F1B24; color: white; font-weight: 600; }
	.kt-fuss button:disabled { opacity: .55; cursor: not-allowed; }
	.kt-fehler { flex: 1 1 100%; margin: 0; color: #b91c1c; font-size: .85rem; font-weight: 600; }
	@media (max-width: 560px) {
		.kt-hintergrund { padding: .5rem; padding-bottom: calc(.5rem + env(safe-area-inset-bottom)); }
		.kt-kopf { padding: .5rem 1rem; }
		.kt-rumpf { padding: .85rem 1rem; }
		.kt-liste { grid-template-columns: 1fr; }
		.kt-fuss { padding: .75rem 1rem; }
		.kt-fuss button { flex: 1; }
	}
</style>
