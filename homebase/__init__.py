"""homebase – Familienansicht (Etappe A, nur Beispieldaten)."""

# Angaben für den gemeinsamen Bestellkern (Paket 3, docs/bestellkern-abgleich.md): vor jedem anderen Modul des Kerns setzen,
# seine Meldungen entstehen beim Laden.
from .bestellkern import app as _kern_app  # noqa: E402

_kern_app.setzen(_kern_app.Angaben(
    name="homebase",
    einrichtung="Betreuung",
    kennwort_fehlt="MensaMax-Kennwort fehlt. Bitte im Profil unter „Familie“ beim Kind neu eingeben.",
    installieren="Bitte 'python -m pip install -r requirements.txt' ausführen.",
    trotz_frist_weg="Essen des Tages antippen → „Abbestellen“ → „Trotzdem abbestellen“",
))
