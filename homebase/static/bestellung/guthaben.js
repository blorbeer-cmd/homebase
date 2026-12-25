/* Guthaben, Kosten und Erstattung. Alles hier ist eine Schätzung vor der Bestätigung, MensaMax entscheidet. */
import {datumKurz, el, euro, zeit} from "./grund.js";
import {zustand} from "./zustand.js";

export function kontoAuswahl(schluessel, modus = "bestellen") {
  let kosten = 0, erstattung = 0, bestellungen = 0, anzahl = 0, offen = false;
  for (const s of schluessel) {
    const t = zustand.preise?.[s];
    const ab = t?.status === "bestellt" && modus !== "bestellen";
    const be = t?.status === "nicht_bestellt" && modus !== "abbestellen";
    const lesen = t?.status === "unbekannt" && modus === "bestellen";
    if (!ab && !be && !lesen) continue;
    anzahl++;
    if (ab) {
      if (t.preis == null) erstattung = null;
      else if (erstattung != null) erstattung += t.preis;
    } else if (lesen || t.preis == null) {
      offen = true;
    } else {
      bestellungen++;
      kosten += t.preis;
    }
  }
  // Bekannte Kosten bleiben für die Warnung relevant, auch wenn der Gesamtbetrag noch offen ist.
  const cent = offen || erstattung == null ? null : erstattung - kosten;
  return {cent, anzahl, bestellungen, kosten, erstattung};
}

// Positive Beträge erhöhen das Guthaben. Ein fehlender Preis lässt den Saldo offen.
export function saldoText(cent) {
  return cent == null ? "Betrag offen" : (cent > 0 ? "+" : "") + euro(cent);
}

export function saldo(ab, be) {
  return ab?.ohne_preis || be?.ohne_preis ? null : (ab?.summe_cent || 0) - (be?.summe_cent || 0);
}
export function guthabenText(kind) { return "Guthaben " + euro(kind.guthaben_cent); }

export function guthabenStand(kind) {
  const stand = kind.guthaben_abgerufen;  // Abrufzeit des Guthabens selbst, nicht der sichtbaren Essenszeilen
  return stand ? "Stand " + zeit(stand) : "noch nicht abgerufen";
}

export function guthabenVorschau(kinder, ab, be) {
  const zeilen = kinder.flatMap(k => {
    const a = ab?.kinder.find(x => x.kind === k.id && x.abbestellen);
    const b = be?.kinder.find(x => x.kind === k.id && x.bestellen);
    if (!a && !b) return [];
    const cent = saldo(a, b), stand = k.guthaben_abgerufen ? k.guthaben_cent : null;
    const essen = a && b ? `${b.bestellen} bestellen, ${a.abbestellen} abbestellen` : `${(a || b).bestellen || (a || b).abbestellen} Essen`;
    const betrag = a && !b || cent == null ? saldoText(cent) : b && !a ? euro(-cent) : saldoText(cent);
    return [el("div", {"data-konto": k.id, title: stand == null ? null : `Guthaben jetzt ${euro(stand)}, ${guthabenStand(k)}`}, el("span", {}, el("strong", {}, k.name), ` ${essen} · ${betrag}`),
      el("span", {}, stand == null ? "Guthaben unbekannt" : cent == null ? `Guthaben ${euro(stand)}` : `danach ca. ${euro(stand + cent)}`))];
  });
  return el("div", {klasse: "v-konten"}, el("div", {klasse: "muted"}, "Guthaben je Kind (geschätzt)"), zeilen,
    ab && be ? el("div", {}, `Erst abbestellen (${saldoText(saldo(ab))}), dann bestellen (${saldoText(saldo(null, be))}). Insgesamt ${saldoText(saldo(ab, be))}.`) : null);
}

/* Die Vorschau ist eine Schätzung aus dem zuletzt abgerufenen Guthaben, keine Zusage von MensaMax. */
export function guthabenHinweise(v, kinder, ab = null) {
  return v.kinder.flatMap((k) => {
    const tage = k.tage.filter((t) => t.art === "bestellen").sort((a, b) => a.datum.localeCompare(b.datum));
    if (!tage.length) return [];
    const konto = kinder.find((x) => x.id === k.kind);
    if (!konto || konto.guthaben_cent == null || !konto.guthaben_abgerufen) {
      return [el("p", {klasse: "meldung", "data-guthaben-warnung": k.kind}, `${k.name}: Das Guthaben ist unbekannt. Bitte vor der Bestellung erneut abrufen.`)];
    }
    const summe = tage.reduce((s, t) => s + t.preis_cent, 0);
    const storno = ab?.kinder.find(x => x.kind === k.kind);
    if (storno?.ohne_preis || tage.some(t => t.preis_cent == null)) return [];
    const frei = storno?.summe_cent || 0;
    let rest = konto.guthaben_cent + frei, letzter = null;
    if (summe <= rest) return [];
    for (const tag of tage) {
      if (tag.preis_cent > rest) break;
      rest -= tag.preis_cent;
      letzter = tag.datum;
    }
    const reichweite = letzter ? `nur bis einschließlich ${datumKurz(letzter)}` : "für kein ausgewähltes Essen";
    return [el("p", {klasse: "meldung schlecht", "data-guthaben-warnung": k.kind},
      `${k.name}: ${euro(konto.guthaben_cent)} Guthaben (Stand ${zeit(konto.guthaben_abgerufen)}) ${frei ? `und ${euro(frei)} aus Abbestellungen reichen` : "reichen"} nicht für ${euro(summe)}, voraussichtlich ${reichweite.replace(/\.$/, "")}. MensaMax entscheidet bei jeder Bestellung.`)];
  });
}
