/* Kleine Helfer ohne Zustand: Elemente bauen, Datum, Beträge, Symbole und Statusmarken. */
/* Inhalte aus der API werden immer als Text eingesetzt (nie als HTML). */
export const STATUS_TEXT = {bestellt: "Bestellt", nicht_bestellt: "Nicht bestellt", kein_angebot: "Kein Angebot", unbekannt: "Stand unbekannt", abbestellt: "Abbestellt", nicht_bestellbar: "Noch nicht bestellbar", wird_bestellt: "Wird bestellt", wird_abbestellt: "Wird abbestellt"};
export const STATUS_KURZ = {bestellt: "bestellt", nicht_bestellt: "offen", kein_angebot: "kein Angebot", unbekannt: "unbekannt", abbestellt: "abbestellt", nicht_bestellbar: "noch nicht bestell\u00ADbar", wird_bestellt: "wird bestellt", wird_abbestellt: "wird ab\u00ADbestellt"};  // für die schmalen Felder am Handy; vorgelesen wird immer STATUS_TEXT
export const WOCHENTAGE = [["mo", "Mo"], ["di", "Di"], ["mi", "Mi"], ["do", "Do"], ["fr", "Fr"]];
export const WOCHENTAGE_ALLE = [...WOCHENTAGE, ["sa", "Sa"], ["so", "So"]];  // Kinderformular: ein gespeicherter Sa/So bleibt sichtbar und änderbar
export const KUERZEL_TAG = ["so", "mo", "di", "mi", "do", "fr", "sa"];
export const $ = (sel) => document.querySelector(sel);

/* Eine Arbeit, die immer nur einmal zugleich läuft: Aufrufe währenddessen merkt sie sich und holt sie danach mit einem weiteren Durchgang nach.
   Antwortet ein Durchgang gar nicht mehr, hält er nach einer halben Minute keinen neuen auf. */
const HAENGT_MS = 30000;
export function einzeln(arbeit) {
  let lauf = null;
  return async function starten() {
    if (lauf && Date.now() - lauf.seit < HAENGT_MS) { lauf.nochmal = true; return; }
    const dieser = lauf = {seit: Date.now(), nochmal: false};
    try { await arbeit(); } finally { if (lauf === dieser) lauf = null; }
    if (dieser.nochmal && !lauf) await starten();
  };
}

/* Kürzel eines Kinds für schmale Stellen: der Anfangsbuchstabe, bei gleichem Anfang so viele Buchstaben, bis er eindeutig ist („Ann“, „Ant“).
   Wären das mehr als drei, reichen bei Doppelnamen die Anfänge der Teile („AL“ und „AM“ für Anna-Lena und Anna-Marie). */
export function kurzname(name, namen) {
  const teile = (x) => x.split(/[\s-]+/).map((t) => t.slice(0, 1).toUpperCase()).join("");
  for (let n = 1; n < name.length; n++) {
    if (n === 4 && teile(name).length > 1 && !namen.some((x) => x !== name && teile(x) === teile(name))) return teile(name);
    const anfang = name.slice(0, n).toLowerCase();
    if (!namen.some((x) => x !== name && x.slice(0, n).toLowerCase() === anfang)) return name.slice(0, 1).toUpperCase() + name.slice(1, n);
  }
  return name;
}

export function el(tag, eigenschaften = {}, ...kinder) {
  const knoten = document.createElement(tag);
  for (const [name, wert] of Object.entries(eigenschaften)) {
    if (wert === false || wert == null) continue;
    if (name === "klasse") knoten.className = wert;
    else if (name.startsWith("auf")) knoten.addEventListener(name.slice(3).toLowerCase(), wert);
    else if (name in knoten && name !== "list") knoten[name] = wert;
    else knoten.setAttribute(name, wert === true ? "" : wert);
  }
  for (const kind of kinder.flat()) if (kind != null && kind !== false) knoten.append(kind.nodeType ? kind : document.createTextNode(String(kind)));
  return knoten;
}
export function euro(cent) { return cent == null ? "–" : (cent / 100).toFixed(2).replace(".", ",") + " €"; }

export function datumKurz(iso) {
  const d = new Date(iso + "T12:00:00");
  return d.toLocaleDateString("de-DE", {weekday: "short", day: "2-digit", month: "2-digit"});
}
export function datumKnapp(iso) { return new Date(iso + "T12:00:00").toLocaleDateString("de-DE", {day: "2-digit", month: "2-digit"}); }

export function kalendertage(von, bis) {
  // Ganze Kalendertage zwischen zwei Datumsangaben, unabhängig von der Länge der lokalen Tage (Sommerzeitwechsel).
  return Math.round((Date.UTC(bis.getFullYear(), bis.getMonth(), bis.getDate()) - Date.UTC(von.getFullYear(), von.getMonth(), von.getDate())) / 86400000);
}
export function zeit(iso) { return iso ? new Date(iso).toLocaleString("de-DE", {dateStyle: "short", timeStyle: "short", timeZone: "Europe/Berlin"}) : "–"; }
export function isoPlus(iso, tage) { const [j, m, t] = iso.split("-").map(Number); return new Date(Date.UTC(j, m - 1, t + tage)).toISOString().slice(0, 10); }

export function kalenderwoche(iso) {
  const [j, m, t] = iso.split("-").map(Number);
  const d = new Date(Date.UTC(j, m - 1, t));
  d.setUTCDate(d.getUTCDate() + 4 - (d.getUTCDay() || 7));
  return Math.ceil(((d - Date.UTC(d.getUTCFullYear(), 0, 1)) / 86400000 + 1) / 7);
}

/* Montag der Woche eines Tages. */
export function montagVon(iso) { const d = new Date(iso + "T12:00:00"); return isoPlus(iso, -((d.getDay() + 6) % 7)); }
export function kennung() { return "auftrag-" + Date.now().toString(36) + Math.random().toString(36).slice(2, 8); }

/* Pfade der Symbole (24 × 24, nur Linien). */
export const SYMBOLE = {
  schloss: "M5 11h14v9H5zM8 11V8a4 4 0 0 1 8 0v3", schliessen: "M6 6l12 12M18 6L6 18",
  zurueck: "M15 6l-6 6 6 6", weiter: "M9 6l6 6-6 6", abrufen: "M20 11a8 8 0 1 0-2.3 5.7M20 5v6h-6",
  kalender: "M4 6h16v14H4zM4 10h16M8 3v4M16 3v4", haken: "M5 12.5l4.5 4.5L19 7.5", frage: "M9.5 9a2.5 2.5 0 1 1 3.5 2.3c-.7.3-1 .9-1 1.7M12 17h.01",
  achtung: "M12 5v9M12 18h.01",
  kreis: "M12 5a7 7 0 1 0 0 14a7 7 0 1 0 0-14", strich: "M7 12h10", essen: "M4 3v7a3 3 0 0 0 6 0V3M7 3v18M17 3c-2 2-3 4-3 7s1 3 3 3v8",
  runter: "M6 9l6 6 6-6", regler: "M4 7h9M17 7h3M4 17h3M11 17h9M13 7a2 2 0 1 0 4 0a2 2 0 1 0-4 0M7 17a2 2 0 1 0 4 0a2 2 0 1 0-4 0", uhr: "M12 4a8 8 0 1 0 0 16a8 8 0 1 0 0-16M12 8v4l3 2", hinweis: "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18M12 11v5M12 8h.01",
};
export const STATUS_SYMBOL = {bestellt: "haken", nicht_bestellt: "kreis", unbekannt: "frage", kein_angebot: "strich", abbestellt: "kreis", nicht_bestellbar: "schloss", wird_bestellt: "uhr", wird_abbestellt: "uhr"};

export function symbol(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true"); svg.setAttribute("class", "symbol");
  const pfad = document.createElementNS("http://www.w3.org/2000/svg", "path");
  pfad.setAttribute("d", SYMBOLE[name]);
  svg.append(pfad);
  return svg;
}

export function statusMarke(status) {
  return el("span", {klasse: "status " + status, "data-kurz": STATUS_KURZ[status] || status}, symbol(STATUS_SYMBOL[status] || "kreis"), el("span", {klasse: "status-text"}, STATUS_TEXT[status] || status));
}

export function statusSetzen(knoten, status) {
  knoten.className = "status " + status;
  knoten.dataset.kurz = STATUS_KURZ[status] || status;
  knoten.replaceChildren(symbol(STATUS_SYMBOL[status] || "kreis"), el("span", {klasse: "status-text"}, STATUS_TEXT[status] || status));
}

/* Ob ein Element gerade dargestellt wird (nicht mit display: none). Safari kennt checkVisibility() erst ab 17.4. */
export function dargestellt(knoten) { return !!knoten && knoten.getClientRects().length > 0; }
