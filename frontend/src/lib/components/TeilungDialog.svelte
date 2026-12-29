<script lang="ts">
	// Eine Teilung an einem Wegpunkt planen oder ändern. Ob sie geht (Treffpunkt nach der
	// Teilung, kein Fahrzeug doppelt), entscheidet der Server; sein Grund steht im Dialog.
	import { onMount } from 'svelte';
	import '$lib/konvoi/dialog.css';
	import LocationSearch from '$lib/components/LocationSearch.svelte';
	import { convoysApi, type Convoy, type Teilung, type Waypoint } from '$lib/api';

	let {
		konvoi,
		wegpunkt,
		teilung,
		onGespeichert,
		onClose,
	}: {
		konvoi: Convoy;
		wegpunkt: Waypoint;
		/** Diese ändern; ohne sie entsteht eine neue. */
		teilung?: Teilung;
		onGespeichert: (teilungen: Teilung[]) => void;
		onClose: () => void;
	} = $props();

	type Ort = { lat: number; lon: number; name: string };

	// Der Dialog gilt für den Stand, mit dem er aufging.
	// svelte-ignore state_referenced_locally
	const [stamm, ort, vorher] = [konvoi, wegpunkt, teilung];
	const fahrzeuge = [...stamm.convoy_vehicles].sort((a, b) => a.position - b.position).map((cv) => cv.vehicle);
	const spaeter = [...stamm.waypoints]
		.sort((a, b) => a.order_index - b.order_index)
		.filter((w) => w.order_index > ort.order_index && !w.pending_placement);

	let name = $state(vorher?.name ?? '');
	let gehen = $state<string[]>(vorher ? [...vorher.fahrzeuge] : []);
	let ziel = $state<Ort | null>(vorher?.ziel ?? null);
	/** '' = keiner, 'neu' = eigener Ort, sonst ein späterer Wegpunkt. */
	let treffpunkt = $state(vorher?.treffpunkt_id ?? '');
	let neuer = $state<Ort | null>(null);
	let automatisch = $state(!!stamm.auto_teilen);
	let fehler = $state('');
	let laeuft = $state(false);
	let namensfeld: HTMLInputElement | undefined;
	onMount(() => namensfeld?.focus());

	const alleGehen = $derived(fahrzeuge.length > 0 && fahrzeuge.every((f) => gehen.includes(f.id)));
	const bereit = $derived(!!name.trim() && !!ziel && !alleGehen && (treffpunkt !== 'neu' || !!neuer));
	const alsOrt = (lat: number, lon: number, label: string): Ort =>
		({ lat, lon, name: label.split(',')[0].trim().slice(0, 100) || `${lat.toFixed(4)} ${lon.toFixed(4)}` });

	async function speichern() {
		if (!bereit || !ziel || laeuft) return;
		laeuft = true;
		fehler = '';
		const daten = {
			name: name.trim(), fahrzeuge: gehen, ziel: { name: ziel.name, lat: ziel.lat, lon: ziel.lon },
			treffpunkt: treffpunkt === 'neu' ? neuer : treffpunkt || null, 
			// Nur eine Änderung schicken: Ein alter Tab stellt sonst um, was inzwischen jemand anders gewählt hat.
			...(automatisch !== !!stamm.auto_teilen ? { auto_teilen: automatisch } : {}),
		};
		try {
			onGespeichert(vorher
				? await convoysApi.teilungAendern(stamm.id, vorher.id, daten)
				: await convoysApi.teilungAnlegen(stamm.id, { ...daten, wegpunkt_id: ort.id }));
		} catch (e) {
			fehler = e instanceof Error && e.message ? e.message : 'Speichern fehlgeschlagen';
			laeuft = false;
		}
	}
</script>

<svelte:window onkeydown={(e) => { if (e.key === 'Escape' && !e.defaultPrevented && !laeuft) onClose(); }} />

<!-- Kein Schließen per Klick daneben: die Eingabe wäre weg. -->
<div class="kt-hintergrund">
	<div class="kt-dialog" role="dialog" aria-modal="true" aria-label="Teilung planen">
		<header class="kt-kopf">
			<h2>Teilung an „{ort.name}“</h2>
			<button type="button" class="kt-zu" aria-label="Schließen" onclick={onClose} disabled={laeuft}>✕</button>
		</header>
		<form novalidate onsubmit={(e) => { e.preventDefault(); void speichern(); }}>
			<div class="kt-rumpf">
				<label class="kt-feld">Name der Gruppe
					<input bind:value={name} bind:this={namensfeld} maxlength="100" placeholder="z. B. Ost" />
				</label>

				<fieldset>
					<legend>Fahrzeuge <small>die hier abbiegen; lässt sich später ergänzen</small></legend>
					<div class="kt-liste">
						{#each fahrzeuge as f (f.id)}
							<label class="kt-haken">
								<input type="checkbox" value={f.id} bind:group={gehen} />
								<span>{f.name}{f.callsign ? ` (${f.callsign})` : ''}</span>
							</label>
						{/each}
					</div>
					{#if !fahrzeuge.length}<p class="kt-hinweis">Der Konvoi hat noch keine Fahrzeuge.</p>{/if}
					{#if alleGehen}<p class="kt-fehlt">Mindestens ein Fahrzeug muss bleiben.</p>{/if}
				</fieldset>

				<div class="kt-feld" role="group" aria-label="Ziel der Gruppe">
					<span>Ziel der Gruppe</span>
					<LocationSearch placeholder="Zieladresse suchen…" onSelect={(lat, lon, label) => (ziel = alsOrt(lat, lon, label))} />
					{#if ziel}<small class="kt-ziel">✓ {ziel.name}</small>{/if}
				</div>

				<label class="kt-feld">Treffpunkt
					<select bind:value={treffpunkt}>
						<option value="">keiner, die Gruppe bleibt am Ziel</option>
						{#each spaeter as w (w.id)}<option value={w.id}>{w.name}</option>{/each}
						<option value="neu">anderer Ort…</option>
					</select>
				</label>
				{#if treffpunkt === 'neu'}
					<div class="kt-feld" role="group" aria-label="Neuer Treffpunkt">
						<LocationSearch placeholder="Treffpunkt suchen…" onSelect={(lat, lon, label) => (neuer = alsOrt(lat, lon, label))} />
						{#if neuer}<small class="kt-ziel">✓ {neuer.name}</small>{/if}
						<p class="kt-hinweis">Er kommt als letzter Wegpunkt in den Konvoi und lässt sich danach verschieben.</p>
					</div>
				{/if}
				{#if treffpunkt}
					<p class="kt-hinweis">Dort wartet, wer zuerst ankommt. Der Zeitplan rechnet die Wartezeit ein.</p>
				{/if}
				<label class="kt-haken">
					<input type="checkbox" bind:checked={automatisch} />
					<span>Automatisch teilen und zusammenführen <small>gilt für den ganzen Konvoi</small></span>
				</label>
				{#if automatisch}
					<p class="kt-hinweis">Geteilt wird, sobald ein vorgemerktes Fahrzeug eindeutig abgebogen ist, zusammengeführt, wenn alle fünf Minuten am Treffpunkt stehen. Beides braucht aktuelle Positionen und lässt sich eine Stunde lang zurücknehmen.</p>
				{/if}
			</div>
			<footer class="kt-fuss">
				{#if fehler}<p class="kt-fehler" role="alert">{fehler}</p>{/if}
				<button type="button" onclick={onClose} disabled={laeuft}>Abbrechen</button>
				<button type="submit" class="kt-haupt" disabled={!bereit || laeuft} aria-busy={laeuft}>Speichern</button>
			</footer>
		</form>
	</div>
</div>
