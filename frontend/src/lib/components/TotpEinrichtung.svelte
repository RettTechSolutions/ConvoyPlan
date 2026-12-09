<script lang="ts">
	/**
	 * TOTP (Authenticator-App): Status, Einrichten mit QR-Code, Deaktivieren.
	 *
	 * Eine Komponente für drei Stellen — Konto-Reiter der Planung, Admin-Portal
	 * und den Dialog „Konto absichern“ (`ZweiterFaktorDialog.svelte`). Früher
	 * stand derselbe Ablauf zweimal im Code. Die Sitzung ergibt sich aus der
	 * Adresse (`$lib/api/client`), wie bei `PasskeyVerwaltung`.
	 *
	 * `nurEinrichten`: kein Weg zum Deaktivieren — im Dialog geht es nur ums
	 * Absichern. `onAktiviert` meldet eine erfolgreiche Einrichtung.
	 */
	import { onMount } from 'svelte';
	import QRCode from 'qrcode';
	import { mfaApi } from '$lib/api';

	let { nurEinrichten = false, onAktiviert }: { nurEinrichten?: boolean; onAktiviert?: () => void } = $props();

	let aktiv = $state(false);
	let geladen = $state(false);
	let schritt = $state<'status' | 'einrichten'>('status');
	let geheimnis = $state('');
	let qr = $state('');
	let code = $state('');
	let arbeitet = $state(false);
	let fehler = $state('');
	let erfolg = $state('');

	onMount(async () => {
		try {
			aktiv = (await mfaApi.status()).mfa_enabled;
		} catch { /* Status unbekannt: wie „nicht aktiv“ anbieten */ }
		geladen = true;
	});

	function melden(text: string) {
		erfolg = text;
		setTimeout(() => { erfolg = ''; }, 4000);
	}

	async function einrichten() {
		arbeitet = true;
		fehler = '';
		try {
			const data = await mfaApi.setup();
			geheimnis = data.secret;
			qr = await QRCode.toDataURL(data.provisioning_uri, { width: 200, margin: 1 });
			schritt = 'einrichten';
		} catch (e: unknown) {
			// Inzwischen anderswo aktiviert (etwa im Dialog „Konto absichern“ über
			// dieser Karte)? Dann ist das kein Fehler, nur ein alter Stand.
			try {
				aktiv = (await mfaApi.status()).mfa_enabled;
			} catch { /* bleibt beim Fehler */ }
			if (!aktiv) fehler = e instanceof Error ? e.message : 'Fehler beim Einrichten';
		} finally {
			arbeitet = false;
		}
	}

	async function bestaetigen() {
		if (code.length < 6) return;
		arbeitet = true;
		fehler = '';
		try {
			await mfaApi.confirm(code);
			aktiv = true;
			schritt = 'status';
			code = '';
			melden('MFA erfolgreich aktiviert.');
			onAktiviert?.();
		} catch (e: unknown) {
			fehler = e instanceof Error ? e.message : 'Ungültiger Code';
		} finally {
			arbeitet = false;
		}
	}

	async function deaktivieren() {
		if (code.length < 6) return;
		arbeitet = true;
		fehler = '';
		try {
			await mfaApi.disable(code);
			aktiv = false;
			code = '';
			melden('MFA deaktiviert.');
		} catch (e: unknown) {
			fehler = e instanceof Error ? e.message : 'Ungültiger Code';
		} finally {
			arbeitet = false;
		}
	}

	function abbrechen() {
		schritt = 'status';
		code = '';
	}
</script>

<div class="totp" data-testid="totp-einrichtung">
	{#if fehler}
		<p class="fehler" role="alert">{fehler}</p>
	{/if}
	{#if erfolg}
		<p class="erfolg">{erfolg}</p>
	{/if}

	{#if schritt === 'status'}
		{#if geladen}
			<p class="status">
				<span>Status:</span>
				{#if aktiv}
					<span class="marke ok">Aktiv ✓</span>
				{:else}
					<span class="marke">Nicht aktiv</span>
				{/if}
			</p>
		{/if}

		{#if aktiv}
			{#if !nurEinrichten}
				<p class="hint">MFA ist aktiv. Zum Deaktivieren bitte den aktuellen Code aus deiner Authenticator-App eingeben:</p>
				<div class="zeile">
					<input
						class="code"
						type="text"
						inputmode="numeric"
						maxlength="6"
						placeholder="000000"
						aria-label="Code aus der Authenticator-App"
						autocomplete="one-time-code"
						bind:value={code}
					/>
					<button class="knopf gefahr" onclick={deaktivieren} disabled={arbeitet || code.length < 6}>
						{arbeitet ? '…' : 'Deaktivieren'}
					</button>
				</div>
			{/if}
		{:else if geladen}
			<p class="hint">Eine Authenticator-App (z. B. Authy, Google Authenticator, 2FAS) erzeugt bei jeder Anmeldung einen Code — ohne ihn hilft ein erbeutetes Passwort nicht.</p>
			<button class="knopf" onclick={einrichten} disabled={arbeitet}>
				{arbeitet ? '…' : 'MFA einrichten'}
			</button>
		{/if}
	{:else}
		<p class="hint">Scanne den QR-Code mit deiner Authenticator-App oder gib das Geheimnis von Hand ein.</p>
		{#if qr}
			<img class="qr" src={qr} alt="QR-Code für die Authenticator-App" />
		{/if}
		<code class="geheimnis">{geheimnis}</code>
		<p class="hint">Danach den angezeigten Code eingeben, um MFA zu aktivieren:</p>
		<div class="zeile">
			<input
				class="code"
				type="text"
				inputmode="numeric"
				maxlength="6"
				placeholder="000000"
				aria-label="Code aus der Authenticator-App"
				autocomplete="one-time-code"
				bind:value={code}
			/>
			<button class="knopf" onclick={bestaetigen} disabled={arbeitet || code.length < 6}>
				{arbeitet ? '…' : 'Bestätigen'}
			</button>
			<button class="knopf klein" onclick={abbrechen} disabled={arbeitet}>Abbrechen</button>
		</div>
	{/if}
</div>

<style>
	.totp { display: flex; flex-direction: column; gap: .6rem; }
	.hint { margin: 0; font-size: var(--text-sm); color: var(--text-2); line-height: 1.4; }
	.status { margin: 0; display: flex; gap: .4rem; align-items: center; font-size: var(--text-sm); color: var(--text-2); }
	.marke {
		padding: .1rem .5rem;
		border-radius: 999px;
		font-size: var(--text-xs);
		background: rgba(226, 160, 40, .15);
		color: var(--text-1);
	}
	.marke.ok { background: rgba(34, 160, 90, .15); }
	.fehler, .erfolg { margin: 0; padding: .45rem .6rem; border-radius: 6px; font-size: var(--text-sm); }
	.fehler { background: rgba(226, 61, 40, .12); color: var(--color-primary); }
	.erfolg { background: rgba(34, 160, 90, .12); color: var(--text-1); }
	.qr { display: block; margin: 0 auto; background: #fff; padding: .5rem; border-radius: 6px; max-width: 200px; }
	.geheimnis {
		word-break: break-all;
		font-family: monospace;
		font-size: var(--text-xs);
		background: var(--surface-2);
		padding: .5rem;
		border-radius: 4px;
		color: var(--text-1);
	}
	.zeile { display: flex; gap: .4rem; align-items: center; flex-wrap: wrap; }
	.code {
		flex: 1;
		min-width: 7rem;
		padding: .4rem .6rem;
		border: 1px solid var(--border);
		border-radius: 6px;
		background: var(--surface-2);
		color: var(--text-1);
		font-size: var(--text-base);
		letter-spacing: .2em;
		text-align: center;
	}
	.code:focus { outline: none; border-color: var(--color-primary); }
	.knopf {
		align-self: flex-start;
		padding: .45rem .9rem;
		border: none;
		border-radius: 6px;
		background: var(--color-primary);
		color: #fff;
		font-weight: 600;
		font-size: var(--text-sm);
		cursor: pointer;
	}
	.knopf:hover:not(:disabled) { background: var(--color-primary-hover); }
	.knopf:disabled { opacity: .6; cursor: not-allowed; }
	.knopf.klein { background: transparent; color: var(--text-2); border: 1px solid var(--border); font-weight: 400; }
	.knopf.gefahr { background: transparent; color: var(--color-primary); border: 1px solid var(--color-primary); }
</style>
