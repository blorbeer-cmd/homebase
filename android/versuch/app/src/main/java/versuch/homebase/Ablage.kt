package versuch.homebase

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import org.json.JSONObject

/** Speichert Zugang und laufende Anmeldung verschlüsselt; der Schlüssel dazu verlässt den Schlüsselspeicher von Android nie. */
class Ablage(context: Context) {
    private val werte = context.getSharedPreferences("versuch", Context.MODE_PRIVATE)

    var stand: JSONObject
        get() = werte.getString("stand", null)?.let(::entschluesseln) ?: JSONObject()
        set(wert) = werte.edit().putString("stand", verschluesseln(wert.toString())).apply()

    var protokoll: String
        get() = werte.getString("protokoll", "").orEmpty()
        set(wert) = werte.edit().putString("protokoll", wert.takeLast(20_000)).apply()

    private fun schluessel(): SecretKey {
        val speicher = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (speicher.getKey(NAME, null) as? SecretKey)?.let { return it }
        val angaben = KeyGenParameterSpec.Builder(NAME, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .build()
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").apply { init(angaben) }.generateKey()
    }

    private fun verschluesseln(text: String): String {
        val c = Cipher.getInstance(VERFAHREN).apply { init(Cipher.ENCRYPT_MODE, schluessel()) }
        return Base64.encodeToString(c.iv + c.doFinal(text.toByteArray()), Base64.NO_WRAP)
    }

    /** Nicht lesbar (z. B. Schlüsselspeicher zurückgesetzt) heißt: nicht angemeldet. */
    private fun entschluesseln(text: String): JSONObject? = try {
        val roh = Base64.decode(text, Base64.NO_WRAP)
        val c = Cipher.getInstance(VERFAHREN).apply { init(Cipher.DECRYPT_MODE, schluessel(), GCMParameterSpec(128, roh, 0, 12)) }
        JSONObject(String(c.doFinal(roh, 12, roh.size - 12)))
    } catch (_: Exception) {
        null
    }

    private companion object {
        const val NAME = "homebase-versuch"
        const val VERFAHREN = "AES/GCM/NoPadding"
    }
}
