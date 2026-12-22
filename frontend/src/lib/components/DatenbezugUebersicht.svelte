<script lang="ts">
    import { datenbezugApi, type DatenbezugUebersicht } from '$lib/api';
    import { klappbar } from '$lib/klappbar/klappbar';

    /**
     * Datenbezug auf dem Hosting-Server: welche Instanz mit welcher Lizenz den
     * Leitstellen-Katalog geholt hat, was abgelehnt wurde, und Sperren. Regeln:
     * backend/app/services/datenbezug.py. Den Schlüssel selbst zeigt die Karte nie —
     * es gibt ihn hier nur als SHA-256.
     */
    interface Props {
        daten: DatenbezugUebersicht;
        onaktualisiert: (d: DatenbezugUebersicht) => void;
    }
    let { daten, onaktualisiert }: Props = $props();

    let laeuft = $state(false);
    let fehler = $state('');
    let instanz = $state('');
    let instanzGrund = $state('');

    const zeit = (iso: string) =>
        new Date(iso).toLocaleString('de-DE', { dateStyle: 'medium', timeStyle: 'short' });
    const kurz = (fp: string) => fp.slice(0, 12) + '…';
    const grund = (g: string) => (g === 'ok' ? 'ok' : g.replaceAll('_', ' '));

    async function ausfuehren(fn: () => Promise<unknown>) {
        laeuft = true;
        fehler = '';
        try {
            await fn();
            onaktualisiert(await datenbezugApi.uebersicht());
        } catch (err: unknown) {
            fehler = err instanceof Error ? err.message : 'Aktion fehlgeschlagen';
        } finally {
            laeuft = false;
        }
    }

    function lizenzSperren(fp: string, kunde: string | null) {
        const g = prompt(`Datenbezug für ${kunde ?? 'diese Lizenz'} sperren? Grund (optional):`);
        if (g === null) return;
        ausfuehren(() => datenbezugApi.sperren('lizenz', fp, g));
    }

    function instanzSperren() {
        const wert = instanz.trim();
        if (!wert) return;
        ausfuehren(async () => {
            await datenbezugApi.sperren('instanz', wert, instanzGrund.trim());
            instanz = instanzGrund = '';
        });
    }
</script>

<div class="section" use:klappbar={'datenbezug'} data-testid="datenbezug">
    <div class="section-header"><strong>Datenbezug</strong></div>
    <p class="hint">
        Selbst gehostete Instanzen holen den Leitstellen-Katalog nur mit gültigem, an die Instanz gebundenem
        Lizenzschlüssel und laufendem Wartungsvertrag (plus 14 Tage). Jede Anfrage steht hier, auch abgelehnte;
        der Schlüssel selbst nur als Fingerabdruck.
    </p>

    {#if fehler}<div class="meldung fehler" role="alert">{fehler}</div>{/if}

    <h4>Lizenzen der letzten {daten.tage} Tage ({daten.lizenzen.length})</h4>
    {#if daten.lizenzen.length === 0}
        <p class="hint">Noch kein Abruf.</p>
    {:else}
        <div class="tabelle">
            <table class="user-table">
                <thead>
                    <tr><th>Kunde</th><th>Instanz</th><th>Abrufe</th><th>Abgelehnt</th><th>IPs</th><th>Zuletzt</th><th></th></tr>
                </thead>
                <tbody>
                    {#each daten.lizenzen as l (l.lizenz_fp)}
                        <tr class:gesperrt={l.gesperrt}>
                            <td>
                                {l.kunde ?? '–'}{#if l.lizenz_id} <span class="klein">({l.lizenz_id})</span>{/if}<br />
                                <code title={l.lizenz_fp}>{kurz(l.lizenz_fp)}</code>
                            </td>
                            <td>{#each l.instanzen as i}<code>{i}</code> {/each}</td>
                            <td>{l.abrufe}</td>
                            <td>{l.abgelehnt}</td>
                            <td>{l.ips}</td>
                            <td>{zeit(l.zuletzt)}<br /><span class="klein">{grund(l.letztes_ergebnis)}</span></td>
                            <td>
                                {#if l.gesperrt}
                                    <span class="marke">gesperrt</span>
                                {:else}
                                    <button class="btn-small" disabled={laeuft}
                                        onclick={() => lizenzSperren(l.lizenz_fp, l.kunde)}>Sperren</button>
                                {/if}
                            </td>
                        </tr>
                    {/each}
                </tbody>
            </table>
        </div>
    {/if}

    {#if daten.abgelehnt.length}
        <h4>Abgelehnt ({daten.abgelehnt.length})</h4>
        <ul class="liste">
            {#each daten.abgelehnt as a, i (i)}
                <li title={daten.gruende[a.ergebnis] ?? ''}>
                    <span>{zeit(a.zeit)} · <strong>{grund(a.ergebnis)}</strong> · {a.kunde ?? 'ohne Lizenz'}
                        {#if a.instanz} · <code>{a.instanz}</code>{/if}{#if a.ip} · {a.ip}{/if}</span>
                </li>
            {/each}
        </ul>
    {/if}

    <h4>Sperren ({daten.sperren.length})</h4>
    {#if daten.sperren.length}
        <ul class="liste">
            {#each daten.sperren as s (s.id)}
                <li>
                    <span>{s.art === 'lizenz' ? 'Lizenz' : 'Instanz'} <code>{s.art === 'lizenz' ? kurz(s.wert) : s.wert}</code>
                        {#if s.grund} · {s.grund}{/if} · seit {zeit(s.seit)}{#if s.von} · {s.von}{/if}</span>
                    <button class="btn-small" disabled={laeuft}
                        onclick={() => ausfuehren(() => datenbezugApi.entsperren(s.id))}>Entsperren</button>
                </li>
            {/each}
        </ul>
    {/if}
    <form class="neu" onsubmit={(ev) => { ev.preventDefault(); instanzSperren(); }}>
        <input type="text" placeholder="Instanzkennung sperren" bind:value={instanz} maxlength="64" />
        <input type="text" placeholder="Grund (optional)" bind:value={instanzGrund} maxlength="500" />
        <button class="btn-small" type="submit" disabled={laeuft || !instanz.trim()}>Sperren</button>
    </form>
</div>

<style>
    .section { background: var(--surface-1); border: 1px solid var(--border); border-radius: 8px; padding: 1rem; margin-bottom: 1rem; }
    .section-header { display: flex; justify-content: space-between; align-items: center; gap: .5rem; margin-bottom: .5rem; }
    .hint { color: var(--text-muted); font-size: var(--text-sm); margin: .3rem 0; }
    code { background: var(--surface-2); padding: .05rem .3rem; border-radius: 3px; font-size: var(--text-xs); }
    h4 { margin: .8rem 0 .35rem; font-size: var(--text-sm); color: var(--text-1); }
    .tabelle { overflow-x: auto; }
    .klein { font-size: var(--text-xs); color: var(--text-muted); }
    tr.gesperrt td { color: var(--text-muted); }
    .marke { font-size: var(--text-xs); padding: .1rem .4rem; border-radius: 4px; background: rgba(239, 68, 68, .14); border: 1px solid rgba(239, 68, 68, .5); }
    .liste { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: .35rem; }
    .liste li { display: flex; justify-content: space-between; align-items: center; gap: .5rem; flex-wrap: wrap;
        padding: .4rem .6rem; border: 1px solid var(--border); border-radius: 6px; font-size: var(--text-sm); color: var(--text-2); }
    .neu { display: flex; gap: .4rem; flex-wrap: wrap; margin-top: .5rem; }
    .neu input { flex: 1 1 10rem; min-width: 0; padding: .3rem .5rem; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-2); color: var(--text-1); }
    .meldung { padding: .45rem .7rem; border-radius: 6px; font-size: var(--text-sm); margin: .4rem 0; color: var(--text-1); }
    .meldung.fehler { background: rgba(239, 68, 68, .14); border: 1px solid rgba(239, 68, 68, .5); }
    .btn-small { padding: .3rem .6rem; font-size: .8rem; border-radius: 6px; cursor: pointer; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-1); }
    .btn-small:disabled { opacity: .5; cursor: default; }
</style>
