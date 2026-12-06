// Service Worker von homebase: hält nur die Oberfläche (App-Hülle) für den Start ohne Netz bereit.
// Nie zwischengespeichert werden die API (/api/…) und alles andere: Daten stammen immer vom Server,
// ohne Verbindung zeigt die App "Stand unbekannt". Die Hülle enthält keine persönlichen Daten.
//
// Strategie "erst Netz": Online kommt immer die aktuelle Version vom Server. Der Zwischenspeicher wird nur genutzt, wenn der
// Server nicht erreichbar ist (Netzfehler oder Fehlerantwort 5xx). Er enthält immer einen zusammengehörigen Satz: Ein neuer Satz
// entsteht in einem eigenen Speicher und ersetzt den alten erst, wenn alle Dateien vollständig geladen und geschrieben sind
// (Marke zuletzt; aufgeräumt werden nur ältere Sätze). Ein unterbrochenes Update lässt den bisherigen, vollständigen Satz unberührt. Jeder Fehler des Speichers
// (öffnen, schreiben, lesen) darf den Online-Start nie verhindern.
const PRAEFIX = "homebase-huelle-";
const MARKE = "/__vollstaendig";
const HUELLE = ["/", "/index.html", "/app.css", "/app.js", "/icon.svg", "/manifest.webmanifest",
  "/icon-192.png", "/icon-512.png", "/icon-maskable-512.png", "/apple-touch-icon.png"];

let laufendesUpdate = null;

async function satzLaden() {
  const antworten = [];
  for (const pfad of HUELLE) {
    const antwort = await fetch(new Request(pfad, { cache: "no-cache" }));
    if (!antwort.ok) throw new Error(`${pfad}: ${antwort.status}`);
    antworten.push([pfad, antwort]);
  }
  return antworten;
}

async function huelleAktualisieren() {
  const antworten = await satzLaden();
  const name = `${PRAEFIX}${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  const speicher = await caches.open(name);
  try {
    for (const [pfad, antwort] of antworten) await speicher.put(pfad, antwort);
    await speicher.put(MARKE, new Response("ok"));
  } catch (fehler) {
    await caches.delete(name);
    throw fehler;
  }
  // Aufräumen nur von Sätzen, die älter sind als der eigene: Ein gleichzeitig laufendes Update (z. B. einer neuen Worker-Version)
  // schreibt womöglich noch in einen neueren Satz, der nicht gelöscht werden darf. Die Namen sind nach Zeit geordnet.
  for (const andere of await caches.keys()) if (andere.startsWith(PRAEFIX) && andere < name) await caches.delete(andere);
}

function huelleEinmalAktualisieren() {
  if (!laufendesUpdate) laufendesUpdate = huelleAktualisieren().catch(() => {}).finally(() => { laufendesUpdate = null; });
  return laufendesUpdate;
}

async function vollstaendigerSpeicher() {
  const namen = (await caches.keys()).filter((n) => n.startsWith(PRAEFIX)).sort().reverse();
  for (const name of namen) {
    const speicher = await caches.open(name);
    if (await speicher.match(MARKE)) return speicher;
  }
  return null;
}

self.addEventListener("install", (ereignis) => {
  // Schlägt das Vorhalten fehl (z. B. Speicher nicht verfügbar), läuft die App weiter online; nur der Start ohne Netz fehlt.
  ereignis.waitUntil(huelleEinmalAktualisieren().then(() => self.skipWaiting()));
});

self.addEventListener("activate", (ereignis) => {
  ereignis.waitUntil(self.clients.claim());
});

function hullenPfad(anfrage) {
  const url = new URL(anfrage.url);
  if (url.origin !== self.location.origin || anfrage.method !== "GET") return null;
  if (anfrage.mode === "navigate") return url.pathname === "/" || url.pathname === "/index.html" ? "/index.html" : null;
  return HUELLE.includes(url.pathname) ? url.pathname : null;
}

// Woher kam das Dokument eines Fensters (true = aus dem Zwischenspeicher, false = frisch vom Server)? Seine nachgeladenen Dateien
// stammen aus derselben Quelle: Zum Dokument aus dem Zwischenspeicher gehören nur Dateien aus diesem Satz (nie neueres JavaScript
// zu altem HTML), zum frischen Dokument nur frische Dateien (nie alte Dateien aus dem Satz; fällt eine aus, bleibt der Fehler
// sichtbar). Ist die Herkunft unbekannt (Worker neu gestartet), gilt „erst Netz, sonst Speicher“.
const dokumentAusSpeicher = new Map();

function dokumentMerken(clientId, ausSpeicher) {
  if (!clientId) return;
  dokumentAusSpeicher.delete(clientId);
  dokumentAusSpeicher.set(clientId, ausSpeicher);
  if (dokumentAusSpeicher.size > 50) dokumentAusSpeicher.delete(dokumentAusSpeicher.keys().next().value);
}

async function ausSatz(pfad) {
  try {
    const speicher = await vollstaendigerSpeicher();
    return speicher ? await speicher.match(pfad) : undefined;
  } catch { return undefined; }  // Zwischenspeicher nicht lesbar: wie ohne Zwischenspeicher
}

async function ersteNetzDann(ereignis, pfad) {
  const anfrage = ereignis.request;
  const navigation = anfrage.mode === "navigate";
  const herkunft = navigation ? undefined : dokumentAusSpeicher.get(ereignis.clientId);
  if (herkunft === true) {  // Dokument aus dem Zwischenspeicher: Datei aus demselben Satz, nur ohne sie notfalls frisch
    const gemerkt = await ausSatz(pfad);
    if (gemerkt) return gemerkt;
  }
  let serverfehler = null;
  let netzfehler = null;
  try {
    const antwort = await fetch(navigation ? pfad : anfrage, { cache: "no-cache" });
    if (antwort.status < 500) {
      if (navigation) {
        dokumentMerken(ereignis.resultingClientId, false);
        if (antwort.ok) ereignis.waitUntil(huelleEinmalAktualisieren());
      }
      return antwort;
    }
    serverfehler = antwort;
  } catch (fehler) {
    netzfehler = fehler;
  }
  if (herkunft !== false) {  // zu einem frisch geladenen Dokument kommt nie eine Datei aus einem Satz
    const gemerkt = await ausSatz(pfad);
    if (gemerkt) {
      if (navigation) dokumentMerken(ereignis.resultingClientId, true);
      return gemerkt;
    }
  }
  if (serverfehler) return serverfehler;
  throw netzfehler;
}

self.addEventListener("fetch", (ereignis) => {
  const pfad = hullenPfad(ereignis.request);
  if (pfad) ereignis.respondWith(ersteNetzDann(ereignis, pfad));
});
