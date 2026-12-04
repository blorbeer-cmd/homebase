"""Attendance is explicit; an empty or unreadable calendar never implies attendance."""
from datetime import datetime, time, timedelta
import json
from pathlib import Path
from zoneinfo import ZoneInfo
import recurring_ical_events
from icalendar import Calendar
from mensa_store import ROOT


ZONE = ZoneInfo("Europe/Berlin")
OVERRIDES = ROOT / "kita-tage.json"


def manual():
    return json.loads(OVERRIDES.read_text("utf-8")) if OVERRIDES.exists() else {}


def mark(slots, days, value):
    from mensa_portal import exclusive
    with exclusive():
        data = manual()
        for slot in slots:
            for d in days:
                key = f"{slot}/{d.isoformat()}"
                if value is None:
                    data.pop(key, None)
                else:
                    data[key] = value
        temp = OVERRIDES.with_suffix(".tmp")
        temp.write_text(json.dumps(data), encoding="utf-8")
        temp.replace(OVERRIDES)


def attendance(slot, account, days):
    overrides = manual()
    result = dict.fromkeys(days)
    issue = ""
    if account.get("calendar"):
        try:
            cal = Calendar.from_ical(Path(account["calendar"]).read_bytes())
            query = recurring_ical_events.of(cal)
            for d in days:
                start = datetime.combine(d, time.min, ZONE)
                events = query.between(start, start + timedelta(days=1))
                result[d] = any(str(e.get("STATUS", "")).upper() != "CANCELLED" for e in events)
        except Exception:
            issue = f"Kita-Kalender für {account['name']} nicht lesbar."
            result = dict.fromkeys(days)
    for d in days:
        result[d] = overrides.get(f"{slot}/{d.isoformat()}", result[d])
    return result, issue


def warn(planned, status):
    return bool(planned and status in ("kein Essen bestellt", "kein Angebot", "abgemeldet"))
