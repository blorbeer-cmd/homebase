# homebase – Familienansicht (Beispieldaten; echte Quellen siehe docs/server-browser.md)
# Basis: offizielles Python-Image, feste Version und Prüfsumme (Stand 11/2026).
FROM python:3.12.16-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOMEBASE_HOST=0.0.0.0 \
    HOMEBASE_PORT=8080 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    HOMEBASE_BROWSER_KANAL="" \
    HOME=/tmp

WORKDIR /app
COPY homebase/requirements.txt /app/requirements.txt
# Browser für MensaMax: Chromium (Headless Shell) in genau der Version, die zu Playwright gehört, samt den
# Systembibliotheken aus Debian. Leerer HOMEBASE_BROWSER_KANAL = dieser Browser statt Microsoft Edge.
# Er braucht zur Laufzeit nur /tmp als beschreibbaren Ordner (tmpfs im Compose-Stack), läuft ohne Root und ohne
# eigene Sandbox (Playwright-Standard; der Container ist die Grenze). Details: docs/server-browser.md
# libatomic1 braucht der mit Playwright gelieferte Node-Treiber selbst (nicht in den Abhängigkeiten von --with-deps).
RUN apt-get update \
 && apt-get install -y --no-install-recommends libatomic1 \
 && pip install --no-cache-dir -r /app/requirements.txt \
 && python -m playwright install --with-deps --only-shell chromium \
 && rm -rf /var/lib/apt/lists/* /tmp/*
COPY homebase /app/homebase

# Datenordner für den gespeicherten Eltern-Code (nur Hash); als Volume eingebunden.
RUN mkdir /daten && chown 65534:65534 /daten && chmod 700 /daten

# Ohne Root-Rechte ausführen.
USER 65534:65534
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/', timeout=2)"]
CMD ["python", "-m", "homebase"]
