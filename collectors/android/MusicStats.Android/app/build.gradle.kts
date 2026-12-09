plugins { id("com.android.application") }
android {
    namespace = "org.musicstats"
    compileSdk { version = release(36) { minorApiLevel = 1 } }
    defaultConfig {
        applicationId = "org.musicstats.local"
        minSdk = 26
        targetSdk = 36
        testInstrumentationRunner = "org.musicstats.JournalCheck"
        versionCode = 3
        versionName = "1.2"
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}
dependencies { testImplementation("junit:junit:4.13.2") }
