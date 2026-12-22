/* Zwölf-Wochen-Übersicht mit Quadraten je Kind und Tag und die Liste „Zu erledigen“. */
import {abrufen, abrufGesperrt} from "./abruf.js";
import {auswahlMerken, menueHinweisLoeschen} from "./auswahl.js";
import {datumKnapp, datumKurz, el, euro, isoPlus, kalendertage, kalenderwoche, montagVon, STATUS_TEXT, symbol} from "./grund.js";
import {kontoAuswahl} from "./guthaben.js";
import {auswahlAktualisieren} from "./leiste.js";
import {kindAktiv, tagSichtbar, ungelesenBestellbar, waehlbar, wochentagAus, wochentagChipAus} from "./tage.js";
import {bereichBis, wocheSetzen} from "./zeitraum.js";
import {app, heuteIso, wochenName, zustand} from "./zustand.js";

/* Ein Quadrat je Tag und Kind in der Übersicht: Status als Symbol und Text (Tooltip), nie nur als Farbe. */
export function quadratStatus(t) {
  const status = !t || (!t.gewaehlt && t.status !== "bestellt") || t.status === "kein_angebot" ? "kein" : t.status;
  return [status, status === "kein" ? (t && t.status === "kein_angebot" ? "Kein Angebot" : `Kein ${app.tag}`) : STATUS_TEXT[status]];
}

/* Die Tage eines Wochenblocks: Montag bis Freitag, dazu Samstag oder Sonntag, wenn mindestens ein Kind dann Betreuung oder ein bestelltes Essen hat
   (dieselbe Regel wie in der Tafel). Quadrate, Wochenwahl, zugänglicher Name und Legende nutzen alle diese Liste. */
export function blockTage(kinder, montag) {
  return [0, 1, 2, 3, 4, 5, 6].map((d) => isoPlus(montag, d))
    .filter((datum, d) => d < 5 || kinder.some((k) => k.tage.some((t) => t.datum === datum && (t.gewaehlt || t.status === "bestellt"))));
}

/* Zugänglicher Name eines Wochenblocks: Woche und je Kind die Zahl der Tage je Status als Text (die Quadrate selbst sind nur Zeichen).
   Bestellte Tage nennen ihr Menü mit dem Wochentag („Bestellt 2 (Montag Allergikeressen, Dienstag Tagesessen Kita)“): Kind, Tag und Menü gehören zusammen. */
export function wochenblockName(m, kinder, tage = blockTage(kinder || [], m)) {
  const kopf = `${wochenName(m)}, ${datumKnapp(m)} bis ${datumKnapp(tage.at(-1))}`;
  if (!kinder) return `${kopf}: Stand unbekannt. Anzeigen`;  // ohne gültigen Stand keine Zahlen
  const je = kinder.map((k) => {
    const zahlen = {}, menues = [];
    for (const datum of tage) {
      const t = k.tage.find((x) => x.datum === datum), [status, text] = quadratStatus(t);
      if (status === "kein") continue;
      zahlen[text] = (zahlen[text] || 0) + 1;
      const menue = status === "bestellt" ? bestellteMenueName(k, t) : "";
      if (menue) menues.push(`${new Date(datum + "T12:00:00").toLocaleDateString("de-DE", {weekday: "long"})} ${menue}`);
    }
    const teile = Object.entries(zahlen).map(([text, n]) => `${text} ${n}` + (text === STATUS_TEXT.bestellt && menues.length ? ` (${menues.join(", ")})` : ""));
    return `${k.name}: ${teile.length ? teile.join(", ") : `kein ${app.tag}`}`;
  });
  return `${kopf}: ${je.join("; ")}. Anzeigen`;
}

/* Kürzel der Menüs in den Quadraten der Übersicht; ein unbekanntes Menü zeigt seine ersten zwei Buchstaben (die Legende nennt den ganzen Namen). */
export const MENUE_KUERZEL = {"Tagesessen Kita": "K", "Tagesessen Krippe": "Kr", "Vegetarische Alternative": "V", "Allergikeressen": "Al", "Glutenfreies Menü": "G"};
export function menueKuerzel(name) { return MENUE_KUERZEL[name] || (name ? name.trim().slice(0, 2) : "?"); }

/* Das bestellte Menü eines Tages: was MensaMax als bestellt meldet, sonst das Standardmenü des Kindes. */
export function bestellteMenueName(kind, t) { return (t && t.bestellt_menue) || (kind && kind.menue) || ""; }
export function quadratWaehlbar(kind, t) { return !!t && !!kind.id && kindAktiv(kind.id) && !wochentagChipAus(t.datum) && waehlbar(t, kind); }

/* Klick auf ein Quadrat der Übersicht: Tag dieses Kindes an- oder abwählen. Dieselben Regeln wie beim Kästchen in der Tafel: nicht ohne gültigen Stand, nur wählbare Tage. */
export function quadratUmschalten(kindId, datum) {
  if (zustand.unbekannt || zustand.laedt) return;
  const kind = ((zustand.uebersicht || {}).kinder || []).find((k) => k.id === kindId), t = kind && kind.tage.find((x) => x.datum === datum);
  if (!kind || !quadratWaehlbar(kind, t)) return;
  const schluessel = kindId + "|" + datum;
  if (zustand.auswahl.has(schluessel)) zustand.auswahl.delete(schluessel);
  else { zustand.auswahl.add(schluessel); auswahlMerken(kind); menueHinweisLoeschen(schluessel); }
  auswahlAktualisieren({bewegt: true});
}

/* Klick auf den Buchstaben eines Kindes in einem Wochenblock: alle wählbaren Tage dieser Woche für das Kind; sind alle schon gewählt, werden sie abgewählt. */
export function kindWocheUmschalten(kindId, montag) {
  if (zustand.unbekannt || zustand.laedt) return;
  const kind = ((zustand.uebersicht || {}).kinder || []).find((k) => k.id === kindId);
  if (!kind) return;
  const tage = blockTage(zustand.uebersicht.kinder, montag).filter((d) => quadratWaehlbar(kind, kind.tage.find((x) => x.datum === d)));
  if (!tage.length) return;
  const alle = tage.every((d) => zustand.auswahl.has(kindId + "|" + d));
  for (const d of tage) {
    const schluessel = kindId + "|" + d;
    if (alle) { zustand.auswahl.delete(schluessel); continue; }
    zustand.auswahl.add(schluessel); auswahlMerken(kind); menueHinweisLoeschen(schluessel);
  }
  auswahlAktualisieren({bewegt: true});
}

/* Zustand der Wochenwahl eines Kindes (Buchstabe im Kopf des Blocks): gedrückt, wenn alle wählbaren Tage gewählt sind, „mixed“ bei Teilauswahl,
   gesperrt ohne wählbaren Tag (wie die Gruppenkästchen in der Tafel). */
export function wochenwahlSetzen(knopf, kinder) {
  const kind = kinder.find((k) => k.id === knopf.dataset.kind);
  const tage = kind && !zustand.unbekannt ? blockTage(kinder, knopf.dataset.woche).filter((d) => quadratWaehlbar(kind, kind.tage.find((x) => x.datum === d))) : [];
  const gewaehlt = tage.filter((d) => zustand.auswahl.has(kind.id + "|" + d)).length;
  knopf.setAttribute("aria-pressed", !tage.length || !gewaehlt ? "false" : gewaehlt === tage.length ? "true" : "mixed");
  knopf.setAttribute("aria-disabled", tage.length ? "false" : "true");
  knopf.tabIndex = tage.length ? 0 : -1;  // gesperrte Knöpfe bleiben aus der Tab-Reihenfolge (Name und Zustand bleiben für den Vorleser)
  knopf.classList.toggle("starr", !tage.length);
}

export function quadratSetzen(knoten, kind, t, datum) {
  const [status, text] = quadratStatus(t);
  const menue = status === "bestellt" ? bestellteMenueName(kind, t) : "";
  knoten.className = "sq " + status + (datum < heuteIso() ? " vorbei" : "") + (datum === heuteIso() ? " heute" : "") + ([0, 6].includes(new Date(datum + "T12:00:00").getDay()) ? " wochenende" : "") + (zustand.auswahl.has(kind.id + "|" + datum) ? " gewaehlt" : "");
  knoten.title = `${kind.name}, ${datumKurz(datum)}: ${text}` + (menue ? " – " + menue : "");
  if (knoten.tagName === "BUTTON") {  // Quadrat der Übersicht: wählt den Tag an oder ab, wenn das möglich ist (wie das Kästchen in der Tafel)
    const waehlbarJetzt = quadratWaehlbar(kind, t);
    knoten.classList.toggle("starr", !waehlbarJetzt);
    knoten.setAttribute("aria-disabled", waehlbarJetzt ? "false" : "true");
    knoten.tabIndex = waehlbarJetzt ? 0 : -1;  // nicht wählbare Quadrate verlängern die Tastaturnavigation nicht
    knoten.setAttribute("aria-pressed", zustand.auswahl.has(kind.id + "|" + datum) ? "true" : "false");
    knoten.setAttribute("aria-label", knoten.title + (waehlbarJetzt ? "" : " (nicht wählbar)"));
  }
  knoten.replaceChildren(...(status === "bestellt" ? [menue ? el("span", {klasse: "menue-kuerzel"}, menueKuerzel(menue)) : symbol("haken")] : status === "unbekannt" ? [symbol("frage")] : status === "nicht_bestellbar" ? [symbol("schloss")] : status === "kein" ? [symbol("strich")] : []));
}

/* Die Menüs, die in der Übersicht als bestellt vorkommen (für die Legende), in fester Reihenfolge: genau die Quadrate, die die Wochenblöcke zeichnen
   (auch bestellte Tage vor heute). */
export function uebersichtMenues(u) {
  const namen = new Set();
  for (const k of u.kinder) {
    const nachDatum = new Map(k.tage.map((t) => [t.datum, t]));
    for (let w = 0; w < u.wochen; w += 1) for (const datum of blockTage(u.kinder, isoPlus(u.von, 7 * w))) {
      const t = nachDatum.get(datum);
      if (quadratStatus(t)[0] === "bestellt") { const m = bestellteMenueName(k, t); if (m) namen.add(m); }
    }
  }
  return [...namen].sort();
}

/* Überblick über zwölf Wochen: je Woche ein Block mit einem Quadrat je Kind und Tag. Bestellte Tage zeigen das Kürzel des Menüs, ein Klick auf einen Block
   zeigt die Woche (der angezeigte Zeitraum ist hervorgehoben). */
export function uebersichtLeiste(u, aktiv) {
  const bloecke = [];
  for (let w = 0; w < u.wochen; w += 1) {
    const m = isoPlus(u.von, 7 * w), tage = blockTage(u.kinder, m), ende = datumKnapp(tage.at(-1));
    // Zeilen: ein Kürzel nur zur Orientierung, dahinter die Quadrate (Knöpfe: Tag dieses Kindes an- oder abwählen).
    const wochenwahl = [];
    const zeilen = u.kinder.map((k, i) => el("div", {klasse: "quadrate" + (tage.length > 5 ? " mit-wochenende" : "")}, (() => {
      // Der Buchstabe vor den Kästchen wählt oder löscht die ganze Woche dieses Kindes.
      const w = el("button", {klasse: "wochenwahl", type: "button", "data-kind": k.id, "data-woche": m, "aria-label": `${k.name}: Tage der KW ${kalenderwoche(m)} wählen oder abwählen`, title: `${k.name}: ganze Woche wählen`,
        onclick: () => kindWocheUmschalten(k.id, m)}, el("span", {klasse: "kuerzel klein farbe-" + (i % 4), "aria-hidden": "true"}, k.name.slice(0, 1).toUpperCase()));
      wochenwahl.push(w); return w; })(),
      ...((quadrate) => [quadrate.slice(0, 5), tage.length > 5 ? el("div", {klasse: "wochenend-tage"}, quadrate.slice(5)) : null])(tage.map((datum) => { const q = el("button", {type: "button", "data-quadrat": k.id + "|" + datum, onclick: () => quadratUmschalten(k.id, datum)});
        quadratSetzen(q, k, k.tage.find((t) => t.datum === datum), datum); return q; }))));
    for (const knopf of wochenwahl) wochenwahlSetzen(knopf, u.kinder);
    const imZeitraum = m >= aktiv && m <= bereichBis(aktiv);  // alle Wochen des angezeigten Zeitraums sind hervorgehoben
    // Der Kopf (KW und Datum) wechselt zur Woche, die Quadrate wählen Tage an oder ab, der Buchstabe vor den Quadraten die ganze Woche eines Kindes.
    bloecke.push(el("div", {klasse: "wochenblock" + (imZeitraum ? " zeigt" : ""), role: "group", "aria-label": `${wochenName(m)}, ${datumKnapp(m)} bis ${ende}`},
      el("div", {klasse: "block-kopfzeile"},
        el("button", {klasse: "block-kopf" + (imZeitraum ? " zeigt" : ""), type: "button", "data-montag": m, "data-tage": tage.join("|"), "aria-current": imZeitraum ? "true" : null,
          "aria-label": wochenblockName(m, zustand.unbekannt ? null : u.kinder, tage), onclick: () => wocheSetzen(m)},
          el("strong", {}, "KW " + kalenderwoche(m)), el("span", {klasse: "muted small"}, `${datumKnapp(m)}–${ende}`))),
      el("div", {klasse: "block-zeilen"}, zeilen)));
  }
  const menues = uebersichtMenues(u);
  const legendenQuadrat = (kind, t) => { const q = el("span", {"aria-hidden": "true"}); quadratSetzen(q, kind, t, "2100-01-01"); q.removeAttribute("title"); return q; };
  const legende = [
    ...menues.map((name) => el("span", {klasse: "legenden-punkt", "data-menue-legende": name}, legendenQuadrat({id: "", name: "", menue: name}, {status: "bestellt", gewaehlt: true, bestellt_menue: name}), "Bestellt: " + name)),
    ...(menues.length ? [] : [el("span", {klasse: "legenden-punkt"}, legendenQuadrat({id: "", name: ""}, {status: "bestellt", gewaehlt: true}), "Bestellt")]),
    ...[["nicht_bestellt", "Nicht bestellt"], ["unbekannt", "Stand unbekannt"], ...(u.kinder.some((k) => k.tage.some((t) => t.status === "nicht_bestellbar")) ? [["nicht_bestellbar", "Noch nicht bestellbar"]] : []), ["kein", `Kein ${app.tag}`]].map(([status, text]) =>
      el("span", {klasse: "legenden-punkt"}, legendenQuadrat({id: "", name: ""}, status === "kein" ? null : {status, gewaehlt: true}), text))];
  return el("section", {klasse: "ueberblick", "aria-labelledby": "ueberblick-titel"},
    el("div", {klasse: "ueberblick-kopf"}, el("h2", {id: "ueberblick-titel"}, `Nächste ${u.wochen} Wochen`),
      el("button", {klasse: "knopf", type: "button", id: "abrufen-alle", title: `MensaMax für alle ${u.wochen} Wochen abrufen (dauert länger)`, onclick: () => abrufen(true)}, `${u.wochen} Wochen abrufen`)),
    el("div", {klasse: "karte"}, el("div", {klasse: "wochenbloecke", "data-menues": menues.join("|")}, bloecke), el("div", {klasse: "legende small muted"}, legende)));
}

/* „Zu erledigen“: nur, was Aufmerksamkeit braucht (unklarer Stand, zu wenig Guthaben). Das Bestellen selbst geht über die Leiste unten. */
export function aufgabenListe(u) {
  const unbekannt = [], nichtLesbar = [];
  // Nur der angezeigte Zeitraum: Tage, die MensaMax noch nicht zeigt (hinter der Grenze oder vom Portal nicht angeboten), bleiben „Stand unbekannt“,
  // bekommen aber nur einen Hinweis ohne „Jetzt nachsehen“ (der Abruf bliebe vergeblich).
  const grenze = zustand.status && zustand.status.abrufbar_bis, sichtbarBis = zustand.von ? bereichBis(zustand.von) : null;
  for (const k of u.kinder) for (const t of k.tage) {
    if (!(tagSichtbar(t) && !wochentagAus(t.datum) && (t.status === "unbekannt" || t.status === "nicht_bestellbar") && (!zustand.von || (t.datum >= zustand.von && t.datum <= sichtbarBis)))) continue;
    if (ungelesenBestellbar(t)) continue;  // wird beim Bestellen gelesen: keine Aufgabe, die Zahlen der Leiste nennen ihn mit „?“
    (t.status === "nicht_bestellbar" ? nichtLesbar : unbekannt).push({kind: k, t});
  }
  const zeilen = [];
  const zeile = (art, titel, text, ...knoepfe) => el("div", {klasse: "aufgabe"}, el("span", {klasse: "aufgabe-symbol " + art}, symbol(art === "frage" ? "frage" : "hinweis")),
    el("div", {klasse: "aufgabe-text"}, el("strong", {}, titel), text ? el("span", {klasse: "muted small"}, text) : null), el("div", {klasse: "aufgabe-knoepfe"}, knoepfe));
  if (unbekannt.length) {
    zeilen.push(zeile("frage", `${unbekannt.length} ${unbekannt.length === 1 ? "Tag" : "Tage"} mit Stand unbekannt`,
      unbekannt.slice(0, 3).map((o) => `${o.kind.name} ${datumKurz(o.t.datum)}`).join(", ") + (unbekannt.length > 3 ? " …" : ""),
      el("button", {klasse: "knopf", type: "button", "data-abrufen": "1", disabled: abrufGesperrt(), onclick: () => abrufen()}, "Jetzt nachsehen")));
  }
  if (nichtLesbar.length) {
    // Ab wann MensaMax die früheste dieser Wochen zeigt: Die Grenze rückt mit jeder Woche um eine Woche vor.
    const spaeter = nichtLesbar.filter((o) => grenze && montagVon(o.t.datum) > grenze).map((o) => montagVon(o.t.datum)).sort()[0];
    const ab = spaeter ? isoPlus(spaeter, -kalendertage(new Date(montagVon(heuteIso()) + "T12:00:00"), new Date(grenze + "T12:00:00"))) : null;
    zeilen.push(zeile("hinweis", `${nichtLesbar.length} ${nichtLesbar.length === 1 ? "Tag" : "Tage"} noch nicht bestellbar`,
      "MensaMax zeigt " + (nichtLesbar.length === 1 ? "diesen Tag" : "diese Tage") + " noch nicht" + (ab ? ` · bestellbar ab ${datumKurz(ab)}` : "")));
  }
  for (const k of u.kinder) {
    // Nur die Tage zählen, die jetzt zum Bestellen gewählt sind: das Guthaben muss erst reichen, wenn wirklich bestellt wird.
    if (zustand.aktionEff === "abbestellen") continue;
    const auswahl = kontoAuswahl([...zustand.auswahl].filter(s => s.startsWith(k.id + "|")), zustand.aktionEff);
    if (k.guthaben_cent == null || !auswahl.bestellungen || auswahl.erstattung == null) continue;
    const verfuegbar = k.guthaben_cent + auswahl.erstattung;
    if (verfuegbar < auswahl.kosten) {
      const zusatz = auswahl.erstattung ? "Nach Abbestellung voraussichtlich " : "";
      zeilen.push(zeile("hinweis", `Guthaben von ${k.name} reicht nicht für die Auswahl`, `${zusatz}${euro(verfuegbar)} für ${auswahl.cent == null ? "mindestens " : ""}${euro(auswahl.kosten)} · Aufladen geht nur in MensaMax`));
    }
  }
  if (!zeilen.length) return el("section", {klasse: "aufgaben leer", "aria-label": "Zu erledigen", hidden: true});
  return el("section", {klasse: "aufgaben", "aria-labelledby": "aufgaben-titel"}, el("h2", {id: "aufgaben-titel", klasse: "nur-vorlesen"}, "Zu erledigen"), zeilen);
}
