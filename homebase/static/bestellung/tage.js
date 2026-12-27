/* Regeln je Tag für die Anzeige: sichtbar, wählbar, Frist, Menü. Entschieden wird immer auf dem Server. */
import {datumKurz, isoPlus, KUERZEL_TAG, montagVon} from "./grund.js";
import {bereichBis} from "./zeitraum.js";
import {app, austauschbar, heuteIso, zustand} from "./zustand.js";

/* Sichtbar und wählbar ist ein Tag ab heute, an einem gewählten Wochentag des Kindes oder schon bestellt (wie bisher). */
export function tagSichtbar(t) { return t.datum >= heuteIso() && (t.gewaehlt || belegt(t)); }

/* Ein laufender Auftrag bestellt den Tag gerade oder bestellt ihn ab. Der Dienst liefert dafür den Status „unbekannt“ und das Feld „auftrag“; bestellt oder
   abbestellt heißt der Tag erst, wenn MensaMax es bestätigt hat. Bis dahin lässt er sich nicht wählen. */
export function inAuftrag(t) { return !!t && (t.status === "wird_bestellt" || t.status === "wird_abbestellt"); }
/* Der Tag gehört auch ohne Betreuung in die Ansicht. */
export function belegt(t) { return !!t && (t.status === "bestellt" || inAuftrag(t)); }

/* Eine Zeile in der Tafel bekommt auch ein Tag, zu dem die App nur einen Planhinweis hat (z. B. gemeinsamer Schließtag). Wählbar wird er dadurch nicht. */
export function tagInTafel(t) { return tagSichtbar(t) || (!!t.planhinweis && t.datum >= heuteIso()); }

/* Menü je Tag: Die Wahl in der Wochenansicht gilt nur für diesen noch nicht bestellten Tag (Schlüssel „kind|datum“). Anzeige und Preis folgen ihr;
   ohne Wahl gilt das Standardmenü des Kindes. Ein bestellter Tag zeigt das Menü, das MensaMax beim Lesen als bestellt meldet. */
export function gewaehltesMenue(kindId, t) {
  const name = zustand.menueTag[kindId + "|" + t.datum];
  return name && (t.status === "nicht_bestellt" || t.status === "kein_angebot") ? (t.angebote || []).find((a) => a.menue === name) || null : null;
}

/* Fehlt das Standardmenü an einem Tag („Kein Angebot“), bietet MensaMax aber andere an, macht die Wahl eines davon den Tag bestellbar. */
export function statusEff(kindId, t) { return t.status === "kein_angebot" && gewaehltesMenue(kindId, t) ? "nicht_bestellt" : t.status; }

export function tagAnzeige(kindId, t) {
  const a = gewaehltesMenue(kindId, t);
  if (a) return {gericht: a.gericht || "", preis_cent: a.preis_cent, menue: a.menue};
  return {gericht: t.keine_ausgabe || t.gericht || "", preis_cent: t.preis_cent, menue: null};
}

/* Das bestellte Menü nur nennen, wenn es vom Standardmenü des Kindes abweicht (sonst wäre es überall dieselbe Wiederholung). */
export function bestelltesMenue(kind, t) {
  return t.status === "bestellt" && t.bestellt_menue && t.bestellt_menue !== menueDe(kind.id) ? t.bestellt_menue : "";
}

export function menueWaehlbar(kind, t) {
  if (!app.menuewahl || !tagSichtbar(t) || t.frist_bestellen_vorbei) return false;
  const n = (t.angebote || []).length;
  return t.status === "kein_angebot" ? n > 0 : t.status === "nicht_bestellt" && n > 1;
}

/* Menüzeile, aus der ein Kind bestellt wird (Standardmenü des Kindes oder das aus den Einstellungen). */
export function menueDe(kindId) { const k = zustand.uebersicht && zustand.uebersicht.kinder.find((x) => x.id === kindId); return k ? k.menue : null; }

/* Was ein Häkchen an einem Tag bewirkt. Einen ungelesenen Tag liest der Dienst zuerst und bestellt ihn dann. */
const richtung = (status) => status === "bestellt" ? "abbestellen" : "bestellen";

/* Ein Häkchen gilt für die Aktion, die der Tag beim Ankreuzen angeboten hat. Bedeutet es nach einem neuen Stand die Gegenaktion (woanders bestellt oder
   abbestellt, unklarer Ausgang), entfällt es: Aus „bestellen“ wird nie von selbst „abbestellen“ und umgekehrt. Verglichen wird mit dem Stand davor
   (zustand.preise), deshalb läuft das vor dessen Aktualisierung.
   Während ein Auftrag den Tag bearbeitet, ruht das Häkchen. Hat er dort nichts erreicht (abgebrochen, nicht gesendet), ist der Tag danach wieder gewählt. */
function haekchenFolgen(kind, t) {
  const s = kind.id + "|" + t.datum;
  if (inAuftrag(t)) {
    if (zustand.auswahl.delete(s)) zustand.ruhend.set(s, {status: t.status, konto: zustand.auswahlKonto[kind.id] ?? kind.konto});  // das Konto beim Ankreuzen
    return;
  }
  const neu = richtung(statusEff(kind.id, t)), r = zustand.ruhend.get(s);
  if (!r) {
    const vorher = zustand.preise[s];
    if (vorher && zustand.auswahl.has(s) && richtung(vorher.status) !== neu) zustand.auswahl.delete(s);
    return;
  }
  zustand.ruhend.delete(s);
  if (neu !== (r.status === "wird_bestellt" ? "bestellen" : "abbestellen")) { delete zustand.menueTag[s]; return; }
  if (r.konto !== kind.konto || !kindAktiv(kind.id) || !waehlbar(t, kind)) return;
  zustand.auswahl.add(s);
  if (zustand.auswahlKonto[kind.id] === undefined) zustand.auswahlKonto[kind.id] = kind.konto;
}

export function preiseMerken(kinder) {
  zustand.preise = zustand.preise || {};
  for (const k of kinder) for (const t of k.tage) {
    const s = k.id + "|" + t.datum;
    haekchenFolgen(k, t);
    if (s in zustand.menueTag && !inAuftrag(t) && !gewaehltesMenue(k.id, t)) {
      // Das gewählte Menü gibt es nicht mehr (anderer Abruf, Tag inzwischen bestellt): Wahl und Häkchen entfallen, und der Grund steht in der Woche –
      // sonst würde eine gesammelte Bestellung still das Standardmenü bestellen.
      zustand.menueVerfallen[s] = `${k.name}, ${datumKurz(t.datum)}: „${zustand.menueTag[s]}“ ist nicht mehr bestellbar (${["nicht_bestellt", "kein_angebot"].includes(t.status) ? "wird nicht mehr angeboten" : "der Tag hat sich geändert"}). Der Tag ist abgewählt.`;
      delete zustand.menueTag[s];
      zustand.auswahl.delete(s);
    }
    zustand.preise[s] = {preis: tagAnzeige(k.id, t).preis_cent, status: statusEff(k.id, t), lesbar: ungelesenBestellbar(t), frist: !!t.frist_bestellen_vorbei, keine_ausgabe: t.keine_ausgabe || null};
  }
}
export function kindAktiv(kindId) { return !zustand.kinderAus.has(kindId); }

/* Ausgeblendet ist ein Tag durch einen abgewählten Wochentag oder durch einen eigenen Zeitraum, der ihn nicht enthält. */
export function wochentagAus(datum) {
  return zustand.wochentageAus.has(KUERZEL_TAG[new Date(datum + "T12:00:00").getDay()]) || (!!zustand.eigen && (datum < zustand.eigen.von || datum > zustand.eigen.bis));
}

/* Ein abgewählter Wochentag (Chip „Mo“ … „Fr“) gilt auch in der Übersicht: Seine Tage lassen sich dort nicht wählen, weder einzeln noch über den Buchstaben des Kindes.
   Der eigene Zeitraum zählt hier nicht, die Übersicht zeigt gerade die Wochen außerhalb davon. */
export function wochentagChipAus(datum) { return zustand.wochentageAus.has(KUERZEL_TAG[new Date(datum + "T12:00:00").getDay()]); }

/* Tage hinter der Grenze von MensaMax (laufende Woche plus zwölf Wochen) und Tage einer Woche, die das Portal heute als „nicht verfügbar“ meldet, sind weder
   unbekannt noch lesbar, sondern „Noch nicht bestellbar“. Die Ansicht rechnet das beim Laden um (der Dienst liefert dafür „unbekannt“). */
export function uebersichtNormalisieren(u) {
  const grenze = zustand.status && zustand.status.abrufbar_bis;
  for (const k of u.kinder) for (const t of k.tage) {
    if (t.status === "unbekannt" && t.auftrag) { t.status = t.auftrag === "abbestellen" ? "wird_abbestellt" : "wird_bestellt"; continue; }
    if (t.status === "unbekannt" && (t.portal_fehlt || (grenze && montagVon(t.datum) > grenze))) t.status = "nicht_bestellbar";
  }
  return u;
}

/* Ein Tag ohne gültigen Stand, den MensaMax zeigen kann (noch nicht gelesen, zuletzt nicht lesbar oder zu alt): Er lässt sich direkt bestellen,
   der Dienst liest ihn dann zuerst. Nicht dazu gehören Tage hinter der Grenze von MensaMax (laufende Woche plus zwölf Wochen), Tage, die das Portal
   nicht anbietet, und Tage nach Ablauf der Bestellfrist: Dort bliebe das Lesen vergeblich. */
export function ungelesenBestellbar(t) {
  const grenze = zustand.status && zustand.status.abrufbar_bis;
  return !!t && t.status === "unbekannt" && !t.portal_fehlt && !t.frist_bestellen_vorbei && !!grenze && t.datum >= heuteIso() && montagVon(t.datum) <= grenze;
}

/* Ob ein gewählter Tag beim Bestellen noch gelesen werden kann. Auch für gewählte Tage, die inzwischen außerhalb des geladenen Zwölf-Wochen-Fensters liegen:
   Dann gilt, was beim Laden gemerkt wurde (zustand.preise), sonst fielen sie still aus Leiste und Vorschau. */
export function ungelesenLesbar(schluessel) {
  const t = tagZu(schluessel);
  if (t) return ungelesenBestellbar(t);
  const p = (zustand.preise || {})[schluessel];
  return !!p && p.status === "unbekannt" && p.lesbar === true;
}

/* Der Tag zu einem Auswahlschlüssel „kind|datum“ aus dem aktuellen Stand. */
export function tagZu(schluessel) {
  const [id, datum] = schluessel.split("|");
  const k = ((zustand.uebersicht || {}).kinder || []).find((x) => x.id === id);
  return k ? k.tage.find((x) => x.datum === datum) || null : null;
}

/* Anhaken lässt sich ein Tag nur, wenn eine Aktion möglich ist: bestellen (noch nicht bestellt, oder noch nicht gelesen) oder abbestellen (bestellt), jeweils vor Ablauf der Frist. */
export function waehlbar(t, kind) {
  if (!t || !tagSichtbar(t)) return false;
  const status = kind ? statusEff(kind.id, t) : t.status;
  if (status === "nicht_bestellt") return !t.frist_bestellen_vorbei;
  if (status === "bestellt") return !t.frist_abbestellen_vorbei;
  if (status === "unbekannt" && !!kind && ungelesenBestellbar(t)) return true;
  return status === "unbekannt" && !!kind && zustand.auswahl.has(kind.id + "|" + t.datum);  // noch nicht gelesene Woche (Im Voraus): gewählte Tage lassen sich einzeln abwählen
}
export function fristVorbei(t) { return (t.status === "nicht_bestellt" && t.frist_bestellen_vorbei) || (t.status === "bestellt" && t.frist_abbestellen_vorbei); }

/* Welche Tage der Zeitraum zeigt: sichtbare Tage und Tage mit Planhinweis der nicht ausgeblendeten Wochentage. */
export function tageImBereich(kinder, montag) {
  const alle = Array.from({length: 7 * zustand.spanne}, (_, i) => isoPlus(montag, i));
  return alle.filter((d) => !wochentagAus(d) && kinder.some((k) => { const t = k.tage.find((x) => x.datum === d); return t && tagInTafel(t); }));
}

/* Wählbare Tage des angezeigten Zeitraums mit dem gewünschten Status, nur für die gewählten Kinder und Wochentage: [{kind, schluessel}]. */
export function wochenTage(status) {
  const u = zustand.uebersicht;
  if (!u || !zustand.von) return [];
  const bis = bereichBis(zustand.von);
  return u.kinder.filter((k) => kindAktiv(k.id)).flatMap((k) => k.tage.filter((t) => t.datum >= zustand.von && t.datum <= bis && !wochentagAus(t.datum) && waehlbar(t, k) && statusEff(k.id, t) === status)  // statusEff: ein Tag ohne Standardangebot mit gewähltem Menü gilt als offen
    .map((t) => ({kind: k, schluessel: k.id + "|" + t.datum})));
}
Object.assign(austauschbar, {wochenTage});
