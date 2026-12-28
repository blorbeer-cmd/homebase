/* Laufende Bestellungen: Fortschritt und „Abbrechen“ über der Ansicht, auch wenn das Bestellfenster oder die App geschlossen war oder ein anderes Gerät
   bestellt hat. Der Dienst nennt sie (GET bestellungen, im Status dasselbe Feld); diese Datei sendet nur den Wunsch abzubrechen. */
import {abrufSperreAnwenden} from "./abruf.js";
import {ansichtAbgleichen} from "./ansicht.js";
import {abbruchHinweis, beidesLesen, stoppHinweis} from "./auftrag.js";
import {ergebnisAnzeigen, ergebnisZeigen} from "./ergebnis.js";
import {fensterFuss, fensterOeffnen, schliessenKnopf} from "./fenster.js";
import {$, datumKnapp, datumKurz, einzeln, el} from "./grund.js";
import {laufkreisZeigen, leisteBeobachten} from "./laufkreis.js";
import {ergebnisMeldung, istGemeldet, mitDienstAbgleichen} from "./meldung.js";
import {app, zustand} from "./zustand.js";

const ABSTAND_MS = 2000;
const TITEL = {bestellen: "Bestellung läuft", abbestellen: "Abbestellung läuft", beides: "Ab- und Bestellung läuft"};
const TITEL_WARTET = {bestellen: "Bestellung wartet", abbestellen: "Abbestellung wartet", beides: "Ab- und Bestellung wartet"};
let timer = null, nummer = 0;
let ansichtVeraltet = false;  // ein Auftrag hat begonnen, eine Woche abgeschlossen oder ist zu Ende: Damit ändern sich auch die Tage der Ansicht
let gesendet = null;  // Auftrag, den das offene Fenster gerade gesendet hat: {id, knopf, status, wartet}, danach {fertig: true}

/* Die Leiste für die Ansicht oder (karte) zum Aufklappen am Kreis (laufkreis.js). Ohne laufenden Auftrag ist sie verborgen und nimmt keinen Platz ein. */
export function laufendLeiste(karte = false) {
  const leiste = el("section", {id: karte ? "laufkarte-bestellung" : "bestellung-laeuft", klasse: "laufend", "aria-label": "Laufende Bestellungen"});
  fuellen(leiste);
  if (!karte) leisteBeobachten(leiste);
  return leiste;
}

/* Worum es geht, etwa „Ben · Di., 08.12.“: unterscheidet mehrere Bestellungen, auch im Namen der Knöpfe. */
function worum(b) {
  const namen = (zustand.kinder || []).filter((k) => b.kinder?.includes(k.id)).map((k) => k.name).join(", ");
  const tage = !b.von ? "" : b.von === b.bis ? datumKurz(b.von) : `${datumKnapp(b.von)} bis ${datumKnapp(b.bis)}`;
  return [namen, tage].filter(Boolean).join(" · ");
}

function zeile(b) {
  const knopf = el("button", {klasse: "knopf gefahr", type: "button", onclick: () => abbrechen(b.id)}, "Abbrechen");
  const zahl = el("span", {klasse: "muted small", "data-lauf-zahl": ""});
  return el("div", {klasse: "lauf", "data-lauf": b.id}, el("div", {klasse: "lauf-text"}, el("strong", {}, b.automatik ? "Automatische Bestellung läuft" : TITEL[b.aktion]), el("span", {klasse: "small", "data-lauf-worum": ""}), zahl),
    b.automatik ? null : knopf, el("progress", {"aria-label": "Bearbeitete Tage"}), el("div", {klasse: "lauf-halt small", role: "status", hidden: true}, el("p", {}),
      el("button", {klasse: "knopf", type: "button", onclick: (e) => fortsetzen(b.id, e.currentTarget)}, "Fortsetzen")), el("p", {klasse: "lauf-fehler small", role: "alert", hidden: true}));
}

/* An Ort und Stelle aktualisieren: Fokus und Berührung auf „Abbrechen“ gehen durch den nächsten Stand nicht verloren. */
function fuellen(leiste) {
  const {laufend, ohneAntwort} = zustand.bestellungen;
  for (const alt of [...leiste.children]) if (!laufend.some((b) => b.id === alt.dataset.lauf)) alt.remove();
  for (const b of laufend) {
    let z = [...leiste.children].find((k) => k.dataset.lauf === b.id);
    if (!z) { z = zeile(b); leiste.append(z); }
    const balken = z.querySelector("progress"), knopf = z.querySelector(":scope > button"), halt = z.querySelector(".lauf-halt");
    if (!b.automatik) z.querySelector("strong").textContent = (b.wartet ? TITEL_WARTET : TITEL)[b.aktion];
    const thema = worum(b), benennen = (k, was) => { const name = thema ? `${was}: ${thema}` : was; if (k.getAttribute("aria-label") !== name) k.setAttribute("aria-label", name); };
    z.querySelector("[data-lauf-worum]").textContent = thema;
    benennen(halt.querySelector("button"), "Fortsetzen");
    balken.hidden = !!b.wartet;
    halt.hidden = !b.angehalten;
    if (halt.firstChild.textContent !== (b.angehalten || "")) halt.firstChild.textContent = b.angehalten || "";
    balken.max = b.gesamt || 1; balken.value = b.bearbeitet;
    z.querySelector("[data-lauf-zahl]").textContent = ohneAntwort ? "Gerade keine Verbindung, der Stand ist unbekannt"
      : b.wartet ? `${b.gesamt} ${b.gesamt === 1 ? "Tag" : "Tage"}${b.angehalten ? ", angehalten" : ", startet danach"}` : (b.gesamt && b.bearbeitet >= b.gesamt ? "Ergebnis wird geprüft …" : `${b.bearbeitet} von ${b.gesamt} bearbeitet`);
    const abbruch = b.abbruch || b.abbruchLaeuft, fehler = z.querySelector(".lauf-fehler"), text = (!abbruch && b.fehler) || "";
    if (fehler.textContent !== text) fehler.textContent = text;  // nur bei einer Änderung: Vorleser sagen es einmal an
    fehler.hidden = !text;
    // nicht disabled: Sonst ginge der Tastaturfokus mit dem Drücken verloren
    if (knopf) { knopf.setAttribute("aria-disabled", String(!!abbruch)); knopf.textContent = abbruch ? "Wird abgebrochen …" : "Abbrechen"; benennen(knopf, knopf.textContent); }
  }
  leiste.hidden = !laufend.length;
}
function zeigen() { for (const leiste of document.querySelectorAll("#bestellung-laeuft, #laufkarte-bestellung")) fuellen(leiste); laufkreisZeigen(); fensterZeigen(); }

/* Das Fenster, aus dem gerade gesendet wurde: Muss der Auftrag warten, steht das dort, und das Fenster darf zu.
   status: Zeile, die vom Lesen und Bestellen spricht; sie ist beim Warten verborgen. */
export function imFenster(id, knopf, status = null) { gesendet = {id, knopf, status, wartet: false}; reihenHinweis(); }
/* Der Auftrag ist fertig (id): Sein Fenster kündigt bis zum Ergebnis nichts mehr an. Oder ein neues Vorschaufenster ersetzt das bisherige (ohne id). */
export function nichtImFenster(id = null) { if (!id) gesendet = null; else if (gesendet?.id === id) gesendet = {fertig: true}; reihenHinweis(); }

/* Schon vor dem Bestätigen: Läuft etwas, wird diese Bestellung eingereiht. */
const VORAB = "Gerade läuft eine andere Bestellung. Diese wird eingereiht und startet danach von selbst.";
const STEHT = "Bei einer früheren Bestellung fehlt eine Bestätigung von MensaMax. Bitte dort prüfen und danach in der Ansicht „Essen“ auf „Fortsetzen“ tippen.";
const PLATZ = 3;  // so viele dürfen warten (MAX_WARTEND im Dienst, der darüber entscheidet)
const VOLL = "Es warten schon drei Bestellungen. Eine weitere geht erst, wenn eine davon startet oder abgebrochen wird.";
export function reihenHinweis() {
  const p = $("#eingereiht");
  if (!p) return;
  const b = gesendet && zustand.bestellungen.laufend.find((x) => x.id === gesendet.id);
  const steht = zustand.bestellungen.laufend.some((x) => x.angehalten);  // dann startet nichts von selbst
  const text = gesendet ? (b?.wartet ? steht ? "Eingereiht, startet aber nicht von selbst: " + STEHT : "Eingereiht: Startet von selbst, sobald die vorige Bestellung fertig ist. Das Fenster kann geschlossen werden." : "")
    : zustand.bestellungen.laufend.filter((x) => x.wartet).length >= PLATZ ? VOLL + (steht ? " Die Reihe ist angehalten. " + STEHT : "")
    : steht ? "Diese Bestellung wird eingereiht, startet aber nicht von selbst: " + STEHT : zustand.bestellungen.laufend.length ? VORAB : "";
  if (p.textContent !== text) p.textContent = text;
  p.hidden = !text;
}
function fensterZeigen() {
  reihenHinweis();
  const b = gesendet && zustand.bestellungen.laufend.find((x) => x.id === gesendet.id);
  if (!b || !!b.wartet === gesendet.wartet) return;
  gesendet.wartet = !!b.wartet;
  if (gesendet.status) gesendet.status.hidden = gesendet.wartet;
  gesendet.knopf.textContent = b.wartet ? "Eingereiht" : "Wird gesendet …";  // danach nennt der Knopf wieder den Fortschritt
}

async function fortsetzen(id, knopf) {
  const fokus = document.activeElement === knopf;
  knopf.disabled = true;
  const r = await app.api("POST", "bestellen/fortsetzen", {anfrage_id: id});
  knopf.disabled = false;
  const b = zustand.bestellungen.laufend.find((x) => x.id === id);
  if (!b) return;
  b.fehler = r.ok ? null : r.daten.fehler || "Fortsetzen hat nicht geklappt. Bitte noch einmal versuchen.";
  zeigen();
  if (fokus) (r.ok ? knopf.closest(".lauf")?.querySelector(":scope > button") : knopf)?.focus();  // „Fortsetzen“ verschwindet gleich
  if (r.ok) planen(0);
}

/* Wie „Bestellung abbrechen“ im Fenster: Gesendetes bleibt, danach wird nichts mehr gesendet. */
async function abbrechen(id) {
  const eintrag = () => zustand.bestellungen.laufend.find((b) => b.id === id);
  if (!eintrag() || eintrag().abbruch || eintrag().abbruchLaeuft) return;
  const setzen = (werte) => { const b = eintrag(); if (b) Object.assign(b, werte); zeigen(); };
  setzen({abbruchLaeuft: true, fehler: null});
  const r = await app.api("POST", "bestellen/abbrechen", {anfrage_id: id});
  if (r.ok) setzen({abbruchLaeuft: false, abbruch: true});
  else setzen({abbruchLaeuft: false, fehler: r.daten.fehler || "Abbrechen hat nicht geklappt. Bitte noch einmal versuchen."});
}

/* Den Stand des Dienstes übernehmen. */
export function bestellungenUebernehmen(daten) {
  if (!daten) return;
  nummer += 1;  // eine noch laufende Abfrage ist damit überholt
  const stand = (liste) => liste.map((b) => `${b.id} ${b.abgeschlossen}`).join();
  if (stand(zustand.bestellungen.laufend) !== stand(daten.laufend)) ansichtVeraltet = true;  // auch wenn der Status und nicht nachsehen() es meldet
  // Was nur diese Seite weiß (ein Abbruch ist unterwegs oder gescheitert), bleibt über die nächste Abfrage hinaus stehen.
  const alt = Object.fromEntries(zustand.bestellungen.laufend.map((b) => [b.id, b]));
  zustand.bestellungen = {laufend: daten.laufend.map((b) => ({...b, abbruchLaeuft: alt[b.id]?.abbruchLaeuft, fehler: alt[b.id]?.fehler})), ohneAntwort: false};
  zeigen();
  abrufSperreAnwenden();  // eine Bestellung, die selbst liest, wartet jetzt oder ist an der Reihe
  mitDienstAbgleichen("fertig", daten.fertig);
  for (const f of daten.fertig) fertigZeigen(f);
  planen();
}

/* Fragt nach, solange etwas läuft oder diese Seite auf eine Antwort wartet. */
export function planen(abstand = ABSTAND_MS) {
  clearTimeout(timer);
  if (zustand.bestellungen.laufend.length || zustand.wartet.size) timer = setTimeout(nachsehen, abstand);
}

async function nachsehen() {
  if (document.hidden) return planen();  // sonst in jedem Bereich der App: Der Kreis zeigt den Fortschritt überall
  const nr = ++nummer;
  const r = await app.api("GET", "bestellungen");
  if (nr !== nummer) return;
  if (!r.ok) { zustand.bestellungen.ohneAntwort = true; zeigen(); planen(); return; }
  bestellungenUebernehmen(r.daten);
  if (!ansichtVeraltet) return;
  ansichtVeraltet = false;
  if (r.daten.laufend.length) return zwischenstand();
  abschluesse += 1;  // das Ende wartet auf keinen früheren Abgleich
  await tageAbgleichen();
}
let abschluesse = 0;
async function tageAbgleichen() {
  const nr = abschluesse, ok = await app.statusLaden();  // nennt auch Aufträge, die nichts gesendet haben (abschluesse im Status)
  if (nr === abschluesse && app.sichtbar()) await ansichtAbgleichen(ok);  // sonst holt das Ende die Tage schon selbst: Eine weitere Abfrage verdrängte seine Antwort
}
/* Immer nur einmal zugleich: Sonst überholte bei langsamen Antworten jede bestätigte Woche den Abgleich der vorigen. */
const zwischenstand = einzeln(async () => { if (zustand.bestellungen.laufend.length) await tageAbgleichen(); });

/* Ein fertiger Auftrag, dessen Ergebnis noch keine Seite gezeigt hat: als Meldung mit „Ansehen“. Wartet diese Seite selbst auf die Antwort, zeigt sie das
   Ergebnis dort. */
function fertigZeigen(f) {
  if (zustand.wartet.has(f.id) || zustand.gezeigt.has(f.id)) return;
  const meldung = ergebnisMeldung(f.teile, f);
  if (istGemeldet(f.id, meldung.text)) return;  // sonst hat sich seit der Meldung ein unklarer Tag geklärt: Die neue ersetzt sie, ohne noch einmal zu erscheinen
  ergebnisAnzeigen({marke: -1, id: f.id}, (gilt) => fertigOeffnen(f, gilt), {...meldung, zeit: f.zeit, vomDienst: "fertig"});
}

async function fertigOeffnen(f, gilt = () => true) {
  const marke = zustand.dialogNr;
  const s = f.beides ? await beidesLesen(f.id) : await auftragLesen(f.id);
  // Inzwischen ein anderes Fenster geöffnet: nie ersetzen (Review PR #75). Nicht gezeigt heißt nicht angesehen, die kurze Meldung kommt nach dem Schließen wieder.
  // Dasselbe, wenn inzwischen ein anderes Ergebnis gewählt wurde, auch wenn dessen Antwort noch aussteht: Das zuletzt gewählte zählt.
  if (!gilt() || zustand.dialogNr !== marke || document.querySelector("dialog[open]")) return false;
  if (s.status !== "fertig") {
    fensterOeffnen("Ergebnis nicht geladen", el("p", {klasse: "meldung schlecht"}, "Das Ergebnis der Bestellung ließ sich gerade nicht laden. Die Meldung erscheint gleich wieder. Bitte nicht erneut bestellen."),
      fensterFuss(schliessenKnopf()));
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
