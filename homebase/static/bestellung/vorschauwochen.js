/* Die Tage der Vorschau als Wochenliste: dieselben Blöcke und Quadrate wie in der Übersicht, nur mit den Tagen dieser Aktion. Dazu kommen Zahl und Kosten je
   Woche und alles, was vom Üblichen abweicht. Gerichte und Preise je Tag stehen in den Einzelheiten zum Aufklappen. */
import {zahlenRollen} from "./bewegung.js";
import {datumKnapp, datumKurz, el, euro, isoPlus, kalenderwoche, montagVon, symbol} from "./grund.js";
import {kinderzeichen} from "./kinderzeichen.js";
import {menueDe, tagAnzeige, tagZu} from "./tage.js";
import {menueKuerzel, tagesKopf, tagKnapp, tagesReihe, wahlMarke} from "./uebersicht.js";
import {zustand} from "./zustand.js";

const STATUS = {bestellen: "nicht_bestellt", abbestellen: "bestellt", "lesen und bestellen": "unbekannt"};

/* Einträge aus der Vorschau des Dienstes. tut: Für diesen Tag wird gesendet; sonst nennt text den Grund. */
export function eintraegeAus(v, trotz) {
  return v.kinder.flatMap((k) => k.tage.map((t) => {
    const tag = k.kind + "|" + t.datum, stand = tagZu(tag), tut = t.art === v.aktion;
    return {tag, kind: k.kind, name: k.name, datum: t.datum, tut, preis: tut ? t.preis_cent : null, menue: t.menue || menueDe(k.kind) || "",
      gericht: t.gericht || (stand && (!t.menue || t.menue === stand.bestellt_menue) ? tagAnzeige(k.kind, stand).gericht : "") || "",
      hinweis: !tut ? "Nichts tun: " + t.text : trotz.includes(t.datum) ? "Bestellfrist vorbei, danach kein erneutes Bestellen"
        : ["wird bestellt", "wird abbestellt"].includes(t.text) ? "" : t.text};
  }));
}

/* Tage ohne Prüfung des Dienstes: noch nicht gelesen, oder die Auswahl ist zu groß. Was die Übersicht zu einem gelesenen Tag weiß (bestelltes Menü, Gericht), steht dabei. */
export function eintraegeOffen(tage, kinder) {
  const namen = new Map((kinder || []).map((k) => [k.id, k.name]));
  return tage.map((t) => {
    const tag = t.kind + "|" + t.datum, stand = tagZu(tag), gelesen = stand && stand.status !== "unbekannt" ? stand : null;
    const anzeige = gelesen && tagAnzeige(t.kind, gelesen);
    return {tag, kind: t.kind, name: namen.get(t.kind) || t.kind, datum: t.datum, tut: true, preis: null, hinweis: "",
      menue: (gelesen?.status === "bestellt" && gelesen.bestellt_menue) || t.menue || menueDe(t.kind) || "",
      gericht: anzeige && (t.menue || null) === anzeige.menue ? anzeige.gericht : ""};
  });
}

function anderesMenue(e) { const standard = menueDe(e.kind); return e.menue && standard && e.menue !== standard ? e.menue : ""; }

/* Der übliche Preis je Kind: der häufigste seiner Tage mit Standardmenü, bei Gleichstand der niedrigere. */
function ueblichePreise(eintraege) {
  const zahlen = new Map();
  for (const e of eintraege) {
    if (e.preis == null || anderesMenue(e)) continue;
    if (!zahlen.has(e.kind)) zahlen.set(e.kind, new Map());
    zahlen.get(e.kind).set(e.preis, (zahlen.get(e.kind).get(e.preis) || 0) + 1);
  }
  return new Map([...zahlen].map(([kind, je]) => [kind, [...je].sort((a, b) => b[1] - a[1] || a[0] - b[0])[0][0]]));
}

/* Was sonst an jedem Tag stünde, einmal je Abschnitt: Standardmenü und üblicher Preis. Gilt es nicht für alle Kinder gleich, steht der Name dabei.
   Das Standardmenü nennt sie nur für Kinder, für die in diesem Abschnitt auch ein Tag damit gesendet wird. */
function grundzeile(eintraege, ueblich, preisText) {
  const standard = new Set(eintraege.filter((e) => e.tut && !anderesMenue(e)).map((e) => e.kind));
  const jeKind = [...new Map(eintraege.map((e) => [e.kind, e])).values()], je = jeKind.map((e) =>
    [e.name, [standard.has(e.kind) ? menueDe(e.kind) : "", preisText || (ueblich.has(e.kind) ? "je " + euro(ueblich.get(e.kind)) : "")].filter(Boolean).join(" · ")]).filter(([, text]) => text);
  if (!je.length) return null;
  return el("p", {klasse: "v-grund muted small"}, je.length === jeKind.length && new Set(je.map(([, text]) => text)).size === 1 ? je[0][1] : je.map(([name, text]) => `${name}: ${text}`).join("; "));
}

/* Gleiche Hinweise einer Woche in einer Zeile: „Anna Mo 7., Di 8.; Ben Mo 7.: …“. */
function hinweisListe(eintraege, ueblich, aussen, preisText) {
  const zeilen = new Map();
  const merken = (text, e) => { if (!zeilen.has(text)) zeilen.set(text, []); zeilen.get(text).push(e); };
  for (const e of eintraege) {
    if (e.hinweis) merken(e.hinweis, e);
    const menue = anderesMenue(e), sonst = ueblich.get(e.kind), ohnePreis = e.tut && e.preis == null && !preisText;  // geprüft, aber kein Preis lesbar
    if (menue) merken([menue, e.gericht, ohnePreis ? "Preis nicht erkennbar" : e.preis == null ? "" : euro(e.preis)].filter(Boolean).join(" · "), e);
    else if (ohnePreis) merken("Preis nicht erkennbar", e);
    else if (e.preis != null && e.preis !== sonst) merken(`${euro(e.preis)} statt sonst ${euro(sonst)}`, e);
  }
  const fern = eintraege.filter((e) => aussen.has(e.tag));
  const wer = (liste) => [...new Set(liste.map((e) => e.name))].map((name) => name + " " + liste.filter((e) => e.name === name).map((e) => tagKnapp(e.datum).join(" ") + ".").join(", ")).join("; ");
  const punkte = [...zeilen].map(([text, liste]) => el("li", {}, `${wer(liste)}: ${text}`));
  if (fern.length) punkte.push(el("li", {klasse: "muted"}, fern.length === eintraege.length ? "außerhalb der Ansicht" : `${wer(fern)}: außerhalb der Ansicht`));
  return punkte.length ? el("ul", {klasse: "v-hinweise small"}, punkte) : null;
}

/* Einzelheiten einer Woche: je Tag Gericht und Preis, für mehrere Kinder nur einmal, wenn alles gleich ist. Gilt eine Zeile nicht für alle Kinder der Vorschau, steht der Name dabei. */
function einzelheiten(eintraege, abwahl, preisText, anzahlKinder) {
  return [...new Set(eintraege.map((e) => e.datum))].map((datum) => {
    const heute = eintraege.filter((e) => e.datum === datum), gruppen = new Map();
    for (const e of heute) {
      const text = [e.gericht || "Gericht nicht bekannt", anderesMenue(e), e.tut ? "" : e.hinweis, abwahl.has(e.tag) ? "abgewählt" : ""].filter(Boolean).join(" · ");
      const preis = !e.tut ? "" : e.preis == null ? preisText || "Preis offen" : euro(e.preis), s = text + "|" + preis;
      if (!gruppen.has(s)) gruppen.set(s, {text, preis, von: []});
      gruppen.get(s).von.push(e);
    }
    return el("li", {}, el("strong", {}, tagKnapp(datum).join(" ") + "."), el("div", {}, [...gruppen.values()].map((g) =>
      el("div", {klasse: "einzel-gericht", "data-einzel": g.von.map((e) => e.tag).join(" ")},
        el("span", {}, (gruppen.size > 1 || g.von.length < anzahlKinder ? g.von.map((e) => e.name).join(", ") + ": " : "") + g.text), g.preis ? el("span", {klasse: "muted"}, g.preis) : null))));
  });
}

/* Baut die Wochen eines Abschnitts. kasten(tage, name, eigenschaften, ...inhalt) liefert das Feld zum Abwählen, abwahl die abgewählten Tage der Vorschau.
   Rückgabe: {knoten, auffrischen}; auffrischen() zeigt nach jeder Abwahl den neuen Stand. */
export function vorschauWochen(eintraege, {aktion, id, abwahl, aussen, kasten, geprueft = true}) {
  const kinder = (zustand.uebersicht || {}).kinder || [], lesen = aktion === "lesen und bestellen";
  const preisText = lesen ? "Preis laut MensaMax" : geprueft ? "" : "Noch nicht geprüft";
  const ueblich = ueblichePreise(eintraege), status = STATUS[aktion], auffrischer = [], wochen = new Map();
  for (const e of [...eintraege].sort((a, b) => a.datum.localeCompare(b.datum))) {
    const m = montagVon(e.datum);
    if (!wochen.has(m)) wochen.set(m, []);
    wochen.get(m).push(e);
  }
  const reihenfolge = [...new Map(eintraege.map((e) => [e.kind, e.name]))];

  function zeichenVon(kind, name) {
    const i = kinder.findIndex((k) => k.id === kind);
    return i < 0 ? kinderzeichen([{id: kind, name}], 0, "klein") : kinderzeichen(kinder, i, "klein");
  }

  function quadrat(e) {
    const art = e.tut ? status : "nicht_bestellbar", menue = anderesMenue(e);
    const inhalt = !e.tut ? symbol("schloss") : lesen ? symbol("frage") : menue ? el("span", {klasse: "menue-kuerzel"}, menueKuerzel(menue)) : aktion === "abbestellen" ? symbol("haken") : null;
    const marke = e.tut ? wahlMarke(art) : null;
    const feld = kasten([e.tag], `${e.name} ${datumKurz(e.datum)} · ${aktion}` + (e.tut ? "" : ` · ${e.hinweis}`),
      {klasse: "sq " + art, einzeln: true, "data-tag": e.tag, title: [`${e.name}, ${datumKurz(e.datum)}`, e.menue, e.gericht, e.preis == null ? preisText : euro(e.preis)].filter(Boolean).join(" · ")}, inhalt, marke);
    auffrischer.push(() => {
      const gewaehlt = !abwahl.has(e.tag);
      feld.classList.toggle("gewaehlt", gewaehlt && e.tut);
      feld.classList.toggle("abgewaehlt", !gewaehlt);
      if (marke) marke.hidden = !gewaehlt;
    });
    return feld;
  }

  function block(m, liste) {
    const kw = "KW " + kalenderwoche(m), bis = isoPlus(m, Math.max(4, ...liste.map((e) => (new Date(e.datum + "T12:00:00").getDay() + 6) % 7)));
    const tage = [0, 1, 2, 3, 4, 5, 6].map((d) => isoPlus(m, d)).filter((datum, d) => d < 5 || liste.some((e) => e.datum === datum));
    const summe = el("span", {klasse: "v-summe"}), details = el("ul", {klasse: "einzelheiten", id: `v-einzel-${id}-${m}`, "aria-label": `Gerichte der ${kw}`, hidden: true});
    const kopf = el("button", {klasse: "block-kopf", type: "button", "aria-expanded": "false", "aria-controls": details.id, onclick: () => {
      details.hidden = !details.hidden;
      details.classList.add("aufgeklappt");
      kopf.setAttribute("aria-expanded", String(!details.hidden));
      zeigen();
    }}, el("strong", {}, kw), el("span", {klasse: "muted small"}, `${datumKnapp(m)}–${datumKnapp(bis)}`), el("span", {klasse: "block-mehr small"}, summe, symbol("runter")));
    function zeigen() {
      const rest = liste.filter((e) => e.tut && !abwahl.has(e.tag)), offen = rest.some((e) => e.preis == null);
      const betrag = preisText || (offen ? "Betrag offen" : euro(rest.reduce((s, e) => s + e.preis, 0)));
      const alt = summe.textContent;
      summe.textContent = `${rest.length} Essen` + (rest.length && geprueft && !lesen ? " · " + betrag : "");
      zahlenRollen(summe, alt);  // beim ersten Zeichnen ist der alte Text leer: keine Bewegung
      kopf.setAttribute("aria-label", `${kw}, ${datumKnapp(m)} bis ${datumKnapp(bis)}: ${rest.length} Essen${rest.length ? ", " + betrag : ""}. Einzelheiten`);
      if (!details.hidden) details.replaceChildren(...einzelheiten(liste, abwahl, preisText, reihenfolge.length));
    }
    auffrischer.push(zeigen);
    const zeilen = reihenfolge.map(([kind, name]) => {
      const eigene = liste.filter((e) => e.kind === kind);
      if (!eigene.length) return null;
      return tagesReihe(kasten(eigene.map((e) => e.tag), `${name}: ganze ${kw}, ${aktion}`, {klasse: "v-kindwoche", title: `${name}: ganze Woche`}, zeichenVon(kind, name)),
        tage.map((datum) => { const e = eigene.find((x) => x.datum === datum); return e ? quadrat(e) : el("span", {klasse: "sq kein", "aria-hidden": "true"}, symbol("strich")); }));
    });
    return el("div", {klasse: "wochenblock", role: "group", "aria-label": `${kw} · ${aktion}`},
      el("div", {klasse: "v-kopf"}, kasten(liste.map((e) => e.tag), `${kw} · ${aktion}`, {klasse: "v-woche", title: "Ganze Woche"}), kopf),
      el("div", {klasse: "block-zeilen"}, tagesKopf(tage), zeilen), hinweisListe(liste, ueblich, aussen, preisText), details);
  }

  // In den Zeilen steht nur das Zeichen des Kindes. Wer gemeint ist, muss vor einer Bestellung auch bei gleichem Buchstaben lesbar sein.
  const legende = el("p", {klasse: "v-legende small"}, reihenfolge.map(([kind, name]) => el("span", {}, zeichenVon(kind, name), name)));
  const knoten = el("div", {klasse: "v-wochen wochenliste", id}, legende, grundzeile(eintraege, ueblich, preisText),
    el("div", {klasse: "wochenbloecke"}, [...wochen].map(([m, liste]) => block(m, liste))));
  const auffrischen = () => { for (const f of auffrischer) f(); };
  auffrischen();
  return {knoten, auffrischen};
}
