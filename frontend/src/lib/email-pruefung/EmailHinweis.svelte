<script lang="ts">
    /**
     * Hinweis unter einem E-Mail-Feld, wenn das Backend die Adresse abgewiesen
     * hat. Beim vermuteten Tippfehler zwei Knöpfe: den Vorschlag übernehmen
     * oder ausschlagen — eine ähnlich klingende Domain kann echt sein.
     */
    interface Props {
        id: string;
        meldung: string;
        vorschlag?: string | null;
        /** Text des Knopfes, der den Vorschlag ausschlägt. */
        neinLabel?: string;
        onja?: () => void;
        onnein?: () => void;
    }
    let { id, meldung, vorschlag = null, neinLabel = 'Nein, stimmt so', onja, onnein }: Props = $props();
</script>

<div {id} class="email-hinweis" role="alert">
    <p>{meldung}</p>
    {#if vorschlag}
        <div class="knoepfe">
            <button type="button" class="ja" onclick={() => onja?.()}>Ja, {vorschlag}</button>
            <button type="button" class="nein" onclick={() => onnein?.()}>{neinLabel}</button>
        </div>
    {/if}
</div>

<style>
    .email-hinweis {
        margin: -.5rem 0 .85rem;
        font-size: var(--text-sm);
        color: var(--color-primary);
        text-align: left;
    }
    .email-hinweis p { margin: 0; }
    .knoepfe {
        display: flex;
        flex-wrap: wrap;
        gap: .5rem;
        margin-top: .5rem;
    }
    button {
        padding: .4rem .7rem;
        border-radius: 6px;
        font-size: var(--text-sm);
        cursor: pointer;
        overflow-wrap: anywhere;
    }
    .ja {
        border: 1px solid var(--color-primary);
        background: var(--color-primary);
        color: #fff;
        font-weight: 600;
    }
    .nein {
        border: 1px solid var(--border);
        background: transparent;
        color: var(--text-2);
    }
</style>
