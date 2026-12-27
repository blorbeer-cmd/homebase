package versuch.homebase

import org.json.JSONObject

/**
 * Gespeicherter Stand der App. Adresse, Ziel, Kennung und Schlüssel des Zugangs gehören zusammen und wechseln nur gemeinsam nach einer
 * abgeschlossenen Anmeldung. Bis dahin steht eine neue Anmeldung ausschließlich unter „offen“: Nach einem Abbruch im Browser gilt der
 * bisherige Zugang weiter, und sein Schlüssel geht nur an die Adresse, für die er ausgestellt ist.
 */
object Stand {
    fun anmeldungBeginnen(stand: JSONObject, offen: JSONObject): JSONObject = stand.put("offen", offen)

    fun anmeldungAbschliessen(stand: JSONObject, offen: JSONObject, zugang: Zugang, jetzt: Long): JSONObject {
        for (feld in listOf("host", "kennung", "ziel")) stand.put(feld, offen.get(feld))
        return zugangSetzen(stand.put("angemeldet", jetzt), zugang, jetzt)
    }

    fun zugangSetzen(stand: JSONObject, zugang: Zugang, jetzt: Long): JSONObject = stand.put("schluessel", zugang.schluessel)
        .put("erneuern", zugang.erneuern).put("ablauf", jetzt + zugang.gueltigSekunden * 1000)

    /** Vorschlag für das Eingabefeld: Adresse des Zugangs, sonst die der begonnenen Anmeldung. */
    fun adresse(stand: JSONObject): String =
        stand.optString("host").ifEmpty { stand.optJSONObject("offen")?.optString("host").orEmpty() }
}
