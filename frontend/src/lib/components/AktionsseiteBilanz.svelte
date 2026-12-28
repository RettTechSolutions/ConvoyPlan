<script lang="ts">
	/**
	 * Abschnitt „Bilanz nach der Rückkehr" in einer Aktionsseiten-Karte (Spec
	 * 2026-12-26): ConvoyPlan rechnet einen Vorschlag, der Admin korrigiert,
	 * ergänzt eigene Zahlen, wählt Fotos und veröffentlicht. Danach zeigt die
	 * Aktionsseite die Bilanz statt des Live-Stands.
	 *
	 * Geladen wird erst beim Aufklappen: Der Vorschlag rechnet über die ganze
	 * Fahrt und holt die Länderumrisse.
	 */
	import { aktionsseitenApi, aktionsseitenTelegramApi, type Aktionsseite, type AktionsseiteBilanz } from '$lib/api';
	import { geschuetztesBild } from '$lib/geschuetztesBild';

	let { seite }: { seite: Aktionsseite } = $props();

	const ZAHLEN_MAX = 6;
	const QUELLE: Record<AktionsseiteBilanz['konvois'][number]['km_quelle'], string> = {
		verlauf: 'aus dem Positionsverlauf',
		fahrt: 'aus der Fahrtaufzeichnung',
		gespeichert: 'veröffentlichter Stand',
		keine: 'keine Positionen, bitte eintragen'
	};

	let stand = $state<AktionsseiteBilanz | null>(null);
	let laedt = $state(false);
	let sendet = $state(false);
	let fehler = $state('');
	/** Nach einer Änderung hier gilt der eigene Stand, vorher der aus der Liste. */
	let veroeffentlicht = $state<string | null | undefined>(undefined);
	const seit = $derived(veroeffentlicht === undefined ? seite.bilanz_freigegeben_at : veroeffentlicht);

	let konvois = $state<{ id: string; name: string; km: number | null; quelle: string; fahrzeuge: number; lkw: number; anteil: number; laender: string }[]>([]);
	let zahlen = $state<{ wert: string; bezeichnung: string }[]>([]);
	let tage = $state<number | null>(0);
	let dank = $state('');
	let gewaehlt = $state<Record<string, boolean>>({});

	const vorschaubild = geschuetztesBild((id) => aktionsseitenTelegramApi.bild(seite.id, id, 'klein'));
	const datum = (iso: string) => new Date(iso).toLocaleDateString('de-DE', { timeZone: 'Europe/Berlin' });
	const text = (e: unknown, sonst: string) => (e instanceof Error ? e.message : sonst);

	function liste(laender: string): string[] {
		return laender.split(',').map((l) => l.trim()).filter(Boolean);
	}

	const summe = $derived({
		km: konvois.reduce((s, k) => s + (k.km ?? 0) * k.anteil, 0),
		lkw: konvois.reduce((s, k) => s + k.lkw, 0),
		laender: new Set(konvois.flatMap((k) => liste(k.laender))).size
	});
	const vollstaendig = $derived(
		tage !== null &&
			konvois.every((k) => k.km !== null) &&
			zahlen.every((z) => z.wert.trim() && z.bezeichnung.trim())
	);

	const abgewaehlt = $derived(!!seit && !!stand?.beitraege.some((p) => p.in_bilanz && !gewaehlt[p.id]));

	function uebernehmen(b: AktionsseiteBilanz) {
		stand = b;
		veroeffentlicht = b.freigegeben_at;
		konvois = b.konvois.map((k) => ({
			id: k.convoy_id, name: k.name, km: k.km, quelle: QUELLE[k.km_quelle],
			fahrzeuge: k.fahrzeuge, lkw: k.lkw, anteil: k.lkw_anteil, laender: k.laender.join(', ')
		}));
		zahlen = b.zahlen.map((z) => ({ ...z }));
		tage = b.tage;
		dank = b.dank ?? '';
		gewaehlt = Object.fromEntries(b.beitraege.map((p) => [p.id, p.in_bilanz]));
	}

	async function laden() {
		laedt = true;
		fehler = '';
		try {
			uebernehmen(await aktionsseitenApi.bilanz(seite.id));
		} catch (e) {
			fehler = text(e, 'Laden fehlgeschlagen');
		} finally {
			laedt = false;
		}
	}

	function umschalten(e: Event) {
		if ((e.currentTarget as HTMLDetailsElement).open && !stand && !laedt) void laden();
	}

	async function veroeffentlichen() {
		if (!stand) return;
		const ende = stand.valid_until
			? `\n\nDie Seite endet am ${datum(stand.valid_until)}. Danach ist auch die Bilanz weg.`
			: '';
		if (!confirm(`Bilanz auf „${seite.title}" veröffentlichen?\n\nDie Seite zeigt dann diese Zahlen, die Strecken und die gewählten Fotos statt des Live-Stands.${ende}`))
			return;
		sendet = true;
		fehler = '';
		try {
			uebernehmen(
				await aktionsseitenApi.bilanzFreigeben(seite.id, {
					dank: dank.trim() || null,
					zahlen: zahlen.map((z) => ({ wert: z.wert.trim(), bezeichnung: z.bezeichnung.trim() })),
					tage: tage ?? 0,
					konvois: konvois.map((k) => ({ convoy_id: k.id, km: k.km ?? 0, laender: liste(k.laender) })),
					beitraege: stand.beitraege.filter((p) => gewaehlt[p.id]).map((p) => p.id)
				})
			);
		} catch (e) {
			fehler = text(e, 'Veröffentlichen fehlgeschlagen');
		} finally {
			sendet = false;
		}
	}

	async function zuruecknehmen() {
		if (!confirm('Bilanz zurücknehmen?\n\nDie Seite zeigt wieder den Live-Stand. Nach Ablauf der Aufbewahrungsfrist (45 Tage, wenn nicht anders eingestellt) gehen dabei Strecke und Fotos endgültig verloren. Zum Ändern reicht „Änderungen veröffentlichen".'))
			return;
		sendet = true;
		fehler = '';
		try {
			await aktionsseitenApi.bilanzZuruecknehmen(seite.id);
			veroeffentlicht = null;
			stand = null;
			await laden();
		} catch (e) {
			fehler = text(e, 'Zurücknehmen fehlgeschlagen');
		} finally {
			sendet = false;
		}
	}
</script>

<details class="bilanz" data-testid="bilanz" ontoggle={umschalten}>
	<summary>
		<strong>Bilanz nach der Rückkehr</strong>
		{#if seit}<span class="seit">· veröffentlicht am {datum(seit)}</span>{/if}
	</summary>

	{#if fehler}<p class="fehler" role="alert">{fehler}</p>{/if}
	{#if laedt}
		<p class="hint">Fahrt wird ausgewertet …</p>
	{:else if !stand}
		<button type="button" class="btn-small" onclick={laden}>Erneut laden</button>
	{:else}
		<p class="hint">
			Nach der Fahrt zeigt die Aktionsseite statt des Live-Stands, was zusammengekommen ist. Öffentlich werden nur
			Summen je Konvoi und gesamt, keine einzelnen Fahrzeuge und keine Halte.
		</p>
		{#if !seit && stand.daten_bis}
			<p class="hint">
				Bitte bis zum <strong>{datum(stand.daten_bis)}</strong> veröffentlichen. Danach wird der Anfang der Fahrt gelöscht.
			</p>
		{/if}
		{#each stand.hinweise as h (h)}<p class="achtung">{h}</p>{/each}

		<form onsubmit={(e) => { e.preventDefault(); void veroeffentlichen(); }}>
			{#each konvois as k (k.id)}
				<fieldset>
					<legend>{k.name}</legend>
					<div class="zeile">
						<label class="kurz">Kilometer
							<input type="number" min="0" max="100000" step="1" required bind:value={k.km} />
						</label>
						<label>Länder
							<input type="text" bind:value={k.laender} placeholder="Österreich, Ungarn" />
						</label>
					</div>
					<p class="hint">{k.fahrzeuge} Lkw{k.lkw < k.fahrzeuge ? ` (${k.fahrzeuge - k.lkw} davon schon in einer Gruppe gezählt)` : ''} · {k.quelle}</p>
				</fieldset>
			{/each}

			<div class="zeile">
				<label class="kurz">Tage <input type="number" min="0" max="366" step="1" required bind:value={tage} /></label>
			</div>
			<label>Dank <textarea rows="3" maxlength="500" bind:value={dank}></textarea></label>

			<fieldset>
				<legend>Eigene Zahlen</legend>
				<p class="hint">Was ConvoyPlan nicht kennt, zum Beispiel 68.000 Päckchen.</p>
				{#each zahlen as z, i (z)}
					<div class="zeile">
						<label class="kurz">Wert <input type="text" maxlength="20" bind:value={z.wert} /></label>
						<label>Bezeichnung <input type="text" maxlength="40" bind:value={z.bezeichnung} /></label>
						<button type="button" class="btn-small weg" onclick={() => zahlen.splice(i, 1)}>entfernen</button>
					</div>
				{/each}
				<button type="button" class="btn-small" disabled={zahlen.length >= ZAHLEN_MAX}
					onclick={() => zahlen.push({ wert: '', bezeichnung: '' })}>Zahl hinzufügen</button>
			</fieldset>

			{#if stand.beitraege.length}
				<fieldset>
					<legend>Fotos</legend>
					<ul class="fotos">
						{#each stand.beitraege as p (p.id)}
							<li>
								<label>
									<input type="checkbox" bind:checked={gewaehlt[p.id]} />
									{#if p.bild_id}<img loading="lazy" use:vorschaubild={p.bild_id} alt="" />{/if}
									<span>{p.text || `Beitrag vom ${datum(p.at)}`}</span>
								</label>
							</li>
						{/each}
					</ul>
					{#if abgewaehlt}
						<p class="achtung">Abgewählte Fotos, deren Aufbewahrungsfrist vorbei ist, werden endgültig gelöscht.</p>
					{/if}
				</fieldset>
			{/if}

			<p class="summe" data-testid="bilanz-summe">
				Zusammen rund {summe.km.toLocaleString('de-DE')} km · {summe.lkw} Lkw · {summe.laender}
				{summe.laender === 1 ? 'Land' : 'Länder'}
			</p>
			<p class="hint">Kilometer mal Lkw je Konvoi, weil nicht jeder Lkw seine Position sendet.</p>
			{#if stand.sperre}<p class="achtung">{stand.sperre}</p>{/if}
			<div class="knoepfe">
				<button type="submit" class="btn-primary" disabled={sendet || !!stand.sperre || !vollstaendig}>
					{seit ? 'Änderungen veröffentlichen' : 'Bilanz veröffentlichen'}
				</button>
				{#if seit}
					<button type="button" class="btn-small" disabled={sendet} onclick={zuruecknehmen}>Bilanz zurücknehmen</button>
				{/if}
			</div>
		</form>
	{/if}
</details>

<style>
	.bilanz { margin-top: .75rem; border-top: 1px solid var(--border); padding-top: .5rem; font-size: var(--text-sm); color: var(--text-1); }
	summary { cursor: pointer; padding: .2rem 0; }
	.seit { color: var(--hinweis-gruen); }
	form { display: flex; flex-direction: column; gap: .75rem; max-width: 44rem; margin-top: .5rem; }
	fieldset { border: 1px solid var(--border); border-radius: 6px; padding: .5rem .75rem .75rem; margin: 0; min-width: 0; }
	legend { font-weight: 600; color: var(--text-2); padding: 0 .25rem; }
	label { display: flex; flex-direction: column; gap: .3rem; font-weight: 600; color: var(--text-2); }
	.zeile { display: flex; gap: .75rem; flex-wrap: wrap; align-items: flex-end; }
	.zeile label { flex: 1 1 12rem; min-width: 0; }
	.zeile label.kurz { flex: 0 1 8rem; }
	.zeile + .zeile { margin-top: .5rem; }
	input:not([type='checkbox']), textarea { padding: .5rem .75rem; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-2); color: var(--text-1); font: inherit; font-weight: 400; min-width: 0; width: 100%; box-sizing: border-box; }
	textarea { resize: vertical; }
	input:focus, textarea:focus { outline: none; border-color: var(--color-primary); }
	.fotos { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(9rem, 1fr)); gap: .5rem; max-height: 24rem; overflow-y: auto; }
	.fotos label { position: relative; font-weight: 400; cursor: pointer; }
	.fotos input { position: absolute; top: .4rem; left: .4rem; width: 1.2rem; height: 1.2rem; }
	.fotos img { width: 100%; aspect-ratio: 4 / 3; object-fit: cover; border-radius: 4px; background: var(--surface-2); }
	.fotos label:not(:has(img)) { padding-left: 2rem; }
	.fotos span { overflow-wrap: anywhere; }
	.hint { color: var(--text-muted); margin: .25rem 0; }
	.achtung { color: var(--hinweis-gelb); margin: .25rem 0; }
	.fehler { color: var(--hinweis-rot); }
	.summe { margin: 0; font-weight: 600; }
	.knoepfe { display: flex; gap: .75rem; align-items: center; flex-wrap: wrap; }
	.btn-small { padding: .2rem .5rem; font-size: var(--text-xs); border-radius: 3px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-2); cursor: pointer; }
	.btn-small:hover { background: var(--surface-1); }
	.btn-small.weg { margin-bottom: .5rem; }
	.btn-primary { padding: .5rem 1rem; background: var(--color-primary); color: white; border: none; border-radius: 6px; font-weight: 600; cursor: pointer; font-size: var(--text-sm); }
	.btn-primary:hover:not(:disabled) { background: var(--color-primary-hover); }
	button:disabled { opacity: .5; cursor: not-allowed; }
</style>
