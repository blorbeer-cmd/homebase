/* Meldungen über fertige Aufträge. Jede bleibt gemerkt, bis jemand ihr Ergebnis angesehen hat (meldungenOffen: Liste für die App). Angekündigt wird sie einmal
   als kurze Meldung unten im Bild (#kurzmeldung), die von selbst verschwindet; das bestätigt dem Dienst nichts und verwirft nichts. */
import {$, el, symbol} from "./grund.js";
import {freiUnten} from "./laufkreis.js";
import {app} from "./zustand.js";

const DAUER_MS = 6000, DAUER_PROBLEM_MS = 12000, TAKT_MS = 250;
const EINZELN = 2;  // warten mehr, nennt eine Meldung nur ihre Zahl
const SPEICHER = "bestellung-angekuendigt", GEMERKT = 60;

const offen = new Map();  // Kennung -> {id, zeit, text, problem, fertig, oeffnen, vomDienst, angekuendigt}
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

/* Eine Meldung je Auftrag: Ein Ergebnis ersetzt den Zwischenstand desselben Auftrags, nie die Meldung eines anderen. */
export function melden({id = "", text, problem = false, fertig = true, zeit = null, vomDienst = null, oeffnen}) {
  meldungEntfernen(id, false);
  const m = {id, text, problem, fertig, vomDienst, oeffnen, zeit: zeit || new Date().toISOString()};
  m.angekuendigt = !!id && gemerkt().includes(schluessel(m));
  offen.set(id, m);
  app.meldungenGeaendert();
  weiter();
}
export function meldungEntfernen(id, bekannt = true) {
  if (!offen.delete(id)) return;
  if (anzeige?.eintraege.some((m) => m.id === id)) schliessen();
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
  schliessen();
  if ($("#fenster").open) $("#fenster").close();
  let gezeigt = false;
  try { gezeigt = await m.oeffnen(); } catch (_) { gezeigt = false; }
  if (offen.get(id) !== m) return;
  if (!m.fertig || !m.id) return meldungEntfernen(id);
  if (gezeigt !== false) return;
  m.angekuendigt = false;
  merken(gemerkt().filter((s) => s !== schluessel(m)));
  weiter();
}

/* --- Kurze Meldung ---------------------------------------------------------------------------------------------------- */
const verdeckt = () => document.hidden || !!document.querySelector("dialog[open]");

function weiter() {
  if (anzeige || verdeckt()) return;
  const neu = [...offen.values()].filter((m) => !m.angekuendigt);
  if (!neu.length) return;
  const viele = neu.length > EINZELN, eintraege = viele ? neu : neu.slice(0, 1), problem = eintraege.some((m) => m.problem);
  for (const m of eintraege) m.angekuendigt = true;
  merken([...gemerkt(), ...eintraege.filter((m) => m.id).map(schluessel)]);
  const karte = el("div", {klasse: "kurzkarte" + (problem ? " problem" : "")}, symbol(problem ? "achtung" : "haken"),
    el("span", {klasse: "kurztext"}, viele ? `${neu.length} neue Meldungen` : neu[0].text),
    el("button", {klasse: "knopf leise", type: "button", onclick: () => { if (viele) { schliessen(); app.meldungenOeffnen(); } else oeffnen(neu[0].id); }}, "Ansehen"));
  anzeige = {karte, eintraege, rest: problem ? DAUER_PROBLEM_MS : DAUER_MS, vorher: null, takt: setInterval(ticken, TAKT_MS)};
  karte.addEventListener("focusin", (e) => { if (!karte.contains(e.relatedTarget)) anzeige && (anzeige.vorher = e.relatedTarget); });
  $("#kurzmeldung").append(karte);
  platzieren();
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
/* Über den Leisten, die unten schweben, und über dem Fortschrittskreis. */
function platzieren() {
  const ort = $("#kurzmeldung"), r = ort.getBoundingClientRect(), unten = `${freiUnten(r.left, r.right, true)}px`;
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
