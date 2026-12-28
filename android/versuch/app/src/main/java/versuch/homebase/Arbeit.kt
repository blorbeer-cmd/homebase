package versuch.homebase

import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors

/**
 * Eine Warteschlange für die ganze App, nicht je Ansicht: Erstellt Android die Ansicht neu (z. B. beim Drehen), läuft ein begonnener
 * Schritt zu Ende, und der nächste wartet darauf. So löscht „Abmelden“ immer zuletzt, und keine späte Antwort speichert danach einen Zugang.
 */
object Arbeit {
    private val reihe: ExecutorService = Executors.newSingleThreadExecutor()

    fun starten(schritt: () -> Unit) = reihe.execute(schritt)
}
