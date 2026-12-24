/* Den Zeitraum mit dem Finger blättern: nach links wischen zeigt den nächsten, nach rechts den vorherigen, wie die Pfeile um die Länge des Zeitraums.
   Karussell: Der Nachbar-Zeitraum hängt neben dem gezeigten und kommt schon beim Ziehen mit herein. Weit genug oder schnell genug gezogen rastet er ein,
   sonst federn beide zurück. Senkrechtes Scrollen und Vergrößern bleiben beim Browser (touch-action in bestellung.css), ebenso das Verschieben einer
   vergrößerten Seite oder einer Tafel, die breiter als ihr Rahmen ist. Bei „Bewegung reduzieren“ verschiebt sich nichts, der neue Inhalt blendet nur kurz ein. */
import {ruhig} from "./bewegung.js";
import {$, datumKnapp, el, isoPlus} from "./grund.js";
import {wochenKarte} from "./tafel.js";
import {uebersichtNormalisieren} from "./tage.js";
import {uebersichtLeiste} from "./uebersicht.js";
import {uebersichtPfad, wegZumListenanfang, wocheSetzen} from "./zeitraum.js";
import {app, zustand} from "./zustand.js";

const RAND = 20;       // Pixel am Bildschirmrand: Dort beginnt die Zurück-Geste des Handys
const BEGINN = 14;     // erst ab hier gilt es als Wischen
const ABSTAND = 16;    // Pixel zwischen dem Zeitraum und seinem Nachbarn

let zug = null;        // laufende Geste: {id, x, y, zeit, dx, dy, zieht}
let nummer = 0;        // nur die jüngste Geste blättert
const nachbarn = new Map();  // Richtung (1 weiter, -1 zurück) → Element neben dem gezeigten Zeitraum

/* Bewegt wird, was zum Zeitraum gehört: die Wochenliste, mit Detailtafel die Tafel. Immer neu gesucht, weil ein Abgleich sie jederzeit ersetzen kann. */
function flaeche() { return document.querySelector(app.detailtafel ? "#wochenkarte > :is(.tafel-rahmen, .tafel-leer)" : ".wochenliste"); }
function amRichtigenOrt(ziel) { return !!ziel.closest?.(app.detailtafel ? "#wochenkarte" : ".wochenansicht") && !ziel.closest(".filterfeld, .auswahlleiste, .tafel-rahmen.breit, dialog"); }
function vergroessert() { return (window.visualViewport?.scale || 1) > 1.01; }
function frei() { return !vergroessert() && app.sichtbar() && !zustand.laedt && !$("#fenster").open && !$("#kalender").open; }

/* Deutlich mehr seitlich als senkrecht: gilt beim Beginn und noch einmal beim Loslassen, sonst blättert ein Bogen nach oben. */
function seitlich({dx, dy}) { return Math.abs(dx) > 1.4 * Math.abs(dy); }

/* Etwas so berechnen, als wäre schon der Zeitraum ab montag gewählt; danach gilt wieder der gezeigte. */
function mitZeitraum(montag, tun) {
  const {von, eigen, fensterVon, kinder} = zustand, kinderAus = [...zustand.kinderAus];
  const imFenster = fensterVon && montag >= fensterVon && isoPlus(montag, 7 * zustand.spanne) <= isoPlus(fensterVon, 7 * zustand.wochen);
  Object.assign(zustand, {von: montag, eigen: null, fensterVon: imFenster ? fensterVon : null});
  try { return tun(); } finally {
    Object.assign(zustand, {von, eigen, fensterVon, kinder});
    zustand.kinderAus.clear();
    for (const id of kinderAus) zustand.kinderAus.add(id);
  }
}

/* Der Nachbar ist nur ein Bild: nicht bedienbar, nicht vorgelesen und ohne Kennungen, damit Abgleich und Auswahl allein den gezeigten Zeitraum finden. */
function bildVon(u, montag) {
  const bild = mitZeitraum(montag, () => app.detailtafel ? wochenKarte(u.kinder, montag).querySelector(":scope > :is(.tafel-rahmen, .tafel-leer)") : uebersichtLeiste(u, montag));
  for (const kasten of bild.querySelectorAll(".zelle input:checked")) kasten.closest(".zelle").classList.add("gewaehlt");
  for (const teil of [bild, ...bild.querySelectorAll("*")]) {
    for (const {name} of [...teil.attributes]) if (["id", "for", "aria-controls", "aria-labelledby"].includes(name) || (name.startsWith("data-") && !["data-status", "data-kurz", "data-kind", "data-woche"].includes(name))) teil.removeAttribute(name);
  }
  return bild;
}
function enthaelt(u, montag) { return !!u && montag >= u.von && isoPlus(montag, 7 * zustand.spanne) <= isoPlus(u.von, 7 * u.wochen); }

/* Meist liegt der Nachbar im schon geladenen Fenster. Sonst steht dort, dass er geladen wird, bis die Antwort da ist: nie ein Status ohne gültigen Stand. */
async function fuellen(nachbar, montag) {
  if (enthaelt(zustand.uebersicht, montag) && !zustand.unbekannt) { nachbar.replaceChildren(bildVon(zustand.uebersicht, montag)); return; }
  nachbar.replaceChildren(el("p", {klasse: "nachbar-laedt muted"}, `${datumKnapp(montag)} bis ${datumKnapp(isoPlus(montag, 7 * zustand.spanne - 3))} wird geladen …`));
  const {spanne} = zustand, r = await app.api("GET", mitZeitraum(montag, uebersichtPfad));
  if (r.ok && nachbar.isConnected && !zustand.unbekannt && zustand.spanne === spanne && r.daten.kinder.length && enthaelt(r.daten, montag)) nachbar.replaceChildren(bildVon(uebersichtNormalisieren(r.daten), montag));
}

function nachbarZeigen(f, richtung) {
  if (nachbarn.get(richtung)?.parentNode === f.parentNode) return;
  const nachbar = el("div", {klasse: "nachbar", inert: true, "aria-hidden": "true"});
  // Ein neuer Zeitraum beginnt oben: Ist die Liste gescrollt, hängt der Nachbar entsprechend tiefer und steht nach dem Laden an derselben Stelle.
  Object.assign(nachbar.style, {left: f.offsetLeft + "px", top: f.offsetTop - wegZumListenanfang() + "px", width: f.offsetWidth + "px"});
  nachbarn.set(richtung, nachbar);
  f.after(nachbar);
  fuellen(nachbar, isoPlus(zustand.von, richtung * 7 * zustand.spanne));
}
function aufraeumen() {
  for (const nachbar of nachbarn.values()) nachbar.remove();
  nachbarn.clear();
  const f = flaeche();
  if (f) f.style.translate = "";
}
function schrittweite(f) { return f.offsetWidth + ABSTAND; }

/* Der gezeigte Zeitraum und seine Nachbarn bewegen sich immer gemeinsam. */
function verschieben(dx) {
  const f = flaeche();
  if (!f || ruhig()) return;
  if (dx) nachbarZeigen(f, dx < 0 ? 1 : -1);
  f.style.translate = `${dx}px 0`;
  for (const [richtung, nachbar] of nachbarn) nachbar.style.translate = `${dx + richtung * schrittweite(f)}px 0`;
}
function gleitenNach(dx, angaben) {
  const f = flaeche(), teile = [f, ...nachbarn.values()], vorher = teile.map((teil) => teil.style.translate || "0 0");
  verschieben(dx);
  return Promise.allSettled(teile.map((teil, i) => teil.animate([{translate: vorher[i]}, {translate: teil.style.translate}], angaben).finished));
}

async function zurueckfedern() {
  const nr = nummer;
  if (!flaeche() || ruhig()) return;
  await gleitenNach(0, {duration: 260, easing: "cubic-bezier(0.3, 1.4, 0.5, 1)"});
  if (nr === nummer) aufraeumen();  // sonst zieht schon der nächste Finger
}

async function blaettern(richtung) {
  const nr = ++nummer, {von, spanne, eigen} = zustand, alt = flaeche();
  if (!ruhig()) {
    await gleitenNach(-richtung * schrittweite(alt), {duration: 220, easing: "cubic-bezier(0.2, 0.7, 0.3, 1)"});
    if (nr !== nummer) return;  // eine neuere Geste führt den Inhalt
    // Inzwischen anders geblättert, ein Fenster geöffnet oder die Ansicht verlassen: Die Geste verfällt.
    if (!frei() || zustand.von !== von || zustand.spanne !== spanne || zustand.eigen !== eigen) { aufraeumen(); return; }
  }
  const ziel = isoPlus(von, richtung * 7 * spanne);
  try { await wocheSetzen(ziel); } finally { aufraeumen(); }  // bis dahin steht der Nachbar da, wo gleich der geladene Zeitraum steht
  const neu = flaeche();
  if (!neu || neu === alt || zustand.von !== ziel) return;  // nicht geladen (die Ansicht nennt den Grund) oder schon weitergeblättert
  if (ruhig()) neu.animate([{opacity: 0.4}, {opacity: 1}], 140);
  document.querySelector(".wochenwahl-mitte")?.animate([{backgroundColor: "var(--lilac)"}, {}], {duration: 500, easing: "ease-out"});  // der neue Zeitraum leuchtet kurz auf
}

/* Einmal beim Start (index.js). Nur Finger: Mit Maus und Tastatur blättern die Pfeile. */
export function wischenEinrichten() {
  // touch-action gilt schon beim Aufsetzen des Fingers, deshalb steht die Vergrößerung vorher als Klasse fest.
  const merken = () => document.documentElement.classList.toggle("vergroessert", vergroessert());
  window.visualViewport?.addEventListener("resize", merken);
  merken();
  document.addEventListener("pointerdown", (e) => {
    if (zug && !e.isPrimary && e.pointerType === "touch") {  // ein zweiter Finger will vergrößern, nicht blättern
      const {zieht} = zug;
      zug = null;
      if (zieht) zurueckfedern();
      return;
    }
    if (!e.isPrimary || e.pointerType !== "touch" || e.clientX < RAND || e.clientX > document.documentElement.clientWidth - RAND) return;
    if (!amRichtigenOrt(e.target) || !frei() || !flaeche()) return;
    zug = {id: e.pointerId, x: e.clientX, y: e.clientY, zeit: e.timeStamp, dx: 0, dy: 0, zieht: false};
  });
  document.addEventListener("pointermove", (e) => {
    if (e.pointerId !== zug?.id) return;
    zug.dx = e.clientX - zug.x;
    zug.dy = e.clientY - zug.y;
    if (!zug.zieht && Math.abs(zug.dx) > BEGINN && seitlich(zug)) {
      zug.zieht = true;
      nummer += 1;
      for (const teil of [flaeche(), ...nachbarn.values()]) for (const lauf of teil?.getAnimations() || []) lauf.cancel();  // ab jetzt folgt der Inhalt nur dem Finger
    }
    if (zug.zieht) verschieben(zug.dx);
  });
  const ende = (e) => {
    if (e.pointerId !== zug?.id) return;
    const {dx, zeit, zieht} = zug, quer = seitlich(zug), tempo = Math.abs(dx) / Math.max(1, e.timeStamp - zeit), f = flaeche();
    zug = null;
    if (!zieht || !f) return;
    const weit = Math.abs(dx) > Math.min(80, f.offsetWidth / 4) || (Math.abs(dx) > 32 && tempo > 0.4);
    if (e.type === "pointerup" && weit && quer && frei()) blaettern(dx < 0 ? 1 : -1); else zurueckfedern();
  };
  document.addEventListener("pointerup", ende);
  document.addEventListener("pointercancel", ende);
}
