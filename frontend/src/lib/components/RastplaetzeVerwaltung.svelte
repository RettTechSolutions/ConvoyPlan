<script lang="ts">
    import { onMount } from 'svelte';
    import {
        rastplaetzeApi,
        type Rastplatz,
        type RastplatzArt,
        type RastplatzDaten,
        type RastplatzVersorgung,
        type RastplaetzeUebersicht,
    } from '$lib/api';
    import { klappbar } from '$lib/klappbar/klappbar';
    import RastplaetzeOsmImport from './RastplaetzeOsmImport.svelte';
    import RastplaetzeSidImport from './RastplaetzeSidImport.svelte';

    /**
     * Rastplätze für Großfahrzeuge (Superadmin). Gepflegt wird nur auf dem
     * Hosting-Server; selbst gehostet ist die Liste der Spiegel des zuletzt
     * übernommenen, signierten Stands — nur lesend, mit Abgleich auf Knopfdruck.
     * Backend: api/routes/rastplaetze.py, services/rastplatz_abgleich.py.
     */
    interface Props {
        /** Nach jeder Änderung am Bestand (die Datenstand-Karte zeigt dann den neuen Entwurf). */
        ongeaendert?: () => void;
    }
    let { ongeaendert }: Props = $props();

    const ARTEN: { wert: RastplatzArt; text: string }[] = [
        { wert: 'autohof', text: 'Autohof' },
        { wert: 'rastanlage', text: 'Rastanlage' },
        { wert: 'parkplatz', text: 'Parkplatz' },
        { wert: 'sonstiges', text: 'Sonstiges' },
    ];
    const VERSORGUNG: { wert: RastplatzVersorgung; text: string }[] = [
        { wert: 'tanken', text: 'Tanken' },
        { wert: 'essen', text: 'Essen' },
        { wert: 'wc', text: 'WC' },
        { wert: 'dusche', text: 'Dusche' },
        { wert: 'werkstatt', text: 'Werkstatt' },
        { wert: 'strom', text: 'Strom' },
        { wert: 'bewacht', text: 'bewacht' },
    ];
    const artText = (a: string) => ARTEN.find((x) => x.wert === a)?.text ?? a;

    let daten = $state<RastplaetzeUebersicht | null>(null);
    let fehler = $state('');
    let meldung = $state('');
    let laeuft = $state(false);
    let suche = $state('');

    type Formular = Omit<RastplatzDaten, 'lat' | 'lon'> & { lat: number | null; lon: number | null };
    const LEER: Formular = {
        name: '', lat: null, lon: null, art: 'autohof', stellplaetze_lkw: null, max_laenge_m: null,
        fahrtrichtung_grad: null, richtung: null, versorgung: [], hinweis: null,
    };
    let formular = $state<Formular | null>(null);
    let bearbeitet = $state<string | null>(null);

    const gefiltert = $derived(
        (daten?.eintraege ?? []).filter((r) => !suche.trim() || r.name.toLowerCase().includes(suche.trim().toLowerCase())),
    );

    const zeit = (iso: string) => new Date(iso).toLocaleString('de-DE', { dateStyle: 'medium', timeStyle: 'short' });

    async function laden() {
        try { daten = await rastplaetzeApi.liste(); }
        catch (e: unknown) { fehler = e instanceof Error ? e.message : 'Rastplätze konnten nicht geladen werden'; }
    }
    onMount(laden);

    async function ausfuehren(fn: () => Promise<unknown>, nachher?: string) {
        laeuft = true;
        fehler = '';
        meldung = '';
        try {
            await fn();
            await laden();
            if (nachher) meldung = nachher;
            ongeaendert?.();
        } catch (e: unknown) {
            fehler = e instanceof Error ? e.message : 'Fehlgeschlagen';
        } finally {
            laeuft = false;
        }
    }

    function neu() { formular = { ...LEER, versorgung: [] }; bearbeitet = null; }
    function bearbeiten(r: Rastplatz) {
        formular = {
            name: r.name, lat: r.lat, lon: r.lon, art: r.art, stellplaetze_lkw: r.stellplaetze_lkw,
            max_laenge_m: r.max_laenge_m, fahrtrichtung_grad: r.fahrtrichtung_grad, richtung: r.richtung,
            versorgung: [...r.versorgung], hinweis: r.hinweis,
        };
        bearbeitet = r.id;
    }
    function umschalten(v: RastplatzVersorgung) {
        if (!formular) return;
        formular.versorgung = formular.versorgung.includes(v)
            ? formular.versorgung.filter((x) => x !== v)
            : [...formular.versorgung, v];
    }
    // Leere Zahlenfelder liefert bind:value als null oder '' — beides heißt „unbekannt".
    const zahl = (v: unknown) => (v === '' || v === null || v === undefined ? null : Number(v));
    const text = (v: string | null) => (v && v.trim() ? v.trim() : null);

    async function speichern(e: SubmitEvent) {
        e.preventDefault();
        if (!formular) return;
        const f = formular;
        const d: RastplatzDaten = {
            name: f.name.trim(), lat: Number(f.lat), lon: Number(f.lon), art: f.art,
            stellplaetze_lkw: zahl(f.stellplaetze_lkw), max_laenge_m: zahl(f.max_laenge_m),
            fahrtrichtung_grad: zahl(f.fahrtrichtung_grad), richtung: text(f.richtung),
            versorgung: f.versorgung, hinweis: text(f.hinweis),
        };
        const id = bearbeitet;
        await ausfuehren(() => (id ? rastplaetzeApi.aendern(id, d) : rastplaetzeApi.anlegen(d)));
        if (!fehler) { formular = null; bearbeitet = null; }
    }

    async function loeschen(r: Rastplatz) {
        if (!confirm(`„${r.name}" löschen? Instanzen verlieren ihn mit dem nächsten veröffentlichten Stand.`)) return;
        await ausfuehren(() => rastplaetzeApi.loeschen(r.id));
    }

    async function importieren(e: Event) {
        const input = e.currentTarget as HTMLInputElement;
        const datei = input.files?.[0];
        input.value = '';
        if (!datei) return;
        let geojson: { features?: unknown[] };
        try { geojson = JSON.parse(await datei.text()); }
        catch { fehler = 'Die Datei ist kein gültiges GeoJSON.'; return; }
        if (!Array.isArray(geojson.features)) { fehler = 'Die Datei enthält keine FeatureCollection.'; return; }
        const features = geojson.features;
        laeuft = true;
        fehler = '';
        meldung = '';
        try {
            const r = await rastplaetzeApi.importieren({ features });
            await laden();
            meldung = `${r.angelegt} angelegt`
                + (r.doppelt.length ? ` · ${r.doppelt.length} schon vorhanden` : '')
                + (r.ungueltig.length ? ` · ${r.ungueltig.length} ungültig (${r.ungueltig.slice(0, 5).join(', ')}${r.ungueltig.length > 5 ? ' …' : ''})` : '');
            if (r.angelegt) ongeaendert?.();
        } catch (err: unknown) {
            fehler = err instanceof Error ? err.message : 'Import fehlgeschlagen';
        } finally {
            laeuft = false;
        }
    }

    async function abgleichen() {
        laeuft = true;
        fehler = '';
        try { daten = await rastplaetzeApi.abgleichen(); }
        catch (e: unknown) { fehler = e instanceof Error ? e.message : 'Abgleich fehlgeschlagen'; }
        finally { laeuft = false; }
    }
</script>

<div class="section" use:klappbar={{ id: 'rastplaetze', offen: true }} data-testid="rastplaetze-verwaltung">
    <div class="section-header">
        <strong>Rastplätze für Großfahrzeuge{#if daten} ({daten.eintraege.length}){/if}</strong>
        {#if daten?.pflege}
            <div class="knoepfe">
                <label class="btn-small datei">
                    ⬆ GeoJSON importieren
                    <input type="file" accept=".geojson,.json,application/geo+json,application/json" onchange={importieren} disabled={laeuft} />
                </label>
                <button class="btn-small" onclick={neu} disabled={laeuft} data-klapp-oeffnen>+ Rastplatz</button>
            </div>
        {:else if daten?.abgleich_aktiv}
            <button class="btn-small" onclick={abgleichen} disabled={laeuft} data-klapp-oeffnen>
                {laeuft ? '⏳ Gleicht ab …' : '↻ Jetzt abgleichen'}
            </button>
        {/if}
    </div>

    {#if daten?.pflege}
        <p class="hint">
            Die Planung schlägt sie unter jedem empfohlenen Halt vor — nur vor dem fälligen Punkt, an der Strecke und in
            Fahrtrichtung. Selbst gehostete Instanzen bekommen sie erst mit einem veröffentlichten Datenstand.
            Fahrtrichtung: Richtung, in der die Anlage erreichbar ist (0 = Nord, 90 = Ost); leer = von beiden Seiten.
        </p>
    {:else if daten}
        <p class="hint" data-testid="rastplaetze-spiegel">
            Gepflegt auf dem zentralen Server und hier nur gelesen: jeder neue signierte Stand ersetzt die Liste ganz
            (täglich und auf Knopfdruck, nur mit gültiger Lizenz).
        </p>
        {#if daten.abgleich}
            {@const a = daten.abgleich}
            {#if a.fehler}
                <div class="meldung fehler" role="alert">Letzter Versuch {zeit(a.zeit)}: {a.fehler}</div>
            {/if}
            {#if a.stand}
                <p class="stand" data-testid="rastplaetze-stand">Stand {a.stand} ✓ · zuletzt geprüft {zeit(a.zeit)}</p>
            {/if}
        {:else if daten.abgleich_aktiv}
            <p class="hint">Noch kein Abgleich gelaufen.</p>
        {:else}
            <p class="hint">Kein zentraler Server eingestellt (<code>CENTRAL_URL</code>).</p>
        {/if}
    {/if}

    {#if fehler}<div class="meldung fehler" role="alert">{fehler}</div>{/if}
    {#if meldung}<div class="meldung info" role="status">{meldung}</div>{/if}

    {#if formular}
        <form class="formular" onsubmit={speichern} data-testid="rastplatz-formular">
            <label class="breit">Name <input required maxlength="200" bind:value={formular.name} /></label>
            <label>Art
                <select bind:value={formular.art}>
                    {#each ARTEN as a (a.wert)}<option value={a.wert}>{a.text}</option>{/each}
                </select>
            </label>
            <label>Breite <input type="number" required step="any" min="-90" max="90" bind:value={formular.lat} /></label>
            <label>Länge <input type="number" required step="any" min="-180" max="180" bind:value={formular.lon} /></label>
            <label>Lkw-Stellplätze <input type="number" min="0" step="1" bind:value={formular.stellplaetze_lkw} /></label>
            <label>Max. Länge (m) <input type="number" min="1" max="100" step="0.5" bind:value={formular.max_laenge_m} /></label>
            <label>Fahrtrichtung (°) <input type="number" min="0" max="359" step="1" bind:value={formular.fahrtrichtung_grad} /></label>
            <label>Richtung (Text) <input maxlength="120" placeholder="z. B. Richtung München" bind:value={formular.richtung} /></label>
            <fieldset class="breit">
                <legend>Versorgung</legend>
                {#each VERSORGUNG as v (v.wert)}
                    <label class="haken"><input type="checkbox" checked={formular.versorgung.includes(v.wert)} onchange={() => umschalten(v.wert)} /> {v.text}</label>
                {/each}
            </fieldset>
            <label class="breit">Hinweis <textarea rows="2" maxlength="2000" bind:value={formular.hinweis}></textarea></label>
            <div class="breit knoepfe">
                <button class="btn-small primaer" type="submit" disabled={laeuft}>Speichern</button>
                <button class="btn-small" type="button" onclick={() => { formular = null; bearbeitet = null; }}>Abbrechen</button>
            </div>
        </form>
    {/if}

    {#if daten && daten.eintraege.length > 0}
        {#if daten.eintraege.length > 10}
            <input class="suche" type="search" placeholder="Suchen …" bind:value={suche} aria-label="Rastplätze durchsuchen" />
        {/if}
        <div class="tabelle">
            <table>
                <thead>
                    <tr><th>Name</th><th>Art</th><th>Lkw</th><th>Lage</th><th>Richtung</th><th>Versorgung</th>{#if daten.pflege}<th></th>{/if}</tr>
                </thead>
                <tbody>
                    {#each gefiltert as r (r.id)}
                        <tr data-rastplatz={r.id}>
                            <td>{r.name}{#if r.quelle === 'osm'} <span class="osm" title={r.osm_ref ? `OpenStreetMap ${r.osm_ref}` : 'OpenStreetMap'}>OSM</span>{/if}{#if r.sid_ref} <span class="sid" title={`Stellplatz-Informationsdienst ${r.sid_ref}` + (r.sid_eigen ? '' : ' — ergänzt den Eintrag, wo etwas fehlt')}>{r.sid_eigen ? 'SID' : '+SID'}</span>{/if}</td>
                            <td>{artText(r.art)}</td>
                            <td>{r.stellplaetze_lkw ?? '–'}</td>
                            <td class="mono">{r.lat.toFixed(4)}, {r.lon.toFixed(4)}</td>
                            <td>{r.richtung ?? (r.fahrtrichtung_grad != null ? `${r.fahrtrichtung_grad}°` : 'beidseitig')}</td>
                            <td>{r.versorgung.map((v) => VERSORGUNG.find((x) => x.wert === v)?.text ?? v).join(', ') || '–'}</td>
                            {#if daten.pflege}
                                <td class="aktionen">
                                    <button class="btn-icon" title="Bearbeiten" aria-label="{r.name} bearbeiten" onclick={() => bearbeiten(r)}>✏️</button>
                                    <button class="btn-icon" title="Löschen" aria-label="{r.name} löschen" onclick={() => loeschen(r)}>🗑</button>
                                </td>
                            {/if}
                        </tr>
                    {/each}
                </tbody>
            </table>
        </div>
    {:else if daten}
        <p class="hint">Noch keine Rastplätze.</p>
    {/if}
</div>

{#if daten?.pflege}
    <RastplaetzeOsmImport onuebernommen={() => { void laden(); ongeaendert?.(); }} />
    <RastplaetzeSidImport onuebernommen={() => { void laden(); ongeaendert?.(); }} />
{/if}

<style>
    .sid { font-size: .68rem; padding: 0 .3rem; border-radius: 3px; background: rgba(59, 130, 246, .2); color: var(--text-2); }
    .osm { font-size: .68rem; padding: 0 .3rem; border-radius: 3px; background: rgba(126, 188, 89, .2); color: var(--text-2); }
    .section { background: var(--surface-1); border: 1px solid var(--border); border-radius: 8px; padding: 1rem; margin-bottom: 1rem; }
    .section-header { display: flex; justify-content: space-between; align-items: center; gap: .5rem; flex-wrap: wrap; margin-bottom: .5rem; }
    .knoepfe { display: flex; gap: .4rem; flex-wrap: wrap; }
    .hint { color: var(--text-muted); font-size: var(--text-sm); margin: .3rem 0; }
    .stand { font-size: var(--text-sm); color: var(--text-2); margin: .4rem 0; }
    code { background: var(--surface-2); padding: .05rem .3rem; border-radius: 3px; font-size: var(--text-xs); }
    .meldung { padding: .45rem .7rem; border-radius: 6px; font-size: var(--text-sm); margin: .4rem 0; color: var(--text-1); }
    .meldung.fehler { background: rgba(239, 68, 68, .14); border: 1px solid rgba(239, 68, 68, .5); }
    .meldung.info { background: rgba(59, 130, 246, .12); border: 1px solid rgba(59, 130, 246, .45); }
    .btn-small { padding: .3rem .6rem; font-size: .8rem; border-radius: 6px; cursor: pointer; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-1); }
    .btn-small:disabled { opacity: .5; cursor: default; }
    .btn-small.primaer { background: var(--color-primary, #2563eb); color: #fff; border-color: transparent; }
    .datei { position: relative; overflow: hidden; }
    .datei input { position: absolute; inset: 0; opacity: 0; cursor: pointer; }
    .btn-icon { background: none; border: none; cursor: pointer; padding: .1rem .25rem; }
    .formular { display: grid; grid-template-columns: repeat(auto-fit, minmax(10rem, 1fr)); gap: .5rem .75rem; margin: .5rem 0 1rem;
        padding: .75rem; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-2); }
    .formular label { display: flex; flex-direction: column; gap: .2rem; font-size: var(--text-sm); color: var(--text-2); }
    .formular .breit { grid-column: 1 / -1; }
    .formular input, .formular select, .formular textarea { padding: .3rem .4rem; border-radius: 4px; border: 1px solid var(--border); background: var(--surface-1); color: var(--text-1); font: inherit; }
    fieldset { border: 1px solid var(--border); border-radius: 4px; display: flex; flex-wrap: wrap; gap: .3rem .9rem; padding: .4rem .6rem; }
    legend { font-size: var(--text-sm); color: var(--text-2); }
    .formular .haken { flex-direction: row; align-items: center; gap: .3rem; }
    .suche { width: 100%; max-width: 20rem; margin: .3rem 0 .5rem; padding: .3rem .5rem; border-radius: 4px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-1); }
    .tabelle { overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; font-size: var(--text-sm); }
    th, td { text-align: left; padding: .3rem .45rem; border-bottom: 1px solid var(--border); }
    th { color: var(--text-muted); font-weight: 600; }
    .mono { font-variant-numeric: tabular-nums; white-space: nowrap; }
    .aktionen { white-space: nowrap; text-align: right; }
</style>
