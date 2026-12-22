/* Das Dialogfenster #fenster, das Bestelloberfläche und App gemeinsam nutzen. */
import {$, el} from "./grund.js";
import {zustand} from "./zustand.js";

/* Eine neue Nummer je Fenster: Eine späte Antwort erkennt so, dass inzwischen ein anderes offen ist. */
export function fensterOeffnen(titel, ...inhalt) {
  const f = $("#fenster");
  zustand.dialogNr += 1;
  f.oncancel = null;
  f.replaceChildren(el("div", {klasse: "kopf"}, el("h2", {id: "fenster-titel"}, titel),
    el("button", {klasse: "schliessen", type: "button", "aria-label": "Fenster schließen", onclick: () => fensterAbbrechen(f)}, "×")), ...inhalt.flat().filter((t) => t != null && t !== false));  // leere Teile (z. B. eine leere Ergebnisliste) nie als Text „null“
  if (!f.open) {
    const ausloeser = fokusMerken();
    f.showModal();
    f.addEventListener("close", () => fokusZurueck(ausloeser), {once: true});  // der Browser findet den Auslöser nicht mehr, wenn die Tafel inzwischen neu aufgebaut ist
  }
  return f;
}

/* Schließen wie mit Escape: Das Ereignis cancel darf es verhindern (Rückfrage nach abgewählten Tagen). Ältere Browser kennen requestClose() nicht. */
export function fensterAbbrechen(f) {
  if (f.requestClose) return f.requestClose();
  if (f.open && f.dispatchEvent(new Event("cancel", {cancelable: true}))) f.close();
}

/* Merkt sich das fokussierte Element als CSS-Auswahl, damit es sich nach einem Neuaufbau wiederfindet: über seine Kennung, sonst über seine data-Merkmale
   (Kind, Tag, Woche), sonst über Name und Wert, Beschriftung oder Titel. */
export function fokusMerken(e = document.activeElement) {
  if (!e || e === document.body) return null;
  if (e.id) return "#" + CSS.escape(e.id);
  const merkmale = [...e.attributes].filter((a) => a.name.startsWith("data-")).map((a) => a.name);
  if (!merkmale.length) merkmale.push(...[["name", "value"], ["aria-label"], ["title"]].find((namen) => namen.every((n) => e.hasAttribute(n))) || []);
  return merkmale.length ? e.localName + merkmale.map((n) => `[${n}="${CSS.escape(e.getAttribute(n))}"]`).join("") : null;
}

/* Den Tastaturfokus auf das gemerkte Element setzen, falls er verloren ging (es wurde beim Neuaufbau ersetzt). Ein anderer Fokus bleibt. */
export function fokusZurueck(gemerkt) {
  const e = document.activeElement;
  const verloren = e === document.body || !!e.closest("dialog:not([open])");  // direkt nach dem Schließen steht der Fokus noch kurz im geschlossenen Fenster
  if (gemerkt && verloren) document.querySelector(gemerkt)?.focus({preventScroll: true});
}
