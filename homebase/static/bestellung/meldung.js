/* Meldungen über fertige Aufträge. Jede bleibt gemerkt, bis jemand ihr Ergebnis angesehen hat (meldungenOffen: Liste für die App). Angekündigt wird sie einmal
   als kurze Meldung unten im Bild (#kurzmeldung), die von selbst verschwindet; das bestätigt dem Dienst nichts und verwirft nichts. */
import {$, el, symbol} from "./grund.js";
import {freiUnten} from "./laufkreis.js";
import {app} from "./zustand.js";

const DAUER_MS = 6000, DAUER_PROBLEM_MS = 12000, TAKT_MS = 250;
const RAND = 8;  // px zum Bildrand, wie in bestellung.css
const EINZELN = 2;  // warten mehr, nennt eine Meldung nur ihre Zahl
const SPEICHER = "bestellung-angekuendigt", GEMERKT = 60;

const offen = new Map();  // Kennung -> {id, zeit, text, problem, fertig, oeffnen, vomDienst, angekuendigt}
let zuletztGeoeffnet = 0;  // zählt „Ansehen“: Nur das jüngste zeigt sein Ergebnis
let anzeige = null;       // {karte, eintraege, rest, vorher}

/* --- Schon angekündigt? Übersteht das Neuladen; ein Zwischenstand zählt getrennt vom Ergebnis. ------------------------ */
const schluessel = (m) => `${m.id}|${m.fertig ? "fertig" : "offen"}`;
function gemerkt() {
  try { const liste = JSON.parse(localStorage.getItem(SPEICHER) || "[]"); return Array.isArray(liste) ? liste : []; } catch (_) { return []; }
}
function merken(liste) { try { localStorage.setItem(SPEICHER, JSON.stringify(liste.slice(-GEMERKT))); } catch (_) { /* dann gilt es bis zum Neuladen */ } }

/* --- Liste ------------------------------------------------------------------------------------------------------------ */
/* Neueste zuerst. zeit: ISO-Zeit; fertig: false ist ein Zwischenstand, dessen Ergebnis noch aussteht. */
export function meldungenOffen() {
  return [...offen.values()].map(({id, zeit, text, problem, fertig}) => ({id, zeit, text, problem, fertig, oeffnen: () => oeffnen(id)}))
    .sort((a, b) => Date.parse(b.zeit) - Date.parse(a.zeit));
}
export const istGemeldet = (id, text = null) => { const m = offen.get(id); return !!m?.fertig && (text === null || m.text === text); };

/* Eine Meldung je Auftrag: Ein Ergebnis ersetzt den Zwischenstand desselben Auftrags, nie die Meldung eines anderen. Ist ihre Karte gerade zu sehen, ändert sich
   nur deren Inhalt: Wer „Ansehen“ schon im Fokus hat, verliert es nicht (Review PR #75). */
export function melden({id = "", text, problem = false, fertig = true, zeit = null, vomDienst = null, oeffnen}) {
  const zuSehen = !!id && istInKarte(id);
  if (!zuSehen) meldungEntfernen(id, false);
  const m = {id, text, problem, fertig, vomDienst, oeffnen, zeit: zeit || new Date().toISOString()};
  m.angekuendigt = !!id && gemerkt().includes(schluessel(m));
  offen.set(id, m);
  if (zuSehen) {
    anzeige.eintraege = anzeige.eintraege.map((x) => (x.id === id ? m : x));
    if (!m.angekuendigt) ankuendigen([m]);
    karteFuellen();
    anzeige.rest = dauer();
  }
  app.meldungenGeaendert();
  queueMicrotask(weiter);  // erst wenn die ganze Antwort des Dienstes übernommen ist: Nennt sie mehrere Aufträge, zählt die erste Karte sie zusammen (Review PR #75)
}
export function meldungEntfernen(id, bekannt = true) {
  if (!offen.delete(id)) return;
  ausKarteNehmen(id);
  if (!bekannt) return;
  app.meldungenGeaendert();
  weiter();
}
/* liste: was der Dienst noch vorhält (art: „fertig“ oder „abschluss“). Was fehlt, wurde auf einem anderen Gerät angesehen. */
export function mitDienstAbgleichen(art, liste) {
  for (const {id} of liste) { const m = offen.get(id); if (m?.fertig) m.vomDienst = art; }
  for (const m of [...offen.values()]) if (m.vomDienst === art && !liste.some((x) => x.id === m.id)) meldungEntfernen(m.id);
}
/* Andere Person angemeldet: Ihre Meldungen nennt der Dienst neu. */
export function meldungenLeeren() {
  offen.clear();
  schliessen();
  app.meldungenGeaendert();
}

/* Das Ergebnis zeigen. Erst wenn es wirklich zu sehen war, entfernt quittieren() die Meldung (ergebnis.js); ließ es sich nicht laden, wird sie erneut angekündigt. */
async function oeffnen(id) {
  const m = offen.get(id);
  if (!m) return;
  const nr = ++zuletztGeoeffnet, gilt = () => nr === zuletztGeoeffnet;
  ausKarteNehmen(id);  // die Karte eines anderen Auftrags bleibt, unter dem Fenster steht ihre Zeit still (Review PR #75)
  if ($("#fenster").open) $("#fenster").close();
  let gezeigt = false;
  try { gezeigt = await m.oeffnen(gilt); } catch (_) { gezeigt = false; }
  if (offen.get(id) !== m) return;
  if (!m.fertig || !m.id) return meldungEntfernen(id);
  if (gezeigt !== false) return;
  m.angekuendigt = false;
  merken(gemerkt().filter((s) => s !== schluessel(m)));
  if (gilt()) weiter();  // sonst erst nach dem Fenster des später gewählten Ergebnisses
}

/* --- Kurze Meldung ---------------------------------------------------------------------------------------------------- */
const verdeckt = () => document.hidden || !!document.querySelector("dialog[open]");

function weiter() {
  if (anzeige || verdeckt()) return;
  const neu = [...offen.values()].filter((m) => !m.angekuendigt);
  if (!neu.length) return;
  const eintraege = neu.length > EINZELN ? neu : neu.slice(0, 1);
  ankuendigen(eintraege);
  const karte = el("div", {klasse: "kurzkarte"}, symbol("haken"), el("span", {klasse: "kurztext"}),
    el("button", {klasse: "knopf leise", type: "button", onclick: () => {
      const [erste, ...weitere] = anzeige.eintraege;
      if (weitere.length) { schliessen(); app.meldungenOeffnen(); } else oeffnen(erste.id);
    }}, "Ansehen"));
  anzeige = {karte, eintraege, rest: 0, vorher: null, takt: setInterval(ticken, TAKT_MS)};
  karteFuellen();
  anzeige.rest = dauer();
  karte.addEventListener("focusin", (e) => { if (!karte.contains(e.relatedTarget)) anzeige && (anzeige.vorher = e.relatedTarget); });
  $("#kurzmeldung").append(karte);
  platzieren();
}
const istInKarte = (id) => !!anzeige?.eintraege.some((m) => m.id === id);
function ausKarteNehmen(id) {
  if (!istInKarte(id)) return;
  anzeige.eintraege = anzeige.eintraege.filter((m) => m.id !== id);
  if (anzeige.eintraege.length) karteFuellen(); else schliessen();
}
const problemInKarte = () => anzeige.eintraege.some((m) => m.problem);
const dauer = () => (problemInKarte() ? DAUER_PROBLEM_MS : DAUER_MS);
function ankuendigen(liste) {
  for (const m of liste) m.angekuendigt = true;
  merken([...gemerkt(), ...liste.filter((m) => m.id).map(schluessel)]);
}
/* Text und Zeichen; der Knopf bleibt derselbe. */
function karteFuellen() {
  const {karte, eintraege} = anzeige, problem = problemInKarte();
  karte.classList.toggle("problem", problem);
  karte.querySelector(".symbol").replaceWith(symbol(problem ? "achtung" : "haken"));
  karte.querySelector(".kurztext").textContent = eintraege.length > 1 ? `${eintraege.length} neue Meldungen` : eintraege[0].text;
}
function ticken() {
  platzieren();
  if (verdeckt() || anzeige.karte.matches(":hover, :focus-within")) return;  // wer liest oder tippt, verliert sie nicht
  anzeige.rest -= TAKT_MS;
  if (anzeige.rest <= 0) { schliessen(); weiter(); }
}
function schliessen() {
  if (!anzeige) return;
  const {karte, takt, vorher} = anzeige, fokus = karte.contains(document.activeElement);
  clearInterval(takt);
  anzeige = null;
  karte.remove();
  if (fokus) (vorher?.isConnected ? vorher : $("main"))?.focus({preventScroll: true});
}
/* Über den Leisten, die unten schweben, und über dem Fortschrittskreis. Reicht die Höhe dafür nicht (große Schrift, niedriges Fenster), rückt sie so weit
   nach unten, dass sie ganz im Bild bleibt; eine noch höhere Karte scrollt (Review PR #75). */
function platzieren() {
  const ort = $("#kurzmeldung"), r = ort.getBoundingClientRect();
  const unten = `${Math.max(RAND, Math.min(freiUnten(r.left, r.right, true), innerHeight - r.height - RAND))}px`;
  if (ort.style.getPropertyValue("--unten") !== unten) ort.style.setProperty("--unten", unten);
}

export function meldungenEinrichten() {
  document.body.append(el("div", {id: "kurzmeldung", klasse: "bestellung", role: "status"}));  // von Anfang an da: Nur dann sagen Vorleser an, was darin erscheint
  document.addEventListener("close", () => setTimeout(weiter), true);  // ein Fenster ist zu
  document.addEventListener("visibilitychange", weiter);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && anzeige && !verdeckt()) { schliessen(); weiter(); }
  });
}

/* --- Text ------------------------------------------------------------------------------------------------------------- */
const zahl = (liste) => (Array.isArray(liste) ? liste.length : liste || 0);

/* Was ein Auftrag erreicht hat, etwa „4 Essen bestellt, 1 nicht bestellt“. teile: je Aktion das Ergebnis oder nur seine Zahlen
   (`aktion`, `gebucht`, `nicht_gebucht`, `unklar`, `stand_unbekannt`, `uebersprungen`). Namen stehen nie darin. Rückgabe {text, problem}. */
export function ergebnisMeldung(teile, {abgebrochen = false, stopp = null} = {}) {
  const worte = [];
  let problem = !!stopp && !abgebrochen;
  for (const t of teile.filter(Boolean)) {
    const tat = t.aktion === "abbestellen" ? "abbestellt" : "bestellt", unklar = zahl(t.unklar) + zahl(t.stand_unbekannt);
    let erstes = true;
    for (const [n, was] of [[zahl(t.gebucht), tat], [zahl(t.nicht_gebucht), "nicht " + tat], [unklar, "unklar, bitte prüfen"], [zahl(t.uebersprungen), "übersprungen"]]) {
      if (!n) continue;
      worte.push(`${n} ${erstes ? "Essen " : ""}${was}`);
      erstes = false;
    }
    if (unklar || zahl(t.nicht_gebucht) && !abgebrochen) problem = true;  // nach „Abbrechen“ ist Ungesendetes gewollt
  }
  if (stopp && !abgebrochen) worte.push("nichts bestellt");
  const text = worte.join(", ") || "Nichts gesendet";
  return {text: abgebrochen ? "Abgebrochen: " + text : text, problem};
}
