/* „Heute“ in der Wochenliste (ohne Detailtafel): Der Knopf schwebt über der Leiste und erscheint nur, wenn die aktuelle Woche nicht zu sehen ist. */
import {ruhig} from "./bewegung.js";
import {$, dargestellt, el, montagVon, symbol} from "./grund.js";
import {aktuellerZeitraum} from "./zeitraum.js";
import {heuteIso, zustand} from "./zustand.js";

function heuteBlock() { return document.querySelector(`.wochenliste .wochenblock:has([data-montag="${montagVon(heuteIso())}"])`); }

export function heuteKnopf() {
  return el("button", {klasse: "knopf heute-sprung", type: "button", id: "heute-sprung", title: "Zur aktuellen Woche", hidden: true, onclick: zuHeute}, symbol("runter"), "Heute");
}

/* Zu sehen ist die Woche, wenn über der Aktionsleiste mindestens eine Fingerbreite von ihr frei liegt. Der Pfeil zeigt, wo sie sonst liegt: nach oben
   (früher) oder nach unten (später). */
const FREI = 44;
export function heutePruefen() {
  const knopf = $("#heute-sprung");
  if (!knopf || !dargestellt(knopf.closest(".auswahlleiste"))) return;
  const block = heuteBlock()?.getBoundingClientRect();  // ohne Block: geblättert oder gesprungen, die Woche steht nicht in der Liste
  const unten = Math.min(innerHeight, knopf.closest(".auswahlleiste").getBoundingClientRect().top);
  knopf.hidden = !!block && block.bottom >= FREI && block.top <= unten - FREI;
  knopf.classList.toggle("nach-oben", block ? block.bottom < FREI : zustand.von > heuteIso());
}

/* Nach jedem Aufbau der Liste: Auch aufgeklappte Wochen und eine höhere Leiste verschieben, was zu sehen ist. Gescrollt und in der Größe geändert: index.js. */
const groesse = new ResizeObserver(heutePruefen);
export function heuteBeobachten() {
  groesse.disconnect();
  for (const teil of document.querySelectorAll(".wochenliste, .wochenansicht .auswahlleiste")) groesse.observe(teil);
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
