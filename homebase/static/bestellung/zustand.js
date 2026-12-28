/* Eigener Zustand der Bestelloberfläche und die Anbindung an die App. */
import {isoPlus, kalendertage, kalenderwoche} from "./grund.js";

/* Was die Bestelloberfläche von der App braucht. Die App übergibt es einmal beim Start (einrichten in index.js); alles andere kennt sie nicht. */
export const app = {
  name: "",             // Name der App in Texten
  tag: "",              // Wort für einen Tag mit Betreuung, Mehrzahl mit „e“ („Kita-Tag“, „Betreuungstag“)
  fristVon: "",         // wessen Bestellfrist gilt („der Kita“)
  leer: "",             // Text, solange kein Kind eingerichtet ist
  spaeter: "",          // wo ein noch offener Ausgang später steht („LunchLoop später unter „Meldungen“ ansehen“)
  menuewahl: null,      // true: Menü je Tag wählbar; false: bestellt wird immer das Standardmenü, bestellte Menüs werden nur angezeigt
  detailtafel: null,    // true: Tafel eines wählbaren Zeitraums über der Übersicht; false: statt Tafel und Übersicht eine Liste der Wochen des Zeitraums, Einzelheiten zum Aufklappen
  api: null,            // async (methode, pfad, inhalt) => {ok, status, daten}; status 0 = keine eindeutige Antwort. Wirft nie. Pfade: README.md
  statusLaden: null,    // async () => ok; holt den Stand der App und gibt ihn mit statusUebernehmen weiter
  neuLaden: null,       // async () => baut die gerade sichtbare Ansicht der App neu auf
  sichtbar: null,       // () => ob die App gerade die Bestellansicht zeigt
  abrufknopf: null,     // () => Abrufknopf des gerade gezeigten anderen Bereichs oder null: Dorthin geht der Fokus, wenn ein Vorgang endet (laufkreis.js)
  meldungenGeaendert: null,  // () => die Liste der Meldungen über fertige Aufträge (meldungenOffen in meldung.js) hat sich geändert
  meldungenOeffnen: null,    // () => zeigt, wo die App diese Liste anbietet
  leistenUnten: null,   // Auswahl (CSS) der Leisten, die in der App unten haften: Darüber schwebt der Kreis
};
export function verbinden(angaben) {
  const fehlt = Object.keys(app).filter((name) => angaben[name] == null), fremd = Object.keys(angaben).filter((name) => !(name in app));
  if (fehlt.length || fremd.length) throw new Error(`Bestelloberfläche: fehlende Angaben [${fehlt.join(", ")}], unbekannte Angaben [${fremd.join(", ")}]`);
  if (angaben.menuewahl && !angaben.detailtafel) throw new Error("Bestelloberfläche: Die Menüwahl steht in der Detailtafel (menuewahl braucht detailtafel)");
  Object.assign(app, angaben);
}

export const zustand = {
  status: null,              // letzter Stand der App: jetzt, abrufbar_bis, max_essen, abruf (statusUebernehmen)
  uebersicht: null,          // zuletzt geladene Übersicht
  kinder: null,              // Kinder mit ihren Tagen, wie die Tafel sie zeigt
  preise: null,              // gemerkter Stand je Tag „kind|datum“, auch außerhalb des geladenen Fensters
  auswahl: new Set(),        // gewählte Tage „kind|datum“
  ruhend: new Map(),        // gewählte Tage „kind|datum“, die gerade ein Auftrag bearbeitet: {status, konto} (haekchenFolgen in tage.js)
  auswahlKonto: {},          // MensaMax-Konto je Kind beim Ankreuzen
  menueTag: {},              // gewähltes Menü je Tag (nur mit Menüwahl)
  menueVerfallen: {},        // Hinweise zu Menüs, die es nicht mehr gibt
  von: null, spanne: null, eigen: null,       // angezeigter Zeitraum: Montag, Wochen (Vorgabe: grundspanne), eigener Zeitraum aus dem Kalender
  laufendeWoche: null,                        // Montag der laufenden Woche beim letzten Laden
  wochen: 12, fensterVon: null,               // geladenes Fenster der Übersicht
  kinderAus: new Set(), wochentageAus: new Set(),  // abgewählte Kinder und Wochentage
  offeneWochen: new Set(),                    // Montage der aufgeklappten Wochen (nur ohne Detailtafel)
  filterOffen: false,                         // Handy: Kinder, Zeitraum und Wochentage aufgeklappt
  aktionModus: null, aktionEff: null, hatteAuswahl: false,  // im Menü gewählte und tatsächlich angebotene Aktion
  laedt: false, unbekannt: false,             // Zeitraum lädt gerade; kein gültiger Stand
  abrufLokal: false, abrufAbgelehnt: null, abrufTeil: "",  // Abruf aus diesem Fenster
  abrufLauf: null,                            // laufender Abruf laut Dienst, auch aus einem anderen Fenster (abruf.js)
  dialogNr: 0, zeilenNr: 0,                   // laufende Nummern gegen verspätete Antworten
  leseAuftraege: new Set(),                   // davon Bestellungen mit ungelesenen Tagen: So lange startet hier kein Abruf
  wartet: new Set(),                          // Kennungen, auf deren Antwort diese Seite noch wartet
  gezeigt: new Set(),                         // Kennungen, deren Ausgang diese Seite schon gezeigt hat
  bestellungen: {laufend: [], ohneAntwort: false},  // laufende Aufträge aller Seiten laut Dienst (laufend.js)
};

/* Funktionen, die Browsertests ersetzen können (vorschau, vorschauBeides, wochenTage). Aufrufer in anderen Dateien nehmen sie von hier; jede Datei trägt
   ihre eigenen ein. Im Betrieb ändert sie niemand. */
export const austauschbar = {};

export function heuteIso() { return (zustand.status && zustand.status.jetzt || "").slice(0, 10); }

export function wochenName(montag) {
  const diff = Math.round(kalendertage(new Date(isoPlus(heuteIso(), -((new Date(heuteIso() + "T12:00:00").getDay() + 6) % 7)) + "T12:00:00"), new Date(montag + "T12:00:00")) / 7);
  return {0: "Diese Woche", 1: "Nächste Woche", 2: "Übernächste Woche", [-1]: "Letzte Woche"}[diff] || "KW " + kalenderwoche(montag);
}
