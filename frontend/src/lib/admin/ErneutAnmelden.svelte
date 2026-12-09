<!--
	Erneut anmelden vor Eingriffen, die Daten aus dem Haus bringen oder den Sicherungsort
	wechseln (POST /api/admin/sicherung/bestaetigen). Wiederverwendbar für jeden Assistenten:
	die Komponente meldet nur das Token; wohin es geht, entscheidet der Aufrufer.
	Das Token lebt ausschließlich im Zustand des Aufrufers — nie in Storage.
-->
<script lang="ts">
	import { sicherungApi } from '$lib/api';
	import { passkeyAnmelden, passkeysVerfuegbar, istAbbruch, type AnmeldeOptionenJSON } from '$lib/passkey';
	import { fehlerGrund, fehlerText } from './sicherung';

	let { onBestaetigt, onAbbrechen }: {
		onBestaetigt: (token: string, gueltigBis: string) => void;
		onAbbrechen: () => void;
	} = $props();

	let passwort = $state('');
	let code = $state('');
	let codeNoetig = $state(false);
	let fehler = $state('');
	let laeuft = $state(false);

	async function mitPasswort(e: Event) {
		e.preventDefault();
		fehler = '';
		laeuft = true;
		try {
			const a = await sicherungApi.bestaetigen(codeNoetig ? { passwort, code } : { passwort });
			passwort = '';
			code = '';
			onBestaetigt(a.bestaetigung, a.gueltig_bis);
		} catch (err: unknown) {
			if (fehlerGrund(err) === 'code_noetig') {
				codeNoetig = true;
				fehler = '';
			} else {
				fehler = fehlerText(err, 'Die Anmeldung wurde abgelehnt.');
			}
		} finally {
			laeuft = false;
		}
	}

	async function mitPasskey() {
		fehler = '';
		laeuft = true;
		try {
			const { challenge_id, options } = await sicherungApi.bestaetigenPasskey();
			const credential = await passkeyAnmelden(options as unknown as AnmeldeOptionenJSON);
			const a = await sicherungApi.bestaetigen({ challenge_id, credential });
			onBestaetigt(a.bestaetigung, a.gueltig_bis);
		} catch (err: unknown) {
			if (!istAbbruch(err)) fehler = fehlerText(err, 'Die Anmeldung mit Passkey ist fehlgeschlagen.');
		} finally {
			laeuft = false;
		}
	}
</script>

<form class="erneut" onsubmit={mitPasswort} data-testid="erneut-anmelden">
	<p class="hint">Zur Sicherheit bitte erneut anmelden.</p>
	<label class="feld">
		<span>Passwort</span>
		<input type="password" bind:value={passwort} autocomplete="current-password" data-testid="erneut-passwort" />
	</label>
	{#if codeNoetig}
		<label class="feld">
			<span>Code aus der Authenticator-App</span>
			<input type="text" bind:value={code} inputmode="numeric" autocomplete="one-time-code" data-testid="erneut-code" />
		</label>
	{/if}
	{#if fehler}<p class="fehler" role="alert">{fehler}</p>{/if}
	<div class="knoepfe">
		<button type="submit" class="btn-small" disabled={laeuft || !passwort || (codeNoetig && !code)}>Bestätigen</button>
		{#if passkeysVerfuegbar()}
			<button type="button" class="btn-small" onclick={mitPasskey} disabled={laeuft}>Mit Passkey</button>
		{/if}
		<button type="button" class="btn-small" onclick={onAbbrechen}>Abbrechen</button>
	</div>
</form>

<style>
	.erneut { border: 1px solid var(--border); border-radius: 6px; padding: .75rem; margin: .5rem 0; background: var(--surface-2); font-size: var(--text-sm); color: var(--text-1); }
	.feld { display: flex; flex-direction: column; gap: .25rem; margin: .5rem 0; }
	.feld input { padding: .3rem .5rem; border: 1px solid var(--border); border-radius: 3px; background: var(--surface-1); color: var(--text-1); }
	.knoepfe { display: flex; flex-wrap: wrap; gap: .5rem; margin-top: .5rem; }
	.btn-small { padding: .2rem .5rem; font-size: var(--text-xs); border-radius: 3px; border: 1px solid var(--border); background: var(--surface-1); color: var(--text-2); cursor: pointer; }
	.btn-small:disabled { opacity: .5; cursor: default; }
	.hint { color: var(--text-muted); }
	.fehler { color: var(--color-primary); }
</style>
