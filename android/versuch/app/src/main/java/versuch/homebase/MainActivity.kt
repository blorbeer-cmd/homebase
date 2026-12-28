package versuch.homebase

import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.text.InputType
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import java.lang.ref.WeakReference
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import org.json.JSONObject

/** Eine Seite mit den Schritten des Versuchs und einem Protokoll. Das Protokoll enthält keine Schlüssel und keine Adressen. */
class MainActivity : Activity() {
    private lateinit var ablage: Ablage
    private lateinit var adresse: EditText
    private lateinit var protokoll: TextView
    private val knoepfe = mutableListOf<Button>()
    private val anmeldung = Anmeldung(HttpNetz(), ::melden)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        ablage = Ablage(this)
        val rand = (16 * resources.displayMetrics.density).toInt()
        val spalte = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(rand, rand, rand, rand)
        }
        spalte.addView(TextView(this).apply { text = "Versuch der Anmeldung. Nur erfundene Daten." })
        adresse = EditText(this).apply {
            hint = "Testadresse, z. B. homebase-test.example.org"
            contentDescription = "Testadresse"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            isSingleLine = true
            setText(Stand.adresse(ablage.stand))
        }
        spalte.addView(adresse)
        fun knopf(text: String, aktion: () -> Unit) {
            val knopf = Button(this).apply {
                this.text = text
                isAllCaps = false
                setOnClickListener { starten(aktion) }
            }
            knoepfe += knopf
            spalte.addView(knopf)
        }
        knopf("1. Anmelden") { anmelden(PROBE_KEINE) }
        knopf("2. Stand abrufen") { abrufen() }
        knopf("3. Zugang jetzt erneuern") { erneuern() }
        knopf("4. Andere Bereiche prüfen") { ausserhalb() }
        knopf("5. Probe: fremde Rückleitung") { fremdeRueckleitung() }
        knopf("6. Probe: Anmelden ohne PKCE") { anmelden(PROBE_OHNE) }
        knopf("7. Probe: falscher PKCE-Wert") { anmelden(PROBE_FALSCH) }
        knopf("Abmelden (nur auf diesem Gerät)") { abmelden() }
        spalte.addView(Button(this).apply {
            text = "Protokoll teilen"
            isAllCaps = false
            setOnClickListener { teilen() }
        })
        protokoll = TextView(this).apply {
            setTextIsSelectable(true)
            text = ablage.protokoll
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        }
        spalte.addView(protokoll)
        setContentView(ScrollView(this).apply {
            fitsSystemWindows = true
            addView(spalte)
        })
        sichtbar = WeakReference(this)
        aktiv(schritte == 0)
        if (savedInstanceState == null) rueckleitung(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        rueckleitung(intent)
    }

    // --- Schritte (laufen nacheinander außerhalb der Oberfläche) ---

    private fun anmelden(probe: String) {
        val host = host() ?: return melden("Bitte zuerst die Testadresse eingeben, ohne Pfad.")
        val ziel = anmeldung.entdecken(host)
        val kennung = anmeldung.registrieren(ziel)
        melden("App bei Cloudflare registriert: ja")
        val geheimnis = Pkce.zufallswert()
        val zustand = Pkce.zufallswert()
        val offen = JSONObject().put("host", host).put("kennung", kennung).put("ziel", zielSchreiben(ziel))
            .put("geheimnis", geheimnis).put("zustand", zustand).put("probe", probe)
        ablage.stand = Stand.anmeldungBeginnen(ablage.stand, offen)
        val pruefwert = if (probe == PROBE_OHNE) null else Pkce.pruefwert(geheimnis)
        val seite = Uri.parse(anmeldung.anmeldeseite(ziel, kennung, zustand, pruefwert))
        melden("Öffne die Anmeldung im Browser${if (probe == PROBE_KEINE) "" else " ($probe)"}")
        runOnUiThread {
            try {
                startActivity(Intent(Intent.ACTION_VIEW, seite).addCategory(Intent.CATEGORY_BROWSABLE))
            } catch (_: ActivityNotFoundException) {
                melden("Kein Browser gefunden.")
            }
        }
    }

    private fun rueckleitung(intent: Intent?) {
        val daten = intent?.data ?: return
        if (daten.scheme != "homebase-versuch" || daten.host != "anmeldung") return
        intent.data = null // dieselbe Rückleitung nicht zweimal einlösen
        starten {
            val stand = ablage.stand
            val offen = stand.optJSONObject("offen")
            if (offen == null || daten.getQueryParameter("state") != offen.getString("zustand")) {
                return@starten melden("Rückleitung gehört zu keiner offenen Anmeldung und wird ignoriert.")
            }
            stand.remove("offen")
            ablage.stand = stand // jede Anmeldung lässt sich nur einmal abschließen
            val probe = offen.getString("probe")
            val code = daten.getQueryParameter("code")
            if (code == null) {
                val art = daten.getQueryParameter("error").orEmpty().filter { it in 'a'..'z' || it == '_' }.take(40)
                return@starten melden("Cloudflare meldet beim Anmelden: ${art.ifEmpty { "Fehler ohne Angabe" }}" +
                    if (probe != PROBE_KEINE) ". ${Anmeldung.probeAnmeldeseite(probe, art)}" else "")
            }
            melden("Zurück in der App: ja")
            val ziel = zielLesen(offen.getJSONObject("ziel"))
            val geheimnis = when (probe) {
                PROBE_OHNE -> null
                PROBE_FALSCH -> Pkce.zufallswert()
                else -> offen.getString("geheimnis")
            }
            if (probe != PROBE_KEINE) {
                try {
                    anmeldung.einloesen(ziel, offen.getString("kennung"), code, geheimnis)
                    melden("AUFFÄLLIG: Cloudflare gibt trotzdem einen Zugang heraus ($probe). Er wird verworfen.")
                } catch (fehler: Abgelehnt) {
                    melden("${Anmeldung.probeEinloesen(probe, fehler.art)} ${fehler.message}")
                }
                return@starten
            }
            val zugang = anmeldung.einloesen(ziel, offen.getString("kennung"), code, geheimnis)
            ablage.stand = Stand.anmeldungAbschliessen(stand, offen, zugang, System.currentTimeMillis())
            angemeldetMelden(anmeldung.pruefen(offen.getString("host"), zugang), stand)
        }
    }

    private fun abrufen() {
        val stand = ablage.stand
        val zugang = zugangLesen(stand) ?: return melden("Nicht angemeldet.")
        val abgelaufen = System.currentTimeMillis() >= stand.getLong("ablauf")
        if (abgelaufen) melden("Zugang ist abgelaufen, erneuere ihn zuerst")
        val antwort = anmeldung.abrufen(stand.getString("host"), zielLesen(stand.getJSONObject("ziel")), stand.getString("kennung"),
            zugang, abgelaufen) { zugangSchreiben(stand, it) }
        angemeldetMelden(antwort, stand)
    }

    private fun angemeldetMelden(antwort: JSONObject, stand: JSONObject) {
        val dauer = antwort.optLong("gueltig_bis") - antwort.optLong("ausgestellt")
        melden("homebase antwortet: angemeldet als ${antwort.optString("person")}, Nachweis gilt $dauer Sekunden. ${seit(stand)}")
    }

    private fun erneuern() {
        val stand = ablage.stand
        val schluessel = zugangLesen(stand)?.erneuern ?: return melden("Kein Schlüssel zum Erneuern vorhanden.")
        anmeldung.erneuernUndPruefen(stand.getString("host"), zielLesen(stand.getJSONObject("ziel")), stand.getString("kennung"),
            schluessel) { zugangSchreiben(stand, it) }
        melden("Erneuern klappt, homebase antwortet mit dem neuen Zugang. ${seit(stand)}")
    }

    private fun ausserhalb() {
        if (zugangLesen(ablage.stand) == null) return melden("Nicht angemeldet.")
        abrufen() // nur ein gültiger Zugang belegt etwas: erneuert ihn bei Bedarf und bricht sonst hier ab
        val stand = ablage.stand
        val zugang = zugangLesen(stand) ?: return
        for (pfad in listOf("/api/tag", "/api/sitzung", "/")) {
            melden("$pfad mit dem Zugang der App: ${anmeldung.ausserhalb(stand.getString("host"), pfad, zugang)}")
        }
    }

    private fun fremdeRueckleitung() {
        val host = host() ?: return melden("Bitte zuerst die Testadresse eingeben, ohne Pfad.")
        val ziel = anmeldung.entdecken(host)
        anmeldung.registrieren(ziel) // Gegenprobe: Mit der eigenen Rückleitung klappt es, sonst sagt eine Ablehnung nichts aus
        melden("Eigene Rückleitung wird angenommen: ja")
        for (fremd in listOf("https://example.org/fremd", "homebase-fremd://anmeldung", "http://127.0.0.1:8765/fremd", "http://localhost:8765/fremd")) {
            try {
                anmeldung.registrieren(ziel, fremd)
                melden("AUFFÄLLIG: $fremd wird angenommen")
            } catch (fehler: Abgelehnt) {
                melden("$fremd: ${Anmeldung.probeRueckleitung(fehler.art)} ${fehler.message}")
            }
        }
    }

    private fun abmelden() {
        ablage.stand = Stand.abgemeldet(ablage.stand)
        melden("Abgemeldet, Schlüssel auf diesem Gerät gelöscht.")
    }

    // --- Hilfen ---

    private fun starten(aktion: () -> Unit) {
        schritte++
        aktiv(false)
        Arbeit.starten {
            try {
                aktion()
            } catch (fehler: Abgelehnt) {
                // Der Versuch behält die Schlüssel absichtlich: Nur so lässt sich prüfen, ob sie nach einer Sperre wieder gelten.
                melden("ABGELEHNT: ${fehler.message}. Die richtige App würde den Stand jetzt löschen.")
            } catch (fehler: Stoerung) {
                melden("STÖRUNG: ${fehler.message}. Anmeldung bleibt erhalten.")
            } catch (fehler: Exception) {
                melden("Unerwarteter Fehler in der App: ${fehler.javaClass.simpleName}")
            } finally {
                runOnUiThread {
                    schritte--
                    aktuelle().aktiv(schritte == 0)
                }
            }
        }
    }

    private fun aktiv(an: Boolean) = knoepfe.forEach { it.isEnabled = an }

    private fun host(): String? = Anmeldung.adressePruefen(adresse.text.toString())

    private fun melden(text: String) {
        val zeit = SimpleDateFormat("EE dd.MM. HH:mm:ss", Locale.GERMANY).format(Date())
        runOnUiThread {
            ablage.protokoll += "$zeit  $text\n"
            aktuelle().protokoll.text = ablage.protokoll
        }
    }

    /** Die Ansicht auf dem Bildschirm: Ein Schritt kann in einer Ansicht begonnen haben, die Android inzwischen ersetzt hat. */
    private fun aktuelle(): MainActivity = sichtbar.get() ?: this

    private fun teilen() = startActivity(Intent.createChooser(
        Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, ablage.protokoll), "Protokoll teilen"))

    private fun seit(stand: JSONObject): String {
        val minuten = (System.currentTimeMillis() - stand.optLong("angemeldet")) / 60_000
        return "Letzte Anmeldung vor ${minuten / 60} Stunden ${minuten % 60} Minuten."
    }

    private fun zielSchreiben(z: Ziel) = JSONObject().put("anmelden", z.anmelden).put("token", z.token)
        .put("registrieren", z.registrieren).put("ressource", z.ressource)

    private fun zielLesen(o: JSONObject) =
        Ziel(o.getString("anmelden"), o.getString("token"), o.getString("registrieren"), o.getString("ressource"))

    private fun zugangSchreiben(stand: JSONObject, z: Zugang) {
        ablage.stand = Stand.zugangSetzen(stand, z, System.currentTimeMillis())
    }

    private fun zugangLesen(stand: JSONObject): Zugang? = stand.optString("schluessel").ifEmpty { null }
        ?.let { Zugang(it, stand.optString("erneuern").ifEmpty { null }, 0) }

    private companion object {
        /** Zuletzt erstellte Ansicht und Zahl der laufenden und wartenden Schritte; beides nur in der Oberfläche benutzen. */
        var sichtbar = WeakReference<MainActivity>(null)
        var schritte = 0

        const val PROBE_KEINE = "keine"
        const val PROBE_OHNE = Anmeldung.PROBE_OHNE
        const val PROBE_FALSCH = Anmeldung.PROBE_FALSCH
    }
}
