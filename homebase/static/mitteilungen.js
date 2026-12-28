/* Mitteilungen hinter der Glocke: was in den letzten 30 Tagen geschehen ist (homebase/mitteilungen.py). Die Glocke selbst steht in index.html und zieht mit dem
   Kopf der Ansicht um (glockePlatzieren in app.js). Ergebnisse zeigt das Fenster der gemeinsamen Bestelloberfläche; was sie gerade selbst meldet (meldungenOffen),
   steht mit in der Liste, auch wenn der Server es noch nicht nennt. */
import { datumKurz, ergebnisMeldung, ergebnisZeigen, fensterFuss, fensterOeffnen, meldungenOffen, schliessenKnopf } from "./bestellung/index.js";
import { el as elNeu } from "./bestellung/grund.js";

const TAKT_MS = 60 * 1000;
const QUELLEN = { mensamax: "MensaMax", google: "Google Kalender" };

let homebase = null;
let eintraege = [];         // zuletzt vom Server gelesen
let serverHeute = null;     // Datum des Servers in Berlin
let zustand = "laedt";      // laedt, da oder fehler: Dann steht der letzte Stand da
let stand = 0;              // zählt Abfragen und Anmeldungen: Nur die jüngste Antwort gilt
let ergebnisFehler = "";    // bleibt stehen, bis jemand etwas anderes antippt: Ein Abgleich im Hintergrund zeichnet die Liste neu
let gewaehlt = 0;           // zählt Antippen und Öffnen der Liste: Nur das zuletzt gewählte Ergebnis erscheint
const nurHierGelesen = new Set();  // Zwischenstände der Bestelloberfläche, die der Server nicht kennt

const glocke = document.getElementById("glocke");
const dialog = document.getElementById("mitteilungen");
const liste = document.getElementById("mitteilungen-liste");
const alleKnopf = document.getElementById("mitteilungen-alle");
const fehlerZeile = document.getElementById("mitteilungen-fehler");

/* Einmal je Seitenaufruf. anbindung: api, el, icon, wer, heute, nichtAngemeldet, anmelden */
export function starten(anbindung) {
  homebase = anbindung;
  glocke.addEventListener("click", oeffnen);
  glocke.disabled = false;  // vorher ginge ein Tippen ins Leere
  alleKnopf.addEventListener("click", () => gelesen(alle().filter((m) => m.neu)));
  setInterval(() => { if (!document.hidden) laden(); }, TAKT_MS);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) laden(); });
  window.addEventListener("online", () => laden());
}

/* Andere Person angemeldet oder abgemeldet: Nichts von vorher bleibt stehen. */
export function leeren() {
  stand++;
  eintraege = [];
  serverHeute = null;
  zustand = "laedt";
  nurHierGelesen.clear();
  if (dialog.open) dialog.close();
  liste.replaceChildren();
  zeichnen();
}

/* --- Lesen ------------------------------------------------------------------------------------------------------------ */
export async function laden() {
  if (!homebase.wer()) return;
  const nr = ++stand;
  try {
    const daten = await homebase.api("/api/mitteilungen", { nebenbei: true });
    if (nr === stand) uebernehmen(daten);
  } catch (fehler) { if (nr === stand) gescheitert(fehler); }
}
function uebernehmen(daten) {
  eintraege = daten.mitteilungen;
  serverHeute = daten.heute;
  zustand = "da";
  zeichnen();
}
function gescheitert(fehler) {
  if (homebase.nichtAngemeldet(fehler)) return homebase.anmelden();
  zustand = "fehler";
  zeichnen();
}

function darstellung(e) {
  if (e.art === "hinweis") return { text: e.text, problem: e.pruefen, symbol: "info", pfad: `#/organisieren/essen/${e.von}` };
  if (e.art === "stoerung") {
    const wo = e.quelle === "mensamax" ? "#/organisieren/essen" : homebase.eltern() ? "#/profil/quellen" : "#/heute";
    return e.ende ? { text: `${QUELLEN[e.quelle]} war zeitweise nicht lesbar`, zusatz: `Seit ${zeitText(e.ende)} wieder in Ordnung`, symbol: "info", pfad: wo }
      : { text: `${QUELLEN[e.quelle]} ist nicht lesbar`, problem: true, pfad: wo };
  }
  if (e.art === "nichts_gesendet") return e.abgebrochen ? { text: "Bestellung abgebrochen, nichts gesendet", symbol: "info" } : { text: "Eine Bestellung wurde nicht gesendet", problem: true };
  if (e.fehler) return { text: "Die automatische Bestellung hat nicht geklappt", problem: true };
  const m = ergebnisMeldung(e.teile, e);
  return e.art === "automatik" ? { text: `Automatisch: ${m.text}`, problem: m.problem, symbol: "aktualisieren" } : m;
}

/* Alle Mitteilungen, neueste zuerst: {id, stand, zeit, neu, text, problem, zusatz, symbol, pfad, vonHier}. */
function alle() {
  const hier = new Map(meldungenOffen().filter((m) => m.id || !nurHierGelesen.has(m.zeit)).map((m) => [m.id, m]));
  const vomServer = eintraege.map((e) => {
    const vonHier = hier.get(e.id);
    hier.delete(e.id);
    const tage = !e.von ? "" : e.von === e.bis ? datumKurz(e.von) : `${datumKurz(e.von)} bis ${datumKurz(e.bis)}`;
    const d = darstellung(e);
    return { zusatz: [(e.kinder || []).join(", "), tage].filter(Boolean).join(" · "), ...d, id: e.id, stand: e.stand, zeit: e.zeit, neu: e.neu, ergebnis: !d.pfad, vonHier };
  });
  const nurHier = [...hier.values()].map((m) => ({ id: m.id, zeit: m.zeit, text: m.text, problem: m.problem, zusatz: "", neu: !nurHierGelesen.has(m.zeit), vonHier: m }));
  return [...vomServer, ...nurHier].sort((a, b) => Date.parse(b.zeit) - Date.parse(a.zeit));
}

/* --- Anzeigen --------------------------------------------------------------------------------------------------------- */
const uhr = new Intl.DateTimeFormat("de-DE", { hour: "2-digit", minute: "2-digit", timeZone: "Europe/Berlin" });
const tagVon = new Intl.DateTimeFormat("sv-SE", { timeZone: "Europe/Berlin" });
const heute = () => serverHeute || homebase.heute();
function zeitText(iso) {
  const tag = tagVon.format(new Date(iso)), abstand = Math.round((Date.parse(heute()) - Date.parse(tag)) / 86400000);
  return `${abstand === 0 ? "" : abstand === 1 ? "gestern " : `${datumKurz(tag)} `}${uhr.format(new Date(iso))}`;
}

/* Glocke und, falls offen, die Liste. Auch die Bestelloberfläche ruft das, sobald sich ihre Meldungen ändern. */
export function zeichnen() {
  const neu = alle().filter((m) => m.neu), pruefen = neu.some((m) => m.problem);
  const zahl = glocke.querySelector(".glocke-zahl");
  zahl.hidden = !neu.length;
  zahl.textContent = pruefen ? "!" : neu.length > 99 ? "99+" : String(neu.length);
  zahl.classList.toggle("pruefen", pruefen);
  const name = ["Mitteilungen", neu.length ? `${neu.length} neu` : "", pruefen ? "bitte prüfen" : ""].filter(Boolean).join(", ");
  if (glocke.getAttribute("aria-label") !== name) glocke.setAttribute("aria-label", name);
  glocke.title = name;
  if (dialog.open) listeZeichnen();
}

function zeile(m) {
  const { el, icon } = homebase;
  return el("li", {}, el("button", { type: "button", class: `mitteilung${m.problem ? " problem" : ""}${m.neu ? " neu" : ""}`, "data-mitteilung": m.id, onclick: () => zeigen(m) },
    el("span", { class: "mitteilung-symbol", "aria-hidden": "true" }, icon(m.problem ? "warnung" : m.symbol || "ok")),
    el("span", { class: "mitteilung-text" }, el("strong", {}, m.text, m.neu ? el("span", { class: "visually-hidden" }, " (neu)") : null),
      el("small", {}, [m.zusatz, zeitText(m.zeit)].filter(Boolean).join(" · "))),
    icon("rechts")));
}
function listeZeichnen() {
  const { el } = homebase;
  const fokus = liste.contains(document.activeElement) ? document.activeElement.dataset.mitteilung : null;
  const m = alle(), pruefen = m.filter((x) => x.problem && x.neu), rest = m.filter((x) => !pruefen.includes(x));
  const istHeute = (x) => tagVon.format(new Date(x.zeit)) >= heute();
  const abschnitte = [["Bitte prüfen", pruefen], ["Heute", rest.filter(istHeute)], ["Früher", rest.filter((x) => !istHeute(x))]].filter(([, x]) => x.length);
  liste.replaceChildren(...abschnitte.map(([titel, x], i) => el("section", { "aria-labelledby": `mitteilungen-${i}` }, el("h3", { id: `mitteilungen-${i}` }, titel), el("ul", {}, x.map(zeile)))),
    ...(m.length ? [] : [el("p", { class: "muted", role: "status" }, zustand === "laedt" ? "Lädt …" : zustand === "fehler" ? "" : "Noch keine Mitteilungen.")]));
  fehlerZeile.textContent = ergebnisFehler ? ergebnisFehler : zustand !== "fehler" ? "" : m.length ? "Keine Verbindung zu homebase. Neuere Mitteilungen fehlen hier vielleicht." : "Die Mitteilungen ließen sich nicht laden.";
  const hatNeue = m.some((x) => x.neu);
  if (!hatNeue && document.activeElement === alleKnopf) document.getElementById("mitteilungen-titel").focus();
  alleKnopf.hidden = !hatNeue;
  if (fokus !== null) ([...liste.querySelectorAll("[data-mitteilung]")].find((k) => k.dataset.mitteilung === fokus) || document.getElementById("mitteilungen-titel")).focus({ preventScroll: true });
}

/* Die Bestelloberfläche hat eine Meldung mehr oder weniger. */
export function geaendert() { zeichnen(); laden(); }

export function oeffnen() {
  if (dialog.open || !homebase.wer()) return;
  gewaehlt++;
  ergebnisFehler = "";
  dialog.showModal();
  listeZeichnen();
  dialog.scrollTop = 0;
  laden();
}

/* --- Lesen und Ergebnis ansehen --------------------------------------------------------------------------------------- */
/* Als gelesen gilt nur der gezeigte Stand: Hat sich inzwischen etwas geändert, bleibt die Mitteilung neu. */
export async function gelesen(meldungen) {
  for (const m of meldungen) if (!m.stand && m.zeit) nurHierGelesen.add(m.zeit);
  const vomServer = meldungen.filter((m) => m.stand || !m.zeit);  // ohne Zeit: nur die Kennung ist bekannt (app.js)
  if (!vomServer.length) return zeichnen();
  const nr = ++stand;
  try {
    const daten = await homebase.api("/api/mitteilungen/gelesen", { method: "POST", nebenbei: true,
      body: JSON.stringify({ gelesen: vomServer.map(({ id, stand: s }) => ({ id, ...(s ? { stand: s } : {}) })) }) });
    if (nr === stand) uebernehmen(daten);
  } catch (fehler) { if (nr === stand) gescheitert(fehler); }
}

async function zeigen(m) {
  const nr = ++gewaehlt;
  ergebnisFehler = "";
  if (m.pfad) {
    dialog.close();
    if (m.neu) gelesen([m]);
    if (location.hash !== m.pfad) location.hash = m.pfad;
    return;
  }
  if (m.vonHier) {  // die Bestelloberfläche zeigt es selbst und bestätigt es dem Server
    dialog.close();
    await m.vonHier.oeffnen();
    return laden();
  }
  const anmeldung = homebase.wer();
  let e;
  try { e = await homebase.api(`/api/mitteilungen/ergebnis?id=${encodeURIComponent(m.id)}`, { nebenbei: true }); } catch (fehler) {
    if (homebase.nichtAngemeldet(fehler)) return homebase.anmelden();
    if (nr !== gewaehlt || !dialog.open || homebase.wer() !== anmeldung) return;
    ergebnisFehler = fehler.status === 404 ? fehler.message : "Das Ergebnis ließ sich nicht laden. Bitte noch einmal versuchen.";
    return listeZeichnen();
  }
  if (nr !== gewaehlt || !dialog.open || homebase.wer() !== anmeldung) return;  // inzwischen geschlossen oder etwas anderes angetippt
  dialog.close();
  const absatz = (text) => elNeu("p", { klasse: "meldung schlecht" }, text);
  if (!e.teile.length || (e.art === "automatik" && e.text)) fensterOeffnen(m.text, absatz(e.text), fensterFuss(schliessenKnopf()));
  else ergebnisZeigen(e.teile[0], e.teile[1] || null, e.stopp || (e.abgebrochen ? "Die Bestellung wurde abgebrochen. Was schon gesendet war, steht hier." : null));
  if (m.neu) gelesen([{ ...m, stand: e.stand }]);
}
