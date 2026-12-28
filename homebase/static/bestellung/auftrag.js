/* Bestätigte Aufträge senden, Fortschritt zeigen, abbrechen und bei unklarem Ausgang nachlesen (nie neu senden). */
import {abrufSperreAnwenden} from "./abruf.js";
import {auswahlAbziehen, auswahlVerwerfen} from "./auswahl.js";
import {fortschrittZeigen} from "./bewegung.js";
import {ergebnisAnzeigen, ergebnisListe, ergebnisZeigen, NICHT_GESENDET, quittieren} from "./ergebnis.js";
import {fensterFuss, fensterOeffnen, schliessenKnopf} from "./fenster.js";
import {$, el, kennung, montagVon} from "./grund.js";
import {auftragLesen, imFenster, nichtImFenster, planen} from "./laufend.js";
import {ergebnisMeldung, meldungEntfernen} from "./meldung.js";
import {preiseMerken, tagZu, uebersichtNormalisieren} from "./tage.js";
import {vorschauFenster} from "./vorschau.js";
import {app, zustand} from "./zustand.js";

const UNKLARE_TAGE = " Tage unter „Unklar“ wurden schon gesendet: bitte in MensaMax prüfen und nicht erneut bestellen.";
const ABBRUCH_NACH_MS = 700;  // ein Doppelklick auf „bestellen“ trifft „Bestellung abbrechen“ nie, auch wenn es unter dem Finger erscheint
const ERSTE_NACHFRAGE_MS = 500;  // dann kennt der Dienst den Auftrag, und der Fortschritt steht auch über der Ansicht (laufend.js)

/* Die bestätigte Vorschau, wie der Dienst sie beim Senden prüft (Tage, Menü, Einzelpreise, Summe, Konto). */
export function bestaetigung(v, gewaehlt) {
  return {aktion: v.aktion, tage: gewaehlt.map(({kind, datum, menue}) => ({kind, datum, ...(menue ? {menue} : {})})), summe_cent: v.summe_cent,
    preise: gewaehlt.map(({kind, datum, preis_cent}) => ({kind, datum, preis_cent})), konto_stand: v.konto_stand};
}

/* Solange ein Auftrag läuft, steht im Fenster „Bestellung abbrechen“ statt „Abbrechen“ (Entscheidung vom 20.12.2026): Schon gesendete Tage bleiben, danach
   wird nichts mehr bestellt oder abbestellt, und das Ergebnis zeigt den Bericht. Schließen des Fensters bricht nichts ab; das Ergebnis kommt dann als Meldung.
   Rückgabe: Funktion, die den gewohnten Knopf zurückbringt. */
export function abbruchAnbieten(knopf, id, status = null) {
  const zeile = knopf.closest(".v-aktionen");
  if (!zeile) return () => {};
  const andere = [...zeile.querySelectorAll("button")].filter((b) => b !== knopf && !b.hidden);
  for (const b of andere) b.hidden = true;
  const stopp = el("button", {klasse: "knopf gefahr", type: "button", id: "bestellung-abbrechen", disabled: true, onclick: async () => {
    stopp.disabled = true;
    stopp.textContent = "Wird abgebrochen …";
    const r = await app.api("POST", "bestellen/abbrechen", {anfrage_id: id});
    if (!stopp.isConnected) return;
    if (!r.ok) { stopp.disabled = false; stopp.textContent = "Bestellung abbrechen"; }
    else if (!r.daten.abgebrochen) stopp.textContent = "Schon fertig";  // das Ergebnis erscheint gleich
  }}, "Bestellung abbrechen");
  zeile.prepend(stopp);  // an die Stelle von „Abbrechen“, der Knopf mit dem Fortschritt bleibt rechts
  setTimeout(() => { stopp.disabled = false; }, ABBRUCH_NACH_MS);
  imFenster(id, knopf, status);
  return () => { nichtImFenster(id); stopp.remove(); for (const b of andere) b.hidden = false; };
}

/* Hinweis über dem Ergebnis, wenn die Familie den Auftrag abgebrochen hat. Er bestätigt nur, dass danach nichts mehr gesendet wurde: Schon gesendete Tage
   mit unklarem Ausgang stehen unter „Unklar“ und müssen in MensaMax geprüft werden (Review PR #38). */
export function abbruchHinweis(...teile) {
  const unklar = teile.some((e) => e && e.unklar && e.unklar.length);
  return "Die Bestellung wurde abgebrochen: Danach wurde nichts mehr gesendet. Was MensaMax bestätigt hat, bleibt bestehen."
    + (unklar ? UNKLARE_TAGE : "");
}

/* Hinweis über dem Ergebnis der kombinierten Aktion, wenn das Bestellen ungesendet blieb. */
export function stoppHinweis(stopp, abgebrochen, erster) { return stopp + (abgebrochen && erster.unklar?.length ? UNKLARE_TAGE : ""); }

/* Fragt während eines Auftrags den Stand der Tage ab (x von y bearbeitet). Rückgabe: Funktion zum Beenden. */
export function lesenFortschritt(id, melden, knopf) {
  let fertig = false, timer;
  async function nachsehen() {
    try {
      const r = await app.api("GET", "fortschritt/" + encodeURIComponent(id));
      if (fertig || !r.ok) return;
      if (r.daten.gesamt) {
        knopf.textContent = r.daten.bearbeitet === r.daten.gesamt ? "Ergebnis wird geprüft …" : `${r.daten.bearbeitet} von ${r.daten.gesamt} bearbeitet …`;
        fortschrittZeigen(knopf, r.daten.bearbeitet, r.daten.gesamt);
      }
    } catch { /* Nur die Antwort auf den Auftrag entscheidet über den Ausgang. */ }
    finally { if (!fertig && knopf.isConnected) timer = setTimeout(nachsehen, 1500); }
  }
  timer = setTimeout(nachsehen, 300);
  return () => { fertig = true; clearTimeout(timer); };
}

/* Grund eines nicht gesendeten Tages im Ergebnis des Durchgangs: „schon bestellt“ ausdrücklich ohne Senden. */
export function uebersprungenText(grund) {
  return grund === "schon bestellt" ? "Schon bestellt – nichts gesendet" : grund;
}

/* Der nachgeladene Stand eines Tages außerhalb des geladenen Fensters (zustand.preise) in der Form eines Tages der Übersicht. */
export function tagAusMerkung(schluessel) {
  const p = (zustand.preise || {})[schluessel];
  return p && p.status !== "unbekannt" ? {status: p.status, frist_bestellen_vorbei: p.frist, keine_ausgabe: p.keine_ausgabe} : null;
}

/* Warum ein ungelesener Tag nicht bestellt wurde, wenn das Ergebnis keinen Grund nennt: der Stand nach dem Durchgang. */
export function lesenGrund(t) {
  const tag = tagZu(t.kind + "|" + t.datum) || tagAusMerkung(t.kind + "|" + t.datum);  // außerhalb des geladenen Fensters gilt der nachgeladene Stand
  if (!tag) return "MensaMax zeigt den Tag nicht";
  if (tag.status === "bestellt") return "schon bestellt";
  if (tag.status === "kein_angebot") return tag.keine_ausgabe || "kein Angebot";
  if (tag.status === "nicht_bestellt") return tag.frist_bestellen_vorbei ? "Bestellfrist vorbei" : "nicht bestellbar";
  return "Stand blieb unbekannt – MensaMax zeigt den Tag nicht oder der Auftrag ist noch offen";
}

/* Holt den frisch gelesenen Stand einzelner Wochen und merkt ihn für die Auswahl (zustand.preise). Scheitert eine Woche, bleibt ihr Stand „unbekannt“. */
export async function tageNachladen(montage) {
  for (const montag of [...new Set(montage)].sort()) {
    const r = await app.api("GET", `uebersicht?wochen=1&von=${montag}`);
    if (r.ok) preiseMerken(uebersichtNormalisieren(r.daten).kinder);
  }
}

/* Bestellen mit ungelesenen Tagen in einem Durchgang (Entscheidung vom 21.12.2026: „Bestelle alles, was geht. Preisabweichungen etc. sind akzeptabel, weise nur
   danach darauf hin“): Ein Auftrag an den Dienst. Er liest je Woche die Seite und klickt gleich jeden gewählten Tag, den MensaMax anbietet; das Ergebnis nennt
   abweichende oder unbekannte Preise. „Bestellung abbrechen“ stoppt die weiteren Klicks (vor dem ersten Klick wird nichts gesendet); Schließen des Fensters bricht
   nichts ab, das Ergebnis kommt dann als Meldung. */
export async function lesenDannBestellen(erst, knopf, status) {
  const marke = zustand.dialogNr;
  const verfallen = () => zustand.dialogNr !== marke || !$("#fenster").open;
  const namen = Object.fromEntries((zustand.kinder || []).map((k) => [k.id, k.name]));
  const melden = (text, schlecht = true) => { if (!status.isConnected) return; status.hidden = false; status.className = "meldung" + (schlecht ? " schlecht" : ""); status.textContent = text; status.scrollIntoView({block: "nearest"}); };
  status.closest(".v-liste").querySelectorAll("input").forEach((b) => b.disabled = true);
  knopf.disabled = true; knopf.textContent = "Wird bestellt …";
  melden("MensaMax wird je Woche gelesen und gleich bestellt …", false);
  const id = kennung();  // vor dem Senden festgehalten: bei unklarem Ausgang wird damit nachgelesen, nie neu gesendet
  const ctx = {marke, id};
  const zurueck = abbruchAnbieten(knopf, id, status);
  zustand.leseAuftraege.add(id);  // solange der Dienst dafür liest, startet dieses Fenster keinen zweiten Abruf
  abrufSperreAnwenden();
  const ende = lesenFortschritt(id, melden, knopf);
  zustand.wartet.add(id);
  planen(ERSTE_NACHFRAGE_MS);
  const r = await app.api("POST", "bestellen", {anfrage_id: id, aktion: "bestellen", lesen: erst.lesen, konten: erst.konten,
    ...(erst.gewaehlt.length ? {tage: erst.gewaehlt.map(({kind, datum, menue}) => ({kind, datum, ...(menue ? {menue} : {})})), bestaetigt: bestaetigung(erst.v, erst.gewaehlt)} : {})})
    .finally(() => { ende(); zurueck(); zustand.leseAuftraege.delete(id); abrufSperreAnwenden(); });
  // Der Dienst hält den Ausgang vor, bis er hier wirklich gezeigt ist (quittieren beim Zeigen, Review PR #38): Wird das App-Fenster vorher
  // geschlossen, erscheint er beim nächsten Öffnen. Bis zum Ende dieser Funktion meldet statusLaden ihn nicht zusätzlich.
  try {
    await app.statusLaden();
    await app.neuLaden();  // die Ansicht zeigt den gelesenen Stand, auch wenn nichts bestellt wird
    // Gelesene Tage außerhalb des geladenen Fensters: ihren neuen Stand eigens holen, sonst blieben sie „unbekannt“.
    await tageNachladen(erst.lesen.filter((t) => !tagZu(t.kind + "|" + t.datum)).map((t) => montagVon(t.datum)));
    if (r.ok && r.status !== 202) {
      const e = r.daten, lesenSchluessel = new Set(erst.lesen.map((t) => t.kind + "|" + t.datum));
      const bearbeitet = new Set(["gebucht", "nicht_gebucht", "unklar", "stand_unbekannt"].flatMap((l) => (e[l] || []).map((z) => z.kind + "|" + z.datum)));
      const grund = Object.fromEntries((e.uebersprungen || []).map((z) => [z.kind + "|" + z.datum, z.grund]));
      // Jeder gewählte Tag ohne Ausgang steht mit Grund unter „Nicht bestellt“, auch ein sicherer Tag, den MensaMax inzwischen schon
      // bestellt zeigt (Review PR #39): Er verschwindet nie aus dem Ergebnis.
      const ohneAusgang = [...erst.gewaehlt, ...erst.lesen].filter((t, i, alle) => !bearbeitet.has(t.kind + "|" + t.datum)
        && alle.findIndex((u) => u.kind === t.kind && u.datum === t.datum) === i);
      const nichtSchluessel = new Set(ohneAusgang.map((t) => t.kind + "|" + t.datum));
      const nicht = ohneAusgang.map((t) => {
        const schluessel = t.kind + "|" + t.datum;
        return {name: namen[t.kind] || t.kind, datum: t.datum,
                grund: uebersprungenText(grund[schluessel] || (lesenSchluessel.has(schluessel) ? lesenGrund(t) : "Nicht gesendet"))};
      });
      // Die Meldung zählt wie der Dienst (laufend.js): Übersprungenes, etwa „schon bestellt“, ist nicht „nicht bestellt“ (Review PR #75). Nur Tage ganz ohne Ausgang kommen dazu.
      const ohneGrund = ohneAusgang.filter((t) => !grund[t.kind + "|" + t.datum]).length;
      const meldung = ergebnisMeldung([{...e, nicht_gebucht: (e.nicht_gebucht || []).length + ohneGrund}], e);
      const liste = () => ergebnisListe("Nicht bestellt", nicht, "");
      const ohneGelesene = {...e, uebersprungen: (e.uebersprungen || []).filter((z) => !nichtSchluessel.has(z.kind + "|" + z.datum))};  // stehen unter „Nicht bestellt“
      auswahlAbziehen([...erst.gewaehlt, ...erst.lesen]);
      if (!bearbeitet.size) {
        ergebnisAnzeigen(ctx, () => fensterOeffnen("Nichts bestellt", el("p", {klasse: "meldung", id: "lesen-nichts"}, "Es wurde nichts gesendet. Den Grund je Tag nennt die Liste."), liste(),
          fensterFuss(schliessenKnopf())), meldung);
      } else {
        ergebnisAnzeigen(ctx, () => ergebnisZeigen(ohneGelesene, null, e.abgebrochen ? abbruchHinweis(e) : null, [liste()]), meldung);
      }
      await app.statusLaden();
      app.neuLaden();
      return;
    }
    if (r.status === 409 && r.daten.abgebrochen) {  // vor dem ersten Klick abgebrochen: nichts gesendet, die Auswahl bleibt
      ergebnisAnzeigen(ctx, () => fensterOeffnen("Bestellung abgebrochen", el("p", {klasse: "meldung", id: "abbruch-nichts"}, r.daten.fehler),
        fensterFuss(schliessenKnopf())), "Eine Bestellung wurde abgebrochen.");
      return;
    }
    // Ist das Fenster inzwischen zu (Schließen bricht nichts ab), erscheint jede Antwort als Meldung: nie ohne Abschlussmeldung (Review PR #38, Codex Runde 4).
    const nichtsGesendet = (text) => fensterOeffnen("Nichts gesendet", el("p", {klasse: "meldung schlecht"}, text),
      fensterFuss(schliessenKnopf()));
    if (r.status === 409 && r.daten.verworfen) {
      for (const kind of r.daten.verworfen) auswahlVerwerfen(kind);
      if (!verfallen()) { fensterOeffnen("Auswahl verworfen", el("p", {}, r.daten.fehler)); quittieren(id); }
      else ergebnisAnzeigen(ctx, () => nichtsGesendet(r.daten.fehler), NICHT_GESENDET);
      app.neuLaden();
      return;
    }
    if (r.status >= 400 && r.status < 500) {  // sicher nichts gesendet; die Auswahl bleibt
      if (verfallen()) { ergebnisAnzeigen(ctx, () => nichtsGesendet(r.daten.fehler), NICHT_GESENDET); return; }
      vorschauFenster(null, erst, el("p", {klasse: "meldung schlecht"}, r.daten.fehler));  // nichts gesendet (etwa ein Abruf läuft): dieselbe Vorschau erneut anbieten
      quittieren(id);
      return;
    }
    // Keine eindeutige Antwort: nachlesen, nie neu senden.
    const stand = await auftragNachlesen(id, ctx);
    if (stand === "verworfen") ergebnisAnzeigen(ctx, () => fensterOeffnen("Nichts gesendet", el("p", {klasse: "meldung schlecht"}, `Die Bestellung ist bei ${app.name} nicht angekommen. Es wurde nichts gesendet. Bitte die Vorschau neu anzeigen und erneut bestätigen.`),
      fensterFuss(schliessenKnopf())), NICHT_GESENDET);
    else {
      if (stand === "offen") offenZeigen(ctx);
      auswahlAbziehen([...erst.gewaehlt, ...erst.lesen]);
    }
    await app.statusLaden();
    app.neuLaden();
  } finally { zustand.wartet.delete(id); }
}

const UNKLAR = {text: "Der Ausgang einer Bestellung ist unklar.", problem: true};

function offenZeigen(ctx, stopp = null) {
  ergebnisAnzeigen({...ctx, offen: true}, () => fensterOeffnen("Ausgang unklar", el("p", {klasse: "meldung"}, `Der Ausgang ist noch nicht geklärt. Bitte in MensaMax prüfen oder ${app.spaeter}. Nicht erneut bestellen.` + (stopp ? " " + stopp : "")),
    fensterFuss(schliessenKnopf())), UNKLAR);
}

/* Die Antwort auf einen Auftrag fehlt (Verbindung weg, App im Hintergrund): beim Dienst nachfragen, nie neu senden. Arbeitet er noch daran, ist nichts unklar:
   Es wird gewartet, bis er fertig ist. Erst wenn der Dienst selbst mehrmals nicht antwortet, bleibt der Ausgang offen.
   lesen() liefert {status: "laeuft" | "fertig" | "unbekannt" | "ohne", ergebnis}. Rückgabe wie lesen() oder {status: "offen"}. */
async function ausgangAbwarten(ctx, lesen) {
  let ohne = 0, gezeigt = null;
  zustand.wartet.add(ctx.id);
  planen();
  try {
    for (;;) {
      const s = await lesen();
      if (s.status === "fertig" || s.status === "unbekannt") return s;
      if (s.status === "laeuft") ohne = 0;
      else if (++ohne > 10) return {status: "offen"};
      if (gezeigt !== s.status) {
        gezeigt = s.status;
        const vorlaeufig = {...ctx, offen: true};  // noch kein Ergebnis: Der Dienst hält es weiter vor
        if (s.status === "ohne") {
          ergebnisAnzeigen(vorlaeufig, () => fensterOeffnen("Ausgang unklar", el("p", {klasse: "meldung"}, `${app.name} hat keine Antwort bekommen, die Bestellung kann trotzdem bei MensaMax angekommen sein. Es wird nachgelesen. Bitte nicht erneut bestellen.`)), UNKLAR);
        } else if ($("#fenster").open && zustand.dialogNr === ctx.marke) {
          ergebnisAnzeigen(vorlaeufig, () => fensterOeffnen("Bestellung noch nicht fertig", el("p", {klasse: "meldung", id: "laeuft-weiter"}, `Die Verbindung war kurz unterbrochen. Die Bestellung ist bei ${app.name} angekommen und läuft oder wartet noch. Den Stand zeigt die Essen-Ansicht.`), fensterFuss(schliessenKnopf())));
        } else meldungEntfernen(ctx.id);  // den Fortschritt nennt schon die Leiste
        ctx.marke = vorlaeufig.marke;
      }
      await new Promise((weiter) => setTimeout(weiter, 2000));
    }
  } finally { zustand.wartet.delete(ctx.id); }
}

/* Rückgabe: "fertig" (Ergebnis gezeigt), "verworfen" (der Dienst hat den Auftrag nie angenommen: endgültig nichts gesendet) oder "offen". */
export async function auftragNachlesen(id, ctx, stopp = null) {  // stopp: Hinweis, was nach diesem Auftrag ungesendet blieb (kombinierte Aktion)
  const s = await ausgangAbwarten(ctx, () => auftragLesen(id));
  if (s.status === "fertig") ergebnisAnzeigen(ctx, () => ergebnisZeigen(s.ergebnis, null, stopp), ergebnisMeldung([s.ergebnis], {...s.ergebnis, stopp}));
  return s.status === "unbekannt" ? "verworfen" : s.status;
}

export function bestellFortschritt(id, anzahl, knopf) {
  if (!(anzahl > 1)) return () => {};
  let fertig = false, timer;
  if (anzahl > 40) knopf.textContent = "0 von " + anzahl + " bearbeitet …";  // kleine Aufträge sind oft vor der ersten Abfrage fertig
  fortschrittZeigen(knopf, 0, anzahl);
  async function nachsehen() {
    try {
      const r = await app.api("GET", "fortschritt/" + encodeURIComponent(id));
      if (!r.ok) return;
      const stand = r.daten;
      if (!fertig && stand.gesamt === anzahl) {
        knopf.textContent = stand.bearbeitet === anzahl ? "Ergebnis wird geprüft …" : stand.bearbeitet + " von " + anzahl + " bearbeitet …";
        fortschrittZeigen(knopf, stand.bearbeitet, anzahl);
      }
    } catch { /* Nur die Bestellantwort entscheidet über den Ausgang. */ }
    finally { if (!fertig && knopf.isConnected) timer = setTimeout(nachsehen, 1500); }
  }
  timer = setTimeout(nachsehen, 1000);
  return () => { fertig = true; clearTimeout(timer); };
}

/* Sendet einen Auftrag. Rückgabe {ok: true, daten, ctx} nur bei einer Antwort des Dienstes; in allen anderen Fällen (nichts gesendet, Ausgang unklar)
   wurde der Grund schon gezeigt und die Ansicht aufgefrischt: {ok: false}. Das Ergebnis zeigt der Aufrufer. */
export async function sendenKern(v, aktion, tage, gewaehlt, knopf, trotz = [], marke = zustand.dialogNr, stopp = null) {  // stopp: nur bei unklarem Ausgang gezeigt, nennt die dann ungesendete zweite Aktion
  knopf.disabled = true;
  knopf.closest("dialog")?.querySelectorAll(".v-liste input").forEach((b) => b.disabled = true);
  knopf.textContent = "Wird gesendet …";
  const id = kennung();  // vor dem Senden festgehalten: bei unklarem Ausgang wird damit nachgelesen, nie neu gesendet
  const ctx = {marke, id};  // das Fenster, aus dem bestätigt wurde: nur dort darf das Ergebnis sofort erscheinen, sonst als Meldung
  const ende = bestellFortschritt(id, gewaehlt.length, knopf), zurueck = abbruchAnbieten(knopf, id);
  zustand.wartet.add(id);
  planen(ERSTE_NACHFRAGE_MS);
  const r = await app.api("POST", "bestellen", {anfrage_id: id, aktion, tage, bestaetigt: bestaetigung(v, gewaehlt),
    ...(trotz.length ? {trotz_frist: trotz} : {})}).finally(() => { ende(); zurueck(); zustand.wartet.delete(id); });
  const sicherNichtGesendet = !r.ok && r.status >= 400 && r.status < 500 && !r.daten.gebucht;
  if (!r.ok && !sicherNichtGesendet) {
    const stand = await auftragNachlesen(id, ctx, stopp);
    if (stand === "verworfen") {  // der Dienst hat den Auftrag nie erhalten: nichts gesendet, die Auswahl bleibt, erneut bestellen ist erlaubt
      ergebnisAnzeigen(ctx, () => fensterOeffnen("Nichts gesendet", el("p", {klasse: "meldung schlecht"}, `Die Bestellung ist bei ${app.name} nicht angekommen. Es wurde nichts gesendet. Bitte die Vorschau neu anzeigen und erneut bestätigen.`),
        fensterFuss(schliessenKnopf())), NICHT_GESENDET);
      await app.statusLaden();
      app.neuLaden();
      return {ok: false};
    }
    if (stand === "offen") offenZeigen(ctx, stopp);
    auswahlAbziehen(gewaehlt);
    await app.statusLaden();
    app.neuLaden();
    return {ok: false};
  }
  if (sicherNichtGesendet && r.daten.abgebrochen) {
    ergebnisAnzeigen(ctx, () => fensterOeffnen("Bestellung abgebrochen", el("p", {klasse: "meldung", id: "abbruch-nichts"}, r.daten.fehler),
      fensterFuss(schliessenKnopf())), "Eine Bestellung wurde abgebrochen.");
    return {ok: false, nichtGesendet: true};
  }
  if (sicherNichtGesendet) {
    ergebnisAnzeigen(ctx, () => fensterOeffnen("Nichts gesendet", el("p", {klasse: "meldung schlecht"}, r.daten.fehler)), NICHT_GESENDET);
    return {ok: false, nichtGesendet: true};
  }
  return {ok: true, daten: r.daten, ctx};
}

export async function senden(v, aktion, tage, gewaehlt, knopf, trotz = []) {
  const e = await sendenKern(v, aktion, tage, gewaehlt, knopf, trotz);
  if (!e.ok) return;
  ergebnisAnzeigen(e.ctx, () => ergebnisZeigen(e.daten, null, e.daten.abgebrochen ? abbruchHinweis(e.daten) : null), ergebnisMeldung([e.daten], e.daten));
  auswahlAbziehen(gewaehlt);
  await app.statusLaden();
  app.neuLaden();
}

/* Bestellen und Abbestellen in einem Zug: ein Auftrag an den Dienst (gemeinsamer Bestellkern, Dienst.beides). Er bestellt erst ab und nur, wenn MensaMax jede
   Abbestellung bestätigt hat, danach (ablauf.beides_weiter). Die beiden Teile haben die Kennungen <Kennung>-ab und <Kennung>-be; bei unklarem Ausgang wird
   beides nachgelesen, nie neu gesendet. */
export async function sendenBeides(ab, be, knopf) {
  const marke = zustand.dialogNr;  // beide Teile gehören zum Fenster der Bestätigung, auch wenn dort inzwischen ein anderes Fenster steht
  knopf.disabled = true;
  knopf.closest("dialog")?.querySelectorAll(".v-liste input").forEach((b) => b.disabled = true);
  knopf.textContent = "Wird gesendet …";
  const id = kennung(), ctx = {marke, id};
  const teil = (x, aktion) => ({aktion, tage: x.tage, bestaetigt: bestaetigung(x.v, x.gewaehlt), ...(x.trotz.length ? {trotz_frist: x.trotz} : {})});
  const ende = beidesFortschritt(id, ab.gewaehlt.length, be.gewaehlt.length, knopf), zurueck = abbruchAnbieten(knopf, id);
  zustand.wartet.add(id);
  planen(ERSTE_NACHFRAGE_MS);
  const r = await app.api("POST", "bestellen/beides", {anfrage_id: id, abbestellen: teil(ab, "abbestellen"), bestellen: teil(be, "bestellen")})
    .finally(() => { ende(); zurueck(); zustand.wartet.delete(id); });
  if (r.ok && r.status !== 202) {
    const e = r.daten;
    auswahlAbziehen(ab.gewaehlt);
    if (e.bestellen) { ergebnisAnzeigen(ctx, () => ergebnisZeigen(e.abbestellen, e.bestellen, e.abgebrochen ? abbruchHinweis(e.abbestellen, e.bestellen) : null), ergebnisMeldung([e.abbestellen, e.bestellen], e)); auswahlAbziehen(be.gewaehlt); }
    else ergebnisAnzeigen(ctx, () => ergebnisZeigen(e.abbestellen, null, stoppHinweis(e.stopp, e.abgebrochen, e.abbestellen)), ergebnisMeldung([e.abbestellen], e));  // das Bestellen blieb ungesendet: der Grund steht oben
    await app.statusLaden();
    app.neuLaden();
    return;
  }
  if (r.status >= 400 && r.status < 500) {  // sicher nichts gesendet: die Auswahl bleibt
    if (r.daten.abgebrochen) ergebnisAnzeigen(ctx, () => fensterOeffnen("Bestellung abgebrochen", el("p", {klasse: "meldung", id: "abbruch-nichts"}, r.daten.fehler),
      fensterFuss(schliessenKnopf())), "Eine Bestellung wurde abgebrochen.");
    else ergebnisAnzeigen(ctx, () => fensterOeffnen("Nichts gesendet", el("p", {klasse: "meldung schlecht"}, r.daten.fehler)), NICHT_GESENDET);
    return;
  }
  const {status, ergebnis: fertig} = await ausgangAbwarten(ctx, () => beidesLesen(id));
  if (fertig) {
    auswahlAbziehen(ab.gewaehlt);
    if (fertig.bestellen) auswahlAbziehen(be.gewaehlt);
    ergebnisAnzeigen(ctx, () => ergebnisZeigen(fertig.abbestellen, fertig.bestellen, fertig.bestellen ? null : "Das Bestellen wurde nicht gesendet. Bitte zuerst in MensaMax prüfen und die Bestellung danach neu starten."),
      ergebnisMeldung([fertig.abbestellen, fertig.bestellen], {abgebrochen: fertig.abbestellen.abgebrochen || fertig.bestellen?.abgebrochen, stopp: !fertig.bestellen}));
  } else if (status === "unbekannt") {
    ergebnisAnzeigen(ctx, () => fensterOeffnen("Nichts gesendet", el("p", {klasse: "meldung schlecht"}, `Der Auftrag ist bei ${app.name} nicht angekommen. Es wurde nichts gesendet. Bitte die Vorschau neu anzeigen und erneut bestätigen.`),
      fensterFuss(schliessenKnopf())), NICHT_GESENDET);
  } else {
    auswahlAbziehen([...ab.gewaehlt, ...be.gewaehlt]);
    offenZeigen(ctx);
  }
  await app.statusLaden();
  app.neuLaden();
}

/* Fortschritt der kombinierten Aktion auf dem Knopf (DESIGN.md): erst das Abbestellen, dann das Bestellen. */
export function beidesFortschritt(id, anzahlAb, anzahlBe, knopf) {
  if (!(anzahlAb + anzahlBe > 1)) return () => {};
  let fertig = false, timer;
  fortschrittZeigen(knopf, 0, anzahlAb + anzahlBe);
  async function nachsehen() {
    try {
      for (const [endung, anzahl, wort] of [["-be", anzahlBe, "Bestellen"], ["-ab", anzahlAb, "Abbestellen"]]) {
        const r = await app.api("GET", "fortschritt/" + encodeURIComponent(id + endung));
        if (fertig || !r.ok || !r.daten.gesamt || r.daten.gesamt !== anzahl) continue;
        knopf.textContent = `${wort}: ${r.daten.bearbeitet === anzahl ? "Ergebnis wird geprüft" : r.daten.bearbeitet + " von " + anzahl + " bearbeitet"} …`;
        fortschrittZeigen(knopf, (endung === "-be" ? anzahlAb : 0) + r.daten.bearbeitet, anzahlAb + anzahlBe);
        break;  // der Bestellteil läuft nach dem Abbestellen: sein Stand hat Vorrang
      }
    } catch { /* Nur die Antwort auf den Auftrag entscheidet über den Ausgang. */ }
    finally { if (!fertig && knopf.isConnected) timer = setTimeout(nachsehen, 1500); }
  }
  timer = setTimeout(nachsehen, 1000);
  return () => { fertig = true; clearTimeout(timer); };
}

/* Stand beider Teile einer kombinierten Aktion, wie auftragLesen. ergebnis: {abbestellen, bestellen}; bestellen ist null, wenn es nie gesendet wurde.
   „unbekannt“: Der Auftrag kam nie an, nichts gesendet. */
export async function beidesLesen(id) {
  const a = await auftragLesen(id + "-ab");
  if (a.status !== "fertig") return a;
  const b = await auftragLesen(id + "-be");
  if (b.status !== "fertig" && b.status !== "unbekannt") return b;
  return {status: "fertig", ergebnis: {abbestellen: a.ergebnis, bestellen: b.status === "fertig" ? b.ergebnis : null}};
}
