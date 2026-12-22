<script lang="ts" module>
    import type { ZusatzKanal } from '$lib/api';

    export interface LeitstelleForm {
        name: string;
        anrufgruppe: string;
        zusatz_kanaele: ZusatzKanal[];
    }

    /** Die Rufgruppen, die fast jede Leitstelle hat — als Schnellwahl im Dialog. */
    export const STANDARD_RUFGRUPPEN = ['Rettungsdienst', 'Feuerwehr', 'Bevölkerungsschutz'] as const;

    /** Für den Server: Leerzeichen weg, leere Rufgruppenzeilen weg. */
    export function bereinigt(f: LeitstelleForm): LeitstelleForm {
        return {
            name: f.name.trim(),
            anrufgruppe: f.anrufgruppe.trim(),
            zusatz_kanaele: f.zusatz_kanaele
                .map((k) => ({ name: k.name.trim(), kanal: k.kanal.trim() }))
                .filter((k) => k.name || k.kanal),
        };
    }

    /** Eine Rufgruppe ohne Kanal ist unvollständig — die Bezeichnung allein nützt im Funk nichts. */
    export function unvollstaendig(f: LeitstelleForm): number[] {
        return f.zusatz_kanaele
            .map((k, i) => (k.name.trim() && !k.kanal.trim() ? i : -1))
            .filter((i) => i >= 0);
    }
</script>

<script lang="ts">
    import type { Snippet } from 'svelte';
    import { onMount, tick } from 'svelte';
    import LeitstelleAreaPicker, { type AreaSelection } from './LeitstelleAreaPicker.svelte';

    /**
     * Anlegen und Bearbeiten einer Leitstelle — eine Maske für Superadmin und
     * Org-Admin. Die Seiten entscheiden, was „Speichern" heißt (`aktionen`);
     * hier steht, wie man die Felder bequem füllt und nichts versehentlich verliert.
     */
    interface Props {
        titel: string;
        form: LeitstelleForm;
        areaSel: AreaSelection | null;
        fehler?: string;
        hinweis?: Snippet;
        aktionen: Snippet<[{ gueltig: boolean }]>;
        onschliessen: () => void;
        // Gebietspicker
        initialGeo?: GeoJSON.Geometry | null;
        initialCodes?: string[];
        takenCodes?: string[];
        takenOwnerByCode?: Record<string, string>;
        bestand?: GeoJSON.FeatureCollection | null;
        ausgenommen?: string[];
        /** Grenze aus einer Datei übernehmen; ohne gibt es den Knopf nicht. */
        importieren?: (file: File) => Promise<void>;
        pickerKey?: number;
    }

    let {
        titel, form = $bindable(), areaSel = $bindable(), fehler = '', hinweis, aktionen, onschliessen,
        initialGeo = null, initialCodes = [], takenCodes = [], takenOwnerByCode = {},
        bestand = null, ausgenommen = [], importieren, pickerKey = 0,
    }: Props = $props();

    let anfang = '';
    let nameFeld: HTMLInputElement | undefined;
    let rufgruppenListe: HTMLDivElement | undefined;
    let importFehler = $state('');
    let importLaeuft = $state(false);

    const stand = () => JSON.stringify([bereinigt(form), areaSel?.districtCodes ?? null, !!areaSel?.boundaryFile, !!areaSel?.entfernen]);
    onMount(() => {
        anfang = stand();
        // Beim Anlegen gleich in den Namen, beim Bearbeiten nicht — da will man selten den Namen ändern.
        if (!form.name) nameFeld?.focus();
    });

    let luecken = $derived(unvollstaendig(form));
    let gueltig = $derived(!!form.name.trim() && !!form.anrufgruppe.trim() && luecken.length === 0);

    /** Schließen nur mit Rückfrage, wenn etwas eingetragen wurde. */
    function schliessen() {
        if (stand() !== anfang && !confirm('Änderungen verwerfen?')) return;
        onschliessen();
    }

    /** Neue Zeile; mit Bezeichnung (Schnellwahl) geht der Fokus gleich auf den Kanal. */
    async function rufgruppeHinzufuegen(name = '') {
        form.zusatz_kanaele = [...form.zusatz_kanaele, { name, kanal: '' }];
        await tick();
        const feld = name ? 'kanal' : 'name';
        const felder = rufgruppenListe?.querySelectorAll<HTMLInputElement>(`input[data-feld="${feld}"]`);
        felder?.[felder.length - 1]?.focus();
    }

    let vorhanden = $derived(new Set(form.zusatz_kanaele.map((k) => k.name.trim().toLowerCase())));

    function schnellwahl(e: Event) {
        const auswahl = e.target as HTMLSelectElement;
        const name = auswahl.value;
        auswahl.value = '';
        if (name) void rufgruppeHinzufuegen(name);
    }

    function rufgruppeEntfernen(idx: number) {
        form.zusatz_kanaele = form.zusatz_kanaele.filter((_, i) => i !== idx);
    }

    /** Enter im Kanal der letzten Zeile legt die nächste an — wie in einer Tabelle. */
    function kanalTaste(e: KeyboardEvent, idx: number) {
        if (e.key !== 'Enter') return;
        e.preventDefault();
        if (idx === form.zusatz_kanaele.length - 1) void rufgruppeHinzufuegen();
        else rufgruppenListe?.querySelectorAll<HTMLInputElement>('input[data-feld="name"]')[idx + 1]?.focus();
    }

    async function dateiGewaehlt(e: Event) {
        const input = e.target as HTMLInputElement;
        const file = input.files?.[0];
        input.value = '';
        if (!file || !importieren) return;
        importFehler = '';
        importLaeuft = true;
        try { await importieren(file); }
        catch (err: unknown) { importFehler = err instanceof Error ? err.message : 'Datei konnte nicht gelesen werden'; }
        finally { importLaeuft = false; }
    }

    function taste(e: KeyboardEvent) {
        if (e.key === 'Escape') { e.preventDefault(); schliessen(); }
    }
</script>

<svelte:window onkeydown={taste} />

<!-- Kein Schließen per Klick daneben: ein verirrter Klick verwarf früher die ganze Eingabe. -->
<div class="modal-backdrop">
    <div class="modal ls-dialog" role="dialog" aria-modal="true" aria-labelledby="ls-dialog-titel">
        <div class="modal-header">
            <h2 id="ls-dialog-titel">{titel}</h2>
            <button type="button" aria-label="Schließen" onclick={schliessen}>✕</button>
        </div>

        <form class="modal-body" onsubmit={(e) => e.preventDefault()}>
            {#if hinweis}{@render hinweis()}{/if}

            <div class="ls-felder">
                <label><span>Name <span class="pflicht" aria-hidden="true">*</span></span>
                    <input bind:this={nameFeld} bind:value={form.name} placeholder="z.B. ILS Oberland" maxlength="100" required />
                </label>
                <label><span>Anrufgruppe <span class="pflicht" aria-hidden="true">*</span></span>
                    <input bind:value={form.anrufgruppe} placeholder="z.B. 468 oder BY_ILS_OBL" maxlength="50" required />
                    <span class="feldhilfe">Gruppe, in der sich der Verband bei dieser Leitstelle anmeldet.</span>
                </label>
            </div>

            <fieldset class="rufgruppen">
                <legend>
                    Weitere Rufgruppen <span class="feldhilfe">optional — z.B. Rettungsdienst, Feuerwehr, Bevölkerungsschutz</span>
                </legend>
                {#if form.zusatz_kanaele.length > 0}
                    <div class="rg-kopf" aria-hidden="true"><span>Bezeichnung</span><span>Rufgruppe / Kanal</span><span></span></div>
                {/if}
                <div class="rg-liste" bind:this={rufgruppenListe}>
                    {#each form.zusatz_kanaele as kanal, idx (idx)}
                        <div class="rg-zeile">
                            <input data-feld="name" bind:value={kanal.name} placeholder="z.B. Feuerwehr" aria-label={`Bezeichnung ${idx + 1}`} list="rg-standard" />
                            <input data-feld="kanal" bind:value={kanal.kanal} placeholder="z.B. 469" aria-label={`Rufgruppe ${idx + 1}`}
                                class:fehlt={luecken.includes(idx)} onkeydown={(e) => kanalTaste(e, idx)} />
                            <button type="button" class="btn-small danger" aria-label={`Rufgruppe ${idx + 1} entfernen`} onclick={() => rufgruppeEntfernen(idx)}>✕</button>
                        </div>
                    {/each}
                </div>
                {#if luecken.length > 0}<p class="feldfehler">Bei {luecken.length === 1 ? 'einer Rufgruppe fehlt' : `${luecken.length} Rufgruppen fehlt`} der Kanal.</p>{/if}
                <datalist id="rg-standard">
                    {#each STANDARD_RUFGRUPPEN as name (name)}<option value={name}></option>{/each}
                </datalist>
                <div class="rg-neu">
                    <select class="btn-small rg-schnellwahl" aria-label="Standard-Rufgruppe hinzufügen" onchange={schnellwahl}>
                        <option value="">+ Standard-Rufgruppe …</option>
                        {#each STANDARD_RUFGRUPPEN as name (name)}
                            <option value={name} disabled={vorhanden.has(name.toLowerCase())}>{name}{vorhanden.has(name.toLowerCase()) ? ' ✓' : ''}</option>
                        {/each}
                    </select>
                    <button type="button" class="btn-small" onclick={() => rufgruppeHinzufuegen()}>+ Eigene Rufgruppe</button>
                </div>
            </fieldset>

            <fieldset class="gebiet">
                <legend>Zuständigkeitsgebiet</legend>
                {#key pickerKey}
                    <LeitstelleAreaPicker
                        {initialGeo} {initialCodes} {takenCodes} {takenOwnerByCode} {bestand} {ausgenommen}
                        onchange={(s) => (areaSel = s)}
                    />
                {/key}
                {#if importieren}
                    <div class="import-row">
                        <label class="btn-small file-label">
                            {importLaeuft ? '⏳ Wird übernommen …' : '📂 Grenze aus GeoJSON/KML übernehmen'}
                            <input type="file" accept=".geojson,.json,.kml" style="display:none" disabled={importLaeuft} onchange={dateiGewaehlt} />
                        </label>
                        {#if importFehler}<span class="feldfehler">{importFehler}</span>{/if}
                    </div>
                {/if}
            </fieldset>
        </form>

        {#if fehler}<div class="dialog-fehler" role="alert">{fehler}</div>{/if}

        <div class="modal-footer">
            <button type="button" onclick={schliessen}>Abbrechen</button>
            {@render aktionen({ gueltig })}
        </div>
    </div>
</div>

<style>
    .modal-backdrop { position: fixed; inset: 0; height: 100vh; height: 100dvh; background: rgba(0,0,0,.6); display: flex; align-items: center; justify-content: center; padding: 1rem; padding-bottom: calc(1rem + env(safe-area-inset-bottom)); z-index: 100; }
    .modal { background: var(--surface-1); border: 1px solid var(--border); border-radius: 8px; width: 760px; max-width: 100%; max-height: 100%; display: flex; flex-direction: column; color: var(--text-1); box-shadow: 0 8px 32px rgba(0,0,0,.3); }
    .modal-header { display: flex; justify-content: space-between; align-items: center; padding: 1rem; border-bottom: 1px solid var(--border); }
    .modal-header h2 { margin: 0; font-size: var(--text-base); }
    .modal-header button { background: none; border: none; font-size: 1.1rem; cursor: pointer; color: var(--text-muted); }
    .modal-header button:hover { color: var(--text-1); }
    .modal-body { padding: 1rem; overflow-y: auto; overscroll-behavior: contain; flex: 1; min-height: 0; display: flex; flex-direction: column; gap: 1rem; margin: 0; }
    .modal-footer { padding: .75rem 1rem; border-top: 1px solid var(--border); display: flex; justify-content: flex-end; gap: .5rem; }
    .modal-footer :global(button) { padding: .45rem .9rem; border-radius: 6px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-1); cursor: pointer; font-size: var(--text-sm); }
    .modal-footer :global(button.btn-primary) { background: var(--color-primary); border-color: transparent; color: #fff; }
    .modal-footer :global(button:disabled) { opacity: .5; cursor: default; }

    .ls-felder { display: grid; grid-template-columns: 1fr 1fr; gap: .75rem; }
    label { display: flex; flex-direction: column; gap: .3rem; font-size: var(--text-sm); font-weight: 600; color: var(--text-2); }
    input { padding: .5rem .75rem; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-2); color: var(--text-1); font-size: var(--text-sm); font-weight: 400; min-width: 0; }
    input::placeholder { color: var(--text-muted); }
    input:focus { outline: none; border-color: var(--color-primary); }
    input.fehlt { border-color: #f59e0b; }
    .pflicht { color: var(--hinweis-rot); }
    .feldhilfe { font-size: .72rem; font-weight: 400; color: var(--text-muted); }
    .feldfehler { margin: 0; font-size: .75rem; color: var(--hinweis-gelb); font-weight: 400; }

    fieldset { border: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: .4rem; min-width: 0; }
    legend { padding: 0; margin-bottom: .4rem; font-size: var(--text-sm); font-weight: 600; color: var(--text-2); display: flex; gap: .5rem; align-items: baseline; flex-wrap: wrap; }

    .rg-kopf, .rg-zeile { display: grid; grid-template-columns: 1fr 1fr 2rem; gap: .4rem; align-items: center; }
    .rg-kopf span { font-size: .7rem; text-transform: uppercase; letter-spacing: .04em; color: var(--text-muted); }
    .rg-liste { display: flex; flex-direction: column; gap: .35rem; }
    .rg-zeile input { padding: .35rem .6rem; }
    .rg-neu { display: flex; gap: .4rem; flex-wrap: wrap; align-self: flex-start; }
    .rg-schnellwahl { font-family: inherit; }

    .btn-small { padding: .35rem .6rem; font-size: .8rem; border-radius: 6px; cursor: pointer; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-1); }
    .btn-small.danger { color: var(--hinweis-rot); }
    .import-row { display: flex; gap: .5rem; align-items: center; flex-wrap: wrap; font-weight: 400; }
    .file-label { cursor: pointer; flex-direction: row; font-weight: 400; }

    .dialog-fehler { margin: 0 1rem; padding: .5rem .75rem; border-radius: 6px; background: rgba(239, 68, 68, .15); border: 1px solid rgba(239, 68, 68, .5); color: var(--text-1); font-size: var(--text-sm); }

    @media (max-width: 640px) {
        .modal-backdrop { padding: .5rem; padding-bottom: calc(.5rem + env(safe-area-inset-bottom)); }
        .modal { width: 100%; }
        .modal-body { padding: .75rem; }
        .ls-felder { grid-template-columns: 1fr; }
        .modal-footer { flex-wrap: wrap; }
        .modal-footer > :global(*) { flex: 1 1 auto; min-width: 0; }
    }
</style>
