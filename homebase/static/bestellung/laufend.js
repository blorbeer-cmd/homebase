/* Laufende Bestellungen: Fortschritt und „Abbrechen“ über der Ansicht, auch wenn das Bestellfenster oder die App geschlossen war oder ein anderes Gerät
   bestellt hat. Der Dienst nennt sie (GET bestellungen, im Status dasselbe Feld); diese Datei sendet nur den Wunsch abzubrechen. */
import {ansichtAbgleichen} from "./ansicht.js";
import {abbruchHinweis, beidesLesen, stoppHinweis} from "./auftrag.js";
import {ergebnisAnzeigen, ergebnisZeigen, hinweisEntfernen} from "./ergebnis.js";
import {fensterOeffnen} from "./fenster.js";
import {$, el} from "./grund.js";
import {app, zustand} from "./zustand.js";

const ABSTAND_MS = 2000;
const TITEL = {bestellen: "Bestellung läuft", abbestellen: "Abbestellung läuft", beides: "Ab- und Bestellung läuft"};
let timer = null, nummer = 0;

/* Die Leiste für die Ansicht. Ohne laufenden Auftrag ist sie verborgen und nimmt keinen Platz ein. */
export function laufendLeiste() {
  const leiste = el("section", {id: "bestellung-laeuft", klasse: "laufend", "aria-label": "Laufende Bestellungen"});
  fuellen(leiste);
  return leiste;
}

function zeile(b) {
  const knopf = el("button", {klasse: "knopf gefahr", type: "button", onclick: () => abbrechen(b.id)}, "Abbrechen");
  const zahl = el("span", {klasse: "muted small", "data-lauf-zahl": ""});
  return el("div", {klasse: "lauf", "data-lauf": b.id}, el("div", {klasse: "lauf-text"}, el("strong", {}, b.automatik ? "Automatische Bestellung läuft" : TITEL[b.aktion]), zahl),
    b.automatik ? null : knopf, el("progress", {"aria-label": "Bearbeitete Tage"}), el("p", {klasse: "lauf-fehler small", role: "alert", hidden: true}));
}

/* An Ort und Stelle aktualisieren: Fokus und Berührung auf „Abbrechen“ gehen durch den nächsten Stand nicht verloren. */
function fuellen(leiste) {
  const {laufend, ohneAntwort} = zustand.bestellungen;
  for (const alt of [...leiste.children]) if (!laufend.some((b) => b.id === alt.dataset.lauf)) alt.remove();
  for (const b of laufend) {
    let z = [...leiste.children].find((k) => k.dataset.lauf === b.id);
    if (!z) { z = zeile(b); leiste.append(z); }
    const balken = z.querySelector("progress"), knopf = z.querySelector("button");
    balken.max = b.gesamt || 1; balken.value = b.bearbeitet;
    z.querySelector("[data-lauf-zahl]").textContent = ohneAntwort ? "Gerade keine Verbindung, der Stand ist unbekannt"
      : (b.gesamt && b.bearbeitet >= b.gesamt ? "Ergebnis wird geprüft …" : `${b.bearbeitet} von ${b.gesamt} bearbeitet`);
    const abbruch = b.abbruch || b.abbruchLaeuft, fehler = z.querySelector(".lauf-fehler"), text = (!abbruch && b.fehler) || "";
    if (fehler.textContent !== text) fehler.textContent = text;  // nur bei einer Änderung: Vorleser sagen es einmal an
    fehler.hidden = !text;
    if (knopf) { knopf.disabled = !!abbruch; knopf.textContent = abbruch ? "Wird abgebrochen …" : "Abbrechen"; }
  }
  leiste.hidden = !laufend.length;
}
function zeigen() { const leiste = $("#bestellung-laeuft"); if (leiste) fuellen(leiste); }

/* Wie „Bestellung abbrechen“ im Fenster: Gesendetes bleibt, danach wird nichts mehr gesendet. */
async function abbrechen(id) {
  const eintrag = () => zustand.bestellungen.laufend.find((b) => b.id === id);
  const setzen = (werte) => { const b = eintrag(); if (b) Object.assign(b, werte); zeigen(); };
  setzen({abbruchLaeuft: true, fehler: null});
  const r = await app.api("POST", "bestellen/abbrechen", {anfrage_id: id});
  if (r.ok) setzen({abbruchLaeuft: false, abbruch: true});
  else setzen({abbruchLaeuft: false, fehler: r.daten.fehler || "Abbrechen hat nicht geklappt. Bitte noch einmal versuchen."});
}

/* Den Stand des Dienstes übernehmen. Rückgabe: ob ein Auftrag begonnen hat oder zu Ende ist (dann ändern sich auch die Tage der Ansicht). */
export function bestellungenUebernehmen(daten) {
  if (!daten) return false;
  nummer += 1;  // eine noch laufende Abfrage ist damit überholt
  const kennungen = (liste) => liste.map((b) => b.id).join();
  const wechsel = kennungen(zustand.bestellungen.laufend) !== kennungen(daten.laufend);
  // Was nur diese Seite weiß (ein Abbruch ist unterwegs oder gescheitert), bleibt über die nächste Abfrage hinaus stehen.
  const alt = Object.fromEntries(zustand.bestellungen.laufend.map((b) => [b.id, b]));
  zustand.bestellungen = {laufend: daten.laufend.map((b) => ({...b, abbruchLaeuft: alt[b.id]?.abbruchLaeuft, fehler: alt[b.id]?.fehler})), ohneAntwort: false};
  zeigen();
  for (const f of daten.fertig) fertigZeigen(f);
  for (const h of document.querySelectorAll("#ergebnis-hinweis [data-vom-dienst]"))  // inzwischen auf einem anderen Gerät angesehen
    if (!daten.fertig.some((f) => f.id === h.dataset.auftrag)) hinweisEntfernen(h.dataset.auftrag);
  planen();
  return wechsel;
}

/* Fragt nach, solange etwas läuft oder diese Seite auf eine Antwort wartet. */
export function planen(abstand = ABSTAND_MS) {
  clearTimeout(timer);
  if (zustand.bestellungen.laufend.length || zustand.wartet.size) timer = setTimeout(nachsehen, abstand);
}

async function nachsehen() {
  if (document.hidden || !app.sichtbar()) return planen();
  const nr = ++nummer;
  const r = await app.api("GET", "bestellungen");
  if (nr !== nummer) return;
  if (!r.ok) { zustand.bestellungen.ohneAntwort = true; zeigen(); planen(); return; }
  if (!bestellungenUebernehmen(r.daten)) return;
  const ok = await app.statusLaden();  // nennt auch Aufträge, die nichts gesendet haben (abschluesse)
  if (app.sichtbar()) await ansichtAbgleichen(ok);
}

/* Ein fertiger Auftrag, dessen Ergebnis noch keine Seite gezeigt hat: als Hinweis mit „Ansehen“. Wartet diese Seite selbst auf die Antwort, zeigt sie das
   Ergebnis dort. */
function fertigZeigen(f) {
  if (zustand.wartet.has(f.id) || zustand.gezeigt.has(f.id)) return;
  if (document.querySelector(`#ergebnis-hinweis [data-auftrag="${CSS.escape(f.id)}"][data-fertig]`)) return;
  ergebnisAnzeigen({marke: -1, id: f.id}, () => fertigOeffnen(f), f.abgebrochen ? "Eine Bestellung wurde abgebrochen. " : undefined);
  document.querySelector(`#ergebnis-hinweis [data-auftrag="${CSS.escape(f.id)}"]`)?.setAttribute("data-vom-dienst", "");
}

async function fertigOeffnen(f) {
  const s = f.beides ? await beidesLesen(f.id) : await auftragLesen(f.id);
  if (s.status !== "fertig") {
    fensterOeffnen("Ergebnis nicht geladen", el("p", {klasse: "meldung schlecht"}, "Das Ergebnis der Bestellung ließ sich gerade nicht laden. Der Hinweis erscheint gleich wieder. Bitte nicht erneut bestellen."),
      el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Schließen"));
    return false;  // nicht gezeigt: Der Dienst hält es weiter vor
  }
  const [erster, zweiter] = f.beides ? [s.ergebnis.abbestellen, s.ergebnis.bestellen] : [s.ergebnis, null];
  ergebnisZeigen(erster, zweiter, f.stopp ? stoppHinweis(f.stopp, f.abgebrochen, erster) : (f.abgebrochen ? abbruchHinweis(erster, zweiter) : null));
  return true;
}

/* Stand eines Auftrags: {status: "laeuft" | "fertig" | "unbekannt" | "ohne", ergebnis}; „ohne“: keine Antwort des Dienstes. */
export async function auftragLesen(id) {
  const s = await app.api("GET", "auftrag/" + encodeURIComponent(id));
  return s.ok ? s.daten : {status: "ohne"};
}
