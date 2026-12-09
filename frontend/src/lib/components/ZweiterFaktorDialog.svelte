<script lang="ts">
	/**
	 * „Konto absichern“: Hinweis nach dem Login für Konten ohne zweiten Faktor.
	 *
	 * Ob er fällig ist, sagt der Server (`/api/auth/me` → `zweiter_faktor`,
	 * Regel in `backend/app/services/zweiter_faktor.py`). Eingehängt im
	 * Org-Layout und im Admin-Portal; gezeigt nur, wo `erlaubt()` gilt
	 * (Planung, Org-Admin, Admin) — nie in Tracking-Ansicht, Fahrer- oder
	 * Share-Link, dort schaut jemand im Einsatz drauf.
	 *
	 * Nur „Später erinnern“ stellt am Server für sieben Tage zurück; ✕ und
	 * Escape schließen bloß für diese Seite, sonst wäre Wegklicken dasselbe wie
	 * „Später“. Ein gescheitertes Zurückstellen hält den Dialog nicht fest.
	 *
	 * Läuft das Einführungs-Tutorial (erster Besuch), wartet er, bis es zu ist —
	 * sonst lägen zwei Overlays übereinander, und Escape schlösse beide.
	 *
	 * Stufe 2 (Pflicht je Organisation) wird dieser Dialog ohne „Später“.
	 * Spec: `docs/superpowers/specs/2026-12-09-zweiter-faktor-hinweis-design.md`.
	 */
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { authApi } from '$lib/api';
	import { passkeysVerfuegbar } from '$lib/passkey';
	import { erlaubt } from '$lib/saison/store';
	import { tutorialStore } from '$lib/stores/tutorial';
	import PasskeyVerwaltung from './PasskeyVerwaltung.svelte';
	import TotpEinrichtung from './TotpEinrichtung.svelte';

	let offen = $state(false);
	let passkeyMoeglich = $state(false);
	let wahl = $state<'auswahl' | 'passkey' | 'totp' | 'fertig'>('auswahl');
	let arbeitet = $state(false);

	onMount(async () => {
		if (!erlaubt(page.url.pathname)) return;
		try {
			const me = await authApi.me();
			if (me.zweiter_faktor?.hinweis_faellig === true) {
				passkeyMoeglich = passkeysVerfuegbar();
				offen = true;
			}
		} catch {
			/* ohne Auskunft kein Hinweis — die Seite selbst kümmert sich um die Sitzung */
		}
	});

	function schliessen() {
		offen = false;
	}

	async function spaeter() {
		arbeitet = true;
		try {
			await authApi.zweiterFaktorSpaeter();
		} catch {
			/* nicht festhalten: dann kommt der Hinweis beim nächsten Laden wieder */
		} finally {
			arbeitet = false;
			offen = false;
		}
	}

	function eingerichtet() {
		wahl = 'fertig';
	}

	function onKeydown(e: KeyboardEvent) {
		if (offen && !$tutorialStore && e.key === 'Escape') schliessen();
	}
</script>

<svelte:window onkeydown={onKeydown} />

{#if offen && !$tutorialStore}
	<div class="overlay" role="dialog" aria-modal="true" aria-labelledby="zf-titel">
		<div class="dialog">
			<div class="kopf">
				<h2 id="zf-titel">Konto absichern</h2>
				<button class="x" onclick={schliessen} aria-label="Schließen">✕</button>
			</div>

			<div class="inhalt">
				{#if wahl === 'fertig'}
					<p class="erfolg">Dein Konto ist jetzt abgesichert. Bei der nächsten Anmeldung brauchst du den zweiten Faktor.</p>
				{:else}
					<p>
						Dein Konto ist nur mit einem Passwort geschützt. Mit einem Passkey oder einer
						Authenticator-App kommt niemand hinein, der nur dein Passwort kennt.
					</p>

					{#if wahl === 'auswahl'}
						<div class="wahl">
							{#if passkeyMoeglich}
								<button class="option" onclick={() => (wahl = 'passkey')}>
									<strong>Passkey (empfohlen)</strong>
									<span>Anmelden per Fingerabdruck, Gesicht oder Geräte-PIN — ohne Code abzutippen.</span>
								</button>
							{/if}
							<button class="option" onclick={() => (wahl = 'totp')}>
								<strong>Authenticator-App</strong>
								<span>Ein sechsstelliger Code aus einer App wie Authy, Google Authenticator oder 2FAS.</span>
							</button>
						</div>
					{:else if wahl === 'passkey'}
						<PasskeyVerwaltung onEingerichtet={eingerichtet} />
						<button class="zurueck" onclick={() => (wahl = 'auswahl')}>← Andere Möglichkeit</button>
					{:else if wahl === 'totp'}
						<TotpEinrichtung nurEinrichten onAktiviert={eingerichtet} />
						<button class="zurueck" onclick={() => (wahl = 'auswahl')}>← Andere Möglichkeit</button>
					{/if}
				{/if}
			</div>

			<div class="fuss">
				{#if wahl === 'fertig'}
					<button class="knopf" onclick={schliessen}>Fertig</button>
				{:else}
					<button class="knopf klein" onclick={spaeter} disabled={arbeitet}>Später erinnern</button>
				{/if}
			</div>
		</div>
	</div>
{/if}

<style>
	.overlay {
		position: fixed;
		inset: 0;
		height: 100vh;
		height: 100dvh;
		z-index: 4000;
		display: flex;
		align-items: center;
		justify-content: center;
		padding: 1rem;
		padding-bottom: calc(1rem + env(safe-area-inset-bottom));
		background: rgba(0, 0, 0, 0.5);
	}
	.dialog {
		position: relative;
		background: var(--surface-1, #fff);
		color: var(--text-1);
		border-radius: 10px;
		box-shadow: 0 18px 50px rgba(0, 0, 0, 0.3);
		width: min(520px, 100%);
		max-height: min(90vh, 900px);
		max-height: min(90dvh, 900px);
		display: flex;
		flex-direction: column;
	}
	.kopf {
		display: flex;
		align-items: center;
		justify-content: space-between;
		padding: 1rem 1.15rem;
		border-bottom: 1px solid var(--border);
	}
	.kopf h2 { margin: 0; font-size: var(--text-base); }
	.x {
		background: none;
		border: none;
		cursor: pointer;
		color: var(--text-muted);
		font-size: 1.1rem;
		padding: .2rem .4rem;
	}
	.inhalt {
		padding: 1rem 1.15rem;
		overflow-y: auto;
		display: flex;
		flex-direction: column;
		gap: .8rem;
	}
	.inhalt p { margin: 0; line-height: 1.45; font-size: var(--text-sm); color: var(--text-2); }
	.wahl { display: flex; flex-direction: column; gap: .5rem; }
	.option {
		display: flex;
		flex-direction: column;
		gap: .2rem;
		text-align: left;
		padding: .7rem .8rem;
		border: 1px solid var(--border);
		border-radius: 8px;
		background: var(--surface-2);
		color: var(--text-1);
		cursor: pointer;
		font: inherit;
	}
	.option:hover { border-color: var(--color-primary); }
	.option span { font-size: var(--text-xs); color: var(--text-muted); }
	.zurueck {
		align-self: flex-start;
		background: none;
		border: none;
		padding: 0;
		color: var(--text-muted);
		cursor: pointer;
		font-size: var(--text-sm);
	}
	.inhalt .erfolg { padding: .6rem .7rem; border-radius: 6px; background: rgba(34, 160, 90, .12); color: var(--text-1); }
	.fuss {
		display: flex;
		justify-content: flex-end;
		padding: .8rem 1.15rem;
		border-top: 1px solid var(--border);
	}
	.knopf {
		padding: .45rem .9rem;
		border: none;
		border-radius: 6px;
		background: var(--color-primary);
		color: #fff;
		font-weight: 600;
		font-size: var(--text-sm);
		cursor: pointer;
	}
	.knopf:disabled { opacity: .6; cursor: not-allowed; }
	.knopf.klein { background: transparent; color: var(--text-2); border: 1px solid var(--border); font-weight: 400; }
</style>
