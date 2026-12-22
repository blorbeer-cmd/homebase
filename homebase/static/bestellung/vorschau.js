/* Vorschau vor jedem Senden, auch für ungelesene Tage und die kombinierte Aktion. */
import {abrufLaeuft} from "./abruf.js";
import {lesenDannBestellen, senden, sendenBeides} from "./auftrag.js";
import {ausserhalbEintraege, auswahlPruefen, auswahlTage, auswahlVerwerfen} from "./auswahl.js";
import {wegziehen} from "./bewegung.js";
import {fensterAbbrechen, fensterOeffnen} from "./fenster.js";
import {$, datumKurz, el, euro, kalenderwoche, montagVon} from "./grund.js";
import {guthabenHinweise, guthabenVorschau, saldo, saldoText} from "./guthaben.js";
import {auswahlAktualisieren, MAX_TAGE_AUFTRAG} from "./leiste.js";
import {menueDe, ungelesenLesbar} from "./tage.js";
import {uebersichtPfad} from "./zeitraum.js";
import {app, austauschbar, zustand} from "./zustand.js";

/* Die Häkchen gelten nur in diesem Fenster. Erst die Bestätigung entfernt Tage aus der Auswahl der Wochenansicht. */
export function abwahlFragen(f, anzahl, uebernehmen) {
  const frage = el("dialog", {closedBy: "any", "aria-labelledby": "abwahl-titel", id: "abwahl-frage"});
  const zurueck = el("button", {klasse: "knopf", type: "button", onclick: () => frage.close()}, "Zurück zur Vorschau");
  const schliessen = (speichern) => {
    frage.close();
    if (speichern) uebernehmen();
    f.close();
  };
  frage.append(el("div", {klasse: "kopf"}, el("h2", {id: "abwahl-titel"}, `${anzahl} ${anzahl === 1 ? "Tag" : "Tage"} wirklich abwählen?`)),
    el("p", {}, "Das ändert nur deine Auswahl. Es wird nichts bestellt oder abbestellt."),
    el("div", {klasse: "zeile"},
      el("button", {klasse: "knopf haupt", type: "button", onclick: () => schliessen(true)}, "Abwahl übernehmen"),
      el("button", {klasse: "knopf", type: "button", onclick: () => schliessen(false)}, "Bisherige Auswahl behalten"), zurueck));
  f.append(frage);
  frage.addEventListener("close", () => frage.remove(), {once: true});
  wegziehen(frage);  // am Handy ein Blatt wie die Vorschau: wegziehen führt wie Escape zu ihr zurück
  frage.showModal();
  zurueck.focus();
}

export function vorschauFenster(ab, be, hinweis = null, {kuerzen = null, zeitraum = null} = {}) {
  const abwahl = new Set(), kaesten = new Map(), aussen = new Set(ausserhalbEintraege());
  const hinweise = el("div", {}), status = el("p", {klasse: "meldung", id: "lesen-status", role: "status", hidden: true});
  const liste = el("div", {klasse: "v-liste"}, status, hinweis, hinweise);
  const ok = el("button", {klasse: "knopf haupt", type: "button", id: "bestaetigen"});
  const abbrechen = el("button", {klasse: "knopf", type: "button",
    onclick: () => fensterAbbrechen(f)}, kuerzen ? "Schließen" : "Abbrechen");
  const titel = ab && be ? "abbestellen und bestellen" : ab ? "abbestellen" : "bestellen";
  const f = fensterOeffnen(kuerzen ? "Auswahl verkleinern" : "Vorschau: " + titel, liste, el("div", {klasse: "zeile v-aktionen"}, kuerzen ? null : ok, abbrechen));
  const konten = zeitraum?.konten || {...zustand.auswahlKonto};
  let version = 0;
  function uebernehmen() {
    if (!zeitraum && !abwahl.size) return;
    if (zeitraum) {
      // Beim Verkleinern zeigt die Tabelle nur den zu großen Teil. Die Gegenaktion bleibt gewählt.
      for (const tag of kuerzen ? zeitraum.auswahl : aktiv) {
        if (abwahl.has(tag)) continue;
        const id = tag.split("|")[0];
        zustand.auswahl.add(tag);
        zustand.auswahlKonto[id] = konten[id];
      }
    } else {
      for (const tag of abwahl) zustand.auswahl.delete(tag);
    }
    abwahl.clear();
    auswahlAktualisieren();
  }
  f.oncancel = (e) => {
    if (!abwahl.size) return;
    e.preventDefault();
    abwahlFragen(f, abwahl.size, uebernehmen);
  };

  function kasten(tage, name, text, einzeln = false) {
    const feld = el("input", {type: "checkbox", klasse: einzeln ? "gruppenkasten v-abwahl" : "gruppenkasten", checked: true,
      "aria-label": name, onchange: () => {
        for (const tag of tage) {
          if (feld.checked) abwahl.delete(tag); else abwahl.add(tag);
        }
        for (const [k, gruppe] of kaesten) {
          const n = gruppe.filter((tag) => abwahl.has(tag)).length;
          k.checked = !n;
          k.indeterminate = n > 0 && n < gruppe.length;
        }
        if (kuerzen) grenzeAnzeigen(); else aktualisieren();
      }});
    kaesten.set(feld, tage);
    return el("label", {klasse: "v-wahl"}, text, feld);
  }
  if (aussen.size) liste.append(kasten([...aussen], "Alle außerhalb", `Alle außerhalb (${aussen.size})`));
  const aktiv = new Set();
  function tabelle(t, aktion) {
    const tbody = t.tBodies[0], wochen = new Map();
    for (const z of [...tbody.rows]) {
      const s = z.dataset.tag, datum = s.split("|")[1], m = montagVon(datum);
      aktiv.add(s);
      if (!wochen.has(m)) wochen.set(m, []);
      wochen.get(m).push(z);
      const name = z.querySelector("strong").textContent;
      if (aussen.has(s)) z.querySelector(".v-tag").append(el("div", {klasse: "muted small"}, "außerhalb"));
      z.querySelector(".v-preis").append(kasten([s], `${name} ${datumKurz(datum)} · ${aktion}`, null, true));
      const wirkung = z.querySelector(".v-aktion");
      wirkung.replaceChildren(el("span", {klasse: "v-ein"}, ...wirkung.childNodes), el("span", {klasse: "v-aus"}, "Abgewählt"));
    }
    for (const m of [...wochen.keys()].sort()) {
      const zeilen = wochen.get(m).sort((a, b) => a.dataset.tag.split("|")[1].localeCompare(b.dataset.tag.split("|")[1]));
      const kw = "KW " + kalenderwoche(m);
      const woche = kasten(zeilen.map((z) => z.dataset.tag), `${kw} · ${aktion}`, `Woche (${zeilen.length})`);
      tbody.append(el("tr", {klasse: "v-woche"}, el("th", {colSpan: 4}, el("div", {klasse: "v-gruppe"}, kw, woche))), ...zeilen);
    }
    liste.append(t);
  }
  const abschnitt = (id, klasse = "") => {
    const h = el("h3", {klasse: "vorschau-teil " + klasse, id: "vorschau-" + id});
    liste.append(h);
    return h;
  };
  // Oberhalb des Auftragslimits gibt es noch keine geprüften Preise und keinen Sendeknopf.
  function grenzeAnzeigen() {
    const n = [...aktiv].filter((tag) => !abwahl.has(tag)).length;
    const grenze = kuerzen.maxEssen;
    const weitere = zeitraum ? zeitraum.auswahl.size - aktiv.size : 0;
    const andereAktion = kuerzen.aktion === "bestellen" ? "Abbestellen" : "Bestellen";
    hinweise.replaceChildren(el("p", {klasse: "meldung", role: "status"},
      `${n} zum ${kuerzen.aktion === "bestellen" ? "Bestellen" : "Abbestellen"} gewählt. ` +
      (weitere ? `Zum ${andereAktion} ${weitere === 1 ? "bleibt 1 Tag" : `bleiben ${weitere} Tage`} ausgewählt. ` : "") +
      `Die Vorschau prüft höchstens ${MAX_TAGE_AUFTRAG} je Auftrag. ` +
      `Pro Auftrag sind bis zu ${grenze} Essen möglich. ` +
      (n > grenze ? `Verkleinere die Auswahl auf ${grenze} Tage, damit alle in einen Auftrag passen.` : "Übernimm die Abwahl beim Schließen und öffne die Vorschau erneut.")));
  }
  if (kuerzen) {
    const {tage, aktion, kinder} = kuerzen;
    const namen = new Map(kinder.map((k) => [k.id, k.name]));
    tabelle(el("table", {klasse: "vorschau-tabelle"}, el("tbody", {}, tage.map(({kind, datum}) =>
      el("tr", {"data-tag": kind + "|" + datum},
        el("td", {klasse: "v-kind"}, el("strong", {}, namen.get(kind))),
        el("td", {klasse: "v-tag"}, datumKurz(datum)),
        el("td", {klasse: "v-aktion"}, "Noch nicht geprüft"),
        el("td", {klasse: "v-preis"}))))), aktion);
  }
  const abTitel = ab && be && abschnitt("abbestellen", "abbestellen");
  if (ab) tabelle(vorschauTabelle(ab.v, "abbestellen", ab.trotz), "abbestellen");
  const beTitel = be?.v && (ab || be.lesen.length) && abschnitt(ab ? "bestellen" : "sicher");
  if (be?.v) tabelle(vorschauTabelle(be.v, "bestellen", []), "bestellen");
  const lesenTitel = be?.v && be.lesen.length && abschnitt("lesen");
  if (be?.lesen.length) tabelle(lesenTabelle(be.lesen), "lesen und bestellen");
  const weitere = [...aussen].filter((s) => !aktiv.has(s));
  if (weitere.length) {
    const namen = Object.fromEntries(zustand.kinder.map((k) => [k.id, k.name]));
    liste.append(el("h3", {klasse: "vorschau-teil"}, "Außerhalb · bei dieser Aktion unverändert"));
    for (const s of weitere) {
      const [id, datum] = s.split("|");
      const stand = ({bestellt: "bestellt", nicht_bestellt: "nicht bestellt"})[zustand.preise[s]?.status] || "Stand unbekannt";
      liste.append(kasten([s], null, `${namen[id]} ${datumKurz(datum)} · ${stand}`));
    }
  }

  // Der Dienst bindet die Bestätigung an genau die verbleibenden Kinder, Menüs und Preise.
  async function aktualisieren() {
    const nr = ++version;
    ok.disabled = true;
    ok.textContent = "Vorschau wird aktualisiert …";
    status.hidden = true;
    const behalten = (t) => !abwahl.has(t.kind + "|" + t.datum);
    async function teil(alt) {
      if (!alt) return null;
      const tage = alt.tage.filter(behalten), lesen = alt.lesen.filter(behalten);
      if (!tage.length) return lesen.length ? {...alt, v: null, tage, lesen, gewaehlt: []} : null;
      const aktion = alt.v.aktion;
      const r = await app.api("POST", "vorschau", {aktion, tage, konten: Object.fromEntries(tage.map((t) => [t.kind, konten[t.kind]]))});
      if (!r.ok) throw new Error(r.daten.fehler);
      const v = r.daten;
      // Eine Änderung seit dem Öffnen darf nicht unter einer unveränderten Tabellenzeile bestätigt werden.
      const vorher = new Map(alt.v.kinder.flatMap((k) => k.tage.map((t) => [k.kind + "|" + t.datum, t])));
      const erwartet = new Set(tage.map((t) => t.kind + "|" + t.datum));
      const gleich = v.aktion === aktion && v.kinder.every((k) => k.tage.every((t) => {
        const tag = k.kind + "|" + t.datum;
        if (!erwartet.delete(tag)) return false;
        const a = vorher.get(tag);
        return a && ["art", "preis_cent", "menue", "gericht", "bestellfrist_vorbei"].every((feld) => a[feld] === t[feld]);
      }));
      if (!gleich || erwartet.size) throw new Error("Der Stand hat sich geändert. Bitte öffne die Vorschau erneut.");
      return {...alt, v, tage, lesen, gewaehlt: alt.gewaehlt.filter(behalten), trotz: fristTrotz(v)};
    }
    try {
      const [a, b] = await Promise.all([teil(ab), teil(be)]);
      if (version === nr && liste.isConnected && f.open) anzeigen(a, b);
    } catch (fehler) {
      if (version !== nr || !liste.isConnected || !f.open) return;
      ok.textContent = "Vorschau nicht möglich";
      hinweise.replaceChildren(el("p", {klasse: "meldung schlecht"}, fehler.message));
      liste.scrollTop = 0;
    }
  }

  function anzeigen(a, b) {
    const na = a?.v.anzahl || 0, nb = b?.v?.anzahl || 0, nl = b?.lesen.length || 0;
    const tage = (n) => `${n} ${n === 1 ? "Tag" : "Tage"}`;
    if (abTitel) abTitel.textContent = `Abbestellen (${tage(na)})`;
    if (beTitel) beTitel.textContent = `${ab ? "Bestellen" : "Sicher"} (${tage(nb)})`;
    if (lesenTitel) lesenTitel.textContent = `Lesen und gleich bestellen (${tage(nl)})`;
    hinweise.replaceChildren();
    if (nl) hinweise.append(el("p", {klasse: "meldung", id: "lesen-hinweis"},
      (nb ? `${nb} Essen zuletzt gelesen zu ${euro(b.v.summe_cent)}. ` : "") + `${tage(nl)} ${nl === 1 ? "wird" : "werden"} beim Bestellen gelesen und gleich bestellt, wenn MensaMax ${nl === 1 ? "ihn" : "sie"} anbietet. `
      + `Bei dieser Auswahl gilt für ${nb ? "alle Tage" : nl === 1 ? "ihn" : "sie"} der Preis, den MensaMax beim Klick zeigt, auch wenn er höher oder unbekannt ist. Abweichungen stehen danach im Ergebnis.`));
    if (!nl && (a || b)) hinweise.append(guthabenVorschau((b || a).kinder, a?.v, b?.v));
    if (a) hinweise.append(...vorschauHinweise(a.v, a.trotz, "abbestellen", a.kinder));
    if (b?.v) hinweise.append(...vorschauHinweise(b.v, [], "bestellen", b.kinder, a?.v));
    $("#fenster-titel").textContent = "Vorschau: " + (a && !b ? "abbestellen" : b && !a ? "bestellen" : titel);
    const verb = a?.trotz.length ? "trotzdem abbestellen" : "abbestellen";
    ok.disabled = Boolean(a?.v.pause || b?.v?.pause || (a && !na) || (b && !nb && !nl) || (!a && !b));
    if (nl) ok.textContent = (nb ? `${nb} bestellen + ` : "") + `${nl} lesen und bestellen`;
    else if (a && b) ok.textContent = `${nb} Essen bestellen und ${na} ${verb} (${saldoText(saldo(a.v, b.v))})`;
    else if (a) ok.textContent = `${na} Essen ${verb} (${saldoText(saldo(a.v))})`;
    else if (b) ok.textContent = `${nb} Essen bestellen (${b.v.ohne_preis ? "Betrag offen" : euro(b.v.summe_cent)})`;
    else ok.textContent = "Keine Tage gewählt";
    ok.title = nl ? `${app.name} liest jede Woche bei MensaMax und bestellt gleich alles, was angeboten wird.` : a && b
      ? `Zuerst abbestellen, danach bestellen. ${app.name} prüft das Ergebnis bei MensaMax.`
      : `${app.name} sendet nur die angehakten Aktionen und prüft das Ergebnis bei MensaMax.`;
    ok.onclick = () => {
      if (ok.disabled) return;
      if (nl && abrufLaeuft()) {
        status.hidden = false;
        status.textContent = "Es läuft gerade ein MensaMax-Abruf. Bitte kurz warten und erneut bestätigen. Es wurde nichts gesendet.";
        liste.scrollTop = 0;
        return;
      }
      uebernehmen();
      if (nl) return lesenDannBestellen(b, ok, status);
      if (a && b) return sendenBeides(a, b, ok);
      const teil = a || b;
      return senden(teil.v, teil.v.aktion, teil.tage, teil.gewaehlt, ok, teil.trotz);
    };
  }
  if (kuerzen) grenzeAnzeigen(); else anzeigen(ab, be);
  f.scrollTop = 0;
}

/* Liest den aktuellen Stand, prüft die Auswahl und holt die Vorschau des Dienstes für eine Aktion. Rückgabe: {v, tage, gewaehlt, trotz}, {leer: true}
   (nur mit leerOk: unter den gewählten Tagen ist für diese Aktion keiner) oder null, wenn ein Fenster mit dem Grund gezeigt wurde. */
export async function vorschauLaden(aktion, {leerOk = false, lesenOk = false, nur = null, fest = null} = {}) {
  const marke = zustand.dialogNr, adresse = location.hash;
  const offen = $("#fenster").open;
  const zeitraum = fest?.konten ? fest : null;
  const verfallen = () => {
    if (zustand.dialogNr !== marke || location.hash !== adresse || (offen && !$("#fenster").open)) return true;
    if (!zeitraum) return false;
    // Eine zwischenzeitliche manuelle Wahl oder ein anderer Zeitraum hat Vorrang vor dem Vorschlag.
    if (zustand.laedt || zustand.auswahl.size) return true;
    const jetzt = zeitraum.stati.flatMap(austauschbar.wochenTage);
    return jetzt.length !== zeitraum.auswahl.size || jetzt.some(({schluessel: s}) =>
      !zeitraum.auswahl.has(s) || zustand.menueTag[s] !== zeitraum.menue[s]);
  };
  const aktuell = await app.api("GET", uebersichtPfad());
  if (verfallen()) return null;
  if (!aktuell.ok) { fensterOeffnen("Vorschau nicht möglich", el("p", {klasse: "meldung schlecht"}, "Der aktuelle Stand konnte nicht geladen werden. Es wurde nichts gesendet. " + aktuell.daten.fehler)); return null; }
  const verworfen = auswahlPruefen(aktuell.daten.kinder, zeitraum);
  if (verworfen.length) {
    fensterOeffnen("Auswahl verworfen", el("p", {}, `${verworfen.join(", ")}: Das Kind oder sein MensaMax-Konto wurde geändert oder entfernt. Die Auswahl dafür wurde verworfen. Bitte die Tage neu ankreuzen.`));
    app.neuLaden();
    return null;
  }
  const wunsch = aktion === "bestellen" ? "nicht_bestellt" : "bestellt";  // je Aktion nur die passenden Tage der Auswahl
  const tage = auswahlTage(fest).filter((t) => ((zustand.preise || {})[t.kind + "|" + t.datum] || {}).status === wunsch && (!nur || nur.has(t.kind + "|" + t.datum)))  // nur: nach dem Lesen gilt nie ein Tag, den die Vorschau vorher nicht zeigte
    .map((t) => { const m = aktion === "bestellen" ? (fest ? fest.menue : zustand.menueTag)[t.kind + "|" + t.datum] : null; return m ? {...t, menue: m} : t; });  // Menü je Tag nur beim Bestellen und nur, wenn gewählt
  // Ungelesene Tage (nur beim Bestellen): Der Dienst kennt ihren Stand nicht, sie gehen nie in die Vorschau des Dienstes, sondern werden erst gelesen.
  const lesen = lesenOk && aktion === "bestellen" ? auswahlTage(fest).filter((t) => ((zustand.preise || {})[t.kind + "|" + t.datum] || {}).status === "unbekannt" && ungelesenLesbar(t.kind + "|" + t.datum))
    .map((t) => { const m = (fest ? fest.menue : zustand.menueTag)[t.kind + "|" + t.datum]; return m ? {...t, menue: m} : t; }) : [];  // das gewählte Menü gilt auch für einen ungelesenen Tag
  const kontenAlle = Object.fromEntries(Object.entries(zeitraum?.konten || zustand.auswahlKonto).filter(([id]) => [...tage, ...lesen].some((t) => t.kind === id)));  // für den Dienst: Zuordnung beim Ankreuzen
  function verkleinern(maxEssen) {
    vorschauFenster(null, null, null, {zeitraum, kuerzen: {tage: [...tage, ...lesen], aktion, kinder: aktuell.daten.kinder, maxEssen}});
    return null;
  }
  if (tage.length + lesen.length > MAX_TAGE_AUFTRAG) return verkleinern(zustand.status.max_essen);
  if (!tage.length && lesen.length) return {v: null, tage, gewaehlt: [], trotz: [], lesen, konten: kontenAlle, kinder: aktuell.daten.kinder};
  if (!tage.length) {
    if (leerOk) return {leer: true};
    fensterOeffnen("Nichts gewählt", el("p", {}, aktion === "bestellen" ? "Unter den gewählten Tagen ist keiner noch nicht bestellt." : "Unter den gewählten Tagen ist keiner bestellt."));
    return null;
  }
  const konten = Object.fromEntries(Object.entries(zeitraum?.konten || zustand.auswahlKonto).filter(([id]) => tage.some((t) => t.kind === id)));
  const r = await app.api("POST", "vorschau", {aktion, tage, konten});  // der Dienst prüft die beim Ankreuzen gemerkte Zuordnung
  if (r.status === 409 && r.daten.verworfen) {
    for (const id of r.daten.verworfen) auswahlVerwerfen(id);
    if (verfallen()) return null;
    fensterOeffnen("Auswahl verworfen", el("p", {}, r.daten.fehler));
    app.neuLaden();
    return null;
  }
  if (verfallen()) return null;
  if (r.status === 400 && r.daten.max_essen) return verkleinern(r.daten.max_essen);
  if (!r.ok) { fensterOeffnen("Vorschau nicht möglich", el("p", {klasse: "meldung schlecht"}, r.daten.fehler)); return null; }
  const v = r.daten;
  const gewaehlt = v.kinder.flatMap((k) => k.tage.filter((t) => t.art === aktion).map((t) => ({kind: k.kind, datum: t.datum, preis_cent: t.preis_cent, ...(t.menue ? {menue: t.menue} : {})})));  // menue: das Menü, das die Vorschau gezeigt hat
  return {v, tage, gewaehlt, trotz: fristTrotz(v), lesen, konten: kontenAlle, kinder: aktuell.daten.kinder};  // kinder: der eben gelesene Stand, für die Guthabenwarnung der Vorschau
}

/* --- Ungelesene Tage direkt bestellen ------------------------------------------------------------------------------ */
/* Die Vorschau mit ungelesenen Tagen: Für sie steht noch kein Preis fest. Mit der Bestätigung liest der Dienst je Woche die Seite und bestellt gleich alles, was
   MensaMax anbietet, zum Preis, den MensaMax dabei zeigt (Entscheidung vom 21.12.2026, lesenDannBestellen; gemeinsamer Bestellkern: vorschau.durchgang_vorschau).
   Abweichende oder unbekannte Preise stehen danach im Ergebnis. */
export function lesenTabelle(lesen) {
  const namen = Object.fromEntries((zustand.kinder || []).map((k) => [k.id, k.name]));
  return el("table", {klasse: "vorschau-tabelle", id: "lesen-tabelle"}, el("thead", {}, el("tr", {}, el("th", {scope: "col"}, "Kind"), el("th", {scope: "col"}, "Tag"), el("th", {scope: "col"}, "Aktion"), el("th", {scope: "col", klasse: "v-preis"}, "Preis"))),
    el("tbody", {}, lesen.map((t) => el("tr", {"data-tag": t.kind + "|" + t.datum, "data-lesen": t.kind + "|" + t.datum},
      el("td", {klasse: "v-kind"}, el("strong", {}, namen[t.kind] || t.kind)), el("td", {klasse: "v-tag"}, datumKurz(t.datum)),
      el("td", {klasse: "v-aktion"}, "Lesen und bestellen", el("span", {klasse: "muted small"}, "bestellt, wenn MensaMax den Tag anbietet")),
      el("td", {klasse: "v-preis"}, "Preis laut MensaMax")))));
}

/* Die Tabelle der Vorschau: je Kind und Tag, was gesendet wird. */
export function vorschauTabelle(v, aktion, trotz) {
  const zeilen = v.kinder.flatMap((k) => k.tage.map((t) => {
    const menue = t.menue || menueDe(k.kind);
    return el("tr", {"data-tag": k.kind + "|" + t.datum},
      el("td", {klasse: "v-kind"}, el("strong", {}, k.name),
        menue ? el("span", {klasse: "muted small", "data-vorschau-menue": k.kind}, menue) : null,
        t.gericht ? el("span", {klasse: "muted small", "data-vorschau-gericht": k.kind}, t.gericht) : null),
      el("td", {klasse: "v-tag"}, datumKurz(t.datum)),
      el("td", {klasse: "v-aktion"}, t.art === aktion ? (aktion === "bestellen" ? "Bestellen" : "Abbestellen") : "Nichts tun", el("span", {klasse: "muted small"}, t.text),
        trotz.includes(t.datum) && t.art === "abbestellen" ? el("span", {klasse: "small warnung-frist"}, "Bestellfrist vorbei, danach kein erneutes Bestellen") : null),
      el("td", {klasse: "v-preis"}, t.art === aktion ? euro(t.preis_cent) : ""));
  }));
  return el("table", {klasse: "vorschau-tabelle"}, el("thead", {}, el("tr", {}, el("th", {scope: "col"}, "Kind"), el("th", {scope: "col"}, "Tag"), el("th", {scope: "col"}, "Aktion"), el("th", {scope: "col", klasse: "v-preis"}, "Preis"))), el("tbody", {}, zeilen));
}

export function vorschauHinweise(v, trotz, aktion, kinder, ab = null) {
  const hinweise = [];
  if (aktion === "bestellen") hinweise.push(...guthabenHinweise(v, kinder, ab));
  if (v.pause) hinweise.push(el("p", {klasse: "meldung schlecht"}, v.pause));  // der Seitencheck stoppt alle Klicks, auch Abbestellungen
  if (v.ohne_preis) hinweise.push(el("p", {klasse: "meldung"}, `${v.ohne_preis} Essen ohne erkennbaren Preis.`));
  if (trotz.length) hinweise.push(fristWarnung(v, trotz));
  return hinweise;
}

export async function vorschau(aktion, zeitraum) {
  const geladen = await vorschauLaden(aktion, {lesenOk: true, fest: zeitraum});
  if (!geladen) return;
  if (aktion === "abbestellen") vorschauFenster(geladen, null, null, {zeitraum});
  else vorschauFenster(null, geladen, null, {zeitraum});
}

/* Bestellen und Abbestellen in einem Zug: eine Vorschau mit beiden Teilen und einer Bestätigung. Gesendet wird danach nacheinander, erst das
   Abbestellen, dann das Bestellen (zwei Aufträge mit eigener Kennung). Ist der erste nicht sicher ausgeführt, bleibt der zweite ungesendet. */
export async function vorschauBeides(zeitraum) {
  // Beide Teile entstehen aus derselben beim Start festgehaltenen Auswahl samt Menüwahl: Ein Hin und Zurück während des Ladens (Tag an, Tag aus) kann so
  // keinen Teil aus einem anderen Stand bauen. Weicht die Auswahl am Ende ab, wird die Vorschau verworfen.
  const stand = () => JSON.stringify([[...zustand.auswahl].sort(), zustand.menueTag]);
  const vorher = stand();
  const fest = zeitraum || {auswahl: new Set(zustand.auswahl), menue: {...zustand.menueTag}};
  const ab = await vorschauLaden("abbestellen", {leerOk: true, fest});
  if (!ab) return;
  const be = await vorschauLaden("bestellen", {leerOk: true, fest});
  if (!be) return;
  if (stand() !== vorher) {  // während des Ladens wurde angehakt oder abgewählt: die Teile passen nicht mehr zusammen, nichts davon zeigen
    fensterOeffnen("Auswahl geändert", el("p", {klasse: "meldung", id: "auswahl-geaendert"}, "Die Auswahl hat sich beim Laden der Vorschau geändert. Es wurde nichts gesendet. Bitte die Aktion noch einmal starten."),
      el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Schließen"));
    return;
  }
  if (ab.leer && be.leer) { fensterOeffnen("Nichts gewählt", el("p", {}, "Unter den gewählten Tagen ist keiner bestellt oder noch nicht bestellt.")); return; }
  vorschauFenster(ab.leer ? null : ab, be.leer ? null : be, null, {zeitraum});
}

/* Abbestellen nach Ablauf der Bestellfrist (aus homebase, Entscheidung des Nutzers vom 14.12.2026): MensaMax löscht dann nur nach
   Rückfrage, und danach geht kein erneutes Bestellen. Die Vorschau nennt das vorher; erst die Bestätigung sendet trotz_frist, und nur
   für diese Tage beantwortet der Dienst die Rückfrage mit „Ja“. */
export function fristTrotz(v) {
  if (v?.aktion !== "abbestellen") return [];
  return [...new Set(v.kinder.flatMap((k) => k.tage.filter((t) => t.art === "abbestellen" && t.bestellfrist_vorbei).map((t) => t.datum)))].sort();
}

export function fristWarnung(v, tage) {
  const titel = (d) => v.kinder.flatMap((k) => k.tage).find((t) => t.datum === d)?.titel || datumKurz(d);
  return el("p", {klasse: "meldung schlecht warnung-frist", id: "frist-warnung"},
    `Bestellfrist vorbei für ${tage.map(titel).join(", ")}: MensaMax fragt beim Abbestellen nach, und ${app.name} antwortet mit „Ja“. Danach ist kein erneutes Bestellen für ${tage.length > 1 ? "diese Tage" : "diesen Tag"} möglich.`);
}

Object.assign(austauschbar, {vorschau, vorschauBeides});
