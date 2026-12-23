/* Bestelloberfläche von LunchLoop und homebase: der einzige Einstieg für die App. Vertrag, Pfade und Gestaltung: README.md in diesem Ordner. */
import {neuaufbauNachholen} from "./ansicht.js";
import {wegziehen} from "./bewegung.js";
import {$} from "./grund.js";
import {auswahlAnpassen, aktionsMenueSchliessen} from "./leiste.js";
import "./vorschau.js";  // setzt die Vorschaufunktionen in austauschbar; ohne sie hätte der Bestellknopf kein Ziel
import {verbinden} from "./zustand.js";

export {ansicht, ansichtAbgleichen, ansichtAufgebaut, statusUebernehmen} from "./ansicht.js";
export {auswahlVerwerfen} from "./auswahl.js";
export {ergebnisListe, ergebnisZeigen} from "./ergebnis.js";
export {fensterOeffnen} from "./fenster.js";
export {$, datumKurz, el, euro, WOCHENTAGE_ALLE, zeit} from "./grund.js";
export {kinderzeichen, kinderzeichenFelder} from "./kinderzeichen.js";
export {zustand} from "./zustand.js";

/* Einmal beim Start der App aufrufen, vor jeder anderen Funktion. angaben: siehe app in zustand.js. */
export function einrichten(angaben) {
  verbinden(angaben);
  document.addEventListener("click", (e) => { if (!e.target.closest?.(".teilknopf")) aktionsMenueSchliessen(); });
  window.addEventListener("resize", auswahlAnpassen);
  for (const fenster of [$("#fenster"), $("#kalender")]) wegziehen(fenster);
  $("#kalender").addEventListener("close", neuaufbauNachholen);
}
