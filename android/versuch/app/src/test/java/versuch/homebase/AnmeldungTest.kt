package versuch.homebase

import java.io.IOException
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

private const val HOST = "homebase-test.example.org"
private const val TEAM = "https://testfamilie.cloudflareaccess.com"

/** Ersatz für Cloudflare und homebase; alle Werte erfunden, kein Netzzugriff. */
private class Gegenstelle : Netz {
    val anfragen = mutableListOf<Triple<String, String, String?>>()
    var gueltig = "zugang-1"
    var erneuern: () -> Antwort = {
        gueltig = "zugang-2"
        Antwort(200, emptyMap(), """{"access_token":"zugang-2","refresh_token":"erneuern-2","expires_in":900}""")
    }
    var stand: () -> Antwort = { Antwort(200, emptyMap(), """{"person":"mama","ausgestellt":1000,"gueltig_bis":1900,"daten":"erfunden"}""") }
    var token = "$TEAM/token"
    var aussteller = TEAM

    override fun senden(methode: String, url: String, kopf: Map<String, String>, koerper: String?): Antwort {
        anfragen += Triple(methode, url, koerper)
        return when {
            url == "https://$HOST${Anmeldung.PFAD_APP}" && kopf["Authorization"] == "Bearer $gueltig" -> stand()
            url == "https://$HOST${Anmeldung.PFAD_APP}" -> Antwort(
                401,
                mapOf("www-authenticate" to "Bearer resource_metadata=\"https://$HOST/.well-known/oauth-protected-resource/api/app\""),
                "",
            )
            url.endsWith("/.well-known/oauth-protected-resource/api/app") ->
                Antwort(200, emptyMap(), """{"resource":"https://$HOST/api/app","authorization_servers":["$aussteller"]}""")
            url == "$TEAM/.well-known/oauth-authorization-server" -> Antwort(
                200,
                emptyMap(),
                """{"authorization_endpoint":"$TEAM/authorize","token_endpoint":"$token",
                    "registration_endpoint":"$TEAM/register","code_challenge_methods_supported":["S256"]}""",
            )
            url == "$TEAM/register" && koerper!!.contains("homebase-versuch:") -> Antwort(201, emptyMap(), """{"client_id":"app-1"}""")
            url == "$TEAM/register" -> Antwort(400, emptyMap(), """{"error":"invalid_redirect_uri"}""")
            url == "$TEAM/token" -> erneuern()
            else -> Antwort(404, emptyMap(), "")
        }
    }
}

class AnmeldungTest {
    private val gegenstelle = Gegenstelle()
    private val meldungen = mutableListOf<String>()
    private val anmeldung = Anmeldung(gegenstelle, meldungen::add)
    private val ziel = Ziel("$TEAM/authorize", "$TEAM/token", "$TEAM/register", "https://$HOST/api/app")
    private val gespeichert = mutableListOf<Zugang>()

    private fun abrufen(zugang: Zugang, abgelaufen: Boolean = false): JSONObject =
        anmeldung.abrufen(HOST, ziel, "app-1", zugang, abgelaufen, gespeichert::add)

    @Test
    fun pkceEntsprichtDemBeispielAusRfc7636() {
        assertEquals("E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM", Pkce.pruefwert("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"))
        assertFalse(Pkce.zufallswert() == Pkce.zufallswert())
    }

    @Test
    fun adresseWirdGeprueft() {
        assertEquals(HOST, Anmeldung.adressePruefen(" https://Homebase-Test.example.org/ "))
        for (falsch in listOf("", "localhost", "http://$HOST", "$HOST/api", "$HOST:8443", "ich@$HOST")) assertNull(falsch, Anmeldung.adressePruefen(falsch))
    }

    @Test
    fun findetDieAnmeldedatenUeberDenHinweisVonCloudflare() {
        assertEquals(ziel, anmeldung.entdecken(HOST))
        assertEquals("app-1", anmeldung.registrieren(ziel))
        val seite = anmeldung.anmeldeseite(ziel, "app-1", "zustand", "pruefwert")
        assertTrue(seite.startsWith("$TEAM/authorize?response_type=code&client_id=app-1&redirect_uri=homebase-versuch%3A%2F%2Fanmeldung"))
        assertTrue(seite.contains("code_challenge=pruefwert&code_challenge_method=S256"))
    }

    @Test
    fun schluesselGehenNurAnDieEigeneAdresseOderCloudflare() {
        for (fremd in listOf("https://fremd.example/token", "http://testfamilie.cloudflareaccess.com/token",
            "https://cloudflareaccess.com.fremd.example/token", "https://ich@testfamilie.cloudflareaccess.com/token", "")) {
            gegenstelle.token = fremd
            assertThrows(fremd, Stoerung::class.java) { anmeldung.entdecken(HOST) }
        }
    }

    @Test
    fun fremdeRueckleitungWirdAlsAblehnungGemeldet() {
        assertThrows(Abgelehnt::class.java) { anmeldung.registrieren(ziel, "https://example.org/fremd") }
    }

    @Test
    fun abgelaufenerZugangWirdZuerstErneuertUndGespeichert() {
        assertEquals("mama", abrufen(Zugang("alt", "erneuern-1", 0), abgelaufen = true).getString("person"))
        assertEquals(listOf(Zugang("zugang-2", "erneuern-2", 900)), gespeichert)
        assertEquals(2, gegenstelle.anfragen.size)
    }

    @Test
    fun nach401WirdGenauEinmalErneuertUndGefragt() {
        gegenstelle.erneuern = { Antwort(200, emptyMap(), """{"access_token":"auch-ungueltig","expires_in":900}""") }
        assertThrows(Unklar::class.java) { abrufen(Zugang("alt", "erneuern-1", 0)) }
        assertEquals(listOf("GET", "POST", "GET"), gegenstelle.anfragen.map { it.first })
        assertEquals("erneuern-1", gespeichert.single().erneuern) // ohne neuen Schlüssel gilt der bisherige weiter
    }

    @Test
    fun erneuernGiltErstNachEinemAbrufMitGenauDiesemSchluessel() {
        fun erneuern() = anmeldung.erneuernUndPruefen(HOST, ziel, "app-1", "erneuern-1", gespeichert::add)
        assertEquals("mama", erneuern().getString("person"))
        assertEquals(listOf("POST", "GET"), gegenstelle.anfragen.map { it.first })
        assertEquals(Zugang("zugang-2", "erneuern-2", 900), gespeichert.single())

        // Erst die zweite Erneuerung ergäbe einen gültigen Schlüssel: Sie darf den abgelehnten ersten nicht verdecken.
        gegenstelle.anfragen.clear()
        gespeichert.clear()
        var anzahl = 0
        gegenstelle.gueltig = "schluessel-2"
        gegenstelle.erneuern = { anzahl++; Antwort(200, emptyMap(), """{"access_token":"schluessel-$anzahl","refresh_token":"erneuern-neu","expires_in":900}""") }
        assertThrows(Unklar::class.java) { erneuern() }
        assertEquals(listOf("POST", "GET"), gegenstelle.anfragen.map { it.first })
        assertEquals("erneuern-neu", gespeichert.single().erneuern) // der alte Schlüssel kann verbraucht sein

        gegenstelle.stand = { Antwort(502, emptyMap(), "") } // der nächste Schlüssel gilt, aber homebase antwortet nicht
        assertThrows(Stoerung::class.java) { erneuern() }
    }

    @Test
    fun nachDemAnmeldenVerdecktKeineErneuerungEinenAbgelehntenSchluessel() {
        assertEquals("mama", anmeldung.pruefen(HOST, Zugang("zugang-1", "erneuern-1", 900)).getString("person"))
        assertThrows(Unklar::class.java) { anmeldung.pruefen(HOST, Zugang("abgelehnt", "erneuern-1", 900)) }
        assertEquals(listOf("GET", "GET"), gegenstelle.anfragen.map { it.first })
    }

    @Test
    fun neuerZugangErsetztDenAltenErstNachBestaetigung() {
        fun offen(host: String) = JSONObject().put("host", host).put("kennung", "app-$host").put("geheimnis", "geheim")
            .put("ziel", JSONObject().put("token", "$TEAM/token"))
        val alt = Stand.anmeldungAbschliessen(JSONObject(), offen("bisher.example.org"), Zugang("zugang-alt", "erneuern-alt", 900), 1_000).toString()
        var ablage = alt
        fun abschliessen() = anmeldung.abschliessen(JSONObject(ablage), offen(HOST), ziel, "code", { 5_000 }) { ablage = it.toString() }

        val gut = gegenstelle.stand
        for ((status, art) in listOf(401 to Unklar::class.java, 503 to Stoerung::class.java)) {
            gegenstelle.stand = { Antwort(status, emptyMap(), "") }
            assertThrows(art) { abschliessen() }
            assertEquals(alt, ablage)
        }
        val einloesen = gegenstelle.erneuern
        gegenstelle.erneuern = { Antwort(400, emptyMap(), """{"error":"invalid_grant"}""") }
        assertThrows(Abgelehnt::class.java) { abschliessen() }
        assertEquals(alt, ablage)

        gegenstelle.erneuern = einloesen
        gegenstelle.stand = gut
        assertEquals("mama", abschliessen().getString("person"))
        val neu = JSONObject(ablage)
        assertEquals(listOf(HOST, "app-$HOST", "zugang-2", "erneuern-2"), listOf("host", "kennung", "schluessel", "erneuern").map(neu::getString))
        assertEquals(5_000, neu.getLong("angemeldet"))
    }

    @Test
    fun ohneSchluesselZumErneuernIstDerAblaufKeineAblehnung() {
        val offen = JSONObject().put("host", HOST).put("kennung", "app-1").put("geheimnis", "geheim").put("ziel", JSONObject())
        gegenstelle.gueltig = "zugang-neu"
        gegenstelle.erneuern = { Antwort(200, emptyMap(), """{"access_token":"zugang-neu","expires_in":900}""") }
        var ablage = JSONObject()
        assertEquals("mama", anmeldung.abschliessen(JSONObject(), offen, ziel, "code", { 0 }) { ablage = it }.getString("person"))
        assertFalse(ablage.has("erneuern"))
        assertTrue(meldungen.any { it.startsWith("UNVOLLSTÄNDIG") })

        gegenstelle.anfragen.clear()
        assertThrows(Unklar::class.java) { abrufen(Zugang("zugang-neu", null, 0), abgelaufen = true) }
        assertTrue(gegenstelle.anfragen.isEmpty())
        gegenstelle.gueltig = "anderer" // auch ein vorzeitiges 401 belegt ohne diesen Schlüssel keine Sperre
        assertThrows(Unklar::class.java) { abrufen(Zugang("zugang-neu", null, 0)) }
    }

    @Test
    fun nurDasEndeDerAnmeldungBeiCloudflareGiltAlsAblehnung() {
        for (art in listOf("invalid_grant", "access_denied")) {
            gegenstelle.erneuern = { Antwort(400, emptyMap(), """{"error":"$art"}""") }
            assertThrows(art, Abgelehnt::class.java) { abrufen(Zugang("alt", "erneuern-1", 0)) }
        }
        for (art in listOf("invalid_client", "invalid_request")) {
            gegenstelle.erneuern = { Antwort(400, emptyMap(), """{"error":"$art"}""") }
            assertThrows(art, Unklar::class.java) { abrufen(Zugang("alt", "erneuern-1", 0)) }
        }
        for (status in listOf(401, 403)) { // homebase selbst lehnt ab: Einrichtung prüfen, keine Sperre bei Cloudflare
            gegenstelle.stand = { Antwort(status, emptyMap(), """{"fehler":"erfunden","access":"abgelehnt"}""") }
            assertThrows(Unklar::class.java) { anmeldung.pruefen(HOST, Zugang("zugang-1", null, 0)) }
        }
    }

    @Test
    fun nurEineKlareAbsageBeendetDieAnmeldung() {
        gegenstelle.erneuern = { Antwort(400, emptyMap(), """{"error":"invalid_grant"}""") }
        assertThrows(Abgelehnt::class.java) { abrufen(Zugang("alt", "erneuern-1", 0)) }
        for (stoerung in listOf<() -> Antwort>({ Antwort(503, emptyMap(), "") }, { Antwort(429, emptyMap(), "") },
            { Antwort(400, emptyMap(), "<html>") }, { throw IOException("kein Netz") })) {
            gegenstelle.erneuern = stoerung
            assertThrows(Stoerung::class.java) { abrufen(Zugang("alt", "erneuern-1", 0)) }
        }
        gegenstelle.stand = { Antwort(502, emptyMap(), "") }
        assertThrows(Stoerung::class.java) { abrufen(Zugang("zugang-1", "erneuern-1", 0)) }
        assertTrue(gespeichert.isEmpty())
    }

    @Test
    fun nurDieVollstaendigeAntwortDerTestinstanzZaehlt() {
        val gut = """{"person":"mama","ausgestellt":1000,"gueltig_bis":1900,"daten":"erfunden"}"""
        for (text in listOf("{}", "[]", "<html>", gut.replace("\"mama\"", "\"\""), gut.replace("\"mama\"", "null"), gut.replace("mama", "mama@example.org"),
            gut.replace("\"person\"", "\"name\""), gut.replace("1000", "0"), gut.replace("1900", "1000"),
            gut.replace("\"gueltig_bis\":1900,", ""), gut.replace("erfunden", "echt"), gut.replace(",\"daten\":\"erfunden\"", ""))) {
            gegenstelle.stand = { Antwort(200, emptyMap(), text) }
            assertThrows(text, Stoerung::class.java) { abrufen(Zugang("zugang-1", "erneuern-1", 0)) }
        }
        gegenstelle.stand = { Antwort(200, emptyMap(), gut) }
        assertEquals("mama", abrufen(Zugang("zugang-1", "erneuern-1", 0)).getString("person"))
    }

    @Test
    fun abgebrochenerAdresswechselLaesstDenZugangBeiSeinerAdresse() {
        fun offen(host: String) = JSONObject().put("host", host).put("kennung", "app-$host").put("ziel", JSONObject().put("token", "https://$host/token"))
        fun inhalt(stand: JSONObject) = stand.keys().asSequence().associateWith { stand.get(it).toString() }
        val alt = Stand.anmeldungAbschliessen(JSONObject(), offen(HOST), Zugang("zugang-1", "erneuern-1", 900), 1_000)
        val vorher = alt.toString()

        val wechsel = Stand.anmeldungBeginnen(JSONObject(vorher), offen("andere.example.org"))
        assertEquals(HOST, Stand.adresse(wechsel))
        wechsel.remove("offen") // im Browser abgebrochen: alles Übrige ist unverändert
        assertEquals(inhalt(JSONObject(vorher)), inhalt(wechsel))

        val neu = Stand.anmeldungAbschliessen(wechsel, offen("andere.example.org"), Zugang("zugang-2", null, 900), 5_000)
        assertEquals(listOf("andere.example.org", "app-andere.example.org", "zugang-2"), listOf("host", "kennung", "schluessel").map(neu::getString))
        assertEquals("https://andere.example.org/token", neu.getJSONObject("ziel").getString("token"))
        assertFalse(neu.has("erneuern")) // der alte Schlüssel zum Erneuern geht nicht auf die neue Adresse über
        assertEquals(905_000, neu.getLong("ablauf"))
        assertEquals("andere.example.org", Stand.adresse(Stand.anmeldungBeginnen(JSONObject(), offen("andere.example.org"))))
    }

    @Test
    fun status403GiltNurMitKlarerAbsageAlsAblehnung() {
        gegenstelle.erneuern = { Antwort(403, emptyMap(), """{"error":"access_denied"}""") }
        assertThrows(Abgelehnt::class.java) { abrufen(Zugang("alt", "erneuern-1", 0)) }
        gegenstelle.erneuern = { Antwort(403, emptyMap(), "<html>") }
        assertThrows(Stoerung::class.java) { abrufen(Zugang("alt", "erneuern-1", 0)) }
        gegenstelle.stand = { Antwort(403, emptyMap(), """{"error":"access_denied"}""") }
        gegenstelle.erneuern = { Antwort(200, emptyMap(), """{"access_token":"zugang-1","expires_in":900}""") }
        gegenstelle.anfragen.clear()
        assertThrows(Unklar::class.java) { abrufen(Zugang("zugang-1", "erneuern-1", 0)) } // Erneuern klappt: keine Sperre belegt
        assertEquals(listOf("GET", "POST", "GET"), gegenstelle.anfragen.map { it.first })
        gegenstelle.erneuern = { Antwort(400, emptyMap(), """{"error":"invalid_grant"}""") }
        assertThrows(Abgelehnt::class.java) { abrufen(Zugang("zugang-1", "erneuern-1", 0)) }
        gegenstelle.stand = { Antwort(403, emptyMap(), "") }
        assertThrows(Stoerung::class.java) { abrufen(Zugang("zugang-1", "erneuern-1", 0)) }
    }

    @Test
    fun probenSindNurBeiPassendemFehlerBestanden() {
        val ohne = Anmeldung.PROBE_OHNE
        val falsch = Anmeldung.PROBE_FALSCH
        for (text in listOf(Anmeldung.probeAnmeldeseite(ohne, "invalid_request"), Anmeldung.probeEinloesen(ohne, "invalid_request"),
            Anmeldung.probeEinloesen(falsch, "invalid_grant"), Anmeldung.probeRueckleitung("invalid_redirect_uri"))) {
            assertTrue(text, text.startsWith("Wie gewünscht abgelehnt"))
        }
        for (text in listOf(Anmeldung.probeAnmeldeseite(ohne, "access_denied"), Anmeldung.probeAnmeldeseite(ohne, "server_error"),
            Anmeldung.probeAnmeldeseite(ohne, ""), Anmeldung.probeAnmeldeseite(falsch, "invalid_request"),
            Anmeldung.probeEinloesen(falsch, "invalid_client"), Anmeldung.probeEinloesen(ohne, "access_denied"),
            Anmeldung.probeRueckleitung("ohne Angabe"))) {
            assertTrue(text, text.startsWith("UNKLAR"))
        }
        gegenstelle.erneuern = { Antwort(400, emptyMap(), """{"error":"invalid_grant"}""") }
        assertEquals("invalid_grant", assertThrows(Abgelehnt::class.java) { anmeldung.einloesen(ziel, "app-1", "code", "falsch") }.art)
    }

    @Test
    fun andereBereicheSindNurBeiAblehnungOderAnmeldeseiteGesperrt() {
        fun ergebnis(status: Int, ort: String? = null): String {
            val antwort = Antwort(status, if (ort == null) emptyMap() else mapOf("location" to ort), "")
            return Anmeldung({ _, _, _, _ -> antwort }, meldungen::add).ausserhalb(HOST, "/api/tag", Zugang("zugang-1", null, 0))
        }
        for (text in listOf(ergebnis(401), ergebnis(403), ergebnis(302, "$TEAM/cdn-cgi/access/login"))) assertTrue(text, text.endsWith("gesperrt"))
        assertTrue(ergebnis(200).contains("AUFFÄLLIG"))
        for (text in listOf(ergebnis(502), ergebnis(530), ergebnis(404), ergebnis(302), ergebnis(302, "https://fremd.example/"))) {
            assertTrue(text, text.contains("UNKLAR"))
        }
    }

    @Test
    fun meldungenEnthaltenKeineSchluesselUndKeineAdresse() {
        anmeldung.entdecken(HOST)
        abrufen(Zugang("alt", "erneuern-1", 0))
        val text = meldungen.joinToString("\n")
        for (geheim in listOf("zugang-2", "erneuern-1", "erneuern-2", "example.org", "testfamilie")) assertFalse(geheim, text.contains(geheim))
    }

    @Test
    fun pfadDesAusstellersStehtNieImProtokoll() {
        gegenstelle.aussteller = "$TEAM/kennung-4711/person%40example.org"
        assertThrows(Stoerung::class.java) { anmeldung.entdecken(HOST) }
        assertTrue(gegenstelle.anfragen.any { it.second.endsWith("/oauth-authorization-server/kennung-4711/person%40example.org") })
        val text = meldungen.joinToString("\n")
        for (fremd in listOf("4711", "person", "example.org")) assertFalse(fremd, text.contains(fremd))
    }

    @Test
    fun abmeldenGiltAuchWennEineErneuerungNochLief() {
        var ablage = Stand.zugangSetzen(JSONObject().put("host", HOST), Zugang("zugang-1", "erneuern-1", 900), 0)
        val erneuerungLaeuft = CountDownLatch(1)
        val cloudflareAntwortet = CountDownLatch(1)
        val fertig = CountDownLatch(2)
        Arbeit.starten { // begonnen in der ersten Ansicht, die Android danach ersetzt
            val stand = JSONObject(ablage.toString())
            erneuerungLaeuft.countDown()
            cloudflareAntwortet.await(5, TimeUnit.SECONDS)
            ablage = Stand.zugangSetzen(stand, Zugang("zugang-2", "erneuern-2", 900), 0)
            fertig.countDown()
        }
        assertTrue(erneuerungLaeuft.await(5, TimeUnit.SECONDS))
        Arbeit.starten { // „Abmelden“ in der neuen Ansicht, bevor die Antwort da ist
            ablage = Stand.abgemeldet(ablage)
            fertig.countDown()
        }
        assertFalse(fertig.await(200, TimeUnit.MILLISECONDS)) // Abmelden überholt die Erneuerung nicht
        cloudflareAntwortet.countDown()
        assertTrue(fertig.await(5, TimeUnit.SECONDS))
        assertEquals(listOf("host"), ablage.keys().asSequence().toList())
    }
}
