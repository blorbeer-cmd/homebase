/* MensaMax abrufen: Stand anzeigen, Knöpfe sperren, Abruf starten. */
import {statusZeilenAktualisieren, vonSelbstNeuLaden, zeilenUnbekannt} from "./ansicht.js";
import {$, isoPlus, kalendertage, montagVon} from "./grund.js";
import {bereichBis, fensterVon} from "./zeitraum.js";
import {app, heuteIso, zustand} from "./zustand.js";

/* Der sichtbare Abrufstand folgt dem Dienst, auch wenn ein anderes Fenster den Abruf gestartet hat (das startende Fenster schreibt ihn selbst). */
export function abrufstandZeigen(abruf) {
  if (!zustand.abrufLokal) {
    const e = $("#abrufstand");
    if (e) e.textContent = abrufstandText(abruf);
  }
  abrufSperreAnwenden();
}

/* Text der Abrufzeile. Der Grund eines abgelehnten Starts bleibt stehen, bis ein neuer Abruf startet (hier oder in einem anderen Fenster);
   eine Statusabfrage ersetzt ihn nie durch den bisherigen Stand (Review PR #39). */
export function abrufstandText(abruf) {
  if (abruf && abruf.zustand === "laeuft") { zustand.abrufAbgelehnt = null; return abrufText(abruf); }
  return zustand.abrufAbgelehnt || abrufText(abruf) + (zustand.abrufTeil || "");
}

/* Läuft ein Abruf (in diesem oder einem anderen Fenster, auch vom gekoppelten Handy), sind alle Wege zum Abruf gesperrt: der Knopf oben, „12 Wochen abrufen“
   und „Jetzt nachsehen“. Der Dienst lehnt einen zweiten Abruf sonst mit HTTP 409 ab. Gilt auch nach dem Neuaufbau der Ansicht. */
export function abrufLaeuft() { return !!zustand.abrufLokal || !!(zustand.status && zustand.status.abruf && zustand.status.abruf.zustand === "laeuft"); }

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
  if (zustand.abrufLokal) return;  // dieses Fenster startet oder liest schon: nie ein zweiter Start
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
  if (leer) { zustand.abrufLokal = false; sperren(false); zustand.abrufAbgelehnt = "Dieser Zeitraum liegt außerhalb der abrufbaren Wochen."; $("#abrufstand").textContent = zustand.abrufAbgelehnt; return; }  // nie eine Anfrage für null oder negative Wochen, nie für unsichtbare Wochen allein
  const teil = alle && wochen < zustand.wochen;
  zustand.abrufTeil = teil ? ` (nur ${wochen} von ${zustand.wochen} angezeigten Wochen)` : "";  // bleibt nach dem Neuaufbau der Ansicht sichtbar
  const r = await app.api("POST", "abruf", {datum, wochen});
  const zeigen = (text) => { const e = $("#abrufstand"); if (e) e.textContent = text; };  // die Ansicht kann inzwischen gewechselt haben
  if (!r.ok) {
    zustand.abrufLokal = false;  // abgelehnter Start: die Sperre richtet sich wieder nach dem Stand des Dienstes
    zustand.abrufAbgelehnt = r.daten.fehler;  // bleibt bis zum nächsten Start sichtbar, auch nach Statusabfragen
    zeigen(r.daten.fehler); sperren(false);
    // Ein abgelehnter Start kann den Abrufstand entwertet haben: Zeilen sofort neu lesen.
    if (!await app.statusLaden()) { zeilenUnbekannt(); return; }  // ohne gültigen Status keine alten Zeilen stehen lassen
    if ($("#wochenkarte")) await statusZeilenAktualisieren();
    return;
  }
  if (teil) zeigen(`Es werden nur ${wochen} von ${zustand.wochen} angezeigten Wochen gelesen (vergangene Wochen und Wochen weiter voraus sind bei MensaMax nicht abrufbar).`);
  zustand.abrufLokal = true;  // dieses Fenster schreibt den Abrufstand selbst, bis der Abruf endet
  const warten = async () => {
    const s = await app.api("GET", "abruf");
    if (!(teil && s.daten.zustand === "laeuft")) zeigen(abrufText(s.daten) + (teil ? ` (nur ${wochen} von ${zustand.wochen} angezeigten Wochen)` : ""));
    if (s.daten.zustand === "laeuft") { setTimeout(warten, 1500); return; }
    zustand.abrufLokal = false;
    sperren(false);
    await app.statusLaden();
    if (app.sichtbar() && !$("#fenster").open) vonSelbstNeuLaden();
  };
  warten();
}
