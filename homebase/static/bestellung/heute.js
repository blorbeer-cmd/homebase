/* „Heute“ in der Wochenliste (ohne Detailtafel): Der Knopf schwebt über der Leiste und erscheint nur, wenn die aktuelle Woche nicht zu sehen ist. */
import {ruhig} from "./bewegung.js";
import {$, dargestellt, el, montagVon, symbol} from "./grund.js";
import {aktuellerZeitraum, zeileUnten} from "./zeitraum.js";
import {heuteIso, zustand} from "./zustand.js";

function heuteBlock() { return document.querySelector(`.wochenliste .wochenblock:has([data-montag="${montagVon(heuteIso())}"])`); }

export function heuteKnopf() {
  return el("button", {klasse: "knopf heute-sprung", type: "button", id: "heute-sprung", title: "Zur aktuellen Woche", hidden: true, onclick: zuHeute}, symbol("runter"), "Heute");
}

/* Zu sehen ist die Woche, wenn zwischen einer festen Kopfzeile der App (scroll-margin-top der Liste) und den schwebenden Leisten unten mindestens eine Fingerbreite von ihr frei liegt. Der Pfeil zeigt, wo sie sonst liegt: nach oben
   (früher) oder nach unten (später). */
const FREI = 44;
export function heutePruefen() {
  const knopf = $("#heute-sprung");
  if (!knopf || !dargestellt(knopf.closest(".auswahlleiste"))) return;
  const block = heuteBlock()?.getBoundingClientRect();  // ohne Block: geblättert oder gesprungen, die Woche steht nicht in der Liste
  const liste = document.querySelector(".wochenliste.ueberblick"), zeile = zeileUnten();
  const oben = liste ? parseFloat(getComputedStyle(liste).scrollMarginTop) : 0;
  const unten = Math.min(innerHeight, (zeile || knopf.closest(".auswahlleiste")).getBoundingClientRect().top);
  knopf.hidden = !!block && block.bottom >= oben + FREI && block.top <= unten - FREI;
  knopf.classList.toggle("nach-oben", block ? block.bottom < oben + FREI : zustand.von > heuteIso());
}

/* Nach jedem Aufbau der Liste: Auch aufgeklappte Wochen und eine höhere Leiste verschieben, was zu sehen ist. Gescrollt und in der Größe geändert: index.js. */
const groesse = new ResizeObserver(() => { hoehenMerken(); heutePruefen(); });
/* Am Handy steht die Zeile mit dem Zeitraum auf der Aktionsleiste: Beide Höhen (mit breiter Schrift mehr) braucht bestellung.css. */
function hoehenMerken() {
  const ansicht = document.querySelector(".wochenansicht");
  for (const [name, teil] of [["--leiste-hoehe", ".auswahlleiste"], ["--zeile-hoehe", ".woche.karte"]]) ansicht?.style.setProperty(name, `${ansicht.querySelector(teil)?.offsetHeight || 0}px`);
}
export function heuteBeobachten() {
  groesse.disconnect();
  for (const teil of document.querySelectorAll(".wochenliste, .wochenansicht :is(.auswahlleiste, .woche.karte)")) groesse.observe(teil);
  hoehenMerken();
  heutePruefen();
}

async function zuHeute() {
  if (zustand.laedt) return;
  if (!heuteBlock()) await aktuellerZeitraum();
  const block = heuteBlock();
  if (!block) return;  // nicht geladen: Die Ansicht zeigt den Fehler
  block.querySelector(".block-kopf").focus({preventScroll: true});  // der Knopf selbst verschwindet gleich
  block.scrollIntoView({block: "center", behavior: ruhig() ? "auto" : "smooth"});
}
