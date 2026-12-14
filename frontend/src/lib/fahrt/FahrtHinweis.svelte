<!--
  Dauerhafte Zeile „Fahrt wird aufgezeichnet" auf der Karte von Fahrer-Link
  und Tracking-Ansicht — nicht wegklickbar: Wer fährt, soll wissen, dass seine
  Strecke gespeichert wird (Spec Fahrtaufzeichnung, „Hinweis beim Fahrer").
  Links unten, damit sie weder die Kartenknöpfe (rechts unten) noch die
  Meldungen (oben) verdeckt.
-->
<div class="fahrt-hinweis" role="status" data-testid="fahrt-hinweis">
	<span class="punkt" aria-hidden="true"></span>Fahrt wird aufgezeichnet
</div>

<style>
	.fahrt-hinweis {
		position: absolute; left: .75rem; bottom: calc(.75rem + env(safe-area-inset-bottom, 0px)); z-index: 10;
		display: flex; align-items: center; gap: .4rem; max-width: calc(50% - 1rem);
		padding: .3rem .65rem; border-radius: 14px; background: rgba(15,27,36,.88); color: #fff;
		font-size: var(--text-xs, .75rem); box-shadow: 0 2px 8px rgba(0,0,0,.35); pointer-events: none;
	}
	.punkt { flex: none; width: .55rem; height: .55rem; border-radius: 50%; background: #e23d28; }
	/* Am Telefon hochkant liegen die Kartenknöpfe über der zweizeiligen OSM-Nennung. */
	@media (max-width: 700px) and (orientation: portrait) {
		.fahrt-hinweis { bottom: calc(4rem + env(safe-area-inset-bottom, 0px)); }
	}
</style>
