/* Ergebnis eines Auftrags: im Fenster oder als Hinweis „Ansehen“. */
import {fensterOeffnen} from "./fenster.js";
import {$, datumKurz, el, euro, symbol} from "./grund.js";
import {saldo, saldoText} from "./guthaben.js";
import {app, zustand} from "./zustand.js";

/* Ergebnisfenster nur zeigen, wenn das Fenster der Bestellung noch offen ist; sonst bleibt ein Hinweis (offene Formulare nie überschreiben). */
export function ergebnisAnzeigen(ctx, bauenRoh, hinweis = "Eine Bestellung ist fertig. ") {
  // Gezeigt: Der Dienst muss den Ausgang nicht mehr vorhalten. Baut bauenRoh asynchron (etwa die neue Vorschau), erst quittieren, wenn es
  // wirklich angezeigt wurde (Rückgabe true); bricht das Laden ab, bleibt der Ausgang für das nächste Öffnen erhalten (Review PR #38).
  const offen = !!ctx.offen;
  const bauen = () => {
    const r = bauenRoh();
    if (offen) return r;  // nur ein Zwischenstand: Das Ergebnis steht noch aus
    if (r && typeof r.then === "function") r.then((gezeigt) => { if (gezeigt && ctx.id) quittieren(ctx.id); }, () => {});
    else if (ctx.id) quittieren(ctx.id);
    return r;
  };
  const f = $("#fenster");
  if (f.open && zustand.dialogNr === ctx.marke) { bauen(); ctx.marke = zustand.dialogNr; return; }
  let sammlung = $("#ergebnis-hinweis");
  if (!sammlung) {
    sammlung = el("div", {id: "ergebnis-hinweis", role: "status"});
    $("#banner").after(sammlung);
  }
  // Ein Hinweis je Auftrag: ein später eintreffendes Ergebnis ersetzt nie den Hinweis eines anderen Auftrags.
  const schluessel = ctx.id || "";
  let h = [...sammlung.children].find((k) => k.dataset.auftrag === schluessel);
  if (!h) { h = el("div", {klasse: "banner"}); h.dataset.auftrag = schluessel; sammlung.append(h); }
  h.toggleAttribute("data-fertig", !offen);
  h.replaceChildren(el("span", {}, hinweis),
    el("button", {klasse: "knopf", type: "button", onclick: () => {
      h.remove(); if (!sammlung.children.length) sammlung.remove();
      if ($("#fenster").open) $("#fenster").close(); bauen();
    }}, "Ansehen"));
  h.hidden = false;
}

export function hinweisEntfernen(id) {
  document.querySelector(`#ergebnis-hinweis [data-auftrag="${CSS.escape(id)}"]`)?.remove();
  const sammlung = $("#ergebnis-hinweis");
  if (sammlung && !sammlung.children.length) sammlung.remove();
}

export function quittieren(id) {
  zustand.gezeigt.add(id);  // eine Statusantwort, die noch davor entstand, zeigt es nicht ein zweites Mal
  hinweisEntfernen(id);
  return app.api("POST", "abschluesse/quittieren", {anfrage_id: id}).catch(() => {});
}

/* Ausgänge von Aufträgen ohne Eintrag unter „Meldungen“ (nichts gesendet), deren Antwort keine Seite mehr empfangen hat, etwa weil das App-Fenster während
   des Lesens geschlossen wurde. Der Dienst hält sie vor, bis eine Seite sie gezeigt hat (Review PR #38). */
export function abschluesseZeigen(liste) {
  for (const a of liste || []) {
    if (zustand.wartet.has(a.id) || zustand.gezeigt.has(a.id)) continue;  // die Antwort kommt hier gleich selbst an
    // Schon als Hinweis da (etwa mit „Ansehen“ zur neuen Vorschau): nie durch den allgemeinen Text ersetzen (Review PR #38, Runde 7)
    if (document.querySelector(`#ergebnis-hinweis [data-auftrag="${CSS.escape(a.id)}"][data-fertig]`)) continue;
    ergebnisAnzeigen({marke: -1, id: a.id}, () => fensterOeffnen("Nichts gesendet", el("p", {klasse: "meldung schlecht", id: "abschluss-text"}, a.text),
      el("p", {klasse: "muted small"}, "Die Tage bitte bei Bedarf neu auswählen und bestätigen."),
      el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Schließen")), "Eine Bestellung wurde nicht gesendet. ");
  }
}

export function ergebnisListe(titel, liste, klasse, zeichen = null) {  // zeichen: Symbol vor dem Titel
  if (!liste || !liste.length) return null;
  return el("div", {klasse: "meldung " + klasse}, el("strong", zeichen ? {klasse: "mit-zeichen " + zeichen} : {}, zeichen ? symbol(zeichen) : null, titel),
    el("ul", {}, liste.map((z) => el("li", {}, `${z.name || z.kind}, ${z.titel || datumKurz(z.datum)}` + (z.grund ? ": " + z.grund : "")))));
}

export function ergebnisInhalt(e) {
  // Bei einer Abbestellung steht hier nur, was LunchLoop belegen kann: nicht bestätigt, nie „weiterhin bestellt“ (der Grund steht je Tag dabei).
  const ab = e.aktion === "abbestellen";
  return [
    ergebnisListe(ab ? "Abbestellung von MensaMax bestätigt" : "Von MensaMax bestätigt", e.gebucht, "gut", "haken"),
    ergebnisListe(ab ? "Abbestellung nicht bestätigt – bitte in MensaMax prüfen" : "Nicht gebucht", e.nicht_gebucht, "schlecht"),
    ergebnisListe("Unklar – bitte in MensaMax prüfen", e.unklar, "", "frage"),
    ergebnisListe("Übersprungen (nichts gesendet)", e.uebersprungen, ""),
    el("p", {}, "Summe: " + (e.ohne_preis ? summeOffen(e, ab) : ab ? saldoText(e.summe_cent) : euro(e.summe_cent)))];
}

/* Summe mit unbekannten Preisen: der bekannte Teil bleibt sichtbar (Review PR #39), der Rest ist offen. */
export function summeOffen(e, ab) {
  if (ab || !e.summe_cent) return "Betrag offen";
  return `${euro(e.summe_cent)} bekannt, ${e.ohne_preis === 1 ? "1 Preis" : e.ohne_preis + " Preise"} offen`;
}

/* Ergebnis eines Durchgangs mit ungelesenen Tagen (Preis laut MensaMax): Jeder bestätigte Tag nennt seinen Preis, ein abweichender
   oder unbekannter steht im Hinweis des Tages, dazu ein Hinweis oben. Gilt für die direkte Antwort, „Meldungen“ → „Ansehen“ und das
   Nachlesen gleichermaßen (Review PR #39). */
export function durchgangPreise(e) {
  const abweichend = (e.gebucht || []).filter((g) => g.grund).length;
  const oben = abweichend ? el("p", {klasse: "meldung", id: "preis-hinweis"}, `Hinweis: Bei ${abweichend} Essen weicht der Preis von der Vorschau ab oder war in MensaMax nicht erkennbar. Bestellt ist trotzdem; die Preise stehen unten.`) : null;
  const gebucht = (e.gebucht || []).map((g) => ({...g, grund: g.grund || (g.preis_cent != null ? euro(g.preis_cent) : "Preis unbekannt")}));
  return [{...e, gebucht}, oben];
}

/* Mit zweitem Ergebnis (Abbestellen und Bestellen in einem Zug): je ein Abschnitt, erst das Abbestellen. */
export function ergebnisZeigen(e, zweiter = null, hinweis = null, zusatz = [], oben = null) {
  if (!zweiter && e && e.durchgang) {
    const [mitPreisen, preisHinweis] = durchgangPreise(e);
    e = mitPreisen;
    oben = oben || preisHinweis;
  }
  const schliessen = el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Schließen");
  if (!zweiter) { fensterOeffnen("Ergebnis", hinweis ? el("p", {klasse: "meldung schlecht", id: "ergebnis-stopp"}, hinweis) : null, oben, ...ergebnisInhalt(e), ...zusatz, schliessen); return; }
  const konten = new Map();
  for (const [teil, faktor] of [[e, 1], [zweiter, -1]]) {
    for (const tag of teil.gebucht) {
      const konto = konten.get(tag.kind) || {name: tag.name || tag.kind, cent: 0};
      if (tag.preis_cent == null) konto.cent = null;
      else if (konto.cent != null) konto.cent += faktor * tag.preis_cent;
      konten.set(tag.kind, konto);
    }
  }
  fensterOeffnen("Ergebnis", hinweis ? el("p", {klasse: "meldung schlecht", id: "ergebnis-stopp"}, hinweis) : null, el("div", {klasse: "meldung"},
    el("strong", {}, "Guthabenänderung aus bestätigten Essen: " + saldoText(saldo(e, zweiter))),
    [...konten.values()].map(k => el("div", {}, k.name + " " + saldoText(k.cent)))),
    el("h3", {}, "Abbestellen"), ...ergebnisInhalt(e), el("h3", {}, "Bestellen"), ...ergebnisInhalt(zweiter), schliessen);
}
