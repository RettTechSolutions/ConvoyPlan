<!--
	Meldung an den Lizenzserver (backend/app/services/lizenz_meldung_lauf.py).

	Die Zusage an den Betreiber steht im Ausklapper „Was gemeldet wird“: Er zeigt
	die Nutzlast, die zuletzt wirklich hinausging — nicht eine Beschreibung davon.
	frontend/e2e/lizenz-meldung.spec.ts hält das fest.
-->
<script lang="ts">
	import { onMount } from 'svelte';
	import { licenseApi, type LizenzMeldung } from '$lib/api';

	let { onLizenzGeaendert }: { onLizenzGeaendert?: () => void } = $props();

	let stand = $state<LizenzMeldung | null>(null);
	let fehler = $state('');
	let meldung = $state('');
	let laeuft = $state(false);
	let datei = $state(false);

	const nutzlast = $derived(stand?.letzte_nutzlast ?? stand?.vorschau ?? null);
	const gesendet = $derived(Boolean(stand?.letzte_nutzlast));

	function zeit(iso: string | null | undefined): string {
		if (!iso) return '—';
		const d = new Date(iso);
		return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('de-DE', { dateStyle: 'medium', timeStyle: 'short' });
	}

	async function laden() {
		fehler = '';
		try {
			stand = await licenseApi.meldung();
		} catch {
			fehler = 'Stand der Meldung konnte nicht geladen werden';
		}
	}

	async function jetzt() {
		laeuft = true;
		fehler = '';
		meldung = '';
		try {
			const vorher = stand?.letzte_nutzlast?.demo_modus;
			const antwort = await licenseApi.jetztMelden();
			stand = antwort;
			meldung = antwort.ok ? 'Gemeldet.' : '';
			if (!antwort.ok) fehler = antwort.fehler ?? 'Meldung gescheitert';
			if (vorher !== undefined && antwort.vorschau.demo_modus !== vorher) onLizenzGeaendert?.();
		} catch (e: unknown) {
			fehler = e instanceof Error ? e.message : 'Meldung gescheitert';
		} finally {
			laeuft = false;
		}
	}

	async function herunterladen() {
		datei = true;
		fehler = '';
		try {
			await licenseApi.meldedatei();
			await laden();
		} catch (e: unknown) {
			fehler = e instanceof Error ? e.message : 'Meldedatei konnte nicht erzeugt werden';
		} finally {
			datei = false;
		}
	}

	onMount(laden);
</script>

<div class="meldung" data-testid="lizenz-meldung">
	<div class="kopf">
		<span class="titel">Meldung an den Lizenzserver</span>
		{#if stand}
			{#if stand.aktiv}
				<span class="badge an" data-testid="meldung-zustand">aktiv</span>
			{:else if !stand.lizenzserver}
				<span class="badge aus" data-testid="meldung-zustand">kein Lizenzserver eingestellt</span>
			{:else}
				<span class="badge aus" data-testid="meldung-zustand">abgeschaltet</span>
			{/if}
		{/if}
	</div>

	{#if stand}
		<dl class="zeilen">
			{#if stand.lizenzserver}
				<dt>Lizenzserver</dt>
				<dd><code>{stand.lizenzserver}</code></dd>
			{/if}
			<dt>Zuletzt gemeldet</dt>
			<dd data-testid="meldung-erfolg">{zeit(stand.letzter_erfolg)}</dd>
			{#if stand.letzter_fehler}
				<dt>Letzter Versuch</dt>
				<dd class="warn" data-testid="meldung-fehler">{zeit(stand.letzter_versuch)} — {stand.letzter_fehler}</dd>
			{/if}
			{#if stand.aktiv && stand.naechste}
				<dt>Nächste Meldung</dt>
				<dd>{zeit(stand.naechste)}</dd>
			{/if}
			{#if stand.letzte_meldedatei}
				<dt>Letzte Meldedatei</dt>
				<dd>{zeit(stand.letzte_meldedatei)}</dd>
			{/if}
		</dl>

		{#if stand.geprueft === false}
			<p class="hinweis">
				Der Lizenzserver hat die Meldung angenommen. Seine Antwort lässt sich mit dieser
				Fassung noch nicht prüfen und bleibt deshalb ohne Wirkung.
			</p>
		{/if}
		{#if stand.lizenz_neu_umgebung}
			<p class="hinweis warn">
				Der Lizenzserver hat einen neuen Schlüssel geliefert. Er liegt gespeichert vor, gilt aber
				erst, wenn <code>LICENSE_KEY</code> in der Umgebung entfernt oder ersetzt wird.
			</p>
		{/if}
		{#each stand.hinweise as h (h.id + h.text)}
			<p class="vom-server {h.stufe}" data-testid="meldung-hinweis">{h.text}</p>
		{/each}

		<p class="hinweis">
			Ist die Instanz online, meldet sie dem Hersteller Fassung, Lizenz und Zahlen je
			Organisation — keine Personen, keine Positionen, keine Konvoi- oder Ortsnamen. Ohne
			Verbindung läuft sie unverändert weiter; die Meldung lässt sich dann als Datei schicken.
			{#if stand.abschaltbar}
				Ohne Lizenz lässt sich die Meldung mit <code>LIZENZ_MELDUNG=false</code> abschalten.
			{:else}
				Mit Lizenz gehört die Meldung zum Vertrag.
			{/if}
		</p>

		<div class="knoepfe">
			{#if stand.aktiv}
				<button class="btn-small" onclick={jetzt} disabled={laeuft} data-testid="meldung-jetzt">
					{laeuft ? 'Meldet …' : 'Jetzt melden'}
				</button>
			{/if}
			<button class="btn-small" onclick={herunterladen} disabled={datei} data-testid="meldung-datei">
				{datei ? '…' : 'Meldedatei herunterladen'}
			</button>
			{#if meldung}<span class="ok">{meldung}</span>{/if}
		</div>

		{#if nutzlast}
			<details class="nutzlast">
				<summary>Was gemeldet wird</summary>
				<p class="hinweis">
					{gesendet
						? 'Genau das ging zuletzt an den Lizenzserver:'
						: 'Noch nichts gemeldet. So sähe die nächste Meldung aus:'}
				</p>
				<pre data-testid="meldung-nutzlast">{JSON.stringify(nutzlast, null, 2)}</pre>
			</details>
		{/if}
	{/if}

	{#if fehler}<p class="fehler" data-testid="meldung-fehlerleiste">{fehler}</p>{/if}
</div>

<style>
	.meldung {
		margin-top: 1rem;
		padding-top: 0.75rem;
		border-top: 1px solid var(--border);
		display: flex;
		flex-direction: column;
		gap: 0.5rem;
		font-size: var(--text-sm);
	}
	.kopf {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		flex-wrap: wrap;
	}
	.titel {
		font-weight: 600;
	}
	.badge {
		font-size: var(--text-xs);
		padding: 0.1rem 0.45rem;
		border-radius: 3px;
	}
	.badge.an {
		background: rgba(107, 127, 77, 0.2);
		color: var(--hinweis-gruen);
		border: 1px solid rgba(107, 127, 77, 0.4);
	}
	.badge.aus {
		background: var(--surface-2);
		color: var(--text-muted);
		border: 1px solid var(--border);
	}
	.zeilen {
		display: grid;
		grid-template-columns: 150px 1fr;
		gap: 0.35rem 0.75rem;
		margin: 0;
	}
	.zeilen dt {
		color: var(--text-muted);
		font-size: var(--text-xs);
		text-transform: uppercase;
		letter-spacing: 0.04em;
	}
	.zeilen dd {
		margin: 0;
		overflow-wrap: anywhere;
	}
	.warn {
		color: var(--hinweis-rot);
	}
	.hinweis {
		color: var(--text-muted);
		font-size: var(--text-xs);
		margin: 0;
	}
	.vom-server {
		margin: 0;
		padding: 0.4rem 0.6rem;
		border-radius: 4px;
		border: 1px solid var(--border);
		background: var(--surface-2);
	}
	.vom-server.warnung,
	.vom-server.dringend {
		border-color: rgba(180, 60, 40, 0.4);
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
	.ok {
		color: var(--hinweis-gruen);
		font-size: var(--text-xs);
	}
	.fehler {
		color: var(--hinweis-rot);
		margin: 0;
	}
	.nutzlast summary {
		cursor: pointer;
		color: var(--text-2);
	}
	.nutzlast pre {
		max-height: 24rem;
		overflow: auto;
		font-size: var(--text-xs);
		background: var(--surface-2);
		border: 1px solid var(--border);
		border-radius: 4px;
		padding: 0.5rem;
		margin: 0.35rem 0 0;
	}
	@media (max-width: 600px) {
		.zeilen {
			grid-template-columns: 1fr;
			gap: 0.1rem;
		}
		.zeilen dd {
			margin-bottom: 0.35rem;
		}
	}
</style>
