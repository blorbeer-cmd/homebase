/* Die Bestellansicht aufbauen und mit dem Stand des Dienstes abgleichen. */
import {abrufen, abrufLeiste, abrufstandText, abrufstandZeigen, standKurzKnopf} from "./abruf.js";
import {auswahlPruefen} from "./auswahl.js";
import {abschluesseZeigen} from "./ergebnis.js";
import {fokusMerken, fokusZurueck} from "./fenster.js";
import {$, el, euro, montagVon, statusSetzen, symbol} from "./grund.js";
import {guthabenStand, guthabenText} from "./guthaben.js";
import {heuteBeobachten} from "./heute.js";
import {bestellungenUebernehmen, laufendLeiste} from "./laufend.js";
import {auswahlAktualisieren, auswahlLeiste} from "./leiste.js";
import {gerichteJeKind, wochenKarte, wochenZaehlung, zelleBedienbar} from "./tafel.js";
import {bestelltesMenue, kindAktiv, menueWaehlbar, preiseMerken, statusEff, tagAnzeige, tageImBereich, tagSichtbar, uebersichtNormalisieren, waehlbar} from "./tage.js";
import {aufgabenListe, blockTage, einzelheitenZeigen, guthabenZahl, legendeAktualisieren, quadratSetzen, uebersichtLeiste, uebersichtMenues, wochenblockName, wochenwahlSetzen} from "./uebersicht.js";
import {bereichBis, gezeigteWochen, UEBERSICHT_WOCHEN, uebersichtPfad, zeitraumFestlegen} from "./zeitraum.js";
import {app, heuteIso, zustand} from "./zustand.js";

/* Oben der gewählte Zeitraum als Tafel mit der Aktionsleiste, darunter die Zwölf-Wochen-Übersicht. Die Leiste bestellt oder bestellt ab, was angehakt ist;
   ohne Haken meint sie die offenen bzw. bestellten Tage des Zeitraums. Beides öffnet zuerst die Vorschau. Ohne Detailtafel (app.detailtafel) steht statt
   Tafel und Übersicht eine Liste der Wochen des Zeitraums da; bedient wird sie genauso. */
export async function ansicht(ziel) {
  // Ohne gültigen Stand der App ist das heutige Datum unbekannt: erst laden; gelingt das nicht, eine Meldung statt einer Tafel zeigen.
  if (!standGueltig()) await app.statusLaden();
  if (!standGueltig()) {
    ziel.replaceChildren(el("p", {klasse: "meldung schlecht", role: "alert"}, `Der Stand von ${app.name} konnte nicht geladen werden. Die Bestellungen lassen sich gerade nicht anzeigen.`), erneutLaden());
    return;
  }
  const nr = ++zustand.zeilenNr;  // gemeinsame Nummerierung mit statusZeilenAktualisieren: nur die jüngste Antwort zählt
  zeitraumFestlegen();
  const r = await app.api("GET", uebersichtPfad());
  if (nr !== zustand.zeilenNr) return ansicht(ziel);  // eine jüngere Abfrage hat begonnen: neu lesen statt Älteres zu zeigen
  const wechsel = zustand.laedt;  // ein anderer Zeitraum ersetzt die Tafel immer
  zustand.laedt = false;
  if (vonSelbst && !wechsel && ansichtAufgebaut() && ($("#fenster").open || $("#kalender").open)) {  // erst jetzt wird die Tafel ersetzt: Inzwischen kann sich ein Fenster geöffnet haben
    neuaufbauOffen = true;
    if (!r.ok) zeilenUnbekannt();
    return;
  }
  if (!r.ok) {
    if (r.status === 400) { zustand.von = null; zustand.fensterVon = null; zustand.spanne = null; zustand.wochen = UEBERSICHT_WOCHEN; zustand.eigen = null; }  // ein abgelehnter Start bleibt nicht gespeichert
    ziel.replaceChildren(el("p", {klasse: "meldung schlecht"}, r.daten.fehler), erneutLaden());
    return;
  }
  const u = uebersichtNormalisieren(r.daten);
  zustand.unbekannt = false;  // gültiger Stand: die Aktionsleiste rechnet wieder
  preiseMerken(u.kinder);
  zustand.uebersicht = u;
  neuaufbauOffen = false;
  const kopf = el("div", {klasse: "seitenkopf"},
    el("h1", {}, "Essen"),
    el("div", {klasse: "seitenkopf-rechts"},
      standKurzKnopf(zustand.status && zustand.status.abruf),
      el("span", {id: "abrufstand", klasse: "muted small", role: "status"}, abrufstandText(zustand.status && zustand.status.abruf)),
      el("button", {klasse: "knopf symbolknopf", type: "button", id: "abrufen", "aria-label": "MensaMax für den angezeigten Zeitraum abrufen", title: "Jetzt bei MensaMax nachsehen (angezeigter Zeitraum)", onclick: () => abrufen()}, symbol("abrufen"))));
  if (!u.kinder.length) {
    ziel.replaceChildren(kopf, el("p", {klasse: "meldung", id: "wochenleer"}, app.leer));
    return;
  }
  const fokus = ziel.contains(document.activeElement) ? fokusMerken() : null;
  ziel.replaceChildren(kopf, abrufLeiste(), laufendLeiste(), aufgabenListe(u), ...(app.detailtafel ? [wochenKarte(u.kinder, zustand.von), uebersichtLeiste(u, zustand.von)]
    : [el("div", {klasse: "wochenansicht"}, wochenKarte(u.kinder, zustand.von), uebersichtLeiste(u, zustand.von), el("div", {klasse: "aktionen unten"}, auswahlLeiste(u.kinder)))]));
  auswahlAktualisieren();
  if (!app.detailtafel) heuteBeobachten();
  fokusZurueck(fokus);  // das fokussierte Element wurde ersetzt, z. B. der Auslöser eines eben geschlossenen Fensters
  if (document.body.classList.contains("ohneverbindung")) zeilenUnbekannt();  // Fehlerbanner aktiv: nie „Nicht bestellt“ aufbauen
}

function standGueltig() { return /^\d{4}-\d{2}-\d{2}$/.test(heuteIso()); }
function erneutLaden() { return el("button", {klasse: "knopf", type: "button", onclick: () => app.neuLaden()}, "Erneut laden"); }

/* Lässt sich der Stand nicht laden, gilt jede angezeigte Zeile als „Stand unbekannt“ (Eingaben und Fokus bleiben erhalten). */
export function zeilenUnbekannt() {
  zustand.zeilenNr += 1;  // ausstehende Übersichtsantworten sind überholt und dürfen „Stand unbekannt“ nie überschreiben
  zustand.unbekannt = true;  // auch die Aktionsleiste und die Namen der Wochenblöcke sagen dann „Stand unbekannt“, ohne Zahlen
  for (const block of document.querySelectorAll("[data-montag]")) block.setAttribute("aria-label", wochenblockName(block.dataset.montag, null, block.dataset.tage.split("|")));  // der angesagte Zeitraum bleibt der gezeigte
  if ($("#auswahlzahl")) auswahlAktualisieren();
  for (const zeile of document.querySelectorAll("[data-zeile]")) statusSetzen(zeile.querySelector(".status"), "unbekannt");
  for (const z of document.querySelectorAll("[data-zaehlung]")) z.textContent = "· Stand unbekannt";  // keine Zahlen ohne gültigen Stand
  for (const knopf of document.querySelectorAll("button.wochenwahl")) wochenwahlSetzen(knopf, []);  // ohne gültigen Stand sind auch die Wochenknöpfe der Kinder gesperrt
  for (const q of document.querySelectorAll("[data-quadrat]")) {
    if (q.classList.contains("kein")) continue;
    q.className = "sq unbekannt starr"; q.title = "Stand unbekannt"; q.replaceChildren(symbol("frage"));
    if (q.tagName === "BUTTON") {  // der Knopf sagt es auch dem Vorleser: kein alter Status, nicht bedienbar
      q.setAttribute("aria-disabled", "true"); q.tabIndex = -1; q.setAttribute("aria-label", "Stand unbekannt (nicht wählbar)");
    }
  }
  for (const nachbar of document.querySelectorAll(".nachbar")) nachbar.replaceChildren(el("p", {klasse: "nachbar-laedt muted"}, "Stand unbekannt"));  // das Bild beim Wischen (wischen.js) zeigt auch keinen alten Stand
  einzelheitenZeigen();
  const aufgaben = document.querySelector(".aufgaben");
  if (aufgaben) aufgaben.hidden = true;  // ohne gültigen Stand keine Aussage wie „noch nicht bestellt“
}

/* Statuszeilen an Ort und Stelle aktualisieren (Eingaben, Fokus und offene Formulare bleiben unberührt). */
export async function statusZeilenAktualisieren() {
  if (!app.detailtafel) zeitraumFestlegen();  // eine neue Woche hat begonnen: die Liste geht mit
  const nr = ++zustand.zeilenNr;
  const r = await app.api("GET", uebersichtPfad());
  if (nr !== zustand.zeilenNr) return true;  // eine neuere Abfrage läuft oder ist fertig: diese späte Antwort wird verworfen
  if (!r.ok) { zeilenUnbekannt(); return false; }
  uebersichtNormalisieren(r.daten);
  let abweichung = auswahlPruefen(r.daten.kinder).length > 0;  // geändertes oder entferntes Konto: Ansicht neu aufbauen
  const bekannt = new Set(r.daten.kinder.map((k) => k.id));
  if ([...document.querySelectorAll("[data-guthaben]")].some((e) => !bekannt.has(e.dataset.guthaben)) || (zustand.kinder || []).some((k) => !bekannt.has(k.id))) abweichung = true;
  if (r.daten.kinder.length && !document.querySelector(".ueberblick")) abweichung = true;  // erstes Kind in der leeren Ansicht
  if (document.querySelector(".ueberblick") && r.daten.kinder.some((k) => !(zustand.kinder || []).some((x) => x.id === k.id))) abweichung = true;  // neues Kind (Vergleich mit den gezeigten Kindern, nicht mit der Tabelle: ein leerer Filter hat keinen Kopf)
  if ([...document.querySelectorAll("[data-montag]")].map((b) => b.dataset.montag).join() !== gezeigteWochen(r.daten).join()) abweichung = true;  // anderes Fenster
  if ([...document.querySelectorAll("[data-montag]")].some((b) => b.dataset.tage !== blockTage(r.daten.kinder, b.dataset.montag).join("|"))) abweichung = true;  // ein Betreuungstag am Wochenende kam dazu oder fiel weg, auch außerhalb des angezeigten Zeitraums
  { const leiste = document.querySelector(".ueberblick .wochenbloecke"); if (leiste && leiste.dataset.menues !== uebersichtMenues(r.daten).join("|")) abweichung = true;  // ein neues bestelltes Menü braucht einen Eintrag in der Legende
    if (leiste && leiste.dataset.heute !== heuteIso()) abweichung = true; }  // nach Mitternacht ist ein anderes Datum hervorgehoben
  preiseMerken(r.daten.kinder);
  const wocheBis = zustand.von ? bereichBis(zustand.von) : null;
  const erwartet = zustand.von ? new Set(tageImBereich(r.daten.kinder, zustand.von)) : new Set();  // Tage, die die Tafel mit den gewählten Wochentagen zeigt
  for (const kind of r.daten.kinder) {
    for (const t of kind.tage) {
      if (!tagSichtbar(t) || !waehlbar(t, kind)) zustand.auswahl.delete(kind.id + "|" + t.datum);  // ein nicht mehr wählbarer Tag (auch ausgeblendet, Frist vorbei, außerhalb des Zeitraums) bleibt nicht in der Auswahl
      const q = document.querySelector(`[data-quadrat="${CSS.escape(kind.id + "|" + t.datum)}"]`);
      if (q) quadratSetzen(q, kind, t, t.datum);
      if (!app.detailtafel || !wocheBis || t.datum < zustand.von || t.datum > wocheBis) continue;  // Zeilen gibt es nur für den angezeigten Zeitraum
      // Planhinweis der App: steht auch in einer leeren Zelle ohne Bestellzeile (nur das andere Kind hat an diesem Tag Betreuung); ein anderer Text baut neu auf.
      const hinweis = document.querySelector(`[data-planhinweis="${CSS.escape(kind.id + "|" + t.datum)}"]`);
      if ((hinweis ? hinweis.textContent : "") !== (erwartet.has(t.datum) && t.planhinweis || "")) abweichung = true;
      const zeile = document.querySelector(`[data-zeile="${CSS.escape(kind.id + "|" + t.datum)}"]`);
      const sichtbar = tagSichtbar(t) && erwartet.has(t.datum);  // dieselbe Regel wie in wochenKarte
      if (!!zeile !== sichtbar) abweichung = true;  // fehlende oder nicht mehr erwartete Zeile: Ansicht neu aufbauen
      if (!zeile) continue;
      if (!!zeile.querySelector("input") !== zelleBedienbar(kind, t)) { abweichung = true; if (!zelleBedienbar(kind, t)) zustand.auswahl.delete(kind.id + "|" + t.datum); }  // Frist vorbei oder neuer Status: Zelle neu aufbauen
      if ((zeile.dataset.angebote || "[]") !== JSON.stringify(t.angebote || [])) abweichung = true;  // andere Menüs oder Preise: Zelle samt Menüwahl neu aufbauen
      statusSetzen(zeile.querySelector(".status"), statusEff(kind.id, t));
      zeile.dataset.status = statusEff(kind.id, t);
      if (!!zeile.querySelector(".menue-chip") !== (menueWaehlbar(kind, t) && kindAktiv(kind.id)) || (zeile.querySelector("[data-menue-bestellt]")?.textContent ?? "") !== (bestelltesMenue(kind, t) ? "Menü: " + bestelltesMenue(kind, t) : "")) abweichung = true;  // Menüangebot oder bestelltes Menü hat sich geändert: Zelle neu aufbauen
      const anzeige = tagAnzeige(kind.id, t);
      const gericht = anzeige.gericht, preis = anzeige.preis_cent != null ? " · " + euro(anzeige.preis_cent) : "";
      const g = zeile.querySelector(".gericht"), p = zeile.querySelector(".preis");
      if (g.textContent !== gericht || p.textContent !== preis) {
        g.textContent = gericht; p.textContent = preis;
        const tr = zeile.closest("tr");
        if (tr.classList.contains("gleich")) { tr.classList.remove("gleich"); tr.querySelector(".gericht-zeile")?.remove(); }  // nur ein Kind hat jetzt ein anderes Gericht: Angaben je Kind einblenden, nie die gemeinsame Angabe überschreiben
      }
    }
    const stand = document.querySelector(`[data-guthaben="${CSS.escape(kind.id)}"]`);
    if (stand) { stand.textContent = app.detailtafel ? guthabenText(kind) : guthabenZahl(kind); stand.title = guthabenStand(kind); }
  }
  zustand.unbekannt = false;  // gültiger Stand
  for (const g of document.querySelectorAll("[data-gerichte]")) g.textContent = gerichteJeKind(r.daten.kinder, g.dataset.gerichte);
  for (const z of document.querySelectorAll("[data-zaehlung]")) { const text = wochenZaehlung(r.daten.kinder, z.dataset.zaehlung); z.textContent = text ? "· " + text : ""; }
  for (const block of document.querySelectorAll("[data-montag]")) block.setAttribute("aria-label", wochenblockName(block.dataset.montag, r.daten.kinder));
  legendeAktualisieren(r.daten);
  zustand.uebersicht = r.daten;
  einzelheitenZeigen();
  zustand.kinder = r.daten.kinder;  // Gruppenkästchen und Sammelknöpfe prüfen denselben, aktuellen Stand wie die Zeilen
  if ($("#auswahlzahl")) auswahlAktualisieren();
  const aufgaben = document.querySelector(".aufgaben");
  if (aufgaben && !aufgaben.contains(document.activeElement)) aufgaben.replaceWith(aufgabenListe(r.daten));  // Aufgaben folgen dem Stand
  return !abweichung;
}

/* Den Stand der App übernehmen (nach jeder Statusabfrage der App). Ohne gültige Antwort (null) gilt die Klasse „ohneverbindung“: Was sichtbar ist, kann
   veraltet sein, und die Tafel zeigt nie „Nicht bestellt“ aus altem Stand. */
export function statusUebernehmen(daten) {
  document.body.classList.toggle("ohneverbindung", !daten);
  if (!daten) return;
  zustand.status = daten;
  abrufstandZeigen(daten.abruf);
  abschluesseZeigen(daten.abschluesse);
  bestellungenUebernehmen(daten.bestellungen);
}

/* Die sichtbare Ansicht mit dem Dienst abgleichen, nachdem die App ihren Status geladen hat (ok: ob das gelang). Neu aufgebaut wird nur bei Abweichungen
   und nie unter einem offenen Fenster, Formular oder Kalender; der Neuaufbau folgt dann beim nächsten Abgleich. Unter einem offenen Fenster ändert sich
   nur „Stand unbekannt“. */
let neuaufbauOffen = false;  // zurückgestellter Neuaufbau: Der Abgleich hat den neuen Stand schon übernommen und meldet dieselbe Abweichung nicht immer noch einmal
export async function ansichtAbgleichen(ok) {
  if (!ok) { zeilenUnbekannt(); return; }
  if (!ansichtAufgebaut() || $("#fenster").open) return;
  if (!await statusZeilenAktualisieren()) neuaufbauOffen = true;
  if (!neuaufbauOffen || $("#fenster").open || $("#kalender").open || document.activeElement.closest("details[open]")) return;  // das Fenster kann sich während der Abfrage geöffnet haben
  await vonSelbstNeuLaden();
}

/* Neuaufbau, den niemand angefordert hat (Abgleich, Ende eines Abrufs): Er ersetzt die Tafel nie unter einem offenen Fenster oder Kalender. */
let vonSelbst = 0;
export async function vonSelbstNeuLaden() {
  vonSelbst += 1;
  try { await app.neuLaden(); } finally { vonSelbst -= 1; }
}
/* Nach dem Schließen des Kalenders einen zurückgestellten Neuaufbau nachholen (für #fenster ruft die App ansichtAbgleichen auf). */
export async function neuaufbauNachholen() {
  if (neuaufbauOffen && app.sichtbar() && !zustand.laedt && !zustand.unbekannt) await ansichtAbgleichen(true);
}
export function ansichtAufgebaut() { return !!(document.querySelector(".ueberblick") || document.querySelector("#wochenleer")); }
