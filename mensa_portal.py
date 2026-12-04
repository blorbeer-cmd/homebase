"""Use the same visible weekly plan as the parents. Never toggle an unselected meal."""
from contextlib import ExitStack, contextmanager
from datetime import date, datetime, timedelta
import re
import msvcrt
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, Error as BrowserError
from mensa_store import ROOT, ready, password, settings


class PortalError(Exception):
    pass


MENU = "Tagesessen Kita"


def monday(day):
    return day - timedelta(days=day.weekday())


def cents(text):
    match = re.search(r"(-?[\d.]+),(\d{2})\s*€", text)
    if match:
        whole, fraction = match.groups()
        return int(whole.replace(".", "")) * 100 + int(fraction) * (-1 if whole.startswith("-") else 1)
    return None


@contextmanager
def exclusive():
    ROOT.mkdir(parents=True, exist_ok=True)
    with (ROOT / "lauf.lock").open("a+b") as handle:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise PortalError("Eine andere MensaMax-Abfrage läuft. Bitte kurz warten.") from exc
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


class Plan:
    def __init__(self, page, account):
        self.page = page
        page.set_default_timeout(12000)
        page.goto("https://mensahaus.de/Login.aspx", wait_until="domcontentloaded")
        if urlsplit(page.url).netloc != "mensahaus.de":
            raise PortalError("Unerwartete Anmeldeseite.")
        for key, field in [("project","tbxProjekt"), ("facility","tbxEinrichtung"), ("user","tbxBenutzername")]:
            entry = page.locator("#" + field)
            entry.fill(account[key])
            # The portal posts back after each of these fields loses focus.
            entry.press("Tab")
            page.wait_for_load_state("networkidle")
        page.locator("#tbxKennwort").fill(password(account))
        page.locator("#btnLogin").click()
        nav = page.frame_locator('frame[name="navigationFrame"]')
        who = nav.get_by_text("Ihr Benutzername:", exact=True).locator("xpath=ancestor::tr[1]/following-sibling::tr[1]")
        try:
            shown = who.inner_text().strip()
        except BrowserError as exc:
            raise PortalError("Anmeldung fehlgeschlagen. Bitte Kontodaten und Erreichbarkeit prüfen.") from exc
        if shown.casefold() != account["user"].strip().casefold():
            raise PortalError("MensaMax zeigt ein anderes Konto. Vorgang gestoppt.")
        self.toolbar = page.frame_locator('frame[name="logoFrame"]')
        self.frame = page.frame_locator('frame[name="contentFrame"]')
        self.open()

    def open(self):
        with self.page.expect_event("framenavigated", predicate=lambda f: f.name == "contentFrame"
                                    and "PlanForm.aspx" in f.url):
            self.toolbar.get_by_role("img", name="Essen bestellen / stornieren").click()
        self.frame.locator("#lblWoche").wait_for()

    def week_start(self):
        label = self.frame.locator("#lblWoche").inner_text()
        try:
            return datetime.strptime(label.split(" - ")[0].strip(), "%d.%m.%Y").date()
        except ValueError as exc:
            raise PortalError("Die angezeigte Woche ist nicht eindeutig.") from exc

    def show(self, day):
        start = monday(day)
        current = self.week_start()
        while current != start:
            step = 7 if current < start else -7
            control = self.frame.locator("#btnVor" if step > 0 else "#btnZurueck")
            if not control.is_visible() or not control.is_enabled():
                raise PortalError("Diese Woche ist im Portal nicht verfügbar.")
            control.click()
            expected = current + timedelta(days=step)
            self.frame.locator("#lblWoche").filter(has_text=expected.strftime("%d.%m.%Y")).wait_for()
            current = self.week_start()
            if current != expected:
                raise PortalError("MensaMax hat eine andere Woche angezeigt.")

    def read_week(self, start):
        self.show(start)
        snapshot = self.frame.locator("#lblWoche").evaluate("""(label, menu) => {
            const doc = label.ownerDocument;
            const marker = [...doc.querySelectorAll('span')].find(n => n.textContent.trim() === '= bereits bestellt');
            const cells = [...doc.querySelectorAll('td.speiseplan-menue')];
            const items = cells.map(cell => {
                const row = cell.closest('tr');
                const category = row.querySelector(':scope > td.menueCell')?.innerText.trim().replace(/\\s+/g, ' ');
                const action = cell.querySelector('td[title="Bestellen"], td[title="Stornieren"]');
                const text = [...cell.querySelectorAll('li')].map(li => {
                    const copy = li.cloneNode(true);
                    copy.querySelectorAll('sup.zusatzstoffe').forEach(n => n.remove());
                    return copy.textContent.trim().replace(/\\s+/g, ' ');
                }).filter(Boolean);
                return {id: cell.id, category, classes: cell.className.toLowerCase().trim().split(/\\s+/),
                        text, price: cell.querySelector('.menue-preis')?.innerText || '',
                        action: Boolean(action)};
            });
            return {marker: marker?.previousElementSibling?.className.toLowerCase(), items,
                    accounts: ['lblKontostand', 'lblVorausKontostand'].map(id => doc.getElementById(id)?.innerText || ''),
                    hasMenu: cells.length === 0 || items.some(item => item.category === menu)};
        }""", MENU)
        if snapshot["marker"] != "tdselected":
            raise PortalError("Die Bestellmarkierung hat sich geändert.")
        if not snapshot["hasMenu"]:
            raise PortalError(f"Die Menüzeile „{MENU}“ fehlt im Speiseplan.")
        balance, remaining = map(cents, snapshot["accounts"])
        return {day: self.describe_day(day, snapshot["items"], balance, remaining)
                for day in (start + timedelta(days=i) for i in range(7))}

    @staticmethod
    def describe_day(day, items, balance, remaining):
        day_items = [item for item in items if item["id"].startswith(f"td{day:%Y%m%d}_")]
        kita = [item for item in day_items if item["category"] == MENU]
        chosen = [item for item in day_items if "tdselected" in item["classes"]]
        item = kita[0] if len(kita) == 1 else None
        if len(kita) > 1 or len(chosen) > 1:
            status = "unbekannt"
        elif chosen:
            status = "bestellt" if item in chosen else "anderes Menü bestellt"
        elif not item:
            status = "kein Angebot"
        elif set(item["classes"]) <= {"speiseplan-menue", "tddisabled"}:
            status = "kein Essen bestellt"
        else:
            status = "unbekannt"
        return {"tag": day.isoformat(), "status": status, "menu": item["text"] if item else [],
                "preis_cent": cents(item["price"]) if item else None,
                "guthaben_cent": balance, "verfuegbar_cent": remaining,
                "aenderbar": bool(item and item["action"] and "tddisabled" not in item["classes"]),
                "_id": item["id"] if item and item["action"] else None}

    def change_week(self, start, days, action, prices):
        rows = self.read_week(start)
        attempted = set()
        ordering = action == "bestellen"
        desired = "bestellt" if ordering else "kein Essen bestellt"
        expected = "kein Essen bestellt" if ordering else "bestellt"

        def confirm(dialog):
            wording = dialog.message.casefold()
            cancelling = re.search(r"stornier|abbestell|abmeld", wording)
            if dialog.type == "confirm" and ((ordering and "bestell" in wording and not cancelling)
                                              or (not ordering and cancelling)):
                dialog.accept()
            else:
                dialog.dismiss()

        self.page.on("dialog", confirm)
        try:
            for day in days:
                row = rows[day]
                if row["status"] != expected:
                    continue
                if not row["aenderbar"]:
                    row["hinweis"] = "Für diesen Tag ist keine Änderung verfügbar."
                    continue
                if ordering and (row["preis_cent"] is None or row["preis_cent"] != prices.get(day)):
                    row["hinweis"] = "Preis fehlt oder hat sich geändert. Bitte Auswahl neu prüfen."
                    continue
                selected = '[class~="tdSelected" i]' if not ordering else ':not([class~="tdSelected" i])'
                cell = self.frame.locator(f'td[id="{row["_id"]}"].speiseplan-menue{selected}')
                button = cell.locator('td[title="Bestellen"], td[title="Stornieren"]')
                if button.count() != 1:
                    row["hinweis"] = "Bestellstatus hat sich geändert. Bitte erneut prüfen."
                    continue
                attempted.add(day)
                try:
                    button.click(timeout=4000)
                    cell.wait_for(state="hidden", timeout=2500)
                except BrowserError:
                    continue
            if attempted:
                try:
                    self.reload_week(start)
                    verified = self.read_week(start)
                except (BrowserError, PortalError):
                    for day in attempted:
                        rows[day].update(status="unbekannt", hinweis="Änderung unbestätigt. Bitte Status aktualisieren.")
                else:
                    for day in days:
                        verified[day].update({k: rows[day][k] for k in ("hinweis",) if k in rows[day]})
                        if day in attempted:
                            if verified[day]["status"] == desired:
                                verified[day]["status"] = "neu bestellt" if ordering else "abgemeldet"
                            else:
                                verified[day]["hinweis"] = "Änderung nicht bestätigt. Bitte Frist, Guthaben oder Portalhinweis prüfen."
                    rows = verified
            return rows
        finally:
            self.page.remove_listener("dialog", confirm)

    def reload_week(self, start):
        for selector, step in [("#btnVor", 7), ("#btnZurueck", -7)]:
            control = self.frame.locator(selector)
            if control.is_visible() and control.is_enabled():
                self.show(start + timedelta(days=step))
                return
        self.open()


def run(slots, days, cancel=False, *, order=None, on_week=None):
    accounts = settings()
    slots, days = list(dict.fromkeys(slots)), list(dict.fromkeys(days))
    if not slots or any(key not in ("1","2") for key in slots) or not days:
        raise PortalError("Mindestens ein Kind und einen Tag wählen.")
    if cancel and order is not None:
        raise PortalError("Es ist nur eine Änderung gleichzeitig möglich.")
    action = "bestellen" if order is not None else "abmelden" if cancel else None
    if any(abs((d - date.today()).days) > 366 or (action and d < date.today()) for d in days):
        raise PortalError("Datum außerhalb des Planungszeitraums.")
    weeks = {}
    for day in days:
        weeks.setdefault(monday(day), []).append(day)
    results = []
    with exclusive(), sync_playwright() as driver, ExitStack() as resources:
        browser = driver.chromium.launch(channel="msedge", headless=True)
        resources.callback(browser.close)
        plans, issues = {}, {}
        fallback = "Portal nicht eindeutig erreichbar. Bitte erneut den Status lesen."
        for slot in slots:
            account = accounts[slot]
            try:
                if not ready(account):
                    raise PortalError("Kontodaten fehlen. Bitte Konten einrichten.")
                context = browser.new_context(locale="de-DE", timezone_id="Europe/Berlin")
                resources.callback(context.close)
                plans[slot] = Plan(context.new_page(), account)
            except (PortalError, BrowserError) as exc:
                issues[slot] = str(exc) if isinstance(exc, PortalError) else fallback
        for start, dates in weeks.items():
            batch = []
            for slot in slots:
                try:
                    if slot in issues:
                        raise PortalError(issues[slot])
                    plan = plans[slot]
                    if action:
                        approved = {day: order[slot, day] for day in dates if (slot, day) in (order or {})}
                        week = plan.change_week(start, dates, action, approved)
                    else:
                        week = plan.read_week(start)
                    for day in dates:
                        row = week[day]
                        batch.append({"kind": slot, **{k: v for k, v in row.items() if not k.startswith("_")}})
                except (PortalError, BrowserError) as exc:
                    reason = str(exc) if isinstance(exc, PortalError) else fallback
                    batch.extend({"kind": slot, "tag": day.isoformat(), "status": "unbekannt",
                                  "hinweis": reason} for day in dates)
            results.extend(batch)
            if on_week:
                on_week(batch)
    return sorted(results, key=lambda row: (row["kind"], row["tag"]))
