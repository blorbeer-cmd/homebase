// Service Worker von homebase: hält nur die Oberfläche (App-Hülle) für den Start ohne Netz bereit.
// Nie zwischengespeichert werden die API (/api/…) und alles andere: Daten stammen immer vom Server,
// ohne Verbindung zeigt die App "Stand unbekannt". Die Hülle enthält keine persönlichen Daten.
// Strategie "erst Netz": Online kommt immer die aktuelle Version vom Server; der Zwischenspeicher
// wird nur genutzt, wenn der Server nicht erreichbar ist (Netzfehler oder Fehlerantwort 5xx).
const SPEICHER = "homebase-huelle";
const HUELLE = ["/", "/index.html", "/app.css", "/app.js", "/icon.svg", "/manifest.webmanifest",
  "/icon-192.png", "/icon-512.png", "/icon-maskable-512.png", "/apple-touch-icon.png"];

self.addEventListener("install", (ereignis) => {
  ereignis.waitUntil(
    caches.open(SPEICHER)
      .then((speicher) => speicher.addAll(HUELLE.map((pfad) => new Request(pfad, { cache: "reload" }))))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (ereignis) => {
  ereignis.waitUntil(
    caches.keys()
      .then((namen) => Promise.all(namen.filter((n) => n !== SPEICHER).map((n) => caches.delete(n))))
      .then(() => self.clients.claim()),
  );
});

function hullenPfad(anfrage) {
  const url = new URL(anfrage.url);
  if (url.origin !== self.location.origin || anfrage.method !== "GET") return null;
  if (anfrage.mode === "navigate") return url.pathname === "/" || url.pathname === "/index.html" ? "/index.html" : null;
  return HUELLE.includes(url.pathname) ? url.pathname : null;
}

async function ersteNetzDann(anfrage, pfad) {
  const speicher = await caches.open(SPEICHER);
  try {
    const antwort = await fetch(anfrage.mode === "navigate" ? pfad : anfrage, { cache: "no-cache" });
    if (antwort.ok) {
      try {  // ein voller Speicher darf die aktuelle Antwort vom Server nicht verdrängen
        await speicher.put(pfad, antwort.clone());
        if (pfad === "/index.html") await speicher.put("/", antwort.clone());
      } catch { /* Zwischenspeicher nicht beschreibbar: die Netzantwort wird trotzdem ausgeliefert */ }
      return antwort;
    }
    if (antwort.status < 500) return antwort;
    throw new Error(`Serverfehler ${antwort.status}`);
  } catch (fehler) {
    const gemerkt = await speicher.match(pfad);
    if (gemerkt) return gemerkt;
    throw fehler;
  }
}

self.addEventListener("fetch", (ereignis) => {
  const pfad = hullenPfad(ereignis.request);
  if (pfad) ereignis.respondWith(ersteNetzDann(ereignis.request, pfad));
});
