/* Zwölf-Wochen-Übersicht mit Quadraten je Kind und Tag und die Liste „Zu erledigen“. */
import {abrufen, abrufGesperrt} from "./abruf.js";
import {auswahlMerken, menueHinweisLoeschen} from "./auswahl.js";
import {datumKnapp, datumKurz, el, euro, isoPlus, KUERZEL_TAG, kalendertage, kalenderwoche, montagVon, STATUS_TEXT, symbol, WOCHENTAGE_ALLE} from "./grund.js";
import {kinderzeichen} from "./kinderzeichen.js";
import {guthabenStand, kontoAuswahl, vorgemerkt} from "./guthaben.js";
import {auswahlAktualisieren} from "./leiste.js";
import {belegt, bestelltesMenue, fristVorbei, inAuftrag, kindAktiv, tagAnzeige, tagSichtbar, ungelesenBestellbar, waehlbar, wochentagAus, wochentagChipAus} from "./tage.js";
import {bereichBis, gezeigteWochen, wocheSetzen} from "./zeitraum.js";
import {app, heuteIso, wochenName, zustand} from "./zustand.js";

/* Ein Quadrat je Tag und Kind in der Übersicht: Status als Symbol und Text (Tooltip), nie nur als Farbe. */
export function quadratStatus(t) {
  const status = !t || (!t.gewaehlt && !belegt(t)) || t.status === "kein_angebot" ? "kein" : t.status;
  return [status, status === "kein" ? (t && t.status === "kein_angebot" ? "Kein Angebot" : `Kein ${app.tag}`) : STATUS_TEXT[status]];
}

/* Die Tage eines Wochenblocks: Montag bis Freitag, dazu Samstag oder Sonntag, wenn mindestens ein Kind dann Betreuung oder ein bestelltes Essen hat
   (dieselbe Regel wie in der Tafel). Quadrate, Wochenwahl, zugänglicher Name und Legende nutzen alle diese Liste. */
export function blockTage(kinder, montag) {
  return [0, 1, 2, 3, 4, 5, 6].map((d) => isoPlus(montag, d))
    .filter((datum, d) => d < 5 || kinder.some((k) => k.tage.some((t) => t.datum === datum && (t.gewaehlt || belegt(t)))));
}

/* Zugänglicher Name eines Wochenblocks: Woche und je Kind die Zahl der Tage je Status als Text (die Quadrate selbst sind nur Zeichen).
   Bestellte Tage nennen ihr Menü mit dem Wochentag („Bestellt 2 (Montag Allergikeressen, Dienstag Tagesessen Kita)“): Kind, Tag und Menü gehören zusammen. */
export function wochenblockName(m, kinder, tage = blockTage(kinder || [], m)) {
  const kopf = `${wochenName(m)}, ${datumKnapp(m)} bis ${datumKnapp(tage.at(-1))}`, zweck = app.detailtafel ? "Anzeigen" : "Einzelheiten";
  if (!kinder) return `${kopf}: Stand unbekannt. ${zweck}`;  // ohne gültigen Stand keine Zahlen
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
  return `${kopf}: ${je.join("; ")}. ${zweck}`;
}

/* Kürzel der Menüs in den Quadraten der Übersicht; ein unbekanntes Menü zeigt seine ersten zwei Buchstaben (die Legende nennt den ganzen Namen). */
export const MENUE_KUERZEL = {"Tagesessen Kita": "K", "Tagesessen Krippe": "Kr", "Vegetarische Alternative": "V", "Allergikeressen": "Al", "Glutenfreies Menü": "G"};
export function menueKuerzel(name) { return MENUE_KUERZEL[name] || (name ? name.trim().slice(0, 2) : "?"); }

/* Das bestellte Menü eines Tages: was MensaMax als bestellt meldet, sonst das Standardmenü des Kindes. */
export function bestellteMenueName(kind, t) { return (t && t.bestellt_menue) || (kind && kind.menue) || ""; }
/* Ohne Detailtafel gelten Kinder, Wochentage und eigener Zeitraum auch hier: Was die Leiste nicht meint, ist blass und nicht wählbar. */
function ausgeblendet(kind, datum) { return !app.detailtafel && !!kind.id && (!kindAktiv(kind.id) || wochentagAus(datum)); }
export function quadratWaehlbar(kind, t) {
  if (!t || !kind.id || !kindAktiv(kind.id) || !waehlbar(t, kind)) return false;
  return app.detailtafel ? !wochentagChipAus(t.datum) : !wochentagAus(t.datum) || zustand.auswahl.has(kind.id + "|" + t.datum);  // Gewähltes bleibt in der Liste abwählbar
}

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

export function wahlMarke(status) { return el("span", {klasse: "wahl-marke", "aria-hidden": "true"}, symbol(status === "bestellt" ? "schliessen" : "haken")); }

export function quadratSetzen(knoten, kind, t, datum) {
  const [status, text] = quadratStatus(t);
  const menue = status === "bestellt" ? bestellteMenueName(kind, t) : "";
  knoten.className = "sq " + status + (datum < heuteIso() ? " vorbei" : "") + (ausgeblendet(kind, datum) ? " aus" : "") + ([0, 6].includes(new Date(datum + "T12:00:00").getDay()) ? " wochenende" : "") + (zustand.auswahl.has(kind.id + "|" + datum) ? " gewaehlt" : "");
  knoten.title = `${kind.name}, ${datumKurz(datum)}: ${text}` + (menue ? " – " + menue : "");
  if (knoten.tagName === "BUTTON") {  // Quadrat der Übersicht: wählt den Tag an oder ab, wenn das möglich ist (wie das Kästchen in der Tafel)
    const waehlbarJetzt = quadratWaehlbar(kind, t);
    knoten.classList.toggle("starr", !waehlbarJetzt);
    knoten.setAttribute("aria-disabled", waehlbarJetzt ? "false" : "true");
    knoten.tabIndex = waehlbarJetzt ? 0 : -1;  // nicht wählbare Quadrate verlängern die Tastaturnavigation nicht
    knoten.setAttribute("aria-pressed", zustand.auswahl.has(kind.id + "|" + datum) ? "true" : "false");
    if (datum === heuteIso()) knoten.setAttribute("aria-current", "date"); else knoten.removeAttribute("aria-current");
    knoten.setAttribute("aria-label", knoten.title + (waehlbarJetzt ? "" : " (nicht wählbar)"));
    if (zustand.auswahl.has(kind.id + "|" + datum)) knoten.title += status === "bestellt" ? " (zum Abbestellen gewählt)" : " (zum Bestellen gewählt)";  // vorgelesen wird aria-pressed
  }
  // Gewählt: Der Stand bleibt sichtbar, dazu kommen ein Rahmen und in der Ecke ein Haken (bestellen) oder Kreuz (abbestellen).
  const marke = zustand.auswahl.has(kind.id + "|" + datum) ? [wahlMarke(status)] : [];
  knoten.replaceChildren(...marke, ...(status === "bestellt" ? [menue ? el("span", {klasse: "menue-kuerzel"}, menueKuerzel(menue)) : symbol("haken")] : status === "unbekannt" ? [symbol("frage")] : status === "nicht_bestellbar" ? [symbol("schloss")] : inAuftrag(t) ? [symbol("uhr")] : status === "kein" ? [symbol("strich")] : []));
}

/* Die Menüs, die in der Übersicht als bestellt vorkommen (für die Legende), in fester Reihenfolge: genau die Quadrate, die die Wochenblöcke zeichnen
   (auch bestellte Tage vor heute). */
export function uebersichtMenues(u) {
  const namen = new Set();
  for (const k of u.kinder) {
    const nachDatum = new Map(k.tage.map((t) => [t.datum, t]));
    for (const m of gezeigteWochen(u)) for (const datum of blockTage(u.kinder, m)) {
      const t = nachDatum.get(datum);
      if (quadratStatus(t)[0] === "bestellt") { const m = bestellteMenueName(k, t); if (m) namen.add(m); }
    }
  }
  return [...namen].sort();
}

export function tagKnapp(datum) { return [WOCHENTAGE_ALLE.find(([kz]) => kz === KUERZEL_TAG[new Date(datum + "T12:00:00").getDay()])[1], String(Number(datum.slice(8)))]; }

/* Wochentag und Datum über den Quadraten, das heutige Datum hervorgehoben. Nur für das Auge: Vorgelesen steht beides schon im Namen jedes Quadrats. */
export function tagesKopf(tage) {
  const felder = tage.map((datum) => el("span", {klasse: "sq-tag" + (datum < heuteIso() ? " vorbei" : "") + (datum === heuteIso() ? " heute" : "") + ([0, 6].includes(new Date(datum + "T12:00:00").getDay()) ? " wochenende" : "")},
    tagKnapp(datum).map((teil) => el("span", {}, teil))));
  const kopf = tagesReihe(el("span", {klasse: "wochenwahl-platz"}), felder);
  kopf.classList.add("tageskopf");
  kopf.setAttribute("aria-hidden", "true");
  return kopf;
}

/* Eine Zeile eines Wochenblocks: vorn das Zeichen des Kindes, dann Montag bis Freitag, Samstag und Sonntag als eigene Gruppe. */
export function tagesReihe(vorn, felder) {
  return el("div", {klasse: "quadrate" + (felder.length > 5 ? " mit-wochenende" : "")}, vorn, felder.slice(0, 5), felder.length > 5 ? el("div", {klasse: "wochenend-tage"}, felder.slice(5)) : null);
}

/* Einzelheiten einer Woche (ohne Detailtafel): je Tag Gericht und Preis, darunter was sonst zu wissen ist. Gilt etwas für alle Kinder mit Betreuung an diesem
   Tag, steht es einmal da, sonst mit dem Namen des Kindes. Ohne gültigen Stand bleiben nur die Gerichte. */
function tagesListe(kinder, montag) {
  const mitHinweis = (datum) => kinder.some((k) => k.tage.some((t) => t.datum === datum && t.planhinweis));
  const tage = [0, 1, 2, 3, 4, 5, 6].map((d) => isoPlus(montag, d)).filter((datum) => blockTage(kinder, montag).includes(datum) || mitHinweis(datum));
  const jeKind = (eintraege, von) => {  // [[Kind, Text]] → Texte, gleiche zusammengefasst
    const texte = eintraege.filter(([, text]) => text);
    return texte.length === von && new Set(texte.map(([, text]) => text)).size === 1 ? [texte[0][1]] : texte.map(([k, text]) => `${k.name}: ${text}`);
  };
  return tage.map((datum) => {
    const alle = kinder.map((k) => [k, k.tage.find((t) => t.datum === datum)]).filter(([, t]) => t);
    const betreut = alle.filter(([, t]) => t.gewaehlt || belegt(t));
    const angaben = betreut.map(([k, t]) => {
      const a = tagAnzeige(k.id, t), status = zustand.unbekannt ? "unbekannt" : t.status;
      return [k, a.gericht || (["unbekannt", "kein_angebot", "nicht_bestellbar"].includes(status) ? STATUS_TEXT[status] : "Gericht nicht bekannt"), a.preis_cent != null ? euro(a.preis_cent) : ""];
    });
    const gleich = new Set(angaben.map(([, gericht, preis]) => gericht + "|" + preis)).size <= 1;
    const zeilen = !angaben.length ? [[`Kein ${app.tag}`, ""]] : gleich ? [angaben[0].slice(1)] : angaben.map(([k, gericht, preis]) => [`${k.name}: ${gericht}`, preis]);
    const hinweise = [
      ...jeKind(alle.map(([k, t]) => [k, datum >= heuteIso() ? t.planhinweis : ""]), kinder.length),
      ...(zustand.unbekannt ? [] : [...jeKind(betreut.map(([k, t]) => [k, bestelltesMenue(k, t) ? "Menü: " + bestelltesMenue(k, t) : ""]), betreut.length),
        ...jeKind(betreut.map(([k, t]) => [k, inAuftrag(t) ? STATUS_TEXT[t.status] : ""]), betreut.length),
        ...jeKind(betreut.map(([k, t]) => [k, datum >= heuteIso() && fristVorbei(t) ? "Frist vorbei" : ""]), betreut.length)])];
    return el("li", {klasse: datum < heuteIso() ? "vorbei" : "", "data-einzelheit": datum}, el("strong", {klasse: datum === heuteIso() ? "heute" : ""}, tagKnapp(datum).join(" ") + "."),
      el("div", {}, zeilen.map(([gericht, preis]) => el("div", {klasse: "einzel-gericht" + (betreut.length ? "" : " muted")}, el("span", {}, gericht), preis ? el("span", {klasse: "muted"}, preis) : null)),
        hinweise.map((text) => el("span", {klasse: "einzel-hinweis small"}, text))));
  });
}

/* Die aufgeklappten Wochen nach dem aktuellen Stand füllen (nach dem Aufklappen und nach jedem Abgleich). */
export function einzelheitenZeigen() {
  const kinder = ((zustand.uebersicht || {}).kinder || []);
  for (const liste of document.querySelectorAll("[data-einzelheiten]")) {
    const offen = zustand.offeneWochen.has(liste.dataset.einzelheiten);
    liste.hidden = !offen;
    liste.replaceChildren(...(offen ? tagesListe(kinder, liste.dataset.einzelheiten) : []));
  }
}

function wocheAufklappen(knopf) {
  const montag = knopf.dataset.montag, offen = !zustand.offeneWochen.has(montag);
  if (offen) zustand.offeneWochen.add(montag); else zustand.offeneWochen.delete(montag);
  knopf.setAttribute("aria-expanded", String(offen));
  document.getElementById("einzelheiten-" + montag).classList.add("aufgeklappt");  // nur das Antippen blendet ein, ein neuer Aufbau nicht
  einzelheitenZeigen();
}

export function guthabenZahl(kind) { return euro(kind.guthaben_cent); }

/* „Wird bestellt“ und „Wird abbestellt“ stehen nur in der Legende, solange ein Tag so heißt; Aufträge beginnen und enden bei offener Ansicht. */
const kommtVor = (u, status) => u.kinder.some((k) => k.tage.some((t) => t.status === status));
export function legendeAktualisieren(u) { for (const p of document.querySelectorAll("[data-legende-auftrag]")) p.hidden = !kommtVor(u, p.dataset.legendeAuftrag); }

/* Überblick über zwölf Wochen: je Woche ein Block mit einem Quadrat je Kind und Tag. Bestellte Tage zeigen das Kürzel des Menüs. Der Kopf eines Blocks zeigt
   die Woche in der Detailtafel (der angezeigte Zeitraum ist hervorgehoben); ohne Detailtafel klappt er Gerichte, Preise und Hinweise der Woche auf. */
export function uebersichtLeiste(u, aktiv) {
  const bloecke = [];
  for (const m of gezeigteWochen(u)) {
    const tage = blockTage(u.kinder, m), ende = datumKnapp(tage.at(-1));
    // Zeilen: ein Kürzel nur zur Orientierung, dahinter die Quadrate (Knöpfe: Tag dieses Kindes an- oder abwählen).
    const wochenwahl = [];
    const zeilen = u.kinder.map((k, i) => {
      // Der Buchstabe vor den Kästchen wählt oder löscht die ganze Woche dieses Kindes.
      const w = el("button", {klasse: "wochenwahl", type: "button", "data-kind": k.id, "data-woche": m, "aria-label": `${k.name}: Tage der KW ${kalenderwoche(m)} wählen oder abwählen`, title: `${k.name}: ganze Woche wählen`,
        onclick: () => kindWocheUmschalten(k.id, m)}, kinderzeichen(u.kinder, i, "klein"));
      wochenwahl.push(w);
      return tagesReihe(w, tage.map((datum) => {
        const q = el("button", {type: "button", "data-quadrat": k.id + "|" + datum, onclick: () => quadratUmschalten(k.id, datum)});
        quadratSetzen(q, k, k.tage.find((t) => t.datum === datum), datum);
        return q;
      }));
    });
    for (const knopf of wochenwahl) wochenwahlSetzen(knopf, u.kinder);
    const tafel = app.detailtafel, offen = zustand.offeneWochen.has(m);
    const imZeitraum = tafel && m >= aktiv && m <= bereichBis(aktiv);  // alle Wochen des angezeigten Zeitraums sind hervorgehoben
    // Der Kopf (KW und Datum) wechselt zur Woche oder klappt sie auf, die Quadrate wählen Tage an oder ab, der Buchstabe vor den Quadraten die ganze Woche eines Kindes.
    bloecke.push(el("div", {klasse: "wochenblock" + (imZeitraum ? " zeigt" : ""), role: "group", "aria-label": `${wochenName(m)}, ${datumKnapp(m)} bis ${ende}`},
      el("div", {klasse: "block-kopfzeile"},
        el("button", {klasse: "block-kopf" + (imZeitraum ? " zeigt" : ""), type: "button", "data-montag": m, "data-tage": tage.join("|"), "aria-current": imZeitraum ? "true" : null,
          ...(tafel ? {} : {"aria-expanded": String(offen), "aria-controls": "einzelheiten-" + m}),
          "aria-label": wochenblockName(m, zustand.unbekannt ? null : u.kinder, tage), onclick: (e) => tafel ? wocheSetzen(m) : wocheAufklappen(e.currentTarget)},
          el("strong", {}, "KW " + kalenderwoche(m)), el("span", {klasse: "muted small"}, `${datumKnapp(m)}–${ende}`), tafel ? null : el("span", {klasse: "block-mehr muted small"}, "Details", symbol("runter")))),
      el("div", {klasse: "block-zeilen"}, tagesKopf(tage), zeilen),
      tafel ? null : el("ul", {klasse: "einzelheiten", id: "einzelheiten-" + m, "data-einzelheiten": m, "aria-label": `Gerichte der KW ${kalenderwoche(m)}`, hidden: !offen}, offen ? tagesListe(u.kinder, m) : null)));
  }
  const menues = uebersichtMenues(u);
  const legendenQuadrat = (kind, t) => { const q = el("span", {"aria-hidden": "true"}); quadratSetzen(q, kind, t, "2100-01-01"); q.removeAttribute("title"); return q; };
  const legende = [
    ...menues.map((name) => el("span", {klasse: "legenden-punkt", "data-menue-legende": name}, legendenQuadrat({id: "", name: "", menue: name}, {status: "bestellt", gewaehlt: true, bestellt_menue: name}), "Bestellt: " + name)),
    ...(menues.length ? [] : [el("span", {klasse: "legenden-punkt"}, legendenQuadrat({id: "", name: ""}, {status: "bestellt", gewaehlt: true}), "Bestellt")]),
    ...[["nicht_bestellt", "Nicht bestellt"], ["unbekannt", "Stand unbekannt"], ...(u.kinder.some((k) => k.tage.some((t) => t.status === "nicht_bestellbar")) ? [["nicht_bestellbar", "Noch nicht bestellbar"]] : []),
      ...["wird_bestellt", "wird_abbestellt"].map((s) => [s, STATUS_TEXT[s]]), ["kein", `Kein ${app.tag}`]].map(([status, text]) =>
      el("span", {klasse: "legenden-punkt", ...(status.startsWith("wird_") ? {"data-legende-auftrag": status, hidden: !kommtVor(u, status)} : {})}, legendenQuadrat({id: "", name: ""}, status === "kein" ? null : {status, gewaehlt: true}), text)),
    el("span", {klasse: "legenden-punkt"}, el("span", {klasse: "sq gewaehlt", "aria-hidden": "true"}, wahlMarke("")), "Zum Bestellen gewählt"),
    el("span", {klasse: "legenden-punkt"}, el("span", {klasse: "sq bestellt gewaehlt", "aria-hidden": "true"}, wahlMarke("bestellt")), "Zum Abbestellen gewählt")];
  return el("section", {klasse: "ueberblick" + (app.detailtafel ? "" : " wochenliste"), "aria-labelledby": "ueberblick-titel"},
    el("div", {klasse: "ueberblick-kopf"}, app.detailtafel ? el("h2", {id: "ueberblick-titel"}, `Nächste ${u.wochen} Wochen`) : el("h2", {id: "ueberblick-titel", klasse: "nur-vorlesen"}, "Tage im Zeitraum"),
      app.detailtafel ? null : el("p", {klasse: "guthabenzeile small muted"}, el("span", {}, "Guthaben"), u.kinder.map((k) => el("span", {}, k.name + " ", el("strong", {"data-guthaben": k.id, title: guthabenStand(k)}, guthabenZahl(k))))),
      !app.detailtafel ? null : el("button", {klasse: "knopf", type: "button", id: "abrufen-alle", title: `MensaMax für alle ${u.wochen} Wochen abrufen (dauert länger)`, onclick: () => abrufen(true)}, `${u.wochen} Wochen abrufen`)),
    el("div", {klasse: "karte"}, el("div", {klasse: "wochenbloecke", "data-menues": menues.join("|"), "data-heute": heuteIso()}, bloecke), el("div", {klasse: "legende small muted"}, legende)));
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
    if (!app.detailtafel && t.status === "nicht_bestellbar") continue;  // Schloss und Einzelheiten der Woche nennen es, eine Aufgabe ist es für die ganze Liste nicht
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
    const verfuegbar = k.guthaben_cent - vorgemerkt(k) + auswahl.erstattung;
    if (verfuegbar < auswahl.kosten) {
      const zusatz = auswahl.erstattung ? "Nach Abbestellung voraussichtlich " : "";
      zeilen.push(zeile("hinweis", `Guthaben von ${k.name} reicht nicht für die Auswahl`, `${zusatz}${euro(verfuegbar)} für ${auswahl.cent == null ? "mindestens " : ""}${euro(auswahl.kosten)} · Aufladen geht nur in MensaMax`));
    }
  }
  if (!zeilen.length) return el("section", {klasse: "aufgaben leer", "aria-label": "Zu erledigen", hidden: true});
  return el("section", {klasse: "aufgaben", "aria-labelledby": "aufgaben-titel"}, el("h2", {id: "aufgaben-titel", klasse: "nur-vorlesen"}, "Zu erledigen"), zeilen);
}
