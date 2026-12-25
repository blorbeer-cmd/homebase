/* Gewählte Tage und das MensaMax-Konto, zu dem sie gehören. */
import {app, zustand} from "./zustand.js";

export function menueHinweisLoeschen(schluessel) {
  delete zustand.menueVerfallen[schluessel];
  document.querySelectorAll("[data-menue-verfallen]").forEach(p => { if (p.dataset.menueVerfallen === schluessel) p.remove(); });
}

/* Alle Häkchen entfernen, auch die gerade ruhenden (zustand.ruhend). */
export function auswahlLeeren() { zustand.auswahl.clear(); zustand.ruhend.clear(); }
export function kindAbwaehlen(kindId) {
  const andere = (s) => s.split("|")[0] !== kindId;
  zustand.auswahl = new Set([...zustand.auswahl].filter(andere));
  zustand.ruhend = new Map([...zustand.ruhend].filter(([s]) => andere(s)));
}

export function auswahlVerwerfen(kindId) {
  kindAbwaehlen(kindId);
  for (const s of [...Object.keys(zustand.menueTag), ...Object.keys(zustand.menueVerfallen)]) if (s.split("|")[0] === kindId) { delete zustand.menueTag[s]; menueHinweisLoeschen(s); }
  delete zustand.auswahlKonto[kindId];
}

/* Eine Auswahl gehört zu dem MensaMax-Konto, das beim Ankreuzen zugeordnet war. Hat sich die Zuordnung geändert (auch in einem anderen
   Fenster), verfällt sie, bevor sie zur Vorschau geht. Zurück: Namen der Kinder, deren Auswahl verworfen wurde. */
export function auswahlPruefen(kinder, zeitraum = null) {
  const konten = zeitraum?.konten || zustand.auswahlKonto;
  const verworfen = [];
  const mitAuswahl = new Set([...(zeitraum?.auswahl || zustand.auswahl)].map((s) => s.split("|")[0]));
  const vorhanden = new Set(kinder.map((k) => k.id));
  const frueher = Object.fromEntries((zustand.kinder || []).map((k) => [k.id, k.name]));
  for (const id of mitAuswahl) {  // in einem anderen Fenster entfernte Kinder bleiben nie ausgewählt
    if (!vorhanden.has(id)) { auswahlVerwerfen(id); verworfen.push(frueher[id] || id); mitAuswahl.delete(id); }
  }
  for (const id of Object.keys(konten)) if (!mitAuswahl.has(id)) delete konten[id];
  for (const kind of kinder) {
    if (!mitAuswahl.has(kind.id)) continue;
    if (konten[kind.id] === undefined) konten[kind.id] = kind.konto;
    else if (konten[kind.id] !== kind.konto) { auswahlVerwerfen(kind.id); verworfen.push(kind.name); }
  }
  return verworfen;
}

export function auswahlMerken(kind) {
  if (zustand.auswahlKonto[kind.id] === undefined) zustand.auswahlKonto[kind.id] = kind.konto;
}

/* Nach einem Auftrag verfallen nur dessen Tage; später hinzugekommene Markierungen bleiben. */
export function auswahlAbziehen(gewaehlt) {
  zustand.aktionModus = null;  // die Wahl im Menü gilt nur für eine Aktion
  for (const g of gewaehlt) { zustand.auswahl.delete(g.kind + "|" + g.datum); zustand.ruhend.delete(g.kind + "|" + g.datum); delete zustand.menueTag[g.kind + "|" + g.datum]; menueHinweisLoeschen(g.kind + "|" + g.datum); }
}

export function auswahlTage(fest = null) {  // fest: eine beim Start festgehaltene Auswahl (Kopie), sonst die aktuelle
  return [...(fest ? fest.auswahl : zustand.auswahl)].map((s) => { const [kind, datum] = s.split("|"); return {kind, datum}; });
}

/* Wie viele gewählte Tage gerade nicht zu sehen sind (andere Woche, ausgeblendeter Wochentag). */
export function anzahlAusserhalb() {
  const sichtbar = new Set(app.detailtafel ? [...document.querySelectorAll("#wochenkarte [data-zeile]")].map((z) => z.dataset.zeile)
    : [...document.querySelectorAll("[data-quadrat]")].map((q) => q.dataset.quadrat));
  return [...zustand.auswahl].filter((s) => !sichtbar.has(s)).length;
}
