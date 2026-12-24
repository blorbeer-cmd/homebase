package versuch.homebase

import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

/** Netzzugriff mit Bordmitteln von Android: ohne Umleitungen, Cookies und Zwischenspeicher, Antwort höchstens 64 KiB. */
class HttpNetz : Netz {
    override fun senden(methode: String, url: String, kopf: Map<String, String>, koerper: String?): Antwort {
        val verbindung = URL(url).openConnection() as HttpURLConnection
        try {
            verbindung.requestMethod = methode
            verbindung.instanceFollowRedirects = false
            verbindung.useCaches = false
            verbindung.connectTimeout = ZEITLIMIT_MS
            verbindung.readTimeout = ZEITLIMIT_MS
            verbindung.setRequestProperty("User-Agent", "homebase-versuch")
            kopf.forEach(verbindung::setRequestProperty)
            if (koerper != null) {
                verbindung.doOutput = true
                verbindung.outputStream.use { it.write(koerper.toByteArray()) }
            }
            val status = verbindung.responseCode
            if (status < 0) throw IOException("keine HTTP-Antwort")
            val strom = if (status >= 400) verbindung.errorStream else verbindung.inputStream
            val roh = strom?.use { eingabe ->
                val puffer = ByteArray(MAX_ANTWORT)
                var laenge = 0
                while (laenge < puffer.size) {
                    val n = eingabe.read(puffer, laenge, puffer.size - laenge)
                    if (n < 0) break
                    laenge += n
                }
                String(puffer, 0, laenge)
            }
            val kopfzeilen = verbindung.headerFields.entries
                .filter { it.key != null }
                .associate { it.key.lowercase() to it.value.joinToString(", ") }
            return Antwort(status, kopfzeilen, roh.orEmpty())
        } finally {
            verbindung.disconnect()
        }
    }

    private companion object {
        const val ZEITLIMIT_MS = 15_000
        const val MAX_ANTWORT = 64 * 1024
    }
}
