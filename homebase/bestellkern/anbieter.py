"""Standard-Anbieter des Bestellkerns: Mensahaus und seine Mittagsmenüs.

Beide Apps bestellen nur bei Mensahaus (AGENTS.md beider Projekte). Die App kann Adresse und Standardmenü als Einstellung
ändern; ohne Angabe gelten diese Werte.
"""

START_URL = "https://mensahaus.de/Login.aspx"
MENUE = "Tagesessen Kita"
# Menüzeilen, aus denen ein Kind sein Standardmenü wählen kann (Bezeichnungen wie bei Mensahaus; ein anderer Name lässt sich als
# Einstellung eintragen). Passt eine Zeile nicht zur Speiseplanseite, bleibt der Stand „unbekannt“ und es wird nichts gesendet.
# Der Kern zählt jede dieser Zeilen als Mittagsmenü, wenn er ein anderes bestelltes Menü erkennt (mensamax.tag_auswerten).
MENUE_AUSWAHL = ("Tagesessen Kita", "Tagesessen Krippe", "Allergikeressen", "Vegetarische Alternative", "Glutenfreies Menü")
