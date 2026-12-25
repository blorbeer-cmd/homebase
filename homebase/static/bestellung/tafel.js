/* Tafel des angezeigten Zeitraums: Tage als Zeilen, Kinder als Spalten. */
import {zeilenUnbekannt} from "./ansicht.js";
import {auswahlMerken, menueHinweisLoeschen} from "./auswahl.js";
import {ruhig} from "./bewegung.js";
import {fensterOeffnen} from "./fenster.js";
import {$, dargestellt, datumKnapp, datumKurz, el, euro, isoPlus, kalenderwoche, KUERZEL_TAG, kurzname, montagVon, statusMarke, symbol, WOCHENTAGE, WOCHENTAGE_ALLE} from "./grund.js";
import {kinderzeichen} from "./kinderzeichen.js";
import {guthabenStand, guthabenText} from "./guthaben.js";
import {auswahlAktualisieren, auswahlLeiste} from "./leiste.js";
import {bestelltesMenue, fristVorbei, kindAktiv, menueDe, menueWaehlbar, preiseMerken, statusEff, tagAnzeige, tageImBereich, tagInTafel, tagSichtbar, waehlbar, wochentagAus} from "./tage.js";
import {menueKuerzel} from "./uebersicht.js";
import {aktuellerZeitraum, bereichBis, kalenderOeffnen, SPANNEN, spanneSetzen, wocheSetzen} from "./zeitraum.js";
import {app, wochenName, zustand} from "./zustand.js";

/* Passt die Tafel nicht in ihren Rahmen (viele Kinder, mittlere Breite), schiebt der Finger sie seitlich, statt den Zeitraum zu blättern (wischen.js). */
const rahmenMessen = new ResizeObserver((eintraege) => {
  for (const {target} of eintraege) {
    const rahmen = target.closest(".tafel-rahmen");
    rahmen?.classList.toggle("breit", rahmen.scrollWidth > rahmen.clientWidth + 1);
  }
});
function tafelRahmen(mehrere, tafel) {
  const rahmen = el("div", {klasse: "tafel-rahmen" + (mehrere ? " lang" : "")}, tafel);
  rahmenMessen.observe(rahmen);
  rahmenMessen.observe(tafel);
  return rahmen;
}

/* Bedienbar ist eine Zelle nur, wenn das Kind gewählt ist und eine Aktion möglich ist; sonst zeigt die Tafel sie nur an. */
export function zelleBedienbar(kind, t) { return kindAktiv(kind.id) && waehlbar(t, kind); }

/* Kästchen für eine Gruppe von Zellen (alle, ein Kind, eine Woche, ein Tag): angehakt, wenn alle wählbaren Zellen der Gruppe gewählt sind,
   „teils“, wenn nur einige. Ein Klick wählt die ganze Gruppe oder hebt sie auf. Zellen ausgewählter Kinder zählen nur, wenn sie ein Kästchen haben. */
export function zellenImBereich(passt) {
  return [...document.querySelectorAll("#wochenkarte [data-zeile]")].filter((z) => {
    if (!z.querySelector("input") || z.dataset.aus) return false;
    const [id, datum] = z.dataset.zeile.split("|");
    const kind = (zustand.kinder || []).find((k) => k.id === id), t = kind && kind.tage.find((x) => x.datum === datum);
    return !!t && passt(id, datum);
  });
}

export function gruppenKasten(passt, beschriftung) {
  const kasten = el("input", {type: "checkbox", klasse: "gruppenkasten", "aria-label": beschriftung, onchange: () => gruppeUmschalten(passt)});
  kasten._passt = passt;
  return el("label", {klasse: "gruppenwahl"}, kasten);  // das Label vergrößert die Berührungsfläche auf 44 px, ohne die Zeile höher zu machen
}

export function gruppeUmschalten(passt) {
  if (zustand.unbekannt || zustand.laedt) return;  // ohne gültigen Stand oder vor dem Laden des Zeitraums wählt kein Sammelkästchen etwas aus zwischengespeicherten Werten
  const zellen = zellenImBereich(passt);
  const alle = zellen.length > 0 && zellen.every((z) => zustand.auswahl.has(z.dataset.zeile));
  for (const z of zellen) {
    const schluessel = z.dataset.zeile;
    if (alle) { zustand.auswahl.delete(schluessel); continue; }
    zustand.auswahl.add(schluessel);
    const kind = (zustand.kinder || []).find((k) => k.id === schluessel.split("|")[0]);
    if (kind) auswahlMerken(kind);
    menueHinweisLoeschen(schluessel);
  }
  auswahlAktualisieren({bewegt: true});
}

export function gruppeAnzeigen(kasten) {
  const zellen = zellenImBereich(kasten._passt);
  const gewaehlt = zellen.filter((z) => zustand.auswahl.has(z.dataset.zeile)).length;
  kasten.disabled = zellen.length === 0;
  kasten.closest(".gruppenwahl").classList.toggle("leer", kasten.disabled);  // nichts wählbar (z. B. „Nur offene“ bei einem Kind ohne offene Tage): das Kästchen verschwindet statt tot zu wirken, der Platz bleibt
  kasten.checked = zellen.length > 0 && gewaehlt === zellen.length;
  kasten.indeterminate = gewaehlt > 0 && gewaehlt < zellen.length;
}

export function kindUmschalten(kind, aktiv) {
  if (aktiv) zustand.kinderAus.delete(kind.id);
  else {
    if ((zustand.kinder || []).filter((k) => kindAktiv(k.id)).length <= 1) return;  // mindestens ein Kind bleibt gewählt
    zustand.kinderAus.add(kind.id);
    zustand.auswahl = new Set([...zustand.auswahl].filter((s) => s.split("|")[0] !== kind.id));  // ein abgewähltes Kind wird nie mitbestellt
  }
  wocheNeuZeichnen();
  document.querySelector(`[data-kind-chip="${CSS.escape(kind.id)}"]`)?.focus();
}

/* Zahl der Tage je Status in einer Woche (gewählte Kinder und Wochentage) als Text für die Wochenzeile. */
export function wochenZaehlung(kinder, m) {
  const zahl = (status) => kinder.filter((k) => kindAktiv(k.id)).flatMap((k) => k.tage.filter((t) => t.datum >= m && t.datum <= isoPlus(m, 6) && tagSichtbar(t) && !wochentagAus(t.datum) && statusEff(k.id, t) === status)).length;
  return [[zahl("nicht_bestellt"), "offen"], [zahl("bestellt"), "bestellt"], [zahl("wird_bestellt"), "wird bestellt"], [zahl("wird_abbestellt"), "wird abbestellt"], [zahl("unbekannt"), "unbekannt"], [zahl("nicht_bestellbar"), "noch nicht bestellbar"]].filter(([n]) => n).map(([n, t]) => `${n} ${t}`).join(" · ");
}

/* Planhinweis: Text der App zu einem Tag aus ihrem eigenen Plan (Feld „planhinweis“ des Tages, etwa „Abholung klären“). Er wird nur angezeigt und
   ändert nichts daran, was sich bestellen lässt; ohne das Feld erscheint nichts. */
export function planHinweis(kind, t) {
  return t && t.planhinweis ? el("span", {klasse: "plan-hinweis small", "data-planhinweis": kind.id + "|" + t.datum}, t.planhinweis) : null;
}

/* Handy: Bei verschiedenen Gerichten stehen sie gemeinsam unter dem Datum (je Kind eine Zeile: „A: Nudeln · 3,60 €“), die Felder der Kinder sind dafür zu schmal. */
export function gerichteJeKind(kinder, datum) {
  const texte = kinder.map((k) => {
    const t = k.tage.find((x) => x.datum === datum);
    if (!t || !tagSichtbar(t)) return null;
    const a = tagAnzeige(k.id, t);
    return a.gericht ? [kurzname(k.name, kinder.map((x) => x.name)), a.gericht + (a.preis_cent != null ? " · " + euro(a.preis_cent) : "")] : null;
  }).filter(Boolean);
  return new Set(texte.map(([, g]) => g)).size === 1 ? texte[0][1] : texte.map(([k, g]) => `${k}: ${g}`).join("\n");
}

/* Handy: Kinder, Zeitraum und Wochentage stehen zusammengeklappt in einem Knopf, der die aktuelle Wahl nennt. Aufgeklappt liegt das Filterfeld über dem
   Inhalt, nichts verschiebt sich; ein Tipp daneben, Escape oder das Weitergehen mit Tab schließt es. Am PC ist alles offen und der Knopf ausgeblendet. */
export function filterSetzen(offen, fokus = false) {
  if (zustand.filterOffen === offen) return;
  zustand.filterOffen = offen;
  const knopf = $("#filter-umschalten");
  if (!knopf) return;
  knopf.setAttribute("aria-expanded", String(offen));
  $("#wochenkarte").classList.toggle("filter-offen", offen);
  if (offen && !ruhig() && dargestellt(knopf)) document.querySelector(".filterfeld").animate([{opacity: 0, translate: "0 -8px"}, {}], {duration: 160, easing: "ease-out"});
  if (fokus) knopf.focus();
}
const imFilter = (ziel) => !!ziel?.closest?.(".filterfeld, #filter-umschalten, dialog");  // der Kalender gehört dazu
export function filterVerlassen(ziel) { if (ziel && !imFilter(ziel)) filterSetzen(false); }

function filterKnopf(kinder, tage) {
  const aktiv = kinder.filter((k) => kindAktiv(k.id));
  const an = tage.filter(([kz]) => !zustand.wochentageAus.has(kz)).map(([, text]) => text);
  const luecke = tage.slice(tage.findIndex(([, x]) => x === an[0]), tage.findIndex(([, x]) => x === an[an.length - 1]) + 1).length !== an.length;
  const eigen = zustand.eigen;
  const teile = [eigen ? `${datumKnapp(eigen.von)}–${datumKnapp(eigen.bis)}` : zustand.spanne === 1 ? "1 Woche" : `${zustand.spanne} Wochen`,
    kinder.length < 2 ? null : aktiv.length === kinder.length && kinder.length > 2 ? "alle Kinder" : aktiv.map((k) => k.name).join(", "),
    !an.length ? "kein Wochentag" : an.length > 2 && !luecke ? `${an[0]}–${an[an.length - 1]}` : an.join(", ")].filter(Boolean);
  const gefiltert = kinder.some((k) => !kindAktiv(k.id)) || an.length < tage.length;  // in der Wochenliste am Handy steht nur das Symbol: ein Punkt zeigt, dass etwas ausgeblendet ist
  return el("button", {klasse: "filterknopf" + (gefiltert ? " gefiltert" : ""), type: "button", id: "filter-umschalten", "aria-expanded": String(zustand.filterOffen), "aria-label": `Zeitraum, Kinder und Wochentage wählen: ${teile.join(" · ")}`,
"aria-controls": "filterfeld", onclick: () => filterSetzen(!zustand.filterOffen)}, symbol("regler"), el("span", {klasse: "filtertext"}, teile.join(" · ")), symbol("runter"));
}

/* Der Zeitraum: Tage als Zeilen, Kinder als Spalten, bei mehreren Wochen mit einer Zeile je Woche. Ein Tag erscheint, wenn er für mindestens
   ein Kind sichtbar ist oder einen Planhinweis trägt. Oben im selben Rahmen: blättern, Kinder, Zeitraum, Wochentage, Auswahl und die Knöpfe zum Bestellen.
   Ohne Detailtafel (app.detailtafel) bleibt davon nur die Wahl des Zeitraums über der Wochenliste. */
export function wochenKarte(kinder, montag) {
  zustand.kinder = kinder;
  for (const id of [...zustand.kinderAus]) if (!kinder.some((k) => k.id === id)) zustand.kinderAus.delete(id);  // entfernte Kinder fallen aus der Wahl
  if (kinder.length && kinder.every((k) => zustand.kinderAus.has(k.id))) zustand.kinderAus.clear();  // mindestens ein Kind bleibt gewählt
  const mehrere = zustand.spanne > 1;
  const eintrag = (kind, datum) => kind.tage.find((t) => t.datum === datum);
  const zeilen = tageImBereich(kinder, montag);
  const bis = isoPlus(montag, 7 * zustand.spanne - 3);  // Freitag der letzten Woche
  const schritt = 7 * zustand.spanne;
  const wochenText = zustand.spanne === 1 ? "Woche" : `${zustand.spanne} Wochen`;
  const name = mehrere ? `KW ${kalenderwoche(montag)}–${kalenderwoche(isoPlus(montag, schritt - 7))}` : wochenName(montag);
  const mehrKinder = kinder.length > 1;
  const kopf = el("tr", {}, el("th", {scope: "col", klasse: "tagspalte"}, el("div", {klasse: "spaltenkopf"}, gruppenKasten(() => true, "Alle angezeigten Tage wählen"), "Tag")),
    kinder.map((k, i) => el("th", {scope: "col", klasse: kindAktiv(k.id) ? "" : "aus"},
      el("div", {klasse: "spaltenkopf"}, mehrKinder ? gruppenKasten((id) => id === k.id, `${k.name}: alle Tage wählen`) : null,
        kinderzeichen(kinder, i), el("span", {klasse: "kindname"}, k.name)),
      el("span", {klasse: "muted small guthaben", "data-guthaben": k.id, title: guthabenStand(k)}, guthabenText(k)),
      new Set(kinder.map((x) => x.menue)).size > 1 ? el("span", {klasse: "muted small menue-kopf", "data-menue-kopf": k.id}, k.menue) : null)));  // nur, wenn die Kinder verschiedene Menüs haben
  const tagZeile = (datum) => {
    const gerichte = kinder.map((k) => { const t = eintrag(k, datum); if (!t || !tagSichtbar(t)) return null; const a = tagAnzeige(k.id, t); return a.gericht + "|" + (a.preis_cent ?? ""); }).filter((g) => g !== null);
    const gleich = new Set(gerichte).size <= 1;
    const erstes = kinder.map((k) => ({kindId: k.id, t: eintrag(k, datum)})).find((x) => x.t && tagSichtbar(x.t));
    return el("tr", {klasse: gleich ? "gleich" : ""},
      el("th", {scope: "row", klasse: "tagkopf"},
        el("div", {klasse: "tagzeile"}, mehrKinder ? gruppenKasten((id, d) => d === datum, `${datumKurz(datum)}: alle Kinder wählen`) : null, el("span", {klasse: "datum"}, datumKurz(datum))),
        el("span", {klasse: "gericht-je-kind muted small", "data-gerichte": datum}, gerichteJeKind(kinder, datum)),
        gleich && erstes ? el("span", {klasse: "gericht-zeile muted small"}, [tagAnzeige(erstes.kindId, erstes.t).gericht, tagAnzeige(erstes.kindId, erstes.t).preis_cent != null ? " · " + euro(tagAnzeige(erstes.kindId, erstes.t).preis_cent) : ""].join("")) : null),
      kinder.map((kind, i) => {
        const t = eintrag(kind, datum);
        if (!t || !tagSichtbar(t)) return el("td", {klasse: "zelle leer"}, el("span", {klasse: "muted small"}, "–"), el("span", {klasse: "nur-vorlesen"}, `kein ${app.tag}`), planHinweis(kind, t));
        const schluessel = kind.id + "|" + datum;
        const anzeige = tagAnzeige(kind.id, t);
        const aktiv = kindAktiv(kind.id);
        const gericht = el("span", {klasse: "gericht-zelle small muted"}, el("span", {klasse: "gericht"}, anzeige.gericht), el("span", {klasse: "preis"}, anzeige.preis_cent != null ? " · " + euro(anzeige.preis_cent) : ""));
        const bestellt = bestelltesMenue(kind, t) ? el("span", {klasse: "menue-bestellt small", "data-menue-bestellt": schluessel}, "Menü: " + bestelltesMenue(kind, t)) : null;
        const kurz = kurzname(kind.name, kinder.map((x) => x.name));
        const kuerzel = mehrKinder ? kinderzeichen(kinder, i, "zellkind" + (kurz.length > 1 && !kind.foto ? " mehrstellig" : ""), kurz) : null;  // Handy: Der Kopf mit den Namen scrollt weg
        if (!aktiv || !waehlbar(t, kind)) {  // nicht gewähltes Kind oder keine Aktion möglich: nur ansehen
          const inhalt = el("div", {klasse: "zellinhalt"}, el("div", {klasse: "tag-wahl"}, kuerzel, statusMarke(t.status),
            aktiv && fristVorbei(t) ? el("span", {klasse: "frist small muted", title: `Die Frist ${app.fristVon} ist vorbei`}, symbol("schloss"), "Frist vorbei") : null), gericht, bestellt, planHinweis(kind, t));
          const fest = el("td", {klasse: "zelle fest" + (aktiv ? "" : " aus"), "data-zeile": schluessel, "data-aus": aktiv ? null : "1", "data-status": t.status, "data-angebote": JSON.stringify(t.angebote || [])}, inhalt);
          if (aktiv && menueWaehlbar(kind, t)) inhalt.append(menueWahlFeld(kind, t));  // „Kein Angebot“ im Standardmenü, aber andere Menüs: Wahl macht den Tag bestellbar
          return fest;
        }
        const box = el("input", {type: "checkbox", id: "w-" + schluessel, checked: zustand.auswahl.has(schluessel),
          "aria-label": `${kind.name} ${datumKurz(datum)}` + (t.status === "bestellt" ? ", bestellt: zum Abbestellen wählen" : ""), onchange: (e) => {
            if (e.target.checked) { zustand.auswahl.add(schluessel); auswahlMerken(kind); menueHinweisLoeschen(schluessel); } else zustand.auswahl.delete(schluessel);
            auswahlAktualisieren({bewegt: true});
          }});
        const inhalt = el("div", {klasse: "zellinhalt"}, el("label", {klasse: "tag-wahl"}, box, kuerzel, statusMarke(statusEff(kind.id, t))), gericht, bestellt, planHinweis(kind, t));
        const zelle = el("td", {klasse: "zelle", "data-zeile": schluessel, "data-status": statusEff(kind.id, t), "data-angebote": JSON.stringify(t.angebote || [])}, inhalt);
        if (menueWaehlbar(kind, t)) inhalt.append(menueWahlFeld(kind, t));
        return zelle;
      }));
  };
  const koerper = [];
  let woche = null;
  for (const datum of app.detailtafel ? zeilen : []) {
    const m = montagVon(datum);
    if (mehrere && m !== woche) {
      woche = m;
      const inWoche = (d) => d >= m && d <= isoPlus(m, 6);
      const zaehlung = wochenZaehlung(kinder, m);
      koerper.push(el("tr", {klasse: "wochenzeile", "data-woche": m}, el("th", {scope: "colgroup", colspan: 1 + kinder.length},
        el("div", {klasse: "wochenkopf"}, gruppenKasten((id, d) => inWoche(d), `KW ${kalenderwoche(m)}: alle Tage wählen`), el("strong", {}, "KW " + kalenderwoche(m)),
          el("span", {klasse: "muted small"}, `${datumKnapp(m)} bis ${datumKnapp(isoPlus(m, 4))}`), el("span", {klasse: "muted small", "data-zaehlung": m}, zaehlung ? "· " + zaehlung : "")))));
    }
    koerper.push(tagZeile(datum));
  }
  const kinderWahl = mehrKinder ? el("div", {klasse: "chips filter", role: "group", "aria-label": "Bestellen für"}, el("span", {klasse: "chips-titel", "aria-hidden": "true"}, "Bestellen für"),
    kinder.map((k) => el("label", {klasse: "chip"}, el("input", {type: "checkbox", checked: kindAktiv(k.id), "data-kind-chip": k.id,
      disabled: kindAktiv(k.id) && kinder.filter((x) => kindAktiv(x.id)).length <= 1, onchange: (e) => kindUmschalten(k, e.target.checked)}), k.name))) : null;
  const eigen = zustand.eigen;
  const spannenWahl = el("div", {klasse: "chips filter", id: "zeitraum-wahl", role: "radiogroup", "aria-label": "Zeitraum"}, el("span", {klasse: "chips-titel", "aria-hidden": "true"}, "Zeitraum"),
    (SPANNEN.includes(zustand.spanne) || eigen ? SPANNEN : [...SPANNEN, zustand.spanne].sort((x, y) => x - y)).map((n) => el("label", {klasse: "chip"},
      el("input", {type: "radio", name: "spanne", value: String(n), checked: !eigen && n === zustand.spanne, onchange: () => spanneSetzen(n)}), String(n), el("span", {klasse: "chip-wort"}, n === 1 ? " Woche" : " Wochen"))),
    el("button", {klasse: "chip kal-knopf" + (eigen ? " aktiv" : ""), type: "button", id: "eigener-zeitraum", "aria-haspopup": "dialog", "aria-pressed": eigen ? "true" : "false",
      onclick: kalenderOeffnen}, symbol("kalender"), eigen ? `Eigener Zeitraum: ${datumKnapp(eigen.von)}–${datumKnapp(eigen.bis)}` : "Eigener Zeitraum …"));
  const tage = WOCHENTAGE_ALLE.filter(([kz]) => WOCHENTAGE.some(([w]) => w === kz) || kinder.some((k) => k.tage.some((t) => tagInTafel(t) && KUERZEL_TAG[new Date(t.datum + "T12:00:00").getDay()] === kz)));
  const tageWahl = el("div", {klasse: "chips filter", role: "group", "aria-label": "Wochentage"}, el("span", {klasse: "chips-titel", "aria-hidden": "true"}, "Wochentage"),
    tage.map(([kz, text]) => el("label", {klasse: "chip"}, el("input", {type: "checkbox", checked: !zustand.wochentageAus.has(kz), "data-wochentag": kz,
        onchange: (e) => { if (e.target.checked) zustand.wochentageAus.delete(kz); else zustand.wochentageAus.add(kz); wocheNeuZeichnen(); document.querySelector(`[data-wochentag="${kz}"]`)?.focus(); }}), text)));
  const tafel = !app.detailtafel ? [] : [el("div", {klasse: "aktionen"}, auswahlLeiste(kinder)),
    Object.entries(zustand.menueVerfallen).filter(([k]) => k.split("|")[1] >= montag && k.split("|")[1] <= bereichBis(montag))
      .map(([k, text]) => el("p", {klasse: "meldung schlecht", role: "status", "data-menue-verfallen": k}, text)),
    zeilen.length ? tafelRahmen(mehrere, el("table", {klasse: "tafel"}, el("thead", {}, kopf), el("tbody", {}, koerper)))
      : el("p", {klasse: "muted tafel-leer"}, zustand.spanne === 1 ? `Keine ${app.tag}e mehr in dieser Woche.` : `Keine ${app.tag}e im Zeitraum (mit diesen Einstellungen).`)];
  return el("section", {klasse: "woche karte" + (zustand.filterOffen ? " filter-offen" : ""), id: "wochenkarte", "aria-label": `${name}, ${datumKurz(montag)} bis ${datumKurz(bis)}`},
    el("div", {klasse: "woche-kopf", onkeydown: (e) => { if (e.key === "Escape" && zustand.filterOffen) { e.preventDefault(); e.stopPropagation(); filterSetzen(false, true); } }},
      el("div", {klasse: "wochenwahl", role: "group", "aria-label": "Angezeigter Zeitraum"},
        el("button", {type: "button", "aria-label": mehrere ? `${wochenText} zurück` : "Eine Woche zurück", title: mehrere ? `${wochenText} zurück` : "Eine Woche zurück", onclick: () => wocheSetzen(isoPlus(montag, -schritt))}, symbol("zurueck")),
        el("div", {klasse: "wochenwahl-mitte"}, el("strong", {}, name), el("span", {}, zustand.eigen ? `${datumKnapp(zustand.eigen.von)} bis ${datumKnapp(zustand.eigen.bis)}` : mehrere ? `${datumKnapp(montag)} bis ${datumKnapp(bis)}` : [el("span", {klasse: "kw"}, `KW ${kalenderwoche(montag)} · `), `${datumKnapp(montag)} bis ${datumKnapp(bis)}`],
            mehrere ? el("span", {klasse: "wochenzahl"}, ` · ${wochenText}`) : null)),  // nur wo das Filterfeld die Wahl verdeckt (bestellung.css)
        el("button", {type: "button", "aria-label": mehrere ? `${wochenText} weiter` : "Eine Woche weiter", title: mehrere ? `${wochenText} weiter` : "Eine Woche weiter", onclick: () => wocheSetzen(isoPlus(montag, schritt))}, symbol("weiter"))),
      app.detailtafel ? el("button", {klasse: "knopf leise heute-knopf", type: "button", title: "Zur aktuellen Woche", onclick: aktuellerZeitraum}, "Heute") : null,  // in der Wochenliste schwebt er (heute.js)
      filterKnopf(kinder, tage),
      el("div", {klasse: "filterfeld", id: "filterfeld"}, kinderWahl, el("div", {klasse: "filterzeile"}, spannenWahl, tageWahl))),
    ...tafel);
}

/* Die Woche aus dem gemerkten Stand neu aufbauen (nach einer Menüwahl): Häkchen, Gerichte, Status und Preise folgen so immer der Wahl. */
export function wocheNeuZeichnen(fokus) {
  const alt = $("#wochenkarte");
  if (!alt || !zustand.uebersicht) return;
  preiseMerken(zustand.uebersicht.kinder);
  alt.replaceWith(wochenKarte(zustand.uebersicht.kinder, zustand.von));
  auswahlAktualisieren();
  if (document.body.classList.contains("ohneverbindung") || zustand.unbekannt) zeilenUnbekannt();  // Fehlerbanner oder fehlgeschlagener Abgleich: nie „Nicht bestellt“ aus altem Stand aufbauen
  if (fokus) document.querySelector(`[data-menue-wahl="${CSS.escape(fokus)}"]`)?.focus();
}

/* Menü dieses einen Tages wählen: eine Schaltfläche mit dem Menünamen öffnet das Fenster mit der Liste (Menü, Gericht, Preis). Die Wahl kreuzt den
   Tag an. Das Fenster liest die Angebote beim Öffnen aus dem zuletzt gelesenen Stand, nicht aus dem Stand beim Aufbau der Zelle. */
export function menueWahlFeld(kind, t0) {
  const s = kind.id + "|" + t0.datum;
  const aktuell = () => (zustand.uebersicht?.kinder.find((k) => k.id === kind.id)?.tage.find((x) => x.datum === t0.datum)) || t0;
  const name = () => tagAnzeige(kind.id, aktuell()).menue || (aktuell().status === "kein_angebot" ? "Menü wählen" : menueDe(kind.id) || "");
  const beschriftung = () => `Menü für ${kind.name}, ${datumKurz(t0.datum)} wählen, jetzt ${name()}`;
  const waehlen = (menue) => {
    const t = aktuell();
    menueHinweisLoeschen(s);
    if (menue === menueDe(kind.id) && t.status !== "kein_angebot") delete zustand.menueTag[s]; else zustand.menueTag[s] = menue;
    if (menue !== menueDe(kind.id) || t.status === "kein_angebot") { zustand.auswahl.add(s); auswahlMerken(kind); }  // eine Menüwahl meint: genau diesen Tag bestellen
    $("#fenster").close();
    wocheNeuZeichnen(s);
  };
  // Die Auswahl gilt erst nach „Übernehmen“: Mit den Pfeiltasten lässt sich die Liste durchgehen, ohne dass jedes Menü sofort übernommen wird.
  const oeffnen = () => {
    const t = aktuell();
    const vorhanden = tagAnzeige(kind.id, t).menue || (t.status === "kein_angebot" ? null : menueDe(kind.id));
    const uebernehmen = el("button", {klasse: "knopf haupt", type: "button", id: "menue-uebernehmen", disabled: !vorhanden,
      onclick: () => { const gewaehlt = document.querySelector('#fenster input[name="menue-wahl"]:checked'); if (gewaehlt) waehlen(gewaehlt.value); }}, "Übernehmen");
    fensterOeffnen(`Menü für ${kind.name}, ${datumKurz(t.datum)}`,
      el("fieldset", {klasse: "menue-liste"}, el("legend", {klasse: "nur-vorlesen"}, `Menü für ${kind.name}, ${datumKurz(t.datum)}`),
        (t.angebote || []).map((a) => el("label", {klasse: "menue-option"},
          el("input", {type: "radio", name: "menue-wahl", value: a.menue, checked: a.menue === vorhanden, onchange: () => { uebernehmen.disabled = false; }}),
          el("span", {}, el("strong", {}, a.menue), el("span", {klasse: "muted small menue-gericht"}, [a.gericht || "", a.preis_cent != null ? euro(a.preis_cent) : ""].filter(Boolean).join(" · ")))))),
      el("p", {klasse: "muted small"}, "Gilt nur für diesen Tag. Das Standardmenü ändert sich nicht."),
      el("div", {klasse: "zeile"}, uebernehmen, el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Abbrechen")));
  };
  const schalter = el("button", {klasse: "menue-chip", type: "button", "aria-haspopup": "dialog", "data-menue-wahl": s,
    "aria-label": beschriftung(), title: "Menü nur für diesen Tag wählen", onclick: oeffnen},
    el("span", {klasse: "menue-name", "data-kurz": tagAnzeige(kind.id, aktuell()).menue || aktuell().status !== "kein_angebot" ? menueKuerzel(name()) : "Menü"}, name()), symbol("runter"));
  return el("div", {klasse: "menue-wahl"}, schalter);
}
