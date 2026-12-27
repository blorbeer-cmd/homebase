// Pushnachrichten auf diesem Gerät (docs/push.md): Karte unter Profil → Zugang und Anmeldung beim Push-Dienst des Browsers.
// Ob Nachrichten gewünscht sind, merkt sich das Gerät selbst (WUNSCH). So meldet es sich nach einem geänderten Code, einem neuen Schlüssel
// des Servers oder einer abgelaufenen Adresse beim nächsten Öffnen von selbst wieder an (abgleichen). „Abmelden“ schaltet sie aus.
const WUNSCH = "homebase-push";  // "ein": nur wenn etwas nicht geklappt hat, "alles": auch fertige Bestellungen
let homebase = null;
let nachholend = null;

export function starten(anbindung) { homebase = anbindung; }

function wunsch() { try { return localStorage.getItem(WUNSCH); } catch { return null; } }
function wunschSetzen(wert) {
  try { if (wert) localStorage.setItem(WUNSCH, wert); else localStorage.removeItem(WUNSCH); } catch { /* ohne Browserspeicher nur bis zum Schließen */ }
}

const amIphone = () => /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const installiert = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;

// Warum es hier nicht geht, oder null.
function hindernis() {
  if (!window.isSecureContext) return "Nachrichten gehen nur über die verschlüsselte Adresse (https://).";
  if (amIphone() && !installiert()) return "Auf iPhone und iPad zuerst homebase installieren: in Safari „Teilen“ → „Zum Home-Bildschirm“. Danach homebase von dort öffnen und hier einschalten.";
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) return "Dieser Browser kann keine Nachrichten empfangen.";
  if (Notification.permission === "denied") return "Nachrichten sind für homebase blockiert. Bitte in den Einstellungen des Browsers oder Handys erlauben und diese Seite neu öffnen.";
  return null;
}

const senden = (weg, koerper = {}) => homebase.api(`/api/push/${weg}`, { method: "POST", body: JSON.stringify(koerper) });
const bytes = (text) => Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/")), (z) => z.charCodeAt(0));
const gleich = (puffer, erwartet) => Boolean(puffer) && puffer.byteLength === erwartet.length && new Uint8Array(puffer).every((b, i) => b === erwartet[i]);

async function registrierung() {
  // `ready` wartet endlos, wenn der Service Worker nicht installiert werden konnte.
  return Promise.race([navigator.serviceWorker.ready,
    new Promise((_, ablehnen) => { setTimeout(() => ablehnen(new Error("homebase ist im Browser noch nicht bereit. Bitte die Seite neu laden.")), 10000); })]);
}

async function anmelden(auchFertig, neu = false) {
  const { schluessel } = await senden("schluessel");
  const reg = await registrierung();
  let abo = await reg.pushManager.getSubscription();
  if (abo && (neu || !gleich(abo.options.applicationServerKey, bytes(schluessel)))) {
    const alt = abo.endpoint;
    await abo.unsubscribe();
    await senden("aus", { endpunkt: alt });
    abo = null;
  }
  if (!abo) abo = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(schluessel) });
  const { p256dh, auth } = abo.toJSON().keys;
  const stand = await senden("ein", { endpunkt: abo.endpoint, p256dh, auth, auch_fertig: auchFertig });
  return stand.erneuern && !neu ? anmelden(auchFertig, true) : stand;
}

// Nach der Anmeldung: Wer Nachrichten eingeschaltet hat, bleibt angemeldet. Gibt den Stand zurück oder null (nicht gewünscht).
export function abgleichen() {
  if (!wunsch() || hindernis() || Notification.permission !== "granted") return Promise.resolve(null);
  nachholend ||= anmelden(wunsch() === "alles").finally(() => { nachholend = null; });
  return nachholend;
}

// Beim Abmelden: Der Browser gibt die Adresse zurück; der Server erfährt das beim nächsten Versand vom Push-Dienst.
export async function geraetAbmelden() {
  wunschSetzen(null);
  if (!("serviceWorker" in navigator)) return;
  const reg = await navigator.serviceWorker.getRegistration();
  await (await reg?.pushManager?.getSubscription())?.unsubscribe();
}

async function ausschalten() {
  const reg = await registrierung();
  const abo = await reg.pushManager.getSubscription();
  wunschSetzen(null);
  if (!abo) return;
  await abo.unsubscribe();  // zuerst hier: Danach kommt sicher nichts mehr an, auch wenn der Server gerade nicht antwortet
  await senden("aus", { endpunkt: abo.endpoint });
}

export function karte() {
  const { el, mitInfo, zeitText } = homebase;
  const ein = el("input", { type: "checkbox", id: "push-ein", disabled: true });
  const alles = el("input", { type: "checkbox", id: "push-alles", disabled: true });
  const allesZeile = el("p", { hidden: true }, el("span", { class: "haken" }, alles, el("label", { for: "push-alles" }, "Auch melden, wenn eine Bestellung geklappt hat")));
  const status = el("p", { class: "small", role: "status" }, "Lädt …");
  const meldung = el("p", { class: "form-meldung", role: "alert" });
  const test = el("button", { type: "button", class: "ghost", hidden: true }, "Testnachricht schicken");
  let beschaeftigt = false;

  const zeigen = (stand) => {
    const an = Boolean(stand?.ein);
    const grund = hindernis();
    ein.checked = an;
    ein.disabled = !an && Boolean(grund);
    alles.checked = an && stand.auch_fertig;
    alles.disabled = !an;
    allesZeile.hidden = test.hidden = !an;
    status.textContent = !an ? grund || "Ausgeschaltet."
      : stand.fehler ? `Letzte Nachricht nicht zugestellt (${zeitText(stand.zuletzt)}): ${stand.fehler}`
      : stand.zuletzt ? `Eingeschaltet. Letzte Nachricht: ${zeitText(stand.zuletzt)}, vom Push-Dienst angenommen.`
      : "Eingeschaltet. Noch keine Nachricht verschickt.";
  };
  // Eine Aktion nach der anderen. Scheitert sie, zeigt die Karte wieder, was wirklich gilt.
  const ausfuehren = async (text, arbeit) => {
    if (beschaeftigt) return;
    beschaeftigt = true;
    const fokus = document.activeElement;
    meldung.textContent = "";
    status.textContent = text;
    for (const feld of [ein, alles, test]) feld.disabled = true;
    let stand = null;
    try {
      stand = await arbeit();
    } catch (fehler) {
      if (homebase.nichtAngemeldet(fehler)) return homebase.anmelden();
      meldung.textContent = fehler.message || "Das hat nicht geklappt. Bitte erneut versuchen.";
      stand = await abgleichen().catch(() => null);
      if (!stand && wunsch()) {
        ein.checked = true;
        ein.disabled = false;
        status.textContent = "Stand unbekannt. Beim nächsten Öffnen versucht homebase es erneut.";
        return;
      }
    } finally {
      beschaeftigt = false;
      test.disabled = false;
    }
    zeigen(stand);
    if (fokus?.isConnected && !fokus.disabled) fokus.focus();
  };

  ein.addEventListener("change", () => {
    const an = ein.checked;
    // Die Frage des Browsers muss unmittelbar aus dem Tippen kommen (Safari), deshalb vor jedem Warten auf den Server.
    const erlaubnis = an ? Notification.requestPermission() : null;
    ausfuehren(an ? "Wird eingeschaltet …" : "Wird ausgeschaltet …", async () => {
      if (!an) return void await ausschalten();
      if (await erlaubnis !== "granted") throw new Error("Ohne Erlaubnis des Browsers kann homebase keine Nachrichten schicken.");
      const stand = await anmelden(false);
      wunschSetzen("ein");
      return stand;
    });
  });
  alles.addEventListener("change", () => {
    const auch = alles.checked;
    ausfuehren("Wird gespeichert …", async () => {
      const stand = await anmelden(auch);
      wunschSetzen(auch ? "alles" : "ein");
      return stand;
    });
  });
  test.addEventListener("click", () => ausfuehren("Testnachricht wird verschickt …", async () => {
    const abo = await (await registrierung()).pushManager.getSubscription();
    if (!abo) throw new Error("Dieses Gerät ist nicht mehr angemeldet.");
    return senden("test", { endpunkt: abo.endpoint });
  }));

  ausfuehren("Lädt …", abgleichen);
  return el("section", { class: "panel", id: "push-karte", "aria-labelledby": "push-titel" },
    ...mitInfo(el("h2", { id: "push-titel" }, "Nachrichten auf dieses Gerät"),
      "homebase meldet sich am Vorabend, wenn für morgen Bringen, Abholung oder Essen offen ist (Uhrzeit unter Profil → Einstellungen), und wenn Tage nicht bestellt oder abbestellt wurden "
      + "oder MensaMax sie nicht bestätigt hat. Das gilt auch bei der automatischen Bestellung und bei geschlossener App. "
      + "Auf dem Sperrbildschirm stehen nur Tag, Aufgabe und Anzahl der Kinder, keine Namen und Beträge. Der Inhalt geht verschlüsselt über den Push-Dienst des Browsers (Google, Apple, Mozilla oder Microsoft)."),
    el("p", {}, el("span", { class: "haken" }, ein, el("label", { for: "push-ein" }, "Melden, wenn etwas offen ist oder nicht klappt"))),
    allesZeile, status, meldung, el("div", { class: "actions links" }, test),
    el("p", { class: "small muted" }, "Beim Abmelden werden die Nachrichten auf diesem Gerät ausgeschaltet."));
}
