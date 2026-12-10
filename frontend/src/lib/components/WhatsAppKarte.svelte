<script lang="ts">
	/**
	 * Die WhatsApp-Business-Nummer der Organisation, einmal oben im Reiter
	 * Aktionsseiten (Entwurf 2026-12-10, Teil 2).
	 *
	 * Token und App-Secret sieht man genau einmal: beim Eintippen. Danach
	 * werden die Felder geleert, und vom Server kommen nur Nummer, Status und
	 * Webhook-Adresse zurück. Das Prüftoken steht nur direkt nach dem ersten
	 * Einrichten da — wer es verliert, richtet neu ein.
	 */
	import { onMount } from 'svelte';
	import { aktionsseitenWhatsAppApi, type WhatsAppStand } from '$lib/api';

	let { onStand }: { onStand?: (stand: WhatsAppStand) => void } = $props();

	let stand = $state<WhatsAppStand | null>(null);
	let pruefToken = $state<string | null>(null);
	let phoneNumberId = $state('');
	let wabaId = $state('');
	let token = $state('');
	let appSecret = $state('');
	let bearbeiten = $state(false);
	let speichern = $state(false);
	let fehler = $state('');
	let kopiert = $state('');

	const AMPEL: Record<string, { stufe: 'gruen' | 'gelb' | 'rot'; text: string }> = {
		ok: { stufe: 'gruen', text: 'bereit' },
		ungeprueft: { stufe: 'gelb', text: 'noch nicht geprüft' },
		ungueltig: { stufe: 'rot', text: 'WhatsApp lehnt den Zugang ab' }
	};

	function setzen(s: WhatsAppStand) {
		stand = s;
		onStand?.(s);
	}

	async function laden() {
		try {
			setzen(await aktionsseitenWhatsAppApi.stand());
		} catch (e) {
			fehler = e instanceof Error ? e.message : 'Laden fehlgeschlagen';
		}
	}

	onMount(laden);

	async function absenden(e: SubmitEvent) {
		e.preventDefault();
		speichern = true;
		fehler = '';
		try {
			const neu = await aktionsseitenWhatsAppApi.setzen({
				phone_number_id: phoneNumberId.trim(),
				waba_id: wabaId.trim(),
				token: token.trim(),
				app_secret: appSecret.trim()
			});
			// Nur beim ersten Einrichten gefüllt; bei einem Tausch bleibt das alte gültig.
			if (neu.verify_token) pruefToken = neu.verify_token;
			setzen({ ...neu, verify_token: null });
			bearbeiten = false;
		} catch (err) {
			fehler = err instanceof Error ? err.message : 'Speichern fehlgeschlagen';
			// Auch bei einem Fehler wartet die Karte neu auf den Stand (Status „ungültig").
			await laden();
		} finally {
			token = '';
			appSecret = '';
			speichern = false;
		}
	}

	async function entfernen() {
		if (!confirm('WhatsApp trennen?\n\nEs kommen keine Nachrichten mehr an. Verbundene Fahrer, Beiträge und Seiten bleiben; ein neues Einrichten braucht eine neue Webhook-Adresse.'))
			return;
		try {
			await aktionsseitenWhatsAppApi.entfernen();
			pruefToken = null;
			setzen({ eingerichtet: false, aktiv: stand?.aktiv });
		} catch (e) {
			fehler = e instanceof Error ? e.message : 'Trennen fehlgeschlagen';
		}
	}

	async function kopieren(was: string, text: string) {
		try {
			await navigator.clipboard.writeText(text);
			kopiert = was;
		} catch {
			/* Markieren geht auch von Hand (user-select: all). */
		}
	}

	const ampel = $derived(stand?.status ? AMPEL[stand.status] : null);
	const bereit = $derived(
		!!phoneNumberId.trim() && !!wabaId.trim() && token.trim().length >= 20 && appSecret.trim().length >= 8
	);
</script>

<div class="section" data-testid="whatsapp-karte">
	<div class="section-header">
		<strong>WhatsApp für Fotos von unterwegs</strong>
		{#if stand?.eingerichtet && !bearbeiten}
			<div class="kopf-knoepfe">
				<button class="btn-small" onclick={() => (bearbeiten = true)}>Zugang ersetzen</button>
				<button class="btn-small danger" onclick={entfernen}>Trennen</button>
			</div>
		{/if}
	</div>

	{#if fehler}
		<p class="fehler" role="alert">{fehler}</p>
	{/if}

	{#if stand === null}
		<p class="hint">Lade…</p>
	{:else}
		{#if stand.aktiv === false}
			<div class="warnung" data-testid="wa-aus">
				WhatsApp ist auf diesem Server ausgeschaltet (<code>WHATSAPP_ENABLED</code>). Einrichten
				geht, Nachrichten werden aber erst angenommen, wenn der Betreiber es einschaltet.
			</div>
		{/if}

		{#if stand.eingerichtet && !bearbeiten}
			<p class="zeile">
				<span class="ampel {ampel?.stufe ?? 'gelb'}" aria-hidden="true"></span>
				<strong>{stand.anzeige_nummer ?? 'Nummer nicht abrufbar'}</strong>
				· {ampel?.text ?? stand.status}
			</p>
			{#if stand.last_error && stand.status !== 'ok'}
				<p class="hint">WhatsApp sagt: {stand.last_error}</p>
			{/if}

			<p class="hint">In der Meta-App unter <em>WhatsApp → Konfiguration</em> eintragen und das Feld <code>messages</code> abonnieren:</p>
			<dl class="werte">
				<dt>Callback-URL</dt>
				<dd>
					<code class="code" data-testid="wa-webhook-url">{stand.webhook_url}</code>
					<button class="btn-small" onclick={() => kopieren('url', stand!.webhook_url ?? '')}>Kopieren</button>
					{#if kopiert === 'url'}<span class="hint">Kopiert.</span>{/if}
				</dd>
				{#if pruefToken}
					<dt>Verifizierungstoken</dt>
					<dd data-testid="wa-pruefung">
						<code class="code" data-testid="wa-pruefung-token">{pruefToken}</code>
						<button class="btn-small" onclick={() => kopieren('token', pruefToken!)}>Kopieren</button>
						{#if kopiert === 'token'}<span class="hint">Kopiert.</span>{/if}
						<span class="warnung klein">Nur jetzt sichtbar. Wer es verliert, trennt WhatsApp und richtet neu ein.</span>
						<button class="btn-small" onclick={() => (pruefToken = null)}>Fertig</button>
					</dd>
				{/if}
			</dl>
		{:else}
			<ol class="anleitung">
				<li>In <a href="https://developers.facebook.com/apps" target="_blank" rel="noopener noreferrer">Meta for Developers</a> eine App vom Typ <em>Business</em> anlegen und <em>WhatsApp</em> hinzufügen.</li>
				<li>Unter <em>Business-Einstellungen → Systemnutzer</em> einen Systemnutzer anlegen und ein Token ohne Ablauf mit der Berechtigung <code>whatsapp_business_messaging</code> erzeugen.</li>
				<li>Hier eintragen: Telefonnummer-ID, WhatsApp-Business-Konto-ID, Token und das App-Secret (<em>App-Einstellungen → Allgemeines</em>).</li>
				<li>Danach zeigt diese Karte Callback-URL und Verifizierungstoken: in der Meta-App eintragen und das Feld <code>messages</code> abonnieren.</li>
			</ol>
			<form class="zugang" onsubmit={absenden} aria-label="WhatsApp eintragen">
				<label>
					Telefonnummer-ID
					<input type="text" inputmode="numeric" autocomplete="off" bind:value={phoneNumberId} />
				</label>
				<label>
					WhatsApp-Business-Konto-ID
					<input type="text" inputmode="numeric" autocomplete="off" bind:value={wabaId} />
				</label>
				<label>
					Systemnutzer-Token
					<input type="password" autocomplete="off" spellcheck="false" bind:value={token} />
				</label>
				<label>
					App-Secret
					<input type="password" autocomplete="off" spellcheck="false" bind:value={appSecret} />
				</label>
				<p class="hint">Token und App-Secret werden verschlüsselt gespeichert und hier nie wieder angezeigt.</p>
				<div class="knoepfe">
					<button class="btn-primary" type="submit" disabled={speichern || !bereit}>
						{speichern ? 'Prüfe…' : 'Prüfen und speichern'}
					</button>
					{#if stand.eingerichtet}
						<button class="btn-secondary" type="button" onclick={() => ((bearbeiten = false), (token = ''), (appSecret = ''))}>
							Abbrechen
						</button>
					{/if}
				</div>
			</form>
		{/if}
	{/if}
</div>

<style>
	.section { background: var(--surface-1); border: 1px solid var(--border); border-radius: 8px; padding: 1rem; margin-bottom: 1rem; box-shadow: var(--shadow); }
	.section-header { display: flex; justify-content: space-between; align-items: center; gap: .5rem; flex-wrap: wrap; margin-bottom: .5rem; font-size: var(--text-sm); font-weight: 500; color: var(--text-1); }
	.kopf-knoepfe, .knoepfe { display: flex; gap: .4rem; flex-wrap: wrap; }
	.knoepfe { margin-top: .5rem; }
	.hint { color: var(--text-muted); font-size: var(--text-sm); margin: .25rem 0; }
	.zeile { display: flex; align-items: center; gap: .4rem; font-size: var(--text-sm); color: var(--text-1); margin: .25rem 0; flex-wrap: wrap; }
	.ampel { width: .7rem; height: .7rem; border-radius: 50%; display: inline-block; }
	.ampel.gruen { background: #2e7d32; }
	.ampel.gelb { background: #d4a017; }
	.ampel.rot { background: var(--color-primary); }
	.warnung { background: rgba(212,160,23,.12); border: 1px solid rgba(212,160,23,.45); color: var(--text-1); padding: .4rem .6rem; border-radius: 4px; font-size: var(--text-sm); margin: .4rem 0; }
	.warnung.klein { display: inline-block; margin: 0 .4rem; }
	.fehler { color: var(--color-primary); font-size: var(--text-sm); margin: .25rem 0; }
	.anleitung { font-size: var(--text-sm); color: var(--text-1); margin: .25rem 0 .5rem; padding-left: 1.2rem; }
	.werte { font-size: var(--text-sm); color: var(--text-1); margin: .25rem 0; }
	.werte dt { font-weight: 600; margin-top: .4rem; color: var(--text-2); }
	.werte dd { margin: .15rem 0; display: flex; gap: .4rem; flex-wrap: wrap; align-items: center; }
	.code { font-size: var(--text-xs); padding: .1rem .4rem; background: var(--surface-2); border: 1px solid var(--border); border-radius: 4px; user-select: all; word-break: break-all; }
	.zugang label { display: flex; flex-direction: column; gap: .3rem; font-size: var(--text-sm); font-weight: 600; color: var(--text-2); max-width: var(--admin-field, 34rem); margin-bottom: .5rem; }
	.zugang input { padding: .5rem .75rem; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-2); color: var(--text-1); font-size: var(--text-sm); font-weight: 400; font-family: monospace; }
	code { font-size: var(--text-xs); }
	.btn-small { padding: .2rem .5rem; font-size: var(--text-xs); border-radius: 3px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-2); cursor: pointer; }
	.btn-small.danger { border-color: var(--color-primary); color: var(--color-primary); }
	.btn-primary { padding: .5rem 1rem; background: var(--color-primary); color: white; border: none; border-radius: 6px; font-weight: 600; cursor: pointer; font-size: var(--text-sm); }
	.btn-primary:disabled { opacity: .5; cursor: not-allowed; }
	.btn-secondary { padding: .5rem 1rem; background: transparent; color: var(--text-2); border: 1px solid var(--border); border-radius: 6px; font-weight: 600; cursor: pointer; font-size: var(--text-sm); }
</style>
