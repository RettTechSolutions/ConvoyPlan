<script lang="ts">
	/**
	 * Route ohne Verbindung: welcher Punkt, welche Sperre, und was jetzt.
	 *
	 * Die Diagnose kommt vom Backend (`routing.diagnose`, `services/zufahrt.py`)
	 * in der 422 von `POST …/calculate-route`. Je unerreichbarem Punkt drei Wege:
	 * die Sperre zeigen, den Punkt an die nächste erreichbare Stelle verschieben,
	 * oder — mit Sondergenehmigung — eine Ausnahme setzen. Die Ausnahme gibt nur
	 * die kürzeste Zufahrt frei, hinein und auf demselben Weg hinaus; Höhe und
	 * Kartengebiet kennen keine (`ausnahme_moeglich`).
	 *
	 * Die Ausnahme fragt einmal nach: wer sie setzt, bestätigt, dass eine
	 * Genehmigung vorliegt oder die Beschilderung vor Ort die Zufahrt erlaubt.
	 */
	import type { ZufahrtDiagnose, ZufahrtPunkt } from '$lib/api';

	let {
		diagnose,
		arbeitet = false,
		darfAendern = true,
		onZeigen,
		onVerschieben,
		onAusnahme,
		onSchliessen,
	}: {
		diagnose: ZufahrtDiagnose;
		/** Läuft gerade Verschieben oder Ausnahme samt Neuberechnung? */
		arbeitet?: boolean;
		/** Beobachter sehen die Diagnose, ändern aber nichts. */
		darfAendern?: boolean;
		onZeigen: (lat: number, lon: number) => void;
		onVerschieben: (punkt: ZufahrtPunkt) => void;
		onAusnahme: (punkt: ZufahrtPunkt) => void;
		onSchliessen: () => void;
	} = $props();

	// Welcher Punkt gerade die Rückfrage zur Ausnahme zeigt.
	let frage = $state<number | null>(null);
</script>

<section class="kv" role="alert" aria-label="Keine Route gefunden">
	<div class="kv-kopf">
		<strong>Keine Route gefunden</strong>
		<button class="kv-zu" aria-label="Schließen" onclick={onSchliessen}>✕</button>
	</div>

	{#each diagnose.punkte as punkt, i}
		<div class="kv-punkt" data-testid="kv-punkt">
			<p>{punkt.text}</p>
			{#if punkt.ausnahme_gesetzt}
				<p class="kv-hinweis">
					Für diesen Punkt ist bereits eine Ausnahme gesetzt — sie reicht nicht, weil eine
					Sperre im Weg liegt, die keine Ausnahme kennt.
				</p>
			{/if}
			<div class="kv-knoepfe">
				{#if punkt.stelle}
					<button class="btn-small" onclick={() => onZeigen(punkt.stelle!.lat, punkt.stelle!.lon)}>
						📍 Sperre zeigen
					</button>
				{/if}
				{#if darfAendern && punkt.vorschlag}
					<button class="btn-small" disabled={arbeitet} onclick={() => onVerschieben(punkt)}>
						↦ {punkt.art === 'wegpunkt' ? 'Wegpunkt' : punkt.art === 'start' ? 'Start' : 'Ziel'} an erreichbare Stelle verschieben
					</button>
				{/if}
				{#if darfAendern && punkt.ausnahme_moeglich && !punkt.ausnahme_gesetzt}
					<button
						class="btn-small kv-ausnahme"
						disabled={arbeitet}
						aria-expanded={frage === i}
						onclick={() => (frage = frage === i ? null : i)}
					>
						Ausnahme (Sondergenehmigung)…
					</button>
				{/if}
			</div>
			{#if frage === i}
				<div class="kv-frage" data-testid="kv-frage">
					<p>
						Nur setzen, wenn eine Sondergenehmigung vorliegt oder die Beschilderung vor Ort die
						Zufahrt erlaubt. Der Punkt wird dann auf dem <strong>kürzesten Weg</strong> angefahren
						und auf <strong>demselben Weg</strong> wieder verlassen; alle anderen Sperren gelten
						weiter. Die Ausnahme steht im Protokoll.
					</p>
					<div class="kv-knoepfe">
						<button
							class="btn-small kv-bestaetigen"
							disabled={arbeitet}
							onclick={() => {
								frage = null;
								onAusnahme(punkt);
							}}
						>
							Ausnahme setzen und neu berechnen
						</button>
						<button class="btn-small" onclick={() => (frage = null)}>Abbrechen</button>
					</div>
				</div>
			{/if}
		</div>
	{/each}

	{#each diagnose.abschnitte as abschnitt}
		<div class="kv-punkt" data-testid="kv-abschnitt">
			<p>{abschnitt.text}</p>
			{#if abschnitt.stelle}
				<div class="kv-knoepfe">
					<button class="btn-small" onclick={() => onZeigen(abschnitt.stelle!.lat, abschnitt.stelle!.lon)}>
						📍 Sperre zeigen
					</button>
				</div>
			{/if}
		</div>
	{/each}
</section>

<style>
	.kv {
		background: var(--color-danger, #c0392b);
		color: #fff;
		padding: 0.6rem 0.75rem;
		display: flex;
		flex-direction: column;
		gap: 0.5rem;
	}
	.kv-kopf {
		display: flex;
		justify-content: space-between;
		align-items: center;
	}
	.kv-zu {
		background: none;
		border: none;
		color: inherit;
		font-size: 1rem;
		cursor: pointer;
	}
	.kv-punkt p {
		margin: 0 0 0.35rem;
		line-height: 1.35;
	}
	.kv-hinweis {
		font-size: 0.85rem;
		opacity: 0.9;
	}
	.kv-knoepfe {
		display: flex;
		flex-wrap: wrap;
		gap: 0.4rem;
	}
	.kv-knoepfe :global(.btn-small) {
		background: rgba(0, 0, 0, 0.25);
		color: #fff;
		border: 1px solid rgba(255, 255, 255, 0.5);
		border-radius: 4px;
		padding: 0.3rem 0.6rem;
		cursor: pointer;
	}
	.kv-frage {
		margin-top: 0.4rem;
		padding: 0.5rem;
		border-radius: 6px;
		background: rgba(0, 0, 0, 0.25);
		font-size: 0.9rem;
	}
	.kv-knoepfe :global(.kv-bestaetigen) {
		background: #fff;
		color: var(--color-danger, #c0392b);
		font-weight: 600;
	}
</style>
