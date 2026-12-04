"""Command line entry point for this chat and the family dashboard."""
import argparse
from datetime import date
import json
import sys
from kita import attendance, warn
from mensa_store import settings
from mensa_portal import run, PortalError


def query(slots, days, cancel=False):
    rows = run(slots, days, cancel)
    accounts = settings()
    for slot in slots:
        planned, issue = attendance(slot, accounts[slot], days)
        for row in rows:
            if row["kind"] != slot:
                continue
            day = date.fromisoformat(row["tag"])
            row["kita"] = planned[day]
            row["essen_fehlt"] = warn(planned[day], row["status"])
            if issue:
                row["kalenderhinweis"] = issue
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="MensaMax für die Familie")
    parser.add_argument("aktion", choices=["status", "abmelden"])
    parser.add_argument("--kinder", nargs="+", choices=["1","2"], required=True)
    parser.add_argument("--tage", nargs="+", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    try:
        report = query(args.kinder, args.tage, args.aktion == "abmelden")
        print(json.dumps(report, ensure_ascii=True, indent=2))
        if any(r["status"] == "unbekannt" or (args.aktion == "abmelden" and r["status"] not in
               ("abgemeldet","kein Essen bestellt","kein Angebot")) for r in report):
            sys.exit(2)
    except Exception as exc:
        print(str(exc) if isinstance(exc, PortalError) else "Abruf fehlgeschlagen. Bitte Verbindung und Microsoft Edge prüfen.", file=sys.stderr)
        sys.exit(2)
