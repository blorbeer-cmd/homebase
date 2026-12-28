/* Angezeigter Zeitraum: Woche, 1 bis 12 Wochen und der Kalender für einen eigenen Zeitraum. */
import {abrufSperreAnwenden} from "./abruf.js";
import {gleiten, gleitenFortsetzen} from "./bewegung.js";
import {fensterFuss, fensterMessen, schliessenKnopf} from "./fenster.js";
import {$, dargestellt, datumKurz, el, isoPlus, kalendertage, kalenderwoche, montagVon, symbol, WOCHENTAGE_ALLE} from "./grund.js";
import {sammelnSperren} from "./leiste.js";
import {app, heuteIso, zustand} from "./zustand.js";

/* Zeitraum der Ansicht: 1, 2, 4, 8 oder 12 Wochen ab dem angezeigten Montag, oder ein eigener Zeitraum (zustand.eigen: Kalender, höchstens 12 Wochen;
   Tage außerhalb von Beginn und Ende bleiben ausgeblendet). Die Übersicht liest immer ein Fenster von 12 Wochen, das den ganzen Zeitraum enthält:
   ab dieser Woche, solange der Zeitraum darin liegt, sonst ab dem angezeigten Montag. */
export const SPANNEN = [1, 2, 4, 8, 12];
export const WOCHEN_MAX = 12;
export const UEBERSICHT_WOCHEN = 12;
export function fensterWochen() { return Math.max(UEBERSICHT_WOCHEN, zustand.spanne); }
export function bereichBis(montag) { return isoPlus(montag, 7 * zustand.spanne - 1); }

export function fensterVon() {
  const heute = montagVon(heuteIso()), von = zustand.von || heute;
  if (zustand.fensterVon) return zustand.fensterVon;  // ein gewählter Zeitraum hält sein Fenster fest, bis man aus ihm herausblättert
  return von >= heute && isoPlus(von, 7 * (zustand.spanne - 1)) <= isoPlus(heute, 7 * (zustand.wochen - 1)) ? heute : von;
}
/* Ohne Detailtafel zeigt die Liste nur die Wochen des gewählten Zeitraums (Montage), mit ihr die Übersicht das ganze geladene Fenster. */
export function gezeigteWochen(u) {
  return Array.from({length: u.wochen}, (_, w) => isoPlus(u.von, 7 * w)).filter((m) => app.detailtafel || (m >= zustand.von && m <= bereichBis(zustand.von)));
}

/* Vor jedem Laden: Montag und Länge des Zeitraums festlegen. Die Wochenliste bleibt oft lange offen (Küchentablet): Beginnt eine neue Woche und zeigte sie die
   bisherige, geht sie mit. */
export function zeitraumFestlegen() {
  const heute = montagVon(heuteIso());
  zustand.spanne ||= grundspanne();
  if (!app.detailtafel && !zustand.eigen && zustand.von && zustand.von === zustand.laufendeWoche) zustand.von = heute;
  zustand.von = zustand.von ? montagVon(zustand.von) : heute;
  zustand.laufendeWoche = heute;
}
export function grundspanne() { return app.detailtafel ? 1 : 4; }
export function uebersichtPfad() { return `uebersicht?wochen=${zustand.wochen}&von=${fensterVon()}`; }

/* Zwischen dem Wechsel von Zeitraum oder Woche und dem Neuaufbau der Tafel zeigen Beschriftung und Zellen noch den alten Stand: Aktionen warten, bis der neue Zeitraum geladen ist. */
export function zeitraumLaedt() {
  zustand.laedt = true;
  abrufSperreAnwenden();  // auch die Abrufknöpfe warten: sie würden sonst eine andere Woche lesen, als noch angezeigt wird
  for (const id of ["aktion", "aktion-menue"]) { const k = document.getElementById(id); if (k) k.disabled = true; }
  sammelnSperren(true);  // auch die Gruppenkästchen warten auf den neuen Zeitraum
}

/* Am Handy schwebt die Zeile mit dem Zeitraum ganz unten, knapp unter der Aktionsleiste (Wochenliste). */
export function zeileUnten() {
  const zeile = document.querySelector(".wochenansicht > .woche.karte");
  return zeile && getComputedStyle(zeile).position === "fixed" ? zeile : null;
}
/* Dort lässt sich von jeder Stelle der Liste aus blättern. Ein neuer Zeitraum beginnt dann wieder mit seiner ersten Woche. */
export function wegZumListenanfang() {
  const liste = document.querySelector(".wochenansicht > .wochenliste");
  if (!liste || !zeileUnten()) return 0;
  return Math.min(0, liste.getBoundingClientRect().top - parseFloat(getComputedStyle(liste).scrollMarginTop));
}
function anListenanfang() {
  const weg = wegZumListenanfang();
  if (weg) scrollBy({top: weg, behavior: "instant"});
}

export async function wocheSetzen(montag) {
  zeitraumLaedt();
  zustand.eigen = null;  // Blättern verlässt einen eigenen Zeitraum, die Länge bleibt
  zustand.von = montag;
  if (zustand.fensterVon && (montag < zustand.fensterVon || isoPlus(montag, 7 * (zustand.spanne - 1)) > isoPlus(zustand.fensterVon, 7 * (zustand.wochen - 1)))) { zustand.fensterVon = null; zustand.wochen = fensterWochen(); }
  await app.neuLaden();
  anListenanfang();
}

/* „Heute“: zurück zur aktuellen Woche, die Länge des Zeitraums bleibt. */
export function aktuellerZeitraum() {
  zeitraumLaedt();
  zustand.eigen = null;
  zustand.von = null;
  zustand.fensterVon = null;
  zustand.wochen = fensterWochen();
  return app.neuLaden();
}

export async function spanneSetzen(wochen) {
  zeitraumLaedt();
  const imFeld = !!(document.activeElement && document.activeElement.closest && document.activeElement.closest("#zeitraum-wahl"));
  const chip = (n) => document.querySelector(`#zeitraum-wahl input[value="${n}"]`)?.closest(".chip");
  gleiten("#zeitraum-wahl", zustand.eigen ? $("#eigener-zeitraum") : chip(zustand.spanne), chip(wochen));
  zustand.eigen = null;
  zustand.spanne = wochen;
  zustand.fensterVon = null;
  zustand.wochen = fensterWochen();
  await app.neuLaden();
  anListenanfang();
  if (zustand.eigen) return;  // inzwischen im Kalender gewählt
  // Bei schnellen Wechseln baut schon die ältere Antwort die Tafel mit der jüngsten Wahl auf: Markierung und Fokus gehören immer zu dieser.
  gleitenFortsetzen(chip(zustand.spanne));
  // Die Tafel wird neu aufgebaut: Wer mit den Pfeiltasten in der Zeitraumwahl war, bleibt dort (sonst wäre der Fokus am Seitenkopf verloren).
  const fokus = document.activeElement;
  if (imFeld && (!fokus || fokus === document.body)) document.querySelector(`#zeitraum-wahl input[value="${zustand.spanne}"]`)?.focus();
}

/* „Eigener Zeitraum“: Kalender mit zwei Monaten. Der erste Klick wählt den Beginn, der zweite das Ende. Das Ende liegt nie vor dem Beginn (ein früherer Tag
   wird zum neuen Beginn) und höchstens 12 Wochen danach; Tage vor heute sind gesperrt. Übernommen wird erst mit „Übernehmen“. */
export const MONATE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"];
export function letzterTagImZeitraum(von) { return isoPlus(montagVon(von), 7 * WOCHEN_MAX - 1); }

export function kalenderOeffnen() {
  const fenster = $("#kalender");
  const heute = heuteIso();
  let von = zustand.eigen ? zustand.eigen.von : null, bis = zustand.eigen ? zustand.eigen.bis : null;
  let monat = (von || heute).slice(0, 8) + "01";  // erster Tag des linken Monats
  const titel = el("h2", {id: "kalender-titel"}, "Eigener Zeitraum");
  const status = el("p", {klasse: "kal-status", role: "status", "aria-live": "polite"});
  const nurWoche = () => !app.detailtafel && !!von && !bis;  // Wochenliste: Ein einzelner Tag springt zu seiner Woche
  const uebernehmen = el("button", {klasse: "knopf haupt", type: "button", id: "kal-uebernehmen"}, "Übernehmen");
  const monate = el("div", {klasse: "kal-monate"});
  const naechsterMonat = (iso, n) => { const d = new Date(iso + "T12:00:00"); d.setDate(1); d.setMonth(d.getMonth() + n); return isoPlus(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-01`, 0); };
  const gesperrt = (d) => d < heute || (!!von && !bis && d > letzterTagImZeitraum(von));
  const waehlen = (d) => {
    if (!von || bis) { von = d; bis = null; }  // neuer Beginn
    else if (d < von) von = d;  // ein früherer Tag wird zum Beginn, das Ende liegt nie davor
    else bis = d;
    zeichnen();
    fenster.querySelector(`[data-kal="${d}"]`)?.focus();
  };
  const monatBlock = (erster) => {
    const d = new Date(erster + "T12:00:00");
    const tage = [];
    const versatz = (d.getDay() + 6) % 7;
    for (let i = 0; i < versatz; i += 1) tage.push(el("span", {"aria-hidden": "true"}));
    const monatEnde = new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate();
    for (let n = 1; n <= monatEnde; n += 1) {
      const iso = `${erster.slice(0, 8)}${String(n).padStart(2, "0")}`;
      const imBereich = !!von && iso >= von && iso <= (bis || von);
      const name = new Date(iso + "T12:00:00").toLocaleDateString("de-DE", {weekday: "long", day: "numeric", month: "long", year: "numeric"});
      tage.push(el("button", {type: "button", klasse: "kal-tag" + (imBereich ? " im-bereich" : "") + (iso === von || iso === (bis || von) ? " rand" : "") + (iso === heute ? " heute" : ""),
        "data-kal": iso, disabled: gesperrt(iso), "aria-pressed": imBereich ? "true" : "false",
        "aria-label": name + (iso === von ? ", Beginn" : "") + (bis && iso === bis ? ", Ende" : ""), onclick: () => waehlen(iso)}, String(n)));
    }
    return el("div", {klasse: "kal-monat"}, el("strong", {klasse: "kal-name"}, `${MONATE[d.getMonth()]} ${d.getFullYear()}`),
      el("div", {klasse: "kal-raster", role: "group", "aria-label": `${MONATE[d.getMonth()]} ${d.getFullYear()}`},
        WOCHENTAGE_ALLE.map(([, text]) => el("span", {klasse: "kal-kopf small muted", "aria-hidden": "true"}, text)), tage));
  };
  const zeichnen = () => {
    monate.replaceChildren(monatBlock(monat), monatBlock(naechsterMonat(monat, 1)));
    const wochen = von && bis ? zeitraumWochen(von, bis) : 0;
    status.textContent = von && bis ? `${datumKurz(von)} bis ${datumKurz(bis)} · ${wochen === 1 ? "1 Woche" : wochen + " Wochen"} (KW ${kalenderwoche(montagVon(von))}${wochen > 1 ? "–" + kalenderwoche(montagVon(bis)) : ""})`
      : von ? `Beginn ${datumKurz(von)}. Jetzt das Ende wählen (höchstens ${WOCHEN_MAX} Wochen)` + (nurWoche() ? " oder nur diese Woche zeigen." : ".") : app.detailtafel ? "Beginn wählen." : "Tag einer Woche oder Beginn eines Zeitraums wählen.";
    uebernehmen.disabled = !(von && bis) && !nurWoche();
    uebernehmen.textContent = nurWoche() ? `KW ${kalenderwoche(montagVon(von))} zeigen` : "Übernehmen";
  };
  const blaettern = (n) => { monat = naechsterMonat(monat, n); zeichnen(); };
  uebernehmen.onclick = async () => {
    const woche = nurWoche();
    if (!woche && (!von || !bis || bis < von || zeitraumWochen(von, bis) > WOCHEN_MAX)) return;  // Beginn und Ende müssen gültig sein
    zeitraumLaedt();
    zustand.eigen = woche ? null : {von, bis};
    zustand.spanne = woche ? 1 : zeitraumWochen(von, bis);
    zustand.von = montagVon(von);
    zustand.fensterVon = null;
    zustand.wochen = fensterWochen();
    zustand.filterOffen = false;  // am Handy gibt das Filterfeld den Blick auf den gewählten Zeitraum frei
    fenster.close();
    await app.neuLaden();
    anListenanfang();
    const feld = document.getElementById("eigener-zeitraum");
    (dargestellt(feld) ? feld : document.getElementById("filter-umschalten"))?.focus();
  };
  fenster.onkeydown = (e) => {  // Pfeiltasten bewegen sich durch die Tage
    const tag = e.target.closest && e.target.closest("[data-kal]");
    const schritt = {ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7}[e.key];
    if (!tag || !schritt) return;
    e.preventDefault();
    const ziel = isoPlus(tag.dataset.kal, schritt);
    if (gesperrt(ziel)) return;  // ein gesperrter Tag ist kein Ziel: der Fokus bleibt, nichts wird neu gezeichnet
    if (ziel < monat) blaettern(-1); else if (ziel >= naechsterMonat(monat, 2)) blaettern(1);
    fenster.querySelector(`[data-kal="${ziel}"]`)?.focus();  // nach dem Neuzeichnen: der neu erzeugte Knopf des Zieltags
  };
  fenster.replaceChildren(el("div", {klasse: "kopf"}, titel,
    el("button", {klasse: "schliessen", type: "button", "aria-label": "Fenster schließen", onclick: () => fenster.close()}, symbol("schliessen"))),
    el("div", {klasse: "kal-wrap"},
      el("div", {klasse: "kal-leiste"}, el("button", {klasse: "knopf", type: "button", "aria-label": "Früherer Monat", onclick: () => blaettern(-1)}, symbol("zurueck")),
        el("button", {klasse: "knopf", type: "button", "aria-label": "Späterer Monat", onclick: () => blaettern(1)}, symbol("weiter"))),
      monate),
    el("div", {klasse: "kal-unten"}, status,
      fensterFuss(schliessenKnopf("Abbrechen", {onclick: () => fenster.close()}), uebernehmen)));
  fenster.setAttribute("aria-labelledby", "kalender-titel");
  zeichnen();
  if (!fenster.open) fenster.showModal();
  fensterMessen(fenster);
}

export function zeitraumWochen(von, bis) {
  const montag = (iso) => { const d = new Date(iso + "T12:00:00"); d.setDate(d.getDate() - ((d.getDay() + 6) % 7)); return d; };
  return Math.round(kalendertage(montag(von), montag(bis)) / 7) + 1;
}
