/* Bestelloberfläche von LunchLoop und homebase: der einzige Einstieg für die App. Vertrag, Pfade und Gestaltung: README.md in diesem Ordner. */
import {neuaufbauNachholen} from "./ansicht.js";
import {wegziehen} from "./bewegung.js";
import {$} from "./grund.js";
import {heutePruefen} from "./heute.js";
import {laufkreisEinrichten} from "./laufkreis.js";
import {meldungenEinrichten} from "./meldung.js";
import {auswahlAnpassen, aktionsMenueSchliessen} from "./leiste.js";
import "./vorschau.js";  // setzt die Vorschaufunktionen in austauschbar; ohne sie hätte der Bestellknopf kein Ziel
import {filterVerlassen} from "./tafel.js";
import {wischenEinrichten} from "./wischen.js";
import {verbinden} from "./zustand.js";

export {ansicht, ansichtAbgleichen, ansichtAufgebaut, statusUebernehmen} from "./ansicht.js";
export {auswahlLeeren, auswahlVerwerfen} from "./auswahl.js";
export {ergebnisListe, ergebnisZeigen} from "./ergebnis.js";
export {fensterFuss, fensterMeldung, fensterOeffnen, schliessenKnopf} from "./fenster.js";
export {$, datumKurz, el, euro, WOCHENTAGE_ALLE, zeit} from "./grund.js";
export {kinderzeichen, kinderzeichenFelder} from "./kinderzeichen.js";
export {ergebnisMeldung, meldungenLeeren, meldungenOffen} from "./meldung.js";
export {zustand} from "./zustand.js";

/* Einmal beim Start der App aufrufen, vor jeder anderen Funktion. angaben: siehe app in zustand.js. */
export function einrichten(angaben) {
  verbinden(angaben);
  document.addEventListener("click", (e) => { if (!e.target.closest?.(".teilknopf")) aktionsMenueSchliessen(); filterVerlassen(e.target); });
  document.addEventListener("focusout", (e) => { if (e.target.closest?.(".filterfeld")) filterVerlassen(e.relatedTarget); });
  window.addEventListener("resize", auswahlAnpassen);
  window.addEventListener("resize", heutePruefen);
  document.addEventListener("scroll", heutePruefen, {passive: true, capture: true});
  for (const fenster of [$("#fenster"), $("#kalender")]) wegziehen(fenster);
  wischenEinrichten();
  laufkreisEinrichten();
  meldungenEinrichten();
  $("#kalender").addEventListener("close", neuaufbauNachholen);
}
