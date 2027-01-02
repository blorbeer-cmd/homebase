// homebase – Oberfläche für "Heute", "Woche", "Essen" und "Profil". Alle Daten kommen von der API;
// Rechte prüft der Server.
"use strict";

const ESSEN_KLASSE = {
  bestellt: "k-bestellt",
  nicht_bestellt: "k-fehlt",
  abbestellt: "k-neutral",
  kein_angebot: "k-neutral",
  kein_essen_geplant: "k-neutral",
  unbekannt: "k-unbekannt",
};
// Plakette am Zeichen des Kindes; ohne Plakette (blass) ist kein Essen geplant.
const ESSEN_PLAKETTE = { "k-bestellt": "✓", "k-fehlt": "!", "k-klaeren": "!", "k-laeuft": "…", "k-unbekannt": "?" };
const AKTUALISIEREN_MS = 5 * 60 * 1000;
const ABMELDUNG_SCHLUESSEL = "homebase-abmeldung-ausstehend";

// ---------- Letzter Stand für den Start ohne Netz ----------
// Der zuletzt geladene Stand (genau die Antworten, die der Server diesem Zugang geliefert hat) bleibt im Browserspeicher, damit die
// App ohne Netz den letzten Stand mit Zeitpunkt zeigt. Er gilt nie als aktuell (Banner, „Stand unbekannt“, Bestätigungen gesperrt)
// und wird beim Abmelden, bei abgelaufener Sitzung und nach 7 Tagen gelöscht.
const STAND_SCHLUESSEL = "homebase-letzter-stand";
const STAND_MAX_ALTER_MS = 7 * 24 * 3600 * 1000;
const STAND_MAX_EINTRAEGE = 8;

// ---------- Fernzugang über Cloudflare Access (ADR 0007) ----------
// Am Fernzugang setzt der Server <meta name="homebase-zugang" content="access">. Angemeldet wird dort nur über Cloudflare: kein
// Code, Abmelden beendet auch die Cloudflare-Sitzung. Den letzten Stand speichert die App am Fernzugang nur, wenn das in diesem
// Browser eingeschaltet ist („Das ist mein Gerät“). Lehnt Cloudflare die Anmeldung ab (Umleitung zur Anmeldeseite, 401), wird er
// sofort gelöscht; danach startet die App ohne Netz nicht mehr mit Familiendaten. Serverfehler (5xx) lassen ihn stehen.
const FERNZUGANG = document.querySelector('meta[name="homebase-zugang"]')?.getAttribute("content") === "access";
const OFFLINE_ERLAUBT_SCHLUESSEL = "homebase-offline-erlaubt";
const ABGELEHNT_MARKE = "homebase-abgelehnt";  // setzt der Service Worker, wenn Cloudflare das Laden der Seite ablehnt
// Signal an andere offene Tabs: Cloudflare hat die Anmeldung abgelehnt; sie verwerfen Sitzung und Stand im Arbeitsspeicher
// (Codex-Review PR #15). Setzt auch die Löschseite des Service Workers.
const ABLEHNUNG_SIGNAL = "homebase-ablehnung";

function ablehnungMelden() {
  standLoeschen();
  if (!FERNZUGANG) return;
  try { localStorage.setItem(ABLEHNUNG_SIGNAL, String(Date.now())); } catch { /* ohne Browserspeicher kein Signal */ }
}

function offlineErlaubt() {
  if (!FERNZUGANG) return true;  // im Heimnetz wie bisher auf allen Geräten
  try { return localStorage.getItem(OFFLINE_ERLAUBT_SCHLUESSEL) === "1"; } catch { return false; }
}

function offlineErlauben(an) {
  try {
    if (an) localStorage.setItem(OFFLINE_ERLAUBT_SCHLUESSEL, "1");
    else localStorage.removeItem(OFFLINE_ERLAUBT_SCHLUESSEL);
  } catch { /* ohne Browserspeicher bleibt es aus */ }
  if (!an) standLoeschen();
}

async function abgelehntPruefen() {
  // Hat der Service Worker eine Ablehnung durch Cloudflare gemerkt, ist der gespeicherte Stand nicht mehr gedeckt: löschen.
  if (!FERNZUGANG || !("caches" in window)) return;
  try { if (await caches.has(ABGELEHNT_MARKE)) standLoeschen(); } catch { /* Zwischenspeicher nicht lesbar */ }
}

async function abgelehntVergessen() {
  if (!FERNZUGANG || !("caches" in window)) return;
  try { await caches.delete(ABGELEHNT_MARKE); } catch { /* egal */ }
}

function standLesen() {
  try {
    const roh = JSON.parse(localStorage.getItem(STAND_SCHLUESSEL) || "null");
    if (!roh || roh.v !== 1 || !roh.sitzung || typeof roh.eintraege !== "object" || !roh.eintraege) return null;
    // Abgelaufene Einträge werden hier tatsächlich entfernt (nicht nur ignoriert); ein ganz abgelaufener Speicher wird gelöscht.
    const frisch = Object.entries(roh.eintraege)
      .filter(([, e]) => e && typeof e.abgerufen === "number" && Date.now() - e.abgerufen <= STAND_MAX_ALTER_MS);
    if (!frisch.length) { standLoeschen(); return null; }
    if (frisch.length !== Object.keys(roh.eintraege).length) {
      roh.eintraege = Object.fromEntries(frisch);
      localStorage.setItem(STAND_SCHLUESSEL, JSON.stringify(roh));
    }
    return roh;
  } catch { return null; }
}

// ---------- Vorrat für den Wechsel zwischen den Bereichen ----------
// Die letzten Antworten für Übersicht, Essen und Ausnahmen bleiben kurz im Arbeitsspeicher und werden im Hintergrund vorgeladen
// (vorratLaden). Beim Wechsel steht die Ansicht damit sofort da; gleich danach liest sie den Stand beim Server neu. Der Vorrat ist nie älter, als eine
// offene Ansicht zwischen zwei Aktualisierungen ohnehin wird. Er verfällt nach jeder Änderung, bei einer Störung und beim Abmelden.
const VORRAT_PFADE = /^\/api\/(tag|woche|planung|essen\/status|essen\/uebersicht)(\?|$)/;
const VORRAT_GILT_MS = 6 * 60 * 1000;  // etwas länger als AKTUALISIEREN_MS, damit der Takt ihn rechtzeitig erneuert
const VORRAT_FRISCH_MS = 2 * 60 * 1000;  // so lange wird nicht noch einmal vorgeladen
const VORRAT_MAX = 12;
const VORRAT_WARTEN_MS = 500;
const vorrat = new Map();  // Pfad → { sitzung, zeit, roh }
let vorratNummer = 0;  // steigt mit jedem Leeren: Eine Antwort, die davor angefragt wurde, kommt nicht mehr hinein
let vorratTimer = null;
function vorratLeeren() {
  vorratNummer++;
  vorrat.clear();
}
function vorratMerken(pfad, nummer, zeit, roh) {
  if (nummer !== vorratNummer || !VORRAT_PFADE.test(pfad)) return;
  vorrat.delete(pfad);
  vorrat.set(pfad, { sitzung: zustand.sitzung, zeit, roh });
  if (vorrat.size > VORRAT_MAX) vorrat.delete(vorrat.keys().next().value);
}
// Endet ein Abruf bei MensaMax oder eine Bestellung oder eine ihrer Wochen, ist der Vorrat überholt, auch wenn er erst währenddessen geladen wurde. Das Ende
// zeigt sich in den Antworten, mit denen die Ansichten ohnehin nachfragen. Liefert, ob sich seit der letzten Antwort etwas getan hat.
const mensaStaende = new Map();  // Pfad ohne Angaben → zuletzt gemeldeter Stand
function mensaBewegt(pfad, daten) {
  const [ort, angaben = ""] = pfad.split("?");
  const abruf = (a) => [a?.zustand, a?.nr, a?.beendet, a?.fortschritt];
  const auftraege = (b) => [b?.laufend, b?.fertig].map((liste) => (liste || []).map((e) => [e.id, e.abgeschlossen]));
  let stand;
  if (ort === "/api/essen/status") stand = [abruf(daten.abruf), auftraege(daten.bestellungen)];
  else if (ort === "/api/essen/bestellungen") stand = auftraege(daten);
  else if (ort === "/api/quellen/mensamax/abruf") stand = abruf(daten);
  else if (ort === "/api/essen/auftrag" && daten.status) stand = [angaben, daten.status];
  else return false;
  const vorher = mensaStaende.get(ort), jetzt = JSON.stringify(stand);
  mensaStaende.set(ort, jetzt);
  // Den Status liest auch das Vorladen: Seine erste Antwort ist nur der Ausgangspunkt. Die übrigen fragt nur ab, wer auf ein Ende wartet.
  return vorher === undefined ? ort !== "/api/essen/status" : vorher !== jetzt;
}
// Liefert { zeit, roh, daten } (jedes Mal eine eigene Kopie) oder null.
function vorratHolen(pfad) {
  const e = vorrat.get(pfad);
  if (!e || e.sitzung !== zustand.sitzung || Date.now() - e.zeit > VORRAT_GILT_MS || nachbarUnsicher() || navigator.onLine === false) return null;
  return { zeit: e.zeit, roh: e.roh, daten: JSON.parse(e.roh) };
}
// Gleicher Inhalt, abgesehen von der Uhrzeit der Antwort: Dann bleibt die Ansicht stehen.
const ohneUhrzeit = (roh) => roh.replace(/"jetzt": ?"[^"]*"/, "");
const gleicheAntwort = (vorher, pfad) => Boolean(vorher && vorrat.has(pfad) && ohneUhrzeit(vorher.roh) === ohneUhrzeit(vorrat.get(pfad).roh));

function vorratPlanen() {
  clearTimeout(vorratTimer);
  vorratTimer = setTimeout(vorratLaden, VORRAT_WARTEN_MS);
}
async function vorratLaden() {
  if (!zustand.rolle || nachbarUnsicher() || navigator.onLine === false || schreibend.size) return;
  const sitzung = zustand.sitzung;
  const holen = async (pfad) => {
    const e = vorrat.get(pfad);
    if (e && e.sitzung === sitzung && Date.now() - e.zeit < VORRAT_FRISCH_MS) return;
    await api(pfad, { nebenbei: true });  // legt die Antwort selbst ab (apiAbruf)
  };
  try {
    await kinderzeichenLaden();
    if (sitzung !== zustand.sitzung) return;
    const uebersicht = zustand.uebersichtModus === "woche" ? "woche" : "tag";
    const datum = zustand.wahlDatum && erlaubtesDatum(zustand.wahlDatum) ? zustand.wahlDatum : null;
    await Promise.all([holen(datenPfad({ ansicht: uebersicht, datum })), holen("/api/planung"), essenVorladen(holen)]);
  } catch { /* Den Grund nennt die Ansicht, wenn man sie öffnet. */ }
}
async function essenVorladen(holen) {
  if (!essenNeuAktiv()) return;
  const [modul] = await Promise.all([essenNeuLaden(), holen("/api/essen/status")]);
  const status = vorratHolen("/api/essen/status")?.daten;
  if (status) modul.ersterStand(status);
  if (status) await holen(modul.uebersichtZiel(zustand.wahlDatum && erlaubtesDatum(zustand.wahlDatum) ? zustand.wahlDatum : null, status));
}
// Erscheint erst nach kurzer Zeit (app.css), damit ein schneller Abruf nicht aufblitzt.
const ladeText = () => el("p", { class: "state laedt", role: "status" }, "Lädt …");

const nachbarDaten = new Map();  // vorgeladene Nachbartage und -wochen für das Wischen: Pfad → { sitzung, zeit, daten, antwort } (nachbarLaden)
function standLoeschen() {
  nachbarDaten.clear();
  vorratLeeren();
  mensaStaende.clear();
  try { localStorage.removeItem(STAND_SCHLUESSEL); } catch { /* Browserspeicher kann deaktiviert sein. */ }
}

function standSchluessel(r) { return `${r.ansicht}|${r.datum || ""}`; }

function standSpeichern(r, daten, abgerufen = Date.now()) {
  if (!DATENANSICHTEN.has(r.ansicht) || !zustand.rolle || !offlineErlaubt()) return;
  if (!Number.isFinite(abgerufen) || Date.now() - abgerufen > STAND_MAX_ALTER_MS) return;  // nie einen alten Stand neu datieren
  try {
    const alt = standLesen();
    const eintraege = alt && alt.sitzung.rolle === zustand.rolle && (alt.sitzung.person?.id ?? null) === (zustand.person?.id ?? null)
      ? alt.eintraege : {};
    eintraege[standSchluessel(r)] = { route: { ansicht: r.ansicht, datum: r.datum || null }, daten, abgerufen };
    const juengste = Object.entries(eintraege).sort((a, b) => b[1].abgerufen - a[1].abgerufen).slice(0, STAND_MAX_EINTRAEGE);
    localStorage.setItem(STAND_SCHLUESSEL, JSON.stringify({
      v: 1,
      sitzung: { rolle: zustand.rolle, lesebetrieb: zustand.lesebetrieb, buchen: zustand.buchen, person: zustand.person },
      eintraege: Object.fromEntries(juengste),
    }));
  } catch { /* Speicher voll oder gesperrt: Ohne gespeicherten Stand bleibt „Stand unbekannt“. */ }
}

function heuteBerlin() {
  return new Intl.DateTimeFormat("sv-SE", { timeZone: "Europe/Berlin", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
}

// Ein gespeicherter Stand kann von einem früheren Tag stammen: „Heute“ und „Morgen“ richten sich nach dem heutigen Datum
// (Europe/Berlin), nicht nach dem Tag des Abrufs. Ältere Pläne behalten ihr tatsächliches Datum und gelten nicht mehr als heute.
function standAufHeuteBeziehen(daten) {
  const heute = heuteBerlin();
  const morgen = plusTage(heute, 1);
  const tage = [daten.tag, daten.morgen, ...(Array.isArray(daten.tage) ? daten.tage : [])];
  for (const tag of tages(tage)) {
    tag.ist_heute = tag.datum === heute;
    tag.ist_morgen = tag.datum === morgen;
  }
  daten.heute = heute;
  return daten;
}
function* tages(liste) { for (const t of liste) if (t && typeof t === "object" && typeof t.datum === "string") yield t; }

// Gespeicherter Stand der Ansicht r; setzt ihn als letzten Stand, wenn er lesbar und nicht zu alt ist.
function standLaden(r) {
  const roh = standLesen();
  let eintrag = roh?.eintraege[standSchluessel(r)];
  // Eine Wochenantwort gilt für jeden Tag ihrer Woche: ein gespeicherter Stand dieser Woche passt auch zu einem anderen Datum darin.
  if (!eintrag && roh && r.datum && r.ansicht === "woche") {
    eintrag = Object.values(roh.eintraege).find((e) => e?.route?.ansicht === r.ansicht && e.daten && e.daten.start <= r.datum && r.datum <= e.daten.ende);
  }
  if (!eintrag || !zustand.rolle || roh.sitzung.rolle !== zustand.rolle) return false;
  if ((roh.sitzung.person?.id ?? null) !== (zustand.person?.id ?? null)) return false;
  if (typeof eintrag.abgerufen !== "number" || Date.now() - eintrag.abgerufen > STAND_MAX_ALTER_MS) return false;
  if (!ansichtLesbar(eintrag.daten, r.ansicht === "woche")) return false;
  zustand.letzteDaten = { route: r, daten: standAufHeuteBeziehen(eintrag.daten) };
  zustand.letzterAbruf = new Date(eintrag.abgerufen);
  return true;
}

// Zugang aus dem letzten Stand, wenn der Server beim Start nicht erreichbar ist (die Sitzung selbst lässt sich dann nicht prüfen).
function standSitzung() {
  if (!offlineErlaubt()) return null;
  const roh = standLesen();
  const sitzung = roh?.sitzung;
  const neuester = roh ? Math.max(0, ...Object.values(roh.eintraege).map((e) => Number(e?.abgerufen) || 0)) : 0;
  if (!sitzung || typeof sitzung.rolle !== "string" || Date.now() - neuester > STAND_MAX_ALTER_MS) return null;
  return sitzung;
}

function standZeitText(zeitpunkt) {
  const uhr = zeitpunkt.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });
  if (zeitpunkt.toDateString() === new Date().toDateString()) return uhr;
  return `${zeitpunkt.toLocaleDateString("de-DE", { weekday: "short", day: "2-digit", month: "2-digit" })}, ${uhr}`;
}
const ERSTES_DATUM = "2020-01-01";
const LETZTES_DATUM = "2035-12-31";
const DATENANSICHTEN = new Set(["heute", "tag", "woche"]);

const zustand = {
  rolle: null, person: null, wahlDatum: null, uebersichtModus: "tag", neuLadenBeiVerbindung: false, ansichtStoerung: 0, lesebetrieb: false, buchen: false, sitzung: 0, letzteDaten: null, letzterAbruf: null, ansicht: null, abmeldungLaeuft: false, abmeldungNachholen: false,
  // Anfrage-Kennung -> {paare: [{kind, datum}], geklaertUm}: gesendete Essensaufträge. Ihre Tage gelten als
  // "Stand unbekannt", bis (1) der Auftrag geklärt ist – lesbare Rückmeldung oder Server meldet ihn per Kennung als
  // fertig bzw. nie angekommen – und (2) danach ein Abruf mit genau diesen Tagen erfolgreich war.
  offeneAuftraege: new Map(),
  essenAuftragLaeuft: false,  // ein Essensauftrag wird gesendet (Essensansicht oder Tagesdialog; gilt über Ansichten hinweg)
  zeitraumKalender: null, monat: null, monatOffen: false, standUngeprueft: false, offlineGrund: null,  stoerNummer: 0, abrufeBeendet: 0, ausnahmeRueckmeldung: null,
};
const inhalt = document.getElementById("inhalt");
const banner = document.getElementById("banner");
const handyNav = document.getElementById("handy-nav");
const dashboardKnopf = document.getElementById("dashboard-knopf");
dashboardKnopf.addEventListener("click", () => dashboardSetzen(!dashboardAktiv()));
// Wird das Element gerade dargestellt (nicht „display: none“)? checkVisibility() fehlt in Safari vor 17.4.
const hatFlaeche = (element) => Boolean(element?.getClientRects().length);
const handyBreite = matchMedia("(max-width: 759px)");
// Im Alltag (Ausnahmen, Planen, Essen, Termine, Abrufen) darf jeder Zugang alles, auch das Küchentablet (Entscheidung vom
// 07.12.2026). Nur Profil (Familie, Quellen, Einstellungen, Codes) bleibt den Eltern vorbehalten. Der Server prüft beides.
const alltagErlaubt = () => Boolean(zustand.rolle);
// Dashboard: große Übersicht für einen Bildschirm in der Küche. Gilt je Gerät; ohne Wahl ist sie beim Küchentablet an.
const DASHBOARD_SCHLUESSEL = "homebase-dashboard";
// Die Wahl gilt sofort (Arbeitsspeicher); der Browserspeicher hält sie nur über das Neuladen hinaus.
let dashboardWahl = null;  // "ein" | "aus" | null (keine Wahl: Standard der Rolle)
try { dashboardWahl = localStorage.getItem(DASHBOARD_SCHLUESSEL); } catch { /* privat: Standard */ }
function dashboardAktiv() {
  return dashboardWahl === "ein" ? true : dashboardWahl === "aus" ? false : zustand.rolle === "familie";
}
// Persönliche Ansicht (Mein Tag, Handy-Navigation, Monatskalender): nur mit persönlichem Zugang und ohne Dashboard.
const persoenlicheAnsicht = () => Boolean(zustand.person) && !dashboardAktiv();
const persoenlichesHandy = () => Boolean(persoenlicheAnsicht() && handyBreite.matches);

// ---------- Hilfen ----------
function el(tag, attrs = {}, ...kinder) {
  const knoten = document.createElement(tag);
  for (const [name, wert] of Object.entries(attrs)) {
    if (wert === null || wert === undefined || wert === false) continue;
    if (name === "class") knoten.className = wert;
    else if (name.startsWith("on")) knoten.addEventListener(name.slice(2), wert);
    else knoten.setAttribute(name, wert === true ? "" : wert);
  }
  for (const kind of kinder.flat()) {
    if (kind === null || kind === undefined || kind === false) continue;
    knoten.append(kind instanceof Node ? kind : document.createTextNode(String(kind)));
  }
  return knoten;
}

// Eigene, schlichte Linien-Icons (24 × 24), ohne fremde Dateien.
const ICONS = {
  stand: ["M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18", "M12 7v5l3 2"],
  warnung: ["M12 3 2 20h20Z", "M12 10v4", "M12 17v.5"],
  profil: ["M12 4a4 4 0 1 0 0 8a4 4 0 1 0 0-8", "M4 21c0-4 3.6-6 8-6s8 2 8 6"],
  abholen: ["M19 12H5", "M11 6l-6 6 6 6"],
  bringen: ["M5 12h14", "M13 6l6 6-6 6"],
  termin: ["M4 6h16v14H4Z", "M4 10h16", "M8 3v4", "M16 3v4"],
  ausnahmen: ["M4 8h15", "M15 4l4 4-4 4", "M20 16H5", "M9 12l-4 4 4 4"],
  zuhause: ["M3 11 12 4l9 7", "M5 10v10h14V10", "M10 20v-5h4v5"],
  essen: ["M7 3v18", "M4 3v5a3 3 0 0 0 6 0V3", "M17 21V3c-2 1.5-3 4-3 7s1 4 3 4"],
  schliessen: ["M6 6l12 12", "M18 6 6 18"],
  links: ["M15 6l-6 6 6 6"],
  rechts: ["M9 6l6 6-6 6"],
  unten: ["M6 9l6 6 6-6"],
  info: ["M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18", "M12 11v5", "M12 8v.1"],
  ok: ["M5 12l5 5 9-10"],
  aktualisieren: ["M20 11a8 8 0 1 0-2.3 5.7", "M20 5v6h-6"],
  filter: ["M4 8h9", "M17 8h3", "M15 6a2 2 0 1 0 0 4a2 2 0 1 0 0-4", "M4 16h3", "M11 16h9", "M9 14a2 2 0 1 0 0 4a2 2 0 1 0 0-4"],
  loeschen: ["M4 7h16", "M9 7V4h6v3", "M6 7l1 13h10l1-13", "M10 11v5", "M14 11v5"],
  entfaellt: ["M4 6h16v14H4Z", "M4 10h16", "M8 3v4", "M16 3v4", "M9 13l6 5", "M15 13l-6 5"],
};
function icon(name) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  svg.setAttribute("class", "icon");
  for (const d of ICONS[name]) {
    const pfad = document.createElementNS(ns, "path");
    pfad.setAttribute("d", d);
    svg.append(pfad);
  }
  return svg;
}

// Erklärungen stehen hinter einem „i“ neben der Überschrift (Wunsch des Nutzers vom 08.12.2026). Sichtbar bleiben Zustände, Fehler,
// Gründe für gesperrte Aktionen und alles, was vor einer folgenreichen Aktion gelesen werden muss (DESIGN.md, „Hinweise hinter i“).
let infoZaehler = 0;
function infoKnopf(text, name = "Hinweis anzeigen") {
  const id = `info-${++infoZaehler}`;
  const absatz = el("div", { class: "info-text small", id, hidden: true }, text);
  const knopf = el("button", { type: "button", class: "info-knopf", title: name, "aria-label": name, "aria-expanded": "false", "aria-controls": id },
    icon("info"));
  knopf.addEventListener("click", () => {
    absatz.hidden = !absatz.hidden;
    knopf.setAttribute("aria-expanded", String(!absatz.hidden));
  });
  return { knopf, absatz };
}
// Überschrift (oder anderes Element) mit „i“ daneben; der Text steht darunter, solange er aufgeklappt ist.
function mitInfo(kopf, text, name) {
  const { knopf, absatz } = infoKnopf(text, name);
  return [el("div", { class: "titel-zeile" }, kopf, knopf), absatz];
}

function uhrzeitAus(iso) {
  if (!iso) return "–";
  return iso.slice(11, 16);
}
function datumLang(iso) {
  if (!iso) return "–";
  const [j, m, t] = iso.slice(0, 10).split("-");
  return `${t}.${m}.${j}`;
}
function datumKurz(iso) {
  if (!iso) return "–";
  const [, m, t] = iso.slice(0, 10).split("-");
  return `${Number(t)}.${Number(m)}.`;
}
// „Do 3.12.“ und „Fr 4.12. bis Mo 7.12.“; ein Zeitraum von einem Tag steht als dieser eine Tag da.
const tagText = (iso) => `${wochentagKurz(iso)} ${datumKurz(iso)}`;
const zeitraumText = (von, bis) => (von === bis ? tagText(von) : `${tagText(von)} bis ${tagText(bis)}`);
function standText(iso) {
  return iso ? `${datumKurz(iso)} ${uhrzeitAus(iso)}` : "kein Stand";
}
function euro(cent) {
  return (cent / 100).toLocaleString("de-DE", { style: "currency", currency: "EUR" });
}
function plusTage(iso, tage) {
  const [j, m, t] = iso.split("-").map(Number);
  const d = new Date(Date.UTC(j, m - 1, t + tage));
  return d.toISOString().slice(0, 10);
}
function wochentagKurz(iso) {
  const [j, m, t] = iso.split("-").map(Number);
  return ["So", "Mo", "Di", "Mi", "Do", "Fr", "Sa"][new Date(Date.UTC(j, m - 1, t)).getUTCDay()];
}
function namenListe(namen) {
  if (namen.length <= 1) return namen.join("");
  return `${namen.slice(0, -1).join(", ")} & ${namen[namen.length - 1]}`;
}

// ---------- Farbschema ----------
function schemaLesen() {
  try { return localStorage.getItem("homebase-schema") || "system"; } catch { return "system"; }
}
function schemaSetzen(wert) {
  document.documentElement.dataset.theme = wert;
  try { localStorage.setItem("homebase-schema", wert); } catch { /* privat: egal */ }
}
document.documentElement.dataset.theme = schemaLesen();

// ---------- API ----------
class NichtAngemeldet extends Error {}
class Verbindungsfehler extends Error {}

// Antworten, die zu einer inzwischen beendeten Anmeldung gehören, werden nie ausgewertet (auch kein 401 → Anmeldemaske
// in der neuen Anmeldung). An- und Abmeldung selbst sind davon ausgenommen.
const SITZUNGSUNABHAENGIG = new Set(["/api/anmelden", "/api/abmelden", "/api/sitzung"]);
async function api(pfad, optionen = {}) {
  return (await apiAntwort(pfad, optionen)).daten;
}
// Gesendete Änderungen ohne Antwort, je mit der Anmeldung, die sie gesendet hat. Solange eine aussteht, lädt die App sich nicht selbst neu.
const schreibend = new Set();
// Wie api(), aber mit dem HTTP-Status der erfolgreichen Antwort (202: angenommen, noch kein Ergebnis).
async function apiAntwort(pfad, optionen = {}) {
  const lauf = (optionen.method || "GET") === "GET" ? null : { sitzung: zustand.sitzung };
  if (lauf) schreibend.add(lauf);
  // Nach einer Änderung können vorgeladene Nachbartage überholt sein.
  try { return await apiAbruf(pfad, optionen); } finally {
    if (lauf) { nachbarDaten.clear(); vorratLeeren(); vorratPlanen(); profilStand.werte.clear(); }
    schreibend.delete(lauf);
  }
}
// nebenbei: Vorladen für andere Bereiche. Scheitert es, sagt das nichts über die offene Ansicht: Nur der Vorrat verfällt.
async function apiAbruf(pfad, { nebenbei = false, ...optionen }) {
  const stoeren = nebenbei ? vorratLeeren : ansichtStoeren;
  const sitzung = zustand.sitzung;
  const verwerfen = () => !SITZUNGSUNABHAENGIG.has(pfad) && sitzung !== zustand.sitzung;
  let antwort;
  const stoerungBeiStart = zustand.ansichtStoerung;
  const versionsAnfrage = ++versionsAnfragen;
  const vorratStand = vorratNummer, beginn = Date.now();
  const kopf = optionen.body ? { "Content-Type": "application/json" } : {};
  // Am Fernzugang antwortet Cloudflare bei abgelaufener Anmeldung mit 401 statt mit einer Umleitung, wenn diese Kopfzeile gesetzt
  // ist. Eine trotzdem gesendete Umleitung wird nicht verfolgt (sie sähe sonst wie „offline“ aus).
  if (FERNZUGANG) kopf["X-Requested-With"] = "XMLHttpRequest";
  try {
    antwort = await fetch(pfad, {
      credentials: "same-origin",
      ...(FERNZUGANG ? { redirect: "manual" } : {}),
      ...optionen,
      headers: { ...kopf, ...(optionen.headers || {}) },
    });
  } catch {
    if (verwerfen()) return new Promise(() => {});  // gehört zu einer beendeten Anmeldung
    stoeren();
    throw new Verbindungsfehler("Keine Verbindung zum homebase-Server.");
  }
  if (verwerfen()) return new Promise(() => {});
  if (FERNZUGANG && (antwort.type === "opaqueredirect" || antwort.status === 0)) {
    ablehnungMelden();  // Cloudflare leitet zur Anmeldung um: Anmeldung abgelehnt, nicht offline
    throw new NichtAngemeldet();
  }
  versionPruefen(antwort.headers.get("X-Homebase-Version"), versionsAnfrage);
  let daten = null;
  let roh = "";
  try { roh = await antwort.text(); daten = JSON.parse(roh); } catch { daten = null; }
  if (verwerfen()) return new Promise(() => {});
  // Fernzugang: auch eine 403 ohne Meldung von homebase (Sperrseite von Cloudflare) heißt „nicht angemeldet“.
  if ((antwort.status === 401 && pfad !== "/api/anmelden") || (FERNZUGANG && antwort.status === 403 && !(daten && daten.fehler))) {
    ablehnungMelden();  // auch wenn die Ansicht inzwischen gewechselt ist und die Anmeldeseite nicht mehr gezeigt wird
    throw new NichtAngemeldet();
  }
  if (antwort.status >= 500) stoeren();  // Tunnel weg oder Server gestört: wie offline, nicht wie eine einzelne Ablehnung
  else if (antwort.ok) ansichtFreigeben(stoerungBeiStart);
  if (!antwort.ok) {
    const fehler = new Error((daten && daten.fehler) || `Fehler ${antwort.status}`);
    fehler.status = antwort.status;
    fehler.lesbar = Boolean(daten && daten.fehler);
    fehler.daten = daten;  // z. B. HTML-Fehlerseite eines vorgeschalteten Servers: unlesbar
    throw fehler;
  }
  if (daten && (optionen.method || "GET") === "GET") {
    const gilt = vorratStand === vorratNummer;  // seit der Anfrage ist nichts verfallen
    if (mensaBewegt(pfad, daten)) { vorratLeeren(); vorratPlanen(); }
    if (gilt) vorratMerken(pfad, vorratNummer, beginn, roh);
  }
  return { status: antwort.status, daten };
}

// Ändert sich die Oberfläche auf dem Server, bleibt eine offene Seite sonst beim alten Stand.
let geladeneVersion = null;
let neueVersion = null;  // Version auf dem Server, sobald sie von der geladenen abweicht
// Version der tatsächlich geladenen Oberfläche: Sie kommt vom Service Worker, der weiß, welche Startseite (und damit welches Skript)
// dieses Fenster geladen hat. Ohne Service Worker oder ohne Angabe gilt die erste API-Version.
// Version der tatsächlich geladenen Oberfläche: Die Startseite trägt sie selbst (Meta-Angabe, vom Server beim Ausliefern gesetzt, auch
// im Zwischenspeicher unverändert). Fehlt sie, gilt die erste API-Version.
const eigeneVersion = () => document.querySelector('meta[name="homebase-version"]')?.getAttribute("content") || null;
// Eine Antwort auf eine früher begonnene Anfrage kann noch vom alten Stand des Servers stammen und später eintreffen als die mit der neuen
// Version. Sie nimmt die neue Version nicht zurück, sonst fiele das Neuladen bis zum nächsten Takt aus.
let versionsAnfragen = 0;
let versionAusAnfrage = 0;
function versionPruefen(version, anfrage) {
  if (!version || anfrage < versionAusAnfrage) return;
  versionAusAnfrage = anfrage;
  versionVergleichen(version, eigeneVersion());
}
function versionVergleichen(version, eigene) {
  if (eigene) geladeneVersion = eigene;
  else if (geladeneVersion === null) { geladeneVersion = version; return; }
  neueVersion = version === geladeneVersion ? null : version;
  if (version === geladeneVersion || document.getElementById("neue-version")) return;
  document.body.prepend(el("div", { id: "neue-version", class: "neue-version", role: "status" },
    el("span", {}, "Neue Version von homebase verfügbar."),
    el("button", { type: "button", class: "primary klein", onclick: () => location.reload() }, "Neu laden")));
}

// Nach einem Update lädt sich eine offene Seite selbst neu (Rückmeldung des Nutzers vom 24.12.2026: Das alte Programm blieb am Handy im
// Arbeitsspeicher, und der Hinweis oben war aus dem Bild gescrollt). Nur, wenn dabei nichts verloren geht: in Übersicht und Essen, ohne
// offenes Fenster, Vorschau, Auswahl, Eingabe oder laufenden Auftrag. Sonst bleibt der Hinweis mit „Neu laden“, und der nächste
// Abgleich versucht es wieder. Je Version höchstens einmal, damit eine Seite aus dem Zwischenspeicher nie in einer Schleife lädt.
const NEU_GELADEN = "homebase-neu-geladen";
function neuLadenErlaubt() {
  if (!neueVersion || document.hidden || !zustand.rolle || inhalt.inert) return false;
  // Die Essen-Ansicht setzt den Merker nach einer früheren Störung nicht zurück; dort genügt die Frage an den Server vor dem Neuladen.
  if (zustand.standUngeprueft && !essenNeuSichtbar()) return false;
  if (!DATENANSICHTEN.has(aktuelleRoute().ansicht) && !essenNeuSichtbar()) return false;
  if (zustand.essenAuftragLaeuft || [...zustand.offeneAuftraege.values()].some((a) => a.geklaertUm === null)) return false;
  // Jede gesendete Änderung, auch aus einer inzwischen verlassenen Ansicht; „Speichern“ unter Familie sendet mehrere nacheinander.
  if ([...schreibend].some((l) => l.sitzung === zustand.sitzung) || familieSperren().size) return false;
  if (essenVorhaben || (essenNeuModul && !essenNeuModul.neuLadenMoeglich())) return false;
  // Essensvorschauen stehen nur in Fenstern. Nach dem Schließen bleiben ihre (auch leeren) Hüllen im Dokument und zählen deshalb nicht.
  if (document.querySelector("dialog[open]")) return false;
  if (zustand.monat && document.querySelector(".handy-monat:not([hidden]):not(.fest)")) return false;  // gerade durchgeblättert; offen bleibt der Kalender auch danach
  // Nur Felder, in die man schreibt: Umschalter, Auswahllisten und Datumsfelder behalten nach der Wahl den Fokus, ohne dass etwas verloren ginge.
  if (document.activeElement?.matches("textarea, input:not([type=radio]):not([type=checkbox]):not([type=date])")) return false;
  if (familieEntwurfsliste().size || profilEntwurfsliste().size) return false;  // ungespeicherte Eingaben im Profil liegen nur in dieser Seite
  try { return sessionStorage.getItem(NEU_GELADEN) !== neueVersion; } catch { return false; }  // ohne Merker kein Schutz vor einer Schleife
}
// Vor dem Neuladen fragt die App den Server: Ohne Verbindung stünde danach die Fehlerseite des Browsers da. Die Essen-Ansicht merkt
// sich eine Störung nicht in `standUngeprueft`. Während der Frage kann sich alles geändert haben, deshalb wird danach neu geprüft.
async function neuLadenOhneVerlust() {
  if (!neuLadenErlaubt()) return;
  try { await api("/api/sitzung"); } catch { return; }
  if (!neuLadenErlaubt()) return;
  try { sessionStorage.setItem(NEU_GELADEN, neueVersion); } catch { return; }
  location.reload();
}

// ---------- Anmeldung ----------
function sitzungAusblenden() {
  zustand.sitzung++;
  zustand.rolle = null;
  zustand.person = null;
  zustand.ansicht = null;
  zustand.letzteDaten = null;
  zustand.letzterAbruf = null;
  standLoeschen();
  zustand.zeitraumKalender = null;
  zustand.offeneAuftraege.clear();
  zustand.essenAuftragLaeuft = false;
  abrufZuruecksetzen();
  mensaZuruecksetzen();
  tagDialogLaufend = null;
  essenVorhaben = null;
  ruecksprungStelle = null;
  essenNeuModul?.zuruecksetzen();
  mitteilungenModul?.leeren();
  try { sessionStorage.removeItem("homebase-essen-wahl"); } catch { /* ohne Browserspeicher ist nichts gemerkt */ }
  document.getElementById("appbar").hidden = true;
  document.body.classList.remove("persoenlicher-zugang", "geraetezugang");
  handyNav.hidden = true;
  standPlatzieren();
  bannerSetzen(null);
  standSetzen(null);
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  // Eltern-Dialoge enthalten vertrauliche Inhalte: ganz entfernen, nicht nur schließen.
  for (const id of ["tag-dialog", "termin-dialog", "ausnahme-loeschen", "ausnahmen-zeitraum", "wer-dialog"]) document.getElementById(id)?.remove();
  document.getElementById("essen-inhalt").replaceChildren();
  document.getElementById("essen-titel").textContent = "Essen";
}

// Schmuck über dem Namen, deshalb ohne Alternativtext
const anmeldeLogo = () => el("img", { class: "login-logo", src: "icon.svg", alt: "", width: "64", height: "64" });

function zeigeAnmeldung(meldung = "") {
  sitzungAusblenden();
  if (FERNZUGANG) return zeigeCloudflareAnmeldung();
  const feld = el("input", { id: "code", type: "password", autocomplete: "current-password", required: true });
  const fehler = el("p", { class: "form-meldung", role: "alert" }, meldung);
  const form = el("form", { class: "panel", novalidate: true },
    anmeldeLogo(),
    el("h1", {}, "homebase"),
    el("p", { class: "muted" }, "Am Handy mit dem persönlichen Code anmelden. Für das Küchentablet den Gerätecode verwenden."),
    el("label", { for: "code" }, "Zugangscode"),
    feld,
    fehler,
    el("button", { type: "submit", class: "primary" }, "Anmelden"),
  );
  form.addEventListener("submit", async (ereignis) => {
    ereignis.preventDefault();
    if (!feld.value) { fehler.textContent = "Bitte einen Zugangscode eingeben."; feld.focus(); return; }
    fehler.textContent = "";
    const knopf = form.querySelector("button");
    if (knopf.disabled) return;
    knopf.disabled = true;
    const sitzung = zustand.sitzung;
    try {
      const antwort = await api("/api/anmelden", { method: "POST", body: JSON.stringify({ code: feld.value }) });
      if (sitzung !== zustand.sitzung) return;
      feld.value = "";
      angemeldet(antwort);
    } catch (e) {
      if (sitzung !== zustand.sitzung) return;
      fehler.textContent = e instanceof Verbindungsfehler ? e.message : (e.message || "Anmeldung fehlgeschlagen.");
      feld.focus();
    } finally {
      knopf.disabled = false;
    }
  });
  inhalt.replaceChildren(el("div", { class: "login" }, form));
  feld.focus();
}

// Am Fernzugang gibt es keine Code-Anmeldung: Neu laden führt zur Anmeldeseite von Cloudflare.
function zeigeCloudflareAnmeldung() {
  inhalt.replaceChildren(el("div", { class: "login" }, el("section", { class: "panel" },
    anmeldeLogo(),
    el("h1", {}, "homebase"),
    el("p", { role: "alert" }, "Anmeldung abgelaufen oder beendet. Bitte neu anmelden."),
    el("p", { class: "muted" }, "Die Anmeldung läuft über Cloudflare (Google-Konto oder Code per E-Mail)."),
    el("button", { type: "button", class: "primary", onclick: () => location.assign("/") }, "Neu anmelden"))));
  inhalt.focus();
}

// lesebetrieb: echte Daten (lesender Pilot). Bestellen, Abbestellen und Umplanen sind dann ausgeblendet; der Server lehnt sie
// ohnehin ab. buchen: Der Server hat Bestellen und Abbestellen bei echtem MensaMax eingeschaltet (HOMEBASE_BUCHEN=ein);
// Umplanen von Terminen bleibt im Lesebetrieb gesperrt. person: angemeldeter Elternteil (persönlicher Zugang).
function angemeldet({ rolle, lesebetrieb, buchen, person }) {
  zustand.rolle = rolle;
  zustand.person = person || null;
  zustand.lesebetrieb = Boolean(lesebetrieb);
  zustand.buchen = Boolean(lesebetrieb && buchen);
  document.getElementById("appbar").hidden = false;
  mitteilungenLaden();
  ansichtsartSetzen();
  if (pushMoeglich()) pushLaden().then((push) => push.abgleichen()).catch(() => {});  // den Ausgang zeigt Profil → Nachrichten und Erinnerung
  if (!location.hash || location.hash === "#") location.hash = "#/heute";
  else route();
}

// ---------- Mitteilungen hinter der Glocke (mitteilungen.js) ----------
let mitteilungenModul = null;
async function mitteilungenLaden() {
  if (!mitteilungenModul) {
    let modul;
    try { modul = await import("/mitteilungen.js"); } catch { return; }  // ohne Verbindung: Die nächste Anmeldung oder das Neuladen holt es nach
    if (!mitteilungenModul) {
      modul.starten({ api, el, icon, heute: heuteBerlin, eltern: () => zustand.rolle === "eltern", wer: () => zustand.rolle && `${zustand.rolle}|${zustand.person?.id ?? ""}`,
        nichtAngemeldet: (fehler) => fehler instanceof NichtAngemeldet, anmelden: () => zeigeAnmeldung("Bitte erneut anmelden.") });
      mitteilungenModul = modul;
    }
  }
  mitteilungenModul.laden();
}
// Am Handy steht die Glocke rechts in der Kopfzeile des Bereichs, sonst in der App-Leiste. Jedes Neuzeichnen ersetzt die Kopfzeile, deshalb folgt sie sofort danach.
const glocke = document.getElementById("glocke");
function glockePlatzieren() {
  const ziel = persoenlichesHandy() && (inhalt.querySelector(":scope > .handy-kopf") || inhalt.querySelector("#essen-neu .seitenkopf")) || standPlatz;
  if (glocke.parentElement === ziel) return;
  const fokus = document.activeElement === glocke;
  if (ziel === standPlatz) ziel.querySelector(".profil-link").before(glocke); else ziel.append(glocke);
  if (fokus) glocke.focus({ preventScroll: true });
}
new MutationObserver(glockePlatzieren).observe(inhalt, { childList: true, subtree: true });
handyBreite.addEventListener("change", glockePlatzieren);

// ---------- Pushnachrichten (push.js) ----------
const pushMoeglich = () => zustand.rolle === "eltern" && zustand.lesebetrieb;
let pushModul = null;
async function pushLaden() {
  if (!pushModul) {
    const modul = await import("/push.js");
    modul.starten({ api, el, mitInfo, schalter, zeitText: standText, nichtAngemeldet: (fehler) => fehler instanceof NichtAngemeldet,
      anmelden: () => zeigeAnmeldung("Bitte erneut anmelden.") });
    pushModul = modul;
  }
  return pushModul;
}
// Eine Nachricht wurde angetippt, während homebase offen ist. Ein offenes Fenster (z. B. eine Bestellvorschau) bleibt stehen.
navigator.serviceWorker?.addEventListener("message", (ereignis) => {
  if (ereignis.data?.art !== "homebase-oeffnen" || document.querySelector("dialog[open]")) return;
  if (/^#\/[a-z0-9/-]*$/.test(ereignis.data.ziel)) location.hash = ereignis.data.ziel;
});

function ansichtsartSetzen() {
  const dashboard = dashboardAktiv();
  document.body.classList.toggle("persoenlicher-zugang", persoenlicheAnsicht());
  document.body.classList.toggle("geraetezugang", zustand.rolle === "familie");  // Küchentablet: Fenster bleiben auch schmal in der Mitte
  handyNav.hidden = !persoenlicheAnsicht();
  glockePlatzieren();
  dashboardKnopf.setAttribute("aria-pressed", String(dashboard));
  dashboardKnopf.title = dashboard ? "Dashboard ausschalten (normale Ansicht)" : "Dashboard einschalten (große Übersicht für die Küche)";
}
function dashboardSetzen(ein) {
  dashboardWahl = ein ? "ein" : "aus";
  try { localStorage.setItem(DASHBOARD_SCHLUESSEL, dashboardWahl); } catch { /* gesperrt oder voll: gilt bis zum Neuladen */ }
  ansichtsartSetzen();
  // Ein begonnener Entwurf oder eine angezeigte Vorschau bleibt erhalten; die Ansicht folgt beim nächsten Wechsel.
  if (inhalt.querySelector(".vorschau-box:not(:empty), .vorschau-laedt, form[data-entwurf]")) return;
  route();
}

// Liefert, ob der Browserspeicher die Änderung angenommen hat (z. B. nicht bei voller Speicherquote).
function abmeldungMerken(ausstehend) {
  try {
    if (ausstehend) localStorage.setItem(ABMELDUNG_SCHLUESSEL, "1");
    else localStorage.removeItem(ABMELDUNG_SCHLUESSEL);
    return true;
  } catch { return false; /* Die Ansicht bleibt auch ohne Browserspeicher gesperrt. */ }
}

// laeuft: Anfrage unterwegs. fernzugang: Der vorgeschaltete Fernzugang (Cloudflare Access) hat die Anfrage abgelehnt, weil seine
// Anmeldung abgelaufen ist. homebase hat die Abmeldung dann nie gesehen; sie bleibt offen, bis der Server sie bestätigt.
function zeigeAbmeldung(laeuft, fernzugang = false) {
  const meldung = laeuft
    ? "Abmeldung läuft …"
    : fernzugang
      ? "Die Abmeldung ist noch offen. Der Fernzugang verlangt zuerst eine neue Anmeldung."
      : "Die Abmeldung ist noch offen. Prüfe die Verbindung und versuche es erneut.";
  const hinweis = fernzugang
    ? "Öffne homebase einmal im Browser (z. B. Chrome) und melde dich dort bei Cloudflare an. Kommst du danach hierher zurück, wird die Abmeldung abgeschlossen."
    : "Sobald der Server wieder erreichbar ist, wird die Abmeldung beim Zurückkehren in die App abgeschlossen.";
  inhalt.replaceChildren(el("section", { class: laeuft ? "state" : "state fehler" },
    el("h1", {}, "Abmelden"),
    el("p", { role: laeuft ? "status" : "alert" }, meldung),
    laeuft ? null : el("p", { class: "muted" }, hinweis),
    laeuft ? null : el("button", { type: "button", class: "primary", onclick: abmelden }, "Erneut versuchen")));
  inhalt.focus();
}

function abmeldungAusstehend() {
  try { return Boolean(localStorage.getItem(ABMELDUNG_SCHLUESSEL)); } catch { return false; }
}

// Lehnt der Fernzugang ab (Umleitung zur Anmeldeseite, 401 von Cloudflare oder eine Sperrseite ohne Meldung von homebase), ist das keine
// Verbindungsstörung. homebase selbst antwortet auf /api/abmelden nie mit 401.
function fernzugangAbgelehnt(fehler) {
  if (fehler instanceof NichtAngemeldet) return true;
  return Boolean(fehler && !fehler.lesbar && (fehler.status === 0 || fehler.status === 401 || fehler.status === 403));
}

// Browserweit läuft für eine offene Abmeldung höchstens ein Versuch gleichzeitig (Web Locks). Sonst könnte die verspätete Antwort
// eines anderen Tabs mit ihrem Lösch-Cookie eine inzwischen neu begonnene Sitzung beenden. Ohne Web Locks (kein sicherer Kontext)
// läuft der Versuch ungesperrt.
function abmeldungSperren(arbeit) {
  if (navigator.locks && typeof navigator.locks.request === "function") return navigator.locks.request("homebase-abmeldung", arbeit);
  return arbeit();
}

// Hat ein anderer Tab die offene Abmeldung abgeschlossen, während dieser auf die Sperre gewartet hat? Nur aussagekräftig, wenn dieser
// Versuch seine Marke tatsächlich schreiben konnte; sonst fehlt sie nur deshalb (Codex-Review PR #24).
function abmeldungAnderswoErledigt(markiert) {
  if (!markiert) return false;
  try { return localStorage.getItem(ABMELDUNG_SCHLUESSEL) === null; } catch { return false; }
}

async function abmelden() {
  if (zustand.abmeldungLaeuft) return;
  zustand.abmeldungLaeuft = true;
  zustand.abmeldungNachholen = false;  // dieser Versuch deckt frühere Anstöße ab
  const markiert = abmeldungMerken(true);
  sitzungAusblenden();
  zeigeAbmeldung(true);
  let weiter = null;
  let gescheitert = false;
  try {
    await abmeldungSperren(async () => {
      if (abmeldungAnderswoErledigt(markiert)) return;
      // Keine Umleitung verfolgen: Leitet der Fernzugang zur Anmeldeseite um, scheitert die Anfrage sonst wie ohne Netz. Mit
      // X-Requested-With antwortet Cloudflare Access bei abgelaufener Anmeldung mit 401 statt mit einer Umleitung.
      const antwort = await api("/api/abmelden", {
        method: "POST", redirect: "manual", headers: { "X-Requested-With": "XMLHttpRequest" }, signal: AbortSignal.timeout(10000),
      });
      if (antwort?.ok !== true) throw new Error("Abmeldung nicht bestätigt.");
      weiter = antwort.weiter || null;
    });
  } catch (fehler) {
    // Am Fernzugang hält homebase selbst keine Sitzung, abgemeldet wird bei Cloudflare: Auch bei „nicht angemeldet“ oder wenn homebase
    // gerade nicht antwortet (z. B. 502, Codex-Review PR #15) wird Cloudflares Abmeldepfad aufgerufen. Nur ohne Verbindung bleibt es offen.
    // Ohne Fernzugang-Modus (Code-Anmeldung) sagt die Karte, ob ein vorgeschalteter Fernzugang die Anfrage abgelehnt hat.
    if (!(FERNZUGANG && !(fehler instanceof Verbindungsfehler))) {
      zeigeAbmeldung(false, !FERNZUGANG && fernzugangAbgelehnt(fehler));
      gescheitert = true;
    }
  } finally {
    zustand.abmeldungLaeuft = false;
  }
  if (gescheitert) {
    // Kam während des Versuchs die Verbindung zurück oder die App in den Vordergrund, einmal nachholen.
    if (zustand.abmeldungNachholen) {
      zustand.abmeldungNachholen = false;
      return abmelden();
    }
    return;
  }
  abmeldungMerken(false);
  // Keine Nachrichten mehr an ein abgemeldetes Gerät. Höchstens kurz warten: Die Abmeldung selbst ist schon bestätigt.
  await Promise.race([pushLaden().then((push) => push.geraetAbmelden()).catch(() => {}), new Promise((fertig) => { setTimeout(fertig, 3000); })]);
  if (FERNZUGANG) {
    offlineErlauben(false);  // ein anderes Gerät oder eine andere Person beginnt wieder mit „aus“
    location.assign(weiter && weiter.startsWith("/cdn-cgi/access/logout") ? weiter : "/cdn-cgi/access/logout");
    return;
  }
  location.hash = "";
  zeigeAnmeldung();
}

// Eine offene Abmeldung wird von selbst erneut versucht, wenn die App wieder in den Vordergrund kommt oder das Netz zurück ist
// (z. B. nach der Anmeldung beim Fernzugang in einem Browser-Tab). Sonst bliebe die Ansicht gesperrt, bis jemand den Knopf findet.
function abmeldungFortsetzen() {
  if (document.visibilityState !== "visible" || !abmeldungAusstehend()) return;
  if (zustand.abmeldungLaeuft) zustand.abmeldungNachholen = true;  // nach einem Fehlschlag des laufenden Versuchs nachholen
  else abmelden();
}
document.addEventListener("visibilitychange", abmeldungFortsetzen);
window.addEventListener("online", abmeldungFortsetzen);

window.addEventListener("storage", (ereignis) => {
  if (ereignis.key !== ABMELDUNG_SCHLUESSEL || zustand.abmeldungLaeuft) return;
  if (ereignis.newValue) {
    sitzungAusblenden();
    zeigeAbmeldung(false);
  } else if (!zustand.rolle) {
    zeigeAnmeldung();
  }
});

// ---------- Routing ----------
function aktuelleRoute() {
  const [pfad, abfrage] = location.hash.replace(/^#\/?/, "").split("?");
  let teile = pfad.split("/");
  const vorgabe = Object.fromEntries(new URLSearchParams(abfrage || ""));
  // Organisieren: Essen, Ausnahmen, Wochenrhythmus. Alte Adressen (#/essen, #/planen) gelten weiter.
  if (teile[0] === "organisieren") {
    const bereich = teile[1] || "essen";
    if (bereich === "ausnahmen") {
      // Optional mit gemeinsamem Datum: #/organisieren/ausnahmen/<datum>. Das frühere „/neu“ (eigene Formularseite am Handy)
      // gibt es nicht mehr; ältere Adressen zeigen dieselbe Seite.
      const ausnahmenDatum = /^\d{4}-\d{2}-\d{2}$/.test(teile[2] || "") ? teile[2] : null;
      return { ansicht: "planen", bereich, datum: ausnahmenDatum, vorgabe };
    }
    // Der Wochenrhythmus wohnt seit der Angleichung im Profil; die alte Adresse gilt weiter.
    if (bereich === "rhythmus") return { ansicht: "planen", bereich, datum: null, vorgabe: {}, alteAdresse: true };
    teile = ["essen", ...teile.slice(2)];
  }
  const datum = /^\d{4}-\d{2}-\d{2}$/.test(teile[1] || "") ? teile[1] : null;
  if (teile[0] === "woche") return { ansicht: "woche", datum };
  // Frühere Adresse der Zeitraumseite (…/zeitraum/<Datum>): öffnet dieselbe Woche.
  if (teile[0] === "essen") return { ansicht: "essen", datum: teile[1] === "zeitraum" && /^\d{4}-\d{2}-\d{2}$/.test(teile[2] || "") ? teile[2] : datum, vorgabe };
  if (teile[0] === "profil" && teile[1] === "einstellungen" && teile[2] === "wochenrhythmus") {
    return { ansicht: "planen", bereich: "rhythmus", datum: null, vorgabe: {} };
  }
  if (teile[0] === "profil") {
    // Profil: Liste aller Themen, je Thema eine Seite (PROFIL_SEITEN); Familie mit Eintrag #/profil/familie/<kind|person|kalender>/<id>.
    // Frühere Adressen wie #/profil/einstellungen zeigen die Liste.
    const bereich = Object.hasOwn(PROFIL_SEITEN, teile[1] || "") ? teile[1] : "liste";
    const eintrag = bereich === "familie" && ["kind", "person", "kalender"].includes(teile[2]) && teile[3]
      ? { typ: teile[2], id: decodeURIComponent(teile[3]) } : null;
    return { ansicht: "profil", bereich, eintrag, datum: null };
  }
  if (teile[0] === "planen") return { ansicht: "planen", bereich: "ausnahmen", datum: null, vorgabe };
  if (teile[0] === "tag" && datum) return { ansicht: "tag", datum };
  return { ansicht: "heute", datum: null };
}

// Gemeinsames Datum (Wunsch des Nutzers vom 08.12.2026): Übersicht (Tag/Woche), Essen und Ausnahmen teilen sich das zuletzt
// gewählte Datum, damit der Wechsel zwischen den Bereichen nicht zu „heute“ zurückspringt. Ohne Wahl (null) gilt heute.
function wahlDatumMerken(r) {
  if (r.ansicht === "heute") { zustand.wahlDatum = null; zustand.uebersichtModus = "tag"; return; }
  if (r.ansicht === "tag" || r.ansicht === "woche") {
    zustand.wahlDatum = r.datum || null;
    zustand.uebersichtModus = r.ansicht;
  } else if (r.ansicht === "essen") zustand.wahlDatum = r.datum || null;
  else if (r.ansicht === "planen" && r.bereich === "ausnahmen") {
    // Datum aus der Adresse oder aus einer vorausgefüllten Ausnahme (…?art=krank&datum=…)
    const vorgabeDatum = /^\d{4}-\d{2}-\d{2}$/.test(r.vorgabe?.datum || "") && erlaubtesDatum(r.vorgabe.datum) ? r.vorgabe.datum : null;
    if (r.datum || vorgabeDatum) zustand.wahlDatum = r.datum || vorgabeDatum;
  }
}
const wahlDatumTeil = () => zustand.wahlDatum && erlaubtesDatum(zustand.wahlDatum) ? `/${zustand.wahlDatum}` : "";
const uebersichtPfad = () => zustand.uebersichtModus === "woche" ? `#/woche${wahlDatumTeil()}`
  : wahlDatumTeil() ? `#/tag${wahlDatumTeil()}` : "#/heute";
const essenBereichPfad = () => `#/organisieren/essen${wahlDatumTeil()}`;
const ausnahmenBereichPfad = () => `#/organisieren/ausnahmen${wahlDatumTeil()}`;

// Am PC und Küchentablet gehören Essen und Ausnahmen zu „Organisieren“, in der Fußleiste am Handy hat jeder Bereich seinen eigenen Eintrag.
function navZieleSetzen() {
  const ziele = { uebersicht: uebersichtPfad(), organisieren: wahlDatumTeil() ? essenBereichPfad() : "#/organisieren", essen: essenBereichPfad(), ausnahmen: ausnahmenBereichPfad() };
  for (const [nav, pfad] of Object.entries(ziele)) for (const link of document.querySelectorAll(`[data-nav=${nav}]`)) link.setAttribute("href", pfad);
}

function navMarkieren(r) {
  wahlDatumMerken(r);
  navZieleSetzen();
  const einzeln = r.ansicht === "essen" ? "essen" : r.ansicht === "planen" && r.bereich !== "rhythmus" ? "ausnahmen" : null;
  const aktiv = r.ansicht === "planen" && r.bereich === "rhythmus" ? "profil"
    : { heute: "uebersicht", tag: "uebersicht", woche: "uebersicht", essen: "organisieren", planen: "organisieren" }[r.ansicht] || r.ansicht;
  for (const link of document.querySelectorAll("[data-nav]")) {
    if ([aktiv, einzeln].includes(link.dataset.nav)) link.setAttribute("aria-current", "page"); else link.removeAttribute("aria-current");
  }
  if (hatFlaeche(handyNav)) reiterGleiten(handyNav);
}

let routeAbrufNummer = 0;
// Nach jedem Zeichnen steht die gezeichnete Adresse in #inhalt (data-route). Zweck: Wer die Adresse wechselt (etwa ein
// Browsertest), erkennt, wann die neue Ansicht fertig ist, statt noch in die alte zu tippen. Markiert wird nur, wenn dieser
// Aufruf die Ansicht (oder ihren Fehlerzustand) tatsächlich gezeichnet hat, nicht bei einer verworfenen, älteren Antwort.
async function route(optionen = {}) {
  if (!optionen.hintergrund) ansichtFreigeben(zustand.ansichtStoerung);  // eine neu geladene Ansicht bringt ihren Stand selbst mit
  if (aktuelleRoute().alteAdresse) history.replaceState(null, "", RHYTHMUS_PFAD);  // alte Adresse (#/organisieren/rhythmus) auf die neue umstellen
  const ziel = location.hash;
  if (!optionen.hintergrund && inhalt.dataset.route !== ziel) delete inhalt.dataset.route;  // die bisherige Ansicht weicht, vielleicht schon vor der Antwort
  const merker = kalenderFokusMerken();
  const fertig = await routeZeichnen(optionen);
  // Übergang nach dem Wischen ist gezeigt (oder entfällt beim Fehlerzustand); ein verworfener, überholter Abruf verbraucht ihn nicht.
  if (fertig === true && wischEinflug?.ziel === ziel && location.hash === ziel) wischEinflug = null;
  if (fertig === true && location.hash === ziel) inhalt.dataset.route = ziel;
  if (fertig === true) ruecksprungZeigen(ziel);
  kalenderFokusZurueck(merker);
  if (zustand.rolle) vorratPlanen();
}
function ruecksprungZeigen(ziel) {  // „Zurück“ aus der Essen-Ansicht
  if (ruecksprungStelle?.ziel !== ziel || location.hash !== ziel) return;
  window.scrollTo(0, ruecksprungStelle.oben);
  ruecksprungStelle = null;
}

// Fokus auf einem Knopf des Monatskalenders (Tag oder Monatspfeil) überlebt jedes Neuzeichnen, egal ob Takt, Sichtbarkeit,
// Datenstand-Abruf oder Breitenwechsel auslöst (sonst verlieren Tastatur und Screenreader ihre Stelle).
function kalenderFokusMerken() {
  const fokus = document.activeElement;
  return fokus && inhalt.contains(fokus) ? kalenderFokusBeschreiben(fokus) : null;
}
// Blendet ein Breitenwechsel die feste Kalenderspalte aus, verliert ihr Knopf den Fokus schon vor dem Neuzeichnen: Dieser Merker
// hält den Knopf fest, dessen Fokus nur durch das Layout verschwand (jeder andere Fokus löscht ihn wieder).
let kalenderFokusVerloren = null;
document.addEventListener("focusout", (ereignis) => {
  const ziel = ereignis.target;
  kalenderFokusVerloren = !ereignis.relatedTarget && ziel instanceof Element && ziel.isConnected && !hatFlaeche(ziel)
    ? kalenderFokusBeschreiben(ziel) : null;
}, true);
document.addEventListener("focusin", () => { kalenderFokusVerloren = null; }, true);
function kalenderFokusBeschreiben(fokus) {
  if (!fokus.matches("button") || !fokus.closest(".kalender-spalte, .zeitraum-monat, .handy-monat")) return null;
  return { datum: fokus.dataset.datum || null, name: fokus.getAttribute("aria-label"), merker: fokus.dataset.merker || null,
    monat: fokus.closest(".handy-monat")?.dataset.monat || null,
    wurzel: fokus.closest(".kalender-spalte") ? ".kalender-spalte" : fokus.closest(".zeitraum-monat") ? ".zeitraum-monat" : ".handy-monat" };
}
function kalenderFokusZurueck(merker) {
  if (!merker) return;
  if (document.activeElement && document.activeElement !== document.body && inhalt.contains(document.activeElement)) return;
  // Die feste PC-Spalte gibt es auf dem Handy nicht: Dort übernimmt der aufgeklappte Handy-Kalender Fokus und Monat.
  const wurzel = inhalt.querySelector(merker.wurzel) ?? (merker.wurzel === ".kalender-spalte" ? inhalt.querySelector(".handy-monat:not([hidden])") : null);
  const ziel = merker.datum ? wurzel?.querySelector(`button[data-datum="${merker.datum}"]`)
    : merker.merker ? wurzel?.querySelector(`button[data-merker="${merker.merker}"]`)
    : [...(wurzel?.querySelectorAll("button[aria-label]") || [])].find((b) => b.getAttribute("aria-label") === merker.name);
  ziel?.focus({ preventScroll: true });
}

// Mindestaufbau einer Tages- bzw. Wochenantwort; alles andere (null, HTML, fremdes JSON) ist unlesbar.
function ansichtLesbar(daten, woche) {
  if (!daten || typeof daten !== "object") return false;
  return woche ? Array.isArray(daten.tage) : Boolean(daten.tag && typeof daten.tag === "object");
}

const datenPfad = (r) => `${r.ansicht === "woche" ? "/api/woche" : "/api/tag"}${r.datum ? `?datum=${r.datum}` : ""}`;
// Tages- und Wochenansichten beginnen nach einem Wechsel oben; dieselbe Woche oder derselbe Tag behält die Stelle.
const beginntOben = (r, vorher) => (r.ansicht !== "woche" || persoenlichesHandy()) && (vorher?.ansicht !== r.ansicht || vorher?.datum !== r.datum);

// Zeigt die Ansicht beim Wechsel sofort aus dem Vorrat; der Abruf danach bringt den aktuellen Stand. Nach dem Wischen steht schon der Nachbar da.
function ausVorratZeichnen(r) {
  if (inhalt.dataset.route || wischEinflug?.ziel === location.hash || !zeichenModul) return null;
  const da = vorratHolen(datenPfad(r));
  if (!da || !ansichtLesbar(da.daten, r.ansicht === "woche") || da.daten.rolle !== zustand.rolle || (da.daten.person ?? null) !== (zustand.person?.id ?? null)) return null;
  const oben = !zustand.letzteDaten || beginntOben(r, zustand.letzteDaten.route);  // nach Essen auch die Woche am PC
  zustand.letzteDaten = { route: r, daten: da.daten };
  zustand.letzterAbruf = new Date(da.zeit);
  bannerSetzen(null);
  zeichnen(r, da.daten);
  if (oben) window.scrollTo(0, 0);
  ruecksprungZeigen(location.hash);
  // Womit das Bild gezeichnet ist: offene Aufträge (stehen als „Stand unbekannt“ da, mitOffenenAuftraegen) und ob homebase bucht (Bestellknöpfe).
  return { ...da, auftragOffen: Boolean(zustand.offeneAuftraege.size), lesebetrieb: zustand.lesebetrieb, buchen: zustand.buchen };
}

async function routeZeichnen({ hintergrund = false } = {}) {
  if (!zustand.rolle) return;
  if (!hintergrund) kalenderEinzelGestartet = false;  // wer die Ansicht wechselt, sieht die Rückmeldung dieses Abrufs nicht mehr
  const r = aktuelleRoute();
  zustand.ansicht = r;
  navMarkieren(r);
  if (!["heute", "tag", "woche"].includes(r.ansicht)) standPlatzieren();
  if (!hintergrund) standAbrufGestartet = false;
  if (r.ansicht === "profil") {
    standSetzen(null);
    bannerSetzen(null);
    await zeichneProfil(r);
    return true;
  }
  if (r.ansicht === "planen") {
    standSetzen(null);
    bannerSetzen(null);
    await zeichnePlanen(r.vorgabe, r.bereich);
    return true;
  }
  if (r.ansicht === "essen" && zustand.lesebetrieb) return essenNeuZeichnen(r, hintergrund);
  if (r.ansicht === "essen") { essenBeispielZeichnen(); return true; }
  // Nur der zuletzt begonnene Abruf zählt: eine ältere, verspätete Antwort überschreibt keinen neueren Stand.
  const abruf = ++routeAbrufNummer;
  const istAktuell = () => zustand.ansicht === r && abruf === routeAbrufNummer
    && aktuelleRoute().ansicht === r.ansicht && aktuelleRoute().datum === r.datum;
  const vorab = hintergrund ? null : ausVorratZeichnen(r);
  if (!zustand.letzteDaten) { standPlatzieren(); inhalt.replaceChildren(ladeText()); }
  const wochenDaten = r.ansicht === "woche";
  const pfad = datenPfad(r);
  offeneAuftraegeKlaeren();  // offene Aufträge beim Server klären (anhand ihrer Kennung)
  const abrufBeginn = Date.now();
  const stoerung = zustand.stoerNummer;
  const zeichenBereit = kinderzeichenLaden();
  try {
    const daten = await api(pfad);
    await zeichenBereit;
    // Eine unlesbare Antwort (z. B. HTML-Seite mit 200) ersetzt nie den letzten brauchbaren Stand: Sie gilt als Serverfehler.
    if (!ansichtLesbar(daten, wochenDaten)) throw new Error("Antwort des Servers nicht lesbar");
    // Die Antwort gehört zum Zugang, den der Server gerade bestätigt. Wurde in einem anderen Tab ein anderer Zugang angemeldet
    // (das Cookie gilt für alle Tabs), steht hier noch der alte: Nichts davon wird gespeichert oder gezeigt, die Seite liest die
    // Sitzung neu ein.
    if (daten.rolle !== zustand.rolle || (daten.person ?? null) !== (zustand.person?.id ?? null)) {
      standLoeschen();
      location.reload();
      return;
    }
    offeneAuftraegeAbgleichen(daten, abrufBeginn);
    if (!istAktuell()) return;
    // Eine Antwort auf einen Abruf, der vor einer Störung (Offline, Serverfehler) begann, kann überholt sein: Sie gibt nichts frei
    // und zeigt nichts als gesichert an. Gab es noch keinen Stand (Erstabruf), steht „Keine Verbindung“ statt eines alten Stands.
    if (stoerung !== zustand.stoerNummer) {
      if (!zustand.letzteDaten) verbindungsfehlerZeigen(true);
      return;
    }
    // Der Server sagt bei jedem Abruf, ob er echt bucht. Nach einem Neustart mit geänderter Einstellung gilt dieser Stand, nicht der
    // von der Anmeldung (sonst stünde in der Vorschau „Simulation“, obwohl echt gebucht wird). Nur eine aktuelle, ungestörte Antwort
    // zählt; eine verspätete ältere setzt den Modus nie zurück.
    if (typeof daten.lesebetrieb === "boolean" && typeof daten.buchen === "boolean") {
      zustand.lesebetrieb = daten.lesebetrieb;
      zustand.buchen = daten.lesebetrieb && daten.buchen;
    }
    standGeprueft();  // ein erfolgreicher Abruf gibt gesperrte Bestätigungen wieder frei
    const neuerTag = !hintergrund && beginntOben(r, zustand.letzteDaten?.route);
    // Unverändert seit dem Vorrat: nicht noch einmal zeichnen, sonst ginge ein Tipp in diesem Moment ins Leere.
    const steht = vorab && zustand.letzteDaten?.daten === vorab.daten && !zustand.offlineAnzeige && !vorab.auftragOffen && !zustand.offeneAuftraege.size
      && zustand.lesebetrieb === vorab.lesebetrieb && zustand.buchen === vorab.buchen && gleicheAntwort(vorab, pfad);
    zustand.letzteDaten = { route: r, daten };
    zustand.letzterAbruf = new Date();
    standSpeichern(r, daten);
    bannerSetzen(null);
    if (!steht) zeichnen(r, daten);
    if (neuerTag) window.scrollTo(0, 0);
    tagDialogAuffrischen({ offeneBestaetigungBehalten: true, daten });
    return true;
  } catch (e) {
    await zeichenBereit;
    if (!istAktuell()) return;
    if (e instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
    let gleicheAnsicht = zustand.letzteDaten
      && zustand.letzteDaten.route.ansicht === r.ansicht && zustand.letzteDaten.route.datum === r.datum;
    // Ohne Verbindung (oder bei Serverfehler 5xx, z. B. Proxy ohne Dienst) dient der zuletzt gespeicherte Stand dieser Ansicht, auch
    // nach einem Neustart der App; er wird als alter Stand gekennzeichnet (zeigeLetztenStand).
    const stoerung5xx = e instanceof Verbindungsfehler || e.status >= 500;
    const ausSpeicher = !gleicheAnsicht && stoerung5xx && standLaden(r);
    if (ausSpeicher) gleicheAnsicht = true;
    // Auch beim ersten 5xx bleibt ein vorhandener Stand dieser Ansicht (im Arbeitsspeicher oder gespeichert) als ungeprüft stehen.
    if ((stoerung5xx || hintergrund || ausSpeicher) && gleicheAnsicht) {  // auch ein Serverfehler beim Nachladen lässt die Ansicht stehen
      zeigeLetztenStand({ serverfehler: !(e instanceof Verbindungsfehler) });
      tagDialogAuffrischen({ offeneBestaetigungBehalten: true, sofortVeraltet: true });
      return true;
    }
    // Auch ohne Stand zum Zurückfallen ist der Essensstand jetzt ungeprüft: Offene Essensvorschauen (auch im Tagesdialog) werden
    // gesperrt und der Dialog zeigt sofort „Stand unbekannt“, bis ein Abruf erfolgreich war.
    zustand.stoerNummer++;
    zustand.standUngeprueft = true;
    zustand.offlineGrund = e instanceof Verbindungsfehler ? "offline" : "server";
    verbindungsfehlerZeigen(e instanceof Verbindungsfehler, e.message);
    bestaetigungenSperren();
    tagDialogAuffrischen({ offeneBestaetigungBehalten: true, sofortVeraltet: true });
    return true;
  } finally {
    zustand.abrufeBeendet++;  // beobachtbarer Abschluss jeder Antwort (auch einer verworfenen), z. B. für Tests
  }
}

function verbindungsfehlerZeigen(verbindung, text = "") {
  zustand.letzteDaten = null;
  standPlatzieren();
  standSetzen({ status: "unbekannt", zeilen: ["Keine aktuellen Daten geladen."] });
  inhalt.replaceChildren(el("div", { class: "state fehler", role: "alert" },
    el("p", {}, verbindung ? "Keine Verbindung. Stand unbekannt." : `Laden fehlgeschlagen: ${text}`),
    el("button", { type: "button", class: "primary", onclick: () => route() }, "Erneut versuchen"),
  ));
}

// Regelmäßiges Nachladen: Das Profil wird nicht neu gezeichnet, damit Eingaben erhalten bleiben.
function aktualisieren() {
  if (document.hidden || !zustand.rolle) return undefined;
  if (inhalt.inert) return sitzungNachpruefen();  // gesperrte Planung: nur prüfen, ob homebase wieder erreichbar ist
  if (essenNeuSichtbar()) return route({ hintergrund: true });  // gleicht sich selbst ab, auch unter offenen Fenstern
  // Der Monatskalender am Handy bleibt oft dauerhaft offen und hält den Takt nicht an: Offen, Monat und Fokus bleiben beim Neuzeichnen erhalten.
  const fokus = document.activeElement;
  if (fokus && inhalt.contains(fokus) && fokus.matches("input, select, textarea")) return undefined;
  if (!DATENANSICHTEN.has(aktuelleRoute().ansicht)) return undefined;
  return route({ hintergrund: true });
}
// Für die Bestelloberfläche: den offenen Bereich nach einem neuen Bestellstand laden. Liefert, ob er ihn zeigt (oder keinen zeigt).
async function bereichAuffrischen() {
  if (!DATENANSICHTEN.has(aktuelleRoute().ansicht)) return true;
  const vorher = zustand.letzterAbruf;
  await aktualisieren();
  return zustand.letzterAbruf !== vorher && !zustand.offlineAnzeige;
}
// Beim Zurückkehren in die App und im Takt: erst abgleichen (dabei meldet der Server seine Version), dann bei Bedarf neu laden.
async function aktualisierenMitVersion() {
  const abgleich = aktualisieren();
  // Lässt der Abgleich das Neuzeichnen aus (Fokus in einem Feld), erfährt die App die neue Version sonst nie.
  if (abgleich) await abgleich;
  else if (!document.hidden && DATENANSICHTEN.has(aktuelleRoute().ansicht)) await sitzungNachpruefen();
  await neuLadenOhneVerlust();
  vorratPlanen();  // auch in Bereichen, die der Takt nicht neu zeichnet
}

function bannerSetzen(text) {
  banner.hidden = !text;
  banner.textContent = text || "";
}

// Gesperrt wird jede Bestätigung einer Bestellvorschau (Liste, Zeitraum, Tagesdialog), solange der Stand ungeprüft ist; auch eine
// Vorschau, die erst später eintrifft. Frei wird sie erst, wenn ein Abruf erfolgreich war. Nur Essensvorschauen: Vorschauen im Profil,
// bei Ausnahmen oder beim Umplanen haben keinen Bestellstand und bleiben bedienbar (der Server prüft dort selbst).
const ESSEN_VORSCHAUEN = ".einzel-bestaetigung, .essen-schnell[data-bestaetigung]";
const BESTAETIGUNGEN = ".einzel-bestaetigung .actions .primary, "
  + ".essen-schnell[data-bestaetigung] .fenster-fuss .primary";
function bestaetigungenSperren() {
  if (!zustand.standUngeprueft) return;
  // Jede Vorschau enthält Aussagen zum Bestellstand, auch eine ohne mögliche Aktion: alle kennzeichnen, nicht nur die mit Knopf.
  for (const box of document.querySelectorAll(ESSEN_VORSCHAUEN)) vorschauUngeprueft(box);
  for (const k of document.querySelectorAll(BESTAETIGUNGEN)) {
    if (k.disabled) continue;
    k.disabled = true;
    k.dataset.offlineGesperrt = "";
    vorschauUngeprueft(k.closest(".einzel-bestaetigung, .essen-schnell"));  // nur Essensvorschauen (BESTAETIGUNGEN)
  }
}
// Ein erfolgreicher Abruf beendet den ungeprüften Zustand. Vorschauen aus dieser Zeit werden dabei nicht wieder freigegeben, sondern
// mit dem frischen Stand neu gezeichnet und damit verworfen (Hauptansicht und Tagesdialog); sie lassen sich neu berechnen.
function standGeprueft() {
  if (!zustand.standUngeprueft) return;
  zustand.standUngeprueft = false;
  zustand.offlineGrund = null;
}

// Eine offene Vorschau stammt aus dem zuletzt geprüften Stand. Solange der Stand ungeprüft ist, steht das auch in ihren Zeilen
// und Zahlen (nicht nur am gesperrten Knopf); sie zeigt nie „nicht bestellt“ oder „nichts bestellt“ als gesichert.
const VORSCHAU_ZEILEN = "h3.abschnitt, .vorschau-liste > li > .small, .vorschau-liste details li, .einzel-bestaetigung > .small:first-child, "
  + ".essen-schnell .schnell-text";
function vorschauUngeprueft(box) {
  if (!box) return;
  // Kein Merker am Behälter: Der Platz im Tagesdialog bekommt später neuen Inhalt; jede Zeile wird einzeln (einmal) gekennzeichnet.
  box.dataset.vorschauUngeprueft = "";
  const zeilen = box.matches(VORSCHAU_ZEILEN) ? [box] : [...box.querySelectorAll(VORSCHAU_ZEILEN)];
  for (const z of zeilen) {
    if (z.dataset.ohneHinweis !== undefined || z.matches(".vorschau-laedt, .einzel-laedt")) continue;
    z.dataset.ohneHinweis = z.textContent;
    z.textContent = `${z.textContent} · Stand unbekannt`;
  }
  if (box.matches(".essen-schnell") && !box.querySelector(":scope > .vorschau-ungeprueft")) {
    box.prepend(el("p", { class: "small problem vorschau-ungeprueft", role: "status" },
      "Stand unbekannt: Die Verbindung war gestört. Bestätigen ist gesperrt; bitte schließen und nach dem Wiederverbinden neu öffnen."));
  }
  if (box.matches(".vorschau-box") && !box.querySelector(":scope > .vorschau-ungeprueft")) {
    box.prepend(el("p", { class: "small vorschau-ungeprueft", role: "status" },
      "Stand unbekannt: Die Angaben dieser Vorschau stammen aus dem zuletzt geprüften Stand und können überholt sein. "
      + "Bestätigen ist gesperrt; nach dem Wiederverbinden wird sie verworfen und lässt sich neu berechnen."));
  }
}

// Nur der Essensstand zählt für die Frage, ob eine offene Vorschau noch zu den frischen Daten passt (kein Abrufzeitpunkt).
function essenSignatur(daten) {
  const tage = [];
  const besuchen = (wert) => {
    if (Array.isArray(wert)) { wert.forEach(besuchen); return; }
    if (!wert || typeof wert !== "object") return;
    if (typeof wert.datum === "string" && Array.isArray(wert.kinder)) {
      tage.push([wert.datum, wert.kinder.map((k) => [k.id, k.essen?.status, k.essen?.veraltet, k.essen?.abruf_fehler,
        k.essen?.preis_cent, k.essen?.hinweis_art, k.essen?.in_bearbeitung, k.essen?.auftrag, k.essen?.wartet])]);
    }
    Object.values(wert).forEach(besuchen);
  };
  besuchen(daten);
  return JSON.stringify(tage);
}
new MutationObserver(bestaetigungenSperren).observe(document.body, { childList: true, subtree: true });

// Bestätigungsknöpfe einer offenen Vorschau sperren, solange der Stand nicht geprüft werden kann (frei nach „online“).
function offlineSperren(wurzel) {
  for (const k of wurzel.querySelectorAll(".actions .primary:not(:disabled)")) {
    k.disabled = true;
    k.dataset.offlineGesperrt = "";
  }
}

function zeigeLetztenStand({ serverfehler = false } = {}) {
  zustand.stoerNummer++;  // Abrufe, die vorher begannen, geben später nichts mehr frei (auch ein noch laufender Erstabruf)
  if (!offlineErlaubt() && zustand.rolle) {
    // Fernzugang ohne „Das ist mein Gerät“: Auch ein schon offener Tab zeigt ohne Verbindung keine Familiendaten aus dem
    // Arbeitsspeicher, nur „Stand unbekannt“, in jeder Ansicht (auch Planen und Profil mit Wochenrhythmus, deren Aktionen damit
    // verschwinden; Codex-Review PR #15). Offene Dialoge (Tag, Essen …) mit ihren Angaben schließen sich. Beim Wiederverbinden
    // wird die Ansicht neu geladen.
    for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
    planenAbruf++;  // ein vor dem Abbruch begonnener Planungsabruf zeichnet danach nichts mehr
    ansichtFreigeben(zustand.ansichtStoerung);
    zustand.neuLadenBeiVerbindung = true;
    zustand.letzterAbruf = null;
    zustand.standUngeprueft = true;
    zustand.offlineGrund = serverfehler ? "server" : "offline";
    verbindungsfehlerZeigen(!serverfehler, "Stand unbekannt.");
    bestaetigungenSperren();
    return;
  }
  if (essenNeuSichtbar()) { essenNeuModul?.verbindungWeg(serverfehler); return; }
  if (!zustand.letzteDaten || !DATENANSICHTEN.has(aktuelleRoute().ansicht)) return;
  if (zustand.letzterAbruf && Date.now() - zustand.letzterAbruf.getTime() > STAND_MAX_ALTER_MS) {
    // Auch ein im offenen Fenster angezeigter Stand verfällt nach sieben Tagen: aus dem Speicher entfernen, danach „Stand unbekannt“.
    standLesen();
    zustand.letzterAbruf = null;
    zustand.standUngeprueft = true;
    zustand.offlineGrund = serverfehler ? "server" : "offline";
    verbindungsfehlerZeigen(!serverfehler, "Der gespeicherte Stand ist zu alt.");
    bestaetigungenSperren();
    return;
  }
  const zeit = standZeitText(zustand.letzterAbruf);
  // Ein erreichbarer Server mit Fehlerantwort ist nicht „offline“: Die Ursache steht im Text, der Stand bleibt unbekannt.
  bannerSetzen(serverfehler
    ? `Der Abruf ist fehlgeschlagen (Server meldet einen Fehler) – angezeigt wird der Stand von ${zeit}. Aktuelle Angaben: Stand unbekannt.`
    : `Offline – angezeigt wird der Stand von ${zeit}. Aktuelle Angaben: Stand unbekannt.`);
  const { route: letzteRoute, daten } = zustand.letzteDaten;
  standAufHeuteBeziehen(daten);  // über Mitternacht im offenen Fenster: „Heute“ und „Morgen“ neu zuordnen
  zustand.standUngeprueft = true;  // Bestätigungen bleiben gesperrt, bis ein Abruf erfolgreich war (auch für später eintreffende Vorschauen)
  zustand.offlineGrund = serverfehler ? "server" : "offline";
  bestaetigungenSperren();
  const fokusMerker = kalenderFokusMerken();
  zeichnen(letzteRoute, daten, true);
  kalenderFokusZurueck(fokusMerker);
}

let adresseVomLaden = true;  // seit dem Laden der Seite wurde keine andere Adresse geöffnet (essen-neu.js)
window.addEventListener("hashchange", () => {
  adresseVomLaden = false;
  if (wischEinflug && wischEinflug.ziel !== location.hash) wischEinflug = null;  // anderes Ziel als das gewischte
  const fokusInDatumszeile = document.activeElement?.closest(".handy-datumskarte") && document.activeElement.dataset.fokus !== "heute-link";
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  essenNeuModul?.adresseGewechselt();
  route();
  if (!fokusInDatumszeile) inhalt.focus({ preventScroll: true });
});
document.querySelector(".skip").addEventListener("click", (ereignis) => {
  ereignis.preventDefault();
  inhalt.focus();
});
// Beim Wiederverbinden wird die Sitzung immer geprüft, unabhängig von Ansicht und Aktualisierungstakt (der z. B. im Profil oder bei
// offenen Eingaben pausiert): Wurde die Anmeldung inzwischen widerrufen, verschwindet der Stand sofort (ADR 0007, Codex-Review PR #15).
async function sitzungNachpruefen() {
  if (!zustand.rolle) return;
  const sitzungsstand = zustand.sitzung;
  try {
    const sitzung = await api("/api/sitzung");
    if (sitzungsstand !== zustand.sitzung) return;
    if (sitzung.rolle !== zustand.rolle || (sitzung.person?.id ?? null) !== (zustand.person?.id ?? null)) {
      standLoeschen();  // inzwischen ein anderer Zugang (z. B. in einem anderen Tab): neu einlesen
      location.reload();
      return;
    }
    abgelehntVergessen();
  } catch (e) {
    if (sitzungsstand === zustand.sitzung && e instanceof NichtAngemeldet) zeigeAnmeldung("Bitte erneut anmelden.");
  }
}
// Das Browserereignis meldet nur eine Verbindung; freigegeben wird nach einem erfolgreichen Abruf.
window.addEventListener("online", () => {
  sitzungNachpruefen();
  if (zustand.neuLadenBeiVerbindung && zustand.rolle) {  // ausgeblendete Ansicht (auch Planen, Profil) neu laden
    zustand.neuLadenBeiVerbindung = false;
    route();
  } else aktualisieren();
});
// Fernzugang mit „Das ist mein Gerät“: Andere Ansichten (Planen, Wochenrhythmus, Profil) haben keinen gespeicherten Stand. Bei
// einer Störung (offline, Tunnel weg, 5xx) sind ihre Eingaben gesperrt und ein Hinweis steht da, bis ein Abruf erfolgreich war, der
// nach der Störung begann; Eingaben bleiben dabei erhalten. Ein einzelner Speichervorgang gibt die Sperre nicht frei (Codex-Review
// PR #15). Im Heimnetz bleibt es wie bisher: keine Sperre, kein Neuladen.
function ansichtStoeren() {
  vorratLeeren();
  zustand.ansichtStoerung++;
  if (!FERNZUGANG || !zustand.rolle || inhalt.inert || zustand.neuLadenBeiVerbindung) return;
  if (DATENANSICHTEN.has(aktuelleRoute().ansicht) || !inhalt.querySelector(":is(form, input, select, textarea):not([inert] *)")) return;
  inhalt.inert = true;
  inhalt.classList.add("gestoert");
  bannerSetzen("Keine Verbindung – Stand unbekannt. Änderungen sind erst wieder möglich, wenn homebase erreichbar ist.");
}
function ansichtFreigeben(stoerungBeiStart) {
  if (!inhalt.inert || stoerungBeiStart !== zustand.ansichtStoerung) return;
  inhalt.inert = false;
  inhalt.classList.remove("gestoert");
  bannerSetzen(null);
}
window.addEventListener("offline", () => {
  zeigeLetztenStand();
  ansichtStoeren();
  tagDialogAuffrischen({ offeneBestaetigungBehalten: true, sofortVeraltet: true });
});
window.addEventListener("storage", (ereignis) => {
  // Ein anderer Tab hat eine Ablehnung durch Cloudflare erkannt: auch hier nichts mehr zeigen, auch nicht offline.
  if (!FERNZUGANG || ereignis.key !== ABLEHNUNG_SIGNAL || !ereignis.newValue || !zustand.rolle) return;
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  zeigeAnmeldung();
});
document.addEventListener("visibilitychange", aktualisierenMitVersion);
setInterval(aktualisierenMitVersion, AKTUALISIEREN_MS);
// Echtes MensaMax: Solange ein Auftrag mit unklaren Tagen offen ist, fragt die Seite öfter nach seinem endgültigen Ausgang.
setInterval(() => {
  if (zustand.buchen && !document.hidden && [...zustand.offeneAuftraege.values()].some((a) => a.geklaertUm === null && !a.unterwegs)) offeneAuftraegeKlaeren();
}, 20 * 1000);

// ---------- Datenstand („Stand 06:40“ und Abrufknopf im Kopf der Übersicht) ----------
// Der eine Baustein zieht beim Zeichnen in den Kopf der Ansicht um (standPlatzieren); ohne Ansicht wartet er in der App-Leiste.
const standWrap = document.getElementById("stand-wrap");
const standKnopf = document.getElementById("stand-knopf");
const standInfo = document.getElementById("stand-info");
const standListe = document.getElementById("stand-liste");
const standAktion = document.getElementById("stand-aktion");
const standBeispiel = document.getElementById("stand-beispiel");
const standZeit = document.getElementById("stand-text");
const standNeu = document.getElementById("stand-neu");
let standGezeigt = null;  // zuletzt gesetzter Datenstand
let standAbrufMensa = false;  // er hat auch MensaMax gestartet; sonst zählt ein früherer Fehler dort nicht
let standAbrufGestartet = false;  // der Abrufknopf im Kopf lief zuletzt; seine Fehler stehen dann neben ihm
const standPlatz = document.querySelector(".appbar-rechts");
function standPlatzieren(ziel = standPlatz) {
  if (standWrap.parentElement === ziel) return;
  if (ziel === standPlatz) ziel.prepend(standWrap);
  else ziel.append(standWrap);
}

const STAND_RANG = { aktuell: 0, veraltet: 1, unbekannt: 2 };
const STAND_LABEL = { aktuell: "", veraltet: "Veraltet", unbekannt: "Stand unklar" };

function datenstand(tage, daten, offline) {
  let gesamt = offline ? "unbekannt" : "aktuell";
  const schlechter = (s) => { if (STAND_RANG[s] > STAND_RANG[gesamt]) gesamt = s; };
  const kalender = new Map();
  let aeltester = null;  // der älteste Abruf hinter dem Gezeigten: So alt kann eine Angabe höchstens sein
  const aelter = (abgerufen) => { if (abgerufen && (!aeltester || Date.parse(abgerufen) < Date.parse(aeltester))) aeltester = abgerufen; };
  for (const tag of tage) {
    for (const k of tag.kalender) {
      aelter(k.abgerufen);
      const bisher = kalender.get(k.id);
      if (!bisher || STAND_RANG[k.stand] > STAND_RANG[bisher.stand]) kalender.set(k.id, k);
    }
  }
  let letzterEssenAbruf = null, essenZuAlt = 0, essenFehler = 0, essenOhneStand = 0, essenInArbeit = 0, quelle = "Essen";
  for (const tag of tage) {
    for (const kind of essenKinder(tag)) {
      const e = kind.essen;
      quelle = e.quelle;
      aelter(e.abgerufen);
      if (e.abgerufen && (!letzterEssenAbruf || e.abgerufen > letzterEssenAbruf)) letzterEssenAbruf = e.abgerufen;
      if (e.auftrag) essenInArbeit++;  // ein laufender Auftrag ist keine Störung; der Tag nennt ihn selbst
      else if (e.abruf_fehler) essenFehler++;
      else if (e.veraltet) essenZuAlt++;
      else if (e.status === "unbekannt") essenOhneStand++;
    }
  }
  const essenTeile = [];
  if (offline) {
    // Offline oder nach einem Serverfehler ist jede Quelle ungeprüft; die Abruffehler einzelner Kind-Tage sind dann keine Aussage.
    essenTeile.push("Stand unbekannt");
  } else {
    if (essenFehler) essenTeile.push(`${essenFehler}× Abruf fehlgeschlagen`);
    if (essenZuAlt) essenTeile.push(`${essenZuAlt}× zu alt`);
    if (essenOhneStand) essenTeile.push(`${essenOhneStand}× ohne Stand`);
    if (essenFehler || essenOhneStand) schlechter("unbekannt");
    else if (essenZuAlt) schlechter("veraltet");
  }
  const zeilen = [{
    name: quelle,
    text: `${[essenTeile.length ? essenTeile.join(", ") : "aktuell", ...(essenInArbeit && !offline ? [`${essenInArbeit}× in Arbeit`] : [])].join(", ")} · ${offline ? "letzter Abruf" : "zuletzt"} ${standText(letzterEssenAbruf)}`,
    problem: essenTeile.length > 0,
    gruppe: "MensaMax",
  }];
  for (const k of kalender.values()) {
    schlechter(k.stand);
    const text = offline ? `Stand unbekannt · letzter Abruf ${standText(k.abgerufen)}`
      : k.stand === "aktuell" ? `aktuell · ${standText(k.abgerufen)}`
      : k.stand === "veraltet" ? `veraltet · ${standText(k.abgerufen)}` : "Stand unbekannt";
    zeilen.push({ name: k.name, text, problem: offline || k.stand !== "aktuell", gruppe: "Kalender" });
  }
  if (offline) zeilen.unshift(zustand.offlineGrund === "server"
    ? { name: "Abruf", text: "fehlgeschlagen (Server meldet einen Fehler) – angezeigt wird der letzte Stand", problem: true }
    : { name: "Verbindung", text: "offline – angezeigt wird der letzte Stand", problem: true });
  zeilen.push(daten.lesebetrieb && daten.buchen && daten.automatik
    ? "Echte Daten · Termine nur lesen · MensaMax: von Hand nur nach Ihrer Bestätigung; außerdem bestellt homebase einmal je Woche automatisch (Profil → Automatisch bestellen)"
    : daten.lesebetrieb && daten.buchen ? "Echte Daten · Termine nur lesen · MensaMax: Bestellen und Abbestellen nur nach Ihrer Bestätigung"
    : daten.lesebetrieb ? "Echte Daten · nur lesen (MensaMax und Termine werden nicht geändert)"
    : `Beispieldaten · Uhrzeit der Demo ${standText(daten.jetzt)}`);
  return { status: gesamt, zeilen, aeltester, bis: tage.map((t) => t.datum).sort().at(-1),
    quellen: { kalender: kalender.size > 0, mensa: tage.some((t) => essenKinder(t).length > 0) } };
}

// Ein Zustand für Sichtbarkeit und aria-expanded: Klasse "offen". Hover (nur Maus) öffnet vorläufig und schließt beim Verlassen;
// Klick oder Tastatur öffnen fest, Escape schließt in jedem Fall.
let standHoverOffen = false;
let standInfoOffen = false;  // Betriebsart im Datenstand-Fenster aufgeklappt?
function standOeffnen(durchHover = false) {
  standHoverOffen = durchHover;
  standInfo.classList.add("offen");
  standKnopf.setAttribute("aria-expanded", "true");
}
function standSchliessen() {
  standHoverOffen = false;
  standInfo.classList.remove("offen");
  standKnopf.setAttribute("aria-expanded", "false");
}
// „Stand 06:40“ (älterer Tag mit Datum), „Veraltet: 2.12. 06:40“ oder „Stand unklar“.
function standKurz(stand) {
  const zeit = stand.aeltester ? (stand.aeltester.slice(0, 10) === heuteIso() ? uhrzeitAus(stand.aeltester) : standText(stand.aeltester)) : null;
  if (stand.status === "unbekannt" || !zeit) return "Stand unklar";
  return stand.status === "veraltet" ? `Veraltet: ${zeit}` : `Stand ${zeit}`;
}
function standKopfZeigen() {
  if (!standGezeigt) return;
  const laeuft = kalenderAbruf.laeuft || mensaLaeuft();
  const fehler = !laeuft && standAbrufGestartet && (kalenderAbruf.problem || (standAbrufMensa && mensaStatus?.zustand === "fehler"));
  const gut = standGezeigt.status === "aktuell" && !fehler;
  const text = laeuft ? "Wird abgerufen …" : fehler ? "Abruf fehlgeschlagen" : standKurz(standGezeigt);
  standWrap.dataset.stand = fehler ? "unbekannt" : standGezeigt.status;
  if (standZeit.textContent !== text) standZeit.textContent = text;
  standKnopf.querySelector(".stand-symbol").replaceChildren(...(gut || laeuft ? [] : [icon("warnung")]));
  const beschriftung = alltagErlaubt() ? "Abrufen und Datenstand" : "Datenstand";
  const name = `${beschriftung}: ${STAND_LABEL[standGezeigt.status] || "aktuell"} (${text})`;
  standKnopf.setAttribute("aria-label", name);
  standKnopf.title = name;
  standNeu.hidden = !abrufErlaubt();
  abrufIconSetzen(standNeu, laeuft);
}
// Ein Knopf für beide Quellen, wie der Abrufknopf in Essen: Kalender und die gezeigten Wochen aus MensaMax.
function allesAbrufen() {
  if (!abrufErlaubt() || !standGezeigt || kalenderAbruf.laeuft || mensaLaeuft()) return;
  const { kalender, mensa } = standGezeigt.quellen || {};
  const woche = standMensaStart();
  const wochen = woche && standGezeigt.bis >= woche
    ? Math.min(wochenAbrufbar(woche), 1 + Math.round((Date.parse(montagVon(standGezeigt.bis)) - Date.parse(woche)) / (7 * 86400000))) : 0;
  standAbrufGestartet = true;
  standAbrufMensa = mensa !== false && wochen > 0;
  kalenderEinzelGestartet = false;
  kalenderAbruf.problem = false;
  if (kalender !== false) kalenderAbrufen();
  if (standAbrufMensa) mensaStarten({ woche, anzahl: wochen });
}
function standSetzen(stand) {
  standGezeigt = stand;
  // Das Neuzeichnen (auch im Hintergrund) ändert den Öffnungszustand nicht: Geschlossen wird nur durch Bedienung
  // (Klick, Escape, Maus verlässt das Fenster), beim Ende der Sitzung oder wenn es keinen Stand gibt.
  if (!stand) { standSchliessen(); standWrap.hidden = true; return; }
  standWrap.hidden = false;
  const eltern = alltagErlaubt();
  const abrufbar = abrufErlaubt();
  standKopfZeigen();
  standAktion.hidden = !eltern;
  const beispiel = eltern && !abrufbar;
  standBeispiel.hidden = !beispiel;
  standBeispiel.textContent = beispiel ? "Beispieldaten · Abrufe sind erst mit echten Daten verfügbar." : "";
  standAktion.disabled = !abrufbar;
  if (abrufbar) { mensaStatusLaden(); abrufAktualisieren(); }
  // Der Stand steht in denselben Gruppen wie die Abrufe darüber: Kalender, MensaMax, danach Allgemeines (Verbindung, Betriebsart).
  const zeile = (z) => (typeof z === "string"
    ? el("li", { class: "muted" }, z)
    : el("li", { class: z.problem ? "problem" : null }, el("span", { class: "label" }, `${z.name}: `), z.text));
  const gruppenListen = ["Kalender", "MensaMax"].flatMap((gruppe) => {
    const eintraege = stand.zeilen.filter((z) => typeof z !== "string" && z.gruppe === gruppe);
    return eintraege.length ? [el("h4", { class: "stand-gruppe" }, gruppe), el("ul", {}, eintraege.map(zeile))] : [];
  });
  // Die Betriebsart („Echte Daten · Termine nur lesen …“) steht hinter einem „i“ am Titel; Verbindungsprobleme bleiben sichtbar.
  const allgemein = stand.zeilen.filter((z) => typeof z !== "string" && !z.gruppe);
  const betriebsart = stand.zeilen.filter((z) => typeof z === "string").join(" ");
  const titel = [el("strong", {}, "Datenstand")];
  if (betriebsart) {
    const { knopf, absatz } = infoKnopf(betriebsart, "Hinweis zum Datenstand anzeigen");
    absatz.hidden = !standInfoOffen;
    knopf.setAttribute("aria-expanded", String(standInfoOffen));
    knopf.addEventListener("click", () => { standInfoOffen = !absatz.hidden; });  // überlebt das Neuzeichnen im Hintergrund
    titel.splice(0, 1, el("div", { class: "titel-zeile" }, titel[0], knopf), absatz);
  }
  // replaceChildren schreibt null als Text „null“: nur vorhandene Teile übergeben.
  standListe.replaceChildren(...titel, ...gruppenListen, ...(allgemein.length ? [el("ul", {}, allgemein.map(zeile))] : []));
}

// ---------- Abrufe: Kalender und MensaMax (nur Eltern, nur im Lesebetrieb) ----------
// Beide Abrufe sitzen beim Datenstand; dieselben Bausteine (gleiche Begriffe, gleicher Ablauf) stehen neben „Mittagessen prüfen“ / „Stand unbekannt“. Der Zustand liegt hier, weil die Ansichten im Hintergrund neu gezeichnet
// werden: Jeder Baustein registriert eine Funktion, die ihn am aktuellen Zustand ausrichtet (ohne ihn neu zu bauen, der Fokus
// bleibt).
const MENSA_ABFRAGE_MS = 1500;
const MENSA_MAX_WOCHEN = 13;  // laufende Woche und 12 danach (Server: MENSAMAX_MAX_WOCHEN_VORAUS)
const MENSA_ANZAHLEN = [[1, "1 Woche"], [2, "2 Wochen"], [4, "4 Wochen"], [13, "13 Wochen (alles Abrufbare)"]];
const abrufAnzeigen = new Set();
const kalenderAbruf = { laeuft: false, text: "", problem: false };
let mensaStatus = null;      // letzter Status vom Server ({zustand: laeuft | fertig | fehler | abgebrochen | leer, ...}) oder lokal
let mensaTimer = null;
let mensaGeladen = false;    // Status dieser Sitzung schon einmal geholt?
let mensaAnzahl = 1;         // gewählter Zeitraum (gilt für alle Auswahlfelder)
const mensaLaeuft = () => mensaStatus?.zustand === "laeuft";
const abrufErlaubt = () => Boolean(zustand.lesebetrieb && alltagErlaubt());

function abrufAktualisieren() {
  for (const f of [...abrufAnzeigen]) {
    if (f.huelle.isConnected) f(); else abrufAnzeigen.delete(f);
  }
}
function abrufRegistrieren(huelle, f) {
  f.huelle = huelle;
  abrufAnzeigen.add(f);
  f();
  return huelle;
}
function heuteIso() { return zustand.gezeichneteDaten?.heute || zustand.letzteDaten?.daten?.heute || null; }
function montagVon(iso) {
  const [j, m, t] = iso.split("-").map(Number);
  return plusTage(iso, -((new Date(Date.UTC(j, m - 1, t)).getUTCDay() + 6) % 7));
}
// So viele Wochen sind ab dieser Woche noch abrufbar (0: die Woche ist vergangen oder zu weit entfernt).
function wochenAbrufbar(montag) {
  const heute = heuteIso();
  if (!heute || !montag) return MENSA_MAX_WOCHEN;
  const abstand = Math.round((Date.parse(`${montag}T00:00:00Z`) - Date.parse(`${montagVon(heute)}T00:00:00Z`)) / (7 * 86400000));
  return abstand < 0 || abstand >= MENSA_MAX_WOCHEN ? 0 : MENSA_MAX_WOCHEN - abstand;
}
function abrufKnopfSetzen(knopf, laeuft, text, laufText = "Wird abgerufen …") {
  // aria-disabled statt disabled: Der Fokus bleibt auf dem Knopf (Tastatur), Klicks während des Abrufs wirken nicht.
  knopf.textContent = laeuft ? laufText : text;
  if (laeuft) { knopf.setAttribute("aria-disabled", "true"); knopf.setAttribute("aria-busy", "true"); }
  else { knopf.removeAttribute("aria-disabled"); knopf.removeAttribute("aria-busy"); }
}

// Beim Ende einer Sitzung (Abmeldung, Ablauf): api() verwirft dann die Antwort und kehrt nie zurück; die Knöpfe werden hier frei.
function abrufZuruecksetzen() {
  standSchliessen();
  kalenderAbruf.laeuft = false;
  kalenderAbruf.text = "";
  kalenderAbruf.problem = false;
  kalenderEinzelGestartet = false;
  mensaZuruecksetzen();
  abrufAktualisieren();
}

// Kleiner Aktualisieren-Knopf (nur Symbol) neben einem unklaren Wert; der Name steht in aria-label und title, der Zustand als
// Text daneben. Das Symbol bleibt beim Abruf erhalten (nur die Attribute wechseln).
function abrufIconKnopf(name, extra, onclick) {
  return el("button", { type: "button", class: "ghost icon-knopf", "aria-label": name, title: name, ...extra, onclick }, icon("aktualisieren"));
}
function abrufIconSetzen(knopf, laeuft) {
  if (laeuft) { knopf.setAttribute("aria-disabled", "true"); knopf.setAttribute("aria-busy", "true"); }
  else { knopf.removeAttribute("aria-disabled"); knopf.removeAttribute("aria-busy"); }
}

// --- Kalender (Google): blockierende Anfrage, dauert nur Sekunden ---
async function kalenderAbrufen() {
  if (kalenderAbruf.laeuft) return;
  kalenderAbruf.laeuft = true;
  kalenderAbruf.problem = false;
  kalenderAbruf.text = "Der Kalender wird gelesen. Das kann einige Sekunden dauern.";
  abrufAktualisieren();
  const sitzung = zustand.sitzung;
  try {
    let text, problem = false;
    try {
      const antwort = await api("/api/quellen/google/abrufen", { method: "POST", body: "{}" });
      const zeit = uhrzeitAus(antwort.abgerufen);  // Berliner Zeit wie beim Datenstand, unabhängig von der Zeitzone des Geräts
      problem = !antwort.ok;
      text = antwort.ok
        ? `Kalender abgerufen um ${zeit} Uhr (Anzahl der Kalender: ${antwort.kalender}).`
        : `Abruf um ${zeit} Uhr mit Problemen: ${antwort.probleme} von ${antwort.kalender} Kalendern unvollständig (Stand unbekannt).`
          + (antwort.meldungen.some((m) => m.includes("Zeitraum unter Profil → Erweitert verkürzen"))
            ? " Zu viele Termine: Bitte unter Profil → Erweitert den Abrufzeitraum verkürzen und erneut abrufen." : "");
    } catch (fehler) {
      if (sitzung !== zustand.sitzung) return;
      if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
      problem = true;
      text = fehler instanceof Verbindungsfehler ? "Keine Verbindung zum homebase-Server. Stand unbekannt." : fehler.message;
    }
    if (sitzung !== zustand.sitzung) return;
    kalenderAbruf.problem = problem;
    kalenderAbruf.text = text;
    abrufAktualisieren();
    // Die Daten werden neu geladen; das Fenster behält dabei seinen jeweils aktuellen Zustand (offen oder zu).
    if (DATENANSICHTEN.has(aktuelleRoute().ansicht)) await route({ hintergrund: true });
  } finally {
    if (sitzung === zustand.sitzung) {  // bei Sitzungswechsel hat abrufZuruecksetzen den Knopf schon freigegeben
      kalenderAbruf.laeuft = false;
      abrufAktualisieren();
    }
  }
}

function kalenderBereich(id) {
  const knopf = el("button", { type: "button", class: "ghost", id,
    onclick: () => { if (!kalenderAbruf.laeuft) kalenderEinzelGestartet = false; kalenderAbrufen(); } }, "Kalender abrufen");
  const status = el("p", { role: "status", id: `${id}-status` });
  const huelle = el("div", { class: "abruf-gruppe", role: "group", "aria-label": "Kalender abrufen" },
    knopf, status);
  return abrufRegistrieren(huelle, () => {
    abrufKnopfSetzen(knopf, kalenderAbruf.laeuft, "Kalender abrufen");
    status.className = kalenderAbruf.problem ? "small problem" : "small muted";
    status.textContent = kalenderAbruf.text;
  });
}

// Kurzform neben „Stand unbekannt“ eines Kalenders: derselbe Abruf, Ergebnis als Text am selben Ort.
let kalenderEinzelGestartet = false;  // der letzte Kalenderabruf kam von einem Knopf in der Ansicht (nicht vom Datenstand)
function kalenderEinzel(bedarf = true) {
  // Der Baustein steht bei unklarem Kalenderstand (bedarf) und danach weiter, solange er die Rückmeldung seines Abrufs zeigt.
  if (!abrufErlaubt() || !(bedarf || (kalenderEinzelGestartet && kalenderAbruf.text))) return null;
  const knopf = abrufIconKnopf("Kalender abrufen", { "data-fokus": "kalender-neu" }, () => {
    if (!kalenderAbruf.laeuft) kalenderEinzelGestartet = true;
    kalenderAbrufen();
  });
  const status = el("span", { role: "status" });
  return abrufRegistrieren(el("div", { class: "abruf-einzel" }, knopf, status), () => {
    abrufIconSetzen(knopf, kalenderAbruf.laeuft);
    status.className = kalenderAbruf.problem ? "small problem" : "small muted";
    status.textContent = kalenderAbruf.text;
  });
}

// --- MensaMax: läuft im Hintergrund (Browser, Sekunden bis Minuten); die Oberfläche fragt den Status ab ---
function mensaFortschrittText(s) {
  const f = s.fortschritt;
  const anzahl = (s.wochen || []).length || 1;
  const was = s.kind ? "ein Kind" : "alle Kinder";
  const wo = f ? `${f.kinder > 1 ? `Kind ${f.kind_nr} von ${f.kinder}, ` : ""}Woche ${f.woche_nr} von ${f.wochen}` : "wird gestartet";
  return `MensaMax wird gelesen (${anzahl === 1 ? "1 Woche" : `${anzahl} Wochen`} ab ${datumLang(s.woche)}, ${was}): ${wo} …`;
}

function mensaZeilen(s) {
  if (!s) return [];
  if (s.zustand === "laeuft") {
    return [el("p", { class: "small muted" }, mensaFortschrittText(s)),
      s.abbruch ? el("p", { class: "small muted" }, "Abbruch angefordert – der Abruf endet nach der aktuellen Woche.") : null,
      s.hinweis ? el("p", { class: "small problem" }, s.hinweis) : null].filter(Boolean);
  }
  if (!s.text) return [];
  const zeilen = [el("p", { class: s.zustand === "fehler" ? "small problem" : "small muted" }, s.text)];
  const probleme = (s.meldungen || []).filter((m) => m.includes("Stand unbekannt"));
  if (probleme.length) zeilen.push(el("ul", { class: "small problem" }, probleme.map((m) => el("li", {}, m))));
  return zeilen;
}

// Auswahl und Knöpfe für den MensaMax-Abruf. start() liefert den Montag der ersten Woche (Datenstand: angezeigte Woche, frühestens die laufende;
// Essen: angezeigte Woche). praefix bestimmt die Kennungen der Bedienelemente.
function mensaBereich(praefix, start) {
  const zeitraum = el("select", { id: `${praefix}-zeitraum`, onchange: () => { mensaAnzahl = Number(zeitraum.value); abrufAktualisieren(); } });
  const woche = el("span", { class: "small muted" });
  const knopf = el("button", { type: "button", class: "ghost", id: `${praefix}-abrufen`,
    // Gesendet wird, was im Auswahlfeld steht (nicht der gemerkte Wert, der in dieser Ansicht eingeschränkt sein kann).
    onclick: () => {
      const montag = start();
      if (mensaLaeuft() || !montag || !wochenAbrufbar(montag) || !zeitraum.value) return;  // der Grund steht als Text daneben
      mensaStarten({ woche: montag, anzahl: Number(zeitraum.value) });
    } }, "MensaMax abrufen");
  const abbrechen = el("button", { type: "button", class: "ghost", id: `${praefix}-abbrechen`, onclick: mensaAbbrechen }, "Abbrechen");
  const status = el("div", { id: `${praefix}-abruf-status`, role: "status" });
  const huelle = el("div", { id: `${praefix}-abruf`, class: "abruf-gruppe", role: "group", "aria-label": "MensaMax abrufen" },
    el("div", { class: "abruf-zeitraum" }, el("label", { for: `${praefix}-zeitraum` }, "Zeitraum"), zeitraum, woche),
    el("div", { class: "actions links" }, knopf, abbrechen), status);
  let optionen = "";
  return abrufRegistrieren(huelle, () => {
    const laeuft = mensaLaeuft();
    const montag = start();
    const rest = wochenAbrufbar(montag);
    const frei = MENSA_ANZAHLEN.filter(([n]) => n <= rest);
    const schluessel = frei.map(([n]) => n).join();
    if (schluessel !== optionen) {  // nur neu bauen, wenn sich die Auswahl ändert (offene Liste und Fokus bleiben)
      optionen = schluessel;
      zeitraum.replaceChildren(...frei.map(([n, text]) => el("option", { value: String(n) }, text)));
    }
    const gewaehlt = [...frei].reverse().find(([n]) => n <= mensaAnzahl)?.[0];
    if (gewaehlt !== undefined) zeitraum.value = String(gewaehlt);
    zeitraum.disabled = laeuft || !frei.length;
    woche.textContent = montag ? `Ab ${datumLang(montag)}` : "";
    const fokusAufAbbrechen = !laeuft && document.activeElement === abbrechen;  // wird gleich ausgeblendet
    abrufKnopfSetzen(knopf, laeuft, "MensaMax abrufen");
    if (!frei.length || !montag) knopf.setAttribute("aria-disabled", "true");
    abbrechen.hidden = !laeuft;
    if (fokusAufAbbrechen) knopf.focus({ preventScroll: true });  // der Fokus fällt nicht auf den Seitenkörper
    abrufKnopfSetzen(abbrechen, Boolean(laeuft && mensaStatus.abbruch), "Abbrechen", "Wird beendet …");
    abbrechen.removeAttribute("aria-busy");
    if (laeuft && !mensaStatus.nr) abbrechen.setAttribute("aria-disabled", "true");  // der Server hat den Lauf noch nicht bestätigt
    status.replaceChildren(...[!montag ? el("p", { class: "small problem" },
      "Das Datum ist noch nicht geladen. Bitte die Ansicht neu laden, dann lässt sich der Zeitraum abrufen.") : null,
    montag && !frei.length ? el("p", { class: "small problem" },
      `Diese Woche kann nicht abgerufen werden: Abrufbar sind die laufende Woche und die nächsten ${MENSA_MAX_WOCHEN - 1} Wochen.`) : null,
    ...mensaZeilen(mensaStatus)].filter(Boolean));
  });
}

// Neu abrufen für ein Kind und die Woche dieses Tages (neben „Mittagessen prüfen“ / „Stand unbekannt“). bedarf: Der Wert ist
// unklar; sonst erscheint der Baustein nur, solange er das Ergebnis des eigenen Abrufs zeigt.
function mensaEinzel({ kind, kindName, datum, bedarf }) {
  if (!abrufErlaubt()) return null;
  const montag = montagVon(datum);
  // Auch der gemeinsame Abruf aller Kinder, der an diesem Tag gestartet wurde, gilt für den Knopf eines Kindes (z. B. bleibt nach
  // einem Fehler nur noch der Hinweis dieses Kindes übrig).
  const gleich = () => mensaStatus && mensaStatus.woche === montag && (mensaStatus.wochen || []).length === 1
    && ((mensaStatus.kind ?? null) === kind
      || (kind && (mensaStatus.kind ?? null) === null && mensaEinzelZiel?.kind === null && mensaEinzelZiel.datum === datum));
  if (!wochenAbrufbar(montag) || !(bedarf || gleich())) return null;
  const knopf = abrufIconKnopf(`Essen von ${kindName} am ${datumLang(datum)} neu abrufen`, { "data-fokus": `mensa-neu-${kind}-${datum}` },
    () => {
      if (mensaLaeuft()) return;
      mensaEinzelZiel = { kind, datum, woche: montag };
      mensaStarten({ woche: montag, anzahl: 1, kind });
    });
  const status = el("span", { role: "status", "data-fokus": `mensa-neu-status-${kind}-${datum}` });
  return abrufRegistrieren(el("div", { class: "abruf-einzel" }, knopf, status), () => {
    const laeuft = mensaLaeuft();
    abrufIconSetzen(knopf, laeuft);
    status.className = "small muted";
    if (laeuft) {
      status.textContent = gleich() ? mensaFortschrittText(mensaStatus) : "Ein anderer MensaMax-Abruf läuft gerade (siehe Datenstand).";
    } else if (gleich() && mensaStatus.text) {
      status.className = mensaStatus.zustand === "fehler" ? "small problem" : "small muted";
      status.textContent = mensaStatus.text;
    } else {
      status.textContent = "";
    }
  });
}

function mensaZuruecksetzen() {
  mensaEinzelZiel = null;
  clearTimeout(mensaTimer);
  mensaTimer = null;
  mensaStatus = null;
  mensaGeladen = false;
}

function mensaLokalerFehler(fehler, vorher = null) {
  return { ...(vorher || {}), zustand: "fehler", ok: false, text: fehler instanceof Verbindungsfehler
    ? "Keine Verbindung zum homebase-Server. Stand unbekannt." : fehler.message, meldungen: [] };
}

async function mensaStatusLaden() {
  if (mensaGeladen || !abrufErlaubt()) return;
  mensaGeladen = true;
  const sitzung = zustand.sitzung;
  try {
    const s = await api("/api/quellen/mensamax/abruf");
    if (sitzung !== zustand.sitzung || mensaStatus) return;
    if (s.zustand === "laeuft") { mensaStatus = s; abrufAktualisieren(); mensaAbwarten(sitzung); }
  } catch (fehler) {
    if (sitzung === zustand.sitzung) mensaGeladen = false;  // beim nächsten Zeichnen erneut versuchen
  }
}

async function mensaStarten({ woche, anzahl, kind }) {
  if (mensaLaeuft()) return;
  const sitzung = zustand.sitzung;
  const lokal = { zustand: "laeuft", woche, wochen: Array.from({ length: anzahl }, (_, i) => plusTage(woche, 7 * i)),
    kind: kind || null, fortschritt: null, abbruch: false, meldungen: [] };
  mensaStatus = lokal;
  abrufAktualisieren();
  try {
    const antwort = await api("/api/quellen/mensamax/abrufen",
      { method: "POST", body: JSON.stringify({ woche, anzahl, ...(kind ? { kind } : {}) }) });
    if (sitzung !== zustand.sitzung) return;
    mensaStatus = antwort;
    abrufAktualisieren();
    mensaAbwarten(sitzung);
    mensaMitlesen();  // der Fortschrittskreis zeigt ihn in jedem Bereich
  } catch (fehler) {
    if (sitzung !== zustand.sitzung) return;
    if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
    const laufend = fehler.daten?.abruf;  // 409: Ein anderer Tab hat schon einen Lauf gestartet; ihn anzeigen und abfragen
    if (laufend?.zustand === "laeuft") {
      mensaStatus = laufend;
      abrufAktualisieren();
      return mensaAbwarten(sitzung);
    }
    mensaStatus = mensaLokalerFehler(fehler, lokal);
    abrufAktualisieren();
  }
}

async function mensaAbbrechen() {
  // Abbrechen gilt nur für den angezeigten Lauf (seine Nummer geht mit); vor der Antwort des Servers gibt es noch keine.
  if (!mensaLaeuft() || mensaStatus.abbruch || !mensaStatus.nr) return;
  const sitzung = zustand.sitzung;
  const nr = mensaStatus.nr;
  mensaStatus = { ...mensaStatus, abbruch: true, hinweis: null };  // sofort sichtbar; der Server bestätigt gleich
  abrufAktualisieren();
  try {
    const s = await api("/api/quellen/mensamax/abbrechen", { method: "POST", body: JSON.stringify({ nr }) });
    if (sitzung !== zustand.sitzung) return;
    if (mensaLaeuft() && mensaStatus.nr === nr) { mensaStatus = s; abrufAktualisieren(); }
  } catch (fehler) {
    if (sitzung !== zustand.sitzung) return;
    if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
    if (mensaLaeuft() && mensaStatus.nr === nr) {
      mensaStatus = { ...mensaStatus, abbruch: false, hinweis: fehler instanceof Verbindungsfehler
        ? "Keine Verbindung – ob der Abbruch ankam, ist unklar. Der Abruf läuft weiter." : fehler.message };
      abrufAktualisieren();
    }
  }
}

function mensaAbwarten(sitzung) {
  clearTimeout(mensaTimer);
  mensaTimer = setTimeout(async () => {
    if (sitzung !== zustand.sitzung) return;
    try {
      const s = await api("/api/quellen/mensamax/abruf");
      if (sitzung !== zustand.sitzung) return;
      if (s.zustand === "laeuft") { mensaStatus = s; abrufAktualisieren(); return mensaAbwarten(sitzung); }
      mensaStatus = s;
      abrufAktualisieren();
      if (DATENANSICHTEN.has(aktuelleRoute().ansicht)) await route({ hintergrund: true });  // neue Daten laden
    } catch (fehler) {
      if (sitzung !== zustand.sitzung) return;
      if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
      if (fehler instanceof Verbindungsfehler) return mensaAbwarten(sitzung);  // der Abruf läuft auf dem Server weiter
      mensaStatus = mensaLokalerFehler(fehler, mensaStatus);
      abrufAktualisieren();
    }
  }, MENSA_ABFRAGE_MS);
}

// Beide Abrufe im Datenstand (einmal gebaut, bleiben für die ganze Sitzung in der Seite).
document.getElementById("stand-kalender").replaceChildren(kalenderBereich("stand-abrufen"));
// Der Abruf beginnt bei der angezeigten Woche (dazu passt der Datenstand darunter), frühestens bei der laufenden Woche.
function standMensaStart() {
  const h = heuteIso();
  if (!h) return null;
  const laufend = montagVon(h);
  const d = zustand.gezeichneteDaten;
  const tag = d?.start || d?.tag?.datum;  // Woche/Essen: erster Tag; Tag/Heute: der angezeigte Tag
  const angezeigt = tag ? montagVon(tag) : null;
  return angezeigt && angezeigt > laufend ? angezeigt : laufend;
}
document.getElementById("stand-mensa").replaceChildren(mensaBereich("stand-mensa", standMensaStart));

standNeu.append(icon("aktualisieren"));
standNeu.addEventListener("click", allesAbrufen);
abrufRegistrieren(standWrap, standKopfZeigen);
standKnopf.addEventListener("click", () => {
  if (standHoverOffen) return standOeffnen(false);  // Klick am vorläufig geöffneten Fenster hält es fest
  if (standInfo.classList.contains("offen")) standSchliessen(); else standOeffnen(false);
});
const mausStelle = { x: null, y: null };  // zuletzt gemeldete Bewegung; beim echten Betreten kommt sie erst nach pointerenter
document.addEventListener("pointermove", (e) => { mausStelle.x = e.clientX; mausStelle.y = e.clientY; }, { capture: true, passive: true });
standKnopf.addEventListener("pointerenter", (ereignis) => {
  // Ohne Bewegung hat sich nur die Seite unter der ruhenden Maus neu gezeichnet: Dann bleibt das Fenster zu und verdeckt nichts.
  if (ereignis.clientX === mausStelle.x && ereignis.clientY === mausStelle.y) return;
  if (ereignis.pointerType === "mouse" && !standInfo.classList.contains("offen")) standOeffnen(true);
});
standWrap.addEventListener("pointerleave", (ereignis) => {
  if (ereignis.pointerType === "mouse" && standHoverOffen) standSchliessen();
});
document.addEventListener("click", (ereignis) => {
  if (!standWrap.contains(ereignis.target)) standSchliessen();
});
document.addEventListener("keydown", (ereignis) => {
  if (ereignis.key === "Escape" && standInfo.classList.contains("offen")) {
    standSchliessen();
    standKnopf.focus();
  }
});

// ---------- Bausteine ----------
function kuerzelKlasse(e) {
  if (e.auftrag && e.wartet !== "angehalten") return "k-laeuft";
  if (e.hinweis_art === "essen_fehlt") return "k-fehlt";
  if (e.hinweis_art && e.status !== "unbekannt") return "k-klaeren";
  return ESSEN_KLASSE[e.status] || "k-unbekannt";
}
// Ein Zeichen je Kind für alles (Entscheidung des Nutzers vom 26.12.2026): Farbe oder Foto wie in Essen sagen, wer es ist, die Plakette, wie es um
// das Essen steht. Den Status nennt immer auch der Knopf oder der Text daneben.
function kindZeichen(tag, kind) {
  const kinder = essenKinder(tag);
  const klasse = kuerzelKlasse(kind.essen);
  const anfang = kind.name.slice(0, 1).toUpperCase();
  const kreis = el("span", { class: `kreis farbe-${zeichenModul?.farbeVon(kinder, kinder.indexOf(kind)) || "grau"}` });
  if (kind.foto) {
    const bild = el("img", { src: kind.foto, alt: "", draggable: "false" });
    bild.addEventListener("error", () => { kreis.classList.remove("mit-foto"); kreis.replaceChildren(anfang); });  // z. B. offline
    kreis.classList.add("mit-foto");
    kreis.append(bild);
  } else kreis.append(anfang);
  return el("span", { class: `bestellung marke ${klasse}`, "aria-hidden": "true" }, kreis,
    ESSEN_PLAKETTE[klasse] ? el("span", { class: "plakette" }, ESSEN_PLAKETTE[klasse]) : null);
}
// Kleine Essenszeichen der Wochenzeile am Handy: ein gemeinsamer Knopf (volle Berührungsfläche) öffnet das Essen des Tages
// mit dem ausgeschriebenen Status je Kind; von dort geht es zu den Details eines Kindes.
// Kinder, deren Essen über MensaMax läuft (Profil → Kinder und Erwachsene); für die anderen gibt es keine Essensanzeige.
const essenKinder = (tag) => tag.kinder.filter((k) => k.essen_aktiv !== false);
function kuerzelMini(tag) {
  return el("button", { type: "button", class: "kuerzel-mini", "aria-haspopup": "dialog", "data-datum": tag.datum, "data-fokus": `essen-tag-${tag.datum}`,
    "aria-label": `Essen am ${tag.titel}: ${essenKinder(tag).map((k) => `${k.name} ${k.essen.text}`).join(", ")}. Details öffnen`,
    onclick: (ev) => essenTagDetails(tag, ev.currentTarget) },
  essenKinder(tag).map((k) => kindZeichen(tag, k)));
}
function kuerzelKnopf(kind, tag) {
  const e = kind.essen;
  const name = `${kind.name}, ${tag.titel}: ${e.text}${e.hinweis ? `, ${e.hinweis}` : ""}. Details öffnen`;
  return el("button", {
    type: "button", class: "kuerzel", "aria-label": name, title: `${kind.name}: ${e.text}`,
    "aria-haspopup": "dialog", "data-fokus": `essen-details-${kind.id}-${tag.datum}`, onclick: (ev) => essenDetails(kind, tag, ev.currentTarget),
  }, kindZeichen(tag, kind));
}

function kuerzelReihe(tag) {
  if (!essenKinder(tag).length) return null;
  return el("span", { class: "kuerzel-reihe", role: "group", "aria-label": `Essen am ${tag.titel}` },
    essenKinder(tag).map((k) => kuerzelKnopf(k, tag)));
}

// Ein Hinweis „Mittagessen prüfen“ bietet das erneute Lesen genau dieses Kindes und dieser Woche an (nur Eltern, Lesebetrieb);
// nicht, solange ein Essensauftrag noch geklärt wird (dann steht der Stand schon als „wird geklärt“ da).
function essenNeuAbrufen(tag, kind) {
  if (!kind || kind.essen.in_bearbeitung) return null;
  return mensaEinzel({ kind: kind.id, kindName: kind.name, datum: tag.datum,
    bedarf: kind.essen.status === "unbekannt" || kind.essen.hinweis_art === "mittagessen_pruefen" });
}

// Gemeinsamer Hinweis mehrerer Kinder: ein Knopf liest die Woche für alle (Wunsch des Nutzers vom 14.12.2026), nicht einer je Kind.
function essenNeuAbrufenGruppe(tag, gruppe) {
  const kinder = gruppe.map((x) => tag.kinder.find((k) => k.id === x.kind)).filter((k) => k && !k.essen.in_bearbeitung);
  if (kinder.length < 2) return kinder.map((k) => essenNeuAbrufen(tag, k));
  return [mensaEinzel({ kind: null, kindName: namenListe(kinder.map((k) => k.name)), datum: tag.datum, bedarf: true })];
}

// Rückmeldung eines Einzelabrufs am angeklickten Kind und Tag, auch wenn der Hinweis „Mittagessen prüfen“ inzwischen weg ist
// (der Wert ist bekannt): Das Ergebnis steht dann weiter an diesem Tag, nicht nur beim Datenstand.
let mensaEinzelZiel = null;  // {kind, datum, woche} des zuletzt angeklickten „Neu abrufen“
function mensaErgebnisFuer(tag) {
  const z = mensaEinzelZiel, s = mensaStatus;
  if (!z || z.datum !== tag.datum || !s || s.zustand === "laeuft" || !s.text) return null;
  if ((s.kind ?? null) !== z.kind || s.woche !== z.woche || (s.wochen || []).length !== 1) return null;
  // Ohne Kind (gemeinsamer Knopf) gilt der Abruf für alle Kinder des Tages.
  const kinder = z.kind ? tag.kinder.filter((k) => k.id === z.kind) : essenKinder(tag);
  if (!kinder.length || tag.hinweise.some((h) => kinder.some((k) => k.id === h.kind) && h.art === "mittagessen_pruefen")) return null;  // dort steht der Knopf selbst
  return { kinder, text: s.text, fehler: s.zustand === "fehler" };
}

// Gleiche Hinweise mehrerer Kinder (gleicher Text, gleicher Grund, gleiche Aktion) stehen einmal, mit allen Namen: Wer beide Kinder
// zur selben Zeit abholt, sieht „Flynn & Rune · 15:30 Abholung offen“ nur einmal statt je Kind.
function hinweisGruppen(tag) {
  const gruppen = new Map();
  for (const h of tag.hinweise) {
    const { kind, ...aktion } = h.aktion || {};
    const schluessel = JSON.stringify([h.art, h.text, h.detail, h.vorlaeufig || false, aktion, h.essen || null]);
    if (!gruppen.has(schluessel)) gruppen.set(schluessel, []);
    gruppen.get(schluessel).push(h);
  }
  return [...gruppen.values()];
}

// essenAktionen: Knöpfe zum Abrufen, Bestellen und Abbestellen am Hinweis; „Tag bearbeiten“ hat dafür eigene.
function hinweisListe(tag, kompakt = false, { essenAktionen = true } = {}) {
  const ergebnis = essenAktionen ? mensaErgebnisFuer(tag) : null;
  if (!tag.hinweise.length && !ergebnis) return null;
  return el("ul", { class: "hinweise", "aria-label": hinweisTitel(tag) },
    ergebnis ? abrufErgebnisZeile(ergebnis) : null,
    hinweisGruppen(tag).map((gruppe) => hinweisZeile(tag, gruppe, { kompakt, essenAktionen })));
}
function abrufErgebnisZeile(ergebnis) {
  return el("li", { class: "hinweis", "data-kind": ergebnis.kinder.map((k) => k.id).join(" "), role: "status" },
    el("strong", {}, `${namenListe(ergebnis.kinder.map((k) => k.name))} · Essen neu abgerufen`),
    el("span", { class: ergebnis.fehler ? "problem" : null }, ergebnis.text));
}
function hinweisZeile(tag, gruppe, { kompakt = false, essenAktionen = true } = {}) {
  const h = gruppe[0];
  return el("li", { class: "hinweis", "data-kind": gruppe.map((x) => x.kind).join(" ") },
    el("strong", {}, `${hinweisNamen(tag, gruppe)} · ${h.text}`),
    // Die Woche zeigt kein Detail; ein Grund aus veraltetem Kalender bleibt trotzdem als vorläufig erkennbar.
    kompakt && h.vorlaeufig ? el("span", { class: "vorlaeufig" }, "Vorläufig: Kalender veraltet") : null,
    ...(kompakt ? [] : hinweisInhalt(tag, gruppe, { essenAktionen })),
    ...(essenAktionen && h.art === "mittagessen_pruefen" ? essenNeuAbrufenGruppe(tag, gruppe) : []));
}
function hinweisNamen(tag, gruppe) {
  return namenListe(gruppe.map((x) => tag.kinder.find((k) => k.id === x.kind)?.name));
}
// Grund, Frist und Aktion eines Hinweises.
function hinweisInhalt(tag, gruppe, { essenAktionen = true } = {}) {
  const h = gruppe[0];
  const eigene = persoenlicheAnsicht() ? zustand.person?.id : null;
  // „Wer übernimmt?“ öffnet ein kleines Fenster für alle Kinder der Gruppe; die eigene Person ist schon gewählt.
  const aktion = h.aktion ? { ...h.aktion, ...(h.aktion.art === "zustaendigkeit" && eigene ? { person: eigene } : {}) } : null;
  return [
    el("span", {}, [h.detail, h.essen?.frist].filter(Boolean).join(" ")),
    aktion ? el("a", { class: "nav-btn ghost hinweis-aktion", href: `#/organisieren/ausnahmen?${new URLSearchParams(aktion)}`,
      "data-fokus": `hinweis-${aktion.art}-${aktion.datum}-${aktion.feld || ""}-${aktion.kind}`,
      onclick: aktion.art !== "zustaendigkeit" ? null : (ereignis) => {
        if (ereignis.ctrlKey || ereignis.metaKey || ereignis.shiftKey) return;  // neuer Tab: das volle Formular in „Ausnahmen“
        ereignis.preventDefault();
        werUebernimmt(tag, gruppe, aktion);
      } },
      aktion.art === "zustaendigkeit" ? "Wer übernimmt?" : "Ausnahme eintragen") : null,
    essenAktionen ? hinweisEssenKnopf(tag, gruppe) : null].filter(Boolean);
}
const essenStandUnbekannt = (tag, h) => h.art === "mittagessen_pruefen"
  && ((essen) => essen?.status === "unbekannt" && !essen.auftrag)(tag.kinder.find((k) => k.id === h.kind)?.essen);  // ein laufender Auftrag nennt sich selbst
// Bestellen oder Abbestellen gleich am Hinweis, mit der üblichen Vorschau. Nach Ablauf der Frist kein Knopf, der Text nennt sie.
function hinweisEssenKnopf(tag, gruppe) {
  const { essen } = gruppe[0];
  if (!essen || essen.vorbei) return null;
  const kinder = gruppe.map((x) => tag.kinder.find((k) => k.id === x.kind)).filter(Boolean);
  if (!kinder.length || !kinder.every((k) => essenAktion(k).aktion === essen.aktion)) return null;
  const knoepfe = essenSchnellKnoepfe(tag, kinder, { fokusPraefix: `hinweis-essen-${tag.datum}`, zusatz: ` am ${tag.titel}` });
  return knoepfe.length ? el("div", { class: "actions links" }, knoepfe) : null;
}
// Bei mehreren Kindern gilt der älteste Stand.
function hinweisQuelle(gruppe) {
  const quellen = gruppe.map((x) => x.quelle).filter((q) => q?.abgerufen).sort((a, b) => a.abgerufen.localeCompare(b.abgerufen));
  return quellen.length ? el("span", { class: "small muted hinweis-quelle" }, `${quellen[0].name} · Stand ${standText(quellen[0].abgerufen)}`) : null;
}

// ---------- Hinweise oben in „Tag“ (Auftrag des Nutzers vom 23.12.2026) ----------
// Alles, was heute und in den nächsten sieben Tagen zu klären ist, nach Tagen geordnet. Nur bei „Heute“; andere Tage zeigen ihre eigenen
// Punkte wie bisher. Was hier steht, wiederholt sich darunter nicht. Ohne Hinweis erscheint nichts, auch keine Entwarnung.
// Damit Aufgaben und Abholung ohne Scrollen sichtbar bleiben, ist ein Hinweis eine Zeile zum Aufklappen; nur heutige sind gleich offen.
const FEED_KURZ = 2;  // so viele Zeilen stehen immer da (heutige und morgige immer alle), der Rest auf Wunsch
let feedAlles = false;
const feedOffen = new Map();  // Schlüssel der Zeile → auf- oder zugeklappt, damit ein Neuzeichnen die Wahl behält
function feedTage(daten) {
  if (!daten.tag?.ist_heute || !Array.isArray(daten.feed)) return [];
  return daten.feed.filter((t) => t.datum >= daten.heute);
}
function feedWann(datum, heute) {
  return datum === heute ? "Heute" : datum === plusTage(heute, 1) ? "Morgen" : `${wochentagKurz(datum)}, ${datumKurz(datum)}`;
}
function feedZeilen(tage) {
  const zeilen = [];
  const unbekannt = new Map();  // gleicher unbekannter Bestellstand mehrerer Tage einer Woche: eine Zeile, ein Abruf
  for (const tag of tage) {
    const ergebnis = mensaErgebnisFuer(tag);
    if (ergebnis) zeilen.push({ tage: [tag], ergebnis });
    const offen = tag.hinweise.filter((h) => essenStandUnbekannt(tag, h));
    for (const gruppe of hinweisGruppen({ hinweise: tag.hinweise.filter((h) => !offen.includes(h)) })) zeilen.push({ tage: [tag], gruppe });
    if (!offen.length) continue;
    const schluessel = JSON.stringify([montagVon(tag.datum), offen.map((h) => [h.kind, h.detail])]);
    if (unbekannt.has(schluessel)) { unbekannt.get(schluessel).tage.push(tag); continue; }
    const zeile = { tage: [tag], gruppe: offen, unbekannt: true };
    unbekannt.set(schluessel, zeile);
    zeilen.push(zeile);
  }
  return zeilen;
}
function feedZeile({ tage, gruppe, ergebnis, unbekannt }, heute) {
  if (ergebnis) return abrufErgebnisZeile(ergebnis);
  const tag = tage[0], h = gruppe[0];
  const schluessel = JSON.stringify([tag.datum, h.art, h.text, gruppe.map((x) => x.kind)]);
  const gruende = new Set(gruppe.map((x) => x.detail));
  const inhaltTeile = unbekannt
    ? [...(gruende.size === 1 ? [h.detail] : gruppe.map((x) => `${hinweisNamen(tag, [x])}: ${x.detail}`)).map((t) => el("span", {}, t)),
      ...essenNeuAbrufenGruppe(tag, gruppe)]
    : [...hinweisInhalt(tag, gruppe), ...(h.art === "mittagessen_pruefen" ? essenNeuAbrufenGruppe(tag, gruppe) : [])];
  const details = el("details", { open: feedOffen.get(schluessel) ?? tag.datum === heute },
    el("summary", { "data-fokus": `feed-${schluessel}` },
      el("strong", {}, `${namenListe(tage.map((t) => feedWann(t.datum, heute)))} · ${hinweisNamen(tag, gruppe)} · ${unbekannt ? "Bestellstand unbekannt" : h.text}`)),
    el("div", {}, inhaltTeile, hinweisQuelle(gruppe)));
  details.addEventListener("toggle", () => feedOffen.set(schluessel, details.open));
  return el("li", { class: "hinweis", "data-kind": gruppe.map((x) => x.kind).join(" ") }, details);
}
function hinweisFeed(daten) {
  const zeilen = feedZeilen(feedTage(daten));
  if (!zeilen.length) return null;
  // Punkte von morgen nie ausblenden: Die Karte „Morgen“ darunter wiederholt sie nicht und wirkte sonst geregelt.
  const immer = Math.max(FEED_KURZ, zeilen.filter((z) => z.tage[0].datum <= plusTage(daten.heute, 1)).length);
  const elemente = zeilen.map((z) => feedZeile(z, daten.heute));
  const weitere = elemente.slice(immer);
  const knopf = weitere.length ? el("button", { type: "button", class: "ghost klein", "data-fokus": "feed-weitere", onclick: () => {
    feedAlles = !feedAlles;
    zeigen();
  } }) : null;
  const zeigen = () => {
    for (const li of weitere) li.hidden = !feedAlles;
    if (!knopf) return;
    knopf.setAttribute("aria-expanded", String(feedAlles));
    knopf.textContent = feedAlles ? "Weniger" : `${weitere.length} weitere`;
    knopf.setAttribute("aria-label", feedAlles ? "Weniger Hinweise anzeigen" : `${weitere.length} weitere Hinweise anzeigen`);
  };
  zeigen();
  return el("section", { class: "panel hinweis-feed", "aria-labelledby": "feed-titel" },
    el("div", { class: "feed-kopf" }, el("h2", { id: "feed-titel" }, "Hinweise"), knopf),
    el("ul", { class: "hinweise", "aria-labelledby": "feed-titel" }, elemente));
}

function kalenderstandUnklar(tag) {
  return tag.kalender.some((k) => k.stand !== "aktuell");
}

function tagStandUnklar(tag) {
  return kalenderstandUnklar(tag) || tag.kinder.some((k) => !k.plan_bekannt || (k.essen.status === "unbekannt" && !k.essen.auftrag));
}
// Ein laufender Auftrag ist kein unklarer Stand und nichts zu klären, aber auch noch nicht „geregelt“. Steht die Reihe der eingereihten
// Bestellungen, muss jemand in „Essen“ fortsetzen oder abbrechen: Das ist zu klären.
const laeuftVonSelbst = (essen) => Boolean(essen?.auftrag) && essen.wartet !== "angehalten";
const tagInArbeit = (tag) => tag.kinder.some((k) => k.essen.auftrag);
const zuKlaeren = (tag) => tag.hinweise.filter((h) => h.art !== "mittagessen_pruefen" || !laeuftVonSelbst(tag.kinder.find((k) => k.id === h.kind)?.essen));
const hinweisTitel = (tag) => (zuKlaeren(tag).length || !tagInArbeit(tag) ? "Zu klären" : "Hinweise");

// anzeige: zwei Zeilen statt des Datums im Feld („Mittwoch“, „9. Dezember“ oder „KW 49“, „30.11. bis 06.12.“). Das Datumsfeld bleibt darunter bedienbar.
function datumWahl(wert, beschriftung, ziel, anzeige) {
  const feld = el("input", {
    type: "date", class: "datum-wahl", value: wert, min: ERSTES_DATUM, max: LETZTES_DATUM, "aria-label": beschriftung,
  });
  feld.addEventListener("change", () => {
    if (/^\d{4}-\d{2}-\d{2}$/.test(feld.value) && feld.value >= ERSTES_DATUM && feld.value <= LETZTES_DATUM) {
      location.hash = ziel(feld.value);
    }
  });
  const huelle = el("span", { class: "datum-huelle" });
  const anzeigeId = `datum-anzeige-${++datumAnzeigeZaehler}`;
  feld.setAttribute("aria-describedby", anzeigeId);
  const kalenderOeffnen = () => { try { feld.showPicker?.(); } catch { /* Browser ohne Auswahlfenster: Eingabe im Feld */ } };
  feld.addEventListener("click", kalenderOeffnen);
  feld.addEventListener("keydown", (ereignis) => {
    if (ereignis.key === "Enter" || ereignis.key === " ") { ereignis.preventDefault(); kalenderOeffnen(); return; }
    // Tippen, Rücktaste oder Entf: das Feld selbst zeigen, damit die Eingabe zu sehen ist (auch ohne Kalenderfenster).
    if (/^\d$/.test(ereignis.key) || ereignis.key === "Backspace" || ereignis.key === "Delete") huelle.classList.add("tippt");
  });
  feld.addEventListener("blur", () => huelle.classList.remove("tippt"));
  huelle.append(feld, el("span", { class: "datum-anzeige", id: anzeigeId, "aria-hidden": "true" }, el("strong", {}, anzeige[0]), " ", el("small", {}, anzeige[1])));
  return huelle;
}
let datumAnzeigeZaehler = 0;

// ---------- Bewegungen ----------
// Kurze Bewegungen nach einer Bedienung (Auftrag des Nutzers vom 22.12.2026, DESIGN.md „Bewegungen“). Der neue Stand steht immer sofort da, die Bewegung
// liegt nur darüber. Automatisches Aktualisieren löst nie eine aus: Jede beginnt mit einem Klick, der sich Ausgangslage und Ziel merkt, und verfällt nach
// kurzer Zeit oder wenn eine andere Ansicht erscheint. Bei „Bewegung reduzieren“ wird höchstens überblendet.
const REITER_GRUPPEN = ".unter-reiter, .handy-nav";
const REITER_AKTIV = '[aria-current="page"], input:checked + span';
const REITER_DAUER = 380, BEWEGUNG_FRIST = 4000;
let reiterMerker = null;  // { gruppe, von, zeit, start }: Lage der Markierung beim Klick
let reiterLauf = null;  // { merker, ziel, nach, fertig }: die Markierung, die gerade gleitet
let tagMerker = null;  // { ziel, auf, von, zeit }: Woche → Tag (auf) oder zurück

const reiterName = (gruppe) => gruppe.getAttribute("aria-label") || gruppe.className;
const lageIn = (gruppe, ziel) => {
  const g = gruppe.getBoundingClientRect(), z = ziel.getBoundingClientRect();
  return { x: z.left - g.left - gruppe.clientLeft, y: z.top - g.top - gruppe.clientTop, b: z.width, h: z.height };
};
function reiterMerken(gruppe) {
  const aktiv = gruppe.querySelector(REITER_AKTIV);
  reiterMerker = aktiv && !wenigBewegung.matches ? { gruppe: reiterName(gruppe), von: lageIn(gruppe, aktiv), zeit: Date.now(), start: null } : null;
}
// Die Markierung gleitet vom alten zum neuen Reiter. Wird die Ansicht dabei noch einmal gezeichnet, läuft sie an derselben Stelle weiter.
// Bleibt die Gruppe stehen (Handy-Navigation), gleitet dieselbe Markierung weiter. Sonst endet die alte zuerst, damit das Ziel seine Farbe wieder zeigt.
function reiterGleiten(gruppe) {
  const m = reiterMerker;
  if (!m || !gruppe.isConnected || reiterName(gruppe) !== m.gruppe) return;
  const ziel = gruppe.querySelector(REITER_AKTIV);
  if (!ziel || !ziel.animate) return;
  const nach = lageIn(gruppe, ziel), vergangen = m.start === null ? 0 : performance.now() - m.start;
  if (Date.now() - m.zeit > BEWEGUNG_FRIST || vergangen >= REITER_DAUER) { reiterMerker = null; return; }
  if (Math.abs(nach.x - m.von.x) < 1 && Math.abs(nach.y - m.von.y) < 1) return;  // noch der alte Reiter
  if (reiterLauf?.merker === m && reiterLauf.ziel === ziel && Math.abs(reiterLauf.nach.x - nach.x) < 1 && Math.abs(reiterLauf.nach.y - nach.y) < 1) return;
  reiterLauf?.fertig();
  m.start ??= performance.now();
  const stil = getComputedStyle(ziel);
  const marke = el("span", { class: "gleiter", "aria-hidden": "true" });
  Object.assign(marke.style, { left: `${nach.x}px`, top: `${nach.y}px`, width: `${nach.b}px`, height: `${nach.h}px`,
    backgroundColor: stil.backgroundColor, boxShadow: stil.boxShadow, borderRadius: stil.borderRadius });
  gruppe.append(marke);
  ziel.classList.add("ankommend");
  const lauf = marke.animate([{ transform: `translate(${m.von.x - nach.x}px, ${m.von.y - nach.y}px)`, width: `${m.von.b}px` },
    { transform: "none", width: `${nach.b}px` }], { duration: REITER_DAUER, easing: "cubic-bezier(0.3, 1.4, 0.5, 1)" });
  lauf.currentTime = vergangen;
  const dieser = reiterLauf = { merker: m, ziel, nach, fertig: () => {
    if (reiterLauf !== dieser) return;
    reiterLauf = null;
    marke.remove();
    ziel.classList.remove("ankommend");
  } };
  const fertig = dieser.fertig;
  lauf.finished.then(fertig, fertig);
}
// Nach dem Zeichnen: Der Aufrufer hängt die Gruppe erst nach dieser Funktion in die Seite, deshalb im nächsten Mikroschritt.
const reiterSpaeter = (gruppe) => { if (reiterMerker) queueMicrotask(() => reiterGleiten(gruppe)); return gruppe; };

// Woche → Tag: Ein leerer Rahmen wächst aus der Zeile und gibt den Tag frei. Tag → Woche: Er schrumpft auf die Zeile zurück.
const TAG_FLAECHE = ".handy-wischflaeche, .mit-kalender > :last-child";
function tagWechselMerken(link, ziel) {
  tagMerker = null;
  const zeile = link?.closest(".handy-wochenzeile, .woche > .tag");
  const flaeche = zeile || inhalt.querySelector(TAG_FLAECHE);
  if (flaeche) tagMerker = { ziel, auf: Boolean(zeile), von: flaeche.getBoundingClientRect(), zeit: Date.now() };
}
function tagWechselHolen(auf) {
  const m = tagMerker;
  if (!m || m.ziel !== location.hash || m.auf !== auf) return null;  // gehört zu einer anderen Ansicht; der nächste Klick ersetzt den Merker
  tagMerker = null;
  return Date.now() - m.zeit > BEWEGUNG_FRIST ? null : m.von;
}
// Der Rahmen liegt ohne Klickziel über der Ansicht. Der Inhalt darunter steht sofort an seinem Platz und ist bedienbar.
// Er gehört nur zu dieser Ansicht: Beim nächsten Wechsel verschwindet er sofort, statt über der neuen Ansicht zu Ende zu laufen.
const rahmenBeenden = () => { for (const rahmen of document.querySelectorAll(".tag-rahmen")) rahmen.remove(); };
window.addEventListener("hashchange", rahmenBeenden);
function rahmenBewegen(von, nach, schluss) {
  const rahmen = el("div", { class: "tag-rahmen", "aria-hidden": "true" });
  if (!rahmen.animate) return;
  document.body.append(rahmen);
  const lage = (q) => ({ left: `${q.left}px`, top: `${q.top}px`, width: `${q.width}px`, height: `${Math.max(0, Math.min(q.height, document.documentElement.clientHeight - q.top))}px` });
  const lauf = rahmen.animate([{ ...lage(von), opacity: 0.9 }, { ...lage(nach), opacity: schluss, offset: 0.75 }, { ...lage(nach), opacity: 0 }],
    { duration: 320, easing: "cubic-bezier(0.2, 0.8, 0.2, 1)" });
  const fertig = () => rahmen.remove();
  lauf.finished.then(fertig, fertig);
}
// Eine neue Ansicht beginnt oben: Gescrollt wird erst nach dem Zeichnen, deshalb wird das Ziel im nächsten Mikroschritt gemessen.
function tagAufklappen() {
  const von = tagWechselHolen(true), flaeche = von && inhalt.querySelector(TAG_FLAECHE);
  if (!flaeche?.animate) return;
  if (wenigBewegung.matches) { flaeche.animate([{ opacity: 0 }, { opacity: 1 }], 140); return; }
  queueMicrotask(() => { if (flaeche.isConnected) rahmenBewegen(von, flaeche.getBoundingClientRect(), 0.35); });  // wird beim Wachsen durchsichtig und gibt den Tag frei
}
function tagZuklappen(datum) {
  const von = tagWechselHolen(false);
  const zeile = von && inhalt.querySelector(`:is(.handy-wochenzeile, .woche > .tag) a[href="#/tag/${datum}"]`)?.closest("li");
  if (!zeile?.animate) return;
  if (wenigBewegung.matches) { inhalt.querySelector(TAG_FLAECHE)?.animate([{ opacity: 0 }, { opacity: 1 }], 140); return; }
  queueMicrotask(() => {
    if (!zeile.isConnected) return;
    const r = zeile.getBoundingClientRect(), unten = hatFlaeche(handyNav) ? handyNav.getBoundingClientRect().top : document.documentElement.clientHeight;
    if (Math.min(r.bottom, unten) - Math.max(r.top, 0) >= 24) rahmenBewegen(von, r, 0.9);  // sonst liegt die Zeile außerhalb des Bildes
  });
}
document.addEventListener("click", (ereignis) => {
  if (ereignis.defaultPrevented || ereignis.button || ereignis.ctrlKey || ereignis.metaKey || ereignis.shiftKey) return;
  const link = ereignis.target.closest?.("a[href^='#/']");
  if (!link) return;
  const gruppe = link.closest(REITER_GRUPPEN);
  if (gruppe) reiterMerken(gruppe); else reiterMerker = null;
  const ziel = link.getAttribute("href");
  tagMerker = null;
  if (link.closest(".handy-wochenzeile, .woche > .tag") || (gruppe && ziel.startsWith("#/woche/") && ["heute", "tag"].includes(zustand.ansicht?.ansicht))) {
    tagWechselMerken(link, ziel);
  }
});

// Am Handy lassen sich Fenster am Kopf nach unten wegziehen. Das schließt wie Escape: Ein Fenster, das gerade etwas speichert, bleibt offen.
function dialogWegziehen(dialog, zustaendig = () => true) {
  let zug = null;
  const loslassen = () => { dialog.classList.remove("gezogen"); dialog.style.removeProperty("translate"); };
  dialog.addEventListener("pointerdown", (e) => {
    if (zug || !e.isPrimary || e.button || !handyBreite.matches || !zustaendig() || zustand.rolle === "familie" || e.target.closest("button, a, input")
      || !e.target.closest(".dialog-head, .kopf") || e.target.closest("dialog") !== dialog) return;
    zug = { id: e.pointerId, y: e.clientY, zeit: e.timeStamp };
    dialog.setPointerCapture(e.pointerId);
  });
  dialog.addEventListener("pointermove", (e) => {
    if (!zug || e.pointerId !== zug.id || wenigBewegung.matches) return;
    dialog.classList.add("gezogen");  // folgt dem Finger ohne Übergang
    dialog.style.translate = `0 ${Math.max(0, e.clientY - zug.y)}px`;
  });
  const ende = (e) => {
    if (!zug || e.pointerId !== zug.id) return;
    const weg = e.clientY - zug.y, tempo = weg / Math.max(1, e.timeStamp - zug.zeit);
    zug = null;
    const schliessen = e.type === "pointerup" && (weg > 110 || (weg > 30 && tempo > 0.5));
    // Erst nach dem Loslassen: Eine Rückfrage, die schon während pointerup aufgeht, schlösse der Browser gleich wieder (Klick daneben, closedby="any").
    setTimeout(() => {
      if (schliessen && dialog.open) dialogAbbrechen(dialog);
      loslassen();  // geschlossen gleitet es von hier aus hinaus, offen zurück an seinen Platz
    });
  };
  dialog.addEventListener("pointerup", ende);
  dialog.addEventListener("pointercancel", ende);
  dialog.addEventListener("close", () => { zug = null; loslassen(); });
}

// Einheitliche Unter-Reiter für alle Bereiche: immer oben links, gleiche Form, springt nicht.
function unterReiter(beschriftung, eintraege, aktiv) {
  return reiterSpaeter(el("nav", { class: "unter-reiter", "aria-label": beschriftung },
    eintraege.map(([wert, text, href]) => el("a", { href, class: "umschalter-option",
      "aria-current": aktiv === wert ? "page" : null }, text))));
}

// Rücksprung in der flachen Kopfzeile am Handy: nur der Pfeil, das Ziel nennt sein zugänglicher Name.
const zurueckPfeil = (href, ziel) => el("a", { class: "handy-pfeil handy-zurueck", href, "aria-label": `Zurück zu ${ziel}`, title: `Zurück zu ${ziel}` }, icon("links"));

function ansichtUmschalter(aktiv, datum, heute) {
  return unterReiter("Tag oder Woche", [
    ["tag", "Tag", datum === heute ? "#/heute" : `#/tag/${begrenzterTag(datum)}`],
    ["woche", "Woche", `#/woche/${datum}`],
  ], aktiv);
}

// Kita, Schule und Hort heißen in der Oberfläche einheitlich „Betreuung“ (Wunsch des Nutzers vom 09.12.2026).
const BETREUUNG = "Betreuung";
const RHYTHMUS_PFAD = "#/profil/einstellungen/wochenrhythmus";
function organisierenTabs(aktiv) {
  const reiter = [["essen", "Essen", essenBereichPfad()]];
  if (alltagErlaubt()) reiter.push(["ausnahmen", "Ausnahmen", ausnahmenBereichPfad()]);
  return unterReiter("Organisieren", reiter, aktiv);
}

// Ziel außerhalb des erlaubten Bereichs (aktiv = false): kein Link, sondern ein abgeblendeter Platzhalter mit gleichem Namen.
function navKnopf(href, text, richtung, beschriftung, aktiv = true) {
  if (!aktiv) {
    return el("span", { class: "nav-btn ghost pfeil", "aria-disabled": "true", role: "link", "aria-label": beschriftung },
      richtung === "links" ? icon("links") : null, el("span", {}, text), richtung === "rechts" ? icon("rechts") : null);
  }
  return el("a", { class: "nav-btn ghost pfeil", href, "aria-label": beschriftung },
    richtung === "links" ? icon("links") : null,
    el("span", {}, text),
    richtung === "rechts" ? icon("rechts") : null);
}

// ---------- Datumswahl für persönliche Handyansichten ----------
const handyDatumFormat = new Intl.DateTimeFormat("de-DE", {
  weekday: "short", day: "numeric", month: "short", timeZone: "UTC",
});
const handyMonatFormat = new Intl.DateTimeFormat("de-DE", { month: "long", year: "numeric", timeZone: "UTC" });
const datumUTC = (iso) => new Date(`${iso}T00:00:00Z`);
const tagPfad = (datum, heute) => datum === heute ? "#/heute" : `#/tag/${datum}`;
// Karussell beim Wischen (Entscheidung des Nutzers vom 25.12.2026): Tage, Wochen und Monate liegen wie die Seiten eines Würfels, der Nachbar
// dreht sich schon beim Ziehen mit herein. Er ist nur ein Bild: nicht bedienbar, nicht vorgelesen und ohne Kennungen. Maße wie in bestellung/wischen.js.
const NACHBAR_ABSTAND = 12;
const NACHBAR_WINKEL = 90;  // Grad zwischen zwei Seiten: 90 ist ein Würfel
const NACHBAR_SICHT = 2.6;  // Abstand des Blicks in Breiten: kleiner wirkt räumlicher
const NACHBAR_KENNUNGEN = ["id", "for", "name", "aria-controls", "aria-describedby", "aria-labelledby", "data-fokus", "data-datum", "data-merker"];
function alsBild(element) {
  for (const teil of [element, ...element.querySelectorAll("*")]) for (const name of NACHBAR_KENNUNGEN) teil.removeAttribute(name);
  return element;
}
// bauen(richtung) liefert den Inhalt des Nachbarn; oben() die Verschiebung nach unten, wenn die neue Ansicht wieder ganz oben beginnt.
function karussell(flaeche, bauen, oben = () => 0) {
  const nachbarn = new Map();  // Richtung (1 weiter, -1 zurück) → Element
  let gezeigt = 0;  // wie weit der Würfel gedreht ist, in Seiten: 0 das Gezeigte vorn, -1 der nächste, 1 der vorherige
  let meldung = null;
  let mitte = 0;  // Höhe des Blicks im gemeinsamen Rahmen, solange ein Nachbar hängt
  const teile = () => [flaeche, ...nachbarn.values()];
  const weite = () => flaeche.offsetWidth + NACHBAR_ABSTAND;
  function zeigen(richtung) {
    if (nachbarn.has(richtung)) return;
    const nachbar = el("div", { class: "wisch-nachbar", inert: true, "aria-hidden": "true" }, bauen(richtung));
    nachbarn.set(richtung, nachbar);
    flaeche.after(nachbar);  // erst einhängen, dann messen: Der Nachbar macht den gemeinsamen Rahmen zum Bezugspunkt (app.css)
    Object.assign(nachbar.style, { left: `${flaeche.offsetLeft}px`, top: `${flaeche.offsetTop + oben()}px`, width: `${flaeche.offsetWidth}px` });
    // Beide drehen sich um dieselbe senkrechte Achse; der Blick geht auf die Mitte des sichtbaren Teils, auch bei langen oder gescrollten Tagen.
    if (nachbarn.size === 1) {
      const { top, bottom } = flaeche.getBoundingClientRect();
      mitte = flaeche.offsetTop + (Math.max(top, 0) + Math.min(bottom, window.innerHeight)) / 2 - top;
    }
    for (const teil of [flaeche, nachbar]) teil.style.transformOrigin = `50% ${mitte - teil.offsetTop}px`;
  }
  // Lage auf dem Würfel: 0 vorn, 1 und -1 eine Seite weiter (dort ist sie nicht mehr zu sehen). Immer dieselben Schritte, damit der Browser
  // dazwischen dreht. Die Kante zwischen zwei Seiten steht am weitesten vor: Um so viel rückt der Würfel nach hinten, sonst ragte er über den Kopf.
  function lage(anteil) {
    const radius = weite() / 2 / Math.tan(NACHBAR_WINKEL * Math.PI / 360), weg = Math.min(1, Math.abs(anteil));
    const vorstand = radius / Math.cos(NACHBAR_WINKEL * Math.PI / 360) * Math.cos((0.5 - Math.min(weg, 1 - weg)) * NACHBAR_WINKEL * Math.PI / 180) - radius;
    return {
      transform: `perspective(${Math.round(NACHBAR_SICHT * flaeche.offsetWidth)}px) translateZ(${-radius - vorstand}px) rotateY(${Math.sign(anteil) * weg * NACHBAR_WINKEL}deg) translateZ(${radius}px)`,
      opacity: weg === 1 ? 0 : 1 - 0.45 * weg,
    };
  }
  function folgen(dx) {
    gezeigt = Math.max(-1, Math.min(1, dx / weite()));
    Object.assign(flaeche.style, lage(gezeigt));
    for (const [richtung, nachbar] of nachbarn) Object.assign(nachbar.style, lage(gezeigt + richtung));
  }
  return {
    weite, folgen, zeigen,
    fertig() { for (const teil of teile()) for (const lauf of teil.getAnimations()) lauf.finish(); },
    anhalten() { for (const teil of teile()) for (const lauf of teil.getAnimations()) lauf.cancel(); },
    gleiten(dx, angaben) {
      const von = gezeigt;
      folgen(dx);
      // Auf halbem Weg steht die Kante vorn: Dort bekommt die Bewegung einen eigenen Schritt.
      const halb = Math.sign(von + gezeigt) / 2, offset = (halb - von) / (gezeigt - von);
      const schritte = [{ anteil: von }, ...(offset > 0 && offset < 1 ? [{ anteil: halb, offset }] : []), { anteil: gezeigt }];
      return Promise.allSettled([[0, flaeche], ...nachbarn].map(([richtung, teil]) =>
        teil.animate(schritte.map(({ anteil, ...rest }) => ({ ...lage(anteil + richtung), ...rest })), angaben).finished));
    },
    // Steht der Nachbar vorn und der Abruf dauert, liegt diese Zeile über ihm. Solange er selbst „wird geladen“ sagt, blendet app.css sie aus;
    // kommt sein Inhalt vor der neuen Ansicht an, ist sie da.
    melden(richtung, text) {
      const vorn = nachbarn.get(richtung);
      if (meldung || !vorn) return;
      meldung = el("p", { class: "wisch-laedt", role: "status" }, text);
      vorn.after(meldung);
      meldung.style.top = `${flaeche.offsetTop + oben()}px`;
    },
    weg() {
      for (const nachbar of nachbarn.values()) nachbar.remove();
      meldung?.remove();
      meldung = null;
      nachbarn.clear();
      gezeigt = 0;
      Object.assign(flaeche.style, { transform: "", transformOrigin: "", opacity: "" });
    },
  };
}

// Nachbartage und -wochen liegen kurz im Arbeitsspeicher, damit sie beim Ziehen sofort zu sehen sind. Sie dienen nur dem Bild: Nach dem Wechsel
// zählt allein der frische Abruf. Nach einer Änderung, einer Abmeldung oder zwei Minuten verfallen sie.
const NACHBAR_GILT_MS = 2 * 60 * 1000;
const nachbarPfad = (datum, woche) => `${woche ? "/api/woche" : "/api/tag"}?datum=${datum}`;
const nachbarUnsicher = () => zustand.standUngeprueft || zustand.offlineAnzeige || document.hidden;
function nachbarHolen(pfad) {
  const e = nachbarDaten.get(pfad);
  if (!e || e.sitzung !== zustand.sitzung || Date.now() - e.zeit > NACHBAR_GILT_MS) return null;
  return e;
}
// frisch: neu lesen, auch wenn schon etwas vorliegt; bis zur Antwort bleibt das Vorhandene das Bild, danach oder bei einem Fehler verfällt es.
async function nachbarLaden(datum, woche, frisch = false) {
  const pfad = nachbarPfad(datum, woche);
  const vorhanden = nachbarHolen(pfad);
  if (vorhanden && !frisch) return vorhanden.antwort;
  for (const [alt] of nachbarDaten) if (!nachbarHolen(alt)) nachbarDaten.delete(alt);
  const eintrag = { sitzung: zustand.sitzung, zeit: vorhanden?.zeit ?? Date.now(), daten: vorhanden?.daten ?? null };
  // Inzwischen neu gelesen: Dann zählt die jüngere Antwort, damit auch ein schon gezeigtes Bild sie bekommt. Verfallen: nichts.
  const gilt = (daten) => { const jetzt = nachbarDaten.get(pfad); return jetzt === eintrag ? daten : jetzt?.antwort ?? null; };
  eintrag.antwort = api(pfad).then((daten) => {
    if (!ansichtLesbar(daten, woche) || daten.rolle !== zustand.rolle || (daten.person ?? null) !== (zustand.person?.id ?? null)) throw new Error("passt nicht");
    Object.assign(eintrag, { daten, zeit: Date.now() });
    return gilt(daten);
  }).catch(() => {
    const ersatz = gilt(null);
    if (nachbarDaten.get(pfad) === eintrag) nachbarDaten.delete(pfad);
    return ersatz;  // Den Grund nennt die Ansicht nach dem Wechsel selbst.
  });
  nachbarDaten.set(pfad, eintrag);
  return eintrag.antwort;
}
function nachbarName(datum, woche) {
  const start = montagVon(datum);
  return woche ? `${datumKurz(start)} – ${datumKurz(plusTage(start, 6))}` : handyDatumFormat.format(datumUTC(datum));
}
function nachbarBild(datum, woche) {
  const halter = el("div", {}, el("p", { class: "nachbar-laedt muted" }, `${nachbarName(datum, woche)} wird geladen …`));
  const fuellen = (daten) => {
    if (!daten || nachbarUnsicher()) return;
    daten = mitOffenenAuftraegen(daten);
    halter.replaceChildren(alsBild(woche ? wochenFlaeche(daten, false, null) : tagesFlaeche(daten, false, true)));
  };
  if (nachbarUnsicher()) return halter;
  const da = nachbarHolen(nachbarPfad(datum, woche))?.daten;
  if (da) fuellen(da);
  nachbarLaden(datum, woche).then((daten) => { if (daten !== da) fuellen(daten); });  // auch eine Antwort, die erst beim Ziehen kommt
  return halter;
}

const erlaubtesDatum = (datum) => datum >= ERSTES_DATUM && datum <= LETZTES_DATUM;

// Wischen mit spürbarer Rückmeldung (Wunsch des Nutzers vom 07.12.2026): Der Inhalt folgt dem Finger, mit nachbar(richtung) zusammen mit
// seinem Nachbarn (karussell). Ab der Schwelle (ein Viertel der Breite, höchstens 80 px, oder ein schneller Schwung) rastet der Wechsel
// ein: Der Nachbar gleitet an seinen Platz (ohne Nachbar gleitet der alte Inhalt hinaus und der neue herein) und das Datum oben leuchtet kurz auf. Darunter federt der Inhalt zurück; gibt es in diese Richtung
// nichts mehr (Ende des erlaubten Zeitraums), folgt er nur gebremst und federt immer zurück. Mit „Bewegung reduzieren“ verschiebt
// sich nichts: Nach dem Wechsel blendet der neue Inhalt nur kurz über.
// moeglich(richtung): ob es in diese Richtung weitergeht. einflug: der Inhalt wird an Ort und Stelle neu gefüllt (Monatskalender,
// Tagesleiste) und gleitet deshalb selbst wieder herein; andere Flächen ersetzt die neu gezeichnete Ansicht (wischEinflugHolen).
const wenigBewegung = matchMedia("(prefers-reduced-motion: reduce)");
// { richtung, ziel } des zuletzt eingerasteten Wischens: gilt, bis die Ansicht für genau dieses Ziel fertig gezeichnet ist (auch nach
// einem langsamen Abruf), und verfällt bei jeder anderen Navigation (Codex-Review PR #26).
let wischEinflug = null;
// Schließt ein laufendes Einrasten sofort ab: Wer schon wieder tippt oder wischt, wartet nicht, und der vorige Schritt geht nicht verloren.
let wischEinrasten = null;
document.addEventListener("pointerdown", () => wischEinrasten?.(), true);
let wischNummer = 0;  // jede eingerastete Geste bekommt eine Nummer; nur die jüngste darf noch umschalten
function wischEinflugHolen() {
  return wischEinflug && wischEinflug.ziel === location.hash ? wischEinflug.richtung : 0;
}
function wischHerein(element, richtung) {
  if (!richtung || !element.animate) return;
  element.animate(wenigBewegung.matches
    ? [{ opacity: 0.4 }, { opacity: 1 }]
    : [{ translate: `${richtung * 36}% 0`, opacity: 0 }, { translate: "0 0", opacity: 1 }],
  { duration: wenigBewegung.matches ? 140 : 220, easing: "cubic-bezier(0.2, 0.7, 0.3, 1)" });
}
function wischHinweis(element, richtung) {
  if (!richtung) return;
  element.classList.remove("wisch-hinweis");
  void element.offsetWidth;  // Animation neu starten, wenn das Element bleibt (Monatstitel)
  element.classList.add("wisch-hinweis");
  element.addEventListener("animationend", () => element.classList.remove("wisch-hinweis"), { once: true });
}

function handyWischen(flaeche, weiter, { nurHandy = false, moeglich = () => true, einflug = false, hinweis = null, nachbar = null, oben, laedt } = {}) {
  const reihe = nachbar && flaeche.animate ? karussell(flaeche, nachbar, oben) : null;
  let start, klickSperre = 0, gezogen = false;
  let verlassen = false;  // eingerastet und weitergeblättert: Diese Fläche wird gleich ersetzt und nimmt keine Geste mehr an
  let eigene = 0;  // jüngste Geste auf dieser Fläche: Nur sie räumt den Würfel auf, auch wenn inzwischen auf einer anderen gewischt wird
  const breite = () => flaeche.getBoundingClientRect().width || document.documentElement.clientWidth;
  const setzen = (dx) => {
    if (wenigBewegung.matches) return;
    if (reihe) {
      const richtung = dx < 0 ? 1 : -1;
      if (dx && moeglich(richtung)) reihe.zeigen(richtung);
      reihe.folgen(dx);
      return;
    }
    flaeche.style.translate = dx ? `${dx}px 0` : "";
    flaeche.style.opacity = dx ? String(1 - Math.min(Math.abs(dx) / breite(), 1) * 0.35) : "";
  };
  const zurueckfedern = () => {
    const vorher = reihe ? flaeche.style.transform : flaeche.style.translate;
    if (!gezogen || !vorher) { if (!reihe) setzen(0); gezogen = false; return; }
    if (reihe) {
      gezogen = false;
      const geste = eigene;
      reihe.gleiten(0, { duration: 260, easing: "cubic-bezier(0.3, 1.4, 0.5, 1)" }).then(() => { if (geste === eigene) reihe.weg(); });
      return;
    }
    const opacity = flaeche.style.opacity;
    setzen(0);
    gezogen = false;
    flaeche.animate?.([{ translate: vorher, opacity }, { translate: "0 0", opacity: 1 }],
      { duration: 260, easing: "cubic-bezier(0.3, 1.4, 0.5, 1)" });
  };
  const gebremst = (dx, richtung) => moeglich(richtung) ? dx : Math.sign(dx) * Math.min(Math.abs(dx) * 0.25, 40);
  flaeche.addEventListener("pointerdown", (e) => {
    if (!e.isPrimary && e.pointerType === "touch" && start) {  // ein zweiter Finger will vergrößern, nicht blättern
      start = null;
      zurueckfedern();
      return;
    }
    if (verlassen || vergroessert()) return;  // Der Finger verschiebt den vergrößerten Ausschnitt.
    if (!e.isPrimary || e.pointerType !== "touch" || e.clientX < 20 || e.clientX > document.documentElement.clientWidth - 20) return;
    if (nurHandy && !handyBreite.matches) return;
    klickSperre = 0;
    gezogen = false;
    start = { id: e.pointerId, x: e.clientX, y: e.clientY, zeit: e.timeStamp };
  });
  flaeche.addEventListener("pointermove", (e) => {
    if (start?.id !== e.pointerId) return;
    const dx = e.clientX - start.x, dy = Math.abs(e.clientY - start.y);
    if (!gezogen && Math.abs(dx) > 14 && Math.abs(dx) > 1.4 * dy) {
      flaeche.setPointerCapture(e.pointerId);
      gezogen = true;
      // Eine noch laufende Wischanimation (Zurückfedern, Hinausgleiten) ablösen: ab jetzt folgt die Fläche nur dem Finger.
      eigene = ++wischNummer;
      if (reihe) reihe.anhalten(); else for (const animation of flaeche.getAnimations()) animation.cancel();
    }
    if (gezogen) setzen(gebremst(dx, dx < 0 ? 1 : -1));
  });
  flaeche.addEventListener("pointercancel", () => { start = null; zurueckfedern(); });
  flaeche.addEventListener("pointerup", (e) => {
    if (start?.id !== e.pointerId) return;
    const dx = e.clientX - start.x, dy = Math.abs(e.clientY - start.y);
    const tempo = Math.abs(dx) / Math.max(e.timeStamp - start.zeit, 1);  // px je ms
    start = null;
    const richtung = dx < 0 ? 1 : -1;
    const weitGenug = Math.abs(dx) > Math.min(80, breite() / 4) || (Math.abs(dx) > 32 && tempo > 0.4);
    if (!weitGenug || Math.abs(dx) <= 1.4 * dy || !moeglich(richtung)) { zurueckfedern(); return; }
    klickSperre = Date.now() + 250;
    gezogen = false;
    // Der Wechsel gilt nur für die Ansicht, in der gewischt wurde: Hat inzwischen etwas anderes navigiert (z. B. ein Tipp auf
    // „Profil“ während des Hinausgleitens) oder eine neuere Geste begonnen, wird er verworfen.
    const ausgang = location.hash, geste = eigene = ++wischNummer;
    const gueltig = () => flaeche.isConnected && location.hash === ausgang && geste === wischNummer;
    const vorher = flaeche.style.translate, opacity = flaeche.style.opacity;
    if (reihe && !wenigBewegung.matches) {
      reihe.zeigen(richtung);
      const einrasten = wischEinrasten = () => reihe.fertig();
      reihe.gleiten(-richtung * reihe.weite(), { duration: 320, easing: "cubic-bezier(0.2, 0.7, 0.3, 1)" }).then(() => {
        if (wischEinrasten === einrasten) wischEinrasten = null;
        if (geste !== eigene) return;  // eine neuere Geste auf dieser Fläche führt den Inhalt
        if (!gueltig()) { reihe.weg(); return; }
        weiter(richtung);
        // Der Nachbar bleibt stehen, bis die frisch geladene Ansicht an derselben Stelle gezeichnet ist.
        if (location.hash !== ausgang) {
          verlassen = true;
          wischEinflug = { richtung, ziel: location.hash };
          // Dauert der Abruf, sagt eine Zeile, was da steht und dass es noch lädt: Der Kopf nennt bis dahin das alte Datum.
          if (laedt) setTimeout(() => { if (flaeche.isConnected) reihe.melden(richtung, laedt(richtung)); }, 400);
          return;
        }
        reihe.weg();
        if (hinweis) wischHinweis(hinweis, richtung);
      });
      return;
    }
    setzen(0);
    const umschalten = () => {
      weiter(richtung);
      if (location.hash !== ausgang) wischEinflug = { richtung, ziel: location.hash };
      else if (einflug && flaeche.isConnected) {
        wischHerein(flaeche, richtung);
        if (hinweis) wischHinweis(hinweis, richtung);
      }
    };
    if (wenigBewegung.matches || !flaeche.animate) { umschalten(); return; }
    // Hinausgleiten, dann umschalten.
    const raus = flaeche.animate([{ translate: vorher || "0 0", opacity: opacity || 1 },
      { translate: `${-richtung * 100}% 0`, opacity: 0 }], { duration: 140, easing: "ease-in", fill: "forwards" });
    raus.onfinish = () => {
      if (!gueltig()) { raus.cancel(); return; }
      umschalten();
      if (einflug || !flaeche.isConnected) { raus.cancel(); return; }
      // Steht die neue Ansicht nach kurzer Zeit noch nicht (langsamer Abruf), kehrt der alte Inhalt bis dahin zurück.
      setTimeout(() => {
        if (!flaeche.isConnected) return;
        raus.cancel();
        flaeche.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 150 });
      }, 400);
    };
  });
  flaeche.addEventListener("click", (e) => {
    if (e.detail && Date.now() < klickSperre) { e.preventDefault(); e.stopPropagation(); }
  }, true);
}

// touch-action gilt schon beim Aufsetzen des Fingers, deshalb steht die Vergrößerung vorher als Klasse fest (wie in bestellung/wischen.js).
const vergroessert = () => (window.visualViewport?.scale || 1) > 1.01;
window.visualViewport?.addEventListener("resize", () => document.documentElement.classList.toggle("vergroessert", vergroessert()));

async function handyAenderungen(tage, status, offline) {
  if (!tage.length) return;
  status.textContent = offline ? (zustand.offlineGrund === "server" ? "Änderungen unbekannt (Abruf fehlgeschlagen)." : "Änderungen offline unbekannt.") : "";
  if (offline) return;
  try {
    const daten = await api(`/api/persoenliche-aenderungen?datum=${tage[0].dataset.datum}&tage=${tage.length}`);
    if (!tage[0].isConnected) return;  // inzwischen anderer Monat, andere Tage oder andere Ansicht
    if (!Array.isArray(daten?.tage) || !Array.isArray(daten.unklar)) throw new Error("Unlesbare Änderungen");
    const markiert = new Set(daten.tage);
    const unklar = new Set(daten.unklar);
    for (const tag of tage) {
      const hinweise = [];
      if (markiert.has(tag.dataset.datum)) {
        tag.setAttribute("data-aenderung", "");
        hinweise.push("Änderung für dich");
      }
      if (unklar.has(tag.dataset.datum)) {
        tag.setAttribute("data-stand-unklar", "");
        hinweise.push("Änderungsstand unbekannt");
      }
      if (hinweise.length) tag.setAttribute("aria-label", [tag.getAttribute("aria-label"), ...hinweise].join(", "));
    }
    if (unklar.size) status.textContent = "? Änderungsstand unbekannt";
  } catch {
    if (tage[0].isConnected) status.textContent = "Änderungen konnten nicht geladen werden.";
  }
}

function wochenZiel(datum, richtung) {
  const start = plusTage(montagVon(datum), richtung * 7);
  if (start > LETZTES_DATUM || plusTage(start, 6) < ERSTES_DATUM) return null;
  return begrenzterTag(plusTage(datum, richtung * 7));
}

function datumWischflaeche(flaeche, datum, pfad, woche = false) {
  flaeche.classList.add("handy-wischflaeche");
  const ziel = (richtung) => {
    const d = woche ? wochenZiel(datum, richtung) : plusTage(datum, richtung);
    return d && erlaubtesDatum(d) ? d : null;
  };
  handyWischen(flaeche, (richtung) => {
    const d = ziel(richtung);
    if (d) location.hash = pfad(d);
  }, { nurHandy: true, moeglich: (richtung) => Boolean(ziel(richtung)), nachbar: (richtung) => nachbarBild(ziel(richtung), woche),
    laedt: (richtung) => `${nachbarName(ziel(richtung), woche)} wird aktualisiert …`,
    oben: () => (!woche || persoenlichesHandy() ? window.scrollY : 0) });  // Der neue Tag beginnt oben (routeZeichnen).
  // Neu gezeichnet nach einem eingerasteten Wischen: Der Nachbar stand schon da; nur mit „Bewegung reduzieren“ blendet der Inhalt kurz über.
  if (wenigBewegung.matches) wischHerein(flaeche, wischEinflugHolen());
  // Kurz nach jedem Zeichnen die Nachbarn neu holen, damit sie nie älter sind als das Gezeigte, nur wo gewischt werden kann. Wer schnell weiterblättert, lädt nichts Überflüssiges.
  if (navigator.maxTouchPoints > 0 && handyBreite.matches && !nachbarUnsicher()) {
    setTimeout(() => {
      if (!flaeche.isConnected || nachbarUnsicher()) return;
      for (const richtung of [1, -1]) if (ziel(richtung)) nachbarLaden(ziel(richtung), woche, true);
    }, 400);
  }
  return flaeche;
}

// Kopf der Übersicht am Handy: Titel links, Datenstand und Abrufknopf rechts, wie in Essen. ansicht nennt Vorlesern, was gezeigt wird.
function handyKopf(ansicht) {
  const kopf = el("header", { class: "handy-kopf" },
    el("h1", { class: "handy-seitentitel" }, "Übersicht", el("span", { class: "visually-hidden" }, ` · ${ansicht}`)));
  standPlatzieren(kopf);
  return kopf;
}

// Ein Monat lässt sich im Kalender nur ansteuern, wenn er mindestens einen wählbaren Tag hat (gilt für Pfeile und Wischen,
// im Tageskalender wie im Zeitraumkalender).
// Datum auf den erlaubten Bereich begrenzen (z. B. der Montag einer Woche, die vor dem ersten erlaubten Tag beginnt).
const begrenzterTag = (d) => d < ERSTES_DATUM ? ERSTES_DATUM : d > LETZTES_DATUM ? LETZTES_DATUM : d;
function monatErlaubt(anfang) {
  const d = datumUTC(anfang);
  d.setUTCMonth(d.getUTCMonth() + 1);
  return erlaubtesDatum(anfang) || erlaubtesDatum(plusTage(d.toISOString().slice(0, 10), -1));
}
// Kalenderwoche nach ISO 8601: Die Woche gehört zu dem Jahr, in dem ihr Donnerstag liegt.
function kalenderwoche(iso) {
  const donnerstag = plusTage(montagVon(iso), 3);
  return 1 + Math.floor((datumUTC(donnerstag) - datumUTC(`${donnerstag.slice(0, 4)}-01-01`)) / (7 * 86400000));
}
const datumZweistellig = (iso) => `${iso.slice(8, 10)}.${iso.slice(5, 7)}.`;
const wochenText = (montag) => [`KW ${kalenderwoche(montag)}`, `${datumZweistellig(montag)} bis ${datumZweistellig(plusTage(montag, 6))}`];
function tagTextZeilen(datum, heute) {
  const text = handyDatumFormat.format(datumUTC(datum));
  const abstand = Math.round((datumUTC(datum) - datumUTC(heute)) / 86400000);
  if (!abstand) return ["Heute", text];
  return [text, abstand === 1 ? "morgen" : abstand === -1 ? "gestern" : abstand > 0 ? `in ${abstand} Tagen` : `vor ${-abstand} Tagen`];
}

// Datumszeile der Übersicht (Entscheidung des Nutzers vom 26.12.2026). Am Handy schwebt sie als Karte über der Fußleiste, damit alles mit dem Daumen
// erreichbar ist: Pfeile, das Datum und ein Knopf für Tag oder Woche. Ein Tipp auf das Datum klappt in derselben Karte den Monatskalender nach oben auf.
// Er bleibt offen, auch nach der Wahl eines Tages, beim Blättern und beim Neuladen, bis man ihn wieder zuklappt.
// fest: PC-Variante – nur der Monatskalender, dauerhaft offen in einer Spalte. Die Datumszeile steht dort im Kopf.
const KALENDER_OFFEN = "homebase-kalender-offen";
let heuteGetippt = false;  // „Heute“ gerade benutzt
function handyDatum(datum, heute, woche, offline, { fest = false } = {}) {
  const springen = (d) => woche ? `#/woche/${d}` : tagPfad(d, heute);
  const wochenstart = montagVon(datum);
  const waehlen = (tag) => { if (location.hash !== springen(tag)) location.hash = springen(tag); };

  const pfeil = (richtung, name, aktion) => el("button", {
    type: "button", class: "handy-pfeil", "aria-label": name, "data-fokus": `monat-${richtung}`, onclick: aktion,
  }, icon(richtung));
  const tageRaster = el("div", { class: "handy-monatstage", role: "group", "aria-label": woche ? "Woche im Monat auswählen" : "Tag im Monat auswählen" });
  const monatTitel = el("h2", { id: "handy-monat-titel", "aria-live": "polite" });
  const monatStatus = el("p", { class: "handy-markierstatus", role: "status" });
  const monat = el("section", { class: `handy-monat${fest ? " fest" : ""}`, id: "handy-monat", "aria-labelledby": "handy-monat-titel" });
  // Der durchblätterte Monat bleibt beim Neuzeichnen stehen, solange dasselbe Datum gewählt ist; ein anderes Datum zeigt seinen eigenen Monat.
  if (zustand.monat?.datum !== datum) zustand.monat = null;
  let monatsanfang = zustand.monat?.monatsanfang ?? datum.slice(0, 7) + "-01";
  const monatVersetzt = (richtung) => {
    const d = datumUTC(monatsanfang);
    d.setUTCMonth(d.getUTCMonth() + richtung);
    return d.toISOString().slice(0, 10);
  };
  function monatWechseln(richtung) {
    const neu = monatVersetzt(richtung);
    if (!monatErlaubt(neu)) return;
    monatsanfang = neu;
    zustand.monat = { datum, monatsanfang };
    zeigeMonat();
  }
  const vorigerMonat = pfeil("links", "Voriger Monat", () => monatWechseln(-1));
  const naechsterMonat = pfeil("rechts", "Nächster Monat", () => monatWechseln(1));
  monat.append(el("div", { class: "handy-monatskopf" }, vorigerMonat, monatTitel, naechsterMonat),
    el("div", { class: "handy-monatswochentage", "aria-hidden": "true" },
      ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"].map((name) => el("span", {}, name))),
    tageRaster, el("p", { class: "handy-rautenlegende" }, "Änderung für dich"), monatStatus);

  // In der Woche ist die ganze Zeile markiert: Rand und Fläche wie bei „Eigener Zeitraum“ in Essen.
  function datumsElement(tag, anfang) {
    const inWoche = woche && montagVon(tag) === wochenstart;
    const gewaehlt = woche ? inWoche : tag === datum;
    const rand = woche ? tag === wochenstart || tag === plusTage(wochenstart, 6) : gewaehlt;
    return el("button", {
      type: "button", class: "handy-datum", disabled: !erlaubtesDatum(tag), "data-datum": tag, "data-fokus": `monat-${tag}`,
      "aria-current": tag === heute ? "date" : null, "aria-pressed": String(gewaehlt),
      "aria-label": `${tag === heute ? "Heute, " : ""}${handyDatumFormat.format(datumUTC(tag))}`,
      "data-ausgewaehlt": rand ? "" : null, "data-im-zeitraum": inWoche && !rand ? "" : null, "data-in-woche": inWoche ? "" : null,
      "data-nachbarmonat": tag.slice(0, 7) !== anfang.slice(0, 7) ? "" : null, onclick: () => waehlen(tag),
    }, el("strong", {}, Number(tag.slice(8))));
  }
  function monatsTage(anfang) {
    const d = datumUTC(anfang);
    d.setUTCMonth(d.getUTCMonth() + 1);
    const ende = plusTage(montagVon(plusTage(d.toISOString().slice(0, 10), -1)), 6);
    const tage = [];
    for (let tag = montagVon(anfang); tag <= ende; tag = plusTage(tag, 1)) tage.push(datumsElement(tag, anfang));
    return tage;
  }
  function zeigeMonat() {
    monatTitel.textContent = handyMonatFormat.format(datumUTC(monatsanfang));
    monat.dataset.monat = monatsanfang;
    const tage = monatsTage(monatsanfang);
    tageRaster.replaceChildren(...tage);
    vorigerMonat.disabled = !monatErlaubt(monatVersetzt(-1));
    naechsterMonat.disabled = !monatErlaubt(monatVersetzt(1));
    handyAenderungen(tage.filter((t) => !t.disabled), monatStatus, offline);
  }
  handyWischen(tageRaster, monatWechseln,
    { moeglich: (richtung) => monatErlaubt(monatVersetzt(richtung)), einflug: true, hinweis: monatTitel,
      nachbar: (richtung) => alsBild(el("div", { class: "handy-monatstage" }, monatsTage(monatVersetzt(richtung)))) });
  if (fest) {
    zeigeMonat();
    return { karte: monat };
  }

  const zeilen = woche ? wochenText(wochenstart) : tagTextZeilen(datum, heute);
  const oeffnen = el("button", { class: "handy-datumwahl", type: "button", "aria-controls": "handy-monat", "aria-describedby": "handy-datum-hilfe",
    "data-fokus": "handy-datumwahl", onclick: () => umklappen(monat.hidden) },
  el("span", {}, el("strong", {}, zeilen[0]), " ", el("small", {}, zeilen[1])), icon("unten"));
  function umklappen(offen) {
    zustand.monatOffen = offen;
    try { if (offen) sessionStorage.setItem(KALENDER_OFFEN, "1"); else sessionStorage.removeItem(KALENDER_OFFEN); } catch { /* ohne Browserspeicher gilt es bis zum Neuladen */ }
    if (offen) { monatsanfang = datum.slice(0, 7) + "-01"; zustand.monat = null; }  // aufgeklappt beginnt er beim gewählten Datum
    klappen(offen);
  }
  function klappen(offen) {
    monat.hidden = !offen;
    oeffnen.setAttribute("aria-expanded", String(offen));
    if (offen) zeigeMonat();
  }
  const blaettern = (richtung, name) => {
    const ziel = woche ? wochenZiel(datum, richtung) : plusTage(datum, richtung);
    const erlaubt = ziel && erlaubtesDatum(ziel);
    return el(erlaubt ? "a" : "span", { class: "handy-pfeil", href: erlaubt ? springen(ziel) : null, role: erlaubt ? null : "link",
      "aria-disabled": erlaubt ? null : "true", "aria-label": name, "data-fokus": erlaubt ? `datum-${richtung}` : null }, icon(richtung < 0 ? "links" : "rechts"));
  };
  // Ein Knopf zeigt die gewählte Ansicht, ein Tipp wechselt zur anderen. Beide Wörter liegen übereinander: Er ist immer so breit wie das längere,
  // damit beim Wechseln nichts springt.
  const ansicht = el("button", { type: "button", class: "handy-ansicht", "data-fokus": "handy-ansicht",
    "aria-label": woche ? "Woche, zum Tag wechseln" : "Tag, zur Woche wechseln", title: woche ? "Zum Tag wechseln" : "Zur Woche wechseln",
    onclick: () => {
      const ziel = woche ? tagPfad(datum, heute) : `#/woche/${datum}`;
      if (woche) tagMerker = null; else tagWechselMerken(null, ziel);
      location.hash = ziel;
    } },
  el("span", { class: "ansicht-worte" }, el("span", { "data-gewaehlt": woche ? null : "" }, "Tag"), el("span", { "data-gewaehlt": woche ? "" : null }, "Woche")), icon("ausnahmen"));
  const zeigtHeute = woche ? wochenstart === montagVon(heute) : datum === heute;
  const frueher = datum > heute;
  const karte = el("section", { class: "handy-datumskarte", "aria-label": "Datum" },
    zeigtHeute ? null : el("button", { class: "handy-heute", type: "button", "data-fokus": "heute-link", onclick: () => { heuteGetippt = true; waehlen(heute); } },
      icon(frueher ? "links" : "rechts"), "Heute"),
    el("div", { class: "handy-karte" }, monat,
      el("div", { class: "handy-datumszeile" }, blaettern(-1, woche ? "Vorige Woche" : "Vorheriger Tag"), oeffnen, blaettern(1, woche ? "Nächste Woche" : "Nächster Tag"), ansicht)),
    el("span", { id: "handy-datum-hilfe", hidden: true }, "Monatskalender"));
  if (heuteGetippt) {  // der eben benutzte Knopf ist weg: Der Tastaturfokus geht auf das Datum
    heuteGetippt = false;
    queueMicrotask(() => { if ([null, document.body, inhalt].includes(document.activeElement)) oeffnen.focus({ preventScroll: true }); });
  }
  wischHinweis(oeffnen, wischEinflugHolen());  // nach einem Wischen leuchtet das neue Datum kurz auf
  karte.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || monat.hidden) return;
    umklappen(false);
    oeffnen.focus();
  });
  klappen(zustand.monatOffen);
  kartenHoehe.disconnect();
  for (const teil of [karte, karte.querySelector(".handy-datumszeile")]) kartenHoehe.observe(teil);
  // In niedrigen Fenstern scrollt der Kalender in sich; das Aktualisieren im Hintergrund lässt ihn stehen.
  const alt = document.querySelector("#handy-monat:not([hidden], .fest)");
  const gescrollt = alt && alt.dataset.monat === monat.dataset.monat ? alt.scrollTop : 0;
  if (gescrollt) queueMicrotask(() => { monat.scrollTop = gescrollt; });
  return { karte };
}
// Karte, Datumszeile und Fußleiste werden mit großer Schrift höher. app.css rechnet mit den gemessenen Höhen: Der Inhalt endet über der Karte, der
// Tastaturfokus bleibt davor sichtbar, und der offene Kalender passt samt „Heute“ ins Bild.
const HOEHEN = [[".handy-datumskarte", "--handy-karte"], [".handy-datumszeile", "--handy-zeile"], [".handy-nav", "--handy-nav-gemessen"]];
const hoehenMerken = (eintraege) => {
  for (const { target } of eintraege) {
    const hoehe = Math.ceil(target.getBoundingClientRect().height);
    if (target.isConnected && hoehe) document.documentElement.style.setProperty(HOEHEN.find(([wahl]) => target.matches(wahl))[1], `${hoehe}px`);
  }
};
const kartenHoehe = new ResizeObserver(hoehenMerken);
new ResizeObserver(hoehenMerken).observe(handyNav);  // in jeder Ansicht
try { zustand.monatOffen = sessionStorage.getItem(KALENDER_OFFEN) === "1"; } catch { /* ohne Browserspeicher beginnt er zugeklappt */ }

// Eine Tageszeile der Woche: Datum und Änderungen als Link zum Tag, daneben die Essenskürzel (eigene Knöpfe).
// Ein unklarer Stand steht als „?“ am Datum (wie im Monatskalender) und einmal als Text über der Liste. Eine Zeile ohne
// bekannte Änderung behauptet dann nicht „Betreuung wie geplant“, sondern nennt den unklaren Stand.
// Ausnahmen eines Tages für die Wochenzeile am Handy: offene Punkte zuerst, dann Abwesenheiten, abweichendes Bringen und Abholen
// und entfallene Termine. Gleiche Angaben mehrerer Kinder stehen in einer Zeile („Mila & Jonas“); die eigene Aufgabe heißt „Du“.
function wochenAusnahmen(tag) {
  const ich = zustand.person?.name;
  const namen = new Map(tag.kinder.map((k) => [k.id, k.name]));
  const gruppen = new Map();
  const hinzu = (schluessel, eintrag, name) => {
    if (!gruppen.has(schluessel)) gruppen.set(schluessel, { ...eintrag, namen: [] });
    if (name && !gruppen.get(schluessel).namen.includes(name)) gruppen.get(schluessel).namen.push(name);
  };
  // Ein vorläufiger Punkt (aus veraltetem Kalender) trägt das wie im Tag am Eintrag selbst.
  // Ein offenes Bringen oder Abholen trägt die Notiz der Ausnahme, die die Uhrzeit geändert hat.
  const kinder = new Map(tag.kinder.map((k) => [k.id, k]));
  for (const h of tag.hinweise) {
    const plan = h.art === "abholung_offen" ? kinder.get(h.kind)?.abholen : h.art === "bringen_offen" ? kinder.get(h.kind)?.bringen : null;
    const notiz = [plan?.notiz, h.vorlaeufig ? "Vorläufig: Kalender veraltet" : null].filter(Boolean).join(" · ") || null;
    hinzu(`offen|${h.text}|${notiz || ""}`, { offen: true, sort: 0, text: h.text, notiz }, namen.get(h.kind));
  }
  for (const kind of tag.kinder) {
    if (kind.abwesend) {
      hinzu(`zuhause|${kind.abwesend}|${kind.abwesend_notiz || ""}`, { sort: 1, text: kind.abwesend, notiz: kind.abwesend_notiz }, kind.name);
      continue;
    }
    if (!kind.kita) continue;
    // Jede Notiz steht an der Ausnahme, zu der sie gehört (Bringen, Abholen, Essen).
    for (const [plan, verb, du] of [[kind.bringen, "bringt", "Du bringst"], [kind.abholen, "holt ab", "Du holst ab"]]) {
      if (!plan?.abweichung || plan.offen) continue;
      const text = `${plan.person === ich ? du : `${plan.person} ${verb}`} · ${plan.zeit}`;
      hinzu(`plan|${text}|${plan.notiz || ""}`, { sort: 2, text, notiz: plan.notiz }, kind.name);
    }
    if (kind.essen_verzicht) {
      hinzu(`verzicht|${kind.essen_verzicht.notiz || ""}`, { sort: 2, text: "Isst nicht mit", notiz: kind.essen_verzicht.notiz }, kind.name);
    }
  }
  for (const x of zustand.offlineAnzeige ? [] : tag.entfaellt || []) hinzu(`entfaellt|${x.text}`, { sort: 3, text: x.text });
  return [...gruppen.values()].sort((x, y) => x.sort - y.sort)
    .map((g) => ({ ...g, meta: [namenListe(g.namen), g.notiz].filter(Boolean).join(" · ") }));
}

function handyWochenTag(tag, offline) {
  const ausnahmen = wochenAusnahmen(tag);
  const unklar = offline || tagStandUnklar(tag);
  const ruhig = unklar ? "Stand unklar" : tag.kinder.some((k) => k.kita) ? `${BETREUUNG} wie geplant` : `Keine ${BETREUUNG}`;
  const erreichbar = erlaubtesDatum(tag.datum);
  // Die Termine des Tages als eine leise Zeile (ganztägige zuerst, dann nach Uhrzeit); ein veralteter Termin sagt das am Eintrag.
  const termine = [...tag.termine].sort((x, y) => (x.ganztaegig ? "!" : x.start).localeCompare(y.ganztaegig ? "!" : y.start))
    .map((t) => `${t.ganztaegig ? "" : `${t.start} `}${t.titel}${t.stand === "veraltet" ? " (Stand veraltet)" : ""}`).join(" · ");
  const datumText = el("span", { class: tag.ist_heute ? "heute-marke" : null }, wochentagKurz(tag.datum), " ", datumKurz(tag.datum));
  // Links Datum und Essen (eigener Knopf mit ausgeschriebenem Status), rechts der Link mit allen Ausnahmen. Das Datum öffnet
  // ebenfalls den Tag (für Tastatur und Screenreader genügt der Link rechts, er nennt Datum und Inhalt).
  return el("li", { class: "handy-wochenzeile uebersicht-zeile", "data-stand-unklar": unklar ? "" : null },
    el("div", { class: "handy-wochenlinks" },
      el(erreichbar ? "a" : "span", { class: "handy-wochendatum", href: erreichbar ? `#/tag/${tag.datum}` : null,
        tabindex: erreichbar ? "-1" : null, "aria-hidden": "true", "data-heute": tag.ist_heute ? "" : null }, datumText),
      essenKinder(tag).length ? kuerzelMini(tag) : null),
    el(erreichbar ? "a" : "span", { class: "handy-wochentag", href: erreichbar ? `#/tag/${tag.datum}` : null,
      "aria-current": tag.ist_heute ? "date" : null,
      "aria-label": [tag.titel, ...(ausnahmen.length ? ausnahmen.map((a) => [a.text, a.meta].filter(Boolean).join(" · ")) : [ruhig]),
        unklar && ausnahmen.length ? "Stand unklar" : null, termine ? `Termine: ${termine}` : null,
        tag.ist_heute ? "Heute" : null].filter(Boolean).join(", ") },
    el("span", { class: "handy-wochen-inhalt" },
      ausnahmen.length
        ? el("ul", { class: "handy-wochen-ausnahmen" }, ausnahmen.map((a) => el("li", { class: a.offen ? "handy-wochen-aenderung" : "handy-wochen-ruhig" },
          el("span", { class: "handy-ausnahme-text" }, a.text), a.meta ? el("span", { class: "handy-ausnahme-meta" }, a.meta) : null)))
        : el("span", { class: unklar ? "muted" : null }, ruhig),
      termine ? el("span", { class: "handy-wochen-termine" }, termine) : null)));
}

// Ablauf eines Tages: Abwesenheit, Bringen und Abholen (Kinder mit gleichem Plan zusammengefasst)
// und Termine, zeitlich sortiert.
// etiketten: wie am Handy der Kalender als Etikett und die Endzeit unter der Startzeit (PC und Tablet, nicht in der Wochenkarte)
function ablaufEintraege(tag, kompakt, handy = false, etiketten = false) {
  handy = handy || etiketten;  // gleiche Aufteilung der Angaben; Layout-Unterschiede stehen in der CSS
  const farben = handy ? new Map(tag.kalender.map((k, index) => [k.id, index % 5])) : null;
  const gruppen = new Map();
  const hinzu = (schluessel, eintrag, name) => {
    if (!gruppen.has(schluessel)) gruppen.set(schluessel, { ...eintrag, namen: [] });
    gruppen.get(schluessel).namen.push(name);
  };
  for (const kind of tag.kinder) {
    if (kind.abwesend) {
      hinzu(`abwesend|${kind.abwesend}|${kind.abwesend_notiz || ""}`, {
        art: "zuhause", sort: "", zeit: "", titel: kind.abwesend, notiz: kind.abwesend_notiz, ganztags: true,
      }, kind.name);
      continue;
    }
    if (!kind.kita) continue;
    const b = kind.bringen;
    if (b && (b.abweichung || b.offen)) {
      hinzu(`bringen|${b.zeit}|${b.person}|${b.offen}`, {
        art: "bringen", sort: b.zeit, zeit: b.zeit, offen: b.offen,
        titel: b.offen ? "Bringen offen" : `${b.person} bringt · Betreuung ab ${b.zeit}`,
        notiz: kind.abweichung_notiz,
      }, kind.name);
    }
    const a = kind.abholen;
    if (a) {
      hinzu(`abholen|${a.zeit}|${a.person}|${a.offen}`, {
        art: "abholen", sort: a.zeit, zeit: a.zeit, offen: a.offen,
        titel: a.offen ? "Abholung offen" : `${a.person} holt ab`,
      }, kind.name);
    }
  }
  const eintraege = [...gruppen.values()].map((g) => ({
    ...g, meta: [namenListe(g.namen), g.notiz].filter(Boolean).join(" · "),
  }));
  for (const t of tag.termine) {
    const teile = [];
    if (t.ende && !t.ganztaegig && !kompakt && !handy) teile.push(`bis ${t.ende}`);
    const personen = handy ? t.personen.filter((name) => name !== t.kalender) : t.personen;
    if (personen.length) teile.push(personen.join(", "));
    if (!handy && !t.personen.includes(t.kalender)) teile.push(t.kalender);
    // Die Woche fasst mehrere Tage zusammen; das Symbol oben zeigt dort nicht, welcher Termin betroffen ist.
    // Der Tag nennt den Stand nur über das Datenstand-Symbol (DESIGN.md).
    if (kompakt && t.stand === "veraltet") teile.push("Stand veraltet");
    eintraege.push({
      termin: t, art: "termin", kalenderArt: t.kalender_art, sort: t.ganztaegig ? "!" : t.start,
      zeit: t.ganztaegig ? "" : t.start, ganztags: t.ganztaegig, titel: t.titel,
      meta: teile.join(" · "), veraltet: t.stand === "veraltet",
      ende: handy && !t.ganztaegig && !t.ende_nicht_festgelegt ? t.ende : null,
      quelle: handy ? t.kalender : null, farbe: farben?.get(t.kalender_id),
    });
  }
  // Abgesagte Vorkommen einer Serie: eigener Eintrag mit Text "Entfällt: …", kein Termin (kein Menü, kein Konflikt).
  for (const x of zustand.offlineAnzeige ? [] : tag.entfaellt || []) {
    eintraege.push({
      art: "entfaellt", sort: x.ganztaegig ? "!" : x.start, zeit: x.ganztaegig ? "" : x.start, ganztags: x.ganztaegig,
      titel: x.text, meta: kompakt ? "" : x.kalender,
    });
  }
  return eintraege.sort((x, y) => x.sort.localeCompare(y.sort));
}

function zeilenKlasse(e) {
  return [e.art, e.kalenderArt ? `kal-${e.kalenderArt}` : "", e.offen ? "offen" : ""].join(" ").trim();
}

function eintragInhalt(e) {
  return [
    el("span", { class: `t-icon ${e.art}${e.kalenderArt ? ` kal-${e.kalenderArt}` : ""}` }, icon(e.art)),
    el("span", { class: "t-text" },
      el("span", { class: "t-titel" }, e.titel),
      e.quelle ? el("span", { class: `t-quelle farbe-${e.farbe ?? 0}` }, e.quelle) : null,
      e.meta ? el("span", { class: "t-meta" }, e.meta) : null),
  ];
}

// Zeitachse für "Heute"/"Tag" und – kompakt – für jede Tageskarte der Woche.
function zeitachse(eintraege, kompakt, handy = false, etiketten = false) {
  const ganztags = eintraege.filter((e) => e.ganztags);
  const zeitlich = eintraege.filter((e) => !e.ganztags);
  return el("div", { class: kompakt ? "ablauf kompakt-achse" : handy ? "ablauf handy-achse" : etiketten ? "ablauf etikett-achse" : "ablauf" },
    ganztags.length ? el("ul", { class: "ganztags", "aria-label": "Ganztägig" },
      ganztags.map((e) => el("li", { class: `ganztags-karte ${zeilenKlasse(e)}` }, eintragInhalt(e)))) : null,
    zeitlich.length ? el("ol", { class: "timeline", "aria-label": "Nach Uhrzeit" },
      zeitlich.map((e) => el("li", { class: zeilenKlasse(e) },
        el("span", { class: "t-zeit" },
          handy && e.zeit ? el("time", { datetime: e.zeit }, e.zeit) : e.zeit,
          e.ende ? el("span", { class: "t-ende" }, el("span", { class: "visually-hidden" }, "Ende "),
            el("time", { datetime: e.ende }, e.ende)) : null),
        el("span", { class: "t-achse", "aria-hidden": "true" }),
        el("div", { class: `t-karte${!kompakt && e.termin?.id ? " mit-menue" : ""}` }, eintragInhalt(e),
          !kompakt && e.termin?.id ? terminMenue(e.termin) : null)))) : null);
}

function tagesablauf(tag, offline, handy = false) {
  const eintraege = ablaufEintraege(tag, false, handy, !handy);
  if (!eintraege.length) {
    return offline || tagStandUnklar(tag)
      ? el("p", { class: "muted small" }, "Datenstand ist unklar.")
      : el("p", { class: "muted" }, `Keine ${BETREUUNG} und keine Termine.`);
  }
  return zeitachse(eintraege, false, handy, !handy);
}

// imFeed: Die Hinweise des Tages stehen schon oben und werden hier nicht wiederholt.
function abholKarte(tag, offline, morgen = false, essensstand = false, imFeed = false) {
  const abholen = ablaufEintraege(tag, true).filter((e) => e.art === "abholen" || e.art === "zuhause");
  const ohneKitaKinder = tag.kinder.filter((k) => !k.abwesend && !k.kita);
  const ohneKita = ohneKitaKinder.map((k) => k.name);
  const titelId = morgen ? "morgen-titel" : "abholung-titel";
  const titel = morgen ? (tag.ist_morgen ? `Morgen · ${tag.titel}` : tag.titel)
    : tag.ist_heute ? "Abholung und Essen" : `Abholung und Essen · ${tag.titel}`;
  return el("section", { class: "panel", "aria-labelledby": titelId },
    el("div", { class: "tag-kopf" },
      el("h2", { id: titelId }, titel),
      essensstand ? null : kuerzelReihe(tag)),
    el("h3", { class: "small muted abschnitt" }, "Wer holt ab?"),
    el("ul", { class: "kompakt" },
      abholen.map((e) => el("li", { class: zeilenKlasse(e) },
        el("span", { class: "k-zeit" }, e.zeit), eintragInhalt(e))),
      ohneKita.length ? el("li", {}, el("span", { class: "k-zeit" }), eintragInhalt({ art: "zuhause", titel: `Keine ${BETREUUNG}`, meta: namenListe(ohneKita) })) : null),
    essensstand && essenKinder(tag).length ? el("div", {},
      el("h3", { class: "small muted abschnitt" }, "Mittagessen"),
      el("ul", { class: "essen-kinder" }, essenKinder(tag).map((kind) =>
        el("li", {}, kuerzelKnopf(kind, tag), el("span", {}, `${kind.name} · ${kind.essen.text}`))))) : null,
    imFeed && tag.hinweise.length ? null
      : (imFeed ? null : hinweisListe(tag)) || (offline || tagStandUnklar(tag) || tagInArbeit(tag) ? null : el("p", { class: "pill ok" }, "Alles geregelt")));
}

// „Meine Aufgaben“: gleiche Aufgaben mehrerer Kinder stehen einmal („Flynn & Rune“). Eine offene Zuständigkeit steht nur unter
// „Gemeinsam zu klären“ (mit der Aktion), nicht noch einmal hier.
function aufgabenGruppen(tag) {
  const offeneHinweise = new Set(tag.hinweise.filter((h) => h.art === "bringen_offen" || h.art === "abholung_offen")
    .map((h) => `${tag.kinder.find((k) => k.id === h.kind)?.name}|${h.text}`));
  const gruppen = new Map();
  for (const aufgabe of tag.meine_aufgaben) {
    if (aufgabe.offen && offeneHinweise.has(`${aufgabe.kind}|${aufgabe.zeit} · ${aufgabe.text}`)) continue;
    const schluessel = JSON.stringify([aufgabe.zeit, aufgabe.text, aufgabe.aenderung, aufgabe.offen]);
    if (!gruppen.has(schluessel)) gruppen.set(schluessel, { ...aufgabe, namen: [] });
    gruppen.get(schluessel).namen.push(aufgabe.kind);
  }
  return [...gruppen.values()];
}

function meinTag(tag, offline, handy = false, imFeed = false) {
  const aufgaben = aufgabenGruppen(tag);
  return el("section", { class: "panel mein-tag", "aria-labelledby": "aufgaben-titel" },
    el("h2", { id: "aufgaben-titel" }, handy ? "Deine Aufgaben" : "Meine Aufgaben"),
    aufgaben.length ? el("ul", { class: "meine-aufgaben" }, aufgaben.map((aufgabe) =>
      el("li", { class: aufgabe.offen ? "offen" : null },
        el("span", { class: "aufgabe-zeit" }, aufgabe.zeit || ""),
        el("div", {}, el("strong", {}, aufgabe.text),
          el("p", { class: "small muted" }, namenListe(aufgabe.namen), aufgabe.aenderung ? ` · ${aufgabe.aenderung}` : null)))))
      : el("p", { class: "muted" }, offline || kalenderstandUnklar(tag) || tag.kinder.some((k) => !k.plan_bekannt)
        ? "Aktueller Aufgabenstand unklar." : "Für dich ist kein Bringen oder Abholen eingetragen."),
    tag.hinweise.length && !imFeed ? el("div", {},
      el("h3", { class: "abschnitt" }, zuKlaeren(tag).length ? "Gemeinsam zu klären" : "Hinweise"), hinweisListe(tag)) : null);
}

// ---------- Heute / Tag ----------
// Der Inhalt eines Tages am Handy (und im gemeinsamen Zugang) unter dem Kopf. bild: nur als Nachbar beim Wischen, ohne eigene Abrufknöpfe.
function tagesFlaeche(daten, offline, bild = false) {
  const tag = daten.tag;
  const persoenlich = Boolean(persoenlicheAnsicht() && tag.meine_aufgaben);
  const familientablet = dashboardAktiv();
  const handy = persoenlich && persoenlichesHandy();
  const feed = hinweisFeed(daten);
  const imFeed = (t) => feedTage(daten).some((x) => x.datum === t.datum);
  const bearbeiten = persoenlich ? tagBearbeitenKnopf(tag) : null;
  const haupt = el("section", { class: "panel", "aria-labelledby": "ablauf-titel" },
    persoenlich || familientablet || (imFeed(tag) && tag.hinweise.length) ? null :
      (imFeed(tag) ? null : hinweisListe(tag)) || (offline || tagStandUnklar(tag) || tagInArbeit(tag) ? null : el("p", { class: "ruhig" }, icon("ok"), "Alles geregelt")),
    el("div", { class: "tagesablauf-kopf" }, el("h2", { id: "ablauf-titel" }, "Tagesablauf"),
      handy ? kuerzelReihe(tag) : persoenlich ? el("div", { class: "tagesablauf-aktionen" }, kuerzelReihe(tag), bearbeiten) : null),
    tagesablauf(tag, offline, handy),
    handy ? bearbeiten : null,
    // Der Abruf hängt am unklaren Kalenderstand, nicht daran, ob der Tagesablauf schon Einträge hat.
    offline || bild ? null : kalenderEinzel(kalenderstandUnklar(tag)));
  if (handy) return el("div", { class: "handy-tag" }, feed, meinTag(tag, offline, true, imFeed(tag)), haupt);
  const morgen = abholKarte(daten.morgen, offline, true, familientablet, imFeed(daten.morgen));
  const tagesteile = persoenlich
    ? el("div", { class: "tagesseite" }, meinTag(tag, offline, false, imFeed(tag)), el("div", { class: "tagesstapel" }, haupt, morgen))
    : familientablet
      ? el("div", { class: "tagesstapel" }, el("div", { class: "abhol-uebersicht" }, abholKarte(tag, offline, false, true, imFeed(tag)), morgen), haupt)
      : el("div", { class: "layout" }, haupt, el("div", { class: "side" }, morgen));
  return feed ? el("div", { class: `tagesstapel${familientablet ? " mit-feed-gross" : ""}` }, feed, tagesteile) : tagesteile;
}
function tagBearbeitenKnopf(tag) {
  return alltagErlaubt()
    ? el("button", { type: "button", class: "nav-btn ghost", onclick: () => tagBearbeiten(tag) },
      icon("termin"), el("span", {}, "Tag bearbeiten")) : null;
}
function zeichneTag(route, daten, offline) {
  const tag = daten.tag;
  const persoenlich = Boolean(persoenlicheAnsicht() && tag.meine_aufgaben);
  const familientablet = dashboardAktiv();
  const handy = persoenlich && persoenlichesHandy();
  const istHeute = tag.ist_heute;
  const springen = (d) => tagPfad(d, daten.heute);
  standSetzen(datenstand(handy ? [tag] : [tag, daten.morgen], daten, offline));
  const inhaltTag = tagesFlaeche(daten, offline);
  if (handy) {
    const datum = handyDatum(tag.datum, daten.heute, false, offline);
    inhalt.replaceChildren(handyKopf("Mein Tag"), datumWischflaeche(inhaltTag, tag.datum, springen), datum.karte);
    tagAufklappen();
    return;
  }
  // PC, persönlicher Zugang: der Monatskalender steht fest in einer Spalte neben dem Tag.
  const kalender = persoenlich ? handyDatum(tag.datum, daten.heute, false, offline, { fest: true }) : null;
  inhalt.replaceChildren(...uebersichtKopf({
    reiter: ansichtUmschalter("tag", tag.datum, daten.heute),
    titel: persoenlich ? "Mein Tag" : istHeute ? "Heute" : tag.wochentag,
    neben: familientablet || persoenlich ? null : kuerzelReihe(tag),
    knopf: persoenlich ? null : tagBearbeitenKnopf(tag),
    heute: istHeute ? null : { href: "#/heute", frueher: tag.datum > daten.heute },
    zurueck: navKnopf(`#/tag/${plusTage(tag.datum, -1)}`, "Vortag", "links", "Vorheriger Tag", erlaubtesDatum(plusTage(tag.datum, -1))),
    datum: datumWahl(tag.datum, "Datum wählen", (d) => `#/tag/${d}`, tag.titel.split(", ")),
    vor: navKnopf(`#/tag/${plusTage(tag.datum, 1)}`, "Nächster Tag", "rechts", "Nächster Tag", erlaubtesDatum(plusTage(tag.datum, 1))),
  }), kalender ? mitKalenderSpalte(kalender.karte, inhaltTag) : datumWischflaeche(inhaltTag, tag.datum, springen));
  tagAufklappen();
}

// Kopf der Übersicht am PC und Tablet, aufgebaut wie in Essen: Reiter, darunter links der Titel und rechts Datenstand, „Heute“ und die Datumszeile.
// „Heute“ gibt es nur, wenn etwas anderes zu sehen ist; es steht links der Datumszeile und verschiebt sie nicht.
function uebersichtKopf({ reiter, titel, neben = null, zusatz = null, knopf = null, heute, zurueck, datum, vor }) {
  const rechts = el("div", { class: "kopf-rechts" });
  standPlatzieren(rechts);
  rechts.append(...[knopf, heute ? heuteLink(heute) : null, el("div", { class: "datum-nav" }, zurueck, datum, vor)].filter(Boolean));
  return [kopfzeile(reiter), el("div", { class: "view-head uebersicht-kopf" },
    el("div", { class: "title-line" }, el("h1", {}, titel), neben, zusatz ? el("p", { class: "sub" }, zusatz) : null), rechts)];
}
// Der Pfeil zeigt, wo heute liegt: links (früher) oder rechts (später).
function heuteLink({ href, frueher, name = null }) {
  return el("a", { class: `nav-btn ghost jetzt${frueher ? "" : " spaeter"}`, href, "data-fokus": "heute-link", "aria-label": name }, icon(frueher ? "links" : "rechts"), el("span", {}, "Heute"));
}

// Zeile mit den Reitern am PC und Tablet (und in Organisieren).
function kopfzeile(...teile) {
  return el("div", { class: "kopfzeile" }, ...teile);
}
function mitKalenderSpalte(monat, inhaltAnsicht) {
  return el("div", { class: "mit-kalender" }, el("aside", { class: "kalender-spalte", "aria-label": "Monatskalender" }, monat), inhaltAnsicht);
}

// ---------- Woche ----------
// Datum einer PC-Wochenkarte: Link zum Tag, außer der Tag liegt außerhalb des erlaubten Bereichs (dann nur Text).
function tagLink(tag) {
  const inhaltTag = el("span", { class: `tag-datum${tag.ist_heute ? " heute-marke" : ""}` }, el("span", { class: "wt" }, wochentagKurz(tag.datum)), " ",
    el("span", { class: "dt" }, datumKurz(tag.datum)));
  return erlaubtesDatum(tag.datum)
    ? el("a", { class: "tag-link", href: `#/tag/${tag.datum}`, "aria-label": `${tag.ist_heute ? "Heute, " : ""}${tag.titel} öffnen` }, inhaltTag)
    : el("span", { class: "tag-link" }, inhaltTag);
}
function tagKarte(tag) {
  const eintraege = ablaufEintraege(tag, true);
  const klasse = ["panel", "tag", tag.ist_heute ? "heute" : "", zuKlaeren(tag).length ? "achtung" : ""].join(" ").trim();
  return el("li", { class: klasse },
    el("div", { class: "tag-kopf" },
      tagLink(tag),
      kuerzelReihe(tag)),
    hinweisListe(tag, true),
    eintraege.length
      ? zeitachse(eintraege, true)
      : zustand.offlineAnzeige ? el("p", { class: "small muted" }, "Stand unbekannt")  // offline nie „keine Termine“
      : (kalenderstandUnklar(tag) ? null : el("p", { class: "small muted" }, `Keine ${BETREUUNG}, keine Termine`)),
    alltagErlaubt() && erlaubtesDatum(tag.datum) ? el("button", { type: "button", class: "tag-bearbeiten", onclick: () => tagBearbeiten(tag),
      "aria-label": `${tag.titel} bearbeiten` }, "Bearbeiten") : null);
}

// Der Inhalt einer Woche unter dem Kopf; kalenderHinweis: der Baustein zum Abrufen (null im Bild des Nachbarn beim Wischen).
function wochenFlaeche(daten, offline, kalenderHinweis) {
  if (persoenlichesHandy()) {
    const liste = el("ol", { class: "handy-woche", "aria-label": "Tage der Woche" }, daten.tage.map((t) => handyWochenTag(t, offline)));
    const unklar = offline ? `? ${zustand.offlineGrund === "server" ? "Abruf fehlgeschlagen" : "Offline"}: Stand unbekannt` : daten.tage.some(tagStandUnklar) ? "? Stand für einzelne Tage unklar" : null;
    // Die Liste sitzt in einer eigenen Wischfläche, die bis zur unteren Leiste reicht; die Karte selbst bleibt so hoch wie ihr Inhalt.
    return el("div", {}, unklar ? el("p", { class: "handy-wochenstatus" }, unklar) : null, liste,
      kalenderHinweis ? el("div", { class: "handy-wochenhinweis" }, kalenderHinweis) : null);
  }
  return el("div", { class: "wochen-inhalt" }, ...[
    kalenderHinweis && el("div", { class: "panel" },
      daten.tage.some(kalenderstandUnklar) ? el("p", { class: "small" }, "Der Kalenderstand ist für einzelne Tage unklar.") : null, kalenderHinweis),
    el("ol", { class: "woche", "aria-label": "Tage der Woche" }, daten.tage.map(tagKarte))].filter(Boolean));
}

function zeichneWoche(route, daten, offline) {
  standSetzen(datenstand(daten.tage, daten, offline));
  const offen = daten.tage.reduce((n, t) => n + zuKlaeren(t).length, 0);
  const standUnklar = daten.tage.some(tagStandUnklar);
  const zusammenfassung = [
    offen ? `${offen} ${offen === 1 ? "Punkt" : "Punkte"} zu klären` : null,
    offline ? "Aktueller Stand unbekannt" : standUnklar ? "Datenstand teilweise unklar" : null,
    !offline && daten.tage.some(tagInArbeit) ? "Essen in Arbeit" : null,
  ].filter(Boolean).join(", ") || "alles geregelt";
  const tagImUmschalter = daten.heute >= daten.start && daten.heute <= daten.ende ? daten.heute : daten.start;
  const auswahl = route.datum || begrenzterTag(tagImUmschalter);
  const springen = (d) => `#/woche/${d}`;
  const wochenInhalt = wochenFlaeche(daten, offline, offline ? null : kalenderEinzel(daten.tage.some(kalenderstandUnklar)));
  if (persoenlichesHandy()) {
    const datum = handyDatum(auswahl, daten.heute, true, offline);
    inhalt.replaceChildren(handyKopf("Woche"), datumWischflaeche(wochenInhalt, auswahl, springen, true), datum.karte);
    tagZuklappen(auswahl);
    return;
  }
  const kalender = persoenlicheAnsicht() ? handyDatum(auswahl, daten.heute, true, offline, { fest: true }) : null;
  inhalt.replaceChildren(...uebersichtKopf({
    reiter: ansichtUmschalter("woche", auswahl, daten.heute),
    titel: "Woche",
    zusatz: zusammenfassung.charAt(0).toUpperCase() + zusammenfassung.slice(1),
    heute: daten.heute >= daten.start && daten.heute <= daten.ende ? null
      : { href: `#/woche/${daten.heute}`, frueher: daten.start > daten.heute, name: "Heute (diese Woche)" },
    zurueck: navKnopf(`#/woche/${begrenzterTag(plusTage(daten.start, -7))}`, "Vorwoche", "links", "Vorwoche", erlaubtesDatum(plusTage(daten.start, -1))),
    datum: datumWahl(begrenzterTag(daten.start), "Woche wählen (beliebiger Tag)", (d) => `#/woche/${d}`, wochenText(daten.start)),
    vor: navKnopf(`#/woche/${plusTage(daten.start, 7)}`, "Nächste Woche", "rechts", "Nächste Woche", erlaubtesDatum(plusTage(daten.start, 7))),
  }), kalender ? mitKalenderSpalte(kalender.karte, wochenInhalt) : datumWischflaeche(wochenInhalt, auswahl, springen, true));
  tagZuklappen(auswahl);
}

// ---------- Essen ----------
// Bestellt wird nur mit echten Daten über die gemeinsame Bestelloberfläche (essen-neu.js). Im Beispielbetrieb steht hier nur ein Hinweis.
function essenBeispielZeichnen() {
  standSetzen(null);
  bannerSetzen(null);
  zustand.letzteDaten = null;
  const kopf = persoenlichesHandy() ? el("header", { class: "handy-kopf" }, el("h1", { class: "handy-seitentitel" }, "Essen"))
    : kopfzeile(organisierenTabs("essen"), el("div", { class: "view-head" }, el("h1", {}, "Essen")));
  inhalt.replaceChildren(kopf, el("section", { class: "panel", "aria-labelledby": "essen-beispiel-titel" },
    el("h2", { id: "essen-beispiel-titel" }, "Mehrere Tage bestellen"),
    el("p", {}, "Das gibt es nur mit echten Daten. Mit den Beispieldaten kannst du einzelne Essen in der Übersicht probeweise bestellen und abbestellen."),
    el("div", { class: "actions links" }, el("a", { class: "nav-btn ghost", href: uebersichtPfad() }, "Zur Übersicht"))));
}

// Echt oder Simulation entscheidet die jeweilige Serverantwort (Vorschau: echt_buchen, Ergebnis: simulation), nicht der Stand der
// Seite: Der kann nach einem Neustart des Servers mit geänderter Einstellung oder durch eine verspätete Antwort veraltet sein.
function echtGebucht(antwort) {
  if (typeof antwort?.echt_buchen === "boolean") return antwort.echt_buchen;
  if (typeof antwort?.simulation === "boolean") return !antwort.simulation;
  return zustand.buchen;
}

const ECHT_BUCHEN_HINWEIS = "Echtes MensaMax: Gesendet wird nur, was die Vorschau zeigt. Als gebucht gilt nur, was MensaMax bestätigt.";

// Zeitraum im Monatskalender wählen (Handy): erster Tipp setzt den Anfang, der zweite das Ende. Die Datumsfelder bleiben die
// Quelle der Werte (versteckt), damit Prüfung und Vorschau unverändert bleiben.
function monatsZeitraum(von, bis, heute, { schluessel, einzeln = () => false, markiert = null } = {}) {
  // Fortschritt und Monat überstehen ein Neuzeichnen (Hintergrundabruf), solange die Felder unverändert sind.
  const alt = zustand.zeitraumKalender;
  const passt = alt && alt.schluessel === schluessel && alt.von === von.value && alt.bis === bis.value;
  let monatsanfang = passt ? alt.monatsanfang : begrenzterTag(von.value || heute).slice(0, 7) + "-01";
  let wartetAufEnde = passt ? alt.wartetAufEnde : false;
  const titel = el("h3", { "aria-live": "polite" });
  const anzeige = el("p", { class: "zeitraum-anzeige", role: "status" });
  const raster = el("div", { class: "handy-monatstage", role: "group", "aria-label": "Zeitraum im Monat wählen" });
  const versetzt = (r) => { const d = datumUTC(monatsanfang); d.setUTCMonth(d.getUTCMonth() + r); return d.toISOString().slice(0, 10); };
  const monatWechseln = (richtung) => { const neu = versetzt(richtung); if (monatErlaubt(neu)) { monatsanfang = neu; zeigen(); } };
  const vorher = el("button", { type: "button", class: "handy-pfeil", "aria-label": "Voriger Monat", onclick: () => monatWechseln(-1) }, icon("links"));
  const nachher = el("button", { type: "button", class: "handy-pfeil", "aria-label": "Nächster Monat", onclick: () => monatWechseln(1) }, icon("rechts"));
  const setzen = (feld, wert) => { feld.value = wert; feld.dispatchEvent(new Event("input", { bubbles: true })); };
  function waehlen(tag) {
    if (einzeln()) { setzen(von, tag); setzen(bis, tag); wartetAufEnde = false; }
    else if (!wartetAufEnde || tag < von.value) { setzen(von, tag); setzen(bis, tag); wartetAufEnde = true; }
    else { setzen(bis, tag); wartetAufEnde = false; }
    zeigen();
  }
  function monatsTage(anfang) {
    const d = datumUTC(anfang);
    d.setUTCMonth(d.getUTCMonth() + 1);
    const ende = plusTage(montagVon(plusTage(d.toISOString().slice(0, 10), -1)), 6);
    const tage = [];
    for (let tag = montagVon(anfang); tag <= ende; tag = plusTage(tag, 1)) {
      const rand = tag === von.value || tag === bis.value;
      tage.push(el("button", { type: "button", class: "handy-datum", "data-datum": tag, disabled: !erlaubtesDatum(tag),
        "aria-pressed": String(tag >= von.value && tag <= bis.value),
        "aria-label": `${tag === heute ? "Heute, " : ""}${handyDatumFormat.format(datumUTC(tag))}${markiert?.(tag) ? ", Tag mit Ausnahme" : ""}`,
        "aria-current": tag === heute ? "date" : null, "data-ausgewaehlt": rand ? "" : null,
        "data-aenderung": markiert?.(tag) ? "" : null,
        "data-im-zeitraum": !rand && tag > von.value && tag < bis.value ? "" : null,
        "data-nachbarmonat": tag.slice(0, 7) !== anfang.slice(0, 7) ? "" : null, onclick: () => waehlen(tag) },
      el("strong", {}, Number(tag.slice(8)))));
    }
    return tage;
  }
  function zeigen() {
    const fokus = raster.contains(document.activeElement) ? document.activeElement.dataset.datum : null;
    zustand.zeitraumKalender = { schluessel, von: von.value, bis: bis.value, monatsanfang, wartetAufEnde };
    titel.textContent = handyMonatFormat.format(datumUTC(monatsanfang));
    raster.replaceChildren(...monatsTage(monatsanfang));
    vorher.disabled = !monatErlaubt(versetzt(-1));
    nachher.disabled = !monatErlaubt(versetzt(1));
    if (fokus) raster.querySelector(`[data-datum="${fokus}"]`)?.focus({ preventScroll: true });
    anzeige.textContent = von.value && bis.value
      ? `${zeitraumText(von.value, einzeln() ? von.value : bis.value)}${wartetAufEnde ? " · Ende antippen" : ""}`
      : "Anfang antippen";
  }
  handyWischen(raster, monatWechseln, { moeglich: (richtung) => monatErlaubt(versetzt(richtung)), einflug: true, hinweis: titel,
    nachbar: (richtung) => alsBild(el("div", { class: "handy-monatstage" }, monatsTage(versetzt(richtung)))) });
  for (const feld of [von, bis]) feld.hidden = true;
  zeigen();
  const markierung = markiert ? el("p", { class: "small muted handy-rautenlegende" }, "Tag mit Ausnahme") : null;
  const feldmenge = el("fieldset", { class: "zeitraum-monat" }, el("legend", {}, "Wann?"), anzeige,
    el("div", { class: "zeitraum-kopf" }, vorher, titel, nachher),
    el("div", { class: "handy-monatswochentage", "aria-hidden": "true" },
      ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"].map((name) => el("span", {}, name))),
    raster, markierung, von, bis);
  feldmenge.neuZeichnen = zeigen;
  // Die Art der Ausnahme kann zwischen einem Tag und einem Zeitraum wechseln: Auswahl nachziehen.
  feldmenge.aktualisieren = (springen = false, neu = false) => {
    if (neu) wartetAufEnde = false;
    if (springen && von.value) monatsanfang = von.value.slice(0, 7) + "-01";
    if (einzeln() && bis.value !== von.value) setzen(bis, von.value);
    if (einzeln()) wartetAufEnde = false;
    zeigen();
  };
  return feldmenge;
}

// Was die Vorschau ausführen würde: genau diese Kind-Tag-Paare und diese Summe prüft der Server beim Senden.
function bestaetigungAus(v) {
  return {
    // Abbestellen: das Menü, das die Vorschau gezeigt hat. Wurde es seitdem in MensaMax gewechselt, sendet der Server nichts.
    tage: v.kinder.flatMap((k) => k.tage.filter((t) => t.art === v.aktion && !t.lesen).map((t) => ({ kind: k.kind, datum: t.datum, preis_cent: t.preis_cent ?? null,
      ...(v.aktion === "abbestellen" && t.menue ? { menue: t.menue } : {}) }))),
    summe_cent: v.summe_cent,
    ...(v.konto_stand && { konto_stand: v.konto_stand }),  // echtes MensaMax: gilt nur für die Zuordnung der Vorschau
  };
}

// Abbestellen nach Ablauf der Bestellfrist (Entscheidung des Nutzers vom 14.12.2026): MensaMax löscht dann nur nach Rückfrage, und
// danach geht kein erneutes Bestellen. Jeder Abbestellweg nennt das vor der Bestätigung und sendet erst dann trotz_frist.
// Liefert die abzubestellenden Tage (Datum), deren Bestellfrist laut Vorschau vorbei ist; nur für diese gilt „Trotzdem abbestellen“.
function fristTrotz(v, zusaetzlich = []) {
  if (v?.aktion !== "abbestellen" || !echtGebucht(v)) return [];
  const abzubestellen = new Set(v.kinder.flatMap((k) => k.tage.filter((t) => t.art === "abbestellen").map((t) => t.datum)));
  const vorbei = v.kinder.flatMap((k) => k.tage.filter((t) => t.art === "abbestellen" && t.bestellfrist_vorbei).map((t) => t.datum));
  return [...new Set([...vorbei, ...zusaetzlich.filter((d) => abzubestellen.has(d))])].sort();
}
// Warnung mit den betroffenen Tagen: Nur für sie ist das Abbestellen endgültig.
function fristWarnung(v, tage, cls = "") {
  const titel = (d) => v.kinder.flatMap((k) => k.tage).find((t) => t.datum === d)?.titel || d;
  return el("span", { class: `problem warnung-frist ${cls}`.trim() },
    `Bestellfrist vorbei für ${tage.map(titel).join(", ")}: Danach ist kein erneutes Bestellen für ${tage.length > 1 ? "diese Tage" : "diesen Tag"} möglich.`);
}

// Bestellantwort lesbar? Sonst ist offen, ob gesendet wurde (Stand unbekannt).
function bestellantwortLesbar(e) {
  return Boolean(e) && Array.isArray(e.gebucht) && Array.isArray(e.unklar) && Array.isArray(e.nicht_gebucht);
}
// Eindeutige Ablehnung durch homebase (nichts gesendet), z. B. 409 "Stand geändert" oder 400.
function eindeutigAbgelehnt(fehler) {
  return fehler instanceof NichtAngemeldet || (fehler.status !== undefined && fehler.status < 500 && fehler.lesbar);
}

// Es läuft höchstens ein Essensauftrag zur Zeit – egal ob aus der Essensansicht oder aus "Tag bearbeiten".
// Solange er läuft, sind in beiden Einstiegen Auswahl und weitere Aufträge gesperrt, auch nach einem Ansichtswechsel.
// Die Sperre gehört zu genau einem Auftrag (Nummer). Nur dieser Auftrag hebt sie wieder auf; eine Antwort aus einer
// beendeten Sitzung oder zu einem anderen Auftrag ändert nichts.
let essenAuftragNummer = 0;
function essenAuftragBeginnen() {
  if (zustand.essenAuftragLaeuft) return 0;
  zustand.essenAuftragLaeuft = ++essenAuftragNummer;
  essenSperreZeigen();
  return zustand.essenAuftragLaeuft;
}

// Rückmeldung eines Einzelauftrags aus "Tag bearbeiten" (auch für das später beim Server nachgelesene Ergebnis).
function einzelRueckmeldung(e, aktion) {
  const ok = aktion === "bestellen" ? "Gebucht" : "Abbestellt";
  const nein = aktion === "bestellen" ? "Nicht gebucht" : "Nicht abbestellt";
  // Paket 3: „Stand unbekannt“ zählt wie unklar; beim Klick schon bestellte Tage führt der Kern als „übersprungen“.
  const unklar = [...e.unklar, ...(e.stand_unbekannt ?? [])];
  return e.gebucht.length ? `✓ ${ok}${e.simulation === false ? " (von MensaMax bestätigt)" : " (Simulation)"}`
    : unklar.length ? `? Unklar: ${unklar[0].grund}`
      : e.uebersprungen?.length ? `– Übersprungen: ${e.uebersprungen[0].grund}` : `✕ ${nein}: ${e.nicht_gebucht[0]?.grund || "–"}`;
}

// Warum diese Bestellung auf dem Server noch nicht läuft, sonst null.
function warteGrund(laufend, anfrageId) {
  return !laufend.find((b) => b.id === anfrageId)?.wartet ? null
    : laufend.some((b) => b.angehalten) ? "Wartet. Die Reihe ist angehalten: Bitte unter „Essen“ fortsetzen oder abbrechen."
      : "Wartet, bis die vorige Bestellung fertig ist, und startet dann von selbst.";
}

// Eine Bestellung kann auf dem Server warten, bis die vorigen fertig sind (Warteschlange im Bestellkern). `zeigen` bekommt dann den Grund, sonst null.
// Rückgabe: beendet das Nachfragen.
function wartenVerfolgen(anfrageId, zeigen) {
  const sitzung = zustand.sitzung;
  let zeitgeber = null, gemeldet = false;
  let ende = false;
  const fragen = async () => {
    let laufend = null;
    try { ({ laufend } = await api("/api/essen/bestellungen")); } catch { /* nur Anzeige: die Antwort auf die Bestellung zählt */ }
    if (ende || sitzung !== zustand.sitzung) return;
    if (laufend) zeigen(warteGrund(laufend, anfrageId));
    if (laufend?.length && !gemeldet) { gemeldet = true; mensaMitlesen(); }  // auch wer das Fenster schließt, sieht den Fortschritt
    zeitgeber = setTimeout(fragen, 2000);
  };
  zeitgeber = setTimeout(fragen, 1000);
  return () => { ende = true; clearTimeout(zeitgeber); };
}

function essenAuftragBeenden(auftrag) {
  if (!auftrag || zustand.essenAuftragLaeuft !== auftrag) return;
  zustand.essenAuftragLaeuft = false;
  essenSperreZeigen();
}

function essenSperreZeigen() {
  const laeuft = zustand.essenAuftragLaeuft;
  const dialog = document.getElementById("tag-dialog");
  if (dialog) {
    for (const b of dialog.querySelectorAll(".essen-aktion")) b.disabled = laeuft;
    const hinweis = dialog.querySelector(".essen-sendet");
    if (hinweis) hinweis.textContent = laeuft ? "Ein Essensauftrag wird gesendet … Weitere Essensaktionen sind so lange gesperrt." : "";
  }
}

// ---------- Tag bearbeiten (Schnellzugriff aus Tag und Woche, nur Eltern) ----------
function dialogHolen(id) {
  let dialog = document.getElementById(id);
  if (!dialog) {
    dialog = el("dialog", { id, "aria-labelledby": `${id}-titel` });
    dialogAussenSchliesst(dialog);
    dialogWegziehen(dialog);
    fussHoehe.observe(dialog);  // auch beim Drehen des Handys neu messen
    document.body.append(dialog);
  }
  return dialog;
}

// Knopfreihe am Ende eines Fensters: links zurück, rechts die Hauptaktion, davor eine Meldung. Sie haftet unten und wächst mit Meldung und Schrift: Das Fenster
// hält ihre gemessene Höhe beim Scrollen frei, und das Element mit dem Fokus bleibt darüber sichtbar (Codex-Review PR #105). Nimmt sie in einem niedrigen
// Fenster mehr als die Hälfte ein (mit einer Meldung zwei Drittel), läuft sie mit, sonst wäre der Inhalt nicht zu lesen; eine neue Meldung kommt dann ins Bild (wie fenster.js im Kern).
const fussHoehe = new ResizeObserver((eintraege) => {
  for (const dialog of new Set(eintraege.map((e) => e.target.closest("dialog")))) {
    const fuss = dialog && [...dialog.querySelectorAll(".fenster-fuss")].find((x) => x.offsetHeight);  // ein verborgener Schritt zählt nicht
    if (!fuss) continue;
    const meldung = fuss.querySelector(".form-meldung:not(:empty)"), hoehe = dialog.clientHeight;
    const mitlaufend = dialog.scrollHeight > hoehe && (fuss.offsetHeight - (meldung?.offsetHeight || 0) > hoehe / 2 || fuss.offsetHeight > hoehe * 2 / 3);
    fuss.classList.toggle("mitlaufend", mitlaufend);
    dialog.style.scrollPaddingBottom = mitlaufend ? "" : `${fuss.offsetHeight}px`;
    const fokus = document.activeElement;
    if (mitlaufend && meldung && eintraege.some((e) => e.target === fuss)) meldung.scrollIntoView({ block: "nearest" });
    else if (fokus !== dialog && dialog.contains(fokus) && !fuss.contains(fokus)) fokus.scrollIntoView({ block: "nearest" });
  }
});
function fensterFuss(...inhalte) {
  const fuss = el("div", { class: "fenster-fuss" }, ...inhalte);
  fussHoehe.observe(fuss);
  return fuss;
}

// Alle Fenster gleich: ein kleines Kreuz oben rechts (statt eines Textknopfs „Schließen“) und ein Tipp neben das Fenster schließt es.
function kreuzKnopf(name = "Schließen", attribute = {}) {
  return el("button", { type: "button", class: "ghost dialog-kreuz", "aria-label": name, title: name, ...attribute }, icon("schliessen"));
}
// Schließt wie Escape: Ein Fenster, das gerade etwas speichert, verhindert das über „cancel“. Beginnt der Tipp im Fenster
// (z. B. beim Markieren von Text) und endet daneben, bleibt es offen.
function dialogAussenSchliesst(dialog) {
  let begannAussen = false;
  // Ein Tipp auf den Innenabstand des Fensters trifft auch das Fenster selbst; entscheidend ist die Stelle, nicht das Ziel.
  const aussen = (ereignis) => {
    if (ereignis.target !== dialog) return false;  // Klicks auf den Inhalt treffen dessen Elemente
    const r = dialog.getBoundingClientRect();
    return ereignis.clientX < r.left || ereignis.clientX > r.right || ereignis.clientY < r.top || ereignis.clientY > r.bottom;
  };
  dialog.addEventListener("pointerdown", (ereignis) => { begannAussen = aussen(ereignis); });
  dialog.addEventListener("click", (ereignis) => {
    if (!begannAussen || !aussen(ereignis)) return;
    begannAussen = false;
    dialogAbbrechen(dialog);
  });
}
function dialogAbbrechen(dialog) {
  const abbruch = new Event("cancel", { cancelable: true });
  dialog.dispatchEvent(abbruch);
  if (!abbruch.defaultPrevented) dialog.close();
}

// Jede Öffnung des Tagesdialogs hat eine Nummer; Antworten für eine frühere Öffnung werden verworfen.
let tagDialogNummer = 0;
// Welche Essensaktion für ein Kind an einem Tag angeboten wird (Tag bearbeiten, Essensdetails, Tipp aufs Essenssymbol), und
// sonst ein kurzer Grund. Der Server prüft beim Vorschauen und Senden erneut; dies vermeidet nur Knöpfe, die sicher scheitern.
// Bestellen nur an Tagen mit geplantem Essen ohne Bestellung (Hinweis „Essen fehlt“); „kein Angebot“ nur in der Simulation
// (echtes MensaMax bietet dann kein Menü zum Anklicken an). Abbestellen jedes bestellte Essen, auch ohne geplantes Essen.
function essenAktion(kind) {
  const e = kind.essen;
  if (!alltagErlaubt() || (zustand.lesebetrieb && !zustand.buchen)) return { aktion: null, grund: null };
  if (e.wartet) return { aktion: null, grund: e.wartet === "angehalten" ? "Eine Bestellung für diesen Tag ist angehalten. Bitte unter „Essen“ fortsetzen oder abbrechen." : "Für diesen Tag wartet schon eine Bestellung." };
  if (e.auftrag) return { aktion: null, grund: e.auftrag === "abbestellen" ? "Dieses Essen wird gerade abbestellt." : "Dieses Essen wird gerade bestellt." };
  if (e.in_bearbeitung) return { aktion: null, grund: "Ein Auftrag für dieses Essen wird gerade geklärt." };
  if (e.status === "bestellt") return { aktion: "abbestellen", grund: null };
  if (e.hinweis_art === "essen_fehlt") return { aktion: "bestellen", grund: null };
  // Von MensaMax bestätigter Schließtag („Keine Ausgabe“): nichts zu bestellen, der Status nennt den Grund schon.
  if (e.keine_ausgabe) return { aktion: null, grund: null };
  if (e.status === "kein_angebot" && kind.kita) {
    return zustand.buchen ? { aktion: null, grund: "MensaMax bietet für diesen Tag noch kein Menü an – Bestellen nicht möglich." }
      : { aktion: "bestellen", grund: null };
  }
  if (e.status === "unbekannt") return { aktion: null, grund: "Stand unbekannt – erst neu abrufen." };
  if (e.hinweis_art === "mittagessen_pruefen") return { aktion: null, grund: e.hinweis ? `${e.hinweis}: erst klären, dann bestellen.` : null };
  if (!kind.plan_bekannt) return { aktion: null, grund: "Kein Wochenrhythmus hinterlegt – zum Bestellen erst unter Planen eintragen." };
  // Kita, aber laut Wochenrhythmus oder Ausnahme kein Essen („isst nicht mit“): Bestellen erst nach Änderung des Plans.
  // Ohne Kita (Wochenende, krank, Schließtag) ist der Grund schon sichtbar; dann kein zusätzlicher Text.
  if (kind.kita && e.status !== "kein_angebot") {
    return { aktion: null, grund: "Für diesen Tag ist kein Essen geplant. Zum Bestellen erst Wochenrhythmus oder Ausnahme ändern." };
  }
  return { aktion: null, grund: null };
}

let tagDialogAnsicht = null;  // {datum, tag (Server-Stand), ausloeser, nachricht, veraltet} der gezeichneten Fassung
let tagDialogLaufend = null;  // {datum, kind} der Essensaktion, die gerade gesendet wird
// Eine Anfrage-Kennung gehört zu genau einer bestätigten Vorschau. Doppelbuchungen verhindert der Server: Er führt nur
// aus, was zum aktuellen Stand passt (bestätigte Tage und Summe). Nach einer unklaren Rückmeldung liest homebase den
// Stand neu; ein neuer Auftrag beruht dann auf diesem Stand und bekommt eine neue Kennung.

// Stand des Tages direkt nach einer Rückmeldung, bis der neu gelesene Stand da ist (oder falls er ausbleibt):
// unklar heißt sofort "Stand unbekannt", nie weiter "Nicht bestellt".
function tagNachAktion(tag, kindId, e, aktion) {
  const neu = JSON.parse(JSON.stringify(tag));
  const k = neu.kinder.find((x) => x.id === kindId);
  const status = e.unklar.length ? { status: "unbekannt", text: "Stand unbekannt" }
    : !e.gebucht.length ? null
      : aktion === "bestellen" ? { status: "bestellt", text: "Bestellt" } : { status: "abbestellt", text: "Abbestellt" };
  if (!k || !status) return neu;
  Object.assign(k.essen, status, { hinweis_art: null });
  neu.hinweise = neu.hinweise.filter((h) => !(h.kind === kindId && /essen/i.test(h.text)));
  neu.vorlaeufig = true;
  return neu;
}

// Hinweise zum Essen: „Tag bearbeiten“ zeigt sie in der Zeile des Kindes unter „Mittagessen“.
const essenHinweis = (h) => h.art === "essen_fehlt" || h.art === "mittagessen_pruefen" || Boolean(h.essen);

// nachricht: Rückmeldung nach einer Aktion ({kind, text}). veraltet: Der Stand konnte nicht neu geladen werden; dann
// sind Essensaktionen gesperrt. Gezeichnet wird immer aus dem Stand des Servers (plus offene Aufträge).
function tagBearbeiten(tag, nachricht = null, frueherAusloeser = null, frueherOeffnung = null, { veraltet: standVeraltet = false } = {}) {
  const serverStand = tag;
  tag = mitOffenenAuftraegen(tag);
  // Ließ sich der Stand nicht neu laden (offline, Serverfehler), zeigt der Dialog das Essen nie aus dem alten Stand.
  if (standVeraltet) tag = essenOhneBeleg(tag);
  const dialog = dialogHolen("tag-dialog");
  // Fokus merken (Kennzeichen des Bedienelements), damit er nach dem Neuzeichnen am selben Element bleibt.
  const fokusVorher = dialog.open && dialog.contains(document.activeElement) ? document.activeElement.dataset.fokus || "" : null;
  const sitzung = zustand.sitzung;
  const oeffnung = frueherOeffnung ?? ++tagDialogNummer;
  // Antwort einer beendeten Sitzung oder einer früheren Öffnung des Dialogs
  const veraltet = () => sitzung !== zustand.sitzung || !dialog.isConnected || oeffnung !== tagDialogNummer;
  const ausloeser = frueherAusloeser || document.activeElement;
  tagDialogAnsicht = { datum: tag.datum, tag: serverStand, ausloeser, nachricht, veraltet: standVeraltet };
  const essenGesperrt = Boolean(zustand.essenAuftragLaeuft) || standVeraltet;
  let fokusNachher = null;
  // Das Kind wählt man im Formular; dort lassen sich auch mehrere ankreuzen.
  const ausnahmeLink = (art, text) => el("a", { class: "chip", "data-fokus": `ausnahme-${art}`,
    href: `#/organisieren/ausnahmen?${new URLSearchParams({ art, datum: tag.datum })}` }, text);
  const essenZeilen = essenKinder(tag).map((k) => {
    const laeuft = tagDialogLaufend?.datum === tag.datum && tagDialogLaufend.kind === k.id;
    // Alles zum Essen steht einmal hier, nicht auch noch unter „Zu klären“: Status, Grund und Frist.
    const punkte = tag.hinweise.filter((h) => h.kind === k.id && essenHinweis(h));
    const fehlt = k.essen.status === "nicht_bestellt" && punkte.some((h) => h.art === "essen_fehlt");  // „Abbestellt“ bleibt als Status stehen
    const status = el("span", {}, laeuft ? tagDialogLaufend.text : fehlt ? "Essen fehlt" : k.essen.text);
    const titel = el("span", { class: "t-titel" }, el("span", { class: "visually-hidden" }, `${k.name}: `), status);
    if (laeuft) titel.dataset.laufend = "";
    const rueckmeldung = el("span", { class: "small", role: "status", tabindex: "-1", "data-fokus": `rueckmeldung-${k.id}` });
    if (nachricht?.kind === k.id) { rueckmeldung.textContent = nachricht.text; fokusNachher = rueckmeldung; }
    const { aktion, grund: ohneAktion } = essenAktion(k);
    const knopf = aktion ? el("button", { type: "button", class: `${aktion === "bestellen" ? "primary" : "ghost abbestellen"} klein essen-aktion`,
      "data-fokus": `essen-${k.id}`, disabled: essenGesperrt }, aktion === "bestellen" ? "Bestellen" : "Abbestellen") : null;
    const bestaetigung = el("div", { class: "einzel-bestaetigung", "data-kind": k.id });
    // Nach einem Neuzeichnen (offline) steht die Vorschau im neuen Dialog; ihre Rückmeldung gehört dann zur neuen Zeile.
    // Ist an die Stelle dieser Zeile eine erhaltene Vorschau gerückt, zeigt auch dieser Knopf seine Vorschau dort an. Rückmeldung
    // und Aktionsknopf gehören immer zur Zeile, in der dieser Platz gerade steht (auch nach mehreren Offline-/Online-Wechseln).
    const bestaetigungsPlatz = () => bestaetigung.ersetztDurch ?? bestaetigung;
    const rueck = () => bestaetigungsPlatz().rueckmeldungsziel ?? rueckmeldung;
    const aktionsknopf = () => bestaetigungsPlatz().knopfziel ?? knopf;
    if (knopf) {
      const anfrage = { aktion, tage: [{ kind: k.id, datum: tag.datum }] };
      const paar = [{ kind: k.id, datum: tag.datum }];
      const wort = aktion === "bestellen" ? "bestellen" : "abbestellen";
      const fehlerZeigen = (fehler) => {
        if (fehler instanceof NichtAngemeldet) { dialog.close(); zeigeAnmeldung("Bitte erneut anmelden."); return; }
        rueck().textContent = fehler instanceof Verbindungsfehler
          ? "Keine Verbindung – ob gesendet wurde, ist unklar. Erneut tippen führt nichts doppelt aus." : fehler.message;
      };
      // Nach der Rückmeldung: Die aktuelle Öffnung des Dialogs (auch nach Schließen und Wiederöffnen) zeigt die
      // Rückmeldung sofort; danach laden Hauptansicht und Dialog den Stand des Servers neu. Gibt zurück, ob sie zu sehen ist.
      const nachRueckmeldung = (vorlaeufig, text, offenerAuftrag = null) => {
        const gezeigt = dialog.open && sitzung === zustand.sitzung && tagDialogAnsicht?.datum === tag.datum;
        if (gezeigt) {
          // Bei verlorener Antwort die Auftragskennung merken: Das beim Server nachgelesene Ergebnis ersetzt den Text.
          const nachricht = { kind: k.id, text, ...(offenerAuftrag && { auftrag: offenerAuftrag, aktion }) };
          tagBearbeiten(vorlaeufig ?? tagDialogAnsicht.tag, nachricht, tagDialogAnsicht.ausloeser, tagDialogNummer);
        }
        route();  // Hauptansicht und (über deren Daten oder einen eigenen Abruf) der Dialog
        if (!DATENANSICHTEN.has(aktuelleRoute().ansicht)) tagDialogAuffrischen();
        return gezeigt;
      };
      const senden = async (v, ja, anfrageId) => {
        const auftrag = essenAuftragBeginnen();
        if (!auftrag) {
          rueck().textContent = "Es wird gerade ein anderer Essensauftrag gesendet. Bitte die Rückmeldung abwarten.";
          return;
        }
        const laufend = tagDialogLaufend = { datum: tag.datum, kind: k.id, text: "Wird gesendet …" };
        status.textContent = laufend.text;
        titel.dataset.laufend = "";
        const wartenEnde = echtGebucht(v) ? wartenVerfolgen(anfrageId, (grund) => {
          laufend.text = grund || "Wird gesendet …";
          const zeile = dialog.querySelector("[data-laufend]");  // der Dialog kann inzwischen neu gezeichnet sein
          if (tagDialogLaufend === laufend && zeile) zeile.lastElementChild.textContent = laufend.text;
        }) : () => {};
        auftragOffen(anfrageId, paar, () => dialog.open && tagDialogAnsicht?.datum === tag.datum);  // bis zur lesbaren Rückmeldung: Stand unbekannt
        let e;
        try {
          e = await api("/api/essen/bestellen", { method: "POST",
            body: JSON.stringify({ ...anfrage, anfrage_id: anfrageId, bestaetigt: bestaetigungAus(v),
              ...(fristTrotz(v).length ? { trotz_frist: fristTrotz(v) } : {}) }) });
          if (!bestellantwortLesbar(e)) throw new Verbindungsfehler("Rückmeldung nicht lesbar.");
          wartenEnde();
        } catch (fehler) {
          wartenEnde();
          if (sitzung !== zustand.sitzung) return;  // erst die Sitzung prüfen, dann die eigene Sperre freigeben
          tagDialogLaufend = null;
          essenAuftragBeenden(auftrag);
          if (eindeutigAbgelehnt(fehler)) {
            // Klare Ablehnung (z. B. Stand geändert): nichts gesendet.
            auftragGeklaert(anfrageId);
            if (fehler instanceof NichtAngemeldet) { fehlerZeigen(fehler); return; }
            if (nachRueckmeldung(null, `✕ ${fehler.message}`)) ausgangGezeigt(anfrageId);
            return;
          }
          // Antwort verloren oder unlesbar: Der Auftrag bleibt offen ("Stand unbekannt"), bis der Server ihn per
          // Kennung als fertig oder nie angekommen meldet.
          auftragOhneRueckmeldung(anfrageId);
          nachRueckmeldung(null, "? Keine lesbare Rückmeldung – ob gesendet wurde, ist unklar. homebase klärt das beim Server.",
            anfrageId);
          offeneAuftraegeKlaeren();
          return;
        }
        if (sitzung !== zustand.sitzung) return;
        tagDialogLaufend = null;
        essenAuftragBeenden(auftrag);
        const unklarBleibtOffen = echtGebucht(e) && e.unklar.length;  // echtes MensaMax: der Server klärt später
        if (unklarBleibtOffen) auftragOhneRueckmeldung(anfrageId);
        else auftragGeklaert(anfrageId);  // lesbare Rückmeldung: der Server-Stand gilt
        const text = einzelRueckmeldung(e, aktion);
        const gezeigt = nachRueckmeldung(tagNachAktion(tagDialogAnsicht?.datum === tag.datum ? tagDialogAnsicht.tag : tag, k.id, e, aktion), text,
          unklarBleibtOffen ? anfrageId : null);
        if (gezeigt && !unklarBleibtOffen) ausgangGezeigt(anfrageId);
        if (unklarBleibtOffen) offeneAuftraegeKlaeren();
      };
      knopf.addEventListener("click", async () => {
        aktionsknopf().disabled = true;
        rueck().textContent = "";
        // Platzhalter: Solange die Vorschau lädt, gilt sie als offene Bestätigung. Das regelmäßige Nachladen zeichnet
        // den Dialog dann nicht neu (sonst käme die Antwort in einer entfernten Zeile an).
        bestaetigungsPlatz().replaceChildren(el("span", { class: "small muted einzel-laedt" }, "Vorschau wird geladen …"));
        const stoerungVorher = zustand.stoerNummer;
        try {
          const v = await api("/api/essen/vorschau", { method: "POST", body: JSON.stringify(anfrage) });
          if (veraltet()) return;
          bestaetigungsPlatz().replaceChildren();
          const t = v.kinder[0]?.tage[0];
          if (!v.anzahl) {
            // Kam die Antwort nach einer Störung an oder ist der Stand ungeprüft, ist ihr Grund (z. B. „schon bestellt“) überholt.
            rueck().textContent = zustand.standUngeprueft || stoerungVorher !== zustand.stoerNummer
              ? "Stand unbekannt – die Verbindung war gestört. Bitte nach dem Wiederverbinden erneut prüfen."
              : `Nicht möglich: ${t?.text || "–"}`;
            aktionsknopf().disabled = Boolean(zustand.essenAuftragLaeuft);
            return;
          }
          const preis = v.ohne_preis ? "Preis unbekannt" : euro(v.summe_cent);
          const trotz = fristTrotz(v);
          const ja = el("button", { type: "button", class: "primary klein essen-aktion", disabled: zustand.essenAuftragLaeuft },
            trotz.length ? "Trotzdem abbestellen" : `Jetzt ${wort}`);
          const nein = el("button", { type: "button", class: "ghost klein essen-aktion", disabled: zustand.essenAuftragLaeuft }, "Abbrechen");
          const anfrageId = neueAnfrageId();  // ein Auftrag je bestätigter Vorschau
          ja.addEventListener("click", () => senden(v, ja, anfrageId));
          nein.addEventListener("click", () => { bestaetigungsPlatz().replaceChildren(); aktionsknopf().hidden = false; aktionsknopf().disabled = zustand.essenAuftragLaeuft; aktionsknopf().focus(); });
          aktionsknopf().hidden = true;
          bestaetigungsPlatz().replaceChildren(...[
            el("span", { class: "small" }, `${k.name} · ${tag.titel} · ${aktion === "bestellen" ? preis : `Erstattung ${preis}`}${echtGebucht(v) ? "" : " (Simulation)"}`),
            t?.frist ? el("span", { class: "small muted" }, t.frist) : null,
            trotz.length ? fristWarnung(v, trotz, "small") : null,
            el("span", { class: "actions links" }, ja, nein)].filter(Boolean));
          ja.focus();
        } catch (fehler) {
          if (veraltet()) return;
          bestaetigungsPlatz().replaceChildren();
          if (fehler instanceof Verbindungsfehler) {
            // Nur die Vorschau fehlt; gesendet wurde nichts (bestätigt war noch nichts).
            rueck().textContent = `Keine Verbindung – die Vorschau konnte nicht geladen werden. Es wurde nichts gesendet. `
              + `Bitte erneut auf „${aktion === "bestellen" ? "Bestellen" : "Abbestellen"}“ tippen.`;
          } else {
            fehlerZeigen(fehler);
          }
          aktionsknopf().disabled = zustand.essenAuftragLaeuft;
        }
      });
    }
    // Stand unklar, aber nachlesbar: Bestellen/Abbestellen gleich anbieten (liest vorher selbst bei MensaMax).
    const schnell = !knopf && !standVeraltet && !laeuft && essenNachlesbar(k, tag)
      ? essenSchnellKnoepfe(tag, [k], { fokusPraefix: "tag-schnell", vorher: () => dialog.close() }) : [];
    return el("li", {}, kindZeichen(tag, k), el("span", { class: "t-text" },
      titel,
      el("span", { class: "t-meta" }, el("span", { "aria-hidden": "true" }, k.name, k.essen.gericht ? " · " : null), k.essen.gericht),
      ...punkte.map((h) => el("span", { class: "small essen-punkt" }, [h.art === "essen_fehlt" ? (fehlt ? null : `${h.text}.`) : `${h.text}: ${h.detail}`, h.essen?.frist].filter(Boolean).join(" "))),
      !knopf && !schnell.length && ohneAktion && !standVeraltet && !laeuft ? el("span", { class: "small muted essen-ohne-aktion" }, ohneAktion) : null,
      rueckmeldung, bestaetigung,
      standVeraltet ? null : essenNeuAbrufen(tag, k)), knopf, ...schnell);
  });
  // Für alle Kinder zugleich (Wunsch des Nutzers vom 14.12.2026): eine Bestätigung statt einer je Kind.
  const fuerAlle = essenKinder(tag).length > 1 && !standVeraltet
    ? essenSchnellKnoepfe(tag, essenKinder(tag), { klein: true, fokusPraefix: "tag-alle", vorher: () => dialog.close() }) : [];
  const offen = { ...tag, hinweise: tag.hinweise.filter((h) => !essenHinweis(h)) };
  const hinweise = hinweisListe(offen, false, { essenAktionen: false });
  dialog.replaceChildren(...[
    el("div", { class: "dialog-head" }, el("h2", { id: "tag-dialog-titel", tabindex: "-1" }, el("span", { class: "visually-hidden" }, "Tag bearbeiten · "), tag.titel),
      kreuzKnopf("Schließen", { "data-fokus": "schliessen", onclick: () => dialog.close() })),
    hinweise ? el("section", { class: "dialog-abschnitt" }, el("h3", {}, hinweisTitel(tag)), hinweise) : null,
    el("section", { class: "dialog-abschnitt" },
      ...mitInfo(el("h3", {}, "Mittagessen"), zustand.buchen ? ECHT_BUCHEN_HINWEIS : zustand.lesebetrieb
        ? "Bestellen und Abbestellen bitte direkt in MensaMax."
        : "Bestellen und Abbestellen laufen über den MensaMax-Simulator (Beispieldaten)."),
      fuerAlle.length ? el("div", { class: "actions links essen-alle" }, fuerAlle) : null,
      el("ul", { class: "schnell essen-zeilen" }, essenZeilen),
      el("p", { class: "small essen-sendet", role: "status" },
        zustand.essenAuftragLaeuft ? "Ein Essensauftrag wird gesendet … Weitere Essensaktionen sind so lange gesperrt."
          : standVeraltet ? "Der aktuelle Stand konnte nicht geladen werden. Essensaktionen sind gesperrt, bis er geladen ist." : "")),
    el("section", { class: "dialog-abschnitt" }, el("h3", {}, "Ausnahme eintragen"),
      el("div", { class: "bestellung ausnahme-chips" }, ausnahmeLink("krank", "Bleibt zuhause"), ausnahmeLink("spaeter_bringen", "Später bringen"),
        ausnahmeLink("frueher_abholen", "Früher abholen"), ausnahmeLink("zustaendigkeit", "Wer bringt oder holt"), ausnahmeLink("essen_verzicht", "Isst nicht mit"))),
    terminAbschnitt(tag, standVeraltet)].filter(Boolean));
  if (!dialog.open) {
    // Hat die Ansicht den Auslöser inzwischen neu gezeichnet (z. B. nach einer Buchung), geht der Fokus an sein Gegenstück
    // desselben Tages: Essenssymbol der Handy-Woche, sonst der Tageslink (Review PR #33).
    const datum = tag.datum;
    dialog.addEventListener("close", () => {
      const ziel = ausloeser?.isConnected ? ausloeser
        : ausloeser?.matches?.(".kuerzel-mini") ? document.querySelector(`.kuerzel-mini[data-datum="${datum}"]`)
          || inhalt.querySelector(`a[href="#/tag/${datum}"]`) || inhalt
          : ausloeser;
      ziel?.focus?.({ preventScroll: true });
    }, { once: true });
    dialog.showModal();
  }
  if (fokusNachher && !nachricht?.ohneFokus) {
    fokusNachher.focus();
  } else if (fokusVorher !== null) {
    // Gleiches Bedienelement wieder fokussieren; ist es entfallen, die Überschrift des Dialogs (erreichbar per Tab).
    const ziel = fokusVorher ? [...dialog.querySelectorAll("[data-fokus]")].find((x) => x.dataset.fokus === fokusVorher) : null;
    (ziel && !ziel.disabled ? ziel : dialog.querySelector("#tag-dialog-titel"))?.focus();
  }
}

// Der offene Tagesdialog zeigt nie einen eigenen, älteren Stand: Nach jeder Änderung übernimmt er den Tag aus den gerade
// geladenen Daten der Hauptansicht oder liest ihn beim Server neu. Alle Wege nutzen dieselbe Reihenfolge (Nummer): nur
// der zuletzt begonnene zählt. Schlägt das Laden fehl, bleiben Essensaktionen gesperrt, bis ein Stand da ist.
let tagDialogAbruf = 0;
// Abschnitt "Termine" von "Tag bearbeiten". Eigene Funktion, damit er auch bei offener Essensvorschau erneuert werden
// kann (terminAbschnittErsetzen): Eine Absage ("Entfällt") darf nie aus einem überholten oder nicht ladbaren Stand stehen bleiben.
function terminAbschnitt(tag, standVeraltet) {
  const termine = tag.termine.map((t) => el("li", {}, el("span", { class: "t-text" },
    el("span", { class: "t-titel" }, `${t.ganztaegig ? "ganztägig" : `${t.start}–${t.ende}`} · ${t.titel}`),
    el("span", { class: "t-meta" }, [t.personen.join(", "), t.kalender].filter(Boolean).join(" · "))), t.id ? terminMenue(t) : null));
  const entfallen = (standVeraltet || zustand.offlineAnzeige ? [] : tag.entfaellt || []).map((x) => el("li", { class: "entfaellt" },
    el("span", { class: "t-text" }, el("span", { class: "t-titel" }, x.text), el("span", { class: "t-meta" }, x.kalender))));
  // Ein fehlender oder veralteter Kalenderabruf heißt nie "frei": Die Terminliste weist dann auf ihren Stand hin.
  // Ließ sich der Stand nicht laden, gilt jeder Kalender als ungeprüft (der letzte Abruf steht als solcher dabei).
  const kalenderUnklar = (tag.kalender || []).map((k) => standVeraltet ? { ...k, stand: "unbekannt", letzterAbruf: k.abgerufen } : k)
    .filter((k) => k.stand !== "aktuell");
  const keineKalender = standVeraltet && !kalenderUnklar.length;
  return el("section", { class: "dialog-abschnitt", "data-abschnitt": "termine" },
    ...mitInfo(el("h3", {}, "Termine"), "Neue Termine tragt ihr im Kalender ein; homebase zeigt sie hier an."),
    kalenderUnklar.length ? el("p", { class: "small kalender-unklar" }, `Kalenderstand: ${kalenderUnklar.map((k) =>
      `${k.name} ${k.stand === "veraltet" ? "veraltet" : `Stand unbekannt${k.letzterAbruf ? ` (letzter Abruf ${standText(k.letzterAbruf)})` : ""}`}`).join(", ")}. Die Liste kann unvollständig sein.`)
      : keineKalender ? el("p", { class: "small kalender-unklar" }, "Kalenderstand: Stand unbekannt. Die Liste kann unvollständig sein.") : null,
    standVeraltet ? null : kalenderEinzel(kalenderUnklar.length > 0),
    termine.length || entfallen.length ? el("ul", { class: "schnell" }, termine, entfallen)
      : el("p", { class: "small muted" }, kalenderUnklar.length || keineKalender ? "Keine Termine bekannt." : "Keine Termine."));
}

function terminAbschnittErsetzen(dialog, tag, standVeraltet) {
  dialog.querySelector('[data-abschnitt="termine"]')?.replaceWith(terminAbschnitt(tag, standVeraltet));
}

async function tagDialogAuffrischen({ offeneBestaetigungBehalten = false, daten = null, sofortVeraltet = false } = {}) {
  const dialog = document.getElementById("tag-dialog");
  if (!dialog?.open || !tagDialogAnsicht) return;
  const nr = tagDialogNummer;
  const abruf = ++tagDialogAbruf;
  const datum = tagDialogAnsicht.datum;
  const sitzung = zustand.sitzung;
  const nochAktuell = () => dialog.open && sitzung === zustand.sitzung && nr === tagDialogNummer && abruf === tagDialogAbruf
    && tagDialogAnsicht?.datum === datum;
  // Beim regelmäßigen Nachladen eine gerade geöffnete oder ladende Vorschau nicht wegnehmen: Dann wird nur der Abschnitt
  // "Termine" erneuert (neuer Stand oder, wenn er nicht ladbar ist, ohne Absagen); die Vorschau bleibt offen.
  const bestaetigungOffen = () => offeneBestaetigungBehalten && Boolean(dialog.querySelector(".einzel-bestaetigung > *"));
  const anwenden = (neuerTag, veraltet = false) => {
    if (!nochAktuell()) return;
    const nachricht = tagDialogAnsicht.nachricht ? { ...tagDialogAnsicht.nachricht, ohneFokus: true } : null;
    if (bestaetigungOffen()) {
      const offene = [...dialog.querySelectorAll(".einzel-bestaetigung")].filter((b) => b.childElementCount);  // auch eine ladende Vorschau
      // Dieselben Essensdaten wie im Dialog (und der Dialog zeigt sie nicht als ungeprüft)? Dann bleibt die Vorschau gültig.
      // Nach einer Störung (Dialog zeigte „Stand unbekannt“) wird die Vorschau nie wieder freigegeben, sondern verworfen.
      const unveraendert = !veraltet && !tagDialogAnsicht.veraltet && essenSignatur(neuerTag) === essenSignatur(tagDialogAnsicht.tag);
      const zuruecksetzen = (b, gesperrt) => {
        // Die Vorschau (dasselbe Element mit seinen Knöpfen) zieht in den neu gezeichneten Dialog um; ihre Rückmeldung auch.
        const ziel = dialog.querySelector(`.einzel-bestaetigung[data-kind="${b.dataset.kind}"]`);
        if (ziel) {
          b.rueckmeldungsziel = dialog.querySelector(`[data-fokus="rueckmeldung-${b.dataset.kind}"]`);
          // Der Knopf der neuen Zeile bleibt verborgen, solange die Vorschau offen ist (wie beim ersten Öffnen).
          b.knopfziel = dialog.querySelector(`[data-fokus="essen-${b.dataset.kind}"]`);
          if (b.knopfziel && b.childElementCount && !gesperrt) b.knopfziel.hidden = true;
          ziel.ersetztDurch = b;
          ziel.replaceWith(b);
        }
        if (gesperrt) { offlineSperren(b); vorschauUngeprueft(b); }
      };
      // Offline mit offener Vorschau: Essensbereich auf „Stand unbekannt“ umstellen, bestätigt wird erst nach dem Wiederverbinden.
      if (veraltet && offene.length) {
        tagBearbeiten(neuerTag, nachricht, tagDialogAnsicht.ausloeser, nr, { veraltet: true });
        for (const b of offene) zuruecksetzen(b, true);
        return;
      }
      if (unveraendert || !offene.length) {
        terminAbschnittErsetzen(dialog, neuerTag, veraltet);
        return;
      }
      // Der Essensstand hat sich geändert oder war ungeprüft: Die Vorschau wird verworfen (sie lässt sich neu berechnen).
    }
    tagBearbeiten(neuerTag, nachricht, tagDialogAnsicht.ausloeser, nr, { veraltet });
  };
  // Beim Verbindungsabbruch sofort „Stand unbekannt“, ohne auf einen weiteren Abruf zu warten.
  if (sofortVeraltet) { anwenden(tagDialogAnsicht.tag, true); return; }
  const ausHauptansicht = tagAusDaten(daten, datum);
  if (ausHauptansicht) { anwenden(ausHauptansicht); return; }
  const abrufBeginn = Date.now();
  const stoerung = zustand.stoerNummer;
  try {
    const neu = await api(`/api/tag?datum=${encodeURIComponent(datum)}`);
    if (!ansichtLesbar(neu, false)) { anwenden(tagDialogAnsicht.tag, true); return; }
    offeneAuftraegeAbgleichen(neu, abrufBeginn);
    // Wie in der Hauptansicht: Eine Antwort auf einen Abruf von vor einer Störung zählt nicht als geprüfter Stand.
    if (stoerung !== zustand.stoerNummer) { anwenden(tagDialogAnsicht.tag, true); return; }
    anwenden(neu.tag);
  } catch {
    anwenden(tagDialogAnsicht.tag, true);
  }
}

// Drei-Punkte-Menü an einem Termin: in Google anzeigen, umplanen.
function terminMenue(t) {
  const knopf = el("button", { type: "button", class: "menue-knopf", "aria-haspopup": "menu", "aria-expanded": "false",
    "aria-label": `Aktionen für ${t.titel}`, "data-fokus": `termin-${t.id}` }, "⋯");
  const google = t.link
    ? el("a", { role: "menuitem", href: t.link, target: "_blank", rel: "noopener noreferrer" }, "In Google anzeigen")
    : el("span", { role: "menuitem", "aria-disabled": "true", class: "deaktiviert" }, "In Google anzeigen (ab Kalenderanbindung)");
  const umplanen = t.umplanbar && !zustand.lesebetrieb
    ? el("button", { type: "button", role: "menuitem", onclick: () => { schliessen(); terminUmplanen(t, knopf); } }, "Umplanen …")
    : el("span", { role: "menuitem", "aria-disabled": "true", class: "deaktiviert" }, "Umplanen (nur im Kalender)");
  const menue = el("div", { class: "menue", role: "menu", hidden: true }, google, umplanen);
  const huelle = el("span", { class: "menue-huelle" }, knopf, menue);
  function schliessen() { menue.hidden = true; knopf.setAttribute("aria-expanded", "false"); }
  knopf.addEventListener("click", (ereignis) => {
    ereignis.stopPropagation();
    const offen = menue.hidden;
    for (const m of document.querySelectorAll(".menue")) {
      m.hidden = true;
      m.parentElement.querySelector(".menue-knopf")?.setAttribute("aria-expanded", "false");
    }
    menue.hidden = !offen;
    knopf.setAttribute("aria-expanded", String(offen));
    if (offen) { menueEinpassen(huelle, menue); menue.querySelector("a, button")?.focus(); }
  });
  huelle.addEventListener("keydown", (ereignis) => {
    if (ereignis.key === "Escape" && !menue.hidden) { ereignis.stopPropagation(); ereignis.preventDefault(); schliessen(); knopf.focus(); }
  });
  return huelle;
}
// Das Menü hängt rechtsbündig am Knopf; reicht der Platz (Dialog bzw. Fenster) links nicht, rückt es nach rechts.
function menueEinpassen(huelle, menue) {
  menue.style.left = "";
  menue.style.right = "";
  const rand = 8;
  const rahmen = huelle.closest("dialog")?.getBoundingClientRect() || { left: 0, right: document.documentElement.clientWidth };
  const h = huelle.getBoundingClientRect();
  // Layoutmaße statt getBoundingClientRect: Das Menü wächst gerade erst auf seine volle Größe.
  const links = () => h.left + menue.offsetLeft;
  const r = { left: links(), right: links() + menue.offsetWidth };
  if (r.left < rahmen.left + rand) {
    menue.style.right = "auto";
    menue.style.left = `${rahmen.left + rand - h.left}px`;
  } else if (r.right > rahmen.right - rand) {
    menue.style.right = `${h.right - (rahmen.right - rand)}px`;
  }
  menue.style.setProperty("--ursprung", `${h.left + h.width / 2 - links()}px`);  // wächst aus der Mitte des Knopfs
}
document.addEventListener("click", (ereignis) => {
  for (const m of document.querySelectorAll(".menue")) {
    if (!m.hidden && !m.parentElement.contains(ereignis.target)) {
      m.hidden = true;
      m.parentElement.querySelector(".menue-knopf")?.setAttribute("aria-expanded", "false");
    }
  }
});

let terminDialogNummer = 0;  // jede Öffnung des Umplanen-Dialogs

function terminUmplanen(t, ausloeser = null) {
  const dialog = dialogHolen("termin-dialog");
  const sitzung = zustand.sitzung;
  const oeffnung = ++terminDialogNummer;
  // Antworten nur für diese Öffnung übernehmen (gleiche Sitzung, Dialog nicht für einen anderen Termin neu geöffnet).
  const aktuell = () => sitzung === zustand.sitzung && dialog.isConnected && oeffnung === terminDialogNummer;
  const datum = el("input", { type: "date", id: "u-datum", value: t.datum, min: ERSTES_DATUM, max: LETZTES_DATUM });
  const von = zeitEingabe({ id: "u-von", wert: t.start });
  const bis = zeitEingabe({ id: "u-bis", wert: t.ende });
  const dauer = el("p", { class: "small muted" });
  const meldung = el("p", { class: "form-meldung", role: "alert" });
  const vorschauBox = el("div", { class: "vorschau-box", "aria-live": "polite" });
  const speichern = el("button", { type: "button", class: "primary", disabled: true }, "Speichern");
  const abbrechen = kreuzKnopf("Abbrechen", { onclick: () => dialog.close() });
  const vorschauKnopf = el("button", { type: "button", class: "ghost", onclick: () => senden(false) }, "Vorschau anzeigen");
  const werte = () => ({ datum: datum.value, von: zeitWert(von), bis: zeitWert(bis) });
  let stand = 0;
  let speichertGerade = false;
  // Während des Speicherns: nichts mehr ändern, nicht abbrechen, nicht doppelt speichern.
  function speichernSperren(aktiv) {
    speichertGerade = aktiv;
    speichern.textContent = aktiv ? "Wird gespeichert …" : "Speichern";
    for (const f of [datum, von, bis, abbrechen, vorschauKnopf]) f.disabled = aktiv;
    if (aktiv) speichern.disabled = true;
  }
  dialog.oncancel = (ereignis) => { if (aktuell() && speichertGerade) ereignis.preventDefault(); };
  // Nach Abbrechen den Fokus an den Termin (Menüknopf) im noch offenen Tagesdialog zurückgeben.
  // (nach der eigenen Fokus-Rückgabe des Browsers, die auf den inzwischen verborgenen Menüpunkt zielen würde)
  dialog.onclose = () => setTimeout(() => {
    if (!aktuell()) return;
    const sichtbar = (knopf) => knopf?.isConnected && (!knopf.closest("dialog") || knopf.closest("dialog").open);
    const ziel = sichtbar(ausloeser) ? ausloeser
      : [...document.querySelectorAll(".menue-knopf")].find((b) => b.getAttribute("aria-label") === `Aktionen für ${t.titel}` && sichtbar(b));
    ziel?.focus();
  });
  let geprueft = null; // Werte der angezeigten Vorschau
  function dauerZeigen() {
    const [vh, vm] = zeitWert(von).split(":").map(Number);
    const [bh, bm] = zeitWert(bis).split(":").map(Number);
    const min = bh * 60 + bm - (vh * 60 + vm);
    dauer.textContent = min > 0 ? `Dauer: ${Math.floor(min / 60)} h ${String(min % 60).padStart(2, "0")} min` : "Das Ende muss nach dem Beginn liegen.";
  }
  function folgenZeigen(vorschau) {
    vorschauBox.replaceChildren(vorschauAnzeige(vorschau));
    vorschauBox.scrollIntoView({ block: "nearest" });  // „Speichern“ haftet unten: Die Folgen stehen darüber im Bild
  }
  async function senden(speichernModus) {
    meldung.textContent = "";
    if (speichernModus && (!geprueft || speichertGerade)) return;
    if (!speichernModus && speichertGerade) return;  // während des Speicherns keine weitere Vorschau
    if (speichernModus) speichernSperren(true);
    // Jede Anfrage bekommt eine neue Nummer: Eine noch ausstehende ältere Vorschau überschreibt danach nichts mehr.
    const nummer = ++stand;
    const eingabe = speichernModus ? geprueft : werte();
    const pfad = `/api/termine/${encodeURIComponent(t.id)}${speichernModus ? "" : "/vorschau"}`;
    try {
      const antwort = await api(pfad, { method: speichernModus ? "PUT" : "POST", body: JSON.stringify(eingabe) });
      if (!aktuell()) {
        if (speichernModus && sitzung === zustand.sitzung) route();  // gespeichert: Ansicht trotzdem auffrischen
        return;
      }
      if (speichernModus) { gespeichertZeigen(antwort.vorschau.termin); return; }
      if (nummer !== stand) return;  // Eingabe inzwischen geändert
      // Terminstand und Folgen der Vorschau: gespeichert wird nur genau das.
      geprueft = { ...eingabe, stand: antwort.vorschau.termin.stand, vorschau_stand: antwort.vorschau_stand };
      folgenZeigen(antwort.vorschau);
      speichern.disabled = false;
    } catch (e) {
      if (!aktuell()) return;
      if (speichernModus) {
        speichernSperren(false);
        speichern.disabled = false;
      }
      if (e instanceof NichtAngemeldet) { dialog.close(); return zeigeAnmeldung("Bitte erneut anmelden."); }
      if (nummer === stand) meldung.textContent = e instanceof Verbindungsfehler && speichernModus
        ? "Keine Verbindung – ob gespeichert wurde, ist unklar. Bitte die Vorschau neu anzeigen." : e.message;
      if (speichernModus && e.status === 409 && e.daten?.vorschau && geprueft) {
        // Folgen geändert: neue Vorschau zeigen; "Speichern" bestätigt dann genau diese.
        geprueft = { ...geprueft, vorschau_stand: e.daten.vorschau_stand };
        folgenZeigen(e.daten.vorschau);
        speichern.disabled = false;
      } else if (speichernModus && (e.status === 409 || e instanceof Verbindungsfehler)) {
        geprueft = null; speichern.disabled = true; vorschauBox.replaceChildren();
      }
    }
  }
  // Nach dem Speichern: neuen Zeitpunkt bestätigen; der Tagesdialog dahinter zeigt einen alten Stand und schließt.
  function gespeichertZeigen(termin) {
    speichertGerade = false;
    document.getElementById("tag-dialog")?.close();
    const fertig = el("button", { type: "button", class: "primary", onclick: () => dialog.close() }, "Fertig");
    dialog.replaceChildren(
      el("div", { class: "dialog-head" }, el("h2", { id: "termin-dialog-titel" }, `Umgeplant: ${t.titel}`)),
      el("p", { class: "pill sim" }, "Simulation – im Kalender wird noch nichts geändert"),
      el("p", { role: "status" }, `✓ Gespeichert. Neuer Zeitpunkt: ${termin.neu} (bisher ${termin.bisher}).`),
      fensterFuss(fertig));
    fertig.focus();
    route();
  }
  for (const f of [datum, von, bis]) {
    f.addEventListener("input", () => { stand++; geprueft = null; speichern.disabled = true; vorschauBox.replaceChildren(); dauerZeigen(); });
  }
  speichern.addEventListener("click", () => senden(true));
  dialog.replaceChildren(
    el("div", { class: "dialog-head" }, el("h2", { id: "termin-dialog-titel" }, `Umplanen: ${t.titel}`), abbrechen),
    el("p", { class: "pill sim" }, "Simulation – im Kalender wird noch nichts geändert"),
    el("div", { class: "einstellungen" },
      feldZeile("Datum", "u-datum", datum),
      el("div", { class: "rhythmus-raster zeitraum-daten" }, feldZeile("Beginn", "u-von", von), feldZeile("Ende", "u-bis", bis)),
      dauer,
      el("div", { class: "actions links" }, vorschauKnopf),
      vorschauBox,
      el("p", { class: "small muted" }, "Andere Teilnehmer werden dabei nicht benachrichtigt. Wiederkehrende Termine bitte im Kalender ändern."),
      // Speichern steht unter den Folgen: erst lesen, dann bestätigen.
      fensterFuss(meldung, speichern)));
  dauerZeigen();
  dialog.showModal();
}

// ---------- Profil: eine Liste mit dem aktuellen Stand, je Thema eine Seite ----------
// Das Küchentablet sieht nur Anmeldung, Darstellung und Changelog auf einer Seite. Alles andere ist nur für Eltern;
// das prüft der Server, die Oberfläche blendet es nur aus.
const PROFIL_PFAD = "#/profil";
const PROFIL_SEITEN = {  // Adresse hinter #/profil/ → Titel, Erklärung hinter dem „i“
  familie: { titel: "Kinder und Erwachsene", info: "Neue Kinder haben zunächst an keinem Tag Betreuung; den Wochenrhythmus im Profil pflegen. Termine erscheinen nach „Kalender abrufen“ beim Datenstand, das Essen nach „MensaMax abrufen“." },
  mensamax: { titel: "MensaMax-Konten", info: "Konto und Kennwort stehen beim jeweiligen Kind." },
  automatik: { titel: "Automatisch bestellen" },
  fristen: { titel: "Bestellfristen", info: "Leer lassen, solange die Frist nicht bekannt ist. Die Vorschau beim Planen nennt sie dann." },
  quellen: { titel: "Google Kalender" },
  arbeitskalender: { titel: "Mein Arbeitskalender" },
  nachrichten: { titel: "Nachrichten und Erinnerung" },
  darstellung: { titel: "Darstellung", info: "Gilt für dieses Gerät. Dashboard: große Übersicht für den Bildschirm in der Küche, alle Funktionen bleiben." },
  offline: { titel: "Ohne Netz" },
  konto: { titel: "Angemeldet" },
  changelog: { titel: "Changelog" },
  erweitert: { titel: "Erweitert" },
};

// Kopf einer Seite im Profil. Persönliches Handy: flache Kopfzeile wie überall, davor der Pfeil zurück; sonst Titel und „‹ Profil“.
function profilKopf(titel, { info = null, ziel = null, zielName = "Profil", id = null } = {}) {
  if (persoenlichesHandy()) {
    const erklaerung = info ? infoKnopf(info) : null;
    return [el("header", { class: "handy-kopf profil-kopf" }, ziel ? zurueckPfeil(ziel, zielName) : null,
      el("h1", { class: "handy-seitentitel", id }, titel), erklaerung?.knopf), erklaerung?.absatz].filter(Boolean);
  }
  const kopf = el("h1", { id }, titel);
  return [el("div", { class: "view-head" }, el("div", {}, ...(info ? mitInfo(kopf, info) : [kopf])),
    ziel ? el("a", { class: "handy-zurueck", href: ziel }, icon("links"), zielName) : null)];
}
function profilSeitenKopf(bereich, eintrag = null) {
  const { titel, info } = PROFIL_SEITEN[bereich];
  // Am Handy ersetzt ein geöffneter Eintrag die Liste der Familie; der Pfeil führt dorthin zurück.
  if (eintrag && persoenlichesHandy()) {
    return profilKopf({ kind: "Kind", person: "Erwachsene Person", kalender: "Gemeinsamer Kalender" }[eintrag.typ], { ziel: "#/profil/familie", zielName: titel });
  }
  return profilKopf(titel, { info, ziel: PROFIL_PFAD });
}

function zeichneProfil(r) {
  if (zustand.rolle !== "eltern") return zeichneGeraetezugang();
  const bereich = r.bereich;
  if (bereich === "familie") return zeichneFamilie(r);
  if (bereich === "quellen") return zeichneQuellen();
  if (bereich === "mensamax") return zeichneMensamaxKonten();
  const nurEcht = ["automatik", "arbeitskalender"].includes(bereich) && !zustand.lesebetrieb;
  if (bereich === "liste" || nurEcht || (bereich === "offline" && !FERNZUGANG)) return zeichneProfilListe();
  const seiten = { automatik: () => [automatikKarte()], arbeitskalender: () => [arbeitskalenderKarte()], fristen: () => [einstellungenKarte("fristen")],
    erweitert: () => [einstellungenKarte("erweitert")], nachrichten: nachrichtenKarten, darstellung: () => [darstellungKarte()], offline: () => [geraetKarte()],
    konto: () => [kontoKarte(), FERNZUGANG ? null : zugangKarte()], changelog: () => [neuKarte()] };
  inhalt.replaceChildren(...profilSeitenKopf(bereich), el("div", { class: "profil-seite" }, seiten[bereich]()));
}

function zeichneGeraetezugang() {
  const karte = (titel, info, inhaltTeil) => el("div", { class: "profil-abschnitt" }, ...(info ? mitInfo(el("h2", {}, titel), info) : [el("h2", {}, titel)]), inhaltTeil);
  inhalt.replaceChildren(...profilKopf("Profil"), el("div", { class: "profil-raster" },
    karte("Angemeldet", "Den Code des Familienbildschirms legen die Eltern beim Start von homebase fest.", kontoKarte()),
    karte("Darstellung", PROFIL_SEITEN.darstellung.info, darstellungKarte()), karte("Changelog", null, neuKarte())));
}

// --- Bedienelemente (Regel in DESIGN.md, „Auswählen und Einschalten“) ---
// Schiebeschalter: wirkt sofort, ohne „Speichern“. Ein Haken gilt dagegen erst mit „Speichern“ oder gehört zu einer Mehrfachauswahl.
function schalter(feld, text) {
  feld.setAttribute("role", "switch");
  return el("div", { class: "schalter" }, el("label", { for: feld.id }, text), feld);
}
// Eine von zwei bis vier Möglichkeiten, im Aussehen der Auswahl in Essen und Ausnahmen. Ab fünf Möglichkeiten: Auswahlliste.
function wahlKnoepfe(id, legende, optionen, wert, beiWahl) {
  return el("div", { class: "bestellung wahl" }, el("fieldset", { class: "chips", id }, el("legend", {}, legende),
    optionen.map(([w, text]) => el("label", { class: "chip", for: `${id}-${w}` },
      el("input", { type: "radio", name: id, id: `${id}-${w}`, value: w, checked: w === wert, onchange: () => beiWahl(w) }), text))));
}
// Gruppe zusammengehöriger Felder mit Titel und optionaler Erklärung hinter einem „i“ im Titel.
function gruppe(titel, hinweis, ...teile) {
  if (!hinweis) return el("fieldset", { class: "gruppe" }, el("legend", {}, titel), ...teile);
  const { knopf, absatz } = infoKnopf(hinweis);
  return el("fieldset", { class: "gruppe" }, el("legend", {}, el("span", { class: "titel-zeile" }, titel, knopf)), absatz, ...teile);
}
// Die eine Leiste zum Speichern einer Seite: Sie erscheint erst mit der ersten Änderung und steht am Handy über der Navigation.
function speicherLeiste(speichern, verwerfen, { offen = false, gesperrt = false } = {}) {
  return el("fieldset", { class: "speicherleiste", hidden: !offen, disabled: gesperrt }, speichern,
    el("button", { type: "button", class: "ghost", onclick: verwerfen }, "Verwerfen"), el("span", { class: "small geaendert-wort" }, "Geändert"));
}
// Die Leiste verschwindet nach dem Speichern samt Knopf; der Fokus geht auf die Rückmeldung.
function gespeichertMelden(status) {
  status.textContent = "Gespeichert.";
  status.tabIndex = -1;
  if ([null, document.body].includes(document.activeElement) || document.activeElement.closest("[hidden], :disabled")) status.focus({ preventScroll: true });
}
// Ganze Zahlen innerhalb von min und max; sonst Meldung in Worten und Fokus auf dem Feld.
function zahlenPruefen(meldung, felder) {
  for (const [feld, name] of felder) {
    const text = feld.value.trim(), leerErlaubt = !feld.required && "leer" in feld.dataset;
    const ok = feld.validity.badInput ? false : text === "" ? leerErlaubt : /^\d+$/.test(text) && Number(text) >= Number(feld.min) && Number(text) <= Number(feld.max);
    if (ok) { feld.removeAttribute("aria-invalid"); continue; }
    meldung.textContent = `${name}: bitte eine ganze Zahl von ${feld.min} bis ${feld.max} eingeben.`;
    feld.setAttribute("aria-invalid", "true");
    feld.focus();
    return false;
  }
  return true;
}

// Ungespeicherte Eingaben der Seiten im Profil und des Wochenrhythmus. Wie bei der Familie bleiben sie beim Verlassen der Seite
// stehen, bis „Speichern“ oder „Verwerfen“; die Liste nennt sie „Nicht gespeichert“. Mit dem Abmelden sind sie weg.
const profilEntwuerfe = { sitzung: null, eintraege: new Map() };
function profilEntwurfsliste() {
  if (profilEntwuerfe.sitzung !== zustand.sitzung) {
    profilEntwuerfe.sitzung = zustand.sitzung;
    profilEntwuerfe.eintraege.clear();
  }
  return profilEntwuerfe.eintraege;
}
function formularEntwurf(name, form, speichern) {
  const felder = () => [...form.elements].filter((f) => f.id && f.matches("input, select"));
  const stand = () => Object.fromEntries(felder().map((f) => [f.id, f.type === "checkbox" ? f.checked : f.value]));
  const setzen = (werte) => felder().forEach((f) => { if (f.id in werte) { if (f.type === "checkbox") f.checked = werte[f.id]; else f.value = werte[f.id]; } });
  let basis = null, geladen = null;
  const leiste = speicherLeiste(speichern, () => { profilEntwurfsliste().delete(name); route(); inhalt.focus({ preventScroll: true }); });
  form.append(leiste);
  const pruefen = () => {
    if (!basis) return;
    const werte = stand();
    const anders = !gleich(werte, basis);
    leiste.hidden = !anders;
    if (anders) profilEntwurfsliste().set(name, { werte, geladen }); else profilEntwurfsliste().delete(name);
  };
  const ausgang = (daten, fuellen) => { geladen = daten; fuellen(daten); basis = stand(); };
  for (const art of ["input", "change"]) form.addEventListener(art, pruefen);
  return {
    // Erster Stand vom Server; ein Entwurf kommt mit dem Ausgangsstand zurück, auf dem er beruht.
    laden(daten, fuellen) {
      const entwurf = profilEntwurfsliste().get(name);
      ausgang(entwurf ? entwurf.geladen : daten, fuellen);
      if (entwurf) setzen(entwurf.werte);
      pruefen();
    },
    gespeichert(daten, fuellen) { ausgang(daten, fuellen); pruefen(); },
    // Der gespeicherte Stand hat sich anderswo geändert: Eingaben bleiben, gemessen wird ab jetzt am neuen Stand.
    ausgangNeu(daten, fuellen) { const werte = stand(); ausgang(daten, fuellen); setzen(werte); pruefen(); },
  };
}

// --- Liste ---
// Letzter bekannter Stand je Zeile, damit er beim Zurückkommen gleich dasteht. Jede gesendete Änderung verwirft ihn (apiAntwort).
const profilStand = { sitzung: null, werte: new Map() };

function zeichneProfilListe() {
  if (profilStand.sitzung !== zustand.sitzung) { profilStand.sitzung = zustand.sitzung; profilStand.werte.clear(); }
  const sitzung = zustand.sitzung, echt = zustand.lesebetrieb, entwuerfe = profilEntwurfsliste(), felder = new Map();
  const setzen = (feld, { text, art = null, zeichen = null }) => feld.replaceChildren(...(zeichen || []),
    zeichen ? el("span", { class: "visually-hidden" }, text) : el("span", { class: art ? `chip ${art}` : "small muted" }, text));
  const ungespeichert = { text: "Nicht gespeichert", art: "offen" };
  const zeile = (name, { titel = PROFIL_SEITEN[name]?.titel, pfad = `${PROFIL_PFAD}/${name}`, wert = null } = {}) => {
    const feld = el("span", { class: "profil-wert" });
    const entwurf = name === "familie" ? familieEntwurfsliste().size : entwuerfe.has(name);
    if (entwurf) setzen(feld, ungespeichert);
    else if (wert) setzen(feld, wert);
    else {
      felder.set(name, feld);
      setzen(feld, profilStand.werte.get(name) || { text: "…" });
    }
    return el("li", {}, el("a", { class: "profil-zeile", href: pfad, "data-zeile": name }, el("strong", {}, titel), feld, icon("rechts")));
  };
  const leer = { text: "" };
  const block = (titel, ...zeilen) => el("section", { class: "profil-gruppe" }, el("h2", {}, titel), el("ul", { class: "profil-liste" }, zeilen.filter(Boolean)));
  const schema = { system: "System", light: "Hell", dark: "Dunkel" }[schemaLesen()] || "System";
  inhalt.replaceChildren(...profilKopf("Profil"), el("div", { class: "profil-uebersicht" },
    block("Familie", zeile("familie"), zeile("rhythmus", { titel: "Wochenrhythmus", pfad: RHYTHMUS_PFAD, wert: leer })),
    block("Essen", zeile("mensamax"), echt ? zeile("automatik") : null, zeile("fristen")),
    block("Kalender", zeile("quellen"), echt ? zeile("arbeitskalender") : null),
    block("Dieses Gerät", zeile("nachrichten"), zeile("darstellung", { wert: { text: `${schema}, ${dashboardAktiv() ? "Dashboard" : "Normal"}` } }),
      FERNZUGANG ? zeile("offline", { wert: { text: offlineErlaubt() ? "Letzter Stand gespeichert" : "Aus" } }) : null),
    block("Konto und App", zeile("konto", { wert: { text: zustand.person?.name || "Eltern" } }), zeile("changelog"), zeile("erweitert", { wert: leer }))));

  const eintragen = (name, wert) => {
    profilStand.werte.set(name, wert);
    const feld = felder.get(name);
    if (feld?.isConnected) setzen(feld, wert);
  };
  // Scheitert ein Abruf, ist nur dieser Stand unbekannt; die Liste bleibt bedienbar.
  const holen = (namen, abruf, auswerten) => abruf.then((daten) => {
    if (sitzung === zustand.sitzung) Object.entries(auswerten(daten)).forEach(([name, wert]) => eintragen(name, wert));
  }).catch((fehler) => {
    if (sitzung !== zustand.sitzung) return;
    if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
    for (const name of namen) eintragen(name, fehler.status === 403 ? { text: "Nur mit persönlichem Zugang" } : { text: "Stand unbekannt", art: "offen" });
  });
  const lesen = (pfad) => api(pfad, { nebenbei: true });
  holen(["familie", "mensamax", "quellen"], Promise.all([lesen("/api/familie"), kinderzeichenLaden()]).then(([f]) => f), familieWerte);
  if (echt) {
    holen(["automatik"], lesen("/api/essen/automatik"), (a) => ({ automatik: a.seitencheck && a.ein ? { text: "Pausiert", art: "offen" }
      : a.ein && !a.verfuegbar ? { text: "An, wirkt noch nicht", art: "offen" } : { text: a.ein ? "An" : "Aus" } }));
    holen(["arbeitskalender"], lesen("/api/arbeitskalender"), (a) => ({ arbeitskalender: a.ein && a.hindernis ? { text: "An, wirkt noch nicht", art: "offen" }
      : { text: a.ein ? "An" : "Aus" } }));
  }
  const push = pushMoeglich() ? pushLaden().then((modul) => modul.abgleichen()) : Promise.resolve(null);
  const einstellungen = lesen("/api/einstellungen");
  holen(["fristen"], einstellungen, (e) => ({ fristen: fristWert(e) }));
  holen(["nachrichten"], Promise.all([einstellungen, push]), ([e, stand]) => ({ nachrichten: !pushMoeglich() ? { text: `Erinnerung ${e.erinnerung_vortag}` }
    : stand?.fehler ? { text: "Nicht zugestellt", art: "offen" } : { text: stand?.ein ? `An, ${e.erinnerung_vortag}` : "Aus" } }));
  holen(["changelog"], lesen("/api/aenderungen"), ({ tage }) => {
    const neuester = tage.find((t) => t.eintraege.length);
    return { changelog: { text: neuester ? datumKurz(neuester.datum) : "" } };
  });
}
function fristWert(e) {
  const text = (tage, bis) => `${tage === 0 ? "Am selben Tag" : tage === 1 ? "1 Tag vorher" : `${tage} Tage vorher`}, ${bis}`;
  if (e.bestellen_bis) return { text: text(e.bestellen_tage_vorher, e.bestellen_bis) };
  return { text: e.abbestellen_bis ? "Nur Abbestellen" : "Nicht gesetzt" };
}
function familieWerte(f) {
  if (f.familie_aendern === false) return Object.fromEntries(["familie", "mensamax", "quellen"].map((n) => [n, { text: "Hier gesperrt" }]));
  const mitEssen = f.kinder.filter((k) => k.essen !== false), mitKonto = mitEssen.filter((k) => k.mensamax);
  const fehlt = mitKonto.filter((k) => k.kennwort === "fehlt"), unbekannt = mitKonto.some((k) => k.kennwort === "unbekannt");
  const mensamax = fehlt.length ? { text: fehlt.length === 1 ? `${fehlt[0].name}: Kennwort fehlt` : `${fehlt.length} Kennwörter fehlen`, art: "offen" }
    : unbekannt ? { text: "Stand unbekannt", art: "offen" } : { text: !mitKonto.length ? "Kein Konto" : mitKonto.length === 1 ? "1 Konto" : `${mitKonto.length} Konten` };
  const benutzt = new Set(f.kalender.filter((k) => k.google_id).map((k) => k.google_konto || "standard"));
  const zugaenge = (f.google || []).filter((g) => !benutzt.size || benutzt.has(g.konto));
  const hat = (...staende) => zugaenge.some((g) => staende.includes(g.status));
  const quellen = !f.lesebetrieb ? { text: "Demo" } : zugaenge.some((g) => g.verbindung === "wartet") ? { text: "Anmeldung läuft", art: "offen" }
    : hat("neu_verbinden") ? { text: "Neu verbinden", art: "offen" } : hat("unbekannt") ? { text: "Stand unbekannt", art: "offen" }
    : hat("fehlt") ? { text: "Nicht verbunden", art: "offen" } : { text: "Verbunden", art: "ok" };
  const offen = [...f.kinder.map((k) => ["kind", k]), ...f.personen.map((p) => ["person", p]),
    ...f.kalender.filter((k) => imGemeinsamenBereich(f, k)).map((k) => ["kalender", k])].filter(([typ, e]) => typ !== "kind" && eintragStatus(f, typ, e).art === "offen"
    && !["Google nicht verbunden", "Google: Stand unbekannt"].includes(eintragStatus(f, typ, e).text));
  const namen = [...f.kinder, ...f.personen];
  const familie = offen.length ? { text: offen.length === 1 ? `${offen[0][1].name} prüfen` : `${offen.length} Einträge prüfen`, art: "offen" }
    : namen.length > 4 ? { text: `${f.kinder.length} Kinder, ${f.personen.length} Erwachsene` }
    : { text: namen.map((n) => n.name).join(", "), zeichen: [...f.kinder.map((k) => familienZeichen(f, k, "kind")), ...f.personen.map((p) => familienZeichen(f, p, "person"))] };
  return { familie, mensamax, quellen };
}

// --- Seiten ---
async function zeichneMensamaxKonten() {
  const sitzung = zustand.sitzung, nr = ++familieNummer, hash = location.hash;
  const aktuell = () => sitzung === zustand.sitzung && nr === familieNummer && location.hash === hash;
  const kopf = profilSeitenKopf("mensamax");
  const geladen = await familieLaden(kopf, aktuell);
  if (!geladen) return;
  await kinderzeichenLaden();
  if (!aktuell()) return;
  inhalt.replaceChildren(...kopf, el("section", { class: "panel", "aria-label": "MensaMax-Konten" },
    geladen.kinder.length ? el("ul", { class: "familie-liste-eintraege" }, geladen.kinder.map((k) => familienZeile(geladen, "kind", k)))
      : el("p", { class: "small muted" }, "Noch kein Kind eingetragen.")));
}

function darstellungKarte() {
  return el("section", { class: "panel", "aria-label": "Darstellung" },
    wahlKnoepfe("schema", "Farbschema", [["system", "System"], ["light", "Hell"], ["dark", "Dunkel"]], schemaLesen(), schemaSetzen),
    wahlKnoepfe("ansicht", "Ansicht", [["normal", "Normal"], ["dashboard", "Dashboard"]], dashboardAktiv() ? "dashboard" : "normal",
      (wert) => dashboardSetzen(wert === "dashboard")));
}

function kontoKarte() {
  const eltern = zustand.rolle === "eltern";
  return el("section", { class: "panel", "aria-label": "Angemeldet" },
    el("p", {}, zustand.person ? `Persönlicher Zugang · ${zustand.person.name}` :
      eltern ? "Zugang Eltern – alle Angaben und Einstellungen." : "Zugang Küchentablet – alles für den Alltag; Familie und Einstellungen nur mit Eltern-Zugang."),
    FERNZUGANG ? el("p", { class: "small muted" }, "Von unterwegs, angemeldet über Cloudflare. Abmelden beendet auch die Anmeldung bei Cloudflare. Zugangscodes gibt es nur im Heimnetz.") : null,
    el("div", { class: "actions links" }, el("button", { type: "button", class: "ghost", onclick: abmelden }, "Abmelden")));
}

// Alles auf dieser Seite gilt sofort: die Schalter für dieses Gerät und die Uhrzeit für alle.
function nachrichtenKarten() {
  const platz = el("div", { class: "push-platz" });
  if (pushMoeglich()) {
    pushLaden().then((push) => { if (platz.isConnected) platz.append(push.karte()); })
      .catch(() => { platz.replaceChildren(el("p", { class: "small", role: "status" }, "Nachrichten auf dieses Gerät: nicht geladen. Bitte die Seite neu laden.")); });
  }
  return [platz, erinnerungKarte()];
}
function erinnerungKarte() {
  const meldung = el("p", { class: "form-meldung", role: "alert" });
  const status = el("p", { class: "small ok-text", role: "status" });
  const sitzung = zustand.sitzung;
  let geladen = null, gewuenscht = null, laeuft = false;
  // Änderungen während des Speicherns gehen danach hinaus; es gilt immer die zuletzt eingegebene Uhrzeit.
  const speichern = async () => {
    if (laeuft) return;
    laeuft = true;
    meldung.textContent = "";
    status.textContent = "Wird gespeichert …";
    try {
      while (gewuenscht !== geladen) {
        const neu = await api("/api/einstellungen", { method: "PUT", body: JSON.stringify({ erinnerung_vortag: gewuenscht }) });
        if (sitzung !== zustand.sitzung) return;
        geladen = neu.erinnerung_vortag;
      }
      status.textContent = "Gespeichert.";
    } catch (fehler) {
      if (sitzung !== zustand.sitzung) return;
      if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
      status.textContent = "";
      meldung.textContent = `Nicht gespeichert: ${fehler.message}`;
      if (!(fehler instanceof Verbindungsfehler)) zeit.value = gewuenscht = geladen;
    } finally { laeuft = false; }
  };
  const zeit = zeitEingabe({ id: "e-erinnerung", name: "erinnerung_vortag", required: true, bei: (wert) => {
    if (!wert) { zeit.value = gewuenscht = geladen; meldung.textContent = "Bitte eine Uhrzeit angeben."; return; }
    gewuenscht = wert;
    speichern();
  } });
  zeit.disabled = true;
  api("/api/einstellungen").then((e) => {
    if (sitzung !== zustand.sitzung) return;
    zeit.value = gewuenscht = geladen = e.erinnerung_vortag;
    zeit.disabled = false;
  }).catch((fehler) => {
    if (sitzung !== zustand.sitzung) return;
    if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
    meldung.textContent = `Uhrzeit nicht geladen: ${fehler.message}`;
  });
  return el("section", { class: "panel", id: "erinnerung", "aria-label": "Erinnerung am Vorabend" },
    ...mitInfo(el("label", { for: "e-erinnerung" }, "Erinnern am Vorabend um"),
      "Nachricht, wenn für morgen Bringen, Abholung oder Essen offen ist, vor einer Essensfrist auch früher. Die Uhrzeit gilt für beide Eltern, eingeschaltet wird je Gerät."),
    zeit, meldung, status);
}

// Changelog (CHANGELOG.md): der neueste Tag steht offen da, frühere eingeklappt. Öffnet sich nie von selbst.
// Technische Einträge erscheinen nur mit dem Schalter; er gilt, bis man die Ansicht verlässt.
function neuKarte() {
  const feld = el("input", { type: "checkbox", id: "neu-technisch" });
  const haken = schalter(feld, "Technische Änderungen anzeigen");
  haken.hidden = true;
  const liste = el("div", { class: "neu-liste" }, el("p", { class: "small muted", role: "status" }, "Lädt …"));
  const punkte = (texte) => el("ul", {}, texte.map((text) => el("li", {}, text)));
  const tagZeigen = (t) => [el("h3", {}, new Date(`${t.datum}T12:00:00`).toLocaleDateString("de-DE", { day: "numeric", month: "long", year: "numeric" })),
    ...(t.eintraege.length ? [punkte(t.eintraege)] : []),
    ...(feld.checked && t.technisch.length ? [el("div", { class: "neu-technisch small" }, el("h4", {}, "Technisch"), punkte(t.technisch))] : [])];
  const zeichnen = (tage) => {
    const offen = Boolean(liste.querySelector("details")?.open);
    const [neuester, ...frueher] = tage.filter((t) => t.eintraege.length || feld.checked);
    liste.replaceChildren(...(neuester ? tagZeigen(neuester) : [el("p", { class: "small muted" }, "Noch keine Einträge.")]),
      ...(frueher.length ? [el("details", { class: "familie-details", open: offen }, el("summary", {}, "Frühere Änderungen"),
        el("div", { class: "neu-liste" }, frueher.flatMap(tagZeigen)))] : []));
  };
  const sitzung = zustand.sitzung;
  // nebenbei: Fehlt nur das Changelog, meldet das die Karte; der Rest des Profils bleibt auch am Fernzugang bedienbar.
  api("/api/aenderungen", { nebenbei: true }).then(({ tage }) => {
    if (sitzung !== zustand.sitzung) return;
    zeichnen(tage);
    haken.hidden = !tage.some((t) => t.technisch.length);
    feld.addEventListener("change", () => zeichnen(tage));
  }).catch((fehler) => {
    if (sitzung !== zustand.sitzung) return;
    if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
    liste.replaceChildren(el("p", { class: "small", role: "status" }, `Nicht abrufbar: ${fehler.message}`));
  });
  return el("section", { class: "panel", "aria-label": "Changelog" }, haken, liste);
}

// Fernzugang: Offline-Stand nur auf eigenen Geräten, pro Browser eingeschaltet. Zugangscodes gibt es hier nicht.
function geraetKarte() {
  const feld = el("input", { type: "checkbox", id: "offline-erlaubt", checked: offlineErlaubt() });
  const status = el("p", { class: "small", role: "status" });
  const text = () => offlineErlaubt()
    ? "Eingeschaltet: Ohne Netz zeigt homebase den letzten Stand (höchstens 7 Tage alt, als veraltet gekennzeichnet)."
    : "Ausgeschaltet: Auf diesem Gerät wird nichts gespeichert. Ohne Netz zeigt homebase keine Familiendaten.";
  status.textContent = text();
  feld.addEventListener("change", () => {
    offlineErlauben(feld.checked);
    // Der zuletzt gezeigte Stand behält seine ursprüngliche Abrufzeit (Codex-Review PR #15); älter als 7 Tage wird er nicht gespeichert.
    const abgerufen = zustand.letzterAbruf?.getTime();
    if (feld.checked && zustand.letzteDaten && !zustand.offlineAnzeige && abgerufen) {
      standSpeichern(zustand.letzteDaten.route, zustand.letzteDaten.daten, abgerufen);
    }
    status.textContent = text();
  });
  return el("section", { class: "panel", "aria-label": "Dieses Gerät" },
    schalter(feld, "Das ist mein Gerät: letzten Stand offline speichern"),
    // Folgen der Einstellung: bleiben sichtbar (DESIGN.md, Hinweise hinter „i“)
    el("p", { class: "small muted" }, "Nur auf eigenen Geräten. Beim Abmelden wird der gespeicherte Stand gelöscht."),
    status);
}

// Der Server prüft den bisherigen Code und speichert nur einen Hash.
function zugangKarte() {
  const persoenlich = Boolean(zustand.person);
  const meldung = el("p", { class: "form-meldung", role: "alert" });
  const status = el("p", { class: "small ok-text", role: "status" });
  // Zustand (lädt, nicht möglich, Fehler) und, sobald der Code änderbar ist, die Folgen des Änderns: bleibt sichtbar (DESIGN.md)
  const info = el("p", { class: "small muted" }, "Lädt …");
  const feld = (id, name, autocomplete) => el("input", { id, name, type: "password", autocomplete, required: true, maxlength: 200 });
  const form = el("form", { class: "einstellungen", novalidate: true, hidden: true },
    el("label", { for: "z-aktuell" }, "Bisheriger Code"),
    feld("z-aktuell", "aktuell", "current-password"),
    el("label", { for: "z-neu" }, "Neuer Code (mindestens 8 Zeichen)"),
    feld("z-neu", "neu", "new-password"),
    el("label", { for: "z-wiederholung" }, "Neuen Code wiederholen"),
    feld("z-wiederholung", "wiederholung", "new-password"),
    meldung, status,
    el("div", { class: "actions links" }, el("button", { type: "submit", class: "primary" }, "Code ändern")));
  const sitzung = zustand.sitzung;
  const infoSetzen = (z) => {
    info.textContent = z.aenderbar
      ? `${persoenlich ? "Gilt für deinen Zugang." : "Gilt für beide Eltern."} Nach dem Ändern werden andere Geräte mit diesem Zugang abgemeldet.${z.geaendert ? ` Zuletzt geändert: ${standText(z.geaendert)}.` : ""}`
      : "Ändern ist hier noch nicht möglich: Für homebase ist kein Speicherort (Datenordner) eingerichtet. Der Code gilt so, wie er beim Start festgelegt wurde.";
    form.hidden = !z.aenderbar;
  };
  api("/api/zugangscode").then((z) => { if (sitzung === zustand.sitzung) infoSetzen(z); }).catch((fehler) => {
    if (sitzung !== zustand.sitzung) return;
    if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
    info.textContent = `Stand unbekannt: ${fehler.message}`;
  });
  form.addEventListener("submit", async (ereignis) => {
    ereignis.preventDefault();
    meldung.textContent = "";
    status.textContent = "";
    const { aktuell, neu, wiederholung } = form.elements;
    if (!aktuell.value) { meldung.textContent = "Bitte den bisherigen Code eingeben."; return aktuell.focus(); }
    if (neu.value.length < 8) { meldung.textContent = "Der neue Code braucht mindestens 8 Zeichen."; return neu.focus(); }
    if (neu.value !== wiederholung.value) { meldung.textContent = "Die beiden neuen Codes stimmen nicht überein."; return wiederholung.focus(); }
    const knopf = form.querySelector("button[type=submit]");
    knopf.disabled = true;
    try {
      const antwort = await api("/api/zugangscode", { method: "PUT", body: JSON.stringify({ aktuell: aktuell.value, neu: neu.value }) });
      if (sitzung !== zustand.sitzung) return;
      form.reset();
      infoSetzen(antwort);
      status.textContent = antwort.meldung;
      if (pushMoeglich()) pushLaden().then((push) => push.abgleichen()).catch(() => {});  // der Server hat alle Geräte dieses Zugangs abgemeldet
    } catch (fehler) {
      if (sitzung !== zustand.sitzung) return;
      if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
      meldung.textContent = fehler.message;
    } finally {
      knopf.disabled = false;
    }
  });
  return el("section", { class: "panel", "aria-labelledby": "zugang-titel" },
    el("h2", { id: "zugang-titel" }, persoenlich ? "Persönlichen Code ändern" : "Eltern-Code ändern"),
    info, form);
}

// Blocker im Arbeitskalender (docs/arbeitskalender.md): Jeder Elternteil stellt nur den eigenen ein, der Server prüft das.
function arbeitskalenderKarte() {
  const meldung = el("p", { class: "form-meldung", role: "alert" });
  const status = el("p", { class: "small ok-text", role: "status" });
  const lage = el("p", { class: "small", role: "status" }, "Lädt …");
  const ein = el("input", { type: "checkbox", id: "ak-ein" });
  const adresse = el("input", { type: "email", id: "ak-adresse", autocomplete: "off", maxlength: 200, placeholder: "name@firma.example" });
  const minuten = (id) => el("input", { type: "number", id, inputmode: "numeric", min: 0, max: 240, step: 5 });
  const vorher = minuten("ak-vorher"), nachher = minuten("ak-nachher");
  const speichern = el("button", { type: "submit", class: "primary" }, "Speichern");
  const felder = [ein, adresse, vorher, nachher, speichern];
  const sperren = (an) => felder.forEach((f) => { f.disabled = an; });
  const sitzung = zustand.sitzung;
  const form = el("form", { class: "einstellungen", novalidate: true, "aria-label": "Mein Arbeitskalender" },
    ...mitInfo(el("div", { class: "haken" }, ein, el("label", { for: "ak-ein" }, "Blocker vorschlagen")),
      "Übernimmst du durch eine Ausnahme das Bringen oder Abholen und fällt das in deine Arbeitszeit, schlägt homebase in der Vorschau einen Blocker vor. "
      + "Mit Haken bekommt deine Arbeitsadresse eine Einladung „Privat – nicht verfügbar“ ohne Kind und Grund. Ändert sich die Ausnahme, verschiebt homebase "
      + "den Blocker oder sagt ihn ab. Beginn und Ende lassen sich in der Vorschau jedes Mal anpassen."),
    el("div", { class: "feld" }, el("label", { for: "ak-adresse" }, "E-Mail-Adresse der Arbeit"), adresse),
    el("div", { class: "rhythmus-raster" },
      el("div", { class: "feld" }, el("label", { for: "ak-vorher" }, "Beginnt früher (Minuten)"), vorher),
      el("div", { class: "feld" }, el("label", { for: "ak-nachher" }, "Dauert länger (Minuten)"), nachher)),
    lage, meldung, status);
  const entwurf = formularEntwurf("arbeitskalender", form, speichern);
  const zeigen = (a) => {
    ein.checked = a.ein; adresse.value = a.adresse; vorher.value = a.vorher; nachher.value = a.nachher;
    lage.textContent = a.hindernis || "";
  };
  const laden = async () => {
    sperren(true);
    try {
      const a = await api("/api/arbeitskalender");
      if (sitzung !== zustand.sitzung) return;
      entwurf.laden(a, zeigen);
      sperren(false);
    } catch (fehler) {
      if (sitzung !== zustand.sitzung) return;
      if (fehler instanceof NichtAngemeldet) { zeigeAnmeldung("Bitte erneut anmelden."); return; }
      lage.textContent = fehler.status === 403 ? fehler.message : `Nicht geladen: ${fehler.message} Bitte die Seite neu laden.`;
    }
  };
  form.addEventListener("submit", async (ereignis) => {
    ereignis.preventDefault();
    meldung.textContent = status.textContent = "";
    const zahl = (f) => (/^\d+$/.test(f.value.trim()) ? Number(f.value) : null);
    if (!zahlenPruefen(meldung, [[vorher, "Beginnt früher"], [nachher, "Dauert länger"]])) return;
    sperren(true);
    try {
      const a = await api("/api/arbeitskalender", { method: "PUT",
        body: JSON.stringify({ ein: ein.checked, adresse: adresse.value.trim(), vorher: zahl(vorher), nachher: zahl(nachher) }) });
      if (sitzung !== zustand.sitzung) return;
      entwurf.gespeichert(a, zeigen);
      gespeichertMelden(status);
    } catch (fehler) {
      if (sitzung !== zustand.sitzung) return;
      if (fehler instanceof NichtAngemeldet) { zeigeAnmeldung("Bitte erneut anmelden."); return; }
      meldung.textContent = fehler instanceof Verbindungsfehler ? "Keine Verbindung. Ob gespeichert wurde, ist unklar. Bitte erneut speichern." : fehler.message;
    }
    sperren(false);
  });
  laden();
  return el("section", { class: "panel einstellungen-panel", id: "arbeitskalender" }, form);
}

const ZEITRAEUME = [["2w", "2 Wochen"], ["1m", "1 Monat"], ["3m", "3 Monate"], ["6m", "6 Monate"], ["12m", "12 Monate"]];

// Automatisch bestellen (nur Eltern): einmal je Woche die Essen einer Woche im Voraus bei MensaMax bestellen.
// Der Server prüft Rechte und Werte und bestellt selbst; hier nur Einstellung und Ergebnis.
// Auffrischen der offenen Automatik-Seite (Profil → Automatisch bestellen); während eines Laufs öfter. Tests können es verkürzen.
const AUTOMATIK_TAKT_MS = Number(window.HOMEBASE_AUTOMATIK_TAKT_MS) || 30000;
const AUTOMATIK_TAKT_LAUF_MS = Math.min(5000, AUTOMATIK_TAKT_MS);
function automatikKarte() {
  const meldung = el("p", { class: "form-meldung", role: "alert" });
  const status = el("p", { class: "small ok-text", role: "status" });
  const lage = el("p", { class: "small", role: "status" }, "Lädt …");
  const ergebnisse = el("div", { class: "automatik-ergebnisse" });
  // Seitencheck und Bestandsvergleich: geänderte MensaMax-Seite (Automatik pausiert) und Änderungen bei MensaMax ohne homebase.
  const warnungen = el("div", { class: "automatik-warnungen", role: "status" });
  const ein = el("input", { type: "checkbox", id: "a-ein", name: "ein" });
  const wochen = el("select", { id: "a-wochen", name: "wochen_voraus" },
    [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12].map((n) => el("option", { value: String(n) }, n === 1 ? "1 Woche" : `${n} Wochen`)));
  const preis = el("input", { id: "a-preis", name: "preis_max", type: "text", inputmode: "decimal", autocomplete: "off",
    placeholder: "z. B. 4,00", maxlength: 6, "aria-describedby": "a-preis-hinweis" });
  // Erst nach dem Laden speicherbar: Ohne geladenen Stand könnten Standardwerte eine gespeicherte Einstellung überschreiben.
  const speichern = el("button", { type: "submit", class: "primary", disabled: true }, "Speichern");
  const preisInfo = infoKnopf("Kostet ein Essen mehr oder ändert sich der Preis vor dem Bestellen, bestellt homebase diesen Tag nicht und nennt den Grund.");
  preisInfo.absatz.id = "a-preis-hinweis";
  preisInfo.knopf.setAttribute("aria-controls", "a-preis-hinweis");
  const form = el("form", { class: "einstellungen", novalidate: true, "aria-label": "Automatisch bestellen" },
    ...mitInfo(el("div", { class: "haken" }, ein, el("label", { for: "a-ein" }, "Automatisch bestellen")),
      "Nur an Tagen mit Betreuung und Essen laut Wochenrhythmus und ohne Ausnahme (bleibt zuhause, Schließtag, isst nicht mit). "
      + "homebase prüft jeden Tag einzeln und danach in MensaMax. In homebase abbestellte Tage bleiben aus, bis sie dort wieder bestellt sind. "
      + "Was direkt bei MensaMax abbestellt wurde, erkennt homebase nicht."),
    // Wirkung der Einstellung (kostenpflichtig): bleibt sichtbar (DESIGN.md, Hinweise hinter „i“)
    el("p", { class: "small muted" }, "Bestellt jeden Montag ab 6:30 Uhr automatisch, nur bestellen, nie abbestellen."),
    el("div", { class: "rhythmus-raster" },
      el("div", { class: "feld" }, el("label", { for: "a-wochen" }, "Wie weit im Voraus"), wochen),
      el("div", { class: "feld" }, el("div", { class: "titel-zeile" }, el("label", { for: "a-preis" }, "Preisgrenze je Essen (€)"), preisInfo.knopf), preis)),
    preisInfo.absatz,
    lage, warnungen, meldung, status, ergebnisse);
  const entwurf = formularEntwurf("automatik", form, speichern);
  const sitzung = zustand.sitzung;
  const centAus = (text) => {
    const t = text.trim().replace("€", "").trim();
    if (!t) return null;
    if (!/^[0-9]{1,2}([,.][0-9]{1,2})?$/.test(t)) return NaN;
    return Math.round(Number(t.replace(",", ".")) * 100);
  };
  let geladen = null;  // Stand beim Laden: der Server übernimmt nur die hier geänderten Felder
  const preisText = (cent) => (cent == null ? "" : (cent / 100).toFixed(2).replace(".", ","));
  const FELDER = {
    ein: { lesen: () => ein.checked, setzen: (w) => { ein.checked = w; }, text: (w) => (w ? "eingeschaltet" : "ausgeschaltet") },
    wochen_voraus: { lesen: () => Number(wochen.value), setzen: (w) => { wochen.value = String(w); },
      text: (w) => (w === 1 ? "1 Woche" : `${w} Wochen`) },
    preis_max_cent: { lesen: () => centAus(preis.value), setzen: (w) => { preis.value = preisText(w); },
      text: (w) => (w == null ? "keine Preisgrenze" : `${preisText(w)} €`) },
  };
  const felderSetzen = (a) => {
    geladen = { ein: a.ein, wochen_voraus: a.wochen_voraus, preis_max_cent: a.preis_max_cent };
    for (const [feld, f] of Object.entries(FELDER)) f.setzen(a[feld]);
  };
  // Nach dem Speichern oder dem Neuladen nach unklarem Ausgang gilt der Stand des Servers, ein Entwurf ist erledigt.
  const zeigen = (a) => {
    entwurf.gespeichert(a, felderSetzen);
    statusZeigen(a);
  };
  // Beim Auffrischen: Felder, die hier niemand geändert hat, folgen dem gespeicherten Stand (samt Ausgangsstand) – sonst ginge ein
  // sichtbarer Wert beim Speichern als „unverändert“ verloren. Hat jemand hier etwas geändert und anderswo wurde dasselbe Feld
  // gespeichert, bleibt die Eingabe stehen und der Unterschied steht ausdrücklich da; Speichern übernimmt dann die Eingabe.
  const felderAbgleichen = (a) => {
    if (!geladen) return;
    if (Object.keys(FELDER).every((feld) => a[feld] === geladen[feld])) return;
    const konflikte = [];
    for (const [feld, f] of Object.entries(FELDER)) {
      if (a[feld] === geladen[feld]) continue;
      if (f.lesen() === geladen[feld]) f.setzen(a[feld]);
      else if (f.lesen() !== a[feld]) konflikte.push(`„${feld === "ein" ? "Automatisch bestellen" : feld === "wochen_voraus" ? "Wie weit im Voraus" : "Preisgrenze"}“ ist inzwischen gespeichert als ${f.text(a[feld])}`);
      geladen[feld] = a[feld];
    }
    if (konflikte.length) {
      meldung.textContent = `Anderswo geändert: ${konflikte.join("; ")}. Deine Eingabe hier ist noch nicht gespeichert und gilt erst nach „Speichern“.`;
    }
    entwurf.ausgangNeu(a, felderSetzen);
  };
  // Status und Ergebnisse ohne die Formularfelder: wird auch beim Auffrischen der offenen Karte genutzt (Eingaben bleiben).
  let statusStand = null;
  let ergebnisSignatur = null;
  const statusZeigen = (a) => {
    statusStand = new Date();
    const teile = [];
    if (!a.verfuegbar) teile.push("Wirkt erst, wenn Buchen bei echtem MensaMax eingeschaltet ist (macht ihr auf dem Server). Bis dahin wird nichts bestellt.");
    else if (!a.ein) teile.push("Ausgeschaltet: homebase bestellt nichts von selbst.");
    if (a.laeuft && a.laufende_zielwoche) teile.push(`Läuft gerade: Woche ab ${datumLang(a.laufende_zielwoche)}.`);
    else if (a.ein && a.naechster_lauf) {
      teile.push(`Nächste Bestellung: ${datumLang(a.naechster_lauf)} ab ${uhrzeitAus(a.naechster_lauf)} Uhr für die Woche ab ${datumLang(a.zielwoche)}.`);
    }
    // „Versucht es erneut“ nur, wenn ein weiterer Versuch tatsächlich ansteht (eingeschaltet, Buchen an, Termin bekannt).
    if (a.meldung) teile.push(`Letzter Versuch: ${a.meldung}${a.verfuegbar && a.ein && (a.naechster_lauf || a.laeuft) ? " homebase versucht es erneut." : ""}`);
    lage.textContent = teile.join(" ");
    delete lage.dataset.veraltet;
    warnungenZeigen(a);
    // Unveränderte Ergebnisse bleiben stehen (geöffnete Details und Fokus bleiben); sonst Zustand und Fokus je Woche übernehmen.
    const signatur = JSON.stringify(a.ergebnisse);
    if (signatur === ergebnisSignatur) return;
    ergebnisSignatur = signatur;
    const offen = new Set([...ergebnisse.querySelectorAll("details[open]")].map((d) => d.dataset.woche));
    const fokusWoche = ergebnisse.contains(document.activeElement) ? document.activeElement.closest("details")?.dataset.woche : null;
    ergebnisse.replaceChildren(...(a.ergebnisse.length ? [el("h3", {}, "Letzte automatische Bestellungen")] : []),
      ...a.ergebnisse.map((e) => {
        const zeilen = [
          ...e.gebucht.map((g) => el("li", {}, `Bestellt: ${g.name} · ${g.titel}`)),
          ...e.unklar.map((g) => el("li", {}, `Stand unbekannt: ${g.name} · ${g.titel} – ${g.grund}`)),
          ...e.nicht_gebucht.map((g) => el("li", {}, `Nicht bestellt: ${g.name} · ${g.titel} – ${g.grund}`)),
          ...e.uebersprungen.map((g) => el("li", {}, `Ausgelassen: ${g.name} · ${g.titel} – ${g.grund}`)),
        ];
        const kopf = e.fehler ? e.fehler
          : `${e.gebucht.length} bestellt (${euro(e.summe_cent)})${e.nicht_gebucht.length ? `, ${e.nicht_gebucht.length} nicht bestellt` : ""}`
            + `${e.unklar.length ? `, ${e.unklar.length} Stand unbekannt` : ""}${e.uebersprungen.length ? `, ${e.uebersprungen.length} ausgelassen` : ""}.`;
        return el("details", { class: "automatik-ergebnis", "data-woche": e.woche, open: offen.has(e.woche) },
          el("summary", {}, el("strong", {}, `Woche ab ${datumLang(e.woche)}: `), kopf),
          zeilen.length ? el("ul", { class: "small" }, ...zeilen) : el("p", { class: "small muted" }, "Keine Tage zu bestellen."));
      }));
    if (fokusWoche) ergebnisse.querySelector(`details[data-woche="${fokusWoche}"] summary`)?.focus();
  };
  let warnSignatur = null;
  const warnungenZeigen = (a) => {
    const signatur = JSON.stringify([a.seitencheck, a.hinweise]);
    if (signatur === warnSignatur) return;
    warnSignatur = signatur;
    const teile = [];
    if (a.seitencheck) {
      const seit = a.seitencheck.seit ? ` (seit ${datumLang(a.seitencheck.seit)}, ${uhrzeitAus(a.seitencheck.seit)} Uhr)` : "";
      teile.push(el("p", { class: "form-meldung" }, `Automatik pausiert${seit}`),
        el("p", { class: "small" }, a.seitencheck.text,
          " homebase prüft die Seite bei jedem Abruf und bestellt erst wieder, wenn sie wieder in Ordnung ist."));
    }
    if ((a.hinweise || []).length) {
      teile.push(el("h3", {}, "Bei MensaMax geändert"), el("ul", { class: "small hinweis-liste" }, ...a.hinweise.map((h) => {
        const gesehen = el("button", { type: "button", class: "ghost klein", "aria-label": `Hinweis zu ${h.name} am ${datumLang(h.datum)} als gesehen markieren` },
          "Gesehen");
        gesehen.addEventListener("click", async () => {
          gesehen.disabled = true;
          try {
            const neu = await api("/api/essen/hinweis", { method: "PUT", body: JSON.stringify({ id: h.id }) });
            if (sitzung !== zustand.sitzung) return;
            statusZeigen(neu);
          } catch (fehler) {
            if (sitzung !== zustand.sitzung) return;
            if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
            gesehen.disabled = false;
            meldung.textContent = `Hinweis nicht als gesehen gespeichert: ${fehler.message}`;
          }
        });
        return el("li", { class: "hinweis-zeile" }, el("span", {}, `${h.name}: ${h.text}`), gesehen);
      })));
    }
    warnungen.replaceChildren(...teile);
  };
  // Bis zum Laden gesperrt: Sonst überschriebe die verspätete Antwort eine schon gemachte Eingabe lautlos.
  [ein, wochen, preis].forEach((f) => { f.disabled = true; });
  form.setAttribute("aria-busy", "true");
  // Die offene Karte frischt Termin, Lauf und Ergebnisse selbst auf (während eines Laufs öfter); ungespeicherte Eingaben bleiben.
  // Scheitert das Auffrischen, steht der Stand des letzten erfolgreichen Abrufs mit Uhrzeit da.
  // speicherNummer zählt jeden begonnenen Speichervorgang: Eine Statusantwort, deren Abfrage vor dem Speichern begann, kann
  // nach „Gespeichert.“ ankommen und zeigte sonst den alten Stand (z. B. „aus“) – sie wird verworfen.
  let speichertGerade = false;
  let speicherNummer = 0;
  const auffrischenPlanen = (laeuft) => setTimeout(async () => {
    if (!form.isConnected || sitzung !== zustand.sitzung) return;
    let naechstes = laeuft;
    if (!speichertGerade && !document.hidden) {
      const nummer = speicherNummer;
      try {
        const a = await api("/api/essen/automatik");
        if (!form.isConnected || sitzung !== zustand.sitzung) return;
        if (speichertGerade || nummer !== speicherNummer) return auffrischenPlanen(a.laeuft);
        felderAbgleichen(a);
        statusZeigen(a);
        naechstes = a.laeuft;
      } catch (fehler) {
        if (!form.isConnected || sitzung !== zustand.sitzung) return;
        if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
        if (speichertGerade || nummer !== speicherNummer) return auffrischenPlanen(laeuft);
        const uhr = statusStand ? `${String(statusStand.getHours()).padStart(2, "0")}:${String(statusStand.getMinutes()).padStart(2, "0")}` : "?";
        if (!lage.dataset.veraltet) lage.append(` (Stand von ${uhr} Uhr – nicht aktualisiert: ${fehler.message})`);
        lage.dataset.veraltet = "1";
      }
    }
    auffrischenPlanen(naechstes);
  }, laeuft ? AUTOMATIK_TAKT_LAUF_MS : AUTOMATIK_TAKT_MS);
  api("/api/essen/automatik").then((a) => {
    if (sitzung !== zustand.sitzung) return;
    entwurf.laden(a, felderSetzen);
    felderAbgleichen(a);  // der Entwurf beruht vielleicht auf einem älteren Stand
    statusZeigen(a);
    [ein, wochen, preis].forEach((f) => { f.disabled = false; });
    speichern.disabled = false;
    form.removeAttribute("aria-busy");
    auffrischenPlanen(a.laeuft);
  }).catch((fehler) => {
    if (sitzung !== zustand.sitzung) return;
    if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
    lage.textContent = "";
    meldung.textContent = `Automatik nicht geladen: ${fehler.message} Speichern ist erst nach dem Laden möglich – bitte die Seite neu laden.`;
  });
  form.addEventListener("submit", async (ereignis) => {
    ereignis.preventDefault();
    if (!geladen) return;
    meldung.textContent = "";
    status.textContent = "";
    const cent = centAus(preis.value);
    if (Number.isNaN(cent)) {
      meldung.textContent = "Preisgrenze bitte als Betrag angeben, z. B. 4,00.";
      return preis.focus();
    }
    // Während des Speicherns gesperrt: Ein zweiter Wunsch mit demselben alten Ausgangsstand ginge sonst verloren.
    const felder = [ein, wochen, preis, speichern];
    felder.forEach((f) => { f.disabled = true; });
    speichertGerade = true;
    speicherNummer += 1;
    form.setAttribute("aria-busy", "true");
    try {
      const a = await api("/api/essen/automatik", { method: "PUT",
        body: JSON.stringify({ ein: ein.checked, wochen_voraus: Number(wochen.value), preis_max_cent: cent, basis: geladen }) });
      if (sitzung !== zustand.sitzung) return;
      zeigen(a);
      gespeichertMelden(status);
    } catch (fehler) {
      if (sitzung !== zustand.sitzung) return;
      if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
      if (fehler.status === 400 || fehler.status === 403 || fehler.status === 409) {
        meldung.textContent = fehler.message;  // vom Server abgelehnt: nichts gespeichert, der Ausgangsstand gilt weiter
      } else {
        // Ausgang unbekannt (Verbindung weg, Antwort verloren, Serverfehler): Der Server kann gespeichert haben. Mit dem alten
        // Ausgangsstand ginge ein weiterer Wunsch (z. B. ausschalten) als „unverändert“ verloren – deshalb erst neu laden.
        geladen = null;
        meldung.textContent = `${fehler.message} Ob gespeichert wurde, ist unklar – der aktuelle Stand wird neu geladen.`;
        try {
          const a = await api("/api/essen/automatik");
          if (sitzung !== zustand.sitzung) return;
          zeigen(a);
          meldung.textContent = `${fehler.message} Ob gespeichert wurde, war unklar – unten steht jetzt der gespeicherte Stand. `
            + "Bitte prüfen und bei Bedarf erneut speichern.";
        } catch (neu) {
          if (sitzung !== zustand.sitzung) return;
          if (neu instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
          meldung.textContent = `${fehler.message} Ob gespeichert wurde, ist unklar und der Stand ließ sich nicht neu laden. `
            + "Speichern ist erst nach dem Laden möglich – bitte die Seite neu laden.";
        }
      }
    } finally {
      [ein, wochen, preis].forEach((f) => { f.disabled = !geladen; });
      speichern.disabled = !geladen;  // ohne geladenen Ausgangsstand weder ändern noch speichern
      speichertGerade = false;
      form.removeAttribute("aria-busy");
    }
  });
  return el("section", { class: "panel einstellungen-panel", id: "automatik" }, form);
}

// Zwei Seiten mit gespeicherten Werten aus /api/einstellungen: „Bestellfristen“ und „Erweitert“. Jede sendet nur ihre eigenen Felder.
function einstellungenKarte(seite) {
  const fristen = seite === "fristen";
  const meldung = el("p", { class: "form-meldung", role: "alert" });
  const status = el("p", { class: "small ok-text", role: "status" });
  const feld = (beschriftung, eingabe) => el("div", { class: "feld" }, el("label", { for: eingabe.id }, beschriftung), eingabe);
  const zahl = (id, name, attrs) => el("input", { id, name, type: "number", step: 1, inputmode: "numeric", ...attrs });
  const tage = (id, name) => zahl(id, name, { min: 0, max: 14, "data-leer": "" });
  const teile = fristen
    ? [gruppe("Bestellen", null, el("div", { class: "rhythmus-raster" },
        feld([el("span", { class: "visually-hidden" }, "Bestellen: "), "Tage vorher"], tage("e-best-tage", "bestellen_tage_vorher")),
        feld([el("span", { class: "visually-hidden" }, "Bestellen: "), "bis Uhrzeit"], zeitEingabe({ id: "e-best-bis", name: "bestellen_bis" })))),
      gruppe("Abbestellen", null, el("div", { class: "rhythmus-raster" },
        feld([el("span", { class: "visually-hidden" }, "Abbestellen: "), "Tage vorher"], tage("e-abb-tage", "abbestellen_tage_vorher")),
        feld([el("span", { class: "visually-hidden" }, "Abbestellen: "), "bis Uhrzeit"], zeitEingabe({ id: "e-abb-bis", name: "abbestellen_bis" }))))]
    : [gruppe("Aktualität", "Ab wann ein Stand als zu alt gilt.",
        feld("Essensstatus zu alt nach (Stunden)", zahl("e-mensamax", "mensamax_max_alter_stunden", { min: 1, max: 168, required: true })),
        feld("Kalender zu alt nach (Minuten)", zahl("e-kalender", "kalender_max_alter_minuten", { min: 1, max: 1440, required: true }))),
      zustand.lesebetrieb ? gruppe("Kalender-Abruf", null,
        feld("Kalender abrufen für den Zeitraum ab dieser Woche",
          el("select", { id: "e-zeitraum", name: "kalender_zeitraum" }, ZEITRAEUME.map(([wert, text]) => el("option", { value: wert }, text)))),
        // Folge der Einstellung: bleibt sichtbar (DESIGN.md, Hinweise hinter „i“)
        el("p", { class: "small muted" }, "Mehr Zeitraum = mehr gespeicherte Termine, auch Titel privater Kalender.")) : null];
  const form = el("form", { class: "einstellungen einstellungen-gruppen", novalidate: true, "aria-label": PROFIL_SEITEN[seite].titel }, teile, meldung, status);
  const speichern = el("button", { type: "submit", class: "primary" }, "Speichern");
  const entwurf = formularEntwurf(seite, form, speichern);
  const felder = [...form.elements].filter((f) => f.name);
  const fuellen = (e) => felder.forEach((f) => { f.value = e[f.name] ?? ""; });
  const sitzung = zustand.sitzung;
  let geladen = null;  // Stand beim Laden: der Server übernimmt nur die hier geänderten Felder
  const merken = (e) => { geladen = Object.fromEntries(felder.map((f) => [f.name, e[f.name] ?? null])); fuellen(e); };
  const sperren = (an) => [...felder, speichern].forEach((f) => { f.disabled = an; });
  form.setAttribute("aria-busy", "true");
  sperren(true);
  api("/api/einstellungen").then((e) => {
    if (sitzung !== zustand.sitzung) return;
    entwurf.laden(e, merken);
    sperren(false);
    form.removeAttribute("aria-busy");
  }).catch((fehler) => {
    if (sitzung !== zustand.sitzung) return;
    if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
    meldung.textContent = `Einstellungen nicht geladen: ${fehler.message}`;
  });
  form.addEventListener("submit", async (ereignis) => {
    ereignis.preventDefault();
    if (!geladen) return;
    meldung.textContent = "";
    status.textContent = "";
    const zahlen = felder.filter((f) => f.type === "number");
    if (!zahlenPruefen(meldung, zahlen.map((f) => [f, form.querySelector(`label[for="${f.id}"]`).textContent]))) return;
    for (const [tageFeld, bisFeld, name] of fristen ? [[form.bestellen_tage_vorher, form.bestellen_bis, "Bestellen"], [form.abbestellen_tage_vorher, form.abbestellen_bis, "Abbestellen"]] : []) {
      if ((tageFeld.value === "") === (bisFeld.value.trim() === "")) continue;
      meldung.textContent = `${name}: bitte Tage vorher und Uhrzeit angeben oder beides leer lassen.`;
      return (tageFeld.value === "" ? tageFeld : bisFeld).focus();
    }
    const werte = Object.fromEntries(felder.map((f) => [f.name, f.type === "number" ? (f.value === "" ? null : Number(f.value))
      : f.classList.contains("zeitfeld") ? zeitWert(f) || null : f.value]));
    sperren(true);
    try {
      const neu = await api("/api/einstellungen", { method: "PUT", body: JSON.stringify({ ...werte, basis: geladen }) });
      if (sitzung !== zustand.sitzung) return;
      entwurf.gespeichert(neu, merken);
      sperren(false);
      gespeichertMelden(status);
    } catch (fehler) {
      if (sitzung !== zustand.sitzung) return;
      if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
      meldung.textContent = fehler.message;
    } finally { sperren(false); }
  });
  return el("section", { class: "panel einstellungen-panel" }, form);
}

// ---------- Familie und Quellen (nur Eltern; Kennwörter und Google nur am PC selbst, das prüft der Server) ----------
const PERSONEN_ARTEN = [["elternteil", "Elternteil"], ["grosseltern", "Großeltern"]];
const EIGENE_KALENDER_ARTEN = [["persoenlich", "Persönlicher Kalender"], ["grosseltern", "Großeltern-Kalender"]];
// Ungespeicherte Änderungen je Eintrag ("kind:<id>", "person:<id>", "kalender:<id>", neu: "<typ>:neu"). Sie bleiben beim
// Wechsel zwischen Liste und Einträgen erhalten, bis „Speichern“ oder „Verwerfen“. basis: der Eintrag beim Beginn der
// Bearbeitung; hat ihn inzwischen jemand anders geändert, wird nicht gespeichert.
const familieEntwuerfe = { sitzung: null, eintraege: new Map() };
const googleListen = { sitzung: null, konten: new Map() };  // Google-Zugang -> { kalender } oder { laedt } / { fehler }
let familieNummer = 0;
let familieRueckmeldung = null;  // Text, der nach dem Speichern auf der nächsten Seite erscheint
// Laufende Speicherungen je Eintrag: Solange sie laufen, ist der Eintrag nur lesbar, damit keine Eingabe entsteht,
// die beim Abschluss mit dem gespeicherten Entwurf verworfen würde. Gebunden an die Sitzung: Die Antwort einer
// Anfrage der alten Sitzung kommt nach dem Abmelden nie an, ihre Sperre darf deshalb nicht bleiben.
const familieSpeichert = { sitzung: null, eintraege: new Map() };

function familieSperren() {
  if (familieSpeichert.sitzung !== zustand.sitzung) {
    familieSpeichert.sitzung = zustand.sitzung;
    familieSpeichert.eintraege.clear();
  }
  return familieSpeichert.eintraege;
}

function familieEntwurfsliste() {
  if (familieEntwuerfe.sitzung !== zustand.sitzung) {
    familieEntwuerfe.sitzung = zustand.sitzung;
    familieEntwuerfe.eintraege.clear();
  }
  return familieEntwuerfe.eintraege;
}

// Verbindung (Kennung aus der API), aus deren Liste ein Google-Kalender im Entwurf gewählt wurde; je Kalender-Objekt.
const googleWahlKennung = new WeakMap();

function googleListenFuer() {
  if (googleListen.sitzung !== zustand.sitzung) {
    googleListen.sitzung = zustand.sitzung;
    googleListen.konten.clear();
  }
  return googleListen.konten;
}

const ohneKennwort = ({ kennwort, ...rest }) => rest;
const gleich = (a, b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

// Persönlicher Kalender ohne (vorhandene) Person, z. B. aus einer älteren Familiendatei: Er steht unter „Gemeinsame
// Kalender“, damit er sich im Profil einer Person zuordnen lässt (sonst scheiterte jedes Speichern an ihm).
const ohnePerson = (geladen, k) => k.art !== "familie" && !geladen.personen.some((p) => p.id === k.person);
const imGemeinsamenBereich = (geladen, k) => k.art === "familie" || ohnePerson(geladen, k);
const OHNE_PERSON = "_ohne";  // Auswahlwert „Bitte wählen“ (keine gültige Kennung)

function googleStatus(geladen, konto) {
  return (geladen.google || []).find((g) => g.konto === (konto || "standard"));
}

// Ein Eintrag der Liste: Name, eine Zeile Erklärung und ein Status als Text (nie nur Farbe).
function eintragStatus(geladen, typ, eintrag) {
  const entwurf = familieEntwurfsliste().has(`${typ}:${eintrag.id}`);
  let status;
  if (typ === "kind") {
    const mm = eintrag.mensamax;
    if (!mm) status = { text: "Ohne MensaMax", art: "neutral", info: `Kürzel ${eintrag.kuerzel} · Essen: kein MensaMax-Konto` };
    else {
      const kennwort = { gespeichert: ["Bereit", "ok", "Kennwort gespeichert"], fehlt: ["Kennwort fehlt", "offen", "eingetragen"],
        unbekannt: ["Stand unbekannt", "offen", "Kennwort: Ablage nicht verfügbar"] }[eintrag.kennwort]
        || ["Eingetragen", "neutral", "eingetragen"];
      status = { text: kennwort[0], art: kennwort[1], info: `Kürzel ${eintrag.kuerzel} · MensaMax: ${kennwort[2]}` };
    }
  } else {
    const kalender = typ === "person" ? geladen.kalender.filter((k) => k.person === eintrag.id) : [eintrag];
    // Beispieldaten haben keine Verbindung zu Google: dort ist eine fehlende Zuordnung kein offener Punkt.
    const ohneGoogle = geladen.lesebetrieb ? kalender.filter((k) => !k.google_id).length : 0;
    // Ist der Anmeldespeicher nicht lesbar, ist der Google-Stand unbekannt, nicht „nicht verbunden“ (sonst verbände man unnötig neu).
    const googleStaende = geladen.lesebetrieb ? kalender.filter((k) => k.google_id).map((k) => googleStatus(geladen, k.google_konto)?.status) : [];
    const getrennt = googleStaende.some((st) => st !== "verbunden" && st !== "unbekannt");
    const googleUnbekannt = googleStaende.includes("unbekannt");
    const anzahl = kalender.length === 1 ? "1 Kalender" : `${kalender.length} Kalender`;
    const info = typ === "person"
      ? `${PERSONEN_ARTEN.find(([w]) => w === eintrag.art)?.[1] || eintrag.art} · ${kalender.length ? anzahl : "kein eigener Kalender"}`
      : eintrag.google_id ? "Google-Kalender zugeordnet" : geladen.lesebetrieb ? "Noch kein Google-Kalender zugeordnet" : "Beispielkalender";
    if (typ === "kalender" && ohnePerson(geladen, eintrag)) status = { text: "Person wählen", art: "offen", info: "Persönlicher Kalender ohne Person" };
    else if (ohneGoogle) status = { text: typ === "person" ? "Kalender ohne Google" : "Nicht zugeordnet", art: "offen", info };
    else if (getrennt) status = { text: "Google nicht verbunden", art: "offen", info };
    else if (googleUnbekannt) status = { text: "Google: Stand unbekannt", art: "offen", info };
    else if (!kalender.length) status = { text: "Ohne Kalender", art: "neutral", info };
    else status = { text: "Bereit", art: "ok", info };
  }
  return entwurf ? { ...status, text: "Nicht gespeichert", art: "offen" } : status;
}

function kurzzeichen(eintrag, typ) {
  if (typ === "kind" && eintrag.kuerzel) return eintrag.kuerzel.toUpperCase();
  if (typ === "kalender") return icon("termin");
  return (eintrag.name || "?").trim().slice(0, 2).toUpperCase();
}

async function familieLaden(kopf, aktuell, stehenLassen = false) {
  // Steht die Liste schon da (Wechsel zwischen Einträgen), bleibt sie während des Ladens stehen: Sonst schrumpft die Seite auf eine
  // Zeile und der Browser springt nach oben.
  if (!stehenLassen) inhalt.replaceChildren(...kopf, ladeText());
  try {
    const geladen = await api("/api/familie");
    if (!aktuell()) return null;
    if (geladen.familie_aendern === false) {
      inhalt.replaceChildren(...kopf, el("p", { class: "state" }, geladen.einrichten_hinweis || "Familie und Zugänge lassen sich hier nicht verwalten."));
      return null;
    }
    return geladen;
  } catch (fehler) {
    if (!aktuell()) return null;
    if (fehler instanceof NichtAngemeldet) { zeigeAnmeldung("Bitte erneut anmelden."); return null; }
    inhalt.replaceChildren(...kopf, el("div", { class: "state fehler", role: "alert" }, el("p", {}, `Stand unbekannt: ${fehler.message}`),
      el("button", { type: "button", class: "primary", onclick: () => route() }, "Erneut versuchen")));
    return null;
  }
}

// Adresse für einen neuen Eintrag. „_neu“ ist keine gültige Kennung (familie.py: nur a-z, 0-9 und „-“), kann also nie
// die Adresse eines gespeicherten Eintrags sein (Codex-Review PR #1: ein Kalender mit der Kennung „neu“ wurde ersetzt).
const NEUER_EINTRAG = "_neu";

// Farbe und Foto der Kinder (gemeinsame Bestelloberfläche, nur mit der Essen-Ansicht). Die Reihenfolge der Kinder bestimmt die Vorgabe der
// Farbe, deshalb zählen wie dort nur Kinder, für die homebase Essen bestellt; ohneFilter nimmt ein bearbeitetes Kind immer mit.
let zeichenModul = null;
async function kinderzeichenLaden() {
  zeichenModul ||= await import("/bestellung/kinderzeichen.js").catch(() => null);  // ohne sie fehlen nur Farbe und Foto
}
const kinderMitZeichen = (geladen, ohneFilter = null) => geladen.kinder.filter((k) => k.essen !== false || k.id === ohneFilter)
  .map((k) => ({ id: k.id, name: k.name, farbe: null, foto: null, ...geladen.zeichen?.[k.id] }));

function familienZeichen(geladen, eintrag, typ) {
  const kinder = typ === "kind" && essenNeuAktiv() && zeichenModul ? kinderMitZeichen(geladen) : [];
  const i = kinder.findIndex((k) => k.id === eintrag.id);
  return i < 0 ? el("span", { class: "familie-zeichen", "aria-hidden": "true" }, kurzzeichen(eintrag, typ))
    : el("span", { class: "bestellung familie-kind" }, zeichenModul.kinderzeichen(kinder, i, "", kurzzeichen(eintrag, typ)));
}

function familienZeile(geladen, typ, eintrag, aktiv = false) {
  const s = eintragStatus(geladen, typ, eintrag);
  return el("li", {}, el("a", { class: "familie-zeile", href: `#/profil/familie/${typ}/${encodeURIComponent(eintrag.id)}`,
    "aria-current": aktiv ? "true" : null },
    familienZeichen(geladen, eintrag, typ),
    el("span", { class: "familie-text" }, el("strong", {}, eintrag.name), el("span", { class: "small muted" }, s.info)),
    el("span", { class: `chip ${s.art}` }, s.text)));
}
function familieListe(geladen, auswahl) {
  const zeile = (typ, eintrag) => familienZeile(geladen, typ, eintrag, Boolean(auswahl && auswahl.typ === typ && auswahl.id === eintrag.id));
  const gruppe = (titel, typ, eintraege, neuText) => [
    el("h2", { class: "familie-gruppe" }, titel),
    eintraege.length ? el("ul", { class: "familie-liste-eintraege" }, eintraege.map((e) => zeile(typ, e)))
      : el("p", { class: "small muted" }, "Noch keine Einträge."),
    el("a", { class: "nav-btn ghost klein familie-neu", href: `#/profil/familie/${typ}/${NEUER_EINTRAG}` }, neuText)];
  return el("section", { class: "panel familie-liste", "aria-label": "Familie" },
    geladen.lesebetrieb ? null : el("p", { class: "small muted" }, "Beispieldaten: Änderungen gelten nur für diese Demo-Familie."),
    gruppe("Kinder", "kind", geladen.kinder, "Kind hinzufügen"),
    gruppe("Erwachsene", "person", geladen.personen, "Person hinzufügen"),
    gruppe("Gemeinsame Kalender", "kalender", geladen.kalender.filter((k) => imGemeinsamenBereich(geladen, k)), "Familienkalender hinzufügen"));
}

async function zeichneFamilie(r) {
  const sitzung = zustand.sitzung;
  const nr = ++familieNummer;
  const hash = location.hash;
  const aktuell = () => sitzung === zustand.sitzung && nr === familieNummer && location.hash === hash;
  const kopf = profilSeitenKopf("familie", r.eintrag);
  const stehtSchon = Boolean(inhalt.querySelector(".familie-layout"));
  const geladen = await familieLaden(kopf, aktuell, stehtSchon);
  if (!geladen) return;
  if (essenNeuAktiv() && !zeichenModul) {
    await kinderzeichenLaden();
    if (!aktuell()) return;
  }
  // Erst jetzt gemerkt: Wer während eines langsamen Abrufs weitergescrollt hat, bleibt dort (die alte Seite steht bis hierhin).
  const hoehe = window.scrollY;
  const rueckmeldung = familieRueckmeldung;
  familieRueckmeldung = null;
  const auswahl = r.eintrag;
  let detail;
  if (!auswahl) {
    detail = el("section", { class: "panel familie-detail familie-leer nur-pc" },
      el("p", { class: "muted" }, "Wähle ein Kind, eine Person oder einen Kalender, um Angaben zu ändern."));
  } else {
    detail = familieDetail(geladen, auswahl, aktuell, rueckmeldung);
  }
  inhalt.replaceChildren(...[...kopf,
    !auswahl && rueckmeldung ? el("p", { class: rueckmeldung.hinweis ? "small" : "small ok-text", role: "status" }, rueckmeldung.hinweis || rueckmeldung) : null,
    el("div", { class: `familie-layout${auswahl ? " mit-detail" : ""}` }, familieListe(geladen, auswahl), detail)].filter(Boolean));
  // Geöffneter Eintrag: Tastatur und Vorleseprogramm landen gleich bei ihm, nicht am Anfang des Hauptbereichs.
  // Am PC stehen Liste und Eintrag nebeneinander: Die Seite bleibt, wo sie war. Auf dem Handy ersetzt der Eintrag die Liste (neue Seite).
  const listeSichtbar = !stehtSchon ? false : hatFlaeche(inhalt.querySelector(".familie-liste"));
  if (listeSichtbar) window.scrollTo(0, hoehe);
  if (auswahl && [inhalt, document.body].includes(document.activeElement)) detail.querySelector("#detail-titel")?.focus({ preventScroll: listeSichtbar });
}

// Detailseite eines Eintrags mit eigenem „Speichern“. Gespeichert wird die ganze Familie mit genau diesem geänderten Eintrag.
function familieDetail(geladen, auswahl, aktuell, rueckmeldung) {
  const { typ, id } = auswahl;
  const entwuerfe = familieEntwurfsliste();
  const schluessel = `${typ}:${id}`;
  const neu = id === NEUER_EINTRAG;
  const gespeichert = () => {  // Stand des Eintrags beim Server (ohne Kennwortstand), bei „neu“ null
    if (neu) return null;
    if (typ === "kind") { const k = geladen.kinder.find((x) => x.id === id); return k ? ohneKennwort(k) : undefined; }
    if (typ === "person") {
      const p = geladen.personen.find((x) => x.id === id);
      return p ? { person: p, kalender: geladen.kalender.filter((k) => k.person === id) } : undefined;
    }
    return geladen.kalender.find((x) => x.id === id && imGemeinsamenBereich(geladen, x));
  };
  const basis = gespeichert();
  const gespeicherterName = () => (typ === "person" ? basis?.person.name : basis?.name);
  const zurueck = el("a", { class: "nav-btn ghost klein familie-zurueck", href: "#/profil/familie" }, "‹ Zurück zur Familie");
  if (basis === undefined) {
    // Codex-Review PR #1 (Runde 6): Ein gemeinsamer Kalender, der inzwischen (anderes Gerät) einer Person gehört, ist nicht
    // entfernt: zu ihm verlinken und die ungespeicherten Eingaben zum Prüfen zeigen, statt sie zu verwerfen.
    const verschoben = typ === "kalender" ? geladen.kalender.find((x) => x.id === id) : null;
    const besitzer = verschoben && geladen.personen.find((x) => x.id === verschoben.person);
    if (besitzer) {
      const entwurf = entwuerfe.get(schluessel)?.wert;
      const eingaben = entwurf ? [entwurf.name !== verschoben.name ? `Name „${entwurf.name}“` : null,
        (entwurf.google_id || null) !== (verschoben.google_id || null) ? `Google-Kalender „${entwurf.google_id || "keiner"}“` : null].filter(Boolean) : [];
      return el("section", { class: "panel familie-detail" }, zurueck,
        el("p", { class: "state", role: "status" }, `„${verschoben.name}“ gehört inzwischen zu ${besitzer.name} (an einem anderen Gerät geändert).`),
        eingaben.length ? el("p", { class: "form-meldung" }, `Deine Eingaben sind noch nicht gespeichert: ${eingaben.join(", ")}. Bitte bei ${besitzer.name} prüfen und dort eintragen.`) : null,
        el("div", { class: "actions links" }, el("a", { class: "nav-btn primary", href: `#/profil/familie/person/${encodeURIComponent(besitzer.id)}` },
          `Zu ${besitzer.name}`)));
    }
    entwuerfe.delete(schluessel);
    return el("section", { class: "panel familie-detail" }, zurueck,
      el("p", { class: "state" }, "Diesen Eintrag gibt es nicht mehr. Er wurde vermutlich an einem anderen Gerät entfernt."));
  }
  const vorlage = () => {
    if (typ === "kind") return { id: "neu-1", name: "", kuerzel: "", emails: [], essen: true };
    if (typ === "person") return { person: { id: "neu-1", name: "", art: "elternteil", emails: [] }, kalender: [] };
    return { id: "neu-1", name: "", art: "familie", person: null, google_id: null };
  };
  let eintrag = entwuerfe.get(schluessel);
  // Ein Entwurf, dessen Eintrag inzwischen anders gespeichert ist, darf ihn nicht überschreiben.
  const veraltet = Boolean(eintrag) && !neu && !gleich(eintrag.basis, basis);
  let w = eintrag ? eintrag.wert : structuredClone(basis ?? vorlage());
  let nummer = 1;
  const neueId = () => { do nummer += 1; while (JSON.stringify(w).includes(`"neu-${nummer}"`)); return `neu-${nummer}`; };
  const meldung = el("p", { class: "form-meldung", role: "alert", tabindex: "-1" });
  // Rückmeldung der vorigen Seite: „Gespeichert.“ (Text) oder ein Hinweis ({ hinweis }), der nicht als Erfolg aussieht.
  const status = el("p", { id: "familie-status", class: rueckmeldung?.hinweis ? "small" : "small ok-text", role: "status", tabindex: "-1" },
    rueckmeldung?.hinweis || rueckmeldung || "");
  const bestaetigung = el("div", { "aria-live": "polite" });
  const huelle = el("section", { class: "panel familie-detail", "aria-labelledby": "detail-titel" });
  const sitzung = zustand.sitzung;
  const wartetAuf = new Map();  // ladende Kalenderliste → Bereiche dieser Seite, die nach dem Laden neu zeichnen
  let zeigerUnten = false;  // Maus oder Finger gerade gedrückt (siehe googleWahl)
  huelle.addEventListener("pointerdown", () => {
    zeigerUnten = true;
    document.addEventListener("pointerup", () => { zeigerUnten = false; }, { once: true, capture: true });
  });

  // Codex-Review PR #1: Am PC steht die Liste daneben. Ihre Zeile zeigt den aktuellen Stand (Entwurf, Kennwort) sofort,
  // ohne neu zu zeichnen (der Fokus bleibt im Eingabefeld).
  const zeileAktualisieren = () => {
    const chip = !neu && document.querySelector(".familie-liste .familie-zeile[aria-current='true'] .chip");
    const gespeicherterEintrag = typ === "person" ? basis?.person : typ === "kind" ? geladen.kinder.find((x) => x.id === id) : basis;
    if (!chip || !gespeicherterEintrag) return;
    const s = eintragStatus(geladen, typ, gespeicherterEintrag);
    chip.className = `chip ${s.art}`;
    chip.textContent = s.text;
    const info = chip.parentElement.querySelector(".familie-text .muted");
    if (info) info.textContent = s.info;
  };
  const geaendert = () => {
    if (!eintrag) {
      eintrag = { basis, wert: w };
      entwuerfe.set(schluessel, eintrag);
      zeileAktualisieren();
    }
    eintrag.zeichen = zeichen;
    const leiste = huelle.querySelector(".speicherleiste");
    if (leiste) leiste.hidden = false;
    bestaetigung.replaceChildren();
    status.textContent = "";
  };
  const textFeld = (fid, beschriftung, wert, setzen, attrs = {}) => {
    const eingabe = el("input", { id: fid, type: "text", value: wert ?? "", maxlength: 200, ...attrs });
    eingabe.addEventListener("input", () => { setzen(eingabe.value); geaendert(); });
    return el("div", { class: "feld" }, el("label", { for: fid }, beschriftung), eingabe);
  };
  const auswahlFeld = (fid, beschriftung, optionen, wert, setzen) => {
    const feld = el("select", { id: fid }, optionen.map(([o, t]) => el("option", { value: o, selected: o === wert }, t)));
    feld.addEventListener("change", () => { setzen(feld.value); geaendert(); zeichnen(`#${fid}`); });
    return el("div", { class: "feld" }, el("label", { for: fid }, beschriftung), feld);
  };
  const wahlFeld = (fid, beschriftung, optionen, wert, setzen) => wahlKnoepfe(fid, beschriftung, optionen, wert,
    (v) => { setzen(v); geaendert(); zeichnen(`#${fid}-${v}`); });
  const emailsText = (liste) => (liste || []).join(", ");
  const emailsListe = (text) => text.split(/[\s,;]+/).filter(Boolean);

  // Kennwort von MensaMax: Es wird mit „Speichern“ gesichert, nach den Angaben des Kindes, und gehört damit immer zum gespeicherten Konto.
  const kennwortEingabe = () => eintrag?.kennwort || "";
  function kennwortTeil(k) {
    if (!geladen.lesebetrieb) return el("p", { class: "small muted" }, "Kennwörter gibt es nur mit echten Daten, nicht in der Demo.");
    const alt = neu ? null : geladen.kinder.find((x) => x.id === id);
    const stand = { gespeichert: "gespeichert", fehlt: "fehlt", unbekannt: "Ablage nicht verfügbar" }[alt?.kennwort] || "fehlt";
    if (!geladen.einrichten) return el("p", { class: "small" }, `Kennwort: ${stand}. ${geladen.einrichten_hinweis || ""}`);
    const pw = el("input", { id: "fd-pw", type: "password", autocomplete: "off", maxlength: 200, value: kennwortEingabe(),
      placeholder: alt?.kennwort === "gespeichert" ? "Unverändert lassen" : null });
    pw.addEventListener("input", () => { geaendert(); eintrag.kennwort = pw.value; });
    return el("div", { class: "feld" }, el("label", { for: "fd-pw" }, `Kennwort (${stand})`), pw);
  }

  // Google-Kalender eines Eintrags: Auswahl aus der Liste von Google, sobald der Zugang verbunden ist; sonst die Kennung.
  // Wechselt der Google-Zugang, zeigt die Auswahl sofort die Kalender des neuen Zugangs (nicht die des bisherigen).
  // Nur dieser Teil wird neu gezeichnet. Verlässt ein Mausklick auf einen Knopf das Feld, erst nach dem Klick:
  // Die Seite verschöbe sich sonst unter dem Mauszeiger, und der Klick (z. B. auf „Speichern“) ginge verloren.
  function googleWahl(k, p) {
    const bereich = el("div", { class: "google-wahl" });
    let gezeichnetFuer;
    // Nur diesen Bereich neu zeichnen (auch wenn die Kalenderliste fertig ist): Ein Neuzeichnen der ganzen Seite
    // setzte Cursor und Markierung im gerade bearbeiteten Feld zurück (Codex-Review PR #1).
    const neuZeichnen = () => {
      if (!aktuell() || !huelle.contains(bereich)) return;
      const fokus = bereich.contains(document.activeElement) ? document.activeElement.id : null;
      bereich.replaceChildren(...googleAuswahl(k, p, neuZeichnen));
      if (fokus) document.getElementById(fokus)?.focus();
    };
    const fuellen = () => {
      if ((k.google_konto || "standard") === gezeichnetFuer || !aktuell()) return;
      gezeichnetFuer = k.google_konto || "standard";
      bereich.replaceChildren(...googleAuswahl(k, p, neuZeichnen));
    };
    fuellen();
    const kontoFeld = textFeld(`${p}-konto`, "Google-Zugang (nur bei mehreren Google-Konten ändern)", k.google_konto || "standard",
      (v) => { k.google_konto = v.trim() || "standard"; });
    kontoFeld.querySelector("input").addEventListener("focusout", (e) => {
      if (zeigerUnten && e.relatedTarget?.tagName === "BUTTON") {
        // Der Klick folgt im selben Ablauf wie „pointerup“; danach erst neu zeichnen.
        document.addEventListener("pointerup", () => setTimeout(fuellen, 0), { once: true });
      } else fuellen();
    });
    return [bereich, el("details", { class: "familie-details", open: (k.google_konto || "standard") !== "standard" },
      el("summary", {}, "Erweitert"), kontoFeld)];
  }

  function googleAuswahl(k, p, neuZeichnen) {
    const konto = k.google_konto || "standard";
    const g = googleStatus(geladen, konto);
    const kannLaden = geladen.lesebetrieb && geladen.einrichten && !geladen.ablage_fehler && g?.status === "verbunden" && g?.verbindung !== "wartet";
    const listen = googleListenFuer();
    // Eine fertige Liste gilt nur für den Stand, mit dem sie geladen wurde: Beim nächsten Öffnen kann der Zugang (auch
    // in einem anderen Tab) neu verbunden sein, mit anderen Kalendern. Eine noch ladende Liste wird nur mitgenutzt, wenn
    // sie für dieselbe Verbindung gestartet wurde (Kennung aus der API), und gilt dann auch für diesen Stand.
    const vorhanden = listen.get(konto);
    const passend = vorhanden && vorhanden.kennung === (g?.kennung ?? null);
    if (kannLaden && passend && vorhanden.laedt) vorhanden.fuer.add(geladen);
    else if (kannLaden && !(passend && vorhanden.fuer.has(geladen))) listeLaden(konto, g?.kennung ?? null);
    const liste = kannLaden ? listen.get(konto) : null;
    // Die Liste lädt einmal je Zugang, auch für mehrere Kalender und nach einem Wechsel der Ansicht: jeder wartende
    // Bereich zeichnet sich nach dem Abschluss selbst neu, nicht die ganze Seite.
    if (liste?.laedt) {
      if (!wartetAuf.has(liste)) {
        wartetAuf.set(liste, new Set());
        liste.fertig.then(() => { const bereiche = wartetAuf.get(liste); wartetAuf.delete(liste); bereiche.forEach((f) => f()); });
      }
      wartetAuf.get(liste).add(neuZeichnen);
    }
    const teile = [];
    if (liste?.kalender) {
      const optionen = [["", "Nicht mit Google verbunden"], ...liste.kalender.map((x) => [x.google_id, x.primaer ? `${x.name} (Hauptkalender)` : x.name])];
      // Codex-Review PR #1: Wurde die Auswahl aus der Liste einer inzwischen ersetzten Verbindung getroffen, muss neu
      // gewählt werden (auch derselbe Kalender, falls er in der neuen Liste steht).
      const neuWaehlen = googleNeuWaehlen(k);
      if (neuWaehlen) optionen.unshift(["", "Bitte neu wählen"]);
      else if (k.google_id && !liste.kalender.some((x) => x.google_id === k.google_id)) optionen.push([k.google_id, `${k.google_id} (nicht in der Liste)`]);
      teile.push(auswahlFeld(`${p}-google`, "Google-Kalender", neuWaehlen ? optionen.filter(([o], i) => i === 0 || o) : optionen,
        neuWaehlen ? "" : k.google_id || "", (v) => { k.google_id = v || null; googleWahlKennung.set(k, liste.kennung ?? null); }));
      if (neuWaehlen) teile.push(el("p", { class: "form-meldung" }, "Der Google-Zugang wurde neu verbunden. Bitte den Google-Kalender aus der neuen Liste wählen."));
    } else if (liste?.laedt) {
      // Codex-Review PR #1 (Runde 6): Während die Liste lädt, kein Eingabefeld: Die eintreffende Liste ersetzte es mitten in
      // der Eingabe und übernähme den Teiltext als Kalender.
      teile.push(el("p", { class: "small muted", role: "status" }, "Lädt die Kalenderliste von Google …",
        k.google_id ? ` Bisher zugeordnet: ${k.google_id}` : ""));
    } else {
      teile.push(textFeld(`${p}-google`, "Google-Kalender-ID", k.google_id, (v) => { k.google_id = v.trim() || null; googleWahlKennung.delete(k); }));
      const hinweis = liste?.laedt ? "Lädt die Kalenderliste von Google …"
        : liste?.fehler ? `Kalenderliste nicht geladen: ${liste.fehler}`
        : !geladen.lesebetrieb ? "Beispieldaten: keine Verbindung zu Google."
        : !geladen.einrichten ? `Keine Auswahl aus der Liste von Google: ${geladen.einrichten_hinweis || ""}`
        : "Für eine Auswahl aus der Liste zuerst unter „Google Kalender“ verbinden.";
      teile.push(el("p", { class: "small muted", role: "status" }, hinweis,
        !liste?.laedt && geladen.lesebetrieb && geladen.einrichten && !kannLaden ? [" ", el("a", { href: "#/profil/quellen" }, "Zu Google Kalender")] : null));
    }
    if (liste?.kalender || liste?.fehler) {
      teile.push(el("div", { class: "actions links" }, el("button", { type: "button", class: "ghost klein", id: `${p}-neu-laden`,
        onclick: () => {
          listen.delete(konto);
          // Neu verbunden: erst den Stand der Familie (mit der neuen Verbindung) laden; geänderte Eingaben bleiben als Entwurf.
          if (liste.veraltet) { route().then(() => document.getElementById(`${p}-neu-laden`)?.focus()); }
          else zeichnen(`#${p}-neu-laden`);
        } }, "Kalenderliste neu laden")));
    }
    return teile;
  }

  // kennung: Verbindung, für die die Liste gelten soll. Gehört die Antwort zu einer anderen Verbindung (inzwischen neu
  // verbunden), wird sie nicht angeboten.
  function listeLaden(konto, kennung) {
    const listen = googleListenFuer();
    const eintragListe = { laedt: true, kennung, fuer: new Set([geladen]) };  // fuer: Stände, für die die Liste gilt
    eintragListe.fertig = (async () => {
      try {
        const antwort = await api(`/api/quellen/google/kalender?konto=${encodeURIComponent(konto)}`);
        if (listen.get(konto) !== eintragListe) return;
        listen.set(konto, (antwort.kennung ?? null) === kennung
          ? { kalender: antwort.kalender, kennung, fuer: eintragListe.fuer }
          : { fehler: "Der Google-Zugang wurde inzwischen neu verbunden. Bitte die Kalenderliste neu laden.", kennung,
            fuer: eintragListe.fuer, veraltet: true });
      } catch (fehler) {
        if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
        if (listen.get(konto) === eintragListe) listen.set(konto, { fehler: fehler.message, kennung, fuer: eintragListe.fuer });
      }
    })();
    listen.set(konto, eintragListe);
  }

  // Farbe und Foto: Die Felder behalten ihren Stand selbst (auch ein Foto, das gerade zugeschnitten wird). Sie gehören deshalb zum Entwurf und
  // werden beim Neuzeichnen nur wieder eingehängt.
  let zeichen = eintrag?.zeichen || null;
  function zeichenFelder() {
    if (!zeichenModul || !essenNeuAktiv() || w.essen === false) return null;
    if (!zeichen) {
      const kinder = kinderMitZeichen(geladen, id);
      if (neu) kinder.push({ id: null, farbe: null, foto: null });
      const i = neu ? kinder.length - 1 : kinder.findIndex((k) => k.id === id);
      const halter = { wert: w, basis: { farbe: kinder[i].farbe, foto: kinder[i].foto } };
      Object.defineProperty(kinder[i], "name", { enumerable: true, get: () => halter.wert.name || "" });
      zeichen = Object.assign(halter, zeichenModul.kinderzeichenFelder(kinder, i));
      // Jede Änderung zeichnet die Probe neu; so zählt auch das Verschieben des Ausschnitts.
      // Der Entwurf entsteht schon mit der Auswahl: Das Foto öffnet sich vielleicht erst, wenn die Seite verlassen oder die Eingabe verworfen ist.
      halter.feld.addEventListener("change", () => halter.geaendert());
      new MutationObserver(() => halter.geaendert()).observe(halter.feld.querySelector(".foto-probe"), { childList: true });
    }
    zeichen.wert = w;
    zeichen.geaendert = geaendert;
    const rahmen = el("div", { class: "bestellung kinderzeichen-rahmen" }, zeichen.feld);
    rahmen.inert = familieSperren().has(schluessel);
    return rahmen;
  }

  // Nur was sich geändert hat. null: Ein gewähltes Foto ließ sich nicht öffnen (die Meldung steht beim Foto).
  async function zeichenAenderung() {
    if (typ !== "kind" || !zeichen || w.essen === false) return {};
    const werte = await zeichen.werte();
    return werte && Object.fromEntries(Object.entries(werte).filter(([feld, wert]) => wert !== zeichen.basis[feld]));
  }

  // Nach den Angaben des Kindes speichern (ein neues hat erst dann seine Kennung). Scheitert das, bleiben Farbe und Foto als Entwurf stehen.
  async function zeichenSpeichern(antwort, aenderung, vorher) {
    if (!Object.keys(aenderung).length) return null;
    const kind = neu ? antwort.kinder.find((k) => !vorher.has(k.id)) : antwort.kinder.find((k) => k.id === id);
    if (!kind) return null;
    try {
      await api(`/api/familie/kind/${encodeURIComponent(kind.id)}/zeichen`, { method: "PUT", body: JSON.stringify(aenderung) });
      return null;
    } catch (fehler) {
      return { fehler, id: kind.id, entwurf: { basis: ohneKennwort(kind), wert: structuredClone(ohneKennwort(kind)), zeichen } };
    }
  }

  // Das Kennwort geht erst nach den Angaben hinaus, mit dem Konto, das der Server gerade gespeichert hat. Scheitert das, bleibt es als Entwurf.
  async function kennwortSpeichern(antwort, kennwort, vorher) {
    if (!kennwort) return null;
    const kind = neu ? antwort.kinder.find((k) => !vorher.has(k.id)) : antwort.kinder.find((k) => k.id === id);
    if (!kind) return null;
    try {
      await api(`/api/quellen/mensamax/${encodeURIComponent(kind.id)}`, { method: "PUT", body: JSON.stringify({ kennwort, konto: kind.mensamax }) });
      return null;
    } catch (fehler) {
      return { fehler, id: kind.id, entwurf: { basis: ohneKennwort(kind), wert: structuredClone(ohneKennwort(kind)) } };
    }
  }

  function kindFelder() {
    const k = w;
    const mm = k.mensamax || { projekt: "", einrichtung: "", benutzer: "" };
    const mmSetzen = (feld) => (wert) => { k.mensamax = { ...mm, ...(k.mensamax || {}), [feld]: wert.trim() }; };
    const essenKnopf = el("input", { type: "checkbox", id: "fd-essen", checked: k.essen !== false });
    essenKnopf.addEventListener("change", () => { k.essen = essenKnopf.checked; geaendert(); zeichnen("#fd-essen"); });
    return [
      el("div", { class: "rhythmus-raster" },
        textFeld("fd-name", "Name", k.name, (v) => { k.name = v; zeichen?.zeigen(); }),
        textFeld("fd-kuerzel", "Kürzel (bis 3 Zeichen)", k.kuerzel, (v) => { k.kuerzel = v; }, { maxlength: 3 })),
      textFeld("fd-emails", "E-Mail-Adressen für Einladungen (optional)", emailsText(k.emails), (v) => { k.emails = emailsListe(v); }),
      el("div", { class: "haken" }, essenKnopf, el("label", { for: "fd-essen" }, "Essen über MensaMax bestellen")),
      ...(k.essen === false
        ? [el("p", { class: "small muted" }, `Für ${k.name || "dieses Kind"} prüft und bestellt homebase kein Essen: kein Abruf, keine Bestellung, keine Automatik.`)]
        : [gruppe("MensaMax-Konto", "Wie bei der Anmeldung in MensaMax. Ohne Konto zeigt homebase beim Essen „Stand unbekannt“. Ein gespeichertes Kennwort zeigt homebase nie wieder an.",
          el("div", { class: "rhythmus-raster" },
            textFeld("fd-projekt", "Projekt", mm.projekt, mmSetzen("projekt")),
            textFeld("fd-einrichtung", "Einrichtung", mm.einrichtung, mmSetzen("einrichtung")),
            textFeld("fd-benutzer", "Benutzer", mm.benutzer, mmSetzen("benutzer"), { autocomplete: "off" }),
            kennwortTeil(k))), zeichenFelder()])].filter(Boolean);
  }

  // „Gehört zu“: Ein Kalender lässt sich einer anderen Person zuordnen oder zum gemeinsamen Kalender machen, ohne ihn zu
  // entfernen (Kennung und Terminstand bleiben). Codex-Review PR #1. eigene: Kennung und Name der Person dieser Seite.
  function zuordnungFeld(k, fid, eigene) {
    const personen = geladen.personen.filter((x) => x.id !== eigene?.id).map((x) => [x.id, x.name]);
    if (eigene) personen.unshift([eigene.id, eigene.name || "Diese Person"]);
    const fehlt = !eigene && ohnePerson(geladen, k);
    const wert = k.art === "familie" ? "" : fehlt ? OHNE_PERSON : (k.person || eigene?.id || "");
    const optionen = [...(fehlt ? [[OHNE_PERSON, "Bitte wählen"]] : []), ["", "Gemeinsam (Familienkalender)"], ...personen];
    return auswahlFeld(fid, "Gehört zu", optionen, wert, (v) => {
      if (v === OHNE_PERSON) return;
      if (!v) { k.art = "familie"; k.person = null; return; }
      const ziel = geladen.personen.find((x) => x.id === v) || (eigene?.id === v ? eigene : null);
      if (k.art === "familie") k.art = ziel?.art === "grosseltern" ? "grosseltern" : "persoenlich";
      k.person = v;
    });
  }

  function personFelder() {
    const { person } = w;
    const kalenderArt = () => (person.art === "grosseltern" ? "grosseltern" : "persoenlich");
    return [
      textFeld("fd-name", "Name", person.name, (v) => { person.name = v; }),
      wahlFeld("fd-art", "Rolle", PERSONEN_ARTEN, person.art, (v) => { person.art = v; }),
      textFeld("fd-emails", "E-Mail-Adressen (Google-Konto, Einladungen)", emailsText(person.emails), (v) => { person.emails = emailsListe(v); }),
      el("h3", { class: "abschnitt" }, `Kalender von ${person.name || "dieser Person"}`),
      w.kalender.length ? null : mitInfo(el("p", { class: "small muted" }, "Noch kein eigener Kalender."),
        "homebase liest nur Kalender, die hier oder bei „Gemeinsame Kalender“ zugeordnet sind."),
      w.kalender.map((k, i) => {
        const p = `fd-k${i}`;
        return el("fieldset", { class: "gruppe" }, el("legend", {}, k.name || "Neuer Kalender"),
          textFeld(`${p}-name`, "Name in homebase", k.name, (v) => { k.name = v; }),
          zuordnungFeld(k, `${p}-person`, person),
          k.art === "familie" ? el("p", { class: "small" }, "Wird beim Speichern ein gemeinsamer Kalender (unter „Gemeinsame Kalender“).")
            : k.person && k.person !== person.id
              ? el("p", { class: "small" }, `Wird beim Speichern ${geladen.personen.find((x) => x.id === k.person)?.name || "der gewählten Person"} zugeordnet.`)
              : wahlFeld(`${p}-art`, "Art", EIGENE_KALENDER_ARTEN, k.art, (v) => { k.art = v; }),
          googleWahl(k, p),
          el("div", { class: "actions links" }, el("button", { type: "button", class: "ghost klein",
            onclick: () => { w.kalender.splice(i, 1); geaendert(); zeichnen("#fd-k-neu"); } }, `${k.name || "Kalender"} entfernen`)));
      }),
      el("button", { type: "button", class: "ghost", id: "fd-k-neu", onclick: () => {
        w.kalender.push({ id: neueId(), name: person.name ? `${person.name} privat` : "", art: kalenderArt(), person: person.id, google_id: null });
        geaendert();
        zeichnen(`#fd-k${w.kalender.length - 1}-name`);
      } }, "Kalender zuordnen")];
  }

  function kalenderFelder() {
    return [
      textFeld("fd-name", "Name in homebase", w.name, (v) => { w.name = v; }),
      zuordnungFeld(w, "fd-person", null),
      w.art === "familie" ? null : [
        wahlFeld("fd-art", "Art", EIGENE_KALENDER_ARTEN, w.art, (v) => { w.art = v; }),
        el("p", { class: "small" }, `Wird beim Speichern ein Kalender von ${geladen.personen.find((x) => x.id === w.person)?.name || "der gewählten Person"} und steht dann bei ihr.`)],
      googleWahl(w, "fd")];
  }

  // Ganze Familie mit genau diesem Eintrag: geändert, neu oder (entfernen) weggelassen.
  function koerper(entfernen) {
    const f = { personen: structuredClone(geladen.personen), kinder: geladen.kinder.map(ohneKennwort), kalender: structuredClone(geladen.kalender) };
    // Anlegen hängt immer an, nur Bearbeiten und Entfernen suchen den gespeicherten Eintrag.
    const ersetzen = (liste, wert) => {
      if (neu) { if (!entfernen) liste.push(wert); return; }
      const i = liste.findIndex((x) => x.id === id);
      if (entfernen) { if (i >= 0) liste.splice(i, 1); } else if (i >= 0) liste[i] = wert;
    };
    if (typ === "kind") ersetzen(f.kinder, w);
    else if (typ === "kalender") ersetzen(f.kalender, w);
    else {
      ersetzen(f.personen, w.person);
      // Eigene Kalender gehören zur Person: beim Entfernen der Person entfallen sie mit.
      f.kalender = f.kalender.filter((k) => k.person !== id);
      // Ein Kalender kann dabei einer anderen Person oder allen (Familienkalender) zugeordnet worden sein.
      if (!entfernen) f.kalender.push(...w.kalender.map((k) => ({ ...k, person: k.art === "familie" ? null : (k.person || w.person.id) })));
    }
    // Google-Zugänge, deren Kalender hier aus einer Liste neu gewählt wurde, mit der Verbindung, aus der die Liste stammt.
    // Eine eingetippte Kalender-ID gehört zu keiner Liste und wird nicht geprüft (Codex-Review PR #1, Runde 5: sonst
    // ließe sie sich bei nicht lesbarem Anmeldespeicher nie speichern).
    const google_verbindungen = {};
    if (!entfernen) {
      const vorher = new Map(geladen.kalender.map((k) => [k.id, k]));
      for (const k of typ === "person" ? w.kalender : typ === "kalender" ? [w] : []) {
        const alt = vorher.get(k.id);
        const konto = k.google_konto || "standard";
        if (k.google_id && googleWahlKennung.has(k) && (!alt || alt.google_id !== k.google_id || (alt.google_konto || "standard") !== konto)) {
          google_verbindungen[konto] = googleWahlKennung.get(k);
        }
      }
    }
    return { stand: geladen.stand, ...f, ...(Object.keys(google_verbindungen).length ? { google_verbindungen } : {}) };
  }

  // Vorschau vor dem Speichern: Folgen als Liste, „So speichern/entfernen“ oder „Abbrechen“.
  function vorschau(texte, knopf, weiter) {
    bestaetigung.replaceChildren(el("div", { class: "vorschau-box", role: "alert" },
      el("p", {}, el("strong", {}, "Bitte prüfen, bevor gespeichert wird:")),
      el("ul", { class: "vorschau-liste" }, texte.map((t) => el("li", {}, t))),
      el("div", { class: "actions links" },
        el("button", { type: "button", class: "primary", onclick: weiter }, knopf),
        el("button", { type: "button", class: "ghost", onclick: () => bestaetigung.replaceChildren() }, "Abbrechen"))));
    bestaetigung.querySelector("button").focus();
  }

  // Neu gewählter Google-Kalender, dessen Liste zu einer anderen als der aktuellen Verbindung gehörte.
  function googleNeuWaehlen(k) {
    if (!k.google_id || !googleWahlKennung.has(k)) return false;
    const alt = geladen.kalender.find((x) => x.id === k.id);
    if (alt && alt.google_id === k.google_id && (alt.google_konto || "standard") === (k.google_konto || "standard")) return false;
    return googleWahlKennung.get(k) !== (googleStatus(geladen, k.google_konto || "standard")?.kennung ?? null);
  }

  // Codex-Review PR #1: Ging die Antwort auf „Anlegen“ verloren, ist der Eintrag vielleicht schon gespeichert. Gesucht wird
  // unter den Einträgen, die seit dem ersten Versuch dazugekommen sind, einer mit demselben Namen.
  function schonAngelegt() {
    if (!neu || !eintrag?.vorher) return null;
    const name = (typ === "person" ? w.person.name : w.name)?.trim();
    // Ein neuer Kalender kann über „Gehört zu“ schon einer Person zugeordnet sein: alle Kalender durchsuchen.
    const liste = typ === "kind" ? geladen.kinder : typ === "person" ? geladen.personen : geladen.kalender;
    return liste.find((x) => !eintrag.vorher.includes(x.id) && x.name === name) || null;
  }

  async function speichern({ entfernen = false, bestaetigt = null, kalenderBestaetigt = false, doppeltBestaetigt = false } = {}) {
    meldung.textContent = "";
    status.textContent = "";
    // Ein neu gewählter Google-Kalender aus der Liste einer ersetzten Verbindung: erst neu wählen.
    const neuWaehlen = !entfernen && (typ === "person" ? w.kalender.findIndex(googleNeuWaehlen) : typ === "kalender" && googleNeuWaehlen(w) ? 0 : -1);
    if (neuWaehlen !== false && neuWaehlen >= 0) {
      meldung.textContent = "Der Google-Zugang wurde neu verbunden. Bitte den Google-Kalender aus der neuen Liste wählen.";
      return (document.getElementById(typ === "person" ? `fd-k${neuWaehlen}-google` : "fd-google") || meldung).focus();
    }
    const vorhanden = doppeltBestaetigt ? null : schonAngelegt();
    if (vorhanden) {
      const adresse = typ === "kalender" && vorhanden.art !== "familie" && vorhanden.person
        ? `#/profil/familie/person/${encodeURIComponent(vorhanden.person)}` : `#/profil/familie/${typ}/${encodeURIComponent(vorhanden.id)}`;
      bestaetigung.replaceChildren(el("div", { class: "vorschau-box", role: "alert" },
        el("p", {}, el("strong", {}, `„${vorhanden.name}“ ist schon gespeichert`),
          " – vermutlich beim letzten Versuch, dessen Antwort nicht ankam. Bitte zuerst prüfen."),
        el("div", { class: "actions links" },
          el("a", { class: "nav-btn primary", href: adresse, onclick: () => entwuerfe.delete(schluessel) }, "Gespeicherten Eintrag öffnen"),
          el("button", { type: "button", class: "ghost", onclick: () => speichern({ bestaetigt, kalenderBestaetigt, doppeltBestaetigt: true }) },
            "Trotzdem ein zweites Mal anlegen"))));
      return bestaetigung.querySelector("a").focus();
    }
    if (veraltet) {
      meldung.textContent = "Dieser Eintrag wurde inzwischen an einem anderen Gerät geändert. „Verwerfen“ lädt den aktuellen Stand.";
      return meldung.focus();
    }
    // Entfernte eigene Kalender einer Person haben beim Server keine Folgen-Prüfung: die Wirkung steht deshalb hier.
    const wegKalender = typ === "person" && !entfernen && basis ? basis.kalender.filter((k) => !w.kalender.some((x) => x.id === k.id)) : [];
    if (wegKalender.length && !kalenderBestaetigt) {
      return vorschau(wegKalender.map((k) => `${k.name} wird entfernt: homebase liest seine Termine nicht mehr.`), "So speichern",
        () => speichern({ bestaetigt, kalenderBestaetigt: true }));
    }
    // Auch hier während des Speicherns nur lesen: Eingaben danach gälten sonst als gespeichert.
    const knoepfe = [...huelle.querySelectorAll("fieldset.familie-felder, fieldset.familie-aktionen, fieldset.speicherleiste, .vorschau-box button")];
    knoepfe.forEach((k) => { k.disabled = true; });
    // Der Ausschnitt des Fotos ist kein Formularfeld; „disabled“ sperrt ihn nicht.
    const zeichenSperren = (an) => huelle.querySelectorAll(".kinderzeichen-rahmen").forEach((k) => { k.inert = an; });
    zeichenSperren(true);
    const vorher = new Set([...geladen.kinder, ...geladen.personen, ...geladen.kalender].map((x) => x.id));
    if (neu && eintrag && !eintrag.vorher) eintrag.vorher = [...vorher];
    let fertig;
    const laeuft = new Promise((aufloesen) => { fertig = aufloesen; });
    const sperren = familieSperren();
    sperren.set(schluessel, laeuft);
    // Gleich nach der Antwort freigeben, noch bevor neu gezeichnet wird (sonst sähe die Seite sich selbst als gesperrt).
    const beenden = () => { if (sperren.get(schluessel) === laeuft) sperren.delete(schluessel); fertig(); };
    let zeichenFehlt = null;
    let kennwortFehlt = null;
    const kennwort = entfernen || typ !== "kind" || w.essen === false ? "" : kennwortEingabe();
    if (kennwort && !Object.values(w.mensamax || {}).some(Boolean)) {
      beenden();
      knoepfe.forEach((k) => { k.disabled = false; });
      zeichenSperren(false);
      meldung.textContent = "Zum Kennwort fehlt das Konto: bitte Projekt, Einrichtung und Benutzer angeben.";
      return document.getElementById("fd-projekt")?.focus();
    }
    try {
      const aenderung = entfernen ? {} : await zeichenAenderung();
      if (!aenderung) { zeichen.feld.scrollIntoView({ block: "center" }); return; }
      const antwort = await api("/api/familie", { method: "PUT", body: JSON.stringify({ ...koerper(entfernen), bestaetigt }) })
        .then(async (a) => {
          kennwortFehlt = await kennwortSpeichern(a, kennwort, vorher);
          zeichenFehlt = await zeichenSpeichern(a, aenderung, vorher);
          return a;
        }).finally(beenden);
      // Gespeichert ist gespeichert, auch wenn inzwischen eine andere Ansicht offen ist: Der Entwurf darf nicht
      // liegen bleiben (sonst gälte der Eintrag als fremd geändert, und eine neue Person entstünde doppelt).
      if (sitzung === zustand.sitzung && entwuerfe.get(schluessel) === eintrag) entwuerfe.delete(schluessel);
      if (sitzung === zustand.sitzung && zeichenFehlt) entwuerfe.set(`kind:${zeichenFehlt.id}`, zeichenFehlt.entwurf);
      if (sitzung === zustand.sitzung && kennwortFehlt) {
        entwuerfe.set(`kind:${kennwortFehlt.id}`, { ...kennwortFehlt.entwurf, ...zeichenFehlt?.entwurf, kennwort });
      }
      zustand.letzteDaten = null;  // Ansichten laden mit der neuen Familie neu
      if (!aktuell()) return;
      familieRueckmeldung = entfernen ? `${gespeicherterName() || "Eintrag"} entfernt.` : kennwortFehlt
        ? { hinweis: `Die Angaben sind gespeichert, das Kennwort noch nicht: ${kennwortFehlt.fehler.message} Bitte noch einmal „Speichern“.` } : zeichenFehlt
        ? { hinweis: `Die Angaben sind gespeichert, Farbe und Foto noch nicht: ${zeichenFehlt.fehler.message} Bitte noch einmal „Speichern“.` } : "Gespeichert.";
      let ziel = location.hash;
      if (entfernen) ziel = "#/profil/familie";
      else if (typ === "kalender" && w.art !== "familie") {
        // Zum persönlichen Kalender gemacht: Er steht jetzt bei seiner Person.
        const person = antwort.personen.some((x) => x.id === w.person) ? w.person : null;
        ziel = person ? `#/profil/familie/person/${encodeURIComponent(person)}` : "#/profil/familie";
      } else if (neu) {
        const liste = typ === "kind" ? antwort.kinder : typ === "person" ? antwort.personen : antwort.kalender;
        const neuer = liste.find((x) => !vorher.has(x.id));
        ziel = neuer ? `#/profil/familie/${typ}/${encodeURIComponent(neuer.id)}` : "#/profil/familie";
      }
      if (ziel === location.hash) await route(); else location.hash = ziel;
      document.getElementById("familie-status")?.focus();
    } catch (fehler) {
      if (!aktuell()) return;
      if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
      if (fehler.status === 409 && fehler.daten?.stand_veraltet) {
        // Ein anderes Gerät hat inzwischen gespeichert (auch einen anderen Eintrag): neu laden, Entwurf behalten. Wurde dieser
        // Eintrag selbst geändert, zeigt die neue Seite das und speichert nicht darüber.
        familieRueckmeldung = { hinweis: fehler.daten.google_neu
          ? "Der Google-Zugang wurde inzwischen neu verbunden. homebase hat den aktuellen Stand und die Kalenderliste neu geladen; deine Eingaben sind erhalten. Bitte den Google-Kalender prüfen und erneut „Speichern“."
          : "Inzwischen wurde an einem anderen Gerät etwas gespeichert. homebase hat den aktuellen Stand geladen; deine Eingaben sind erhalten. Bitte prüfen und erneut „Speichern“." };
        await route();
        document.getElementById("familie-status")?.focus();
        return;
      }
      if (fehler.daten && Array.isArray(fehler.daten.wirkung)) {
        // Mit der Person entfallen ihre gespeicherten Kalender, auch wenn der Entwurf sie schon nicht mehr zeigt.
        const eigene = typ === "person" && entfernen && basis
          ? basis.kalender.map((k) => `${k.name} wird entfernt: homebase liest seine Termine nicht mehr.`) : [];
        // Der Server speichert nur, wenn sich die Folgen seit dieser Vorschau nicht geändert haben.
        vorschau([...fehler.daten.wirkung, ...eigene], entfernen ? "So entfernen" : "So speichern",
          () => speichern({ entfernen, bestaetigt: fehler.daten.wirkung, kalenderBestaetigt }));
      } else {
        meldung.textContent = fehler.message;
        meldung.focus();
      }
    } finally {
      beenden();
      knoepfe.forEach((k) => { k.disabled = false; });
      // Während des Speicherns neu gezeichnete Teile (z. B. nach dem Laden der Kalenderliste) wieder freigeben.
      huelle.querySelectorAll("fieldset.familie-felder, fieldset.familie-aktionen, fieldset.speicherleiste").forEach((k) => { k.disabled = false; });
      zeichenSperren(false);
      huelle.querySelector(".familie-sperrhinweis")?.remove();
    }
  }

  // Familienkalender haben keine Folgen beim Server; die Wirkung steht deshalb hier vor dem Entfernen.
  function entfernenFragen() {
    // Codex-Review PR #1: Die Vorschau nennt den Entwurf, entfernt würde der inzwischen geänderte Eintrag.
    if (veraltet) {
      meldung.textContent = "Dieser Eintrag wurde inzwischen an einem anderen Gerät geändert. „Verwerfen“ lädt den aktuellen Stand; danach lässt er sich entfernen.";
      return meldung.focus();
    }
    if (typ !== "kalender") return speichern({ entfernen: true });
    // Entfernt wird der gespeicherte Kalender: Vorschau und Rückmeldung nennen seinen gespeicherten Namen, nicht den Entwurf.
    vorschau([`${gespeicherterName() || "Der Kalender"} wird entfernt: homebase liest seine Termine nicht mehr.`], "So entfernen",
      () => speichern({ entfernen: true }));
  }

  // Wird dieser Eintrag gerade (aus einer anderen Ansicht) gespeichert: nur lesen, danach den gespeicherten Stand laden.
  const laufend = familieSperren().get(schluessel);
  if (laufend) laufend.then(() => { if (aktuell()) route(); });

  function zeichnen(fokus) {
    if (!aktuell()) return;
    const titel = (typ === "person" ? w.person.name : w.name) || { kind: "Neues Kind", person: "Neue Person", kalender: "Neuer Familienkalender" }[typ];
    const art = { kind: "Kind", person: "Erwachsene Person", kalender: "Gemeinsamer Kalender" }[typ];
    const felder = typ === "kind" ? kindFelder() : typ === "person" ? personFelder() : kalenderFelder();
    // Gesperrt, solange dieser Eintrag gespeichert wird, auch wenn die Seite währenddessen neu gezeichnet wird.
    const gesperrt = familieSperren().has(schluessel);
    huelle.replaceChildren(...[zurueck,
      el("div", { class: "familie-detail-kopf" }, el("h2", { id: "detail-titel", tabindex: "-1" }, titel), el("p", { class: "small muted" }, art)),
      veraltet ? el("p", { class: "form-meldung" }, "Dieser Eintrag wurde inzwischen an einem anderen Gerät geändert. „Verwerfen“ lädt den aktuellen Stand.") : null,
      gesperrt ? el("p", { class: "small familie-sperrhinweis", role: "status" }, "Wird gerade gespeichert … Danach lassen sich die Angaben wieder ändern.") : null,
      el("fieldset", { class: "familie-felder", disabled: gesperrt }, ...felder),
      meldung, bestaetigung, status,
      neu ? null : el("fieldset", { class: "actions links familie-aktionen", disabled: gesperrt },
        el("button", { type: "button", class: "ghost entfernen", onclick: entfernenFragen },
          `${{ kind: "Kind", person: "Person", kalender: "Kalender" }[typ]} entfernen`)),
      speicherLeiste(el("button", { type: "button", class: "primary", id: "familie-speichern", onclick: () => speichern() }, "Speichern"),
        () => { entwuerfe.delete(schluessel); route(); }, { offen: Boolean(eintrag) || neu, gesperrt })].filter(Boolean));
    const ziel = fokus && huelle.querySelector(fokus);
    if (ziel) ziel.focus();
  }

  zeichnen(null);
  return huelle;
}

// ---------- Google Kalender: Zugänge ----------
async function zeichneQuellen() {
  const sitzung = zustand.sitzung;
  const nr = ++familieNummer;
  const hash = location.hash;
  const aktuell = () => sitzung === zustand.sitzung && nr === familieNummer && location.hash === hash;
  const kopf = profilSeitenKopf("quellen");
  const geladen = await familieLaden(kopf, aktuell);
  if (!geladen) return;
  let googleOffen = null;  // Google-Zugang, dessen Bereich „Verbinden …“ nach dem Neuzeichnen offen bleibt
  // Meldung zum eigenen Versuch, die das Neuzeichnen überdauert: Ein abgebrochener Abschluss darf nicht hinter dem Stand einer
  // inzwischen neuen Verbindung verschwinden (Review PR #31). Gilt bis zur nächsten eigenen Aktion an diesem Zugang.
  const eigeneMeldung = new Map();
  // Zugänge, deren „Anmeldung abschließen“ gerade beim Server läuft: Auch ein Formular, das eine verspätete Statusantwort neu
  // zeichnet, bietet den Abschluss dann nicht ein zweites Mal an (Review PR #31). Eine neu geöffnete Ansicht richtet sich nach
  // dem Server: Er liefert das Formular nicht mehr, sobald ein Abschluss angekommen ist.
  const abschlussLaeuft = new Set();

  let neuLadenNr = 0;  // nur die Antwort des zuletzt gestarteten Abrufs zeichnet (Review PR #31)
  async function neuLaden(fokus) {
    const nr = ++neuLadenNr;
    try {
      const neu = await api("/api/familie");
      // Eine ältere Antwort (z. B. „Status aktualisieren“ vor dem Abschluss) überschreibt keinen neueren Stand.
      if (!aktuell() || nr !== neuLadenNr) return;
      Object.assign(geladen, neu);
      // Eine Kalenderliste gilt nur für die Verbindung, mit der sie geladen wurde: nach Trennen, beim Neu-Verbinden
      // und bei "bitte neu verbinden" verwerfen, damit kein Kalender eines vorigen Kontos wählbar bleibt.
      for (const g of neu.google) if (g.status !== "verbunden" || g.verbindung === "wartet") googleListenFuer().delete(g.konto);
      zeichnen(fokus);
      googleOffen = null;
    } catch (fehler) {
      if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
      if (nr !== neuLadenNr) return;
      const ziel = document.getElementById("quellen-meldung");
      if (ziel) ziel.textContent = fehler.message;
    }
  }

  // Server ohne Browser (Handy, Fernzugang): Google leitet nach der Zustimmung auf http://127.0.0.1:8799/ um. Dort lauscht
  // nichts, der Browser zeigt „Seite nicht erreichbar“. Die Adresse dieser Seite wird hier eingefügt; erst dann ist der
  // Zugang verbunden.
  function einfuegenTeil(g, rueck) {
    const feld = el("input", { id: `g-${g.konto}-rueckleitung`, type: "url", inputmode: "url", autocomplete: "off",
      autocapitalize: "off", spellcheck: "false", maxlength: 4000, placeholder: "http://127.0.0.1:8799/?…" });
    const fertig = el("button", { type: "button", class: "primary klein", id: `g-${g.konto}-abschliessen`,
      disabled: abschlussLaeuft.has(g.konto) }, "Anmeldung abschließen");
    fertig.addEventListener("click", async () => {
      if (!feld.value.trim()) { rueck.textContent = "Bitte die ganze Adresse aus der Adresszeile einfügen."; return feld.focus(); }
      if (abschlussLaeuft.has(g.konto)) return;
      fertig.disabled = true;
      abschlussLaeuft.add(g.konto);
      eigeneMeldung.delete(g.konto);
      rueck.textContent = "Anmeldung wird abgeschlossen …";
      try {
        await api("/api/quellen/google/rueckleitung", { method: "POST", body: JSON.stringify({ konto: g.konto, adresse: feld.value }) });
        feld.value = "";
        googleListenFuer().delete(g.konto);
        googleOffen = null;
        await neuLaden(`#g-${g.konto}-titel`);
      } catch (fehler) {
        if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
        if (!aktuell()) return;  // Ansicht inzwischen verlassen oder neu geöffnet: dort nichts überschreiben (Review PR #31)
        googleOffen = g.konto;
        // Falsche Adresse: weiter warten und erneut einfügen (Meldung nur, solange die Anmeldung wartet). Abgelehnt oder
        // abgelaufen: der neue Stand zeigt „Verbinden“. Die Meldung überdauert ein Neuzeichnen, das währenddessen lief
        // (z. B. „Status aktualisieren“), und landet am aktuell gezeigten Formular (Review PR #31).
        const weiterWarten = Boolean(fehler.daten?.weiter_warten);
        eigeneMeldung.set(g.konto, { text: fehler.message, nurWartend: weiterWarten });
        (document.getElementById(`g-${g.konto}-meldung`) ?? rueck).textContent = fehler.message;
        if (!weiterWarten) await neuLaden(`#g-${g.konto}-status`);
      } finally {
        abschlussLaeuft.delete(g.konto);
        fertig.disabled = false;
        // Wurde das Formular inzwischen neu gezeichnet, den Knopf dort wieder freigeben.
        const aktuellerKnopf = document.getElementById(`g-${g.konto}-abschliessen`);
        if (aktuellerKnopf) aktuellerKnopf.disabled = false;
      }
    });
    return [el("ol", { class: "small" },
      el("li", {}, "Nach der Zustimmung zeigt der Browser „Seite nicht erreichbar“ (127.0.0.1). Das ist richtig."),
      el("li", {}, "Die ganze Adresse aus der Adresszeile kopieren und hier einfügen.")),
      el("div", { class: "feld" }, el("label", { for: `g-${g.konto}-rueckleitung` }, "Adresse der Seite „nicht erreichbar“"), feld),
      el("div", { class: "actions links" }, fertig)];
  }

  function googleKarte() {
    // Die Erklärung (welche Rechte) bleibt über das „i“ erreichbar; mit der Schrittfolge, was zu tun ist.
    const teile = [...mitInfo(el("h2", { id: "google-titel" }, "Verbindung"),
      el("div", {}, el("p", {}, "homebase liest Termine und die Liste der Kalender und ändert daran nichts. Mit dem freiwilligen dritten Recht legt homebase einen eigenen Kalender „Privat“ an und verschickt daraus Blocker für den Arbeitskalender. Welche Kalender gelesen werden, legst du unter „Kinder und Erwachsene“ bei der jeweiligen Person fest."),
        el("p", {}, el("strong", {}, "So verbindest du Google:")),
        el("ol", {},
          el("li", {}, "In der Google Cloud Console eine OAuth-Client-ID vom Typ „Desktop-App“ anlegen und die JSON-Datei herunterladen."),
          el("li", {}, "Im Bereich zum Verbinden die Client-Datei auswählen und „Mit Google verbinden“ tippen."),
          el("li", {}, "Bei Google zustimmen. Danach zeigt der Browser „Seite nicht erreichbar“; die ganze Adresse kopieren und hier einfügen."),
          el("li", {}, "Unter „Kinder und Erwachsene“ bei der Person den Kalender zuordnen."))))];
    if (!geladen.lesebetrieb) {
      // Beispielbetrieb: keine echten Zugänge (eigener Datenordner, darf ins Heimnetz).
      teile.push(el("p", { class: "small" }, "Google lässt sich nur mit echten Daten verbinden, nicht in der Demo."));
      return el("section", { class: "panel", "aria-labelledby": "google-titel" }, teile);
    }
    if (geladen.ablage_fehler) teile.push(el("p", { class: "small" }, `Ablage für Zugänge nicht verfügbar: ${geladen.ablage_fehler}`));
    if (!geladen.einrichten) teile.push(el("p", { class: "small" }, `Verbinden und Trennen gehen hier nicht. ${geladen.einrichten_hinweis || ""}`));
    for (const g of geladen.google) {
      const eigen = eigeneMeldung.get(g.konto);
      const meldung = abschlussLaeuft.has(g.konto) && g.verbindung === "wartet" ? "Anmeldung wird abgeschlossen …"
        : eigen && (!eigen.nurWartend || g.verbindung === "wartet") ? eigen.text : g.meldung ?? "";
      const rueck = el("p", { class: "small", role: "status", id: `g-${g.konto}-meldung` }, meldung);
      const text = { verbunden: "verbunden", fehlt: "nicht verbunden", unbekannt: "Stand unbekannt",
        neu_verbinden: "bitte neu verbinden (gehört nicht zu dieser Datenbank)" }[g.status] || g.status;
      // Ziel des Fokus nach „Anmeldung abschließen“: Der Bereich „Verbinden …“ ist danach zu (Review PR #31).
      const zeilen = [el("h3", { class: "abschnitt", id: `g-${g.konto}-titel`, tabindex: "-1" },
        `Zugang „${g.konto}“: ${g.verbindung === "wartet" ? "Anmeldung läuft" : text}`), rueck];
      // Nächster Schritt nach dem Verbinden: Kalender aus der Liste von Google zuordnen, statt Kennungen abzutippen.
      if (g.status === "verbunden" && g.verbindung !== "wartet") {
        zeilen.push(el("p", { class: "small" }, "Kalender wählst du jetzt aus der Liste von Google aus: ",
          el("a", { id: `g-${g.konto}-zuordnen`, href: "#/profil/familie" }, "Kalender zuordnen"), "."));
        if (!g.blocker) zeilen.push(el("p", { class: "small" }, "Für Blocker im Arbeitskalender bitte neu verbinden und alle Häkchen setzen."));
      }
      if (geladen.einrichten && !geladen.ablage_fehler) {
        const client = el("textarea", { id: `g-${g.konto}-client`, rows: 3, spellcheck: "false", autocomplete: "off" });
        const datei = el("input", { id: `g-${g.konto}-datei`, type: "file", accept: ".json,application/json" });
        datei.addEventListener("change", async () => { if (datei.files[0]) client.value = await datei.files[0].text(); });
        const verbinden = el("button", { type: "button", class: "primary klein" }, g.status === "verbunden" ? "Neu verbinden" : "Mit Google verbinden");
        const link = el("div", { class: "small familie-anmeldung" });
        const linkZeigen = (adresse) => link.replaceChildren(el("p", {},
          el("a", { id: `g-${g.konto}-link`, href: adresse, target: "_blank", rel: "noopener noreferrer" }, "Google-Anmeldung öffnen"),
          " – dort die beiden Häkchen zum Lesen setzen, das dritte nur für Blocker im Arbeitskalender.", g.einfuegen ? "" : " Danach hier „Status aktualisieren“."),
          ...(g.einfuegen ? einfuegenTeil(g, rueck) : []));
        if (g.verbindung === "wartet" && g.adresse) linkZeigen(g.adresse);  // Server hält den Link bis zum Abschluss
        verbinden.addEventListener("click", async () => {
          if (!client.value.trim() && !g.client) { rueck.textContent = "Bitte die Client-Datei von Google auswählen oder ihren Inhalt einfügen."; return datei.focus(); }
          verbinden.disabled = true;
          eigeneMeldung.delete(g.konto);
          try {
            await api("/api/quellen/google/verbinden", { method: "POST", body: JSON.stringify({ konto: g.konto, ...(client.value.trim() ? { client: client.value } : {}) }) });
            client.value = "";
            // Neu vom Server zeichnen: Anmeldelink, Wartemeldung und „Trennen“ (Abbruch) sofort; alte Kalenderliste weg.
            googleListenFuer().delete(g.konto);
            googleOffen = g.konto;
            await neuLaden(`#g-${g.konto}-link`);
          } catch (fehler) {
            if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
            rueck.textContent = fehler.message;
          } finally { verbinden.disabled = false; }
        });
        const trennen = el("button", { type: "button", class: "ghost", disabled: !["verbunden", "neu_verbinden"].includes(g.status) && g.verbindung !== "wartet" }, "Trennen");
        trennen.addEventListener("click", async () => {
          if (!confirm(`Google-Zugang „${g.konto}“ aus dem Anmeldespeicher entfernen? Termine werden dann nicht mehr gelesen.`)) return;
          eigeneMeldung.delete(g.konto);
          try {
            await api(`/api/quellen/google/${encodeURIComponent(g.konto)}`, { method: "DELETE" });
            googleListenFuer().delete(g.konto);
            await neuLaden(null);
          } catch (fehler) {
            if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
            rueck.textContent = fehler.message;
          }
        });
        zeilen.push(el("div", { class: "actions links" }, trennen),
          el("details", { class: "familie-details", open: googleOffen === g.konto || Boolean(g.verbindung === "wartet" && g.adresse) },
            el("summary", {}, g.status === "verbunden" ? "Neu verbinden …" : "Verbinden …"),
            g.client ? el("p", { class: "small" }, "Die gespeicherte Client-Datei wird wieder benutzt. Eine andere ist nur nötig, wenn Google sie ablehnt.") : null,
            el("div", { class: "feld" }, el("label", { for: `g-${g.konto}-datei` }, g.client ? "Andere Client-Datei (freiwillig)" : "Client-Datei auswählen"), datei),
            el("div", { class: "feld" }, el("label", { for: `g-${g.konto}-client` }, "oder Inhalt einfügen"), client),
            el("div", { class: "actions links" }, verbinden,
              el("button", { type: "button", class: "ghost klein", id: `g-${g.konto}-status`, onclick: () => { googleOffen = g.konto; neuLaden(`#g-${g.konto}-status`); } }, "Status aktualisieren")),
            link));
      }
      teile.push(el("div", { class: "familie-google" }, zeilen));
    }
    return el("section", { class: "panel", "aria-labelledby": "google-titel" }, teile);
  }

  function zeichnen(fokus) {
    if (!aktuell()) return;
    inhalt.replaceChildren(...kopf, el("div", { class: "profil-seite" },
      el("p", { id: "quellen-meldung", class: "form-meldung", role: "alert" }), googleKarte()));
    const ziel = fokus && document.querySelector(fokus);
    if (ziel) ziel.focus();
  }

  zeichnen(null);
}

// ---------- Essensstand: Server ist die einzige Quelle ----------
// Laufende Aufträge kennzeichnet der Server selbst („Wird bestellt – noch nicht bestätigt“). Die Oberfläche merkt sich nur
// Aufträge, deren Rückmeldung sie nicht lesen konnte, und fragt den Server per Kennung, ob sie erledigt sind.
// Beim Absenden nur merken (nicht neu zeichnen: die Bestätigung mit "Wird gesendet …" bleibt stehen). Jede weitere
// Anzeige zeigt die Tage dann als "Stand unbekannt".
// fensterOffen: ob das Fenster, aus dem gesendet wurde, den Ausgang noch zeigen kann.
function auftragOffen(anfrageId, paare, fensterOffen) {
  zustand.offeneAuftraege.set(anfrageId, { paare: paare.map(({ kind, datum }) => ({ kind, datum })), geklaertUm: null, unterwegs: true, fensterOffen });
}

// Die eigene Anfrage ist beendet, aber ohne lesbare Rückmeldung: Erst ab jetzt darf homebase beim Server nachfragen
// (vorher könnte der Server sie schlicht noch nicht erhalten haben).
function auftragOhneRueckmeldung(anfrageId) {
  const auftrag = zustand.offeneAuftraege.get(anfrageId);
  if (auftrag) auftrag.unterwegs = false;
}

// Der Server meldet Aufträge als fertig, auf deren Antwort diese Seite noch wartet: Ist ihr Fenster zu, klärt homebase sie gleich beim Server.
function auftraegeFertig(ids) {
  const wartend = ids.map((id) => zustand.offeneAuftraege.get(id)).filter((a) => a?.unterwegs && a.geklaertUm === null && !a.fensterOffen());
  for (const auftrag of wartend) auftrag.unterwegs = false;
  if (wartend.length) offeneAuftraegeKlaeren();
}

// Auftrag ist geklärt (Ergebnis bekannt). Die Tage bleiben "Stand unbekannt", bis frische Daten des Servers da sind.
function auftragGeklaert(anfrageId) {
  const auftrag = zustand.offeneAuftraege.get(anfrageId);
  if (auftrag && auftrag.geklaertUm === null) auftrag.geklaertUm = Date.now();
}

// Dieser Ausgang steht hier in einem offenen Fenster: Die Essen-Ansicht meldet ihn nicht noch einmal. War das Fenster schon
// geschlossen, bleibt er beim Server vorgemerkt, und „Essen“ zeigt ihn (Review PR #90, Runde 2).
function ausgangGezeigt(anfrageId) {
  essenNeuModul?.ausgangGezeigt(anfrageId);
  if (!essenNeuAktiv()) { mitteilungenModul?.gelesen([{ id: anfrageId }]); return; }
  api("/api/essen/abschluesse/quittieren", { method: "POST", body: JSON.stringify({ anfrage_id: anfrageId }) }).then(() => mitteilungenModul?.laden()).catch(() => {});
}

// Nach einem erfolgreichen Abruf: Tage geklärter Aufträge, die dieser Abruf enthält und der nach der Klärung begann,
// zeigen ab jetzt den Stand des Servers.
function offeneAuftraegeAbgleichen(daten, abrufBeginn) {
  const enthalten = new Set();
  const besuchen = (wert) => {
    if (Array.isArray(wert)) { wert.forEach(besuchen); return; }
    if (!wert || typeof wert !== "object") return;
    if (typeof wert.datum === "string" && Array.isArray(wert.kinder)) {
      for (const k of wert.kinder) if (k.essen) enthalten.add(`${k.id}|${wert.datum}`);
    }
    Object.values(wert).forEach(besuchen);
  };
  besuchen(daten);
  for (const [id, auftrag] of zustand.offeneAuftraege) {
    if (auftrag.geklaertUm === null || auftrag.geklaertUm > abrufBeginn) continue;
    auftrag.paare = auftrag.paare.filter((z) => !enthalten.has(`${z.kind}|${z.datum}`));
    if (!auftrag.paare.length) zustand.offeneAuftraege.delete(id);
  }
}

let klaerungLaeuft = false;
async function offeneAuftraegeKlaeren() {
  if (klaerungLaeuft || !alltagErlaubt()) return;
  const ungeklaert = [...zustand.offeneAuftraege].filter(([, a]) => a.geklaertUm === null && !a.unterwegs).map(([id]) => id);
  if (!ungeklaert.length) return;
  klaerungLaeuft = true;
  const sitzung = zustand.sitzung;
  let geklaert = false, neuZeichnen = false;
  try {
    for (const id of ungeklaert) {
      try {
        const stand = await api(`/api/essen/auftrag?id=${encodeURIComponent(id)}`);
        if (sitzung !== zustand.sitzung) return;
        // "fertig" (Ergebnis gespeichert) oder "unbekannt" (nie angekommen): geklärt; "läuft": weiter offen.
        // Echtes MensaMax: "fertig" mit noch unklaren Tagen heißt, der Ausgang ist weiter offen (der Tag bleibt "Stand unbekannt").
        const nochUnklar = Boolean(stand && stand.status === "fertig" && echtGebucht(stand.ergebnis) && stand.ergebnis?.unklar?.length);
        // "unbekannt": nie angekommen oder angenommen und dann abgelehnt (etwa erst, als die Bestellung an der Reihe war). Den Grund kennt der Server.
        const abgelehnt = stand?.status === "unbekannt" && essenNeuAktiv()
          ? (await api("/api/essen/status")).abschluesse.find((a) => a.id === id)?.text : null;
        if (sitzung !== zustand.sitzung) return;
        let gezeigt = false;
        if (stand && stand.status !== "laeuft" && !nochUnklar && zustand.offeneAuftraege.has(id)) { auftragGeklaert(id); geklaert = true; }
        // Offenes Schnell-Ergebnis: das nachgelesene Ergebnis des Servers übernehmen (Essenssymbol → Bestätigung).
        const schnell = essenSchnellErgebnis;
        if (stand && schnell?.id === id) {
          if (stand.status === "fertig" && bestellantwortLesbar(stand.ergebnis)) gezeigt = schnell.zeichnen(stand.ergebnis, true) && !nochUnklar;
          else if (stand.status === "unbekannt") {
            gezeigt = schnell.zeichnen({ gebucht: schnell.gebucht, unklar: [], nicht_gebucht: [...schnell.nicht_gebucht,
              ...schnell.unklar.map((z) => ({ ...z, grund: abgelehnt ? `Nicht gesendet: ${abgelehnt}` : "Nicht angekommen – es wurde nichts gesendet" }))] }, true);
          }
        }
        // Dasselbe für die Rückmeldung in "Tag bearbeiten" (gleiche Auftragskennung).
        const dialogNachricht = tagDialogAnsicht?.nachricht;
        const dialogOffen = Boolean(document.getElementById("tag-dialog")?.open);
        if (stand?.status === "laeuft" && (schnell?.id === id || dialogNachricht?.auftrag === id)) {
          const { laufend } = await api("/api/essen/bestellungen");
          if (sitzung !== zustand.sitzung) return;
          const grund = laufend.some((b) => b.id === id) ? `Angekommen. ${warteGrund(laufend, id) || "Die Bestellung läuft noch."}` : null;
          if (grund && schnell?.id === id && essenSchnellErgebnis === schnell && schnell.unklar.some((z) => z.grund !== grund)) {
            schnell.zeichnen({ gebucht: schnell.gebucht, nicht_gebucht: schnell.nicht_gebucht, unklar: schnell.unklar.map((z) => ({ ...z, grund })) }, true);
          }
          if (grund && dialogNachricht?.auftrag === id && tagDialogAnsicht?.nachricht === dialogNachricht && dialogNachricht.text !== `… ${grund}`) {
            tagDialogAnsicht.nachricht = { ...dialogNachricht, text: `… ${grund}` };
            neuZeichnen = true;
          }
        }
        if (stand && stand.status === "fertig" && bestellantwortLesbar(stand.ergebnis) && dialogNachricht?.auftrag === id) {
          const text = `${einzelRueckmeldung(stand.ergebnis, dialogNachricht.aktion)} · beim Server nachgelesen`;
          if (text !== dialogNachricht.text) {  // nur bei neuem Ausgang neu zeichnen
            tagDialogAnsicht.nachricht = { kind: dialogNachricht.kind, text,
              ...(nochUnklar && { auftrag: id, aktion: dialogNachricht.aktion }) };  // bis zum endgültigen Ausgang weiter verfolgen
            geklaert = true;
          }
          gezeigt ||= dialogOffen && !nochUnklar;
        }
        if (stand && stand.status === "unbekannt" && dialogNachricht?.auftrag === id) {
          // Der Auftrag kam nie beim Server an oder wurde abgelehnt: geklärt, nichts gesendet. Neu senden ist der nächste Schritt.
          const knopfWort = dialogNachricht.aktion === "abbestellen" ? "Abbestellen" : "Bestellen";
          tagDialogAnsicht.nachricht = { kind: dialogNachricht.kind,
            text: abgelehnt ? `✕ ${abgelehnt} · beim Server nachgelesen`
              : `✕ Nicht angekommen – es wurde nichts gesendet (beim Server nachgelesen). Bei Bedarf erneut „${knopfWort}“ tippen.` };
          geklaert = true;
          gezeigt ||= dialogOffen;
        }
        if (gezeigt) ausgangGezeigt(id);
      } catch { /* bleibt offen, nächster Versuch beim nächsten Laden */ }
    }
  } finally {
    klaerungLaeuft = false;
  }
  if ((geklaert || neuZeichnen) && sitzung === zustand.sitzung) {
    route();  // lädt Ansicht und (über deren Daten) den Tagesdialog neu
    if (!DATENANSICHTEN.has(aktuelleRoute().ansicht)) tagDialogAuffrischen();
  }
}

// nurUnterwegs: nur Aufträge, auf deren Antwort diese Seite noch wartet.
function offenePaare(nurUnterwegs = false) {
  const paare = new Set();
  for (const auftrag of zustand.offeneAuftraege.values()) if (!nurUnterwegs || auftrag.unterwegs && auftrag.geklaertUm === null) for (const z of auftrag.paare) paare.add(`${z.kind}|${z.datum}`);
  return paare;
}

// Tage offener Aufträge als "Stand unbekannt" über die geladenen Daten legen (Tag, Woche, Essen, Dialoge).
function mitOffenenAuftraegen(daten) {
  const offen = offenePaare(), unterwegs = offenePaare(true);
  if (!offen.size) return daten;
  const kopie = JSON.parse(JSON.stringify(daten));
  const besuchen = (wert) => {
    if (Array.isArray(wert)) { wert.forEach(besuchen); return; }
    if (!wert || typeof wert !== "object") return;
    if (typeof wert.datum === "string" && Array.isArray(wert.kinder)) {
      for (const k of wert.kinder) {
        if (!k.essen || !offen.has(`${k.id}|${wert.datum}`)) continue;
        if (k.essen.auftrag && (k.essen.wartet || unterwegs.has(`${k.id}|${wert.datum}`))) continue;  // der Server arbeitet daran oder reiht ihn noch ein und sagt es schon genauer
        Object.assign(k.essen, { status: "unbekannt", text: "Stand unbekannt – wird geklärt", hinweis: "Mittagessen prüfen",
          hinweis_art: "mittagessen_pruefen", abruf_fehler: true });
        delete k.essen.auftrag;  // der Ausgang ist offen, nicht mehr „wird bestellt“
        delete k.essen.wartet;
        if (Array.isArray(wert.hinweise)) {
          wert.hinweise = wert.hinweise.filter((h) => !(h.kind === k.id && /essen/i.test(h.text)));
          wert.hinweise.push({ art: "mittagessen_pruefen", kind: k.id, text: "Mittagessen prüfen",
            detail: "Ein Essensauftrag ist noch nicht bestätigt – Stand unbekannt, bis homebase ihn geklärt hat." });
        }
      }
    }
    Object.values(wert).forEach(besuchen);
  };
  besuchen(kopie);
  return kopie;
}

// Ein Tag (mit Kindern, Hinweisen und Terminen) aus geladenen Daten, falls enthalten.
function tagAusDaten(daten, datum) {
  if (!daten) return null;
  const kandidaten = [daten.tag, daten.morgen, ...(daten.tage || [])].filter(Boolean);
  return kandidaten.find((t) => t.datum === datum && Array.isArray(t.kinder) && Array.isArray(t.termine)) || null;
}

// Wie tagAusDaten für die gezeichneten Daten; für das Essen genügt ein Tag mit Kindern (Wochenansicht, Hinweise oben in „Tag“).
function essenTagSuchen(datum) {
  const daten = zustand.gezeichneteDaten;
  return tagAusDaten(daten, datum) || [...(daten?.tage || []), ...(daten?.feed || [])].find((t) => t.datum === datum && Array.isArray(t.kinder));
}

// Alle Essensanzeigen aus dem zuletzt geladenen Stand neu zeichnen (Hauptansicht, Tagesdialog, Essensdetails).
function essenAnzeigenAktualisieren() {
  const letzte = zustand.letzteDaten;
  const r = aktuelleRoute();
  if (letzte && DATENANSICHTEN.has(r.ansicht) && letzte.route.ansicht === r.ansicht && letzte.route.datum === r.datum) {
    zeichnen(letzte.route, letzte.daten, !document.getElementById("banner")?.hidden);
  }
  const dialog = document.getElementById("tag-dialog");
  if (dialog?.open && tagDialogAnsicht) {
    tagBearbeiten(tagDialogAnsicht.tag, tagDialogAnsicht.nachricht && { ...tagDialogAnsicht.nachricht, ohneFokus: true },
      tagDialogAnsicht.ausloeser, tagDialogNummer, { veraltet: tagDialogAnsicht.veraltet });
  }
  essenDetailsAuffrischen();
}

// Offline oder nach einem fehlgeschlagenen Abruf ist der Essensstand nicht belegt: nie „nicht bestellt“, „bestellt“ oder
// „Essen fehlt“ aus einem alten Stand zeigen und keine Bestellaktion daraus ableiten (Abschluss-Review, Finding 1).
function essenOhneBeleg(daten) {
  const kopie = JSON.parse(JSON.stringify(daten));
  const besuchen = (wert) => {
    if (Array.isArray(wert)) { wert.forEach(besuchen); return; }
    if (!wert || typeof wert !== "object") return;
    if (typeof wert.datum === "string" && Array.isArray(wert.kinder)) {
      // Hinweise aus einem bis eben bekannten Stand („Essen noch bestellt“, auch an vergangenen Tagen ohne Aktion) gelten nicht mehr.
      const bekannt = new Set(wert.kinder.filter((k) => k.essen && (k.essen.status !== "unbekannt" || k.essen.auftrag)).map((k) => k.id));
      for (const k of wert.kinder) {
        if (!k.essen) continue;
        Object.assign(k.essen, { status: "unbekannt", text: "Stand unbekannt", gericht: null, hinweis: "Mittagessen prüfen",
          hinweis_art: "mittagessen_pruefen", abruf_fehler: true });
        delete k.essen.preis_cent;
        delete k.essen.auftrag;
        delete k.essen.wartet;
      }
      if (Array.isArray(wert.hinweise)) wert.hinweise = wert.hinweise.map((h) => h.art === "essen_fehlt" || (h.art === "mittagessen_pruefen" && bekannt.has(h.kind))
        ? { art: "mittagessen_pruefen", kind: h.kind, text: "Mittagessen prüfen", detail: "Der Stand ist nicht aktuell – Stand unbekannt." } : h);
    }
    Object.values(wert).forEach(besuchen);
  };
  besuchen(kopie);
  return kopie;
}

// Das Bedienelement mit dem Fokus und sein Nachfolger nach dem Neuzeichnen: an seinem Kennzeichen (data-fokus), sonst an seinem Namen, bei gleichen Namen an der Stelle.
const FOKUS_ZIELE = "a[href], button:not(:disabled), input, select, textarea, summary, [tabindex]";
const fokusName = (x) => `${x.tagName}|${x.getAttribute("aria-label") || x.textContent.trim()}`;
function zeichenFokusMerken() {
  const x = document.activeElement;
  if (!inhalt.contains(x) || x === inhalt) return null;
  const name = fokusName(x), kennzeichen = x.dataset?.fokus || null;
  if (!kennzeichen && kalenderFokusBeschreiben(x)) return null;  // das übernimmt kalenderFokusZurueck
  return { kennzeichen, name, stelle: [...inhalt.querySelectorAll(FOKUS_ZIELE)].filter((y) => fokusName(y) === name).indexOf(x) };
}
function zeichenFokusFinden({ kennzeichen, name, stelle }) {
  const ziele = [...inhalt.querySelectorAll(FOKUS_ZIELE)];
  if (kennzeichen) {
    // Nach einer Bestellung steht an derselben Stelle „Abbestellen“ und umgekehrt.
    const gegenstueck = kennzeichen.replace(/-(ab)?bestellen-/, (_, ab) => (ab ? "-bestellen-" : "-abbestellen-"));
    return ziele.find((x) => x.dataset.fokus === kennzeichen) || ziele.find((x) => x.dataset.fokus === gegenstueck);
  }
  return ziele.filter((x) => fokusName(x) === name)[Math.max(stelle, 0)];
}
function zeichnen(route, daten, offline = false) {
  daten = mitOffenenAuftraegen(daten);
  if (offline) daten = essenOhneBeleg(daten);
  zustand.gezeichneteDaten = daten;
  zustand.offlineAnzeige = offline;  // Absagen ("Entfällt") nie aus einem Stand zeigen, der nicht aktuell sein kann
  // Fokus merken (Kennzeichen des Bedienelements): Das Neuzeichnen ersetzt die Knöpfe; ohne Nachfolger bleibt der Fokus im Inhalt.
  const fokusVorher = zeichenFokusMerken();
  const standFokus = standWrap.contains(document.activeElement) ? document.activeElement : null;  // der Datenstand zieht in den neuen Kopf um
  if (route.ansicht === "woche") zeichneWoche(route, daten, offline);
  else zeichneTag(route, daten, offline);
  if (fokusVorher && !inhalt.contains(document.activeElement)) (zeichenFokusFinden(fokusVorher) || inhalt).focus({ preventScroll: true });
  standFokus?.focus({ preventScroll: true });
  essenDetailsAuffrischen();  // ein offenes Essens-Detailfenster zeigt nie einen älteren Stand als die Ansicht
}
// Unter 1000 px blendet das Layout die feste Kalenderspalte aus (ohne Neuzeichnen): Ihr Fokus geht an die Datumswahl im Kopf.
matchMedia("(min-width: 1000px)").addEventListener("change", (ereignis) => {
  if (ereignis.matches || handyBreite.matches) return;
  // Der Browser meldet den verlorenen Fokus mitunter erst nach diesem Ereignis: danach prüfen.
  setTimeout(() => {
    if (kalenderFokusVerloren?.wurzel !== ".kalender-spalte" || (document.activeElement && document.activeElement !== document.body)) return;
    kalenderFokusVerloren = null;
    inhalt.querySelector(".datum-wahl")?.focus({ preventScroll: true });
  });
});
handyBreite.addEventListener("change", () => {
  // Eine angezeigte oder ladende Vorschau und ein begonnener Entwurf überstehen die Layoutänderung (Abschluss-Review, Finding 2).
  // Ein offenes Fenster „Ausnahme eintragen“ bleibt ebenfalls stehen; die Seite dahinter folgt beim Schließen.
  if (inhalt.querySelector(".vorschau-box:not(:empty), .vorschau-laedt, form[data-entwurf], dialog[open]")) return;
  const zuletzt = zustand.letzteDaten;
  const route = aktuelleRoute();
  const merker = kalenderFokusMerken() ?? kalenderFokusVerloren;
  kalenderFokusVerloren = null;
  if (merker?.wurzel === ".kalender-spalte") zustand.monatOffen = true;  // wer gerade im Kalender war, findet ihn am Handy aufgeklappt
  setTimeout(() => kalenderFokusZurueck(merker));  // nach dem Neuzeichnen unten
  if (persoenlicheAnsicht() && zuletzt && zuletzt.route.ansicht === route.ansicht && zuletzt.route.datum === route.datum
      && DATENANSICHTEN.has(route.ansicht)) {
    zeichnen(zuletzt.route, zuletzt.daten, zustand.offlineAnzeige);
  } else if (persoenlicheAnsicht() && route.ansicht === "planen" && route.bereich === "ausnahmen") {
    zeichnePlanen(route.vorgabe, route.bereich);  // Kopf, Filter und Knopf zum Eintragen stehen am Handy anders als am PC
  } else if (persoenlicheAnsicht() && route.ansicht === "essen" && !essenNeuAktiv()) {
    essenBeispielZeichnen();  // Reiter nur auf dem PC, am Handy führt die untere Navigation zu „Ausnahmen“
  }
});

// ---------- Dialoge ----------
for (const knopf of document.querySelectorAll("[data-schliessen]")) {
  knopf.addEventListener("click", () => knopf.closest("dialog").close());
}
// Fenster (Wunsch des Nutzers vom 07.12. und 08.12.2026): kleines Kreuz statt „Schließen“, ein Tipp neben das Fenster schließt es auch.
for (const kreuz of document.querySelectorAll(".dialog-kreuz")) kreuz.append(icon("schliessen"));
const essenDialog = document.getElementById("essen-dialog");
if (essenDialog) { dialogAussenSchliesst(essenDialog); dialogWegziehen(essenDialog); }
const mitteilungenDialog = document.getElementById("mitteilungen");
dialogAussenSchliesst(mitteilungenDialog);
dialogWegziehen(mitteilungenDialog);
// Fenster der Essen-Ansicht: Der Bestellkern zieht sie bis 40rem selbst weg, darüber (z. B. Handy quer) übernimmt homebase bis zur Handybreite.
const kernZieht = matchMedia("(max-width: 40rem)");
for (const id of ["fenster", "kalender"]) dialogWegziehen(document.getElementById(id), () => !kernZieht.matches);
// Die Rückfrage nach abgewählten Tagen legt der Bestellkern erst beim Öffnen in die Vorschau.
new MutationObserver((aenderungen) => {
  for (const { addedNodes } of aenderungen) for (const knoten of addedNodes) if (knoten.id === "abwahl-frage") dialogWegziehen(knoten, () => !kernZieht.matches);
}).observe(document.getElementById("fenster"), { childList: true });

let essenDetailsAnsicht = null;  // {kind, datum} des offenen Detailfensters
function essenDetailsAuffrischen() {
  const dialog = document.getElementById("essen-dialog");
  if (!dialog?.open || !essenDetailsAnsicht || essenDetailsAnsicht.schnell) return;  // die Bestätigung bleibt stehen
  const tag = essenTagSuchen(essenDetailsAnsicht.datum);
  if (tag && essenDetailsAnsicht.kind === null) return essenTagInhalt(tag);
  const kind = tag?.kinder.find((k) => k.id === essenDetailsAnsicht.kind);
  if (kind) essenDetailsInhalt(kind, tag);
}

// Essen eines Tages für alle Kinder (aus der Wochenzeile am Handy): Status ausgeschrieben, Gericht, offener Punkt.
function essenTagDetails(tag, ausloeser) {
  const dialog = document.getElementById("essen-dialog");
  essenDetailsAnsicht = { kind: null, datum: tag.datum };
  essenTagInhalt(tag);
  if (dialog.open) return;
  // Wurde die Woche inzwischen neu gezeichnet (Abruf, Verbindung), geht der Fokus an den neuen Essensknopf desselben Tages.
  dialog.addEventListener("close", () => {
    essenDetailsAnsicht = null;
    // In der breiten Woche (z. B. nach dem Drehen) gibt es keinen Essensknopf je Tag: dann der Tageslink.
    const ziel = ausloeser.isConnected ? ausloeser : document.querySelector(`.kuerzel-mini[data-datum="${tag.datum}"]`)
      || inhalt.querySelector(`a.tag-link[href="#/tag/${tag.datum}"], a[href="#/tag/${tag.datum}"]`) || inhalt;
    ziel.focus({ preventScroll: true });
  }, { once: true });
  dialog.showModal();
}
function essenTagInhalt(tag) {
  // Beim Auffrischen bleibt der Fokus am entsprechenden Knopf (Kennzeichen data-fokus), auch wenn der Inhalt ersetzt wird.
  const huelle = document.getElementById("essen-dialog");
  const fokus = huelle.contains(document.activeElement) ? document.activeElement.dataset.fokus || null : null;
  document.getElementById("essen-titel").textContent = `Essen · ${tag.titel}`;
  const alle = essenKinder(tag);
  const gemeinsam = alle.length > 1 ? essenSchnellKnoepfe(tag, alle, { klein: false, fokusPraefix: "essen-alle" }) : [];
  const mehrere = mehrereTageLink(tag, null);
  document.getElementById("essen-inhalt").replaceChildren(...[gemeinsam.length
    ? el("div", { class: "actions links essen-alle" }, gemeinsam) : null, el("ul", { class: "essen-tag-liste" }, alle.map((kind) =>
    el("li", {},
      kindZeichen(tag, kind),
      el("span", {}, el("strong", {}, `${kind.name}: ${kind.essen.text}`),
        [kind.essen.gericht, kind.essen.hinweis].filter(Boolean).map((t) => el("span", { class: "small muted" }, t))),
      el("span", { class: "essen-tag-knoepfe" },
        ...essenSchnellKnoepfe(tag, [kind], { klein: false }),
        el("button", { type: "button", class: "ghost", "data-fokus": `essen-kind-${kind.id}`, onclick: () => {
          essenDetailsAnsicht = { kind: kind.id, datum: tag.datum };
          essenDetailsInhalt(kind, tag);
          document.querySelector("#essen-dialog [data-schliessen]")?.focus();
        }, "aria-label": `Details zu ${kind.name}` }, "Details"))))), mehrere].filter(Boolean));
  if (fokus) essenFensterFokus(huelle, fokus);
}

// Fokus nach dem Neuzeichnen eines Essensfensters: am selben Bedienelement, sonst (die Aktion ist weggefallen, z. B. offline)
// an „Details“ desselben Kindes bzw. am Schließkreuz, nie ins Leere (Review PR #33).
function essenFensterFokus(huelle, fokus) {
  const finden = (name) => [...huelle.querySelectorAll("[data-fokus]")].find((x) => x.dataset.fokus === name);
  const kindAktion = /^essen-aktion-(?:bestellen|abbestellen)-(.+)$/.exec(fokus);
  const ziel = finden(fokus) || (kindAktion && finden(`essen-kind-${kindAktion[1]}`)) || huelle.querySelector("[data-schliessen]");
  ziel?.focus({ preventScroll: true });
}

function essenDetails(kind, tag, ausloeser) {
  const dialog = document.getElementById("essen-dialog");
  essenDetailsAnsicht = { kind: kind.id, datum: tag.datum };
  essenDetailsInhalt(kind, tag);
  if (dialog.open) return;
  dialog.addEventListener("close", () => { essenDetailsAnsicht = null; ausloeser.focus(); }, { once: true });
  dialog.showModal();
}

function essenDetailsInhalt(kind, tag) {
  const e = kind.essen;
  document.getElementById("essen-titel").textContent = `${kind.name} · ${tag.titel}`;
  const zeilen = [
    ["Status", e.text],
    ["Gericht", e.gericht || "nicht bekannt"],
  ];
  if (e.hinweis && !laeuftVonSelbst(e)) zeilen.push(["Zu klären", e.hinweis]);
  if (e.preis_cent !== undefined) zeilen.push(["Preis", euro(e.preis_cent)]);
  zeilen.push(["Quelle", e.quelle]);
  zeilen.push(["Abgerufen", `${standText(e.abgerufen)}${e.veraltet ? " · zu alt" : ""}${e.abruf_fehler ? " · Abruf fehlgeschlagen" : ""}`]);
  // Fokus merken (Kennzeichen des Bedienelements): Das Nachladen ersetzt den Inhalt, der Fokus geht an den Nachfolger.
  const huelle = document.getElementById("essen-dialog");
  const fokus = huelle.contains(document.activeElement) ? document.activeElement.dataset.fokus || null : null;
  const { grund } = essenAktion(kind);
  const bestellKnoepfe = essenSchnellKnoepfe(tag, [kind], { klein: false });
  document.getElementById("essen-inhalt").replaceChildren(...[
    el("dl", {}, zeilen.flatMap(([n, w]) => [el("dt", {}, n), el("dd", {}, w)])),
    bestellKnoepfe.length ? el("div", { class: "actions links" }, bestellKnoepfe)
      : grund && erlaubtesDatum(tag.datum) ? el("p", { class: "small muted" }, grund) : null,
    essenNeuAbrufen(tag, kind), mehrereTageLink(tag, kind)].filter(Boolean));
  if (fokus) essenFensterFokus(huelle, fokus);
}

// ---------- Essen für mehrere Tage und Wochen (essen-neu.js) ----------
// Nur mit echten Daten; im Beispielbetrieb wird nichts hiervon geladen. Einzelne Tage lassen sich weiter im Essensfenster bestellen.
let essenNeuModul = null;
let essenVorhaben = null;       // Vorauswahl nach einer Ausnahme: {aktion, kinder, von, bis}, gilt für genau eine Anzeige
let ruecksprungStelle = null;   // {ziel, oben}: Adresse und Scrollstand, von denen aus die Ansicht geöffnet wurde
const essenNeuAktiv = () => Boolean(zustand.rolle && zustand.lesebetrieb);
const essenNeuSichtbar = () => essenNeuAktiv() && aktuelleRoute().ansicht === "essen";

// Hier hat gerade etwas bei MensaMax begonnen: Der Fortschrittskreis zeigt es in jedem Bereich, auch wenn die Essen-Ansicht noch nicht geladen ist.
function mensaMitlesen() {
  if (essenNeuAktiv()) essenNeuLaden().then((modul) => modul.mitlesen()).catch(() => {});  // nur Anzeige
}
async function essenNeuLaden() {
  if (essenNeuModul) return essenNeuModul;
  const modul = await import("/essen-neu.js");
  if (!essenNeuModul) {
    modul.starten({
      api: apiAntwort, plusTage, montagVon, sichtbar: essenNeuSichtbar, banner: bannerSetzen,
      // Der Abrufknopf im Kopf der Übersicht; ohne Ansicht mit Datenstand wartet er verborgen in der App-Leiste.
      abrufknopf: () => standWrap.getClientRects().length ? standNeu : null,
      leistenUnten: ".handy-nav, .handy-datumskarte, .ausnahmen-leiste, .rhythmus-speichern", auffrischen: bereichAuffrischen,
      eigeneAuftraege: () => new Set([...zustand.offeneAuftraege].filter(([, a]) => a.geklaertUm === null && a.fensterOffen()).map(([id]) => id)), auftraegeFertig,
      wer: () => zustand.rolle && `${zustand.rolle}|${zustand.person?.id ?? ""}`,
      adresseVomLaden: () => adresseVomLaden,
      nichtAngemeldet: (fehler) => fehler instanceof NichtAngemeldet,
      anmelden: () => zeigeAnmeldung("Bitte erneut anmelden."),
      stoerung: (serverfehler) => zeigeLetztenStand({ serverfehler }),
      reiter: () => kopfzeile(organisierenTabs("essen")),
      // Genau dorthin, wo das Essensfenster offen war (es kann auch den Folgetag zeigen); nach einem Neuladen zum Tag aus der Adresse.
      ruecksprung: (herkunft, datum) => ruecksprungStelle?.ziel.startsWith(`#/${herkunft}`) ? ruecksprungStelle.ziel
        : herkunft === "heute" ? "#/heute" : `#/${herkunft}/${datum}`,
      vorrat: (pfad) => vorratHolen(pfad)?.daten ?? null,
      standGilt: essenNeuStandGilt, datumMerken: essenNeuDatumMerken,
      meldungenGeaendert: () => mitteilungenModul?.geaendert(), meldungenOeffnen: () => mitteilungenModul?.oeffnen(),
    });
    essenNeuModul = modul;
  }
  return essenNeuModul;
}

// Gehört die Antwort noch zu dieser Anmeldung? (Gleiche Prüfung wie in routeZeichnen.)
function essenNeuStandGilt(status) {
  if (status.rolle !== zustand.rolle || (status.person ?? null) !== (zustand.person?.id ?? null)) {
    standLoeschen();
    location.reload();
    return false;
  }
  zustand.buchen = Boolean(status.buchen);
  return true;
}

// Das gemeinsame Datum folgt dem Blättern in der Ansicht, damit „Ausnahmen“ und „Übersicht“ dort weitermachen. Die Adresse geht mit (ohne neuen Eintrag im
// Verlauf): Jeder Abgleich liest das Datum aus ihr (wahlDatumMerken), und „Zurück“ im Browser führt wieder zum gewählten Zeitraum.
// Beim Öffnen beginnt die Liste nie vor der laufenden Woche; ein früheres Datum bleibt dabei gewählt, sonst ginge es allein durch das Öffnen verloren.
function essenNeuDatumMerken(von, bis, oeffnen) {
  if (!essenNeuSichtbar()) return;  // inzwischen eine andere Ansicht: deren Adresse und Datum gelten
  const jetzt = zustand.wahlDatum || heuteBerlin();
  if ((jetzt >= von && jetzt <= bis) || (oeffnen && jetzt < montagVon(heuteBerlin()))) return;
  const heute = heuteBerlin();
  zustand.wahlDatum = von <= heute && heute <= bis ? null : von;  // sonst begänne eine neue Ausnahme am Montag statt heute
  history.replaceState(null, "", essenBereichPfad());
  navZieleSetzen();
  for (const [auswahl, pfad] of [['.unter-reiter a[href^="#/organisieren/essen"]', essenBereichPfad()], ['.unter-reiter a[href^="#/organisieren/ausnahmen"]', ausnahmenBereichPfad()]]) {
    for (const link of document.querySelectorAll(auswahl)) link.setAttribute("href", pfad);
  }
}

async function essenNeuZeichnen(r, hintergrund) {
  standSetzen(null);
  zustand.letzteDaten = null;  // diese Ansicht hat keinen gespeicherten Stand; eine Störung zeichnet hier nie einen anderen darüber
  const sitzung = zustand.sitzung;
  if (hintergrund && essenNeuModul && document.getElementById("essen-neu")) {
    await essenNeuModul.abgleichen();
    return true;
  }
  if (!document.getElementById("essen-neu")) {
    bannerSetzen(null);
    inhalt.replaceChildren(ladeText());
  }
  let modul;
  try { modul = await essenNeuLaden(); } catch {
    if (sitzung === zustand.sitzung && zustand.ansicht === r) verbindungsfehlerZeigen(true);
    return true;
  }
  if (sitzung !== zustand.sitzung || zustand.ansicht !== r || !essenNeuSichtbar()) return;
  const vorhaben = essenVorhaben;
  essenVorhaben = null;
  const datum = r.datum && erlaubtesDatum(r.datum) ? r.datum : null;
  await modul.zeigen(inhalt, { datum, kind: r.vorgabe?.kind || null, zurueck: r.vorgabe?.zurueck || null, vorhaben });
  return zustand.ansicht === r;
}

// Vom Essen eines Tages zur Mehrtagesansicht, geöffnet bei diesem Tag und Kind; „Zurück“ führt an dieselbe Stelle.
function mehrereTageLink(tag, kind) {
  const von = aktuelleRoute().ansicht;
  if (!essenNeuAktiv() || !["heute", "tag", "woche"].includes(von) || !erlaubtesDatum(tag.datum) || tag.datum < (zustand.letzteDaten?.daten.heute || heuteBerlin())) return null;
  const angaben = new URLSearchParams({ zurueck: von, ...(kind ? { kind: kind.id } : {}) });
  return el("p", { class: "mehrere-tage" }, el("a", { href: `#/organisieren/essen/${tag.datum}?${angaben}`, "data-fokus": "essen-mehrere", onclick: () => {
    ruecksprungStelle = { ziel: von === "heute" ? "#/heute" : location.hash, oben: window.scrollY };
  } }, zustand.buchen ? "Mehrere Tage bestellen oder abbestellen" : "Mehrere Tage ansehen"));
}

// ---------- Essen schnell bestellen oder abbestellen (Wunsch des Nutzers vom 14.12.2026) ----------
// Ein Tipp aufs Essenssymbol, dann „Abbestellen“ (für ein Kind oder für alle), dann eine Bestätigung: Mehr Schritte braucht es
// nicht. Ist der Stand unklar (zu alt, Abruffehler), liest homebase die Woche vorher selbst bei MensaMax; die Bestätigung zeigt
// danach den frischen Stand. Gesendet wird wie überall nur, was die Vorschau des Servers zeigt (gleiche Prüfung, gleiche Kennung).
let essenSchnellNr = 0;

// Welche Aktionen für dieses Kind gleich angeboten werden. Bei unklarem Stand beide: homebase liest dann zuerst nach.
function essenSchnellAktionen(kind, tag) {
  const { aktion } = essenAktion(kind);
  if (aktion) return [aktion];
  if (!essenNachlesbar(kind, tag)) return [];
  return ["bestellen", "abbestellen"];
}
// Unklarer Stand, den homebase vor dem Bestellen selbst nachlesen kann (echte Daten mit Buchen, Woche abrufbar, online).
function essenNachlesbar(kind, tag) {
  const e = kind.essen;
  if (!zustand.buchen || zustand.offlineAnzeige || !abrufErlaubt() || e.in_bearbeitung || e.keine_ausgabe) return false;
  if (!erlaubtesDatum(tag.datum) || (heuteIso() && tag.datum < heuteIso())) return false;
  if (!wochenAbrufbar(montagVon(tag.datum))) return false;
  return e.status === "unbekannt" || e.veraltet || e.abruf_fehler || e.hinweis_art === "mittagessen_pruefen";
}

// Knöpfe „Bestellen“ / „Abbestellen“ für ein Kind oder (kinder mit mehreren Einträgen) für alle zusammen.
// vorher: läuft vor dem Öffnen (z. B. „Tag bearbeiten“ schließen, das Essensfenster liegt dann allein oben).
function essenSchnellKnoepfe(tag, kinder, { klein = true, fokusPraefix = "essen-aktion", vorher = null, zusatz = "" } = {}) {
  const gemeinsam = (wert) => kinder.every((k) => essenSchnellAktionen(k, tag).includes(wert));
  const alle = kinder.length > 1;
  const wer = alle ? (kinder.length === 2 ? "beide" : "alle") : null;
  return ["bestellen", "abbestellen"].filter(gemeinsam).map((aktion) => {
    const wort = aktion === "bestellen" ? "Bestellen" : "Abbestellen";
    const name = alle ? `Für ${wer} ${aktion}${zusatz}` : `Essen für ${kinder[0].name} ${aktion}${zusatz}`;
    return el("button", { type: "button", class: `${aktion === "bestellen" ? "primary" : "ghost abbestellen"}${klein ? " klein" : ""} essen-aktion`,
      "data-fokus": `${fokusPraefix}-${aktion}-${kinder.map((k) => k.id).join("-")}`, disabled: Boolean(zustand.essenAuftragLaeuft),
      "aria-label": name, onclick: (ev) => {
        const ausloeser = ev.currentTarget;
        vorher?.();
        essenSchnell(tag, kinder.map((k) => k.id), aktion, ausloeser);
      } },
    alle ? `${wort}: ${wer}` : wort);
  });
}

function mensaFertigAbwarten(sitzung) {
  return new Promise((fertig) => {
    const pruefen = () => {
      if (sitzung !== zustand.sitzung || !mensaLaeuft()) return fertig();
      setTimeout(pruefen, 300);
    };
    pruefen();
  });
}

// Grund, den MensaMax nach Ablauf der Bestellfrist beim Stornieren liefert (homebase hat dann „Nein“ gewählt).
const FRIST_NEIN = /Bestellfrist in MensaMax abgelaufen/;

// Offenes Schnell-Ergebnis mit unklaren Tagen: übernimmt den beim Server nachgelesenen Ausgang (offeneAuftraegeKlaeren).
let essenSchnellErgebnis = null;

async function essenSchnell(tag, kindIds, aktion, ausloeser = null, { trotzTage = [] } = {}) {
  essenSchnellErgebnis = null;
  const dialog = document.getElementById("essen-dialog");
  const nr = ++essenSchnellNr;
  const sitzung = zustand.sitzung;
  const ab = aktion === "abbestellen";
  const kinder = kindIds.map((id) => tag.kinder.find((k) => k.id === id)).filter(Boolean);
  const namen = namenListe(kinder.map((k) => k.name));
  // Aktuell nur, solange genau diese Ansicht im Fenster steht: Nach Schließen und Öffnen anderer Essensdetails ist sie ersetzt.
  const aktuell = () => nr === essenSchnellNr && sitzung === zustand.sitzung && dialog.open && bereich.isConnected;
  essenDetailsAnsicht = { kind: null, datum: tag.datum, schnell: true };
  document.getElementById("essen-titel").textContent = `${ab ? "Abbestellen" : "Bestellen"} · ${tag.titel}`;
  const inhaltFenster = document.getElementById("essen-inhalt");
  const status = el("p", { class: "small", role: "status", tabindex: "-1" });
  const abbrechen = el("button", { type: "button", class: "ghost", "data-fokus": "schnell-abbrechen", "data-schliesst": "", onclick: () => dialog.close() }, "Abbrechen");
  const knoepfe = fensterFuss(abbrechen);
  const bereich = el("div", { class: "essen-schnell" }, status, knoepfe);
  inhaltFenster.replaceChildren(bereich);
  if (!dialog.open) {
    dialog.addEventListener("close", () => {
      essenDetailsAnsicht = null;
      if (ausloeser?.isConnected) ausloeser.focus({ preventScroll: true });
    }, { once: true });
    dialog.showModal();
  }
  status.focus({ preventScroll: true });
  // 1. Unklarer Stand: erst die Woche bei MensaMax lesen (für ein Kind nur dieses, sonst alle).
  if (kinder.some((k) => essenNachlesbar(k, tag))) {
    status.textContent = `${namen}: MensaMax wird gelesen …`;
    if (mensaLaeuft()) await mensaFertigAbwarten(sitzung);
    if (!aktuell()) return;
    const woche = montagVon(tag.datum);
    mensaEinzelZiel = null;
    await mensaStarten({ woche, anzahl: 1, kind: kinder.length === 1 ? kinder[0].id : null });
    // Startete ein anderer Tab gerade einen eigenen Abruf (409), verfolgt mensaStarten dessen Lauf: Er zählt nur, wenn er diese
    // Woche und alle gewählten Kinder gelesen hat; sonst bleibt der Stand unbekannt.
    const lauf = mensaStatus?.nr;
    await mensaFertigAbwarten(sitzung);
    if (!aktuell()) return;
    const deckt = (s) => Boolean(s) && s.nr === lauf && (s.wochen || []).includes(woche)
      && (!s.kind || (kinder.length === 1 && s.kind === kinder[0].id));
    if (mensaStatus?.zustand !== "fertig") {
      status.className = "small problem";
      status.textContent = mensaStatus?.text || "MensaMax konnte nicht gelesen werden. Es wurde nichts gesendet.";
      return;
    }
    if (!lauf || !deckt(mensaStatus)) {
      status.className = "small problem";
      status.textContent = "Stand unbekannt – MensaMax wurde gerade für eine andere Auswahl gelesen. Es wurde nichts gesendet. "
        + "Bitte gleich noch einmal versuchen.";
      abbrechen.textContent = "Schließen";
      return;
    }
  }
  // 2. Vorschau des Servers: genau diese Tage und diese Summe werden beim Senden geprüft.
  status.textContent = `${namen}: wird geprüft …`;
  const anfrage = { aktion, tage: kinder.map((k) => ({ kind: k.id, datum: tag.datum })) };
  let v;
  const stoerungVorher = zustand.stoerNummer;
  try {
    v = await api("/api/essen/vorschau", { method: "POST", body: JSON.stringify(anfrage) });
  } catch (fehler) {
    if (fehler instanceof NichtAngemeldet) { dialog.close(); return zeigeAnmeldung("Bitte erneut anmelden."); }
    if (!aktuell()) return;
    status.className = "small problem";
    status.textContent = fehler instanceof Verbindungsfehler ? "Keine Verbindung. Es wurde nichts gesendet." : fehler.message;
    return;
  }
  if (!aktuell()) return;
  // Kam die Vorschau nach einer Störung an oder ist der Stand ungeprüft, ist sie überholt: nichts zum Bestätigen anbieten.
  if (zustand.standUngeprueft || stoerungVorher !== zustand.stoerNummer) {
    status.className = "small problem";
    status.textContent = "Stand unbekannt – die Verbindung war gestört. Es wurde nichts gesendet. Bitte nach dem Wiederverbinden neu öffnen.";
    abbrechen.textContent = "Schließen";
    return;
  }
  const tageVon = (k) => k.tage[0] || {};
  const passend = v.kinder.filter((k) => tageVon(k).art === aktion);
  const andere = v.kinder.filter((k) => tageVon(k).art !== aktion);
  const nicht = andere.map((k) => el("li", {}, `${k.name}: ${tageVon(k).text || "nicht möglich"}`));
  if (!v.anzahl) {
    status.className = "small";
    status.replaceChildren(el("span", {}, ab ? "Nichts abzubestellen." : "Nichts zu bestellen."), el("ul", { class: "schnell-liste" }, nicht));
    abbrechen.textContent = "Schließen";
    return;
  }
  const preis = v.ohne_preis ? (v.summe_cent ? `${euro(v.summe_cent)} + ${v.ohne_preis} Preis unbekannt` : "Preis unbekannt") : euro(v.summe_cent);
  const frist = [...new Set(passend.map((k) => tageVon(k).frist).filter(Boolean))];
  // Nach Ablauf der Bestellfrist löscht MensaMax nur nach Rückfrage, und danach geht kein erneutes Bestellen: vorher sagen.
  const trotz = ab ? fristTrotz(v, trotzTage) : [];
  status.className = "";
  status.replaceChildren(...[
    el("span", { class: "schnell-text" }, `${namenListe(passend.map((k) => k.name))} ${ab ? "abbestellen" : "bestellen"} · ${ab ? `Erstattung ${preis}` : preis}`
      + (echtGebucht(v) ? "" : " (Simulation)")),
    ...frist.map((f) => el("span", { class: "muted" }, ` ${f}`)),
    trotz.length ? fristWarnung(v, trotz) : null,
    nicht.length ? el("ul", { class: "schnell-liste muted" }, nicht) : null].filter(Boolean));
  const ja = el("button", { type: "button", class: `primary essen-aktion`, "data-fokus": "schnell-ja",
    disabled: Boolean(zustand.essenAuftragLaeuft) }, trotz.length ? "Trotzdem abbestellen" : ab ? "Abbestellen" : "Bestellen");
  knoepfe.replaceChildren(abbrechen, ja);
  bereich.dataset.bestaetigung = "";  // Schutz bei Verbindungsstörung (bestaetigungenSperren), bis gesendet wird
  bestaetigungenSperren();
  ja.focus({ preventScroll: true });
  ja.addEventListener("click", () => essenSchnellSenden({ anfrage, v, ja, abbrechen, status, aktuell, ab, dialog, trotz,
    // Folgeaktion mit dem frisch geladenen Tagesstand (nach dem Senden neu geladen), nie mit dem Stand vor dem Nachlesen.
    nochmal: (ids) => essenSchnell(essenTagSuchen(tag.datum) || tag,
    ids, "abbestellen", ausloeser, { trotzTage: [tag.datum] }) }));
}

// 3. Senden: dieselben Regeln wie bei der Zeitraum-Vorschau (eine Kennung je Bestätigung, nie zwei Aufträge zugleich,
// unklare Rückmeldung bleibt „Stand unbekannt“, bis der Server sie klärt).
// mehrereTage: Das Ergebnis nennt je Zeile auch den Tag. schliessbar: Das Fenster darf während des Sendens zugehen (der Auftrag läuft auf dem
// Server weiter, „Essen“ zeigt den Ausgang). danach(e): nach jedem gezeichneten Ergebnis.
async function essenSchnellSenden({ anfrage, v, ja, abbrechen, status, aktuell, ab, dialog, trotz = [], nochmal = null, mehrereTage = false,
  schliessbar = false, danach = null }) {
  if (ja.disabled || zustand.standUngeprueft) return;  // gesperrt (z. B. Verbindung gestört): nie senden
  const auftrag = essenAuftragBeginnen();
  if (!auftrag) {
    status.textContent = "Es wird gerade ein anderer Essensauftrag gesendet. Bitte die Rückmeldung abwarten.";
    return;
  }
  const sitzung = zustand.sitzung;
  const anfrageId = neueAnfrageId();
  const paare = v.kinder.flatMap((k) => k.tage.filter((t) => t.art === v.aktion).map((t) => ({ kind: k.kind, datum: t.datum })));
  ja.disabled = true;
  ja.textContent = "Wird gesendet …";
  abbrechen.disabled = !schliessbar;
  status.closest(".essen-schnell")?.removeAttribute("data-bestaetigung");  // gesendet: keine offene Bestätigung mehr
  auftragOffen(anfrageId, paare, aktuell);
  const wartet = el("span", { class: "muted", "data-wartet": "" });
  status.append(wartet);
  const wartenEnde = echtGebucht(v) ? wartenVerfolgen(anfrageId, (grund) => {
    const text = grund ? ` ${grund}` : "";
    if (wartet.textContent !== text) wartet.textContent = text;
    ja.textContent = grund ? "Eingereiht" : "Wird gesendet …";
  }) : () => {};
  let e;
  let gelesen = false;
  try {
    const ungelesen = v.kinder.flatMap((k) => k.tage.filter((t) => t.lesen).map((t) => ({ kind: k.kind, datum: t.datum })));
    const frist = trotz.length ? { trotz_frist: trotz } : {};
    // Ungelesene Tage: Beim Abbestellen liest der Server zuerst und bestellt nur Bestelltes ab, beim Bestellen gilt der Durchgang des Bestellkerns.
    e = !ungelesen.length ? await api("/api/essen/bestellen", { method: "POST", body: JSON.stringify({ ...anfrage, anfrage_id: anfrageId, bestaetigt: bestaetigungAus(v), ...frist }) })
      : ab ? await api("/api/essen/abbestellen", { method: "POST", body: JSON.stringify({ anfrage_id: anfrageId, tage: paare, ...frist,
        ...(v.anzahl ? { bestaetigt: bestaetigungAus(v), konto_kinder: v.konto_kinder } : {}) }) })
        : await api("/api/essen/bestellen", { method: "POST", body: JSON.stringify({ aktion: "bestellen", anfrage_id: anfrageId, lesen: ungelesen,
          ...(v.anzahl ? { tage: paare.filter((p) => !ungelesen.some((u) => u.kind === p.kind && u.datum === p.datum)), bestaetigt: bestaetigungAus(v) } : {}) }) });
    if (!bestellantwortLesbar(e)) throw new Verbindungsfehler("Rückmeldung nicht lesbar.");
    gelesen = true;
    wartenEnde();
  } catch (fehler) {
    wartenEnde();
    if (sitzung !== zustand.sitzung) return;
    essenAuftragBeenden(auftrag);
    if (fehler instanceof NichtAngemeldet) { auftragGeklaert(anfrageId); dialog.close(); return zeigeAnmeldung("Bitte erneut anmelden."); }
    if (eindeutigAbgelehnt(fehler)) {
      auftragGeklaert(anfrageId);  // nichts gesendet
      e = { gebucht: [], unklar: [], nicht_gebucht: paare.map((p) => ({ ...p, name: v.kinder.find((k) => k.kind === p.kind)?.name,
        grund: `Nicht gesendet: ${fehler.message}` })) };
    } else {
      auftragOhneRueckmeldung(anfrageId);
      offeneAuftraegeKlaeren();
      e = { gebucht: [], nicht_gebucht: [], unklar: paare.map((p) => ({ ...p, name: v.kinder.find((k) => k.kind === p.kind)?.name,
        grund: "Keine lesbare Rückmeldung – ob gesendet wurde, ist unklar. homebase klärt das beim Server." })) };
    }
  }
  if (sitzung !== zustand.sitzung) return;
  if (gelesen) {
    essenAuftragBeenden(auftrag);
    if (echtGebucht(e) && e.unklar.length) { auftragOhneRueckmeldung(anfrageId); offeneAuftraegeKlaeren(); }
    else auftragGeklaert(anfrageId);
  }
  essenAnzeigenAktualisieren();
  // Neuer Stand vom Server; „Trotzdem abbestellen“ wartet darauf, damit die Folgevorschau ihn nutzt.
  const auffrischen = DATENANSICHTEN.has(aktuelleRoute().ansicht) ? route({ hintergrund: true }) : Promise.resolve();
  const ok = ab ? "Abbestellt" : "Bestellt";
  // Ergebnis zeichnen; auch später mit dem beim Server nachgelesenen Ausgang (offeneAuftraegeKlaeren, docs/mensamax-buchen.md
  // Abschnitt 2), solange dieses Fenster offen ist.
  const zeichnen = (e, nachgelesen = false) => {
    if (!aktuell()) { if (essenSchnellErgebnis?.id === anfrageId) essenSchnellErgebnis = null; return false; }
    const zusatz = nachgelesen ? " · beim Server nachgelesen" : "";
    const wer = (z) => (mehrereTage ? `${z.name} · ${datumKurz(z.datum)}` : z.name);
    const zeilen = [
      ...e.gebucht.map((z) => el("li", { class: "ok" }, `✓ ${wer(z)}: ${ok}${e.durchgang ? [z.preis_cent == null ? "" : ` · ${euro(z.preis_cent)}`, z.grund ? ` · ${z.grund}` : ""].join("") : ""}${e.simulation === false ? "" : e.simulation ? " (Simulation)" : ""}${zusatz}`)),
      ...e.nicht_gebucht.map((z) => el("li", { class: "problem" }, `✕ ${wer(z)}: ${ab ? "Nicht abbestellt" : "Nicht bestellt"} – ${z.grund || "–"}${zusatz}`)),
      ...[...e.unklar, ...(e.stand_unbekannt ?? [])].map((z) => el("li", { class: "problem" }, `? ${wer(z)}: ${z.grund || "Stand unklar"}${zusatz}`)),
      ...(e.uebersprungen ?? []).map((z) => el("li", {}, `– ${wer(z)}: ${{ "nichts bestellt": "War nicht bestellt", "schon bestellt": "Ist schon bestellt" }[z.grund]
        || `Übersprungen – ${z.grund || "–"}`}${zusatz}`)),
    ];
    // Bestellfrist vorbei und homebase hat in MensaMax „Nein“ gewählt: erst nach eigener Bestätigung „Ja“ (nie automatisch).
    const fristKinder = ab && !trotz.length && nochmal ? [...new Set(e.nicht_gebucht.filter((z) => FRIST_NEIN.test(z.grund || "")).map((z) => z.kind))] : [];
    status.className = "small";
    status.replaceChildren(el("ul", { class: "schnell-liste" }, zeilen));
    ja.remove();
    status.closest(".essen-schnell")?.querySelector("[data-fokus='schnell-trotz']")?.remove();
    if (fristKinder.length) {
      abbrechen.after(el("button", { type: "button", class: "primary essen-aktion", "data-fokus": "schnell-trotz",
        onclick: async (ev) => {
          ev.currentTarget.disabled = true;
          await auffrischen.catch(() => {});
          if (aktuell()) nochmal(fristKinder);  // inzwischen geschlossen oder ersetzt: nichts mehr öffnen
        } }, "Trotzdem abbestellen"));
    }
    abbrechen.disabled = false;
    abbrechen.textContent = "Fertig";
    danach?.(e);
    if (!nachgelesen) abbrechen.focus({ preventScroll: true });
    // Weiter verfolgen, solange Tage unklar sind; sonst ist der Ausgang endgültig.
    essenSchnellErgebnis = e.unklar.length ? { id: anfrageId, zeichnen, unklar: e.unklar, gebucht: e.gebucht, nicht_gebucht: e.nicht_gebucht } : (essenSchnellErgebnis?.id === anfrageId ? null : essenSchnellErgebnis);
    return true;
  };
  if (zeichnen(e) && !e.unklar.length) ausgangGezeigt(anfrageId);
  await auffrischen;
}

// ---------- Planen (nur Eltern): Ausnahmen und Wochenrhythmus ----------
const WOCHENTAGE = [["mo", "Mo"], ["di", "Di"], ["mi", "Mi"], ["do", "Do"], ["fr", "Fr"], ["sa", "Sa"], ["so", "So"]];
const WOCHENTAG_NAMEN = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"];
const AUSNAHME_ARTEN = {
  krank: { text: "Bleibt zuhause", fuer: "kind", zeitraum: true },
  spaeter_bringen: { text: "Später bringen", fuer: "kind" },
  frueher_abholen: { text: "Früher abholen", fuer: "kind" },
  zustaendigkeit: { text: "Wer bringt oder holt, ändert sich", fuer: "kind" },
  essen_verzicht: { text: "Isst nicht mit", fuer: "kind", zeitraum: true },
  // Termine der Erwachsenen kommen aus dem Kalender. Diese Arten sind nur noch für ältere Einträge da.
  nicht_verfuegbar: { text: "Privater Termin / nicht verfügbar", fuer: "eltern", alt: true },
  laenger_arbeiten: { text: "Länger arbeiten", fuer: "eltern", alt: true },
  dienstreise: { text: "Dienstreise", fuer: "eltern", zeitraum: true, alt: true },
};

function neueAnfrageId() {
  try { return crypto.randomUUID(); } catch { return `a-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`; }
}

let planenAbruf = 0;
async function zeichnePlanen(vorgabe = null, bereich = "ausnahmen") {
  if (vorgabe instanceof Event) vorgabe = null;
  // Nur zeichnen, solange Planen angezeigt wird; nie eine andere Ansicht durch "Lädt …" ersetzen.
  if (aktuelleRoute().ansicht !== "planen") return;
  const abruf = ++planenAbruf;
  const adresse = location.hash;
  bereich = bereich === "rhythmus" ? "rhythmus" : (aktuelleRoute().bereich || "ausnahmen");
  if (bereich === "rhythmus" && zustand.rolle !== "eltern") {
    // Der Wochenrhythmus ist eine Einstellung: nur mit Eltern-Zugang (der Server lehnt das Speichern sonst ab).
    inhalt.replaceChildren(el("div", { class: "state", role: "status" },
      el("p", {}, "Den Wochenrhythmus ändern die Eltern mit ihrem eigenen Zugang (Profil → Wochenrhythmus)."),
      el("a", { class: "nav-btn ghost", href: ausnahmenBereichPfad() }, "Zu den Ausnahmen")));
    return;
  }
  const sitzung = zustand.sitzung;
  // Nur zeichnen, wenn Sitzung und Reiter (Ausnahmen bzw. Wochenrhythmus) noch dieselben sind.
  const nochAktuell = () => {
    const r = aktuelleRoute();
    // Gleiche Sitzung, gleiche vollständige Auswahl (Reiter und Vorgaben in der Adresse) und jüngster Abruf.
    return sitzung === zustand.sitzung && r.ansicht === "planen" && r.bereich === bereich
      && abruf === planenAbruf && location.hash === adresse;
  };
  const vorab = bereich === "ausnahmen" && !inhalt.dataset.route && zeichenModul ? vorratHolen("/api/planung") : null;
  if (vorab) {
    ausnahmenBildZeichnen(vorab.daten);
    window.scrollTo(0, 0);  // sonst bliebe der Scrollstand der vorigen Ansicht
  } else inhalt.replaceChildren(ladeText());
  let planung;
  try {
    [planung] = await Promise.all([api("/api/planung"), bereich === "ausnahmen" ? kinderzeichenLaden() : null]);
  } catch (fehler) {
    if (!nochAktuell()) return;
    if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
    inhalt.replaceChildren(el("div", { class: "state fehler", role: "alert" },
      el("p", {}, fehler instanceof Verbindungsfehler ? "Keine Verbindung. Planen ist gerade nicht möglich." : fehler.message),
      // Erneut mit denselben Angaben (z. B. vorausgefüllte Ausnahme aus der Adresse).
      el("button", { type: "button", class: "primary", onclick: () => zeichnePlanen(vorgabe, bereich) }, "Erneut versuchen")));
    return;
  }
  if (!nochAktuell()) return;
  if (vorab && planung.aenderbar && gleicheAntwort(vorab, "/api/planung")) return ausnahmenBildFreigeben(planung, vorgabe);
  planungZeichnen(planung, vorgabe, bereich);
}
// Beim Wechsel steht die Seite sofort aus dem Vorrat da, bis zur Antwort des Servers nur als Bild: ohne Fenster zum Eintragen und nicht
// bedienbar. So arbeitet niemand mit einem überholten Stand, und nach der Antwort oder einem Fehler gilt dasselbe wie ohne Vorrat. Nur
// die Reiter bleiben frei. Dauert es länger, steht neben der Überschrift „Wird aktualisiert …“ (app.css).
function ausnahmenBildZeichnen(planung) {
  planungZeichnen(planung, null, "ausnahmen", true);
  inhalt.querySelector("h1")?.after(el("span", { class: "small muted bild-hinweis", role: "status" }, "Wird aktualisiert …"));
  for (const teil of inhalt.children) if (!teil.matches(".unter-reiter")) teil.inert = true;
}
function ausnahmenBildFreigeben(planung, vorgabe) {
  inhalt.querySelector(".bild-hinweis")?.remove();
  for (const teil of inhalt.children) teil.inert = false;
  ausnahmeFensterAnhaengen(planung, vorgabe);
}
function ausnahmeFensterAnhaengen(planung, vorgabe) {
  const fenster = ausnahmeFenster(planung, vorgabe);
  inhalt.append(fenster);
  if (vorgabe?.art) fenster.showModal();  // aus einem Hinweis vorausgefüllt, z. B. „Wer übernimmt?“
}
function planungZeichnen(planung, vorgabe, bereich, bild = false) {
  const handy = persoenlichesHandy() && bereich === "ausnahmen";
  const kopf = bereich === "rhythmus"
    ? profilKopf("Wochenrhythmus", { ziel: PROFIL_PFAD, info: `Die übliche Woche: Betreuungszeiten, wer bringt und abholt, Mittagessen und Arbeitszeiten. Gespeicherte Versionen gelten ab: ${planung.versionen.map(datumKurz).join(", ") || "–"}` })
    : handy ? [el("header", { class: "handy-kopf" }, el("h1", { class: "handy-seitentitel" }, "Ausnahmen"), planung.aenderbar ? ausnahmenFilterKnopf() : null)]
    : [organisierenTabs(bereich), el("div", { class: "view-head ausnahmen-kopf" }, el("h1", {}, "Ausnahmen"), planung.aenderbar ? ausnahmeNeuKnopf() : null)];
  if (!planung.aenderbar) {
    inhalt.replaceChildren(...kopf, el("section", { class: "panel" },
      el("h2", {}, "Planen ist noch nicht eingerichtet"),
      el("p", {}, "Für homebase ist kein Speicherort (Datenordner) eingerichtet. Ohne ihn würden Änderungen beim nächsten Start verloren gehen."),
      el("p", { class: "small muted" }, "Einrichtung: siehe docs/etappe-a.md, Abschnitt „Eltern-Code ändern“ (gleicher Datenordner).")));
    return;
  }
  const namen = Object.fromEntries([...planung.kinder, ...planung.personen].map((p) => [p.id, p.name]));
  if (bereich === "rhythmus") { inhalt.replaceChildren(...kopf, rhythmusKarte(planung)); return; }
  inhalt.replaceChildren(...kopf, ausnahmenListe(planung, namen));
  ausnahmenFilterKnopfZeigen(planung);
  if (!bild) ausnahmeFensterAnhaengen(planung, vorgabe);
}

// Ausnahmen (Entscheidung des Nutzers vom 26.12.2026): Die Seite zeigt zuerst, was ansteht. Eingetragen wird in einem Fenster
// (am Handy als Blatt von unten), das danach die Folgen zeigt. Der Knopf dazu steht am PC im Kopf und am Handy in der schwebenden Leiste.
function ausnahmeNeuKnopf() {
  return el("button", { type: "button", class: "primary", id: "ausnahme-neu", onclick: () => document.getElementById("ausnahme-dialog")?.showModal() },
    "+ Ausnahme eintragen");
}
// Am Handy liegen die Filter hinter diesem Zeichen im Kopf; ein Punkt und der zugängliche Name sagen, dass sie wirken.
function ausnahmenFilterKnopf() {
  return el("button", { type: "button", class: "handy-pfeil ausnahmen-filterknopf", id: "ausnahmen-filterknopf", "aria-controls": "ausnahmen-filter",
    onclick: () => {
      zustand.ausnahmenFilterOffen = !zustand.ausnahmenFilterOffen;
      document.getElementById("ausnahmen-filter")?.classList.toggle("offen", zustand.ausnahmenFilterOffen);
      ausnahmenFilterKnopfZeigen();
    } }, icon("filter"));
}
function ausnahmenFilterKnopfZeigen(planung = null) {
  const knopf = document.getElementById("ausnahmen-filterknopf");
  if (!knopf) return;
  const aktiv = ausnahmenGefiltert(zustand.ausnahmenFilter);
  if (planung) knopf.hidden = !planung.ausnahmen.length && !aktiv;
  knopf.toggleAttribute("data-aktiv", aktiv);
  knopf.setAttribute("aria-expanded", String(Boolean(zustand.ausnahmenFilterOffen)));
  knopf.title = aktiv ? "Filter (aktiv)" : "Filter";
  knopf.setAttribute("aria-label", knopf.title);
}

// Zeichen einer Person: bei Kindern Farbe und Foto wie in Essen, sonst ein neutraler Kreis mit dem Anfangsbuchstaben.
function personZeichen(planung, id, klein = false) {
  const kinder = zeichenModul ? kinderMitZeichen({ kinder: planung.kinder.map((k) => ({ ...k, essen: k.essen_aktiv })), zeichen: planung.zeichen }) : [];
  const i = kinder.findIndex((k) => k.id === id);
  const name = [...planung.kinder, ...planung.personen].find((p) => p.id === id)?.name || "?";
  return el("span", { class: `bestellung person-zeichen${klein ? " mini" : ""}` },
    i < 0 ? el("span", { class: "familie-zeichen", "aria-hidden": "true" }, name.slice(0, 1).toUpperCase()) : zeichenModul.kinderzeichen(kinder, i));
}

function feldZeile(beschriftung, id, eingabe, hinweis) {
  eingabe.id = id;
  return el("div", { class: "feld" }, el("label", { for: id }, beschriftung), eingabe,
    hinweis ? el("p", { class: "small muted" }, hinweis) : null);
}

function auswahl(optionen, wert, attrs = {}) {
  return el("select", attrs, optionen.map(([v, t]) => el("option", { value: v, selected: v === wert }, t)));
}

function personenOptionen(planung, leerText) {
  return [["", leerText], ...planung.personen.map((p) => [p.id, p.name])];
}

function ausnahmeFenster(planung, vorgabe) {
  const handy = persoenlichesHandy();
  const art = auswahl(Object.entries(AUSNAHME_ARTEN).filter(([, a]) => !a.alt).map(([wert, a]) => [wert, a.text]), "", { required: true });
  // „Wer?“ als Kästchen je Kind: eins oder mehrere (Wunsch des Nutzers vom 15.12.2026); gespeichert wird je Kind eine Ausnahme.
  const kinderBoxen = planung.kinder.map((k, i) => ({ id: k.id,
    box: el("input", { type: "checkbox", id: `a-kind-${k.id}`, value: k.id, checked: i === 0 }) }));
  const gewaehlteKinder = () => kinderBoxen.filter((x) => x.box.checked).map((x) => x.id);
  const werGruppe = el("fieldset", { class: "chips", id: "a-wer" }, el("legend", {}, "Wer?"),
    kinderBoxen.map((x) => el("label", { class: "chip", for: x.box.id }, x.box, planung.kinder.find((k) => k.id === x.id).name)));
  const notizBeschriftung = () => {
    zeilen.notiz.querySelector("label").textContent = gewaehlteKinder().length > 1 ? "Notiz zu den Kindern (freiwillig)" : "Notiz zum Kind (freiwillig)";
  };
  // Vorgabe ist das gemeinsame Datum (zuletzt gewählter Tag), sonst heute.
  const startDatum = zustand.wahlDatum && erlaubtesDatum(zustand.wahlDatum) ? zustand.wahlDatum : planung.heute;
  const datum = el("input", { type: "date", value: startDatum, min: ERSTES_DATUM, max: LETZTES_DATUM, required: true });
  const datumBis = el("input", { type: "date", value: startDatum, min: ERSTES_DATUM, max: LETZTES_DATUM, required: true });
  const zeitVon = zeitEingabe();
  const zeitBis = zeitEingabe();
  const uhrzeit = zeitEingabe();
  const bringt = auswahl(personenOptionen(planung, "unverändert"), "");
  const holt = auswahl(personenOptionen(planung, "unverändert"), "");
  const person = auswahl(personenOptionen(planung, "niemand – offen"), "");
  const notiz = el("input", { type: "text", maxlength: 200, autocomplete: "off" });
  const meldung = el("p", { class: "form-meldung", role: "alert" });
  const status = el("p", { class: "small ok-text", role: "status" });
  const vorschauBox = el("div", { class: "vorschau-box" });
  const vorschauMeldung = el("p", { class: "form-meldung", role: "alert" });
  const vorschauStatus = el("p", { class: "small ok-text", role: "status" });
  const vorschauKnopf = el("button", { type: "submit", class: "primary" }, "Weiter zur Vorschau");
  const speichernKnopf = el("button", { type: "button", class: "primary", disabled: true }, "Speichern");
  const zurueckKnopf = el("button", { type: "button", class: "ghost" }, "Zurück");
  const zuruecksetzen = el("button", { type: "reset", class: "ghost", hidden: !vorgabe?.art }, "Zurücksetzen");
  const zeilen = {
    wer: el("div", { class: "feld bestellung" }, werGruppe),
    datum: feldZeile("Datum", "a-datum", datum),
    bis: feldZeile("Bis einschließlich", "a-bis", datumBis),
    uhrzeit: feldZeile("Uhrzeit", "a-uhrzeit", uhrzeit),
    person: feldZeile("Wer übernimmt?", "a-person", person),
    bringt: feldZeile("Wer bringt?", "a-bringt", bringt),
    holt: feldZeile("Wer holt ab?", "a-holt", holt),
    von: feldZeile("Von (Uhrzeit)", "a-von", zeitVon),
    zbis: feldZeile("Bis (Uhrzeit)", "a-zbis", zeitBis),
    notiz: feldZeile("Notiz zum Kind (freiwillig)", "a-notiz", notiz, " "),
  };
  // Datum und Zeitraum wählt der Monatskalender (auf allen Geräten, Wunsch des Nutzers vom 09.12.2026); die Datumsfelder
  // bleiben versteckt und halten die Werte.
  zustand.zeitraumKalender = null;  // ein neues Formular beginnt ohne halbe Auswahl
  let stand = planung;  // zuletzt bekannte Ausnahmen (für Punkte im Kalender und die Liste der gewählten Tage)
  const kalender = monatsZeitraum(datum, datumBis, planung.heute,
    { schluessel: "ausnahme", einzeln: () => !AUSNAHME_ARTEN[art.value].zeitraum,
      markiert: (tag) => stand.ausnahmen.some((a) => ausnahmeTage(a)[0] <= tag && ausnahmeTage(a)[1] >= tag) });
  // Ausnahmen, die in den gewählten Tagen gelten (nur lesen; Löschen steht in der Liste der Seite).
  const imZeitraumTitel = el("h3", { id: "a-im-zeitraum" });
  const imZeitraumListe = el("ul", { "aria-labelledby": "a-im-zeitraum" });
  const imZeitraum = el("div", { class: "ausnahmen-im-zeitraum small", hidden: true }, imZeitraumTitel, imZeitraumListe);
  const namenStand = () => Object.fromEntries([...stand.kinder, ...stand.personen].map((x) => [x.id, x.name]));
  function imZeitraumZeigen() {
    const von = datum.value;
    const bis = AUSNAHME_ARTEN[art.value].zeitraum ? datumBis.value : datum.value;
    const gueltig = von && bis && bis >= von;
    const treffer = gueltig ? stand.ausnahmen.filter((a) => ausnahmeTage(a)[0] <= bis && ausnahmeTage(a)[1] >= von) : [];
    if (gueltig) imZeitraumTitel.textContent = `Schon eingetragen: ${zeitraumText(von, bis)}`;
    imZeitraumListe.replaceChildren(...treffer.map((a) => {
      const t = ausnahmeText(a, namenStand());
      return el("li", {}, el("span", {}, t.titel, ausnahmeZusatz(t)), t.notiz ? el("span", { class: "t-meta" }, t.notiz) : null);
    }));
    imZeitraum.hidden = !treffer.length;
    kalender.neuZeichnen?.();  // Punkte für Tage mit Ausnahme
  }
  let gepruefte = null; // Ausnahme, deren Vorschau angezeigt wird
  let geprueftStand = null; // Kennzeichen der angezeigten Folgen (Server speichert nur diese)
  let geprueftVorschau = null; // die dazu angezeigte Vorschau (für die Folge-Aktionen nach dem Speichern)
  const planungGeaendert = (ereignis) => {
    if (!form.isConnected) { document.removeEventListener("planung-geaendert", planungGeaendert); return; }
    if (ereignis?.detail?.ausnahmen) { stand = ereignis.detail; imZeitraumZeigen(); }  // auch die Anzeige nachziehen
    if (!gepruefte) return;
    ungueltig();
    meldung.textContent = "Die eingetragenen Ausnahmen haben sich geändert. Bitte die Vorschau neu anzeigen.";
  };
  document.addEventListener("planung-geaendert", planungGeaendert);
  const standNeu = (ereignis) => {
    if (!form.isConnected) { document.removeEventListener("ausnahmen-stand", standNeu); return; }
    stand = ereignis.detail; imZeitraumZeigen();
  };
  document.addEventListener("ausnahmen-stand", standNeu);
  let anfrageId = neueAnfrageId();
  let eingabeStand = 0; // jede Änderung macht laufende Vorschauen ungültig

  function anpassen() {
    const a = AUSNAHME_ARTEN[art.value];
    notizBeschriftung();
    zeilen.datum.querySelector("label").textContent = a.zeitraum ? "Von" : "Datum";
    zeilen.bis.hidden = !a.zeitraum;
    zeilen.datum.hidden = zeilen.bis.hidden = true;
    kalender.aktualisieren();
    imZeitraumZeigen();
    zeilen.uhrzeit.hidden = !["spaeter_bringen", "frueher_abholen"].includes(art.value);
    zeilen.uhrzeit.querySelector("label").textContent = art.value === "spaeter_bringen" ? "Betreuung ab" : "Abholen um";
    zeilen.person.hidden = zeilen.uhrzeit.hidden;
    zeilen.person.querySelector("label").textContent = art.value === "spaeter_bringen" ? "Wer bringt?" : "Wer holt ab?";
    zeilen.bringt.hidden = zeilen.holt.hidden = art.value !== "zustaendigkeit";
    zeilen.von.hidden = zeilen.zbis.hidden = !["nicht_verfuegbar", "laenger_arbeiten"].includes(art.value);
    zeilen.von.querySelector("p")?.remove();
    if (art.value === "nicht_verfuegbar") zeilen.von.append(el("p", { class: "small muted" }, "Ohne Uhrzeit gilt der ganze Tag."));
    // Wer die Notiz liest: Die Notiz zu „Bleibt zuhause“ (z. B. krank) bleibt bei den Eltern, alle anderen Notizen zeigt auch das Küchentablet.
    zeilen.notiz.querySelector("p").textContent = art.value === "krank"
      ? "Nur für Eltern sichtbar."
      : "Sichtbar für die Eltern und auf dem Küchentablet.";
    ungueltig();
  }

  function ungueltig() {
    eingabeStand++;
    gepruefte = null;
    speichernKnopf.disabled = true;
    vorschauBox.replaceChildren();
    meldung.textContent = "";
    schritt(false);
  }
  // Das Fenster hat zwei Schritte: die Angaben und danach die Folgen („Das ändert sich“).
  function schritt(folgen) {
    if (folgen === !folgenSchritt.hidden) return;
    form.hidden = folgen;
    folgenSchritt.hidden = !folgen;
    vorschauMeldung.textContent = "";
    fenster.setAttribute("aria-labelledby", folgen ? "ausnahme-vorschau-titel" : "ausnahme-titel");
    fenster.scrollTop = 0;
    if (fenster.open) (folgen ? folgenTitel : vorschauKnopf).focus({ preventScroll: true });
  }
  let essenGleich = null; // „Essen gleich abbestellen“ zu dieser Vorschau (abbestellVorschlag)
  let blocker = null; // Blocker im Arbeitskalender zu dieser Vorschau (arbeitsBlocker)
  const speichernBeschriften = () => { speichernKnopf.textContent = essenGleich?.gewaehlt() ? "Speichern und abbestellen" : "Speichern"; };
  function vorschauZeigen(antwort, kandidat, essen, vorherige = null) {
    geprueftStand = antwort.vorschau_stand;
    geprueftVorschau = antwort.vorschau;
    essenGleich = essen;
    blocker = arbeitsBlocker(antwort.vorschau.arbeitskalender, vorherige);
    essen?.box.addEventListener("change", speichernBeschriften);
    vorschauBox.replaceChildren(ausnahmeVorschau(antwort.vorschau, kandidat, planung, essen, blocker));
    speichernKnopf.disabled = false;
    speichernBeschriften();
    schritt(true);
  }

  function ausnahme() {
    const a = AUSNAHME_ARTEN[art.value];
    const daten = { art: art.value };
    const kinder = gewaehlteKinder();
    if (kinder.length > 1) daten.kinder = kinder;
    else daten.kind = kinder[0];
    if (a.zeitraum) Object.assign(daten, { von: datum.value, bis: datumBis.value });
    else daten.datum = datum.value;
    if (art.value === "spaeter_bringen") Object.assign(daten, { bringen: zeitWert(uhrzeit), bringt: person.value || null });
    if (art.value === "frueher_abholen") Object.assign(daten, { abholen: zeitWert(uhrzeit), holt: person.value || null });
    if (art.value === "zustaendigkeit") {
      if (bringt.value) daten.bringt = bringt.value;
      if (holt.value) daten.holt = holt.value;
    }
    if (["nicht_verfuegbar", "laenger_arbeiten"].includes(art.value) && (zeitWert(zeitVon) || zeitWert(zeitBis))) {
      Object.assign(daten, { von: zeitWert(zeitVon), bis: zeitWert(zeitBis) });
    }
    if (notiz.value.trim()) daten.notiz = notiz.value.trim();
    return daten;
  }

  function pruefen() {
    const a = AUSNAHME_ARTEN[art.value];
    if (!gewaehlteKinder().length) return "Bitte mindestens ein Kind wählen.";
    if (!datum.value || (a.zeitraum && !datumBis.value)) return "Bitte das Datum angeben.";
    if (a.zeitraum && datumBis.value < datum.value) return "Das Ende liegt vor dem Beginn.";
    if (!zeilen.uhrzeit.hidden && !zeitWert(uhrzeit)) return "Bitte die Uhrzeit angeben.";
    if (art.value === "zustaendigkeit" && !bringt.value && !holt.value) return "Bitte angeben, wer bringt oder wer abholt.";
    if (art.value === "laenger_arbeiten" && (!zeitWert(zeitVon) || !zeitWert(zeitBis))) return "Bitte Beginn und Ende der zusätzlichen Arbeitszeit angeben.";
    if (!zeilen.von.hidden && Boolean(zeitWert(zeitVon)) !== Boolean(zeitWert(zeitBis))) return "Bitte Beginn und Ende angeben oder beides leer lassen.";
    return null;
  }

  const vorlaeufigHinweis = el("p", { class: "vorlaeufig-hinweis", hidden: true },
    "Vorläufig: Der Kalender ist veraltet, der Termin kann sich geändert haben. Uhrzeit und Person bitte mit dem Termin abgleichen.");
  const kreuz = () => kreuzKnopf("Schließen", { onclick: () => dialogAbbrechen(fenster) });
  const form = el("form", { class: "einstellungen", novalidate: true, "aria-labelledby": "ausnahme-titel" },
    el("div", { class: "dialog-head" }, el("h2", { id: "ausnahme-titel" }, "Ausnahme eintragen"), kreuz()), vorlaeufigHinweis, status,
    feldZeile("Was ist los?", "a-art", art), zeilen.wer, kalender, zeilen.datum, zeilen.bis, imZeitraum, zeilen.uhrzeit, zeilen.person,
    zeilen.bringt, zeilen.holt, zeilen.von, zeilen.zbis, zeilen.notiz,
    fensterFuss(meldung, zuruecksetzen, vorschauKnopf));
  const folgenTitel = el("h2", { id: "ausnahme-vorschau-titel", tabindex: "-1" }, "Das ändert sich");
  const folgenSchritt = el("div", { class: "einstellungen", hidden: true },
    el("div", { class: "dialog-head" }, folgenTitel, kreuz()), vorschauStatus, vorschauBox,
    fensterFuss(vorschauMeldung, zurueckKnopf, speichernKnopf));
  const fenster = el("dialog", { id: "ausnahme-dialog", "aria-labelledby": "ausnahme-titel" }, form, folgenSchritt);
  dialogAussenSchliesst(fenster);
  dialogWegziehen(fenster);
  let speichert = false;
  fenster.addEventListener("cancel", (e) => { if (e.target === fenster && speichert) e.preventDefault(); });  // die Antwort gehört noch in dieses Fenster
  // Ein begonnener Entwurf bleibt beim Schließen erhalten, unveränderte Vorgaben aus einem Hinweis nicht.
  fenster.addEventListener("close", () => {
    if (!fenster.isConnected || aktuelleRoute().ansicht !== "planen") return;  // gespeichert oder andere Ansicht geöffnet
    schritt(false);
    if (location.hash.includes("?")) history.replaceState(null, "", ausnahmenBereichPfad());
    if ("entwurf" in form.dataset) return;
    form.reset();
    if (handy !== persoenlichesHandy()) zeichnePlanen();  // Breite hat sich hinter dem offenen Fenster geändert
  });
  zurueckKnopf.addEventListener("click", () => schritt(false));
  art.addEventListener("change", anpassen);
  werGruppe.addEventListener("change", notizBeschriftung);
  const entwurf = () => { form.dataset.entwurf = ""; zuruecksetzen.hidden = false; };
  form.addEventListener("input", (e) => {
    entwurf();
    if (e.target === datum || e.target === datumBis) imZeitraumZeigen();
    if (e.target !== art) ungueltig();
  });
  form.addEventListener("change", (e) => { entwurf(); if (e.target !== art) ungueltig(); });
  form.addEventListener("reset", () => {
    delete form.dataset.entwurf;
    // Vorgaben aus der Adresse sind mit dem Zurücksetzen erledigt; sonst kämen sie bei einem Layoutwechsel zurück (Finding 4).
    if (location.hash.includes("?")) history.replaceState(null, "", ausnahmenBereichPfad());
    ungueltig();
    setTimeout(() => {
      kinderBoxen.forEach((x, i) => { x.box.checked = i === 0; });
      anpassen();
      kalender.aktualisieren(true, true);
      status.textContent = "";
      vorlaeufigHinweis.hidden = true;
      if (zuruecksetzen === document.activeElement) vorschauKnopf.focus({ preventScroll: true });
      zuruecksetzen.hidden = true;
    });
  });

  form.addEventListener("submit", async (ereignis) => {
    ereignis.preventDefault();
    ungueltig();
    status.textContent = vorschauStatus.textContent = "";
    const fehler = pruefen();
    if (fehler) { meldung.textContent = fehler; return; }
    const kandidat = ausnahme();
    const stand = eingabeStand;
    vorschauKnopf.disabled = true;
    try {
      const antwort = await api("/api/ausnahmen/vorschau", { method: "POST", body: JSON.stringify({ ausnahme: kandidat }) });
      const essen = await abbestellVorschlag(antwort.essen);
      if (!form.isConnected || stand !== eingabeStand) return;  // Eingabe inzwischen geändert
      gepruefte = kandidat;
      anfrageId = neueAnfrageId();
      vorschauZeigen(antwort, kandidat, essen);
    } catch (e) {
      if (e instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
      if (stand === eingabeStand) meldung.textContent = e.message;
    } finally {
      vorschauKnopf.disabled = false;
    }
  });

  speichernKnopf.addEventListener("click", async () => {
    if (!gepruefte) return;
    const gesendet = gepruefte;
    const gesendetStand = eingabeStand;
    const essen = essenGleich;
    const abbestellen = Boolean(essen?.gewaehlt());
    const geblockt = blocker, arbeitskalender = blocker?.wahl();
    geblockt?.sperren(true);
    essen?.sperren(true);  // was bestätigt ist, ändert sich während des Speicherns nicht mehr
    speichernKnopf.disabled = true;
    speichernKnopf.textContent = "Wird gespeichert …";
    speichert = true;
    meldung.textContent = vorschauMeldung.textContent = "";
    try {
      const antwort = await api("/api/ausnahmen", { method: "POST",
        body: JSON.stringify({ ausnahme: gepruefte, anfrage_id: anfrageId, vorschau_stand: geprueftStand, arbeitskalender }) });
      // Erst die Ausnahme, dann das Essen: Auch eine wiederholte Anfrage („war bereits gespeichert“) hat noch nichts abbestellt.
      if (!form.isConnected) { if (abbestellen) essenNachAusnahme(essen, gesendet); return; }
      // Die Adresse verliert die Vorgaben, damit ein Neuladen nichts erneut vorausfüllt.
      if (location.hash.includes("?")) history.replaceState(null, "", ausnahmenBereichPfad());
      const folgen = antwort.angelegt ? ausnahmeFolgen(gesendet, planung, geprueftVorschau, Boolean(essen?.nichts || (abbestellen && essen.vollstaendig))) : null;
      // Vor jedem Neuladen der Anzeige: Hängt es oder geht die Seite zu, ist die bestätigte Abbestellung trotzdem unterwegs.
      if (abbestellen) essenNachAusnahme(essen, gesendet);
      if (gesendet !== gepruefte || gesendetStand !== eingabeStand) {
        // Entwurf inzwischen weiterbearbeitet: nur Liste und Rückmeldung aktualisieren, den Entwurf behalten.
        (form.hidden ? vorschauStatus : status).textContent = antwort.angelegt ? "✓ Die vorherige Ausnahme ist gespeichert. Dein neuer Entwurf bleibt erhalten." : "";
        try {
          const planung = await api("/api/planung");
          if (!form.isConnected) return;
          const namen = Object.fromEntries([...planung.kinder, ...planung.personen].map((x) => [x.id, x.name]));
          document.querySelector("section[aria-labelledby='ausnahmen-titel']")?.replaceWith(ausnahmenListe(planung, namen));
          ausnahmenFilterKnopfZeigen(planung);
          document.dispatchEvent(new CustomEvent("ausnahmen-stand", { detail: planung }));  // nur die Anzeige, der Entwurf bleibt
        } catch { /* Liste wird beim nächsten Laden aktualisiert. */ }
        return;
      }
      await zeichnePlanen();
      ausnahmenRueckmeldung(antwort.angelegt ? "✓ Gespeichert. Heute, Woche und Essen zeigen die Ausnahme jetzt." : "War bereits gespeichert.", folgen);
    } catch (e) {
      if (e instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
      if (!form.isConnected) return;
      const text = e instanceof Verbindungsfehler
        ? "Keine Verbindung. Ob gespeichert wurde, ist unklar. Bitte erneut auf Speichern tippen; es entsteht keine zweite Ausnahme."
        : e.message;
      if (gesendet !== gepruefte || gesendetStand !== eingabeStand) { meldung.textContent = text; return; }  // Entwurf inzwischen geändert
      if (e.status === 409 && e.daten?.vorschau) {
        // Folgen haben sich geändert: neue Vorschau zeigen, Speichern bestätigt dann genau diese.
        let neu;
        try {
          neu = await abbestellVorschlag(e.daten.essen, !essen?.waehlbar || abbestellen);
        } catch (fehler) {
          if (fehler instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
          throw fehler;
        }
        if (!form.isConnected || gesendet !== gepruefte || gesendetStand !== eingabeStand) return;
        vorschauZeigen(e.daten, gesendet, neu, geblockt);
      }
      schritt(true);  // auch nach „Zurück“ während des Speicherns: Meldung und „Speichern“ gehören zu dieser Vorschau
      vorschauMeldung.textContent = text;
      speichernKnopf.disabled = false;
    } finally {
      speichert = false;
      essen?.sperren(false);
      geblockt?.sperren(false);
      speichernBeschriften();
    }
  });
  anpassen();
  // Vorausgefüllt aus einem Hinweis ("Termin während der Betreuungszeit"); alles bleibt änderbar.
  if (vorgabe && AUSNAHME_ARTEN[vorgabe.art] && !AUSNAHME_ARTEN[vorgabe.art].alt) {
    art.value = vorgabe.art;
    anpassen();
    if (planung.kinder.some((k) => k.id === vorgabe.kind)) {
      kinderBoxen.forEach((x) => { x.box.checked = x.id === vorgabe.kind; });
      notizBeschriftung();
    }
    if (/^\d{4}-\d{2}-\d{2}$/.test(vorgabe.datum || "") && erlaubtesDatum(vorgabe.datum)) {
      datum.value = datumBis.value = vorgabe.datum;
      kalender.aktualisieren(true);  // Auswahl und Monat folgen der Vorgabe
    }
    if (/^\d{4}-\d{2}-\d{2}$/.test(vorgabe.bis || "") && AUSNAHME_ARTEN[art.value].zeitraum && vorgabe.bis >= datum.value && erlaubtesDatum(vorgabe.bis)) {
      datumBis.value = vorgabe.bis;
      kalender.aktualisieren(true);
    }
    imZeitraumZeigen();  // die Ausnahmen der übernommenen Tage (auch des letzten Tages) stehen unter dem Kalender
    if (/^\d{2}:\d{2}$/.test(vorgabe.uhrzeit || "")) uhrzeit.value = vorgabe.uhrzeit;
    // Dieselbe Ausnahme für ein anderes Kind (Folge-Aktion): Personen übernehmen, soweit sie zur Auswahl stehen.
    for (const [feldName, auswahlFeld] of [["person", person], ["bringt", bringt], ["holt", holt]]) {
      if (vorgabe.folge === "1" && vorgabe[feldName] && [...auswahlFeld.options].some((o) => o.value === vorgabe[feldName])) auswahlFeld.value = vorgabe[feldName];
    }
    // „Wer übernimmt?“: Wer geklickt hat, ist schon eingetragen und kann es ändern.
    const zustaendig = vorgabe.feld === "bringt" ? bringt : holt;
    const eigene = vorgabe.art === "zustaendigkeit" && [...zustaendig.options].some((o) => o.value && o.value === vorgabe.person);
    if (eigene) zustaendig.value = vorgabe.person;
    status.textContent = vorgabe.folge === "1" ? "Wie die eben gespeicherte Ausnahme vorausgefüllt. Bitte prüfen und die Vorschau ansehen."
      : vorgabe.art === "zustaendigkeit"
        ? (eigene ? "Du bist eingetragen. Bitte die Vorschau ansehen." : `Bitte wählen, wer ${vorgabe.feld === "bringt" ? "bringt" : "abholt"}, und die Vorschau ansehen.`)
        : "Aus dem Hinweis vorausgefüllt. Bitte prüfen und die Vorschau ansehen.";
    // Hinweis aus veraltetem Kalender: die vorausgefüllten Werte können überholt sein.
    vorlaeufigHinweis.hidden = vorgabe.vorlaeufig !== "1";
    if (vorgabe.art === "zustaendigkeit") setTimeout(() => (vorgabe.feld === "bringt" ? bringt : holt).focus());
  }
  return fenster;
}

function vorschauAnzeige(vorschau) {
  const termin = vorschau.termin ? el("p", { class: "termin-verschiebung" }, el("strong", {}, `Termin „${vorschau.termin.titel}“: `),
    vorschau.termin.bisher === vorschau.termin.neu ? `bleibt ${vorschau.termin.neu}` : `${vorschau.termin.bisher} → ${vorschau.termin.neu}`) : null;
  if (!vorschau.anzahl) {
    return el("div", {}, ...[termin, el("p", { class: "muted" }, vorschau.termin
      ? "Auf Betreuung, Abholung und Essen wirkt sich das nicht aus." : "Vorschau: Am Plan ändert sich nichts.")].filter(Boolean));
  }
  return el("div", {}, ...[termin,
    el("h3", { class: "abschnitt" }, "Vorschau – das ändert sich"),
    el("ul", { class: "vorschau-liste" }, vorschau.tage.map((t) => el("li", {},
      el("strong", {}, t.titel),
      el("ul", {}, t.aenderungen.map((z) => el("li", { class: z.startsWith("Neu zu klären") ? "neu-offen" : null }, z)))))),
    el("p", { class: "small muted" }, "Gespeichert wird erst mit „Speichern“. homebase bucht, bestellt oder versendet dabei nichts.")].filter(Boolean));
}

// „Wer übernimmt?“ (Entscheidung des Nutzers vom 26.12.2026): ein kleines Fenster in der Übersicht statt des Sprungs zu „Ausnahmen“. Gespeichert wird
// dieselbe Ausnahme wie dort („Wer bringt oder holt, ändert sich“), mit derselben Vorschau, für alle Kinder des Hinweises.
let werNummer = 0;  // Antworten einer früheren Öffnung zählen nicht mehr
async function werUebernimmt(tag, gruppe, { feld, person: eigene }) {
  const dialog = dialogHolen("wer-dialog");
  const nr = ++werNummer, sitzung = zustand.sitzung;
  const aktuell = () => nr === werNummer && sitzung === zustand.sitzung && dialog.open;
  const kinder = gruppe.map((h) => tag.kinder.find((k) => k.id === h.kind)).filter(Boolean);
  const namen = namenListe(kinder.map((k) => k.name));
  const frage = feld === "bringt" ? `Wer bringt ${namen}?` : `Wer holt ${namen} ab?`;
  const zeit = (feld === "bringt" ? kinder[0]?.bringen : kinder[0]?.abholen)?.zeit;
  const kopf = (text) => el("div", { class: "dialog-head" }, el("h2", { id: "wer-dialog-titel", tabindex: "-1" }, text), kreuzKnopf("Schließen", { onclick: () => dialogAbbrechen(dialog) }));
  const worum = [el("p", { class: "muted" }, `${tag.datum === heuteIso() ? "Heute, " : ""}${tagText(tag.datum)}${zeit ? ` · ${zeit}` : ""}`), el("p", { class: "wer-grund" }, gruppe[0].detail)];
  const zeigen = (...teile) => { dialog.replaceChildren(...teile.filter(Boolean)); dialog.scrollTop = 0; };
  const fehlerText = (fehler, unklar) => (fehler instanceof Verbindungsfehler ? unklar : fehler.message);
  let speichert = false;
  dialog.oncancel = (e) => { if (e.target === dialog && speichert) e.preventDefault(); };  // die Antwort gehört noch in dieses Fenster
  dialog.onclose = () => { if (nr === werNummer) werNummer++; };

  async function laden() {
    zeigen(kopf(frage), ...worum, el("p", { class: "muted", role: "status" }, "Lädt …"));
    if (!dialog.open) dialog.showModal();
    let planung;
    try {
      planung = await api("/api/planung");
    } catch (fehler) {
      if (!aktuell()) return;
      if (fehler instanceof NichtAngemeldet) { zeigeAnmeldung("Bitte erneut anmelden."); return; }
      zeigen(kopf(frage), ...worum, el("p", { class: "form-meldung", role: "alert" }, fehlerText(fehler, "Keine Verbindung. Eintragen ist gerade nicht möglich.")),
        fensterFuss(el("button", { type: "button", class: "primary", onclick: laden }, "Erneut versuchen")));
      return;
    }
    if (!aktuell()) return;
    if (!planung.aenderbar) { zeigen(kopf(frage), ...worum, el("p", {}, "Planen ist noch nicht eingerichtet.")); return; }
    formular(planung);
  }

  function formular(planung) {
    const meldung = el("p", { class: "form-meldung", role: "alert" });
    const auswahlFeld = el("fieldset", { class: "chips" }, el("legend", { class: "visually-hidden" }, frage), planung.personen.map((p) =>
      el("label", { class: "chip" }, el("input", { type: "radio", name: "wer-person", value: p.id, checked: p.id === eigene }), p.name)));
    const notiz = el("input", { type: "text", maxlength: 200, autocomplete: "off" });
    const weiter = el("button", { type: "submit", class: "primary" }, "Weiter zur Vorschau");
    const form = el("form", { class: "einstellungen", novalidate: true }, kopf(frage), ...worum, el("div", { class: "bestellung" }, auswahlFeld),
      feldZeile("Notiz (freiwillig)", "wer-notiz", notiz, "Sichtbar für die Eltern und auf dem Küchentablet."),
      fensterFuss(meldung, weiter));
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const person = form.querySelector("[name='wer-person']:checked")?.value;
      if (!person) { meldung.textContent = "Bitte eine Person wählen."; return; }
      const ausnahme = { art: "zustaendigkeit", ...(kinder.length > 1 ? { kinder: kinder.map((k) => k.id) } : { kind: kinder[0].id }), datum: tag.datum, [feld]: person,
        ...(notiz.value.trim() ? { notiz: notiz.value.trim() } : {}) };
      meldung.textContent = "";
      weiter.disabled = true;
      try {
        const antwort = await api("/api/ausnahmen/vorschau", { method: "POST", body: JSON.stringify({ ausnahme }) });
        if (aktuell()) folgen(planung, form, weiter, ausnahme, antwort, neueAnfrageId());
      } catch (fehler) {
        if (!aktuell()) return;
        if (fehler instanceof NichtAngemeldet) { zeigeAnmeldung("Bitte erneut anmelden."); return; }
        meldung.textContent = fehlerText(fehler, "Keine Verbindung. Es wurde nichts gespeichert.");
      } finally {
        weiter.disabled = false;
      }
    });
    zeigen(form);
    (form.querySelector("[name='wer-person']:checked") || form.querySelector("[name='wer-person']"))?.focus({ preventScroll: true });
  }

  function folgen(planung, form, weiter, ausnahme, antwort, anfrageId, hinweis = "", vorherige = null) {
    const blocker = arbeitsBlocker(antwort.vorschau.arbeitskalender, vorherige);
    const meldung = el("p", { class: "form-meldung", role: "alert" }, hinweis);
    const zurueck = el("button", { type: "button", class: "ghost", onclick: () => { zeigen(form); weiter.focus({ preventScroll: true }); } }, "Zurück");
    const speichern = el("button", { type: "button", class: "primary" }, "Speichern");
    speichern.addEventListener("click", async () => {
      speichert = speichern.disabled = zurueck.disabled = true;
      speichern.textContent = "Wird gespeichert …";
      meldung.textContent = "";
      const arbeitskalender = blocker?.wahl();
      blocker?.sperren(true);
      try {
        await api("/api/ausnahmen", { method: "POST", body: JSON.stringify({ ausnahme, anfrage_id: anfrageId, vorschau_stand: antwort.vorschau_stand, arbeitskalender }) });
        if (sitzung !== zustand.sitzung) return;
        speichert = false;
        if (aktuell()) dialog.close();
        if (DATENANSICHTEN.has(aktuelleRoute().ansicht)) route({ hintergrund: true });  // zeigt den neuen Plan, auch in „Tag bearbeiten“
      } catch (fehler) {
        speichert = false;
        if (!aktuell()) return;
        if (fehler instanceof NichtAngemeldet) { zeigeAnmeldung("Bitte erneut anmelden."); return; }
        // Folgen haben sich geändert: neue Vorschau zeigen; „Speichern“ bestätigt dann genau diese.
        if (fehler.status === 409 && fehler.daten?.vorschau) { folgen(planung, form, weiter, ausnahme, fehler.daten, anfrageId, fehler.message, blocker); return; }
        meldung.textContent = fehlerText(fehler, "Keine Verbindung. Ob gespeichert wurde, ist unklar. Bitte erneut auf Speichern tippen; es entsteht keine zweite Ausnahme.");
        speichern.disabled = zurueck.disabled = false;
        blocker?.sperren(false);
        speichern.textContent = "Speichern";
      }
    });
    zeigen(kopf("Das ändert sich"), ausnahmeVorschau(antwort.vorschau, ausnahme, planung, null, blocker), fensterFuss(meldung, zurueck, speichern));
    dialog.querySelector("#wer-dialog-titel").focus({ preventScroll: true });
  }
  await laden();
}

// Blocker im Arbeitskalender in der Vorschau einer Ausnahme: Haken und anpassbare Zeit je Vorschlag, dazu was homebase absagt. wahl() liefert die
// angehakten Blocker zum Speichern (undefined: nichts vorgeschlagen). alt: frühere Vorschau derselben Ausnahme. Haken und von Hand geänderte Zeiten bleiben,
// unveränderte Zeiten folgen dem neuen Vorschlag.
function arbeitsBlocker(arbeit, alt = null) {
  if (!arbeit) return null;
  const schluessel = (v) => `${v.person} ${v.datum} ${v.richtung}`;
  const mehrereTage = new Set(arbeit.vorschlaege.map((v) => v.datum)).size > 1;
  const zeilen = arbeit.vorschlaege.map((v, i) => {
    const wo = `Arbeitskalender von ${v.name}${mehrereTage ? ` am ${tagText(v.datum)}` : ""}`;
    if (arbeit.hindernis) return { v, teil: el("div", {}, el("p", {}, el("strong", {}, `${wo}: ${v.von}–${v.bis}`)),
      el("p", { class: "small problem" }, `homebase kann gerade nicht einladen, bitte selbst eintragen. ${arbeit.hindernis}`)) };
    const frueher = alt?.stand(schluessel(v));
    const haken = el("input", { type: "checkbox", id: `blocker-${i}`, checked: frueher ? frueher.an : true });
    const von = zeitEingabe({ wert: frueher?.von || v.von, id: `blocker-${i}-von`, required: true });
    const bis = zeitEingabe({ wert: frueher?.bis || v.bis, id: `blocker-${i}-bis`, required: true });
    const zeiten = el("div", { class: "blocker-zeiten" }, el("div", {}, el("label", { for: von.id }, "Von"), von), el("div", {}, el("label", { for: bis.id }, "Bis"), bis));
    const folgen = () => { zeiten.hidden = !haken.checked; };
    haken.addEventListener("change", folgen);
    folgen();
    const info = infoKnopf("Die Arbeitsadresse bekommt eine Einladung „Privat – nicht verfügbar“ ohne Kind und Grund. Ändert sich die Ausnahme, verschiebt homebase den Blocker oder sagt ihn ab.");
    return { v, haken, von, bis, teil: el("div", { role: "group", "aria-label": wo },
      el("div", { class: "titel-zeile" }, el("p", { class: "haken" }, haken, el("label", { for: haken.id }, `${wo} blocken`)), info.knopf), info.absatz,
      frueher && frueher.vorschlag !== `${v.von}–${v.bis}` ? el("p", { class: "small" }, `Neuer Vorschlag: ${v.von}–${v.bis} statt ${frueher.vorschlag}.${
        frueher.von || frueher.bis ? " Deine geänderte Zeit ist noch eingetragen." : ""}`) : null,
      v.bisher ? el("p", { class: "small muted" }, `Bisher geblockt: ${v.bisher}. Ohne Haken sagt homebase den Blocker ab.`) : null, zeiten) };
  });
  const offen = zeilen.filter((z) => z.haken);
  return {
    box: el("div", { class: "essen-gleich blocker" }, zeilen.map((z) => z.teil), arbeit.absagen.map((a) => el("p", { class: "small" }, a.text))),
    stand: (s) => { const z = offen.find((x) => schluessel(x.v) === s); return z ? { an: z.haken.checked, vorschlag: `${z.v.von}–${z.v.bis}`,
      ...Object.fromEntries(["von", "bis"].map((f) => [f, zeitWert(z[f]) === z.v[f] ? null : zeitWert(z[f])])) } : null; },
    wahl: () => (offen.length ? offen.filter((z) => z.haken.checked).map((z) => ({ person: z.v.person, datum: z.v.datum, richtung: z.v.richtung, von: zeitWert(z.von), bis: zeitWert(z.bis) })) : undefined),
    sperren: (zu) => offen.forEach((z) => [z.haken, z.von, z.bis].forEach((f) => { f.disabled = zu; })),
  };
}

// Folgen einer Ausnahme nach Tagen, je Kind mit seinem Zeichen.
function ausnahmeVorschau(vorschau, a, planung, essen = null, blocker = null) {
  const namen = Object.fromEntries([...planung.kinder, ...planung.personen].map((p) => [p.id, p.name]));
  const kinder = a.kinder || [a.kind];
  const t = ausnahmeText({ ...a, kind: kinder[0] }, namen);
  const zeile = (text) => {
    const kind = planung.kinder.find((k) => text.startsWith(`${k.name}: `));
    return el("li", { class: text.startsWith("Neu zu klären") ? "neu-offen" : null }, kind ? personZeichen(planung, kind.id, true) : null,
      el("span", {}, kind ? el("span", { class: "visually-hidden" }, `${kind.name}: `) : null, kind ? text.slice(kind.name.length + 2) : text));
  };
  const liste = vorschau.anzahl ? el("ul", { class: "vorschau-tage" }, vorschau.tage.map((tag) => el("li", {},
    el("strong", {}, tag.titel), el("ul", {}, tag.aenderungen.map((text) => {
      const li = zeile(text);
      if (essen?.nennt(tag.datum, text)) li.dataset.essenFolge = "";
      return li;
    }))))) : el("p", {}, "Am Plan ändert sich nichts.");
  // Was der Haken miterledigt, steht schon im Kasten; ohne Haken bleibt es hier als offener Punkt sichtbar.
  const folgenZeigen = () => {
    const weg = Boolean(essen?.gewaehlt());
    for (const li of liste.querySelectorAll("[data-essen-folge]")) li.hidden = weg;
    for (const tag of liste.querySelectorAll(":scope > li")) tag.hidden = !tag.querySelector("ul > li:not([hidden])");
    liste.hidden = Boolean(liste.children.length) && ![...liste.children].some((tag) => !tag.hidden);
  };
  if (essen) { folgenZeigen(); essen.box.addEventListener("change", folgenZeigen); }
  return el("div", {},
    el("div", { class: "ausnahme-worum" }, kinder.map((id) => personZeichen(planung, id)),
      el("div", { class: "t-text" }, el("strong", {}, `${namenListe(kinder.map((id) => namen[id]))} · ${t.art}`), el("span", { class: "t-meta" }, t.wann))),
    ...(blocker ? [blocker.box] : []), ...(essen ? [essen.box] : []),  // vor den Tagen: am Handy ohne Scrollen zu sehen
    liste);
}

// Welche Essen nach dem Eintragen oder Löschen einer Ausnahme zu ändern sind (Auftrag des Nutzers vom 28.12.2026). essen: Vorschlag des Servers. Bekannte
// Tage bekommen Preis und Einzelheiten aus der Vorschau, unbekannte (lesen) stehen gleichberechtigt daneben und werden erst beim Senden gelesen.
async function essenStandLaden(essen, aktion) {
  const ab = aktion === "abbestellen";
  const v = essen.paare.length ? await api("/api/essen/vorschau", { method: "POST", body: JSON.stringify({ aktion, tage: essen.paare }) })
    : { aktion, kinder: [], anzahl: 0, summe_cent: 0, ohne_preis: 0, frist_bekannt: essen.frist_bekannt, echt_buchen: true };
  v.konto_kinder = v.kinder.map((k) => k.kind);  // für sie gilt v.konto_stand; unbekannte Tage kommen gleich dazu
  const offen = [];  // was homebase nicht erledigen kann, mit Grund
  for (const k of v.kinder) for (const t of k.tage) if (t.art === "pruefen") offen.push({ datum: t.datum, text: `${t.titel} · ${k.name}: ${t.text}` });
  for (const { kind, name, ...t } of essen.lesen) {
    if (t.grund) { offen.push({ datum: t.datum, text: `${t.titel} · ${name}: ${t.grund}` }); continue; }
    let k = v.kinder.find((x) => x.kind === kind);
    if (!k) v.kinder.push(k = { kind, name, tage: [] });
    k.tage.push({ ...t, art: aktion, preis_cent: null, lesen: true });
  }
  const zeilen = new Map();  // je Tag eine Zeile mit den Kindern
  for (const k of v.kinder) for (const t of k.tage) {
    if (t.art !== aktion) continue;
    if (!zeilen.has(t.datum)) zeilen.set(t.datum, { ...t, kinder: [] });
    zeilen.get(t.datum).kinder.push({ name: k.name, lesen: Boolean(t.lesen) });
  }
  offen.sort((x, y) => x.datum.localeCompare(y.datum));
  const tage = [...zeilen.values()].sort((x, y) => x.datum.localeCompare(y.datum));
  const ungelesen = tage.some((t) => t.kinder.some((k) => k.lesen));
  const gemischt = ungelesen && v.anzahl > 0;
  const frist = (t) => t.frist.replace(/^(Abbestellen|Bestellen) möglich /, "").replace(/\.$/, "");
  const liste = el("ul", { class: "small" }, tage.map((t) =>
    el("li", {}, `${t.titel} · ${namenListe(t.kinder.map((k) => (gemischt && k.lesen ? `${k.name} (Stand unbekannt)` : k.name)))}`,
      v.frist_bekannt ? el("span", { class: "muted" }, ` · ${frist(t)}`) : null)));
  const preis = v.ohne_preis ? (v.summe_cent ? `${euro(v.summe_cent)} + ${v.ohne_preis} Preis unbekannt` : "Preis unbekannt") : euro(v.summe_cent);
  const geld = [
    v.anzahl ? `${ab ? "Erstattung " : ""}${preis}` : null,
    !ungelesen ? null : !ab ? `${gemischt ? "Unbekannte Tage" : "Stand unbekannt"}: Preis laut MensaMax.`
      : `${gemischt ? "Unbekannte Tage liest homebase" : "Stand unbekannt: homebase liest"} zuerst und bestellt nur ab, was bestellt ist.`];
  return { v, offen, tage, zeilen, liste, geld: geld.filter(Boolean).map((text) => el("p", { class: "small muted" }, text)),
    nichtDabei: (kopf) => (offen.length ? el("div", { class: "small" }, el("p", {}, kopf), el("ul", {}, offen.map((o) => el("li", {}, o.text)))) : null) };
}

// „Essen gleich abbestellen“ in der Vorschau von „Bleibt zuhause“ und „Isst nicht mit“ (Aufträge des Nutzers vom 27. und 28.12.2026): Eine Bestätigung
// speichert die Ausnahme und bestellt danach die gezeigten Tage ab. Liefert null, wenn dazu nichts zu sagen ist.
async function abbestellVorschlag(essen, vorgewaehlt = true) {
  if (!essen || !essenZeitraumMoeglich()) return null;
  const nurKasten = (...teile) => ({ box: el("div", { class: "essen-gleich" }, teile), gewaehlt: () => false, sperren() {}, nennt: () => false, vollstaendig: false });
  const problem = (text) => nurKasten(el("p", { class: "small problem" }, text));
  if (essen.nichts_zu_tun) return { ...nurKasten(el("p", { class: "small" }, "Kein Essen bestellt, nichts abzubestellen.")), nichts: true };
  if (!essen.paare.length && !essen.lesen.length) return null;
  let stand;
  try {
    stand = await essenStandLaden(essen, "abbestellen");
  } catch (fehler) {
    if (fehler instanceof NichtAngemeldet) throw fehler;
    return problem("Bestelltes Essen nicht geprüft. Bitte nach dem Speichern unter „Essen“ abbestellen.");
  }
  const { v, tage, zeilen, offen } = stand;
  if (!tage.length) return offen.length ? nurKasten(stand.nichtDabei("Mittagessen bitte unter „Essen“ prüfen:")) : null;
  if (zustand.standUngeprueft) return problem("Stand unbekannt. Bitte nach dem Speichern unter „Essen“ abbestellen.");
  // Nach der Bestellfrist ist das Abbestellen endgültig: Dann setzt der Nutzer den Haken selbst.
  const trotz = fristTrotz(v);
  const haken = el("input", { type: "checkbox", id: "a-essen-gleich", checked: vorgewaehlt && !trotz.length });
  const info = infoKnopf(`Speichert zuerst die Ausnahme und bestellt danach diese Tage in MensaMax ab. Ohne Haken bleibt das Essen bestellt.${
    v.frist_bekannt ? "" : ` ${tage[0].frist}`}`);
  const box = el("div", { class: "essen-gleich" },
    el("div", { class: "titel-zeile" }, el("p", { class: "haken" }, haken,
      el("label", { for: "a-essen-gleich" }, trotz.length ? "Essen trotzdem gleich abbestellen" : "Essen gleich abbestellen")), info.knopf),
    info.absatz, stand.liste, ...stand.geld,
    ...[trotz.length ? el("p", { class: "small" }, fristWarnung(v, trotz)) : null, stand.nichtDabei("Nicht dabei:")].filter(Boolean));
  // Zeilen der Tagesliste, die nur dasselbe Essen noch einmal nennen
  const nennt = (datum, text) => (zeilen.get(datum)?.kinder ?? []).some(({ name, lesen }) =>
    (lesen && (text.startsWith(`${name}: Mittagessen – `) || text.startsWith(`Neu zu klären: ${name} · Mittagessen prüfen`)))
    || text.startsWith(`${name}: Mittagessen ist bestellt`) || text === `Neu zu klären: ${name} · Essen noch bestellt`
    || (text.startsWith(`${name}: Mittagessen – `) && text.endsWith("Essen noch bestellt")));
  return { box, v, trotz, nennt, waehlbar: true, vollstaendig: !offen.length, gewaehlt: () => haken.checked, sperren: (zu) => { haken.disabled = zu; } };
}

// Fenster für das Essen zu einer eben gespeicherten oder gelöschten Ausnahme: Text, „Schließen“ und die Aktion. „pruefen“ öffnet „Essen“ mit denselben Tagen.
function essenFensterOeffnen({ v, a, aktion, titel, text, knopf }) {
  const dialog = document.getElementById("essen-dialog");
  const nr = ++essenSchnellNr, sitzung = zustand.sitzung;
  essenSchnellErgebnis = null;
  if (dialog.open) dialog.close();
  const tage = v.kinder.flatMap((k) => k.tage.filter((t) => t.art === aktion).map((t) => ({ kind: k.kind, datum: t.datum })));
  essenDetailsAnsicht = { kind: null, datum: tage[0].datum, schnell: true };
  document.getElementById("essen-titel").textContent = titel;
  const status = el("div", { role: "status", tabindex: "-1" }, text);
  const ja = el("button", { type: "button", class: "primary" }, knopf);
  const schliessen = el("button", { type: "button", class: "ghost", "data-fokus": "schnell-abbrechen", "data-schliesst": "", onclick: () => dialog.close() }, "Schließen");
  const bereich = el("div", { class: "essen-schnell" }, status, fensterFuss(schliessen, ja));
  document.getElementById("essen-inhalt").replaceChildren(bereich);
  dialog.addEventListener("close", () => { essenDetailsAnsicht = null; }, { once: true });
  dialog.showModal();
  status.focus({ preventScroll: true });
  return { dialog, status, ja, schliessen, bereich, tage, aktuell: () => nr === essenSchnellNr && sitzung === zustand.sitzung && dialog.open && bereich.isConnected,
    // Was offen bleibt, lässt sich in „Essen“ mit denselben Tagen erneut prüfen. Klärt sich der Ausgang später, verschwindet der Knopf wieder.
    pruefen: (offen = true) => {
      const alt = bereich.querySelector("[data-fokus='schnell-pruefen']");
      if (Boolean(alt) === offen) return;
      if (alt) {
        if (alt === document.activeElement) schliessen.focus({ preventScroll: true });
        alt.remove();
        return;
      }
      schliessen.after(el("button", { type: "button", class: "primary", "data-fokus": "schnell-pruefen", onclick: () => {
        dialog.close();
        essenZeitraumOeffnen(aktion, [...new Set(tage.map((t) => t.kind))], ...ausnahmeTage(a));
      } }, aktion === "abbestellen" ? "Abbestellung prüfen" : "Bestellung prüfen"));
    } };
}
const ausgangOffen = (e) => Boolean(e.nicht_gebucht.length || e.unklar.length || e.stand_unbekannt?.length);

// Nach dem Speichern der Ausnahme: sendet die mitbestätigte Abbestellung und zeigt den Ausgang je Kind und Tag. Die Ausnahme bleibt in jedem Fall.
function essenNachAusnahme({ v, trotz }, a) {
  const ungelesen = v.kinder.some((k) => k.tage.some((t) => t.lesen));
  const { dialog, status, ja, schliessen, tage, aktuell, pruefen } = essenFensterOeffnen({ v, a, aktion: "abbestellen", titel: "Essen abbestellen",
    text: `Ausnahme gespeichert. ${ungelesen ? "MensaMax wird gelesen, bestelltes Essen danach abbestellt …" : "Essen wird abbestellt …"}`, knopf: "Wird gesendet …" });
  if (zustand.standUngeprueft || zustand.essenAuftragLaeuft) {
    status.textContent = `Ausnahme gespeichert. Essen noch nicht abbestellt: ${zustand.standUngeprueft ? "Die Verbindung war gestört."
      : "Es wird gerade ein anderer Essensauftrag gesendet."}`;
    ja.remove();
    pruefen();
    return Promise.resolve();
  }
  return essenSchnellSenden({ anfrage: { aktion: "abbestellen", tage }, v, ja, abbrechen: schliessen, status, aktuell, ab: true, dialog, trotz, mehrereTage: true, schliessbar: true,
    danach: (e) => {
      status.prepend(el("span", {}, "Ausnahme gespeichert."));
      pruefen(ausgangOffen(e));
    } });
}

// Nach dem Löschen von „Bleibt zuhause“ oder „Isst nicht mit“: bietet an, das Essen der wieder geplanten Tage gleich zu bestellen. Ohne Tage bleibt es still.
async function essenNachLoeschen(essen, a) {
  if (!essen || !essenZeitraumMoeglich() || !(essen.paare.length || essen.lesen.some((t) => !t.grund))) return;
  const sitzung = zustand.sitzung, nr = essenSchnellNr;
  let stand;
  try {
    stand = await essenStandLaden(essen, "bestellen");
  } catch (fehler) {
    if (fehler instanceof NichtAngemeldet) zeigeAnmeldung("Bitte erneut anmelden.");
    return;  // der Folgeknopf in der Liste führt weiter zu „Essen“
  }
  const { v } = stand;
  // Inzwischen anderswo: kein Fenster über einer anderen Ansicht oder einem anderen Fenster
  if (!stand.tage.length || zustand.standUngeprueft || zustand.essenAuftragLaeuft || sitzung !== zustand.sitzung || nr !== essenSchnellNr
    || aktuelleRoute().ansicht !== "planen" || document.querySelector("dialog[open]")) return;
  const f = essenFensterOeffnen({ v, a, aktion: "bestellen", titel: "Essen wieder bestellen?", knopf: "Bestellen",
    text: [el("p", {}, "Ausnahme gelöscht."), stand.liste, ...stand.geld, stand.nichtDabei("Nicht dabei:")].filter(Boolean) });
  f.schliessen.textContent = "Nicht jetzt";
  f.bereich.dataset.bestaetigung = "";  // Schutz bei Verbindungsstörung, bis gesendet wird
  bestaetigungenSperren();
  f.ja.addEventListener("click", () => {
    f.schliessen.textContent = "Schließen";
    document.getElementById("essen-titel").textContent = "Essen bestellen";
    essenSchnellSenden({ anfrage: { aktion: "bestellen", tage: f.tage }, v, ja: f.ja, abbrechen: f.schliessen, status: f.status, aktuell: f.aktuell, ab: false,
      dialog: f.dialog, mehrereTage: true, schliessbar: true, danach: (e) => f.pruefen(ausgangOffen(e)) });
  });
}

function ausnahmeText(a, namen) {
  const art = a.art === "zustaendigkeit" ? `Andere Person ${["bringt" in a ? "bringt" : null, "holt" in a ? "holt ab" : null].filter(Boolean).join(" und ")}`
    : AUSNAHME_ARTEN[a.art]?.kurz || AUSNAHME_ARTEN[a.art]?.text || a.art;
  const wer = namen[a.kind || a.person] || "";
  const wann = zeitraumText(...ausnahmeTage(a));
  const details = [
    a.bringen ? `ab ${a.bringen}` : null, a.abholen ? `um ${a.abholen}` : null,
    a.bringt ? `${namen[a.bringt] || "?"} bringt` : null, a.holt ? `${namen[a.holt] || "?"} holt ab` : null,
    a.datum && a.von ? `${a.von} bis ${a.bis}` : null,
  ].filter(Boolean);
  const offen = ["bringt" in a && !a.bringt ? "Bringen offen" : null, "holt" in a && !a.holt ? "Abholung offen" : null].filter(Boolean);
  return { titel: `${wer} · ${art} · ${wann}`, wer, art, wann, details, offen, notiz: a.notiz };
}
// Einzelheiten hinter dem Datum; was noch zu klären ist, fällt auf.
const ausnahmeZusatz = (t) => [...t.details.map((d) => ` · ${d}`), ...t.offen.map((o) => [" · ", el("strong", { class: "neu-offen" }, o)])].flat();

// Nur die Liste der Ausnahmen neu laden (ein Entwurf im Formular bleibt erhalten). Das Formular erfährt davon und
// verlangt bei Bedarf eine neue Vorschau.
// Folge-Aktionen (Wunsch des Nutzers vom 09.12.2026): Nach dem Speichern oder Löschen einer Ausnahme schlägt homebase die nächsten
// Schritte vor. Nichts passiert von selbst; jeder Schritt öffnet einen vorhandenen Ablauf mit Vorschau und Bestätigung.
const essenZeitraumMoeglich = () => zustand.buchen;

// Öffnet „Essen“ mit Aktion, Kind und Tagen vorgewählt (nur die Vorauswahl, keine Buchung).
function essenZeitraumOeffnen(aktion, kinder, von, bis) {
  essenVorhaben = { aktion, kinder, von, bis };  // essen-neu.js fragt nach, wenn schon Tage angehakt sind
  location.hash = `#/organisieren/essen/${begrenzterTag(von)}`;
}

function folgeKasten(ueberschrift, punkte) {
  if (!punkte.length) return null;
  return el("div", { class: "ausnahme-folgen", role: "group", "aria-label": "Nächste Schritte" },
    el("h3", { class: "abschnitt" }, ueberschrift), el("p", { class: "small muted" }, "Nur ein Vorschlag: Es passiert nichts, bevor du den nächsten Schritt bestätigst."),
    el("div", { class: "actions links" }, punkte));
}

// Nach dem Speichern: Essen abbestellen (bei Krank und „Isst nicht mit“) und dieselbe Ausnahme für die anderen Kinder.
// ohneEssen: Die Abbestellung läuft schon mit (essenNachAusnahme).
function ausnahmeFolgen(a, planung, vorschau = null, ohneEssen = false) {
  // Für mehrere Kinder gespeichert: Folgen für alle gewählten Kinder zusammen.
  const gewaehlt = planung.kinder.filter((k) => (a.kinder || [a.kind]).includes(k.id));
  if (!gewaehlt.length) return null;
  const [von, bis] = ausnahmeTage(a);
  const punkte = [];
  // Neu zu klärende Punkte aus der Vorschau (z. B. „Abholung offen“): „Wer übernimmt?“ mit der Aktion des Hinweises, je Kind und Tag.
  const eigene = persoenlicheAnsicht() ? zustand.person?.id : null;
  for (const t of vorschau?.tage || []) {
    for (const o of t.offen || []) {
      const aktion = { ...o.aktion, ...(o.aktion.art === "zustaendigkeit" && eigene ? { person: eigene } : {}) };
      punkte.push(el("a", { class: "nav-btn ghost", href: `#/organisieren/ausnahmen?${new URLSearchParams(aktion)}` },
        `${o.aktion.art === "zustaendigkeit" ? "Wer übernimmt?" : "Ausnahme eintragen"} ${o.name} · ${datumKurz(t.datum)}: ${o.text.replace(/^\d{2}:\d{2} · /, "")}`));
    }
  }
  const mitEssen = gewaehlt.filter((k) => k.essen_aktiv !== false);
  if (["krank", "essen_verzicht"].includes(a.art) && mitEssen.length && essenZeitraumMoeglich() && !ohneEssen) {
    const knopf = el("button", { type: "button", class: "ghost" }, `Abbestellung prüfen: ${namenListe(mitEssen.map((k) => k.name))}`);
    knopf.addEventListener("click", () => essenZeitraumOeffnen("abbestellen", mitEssen.map((k) => k.id), von, bis));
    punkte.push(knopf);
  }
  for (const anderes of planung.kinder.filter((k) => !gewaehlt.includes(k))) {
    const vorgabe = new URLSearchParams({ art: a.art, kind: anderes.id, datum: von, folge: "1" });
    if (bis !== von) vorgabe.set("bis", bis);
    for (const [feld, wert] of [["uhrzeit", a.bringen || a.abholen], ["person", a.bringt && a.art === "spaeter_bringen" ? a.bringt : a.holt && a.art === "frueher_abholen" ? a.holt : null],
      ["bringt", a.art === "zustaendigkeit" ? a.bringt : null], ["holt", a.art === "zustaendigkeit" ? a.holt : null]]) {
      if (wert) vorgabe.set(feld, wert);
    }
    punkte.push(el("a", { class: "nav-btn ghost", href: `#/organisieren/ausnahmen?${vorgabe}` }, `Dieselbe Ausnahme für ${anderes.name}`));
  }
  return folgeKasten("Nächste Schritte", punkte);
}

// Nach dem Löschen von „Krank“ oder „Isst nicht mit“: Das Kind geht vielleicht doch, das Essen kann wieder bestellt werden.
function ausnahmeFolgenNachLoeschen(a, planung) {
  const kind = planung.kinder.find((k) => k.id === a.kind);
  if (!kind || !["krank", "essen_verzicht"].includes(a.art) || kind.essen_aktiv === false || !essenZeitraumMoeglich()) return null;
  const [von, bis] = ausnahmeTage(a);
  const knopf = el("button", { type: "button", class: "ghost" }, `Essen wieder bestellen: ${kind.name}`);
  knopf.addEventListener("click", () => essenZeitraumOeffnen("bestellen", [kind.id], von, bis));
  return folgeKasten("Nächster Schritt", [knopf]);
}

async function ausnahmenListeAktualisieren(rueckmeldung, folgen = null) {
  const sitzung = zustand.sitzung;
  const planung = await api("/api/planung");
  if (sitzung !== zustand.sitzung || aktuelleRoute().ansicht !== "planen") return;
  const namen = Object.fromEntries([...planung.kinder, ...planung.personen].map((x) => [x.id, x.name]));
  document.querySelector("section[aria-labelledby='ausnahmen-titel']")?.replaceWith(ausnahmenListe(planung, namen));
  ausnahmenFilterKnopfZeigen(planung);
  ausnahmenRueckmeldung(rueckmeldung, folgen);
  document.dispatchEvent(new CustomEvent("planung-geaendert", { detail: planung }));
}
// Rückmeldung über der Liste, mit den nächsten Schritten darunter. Die Liste ist neu gezeichnet, der Fokus wäre sonst verloren: Er
// springt zur Rückmeldung, die Folge-Aktion folgt direkt darauf.
function ausnahmenRueckmeldung(text, folgen = null) {
  const ort = document.querySelector("section[aria-labelledby='ausnahmen-titel'] .ok-text");
  if (!ort) return;
  ort.textContent = text;
  if (folgen) ort.after(folgen);
  ort.tabIndex = -1;
  ort.scrollIntoView({ block: "center" });
  ort.focus({ preventScroll: true });
}

// Welche Tage eine Ausnahme betrifft: [von, bis] (einzelner Tag: beide gleich).
const ausnahmeTage = (a) => (a.datum ? [a.datum, a.datum] : [a.von, a.bis]);

// Eine Zeile der Liste mit „Löschen“. Vor dem Löschen nennt ein Fenster die Wirkung.
function ausnahmeZeile(a, planung, namen) {
  const t = ausnahmeText(a, namen);
  const id = a.kind || a.person;
  // Der Kreis zeigt nur den Anfangsbuchstaben. Ist er nicht eindeutig oder ohne Farbe, steht der Name sichtbar dabei, sonst nur für Vorleser.
  const zeichen = personZeichen(planung, id);
  const eindeutig = !zeichen.querySelector(".familie-zeichen") && planung.kinder.filter((k) => k.name[0] === t.wer[0]).length === 1;
  return el("li", {}, zeichen, el("div", { class: "t-text" },
    el("span", { class: "t-titel" }, el("span", { class: eindeutig ? "visually-hidden" : null }, `${t.wer} · `), t.art),
    el("span", { class: "t-meta" }, t.wann, ausnahmeZusatz(t)),
    t.notiz ? el("span", { class: "t-meta" }, t.notiz) : null,
    (planung.arbeitskalender || []).filter((b) => b.ausnahmen.includes(a.id)).map((b) => el("span", { class: `t-meta${b.problem ? " problem" : ""}` }, b.kurz))),
  el("button", { type: "button", class: "ghost icon-knopf ausnahme-weg", title: "Löschen", "aria-label": `Ausnahme löschen: ${t.titel}`,
    onclick: () => ausnahmeLoeschen(a, planung, namen) }, icon("loeschen")));
}

function ausnahmeLoeschen(a, planung, namen) {
  const dialog = dialogHolen("ausnahme-loeschen");
  const t = ausnahmeText(a, namen);
  // Wirkung aus der verbleibenden Planung: Gelten an diesen Tagen weitere Ausnahmen für dasselbe Kind, nennt das Fenster sie; sonst gilt
  // wieder der Wochenrhythmus.
  const [von, bis] = ausnahmeTage(a);
  const weitere = planung.ausnahmen.filter((x) => x.id !== a.id && (x.kind || x.person) === (a.kind || a.person)
    && ausnahmeTage(x)[0] <= bis && ausnahmeTage(x)[1] >= von);
  const meldung = el("p", { class: "form-meldung", role: "alert" });
  const behalten = el("button", { type: "button", class: "ghost", "data-schliesst": "", onclick: () => dialog.close() }, "Behalten");
  const loeschen = el("button", { type: "button", class: "ghost abbestellen" }, "Löschen");
  let laeuft = false, offen = false;  // offen: Die Antwort ging verloren, vielleicht ist schon gelöscht
  dialog.oncancel = (e) => { if (laeuft) e.preventDefault(); };
  dialog.onclose = () => {
    if (!offen || !dialog.isConnected) return;  // beim Ende der Sitzung ist das Fenster entfernt
    offen = false;
    ausnahmenListeAktualisieren("Liste neu geladen.").catch((e) => {
      if (e instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
      ausnahmenRueckmeldung("Ob die Ausnahme gelöscht wurde, ist offen. Die Liste ist noch alt.");
    });
  };
  loeschen.addEventListener("click", async () => {
    const sitzung = zustand.sitzung;
    const sperren = (an) => { laeuft = an; loeschen.disabled = behalten.disabled = an; };
    sperren(true);
    meldung.textContent = "";
    let text = "Ausnahme gelöscht.", essen = null;
    try {
      ({ essen = null } = await api(`/api/ausnahmen/${encodeURIComponent(a.id)}`, { method: "DELETE" }));
    } catch (e) {
      if (e instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
      if (e.status !== 404) {
        sperren(false);
        const unklar = e instanceof Verbindungsfehler || [502, 503, 504].includes(e.status);
        offen ||= unklar;
        meldung.textContent = unklar ? "Keine Verbindung. Ob gelöscht wurde, ist offen. Sie können es gefahrlos noch einmal versuchen." : e.message;
        return;
      }
      if (!offen) text = "Diese Ausnahme war schon gelöscht.";
    }
    laeuft = offen = false;
    if (sitzung !== zustand.sitzung) return;
    if (loeschen.isConnected) dialog.close();  // sonst zeigt das Fenster schon eine andere Ausnahme
    try {
      await ausnahmenListeAktualisieren(text, ausnahmeFolgenNachLoeschen(a, planung));
      await essenNachLoeschen(essen, a);
    } catch (e) {
      if (e instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
      ausnahmenRueckmeldung(`${text} Die Liste ist noch alt: ${e.message}`);
    }
  });
  dialog.replaceChildren(
    el("div", { class: "dialog-head" }, el("h2", { id: "ausnahme-loeschen-titel" }, "Ausnahme löschen?"),
      kreuzKnopf("Schließen", { onclick: () => dialogAbbrechen(dialog) })),  // nur solange „Behalten“ gesperrt ist
    el("div", { class: "ausnahme-worum" }, personZeichen(planung, a.kind || a.person),
      el("div", { class: "t-text" }, el("strong", {}, `${t.wer} · ${t.art}`), el("span", { class: "t-meta" }, t.wann))),
    weitere.length ? el("div", {}, el("p", {}, "An diesen Tagen gelten weiter:"),
      el("ul", {}, weitere.map((x) => el("li", {}, ausnahmeText(x, namen).titel))), el("p", {}, "Sonst gilt der Wochenrhythmus."))
      : el("p", {}, von === bis ? "Danach gilt an diesem Tag wieder der Wochenrhythmus." : "Danach gilt an diesen Tagen wieder der Wochenrhythmus."),
    ...(planung.arbeitskalender || []).filter((b) => b.endet_mit.includes(a.id)).map((b) => el("p", {}, `homebase sagt den Blocker im Arbeitskalender von ${b.name} (${b.spanne}) ab.`)),
    fensterFuss(meldung, behalten, loeschen));
  dialog.showModal();
  behalten.focus();
}

// Filter der Liste: Kinder, Grund und Zeitraum, als Auswahl wie in Essen. Er bleibt beim Neuzeichnen erhalten. `ohne` sind abgewählte
// Kinder: Ein neues Kind ist damit immer dabei.
const AUSNAHMEN_GRUENDE = [["krank", "Bleibt zuhause", ["krank"]], ["wege", "Bringen und Abholen", ["spaeter_bringen", "frueher_abholen", "zustaendigkeit"]],
  ["essen", "Essen", ["essen_verzicht"]], ["eltern", "Eltern", ["nicht_verfuegbar", "laenger_arbeiten", "dienstreise"]]];
const ausnahmenGefiltert = (f) => Boolean(f && (f.ohne.length || f.grund || f.von));
function ausnahmeFilterPasst(a, f) {
  const [von, bis] = ausnahmeTage(a);
  return !f.ohne.includes(a.kind || a.person) && (!f.grund || AUSNAHMEN_GRUENDE.find(([g]) => g === f.grund)[2].includes(a.art))
    && (!f.von || (bis >= f.von && von <= f.bis));
}

// Kalender für „Eigener Zeitraum …“: derselbe wie im Formular.
function ausnahmenZeitraumWaehlen(filter, heute, fertig) {
  const dialog = dialogHolen("ausnahmen-zeitraum");
  const von = el("input", { type: "date", value: filter.von || heute });
  const bis = el("input", { type: "date", value: filter.bis || heute });
  zustand.zeitraumKalender = null;
  const uebernehmen = el("button", { type: "button", class: "primary", onclick: () => {
    dialog.close();
    fertig(von.value, bis.value);
  } }, "Übernehmen");
  const abbrechen = el("button", { type: "button", class: "ghost", "data-schliesst": "", onclick: () => dialogAbbrechen(dialog) }, "Abbrechen");
  dialog.replaceChildren(el("div", { class: "dialog-head" }, el("h2", { id: "ausnahmen-zeitraum-titel" }, "Eigener Zeitraum"),
    kreuzKnopf("Schließen", { onclick: () => dialogAbbrechen(dialog) })),  // nur solange die Knöpfe mitlaufen
  monatsZeitraum(von, bis, heute, { schluessel: "filter" }), fensterFuss(abbrechen, uebernehmen));
  dialog.showModal();
}

// Solange ein Blocker noch nicht bestätigt ist, liest die offene Liste den Stand nach: erst nach 4 Sekunden, dann seltener, höchstens je Minute.
let blockerNachladen = null, blockerGezeigt = "";
function blockerBeobachten(planung, warten = 4000) {
  clearTimeout(blockerNachladen);
  const alle = planung.arbeitskalender || [];
  blockerGezeigt = JSON.stringify(alle);
  if (alle.every((b) => b.zustand === "gesendet")) return;
  blockerNachladen = setTimeout(() => blockerNachlesen(planung, Math.min(warten * 2, 60000)), warten);
}

async function blockerNachlesen(planung, warten) {
  const liste = () => document.querySelector("section[aria-labelledby='ausnahmen-titel']");
  // Nicht unter einem offenen Fenster oder dem Fokus austauschen
  const frei = () => liste() && !document.hidden && !liste().inert && !liste().contains(document.activeElement) && !document.querySelector("dialog[open]");
  if (!liste()) return;  // Ansicht verlassen: Das nächste Öffnen beginnt von vorn.
  const meiner = blockerNachladen, sitzung = zustand.sitzung;
  const ueberholt = () => meiner !== blockerNachladen || sitzung !== zustand.sitzung;
  try {
    if (frei()) {
      const neu = await api("/api/planung");
      if (ueberholt()) return;
      if (JSON.stringify(neu.arbeitskalender || []) !== blockerGezeigt && frei()) {
        liste().replaceWith(ausnahmenListe(neu, Object.fromEntries([...neu.kinder, ...neu.personen].map((x) => [x.id, x.name]))));
        ausnahmenFilterKnopfZeigen(neu);
        return;
      }
    }
  } catch { /* beim nächsten Mal */ }
  if (!ueberholt()) blockerBeobachten(planung, warten);
}

// Blocker, zu denen keine Zeile der Liste mehr gehört (Absage unterwegs oder gescheitert).
function blockerOhneAusnahme(planung) {
  const alle = planung.arbeitskalender || [];
  blockerBeobachten(planung);
  const ohne = alle.filter((b) => !b.ausnahmen.length);
  return ohne.length ? el("ul", { class: "small blocker-liste", "aria-label": "Arbeitskalender" }, ohne.map((b) => el("li", { class: b.problem ? "problem" : null }, b.text))) : null;
}

function ausnahmenListe(planung, namen) {
  const handy = persoenlichesHandy();
  const filter = zustand.ausnahmenFilter || (zustand.ausnahmenFilter = { ohne: [], grund: "", von: "", bis: "" });
  const status = el("p", { class: "small ok-text", role: "status" });
  const zaehler = el("p", { class: "small muted ausnahmen-zahl", role: "status" });
  const gruppen = el("div", { class: "ausnahmen-gruppen" });
  const leer = el("p", { class: "muted" });
  const chip = (typ, wert, text, gewaehlt, beiWahl, zeichen = null) => el("label", { class: "chip" },
    el("input", { type: typ, name: typ === "radio" ? "f-grund" : null, value: wert, checked: gewaehlt, onchange: beiWahl }), zeichen, text);
  // Abgewählte bleiben als Auswahl stehen, auch wenn ihre letzte Ausnahme gelöscht wurde; sonst filterte die Liste unsichtbar weiter.
  const wer = [...planung.kinder, ...planung.personen.filter((p) => filter.ohne.includes(p.id) || planung.ausnahmen.some((a) => a.person === p.id))];
  const gruende = AUSNAHMEN_GRUENDE.filter(([g, , arten]) => g !== "eltern" || filter.grund === g || planung.ausnahmen.some((a) => arten.includes(a.art)));
  const werFeld = el("fieldset", { class: "chips filter", id: "f-wer", hidden: wer.length < 2 });
  const grundFeld = el("fieldset", { class: "chips filter", id: "f-grund" });
  const alleTage = el("button", { type: "button", class: "chip", onclick: () => zeitraumSetzen("", "") }, "Alle anstehenden");
  const eigene = el("button", { type: "button", class: "chip", onclick: () => ausnahmenZeitraumWaehlen(filter, planung.heute, zeitraumSetzen) });
  const zuruecksetzen = el("button", { type: "button", class: "ghost klein", onclick: () => {
    Object.assign(filter, { ohne: [], grund: "", von: "", bis: "" });
    felderZeigen();
    zeigen();
    alleTage.focus({ preventScroll: true });
  } }, "Filter zurücksetzen");
  function zeitraumSetzen(von, bis) {
    Object.assign(filter, { von, bis });
    if (gruppen.isConnected) zeigen();
    else if (aktuelleRoute().ansicht === "planen") zeichnePlanen();  // hinter dem Fenster neu gezeichnet, z. B. beim Drehen
  }
  const titel = (text) => [el("legend", { class: "visually-hidden" }, text), el("span", { class: "chips-titel", "aria-hidden": "true" }, text)];
  function felderZeigen() {
    werFeld.replaceChildren(...titel(planung.personen.some((p) => wer.includes(p)) ? "Personen" : "Kinder"),
      ...wer.map((p) => chip("checkbox", p.id, p.name, !filter.ohne.includes(p.id), (e) => {
        filter.ohne = e.target.checked ? filter.ohne.filter((x) => x !== p.id) : [...filter.ohne, p.id];
        zeigen();
      }, personZeichen(planung, p.id, true))));
    grundFeld.replaceChildren(...titel("Grund"), ...[["", "Alle"], ...gruende].map(([g, text]) => chip("radio", g, text, filter.grund === g, () => {
      filter.grund = g;
      zeigen();
    })));
  }
  function zeigen() {
    const treffer = planung.ausnahmen.filter((a) => ausnahmeFilterPasst(a, filter));
    const heute = planung.heute;
    const ende = plusTage(montagVon(heute), 13);  // Sonntag der nächsten Woche
    const gruppe = (a) => (ausnahmeTage(a)[0] <= heute ? 0 : ausnahmeTage(a)[0] <= ende ? 1 : 2);
    gruppen.replaceChildren(...["Heute", "Diese und nächste Woche", "Später"].flatMap((name, nr) => {
      const eintraege = treffer.filter((a) => gruppe(a) === nr);
      return eintraege.length ? [el("div", {}, el("h3", { id: `ausnahmen-gruppe-${nr}` }, name),
        el("ul", { class: "ausnahmen", "aria-labelledby": `ausnahmen-gruppe-${nr}` }, eintraege.map((a) => ausnahmeZeile(a, planung, namen))))] : [];
    }));
    const alle = planung.ausnahmen.length;
    leer.hidden = Boolean(treffer.length);
    leer.textContent = alle ? "Keine Ausnahme passt zu diesem Filter." : "Keine anstehenden Ausnahmen.";
    const gefiltert = ausnahmenGefiltert(filter);
    zaehler.textContent = gefiltert ? `${treffer.length} von ${alle} Ausnahmen` : handy ? `${alle} anstehend` : "";
    zuruecksetzen.hidden = !gefiltert;
    alleTage.setAttribute("aria-pressed", String(!filter.von));
    eigene.setAttribute("aria-pressed", String(Boolean(filter.von)));
    eigene.textContent = filter.von ? zeitraumText(filter.von, filter.bis) : "Eigener Zeitraum …";
    ausnahmenFilterKnopfZeigen();
  }
  felderZeigen();
  zeigen();
  const felder = el("div", { class: `bestellung ausnahmen-filter${zustand.ausnahmenFilterOffen ? " offen" : ""}`, id: "ausnahmen-filter", role: "group",
    "aria-label": "Ausnahmen filtern", hidden: !planung.ausnahmen.length && !ausnahmenGefiltert(filter) },
  werFeld, grundFeld, el("fieldset", { class: "chips filter", id: "f-zeitraum" }, titel("Zeitraum"), alleTage, eigene),
  el("div", { class: "ausnahmen-filter-fuss" }, handy ? null : zaehler, zuruecksetzen));
  return el("section", { class: "ausnahmen-seite", "aria-labelledby": "ausnahmen-titel" },
    el("h2", { class: "visually-hidden", id: "ausnahmen-titel" }, "Eingetragene Ausnahmen"), blockerOhneAusnahme(planung), felder, status, gruppen, leer,
    handy ? el("div", { class: "ausnahmen-leiste" }, zaehler, ausnahmeNeuKnopf()) : null);
}

const ZEIT_LISTE_ID = "zeit-raster";
// Liest eine eingetippte Uhrzeit: „8“ → 08:00, „815“ und „8.15“ und „8:15“ → 08:15; sonst null.
function uhrzeitLesen(text) {
  const t = String(text).trim().replace(/\s*uhr$/i, "").replace(/[.,h]/g, ":");
  const m = /^(\d{1,2}):?(\d{2})?$/.exec(t) || /^(\d)(\d{2})$/.exec(t);
  if (!m) return null;
  const h = Number(m[1]);
  const min = m[2] === undefined ? 0 : Number(m[2]);
  if (h > 23 || min > 59) return null;
  return `${String(h).padStart(2, "0")}:${String(min).padStart(2, "0")}`;
}
// Vorschläge in 15-Minuten-Schritten von 05:00 bis 22:00; eine Liste für alle Felder.
function zeitRaster() {
  let liste = document.getElementById(ZEIT_LISTE_ID);
  if (liste) return liste;
  liste = el("datalist", { id: ZEIT_LISTE_ID });
  for (let m = 5 * 60; m <= 22 * 60; m += 15) {
    liste.append(el("option", { value: `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}` }));
  }
  document.body.append(liste);
  return liste;
}

// Eine Uhrzeit-Eingabe für ganz homebase (statt des Browser-Zeitfelds, das je Gerät anders aussieht, AM/PM zeigen kann und
// Tippen erschwert): Textfeld, immer 24 Stunden, Zifferntastatur am Handy, Vorschlagsliste im Viertelstundenraster.
// „8“, „815“, „8:15“, „8.15“, „8 Uhr“ werden zu 08:00 bzw. 08:15. Eine Eingabe, die keine Uhrzeit ist, wird nicht übernommen:
// Das Feld springt auf den letzten gültigen Wert zurück und nennt direkt darunter den Grund. `.value` ist leer oder „hh:mm“.
function zeitEingabe({ wert = "", beschriftung = null, id = null, name = null, required = false, bei = null } = {}) {
  zeitRaster();
  const f = el("input", { type: "text", inputmode: "numeric", autocomplete: "off", autocapitalize: "off", spellcheck: "false",
    enterkeyhint: "done", maxlength: "8", placeholder: "hh:mm", class: "zeitfeld", list: ZEIT_LISTE_ID, id, name, required,
    value: wert || "", "aria-label": beschriftung });
  let gueltig = wert || "";
  let fehler = null;
  const fehlerWeg = () => { fehler?.remove(); fehler = null; f.removeAttribute("aria-invalid"); f.removeAttribute("aria-describedby"); };
  // Wert wurde von außen gesetzt (geladene Einstellung, Vorgabe): das ist der Wert, auf den ein Fehler zurückspringt.
  f.addEventListener("focus", () => { gueltig = f.value.trim() === "" ? "" : (uhrzeitLesen(f.value) ?? gueltig); });
  f.addEventListener("change", () => {
    const roh = f.value.trim();
    const zeit = roh === "" ? "" : uhrzeitLesen(roh);
    if (zeit === null) {
      f.value = gueltig;
      if (!fehler) {
        fehler = el("p", { class: "form-meldung zeit-fehler", role: "alert", id: `${f.id || "zeit"}-fehler-${++zeitFehlerNummer}` });
        f.after(fehler);
      }
      fehler.textContent = "Bitte eine Uhrzeit wie 8:15 eingeben (Stunde 0–23, Minute 0–59).";
      f.setAttribute("aria-invalid", "true");
      f.setAttribute("aria-describedby", fehler.id);
      return;
    }
    fehlerWeg();
    gueltig = zeit;
    f.value = zeit;
    bei?.(zeit);
  });
  return f;
}
let zeitFehlerNummer = 0;
// Wert eines Zeitfelds für das Senden: auch eine noch nicht bestätigte Eingabe („815“) gilt als 08:15.
function zeitWert(f) {
  const roh = f.value.trim();
  return roh === "" ? "" : (uhrzeitLesen(roh) ?? roh);
}

function rhythmusKarte(planung) {
  const vorlage = planung.rhythmus || { gueltig_ab: planung.heute, kinder: {}, eltern: {} };
  const eltern = planung.personen.filter((p) => p.art === "elternteil");
  // Vorlage ist immer die Woche, die am gewählten "Gilt ab" gilt; so wandern keine Werte einer späteren Version mit.
  function vorlageAb(datum) {
    const passend = (planung.rhythmen || []).filter((v) => v.gueltig_ab <= datum).at(-1) || (planung.rhythmen || [])[0] || vorlage;
    const w = JSON.parse(JSON.stringify(passend));
    w.kinder = w.kinder || {};
    w.eltern = w.eltern || {};
    for (const k of planung.kinder) {
      w.kinder[k.id] = w.kinder[k.id] || {};
      for (const [t] of WOCHENTAGE) w.kinder[k.id][t] = w.kinder[k.id][t] || { kita: false };
    }
    for (const p of eltern) w.eltern[p.id] = w.eltern[p.id] || {};
    return { woche: w, quelle: passend.gueltig_ab };
  }
  // Wochenansicht (Wunsch des Nutzers vom 07.12.2026): zuerst alle sieben Tage im Überblick, ein Tipp öffnet den Tag zum Bearbeiten.
  // Im Tag wechseln Pfeile und Wischen zum Nachbartag (wie in der Übersicht). Der Entwurf gilt für die ganze Woche und bleibt beim
  // Wechsel zwischen Woche und Tagen erhalten; gespeichert wird immer die ganze Woche.
  zeitRaster();
  let tag = "mo";
  let tagOffen = false;
  let uebertragenOffen = false;
  // Während des Speicherns steht der gesendete Inhalt fest: kein Tageswechsel (Pfeile, Wischen), der neue, freie Felder zeichnen würde.
  let speichert = false;
  const ab = el("input", { type: "date", min: ERSTES_DATUM, max: LETZTES_DATUM,
    value: vorlage.gueltig_ab > planung.heute ? vorlage.gueltig_ab : planung.heute });
  const abAnfang = ab.value;
  let { woche, quelle } = vorlageAb(ab.value);
  let original = JSON.stringify(woche);
  let geaendert = false;
  let stand = planung.rhythmus_stand;
  // Ungespeicherte Woche vom letzten Besuch. Sie behält ihren alten Stand: Hat inzwischen jemand gespeichert, lehnt der Server sie ab.
  const entwurf = profilEntwurfsliste().get("rhythmus");
  if (entwurf) {
    ({ woche, quelle, original, stand } = entwurf);
    ab.value = entwurf.ab;
    for (const k of planung.kinder) {
      woche.kinder[k.id] = woche.kinder[k.id] || {};
      for (const [t] of WOCHENTAGE) woche.kinder[k.id][t] = woche.kinder[k.id][t] || { kita: false };
    }
    woche.eltern = Object.fromEntries(eltern.map((p) => [p.id, woche.eltern[p.id] || {}]));
    geaendert = true;
  }
  const vorlageHinweis = el("p", { class: "small muted", role: "status" });
  const hinweisSetzen = (verworfen) => {
    vorlageHinweis.textContent = `Vorlage: die Woche, die ab ${datumKurz(quelle)} gilt.${verworfen ? " Bisherige Änderungen in diesem Formular wurden verworfen." : ""}`;
  };
  ab.addEventListener("change", () => {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(ab.value)) return;
    const neu = vorlageAb(ab.value);
    if (neu.quelle === quelle) return entwurfMerken();
    if (geaendert && !window.confirm(`Ab ${datumKurz(ab.value)} gilt eine andere Woche (Vorlage ab ${datumKurz(neu.quelle)}).\n\n`
      + "OK: diese Vorlage laden, deine ungespeicherten Eingaben verwerfen.\nAbbrechen: deine Eingaben behalten; sie gelten dann ab dem neuen Datum.")) {
      vorlageHinweis.textContent = `Deine Eingaben bleiben erhalten und gelten ab ${datumKurz(ab.value)}.`;
      return entwurfMerken();
    }
    const verworfen = geaendert;
    ({ woche, quelle } = neu);
    original = JSON.stringify(woche);
    geaendert = false;
    entwurfMerken();
    gruppen = null;
    zeichneAnsicht();
    hinweisSetzen(verworfen);
  });
  const ansicht = el("div", { class: "rhythmus-ansicht" });
  const tagBereich = el("div", { class: "rhythmus-tag" });
  const meldung = el("p", { class: "form-meldung", role: "alert" });
  const status = el("p", { class: "small ok-text", role: "status" });
  const namen = Object.fromEntries(planung.personen.map((p) => [p.id, p.name]));
  const uhr = (zeit) => (zeit || "?").replace(/^0(\d)/, "$1");
  const tagIndex = () => WOCHENTAGE.findIndex(([t]) => t === tag);
  // Vergleichsform eines Tages: ohne Kita zählen liegengebliebene Zeiten nicht, leere Auswahl und fehlender Wert sind gleich.
  const tagForm = (w, t) => JSON.stringify([planung.kinder.map((k) => {
    const r = w.kinder[k.id][t];
    return r.kita ? [r.bringen || "", r.bringt || null, r.abholen || "", r.holt || null, Boolean(r.essen)] : null;
  }), eltern.map((p) => (w.eltern[p.id][t] || []).map((b) => [b.von || "", b.bis || ""]))]);
  const originalTage = () => {
    const w = JSON.parse(original);
    for (const k of planung.kinder) w.kinder[k.id] = w.kinder[k.id] || Object.fromEntries(WOCHENTAGE.map(([t]) => [t, { kita: false }]));
    for (const p of eltern) w.eltern[p.id] = w.eltern[p.id] || {};
    return Object.fromEntries(WOCHENTAGE.map(([t]) => [t, tagForm(w, t)]));
  };

  // Je Kind die Zeiten und darunter, wer bringt und abholt; Kinder mit gleichem Tag stehen zusammen. Dazu die Arbeitszeiten.
  // So ist der Tag lesbar, ohne ihn zu öffnen.
  function tagZusammenfassung(t) {
    const gruppen = new Map();
    for (const k of planung.kinder) {
      const r = woche.kinder[k.id][t];
      // Ohne Essen über MensaMax (Angabe am Kind) steht kein „mit/ohne Essen“, und solche Kinder bilden eine eigene Gruppe.
      const essenWort = k.essen_aktiv === false ? null : (r.essen ? "mit Essen" : "ohne Essen");
      const schluessel = r.kita ? JSON.stringify([r.bringen, r.bringt || null, r.abholen, r.holt || null, essenWort]) : "frei";
      if (!gruppen.has(schluessel)) gruppen.set(schluessel, { r, namen: [], kind: k, essenWort });
      gruppen.get(schluessel).namen.push(k.name);
    }
    const zeilen = [...gruppen.values()].map(({ r, namen: wer, kind: gk, essenWort }) => {
      const kopf = el("span", { class: "rhythmus-kinder" }, el("strong", {}, wer.join(" + ")),
        r.kita ? ` ${uhr(r.bringen)}–${uhr(r.abholen)}` : ` keine ${BETREUUNG}`);
      if (!r.kita) return kopf;
      return el("span", { class: "rhythmus-kindzeile" }, kopf, el("small", {}, [
        r.bringt ? `${namen[r.bringt] || "?"} bringt` : "Bringen offen",
        r.holt ? `${namen[r.holt] || "?"} holt ab` : "Abholen offen",
        essenWort].filter(Boolean).join(" · ")));
    });
    // Arbeitszeiten in derselben Form wie die Kita-Zeiten: Name fett, Eltern mit gleichen Zeiten zusammen, darunter „arbeitet“.
    const arbeit = new Map();
    for (const p of eltern) {
      const b = (woche.eltern[p.id][t] || []).filter((x) => x.von || x.bis);
      if (!b.length) continue;
      const zeiten = b.map((x) => `${uhr(x.von)}–${uhr(x.bis)}`).join(", ");
      if (!arbeit.has(zeiten)) arbeit.set(zeiten, []);
      arbeit.get(zeiten).push(p.name);
    }
    for (const [zeiten, wer] of arbeit) {
      zeilen.push(el("span", { class: "rhythmus-kindzeile rhythmus-arbeit" },
        el("span", { class: "rhythmus-kinder" }, el("strong", {}, wer.join(" + ")), ` ${zeiten}`),
        el("small", {}, wer.length > 1 ? "arbeiten" : "arbeitet")));
    }
    return zeilen;
  }

  function zeichneWoche() {
    const vorher = originalTage();
    const liste = el("ol", { class: "rhythmus-woche", "aria-label": "Tage der Woche" }, WOCHENTAGE.map(([t, kurz], i) => {
      const anders = vorher[t] !== tagForm(woche, t);
      return el("li", {}, el("button", { type: "button", class: "rhythmus-wochentag", "data-tag": t,
        "aria-label": `${WOCHENTAG_NAMEN[i]} bearbeiten${anders ? " (geändert, nicht gespeichert)" : ""}`,
        onclick: () => tagOeffnen(t) },
      el("span", { class: "rhythmus-tagname" }, el("strong", {}, kurz), anders ? el("small", { class: "rhythmus-geaendert" }, "Geändert") : null),
      el("span", { class: "rhythmus-zusammenfassung" }, tagZusammenfassung(t)), icon("rechts")));
    }));
    ansicht.replaceChildren(...mitInfo(el("h3", { class: "rhythmus-ueberschrift" }, "Woche"), "Einen Tag wählen, um ihn zu ändern."), liste);
  }

  const tagTitel = el("h3", { class: "rhythmus-tagtitel", id: "rhythmus-tagtitel", tabindex: "-1", "aria-live": "polite" });
  const tagZeigen = (t) => {
    if (speichert || t === tag) return;
    offeneEingabeUebernehmen();
    tag = t;
    uebertragenOffen = false;
    gruppen = null;
    zeichneAnsicht();
  };
  const tagWechseln = (richtung) => tagZeigen(WOCHENTAGE[tagIndex() + richtung]?.[0] ?? tag);
  // Alle Tage zum Antippen; ein Punkt (und der zugängliche Name) kennzeichnet geänderte. Die Leiste bleibt beim Wechsel stehen, der Fokus auch.
  const tagKnoepfe = WOCHENTAGE.map(([t, kurz]) => el("button", { type: "button", "data-wochentag": t, onclick: () => tagZeigen(t) }, kurz));
  const tagLeiste = el("div", { class: "rhythmus-tagleiste", role: "group", "aria-label": "Wochentag" }, tagKnoepfe);
  const tagLeisteZeigen = () => {
    if (!tagOffen) return;
    const vorher = originalTage();
    WOCHENTAGE.forEach(([t], i) => {
      const anders = vorher[t] !== tagForm(woche, t);
      tagKnoepfe[i].toggleAttribute("data-geaendert", anders);
      tagKnoepfe[i].setAttribute("aria-label", `${WOCHENTAG_NAMEN[i]}${anders ? " (geändert)" : ""}`);
      if (t === tag) tagKnoepfe[i].setAttribute("aria-current", "true"); else tagKnoepfe[i].removeAttribute("aria-current");
    });
  };
  const zurWoche = el("button", { type: "button", class: "handy-zurueck rhythmus-zurwoche", onclick: () => {
    if (speichert) return;
    const offen = tag;
    tagOffen = false;
    zeichneAnsicht();
    ansicht.querySelector(`[data-tag="${offen}"]`)?.focus();
  } }, icon("links"), "Woche");
  const tagKopf = el("div", { class: "rhythmus-tagkopf" }, zurWoche, tagTitel, tagLeiste);
  // Wischen wechselt den Tag; der Inhalt folgt dem Finger und gleitet wie in der Übersicht herein (handyWischen).
  handyWischen(tagBereich, tagWechseln, { einflug: true, hinweis: tagTitel,
    moeglich: (richtung) => !speichert && tagIndex() + richtung >= 0 && tagIndex() + richtung < WOCHENTAGE.length });

  function tagOeffnen(t) {
    if (speichert) return;
    tag = t;
    tagOffen = true;
    uebertragenOffen = false;
    gruppen = null;
    zeichneAnsicht();
    tagTitel.focus({ preventScroll: true });
    // Der Tag beginnt oben mit Titel und „‹ Woche“, auch wenn er weiter unten in der Woche stand (Review PR #30).
    tagKopf.scrollIntoView?.({ block: "start" });
  }

  function zeichneAnsicht() {
    if (!tagOffen) { zeichneWoche(); return; }
    const i = tagIndex();
    tagTitel.textContent = WOCHENTAG_NAMEN[i];
    zeichneTagFelder();
    tagLeisteZeigen();
    // Nur beim Öffnen einhängen: Beim Tageswechsel bleiben Kopf und Tagesleiste verbunden (Tastaturfokus, Codex-Review PR #30).
    if (tagKopf.parentNode !== ansicht || tagBereich.parentNode !== ansicht) ansicht.replaceChildren(tagKopf, tagBereich);
  }

  const tagName = (t) => WOCHENTAG_NAMEN[WOCHENTAGE.findIndex(([x]) => x === t)];
  const kopieKita = (r) => ({ bringen: r.bringen || "08:00", bringt: r.bringt || null, abholen: r.abholen || "15:00", holt: r.holt || null, essen: r.essen ?? true });
  // Ein anderer Tag mit Kita für dieses Kind: erst der Tag davor, dann die davor, dann die danach.
  function ahnlicherTag(kindId, t) {
    const i = WOCHENTAGE.findIndex(([x]) => x === t);
    const reihenfolge = [...WOCHENTAGE.slice(0, i).reverse(), ...WOCHENTAGE.slice(i + 1)];
    const treffer = reihenfolge.find(([x]) => woche.kinder[kindId][x].kita);
    return treffer ? woche.kinder[kindId][treffer[0]] : null;
  }
  // Kopieren ändert nur den Entwurf; gespeichert wird mit „Woche speichern“.
  const entwurfMerken = () => {
    const offen = geaendert || ab.value !== abAnfang;
    if (offen) {
      form.dataset.entwurf = "";
      profilEntwurfsliste().set("rhythmus", { woche, quelle, original, stand, ab: ab.value });
    } else {
      delete form.dataset.entwurf;
      profilEntwurfsliste().delete("rhythmus");
    }
    leiste.hidden = !offen;
    tagLeisteZeigen();
  };
  const entwurfGeaendert = () => { geaendert = true; entwurfMerken(); };
  const kopiereKindTag = (von, nach) => (von.kita ? { kita: true, ...kopieKita(von) } : { kita: false });

  const zeitFeld = (wert, beschriftung, setzen) => zeitEingabe({ wert, beschriftung, bei: setzen });

  // Eine noch offene Eingabe (Handy: Wischen auf dem fokussierten Feld) übernehmen; das Entfernen des Feldes löst kein „change“ aus.
  function offeneEingabeUebernehmen() {
    const offen = document.activeElement;
    if (offen?.classList?.contains("zeitfeld") && form.contains(offen)) offen.blur();
  }
  // Kinder mit gleichem Tag stehen zusammen und werden gemeinsam geändert. Die Gruppen stehen fest, solange der Tag offen ist, damit
  // sich beim Ändern nichts verschiebt; „Kinder getrennt einstellen“ löst sie auf.
  let gruppen = null;
  const gruppenBilden = () => {
    const nachTag = new Map();
    for (const k of planung.kinder) {
      const r = woche.kinder[k.id][tag];
      const form = JSON.stringify([k.essen_aktiv !== false, r.kita ? [r.bringen || "", r.bringt || null, r.abholen || "", r.holt || null, Boolean(r.essen)] : null]);
      nachTag.set(form, [...(nachTag.get(form) || []), k]);
    }
    return [...nachTag.values()];
  };

  function zeichneTagFelder() {
    offeneEingabeUebernehmen();
    gruppen ||= gruppenBilden();
    // Die Rückrufe dieser Felder gehören zu dem Tag, der jetzt gezeichnet wird, nicht zu dem, der später in `tag` steht.
    const tagGezeichnet = tag;
    const kinderFelder = gruppen.map((kinder) => {
      const k = kinder[0];
      const r = woche.kinder[k.id][tagGezeichnet];
      const setzen = (feld, wert) => { for (const x of kinder) woche.kinder[x.id][tagGezeichnet][feld] = wert; };
      const person = (feld) => {
        const s = auswahl(personenOptionen(planung, "niemand – offen"), r[feld] || "");
        s.addEventListener("change", () => setzen(feld, s.value || null));
        return s;
      };
      const kita = el("input", { type: "checkbox", id: `r-${k.id}-kita`, checked: r.kita });
      const essen = el("input", { type: "checkbox", id: `r-${k.id}-essen`, checked: Boolean(r.essen) });
      const details = el("div", { class: "rhythmus-raster", hidden: !r.kita },
        feldZeile("Bringen um", `r-${k.id}-bringen`, zeitFeld(r.bringen, "", (v) => setzen("bringen", v))),
        feldZeile("Wer bringt?", `r-${k.id}-bringt`, person("bringt")),
        feldZeile("Abholen um", `r-${k.id}-abholen`, zeitFeld(r.abholen, "", (v) => setzen("abholen", v))),
        feldZeile("Wer holt ab?", `r-${k.id}-holt`, person("holt")),
        // Ohne Essen über MensaMax (Profil → Kinder und Erwachsene) gibt es hier keine Mittagsangabe.
        k.essen_aktiv === false ? null : el("div", { class: "haken" }, essen, el("label", { for: `r-${k.id}-essen` }, "Isst mittags mit")));
      kita.addEventListener("change", () => {
        for (const x of kinder) {
          const rx = woche.kinder[x.id][tagGezeichnet];
          rx.kita = kita.checked;
          if (!rx.kita) continue;
          // Ein neuer Kita-Tag beginnt mit den Werten eines anderen Kita-Tages dieses Kindes (zuerst der Tag davor), nicht mit festen Zeiten.
          const vorbild = ahnlicherTag(x.id, tagGezeichnet);
          if (vorbild) Object.assign(rx, kopieKita(vorbild));
          else Object.assign(rx, { bringen: rx.bringen || "08:00", abholen: rx.abholen || "15:00", essen: rx.essen ?? true });
        }
        // Die Vorbilder gemeinsam eingestellter Kinder können verschieden sein: Dann stehen sie danach getrennt.
        if (kinder.length > 1) gruppen = gruppen.flatMap((g) => (g !== kinder ? [g] : gruppenBilden().map((n) => n.filter((x) => kinder.includes(x))).filter((n) => n.length)));
        zeichneTagFelder();
        document.getElementById(`r-${k.id}-kita`)?.focus();
        entwurfGeaendert();
      });
      essen.addEventListener("change", () => setzen("essen", essen.checked));
      // Bei mehreren Gruppen: „Wie Jonas“ übernimmt den ganzen Tag des anderen Kindes.
      const wieAndere = gruppen.filter((g) => g !== kinder).map(([x]) => el("button", { type: "button", class: "ghost klein",
        id: `r-${k.id}-wie-${x.id}`, onclick: () => {
          for (const eines of kinder) woche.kinder[eines.id][tagGezeichnet] = kopiereKindTag(woche.kinder[x.id][tagGezeichnet]);
          entwurfGeaendert();
          zeichneTagFelder();
          document.getElementById(`r-${k.id}-wie-${x.id}`)?.focus();
        } }, `Wie ${x.name}`));
      const trennen = kinder.length > 1 ? el("button", { type: "button", class: "ghost klein", onclick: () => {
        gruppen = gruppen.flatMap((g) => (g === kinder ? g.map((x) => [x]) : [g]));
        zeichneTagFelder();
        document.getElementById(`r-${k.id}-kita`)?.focus();
      } }, "Getrennt einstellen") : null;
      return el("fieldset", { class: "rhythmus-kind" }, el("legend", {}, kinder.map((x) => x.name).join(" + ")),
        el("div", { class: "rhythmus-kitazeile" }, el("div", { class: "haken" }, kita, el("label", { for: `r-${k.id}-kita` }, BETREUUNG)), ...wieAndere, trennen), details);
    });
    const elternFelder = eltern.map((p) => {
      const bloecke = woche.eltern[p.id][tagGezeichnet] || [];
      const erster = bloecke[0] || {};
      const setzen = (feld) => (wert) => {
        const neu = { von: erster.von || "", bis: erster.bis || "", [feld]: wert };
        Object.assign(erster, neu);
        woche.eltern[p.id][tagGezeichnet] = neu.von || neu.bis ? [neu, ...bloecke.slice(1)] : bloecke.slice(1);
      };
      return el("fieldset", { class: "rhythmus-arbeitszeit" }, el("legend", {}, el("span", { class: "visually-hidden" }, "Arbeitszeit "), p.name),
        el("div", { class: "rhythmus-raster" },
          feldZeile("Von", `r-${p.id}-von`, zeitFeld(erster.von, "", setzen("von"))),
          feldZeile("Bis", `r-${p.id}-bis`, zeitFeld(erster.bis, "", setzen("bis")))),
        bloecke.length > 1 ? el("p", { class: "small muted" }, `Weitere Arbeitsblöcke an diesem Tag bleiben unverändert (${bloecke.length - 1}).`) : null);
    });
    // „Übertragen …“: Wochentage ankreuzen, auf die dieser Tag kopiert wird. Das Feld nennt die Wirkung; gespeichert wird erst mit „Woche speichern“.
    const uebertragen = el("div", { class: "rhythmus-uebertragen" });
    const uebertragenKnopf = el("button", { type: "button", class: "ghost", id: "r-uebertragen", "aria-expanded": String(uebertragenOffen),
      "aria-controls": "r-uebertragen-feld", onclick: () => { uebertragenOffen = !uebertragenOffen; zeichneTagFelder(); document.getElementById("r-uebertragen")?.focus(); } }, "Übertragen …");
    uebertragen.append(uebertragenKnopf);
    if (uebertragenOffen) {
      const felder = WOCHENTAGE.filter(([t]) => t !== tag).map(([t]) => ({ t, box: el("input", { type: "checkbox", id: `r-uebertragen-${t}`, value: t }) }));
      const los = el("button", { type: "button", class: "primary", disabled: true }, "Übertragen");
      const aktualisieren = () => { los.disabled = !felder.some((f) => f.box.checked); };
      const werktageKnopf = el("button", { type: "button", class: "ghost klein", onclick: () => {
        for (const f of felder) f.box.checked = ["mo", "di", "mi", "do", "fr"].includes(f.t);
        aktualisieren();
      } }, "Mo–Fr wählen");
      los.addEventListener("click", () => {
        const ziele = felder.filter((f) => f.box.checked).map((f) => f.t);
        if (!ziele.length) return;
        for (const t of ziele) {
          for (const k of planung.kinder) woche.kinder[k.id][t] = kopiereKindTag(woche.kinder[k.id][tag]);
          for (const p of eltern) woche.eltern[p.id][t] = JSON.parse(JSON.stringify(woche.eltern[p.id][tag] || []));
        }
        gruppen = null;
        entwurfGeaendert();
        uebertragenOffen = false;
        meldung.textContent = "";
        zeichneTagFelder();
        status.textContent = `${WOCHENTAG_NAMEN[tagIndex()]} gilt jetzt auch für ${ziele.map(tagName).join(", ")}. Noch nicht gespeichert.`;
        document.getElementById("r-uebertragen")?.focus();
      });
      uebertragen.append(el("fieldset", { class: "rhythmus-kind", id: "r-uebertragen-feld" },
        el("legend", {}, `${WOCHENTAG_NAMEN[tagIndex()]} übertragen auf`),
        el("div", { class: "rhythmus-tageliste" }, felder.map((f) => el("div", { class: "haken" }, f.box, el("label", { for: f.box.id }, tagName(f.t))))),
        el("p", { class: "small muted" }, "Ersetzt Betreuungszeiten, Wer bringt und holt, Essen und Arbeitszeiten dieser Tage. Gespeichert wird erst mit „Woche speichern“."),
        el("div", { class: "actions links" }, los, werktageKnopf)));
      uebertragen.addEventListener("change", aktualisieren);
    }
    // „Dieser Tag wie …“: übernimmt Kinder und Arbeitszeiten eines anderen Tages in einem Schritt.
    const wieTag = auswahl([["", "anderer Tag …"], ...WOCHENTAGE.filter(([t]) => t !== tag).map(([t]) => [t, tagName(t)])], "",
      { id: "r-tag-wie", "aria-label": "Diesen Tag wie einen anderen Tag einstellen" });
    wieTag.addEventListener("change", () => {
      const quelle = wieTag.value;
      if (!quelle) return;
      for (const k of planung.kinder) woche.kinder[k.id][tag] = kopiereKindTag(woche.kinder[k.id][quelle]);
      for (const p of eltern) woche.eltern[p.id][tag] = JSON.parse(JSON.stringify(woche.eltern[p.id][quelle] || []));
      gruppen = null;
      entwurfGeaendert();
      zeichneTagFelder();
      status.textContent = `${WOCHENTAG_NAMEN[tagIndex()]} gilt jetzt wie ${tagName(quelle)}. Noch nicht gespeichert.`;
      document.getElementById("r-tag-wie")?.focus();
    });
    const tagWie = el("div", { class: "rhythmus-uebernehmen" }, el("label", { for: "r-tag-wie" }, "Dieser Tag wie"), wieTag);
    tagBereich.replaceChildren(tagWie,
      ...kinderFelder,
      ...(elternFelder.length ? [gruppe("Arbeitszeiten", "Leer lassen, wenn an diesem Tag nicht gearbeitet wird.", ...elternFelder)] : []),
      uebertragen);
  }

  const speichern = el("button", { type: "submit", class: "primary" }, "Woche speichern");
  const form = el("form", { class: "einstellungen", novalidate: true, "aria-labelledby": "rhythmus-titel" },
    el("h2", { id: "rhythmus-titel" }, "Woche bearbeiten"),
    feldZeile("Gilt ab", "r-ab", ab, "Ab diesem Tag gilt die neue Woche. Frühere Tage bleiben, wie sie waren."),
    vorlageHinweis, ansicht, meldung, status);
  const leiste = speicherLeiste(speichern, () => { profilEntwurfsliste().delete("rhythmus"); zeichnePlanen(null, "rhythmus").then(() => inhalt.focus({ preventScroll: true })); });
  form.append(leiste);
  form.addEventListener("submit", async (ereignis) => {
    ereignis.preventDefault();
    meldung.textContent = "";
    status.textContent = "";
    // Erst alles prüfen, ohne den Entwurf zu verändern; bereinigt wird nur die Kopie für die Speicheranfrage.
    for (const k of planung.kinder) {
      for (const [t, name] of WOCHENTAGE) {
        const r = woche.kinder[k.id][t];
        if (r.kita && (!r.bringen || !r.abholen)) { zeigeFehlerTag(t, `r-${k.id}-${r.bringen ? "abholen" : "bringen"}`); meldung.textContent = `${k.name}, ${name}: Bitte Bring- und Abholzeit angeben.`; return; }
      }
    }
    for (const p of eltern) {
      for (const [t, name] of WOCHENTAGE) {
        const b = (woche.eltern[p.id][t] || [])[0];
        if (b && (!b.von || !b.bis)) { zeigeFehlerTag(t, `r-${p.id}-${b.von ? "bis" : "von"}`); meldung.textContent = `Arbeitszeit ${p.name}, ${name}: Bitte Beginn und Ende angeben.`; return; }
      }
    }
    const kinderKopie = Object.fromEntries(planung.kinder.map((k) => [k.id, Object.fromEntries(WOCHENTAGE.map(([t]) => {
      const r = woche.kinder[k.id][t];
      return [t, r.kita ? { ...r } : { kita: false }];
    }))]));
    // Während des Schreibens sind alle Felder gesperrt: Es geht keine spätere Eingabe verloren.
    const felder = [...form.querySelectorAll("input, select, button")].filter((f) => !f.disabled);
    for (const f of felder) f.disabled = true;
    speichert = true;
    const sitzung = zustand.sitzung;
    status.textContent = "Wird gespeichert …";
    try {
      await api("/api/wochenrhythmus", { method: "PUT", body: JSON.stringify({ gueltig_ab: ab.value, kinder: kinderKopie, eltern: woche.eltern,
        stand }) });
      if (sitzung === zustand.sitzung) profilEntwurfsliste().delete("rhythmus");
      if (!form.isConnected) return;
      await zeichnePlanen();
      const neuerStatus = document.querySelector("#rhythmus-titel")?.closest("form")?.querySelector(".ok-text");
      if (neuerStatus) { gespeichertMelden(neuerStatus); neuerStatus.textContent = `Gespeichert. Gilt ab ${datumKurz(ab.value)}`; }
    } catch (e) {
      if (e instanceof NichtAngemeldet) return zeigeAnmeldung("Bitte erneut anmelden.");
      status.textContent = "";
      meldung.textContent = e.message;
      if (e.status === 409) {
        // Eingaben bleiben stehen; neu laden erst auf ausdrücklichen Wunsch.
        meldung.append(" ", el("button", { type: "button", class: "ghost klein", onclick: () => { profilEntwurfsliste().delete("rhythmus"); zeichnePlanen(null, "rhythmus"); } }, "Neu laden"));
      }
    } finally {
      speichert = false;
      for (const f of felder) if (f.isConnected) f.disabled = false;
    }
  });
  // Ein Fehler öffnet den betroffenen Tag und holt das fehlende Feld mit Fokus in die Mitte des Fensters (Review PR #30).
  function zeigeFehlerTag(t, feldId) {
    if (!tagOffen || tag !== t) {
      tag = t;
      tagOffen = true;
      gruppen = null;
      zeichneAnsicht();
    }
    const feld = document.getElementById(feldId);
    feld?.scrollIntoView?.({ block: "center" });
    feld?.focus({ preventScroll: true });
  }
  // Schon beim Tippen einer Uhrzeit: Am Handy muss man das Feld nicht erst verlassen, um „Woche speichern“ zu sehen.
  tagBereich.addEventListener("input", (ereignis) => { if (ereignis.target.matches(".zeitfeld")) leiste.hidden = false; });
  tagBereich.addEventListener("change", (ereignis) => { if (!ereignis.target.closest(".rhythmus-uebertragen")) entwurfGeaendert(); });
  zeichneAnsicht();
  entwurfMerken();
  hinweisSetzen(false);
  return el("section", { class: "panel rhythmus" }, form);
}

// ---------- Start ----------
document.querySelector(".profil-symbol").append(icon("profil"));
for (const link of handyNav.querySelectorAll("[data-icon]")) {
  link.replaceChildren(icon(link.dataset.icon), el("span", {}, link.textContent));
}
(async () => {
  // Nach der Löschseite des Service Workers (Ablehnung durch Cloudflare) steht „?anmelden“ in der Adresse: entfernen.
  if (FERNZUGANG && new URLSearchParams(location.search).has("anmelden")) history.replaceState(null, "", location.pathname + location.hash);
  // Offene Abmeldung vom letzten Mal: gleich erneut versuchen. Bis der Server sie bestätigt, bleibt die Ansicht gesperrt.
  if (abmeldungAusstehend()) return abmelden();
  const sitzungsstand = zustand.sitzung;
  await abgelehntPruefen();
  try {
    const sitzung = await api("/api/sitzung");
    if (sitzungsstand !== zustand.sitzung) return;
    abgelehntVergessen();
    angemeldet(sitzung);
  } catch (e) {
    if (sitzungsstand !== zustand.sitzung) return;
    if (e instanceof NichtAngemeldet) zeigeAnmeldung();
    else if (standSitzung()) angemeldet(standSitzung());  // Server nicht erreichbar: letzten Stand zeigen (Sitzung bleibt ungeprüft)
    else inhalt.replaceChildren(el("div", { class: "state fehler", role: "alert" },
      el("p", {}, "Keine Verbindung zum homebase-Server. Stand unbekannt."),
      el("button", { type: "button", class: "primary", onclick: () => location.reload() }, "Erneut versuchen")));
  }
})();

// App-Hülle für den Start ohne Netz (sw.js): nur Oberfläche, nie Daten. Ohne HTTPS gibt es keinen Service Worker.
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => { navigator.serviceWorker.register("/sw.js").catch(() => {}); });
}
