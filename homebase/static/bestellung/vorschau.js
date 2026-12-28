/* Vorschau vor jedem Senden, auch für ungelesene Tage und die kombinierte Aktion. */
import {abrufLaeuft} from "./abruf.js";
import {lesenDannBestellen, senden, sendenBeides} from "./auftrag.js";
import {auswahlPruefen, auswahlTage, auswahlVerwerfen} from "./auswahl.js";
import {wegziehen, zahlenRollen} from "./bewegung.js";
import {fensterAbbrechen, fensterFuss, fensterMessen, fensterOeffnen, schliessenKnopf} from "./fenster.js";
import {$, datumKurz, el, euro} from "./grund.js";
import {guthabenHinweise, guthabenVorschau, saldo, saldoText} from "./guthaben.js";
import {nichtImFenster} from "./laufend.js";
import {auswahlAktualisieren, MAX_TAGE_AUFTRAG} from "./leiste.js";
import {ungelesenLesbar} from "./tage.js";
import {eintraegeAus, eintraegeOffen, vorschauWochen} from "./vorschauwochen.js";
import {uebersichtPfad} from "./zeitraum.js";
import {app, austauschbar, zustand} from "./zustand.js";

/* Die Häkchen gelten nur in diesem Fenster. Erst die Bestätigung entfernt Tage aus der Auswahl der Wochenansicht. */
export function abwahlFragen(f, anzahl, uebernehmen) {
  const frage = el("dialog", {closedBy: "any", "aria-labelledby": "abwahl-titel", id: "abwahl-frage"});
  const zurueck = schliessenKnopf("Zurück zur Vorschau", {onclick: () => frage.close()});
  const schliessen = (speichern) => {
    frage.close();
    if (speichern) uebernehmen();
    f.close();
  };
  frage.append(el("div", {klasse: "kopf"}, el("h2", {id: "abwahl-titel"}, `${anzahl} ${anzahl === 1 ? "Tag" : "Tage"} wirklich abwählen?`)),
    el("p", {}, "Das ändert nur deine Auswahl. Es wird nichts bestellt oder abbestellt."),
    fensterFuss(zurueck, el("button", {klasse: "knopf", type: "button", onclick: () => schliessen(false)}, "Bisherige Auswahl behalten"),
      el("button", {klasse: "knopf haupt", type: "button", onclick: () => schliessen(true)}, "Abwahl übernehmen")));
  f.append(frage);
  frage.addEventListener("close", () => frage.remove(), {once: true});
  wegziehen(frage);  // am Handy ein Blatt wie die Vorschau: wegziehen führt wie Escape zu ihr zurück
  frage.showModal();
  fensterMessen(frage);
  zurueck.focus({preventScroll: true});  // erst die Erklärung lesen, auch in einem niedrigen Fenster
}

/* Gewählte Tage, die nicht zur Aktion passen: je Stand ein Satz, egal in welcher Woche sie liegen. */
function unveraendert(tage) {
  const zahlen = {bestellt: 0, nicht_bestellt: 0, unbekannt: 0};
  for (const s of tage) zahlen[zustand.preise?.[s]?.status in zahlen ? zustand.preise[s].status : "unbekannt"] += 1;
  const grund = {bestellt: ["ist schon bestellt", "sind schon bestellt"], nicht_bestellt: ["ist nicht bestellt", "sind nicht bestellt"], unbekannt: ["hat keinen aktuellen Stand", "haben keinen aktuellen Stand"]};
  return Object.entries(zahlen).filter(([, n]) => n).map(([stand, n]) => el("p", {klasse: "v-unveraendert muted small", "data-stand": stand},
    n === 1 ? `1 weiterer gewählter Tag ${grund[stand][0]} und bleibt unverändert.` : `${n} weitere gewählte Tage ${grund[stand][1]} und bleiben unverändert.`));
}

export function vorschauFenster(ab, be, hinweis = null, {kuerzen = null, zeitraum = null} = {}) {
  const abwahl = new Set(), kaesten = new Map();
  const reihe = el("p", {klasse: "meldung", id: "eingereiht", role: "status", hidden: true});  // füllt laufend.js
  const hinweise = el("div", {klasse: "v-meldungen"}), status = el("p", {klasse: "meldung", id: "lesen-status", role: "status", hidden: true});
  const liste = el("div", {klasse: "v-liste"}, kuerzen ? null : reihe, status, hinweis, hinweise);
  const okText = el("span");  // eigener Knoten: Der Knopf ordnet seine Kinder nebeneinander an, rollende Zahlen brauchen fortlaufenden Text
  const ok = el("button", {klasse: "knopf haupt", type: "button", id: "bestaetigen"}, okText);
  const abbrechen = schliessenKnopf(kuerzen ? "Schließen" : "Abbrechen", {onclick: () => fensterAbbrechen(f)});
  const titel = ab && be ? "abbestellen und bestellen" : ab ? "abbestellen" : "bestellen";
  const fuss = fensterFuss(abbrechen, kuerzen ? null : ok);
  fuss.classList.add("v-aktionen");
  const f = fensterOeffnen(kuerzen ? "Auswahl verkleinern" : "Vorschau: " + titel, liste, fuss);
  nichtImFenster();
  const konten = zeitraum?.konten || {...zustand.auswahlKonto};
  let version = 0, warten = null, zahlen = new Map();  // zahlen: zuletzt gezeigte Texte mit Zahlen, von dort rollen sie zum neuen Wert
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

  const wochen = [];  // auffrischen() je Abschnitt
  function kasten(tage, name, {einzeln = false, ...eigenschaften}, ...inhalt) {
    const feld = el("input", {type: "checkbox", klasse: einzeln ? "v-abwahl" : "gruppenkasten", checked: true,
      "aria-label": name, onchange: () => {
        for (const tag of tage) {
          if (feld.checked) abwahl.delete(tag); else abwahl.add(tag);
        }
        for (const [k, gruppe] of kaesten) {
          const n = gruppe.filter((tag) => abwahl.has(tag)).length;
          k.checked = !n;
          k.indeterminate = n > 0 && n < gruppe.length;
        }
        for (const auffrischen of wochen) auffrischen();
        if (kuerzen) grenzeAnzeigen(); else aktualisieren();
      }});
    kaesten.set(feld, tage);
    return el("label", eigenschaften, ...inhalt, feld);
  }
  const aktiv = new Set();
  function anhaengen(eintraege, aktion, id) {
    for (const e of eintraege) aktiv.add(e.tag);
    const teil = vorschauWochen(eintraege, {aktion, id, abwahl, kasten, geprueft: !kuerzen});
    wochen.push(teil.auffrischen);
    liste.append(teil.knoten);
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
    anhaengen(eintraegeOffen(kuerzen.tage, kuerzen.kinder), kuerzen.aktion, "wochen-kuerzen");
  }
  const abTitel = ab && be && abschnitt("abbestellen", "abbestellen");
  if (ab) anhaengen(eintraegeAus(ab.v, ab.trotz), "abbestellen", "wochen-abbestellen");
  const beTitel = be?.v && (ab || be.lesen.length) && abschnitt(ab ? "bestellen" : "sicher");
  if (be?.v) anhaengen(eintraegeAus(be.v, []), "bestellen", "wochen-bestellen");
  const lesenTitel = be?.v && be.lesen.length && abschnitt("lesen");
  if (be?.lesen.length) anhaengen(eintraegeOffen(be.lesen, zustand.kinder), "lesen und bestellen", "wochen-lesen");
  hinweise.after(...unveraendert([...zustand.auswahl].filter((s) => !aktiv.has(s))));

  // Der Dienst bindet die Bestätigung an genau die verbleibenden Kinder, Menüs und Preise.
  async function aktualisieren() {
    const nr = ++version;
    ok.disabled = true;
    // Meist ist die Antwort sofort da: Dann rollen die Zahlen im Knopf vom alten zum neuen Wert. Erst wenn sie auf sich warten lässt, steht das dort.
    clearTimeout(warten);
    warten = setTimeout(() => { okText.textContent = "Vorschau wird aktualisiert …"; }, 400);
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
      if (version !== nr || !liste.isConnected || !f.open) return;
      clearTimeout(warten);
      anzeigen(a, b);
      zahlenZeigen();
    } catch (fehler) {
      if (version !== nr || !liste.isConnected || !f.open) return;
      clearTimeout(warten);
      okText.textContent = "Vorschau nicht möglich";
      hinweise.replaceChildren(el("p", {klasse: "meldung schlecht"}, fehler.message));
      f.scrollTop = liste.scrollTop = 0;
    }
  }

  // Nach jeder Abwahl rollen die Zahlen im Knopf, in den Überschriften und im Guthaben. Beim Öffnen gibt es noch keinen alten Wert.
  function zahlenZeigen() {
    const knoten = new Map([["knopf", okText], ["ab", abTitel], ["be", beTitel], ["lesen", lesenTitel]].filter(([, k]) => k));
    for (const zeile of hinweise.querySelectorAll("[data-konto]")) {
      [...zeile.querySelectorAll(".zahl-bestellen, .zahl-abbestellen, [data-betrag]")].forEach((k, i) => knoten.set(`${zeile.dataset.konto}|${i}`, k));
    }
    const vorher = zahlen;
    zahlen = new Map([...knoten].map(([name, k]) => [name, k.textContent]));
    for (const [name, k] of knoten) if (vorher.has(name)) zahlenRollen(k, vorher.get(name));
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
    if (nl) okText.textContent = (nb ? `${nb} bestellen + ` : "") + `${nl} lesen und bestellen`;
    else if (a && b) okText.textContent = `${nb} Essen bestellen und ${na} ${verb} (${saldoText(saldo(a.v, b.v))})`;
    else if (a) okText.textContent = `${na} Essen ${verb} (${saldoText(saldo(a.v))})`;
    else if (b) okText.textContent = `${nb} Essen bestellen (${b.v.ohne_preis ? "Betrag offen" : euro(b.v.summe_cent)})`;
    else okText.textContent = "Keine Tage gewählt";
    ok.title = nl ? `${app.name} liest jede Woche bei MensaMax und bestellt gleich alles, was angeboten wird.` : a && b
      ? `Zuerst abbestellen, danach bestellen. ${app.name} prüft das Ergebnis bei MensaMax.`
      : `${app.name} sendet nur die angehakten Aktionen und prüft das Ergebnis bei MensaMax.`;
    ok.onclick = () => {
      if (ok.disabled) return;
      if (nl && abrufLaeuft() && !zustand.leseAuftraege.size) {
        status.hidden = false;
        status.textContent = "Es läuft gerade ein MensaMax-Abruf. Bitte kurz warten und erneut bestätigen. Es wurde nichts gesendet.";
        f.scrollTop = liste.scrollTop = 0;
        return;
      }
      uebernehmen();
      if (nl) return lesenDannBestellen(b, ok, status);
      if (a && b) return sendenBeides(a, b, ok);
      const teil = a || b;
      return senden(teil.v, teil.v.aktion, teil.tage, teil.gewaehlt, ok, teil.trotz);
    };
  }
  if (kuerzen) grenzeAnzeigen(); else { anzeigen(ab, be); zahlenZeigen(); }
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
/* Für sie steht in der Vorschau noch kein Preis fest. Mit der Bestätigung liest der Dienst je Woche die Seite und bestellt gleich alles, was
   MensaMax anbietet, zum Preis, den MensaMax dabei zeigt (Entscheidung vom 21.12.2026, lesenDannBestellen; gemeinsamer Bestellkern: vorschau.durchgang_vorschau).
   Abweichende oder unbekannte Preise stehen danach im Ergebnis. */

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
      fensterFuss(schliessenKnopf()));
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
