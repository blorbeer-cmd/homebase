import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from mensa_store import SLOTS, settings, save, password, remember, target


def configure(parent, on_save):
    data = settings()
    pop = tk.Toplevel(parent)
    pop.title("MensaMax-Konten einrichten")
    if parent.winfo_viewable():
        pop.transient(parent)
    pop.grab_set()
    body = ttk.Frame(pop, padding=20)
    body.pack(fill="both", expand=True)
    ttk.Label(body, text="MensaMax-Konten", font=("Segoe UI", 17, "bold")).grid(
        row=0, column=0, columnspan=3, sticky="w", pady=(0, 5))
    ttk.Label(body, text="Die Passwörter werden im Windows-Anmeldespeicher dieses PCs gesichert.").grid(
        row=1, column=0, columnspan=3, sticky="w", pady=(0, 12))
    fields = {}
    for col, slot in enumerate(SLOTS, 1):
        account = data[slot]
        ttk.Label(body, text=f"Konto {slot}", font=("Segoe UI", 11, "bold")).grid(row=2, column=col, sticky="w")
        fields[slot] = {}
        for row, (key, label) in enumerate([("name", "Anzeigename"), ("project", "Projekt"),
                ("facility", "Einrichtung"), ("user", "Benutzername"), ("secret", "Passwort"),
                ("calendar", "Kita-Kalender (.ics, optional)")], 3):
            if col == 1:
                ttk.Label(body, text=label).grid(row=row, column=0, sticky="w", padx=(0,8))
            var = tk.StringVar(value=account.get(key, ""))
            fields[slot][key] = var
            ttk.Entry(body, textvariable=var, width=24, show="•" if key=="secret" else "").grid(
                row=row, column=col, sticky="ew", padx=3, pady=3)
        def browse(var=fields[slot]["calendar"]):
            chosen = filedialog.askopenfilename(parent=pop, filetypes=[("Kalenderdatei", "*.ics")])
            if chosen:
                var.set(chosen)
        ttk.Button(body, text="Kalenderdatei wählen", command=browse).grid(row=9, column=col)
    ttk.Label(body, text="Je Kind eine Datei mit seinen tatsächlichen Kita-Zeiten wählen. Jeder aktive Termin zählt als Kita-Tag.\nGespeicherte Passwörter können beim Bearbeiten leer bleiben.", wraplength=570).grid(
        row=10, column=0, columnspan=3, sticky="w", pady=12)
    def submit():
        records = {}
        secrets = {}
        for slot, group in fields.items():
            vals = {k: v.get().strip() if k != "secret" else v.get() for k,v in group.items()}
            secrets[slot] = vals.pop("secret")
            if not all(vals[k] for k in ("name","project","facility","user")):
                messagebox.showerror("Konto unvollständig", f"Bitte die Kontodaten für Kind {slot} ergänzen.", parent=pop)
                return
            records[slot] = vals
        if target(records["1"]) == target(records["2"]):
            messagebox.showerror("Gleiches Konto", "Bitte zwei verschiedene Konten eintragen.", parent=pop)
            return
        try:
            for slot in SLOTS:
                if not (secrets[slot] or password(records[slot])):
                    messagebox.showerror("Passwort fehlt", f"Bitte das Passwort für {records[slot]['name']} eingeben.", parent=pop)
                    return
            for slot in SLOTS:
                if secrets[slot]:
                    remember(records[slot], secrets[slot])
            save(records)
        except Exception:
            messagebox.showerror("Speichern fehlgeschlagen", "Windows konnte die Konten nicht speichern.", parent=pop)
            return
        pop.destroy()
        on_save()
    ttk.Button(body, text="Konten speichern", command=submit).grid(row=11, column=2, sticky="e")


if __name__ == "__main__":
    root = tk.Tk()
    root.withdraw()
    configure(root, root.quit)
    root.wait_window(root.winfo_children()[0])
    root.destroy()
