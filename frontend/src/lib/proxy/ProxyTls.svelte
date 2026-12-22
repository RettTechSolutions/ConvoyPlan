<!--
	TLS-Modus des Reverse Proxy, nach der Ersteinrichtung änderbar
	(backend/app/services/proxy_tls.py).

	Zeigt neben der Einstellung, was Caddy gerade *ausliefert*: Eingestellt
	Let's Encrypt, ausgeliefert die interne CA — das war der Zustand, der erst
	beim nächsten Update zum Ausfall wurde (gemeldet 2026-12-07).
	frontend/e2e/proxy-tls-im-admin.spec.ts hält die Zusagen fest.
-->
<script lang="ts">
	import { proxyTlsApi, type ProxyTlsStand, type TlsModus } from '$lib/api';

	let {
		stand = $bindable(null),
		onNeuLaden
	}: { stand: ProxyTlsStand | null; onNeuLaden: () => void } = $props();

	const BEZEICHNUNG: Record<TlsModus, string> = {
		letsencrypt: "Let's Encrypt",
		internal: 'Interne Zertifizierungsstelle (Caddy)',
		custom: 'Eigenes Zertifikat'
	};

	let auswahl = $state<TlsModus | null>(null);
	let certPem = $state('');
	let keyPem = $state('');
	let laeuft = $state(false);
	let fehler = $state('');
	let meldung = $state('');

	const gewaehlt = $derived<TlsModus | null>(auswahl ?? stand?.modus ?? null);
	const geaendert = $derived(
		gewaehlt !== null && (gewaehlt !== stand?.modus || (gewaehlt === 'custom' && certPem.trim() !== ''))
	);

	function datum(iso: string): string {
		const d = new Date(iso);
		return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString('de-DE', { dateStyle: 'medium' });
	}

	async function datei(e: Event, ziel: 'cert' | 'key') {
		const f = (e.currentTarget as HTMLInputElement).files?.[0];
		if (!f) return;
		const text = await f.text();
		if (ziel === 'cert') certPem = text;
		else keyPem = text;
	}

	async function uebernehmen() {
		if (!gewaehlt) return;
		if (
			gewaehlt === 'letsencrypt' &&
			!confirm(
				"Let's Encrypt braucht eine Domain, die aus dem Internet über Port 80 und 443 erreichbar ist. " +
					'Sonst gibt es nach dem nächsten Neustart des Proxy kein Zertifikat und das Portal ist nicht erreichbar. Fortfahren?'
			)
		)
			return;
		laeuft = true;
		fehler = '';
		meldung = '';
		try {
			const antwort = await proxyTlsApi.setzen(gewaehlt, certPem, keyPem);
			stand = antwort;
			meldung = antwort.meldung ?? '';
			if (antwort.dauerhaft === false) {
				fehler = meldung;
				meldung = '';
			}
			auswahl = null;
			certPem = '';
			keyPem = '';
		} catch (e: unknown) {
			fehler = e instanceof Error ? e.message : 'Der TLS-Modus ließ sich nicht ändern';
		} finally {
			laeuft = false;
		}
	}
</script>

<div class="proxy-tls" data-testid="proxy-tls">
	{#if !stand}
		<p class="hint">Lade…</p>
	{:else}
		<dl class="zeilen">
			<dt>Domain</dt>
			<dd><code>{stand.domain ?? '—'}</code></dd>
			<dt>Eingestellt</dt>
			<dd data-testid="tls-eingestellt">{stand.modus ? BEZEICHNUNG[stand.modus] : '—'}</dd>
			<dt>Ausgeliefert</dt>
			<dd data-testid="tls-ausgeliefert">
				{#if stand.ausgeliefert}
					{stand.ausgeliefert.aussteller}, gültig bis {datum(stand.ausgeliefert.gueltig_bis)}
				{:else}
					nicht feststellbar
				{/if}
			</dd>
		</dl>

		{#each stand.hinweise as h (h)}
			<p class="warn" data-testid="tls-hinweis">{h}</p>
		{/each}

		{#if stand.modus}
			<fieldset class="modi">
				<legend>TLS-Modus</legend>
				{#each Object.keys(BEZEICHNUNG) as m (m)}
					<label>
						<input
							type="radio"
							name="tls-modus"
							value={m}
							checked={gewaehlt === m}
							onchange={() => (auswahl = m as TlsModus)}
						/>
						{BEZEICHNUNG[m as TlsModus]}
					</label>
				{/each}
			</fieldset>
			{#if gewaehlt === 'internal'}
				<p class="hint">
					Für Server, die aus dem Internet nicht erreichbar sind. Die Browser müssen der Wurzel der
					internen CA vertrauen (Wiki: „HTTPS im internen Netz").
				</p>
			{:else if gewaehlt === 'letsencrypt'}
				<p class="hint">Nur, wenn die Domain aus dem Internet über Port 80 und 443 erreichbar ist.</p>
			{:else if gewaehlt === 'custom'}
				<div class="pem">
					<label>
						Zertifikat (PEM, mit Zwischenzertifikaten)
						<input type="file" accept=".pem,.crt,.cer" onchange={(e) => datei(e, 'cert')} />
					</label>
					<textarea bind:value={certPem} rows="3" placeholder="-----BEGIN CERTIFICATE-----" aria-label="Zertifikat"
					></textarea>
					<label>
						Schlüssel (PEM, unverschlüsselt)
						<input type="file" accept=".pem,.key" onchange={(e) => datei(e, 'key')} />
					</label>
					<textarea bind:value={keyPem} rows="3" placeholder="-----BEGIN PRIVATE KEY-----" aria-label="Schlüssel"
					></textarea>
					{#if stand.eigenes_zertifikat}
						<p class="hint">Leer lassen, um das hinterlegte Zertifikat weiter zu verwenden.</p>
					{/if}
				</div>
			{/if}
			<div class="knoepfe">
				<button class="btn-small" onclick={uebernehmen} disabled={!geaendert || laeuft}>
					{laeuft ? 'Einen Moment …' : 'Übernehmen'}
				</button>
				<button class="btn-small" onclick={onNeuLaden} disabled={laeuft} aria-label="Neu laden">↺</button>
			</div>
		{/if}
	{/if}

	{#if meldung}<p class="ok" data-testid="tls-meldung">{meldung}</p>{/if}
	{#if fehler}<p class="fehler" data-testid="tls-fehler">{fehler}</p>{/if}
</div>

<style>
	.proxy-tls {
		display: flex;
		flex-direction: column;
		gap: 0.5rem;
		font-size: var(--text-sm);
	}
	.zeilen {
		display: grid;
		grid-template-columns: 110px 1fr;
		gap: 0.35rem 0.75rem;
		margin: 0;
	}
	.zeilen dt {
		color: var(--text-muted);
	}
	.zeilen dd {
		margin: 0;
		overflow-wrap: anywhere;
	}
	.modi {
		border: none;
		padding: 0;
		margin: 0;
		display: flex;
		flex-wrap: wrap;
		gap: 0.5rem 1.25rem;
	}
	.modi legend {
		font-weight: 600;
		margin-bottom: 0.35rem;
	}
	.pem {
		display: flex;
		flex-direction: column;
		gap: 0.35rem;
	}
	.pem textarea {
		font-family: monospace;
		font-size: var(--text-xs);
	}
	.knoepfe {
		display: flex;
		gap: 0.5rem;
	}
	.hint {
		color: var(--text-muted);
		margin: 0;
	}
	.warn {
		margin: 0;
		padding: 0.4rem 0.6rem;
		border-left: 3px solid var(--color-warning, #d9a400);
		background: rgba(217, 164, 0, 0.08);
	}
	.ok {
		margin: 0;
		color: var(--hinweis-gruen);
	}
	.fehler {
		margin: 0;
		color: var(--hinweis-rot);
	}
</style>
