"""Offline regression checks. These tests never contact MensaMax or read credentials."""
from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from playwright.sync_api import sync_playwright
from kita import attendance, warn
from mensa_portal import Plan, monday


class LocalPlan(Plan):
    def __init__(self, page, day, blocked=False, selected=True):
        self.page = self.frame = page
        self.day = day
        self.blocked = blocked
        self.saved = selected
        self.open()

    def open(self):
        if self.page.locator("table").count():
            self.saved = bool(self.page.locator("td.speiseplan-menue.tdSelected").count())
        monday = self.day - timedelta(days=self.day.weekday())
        css = "tdSelected" if self.saved else ""
        click = "" if self.blocked else "this.closest('.speiseplan-menue').classList.toggle('tdSelected')"
        self.page.set_content(f'''
            <span id="lblWoche">{monday:%d.%m.%Y} - {(monday+timedelta(6)):%d.%m.%Y}</span>
            <span class="tdselected"></span><span>= bereits bestellt</span>
            <span id="lblKontostand">Guthaben 40,00 €</span>
            <table><tr><td class="menueCell">Tagesessen Kita</td>
            <td id="td{self.day:%Y%m%d}_42" class="speiseplan-menue {css}">
            <table><tr><td title="Bestellen" onclick="{click}"><ul><li>Reis<sup class="zusatzstoffe">1</sup></li></ul></td></tr>
            <tr><td class="menue-preis">4,00 €</td></tr></table>
            </td></tr></table>''')


class Cancellation(unittest.TestCase):
    def test_already_cancelled_blocked_and_success(self):
        day = date.today()
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge")
            plan = LocalPlan(browser.new_page(), day)
            start = monday(day)
            def change(p, action, prices=None):
                return p.change_week(start, [day], action, prices or {})[day]
            self.assertEqual(change(plan, "abmelden")["status"], "abgemeldet")
            self.assertEqual(change(plan, "abmelden")["status"], "kein Essen bestellt")
            blocked = LocalPlan(browser.new_page(), day, blocked=True)
            self.assertIn("nicht bestätigt", change(blocked, "abmelden")["hinweis"])
            self.assertEqual(change(plan, "bestellen", {day: 300})["status"], "kein Essen bestellt")
            ordered = change(plan, "bestellen", {day: 400})
            self.assertEqual(ordered["status"], "neu bestellt")
            self.assertEqual(ordered["menu"], ["Reis"])
            self.assertEqual(ordered["guthaben_cent"], 4000)
            self.assertEqual(change(plan, "bestellen", {day: 400})["status"], "bestellt")
            browser.close()


class Attendance(unittest.TestCase):
    def test_recurring_all_day_with_exception_and_local_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "kita.ics"
            path.write_text("\n".join(["BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//Test//DE",
                "BEGIN:VEVENT","UID:abc","DTSTART;VALUE=DATE:20261130","DTEND;VALUE=DATE:20261201",
                "RRULE:FREQ=DAILY;COUNT=4","EXDATE;VALUE=DATE:20261201","END:VEVENT","END:VCALENDAR"]))
            days = [date(2026,11,30)+timedelta(i) for i in range(4)]
            with patch("kita.manual",return_value={"1/2026-12-02":False}):
                plan, err = attendance("1",{"calendar":str(path),"name":"Kind"},days)
            self.assertFalse(err)
            self.assertEqual(list(plan.values()),[True,False,False,True])
            self.assertTrue(warn(True,"kein Essen bestellt"))
            self.assertFalse(warn(None,"kein Essen bestellt"))
            self.assertFalse(warn(True,"unbekannt"))
