// Testversion für den Versuch der Anmeldung (ADR 0009, Schritt 1). Keine Pakete außer der Android-Plattform; Kotlin bringt das
// Android-Plugin seit Version 9 selbst mit.
plugins {
    id("com.android.application") version "9.2.0"
}

android {
    namespace = "versuch.homebase"
    compileSdk = 36

    defaultConfig {
        // Eigener Paketname nur für den Versuch: Der spätere Name darf vor der Registrierung bei Google nie auf ein Gerät.
        applicationId = "versuch.homebase.anmeldung"
        minSdk = 28
        targetSdk = 36
        versionCode = 1
        versionName = "versuch-1"
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20250517") // Android bringt org.json mit, in Tests am Rechner fehlt es
}
