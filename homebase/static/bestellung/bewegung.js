/* Kurze Bewegungen zu Handlungen der Person: Häkchen-Welle, rollende Zahlen, Fortschritt im Knopf, gleitende Markierung und Wegziehen des Fensters.
   Regeln: Der neue Stand steht immer sofort in der Seite, die Bewegung liegt nur darüber und hält nichts auf. Aufrufe kommen ausschließlich aus
   Bedienhandlungen, nie aus einem Abgleich oder Abruf im Hintergrund. Bei „Bewegung reduzieren“ entfällt sie. Menü und Fenster öffnen und schließen
   über bestellung.css. */
import {fensterAbbrechen} from "./fenster.js";
import {el} from "./grund.js";

export function ruhig() { return matchMedia("(prefers-reduced-motion: reduce)").matches; }

/* --- Häkchen-Welle ------------------------------------------------------------------------------------------------- */
const WELLE_ABSTAND = 35, WELLE_TAG = 300, WELLE_GESAMT = 500;  // Millisekunden; viele Tage folgen dichter, damit die ganze Welle kurz bleibt

/* Vor dem Umschalten aufrufen: merkt sich das bisherige Aussehen der Knoten. Die Rückgabe danach aufrufen, dann läuft die Welle nach Datum durch. */
export function welleVorbereiten(knoten) {
  if (ruhig()) return () => {};
  const handy = matchMedia("(max-width: 560px)").matches;  // dort ist in der Tafel das Feld gefüllt, nicht die Zelle (bestellung.css)
  const alt = knoten.map((k) => {
    const flaeche = (handy && k.dataset.zeile && k.querySelector(".status")) || k, s = getComputedStyle(flaeche);
    return {k, flaeche, tag: (k.dataset.quadrat || k.dataset.zeile).split("|").reverse().join("|"), boxShadow: s.boxShadow, backgroundColor: s.backgroundColor, color: s.color};
  });
  return () => {
    const tage = [...new Set(alt.map((a) => a.tag))].sort();
    const abstand = Math.min(WELLE_ABSTAND, (WELLE_GESAMT - WELLE_TAG) / Math.max(1, tage.length - 1));
    for (const {k, flaeche, tag, boxShadow, backgroundColor, color} of alt) {
      const zeit = {duration: WELLE_TAG, delay: tage.indexOf(tag) * abstand, fill: "backwards", easing: "ease-out"};
      flaeche.animate([{boxShadow, backgroundColor, color}, {}], {...zeit, duration: 160});
      if (k.dataset.quadrat) k.animate([{transform: "scale(0.72)"}, {transform: "scale(1.14)", offset: 0.55}, {transform: "none"}], zeit);
    }
  };
}

/* --- Rollende Zahlen ----------------------------------------------------------------------------------------------- */
const ZAHL = /\d[\d.,]*/g;

/* Der Text steht schon neu im Knoten. Unterscheidet er sich vom alten nur in den Zahlen, rollen die geänderten Ziffern vom alten zum neuen Wert, Einer
   auf Einer. Der neue Wert bleibt durchgehend als Text stehen (während der Bewegung durchsichtig). Die sichtbaren Ziffern liegen darüber, nur als
   CSS-Inhalt und mit aria-hidden: Text und Vorleser kennen immer nur den neuen Wert. */
export function zahlenRollen(knoten, alt) {
  const neu = knoten.textContent;
  if (ruhig() || alt === neu || alt.replace(ZAHL, "#") !== neu.replace(ZAHL, "#")) return;
  const alteZahlen = alt.match(ZAHL) || [], teile = [], ziffern = [];
  let ende = 0;
  [...neu.matchAll(ZAHL)].forEach((fund, i) => {
    const vorher = alteZahlen[i].replace(/\D/g, ""), stellen = fund[0].replace(/\D/g, "").length;
    let stelle = 0;
    const zeichen = [...fund[0]].map((z) => {
      const still = () => el("span", {"data-zeichen": z});
      if (!/\d/.test(z)) return still();
      const a = vorher[vorher.length - stellen + stelle];
      stelle += 1;
      if (a === z) return still();
      const von = a == null ? 0 : Number(a), nach = Number(z), schritt = von < nach ? 1 : -1, folge = [];
      for (let n = von; n !== nach; n += schritt) folge.push(n);
      if (!folge.length) return still();
      const innen = el("span", {klasse: schritt > 0 ? "rolle" : "rolle ab", "data-zeichen": z, "data-rolle": (schritt > 0 ? folge : folge.reverse()).join("\n")});
      ziffern.push([innen, folge.length * schritt]);
      return el("span", {klasse: "ziffer"}, innen);
    });
    teile.push(neu.slice(ende, fund.index), el("span", {klasse: "zahl"}, el("span", {klasse: "wert"}, fund[0]), el("span", {klasse: "walze", "aria-hidden": "true"}, zeichen)));
    ende = fund.index + fund[0].length;
  });
  if (!ziffern.length) return;
  knoten.replaceChildren(...teile, neu.slice(ende));
  const laeufe = ziffern.map(([innen, zeilen]) => innen.animate([{transform: `translateY(${zeilen * 100}%)`}, {transform: "none"}], {duration: 450, easing: "cubic-bezier(0.2, 0.8, 0.2, 1)"}).finished);
  const erste = ziffern[0][0];
  Promise.all(laeufe).then(() => { if (knoten.contains(erste)) knoten.textContent = neu; }, () => {});  // danach wieder reiner Text; ein inzwischen ersetzter Inhalt bleibt
}

/* --- Fortschritt im Knopf ------------------------------------------------------------------------------------------ */
/* Füllt den Knopf bis zum Anteil der bearbeiteten Tage. Ganz voll wird er nie: „bearbeitet“ ist noch keine Bestätigung von MensaMax. */
export function fortschrittZeigen(knopf, bearbeitet, gesamt) {
  knopf.classList.add("laeuft");
  knopf.style.backgroundSize = `${Math.round((gesamt ? Math.min(1, bearbeitet / gesamt) : 0) * 94)}% 100%`;
}

/* --- Gleitende Markierung ------------------------------------------------------------------------------------------ */
let gleitet = null;  // {gruppe, von, start}: läuft über den Neuaufbau der Ansicht hinweg weiter

function lage(gruppe, ziel) {
  const g = gruppe.getBoundingClientRect(), z = ziel.getBoundingClientRect();
  return {x: z.left - g.left - gruppe.clientLeft, y: z.top - g.top - gruppe.clientTop, b: z.width, h: z.height};
}

/* Die Markierung gleitet in der Gruppe (CSS-Auswahl) vom alten zum neuen Eintrag. */
export function gleiten(gruppe, alt, ziel) {
  const g = document.querySelector(gruppe);
  gleitet?.fertig?.();
  gleitet = null;
  if (ruhig() || !g || !alt || !ziel || alt === ziel) return;
  gleitet = {gruppe, von: lage(g, alt), start: performance.now()};
  gleitenFortsetzen(ziel);
}

/* Nach dem Neuaufbau, mit dem jetzt gewählten Eintrag: dieselbe Bewegung an derselben Stelle weiterführen. */
export function gleitenFortsetzen(ziel) {
  const g = gleitet && document.querySelector(gleitet.gruppe), vergangen = gleitet ? performance.now() - gleitet.start : 0;
  if (!g || !ziel || vergangen >= GLEITEN) { gleitet = null; return; }
  const nach = lage(g, ziel), von = gleitet.von;
  gleitet.fertig?.();
  const marke = el("span", {klasse: "gleiter", "aria-hidden": "true"});
  Object.assign(marke.style, {width: nach.b + "px", height: nach.h + "px", left: nach.x + "px", top: nach.y + "px"});
  g.append(marke);
  ziel.classList.add("ankommend");
  const lauf = marke.animate([{transform: `translate(${von.x - nach.x}px, ${von.y - nach.y}px)`, width: von.b + "px"}, {transform: "none", width: nach.b + "px"}],
    {duration: GLEITEN, easing: "cubic-bezier(0.3, 1.4, 0.5, 1)"});
  lauf.currentTime = vergangen;
  let offen = true;  // nur einmal: Danach kann dasselbe Ziel schon zur nächsten Bewegung gehören
  const fertig = () => { if (offen) { offen = false; marke.remove(); ziel.classList.remove("ankommend"); } };
  gleitet.fertig = fertig;
  lauf.finished.then(fertig, fertig);
}
const GLEITEN = 380;

/* --- Fenster nach unten wegziehen (Handy) --------------------------------------------------------------------------- */
/* Am Kopf eines Fensters nach unten ziehen schließt es wie das Kreuz, mit derselben Rückfrage wie bei Esc; bleibt das Fenster dabei
   offen, federt es zurück. */
export function wegziehen(fenster) {
  let zug = null;
  const loslassen = () => { fenster.classList.remove("gezogen"); fenster.style.removeProperty("translate"); };
  fenster.addEventListener("pointerdown", (e) => {
    if (zug || !e.isPrimary || e.button || e.target.closest("button, a, input") || e.target.closest("dialog") !== fenster || !e.target.closest(".kopf")
        || !matchMedia("(max-width: 40rem)").matches) return;
    zug = {id: e.pointerId, y: e.clientY, t: e.timeStamp};
    fenster.setPointerCapture(e.pointerId);
  });
  fenster.addEventListener("pointermove", (e) => {
    if (!zug || e.pointerId !== zug.id || ruhig()) return;
    fenster.classList.add("gezogen");  // folgt dem Finger ohne Übergang
    fenster.style.translate = `0 ${Math.max(0, e.clientY - zug.y)}px`;
  });
  const ende = (e) => {
    if (!zug || e.pointerId !== zug.id) return;
    const weg = e.clientY - zug.y, tempo = weg / Math.max(1, e.timeStamp - zug.t);
    zug = null;
    const schliessen = e.type === "pointerup" && (weg > 110 || (weg > 30 && tempo > 0.5));
    // Erst nach dem Loslassen: Eine Rückfrage, die schon während pointerup aufgeht, schlösse der Browser gleich wieder (Klick daneben, closedby="any").
    setTimeout(() => {
      try {
        if (schliessen && fenster.open) fensterAbbrechen(fenster);
      } finally {
        loslassen();  // geschlossen gleitet es von hier aus hinaus, offen zurück an seinen Platz
      }
    });
  };
  fenster.addEventListener("pointerup", ende);
  fenster.addEventListener("pointercancel", ende);
  fenster.addEventListener("close", () => { zug = null; loslassen(); });
}
