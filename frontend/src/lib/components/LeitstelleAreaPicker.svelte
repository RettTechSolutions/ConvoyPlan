<script lang="ts" module>
	import { tileUrlTemplate } from '$lib/map/tiles';
    export interface AreaSelection {
        /** Gewählte Gebietsschlüssel (leer bei freiem Polygon). */
        districtCodes: string[];
        /** Hochzuladende Grenze (GeoJSON), oder null wenn keine neue Grenze. */
        boundaryFile: File | null;
        /** Das bisherige Gebiet soll beim Speichern entfernt werden (`DELETE …/boundary`). */
        entfernen?: boolean;
    }
</script>

<script lang="ts">
    import * as maplibregl from '$lib/map/maplibre';
    import 'maplibre-gl/dist/maplibre-gl.css';
    import { onMount, onDestroy } from 'svelte';
    import { get } from 'svelte/store';
    import { themeStore } from '$lib/stores/theme';
    import { addRegionMask, applyMapTheme } from '$lib/map/region';
    import { wennStilBereit } from '$lib/map/stilBereit';
    import {
        loadDistricts, districtSubtitle, DISTRICTS_ATTRIBUTION,
        type DistrictFeature, type DistrictProps,
    } from '$lib/geo/districts';
    import { suchen } from '$lib/geo/gebietssuche';

    interface Props {
        initialGeo?: GeoJSON.Geometry | null;
        /**
         * Gespeicherte Gebietsschlüssel der bearbeiteten Leitstelle. Sie werden als
         * Auswahl wiederhergestellt — sonst müsste, wer einen Kreis ergänzt, alle
         * anderen neu anklicken.
         */
        initialCodes?: string[];
        /** Gebietsschlüssel, die bereits durch andere Leitstellen belegt sind. */
        takenCodes?: string[];
        /** Schlüssel → Name der belegenden Leitstelle (für Tooltip). */
        takenOwnerByCode?: Record<string, string>;
        /**
         * Flächen der vorhandenen Leitstellen (GeoJSON der Übersichtskarte), immer
         * als graue Ebene sichtbar. Nötig, weil `takenCodes` nur kennt, was über
         * die Gebietsauswahl entstand — gezeichnete und importierte Grenzen haben
         * keine Schlüssel und fehlten sonst ganz.
         */
        bestand?: GeoJSON.FeatureCollection | null;
        /** Kennungen, die nicht als vergeben gelten (die gerade bearbeitete, bei einer Anpassung auch ihre Vorlage). */
        ausgenommen?: string[];
        onchange?: (sel: AreaSelection | null) => void;
    }

    let {
        initialGeo = null, initialCodes = [], takenCodes = [], takenOwnerByCode = {},
        bestand = null, ausgenommen = [], onchange,
    }: Props = $props();

    let bestandFc = $derived.by((): GeoJSON.FeatureCollection => ({
        type: 'FeatureCollection',
        features: (bestand?.features ?? []).filter(
            (f) => !ausgenommen.includes(String(f.properties?.id ?? '')),
        ),
    }));

    let mapContainer: HTMLDivElement | undefined;
    let map: maplibregl.Map | undefined;
    let mapReady = false;
    let popup: maplibregl.Popup | undefined;

    // Zwei Arten, ein Gebiet anzugeben. Gebiete sind der Normalfall und deshalb
    // gleich aktiv; Zeichnen ist die Ausnahme für Zuständigkeiten ohne Verwaltungsgrenze.
    type Modus = 'gebiete' | 'zeichnen';
    let modus = $state<Modus>('gebiete');
    let polygonCoords = $state<[number, number][]>([]);
    let zeichnetGerade = $state(false);
    // svelte-ignore state_referenced_locally — nur der Anfangswert, danach gehört die Auswahl dem Picker.
    let selectedDistricts = $state<string[]>([...initialCodes]);
    let districtsByCode = $state<Record<string, DistrictFeature>>({});
    let loadError = $state('');
    // Hat die Leitstelle schon ein Gebiet? Dann heißt „leeren" etwas: es beim
    // Speichern entfernen. Ohne vorhandenes Gebiet gibt es nichts zu entfernen.
    // svelte-ignore state_referenced_locally
    const hatteGebiet = !!initialGeo || initialCodes.length > 0;
    let entfernenVorgemerkt = $state(false);

    // Suche
    let suche = $state('');
    let markiert = $state(0);
    let alleGebiete = $derived(Object.values(districtsByCode).map((f) => f.properties));
    let treffer = $derived(suchen(alleGebiete, suche));

    function vergebenAn(code: string): string | undefined {
        return takenOwnerByCode[code];
    }

    function emit() {
        if (selectedDistricts.length > 0) {
            const features = selectedDistricts.map((c) => districtsByCode[c]).filter(Boolean);
            const fc = { type: 'FeatureCollection', features };
            const blob = new Blob([JSON.stringify(fc)], { type: 'application/json' });
            onchange?.({ districtCodes: selectedDistricts, boundaryFile: new File([blob], 'districts.geojson', { type: 'application/json' }) });
        } else if (!zeichnetGerade && polygonCoords.length >= 3) {
            const closed: [number, number][] = [...polygonCoords, polygonCoords[0]];
            const geo = { type: 'Feature', geometry: { type: 'Polygon', coordinates: [closed] }, properties: {} };
            const blob = new Blob([JSON.stringify(geo)], { type: 'application/json' });
            onchange?.({ districtCodes: [], boundaryFile: new File([blob], 'polygon.geojson', { type: 'application/json' }) });
        } else if (entfernenVorgemerkt) {
            onchange?.({ districtCodes: [], boundaryFile: null, entfernen: true });
        } else {
            onchange?.(null);
        }
    }

    function bboxOf(geo: GeoJSON.Geometry): [[number, number], [number, number]] | null {
        let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
        const walk = (a: unknown): void => {
            if (Array.isArray(a) && typeof a[0] === 'number' && typeof a[1] === 'number') {
                const [x, y] = a as [number, number];
                minX = Math.min(minX, x); minY = Math.min(minY, y);
                maxX = Math.max(maxX, x); maxY = Math.max(maxY, y);
            } else if (Array.isArray(a)) {
                for (const c of a) walk(c);
            }
        };
        walk((geo as { coordinates?: unknown }).coordinates ?? []);
        if (!isFinite(minX)) return null;
        return [[minX, minY], [maxX, maxY]];
    }

    function updateDraft(geo?: GeoJSON.Geometry) {
        if (!map) return;
        const src = map.getSource('draft') as maplibregl.GeoJSONSource | undefined;
        if (!src) return;
        if (geo) {
            src.setData({ type: 'Feature', geometry: geo, properties: {} } as GeoJSON.Feature);
            return;
        }
        if (polygonCoords.length < 2) {
            src.setData({ type: 'FeatureCollection', features: [] });
            return;
        }
        if (zeichnetGerade) {
            src.setData({ type: 'Feature', geometry: { type: 'LineString', coordinates: polygonCoords }, properties: {} } as GeoJSON.Feature);
        } else {
            const closed: [number, number][] = [...polygonCoords, polygonCoords[0]];
            src.setData({ type: 'Feature', geometry: { type: 'Polygon', coordinates: [closed] }, properties: {} } as GeoJSON.Feature);
        }
    }

    function districtFilter(codes: string[]): maplibregl.FilterSpecification {
        return ['in', ['get', 'code'], ['literal', codes]] as maplibregl.FilterSpecification;
    }

    function updateDistrictSelected() {
        if (map?.getLayer('districts-selected')) map.setFilter('districts-selected', districtFilter(selectedDistricts));
    }

    function setDistrictPickVisible(visible: boolean) {
        if (!map) return;
        const v = visible ? 'visible' : 'none';
        for (const id of ['districts-fill', 'districts-line', 'districts-taken']) {
            if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility', v);
        }
        const canvas = map.getCanvas();
        if (canvas) canvas.style.cursor = visible ? 'pointer' : 'crosshair';
        if (!visible) popup?.remove();
    }

    function ensureDistrictLayers(fc: GeoJSON.FeatureCollection) {
        if (!map || map.getSource('districts')) return;
        const before = map.getLayer('draft-fill') ? 'draft-fill' : undefined;
        map.addSource('districts', { type: 'geojson', data: fc });
        map.addLayer({ id: 'districts-fill', type: 'fill', source: 'districts', paint: { 'fill-color': '#3b82f6', 'fill-opacity': 0.06 } }, before);
        map.addLayer({ id: 'districts-taken', type: 'fill', source: 'districts', filter: districtFilter(takenCodes), paint: { 'fill-color': '#9ca3af', 'fill-opacity': 0.4 } }, before);
        map.addLayer({ id: 'districts-line', type: 'line', source: 'districts', paint: { 'line-color': '#3b82f6', 'line-width': 1, 'line-opacity': 0.5 } }, before);
        map.addLayer({ id: 'districts-selected', type: 'fill', source: 'districts', filter: districtFilter(selectedDistricts), paint: { 'fill-color': '#e74c3c', 'fill-opacity': 0.35 } }, before);
    }

    async function gebieteLaden() {
        try {
            const { fc, byCode } = await loadDistricts();
            districtsByCode = byCode;
            ensureDistrictLayers(fc);
            updateDistrictSelected();
            setDistrictPickVisible(modus === 'gebiete');
        } catch (e: unknown) {
            loadError = e instanceof Error ? e.message : 'Gebietsdaten konnten nicht geladen werden';
        }
    }

    function modusWaehlen(m: Modus) {
        modus = m;
        zeichnetGerade = m === 'zeichnen' && polygonCoords.length === 0;
        setDistrictPickVisible(m === 'gebiete');
    }

    function umschalten(code: string) {
        entfernenVorgemerkt = false;
        selectedDistricts = selectedDistricts.includes(code)
            ? selectedDistricts.filter((c) => c !== code)
            : [...selectedDistricts, code];
        // Ein gewähltes Gebiet ersetzt ein gezeichnetes Polygon (und die alte Grenze).
        if (polygonCoords.length) { polygonCoords = []; }
        updateDraft();
        updateDistrictSelected();
        emit();
    }

    function hinzufuegen(g: DistrictProps) {
        if (!selectedDistricts.includes(g.code)) umschalten(g.code);
        suche = '';
        markiert = 0;
        const f = districtsByCode[g.code];
        const bb = f ? bboxOf(f.geometry) : null;
        if (bb && map) map.fitBounds(bb, { padding: 40, maxZoom: 9, duration: 400 });
    }

    function sucheTaste(e: KeyboardEvent) {
        if (e.key === 'ArrowDown') { e.preventDefault(); markiert = Math.min(markiert + 1, treffer.length - 1); }
        else if (e.key === 'ArrowUp') { e.preventDefault(); markiert = Math.max(markiert - 1, 0); }
        else if (e.key === 'Enter') {
            // Nie das Formular abschicken, während gesucht wird.
            e.preventDefault();
            const g = treffer[markiert];
            if (g) hinzufuegen(g);
        } else if (e.key === 'Escape' && suche) { e.stopPropagation(); suche = ''; }
    }

    function zeichnenNeu() {
        polygonCoords = [];
        zeichnetGerade = true;
        updateDraft();
        emit();
    }

    function zeichnenFertig() {
        if (polygonCoords.length < 3) return;
        zeichnetGerade = false;
        updateDraft();
        emit();
    }

    function leeren() {
        polygonCoords = [];
        zeichnetGerade = modus === 'zeichnen';
        selectedDistricts = [];
        entfernenVorgemerkt = hatteGebiet;
        updateDistrictSelected();
        updateDraft();
        emit();
    }

    /** Zurück zum gespeicherten Gebiet — als hätte niemand etwas angefasst. */
    function rueckgaengig() {
        entfernenVorgemerkt = false;
        polygonCoords = [];
        zeichnetGerade = false;
        selectedDistricts = [...initialCodes];
        updateDistrictSelected();
        if (selectedDistricts.length === 0 && initialGeo) updateDraft(initialGeo); else updateDraft();
        onchange?.(null);
    }

    onMount(() => {
        if (!mapContainer) return;
        map = new maplibregl.Map({
            container: mapContainer,
            style: {
                version: 8,
                sources: { osm: { type: 'raster', tiles: [tileUrlTemplate()], tileSize: 256, attribution: '© OpenStreetMap' } },
                layers: [{ id: 'osm', type: 'raster', source: 'osm' }],
            },
            center: [10.5, 48.5],
            zoom: 5.5,
            doubleClickZoom: false,
        });

        wennStilBereit(map, () => {
            // Regionsfokus + Hell/Dunkel-Abstimmung (siehe $lib/map/region)
            addRegionMask(map!, get(themeStore));
            applyMapTheme(map!, get(themeStore));
            // Vorhandene Leitstellen unter allem anderen, damit Auswahl und Entwurf darüber liegen.
            map!.addSource('bestand', { type: 'geojson', data: bestandFc });
            map!.addLayer({ id: 'bestand-fill', type: 'fill', source: 'bestand', paint: { 'fill-color': '#9ca3af', 'fill-opacity': 0.35 } });
            map!.addLayer({ id: 'bestand-line', type: 'line', source: 'bestand', paint: { 'line-color': '#6b7280', 'line-width': 1.2, 'line-dasharray': [2, 1] } });
            map!.addSource('draft', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
            map!.addLayer({ id: 'draft-fill', type: 'fill', source: 'draft', paint: { 'fill-color': '#e74c3c', 'fill-opacity': 0.2 } });
            map!.addLayer({ id: 'draft-line', type: 'line', source: 'draft', paint: { 'line-color': '#e74c3c', 'line-width': 2 } });
            mapReady = true;
            if (initialGeo) {
                // Mit wiederhergestellter Auswahl zeigt die Auswahlebene das Gebiet;
                // der Entwurf bliebe sonst stehen, wenn jemand einen Kreis abwählt.
                if (selectedDistricts.length === 0) updateDraft(initialGeo);
                const bb = bboxOf(initialGeo);
                if (bb) map!.fitBounds(bb, { padding: 40, duration: 0 });
            }
            void gebieteLaden();
        });

        const clickHandler = (e: maplibregl.MapMouseEvent) => {
            if (modus === 'gebiete') {
                if (!map!.getLayer('districts-fill')) return;
                const feats = map!.queryRenderedFeatures(e.point, { layers: ['districts-fill'] });
                const code = feats[0]?.properties?.code as string | undefined;
                if (code) umschalten(code);
                return;
            }
            if (!zeichnetGerade) return;
            if (selectedDistricts.length) { selectedDistricts = []; updateDistrictSelected(); }
            entfernenVorgemerkt = false;
            polygonCoords = [...polygonCoords, [e.lngLat.lng, e.lngLat.lat]];
            updateDraft();
        };
        const dblClickHandler = (e: maplibregl.MapMouseEvent) => {
            if (!zeichnetGerade || polygonCoords.length < 3) return;
            e.preventDefault();
            zeichnenFertig();
        };
        const moveHandler = (e: maplibregl.MapMouseEvent) => {
            if (!map || zeichnetGerade) { popup?.remove(); return; }
            // Leitstellen unter dem Zeiger — auch die ohne Gebietsschlüssel.
            const vergeben = map.getLayer('bestand-fill')
                ? [...new Set(map.queryRenderedFeatures(e.point, { layers: ['bestand-fill'] })
                    .map((f) => String(f.properties?.name ?? '')).filter(Boolean))]
                : [];
            if (modus !== 'gebiete' || !map.getLayer('districts-fill')) {
                if (vergeben.length === 0) { popup?.remove(); return; }
                const node = document.createElement('div');
                const strong = document.createElement('strong');
                strong.textContent = vergeben.join(', ');
                node.appendChild(strong);
                const sub = document.createElement('div');
                sub.className = 'ls-popup-sub';
                sub.textContent = 'bereits vergeben';
                node.appendChild(sub);
                if (!popup) popup = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 6, className: 'ls-popup' });
                popup.setLngLat(e.lngLat).setDOMContent(node).addTo(map);
                return;
            }
            const feats = map.queryRenderedFeatures(e.point, { layers: ['districts-fill'] });
            const f = feats[0];
            if (!f) { popup?.remove(); return; }
            const props = f.properties as unknown as DistrictProps;
            const owner = takenOwnerByCode[props.code] ?? (vergeben.length ? vergeben.join(', ') : undefined);
            // Build via DOM/textContent — owner (Leitstellenname) is free text.
            const node = document.createElement('div');
            const strong = document.createElement('strong');
            strong.textContent = props.name ?? '';
            node.appendChild(strong);
            // Land/Bundesland dazu: "Zürich" allein sagt nicht, dass gerade ein
            // Schweizer Kanton und kein deutscher Kreis unter dem Zeiger liegt.
            const sub = document.createElement('div');
            sub.className = 'ls-popup-sub';
            sub.textContent = districtSubtitle(props);
            node.appendChild(sub);
            if (owner) {
                node.appendChild(document.createElement('br'));
                node.appendChild(document.createTextNode(`bereits vergeben an: ${owner}`));
            }
            if (!popup) popup = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 6, className: 'ls-popup' });
            popup.setLngLat(e.lngLat).setDOMContent(node).addTo(map);
        };

        map.on('click', clickHandler);
        map.on('dblclick', dblClickHandler);
        map.on('mousemove', moveHandler);
        map.on('mouseout', () => popup?.remove());
    });

    onDestroy(() => { popup?.remove(); map?.remove(); map = undefined; });

    // Belegte Kreise aktualisieren, wenn sich die Props ändern.
    $effect(() => {
        const codes = takenCodes;
        if (mapReady && map?.getLayer('districts-taken')) map.setFilter('districts-taken', districtFilter(codes));
    });

    // Vorhandene Leitstellen nachziehen, wenn die Liste neu geladen wird.
    $effect(() => {
        const fc = bestandFc;
        if (mapReady) (map?.getSource('bestand') as maplibregl.GeoJSONSource | undefined)?.setData(fc);
    });

    // Karte folgt dem Hell-/Dunkel-Design der App
    $effect(() => {
        const theme = $themeStore;
        if (map) applyMapTheme(map, theme);
    });
</script>

<div class="picker">
    <div class="modi" role="radiogroup" aria-label="Art der Gebietsangabe">
        <button type="button" role="radio" aria-checked={modus === 'gebiete'} class:active={modus === 'gebiete'}
            onclick={() => modusWaehlen('gebiete')}>🗺 Gebiete auswählen</button>
        <button type="button" role="radio" aria-checked={modus === 'zeichnen'} class:active={modus === 'zeichnen'}
            onclick={() => modusWaehlen('zeichnen')}>✏ Fläche zeichnen</button>
    </div>

    {#if modus === 'gebiete'}
        <div class="suche">
            <input
                type="search"
                placeholder="Landkreis, Stadt, Bezirk oder Kanton suchen …"
                aria-label="Gebiet suchen"
                autocomplete="off"
                bind:value={suche}
                oninput={() => (markiert = 0)}
                onkeydown={sucheTaste}
                disabled={alleGebiete.length === 0}
            />
            {#if treffer.length > 0}
                <ul class="treffer" role="listbox" aria-label="Gefundene Gebiete">
                    {#each treffer as g, i (g.code)}
                        <li role="option" aria-selected={i === markiert}>
                            <button type="button" class:markiert={i === markiert}
                                onmouseenter={() => (markiert = i)} onclick={() => hinzufuegen(g)}>
                                <span class="t-name">{selectedDistricts.includes(g.code) ? '✓ ' : ''}{g.name}</span>
                                <span class="t-sub">{districtSubtitle(g)}{vergebenAn(g.code) ? ` · vergeben an ${vergebenAn(g.code)}` : ''}</span>
                            </button>
                        </li>
                    {/each}
                </ul>
            {:else if suche.trim().length >= 2 && alleGebiete.length > 0}
                <p class="poly-hint">Kein Gebiet gefunden.</p>
            {/if}
        </div>
    {:else}
        <div class="zeichnen-leiste">
            {#if zeichnetGerade}
                <span class="poly-hint">Punkte in die Karte klicken · Doppelklick oder „Fertig" schließt die Fläche ({polygonCoords.length} Punkte)</span>
                <button type="button" class="btn-small" onclick={zeichnenFertig} disabled={polygonCoords.length < 3}>✓ Fertig</button>
            {:else}
                <span class="poly-hint">{polygonCoords.length >= 3 ? 'Fläche gezeichnet.' : 'Eigene Grenze, wenn die Zuständigkeit keiner Verwaltungsgrenze folgt.'}</span>
                <button type="button" class="btn-small" onclick={zeichnenNeu}>{polygonCoords.length ? 'Neu zeichnen' : 'Zeichnen beginnen'}</button>
            {/if}
        </div>
    {/if}

    {#if entfernenVorgemerkt}
        <div class="entfernt-hinweis" role="status">
            <span>🗑 Das Gebiet wird beim Speichern entfernt. Die Leitstelle erscheint dann in keinem Kanalwechsel mehr.</span>
            <button type="button" class="btn-small" onclick={rueckgaengig}>Rückgängig</button>
        </div>
    {/if}

    <div class="poly-map" bind:this={mapContainer} data-testid="leitstelle-gebiet-karte" data-vergeben={bestandFc.features.length}></div>

    {#if modus === 'gebiete' && selectedDistricts.length > 0}
        <div class="auswahl" aria-label="Gewählte Gebiete">
            {#each selectedDistricts as code (code)}
                {@const g = districtsByCode[code]?.properties}
                <span class="chip" class:warn={!!vergebenAn(code)} title={vergebenAn(code) ? `auch vergeben an ${vergebenAn(code)}` : (g ? districtSubtitle(g) : code)}>
                    {#if vergebenAn(code)}⚠ {/if}{g?.name ?? code}
                    <button type="button" aria-label={`${g?.name ?? code} entfernen`} onclick={() => umschalten(code)}>×</button>
                </span>
            {/each}
            <button type="button" class="link" onclick={leeren}>{hatteGebiet ? 'Gebiet entfernen' : 'alle entfernen'}</button>
        </div>
    {/if}

    <p class="poly-hint poly-legende">
        {#if bestandFc.features.length > 0}<span class="swatch"></span> grau gestrichelt = bereits vergeben ({bestandFc.features.length} Leitstellen) ·{/if}
        <span class="swatch rot"></span> rot = dieses Gebiet
        {#if modus === 'zeichnen' && polygonCoords.length > 0} · <button type="button" class="link" onclick={leeren}>Fläche verwerfen</button>{/if}
        {#if hatteGebiet && !entfernenVorgemerkt && !(modus === 'gebiete' && selectedDistricts.length > 0) && !(modus === 'zeichnen' && polygonCoords.length > 0)}
            · <button type="button" class="link" onclick={leeren}>Gebiet entfernen</button>
        {/if}
    </p>
    {#if loadError}
        <p class="poly-hint err">{loadError}</p>
    {:else if modus === 'gebiete'}
        <p class="poly-hint">Suchen oder in der Karte anklicken, erneuter Klick entfernt. Grenzen: {DISTRICTS_ATTRIBUTION}</p>
    {/if}
</div>

<style>
    .picker { display: flex; flex-direction: column; gap: .45rem; font-weight: 400; }
    .modi { display: inline-flex; border: 1px solid var(--border); border-radius: 6px; overflow: hidden; align-self: flex-start; }
    .modi button {
        padding: .35rem .7rem; font-size: .8rem; border: none; cursor: pointer;
        background: var(--surface-2, #1e2a3a); color: var(--text-2, #cbd5e1);
    }
    .modi button + button { border-left: 1px solid var(--border); }
    .modi button.active { background: var(--color-primary, #e74c3c); color: #fff; }

    .suche { position: relative; }
    .suche input {
        width: 100%; box-sizing: border-box; padding: .5rem .75rem; border: 1px solid var(--border); border-radius: 6px;
        background: var(--surface-2); color: var(--text-1); font-size: var(--text-sm);
    }
    .suche input:focus { outline: none; border-color: var(--color-primary); }
    .treffer {
        position: absolute; z-index: 5; left: 0; right: 0; top: calc(100% + 2px); margin: 0; padding: .2rem 0;
        list-style: none; background: var(--surface-1); border: 1px solid var(--border); border-radius: 6px;
        box-shadow: 0 6px 18px rgba(0, 0, 0, .35); max-height: 260px; overflow-y: auto;
    }
    .treffer button {
        display: flex; flex-direction: column; align-items: flex-start; width: 100%; padding: .35rem .7rem;
        background: none; border: none; text-align: left; cursor: pointer; color: var(--text-1);
    }
    .treffer button.markiert { background: var(--surface-2); }
    .t-name { font-size: var(--text-sm); }
    .t-sub { font-size: .72rem; color: var(--text-muted); }

    .zeichnen-leiste { display: flex; align-items: center; justify-content: space-between; gap: .5rem; flex-wrap: wrap; }

    .poly-map { height: clamp(260px, 45vh, 420px); border-radius: 6px; overflow: hidden; border: 1px solid var(--border); }

    .auswahl { display: flex; flex-wrap: wrap; gap: .3rem; align-items: center; }
    .chip {
        display: inline-flex; align-items: center; gap: .25rem; padding: .1rem .2rem .1rem .55rem;
        border-radius: 999px; background: rgba(231, 76, 60, .18); border: 1px solid rgba(231, 76, 60, .5);
        font-size: .78rem; color: var(--text-1);
    }
    .chip.warn { background: rgba(245, 158, 11, .18); border-color: rgba(245, 158, 11, .6); }
    .chip button {
        border: none; background: none; color: var(--text-2); cursor: pointer; font-size: .95rem; line-height: 1;
        padding: 0 .3rem; border-radius: 999px;
    }
    .chip button:hover { color: var(--text-1); background: rgba(255, 255, 255, .08); }
    .link { border: none; background: none; color: var(--text-muted); text-decoration: underline; cursor: pointer; font-size: .75rem; padding: 0; }

    .entfernt-hinweis {
        display: flex; align-items: center; justify-content: space-between; gap: .5rem; flex-wrap: wrap;
        padding: .45rem .65rem; border-radius: 6px; font-size: .8rem;
        background: rgba(245, 158, 11, .15); border: 1px solid rgba(245, 158, 11, .55); color: var(--text-1);
    }
    .poly-hint { margin: 0; font-size: .72rem; font-weight: 400; color: var(--text-1); opacity: .65; }
    .poly-hint.err { color: #e74c3c; opacity: 1; }
    .poly-legende { display: flex; align-items: center; gap: .35rem; flex-wrap: wrap; }
    .swatch { display: inline-block; width: .9rem; height: .6rem; background: rgba(156, 163, 175, .35); border: 1px dashed #6b7280; }
    .swatch.rot { background: rgba(231, 76, 60, .3); border: 1px solid #e74c3c; }
    .btn-small {
        padding: .35rem .6rem; font-size: .8rem; border-radius: 6px; cursor: pointer;
        border: 1px solid var(--border); background: var(--surface, #1e2a3a); color: var(--text-1, #e5e7eb);
    }
    .btn-small:disabled { opacity: .5; cursor: default; }
    /* Hover-Tooltip lesbar im Dark-Theme (sonst erbt der Text helle Farbe auf weißem Grund) */
    :global(.ls-popup .maplibregl-popup-content) {
        background: #1e2a3a;
        color: #e5e7eb;
        font-size: .78rem;
        line-height: 1.3;
        padding: .4rem .6rem;
        border-radius: 6px;
        box-shadow: 0 2px 10px rgba(0, 0, 0, .45);
    }
    :global(.ls-popup .ls-popup-sub) {
        opacity: .7;
        font-size: .72rem;
    }
    :global(.ls-popup .maplibregl-popup-tip) {
        border-top-color: #1e2a3a;
        border-bottom-color: #1e2a3a;
    }
</style>
