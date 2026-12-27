/* Schmale Zeile am oberen Rand, solange MensaMax gelesen oder bestellt wird: in jedem Bereich der App und in der Bestellansicht, sobald die ausführliche
   Leiste („Abruf läuft“, „Bestellung läuft“) aus dem Bild gescrollt ist. Sie nennt nur den Fortschritt, keine Namen; Antippen führt zur Leiste mit „Abbrechen“. */
import {ruhig} from "./bewegung.js";
import {$, el, symbol} from "./grund.js";
import {app, zustand} from "./zustand.js";

const TITEL = {bestellen: "Bestellung läuft", abbestellen: "Abbestellung läuft", beides: "Ab- und Bestellung läuft"};
const TITEL_WARTET = {bestellen: "Bestellung wartet", abbestellen: "Abbestellung wartet", beides: "Ab- und Bestellung wartet"};
const RAND = 8;  // so viel der Leiste muss unter dem oberen Rand frei liegen, damit sie als sichtbar gilt
let hinfuehren = false;  // angetippt in einem anderen Bereich: Die Leiste kommt in Sicht, sobald die Bestellansicht steht

/* Was läuft, das Wichtigste zuerst: was angehalten ist und jemanden braucht, dann Bestellungen, Abruf und Wartendes. */
function vorgaenge() {
  const {laufend, ohneAntwort} = zustand.bestellungen, abruf = zustand.abrufLauf;
  const bestellungen = laufend.map((b) => ({leiste: "#bestellung-laeuft", rang: b.angehalten ? 0 : b.wartet ? 3 : 1, halt: !!b.angehalten,
    titel: b.angehalten ? "Bestellung angehalten" : b.automatik ? "Automatische Bestellung läuft" : (b.wartet ? TITEL_WARTET : TITEL)[b.aktion],
    text: ohneAntwort ? "Keine Verbindung" : b.angehalten ? "Bitte prüfen" : b.wartet ? "" : b.abbruch || b.abbruchLaeuft ? "Wird abgebrochen …"
      : b.gesamt && b.bearbeitet >= b.gesamt ? "Wird geprüft …" : `${b.bearbeitet} von ${b.gesamt}`,
    wert: b.wartet ? null : b.bearbeitet, max: b.gesamt || 1}));
  const f = abruf?.fortschritt;
  const lesen = abruf ? [{leiste: "#abruf-laeuft", rang: 2, titel: "Abruf läuft",
    text: abruf.ohneAntwort ? "Keine Verbindung" : abruf.abbruch || abruf.abbruchLaeuft ? "Wird abgebrochen …"
      : f ? `${f.kinder > 1 ? `Kind ${f.kind_nr} von ${f.kinder}, ` : ""}Woche ${f.woche_nr} von ${f.wochen}` : "Wird gestartet …",
    wert: f ? (f.kind_nr - 1) * f.wochen + f.woche_nr - 1 : 0, max: f ? f.kinder * f.wochen : 1}] : [];
  return [...bestellungen, ...lesen].sort((a, b) => a.rang - b.rang);
}

function zeileAnlegen() {
  const knopf = el("button", {klasse: "laufzeile-knopf", type: "button", title: "Einzelheiten und Abbrechen", onclick: hin},
    el("strong", {}), el("span", {klasse: "laufzeile-text"}), el("span", {klasse: "laufzeile-mehr"}), symbol("weiter"));
  const zeile = el("section", {id: "laufzeile", "aria-label": "Laufender Vorgang bei MensaMax", hidden: true}, knopf, el("progress", {"aria-label": "Fortschritt"}));
  $("#banner").before(zeile);  // über Banner und Hinweisen: So bleibt die Reihenfolge beim Scrollen dieselbe
  return zeile;
}

/* Nach jeder Änderung des Standes und sobald die ausführliche Leiste ins Bild kommt, es verlässt oder verschwindet. An Ort und Stelle: Fokus und Berührung bleiben. */
export function laufzeileZeigen() {
  const alle = vorgaenge(), v = alle[0];
  if (!v) hinfuehren = false;
  const zeile = $("#laufzeile") || (v && zeileAnlegen());
  if (!zeile) return;
  const leiste = v && $(v.leiste), daneben = !!leiste && !leiste.hidden;
  zeile.hidden = !v || (daneben && imBild(leiste));
  if (v) {
    const setzen = (ort, text) => { const e = zeile.querySelector(ort); if (e.textContent !== text) e.textContent = text; e.hidden = !text; };
    setzen("strong", v.titel);
    setzen(".laufzeile-text", v.text);
    setzen(".laufzeile-mehr", alle.length > 1 ? `+ ${alle.length - 1} ${alle.length > 2 ? "weitere" : "weiterer"}` : "");
    zeile.classList.toggle("halt", !!v.halt);
    zeile.classList.toggle("schwebt", daneben);  // in der Bestellansicht über dem Inhalt: Beim Scrollen verschiebt sich nichts
    const balken = zeile.querySelector("progress");
    balken.hidden = v.wert == null;
    balken.max = v.max; balken.value = v.wert || 0;
  }
  document.documentElement.style.setProperty("--laufzeile-hoehe", `${zeile.hidden ? 0 : zeile.firstChild.offsetHeight}px`);
}

/* --- Ist die ausführliche Leiste zu sehen? -------------------------------------------------------------------------- */
const oben = () => { const zeile = $("#laufzeile"); return ((zeile && parseFloat(getComputedStyle(zeile).top)) || 0) + RAND; };  // unter einer festen Kopfzeile der App
function imBild(leiste) {
  const r = leiste.getBoundingClientRect();
  return r.height > 0 && r.bottom > oben() && r.top < innerHeight;
}
let waechter = null, beobachtet = [];
const groesse = new ResizeObserver(() => laufzeileZeigen());  // meldet auch das Entfernen einer Leiste, die schon aus dem Bild gescrollt war
function waechterStellen() {
  waechter?.disconnect();
  waechter = new IntersectionObserver(() => {
    laufzeileZeigen();
    if (hinfuehren && app.sichtbar()) zurLeiste();
  }, {rootMargin: `-${Math.round(oben())}px 0px 0px`, threshold: [0, 0.01, 0.5, 1]});
  for (const leiste of beobachtet) waechter.observe(leiste);
}
/* Für jede neu gebaute ausführliche Leiste. Sie meldet sich auch, wenn die Ansicht sie einsetzt oder die App den Bereich wechselt. */
export function leisteBeobachten(leiste) {
  beobachtet = [...beobachtet.filter((l) => l.id !== leiste.id), leiste];
  groesse.observe(leiste);
  waechterStellen();
}
export function laufzeileEinrichten() {
  window.addEventListener("resize", () => { if (beobachtet.length) waechterStellen(); laufzeileZeigen(); });  // die feste Kopfzeile der App hängt von der Breite ab
}

/* --- Antippen -------------------------------------------------------------------------------------------------------- */
function hin() {
  if (app.sichtbar() && zurLeiste()) return;
  hinfuehren = true;
  if (!app.sichtbar()) app.oeffnen();
}
function zurLeiste() {
  const v = vorgaenge()[0], leiste = v && $(v.leiste);
  if (!leiste || leiste.hidden) return false;
  hinfuehren = false;
  leiste.tabIndex = -1;
  leiste.focus({preventScroll: true});  // die Zeile verschwindet gleich
  leiste.scrollIntoView({block: "center", behavior: ruhig() ? "auto" : "smooth"});
  return true;
}
