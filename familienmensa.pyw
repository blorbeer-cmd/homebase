from datetime import date, datetime, timedelta
import json
import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox

from kita import attendance, mark, warn
from mensa_portal import MENU, PortalError, monday, run
from mensa_setup import configure
from mensa_store import ROOT, SLOTS, ready, settings, target


PAPER, WHITE, INK, FOREST = "#f4f1e8", "#fffcf6", "#183429", "#184638"
MUTED, LINE, TAN = "#4f6258", "#e4dfd2", "#eee9da"
WEEKDAYS = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")
PREFETCH = 4
CACHE = ROOT / "wochenplan.json"


def euro(amount):
    if amount is None:
        return "—"
    whole, remainder = divmod(abs(amount), 100)
    whole_text = f"{whole:,}".replace(",", ".")
    return f"{'-' if amount < 0 else ''}{whole_text},{remainder:02d} €"


def week_days(start):
    return [start + timedelta(days=i) for i in range(7)]


class Dashboard:
    def __init__(self, window):
        self.window = window
        window.title("Familienmensa")
        window.geometry("960x640")
        window.minsize(780, 590)
        window.configure(bg=PAPER)
        window.option_add("*Font", ("Segoe UI", 10))
        window.protocol("WM_DELETE_WINDOW", self.close)
        self.style()
        self.home = monday(date.today() + timedelta(days=2) if date.today().weekday() >= 5 else date.today())
        self.start = self.home
        self.checked = set()
        self.slots = {s: tk.BooleanVar(value=True) for s in SLOTS}
        self.rows, self.balances = {}, {}
        self.updated_day = ""
        self.note, self.latest = "", ""
        self.job, self.deferred = None, False
        self.events = queue.Queue()
        self.read_settings()
        self.load_cache()
        self.body = tk.Frame(window, bg=PAPER, padx=20, pady=16)
        self.body.pack(fill="both", expand=True)
        self.render()
        window.after(100, self.poll)
        window.after(150, self.periodic)

    def style(self):
        style = ttk.Style(self.window)
        style.theme_use("clam")
        style.configure("TButton", background=WHITE, foreground=INK, bordercolor=LINE, padding=(9, 6))
        style.map("TButton", background=[("active", TAN)], foreground=[("disabled", "#717970")])
        style.configure("Primary.TButton", background=FOREST, foreground="white", bordercolor=FOREST, padding=(14, 7))
        style.map("Primary.TButton", background=[("disabled", TAN), ("active", "#245e4b")],
                  foreground=[("disabled", "#717970")])
        style.configure("Hero.TButton", background="#245e4b", foreground="white", bordercolor="#477766", padding=(10, 7))
        style.map("Hero.TButton", background=[("active", "#346f59")], foreground=[("disabled", "#b5c9be")])
        style.configure("TMenubutton", background=WHITE, foreground=INK, padding=(9, 6))
        for name, bg in [("White", WHITE), ("Paper", PAPER), ("Tan", TAN), ("Today", "#e9f1e8")]:
            style.configure(f"{name}.TCheckbutton", background=bg, foreground=INK)
            style.map(f"{name}.TCheckbutton", background=[("active", bg)])

    def read_settings(self):
        self.accounts = settings()
        self.configured = all(ready(a) for a in self.accounts.values())

    def account_keys(self):
        return [target(self.accounts[slot]) for slot in SLOTS]

    def load_cache(self):
        try:
            data = json.loads(CACHE.read_text("utf-8"))
            if data["konten"] == self.account_keys():
                self.apply_rows(data["zeilen"])
                self.balances.update(data.get("guthaben", {}))
                self.latest, self.updated_day = data["zeit"], data["datum"]
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def save_cache(self):
        try:
            ROOT.mkdir(parents=True, exist_ok=True)
            temp = CACHE.with_suffix(".tmp")
            rows = [row for row in self.rows.values()
                    if abs((date.fromisoformat(row["tag"]) - date.today()).days) <= 366]
            temp.write_text(json.dumps({"konten": self.account_keys(), "zeilen": rows, "guthaben": self.balances,
                                       "zeit": self.latest, "datum": self.updated_day}), "utf-8")
            temp.replace(CACHE)
        except OSError:
            pass

    def close(self):
        if self.job in ("abmelden", "bestellen"):
            messagebox.showinfo("Änderung läuft", "Bitte warte auf das Ergebnis von MensaMax.", parent=self.window)
            return
        self.window.destroy()

    def periodic(self):
        previously = self.home
        today = date.today()
        self.home = monday(today + timedelta(days=2) if today.weekday() >= 5 else today)
        if self.start == previously:
            self.start = self.home
        if self.configured and not self.job and self.updated_day != today.isoformat():
            self.updated_day = today.isoformat()
            self.refresh()
        self.window.after(60000, self.periodic)

    def configure(self):
        def saved():
            self.read_settings()
            self.rows.clear()
            self.balances.clear()
            self.updated_day = ""
            self.refresh()
        configure(self.window, saved)

    def label(self, parent, text, size=10, bold=False, color=INK, **kwargs):
        return tk.Label(parent, text=text, fg=color, bg=parent.cget("bg"),
                        font=("Segoe UI", size, "bold" if bold else "normal"),
                        anchor="w", justify="left", **kwargs)

    def button(self, parent, text, command, style="TButton", enabled=True):
        return ttk.Button(parent, text=text, command=command, style=style,
                          state="normal" if enabled else "disabled")

    def hero(self):
        hero = tk.Frame(self.body, bg=FOREST, padx=16, pady=11)
        hero.pack(fill="x")
        identity = tk.Frame(hero, bg=FOREST)
        identity.pack(side="left")
        self.label(identity, "Familienmensa", 23, True, "#fffaf0").pack(anchor="w")
        self.label(identity, "Wochenplan · " + MENU, 10, color="#d2e8dc").pack(anchor="w")
        self.button(hero, "Konten & Kalender", self.configure, "Hero.TButton",
                    not self.job).pack(side="right")
        for slot in reversed(SLOTS):
            box = tk.Frame(hero, bg=FOREST, padx=11)
            box.pack(side="right")
            current, remaining = self.balances.get(slot, (None, None))
            name = self.accounts[slot]["name"]
            self.label(box, name, 10, True, "#d2e8dc").pack(anchor="w")
            self.label(box, "Guthaben  " + euro(current), 11, True, "#fffaf0").pack(anchor="w")
            self.label(box, "Nach Bestellungen  " + euro(remaining), 9, color="#d2e8dc").pack(anchor="w")

    def render(self):
        focus = self.window.focus_get()
        focus_id = getattr(focus, "meal_focus", None)
        self.controls = {}
        for widget in self.body.winfo_children():
            widget.destroy()
        self.hero()
        bar = tk.Frame(self.body, bg=PAPER, pady=8)
        bar.pack(fill="x")
        end = week_days(self.start)[-1]
        date_range = f"{self.start:%d.%m.} – {end:%d.%m.%Y}"
        self.label(bar, date_range, 15, True).pack(side="left")
        for key, text, callback, enabled in [
            ("refresh", "Aktualisieren", self.refresh, not self.job),
            ("forward", "Weiter ›", lambda: self.navigate(self.start + timedelta(weeks=1)), True),
            ("back", "‹ Zurück", lambda: self.navigate(self.start - timedelta(weeks=1)), True),
            ("home", "Startwoche", lambda: self.navigate(self.home), self.start != self.home),
        ]:
            widget = self.button(bar, text, callback, enabled=enabled)
            self.register(key, widget)
            widget.pack(side="right", padx=(4, 0))
        issues = self.table()
        self.actions()
        status = self.note or ("Stand " + self.latest if self.latest else
                               "Zum Abrufen bitte beide Konten einrichten.")
        self.label(self.body, "  ".join([status, *sorted(issues)]), size=9,
                   color=MUTED, wraplength=730).pack(fill="x", pady=(4,0))
        if focus_id in self.controls:
            self.controls[focus_id].focus_set()

    def register(self, key, widget):
        widget.meal_focus = key
        self.controls[key] = widget

    def table(self):
        table = tk.Frame(self.body, bg=LINE, padx=1, pady=1)
        table.pack(fill="both", expand=True)
        for idx, width in enumerate((112, 0, 78, 120, 120)):
            table.columnconfigure(idx, minsize=width, weight=int(idx == 1))
        for col, caption in enumerate(("Tag wählen", MENU, "Je Essen")):
            label = tk.Label(table, text=caption, bg=TAN, fg=INK, font=("Segoe UI", 10, "bold"), anchor="w")
            label.grid(row=0, column=col, sticky="nsew", ipadx=10, ipady=8)
        for col, slot in enumerate(SLOTS, 3):
            header = tk.Frame(table, bg=TAN, padx=8)
            header.grid(row=0, column=col, sticky="nsew")
            control = ttk.Checkbutton(header, text=self.accounts[slot]["name"], variable=self.slots[slot],
                                      style="Tan.TCheckbutton", command=self.update_selection)
            control.pack(anchor="w", pady=6)
            self.register(f"slot-{slot}", control)

        days = week_days(self.start)
        plans = {slot: attendance(slot, self.accounts[slot], days) for slot in SLOTS}
        wrappers = []
        self.day_vars = {}
        for index, day in enumerate(days, 1):
            table.rowconfigure(index, weight=2 if day.weekday() < 5 else 1)
            color = "#e9f1e8" if day == date.today() else WHITE if index % 2 else PAPER
            style = "Today" if day == date.today() else "White" if index % 2 else "Paper"
            panels = [tk.Frame(table, bg=color, padx=9, pady=4) for _ in range(5)]
            for col, panel in enumerate(panels):
                panel.grid(row=index, column=col, sticky="nsew", pady=(0, 1))
            var = tk.BooleanVar(value=day in self.checked)
            self.day_vars[day] = var
            control = ttk.Checkbutton(panels[0], text=f"{WEEKDAYS[day.weekday()]}  {day:%d.%m.}", variable=var,
                                      command=lambda d=day: self.tick(d), style=f"{style}.TCheckbutton")
            control.pack(anchor="w", expand=True)
            self.register(day, control)
            rows = [self.rows.get((slot, day.isoformat()), {}) for slot in SLOTS]
            menus = list(dict.fromkeys("Gericht noch nicht veröffentlicht" if row["menu"] == ["Tagesessen"]
                                       else " · ".join(row["menu"]) for row in rows if row.get("menu")))
            prices = list(dict.fromkeys(row["preis_cent"] for row in rows if row.get("preis_cent") is not None))
            no_offer = all(row.get("status") == "kein Angebot" for row in rows)
            menu = " / ".join(menus) if menus else "Kein Angebot" if no_offer else "—"
            menu_label = self.label(panels[1], menu, bold=bool(menus), color=INK if menus else MUTED, wraplength=382)
            menu_label.pack(fill="x", expand=True)
            wrappers.append(menu_label)
            self.label(panels[2], " / ".join(map(euro, prices)) or "—", color=MUTED).pack(anchor="w", expand=True)
            for col, (slot, row) in enumerate(zip(SLOTS, rows), 3):
                status = row.get("status", "noch nicht geprüft")
                text, fill, ink = self.status(status, plans[slot][0][day])
                tk.Label(panels[col], text=text, fg=ink, bg=fill, wraplength=112, justify="left",
                         font=("Segoe UI", 9, "bold"), padx=7, pady=3).pack(anchor="w", expand=True)
        def fit(event):
            for label in wrappers:
                label.configure(wraplength=max(180, event.width - 455))
        table.bind("<Configure>", fit)
        return {error for _, error in plans.values() if error}

    @staticmethod
    def status(status, planned):
        if status in ("bestellt", "neu bestellt"):
            return "Bestellt", "#ddecdf", "#164d39"
        if warn(planned, status):
            return "Kita · Essen fehlt", "#f7e3cf", "#803a16"
        labels = {"kein Essen bestellt": "Offen", "kein Angebot": "Kein Angebot",
                  "anderes Menü bestellt": "Anderes Menü", "unbekannt": "Unklar",
                  "noch nicht geprüft": "Wird geprüft", "abgemeldet": "Abgemeldet"}
        return labels.get(status, status), "#ede9dc", "#43574d"

    def actions(self):
        footer = tk.Frame(self.body, bg=PAPER, pady=7)
        footer.pack(fill="x")
        left = tk.Frame(footer, bg=PAPER)
        left.pack(side="left")
        self.summary = self.label(left, "", 9, color=MUTED)
        self.summary.pack(anchor="w")
        period = self.button(left, "Zeitraum wählen", self.period_dialog)
        period.pack(side="left", pady=(3, 0))
        self.register("period", period)
        clear = self.button(left, "Auswahl leeren", self.clear)
        self.register("clear", clear)
        clear.pack(side="left", padx=(4, 0), pady=(3, 0))
        self.book_btn = self.button(footer, "Essen bestellen", self.preview, "Primary.TButton")
        self.book_btn.pack(side="right")
        self.register("order", self.book_btn)
        self.cancel_btn = self.button(footer, "Essen abmelden", self.cancel)
        self.cancel_btn.pack(side="right", padx=5)
        self.register("cancel", self.cancel_btn)
        self.kita_btn = ttk.Menubutton(footer, text="Kita-Plan")
        menu = tk.Menu(self.kita_btn, tearoff=False)
        for text, value in [("Kita geplant", True), ("Kitafrei", False), ("Aus Kalenderdatei übernehmen", None)]:
            menu.add_command(label=text, command=lambda v=value: self.set_kita(v))
        self.kita_btn.configure(menu=menu)
        self.kita_btn.pack(side="right")
        self.update_selection()

    def update_selection(self):
        slots, count = self.selected_slots(), len(self.checked)
        self.summary.configure(text=f"{count} {'Tag' if count == 1 else 'Tage'} · {len(slots)} {'Kind' if len(slots) == 1 else 'Kinder'}")
        self.controls["clear"].configure(state="normal" if count else "disabled")
        usable = bool(slots and count and not self.job)
        self.kita_btn.configure(state="normal" if usable else "disabled")
        state = "normal" if usable and self.configured and min(self.checked) >= date.today() else "disabled"
        for button in (self.cancel_btn, self.book_btn):
            button.configure(state=state)

    def selected_slots(self):
        return [slot for slot in SLOTS if self.slots[slot].get()]

    def tick(self, day):
        if self.day_vars[day].get():
            self.checked.add(day)
        else:
            self.checked.discard(day)
        self.update_selection()

    def clear(self):
        self.checked.clear()
        self.render()

    def period_dialog(self):
        pop = tk.Toplevel(self.window)
        pop.title("Zeitraum auswählen")
        pop.transient(self.window)
        pop.grab_set()
        body = ttk.Frame(pop, padding=18)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Zeitraum auswählen", font=("Segoe UI", 15, "bold")).grid(row=0,columnspan=2,sticky="w",pady=(0,8))
        fields = []
        for row, (caption, day) in enumerate([("Von", max(date.today(), min(self.checked, default=self.start))),
                                             ("Bis einschließlich", max(date.today(), max(self.checked, default=self.start+timedelta(days=4))))],1):
            ttk.Label(body, text=caption).grid(row=row,column=0,sticky="w",padx=(0,12),pady=3)
            entry = ttk.Entry(body, width=15)
            entry.insert(0, day.strftime("%d.%m.%Y"))
            entry.grid(row=row,column=1,sticky="w")
            fields.append(entry)
        ttk.Label(body, text="Format TT.MM.JJJJ", foreground=MUTED).grid(row=3,column=1,sticky="w",pady=(1,8))
        def apply():
            try:
                start, end = [datetime.strptime(entry.get().strip(), "%d.%m.%Y").date() for entry in fields]
                if not date.today() <= start <= end <= date.today() + timedelta(days=366):
                    raise ValueError
            except ValueError:
                messagebox.showinfo("Zeitraum prüfen", "Wähle einen Zeitraum ab heute innerhalb des nächsten Jahres.", parent=pop)
                return
            self.checked = {start + timedelta(days=i) for i in range((end-start).days+1)}
            pop.destroy()
            self.navigate(monday(start))
        ttk.Button(body,text="Zeitraum übernehmen",style="Primary.TButton",command=apply).grid(row=4,columnspan=2,sticky="e")
        fields[0].focus_set()
        pop.bind("<Return>", lambda _: apply())
        pop.bind("<Escape>", lambda _: pop.destroy())

    def set_kita(self, value):
        try:
            mark(self.selected_slots(), self.checked, value)
        except PortalError as exc:
            messagebox.showinfo("Kita-Plan", str(exc), parent=self.window)
            return
        self.note = "Kita-Plan gespeichert."
        self.render()

    def navigate(self, start):
        if abs((start-date.today()).days) > 360 and start < self.home:
            return
        if start > date.today() + timedelta(days=366):
            return
        self.start = start
        if not self.job:
            self.note = ""
        self.render()
        candidates = (start, start + timedelta(weeks=1))
        if any((slot, week.isoformat()) not in self.rows for week in candidates for slot in SLOTS
               if abs((week-date.today()).days) <= 359):
            if self.job:
                self.deferred = True
            else:
                self.refresh(only_new=True)

    def refresh(self, only_new=False):
        if self.job:
            return
        self.read_settings()
        if not self.configured:
            self.render()
            return
        days = [day for week in range(PREFETCH) for day in week_days(self.start + timedelta(weeks=week))
                if abs((day-date.today()).days) <= 366
                and (not only_new or any((slot, day.isoformat()) not in self.rows for slot in SLOTS))]
        if days:
            self.work(SLOTS, days, "nachladen" if only_new else "abrufen")

    def cancel(self):
        slots, days = self.selected_slots(), sorted(self.checked)
        names = " und ".join(self.accounts[s]["name"] for s in slots)
        dates = self.date_summary(days)
        if messagebox.askyesno("Essen abmelden", f"Bestelltes Tagesessen Kita für {names} abmelden?\n\n{dates}", parent=self.window):
            self.work(slots, days, "abmelden")

    def date_summary(self, days):
        if len(days) <= 5:
            return ", ".join(day.strftime("%d.%m.%Y") for day in days)
        return f"{len(days)} Tage vom {days[0]:%d.%m.%Y} bis {days[-1]:%d.%m.%Y}"

    def preview(self):
        self.work(self.selected_slots(), sorted(self.checked), "vorschau")

    def work(self, slots, days, job, approved=None):
        self.job = job
        messages = {"abrufen": "Speisepläne und Bestellungen werden geladen …",
                    "nachladen": "Weitere Wochen werden geladen …",
                    "vorschau": "Angebot und Preise werden geprüft …",
                    "bestellen": "MensaMax nimmt die Bestellungen entgegen …",
                    "abmelden": "Abmeldungen werden geprüft …"}
        self.note = messages[job]
        self.render()
        def task():
            try:
                rows = run(slots, days, job == "abmelden", order=approved,
                           on_week=lambda batch: self.events.put(("batch", batch)))
                self.events.put(("done", (rows, "", job, slots, days)))
            except Exception as exc:
                msg = str(exc) if isinstance(exc, PortalError) else "Abruf fehlgeschlagen. Bitte Verbindung und Microsoft Edge prüfen."
                self.events.put(("done", ([], msg, job, slots, days)))
        threading.Thread(target=task, daemon=True).start()

    def apply_rows(self, rows):
        for row in rows:
            key = row["kind"], row["tag"]
            previous = {k: v for k, v in self.rows.get(key, {}).items() if k != "hinweis"}
            self.rows[key] = {**previous, **row}
            if row.get("guthaben_cent") is not None:
                self.balances[row["kind"]] = (row["guthaben_cent"], row.get("verfuegbar_cent"))

    def poll(self):
        self.window.after(120, self.poll)
        try:
            event, value = self.events.get_nowait()
        except queue.Empty:
            return
        if event == "batch":
            self.apply_rows(value)
            self.latest = datetime.now().strftime("%d.%m. · %H:%M Uhr")
            self.render()
            return
        rows, error, job, slots, days = value
        self.job = None
        if job == "abrufen" and any(row["status"] != "unbekannt" for row in rows):
            self.updated_day = date.today().isoformat()
        if rows:
            self.save_cache()
        errors = list(dict.fromkeys(row["hinweis"] for row in rows if "hinweis" in row))
        self.note = error or " ".join(errors[:2])
        self.render()
        if job == "vorschau" and not error:
            self.confirm_order(rows, slots, days)
        elif job in ("bestellen", "abmelden"):
            self.result(rows, error, job)
        if not self.job and self.deferred:
            self.deferred = False
            self.refresh(only_new=True)

    def confirm_order(self, rows, slots, days):
        approved = {}
        unavailable = 0
        for row in rows:
            if row["status"] == "kein Essen bestellt" and row.get("aenderbar") and row.get("preis_cent") is not None:
                approved[row["kind"], date.fromisoformat(row["tag"])] = row["preis_cent"]
            elif row["status"] != "bestellt":
                unavailable += 1
        if not approved:
            self.note = "Für die Auswahl sind keine neuen Bestellungen möglich."
            self.render()
            self.result(rows, "", "vorschau")
            return
        lines = [self.date_summary(days), ""]
        for slot in slots:
            costs = [cost for (key, _), cost in approved.items() if key == slot]
            lines.append(f"{self.accounts[slot]['name']}: {len(costs)} × Tagesessen Kita · {euro(sum(costs))}")
        lines.append(f"\nSumme für neue Bestellungen: {euro(sum(approved.values()))}")
        if unavailable:
            lines.append(f"{unavailable} Einträge ohne bestellbares Tagesessen oder mit unklarem Status werden übersprungen.")
        if messagebox.askyesno("Kostenpflichtig bestellen", "\n".join(lines), parent=self.window):
            self.work(slots, days, "bestellen", approved)

    def result(self, rows, error, job):
        pop = tk.Toplevel(self.window)
        pop.title("MensaMax-Ergebnis")
        pop.geometry("600x420")
        pop.transient(self.window)
        body = ttk.Frame(pop, padding=14)
        body.pack(fill="both", expand=True)
        heading = "Bestellungen" if job == "bestellen" else "Abmeldungen" if job == "abmelden" else "Auswahl geprüft"
        ttk.Label(body, text=heading, font=("Segoe UI", 16, "bold")).pack(anchor="w")
        if job == "bestellen":
            changed = [row for row in rows if row["status"] == "neu bestellt"]
            ttk.Label(body, text=f"{len(changed)} neu bestellt · {euro(sum(row['preis_cent'] or 0 for row in changed))}").pack(anchor="w")
        if error:
            ttk.Label(body, text=error, wraplength=530).pack(anchor="w")
        panel = ttk.Frame(body)
        panel.pack(fill="both", expand=True, pady=7)
        scroll = ttk.Scrollbar(panel)
        scroll.pack(side="right", fill="y")
        content = tk.Text(panel, wrap="word", yscrollcommand=scroll.set, background=WHITE, foreground=INK, padx=8, pady=8)
        content.pack(side="left", fill="both", expand=True)
        scroll.configure(command=content.yview)
        for row in rows:
            day = date.fromisoformat(row["tag"])
            name = self.accounts[row["kind"]]["name"]
            info = f" · {row['hinweis']}" if row.get("hinweis") else ""
            content.insert("end", f"{day:%d.%m.%Y}   {name}   {row['status']}{info}\n")
        content.configure(state="disabled")
        ttk.Button(body, text="Schließen", command=pop.destroy).pack(anchor="e")
        pop.bind("<Escape>", lambda _: pop.destroy())


if __name__ == "__main__":
    root = tk.Tk()
    Dashboard(root)
    root.mainloop()
