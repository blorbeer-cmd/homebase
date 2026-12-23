/* Aktionsleiste: Zahlen je Kind, Knopf mit Pfeil, Auswahl aufheben. */
import {abrufSperreAnwenden} from "./abruf.js";
import {ausserhalbEintraege} from "./auswahl.js";
import {welleVorbereiten, zahlenRollen} from "./bewegung.js";
import {fensterOeffnen} from "./fenster.js";
import {$, el, euro, isoPlus, kalenderwoche, kurzname, symbol} from "./grund.js";
import {kontoAuswahl, saldoText} from "./guthaben.js";
import {gruppeAnzeigen} from "./tafel.js";
import {fristVorbei, kindAktiv, statusEff, tagSichtbar, ungelesenBestellbar, ungelesenLesbar, wochentagAus} from "./tage.js";
import {aufgabenListe, quadratSetzen, wochenwahlSetzen} from "./uebersicht.js";
import {bereichBis} from "./zeitraum.js";
import {app, austauschbar, wochenName, zustand} from "./zustand.js";

/* Die Aktionsleiste oben im Rahmen. Mit Auswahl: nur die angehakten Tage (Bestellen für die noch nicht bestellten, Abbestellen für die bestellten).
   Ohne Auswahl: die offenen bzw. bestellten Tage des angezeigten Zeitraums der gewählten Kinder; ein Klick schlägt sie nur in der Vorschau vor. */
export function auswahlLeiste(kinder) {
  zustand.kinder = kinder;
  const knopfText = () => [el("span", {klasse: "lang"}), el("span", {klasse: "kurz"})];
  const eintrag = (modus, titel) => el("button", {klasse: "menue-eintrag", type: "button", role: "menuitemradio", "aria-checked": "false", id: "modus-" + modus, "data-modus": modus, tabindex: "-1", onclick: () => aktionModusWaehlen(modus)},
    el("strong", {}, titel), el("span", {klasse: "muted small"}));
  return el("section", {klasse: "auswahlleiste", "aria-label": "Bestellen und abbestellen"},
    el("div", {klasse: "auswahl-text"}, el("strong", {id: "auswahlzahl", role: "status"}, ""), el("span", {klasse: "muted small", id: "auswahlsumme"}, ""), el("span", {id: "auswahlliste-platz"})),
    el("button", {klasse: "knopf symbolknopf kreuz", type: "button", id: "auswahl-leeren", "aria-label": "Auswahl aufheben", title: "Auswahl aufheben", "aria-haspopup": "dialog", onclick: auswahlAufhebenFragen}, symbol("schliessen")),
    el("div", {klasse: "auswahl-knoepfe"},
      el("div", {klasse: "teilknopf"},
        el("button", {klasse: "knopf haupt", type: "button", id: "aktion", onclick: () => aktionStarten(zustand.aktionEff || "bestellen")}, ...knopfText()),
        el("button", {klasse: "knopf haupt pfeil", type: "button", id: "aktion-menue", "aria-haspopup": "menu", "aria-expanded": "false", "aria-controls": "aktionsmenue", "aria-label": "Andere Aktion wählen", title: "Andere Aktion wählen",
          onclick: (e) => aktionsMenueUmschalten(e.detail === 0), onkeydown: (e) => {
            if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); aktionsMenueUmschalten(true, true); }
            else if ($("#aktionsmenue").hidden) return;
            else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); aktionsMenueSchliessen(true); }  // auch das per Maus geöffnete Menü: der Fokus bleibt am Pfeil
            else if (e.key === "Tab") aktionsMenueSchliessen();
          }}, symbol("runter")),
        el("div", {klasse: "aktionsmenue", id: "aktionsmenue", role: "menu", "aria-label": "Aktion wählen", hidden: true, onkeydown: aktionsMenueTaste},
          eintrag("bestellen", "Bestellen"), eintrag("abbestellen", "Abbestellen"), eintrag("beides", "Bestellen und abbestellen")))));
}

/* Der Knopf mit Pfeil: der Hauptknopf führt die gewählte Aktion aus (Standard: Bestellen), das Menü wählt Abbestellen oder beides. Die Wahl gilt für
   die nächste Aktion; danach und beim Aufheben der Auswahl springt sie zurück. Nie wird etwas ohne Vorschau gesendet. */
export function aktionModusWaehlen(modus) {
  zustand.aktionModus = modus;
  aktionsMenueSchliessen(true);
  auswahlAktualisieren({bewegt: true});
}

export function aktionsMenueSchliessen(fokus = false) {
  const menue = $("#aktionsmenue"), pfeil = $("#aktion-menue");
  if (!menue || menue.hidden) return;
  menue.hidden = true;
  pfeil.setAttribute("aria-expanded", "false");
  if (fokus) pfeil.focus();
}

export function aktionsMenueUmschalten(ausTastatur = false, nurOeffnen = false) {  // ein Klick ohne Maus (Enter, Leertaste: detail 0) setzt den Fokus ins Menü
  const menue = $("#aktionsmenue"), pfeil = $("#aktion-menue");
  if (!menue.hidden && !nurOeffnen) { aktionsMenueSchliessen(); return; }
  menue.hidden = false;
  pfeil.setAttribute("aria-expanded", "true");
  if (ausTastatur) {
    const erster = menue.querySelector('[aria-checked="true"]:not(:disabled)') || menue.querySelector("button:not(:disabled)");
    if (erster) erster.focus();
  }
}

export function aktionsMenueTaste(e) {
  const eintraege = [...e.currentTarget.querySelectorAll("button:not(:disabled)")];
  const i = eintraege.indexOf(document.activeElement);
  if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); aktionsMenueSchliessen(true); }
  else if (e.key === "ArrowDown" && eintraege.length) { e.preventDefault(); eintraege[(i + 1) % eintraege.length].focus(); }
  else if (e.key === "ArrowUp" && eintraege.length) { e.preventDefault(); eintraege[(i - 1 + eintraege.length) % eintraege.length].focus(); }
  else if (e.key === "Home" && eintraege.length) { e.preventDefault(); eintraege[0].focus(); }
  else if (e.key === "End" && eintraege.length) { e.preventDefault(); eintraege[eintraege.length - 1].focus(); }
  else if (e.key === "Tab") aktionsMenueSchliessen();
}

/* Das rote Kreuz hebt die Auswahl erst nach einer Rückfrage auf (versehentliches Antippen verwirft sonst eine lange Auswahl). */
export function auswahlAufhebenFragen() {
  const n = zustand.auswahl.size;
  if (!n) return;
  const abbrechen = el("button", {klasse: "knopf", type: "button", id: "aufheben-abbrechen", onclick: () => $("#fenster").close()}, "Abbrechen");
  const f = fensterOeffnen("Auswahl aufheben?",
    el("p", {}, `${n} gewählte ${n === 1 ? "Tag wird" : "Tage werden"} abgewählt. Es wird nichts bestellt oder abbestellt.`),
    el("div", {klasse: "zeile"}, el("button", {klasse: "knopf gefahr", type: "button", id: "aufheben-bestaetigen", onclick: () => { $("#fenster").close(); zustand.auswahl.clear(); zustand.aktionModus = null; app.neuLaden(); }}, "Aufheben"), abbrechen));
  abbrechen.focus();  // die sichere Wahl liegt unter dem Finger, nicht die zerstörende
  return f;
}

/* Ein Auftrag umfasst höchstens 200 Tage (Dienst). Zu viele Tage werden nie gekürzt, sondern mit einer klaren Meldung abgelehnt. */
export const MAX_TAGE_AUFTRAG = 200;

export function aktionStarten(aktion) {
  if (!app.detailtafel && !zustand.auswahl.size) return;  // ohne Zeitraum gibt es nichts, was ungewählt gemeint sein könnte
  if (zustand.laedt) return;  // der gewählte Zeitraum ist noch nicht geladen: nichts aus dem alten Stand wählen oder bestellen
  let zeitraum = null;
  if (!zustand.auswahl.size) {
    const stati = aktion === "bestellen" ? ["nicht_bestellt", "unbekannt"] : aktion === "abbestellen" ? ["bestellt"] : ["nicht_bestellt", "bestellt"];  // „unbekannt“: nur lesbare, ungelesene Tage (waehlbar)
    // Die Wochenansicht bleibt bis zur ausdrücklichen Übernahme unberührt, auch bei Abbruch oder Ladefehler.
    const tage = stati.flatMap(austauschbar.wochenTage);
    zeitraum = {stati, auswahl: new Set(tage.map((t) => t.schluessel)), menue: {...zustand.menueTag},
      konten: Object.fromEntries(tage.map(({kind}) => [kind.id, kind.konto]))};
  }
  if (aktion === "beides") austauschbar.vorschauBeides(zeitraum); else austauschbar.vorschau(aktion, zeitraum);
}

/* Die Gruppenkästchen sind ohne gültigen Stand gesperrt (sichtbar und im Handler). */
export function sammelnSperren(sperren) {
  for (const k of document.querySelectorAll("#wochenkarte input.gruppenkasten")) k.disabled = sperren;
}

// Flexbox bricht die Aktionen um, sobald der tatsächliche Text samt Abständen zu breit ist.
// Zuerst nur den Knopf kürzen, erst danach die Zahlen je Kind unter die Anzahl setzen.
export function auswahlAnpassen() {
  const leiste = document.querySelector(".auswahlleiste");
  if (!leiste) return;
  leiste.classList.remove("platz-knapp", "zweizeilig");
  const text = leiste.querySelector(".auswahl-text");
  if (matchMedia("(max-width: 560px)").matches) {
    // Am Handy schwebt die Leiste in einer Zeile. Passt der Text nicht vollständig neben die Knöpfe, bekommt er eine eigene Zeile: Zahlen werden nie abgeschnitten.
    const zahl = $("#auswahlzahl"), summe = $("#auswahlsumme"), hinweis = $("#auswahlliste");
    const abgeschnitten = zahl.scrollWidth > zahl.clientWidth || summe.scrollHeight > summe.clientHeight + 4
      || [...summe.querySelectorAll(".je-kind"), ...(hinweis ? [hinweis] : [])].some((k) => k.getBoundingClientRect().right > text.getBoundingClientRect().right + 1);
    leiste.classList.toggle("zweizeilig", abgeschnitten);
    return;
  }
  const knoepfe = leiste.querySelector(".auswahl-knoepfe");
  const umgebrochen = () => knoepfe.getBoundingClientRect().top >= text.getBoundingClientRect().bottom;
  if (umgebrochen()) {
    leiste.classList.add("platz-knapp");
    // Bei gemischter Auswahl auch Platz für „abbestellen“ prüfen, damit ein Wechsel die Tabelle nicht verschiebt.
    const kurz = knoepfe.querySelector(".kurz");
    const beschriftung = kurz.textContent;
    if (kurz.dataset.reserve) kurz.textContent = kurz.dataset.reserve;
    const zweiteZeile = umgebrochen();
    kurz.textContent = beschriftung;
    if (zweiteZeile) leiste.classList.add("zweizeilig");
  }
}

/* bewegt: nur nach einer Handlung der Person (Tag, Woche oder Aktion gewählt). Ein Abgleich im Hintergrund ändert Zahlen und Quadrate ohne Bewegung. */
export function auswahlAktualisieren({bewegt = false} = {}) {
  const z = $("#auswahlzahl");
  if (!z) return;
  if (zustand.unbekannt) {  // kein gültiger Stand: keine Zahlen, keine Summe, nichts zu bestellen oder abzubestellen
    z.textContent = "Stand unbekannt";
    $("#auswahlsumme").textContent = "Bitte MensaMax neu abrufen.";
    const haupt = $("#aktion");
    haupt.querySelector(".lang").textContent = "Bestellen"; haupt.querySelector(".kurz").textContent = "Bestellen";
    haupt.disabled = true; haupt.setAttribute("aria-label", "Bestellen: Stand unbekannt");
    $("#aktion-menue").disabled = true;
    aktionsMenueSchliessen();
    const offen = $("#fenster");
    if (offen.open && offen.querySelector(".v-liste")) fensterOeffnen("Stand unbekannt", el("p", {klasse: "meldung schlecht"}, "Die Vorschau ist nicht mehr aktuell. Bitte erneut laden."));
    sammelnSperren(true);
    auswahlAnpassen();
    return;
  }
  sammelnSperren(false);
  const rollend = bewegt ? [z, ...$("#aktion").children].map((k) => [k, k.textContent]) : [];
  const welle = bewegt ? welleVorbereiten([...document.querySelectorAll("[data-zeile], [data-quadrat]")]
    .filter((k) => k.classList.contains("gewaehlt") !== zustand.auswahl.has(k.dataset.zeile || k.dataset.quadrat))) : () => {};
  const preise = zustand.preise || {};
  const gewaehlt = [...zustand.auswahl];
  const zahl = gewaehlt.length;
  const mitStatus = (schluessel, status) => schluessel.filter((s) => (preise[s] || {}).status === status);
  // Ohne Auswahl gelten die Tage des angezeigten Zeitraums; ohne Detailtafel gibt es keinen, dann gilt nur die Auswahl.
  const imZeitraum = (status) => app.detailtafel ? austauschbar.wochenTage(status).map((x) => x.schluessel) : [];
  const bestellen = zahl ? mitStatus(gewaehlt, "nicht_bestellt") : imZeitraum("nicht_bestellt");
  const abbestellen = zahl ? mitStatus(gewaehlt, "bestellt") : imZeitraum("bestellt");
  // Noch nicht gelesene Tage: Sie werden beim Bestellen erst gelesen und nur bestellt, wenn MensaMax sie dann als offen zeigt.
  const lesen = (zahl ? mitStatus(gewaehlt, "unbekannt") : imZeitraum("unbekannt")).filter((st) => ungelesenLesbar(st));
  const namen = Object.fromEntries((zustand.kinder || []).map((k) => [k.id, k.name]));
  const alle = [...bestellen, ...abbestellen, ...lesen];
  // Je Kind: wie viele Tage bestellt, abbestellt und (mit „?“) erst nach dem Lesen bestellt werden („Anna 25 / 12 / 5 ?“). Mit Auswahl zählt die Auswahl,
  // ohne Auswahl der angezeigte Zeitraum: dieselben Tage, die der Hauptknopf bei einem Klick nehmen würde.
  const jeKind = Object.create(null);  // ohne geerbte Schlüssel: ein Kinderkürzel wie „constructor“ ist gültig
  for (const s of bestellen) (jeKind[s.split("|")[0]] ||= [0, 0, 0])[0] += 1;
  for (const s of abbestellen) (jeKind[s.split("|")[0]] ||= [0, 0, 0])[1] += 1;
  for (const s of lesen) (jeKind[s.split("|")[0]] ||= [0, 0, 0])[2] += 1;
  const ids = [...(zustand.kinder || []).map((k) => k.id).filter((id) => jeKind[id]), ...Object.keys(jeKind).filter((id) => !(zustand.kinder || []).some((k) => k.id === id))];
  const kindZahlen = () => ids.flatMap((id, i) => {
    const [b, a, l] = jeKind[id];
    const name = namen[id] || id;
    const text = `${name}: ${b} zu bestellen, ${a} abzubestellen` + (lesen.length ? `, ${l} nach dem Lesen zu bestellen` : "");
    return [i ? " · " : "", el("span", {klasse: "je-kind", title: text},
      el("span", {"aria-hidden": "true"}, el("span", {klasse: "name-lang"}, `${name} `), el("span", {klasse: "name-kurz"}, `${kurzname(name, Object.values(namen))} `), el("span", {klasse: "zahl-bestellen"}, String(b)), " / ", el("span", {klasse: "zahl-abbestellen"}, String(a)),
        lesen.length ? [" / ", el("span", {klasse: "zahl-lesen"}, `${l} ?`)] : null),
      el("span", {klasse: "nur-vorleser"}, text))];
  });
  if (zahl) {
    z.textContent = `${zahl} gewählt`;
    $("#auswahlsumme").replaceChildren(...kindZahlen());
  } else if (!app.detailtafel) {
    z.textContent = "Nichts gewählt";
    $("#auswahlsumme").textContent = "Tage antippen";
  } else {
    const tage = (zustand.uebersicht ? zustand.uebersicht.kinder : []).filter((k) => kindAktiv(k.id)).flatMap((k) => k.tage.filter((t) => zustand.von && t.datum >= zustand.von && t.datum <= bereichBis(zustand.von) && !wochentagAus(t.datum) && tagSichtbar(t)).map((t) => (ungelesenBestellbar(t) ? "gelesen-wird" : fristVorbei(t) ? "frist" : statusEff(k.id, t))));  // Tage, die beim Bestellen gelesen werden, stehen als „?“ in den Zahlen
    const unbekannt = tage.filter((st) => st === "unbekannt").length, gesperrt = tage.filter((st) => st === "nicht_bestellbar").length, frist = tage.filter((st) => st === "frist").length;  // frist: das Essen wird angeboten, ist aber nicht mehr änderbar
    z.textContent = zustand.von ? (zustand.spanne === 1 ? wochenName(zustand.von) : `${zustand.spanne} Wochen, KW ${kalenderwoche(zustand.von)}–${kalenderwoche(isoPlus(zustand.von, 7 * zustand.spanne - 7))}`) : "";
    // Die zweite Zeile ist nie leer, sonst springt die Höhe der Leiste in Wochen ohne Kita-Tage (Ferien, Schließzeit).
    if (ids.length) $("#auswahlsumme").replaceChildren(...kindZahlen(), unbekannt ? ` · ${unbekannt} unbekannt` : "", gesperrt ? ` · ${gesperrt} noch nicht bestellbar` : "");
    else $("#auswahlsumme").textContent = unbekannt ? `${unbekannt} unbekannt` : gesperrt ? "Noch nicht bestellbar" : frist ? "Frist vorbei" : (tage.length ? "Kein Angebot" : `Kein ${app.tag}`);
  }
  // Der Knopf mit Pfeil: die gewählte Aktion, sonst Bestellen. Eine Wahl, die keine Tage mehr hat, gilt nicht mehr; mit Auswahl nur bestellter Tage steht
  // von selbst Abbestellen da. Ohne Auswahl wird nie von selbst abbestellt.
  // „Bestellen“ umfasst auch die noch nicht gelesenen Tage (nl); „Beides“ nur die sicheren: Das Abbestellen geht nie auf einen ungelesenen Stand.
  const nb = bestellen.length, na = abbestellen.length, nl = lesen.length;
  if (!zahl && zustand.hatteAuswahl) zustand.aktionModus = null;  // die Wahl im Menü gilt für diese Auswahl: ist sie leer (Kästchen, Fenster „außerhalb“), gilt wieder Bestellen
  zustand.hatteAuswahl = zahl > 0;
  let modus = zustand.aktionModus;
  if (modus === "bestellen" && !(nb + nl) || modus === "abbestellen" && !na || modus === "beides" && !(nb && na)) modus = null;
  if (!modus) modus = zahl && !(nb + nl) && na ? "abbestellen" : "bestellen";
  zustand.aktionEff = modus;
  const kosten = kontoAuswahl(bestellen, "bestellen").cent;
  const preisText = kosten != null && nb && !nl ? " · " + euro(-kosten) : "";
  const erstattung = saldoText(kontoAuswahl(abbestellen, "abbestellen").cent);
  const netto = saldoText(kontoAuswahl(alle, "beides").cent);
  const zahlBestellen = nl ? (nb ? `${nb} + ${nl}` : `${nl}`) : `${nb}`;
  const tageText = (n) => `${n} ${n === 1 ? "Tag" : "Tage"}`;
  const haupt = $("#aktion");
  const [lang, kurz, anzahl] = {
    bestellen: [`${zahlBestellen} ${zahl ? "bestellen" : "offene bestellen"}${preisText} …`, `${zahlBestellen} bestellen …`, nb + nl],
    abbestellen: [`${na} ${zahl ? "abbestellen" : "bestellte abbestellen"} · ${erstattung} …`, `${na} abbestellen\n${erstattung} …`, na],
    beides: [`${nb} bestellen · ${na} abbestellen · ${netto} …`, `${nb} + ${na}\n${netto} …`, nb && na],
  }[modus];
  const ohneTage = !app.detailtafel && !zahl;
  haupt.querySelector(".lang").textContent = ohneTage ? "Bestellen" : lang; haupt.querySelector(".kurz").textContent = ohneTage ? "Bestellen" : kurz;
  haupt.querySelector(".kurz").dataset.reserve = na && (nb + nl) ? `${na} abbestellen\n${erstattung} …` : "";
  haupt.disabled = !anzahl;
  const lesenText = nl ? (nb ? `${nb} bestellen und ${nl} nach dem Lesen bestellen` : `${nl} nach dem Lesen bestellen`) : "";  // für den Vorleser: die Zahlen „9 + 10“ allein sagen das nicht
  haupt.setAttribute("aria-label", modus === "bestellen" && nl ? `${lesenText} …` : ohneTage ? "Bestellen: nichts gewählt" : lang);
  $("#aktion-menue").disabled = ohneTage;
  if (ohneTage) aktionsMenueSchliessen();
  const eintraege = {
    bestellen: [nl ? (nb ? `${nb} sicher, ${nl} nach dem Lesen` : `${nl} nach dem Lesen`) : `${tageText(nb)}${preisText}`, nb + nl], abbestellen: [tageText(na) + " · " + erstattung, na],
    beides: [`${nb} + ${na} Tage · ${netto}${nl ? ` · ohne ${nl} ungelesene` : ""}`, nb && na],
  };
  for (const [m, [detail, anz]] of Object.entries(eintraege)) {
    const knopf = $("#modus-" + m);
    const konten = anz ? ids.flatMap(id => {
      const konto = kontoAuswahl(alle.filter(s => s.startsWith(id + "|")), m);
      return konto.anzahl ? [`${namen[id] || id} ${saldoText(konto.cent)}`] : [];
    }) : [];
    const beschreibung = anz ? [detail, "Änderung: " + konten.join(" · ")].join("\n") : (m === "beides" ? "nur wenn beides ansteht" : "keine Tage");
    knopf.querySelector(".muted").textContent = beschreibung;
    knopf.disabled = !anz;
    knopf.setAttribute("aria-checked", String(m === modus));
    knopf.setAttribute("aria-label", `${knopf.querySelector("strong").textContent}: ${anz ? beschreibung : "nicht möglich"}`);
  }
  document.querySelector(".auswahlleiste").classList.toggle("aktiv", zahl > 0);
  $("#auswahl-leeren").hidden = zahl === 0;
  for (const box of document.querySelectorAll("[data-zeile]")) {
    const gewaehlt = zustand.auswahl.has(box.dataset.zeile);
    box.classList.toggle("gewaehlt", gewaehlt);
    const eingabe = box.querySelector("input");
    if (eingabe) eingabe.checked = gewaehlt;  // Kästchen und Auswahl bleiben gleich, auch wenn die Leiste die Woche automatisch wählt
  }
  for (const q of document.querySelectorAll("[data-quadrat]")) {
    const [kindId, datum] = q.dataset.quadrat.split("|");
    const kind = ((zustand.uebersicht || {}).kinder || []).find((k) => k.id === kindId);
    if (kind) quadratSetzen(q, kind, kind.tage.find((t) => t.datum === datum), datum);  // Auswahl, Wählbarkeit und Beschriftung folgen dem Stand
  }
  for (const kasten of document.querySelectorAll("#wochenkarte input.gruppenkasten")) gruppeAnzeigen(kasten);
  for (const knopf of document.querySelectorAll("button.wochenwahl")) wochenwahlSetzen(knopf, ((zustand.uebersicht || {}).kinder || []));
  const aufgaben = document.querySelector(".aufgaben");
  if (aufgaben && zustand.uebersicht && !aufgaben.contains(document.activeElement)) aufgaben.replaceWith(aufgabenListe(zustand.uebersicht));
  abrufSperreAnwenden();  // auch nach dem Neuaufbau der Ansicht
  const platz = $("#auswahlliste-platz");
  const neu = auswahlHinweis(zustand.kinder || []);
  const alt = $("#auswahlliste");
  if (neu && alt) {  // derselbe Knopf bleibt stehen (Fokus, Rückkehr nach dem Schließen), nur Text und zugänglicher Name ändern sich
    alt.replaceChildren(...neu.childNodes);
    alt.setAttribute("aria-label", neu.getAttribute("aria-label"));
  }
  else platz.replaceChildren(...(neu ? [neu] : []));
  auswahlAnpassen();
  welle();
  for (const [knoten, alt] of rollend) zahlenRollen(knoten, alt);  // erst nach dem Messen der Breite
}

export function auswahlHinweis(kinder) {
  const n = ausserhalbEintraege().length;
  if (!n) return null;
  return el("button", {klasse: "chip-knopf", type: "button", id: "auswahlliste", "aria-haspopup": "dialog", title: "Vorschau mit allen gewählten Tagen öffnen",
    "aria-label": `${n} gewählte ${n === 1 ? "Tag" : "Tage"} nicht in der Ansicht, anzeigen`, onclick: () => aktionStarten(zustand.aktionEff)}, symbol("ausserhalb"), `${n} außerhalb`);
}
