/* Den Zeitraum mit dem Finger blättern: nach links wischen zeigt den nächsten, nach rechts den vorherigen, wie die Pfeile um die Länge des Zeitraums.
   Der Inhalt folgt dem Finger. Weit genug oder schnell genug gezogen gleitet er hinaus und der neue kommt von der anderen Seite herein, sonst federt er
   zurück. Senkrechtes Scrollen und Vergrößern bleiben beim Browser (touch-action in bestellung.css). Bei „Bewegung reduzieren“ verschiebt sich nichts,
   der neue Inhalt blendet nur kurz ein. */
import {ruhig} from "./bewegung.js";
import {$, isoPlus} from "./grund.js";
import {wocheSetzen} from "./zeitraum.js";
import {app, zustand} from "./zustand.js";

const RAND = 20;       // Pixel am Bildschirmrand: Dort beginnt die Zurück-Geste des Handys
const BEGINN = 14;     // erst ab hier gilt es als Wischen
const LANGSAM = 400;   // Millisekunden: Dauert das Laden länger, ist der bisherige Inhalt bis dahin wieder zu sehen

let zug = null;        // laufende Geste: {id, x, y, zeit, dx, zieht}
let nummer = 0;        // nur die jüngste Geste blättert

/* Bewegt wird, was zum Zeitraum gehört: die Wochenliste, mit Detailtafel die Tafel. Immer neu gesucht, weil ein Abgleich sie jederzeit ersetzen kann. */
function flaeche() { return document.querySelector(app.detailtafel ? "#wochenkarte > :is(.tafel-rahmen, .tafel-leer)" : ".wochenliste"); }
function amRichtigenOrt(ziel) { return !!ziel.closest?.(app.detailtafel ? "#wochenkarte" : ".wochenansicht") && !ziel.closest(".filterfeld, .auswahlleiste, dialog"); }
function frei() { return app.sichtbar() && !zustand.laedt && !$("#fenster").open && !$("#kalender").open; }

function verschieben(dx) {
  const f = flaeche();
  if (!f || ruhig()) return;
  f.style.translate = dx ? `${dx}px 0` : "";
  f.style.opacity = dx ? String(1 - Math.min(Math.abs(dx) / f.offsetWidth, 1) * 0.35) : "";
}

function zurueckfedern() {
  const f = flaeche(), translate = f?.style.translate, opacity = f?.style.opacity;
  verschieben(0);
  if (translate) f.animate([{translate, opacity}, {translate: "0 0", opacity: 1}], {duration: 260, easing: "cubic-bezier(0.3, 1.4, 0.5, 1)"});
}

async function blaettern(richtung) {
  const nr = ++nummer, von = zustand.von, spanne = zustand.spanne, eigen = zustand.eigen, alt = flaeche();
  const translate = alt.style.translate || "0 0", opacity = alt.style.opacity || 1;
  verschieben(0);
  let raus = null;
  if (!ruhig()) {
    raus = alt.animate([{translate, opacity}, {translate: `${-richtung * 100}% 0`, opacity: 0}], {duration: 140, easing: "ease-in", fill: "forwards"});
    await raus.finished.catch(() => {});
    // Inzwischen anders geblättert, ein Fenster geöffnet oder die Ansicht verlassen: Die Geste verfällt.
    if (nr !== nummer || !frei() || zustand.von !== von || zustand.spanne !== spanne || zustand.eigen !== eigen) { raus.cancel(); return; }
  }
  const warten = setTimeout(() => { raus?.cancel(); if (raus && alt.isConnected) alt.animate([{opacity: 0}, {opacity: 1}], 150); }, LANGSAM);
  const ziel = isoPlus(von, richtung * 7 * spanne);
  try { await wocheSetzen(ziel); } finally { clearTimeout(warten); raus?.cancel(); }
  const neu = flaeche();
  if (!neu || neu === alt || zustand.von !== ziel) return;  // nicht geladen (die Ansicht nennt den Grund) oder schon weitergeblättert
  neu.animate(ruhig() ? [{opacity: 0.4}, {opacity: 1}] : [{translate: `${richtung * 36}% 0`, opacity: 0}, {translate: "0 0", opacity: 1}],
    {duration: ruhig() ? 140 : 220, easing: "cubic-bezier(0.2, 0.7, 0.3, 1)"});
  document.querySelector(".wochenwahl-mitte")?.animate([{backgroundColor: "var(--lilac)"}, {}], {duration: 700, easing: "ease-out"});  // der neue Zeitraum leuchtet kurz auf
}

/* Einmal beim Start (index.js). Nur Finger: Mit Maus und Tastatur blättern die Pfeile. */
export function wischenEinrichten() {
  document.addEventListener("pointerdown", (e) => {
    if (!e.isPrimary || e.pointerType !== "touch" || e.clientX < RAND || e.clientX > document.documentElement.clientWidth - RAND) return;
    if (!amRichtigenOrt(e.target) || !frei() || !flaeche()) return;
    zug = {id: e.pointerId, x: e.clientX, y: e.clientY, zeit: e.timeStamp, dx: 0, zieht: false};
  });
  document.addEventListener("pointermove", (e) => {
    if (e.pointerId !== zug?.id) return;
    zug.dx = e.clientX - zug.x;
    if (!zug.zieht && Math.abs(zug.dx) > BEGINN && Math.abs(zug.dx) > 1.4 * Math.abs(e.clientY - zug.y)) {
      zug.zieht = true;
      nummer += 1;
      for (const lauf of flaeche()?.getAnimations() || []) lauf.cancel();  // ab jetzt folgt der Inhalt nur dem Finger
    }
    if (zug.zieht) verschieben(zug.dx);
  });
  const ende = (e) => {
    if (e.pointerId !== zug?.id) return;
    const {dx, zeit, zieht} = zug, tempo = Math.abs(dx) / Math.max(1, e.timeStamp - zeit), f = flaeche();
    zug = null;
    if (!zieht || !f) return;
    const weit = Math.abs(dx) > Math.min(80, f.offsetWidth / 4) || (Math.abs(dx) > 32 && tempo > 0.4);
    if (e.type === "pointerup" && weit && frei()) blaettern(dx < 0 ? 1 : -1); else zurueckfedern();
  };
  document.addEventListener("pointerup", ende);
  document.addEventListener("pointercancel", ende);
}
