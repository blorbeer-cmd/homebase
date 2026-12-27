/* MensaMax abrufen: Stand und Fortschritt anzeigen, Knöpfe sperren, Abruf starten und abbrechen. */
import {ansichtAbgleichen, statusZeilenAktualisieren, vonSelbstNeuLaden, zeilenUnbekannt} from "./ansicht.js";
import {$, el, isoPlus, kalendertage, montagVon, zeit} from "./grund.js";
import {fokusRetten, laufkreisZeigen, leisteBeobachten} from "./laufkreis.js";
import {bereichBis, fensterVon} from "./zeitraum.js";
import {app, heuteIso, zustand} from "./zustand.js";

/* Der sichtbare Abrufstand folgt dem Dienst, auch wenn ein anderes Fenster den Abruf gestartet hat (das startende Fenster schreibt ihn selbst). */
export function abrufstandZeigen(abruf) {
  if (!zustand.abrufLokal && !bestellungLiest()) standSchreiben(abrufstandText(abruf), abrufstandKurz(abruf));
  if (!zustand.abrufLokal) laufUebernehmen(abruf);  // sonst fragt abrufen() selbst nach; eine ältere Statusantwort ändert dann nichts
  abrufSperreAnwenden();
}

/* Text der Abrufzeile. Der Grund eines abgelehnten Starts bleibt stehen, bis ein neuer Abruf startet (hier oder in einem anderen Fenster);
   eine Statusabfrage ersetzt ihn nie durch den bisherigen Stand (Review PR #39). */
export function abrufstandText(abruf) {
  if (abruf && abruf.zustand === "laeuft") { zustand.abrufAbgelehnt = null; return abrufText(abruf); }
  return zustand.abrufAbgelehnt || abrufText(abruf) + (zustand.abrufTeil || "");
}

/* Kurzform für die Kopfzeile am Handy. null: Der ganze Text gehört auf den Bildschirm (Fehler, Ablehnung, Abbruch, nur ein Teil des
   angezeigten Zeitraums oder nur ein Kind gelesen, noch nie abgerufen).
   Ein Abruf von einem anderen Tag nennt das Datum, sonst wirkte er wie von heute. */
export function abrufstandKurz(a) {
  if (a && a.zustand === "laeuft") return "Wird gelesen …";
  if (!a || a.zustand !== "fertig" || !a.beendet || zustand.abrufAbgelehnt || zustand.abrufTeil || !zeitraumGelesen(a)) return null;
  const [datum, uhr] = zeit(a.beendet).split(", ");
  return "Stand " + (tagIso(a.beendet) === heuteIso() ? uhr : `${datum.slice(0, 6)}, ${uhr}`);
}
/* Hat dieser Abruf alle angezeigten Wochen gelesen, die sich abrufen lassen? Sonst wirkte seine Uhrzeit wie der Stand für alles, was zu sehen ist (Review PR #54). */
function zeitraumGelesen(a) {
  if (a.kind || !Array.isArray(a.wochen) || !zustand.spanne) return false;
  const heute = montagVon(heuteIso()), von = zustand.von || fensterVon(), grenze = zustand.status.abrufbar_bis;
  const abrufbar = Array.from({length: zustand.spanne}, (_, w) => isoPlus(von, 7 * w)).filter((m) => m >= heute && (!grenze || m <= grenze));
  return abrufbar.length > 0 && abrufbar.every((m) => a.wochen.includes(m));
}
const tagIso = (iso) => new Date(iso).toLocaleDateString("sv-SE", {timeZone: "Europe/Berlin"});

/* Der ganze Text bleibt immer im Dokument (Sprachausgabe); am Handy steht er unter der Kopfzeile, wenn es keine Kurzform gibt oder sie angetippt ist. */
function standSchreiben(text, kurz = null) {
  const e = $("#abrufstand"), k = $("#stand-kurz");  // die Ansicht kann inzwischen gewechselt haben
  if (e) e.textContent = text;
  if (k) { k.textContent = kurz || ""; k.hidden = !kurz; }
}

export function standKurzKnopf(abruf) {
  const kurz = abrufstandKurz(abruf);
  return el("button", {klasse: "stand-kurz", type: "button", id: "stand-kurz", hidden: !kurz, "aria-expanded": "false", "aria-controls": "abrufstand",
    title: "Abrufstand im Einzelnen", onclick: (e) => e.currentTarget.setAttribute("aria-expanded", String(e.currentTarget.getAttribute("aria-expanded") !== "true"))}, kurz || "");
}

/* Läuft ein Abruf (in diesem oder einem anderen Fenster, auch vom gekoppelten Handy), sind alle Wege zum Abruf gesperrt: der Knopf oben, „12 Wochen abrufen“
   und „Jetzt nachsehen“. Der Dienst lehnt einen zweiten Abruf sonst mit HTTP 409 ab. Gilt auch nach dem Neuaufbau der Ansicht. */
/* Eine Bestellung mit ungelesenen Tagen aus diesem Fenster liest gerade selbst. Wartet sie noch in der Reihe, sperrt sie nichts (Review PR #65). */
function bestellungLiest() {
  return [...zustand.leseAuftraege].some((id) => !zustand.bestellungen.laufend.find((b) => b.id === id)?.wartet);
}
export function abrufLaeuft() { return !!zustand.abrufLokal || bestellungLiest() || !!(zustand.status && zustand.status.abruf && zustand.status.abruf.zustand === "laeuft"); }

/* Gesperrt sind die Abrufknöpfe auch, solange der gewählte Zeitraum noch lädt: Ansicht und Knopf zeigen sonst verschiedene Wochen. */
export function abrufGesperrt() { return abrufLaeuft() || !!zustand.laedt; }

export function abrufSperreAnwenden() {
  const an = abrufGesperrt();
  for (const k of document.querySelectorAll("#abrufen, #abrufen-alle, [data-abrufen]")) k.disabled = an;
  if (!fokusOffen || an) return;
  fokusOffen = false;
  if (document.activeElement === document.body) fokusRetten(false);  // neu entscheiden: Inzwischen kann der Knopf weggescrollt sein
}

/* Der Fokus geht auf den Abrufknopf, sobald er frei ist (nur aus fokusRetten in laufkreis.js). */
export function fokusAufAbruf() {
  if (!$("#abrufen").disabled) return $("#abrufen").focus({preventScroll: true});
  fokusOffen = true;
  document.activeElement.blur();
}

/* --- Laufender Abruf ------------------------------------------------------------------------------------------------- */
/* Die Leiste „Abruf läuft“ für die Ansicht, gebaut wie „Bestellung läuft“ (laufend.js). Ohne laufenden Abruf ist sie verborgen und nimmt keinen Platz ein. */
const ABSTAND_MS = 2000;
let timer = null;
let fokusOffen = false;  // der Fokus wartet, bis der Abrufknopf wieder frei ist (abrufSperreAnwenden)

/* karte: dieselbe Leiste zum Aufklappen am Kreis (laufkreis.js), auch in anderen Bereichen. */
export function abrufLeiste(karte = false) {
  const leiste = el("section", {id: karte ? "laufkarte-abruf" : "abruf-laeuft", klasse: "laufend", "aria-label": "Laufender Abruf"}, el("div", {klasse: "lauf"},
    el("div", {klasse: "lauf-text"}, el("strong", {}, "Abruf läuft"), el("span", {klasse: "muted small", "data-lauf-zahl": ""})),
    el("button", {klasse: "knopf gefahr", type: "button", id: karte ? null : "abruf-abbrechen", onclick: abrufAbbrechen}, "Abbrechen"),
    el("progress", {"aria-label": "Gelesene Wochen"}), el("p", {klasse: "lauf-fehler small", role: "alert", hidden: true})));
  leisteFuellen(leiste);
  if (!karte) leisteBeobachten(leiste);
  return leiste;
}

/* An Ort und Stelle, damit Fokus und Berührung auf „Abbrechen“ den nächsten Stand überstehen. */
function leisteZeigen() { for (const leiste of document.querySelectorAll("#abruf-laeuft, #laufkarte-abruf")) leisteFuellen(leiste); laufkreisZeigen(); }
function leisteFuellen(leiste) {
  const a = zustand.abrufLauf;
  leiste.hidden = !a;
  if (!a) return;
  const f = a.fortschritt, balken = leiste.querySelector("progress"), knopf = leiste.querySelector("button"), fehler = leiste.querySelector(".lauf-fehler");
  // Der Dienst meldet jede Woche, bevor er sie liest: Fertig sind die Wochen davor.
  balken.max = f ? f.kinder * f.wochen : 1;
  balken.value = f ? (f.kind_nr - 1) * f.wochen + f.woche_nr - 1 : 0;
  leiste.querySelector("[data-lauf-zahl]").textContent = a.ohneAntwort ? "Gerade keine Verbindung, der Stand ist unbekannt"
    : a.abbruch ? "Endet nach der aktuellen Woche" : f ? `${f.kinder > 1 ? `Kind ${f.kind_nr} von ${f.kinder}, ` : ""}Woche ${f.woche_nr} von ${f.wochen}` : "Wird gestartet …";
  const abbruch = a.abbruch || a.abbruchLaeuft, text = (!abbruch && a.fehler) || "";
  knopf.setAttribute("aria-disabled", String(!!abbruch));  // nicht disabled: Sonst ginge der Tastaturfokus mit dem Drücken verloren
  knopf.textContent = abbruch ? "Wird abgebrochen …" : "Abbrechen";
  knopf.setAttribute("aria-label", abbruch ? "Abruf wird abgebrochen …" : "Abruf abbrechen");
  if (fehler.textContent !== text) fehler.textContent = text;  // nur bei einer Änderung: Vorleser sagen es einmal an
  fehler.hidden = !text;
}

/* Den Abruf des Dienstes übernehmen, egal welche Seite ihn gestartet hat. Was nur diese Seite weiß (Abbruch unterwegs oder gescheitert), bleibt stehen. */
function laufUebernehmen(abruf) {
  const alt = zustand.abrufLauf, laeuft = abruf?.zustand === "laeuft" && abruf.nr;
  zustand.abrufLauf = !laeuft ? null : {...abruf, ...(alt?.nr === abruf.nr ? {abbruchLaeuft: alt.abbruchLaeuft, fehler: alt.fehler} : {})};
  leisteZeigen();
  planen();
}
/* Der Dienst speichert jede Woche, bevor er die nächste meldet: Hat sich der Fortschritt geändert, gibt es in der Ansicht neue Tage. */
let abgeglichen = "";  // Fortschritt, mit dem die Ansicht zuletzt abgeglichen wurde
let gefragt = "";      // außerhalb der Ansicht: Fortschritt, dessen Statusabfrage noch läuft
async function wocheUebernehmen(abruf) {
  laufUebernehmen(abruf);
  const stand = JSON.stringify([abruf.nr, abruf.fortschritt]);
  if (stand === abgeglichen) return;
  if (!app.sichtbar()) return bereichBenachrichtigen(stand);
  if (zustand.laedt || zustand.unbekannt) return;
  abgeglichen = stand;
  await ansichtAbgleichen(true);
}
/* So erfährt auch die App von der neuen Woche, falls andere Bereiche Essen zeigen. Scheitert die Statusabfrage, folgt mit der nächsten Nachfrage ein neuer Versuch. */
async function bereichBenachrichtigen(stand) {
  if (stand === gefragt) return;
  gefragt = stand;
  const ok = await app.statusLaden();
  if (gefragt !== stand) return;  // inzwischen ist eine neuere Woche gemeldet
  gefragt = "";
  if (ok) abgeglichen = stand;
}
function ohneAntwort() { zustand.abrufLauf.ohneAntwort = true; leisteZeigen(); }

/* Fragt nach, solange ein Abruf läuft, den dieses Fenster nicht selbst gestartet hat oder den es nach dem erneuten Öffnen vorfindet. */
function planen() {
  clearTimeout(timer);
  if (zustand.abrufLauf && !zustand.abrufLokal) timer = setTimeout(nachsehen, ABSTAND_MS);
}
async function nachsehen() {
  if (document.hidden) return planen();
  const r = await app.api("GET", "abruf");
  if (zustand.abrufLokal || !zustand.abrufLauf) return;  // inzwischen hier neu gestartet oder schon beendet
  if (!r.ok) { ohneAntwort(); return planen(); }
  if (r.daten.zustand === "laeuft") return wocheUebernehmen(r.daten);
  laufUebernehmen(r.daten);
  const ok = await app.statusLaden();
  if (app.sichtbar()) await ansichtAbgleichen(ok);
}

/* Bricht genau den angezeigten Abruf ab (Nummer): Der Dienst liest die aktuelle Woche zu Ende, der Stand der übrigen bleibt. */
async function abrufAbbrechen() {
  const {nr, abbruch, abbruchLaeuft} = zustand.abrufLauf || {};
  if (!nr || abbruch || abbruchLaeuft) return;
  const setzen = (werte) => { if (zustand.abrufLauf?.nr === nr) { Object.assign(zustand.abrufLauf, werte); leisteZeigen(); } };
  setzen({abbruchLaeuft: true, fehler: null});
  const r = await app.api("POST", "abruf/abbrechen", {nr});
  setzen(r.ok ? {abbruchLaeuft: false, abbruch: true} : {abbruchLaeuft: false, fehler: r.daten.fehler || "Abbrechen hat nicht geklappt. Bitte noch einmal versuchen."});
}

export function abrufText(a) {
  if (!a || a.zustand === "leer") return "Noch nicht abgerufen.";
  if (a.zustand === "laeuft") return "MensaMax wird gelesen …";
  return a.text || a.meldung || (a.zustand === "fertig" ? "Abruf fertig." : "Abruf nicht erfolgreich.");
}

/* alle = false: nur der angezeigte Zeitraum (schnell); alle = true: das ganze Fenster der Übersicht (zwölf Wochen, dauert länger). */
export async function abrufen(alle = false) {
  const sperren = (an) => { for (const k of document.querySelectorAll("#abrufen, #abrufen-alle, [data-abrufen]")) k.disabled = an || abrufGesperrt(); };
  if (zustand.laedt) return;  // der Zeitraum wechselt gerade: gelesen wird erst, wenn der angezeigte Zeitraum feststeht
  if (zustand.abrufLokal || bestellungLiest()) return;  // dieses Fenster startet oder liest schon: nie ein zweiter Start
  zustand.abrufLokal = true;  // gilt ab hier, auch vor der Antwort auf den Start: eine Statusabfrage dazwischen gibt die Knöpfe nicht frei
  zustand.abrufAbgelehnt = null;  // ein neuer Start ersetzt den Grund einer früheren Ablehnung
  sperren(true);
  const grenze = zustand.status && zustand.status.abrufbar_bis;  // letzter abrufbarer Montag
  const heute = montagVon(heuteIso());
  const sichtbarVon = zustand.von || fensterVon(), sichtbarBis = bereichBis(sichtbarVon);
  const fenster = alle ? fensterVon() : sichtbarVon;
  const datum = fenster < heute ? heute : fenster;  // vergangene Wochen lassen sich nicht abrufen: ab der laufenden Woche lesen
  const montageBis = (iso) => new Date(montagVon(iso) + "T12:00:00");
  let wochen = alle ? zustand.wochen - Math.round(kalendertage(new Date(fenster + "T12:00:00"), new Date(datum + "T12:00:00")) / 7)
    : Math.floor(kalendertage(new Date(datum + "T12:00:00"), montageBis(sichtbarBis)) / 7) + 1;  // der angezeigte Zeitraum, nur seine Wochen
  if (grenze) {
    const montag = new Date(datum + "T12:00:00"); montag.setDate(montag.getDate() - ((montag.getDay() + 6) % 7));
    wochen = Math.min(wochen, Math.floor(kalendertage(montag, new Date(grenze + "T12:00:00")) / 7) + 1);
  }
  // Der kurze Abruf liest nur den sichtbaren Zeitraum und braucht dort eine abrufbare Woche; der Übersichtsknopf liest das ganze Fenster und hängt nicht an der Tabellenwoche.
  const leer = wochen < 1 || (!alle && (sichtbarBis < heute || (grenze && sichtbarVon > isoPlus(grenze, 6))));
  if (leer) { zustand.abrufLokal = false; sperren(false); zustand.abrufAbgelehnt = "Dieser Zeitraum liegt außerhalb der abrufbaren Wochen."; standSchreiben(zustand.abrufAbgelehnt); return; }  // nie eine Anfrage für null oder negative Wochen, nie für unsichtbare Wochen allein
  const teil = alle && wochen < zustand.wochen;
  zustand.abrufTeil = teil ? ` (nur ${wochen} von ${zustand.wochen} angezeigten Wochen)` : "";  // bleibt nach dem Neuaufbau der Ansicht sichtbar
  const r = await app.api("POST", "abruf", {datum, wochen});
  if (!r.ok) {
    zustand.abrufLokal = false;  // abgelehnter Start: die Sperre richtet sich wieder nach dem Stand des Dienstes
    zustand.abrufAbgelehnt = r.daten.fehler;  // bleibt bis zum nächsten Start sichtbar, auch nach Statusabfragen
    standSchreiben(r.daten.fehler); sperren(false);
    // Ein abgelehnter Start kann den Abrufstand entwertet haben: Zeilen sofort neu lesen.
    if (!await app.statusLaden()) { zeilenUnbekannt(); return; }  // ohne gültigen Status keine alten Zeilen stehen lassen
    if ($(".ueberblick")) await statusZeilenAktualisieren();
    return;
  }
  if (teil) standSchreiben(`Es werden nur ${wochen} von ${zustand.wochen} angezeigten Wochen gelesen (vergangene Wochen und Wochen weiter voraus sind bei MensaMax nicht abrufbar).`);
  zustand.abrufLokal = true;  // dieses Fenster schreibt den Abrufstand selbst, bis der Abruf endet
  laufUebernehmen(r.daten);
  const warten = async () => {
    const s = await app.api("GET", "abruf");
    if (!s.ok && zustand.abrufLauf) { ohneAntwort(); setTimeout(warten, ABSTAND_MS); return; }  // der Dienst liest trotzdem weiter
    if (!(teil && s.daten.zustand === "laeuft")) standSchreiben(abrufText(s.daten) + (teil ? ` (nur ${wochen} von ${zustand.wochen} angezeigten Wochen)` : ""), abrufstandKurz(s.daten));
    if (s.daten.zustand === "laeuft") { wocheUebernehmen(s.daten); setTimeout(warten, 1500); return; }  // ohne await: Eine späte Antwort auf den Abgleich hält weder Kreis noch Abrufsperre fest
    zustand.abrufLokal = false;
    laufUebernehmen(s.daten);
    sperren(false);
    await app.statusLaden();
    if (app.sichtbar() && !$("#fenster").open) vonSelbstNeuLaden();
  };
  warten();
}
