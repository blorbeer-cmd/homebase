/* MensaMax abrufen: Stand anzeigen, Knöpfe sperren, Abruf starten. */
import {statusZeilenAktualisieren, vonSelbstNeuLaden, zeilenUnbekannt} from "./ansicht.js";
import {$, el, isoPlus, kalendertage, montagVon, zeit} from "./grund.js";
import {bereichBis, fensterVon} from "./zeitraum.js";
import {app, heuteIso, zustand} from "./zustand.js";

/* Der sichtbare Abrufstand folgt dem Dienst, auch wenn ein anderes Fenster den Abruf gestartet hat (das startende Fenster schreibt ihn selbst). */
export function abrufstandZeigen(abruf) {
  if (!zustand.abrufLokal && !bestellungLiest()) standSchreiben(abrufstandText(abruf), abrufstandKurz(abruf));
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
  const warten = async () => {
    const s = await app.api("GET", "abruf");
    if (!(teil && s.daten.zustand === "laeuft")) standSchreiben(abrufText(s.daten) + (teil ? ` (nur ${wochen} von ${zustand.wochen} angezeigten Wochen)` : ""), abrufstandKurz(s.daten));
    if (s.daten.zustand === "laeuft") { setTimeout(warten, 1500); return; }
    zustand.abrufLokal = false;
    sperren(false);
    await app.statusLaden();
    if (app.sichtbar() && !$("#fenster").open) vonSelbstNeuLaden();
  };
  warten();
}
