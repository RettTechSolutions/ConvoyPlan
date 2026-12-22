<script lang="ts">
    import type { RastplatzVorschlag } from '$lib/api';

    /**
     * Rastplätze für Großfahrzeuge vor einem empfohlenen Halt. Ausgewählt im Backend
     * (`services/rastplatz_empfehlung.py`): nur vor dem fälligen Punkt, an der Strecke,
     * in Fahrtrichtung erreichbar. „Hier halten" legt einen gewöhnlichen geplanten Halt
     * an — die Empfehlung rechnet danach mit ihm.
     */
    interface Props {
        plaetze: RastplatzVorschlag[];
        fahrzeuge: number;
        onwaehlen: (p: RastplatzVorschlag) => void;
    }
    let { plaetze, fahrzeuge, onwaehlen }: Props = $props();

    const ART: Record<string, string> = {
        autohof: 'Autohof', rastanlage: 'Rastanlage', parkplatz: 'Parkplatz', sonstiges: 'Rastplatz',
    };
    const VERSORGUNG: Record<string, string> = {
        tanken: '⛽ Tanken', essen: '🍽 Essen', wc: '🚻 WC', dusche: '🚿 Dusche',
        werkstatt: '🔧 Werkstatt', strom: '🔌 Strom', bewacht: '🛡 bewacht',
    };
    const km = (n: number) => n.toLocaleString('de-DE', { maximumFractionDigits: 1 });
    const vorher = (p: RastplatzVorschlag) => (p.vor_km < 0.5 ? 'am fälligen Punkt' : `${km(p.vor_km)} km früher`);
</script>

<div class="rast" data-testid="rastplaetze">
    <p class="kopf">🅿 Rastplätze für Großfahrzeuge davor</p>
    <ul>
        {#each plaetze as p (p.id)}
            <li data-rastplatz={p.id}>
                <div class="text">
                    <strong>{p.name}</strong>
                    <span class="art">{ART[p.art] ?? 'Rastplatz'}</span>
                    <span class="lage">bei km {km(p.km)} · {vorher(p)}{#if p.abstand_m >= 500} · {km(p.abstand_m / 1000)} km abseits{/if}</span>
                    {#if p.stellplaetze_lkw != null}
                        <span class="plaetze" class:knapp={p.reicht === false} data-testid="rastplatz-plaetze">
                            {p.stellplaetze_lkw} Lkw-Stellplätze{p.reicht === false ? ` – ${fahrzeuge} Fahrzeuge im Verband` : ''}
                        </span>
                    {/if}
                    {#if p.richtung}<span class="richtung">{p.richtung}</span>{/if}
                    {#if p.versorgung.length}
                        <span class="versorgung">{p.versorgung.map((v) => VERSORGUNG[v] ?? v).join(' · ')}</span>
                    {/if}
                    {#if p.hinweis}<span class="hinweis">{p.hinweis}</span>{/if}
                </div>
                <button class="btn-small" onclick={() => onwaehlen(p)}>Hier halten</button>
            </li>
        {/each}
    </ul>
    {#if plaetze.some((p) => p.quelle_sid)}
        <!-- Pflicht nach den Nutzungsbedingungen von Toll Collect (Ziffer 4.2, 4.3, 8.7). -->
        <p class="quelle" data-testid="rastplaetze-quelle-sid">
            Teilweise: Toll Collect GmbH, Stellplatz-Informationsdienst — kann ungenau, unvollständig oder veraltet sein.
        </p>
    {/if}
    {#if plaetze.some((p) => p.quelle === 'osm')}
        <p class="quelle" data-testid="rastplaetze-quelle">
            Teilweise © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap-Mitwirkende</a>, ODbL
        </p>
    {/if}
</div>

<style>
    .rast { margin: .1rem 0 .35rem 1rem; padding: .35rem .5rem; border-left: 2px solid rgba(127,127,127,.35); }
    .quelle { margin: .25rem 0 0; font-size: .68rem; color: var(--hinweis-blass); }
    .quelle a { color: inherit; }
    .kopf { margin: 0 0 .25rem; font-size: .76rem; color: var(--hinweis-blass); }
    ul { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: .3rem; }
    li { display: flex; justify-content: space-between; align-items: center; gap: .4rem; font-size: .78rem; }
    .text { display: flex; flex-wrap: wrap; gap: .15rem .45rem; align-items: baseline; min-width: 0; }
    .art, .lage, .richtung, .versorgung, .hinweis { color: var(--hinweis-blass); }
    .plaetze { color: var(--text-1); }
    .plaetze.knapp { color: var(--hinweis-gelb); }
    .btn-small { flex-shrink: 0; padding: .2rem .5rem; font-size: .75rem; border-radius: 5px; cursor: pointer;
        border: 1px solid var(--border, rgba(255,255,255,.2)); background: var(--surface-2, rgba(255,255,255,.08)); color: inherit; }
</style>
