// Service Worker von homebase: hält nur die Oberfläche (App-Hülle) für den Start ohne Netz bereit.
// Nie zwischengespeichert werden die API (/api/…) und alles andere: Daten stammen immer vom Server,
// ohne Verbindung zeigt die App "Stand unbekannt". Die Hülle enthält keine persönlichen Daten.
//
// Strategie "erst Netz": Online kommt immer die aktuelle Version vom Server. Der Zwischenspeicher wird nur genutzt, wenn der
// Server nicht erreichbar ist (Netzfehler oder Fehlerantwort 5xx). Er enthält immer einen zusammengehörigen Satz: Ein neuer Satz
// entsteht in einem eigenen Speicher und ersetzt den alten erst, wenn alle Dateien vollständig geladen und geschrieben sind
// (Marke zuletzt; es bleiben die zwei neuesten Sätze). Ein unterbrochenes Update lässt den bisherigen, vollständigen Satz unberührt. Jeder Fehler des Speichers
// (öffnen, schreiben, lesen) darf den Online-Start nie verhindern.
// Fernzugang über Cloudflare Access (ADR 0007): Der Server setzt hier "access" ein. Lehnt Cloudflare dann das Laden der Seite ab
// (Umleitung zur Anmeldeseite, 401 oder 403), merkt sich der Worker das in ABGELEHNT und antwortet mit einer kleinen Löschseite: Sie
// entfernt den gespeicherten Stand sofort (auch wenn die App danach auf der Anmeldeseite geschlossen wird) und lädt die Seite mit
// WEITER neu; diesen Aufruf gibt der Worker unverändert an den Browser weiter, der dann Cloudflares Umleitung zur Anmeldung folgt.
// Zusätzlich löscht die App beim nächsten Start den Stand, wenn ABGELEHNT gesetzt ist. Ohne diese Erkennung sähe eine abgelaufene
// Anmeldung wie „offline“ aus.
const ZUGANG = "code";
const ABGELEHNT = "homebase-abgelehnt";
const WEITER = "anmelden";
const LOESCHSEITE = `<!doctype html><html lang="de"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>homebase</title><p>Anmeldung abgelaufen. Weiter zur Anmeldung …</p>
<script>try { localStorage.removeItem("homebase-letzter-stand"); localStorage.setItem("homebase-ablehnung", String(Date.now())); sessionStorage.removeItem("homebase-essen-wahl"); } catch (e) {}
location.replace("/?${WEITER}" + location.hash);</script></html>`;
const PRAEFIX = "homebase-huelle-";
const MARKE = "/__vollstaendig";
const HUELLE = ["/", "/index.html", "/app.css", "/app.js", "/icon.svg", "/manifest.webmanifest",
  "/icon-192.png", "/icon-512.png", "/icon-maskable-512.png", "/apple-touch-icon.png",
  // Essen für mehrere Tage und Wochen (nur mit echten Daten)
  "/essen-neu.js", "/essen-neu.css", "/push.js", "/mitteilungen.js", "/bestellung/abruf.js", "/bestellung/ansicht.js", "/bestellung/auftrag.js",
  "/bestellung/auswahl.js", "/bestellung/bestellung.css", "/bestellung/bewegung.js", "/bestellung/ergebnis.js", "/bestellung/fenster.js",
  "/bestellung/grund.js", "/bestellung/guthaben.js", "/bestellung/heute.js", "/bestellung/index.js", "/bestellung/kinderzeichen.js", "/bestellung/laufend.js", "/bestellung/laufkreis.js", "/bestellung/leiste.js", "/bestellung/meldung.js",
  "/bestellung/tafel.js", "/bestellung/tage.js", "/bestellung/uebersicht.js", "/bestellung/vorschau.js", "/bestellung/vorschauwochen.js",
  "/bestellung/wischen.js", "/bestellung/zeitraum.js", "/bestellung/zustand.js"];

let laufendesUpdate = null;

async function abgelehntMerken() {
  try { await (await caches.open(ABGELEHNT)).put("/abgelehnt", new Response(String(Date.now()))); } catch { /* Speicher gesperrt */ }
}

function abgelehnt(antwort) {
  return ZUGANG === "access" && (antwort.type === "opaqueredirect" || antwort.status === 401 || antwort.status === 403);
}

async function satzLaden() {
  const antworten = [];
  const fern = ZUGANG === "access"
    ? { redirect: "manual", headers: { "X-Requested-With": "XMLHttpRequest" } }  // Cloudflare: 401 statt Umleitung
    : {};
  for (const pfad of HUELLE) {
    const antwort = await fetch(new Request(pfad, { cache: "no-cache", ...fern }));
    if (abgelehnt(antwort)) await abgelehntMerken();
    if (!antwort.ok) throw new Error(`${pfad}: ${antwort.status}`);
    antworten.push([pfad, antwort]);
  }
  // Alle Dateien eines Satzes müssen zur selben Auslieferung gehören: Wird mitten im Laden eine neue Version ausgeliefert, bricht
  // das Update ab, und der bisherige zusammengehörige Satz bleibt erhalten.
  const versionen = new Set(antworten.map(([, antwort]) => antwort.headers.get("X-Homebase-Version")));
  if (versionen.size !== 1 || versionen.has(null)) throw new Error("Dateien aus verschiedenen Versionen");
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
  // Aufräumen: Es bleiben die zwei neuesten Sätze (die Namen sind nach Zeit geordnet). Ein neuerer, noch unvollständiger Satz eines
  // gleichzeitigen Updates wird so nie gelöscht, und ein Fenster, das seine Startseite gerade aus dem vorherigen Satz bekam, findet
  // seine nachgeladenen Dateien noch dort.
  const saetze = (await caches.keys()).filter((n) => n.startsWith(PRAEFIX)).sort();
  for (const andere of saetze.slice(0, -2)) await caches.delete(andere);
}

function huelleEinmalAktualisieren() {
  if (!laufendesUpdate) laufendesUpdate = huelleAktualisieren().catch(() => {}).finally(() => { laufendesUpdate = null; });
  return laufendesUpdate;
}

async function vollstaendigerSatz() {
  const namen = (await caches.keys()).filter((n) => n.startsWith(PRAEFIX)).sort().reverse();
  for (const name of namen) {
    const speicher = await caches.open(name);
    if (await speicher.match(MARKE)) return { name, speicher };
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

// Woher kam das Dokument eines Fensters? false = frisch vom Server, Name = aus diesem Satz des Zwischenspeichers. Seine nachgeladenen
// Dateien stammen aus derselben Quelle: Zum Dokument aus einem Satz gehören nur Dateien aus genau diesem Satz (nie neueres
// JavaScript zu altem HTML, auch wenn inzwischen ein neuer Satz fertig ist), zum frischen Dokument nur frische Dateien (nie Dateien
// aus einem Satz; fällt eine aus, bleibt der Fehler sichtbar). Ist die Herkunft unbekannt (Worker neu gestartet), gilt „erst Netz,
// sonst neuester Satz“.
const dokumentHerkunft = new Map();

function dokumentMerken(clientId, herkunft) {
  if (!clientId) return;
  dokumentHerkunft.delete(clientId);
  dokumentHerkunft.set(clientId, herkunft);
  if (dokumentHerkunft.size > 50) dokumentHerkunft.delete(dokumentHerkunft.keys().next().value);
}

// Version (X-Homebase-Version) der frisch geladenen Startseite je Fenster: Das Startskript muss dieselbe tragen.
const dokumentVersion = new Map();

function dokumentVersionMerken(clientId, version) {
  if (!clientId) return;
  dokumentVersion.delete(clientId);
  dokumentVersion.set(clientId, version);
  if (dokumentVersion.size > 50) dokumentVersion.delete(dokumentVersion.keys().next().value);
}

async function ausSatz(pfad, name) {
  try {
    if (name) {
      if (!(await caches.has(name))) return undefined;  // nicht neu anlegen
      return await (await caches.open(name)).match(pfad);
    }
    const satz = await vollstaendigerSatz();
    return satz ? { antwort: await satz.speicher.match(pfad), name: satz.name } : undefined;
  } catch { return undefined; }  // Zwischenspeicher nicht lesbar: wie ohne Zwischenspeicher
}

async function ersteNetzDann(ereignis, pfad) {
  const anfrage = ereignis.request;
  const navigation = anfrage.mode === "navigate";
  const herkunft = navigation ? undefined : dokumentHerkunft.get(ereignis.clientId);
  if (typeof herkunft === "string") {  // Dokument aus einem Satz: Datei aus genau diesem Satz, sonst ein sichtbarer Fehler
    return (await ausSatz(pfad, herkunft)) || Response.error();
  }
  let serverfehler = null;
  let netzfehler = null;
  try {
    // Fernzugang: Die Startseite ohne Umleitung laden. Leitet Cloudflare zur Anmeldung um, ist das eine Ablehnung, kein Netzfehler:
    // merken und die Umleitung an den Browser weitergeben (er öffnet die Anmeldeseite), statt die Hülle aus dem Speicher zu zeigen.
    if (navigation && ZUGANG === "access") {
      // Nach der Löschseite: Die Antwort (meist Cloudflares Umleitung zur Anmeldung) geht unverändert an den Browser.
      if (new URL(anfrage.url).searchParams.has(WEITER)) return await fetch(anfrage);
      const antwort = await fetch(pfad, { cache: "no-cache", redirect: "manual" });
      if (abgelehnt(antwort)) {
        await abgelehntMerken();
        return new Response(LOESCHSEITE, {
          status: 200,
          headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'" },
        });
      }
      if (antwort.status < 500) {
        dokumentMerken(ereignis.resultingClientId, false);
        dokumentVersionMerken(ereignis.resultingClientId, antwort.headers.get("X-Homebase-Version"));
        if (antwort.ok) ereignis.waitUntil(huelleEinmalAktualisieren());
        return antwort;
      }
      throw Object.assign(new Error("Serverfehler"), { antwort });
    }
    const antwort = await fetch(navigation ? pfad : anfrage, { cache: "no-cache" });
    if (antwort.status < 500) {
      if (!navigation && herkunft === false && pfad === "/app.js") {
        // Das Startskript gehört zur selben Auslieferung wie die Startseite (z. B. nicht bei einem Serverwechsel dazwischen).
        const version = antwort.headers.get("X-Homebase-Version");
        const dokument = dokumentVersion.get(ereignis.clientId);
        if (antwort.ok && version && dokument && version !== dokument) return Response.error();
      }
      if (navigation) {
        dokumentMerken(ereignis.resultingClientId, false);
        dokumentVersionMerken(ereignis.resultingClientId, antwort.headers.get("X-Homebase-Version"));
        if (antwort.ok) ereignis.waitUntil(huelleEinmalAktualisieren());
      }
      return antwort;
    }
    serverfehler = antwort;
  } catch (fehler) {
    if (fehler && fehler.antwort) serverfehler = fehler.antwort;
    else netzfehler = fehler;
  }
  if (herkunft !== false) {  // zu einem frisch geladenen Dokument kommt nie eine Datei aus einem Satz
    const treffer = await ausSatz(pfad);
    if (treffer && treffer.antwort) {
      if (navigation) dokumentMerken(ereignis.resultingClientId, treffer.name);
      return treffer.antwort;
    }
  }
  if (serverfehler) return serverfehler;
  throw netzfehler;
}

// Fällt das Startskript aus, bleibt die Seite sonst bei "Lädt …" stehen. Dann liefert der Worker ein kleines Ersatzskript
// mit verständlicher Meldung; es ändert keine Daten und ersetzt nie ein lesbares app.js.
const FEHLER_SKRIPT = `(function () {
  var m = document.getElementById("inhalt");
  if (!m) return;
  var s = document.createElement("section");
  s.className = "state fehler";
  var h = document.createElement("h1");
  h.textContent = "homebase konnte nicht starten";
  var p = document.createElement("p");
  p.setAttribute("role", "alert");
  p.textContent = "Stand unbekannt. Die App konnte nicht vollständig geladen werden. Prüfe die Verbindung und versuche es erneut.";
  var b = document.createElement("button");
  b.type = "button";
  b.className = "primary";
  b.textContent = "Erneut versuchen";
  b.onclick = function () { location.reload(); };
  s.append(h, p, b);
  m.replaceChildren(s);
})();`;

async function mitStartFehlerSkript(ereignis, pfad) {
  let antwort;
  const skriptAnfrage = pfad === "/app.js" && ereignis.request.destination === "script";
  try {
    antwort = await ersteNetzDann(ereignis, pfad);
    if (skriptAnfrage && antwort && antwort.ok) {
      // Das Skript wird vollständig gelesen, bevor der Browser es bekommt: Bricht die Übertragung nach den Kopfzeilen ab,
      // greift der Startfehler statt einer Seite, die bei „Lädt …“ stehen bleibt.
      const inhalt = await antwort.arrayBuffer();
      antwort = new Response(inhalt, { status: antwort.status, statusText: antwort.statusText, headers: antwort.headers });
    }
  } catch (fehler) {
    antwort = null;
  }
  const skript = pfad === "/app.js" && ereignis.request.destination === "script";
  if (antwort && antwort.type !== "error" && (skript ? antwort.ok : antwort.status < 500)) return antwort;
  if (!skript) {
    if (antwort) return antwort;
    throw new Error("Netzwerkfehler");
  }
  return new Response(FEHLER_SKRIPT, {
    status: 200,
    headers: { "Content-Type": "text/javascript; charset=utf-8", "Cache-Control": "no-store" },
  });
}

self.addEventListener("fetch", (ereignis) => {
  const pfad = hullenPfad(ereignis.request);
  if (pfad) ereignis.respondWith(mitStartFehlerSkript(ereignis, pfad));
});

// ---------- Pushnachrichten (docs/push.md) ----------
// Der Inhalt kommt verschlüsselt vom homebase-Server und nennt nie Namen, Gerichte oder Beträge. Jede Nachricht wird sofort angezeigt: Safari
// entzieht sonst die Erlaubnis.
const PUSH_ERSATZ = { titel: "homebase", text: "Ein Familienpunkt braucht deine Aufmerksamkeit.", ziel: "#/heute" };
const pushZiel = (ziel) => (typeof ziel === "string" && /^#\/[a-z0-9/-]*$/.test(ziel) ? ziel : PUSH_ERSATZ.ziel);

self.addEventListener("push", (ereignis) => {
  let n = null;
  try { n = ereignis.data.json(); } catch { /* nicht lesbar: neutraler Text */ }
  if (!n || typeof n.titel !== "string" || typeof n.text !== "string") n = PUSH_ERSATZ;
  ereignis.waitUntil(self.registration.showNotification(n.titel, {
    body: n.text, lang: "de", icon: "/icon-192.png", tag: n.kennung || "homebase", renotify: true,
    timestamp: n.zeit || Date.now(), data: { ziel: pushZiel(n.ziel) },
  }));
});

// Antippen: ein offenes homebase nach vorn holen und dorthin wechseln (die App entscheidet, ob gerade etwas offen ist), sonst öffnen.
self.addEventListener("notificationclick", (ereignis) => {
  ereignis.notification.close();
  const ziel = pushZiel(ereignis.notification.data?.ziel);
  ereignis.waitUntil((async () => {
    const fenster = (await self.clients.matchAll({ type: "window", includeUncontrolled: true }))
      .filter((f) => ["/", "/index.html"].includes(new URL(f.url).pathname));
    const offen = fenster.find((f) => f.focused) || fenster.find((f) => f.visibilityState === "visible") || fenster[0];
    if (!offen) return self.clients.openWindow(`/${ziel}`);
    offen.postMessage({ art: "homebase-oeffnen", ziel });
    return offen.focus();
  })());
});
