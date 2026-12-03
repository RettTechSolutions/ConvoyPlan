<!--
	Aktivieren beim Lizenzserver (backend/app/services/lizenz_aktivierung_lauf.py).

	Online: Aktivierungscode eingeben, die Lizenz kommt von selbst nach (ausgestellt
	wird im Takt des Lizenzservers, meist binnen einer Minute). Ohne Verbindung: dieselbe
	Anfrage als Datei herunterladen und an den Hersteller schicken; die Lizenz kommt als
	Datei zurück und wird unten unter „Lizenzschlüssel“ eingespielt.

	frontend/e2e/lizenz-aktivierung.spec.ts hält fest, dass der Code nur im Körper
	steht (nie in der Adresse) und die Seite nach der Lizenz fragt, bis sie da ist.
-->
<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { licenseApi, type LizenzAktivierung } from '$lib/api';

	let { onLizenzGeaendert }: { onLizenzGeaendert?: () => void } = $props();

	const NACHFRAGEN_MS = 5000;

	let stand = $state<LizenzAktivierung | null>(null);
	let code = $state('');
	let betreiber = $state('');
	let betreiberBearbeitet = $state(false);
	let laeuft = $state(false);
	let datei = $state(false);
	let fehler = $state('');
	let timer: ReturnType<typeof setTimeout> | undefined;

	/** Wie der Server: Großbuchstaben, nur Buchstaben und Ziffern, in Vierergruppen. */
	function codeFormatieren(eingabe: string): string {
		const roh = eingabe.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 16);
		return roh.replace(/(.{4})(?=.)/g, '$1-');
	}
	const codeVollstaendig = $derived(code.replace(/-/g, '').length === 16);

	function zeit(iso: string | null | undefined): string {
		if (!iso) return '—';
		const d = new Date(iso);
		return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('de-DE', { dateStyle: 'medium', timeStyle: 'short' });
	}

	function uebernehmen(neu: LizenzAktivierung) {
		// Nur einen beobachteten Übergang melden, nicht den Stand beim Laden: Das Portal
		// lädt daraufhin den Lizenzstatus neu und hängt diese Karte dabei neu ein —
		// meldete sie „aktiviert" schon beim Laden, liefe das im Kreis.
		const gemeldet = stand !== null && stand.zustand !== 'aktiviert' && neu.zustand === 'aktiviert';
		stand = neu;
		if (!betreiberBearbeitet && !betreiber) betreiber = neu.betreiber_vorschlag;
		if (gemeldet) onLizenzGeaendert?.();
		planen();
	}

	function planen() {
		clearTimeout(timer);
		if (stand?.offen) timer = setTimeout(laden, NACHFRAGEN_MS);
	}

	async function laden() {
		try {
			uebernehmen(await licenseApi.aktivierung());
		} catch {
			fehler = 'Stand der Aktivierung konnte nicht geladen werden';
		}
	}

	async function aktivieren() {
		if (!codeVollstaendig) return;
		laeuft = true;
		fehler = '';
		try {
			uebernehmen(await licenseApi.aktivieren(code, betreiber));
			code = '';
		} catch (e: unknown) {
			fehler = e instanceof Error ? e.message : 'Aktivierung gescheitert';
		} finally {
			laeuft = false;
		}
	}

	async function verwerfen() {
		fehler = '';
		try {
			uebernehmen(await licenseApi.aktivierungVerwerfen());
		} catch (e: unknown) {
			fehler = e instanceof Error ? e.message : 'Konnte nicht verworfen werden';
		}
	}

	async function dateiHerunterladen() {
		datei = true;
		fehler = '';
		try {
			const inhalt = await licenseApi.aktivierungsdatei(codeVollstaendig ? code : '', betreiber);
			const blob = new Blob([JSON.stringify(inhalt, null, 2)], { type: 'application/json' });
			const url = URL.createObjectURL(blob);
			const a = document.createElement('a');
			a.href = url;
			a.download = `convoyplan-aktivierung-${inhalt.zeit.slice(0, 10)}.json`;
			document.body.appendChild(a);
			a.click();
			a.remove();
			setTimeout(() => URL.revokeObjectURL(url), 60_000);
		} catch (e: unknown) {
			fehler = e instanceof Error ? e.message : 'Aktivierungsdatei konnte nicht erzeugt werden';
		} finally {
			datei = false;
		}
	}

	onMount(laden);
	onDestroy(() => clearTimeout(timer));
</script>

<div class="aktivierung" data-testid="lizenz-aktivierung">
	<span class="titel">Mit Aktivierungscode aktivieren</span>

	{#if stand?.anfrage}
		<div class="zustand {stand.zustand}" data-testid="aktivierung-zustand">
			{#if stand.zustand === 'angefragt'}
				<strong>Angefragt</strong> — Code …{stand.code_ende}, seit {zeit(stand.angefragt)}.
				Die Lizenz kommt in der Regel binnen einer Minute; die Seite muss dafür nicht offen bleiben.
				{#if !stand.offen}
					Die Anfrage ist älter als eine Woche, es wird nicht mehr nachgefragt.
				{/if}
			{:else if stand.zustand === 'aktiviert'}
				<strong>Aktiviert</strong> am {zeit(stand.ausgestellt)} (Code …{stand.code_ende}).
				{#if stand.umgebung}
					Die Lizenz ist gespeichert, gilt aber erst, wenn <code>LICENSE_KEY</code> in der Umgebung
					entfernt oder ersetzt wird.
				{/if}
			{:else if stand.zustand === 'ungueltig'}
				<strong>Lizenz gilt hier nicht.</strong>
			{:else if stand.zustand === 'zurueckgezogen'}
				<strong>Nicht ausgestellt.</strong>
			{/if}
			{#if stand.letzter_fehler}
				<span class="grund" data-testid="aktivierung-fehler">{stand.letzter_fehler}</span>
			{/if}
			{#if stand.zustand !== 'angefragt' || !stand.offen}
				<button class="btn-small" onclick={verwerfen}>Ausblenden</button>
			{/if}
		</div>
	{/if}

	<div class="felder">
		<label>
			<span>Aktivierungscode</span>
			<input
				class="code"
				placeholder="XXXX-XXXX-XXXX-XXXX"
				autocomplete="off"
				spellcheck="false"
				value={code}
				oninput={(e) => {
					code = codeFormatieren(e.currentTarget.value);
					e.currentTarget.value = code;
				}}
				onkeydown={(e) => {
					if (e.key === 'Enter') aktivieren();
				}}
				data-testid="aktivierung-code"
			/>
		</label>
		<label>
			<span>Betreiber</span>
			<input
				placeholder="Name der Organisation"
				maxlength="200"
				bind:value={betreiber}
				oninput={() => (betreiberBearbeitet = true)}
				data-testid="aktivierung-betreiber"
			/>
		</label>
	</div>
	<div class="knoepfe">
		<button
			class="btn-primary"
			onclick={aktivieren}
			disabled={laeuft || !codeVollstaendig || !stand?.lizenzserver}
			data-testid="aktivierung-senden"
		>
			{laeuft ? '…' : 'Aktivieren'}
		</button>
		<button class="btn-small" onclick={dateiHerunterladen} disabled={datei} data-testid="aktivierung-datei">
			{datei ? '…' : 'Aktivierungsdatei herunterladen'}
		</button>
	</div>
	<p class="hinweis">
		Den Code schickt der Hersteller. Mitgesendet werden Instanz-UUID, der öffentliche
		Instanzschlüssel, die Fassung und der Betreiber, wie er oben steht.
		{#if stand && !stand.lizenzserver}
			Hier ist kein Lizenzserver eingestellt (<code>LIZENZSERVER_URL</code>) — nehmen Sie die
			Aktivierungsdatei.
		{:else}
			Ohne Internet: Aktivierungsdatei herunterladen (mit oder ohne Code) und per Mail oder Stick an
			den Hersteller schicken. Die Lizenz kommt als Datei zurück und wird unten eingespielt.
		{/if}
	</p>

	{#if fehler}<p class="fehler" data-testid="aktivierung-fehlerleiste">{fehler}</p>{/if}
</div>

<style>
	.aktivierung {
		margin-top: 1rem;
		padding-top: 0.75rem;
		border-top: 1px solid var(--border);
		display: flex;
		flex-direction: column;
		gap: 0.5rem;
		font-size: var(--text-sm);
	}
	.titel {
		font-weight: 600;
	}
	.zustand {
		padding: 0.45rem 0.6rem;
		border-radius: 4px;
		border: 1px solid var(--border);
		background: var(--surface-2);
		display: flex;
		flex-wrap: wrap;
		gap: 0.25rem 0.5rem;
		align-items: baseline;
	}
	.zustand.aktiviert {
		border-color: rgba(107, 127, 77, 0.5);
	}
	.zustand.ungueltig,
	.zustand.zurueckgezogen {
		border-color: rgba(180, 60, 40, 0.5);
	}
	.grund {
		color: var(--color-primary);
		flex-basis: 100%;
	}
	.felder {
		display: grid;
		grid-template-columns: minmax(12rem, 16rem) 1fr;
		gap: 0.5rem;
	}
	.felder label {
		display: flex;
		flex-direction: column;
		gap: 0.2rem;
	}
	.felder span {
		color: var(--text-muted);
		font-size: var(--text-xs);
		text-transform: uppercase;
		letter-spacing: 0.04em;
	}
	.felder input {
		padding: 0.35rem 0.5rem;
		border: 1px solid var(--border);
		border-radius: 4px;
		background: var(--surface-2);
		color: var(--text);
		font-size: var(--text-sm);
		min-width: 0;
	}
	.code {
		font-family: var(--font-mono, monospace);
		letter-spacing: 0.05em;
	}
	.knoepfe {
		display: flex;
		gap: 0.5rem;
		align-items: center;
		flex-wrap: wrap;
	}
	.btn-small {
		padding: 0.2rem 0.5rem;
		font-size: var(--text-xs);
		border-radius: 3px;
		border: 1px solid var(--border);
		background: var(--surface-2);
		color: var(--text-2);
		cursor: pointer;
	}
	.hinweis {
		color: var(--text-muted);
		font-size: var(--text-xs);
		margin: 0;
	}
	.fehler {
		color: var(--color-primary);
		margin: 0;
	}
	@media (max-width: 600px) {
		.felder {
			grid-template-columns: 1fr;
		}
	}
</style>
