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
# Browser für MensaMax: Chromium (Headless Shell) in genau der Version, die zu Playwright gehört. Die Systembibliotheken
# sind die Chromium-Liste von Playwright für Debian 13 (statt --with-deps, das zusätzlich Xvfb und große Schriftpakete für
# Testläufe holt), dazu libatomic1 für den Node-Treiber von Playwright und eine Schrift.
# Leerer HOMEBASE_BROWSER_KANAL = dieser Browser statt Microsoft Edge. Er braucht zur Laufzeit nur /tmp als beschreibbaren
# Ordner (tmpfs im Compose-Stack), läuft ohne Root und ohne eigene Sandbox (Playwright-Standard; der Container ist die
# Grenze). Details: docs/server-browser.md
RUN apt-get update \
 && apt-get install -y --no-install-recommends libatomic1 fonts-liberation libfontconfig1 \
      libasound2t64 libatk-bridge2.0-0t64 libatk1.0-0t64 libatspi2.0-0t64 libcairo2 libcups2t64 libdbus-1-3 libdrm2 \
      libgbm1 libglib2.0-0t64 libnspr4 libnss3 libpango-1.0-0 libx11-6 libxcb1 libxcomposite1 libxdamage1 libxext6 \
      libxfixes3 libxkbcommon0 libxrandr2 \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir -r /app/requirements.txt \
 && python -m playwright install --only-shell chromium \
 && rm -rf /ms-playwright/ffmpeg-* /tmp/*
COPY homebase /app/homebase
COPY CHANGELOG.md /app/CHANGELOG.md

# Datenordner für den gespeicherten Eltern-Code (nur Hash); als Volume eingebunden.
RUN mkdir /daten && chown 65534:65534 /daten && chmod 700 /daten

# Ohne Root-Rechte ausführen.
USER 65534:65534
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/', timeout=2)"]
CMD ["python", "-m", "homebase"]
