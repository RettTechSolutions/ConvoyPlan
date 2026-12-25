<script lang="ts">
	// Erinnert daran, dass die Abmarschzeit erreicht, der Konvoi aber noch in Planung
	// ist — sonst schweigen Tracker, Fahrtaufzeichnung und Aktionsseite unbemerkt.
	// Fragt dabei den Stand nach: Aktiviert hat ihn womöglich längst jemand anderes
	// oder der Server (`auto_aktivieren`). Regeln: `$lib/konvoi/abmarsch`.
	import { onMount } from 'svelte';
	import { convoysApi, type Convoy } from '$lib/api';
	import { abmarschText, erinnern, faellig } from '$lib/konvoi/abmarsch';

	let {
		konvois,
		darf = true,
		onchange,
	}: {
		konvois: Convoy[];
		/** Nur wer den Status setzen darf, wird erinnert; nachgefragt wird immer. */
		darf?: boolean;
		onchange: (c: Convoy) => void;
	} = $props();

	const TAKT_MS = 15_000;

	let jetzt = $state(Date.now());
	let busy = $state('');
	let fehler = $state('');
	/** Erst erinnern, wenn der Server den Stand bestätigt hat (oder nicht erreichbar war). */
	let nachgefragt = $state<string[]>([]);
	let laeuft = false;

	const offen = $derived(
		darf ? konvois.filter((k) => erinnern(k, jetzt) && nachgefragt.includes(`${k.id} ${k.start_time}`)) : [],
	);

	async function nachsehen() {
		jetzt = Date.now();
		if (laeuft) return;
		laeuft = true;
		try {
			for (const k of konvois.filter((k) => faellig(k, jetzt))) {
				const marke = `${k.id} ${k.start_time}`;
				try {
					const neu = await convoysApi.get(k.id);
					const alt = konvois.find((x) => x.id === k.id);
					if (neu && alt && (neu.status !== alt.status || neu.start_time !== alt.start_time
						|| !!neu.auto_aktivieren !== !!alt.auto_aktivieren)) onchange(neu);
				} catch { /* ohne Netz gilt der bekannte Stand */ }
				if (!nachgefragt.includes(marke)) nachgefragt = [...nachgefragt, marke];
			}
		} finally {
			laeuft = false;
		}
	}

	async function aktivieren(k: Convoy) {
		busy = k.id;
		fehler = '';
		try {
			onchange(await convoysApi.update(k.id, { status: 'active' }));
		} catch (e) {
			fehler = e instanceof Error ? e.message : 'Konvoi konnte nicht aktiviert werden';
		} finally {
			busy = '';
		}
	}

	onMount(() => {
		const takt = setInterval(() => void nachsehen(), TAKT_MS);
		return () => clearInterval(takt);
	});
	// Sofort nachsehen, sobald ein fälliger Konvoi geladen ist, statt einen Takt zu warten.
	const faellige = $derived(konvois.filter((k) => faellig(k, jetzt)).map((k) => `${k.id} ${k.start_time}`).join());
	$effect(() => { if (faellige) void nachsehen(); });
</script>

{#if offen.length}
	<div class="liste">
		{#each offen as k (k.id)}
			<div class="abmarsch" role="status" data-testid="abmarsch-hinweis">
				<p><strong>⏰ Abmarschzeit erreicht:</strong> „{k.name}" ({abmarschText(k.start_time!)}) ist noch in Planung. Tracker, Fahrtaufzeichnung und Aktionsseite laufen erst, wenn der Konvoi aktiv ist.</p>
				<button onclick={() => aktivieren(k)} disabled={busy === k.id}>▶ Konvoi aktivieren</button>
				<p class="klein">Abfahrt verschoben? Dann die Startzeit ändern.</p>
			</div>
		{/each}
	</div>
	{#if fehler}<p class="fehler" role="alert">{fehler}</p>{/if}
{/if}

<style>
	/* Fahren mehrere Verbände zugleich ab, bleiben die Reiter darunter erreichbar. */
	.liste { flex: none; max-height: 40vh; overflow-y: auto; }
	.abmarsch {
		margin: .5rem .75rem; padding: .6rem .75rem; border-radius: 6px;
		border: 1px solid #d9a900; background: color-mix(in srgb, #d9a900 14%, transparent);
		color: var(--text-1); font-size: var(--text-sm); line-height: 1.4;
	}
	p { margin: 0; }
	button {
		width: 100%; margin: .5rem 0 .35rem; padding: .5rem 1rem; border: none; border-radius: 6px;
		background: var(--gruen-flaeche); color: white; font-weight: 600; font-size: var(--text-sm); cursor: pointer;
	}
	button:hover:not(:disabled) { background: var(--gruen-flaeche-hover); }
	button:disabled { opacity: .5; cursor: not-allowed; }
	.klein { font-size: var(--text-xs); }
	.fehler { margin: 0 .75rem .5rem; font-size: var(--text-xs); color: var(--hinweis-rot); }
</style>
