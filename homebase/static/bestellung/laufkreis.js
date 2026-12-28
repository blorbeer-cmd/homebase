/* Fortschrittskreis, solange MensaMax gelesen oder bestellt wird, in jedem Bereich der App. Er steht links neben dem Abrufknopf der Ansicht (#laufkreis-oben); ist
   der nicht im Bild oder gibt es keinen, schwebt er unten rechts (#laufkreis). Er nennt nur den Fortschritt, keine Namen. Antippen klappt die ausführliche
   Leiste mit „Abbrechen“ auf (#laufkarte), auch wenn sie in der Bestellansicht schon im Bild ist. */
import {abrufLeiste, fokusAufAbruf} from "./abruf.js";
import {$, dargestellt, el} from "./grund.js";
import {laufendLeiste} from "./laufend.js";
import {app, zustand} from "./zustand.js";

const TITEL = {bestellen: "Bestellung läuft", abbestellen: "Abbestellung läuft", beides: "Ab- und Bestellung läuft"};
const TITEL_WARTET = {bestellen: "Bestellung wartet", abbestellen: "Abbestellung wartet", beides: "Ab- und Bestellung wartet"};
const LEISTEN = ["#bestellung-laeuft", "#abruf-laeuft"];
const UNTEN = ".aktionen.unten, .auswahlleiste, .woche.karte, .heute-sprung";  // was in der Bestellansicht unten schwebt
const ABSTAND = 8;

/* Was läuft, das Wichtigste zuerst: was angehalten ist und jemanden braucht, dann Bestellungen, Abruf und Wartendes. */
function vorgaenge() {
  const {laufend, ohneAntwort} = zustand.bestellungen, abruf = zustand.abrufLauf;
  const bestellungen = laufend.map((b) => ({rang: b.angehalten ? 0 : b.wartet ? 3 : 1, halt: !!b.angehalten,
    titel: b.angehalten ? "Bestellung angehalten" : b.automatik ? "Automatische Bestellung läuft" : (b.wartet ? TITEL_WARTET : TITEL)[b.aktion],
    text: ohneAntwort ? "Keine Verbindung" : b.angehalten ? "Bitte prüfen" : b.wartet ? "" : b.abbruch || b.abbruchLaeuft ? "Wird abgebrochen …"
      : b.gesamt && b.bearbeitet >= b.gesamt ? "Wird geprüft …" : `${b.bearbeitet} von ${b.gesamt}`,
    kurz: ohneAntwort ? "?" : b.angehalten ? "!" : b.wartet || b.abbruch || b.abbruchLaeuft ? "…" : null, wert: b.wartet ? 0 : b.bearbeitet, max: b.gesamt || 1}));
  const f = abruf?.fortschritt, endet = abruf?.abbruch || abruf?.abbruchLaeuft;
  const lesen = abruf ? [{rang: 2, titel: "Abruf läuft",
    text: abruf.ohneAntwort ? "Keine Verbindung" : endet ? "Wird abgebrochen …"
      : f ? `${f.kinder > 1 ? `Kind ${f.kind_nr} von ${f.kinder}, ` : ""}Woche ${f.woche_nr} von ${f.wochen}` : "Wird gestartet …",
    kurz: abruf.ohneAntwort ? "?" : endet || !f ? "…" : null, wert: f ? (f.kind_nr - 1) * f.wochen + f.woche_nr - 1 : 0, max: f ? f.kinder * f.wochen : 1}] : [];
  return [...bestellungen, ...lesen].sort((a, b) => a.rang - b.rang);
}

function kreisAnlegen(id) {
  return el("button", {id, klasse: "laufkreis", type: "button", title: "Einzelheiten und Abbrechen", "aria-expanded": "false", onclick: (e) => antippen(e.currentTarget)}, el("span", {}));
}
/* An Ort und Stelle: Fokus und Berührung überstehen den nächsten Stand. */
function fuellen(kreis, v, weitere) {
  const kurz = v.kurz || (v.max > 99 ? `${Math.floor(100 * v.wert / v.max)} %` : `${v.wert}/${v.max}`);
  const name = [v.titel, v.text, weitere && `${weitere} ${weitere > 1 ? "weitere Vorgänge" : "weiterer Vorgang"}`].filter(Boolean).join(", ");
  if (kreis.firstChild.textContent !== kurz) kreis.firstChild.textContent = kurz;
  if (kreis.getAttribute("aria-label") !== name) kreis.setAttribute("aria-label", name);
  kreis.style.setProperty("--anteil", `${100 * v.wert / v.max}%`);
  kreis.classList.toggle("halt", !!v.halt);
}

/* Nach jeder Änderung des Standes und sobald sich ändert, was im Bild ist. */
export function laufkreisZeigen() {
  const alle = vorgaenge(), v = alle[0];
  const oben = obenZeigen(v, alle.length - 1);
  let schwebend = $("#laufkreis");
  if (v && !schwebend) {
    schwebend = kreisAnlegen("laufkreis");
    document.body.append(schwebend);
  }
  if (!schwebend) return;
  schwebend.hidden = !v || (oben && imBild(oben)) || LEISTEN.some((l) => leisteImBild($(l)));
  if (v) fuellen(schwebend, v, alle.length - 1);
  document.documentElement.classList.toggle("mit-laufkreis", !!v);
  platzieren();
  if (karte) v ? karteAusrichten() : karteSchliessen();
  if (fokusHier && (document.activeElement === document.body || !dargestellt(document.activeElement))) fokusRetten(!!v);
}

/* Verschwindet von selbst, worauf der Fokus stand (Karte, ausführliche Leiste, Zeile darin oder Kreis), geht er auf etwas Sichtbares im selben Bereich: solange etwas läuft auf
   Karte, Leiste oder Kreis, danach auf den Abrufknopf, sonst auf den Eintrag des Bereichs in der Navigation. Der liegt außerhalb des Inhalts, den die App neu zeichnet. */
let fokusHier = false;  // zuletzt stand er dort
const hier = (knoten) => !!knoten?.closest?.(["#laufkarte, .laufkreis", ...LEISTEN].join());
export function fokusRetten(laeuft) {
  fokusHier = false;
  if (document.querySelector("dialog[open]")) return;
  if (laeuft) {
    const leiste = karte ? null : LEISTEN.map($).find(leisteImBild);
    if (leiste) leiste.tabIndex = -1;
    return (karte ?? leiste ?? sichtbarerKreis())?.focus({preventScroll: true});
  }
  const abruf = app.sichtbar() ? $("#abrufen") : app.abrufknopf();
  if (imBild(abruf) && (app.sichtbar() || !abruf.disabled)) return abruf.id === "abrufen" ? fokusAufAbruf() : abruf.focus();
  const bereich = [...document.querySelectorAll('nav [aria-current="page"]')].filter((k) => !k.closest("main"));
  const ziel = [...bereich, ...document.querySelectorAll("main a[href], main button:not(:disabled)")].find(imBild);
  (ziel ?? $("main"))?.focus({preventScroll: true});
}

/* Der Kreis links neben dem Abrufknopf, der dabei stehen bleibt. Wohin der Fokus danach geht, entscheidet fokusRetten. */
function obenZeigen(v, weitere) {
  const ort = v ? app.sichtbar() ? $("#abrufen") : app.abrufknopf() : null, knopf = ort?.hidden ? null : ort, da = $("#laufkreis-oben");
  if (da && (!knopf || da.nextElementSibling !== knopf)) da.remove();
  if (!knopf) return null;
  let kreis = $("#laufkreis-oben");
  if (!kreis) {
    kreis = kreisAnlegen("laufkreis-oben");
    knopf.before(kreis);
    groesse.observe(kreis);
    sicht.observe(kreis);
  }
  fuellen(kreis, v, weitere);
  return kreis;
}

/* --- Was ist im Bild, und wo ist unten Platz? ------------------------------------------------------------------------ */
/* Es zählt die Mitte: So lange lässt sich ein Knopf auch antippen. */
function imBild(knoten) {
  if (!dargestellt(knoten)) return false;
  const r = knoten.getBoundingClientRect(), mitte = (r.top + r.bottom) / 2;
  if (mitte <= 0 || mitte >= innerHeight) return false;
  // Haftende Leisten der App können ihn verdecken; ein offenes Fenster oder die Karte darüber zählt nicht.
  for (const e of document.elementsFromPoint(r.left + r.width / 2, mitte)) {
    if (knoten.contains(e)) return true;
    if (["fixed", "sticky"].includes(getComputedStyle(e).position)) return !!e.closest("dialog, #laufkarte, .laufkreis");
  }
  return true;
}
/* Die ausführliche Leiste genügt nur, solange ihr erstes „Abbrechen“ zu sehen ist (die Automatik hat keins: ihr Text), nicht mit einem letzten Rand. */
function leisteImBild(leiste) {
  const erste = leiste?.querySelector(".lauf");
  return !!erste && imBild(erste.querySelector(":scope > button") ?? erste.querySelector(".lauf-text"));
}
function platzieren() {
  const kreis = $("#laufkreis");
  if (!kreis || kreis.hidden) return;
  kreis.style.setProperty("--unten", `${freiUnten(innerWidth - 72, innerWidth)}px`);
}
/* Abstand vom unteren Rand, ab dem zwischen links und rechts nichts mehr schwebt. mitKreis: auch der schwebende Kreis zählt. */
export function freiUnten(links, rechts, mitKreis = false) {
  let frei = innerHeight;
  for (const e of document.querySelectorAll([UNTEN, app.leistenUnten, mitKreis && "#laufkreis"].filter(Boolean).join())) {
    const r = e.getBoundingClientRect(), schwebt = e.matches(".heute-sprung") || ["fixed", "sticky"].includes(getComputedStyle(e).position);
    if (schwebt && r.height && r.right > links && r.left < rechts && r.bottom > innerHeight / 2 && r.top < innerHeight) frei = Math.min(frei, r.top);
  }
  return Math.max(0, innerHeight - frei) + ABSTAND;
}
const sicht = new IntersectionObserver(() => laufkreisZeigen(), {threshold: [0, 0.5, 1]});
const groesse = new ResizeObserver(() => laufkreisZeigen());  // meldet auch das Entfernen und den Wechsel des Bereichs
/* Für jede neu gebaute ausführliche Leiste. Sie meldet sich auch, wenn die Ansicht sie einsetzt oder die App den Bereich wechselt. */
export function leisteBeobachten(leiste) {
  groesse.observe(leiste);
  sicht.observe(leiste);
}
export function laufkreisEinrichten() {
  let geplant = false;
  const nachher = () => {
    if (geplant || !zustand.bestellungen.laufend.length && !zustand.abrufLauf) return;
    geplant = true;
    requestAnimationFrame(() => { geplant = false; laufkreisZeigen(); });
  };
  window.addEventListener("resize", nachher);
  document.addEventListener("scroll", nachher, {passive: true, capture: true});
  document.addEventListener("focusin", (e) => { fokusHier = hier(e.target); });
  window.addEventListener("hashchange", () => { karteSchliessen(); fokusHier = hier(document.activeElement); nachher(); });
  document.addEventListener("click", (e) => {
    if (!e.target.isConnected || e.target.closest?.("#laufkarte, .laufkreis")) return;
    karteSchliessen();
    fokusHier = hier(document.activeElement);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || !karte || document.querySelector("dialog[open]")) return;
    karteSchliessen();
    laufkreisZeigen();  // ohne die Karte darüber kann der schwebende Kreis fällig sein
    const kreis = sichtbarerKreis();
    imBild(kreis) ? kreis.focus({preventScroll: true}) : fokusRetten(true);  // weggescrollt: auf die ausführliche Leiste, ohne zum Kreis zurückzuspringen
  });
}

/* --- Antippen: die ausführliche Leiste aufklappen --------------------------------------------------------------------- */
let karte = null;
const sichtbarerKreis = () => { const oben = $("#laufkreis-oben"), unten = $("#laufkreis"); return unten && !unten.hidden ? unten : oben; };
function antippen(kreis) {
  if (karte) return karteSchliessen();
  karte = el("div", {id: "laufkarte", role: "group", "aria-label": "Laufende Vorgänge bei MensaMax", tabIndex: -1}, el("div", {klasse: "bestellung"}, laufendLeiste(true), abrufLeiste(true)));
  document.body.append(karte);
  karteAusrichten(kreis);
  karte.focus({preventScroll: true});
}
function karteSchliessen() {
  if (!karte) return;
  karte.remove();
  karte = null;
  for (const k of document.querySelectorAll(".laufkreis")) k.setAttribute("aria-expanded", "false");
}
/* Unter dem Kreis neben dem Abrufknopf, sonst über dem schwebenden; dort, wo mehr Platz ist. */
function karteAusrichten(kreis = sichtbarerKreis()) {
  if (!dargestellt(kreis)) return karteSchliessen();
  const r = kreis.getBoundingClientRect(), darunter = r.top < innerHeight / 2, unterkante = Math.max(r.bottom, 0);
  karte.style.top = darunter ? `${unterkante + ABSTAND}px` : "auto";
  karte.style.bottom = darunter ? "auto" : `${innerHeight - r.top + ABSTAND}px`;
  karte.style.maxHeight = `${(darunter ? innerHeight - unterkante : r.top) - 2 * ABSTAND}px`;
  for (const k of document.querySelectorAll(".laufkreis")) k.setAttribute("aria-expanded", String(k === kreis));
}
