package versuch.homebase

import java.io.IOException
import java.net.URI
import java.net.URLEncoder
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64
import org.json.JSONException
import org.json.JSONObject

/** Antwort des Servers; Namen der Kopfzeilen in Kleinschreibung. */
data class Antwort(val status: Int, val kopf: Map<String, String>, val text: String)

/** Eine Anfrage ohne automatische Umleitung. Wirft IOException, wenn keine Antwort kommt. */
fun interface Netz {
    fun senden(methode: String, url: String, kopf: Map<String, String>, koerper: String?): Antwort
}

/** Endgültige Ablehnung: Der gespeicherte Zugang gilt nicht mehr. art ist die feste Fehlerart, soweit genannt. */
class Abgelehnt(meldung: String, val art: String = "") : Exception(meldung)

/**
 * Kein Zugang, aber auch kein Beleg für eine Sperre oder das Ende der Anmeldung bei Cloudflare: Ein Schritt des Versuchs, der so endet,
 * ist weder bestanden noch gescheitert.
 */
class Unklar(meldung: String) : Exception(meldung)

/** Keine Verbindung, Serverfehler oder unklare Antwort: Der gespeicherte Zugang bleibt erhalten. */
class Stoerung(meldung: String) : Exception(meldung)

/** Adressen der Anmeldung, wie Cloudflare sie nennt. */
data class Ziel(val anmelden: String, val token: String, val registrieren: String, val ressource: String)

data class Zugang(val schluessel: String, val erneuern: String?, val gueltigSekunden: Long)

object Pkce {
    private val zufall = SecureRandom()

    fun zufallswert(): String = ByteArray(32).also(zufall::nextBytes).let(::base64)

    fun pruefwert(geheimnis: String): String =
        base64(MessageDigest.getInstance("SHA-256").digest(geheimnis.toByteArray(Charsets.US_ASCII)))

    private fun base64(bytes: ByteArray): String = Base64.getUrlEncoder().withoutPadding().encodeToString(bytes)
}

/** Anmeldung über Managed OAuth von Cloudflare Access. Meldungen enthalten nie Schlüssel, Codes oder Adressen der Familie. */
class Anmeldung(private val netz: Netz, private val melden: (String) -> Unit) {

    companion object {
        const val RUECKLEITUNG = "homebase-versuch://anmeldung"
        const val PFAD_APP = "/api/app/versuch"
        const val PROBE_OHNE = "Probe ohne PKCE"
        const val PROBE_FALSCH = "Probe mit falschem PKCE-Wert"
        private const val TEAM_ENDUNG = ".cloudflareaccess.com"
        private val ABSAGEN = setOf("invalid_grant", "invalid_client", "access_denied", "invalid_request")

        /** Nur diese Absagen belegen, dass Cloudflare die Anmeldung nicht mehr gelten lässt. Andere betreffen die Anfrage oder die App. */
        private val ANMELDUNG_BEENDET = setOf("invalid_grant", "access_denied")

        /** Fehlerarten, die belegen, dass genau die Probe abgelehnt wurde. Alles andere sagt nichts über sie aus. */
        private val PROBE_BESTANDEN = mapOf(
            PROBE_OHNE to setOf("invalid_request", "invalid_grant"),
            PROBE_FALSCH to setOf("invalid_grant"),
        )
        private val RUECKLEITUNG_ABGELEHNT = setOf("invalid_redirect_uri", "invalid_client_metadata", "invalid_request")

        /** Ergebnis einer PKCE-Probe, wenn die Anmeldeseite einen Fehler zurückgibt. Einen falschen Wert prüft erst das Einlösen. */
        fun probeAnmeldeseite(probe: String, art: String): String =
            if (probe == PROBE_OHNE && art == "invalid_request") "Wie gewünscht abgelehnt ($probe)." else unklar(probe)

        /** Ergebnis einer PKCE-Probe, wenn Cloudflare das Einlösen ablehnt. */
        fun probeEinloesen(probe: String, art: String): String =
            if (art in PROBE_BESTANDEN[probe].orEmpty()) "Wie gewünscht abgelehnt ($probe)." else unklar(probe)

        /** Ergebnis der Probe mit fremder Rückleitung, wenn Cloudflare die Registrierung ablehnt. */
        fun probeRueckleitung(art: String): String =
            if (art in RUECKLEITUNG_ABGELEHNT) "Wie gewünscht abgelehnt." else unklar("fremde Rückleitung")

        private fun unklar(probe: String) = "UNKLAR ($probe): Dieser Fehler sagt nichts über die Probe aus, bitte wiederholen."

        /** Nur der Name, z. B. homebase-test.example.org; ohne Pfad, Port oder Zugangsdaten. */
        fun adressePruefen(eingabe: String): String? {
            val name = eingabe.trim().lowercase().removePrefix("https://").trimEnd('/')
            return name.takeIf { Regex("([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,63}").matches(it) }
        }

        fun kodiert(felder: Map<String, String>): String =
            felder.entries.joinToString("&") { "${kodiert(it.key)}=${kodiert(it.value)}" }

        private fun kodiert(wert: String): String = URLEncoder.encode(wert, "UTF-8")
    }

    /** Fragt ohne Anmeldung an und folgt den Hinweisen zu den Anmeldedaten. */
    fun entdecken(host: String): Ziel {
        val erste = anfragen("GET", "https://$host$PFAD_APP")
        melden("Ohne Anmeldung: HTTP ${erste.status}, Hinweis auf Anmeldedaten: ${jaNein("www-authenticate" in erste.kopf)}")
        if (erste.status != 401) throw Stoerung("Erwartet war 401. Ist Managed OAuth eingeschaltet?")

        val verweis = Regex("resource_metadata=\"([^\"]+)\"").find(erste.kopf["www-authenticate"].orEmpty())?.groupValues?.get(1)
        val ressourceDaten = verweis?.let { jsonLesen(it, host, "Angaben zur Ressource") }
        val aussteller = ressourceDaten?.optJSONArray("authorization_servers")?.optString(0).orEmpty()
        // Feste Bezeichnungen statt der Adressen: Ein Pfad von außen könnte Kennungen enthalten, und das Protokoll lässt sich teilen.
        val kandidaten = buildList {
            if (aussteller.isNotEmpty()) add("laut Hinweis" to wohlbekannt(aussteller))
            add("der Testadresse für die App" to "https://$host/.well-known/oauth-authorization-server/api/app")
            add("der Testadresse" to "https://$host/.well-known/oauth-authorization-server")
        }.distinctBy { it.second }
        for ((name, adresse) in kandidaten) {
            val daten = jsonLesen(adresse, host, "Anmeldedaten $name") ?: continue
            val verfahren = daten.optJSONArray("code_challenge_methods_supported")
            val s256 = verfahren != null && (0 until verfahren.length()).any { verfahren.optString(it) == "S256" }
            melden("PKCE mit S256 angekündigt: ${jaNein(s256)}")
            return Ziel(
                anmelden = sicher(daten.optString("authorization_endpoint"), host),
                token = sicher(daten.optString("token_endpoint"), host),
                registrieren = sicher(daten.optString("registration_endpoint"), host),
                ressource = ressourceDaten?.optString("resource").orEmpty().ifEmpty { "https://$host/api/app" },
            )
        }
        throw Stoerung("Keine Anmeldedaten von Cloudflare gefunden.")
    }

    /** Meldet die App bei Cloudflare an und gibt ihre Kennung zurück. */
    fun registrieren(ziel: Ziel, rueckleitung: String = RUECKLEITUNG): String {
        val koerper = JSONObject()
            .put("client_name", "homebase Versuch")
            .put("redirect_uris", org.json.JSONArray().put(rueckleitung))
            .put("grant_types", org.json.JSONArray().put("authorization_code").put("refresh_token"))
            .put("response_types", org.json.JSONArray().put("code"))
            .put("token_endpoint_auth_method", "none")
        val antwort = anfragen("POST", ziel.registrieren, mapOf("Content-Type" to "application/json"), koerper.toString())
        if (antwort.status in 400..403) throw Abgelehnt("Registrierung abgelehnt: ${kurz(antwort)}", fehlerart(antwort))
        if (antwort.status !in 200..201) throw Stoerung("Registrierung nicht möglich: ${kurz(antwort)}")
        return json(antwort)?.optString("client_id")?.ifEmpty { null } ?: throw Stoerung("Registrierung ohne Kennung")
    }

    /** Adresse der Anmeldeseite im Browser. Ohne pruefwert nur für die Probe, ob Cloudflare PKCE erzwingt. */
    fun anmeldeseite(ziel: Ziel, kennung: String, zustand: String, pruefwert: String?): String {
        val felder = linkedMapOf(
            "response_type" to "code",
            "client_id" to kennung,
            "redirect_uri" to RUECKLEITUNG,
            "state" to zustand,
            "resource" to ziel.ressource,
        )
        if (pruefwert != null) {
            felder["code_challenge"] = pruefwert
            felder["code_challenge_method"] = "S256"
        }
        return ziel.anmelden + (if ('?' in ziel.anmelden) "&" else "?") + kodiert(felder)
    }

    fun einloesen(ziel: Ziel, kennung: String, code: String, geheimnis: String?): Zugang {
        val felder = linkedMapOf(
            "grant_type" to "authorization_code",
            "code" to code,
            "redirect_uri" to RUECKLEITUNG,
            "client_id" to kennung,
            "resource" to ziel.ressource,
        )
        if (geheimnis != null) felder["code_verifier"] = geheimnis
        return zugangHolen(ziel, felder, null)
    }

    /**
     * Schließt eine Anmeldung ab: Code einlösen, mit genau diesem Zugang bei homebase nachfragen und erst dann speichern. Scheitert etwas
     * davon, bleibt ein bisheriger Zugang mit seiner Adresse unverändert gespeichert.
     */
    fun abschliessen(stand: JSONObject, offen: JSONObject, ziel: Ziel, code: String, jetzt: () -> Long, speichern: (JSONObject) -> Unit): JSONObject {
        try {
            val zugang = einloesen(ziel, offen.getString("kennung"), code, offen.getString("geheimnis"))
            val erhalten = jetzt()
            val antwort = pruefen(offen.getString("host"), zugang)
            speichern(Stand.anmeldungAbschliessen(stand, offen, zugang, erhalten))
            if (zugang.erneuern == null) {
                melden("UNVOLLSTÄNDIG: Cloudflare hat keinen Schlüssel zum Erneuern geliefert. Der Zugang endet nach kurzer Zeit von selbst, " +
                    "spätere Schritte zu Erneuern, Ablauf und Sperre sagen dann nichts aus.")
            }
            return antwort
        } catch (fehler: Exception) {
            melden("Neue Anmeldung nicht übernommen. Ein bisheriger Zugang bleibt gespeichert.")
            throw fehler
        }
    }

    fun erneuern(ziel: Ziel, kennung: String, erneuern: String): Zugang = try {
        zugangHolen(
            ziel,
            linkedMapOf("grant_type" to "refresh_token", "refresh_token" to erneuern, "client_id" to kennung, "resource" to ziel.ressource),
            erneuern,
        )
    } catch (fehler: Abgelehnt) {
        throw if (fehler.art in ANMELDUNG_BEENDET) fehler else Unklar("Erneuern fehlgeschlagen, aber nicht wegen der Anmeldung. ${fehler.message}")
    }

    private fun zugangHolen(ziel: Ziel, felder: Map<String, String>, bisher: String?): Zugang {
        val antwort = anfragen("POST", ziel.token, mapOf("Content-Type" to "application/x-www-form-urlencoded"), kodiert(felder))
        if (antwort.status == 200) {
            val daten = json(antwort)
            val schluessel = daten?.optString("access_token").orEmpty()
            if (daten == null || schluessel.isEmpty()) throw Stoerung("Antwort ohne Zugangsschlüssel")
            val neu = daten.optString("refresh_token").ifEmpty { null }
            melden("Zugang erhalten: gültig ${daten.optLong("expires_in")} Sekunden, Schlüssel zum Erneuern: ${jaNein(neu != null)}")
            return Zugang(schluessel, neu ?: bisher, daten.optLong("expires_in"))
        }
        // Nur eine eindeutige Absage beendet die Anmeldung; alles andere (5xx, 429, unklar) ist eine Störung.
        if (antwort.status in setOf(400, 401, 403) && fehlerart(antwort) in ABSAGEN) {
            throw Abgelehnt("Cloudflare lehnt ab: ${kurz(antwort)}", fehlerart(antwort))
        }
        throw Stoerung("Keine klare Antwort von Cloudflare: ${kurz(antwort)}")
    }

    /**
     * Ruft den Stand ab. Ist der Zugang abgelaufen oder weist Cloudflare ihn ab, wird er zuerst erneuert und dann genau einmal erneut
     * gefragt. Erst eine Absage beim Erneuern belegt, dass die Anmeldung nicht mehr gilt.
     * speichern bekommt einen neuen Zugang sofort, bevor er benutzt wird.
     */
    fun abrufen(host: String, ziel: Ziel, kennung: String, zugang: Zugang, abgelaufen: Boolean, speichern: (Zugang) -> Unit): JSONObject {
        var aktuell = zugang
        var erneuert = false
        fun neu() {
            val schluessel = aktuell.erneuern ?: throw Unklar("Der Zugang gilt nicht mehr, und es gibt keinen Schlüssel zum Erneuern. Cloudflare wurde nicht gefragt")
            aktuell = erneuern(ziel, kennung, schluessel)
            erneuert = true
            speichern(aktuell)
        }
        if (abgelaufen) neu()
        var antwort = mitZugang("https://$host$PFAD_APP", aktuell)
        if (abgewiesen(antwort) && !erneuert) {
            melden("Abruf: HTTP ${antwort.status}, erneuere den Zugang")
            neu()
            antwort = mitZugang("https://$host$PFAD_APP", aktuell)
        }
        return standLesen(antwort)
    }

    /**
     * Erneuert den Zugang und fragt den Stand genau einmal mit dem neuen Schlüssel ab, ohne weitere Erneuerung. Erst diese Antwort belegt,
     * dass der neue Schlüssel gilt. speichern bekommt ihn schon vorher, weil der alte zum Erneuern verbraucht sein kann.
     */
    fun erneuernUndPruefen(host: String, ziel: Ziel, kennung: String, schluessel: String, speichern: (Zugang) -> Unit): JSONObject {
        val neu = erneuern(ziel, kennung, schluessel)
        speichern(neu)
        return pruefen(host, neu)
    }

    /** Fragt den Stand mit genau diesem Zugang ab. Erneuert nie, damit eine Ablehnung direkt nach Anmelden oder Erneuern sichtbar bleibt. */
    fun pruefen(host: String, zugang: Zugang): JSONObject = standLesen(mitZugang("https://$host$PFAD_APP", zugang))

    /** Meldet nie [Abgelehnt]: Ein abgewiesener Abruf allein kann auch an der Einrichtung liegen, z. B. an einer falsch zugeordneten Route. */
    private fun standLesen(antwort: Antwort): JSONObject {
        if (antwort.status in setOf(401, 403) && vonHomebaseAbgelehnt(antwort)) {
            throw Unklar("Cloudflare lässt den Zugang durch, aber homebase lehnt ihn ab. Bitte die Einrichtung prüfen")
        }
        if (abgewiesen(antwort)) {
            throw Unklar("Cloudflare hat gerade einen neuen Zugang ausgestellt, weist den Abruf damit aber ab (${kurz(antwort)}). Bitte die Einrichtung prüfen")
        }
        if (antwort.status != 200) throw Stoerung("Abruf nicht möglich: HTTP ${antwort.status}")
        return json(antwort)?.takeIf(::vonHomebase) ?: throw Stoerung("Antwort stammt nicht von der Testinstanz oder ist unvollständig")
    }

    /** Nur die vollständige Antwort der Testinstanz belegt die Anmeldung, nicht irgendein lesbares JSON mit HTTP 200. */
    private fun vonHomebase(daten: JSONObject): Boolean {
        val ausgestellt = daten.optLong("ausgestellt")
        return Regex("[a-z0-9_-]{1,40}").matches((daten.opt("person") as? String).orEmpty()) && ausgestellt > 0 &&
            daten.optLong("gueltig_bis") > ausgestellt && daten.opt("daten") == "erfunden"
    }

    /** Fragt eine Adresse außerhalb des App-Bereichs mit dem Zugang der App an. „gesperrt“ nur bei einer Ablehnung oder der Anmeldeseite. */
    fun ausserhalb(host: String, pfad: String, zugang: Zugang): String {
        val antwort = mitZugang("https://$host$pfad", zugang)
        val zurAnmeldung = antwort.status in 300..399 && try {
            URI(antwort.kopf["location"].orEmpty()).host?.endsWith(TEAM_ENDUNG) == true
        } catch (_: Exception) {
            false
        }
        val ergebnis = when {
            antwort.status in 200..299 -> "AUFFÄLLIG: offen"
            antwort.status in setOf(401, 403) || zurAnmeldung -> "gesperrt"
            else -> "UNKLAR: weder offen noch gesperrt, bitte wiederholen"
        }
        return "HTTP ${antwort.status}, $ergebnis"
    }

    private fun mitZugang(url: String, zugang: Zugang) = anfragen("GET", url, mapOf("Authorization" to "Bearer ${zugang.schluessel}"))

    private fun abgewiesen(antwort: Antwort) =
        antwort.status == 401 || antwort.status == 403 && fehlerart(antwort) in ANMELDUNG_BEENDET

    private fun vonHomebaseAbgelehnt(antwort: Antwort) = json(antwort)?.optString("access") == "abgelehnt"

    private fun jsonLesen(url: String, host: String, name: String): JSONObject? {
        val antwort = anfragen("GET", sicher(url, host))
        val daten = if (antwort.status == 200) json(antwort) else null
        melden("$name: HTTP ${antwort.status}, lesbar: ${jaNein(daten != null)}")
        return daten
    }

    private fun anfragen(methode: String, url: String, kopf: Map<String, String> = emptyMap(), koerper: String? = null): Antwort =
        try {
            netz.senden(methode, url, mapOf("Accept" to "application/json") + kopf, koerper)
        } catch (fehler: IOException) {
            throw Stoerung("Keine Verbindung (${fehler.javaClass.simpleName})")
        }

    /** Schlüssel und Codes gehen nur an die eigene Adresse oder an Cloudflare Access, immer über HTTPS. */
    private fun sicher(url: String, host: String): String {
        val ziel = try {
            URI(url)
        } catch (_: Exception) {
            null
        }
        val erlaubt = ziel != null && ziel.scheme == "https" && ziel.userInfo == null && ziel.port in setOf(-1, 443) &&
            (ziel.host == host || ziel.host?.endsWith(TEAM_ENDUNG) == true)
        if (!erlaubt) throw Stoerung("Unerwartete Adresse in den Anmeldedaten")
        return url
    }

    /** Ort der Anmeldedaten nach RFC 8414: der feste Pfad steht vor dem Pfad des Ausstellers. */
    private fun wohlbekannt(aussteller: String): String = try {
        val u = URI(aussteller)
        "${u.scheme}://${u.authority}/.well-known/oauth-authorization-server${u.rawPath.orEmpty().trimEnd('/')}"
    } catch (_: Exception) {
        throw Stoerung("Unerwartete Adresse in den Anmeldedaten")
    }

    private fun json(antwort: Antwort): JSONObject? = try {
        JSONObject(antwort.text)
    } catch (_: JSONException) {
        null
    }

    /** Nur die feste Fehlerart aus der Antwort, nie freier Text. */
    private fun fehlerart(antwort: Antwort): String =
        json(antwort)?.optString("error").orEmpty().takeIf { Regex("[a-z_]{1,40}").matches(it) } ?: "ohne Angabe"

    private fun kurz(antwort: Antwort) = "HTTP ${antwort.status}, ${fehlerart(antwort)}"

    private fun jaNein(wert: Boolean) = if (wert) "ja" else "nein"
}
