/* Farbe und Foto der Kinder: das Zeichen vor dem Namen und die Felder zum Einstellen im Formular der App. */
import {el} from "./grund.js";

/* Dieselben Namen wie FARBEN im Bestellkern (kinderzeichen.py). Ohne eigene Wahl gilt die Reihenfolge der Kinder. */
export const FARBEN = [["blau", "Blau"], ["orange", "Orange"], ["gruen", "Grün"], ["pink", "Pink"], ["tuerkis", "Türkis"], ["rot", "Rot"], ["grau", "Grau"], ["violett", "Violett"]];
const KANTE = 192, MAX_FOTO = 32 * 1024;  // Kantenlänge und Größe des gespeicherten Fotos

/* Die Farbe des Kindes an Stelle i: die eigene Wahl, sonst die nächste, die kein anderes Kind gewählt hat. */
export function farbeVon(kinder, i) {
  const eigene = (k) => FARBEN.some(([f]) => f === k.farbe);
  if (eigene(kinder[i])) return kinder[i].farbe;
  const vergeben = new Set(kinder.filter(eigene).map((k) => k.farbe));
  const frei = FARBEN.map(([f]) => f).filter((f) => !vergeben.has(f));
  const vorgabe = frei.length ? frei : FARBEN.map(([f]) => f);
  return vorgabe[kinder.slice(0, i).filter((k) => !eigene(k)).length % vorgabe.length];
}

/* Rundes Zeichen eines Kindes: das Foto mit Rand in der Farbe des Kindes, sonst der Text (Anfangsbuchstabe) auf dieser Farbe. Der Name steht immer daneben
   oder am Knopf, deshalb ist das Zeichen für Vorleser unsichtbar. */
export function kinderzeichen(kinder, i, klasse = "", text = null) {
  const kind = kinder[i];
  return el("span", {klasse: ["kuerzel", klasse, "farbe-" + farbeVon(kinder, i), kind.foto ? "mit-foto" : ""].filter(Boolean).join(" "), "aria-hidden": "true"},
    kind.foto ? el("img", {src: kind.foto, alt: "", draggable: false}) : text ?? kind.name.slice(0, 1).toUpperCase());
}

function alsJpeg(flaeche) {
  for (const guete of [0.85, 0.7, 0.5, 0.3]) {
    const adresse = flaeche.toDataURL("image/jpeg", guete);
    if (adresse.length <= MAX_FOTO * 4 / 3) return adresse;
  }
  return null;
}

/* Felder „Farbe“ und „Foto“ für das Formular der App. kinder: alle Kinder in ihrer Reihenfolge, i: das bearbeitete (ein neues steht am Ende).
   await werte() liefert {farbe, foto}: null heißt Vorgabe bzw. kein Foto. Es wartet auf ein Bild, das noch geöffnet wird; ging das nicht, kommt null statt
   der Werte, die Meldung steht am Feld, und die App speichert nichts. */
export function kinderzeichenFelder(kinder, i) {
  const kind = kinder[i];
  const vorgabe = () => farbeVon(kinder.map((k, n) => (n === i ? {...k, farbe: null} : k)), i);
  let foto = kind.foto || null, bild = null, ausschnitt = null, oeffnen = null;
  const flaeche = el("canvas", {width: KANTE, height: KANTE, klasse: "foto-flaeche", hidden: true, tabIndex: 0, role: "img", "aria-label": "Ausschnitt des Fotos. Mit den Pfeiltasten oder durch Ziehen verschieben."});
  const zoom = el("input", {type: "range", min: "1", max: "5", step: "0.05", value: "1"});
  const zoomFeld = el("label", {klasse: "foto-zoom", hidden: true}, "Vergrößern", zoom);
  const probe = el("span", {klasse: "foto-probe"});
  const meldung = el("p", {klasse: "small foto-meldung", role: "status", hidden: true});
  const datei = el("input", {type: "file", accept: "image/*", klasse: "nur-vorlesen", tabIndex: -1, "aria-hidden": "true", "data-foto-datei": ""});
  const waehlen = el("button", {klasse: "knopf", type: "button", onclick: () => datei.click()});
  const entfernen = el("button", {klasse: "knopf", type: "button", onclick: () => { foto = null; bild = null; oeffnen = null; meldung.hidden = true; zeigen(); waehlen.focus(); }}, "Foto entfernen");
  const punkte = el("div", {klasse: "farbwahl"}, [["", "Automatisch"], ...FARBEN].map(([wert, name]) => el("label", {klasse: "farbpunkt", title: name},
    el("input", {type: "radio", name: "farbe", value: wert, checked: wert === (kind.farbe || ""), onchange: () => zeigen()}),
    el("span", {klasse: "kuerzel farbe-" + (wert || vorgabe()), "aria-hidden": "true"}, wert ? "" : "A"), el("span", {klasse: "nur-vorlesen"}, name))));
  const farbname = el("span", {klasse: "muted"});
  const feld = el("fieldset", {klasse: "feld kinderzeichen"}, el("legend", {}, "Farbe und Foto (freiwillig)"),
    el("div", {klasse: "zeichen-zeile"}, probe, el("div", {klasse: "zeichen-farben"}, punkte, el("span", {klasse: "small"}, "Farbe: ", farbname))),
    flaeche, zoomFeld, el("div", {klasse: "zeile"}, waehlen, entfernen, datei), meldung);
  const farbe = () => feld.querySelector('input[name="farbe"]:checked')?.value || null;

  function zeigen() {
    const name = () => feld.closest("form")?.querySelector('[name="name"]')?.value.trim() || kind.name || "?";
    probe.replaceChildren(kinderzeichen(kinder.map((k, n) => (n === i ? {...k, name: name(), farbe: farbe(), foto} : k)), i, "gross"));
    farbname.textContent = farbe() ? FARBEN.find(([f]) => f === farbe())[1] : "automatisch";
    waehlen.textContent = foto ? "Anderes Foto wählen" : "Foto wählen";
    entfernen.hidden = !foto;
    flaeche.hidden = zoomFeld.hidden = !bild;
  }
  function zeichnen() {
    const seite = Math.min(bild.width, bild.height) / Number(zoom.value);
    ausschnitt.x = Math.min(Math.max(ausschnitt.x, seite / 2), bild.width - seite / 2);
    ausschnitt.y = Math.min(Math.max(ausschnitt.y, seite / 2), bild.height - seite / 2);
    const stift = flaeche.getContext("2d");
    stift.fillStyle = "#fff";  // durchsichtige Bilder bekommen Weiß statt Schwarz
    stift.fillRect(0, 0, KANTE, KANTE);
    stift.imageSmoothingQuality = "high";
    stift.drawImage(bild, ausschnitt.x - seite / 2, ausschnitt.y - seite / 2, seite, seite, 0, 0, KANTE, KANTE);
    foto = alsJpeg(flaeche);
    zeigen();
  }
  function verschieben(dx, dy) {  // in Punkten der gezeigten Fläche
    const faktor = Math.min(bild.width, bild.height) / Number(zoom.value) / (flaeche.clientWidth || KANTE);
    ausschnitt.x -= dx * faktor;
    ausschnitt.y -= dy * faktor;
    zeichnen();
  }
  function melden(text, fehler = false) {
    meldung.textContent = text;
    meldung.classList.toggle("fehler", fehler);
    meldung.hidden = false;
    if (fehler) meldung.scrollIntoView({block: "nearest"});  // im langen Fenster nie hinter der festen Knopfreihe
  }
  async function werte() {
    while (oeffnen) if (!await oeffnen) return null;
    return {farbe: farbe(), foto};
  }
  datei.addEventListener("change", () => {
    const gewaehlt = datei.files[0];
    datei.value = "";  // dieselbe Datei lässt sich danach noch einmal wählen
    if (!gewaehlt) return;
    melden("Foto wird geöffnet …");
    const lauf = createImageBitmap(gewaehlt).then((neu) => {  // nach der Aufnahmelage gedreht; braucht keine weitere Freigabe in der CSP
      if (oeffnen !== lauf) return true;  // inzwischen ein anderes gewählt oder das Foto entfernt
      meldung.hidden = true;
      bild = neu;
      zoom.value = "1";
      ausschnitt = {x: neu.width / 2, y: neu.height / 2};
      zeichnen();
      flaeche.focus();
      return true;
    }).catch(() => {
      if (oeffnen !== lauf) return true;
      melden("Dieses Bild lässt sich nicht öffnen. Bitte ein Foto als JPEG oder PNG wählen.", true);
      return false;
    }).finally(() => { if (oeffnen === lauf) oeffnen = null; });
    oeffnen = lauf;
  });
  zoom.addEventListener("input", zeichnen);
  let griff = null;
  flaeche.addEventListener("pointerdown", (e) => { griff = {x: e.clientX, y: e.clientY}; flaeche.setPointerCapture(e.pointerId); });
  flaeche.addEventListener("pointermove", (e) => { if (griff) { verschieben(e.clientX - griff.x, e.clientY - griff.y); griff = {x: e.clientX, y: e.clientY}; } });
  for (const ende of ["pointerup", "pointercancel"]) flaeche.addEventListener(ende, () => { griff = null; });
  flaeche.addEventListener("keydown", (e) => {
    const weg = {ArrowLeft: [8, 0], ArrowRight: [-8, 0], ArrowUp: [0, 8], ArrowDown: [0, -8]}[e.key];
    if (weg) { e.preventDefault(); verschieben(...weg); }
  });
  zeigen();
  return {feld, zeigen, werte};
}
