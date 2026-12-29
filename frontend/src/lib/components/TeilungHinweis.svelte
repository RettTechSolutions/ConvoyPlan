<script lang="ts">
	// Der Konvoi ist an einem geplanten Teilungs- oder Treffpunkt: Die Führung bestätigt mit
	// einem Klick. Erkannt wird am Server (`services/teilung_punkte.py`); „Später“ gilt nur
	// für dieses Gerät, damit die Kollegin am anderen den Hinweis weiter sieht.
	import { onMount } from 'svelte';
	import { convoysApi, type Convoy, type ErreichterPunkt, type Teilung } from '$lib/api';
	import { SPAETER_MS } from '$lib/konvoi/teilungen';
	import KonvoiTeilenDialog from './KonvoiTeilenDialog.svelte';
	import ZusammenfuehrenDialog from './ZusammenfuehrenDialog.svelte';

	let {
		an,
		stammId,
		istAdmin,
		onGeteilt,
		onZusammengefuehrt,
		onZurueck,
		onVonSelbst,
	}: {
		/** Nur wer teilen darf und überhaupt Teilungen hat, fragt nach. */
		an: boolean;
		/** Nur die Punkte dieses Konvois; ohne Angabe die aller. */
		stammId?: string;
		istAdmin: boolean;
		onGeteilt: (gruppe: Convoy, hinweise: string[]) => void;
		onZusammengefuehrt: (stamm: Convoy, hinweise: string[]) => void;
		/** Etwas von selbst Geschehenes zurückgenommen. */
		onZurueck: (stamm: Convoy, hinweise: string[]) => void;
		/** Der Server hat gerade geteilt oder zusammengeführt: neu laden. */
		onVonSelbst: (staemme: string[]) => void;
	} = $props();

	const TAKT_MS = 30_000;
	const geschehen = (p: ErreichterPunkt) => p.art === 'geteilt' || p.art === 'zusammengefuehrt';
	const uhrzeit = (iso: string) => new Date(iso).toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });
	const schluessel = (p: ErreichterPunkt) => `convoyplan-teilung-spaeter:${p.id}:${p.art}`;

	let punkte = $state<ErreichterPunkt[]>([]);
	let jetzt = $state(Date.now());
	let spaeter = $state<Record<string, number>>({});
	let fehler = $state('');
	let laedt = $state('');
	let dialog = $state<{ punkt: ErreichterPunkt; stamm: Convoy; gruppe?: Convoy; plan?: Teilung } | null>(null);

	function bis(p: ErreichterPunkt): number {
		if (spaeter[schluessel(p)]) return spaeter[schluessel(p)];
		try { return Number(localStorage.getItem(schluessel(p))) || 0; } catch { return 0; }
	}
	const offen = $derived(an ? punkte.filter((p) => (!stammId || p.stamm_id === stammId) && bis(p) <= jetzt) : []);

	/** Was beim ersten Nachsehen schon geschehen war, zeigt die Seite bereits. */
	let bekannt: Set<string> | null = null;

	async function nachsehen() {
		jetzt = Date.now();
		if (!an) return;
		try {
			const liste = await convoysApi.teilungenErreicht();
			// Ein Hinweis darf die Tracking-Ansicht nie mitreißen, auch nicht bei einem älteren Server.
			if (!Array.isArray(liste)) return;
			const hier = liste.filter((p) => geschehen(p) && (!stammId || p.stamm_id === stammId));
			const neu = bekannt ? hier.filter((p) => !bekannt!.has(schluessel(p))) : [];
			if (neu.length) onVonSelbst(neu.map((p) => p.stamm_id));
			bekannt = new Set(hier.map(schluessel));
			punkte = liste;
		} catch { /* der nächste Takt versucht es wieder */ }
	}
	function verschieben(p: ErreichterPunkt) {
		// „OK“ heißt gesehen; nach einer Stunde nennt der Server es ohnehin nicht mehr.
		const ende = Date.now() + (geschehen(p) ? 2 * 3_600_000 : SPAETER_MS);
		spaeter = { ...spaeter, [schluessel(p)]: ende };
		try { localStorage.setItem(schluessel(p), String(ende)); } catch { /* dann eben bis zum Neuladen */ }
	}

	async function zuruecknehmen(p: ErreichterPunkt) {
		laedt = p.id;
		fehler = '';
		try {
			const antwort = p.art === 'geteilt'
				? await convoysApi.teilungRueckgaengig(p.stamm_id, p.id)
				: await convoysApi.zusammenfuehrenRueckgaengig(p.gruppe_id);
			punkte = punkte.filter((q) => q.id !== p.id);
			onZurueck(antwort.konvoi, antwort.hinweise);
		} catch (e) {
			fehler = e instanceof Error && e.message ? e.message : 'Rückgängig ging nicht';
		} finally {
			laedt = '';
		}
	}

	async function oeffnen(punkt: ErreichterPunkt) {
		laedt = punkt.id;
		fehler = '';
		try {
			// Frisch vom Server: Die Marschfolge kann sich seit dem Laden der Seite geändert haben.
			const [stamm, gruppe, plaene] = await Promise.all([
				convoysApi.get(punkt.stamm_id), convoysApi.get(punkt.gruppe_id), convoysApi.teilungen(punkt.stamm_id),
			]);
			const plan = plaene.find((t) => t.id === punkt.id);
			if (!plan) {
				punkte = punkte.filter((p) => p.id !== punkt.id);
				fehler = `Die Teilung „${punkt.gruppe}“ gibt es nicht mehr.`;
				return;
			}
			dialog = { punkt, stamm, gruppe, plan };
		} catch (e) {
			fehler = e instanceof Error && e.message ? e.message : 'Der Konvoi ließ sich nicht laden';
		} finally {
			laedt = '';
		}
	}

	function fertig(weiter: () => void) {
		punkte = punkte.filter((p) => p.id !== dialog?.punkt.id);
		dialog = null;
		weiter();
	}

	onMount(() => {
		const takt = setInterval(() => void nachsehen(), TAKT_MS);
		return () => clearInterval(takt);
	});
	$effect(() => { if (an) void nachsehen(); });
</script>

{#each offen as p (`${p.id}:${p.art}`)}
	<div class="punkt" role="status" data-testid="teilung-hinweis">
		{#if p.art === 'teilung'}
			<p><strong>⑂ Teilungspunkt erreicht:</strong> „{p.stamm}“ war an „{p.ort}“. „{p.gruppe}“ jetzt teilen?</p>
		{:else if p.art === 'geteilt'}
			<p><strong>⑂ Automatisch geteilt:</strong> „{p.gruppe}“ fährt seit {uhrzeit(p.seit)} als eigene Gruppe von „{p.stamm}“.</p>
		{:else if p.art === 'zusammengefuehrt'}
			<p><strong>⑃ Automatisch zusammengeführt:</strong> „{p.gruppe}“ ist seit {uhrzeit(p.seit)} wieder in „{p.stamm}“.</p>
		{:else}
			<p><strong>⑃ Treffpunkt erreicht:</strong> „{p.gruppe}“ und „{p.stamm}“ sind an „{p.ort}“. Jetzt zusammenführen?</p>
		{/if}
		<div class="knoepfe">
			{#if geschehen(p)}
				<button class="ja" onclick={() => verschieben(p)}>OK</button>
				<button disabled={laedt === p.id} onclick={() => zuruecknehmen(p)}>Rückgängig</button>
			{:else}
				<button class="ja" disabled={laedt === p.id} onclick={() => oeffnen(p)}>{p.art === 'teilung' ? 'Teilen' : 'Zusammenführen'}</button>
				<button onclick={() => verschieben(p)}>Später</button>
			{/if}
		</div>
	</div>
{/each}
{#if fehler}<p class="fehler" role="alert">{fehler}</p>{/if}

{#if dialog?.punkt.art === 'teilung' && dialog.plan}
	<KonvoiTeilenDialog konvoi={dialog.stamm} plan={dialog.plan} {istAdmin}
		onGeteilt={(g, h) => fertig(() => onGeteilt(g, h))} onClose={() => (dialog = null)} />
{:else if dialog?.punkt.art === 'treffpunkt' && dialog.gruppe}
	<ZusammenfuehrenDialog stamm={dialog.stamm} gruppen={[dialog.gruppe]} geplant
		onZusammengefuehrt={(s, h) => fertig(() => onZusammengefuehrt(s, h))}
		onVerschoben={() => (dialog = null)} onClose={() => (dialog = null)} />
{/if}

<style>
	.punkt {
		margin: .5rem .75rem; padding: .6rem .75rem; border-radius: 6px;
		border: 1px solid #2f7fd1; background: color-mix(in srgb, #2f7fd1 14%, transparent);
		color: var(--text-1); font-size: var(--text-sm); line-height: 1.4;
	}
	p { margin: 0; overflow-wrap: anywhere; }
	.knoepfe { display: flex; gap: .5rem; margin-top: .5rem; }
	button {
		flex: 1; min-height: 44px; padding: .5rem 1rem; border: 1px solid var(--border); border-radius: 6px;
		background: none; color: var(--text-1); font-weight: 600; font-size: var(--text-sm); cursor: pointer;
	}
	.ja { border: none; background: var(--gruen-flaeche); color: white; }
	.ja:hover:not(:disabled) { background: var(--gruen-flaeche-hover); }
	button:disabled { opacity: .5; cursor: wait; }
	.fehler { margin: 0 .75rem .5rem; font-size: var(--text-xs); color: var(--hinweis-rot); }
</style>
