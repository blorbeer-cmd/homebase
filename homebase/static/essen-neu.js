/* Essen für mehrere Tage und Wochen: verbindet die gemeinsame Bestelloberfläche in bestellung/ mit homebase. Hier stehen nur die
   Übersetzung der API-Pfade, der Stand für die Kopfzeile, Rücksprünge und die Vorauswahl nach einer Ausnahme. Wochenliste, Auswahl, Vorschau und Ergebnis
   gehören der gemeinsamen Oberfläche und werden in LunchLoop geändert (docs/bestellkern-abgleich.md). Entschieden wird immer auf dem Server. */
import { $, ansicht, ansichtAbgleichen, ansichtAufgebaut, auswahlLeeren, datumKurz, einrichten, el, fensterOeffnen, statusUebernehmen, zustand } from "./bestellung/index.js";
import { abrufText } from "./bestellung/abruf.js";
import { hinweisEntfernen } from "./bestellung/ergebnis.js";
import { einzeln, KUERZEL_TAG } from "./bestellung/grund.js";
import { laufkreisZeigen } from "./bestellung/laufkreis.js";
import { waehlbar } from "./bestellung/tage.js";
import { uebersichtPfad } from "./bestellung/zeitraum.js";

const ABGLEICH_MS = 30 * 1000;
const WOCHEN = 12;  // so viele Wochen kann die Liste zeigen, und so viele zeigt sie zuerst (Wunsch des Nutzers vom 26.12.2026)
const WAHL_SCHLUESSEL = "homebase-essen-wahl";  // auch in app.js (sitzungAusblenden) und sw.js (LOESCHSEITE)
const RUECKSPRUNG = { heute: "Zurück zu Heute", tag: "Zurück zum Tag", woche: "Zurück zur Woche" };

let homebase = null;       // Anbindung an app.js: api, Datumshilfen und Meldungen (starten)
let anfang = null;         // Zustand der Oberfläche vor der ersten Anzeige, für einen Wechsel der Anmeldung
let kette = Promise.resolve();
let statusNr = 0;
let statusLauf = null;
let zeigenNr = 0;
let umbauen = false;       // Buchen wurde auf dem Server ein- oder ausgeschaltet: Die Ansicht wird neu aufgebaut, sobald kein Fenster offen ist
let pruefung = null;       // laufende Prüfung nach einer Ausnahme: {v, von, bis, gezeigt}; ihr Hinweis folgt Stand und Auswahl (pruefungZeigen)
let unfertig = null;       // Aufruf von zeigen(), dessen Ziel an der Verbindung scheiterte, mit dem damals gewählten Zeitraum; er läuft mit der Verbindung noch einmal
let gemeldet = null;       // zuletzt gemeldeter Zeitraum für das gemeinsame Datum
let geblaettert = false;   // seit dem Öffnen selbst einen anderen Zeitraum gewählt
let offen = null;          // Tag und Herkunft, mit denen geöffnet wurde, solange niemand eine andere Adresse öffnet: Fehlt die Ansicht trotzdem, hat eine Störung sie ausgeblendet (Fernzugang)
let nachholen = null;      // Ausnahme, deren Prüfung noch kein Ergebnis hat, falls die Ansicht mittendrin ausgeblendet wird
let wahlAdresse = null;    // Adresse, auf der die gemerkte Wahl vor dem Neuladen galt, bis jemand eine andere öffnet (wahlLaden)
let vorab = null;          // beim Öffnen: {benutzt}, solange Antworten aus dem Vorrat von app.js genügen, damit die Liste sofort steht (zeigen)
let standVomServer = null;  // letzter Bestellstand vom Server, außerhalb der Ansicht
let standImBereich = null;  // der Stand, den der offene Bereich schon zeigt: Weichen beide ab, lädt er nach (bereichFolgen)
let vorherigeWahl = null;  // Zeitraum und Filter vor einer Prüfung nach einer Ausnahme (wahlMerken)

/* Einmal je Seitenaufruf. */
export function starten(anbindung) {
  homebase = anbindung;
  zustand.spanne = WOCHEN;
  anfang = structuredClone(zustand);
  wahlLaden();
  // Beim Neuladen und bevor das Handy die Seite im Hintergrund verwirft
  window.addEventListener("pagehide", wahlSpeichern);
  document.addEventListener("visibilitychange", () => { if (document.hidden) wahlSpeichern(); });
  einrichten({
    name: "homebase", tag: "Betreuungstag", fristVon: "der Betreuung", menuewahl: false, detailtafel: false,
    leer: "Noch kein Kind mit Essen über MensaMax. Einrichten geht unter Profil → Familie.",
    spaeter: "homebase später erneut öffnen: Der Tag bleibt „Stand unbekannt“, bis MensaMax ihn bestätigt",
    api, statusLaden, neuLaden: vonDerListe, sichtbar: homebase.sichtbar, abrufknopf: homebase.abrufknopf, leistenUnten: homebase.leistenUnten,
  });
  new ResizeObserver(() => laufkreisZeigen()).observe($("#stand-wrap"));  // der Abrufknopf der Übersicht ist da oder weg: Der Kreis folgt sofort
  new MutationObserver(() => laufkreisZeigen()).observe($("#inhalt"), { childList: true });  // und rückt über die Leiste, die ein Bereich unten mitbringt
  $("#fenster").addEventListener("close", () => { if (!aufgebaut()) return; nachholen = null; abgleichen(); });
  // „Heute“ setzt auch das gemeinsame Datum zurück, selbst wenn die Liste dafür nur scrollt.
  document.addEventListener("click", (e) => {
    const heute = e.target.closest?.("#heute-sprung") && zustand.status?.jetzt.slice(0, 10);
    if (heute) homebase.datumMerken(heute, heute);
  }, true);
  setInterval(() => { if (document.hidden) return; if (aufgebaut()) abgleichen(); else mitlesen(); }, ABGLEICH_MS);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) mitlesen(); });
  ergebnisHoeheFolgen();
}

/* Der Hinweis auf einen fertigen Auftrag haftet ganz oben, der zur Prüfung direkt darunter (essen-neu.css). Dafür braucht der zweite die Höhe des ersten;
   die Bestelloberfläche legt ihn neben dem Banner an und entfernt ihn wieder. */
function ergebnisHoeheFolgen() {
  const merken = () => document.documentElement.style.setProperty("--ergebnis-hoehe", `${ergebnisHoehe()}px`);
  const groesse = new ResizeObserver(merken);
  const neu = () => { groesse.disconnect(); if ($("#ergebnis-hinweis")) groesse.observe($("#ergebnis-hinweis")); merken(); };
  new MutationObserver(neu).observe($("#banner").parentElement, { childList: true });
  neu();
}
const ergebnisHoehe = () => $("#ergebnis-hinweis")?.offsetHeight || 0;

/* Zeitraum und Filter überstehen das Neuladen der Seite (Rückmeldung des Nutzers vom 25.12.2026), nur in diesem Tab und nur für dieselbe Anmeldung.
   Während einer Prüfung nach einer Ausnahme zählen die Werte davor (wahlMerken). Angehakte Tage gehören nicht dazu. */
function wahlSpeichern() {
  const wer = homebase.wer();
  if (!wer) return;
  const { von, laufendeWoche, spanne, eigen, kinderAus, wochentageAus } = vorherigeWahl || zustand;
  try {
    if (!von) sessionStorage.removeItem(WAHL_SCHLUESSEL);
    else sessionStorage.setItem(WAHL_SCHLUESSEL, JSON.stringify({ wer, adresse: location.hash, von, laufendeWoche, spanne, eigen, kinderAus: [...kinderAus], wochentageAus: [...wochentageAus] }));
  } catch { /* ohne Browserspeicher gilt die Wahl bis zum Neuladen */ }
}
function wahlLaden() {
  let wahl = null;
  try { wahl = JSON.parse(sessionStorage.getItem(WAHL_SCHLUESSEL) || "null"); } catch { /* nicht lesbar: Vorgabe */ }
  const tag = (wert) => typeof wert === "string" && /^\d{4}-\d{2}-\d{2}$/.test(wert) && !Number.isNaN(Date.parse(wert));
  if (!wahl || wahl.wer !== homebase.wer() || !tag(wahl.von) || !Number.isInteger(wahl.spanne) || wahl.spanne < 1 || wahl.spanne > WOCHEN) return;
  if (!Array.isArray(wahl.kinderAus) || !Array.isArray(wahl.wochentageAus)) return;
  const { von, laufendeWoche, spanne, eigen } = wahl;
  if (eigen && !(tag(eigen.von) && tag(eigen.bis) && eigen.von <= eigen.bis)) return;
  Object.assign(zustand, { von, laufendeWoche, spanne, eigen: eigen || null, kinderAus: new Set(wahl.kinderAus), wochentageAus: new Set(wahl.wochentageAus) });
  if (homebase.adresseVomLaden()) wahlAdresse = wahl.adresse;  // sonst ist es ein neuer Aufruf, auch bei gleicher Adresse
}

/* --- In den anderen Bereichen ---------------------------------------------------------------------------------------- */
/* Läuft bei MensaMax etwas, steht in jedem Bereich der Fortschrittskreis (bestellung/laufkreis.js), auch wenn ein anderes Gerät es gestartet hat. Dafür liest homebase
   den Stand auch außerhalb der Essen-Ansicht mit; solange etwas läuft, fragt die Bestelloberfläche selbst öfter nach. */
export async function mitlesen() {
  if (document.hidden || !homebase.wer() || homebase.sichtbar() || navigator.onLine === false) return;
  await statusLaden();
}
/* Der Stand, den app.js beim Vorladen ohnehin liest, genügt für den Anfang. */
export function ersterStand(status) {
  if (standVomServer !== null || homebase.sichtbar() || !homebase.wer()) return;
  statusUebernehmen(ohneEigene(status));
  bereichFolgen(status);
}
/* Übersicht, Tag und Woche zeigen denselben Bestellstand: Ist eine Woche gelesen oder bestellt oder der Vorgang zu Ende, laden sie neu,
   auch wenn ein anderes Gerät zwischen zwei Nachfragen damit begonnen hat und fertig geworden ist (datenstand; offene_buchungen für einen unklaren Ausgang).
   Beim ersten Stand laden sie einmal nach: Ob ihre Daten älter sind als er, lässt sich nicht erkennen. Gelingt das Nachladen nicht, folgt mit dem nächsten Stand
   ein neuer Versuch; es läuft immer nur einmal, damit bei langsamen Antworten nicht jede neue Woche die vorige verdrängt. */
function bereichFolgen(status) {
  const eigene = homebase.eigeneAuftraege();  // deren Fenster lädt danach selbst neu
  standVomServer = JSON.stringify([status.datenstand, status.offene_buchungen, status.abruf?.beendet, status.bestellungen.laufend.filter((b) => !eigene.has(b.id)).map((b) => [b.id, b.abgeschlossen])]);
  if (homebase.sichtbar()) standImBereich = standVomServer;
  else if (standVomServer !== standImBereich) bereichNachladen();
}
const bereichNachladen = einzeln(async () => {
  const stand = standVomServer;
  if (stand === standImBereich || homebase.sichtbar()) return;
  if (await homebase.auffrischen() && standVomServer !== null) standImBereich = stand;  // null: inzwischen abgemeldet
});
/* Bestellungen aus einem Essensfenster von app.js melden ihren Ausgang dort selbst, solange dieses Fenster offen ist und auf die Antwort wartet. */
function ohneEigene(daten) {
  homebase.auftraegeFertig([...(daten.bestellungen ?? daten).fertig || [], ...daten.abschluesse || []].map((a) => a.id));
  const eigene = homebase.eigeneAuftraege(), fremd = (liste) => liste?.filter((a) => !eigene.has(a.id));
  if (!eigene.size) return daten;
  if (daten.bestellungen) return { ...daten, abschluesse: fremd(daten.abschluesse), bestellungen: ohneEigene(daten.bestellungen) };
  return { ...daten, fertig: fremd(daten.fertig) };
}
/* app.js hat diesen Ausgang schon gezeigt. */
export function ausgangGezeigt(id) { zustand.gezeigt.add(id); hinweisEntfernen(id); }

const aufgebaut = () => homebase.sichtbar() && Boolean($("#essen-neu")) && ansichtAufgebaut();

/* --- API ----------------------------------------------------------------------------------------------------------- */
const PFADE = {
  "POST vorschau": "/api/essen/vorschau", "POST bestellen": "/api/essen/bestellen", "POST bestellen/beides": "/api/essen/beides",
  "POST bestellen/abbrechen": "/api/essen/abbrechen", "POST bestellen/fortsetzen": "/api/essen/fortsetzen",
  "POST abschluesse/quittieren": "/api/essen/abschluesse/quittieren",
  "GET abruf": "/api/quellen/mensamax/abruf", "POST abruf": "/api/quellen/mensamax/abrufen", "POST abruf/abbrechen": "/api/quellen/mensamax/abbrechen", "GET status": "/api/essen/status", "GET bestellungen": "/api/essen/bestellungen",
};
const OFFLINE = {  // über Bestellungen, die schon auf dem Server sind, sagt „nichts gesendet“ nichts
  "bestellen/abbrechen": "Das Abbrechen ist nicht angekommen, die Bestellung kann weiterlaufen.",
  "bestellen/fortsetzen": "Das Fortsetzen ist nicht angekommen.",
  "abruf/abbrechen": "Das Abbrechen ist nicht angekommen, der Abruf kann weiterlaufen.",
};
function pfadFuer(methode, pfad) {
  const fest = PFADE[`${methode} ${pfad}`];
  if (fest) return fest;
  if (methode === "GET" && pfad.startsWith("uebersicht?")) return `/api/essen/${pfad}`;
  if (methode === "GET" && pfad.startsWith("auftrag/")) return `/api/essen/auftrag?id=${pfad.slice("auftrag/".length)}`;
  if (methode === "GET" && pfad.startsWith("fortschritt/")) return `/api/essen/auftrag?fortschritt=1&id=${pfad.slice("fortschritt/".length)}`;
  throw new Error(`Unbekannter Pfad der Bestelloberfläche: ${methode} ${pfad}`);
}

/* Liefert immer {ok, status, daten}; status 0 heißt: keine eindeutige Antwort. Gehört die Antwort zu einer beendeten Anmeldung, kommt sie nie
   (wie bei api() in app.js); zuruecksetzen() beginnt dann eine neue Ladekette. */
async function api(methode, pfad, inhalt) {
  const ziel = pfadFuer(methode, pfad);
  if (vorab && methode === "GET") {
    const daten = homebase.vorrat(ziel);
    if (daten && (pfad !== "status" || ruhigerStand(daten))) { vorab.benutzt = true; return { ok: true, status: 200, daten }; }
    vorab = null;  // ab hier zählt nur noch der Server
  }
  if (methode === "POST" && navigator.onLine === false) {  // gar nicht erst senden: Der Ausgang ist dann eindeutig
    return { ok: false, status: 409, daten: { fehler: `Keine Verbindung zum homebase-Server. ${OFFLINE[pfad] || "Es wurde nichts gesendet."}` } };
  }
  const koerper = ziel === PFADE["POST abruf"] ? { woche: inhalt.datum, anzahl: inhalt.wochen } : inhalt;
  let antwort;
  try {
    // Scheitert das Mitlesen in einem anderen Bereich, sagt das nichts über dessen Stand.
    const nebenbei = methode === "GET" && !homebase.sichtbar();
    antwort = await homebase.api(ziel, koerper === undefined ? { method: methode, nebenbei } : { method: methode, body: JSON.stringify(koerper) });
  } catch (fehler) {
    if (homebase.nichtAngemeldet(fehler)) { homebase.anmelden(); return new Promise(() => {}); }
    // Eine Ablehnung zählt nur, wenn sie erkennbar von homebase stammt; alles andere (Netz, vorgeschalteter Server) ist unklar.
    const eindeutig = fehler.lesbar && Number.isInteger(fehler.status);
    return { ok: false, status: eindeutig ? fehler.status : 0, daten: { ...(eindeutig ? fehler.daten : {}), fehler: fehler.message } };
  }
  if (!antwort.daten || typeof antwort.daten !== "object") {
    return { ok: false, status: 0, daten: { fehler: "Die Antwort von homebase kam unvollständig an." } };
  }
  return { ok: true, status: antwort.status, daten: ["GET status", "GET bestellungen"].includes(`${methode} ${pfad}`) ? ohneEigene(antwort.daten) : antwort.daten };
}

/* Der Stand aus dem Vorrat zählt nur, wenn gerade nichts läuft und nichts zu melden ist: Sonst käme ein erledigter Auftrag für einen Moment zurück. */
function ruhigerStand(status) {
  return status.abruf?.zustand !== "laeuft" && !status.bestellungen.laufend.length && !status.bestellungen.fertig.length && !status.abschluesse.length
    && !zustand.bestellungen.laufend.length && !zustand.wartet.size && !$("#ergebnis-hinweis");
}

/* Welche Übersicht die Ansicht beim nächsten Öffnen liest (app.js lädt sie vor). Am Zustand ändert sich nichts. */
export function uebersichtZiel(datum, status) {
  const { von, eigen, fensterVon, wochen, spanne, status: bisher } = zustand;
  try {
    zustand.status = status;
    springen(datum || status.jetzt.slice(0, 10));
    return pfadFuer("GET", uebersichtPfad());
  } finally { Object.assign(zustand, { von, eigen, fensterVon, wochen, spanne, status: bisher }); }
}

/* --- Stand der App ------------------------------------------------------------------------------------------------- */
async function statusLaden() {
  const nr = ++statusNr;  // nur die jüngste Abfrage zählt: Eine verspätete Antwort überschreibt keinen neueren Fehler
  const lauf = statusAnwenden(nr);
  statusLauf = lauf;
  let ergebnis = await lauf;
  while (ergebnis === null) ergebnis = await statusLauf;
  return ergebnis;
}

async function statusAnwenden(nr) {
  const r = await api("GET", "status");
  if (nr !== statusNr) return null;
  if (!r.ok) {
    if (homebase.sichtbar()) homebase.stoerung(r.status !== 0);  // ruft verbindungWeg() auf oder blendet die Ansicht ganz aus
    else statusUebernehmen(null);
    return false;
  }
  if (!homebase.standGilt(r.daten)) return new Promise(() => {});  // anderer Zugang (Seite lädt neu)
  statusUebernehmen(r.daten);
  bereichFolgen(r.daten);
  aktionenSperren(false);
  if (homebase.sichtbar()) bannerZeigen(r.daten);
  nurLesenSetzen(!r.daten.buchen);
  const hinweis = $("#essen-neu-lesen");
  if (hinweis) hinweis.hidden = r.daten.buchen;
  return true;
}

function nurLesenSetzen(an) {
  const ziel = $("#essen-neu");
  if (!ziel || ziel.classList.contains("nur-lesen") === an) return;
  ziel.classList.toggle("nur-lesen", an);
  if (an) { auswahlLeeren(); zustand.aktionModus = null; }
  umbauen = true;
  nurAnzeigen();
}

/* Ohne eingeschaltetes Buchen sind Tagesquadrate und Wochenwahl der Wochenliste reine Anzeige statt Knöpfe. Die gemeinsame Oberfläche baut sie
   selbst neu auf, deshalb läuft das nach jeder Änderung in der Ansicht (MutationObserver in zeigen). Der Kopf einer Woche klappt weiter
   Gerichte und Preise auf. */
function nurAnzeigen() {
  for (const knopf of document.querySelectorAll("#essen-neu.nur-lesen button[data-quadrat]")) {
    const anzeige = el("span", { klasse: knopf.className, role: "img", title: knopf.title, "data-quadrat": knopf.dataset.quadrat });
    anzeige.classList.remove("starr", "gewaehlt");
    anzeige.append(...knopf.childNodes);
    knopf.replaceWith(anzeige);
  }
  for (const knopf of document.querySelectorAll("#essen-neu.nur-lesen .quadrate > button.wochenwahl")) knopf.replaceWith(...knopf.childNodes);
}

/* „Noch nicht abgerufen.“ ist so kurz wie „Stand 06:56“ und steht am Handy an derselben Stelle in der Kopfzeile (essen-neu.css). Zeigt die Ansicht mehr
   Wochen, als der Abruf gelesen hat (der automatische liest zwei), nennt die Kurzform vom Server diese Wochen; Antippen zeigt den ganzen Text. Fehler
   behalten ihre eigene Zeile. Auch die Kopfzeile baut die gemeinsame Oberfläche selbst neu auf (MutationObserver in zeigen). */
function standEinordnen() {
  const stand = $("#abrufstand"), kurz = $("#stand-kurz"), abruf = zustand.status?.abruf;
  if (!stand || !kurz) return;
  stand.classList.toggle("in-kopfzeile", stand.textContent === abrufText(null));
  if (kurz.hidden && abruf?.kurz && stand.textContent === abruf.text) {
    kurz.textContent = abruf.kurz;
    kurz.hidden = false;
  }
}

function bannerZeigen(status) {
  const texte = [];
  if (status.seitencheck) texte.push(`MensaMax hat seine Seite geändert. Bestellen und Automatik sind pausiert: ${status.seitencheck.text}`);
  if (status.offene_buchungen) {
    texte.push(`${status.offene_buchungen} ${status.offene_buchungen === 1 ? "Tag ist" : "Tage sind"} noch nicht von MensaMax bestätigt. homebase liest nach.`);
  }
  homebase.banner(texte.join(" ") || null);
}

/* Ankreuzen geht auch ohne Verbindung (die Auswahl bleibt für später), Bestellen und Abbestellen nicht. */
function aktionenSperren(gesperrt) { $("#essen-neu .auswahl-knoepfe")?.toggleAttribute("inert", gesperrt); }

/* Ohne Verbindung (oder bei einem Serverfehler) gilt nichts Angezeigtes mehr als aktuell: überall „Stand unbekannt“, Bestellen gesperrt. */
export function verbindungWeg(serverfehler) {
  statusUebernehmen(null);
  if (!aufgebaut()) return;
  ansichtAbgleichen(false);
  aktionenSperren(true);
  pruefungZeigen();
  homebase.banner(`${serverfehler ? "homebase kann den Stand gerade nicht laden." : "Offline – keine Verbindung zum homebase-Server."} Stand unbekannt, Bestellen ist gesperrt.`);
}

export async function abgleichen() {
  const ok = await statusLaden();
  if (!homebase.sichtbar() || !$("#essen-neu")) return;
  if (ok && umbauen && aufgebaut() && !$("#fenster").open && !$("#kalender").open) await neuLaden();
  else await ansichtAbgleichen(ok);
  if (ok) {
    // Scheiterte ein Zeitraumwechsel an der Verbindung, steht statt der Liste nur die Meldung da: Sie kommt mit der Verbindung von selbst zurück.
    await kette;
    if (homebase.sichtbar() && $("#essen-neu") && !$("#fenster").open && !$("#kalender").open && (unfertig || !ansichtAufgebaut())) await listeZurueck();
  }
  pruefungZeigen();
}

/* Die Liste nach einem Ladefehler. Ein unterbrochener Aufruf (Tag aus der Adresse, Rücksprung, Prüfung nach einer Ausnahme) läuft dabei ganz von vorn,
   sonst zeigte sie andere Tage oder Kinder als gewünscht. Der Tastaturfokus bleibt an seiner Stelle, auch wenn wieder nur die Meldung kommt. */
async function listeZurueck() {
  const fokus = ["#essen-neu-hinweis", ".essen-neu-kopf", "#essen-neu"].filter((ort) => $(ort)?.contains(document.activeElement));
  if (unfertig) await zeigen($("#inhalt"), unfertig.ziel);
  else await neuLaden();
  if (fokus.length && (!document.activeElement || document.activeElement === document.body)) (document.querySelector(`${fokus[0]} :is(button, a)`) || document.querySelector("#essen-neu button"))?.focus({ preventScroll: true });
}

const zeitraumText = () => zustand.von ? zeitraum().join() : "";
const offenLassen = (ziel) => { unfertig = { ziel, zeitraum: zeitraumText() }; };

/* Neu laden aus der Bestelloberfläche. Wer in der noch stehenden Liste selbst einen anderen Zeitraum wählt, will nicht mehr zum unterbrochenen Ziel. */
function vonDerListe() {
  if (ansichtAufgebaut()) { if (unfertig && unfertig.zeitraum !== zeitraumText()) unfertig = null; return neuLaden(); }
  return unfertig ? listeZurueck() : neuLaden();
}

/* --- Aufbau -------------------------------------------------------------------------------------------------------- */
/* Eine Anzeige nach der anderen. Das Versprechen endet erst, wenn die Ansicht steht (Vertrag in bestellung/README.md). */
function neuLaden(oeffnen = false, wieder = false) {
  const lauf = kette.then(async () => {
    const ziel = $("#essen-neu");
    if (!ziel || !homebase.sichtbar()) return;
    umbauen = false;
    zustand.spanne ||= WOCHEN;  // nach einem abgelehnten Zeitraum
    await ansicht(ziel);
    aktionenSperren(document.body.classList.contains("ohneverbindung"));
    if (!zustand.von || unfertig) return;  // ein unterbrochener Aufruf hat sein Ziel noch nicht gezeigt: Das Datum bleibt
    const jetzt = zeitraum(), gewechselt = jetzt.join() !== gemeldet;
    if (oeffnen) geblaettert = false;
    else if (gewechselt && gemeldet) geblaettert = true;
    if (oeffnen || gewechselt || wieder) homebase.datumMerken(...jetzt, !geblaettert);  // nur ein selbst gewechselter Zeitraum ersetzt ein vergangenes Datum
    gemeldet = jetzt.join();
  });
  kette = lauf.catch(() => {});
  return lauf;
}

/* Zeigt die Ansicht im Hauptbereich. datum: Tag aus der Adresse (ohne Angabe heute); kind und zurueck: Herkunft eines Rücksprungs;
   vorhaben: Vorauswahl nach einer Ausnahme {aktion, kinder, von, bis}. Kommt die Ansicht nur nach einer Störung zurück, geht es dort weiter, wo sie
   ausgeblendet wurde. */
export async function zeigen(inhalt, { datum, kind, zurueck, vorhaben }) {
  const nr = ++zeigenNr;
  const aktuell = () => nr === zeigenNr && homebase.sichtbar() && Boolean($("#essen-neu"));
  const wieder = Boolean(offen) && !vorhaben && !$("#essen-neu");
  if (wieder) ({ datum, kind, zurueck } = offen);  // die Adresse folgt inzwischen vielleicht dem Blättern
  offen = { datum, kind, zurueck };
  if (wieder) vorhaben = unfertig ? unfertig.ziel.vorhaben : nachholen;
  const weiter = wieder && !vorhaben && !unfertig;  // Zeitraum, Filter und laufende Prüfung bleiben
  // Ein gewöhnliches Öffnen zeigt die Liste sofort aus dem Vorrat und gleicht sie danach mit dem Server ab. Prüfungen nach einer Ausnahme und alles
  // Unterbrochene warten auf den Server.
  const sofort = vorab = !vorhaben && !wieder && !$("#essen-neu") ? { benutzt: false } : null;
  if (!$("#essen-neu")) {
    inhalt.replaceChildren(homebase.reiter(), el("div", { klasse: "essen-neu-kopf" }),
      el("p", { klasse: "small muted", id: "essen-neu-lesen", hidden: true }, "homebase liest MensaMax hier nur. Bestellen und Abbestellen sind auf dem Server ausgeschaltet."),
      el("div", { klasse: "bestellung", id: "essen-neu" }, el("p", { klasse: "state laedt", role: "status" }, "Lädt …")));
    new MutationObserver(() => { nurAnzeigen(); standEinordnen(); pruefungZeigen(); }).observe($("#essen-neu"), { childList: true, subtree: true });
    window.scrollTo(0, 0);
  }
  $("#essen-neu").inert = false;  // eine überholte Vorauswahl (vorhabenAnwenden) sperrt nichts mehr
  const vorige = vorhaben && pruefung?.v === vorhaben && ansichtAufgebaut() ? pruefung : null;
  if (weiter) { if (pruefung) pruefung.gezeigt = null; } else {
    pruefung = null;
    nachholen = null;
    if (!vorhaben) wahlZurueck();
    offenLassen({ datum, kind, zurueck, vorhaben });
  }
  const herkunft = datum && Object.hasOwn(RUECKSPRUNG, zurueck || "") ? zurueck : null;
  $(".essen-neu-kopf").replaceChildren(...[
    herkunft && el("a", { klasse: "nav-btn ghost", id: "essen-zurueck", title: RUECKSPRUNG[herkunft], href: homebase.ruecksprung(herkunft, datum) },
      el("span", { klasse: "pfeil" }, "‹"), " ", el("span", { klasse: "ziel" }, RUECKSPRUNG[herkunft])),
    el("div", { id: "essen-neu-hinweis", role: "status", hidden: true })].filter(Boolean));
  if (!await statusLaden()) {
    if (vorige && aktuell()) { unfertig = null; pruefung = { ...vorige, gezeigt: null }; pruefungZeigen(); return; }  // die Liste steht noch: Der Hinweis folgt ihrem Stand
    if (aktuell() && !ansichtAufgebaut()) {
      await neuLaden();  // zeigt „nicht geladen“ mit „Erneut laden“
      // Die Bestelloberfläche fragt den Stand dabei selbst noch einmal ab. Gelingt das, steht eine Liste ohne das gewünschte Ziel da: gleich dorthin.
      if (aktuell() && ansichtAufgebaut() && !document.body.classList.contains("ohneverbindung")) return zeigen(inhalt, { datum, kind, zurueck, vorhaben });
    }
    if (aktuell() && vorhaben) melden(unbekanntText(vorhaben), erneutPruefen(vorhaben));
    return;
  }
  if (!aktuell()) return;
  if (weiter) return neuLaden(false, true);
  unfertig = null;
  nachholen = vorhaben || null;
  if (!vorhaben) springen(datum || zustand.status.jetzt.slice(0, 10));
  if (herkunft && !vorhaben) { zustand.offeneWochen.add(homebase.montagVon(datum)); if (location.hash !== wahlAdresse) einblenden(kind, datum); }
  await neuLaden(true);
  if (vorab === sofort) vorab = null;
  if (!aktuell()) return;
  if (!vorhaben && !ansichtAufgebaut()) return offenLassen({ datum, kind, zurueck });
  if (vorhaben) await vorhabenPruefen(vorhaben, aktuell);
  else if (herkunft) tagZeigen(kind, datum);
  else if (datum) wocheZeigen(datum);
  if (!sofort?.benutzt) return;
  const bis = Date.now() + HERVORHEBEN_MS;
  await abgleichen();
  if (herkunft && aktuell()) tagHervorheben(kind, datum, bis - Date.now());
}

/* Erster und letzter Tag des gewählten Zeitraums; ein eigener beginnt nicht immer an einem Montag. */
const zeitraum = () => zustand.eigen ? [zustand.eigen.von, zustand.eigen.bis] : [zustand.von, homebase.plusTage(zustand.von, 7 * zustand.spanne - 1)];

/* Zeigt der gewählte Zeitraum den Tag schon, bleibt er. Er bleibt auch bei einem vergangenen Tag, den die Liste ohnehin nicht zeigt. Sonst, also auch beim ersten Öffnen,
   beginnt die Liste mit der Woche des Tages aus der Übersicht, ohne Wahl mit der laufenden. Die Zahl der Wochen bleibt. Eine Auswahl an anderen Tagen steht in der Leiste in Klammern. */
function springen(datum) {
  const start = homebase.montagVon(zustand.status.jetzt.slice(0, 10)), montag = homebase.montagVon(datum);
  zustand.spanne ||= WOCHEN;
  if (zustand.von) {
    const [von, bis] = zeitraum();
    if ((von <= datum && datum <= bis) || (datum < start && bis >= start)) return;
  }
  Object.assign(zustand, { von: montag > start ? montag : start, eigen: null, fensterVon: null, wochen: WOCHEN });
}

/* Der Tag und das Kind, von denen aus die Ansicht geöffnet wurde, sind immer wählbar, auch wenn ihr Wochentag oder das Kind vorher abgewählt war. Andere
   Filter bleiben. Nach dem Neuladen derselben Adresse gilt dagegen, was dort zuletzt eingestellt war (wahlAdresse). */
function einblenden(kind, datum) {
  zustand.wochentageAus.delete(KUERZEL_TAG[new Date(datum + "T12:00:00").getDay()]);
  if (kind) zustand.kinderAus.delete(kind);
}

/* Eine Prüfung nach einer Ausnahme zeigt nur deren Tage und Kinder: Ohne Auswahl gilt die Aktionsleiste für alle offenen Tage der Ansicht und böte sonst
   Essen an, um das es gerade nicht geht. Beim nächsten gewöhnlichen Öffnen gelten Zeitraum und Filter wie davor. */
function wahlMerken() {
  const { von, laufendeWoche, spanne, eigen, fensterVon, kinderAus, wochentageAus } = zustand;  // laufendeWoche: Die Liste geht nach einem Wochenwechsel mit
  vorherigeWahl ||= { von, laufendeWoche, spanne, eigen, fensterVon, kinderAus: new Set(kinderAus), wochentageAus: new Set(wochentageAus) };
}
function wahlZurueck() {
  if (vorherigeWahl) Object.assign(zustand, vorherigeWahl);
  vorherigeWahl = null;
}
/* Liefert, ob sich etwas geändert hat. */
function nurKinder(ids) {
  const andere = (zustand.uebersicht?.kinder || []).filter((k) => !ids.includes(k.id) && !zustand.kinderAus.has(k.id));
  for (const k of andere) zustand.kinderAus.add(k.id);
  return andere.length > 0;
}

/* Gemeinsames Datum (DESIGN.md): Steht die Woche des Datums aus der Adresse weiter unten in der Liste, kommt sie in Sicht. */
function wocheZeigen(datum) {
  const montag = homebase.montagVon(datum);
  if (montag <= zustand.von) return;
  document.querySelector(`#essen-neu [data-montag="${montag}"]`)?.closest(".wochenblock").scrollIntoView({ block: "center" });
}

const HERVORHEBEN_MS = 2500;
/* Hebt den Tag kurz farbig hervor. Der Abgleich nach dem Öffnen nimmt die Farbe weg; danach geht es für den Rest der Zeit weiter (zeigen). */
function tagHervorheben(kind, datum, dauer) {
  const quadrate = [...document.querySelectorAll("#essen-neu [data-quadrat]")].filter((q) => q.dataset.quadrat.split("|")[1] === datum);
  const quadrat = quadrate.find((q) => q.dataset.quadrat.split("|")[0] === kind) || quadrate[0];
  const block = quadrat?.closest(".wochenblock") || document.querySelector(`#essen-neu [data-einzelheit="${datum}"]`)?.closest(".wochenblock");
  if (!block || dauer <= 0) return { quadrat, block };
  const ziele = [quadrat, block.querySelector(`[data-einzelheit="${datum}"]`)].filter(Boolean);
  for (const z of ziele) z.classList.add("ziel-tag");
  setTimeout(() => { for (const z of ziele) z.classList.remove("ziel-tag"); }, dauer);
  return { quadrat, block };
}
/* Den Tag (und das Kind), von dem aus die Ansicht geöffnet wurde, in Sicht holen und kurz hervorheben. Seine Woche ist schon aufgeklappt. */
function tagZeigen(kind, datum) {
  const { quadrat, block } = tagHervorheben(kind, datum, HERVORHEBEN_MS);
  if (!block) return wocheZeigen(datum);  // Wochenende ohne Betreuung: Den Tag selbst zeigt die Liste nicht
  block.scrollIntoView({ block: "center" });
  if (quadrat?.tabIndex === 0) quadrat.focus({ preventScroll: true });
}

/* haftet: Der Hinweis bleibt beim Scrollen oben stehen; die Liste beginnt nach dem Blättern darunter (--leiste-oben in essen-neu.css). */
const pruefGroesse = new ResizeObserver(([e]) => document.documentElement.style.setProperty("--pruef-hoehe", `${e.target.offsetHeight}px`));
function melden(text, knopf = null, haftet = false) {
  const hinweis = $("#essen-neu-hinweis");
  if (!hinweis) return;
  hinweis.hidden = !text;
  hinweis.classList.toggle("haftet", haftet);
  pruefGroesse.disconnect();
  pruefGroesse.observe(hinweis);
  hinweis.replaceChildren(...(text ? [el("p", {}, text)] : []), ...(knopf ? [knopf] : []));
}

/* --- Nach einer Ausnahme ------------------------------------------------------------------------------------------- */
/* „Abbestellung prüfen“: Die betroffenen Tage werden angehakt, gesendet wird nichts. Eine vorhandene Auswahl wird nie unbemerkt ersetzt und nie mit
   den neuen Tagen vermischt: Dann entscheidet die Familie. */
async function vorhabenPruefen(v, aktuell) {
  const n = zustand.auswahl.size;
  if (!n) { auswahlLeeren(); return vorhabenAnwenden(v, aktuell); }  // Häkchen auf Tagen in Arbeit kehren sonst später zwischen die neuen zurück
  const wort = v.aktion === "abbestellen" ? "Abbestellung" : "Bestellung";
  const behalten = el("button", { klasse: "knopf", type: "button", id: "vorhaben-behalten", onclick: () => $("#fenster").close() }, "Auswahl behalten");
  fensterOeffnen("Es sind schon Tage ausgewählt",
    el("p", {}, `${n} ${n === 1 ? "Tag ist" : "Tage sind"} schon angehakt. Für die ${wort} nach der Ausnahme braucht es eine eigene Auswahl. Gesendet wird dabei nichts.`),
    el("div", { klasse: "zeile" }, el("button", { klasse: "knopf haupt", type: "button", id: "vorhaben-neu", onclick: async () => {
      $("#fenster").addEventListener("close", () => { nachholen = v; }, { once: true });  // bestätigt, also bis zum Ergebnis offen
      $("#fenster").close();
      auswahlLeeren();
      zustand.aktionModus = null;
      await vorhabenAnwenden(v, aktuell);
    } }, `${wort} prüfen, alte Auswahl aufheben`), behalten));
  behalten.focus();
}

/* Ohne geladenen Stand gibt es keine Aussage darüber, ob etwas bestellt ist. */
const erneutPruefen = (v) => el("button", { klasse: "ghost", type: "button", onclick: () => zeigen($("#inhalt"), { vorhaben: v }) }, "Erneut prüfen");
const unbekanntText = (v) => `Stand unbekannt: homebase konnte die Bestellungen nicht laden. Ob nach der Ausnahme etwas ${v.aktion === "abbestellen" ? "abzubestellen" : "zu bestellen"} ist, ist noch offen.`;
/* Steht die Liste, fehlen nur einzelne Tage: Dann hilft kein neuer Versuch von selbst. */
function vorhabenUnbekannt(v) { pruefung = null; if (!ansichtAufgebaut()) offenLassen({ vorhaben: v }); melden(unbekanntText(v), erneutPruefen(v)); }

/* Der Hinweis zur Prüfung wird nie gespeichert, sondern nach jeder Änderung der Ansicht neu aus dem aktuellen Stand, dem Familienplan und der Auswahl
   berechnet. So kann er keinem von ihnen widersprechen. Neu geschrieben wird er nur, wenn sich der Text ändert (Vorleser). */
function pruefungZeigen() {
  if (!pruefung || !$("#essen-neu-hinweis")) return;
  const { text, erneut, gewaehlt } = pruefungErgebnis(pruefung);
  if (text === pruefung.gezeigt) return;
  pruefung.gezeigt = text;
  melden(text, erneut ? erneutPruefen(pruefung.v) : null, gewaehlt > 0);  // solange Tage der Ausnahme angehakt sind, also bis zum Bestellen oder Aufheben
}

/* Die Tage der Ausnahme aus dem geladenen Stand, oder nichts, wenn er fehlt oder nicht alle Tage enthält. */
function pruefungsTage({ v, von, bis }) {
  if (zustand.unbekannt || document.body.classList.contains("ohneverbindung")) return null;
  const anzahl = Math.round((Date.parse(bis) - Date.parse(von)) / 86400000) + 1;
  const kinder = v.kinder.map((id) => zustand.uebersicht?.kinder.find((k) => k.id === id));
  const tage = kinder.map((k) => (k?.tage || []).filter((t) => t.datum >= von && t.datum <= bis));
  if (tage.some((liste) => liste.length !== anzahl)) return null;
  return kinder.flatMap((k, i) => tage[i].map((t) => ({ ...t, name: k.name, schluessel: `${k.id}|${t.datum}`, waehlbar: Boolean(zustand.status.buchen && waehlbar(t, k)) })));
}

const passend = (v) => v.aktion === "abbestellen" ? "bestellt" : "nicht_bestellt";

function pruefungErgebnis(p) {
  const { v, von, bis } = p, tage = pruefungsTage(p), abbestellen = v.aktion === "abbestellen";
  if (!tage) {
    const ohneStand = zustand.unbekannt || document.body.classList.contains("ohneverbindung");
    return { text: ohneStand ? unbekanntText(v) : "Die Tage der Ausnahme sind gerade nicht geladen. Für ihren Stand bitte erneut prüfen.", erneut: true };
  }
  const betroffen = tage.filter((t) => t.status === passend(v)), nenne = (liste) => liste.map((t) => `${t.name} ${datumKurz(t.datum)}`).join(", ");
  const gewaehlt = betroffen.filter((t) => zustand.auswahl.has(t.schluessel)).length;
  const uebrig = betroffen.filter((t) => !zustand.auswahl.has(t.schluessel)), wahl = uebrig.filter((t) => t.waehlbar), verhindert = uebrig.filter((t) => !t.waehlbar);
  // Entwarnung gibt es nur, wenn der Stand jedes Werktags und jedes Betreuungstags am Wochenende bekannt ist (auch wenn die Ausnahme ihn gerade
  // aufhebt: Dann steht ein Planhinweis da). Alles andere gilt als offen, auch ein künftiger, hier noch unbekannter Status.
  const offen = tage.filter((t) => (![0, 6].includes(new Date(t.datum + "T12:00:00").getDay()) || t.gewaehlt || t.planhinweis) && !["bestellt", "nicht_bestellt", "kein_angebot"].includes(t.status))
    .sort((a, b) => a.datum < b.datum ? -1 : 1);
  const spaeter = offen.filter((t) => t.status === "nicht_bestellbar"), arbeit = offen.filter((t) => ["wird_bestellt", "wird_abbestellt"].includes(t.status));
  const unbekannt = offen.length - spaeter.length - arbeit.length;
  const ab = spaeter.length ? pruefbarAb(spaeter) : null;
  const fristVorbei = verhindert.every((t) => abbestellen ? t.frist_abbestellen_vorbei : t.frist_bestellen_vorbei);
  const zeitraum = von === bis ? datumKurz(von) : `${datumKurz(von)} bis ${datumKurz(bis)}`;
  const text = [
    gewaehlt ? `${zeitraum}: ${gewaehlt} ${gewaehlt === 1 ? "Tag ist" : "Tage sind"} zum ${abbestellen ? "Abbestellen" : "Bestellen"} angehakt. Gesendet wird erst nach der Vorschau.`
      : betroffen.length || offen.length ? `${zeitraum}: Kein Tag angehakt.` : `${zeitraum}: Laut letztem Stand gibt es nichts ${abbestellen ? "abzubestellen" : "zu bestellen"}.`,
    wahl.length ? `${abbestellen ? "Noch bestellt" : "Noch nicht bestellt"} und nicht angehakt: ${nenne(wahl)}` : "",
    verhindert.length ? `${abbestellen ? "Weiterhin bestellt" : "Weiterhin nicht bestellt"}: ${nenne(verhindert)} ${
      fristVorbei ? `Die ${abbestellen ? "Abbestellfrist" : "Bestellfrist"} ist vorbei.` : "Hier lässt sich das gerade nicht ändern."}` : "",
    arbeit.length ? `Für ${arbeit.length} ${arbeit.length === 1 ? "Tag" : "Tage"} läuft noch ein Auftrag. Danach steht hier das Ergebnis.` : "",
    unbekannt ? `Für ${unbekannt} ${unbekannt === 1 ? "Tag" : "Tage"} ist der Stand unbekannt. Bitte MensaMax abrufen (Knopf oben rechts) und danach noch einmal prüfen.` : "",
    spaeter.length ? `Für ${spaeter.length} ${spaeter.length === 1 ? "Tag" : "Tage"} ist der Stand unbekannt, weil MensaMax ${spaeter.length === 1 ? "ihn" : "sie"} noch nicht zeigt. ${
      ab ? `Prüfen geht ab ${datumKurz(ab)}${spaeter.some((t) => homebase.montagVon(t.datum) !== homebase.montagVon(spaeter[0].datum)) ? " für die erste Woche, danach Woche für Woche" : ""}.` : "Bitte später noch einmal prüfen."}` : "",
    bis !== v.bis ? "Geprüft sind nur die ersten zwölf Wochen der Ausnahme." : "",
  ].filter(Boolean).join(" ");
  return { text, erneut: wahl.length > 0, gewaehlt };
}

/* Ab wann MensaMax den ersten dieser Tage zeigt (die Grenze rückt jede Woche um eine Woche vor), oder nichts, wenn das offen ist. */
function pruefbarAb(tage) {
  const grenze = zustand.status.abrufbar_bis, montag = homebase.montagVon(tage[0].datum);
  if (!grenze || montag <= grenze) return null;
  const vorlauf = Math.round((Date.parse(grenze) - Date.parse(homebase.montagVon(zustand.status.jetzt.slice(0, 10)))) / 86400000);
  return homebase.plusTage(montag, -vorlauf);
}

/* Bis die neue Liste steht, nimmt die alte keine Eingaben an: Ein Tipp dort käme sonst zur Vorauswahl der Ausnahme hinzu, auch bei einem anderen Kind. */
async function vorhabenAnwenden(v, aktuell) {
  $("#essen-neu").inert = true;
  melden("Die Tage der Ausnahme werden geladen …");
  let angehakt = false;
  try { angehakt = await vorhabenLaden(v, aktuell); } finally { if (aktuell()) $("#essen-neu").inert = false; }
  if (angehakt && aktuell()) $("#aktion")?.focus({ preventScroll: true });
}

/* Lädt die Tage der Ausnahme und hakt sie an. Liefert, ob es etwas anzuhaken gab. */
async function vorhabenLaden(v, aktuell) {
  const heute = zustand.status.jetzt.slice(0, 10);
  const von = v.von < heute ? heute : v.von;
  if (v.bis < heute) { nachholen = null; wahlZurueck(); springen(heute); await neuLaden(); melden("Die Ausnahme liegt in der Vergangenheit. Es gibt nichts mehr zu ändern."); return false; }
  const montag = homebase.montagVon(von), letzter = homebase.plusTage(montag, 7 * WOCHEN - 1);
  const bis = v.bis > letzter ? letzter : v.bis;
  const spanne = Math.round((Date.parse(homebase.montagVon(bis)) - Date.parse(montag)) / (7 * 86400000)) + 1;
  wahlMerken();
  Object.assign(zustand, { von: montag, eigen: { von, bis }, spanne, fensterVon: null, wochen: WOCHEN, aktionModus: null });
  zustand.wochentageAus.clear();
  zustand.kinderAus.clear();
  nurKinder(v.kinder);
  // Nur ein eben geladener, vollständiger Stand erlaubt eine Aussage. Nach einem Fehler bleibt in zustand.uebersicht der alte Stand oder nichts.
  do {
    const vorher = zustand.uebersicht;
    await neuLaden();
    if (!aktuell()) return false;
    if (zustand.uebersicht === vorher) { vorhabenUnbekannt(v); return false; }
  } while (nurKinder(v.kinder));  // beim ersten Laden sind die anderen Kinder erst danach bekannt
  if (!pruefungsTage({ v, von, bis })) { vorhabenUnbekannt(v); return false; }
  const quadrate = pruefungsTage({ v, von, bis }).filter((t) => t.status === passend(v) && t.waehlbar)
    .map((t) => document.querySelector(`#essen-neu button[data-quadrat="${CSS.escape(t.schluessel)}"][aria-pressed="false"]`)).filter(Boolean);
  if (quadrate.length) zustand.aktionModus = v.aktion;  // ohne angehakten Tag bleibt die Leiste beim Üblichen und bietet nie von selbst das Abbestellen an
  for (const quadrat of quadrate) quadrat.click();  // derselbe Weg wie ein Tipp auf den Tag
  pruefung = { v, von, bis, gezeigt: null };
  nachholen = null;
  pruefungZeigen();
  if (quadrate.length) auswahlZeigen(quadrate[0].closest(".wochenblock"));
  return quadrate.length > 0;
}

/* Die erste angehakte Woche in Sicht holen, aber nie auf Kosten des Hinweises zur Prüfung: Er nennt, was offen ist. Haftet er oben (essen-neu.css),
   steht die Woche höchstens direkt darunter. In einem niedrigen Fenster haftet er nicht, dann wird nur gescrollt, solange er ganz zu sehen ist. */
function auswahlZeigen(block) {
  const kopf = $(".essen-neu-kopf"), hinweis = $("#essen-neu-hinweis").getBoundingClientRect(), woche = block.getBoundingClientRect();
  // Verdeckt wird ab der Oberkante der Aktionsleiste. Am Handy schwebt sie über der Zeile mit dem Zeitraum.
  const leiste = document.querySelector("#essen-neu .auswahlleiste")?.getBoundingClientRect();
  const fehlt = woche.bottom + 8 - (leiste?.height ? Math.min(leiste.top, window.innerHeight) : window.innerHeight);
  const platz = getComputedStyle(kopf).position === "sticky" ? woche.top - hinweis.height - ergebnisHoehe() - 8 : hinweis.top - ergebnisHoehe() - 8;
  if (fehlt > 0 || platz < 0) window.scrollBy(0, Math.min(Math.max(fehlt, 0), platz));
}

/* Wer eine andere Adresse öffnet, setzt nichts Unterbrochenes fort (zeigen). */
export function adresseGewechselt() { offen = null; wahlAdresse = null; }

/* Ob die App die Seite nach einem Update neu laden darf: Auswahl, Prüfung nach einer Ausnahme, offene Fenster, ein noch nicht gelesenes Ergebnis und
   Unterbrochenes stehen nur im Speicher dieser Seite. Prüfung und Unterbrochenes zählen nur, solange die Ansicht noch offen ist (auch ausgeblendet durch
   eine Störung): Wer eine andere Adresse öffnet, bekommt sie ohnehin nicht zurück. `wartet`: Antwort auf eine gesendete Bestellung steht noch aus. */
export function neuLadenMoeglich() {
  return !zustand.auswahl.size && !zustand.wartet.size && !(offen && (pruefung || unfertig || nachholen || umbauen))
    && !$("#fenster").open && !$("#kalender").open && !$("#ergebnis-hinweis");
}

/* --- Wechsel der Anmeldung ------------------------------------------------------------------------------------------ */
/* Nichts aus der alten Anmeldung bleibt: weder Auswahl und Stand noch Fenster und Hinweise. Laufende Nummern steigen weiter, damit verspätete Antworten
   verfallen. Schon gesendete Aufträge laufen auf dem Server weiter; er nennt ihren Ausgang nach der nächsten Anmeldung. */
export function zuruecksetzen() {
  if (!anfang) return;
  const { dialogNr, zeilenNr } = zustand;
  Object.assign(zustand, structuredClone(anfang), { dialogNr: dialogNr + 1, zeilenNr: zeilenNr + 1 });
  kette = Promise.resolve();
  vorab = null;
  statusNr++;
  statusLauf = new Promise(() => {});  // wer noch auf den alten Stand wartet, bekommt ihn nicht mehr
  zeigenNr++;
  umbauen = false;
  pruefung = null;
  unfertig = null;
  gemeldet = null;
  geblaettert = false;
  offen = null;
  nachholen = null;
  vorherigeWahl = null;
  wahlAdresse = null;
  standVomServer = null;
  standImBereich = null;
  laufkreisZeigen();
  document.body.classList.remove("ohneverbindung");
  $("#ergebnis-hinweis")?.remove();
  // Erst schließen (innere Rückfragen zuerst), dann leeren: Ein leerer, noch offener Dialog würde die ganze Seite sperren.
  for (const id of ["#fenster", "#kalender"]) {
    for (const dialog of [...$(id).querySelectorAll("dialog[open]"), $(id)]) dialog.close();
    $(id).replaceChildren();
  }
}
