// The resident server ships as an androidTest instrumentation: `am instrument -w` keeps a blocking
// @Test alive, and that live UiAutomation session is exactly what answers reads cheaply (no
// per-invocation startup, unlike `uiautomator dump`). The main sourceset carries the host app that
// instrumentation needs a target package for, which has no UI of its own, plus the logic of the
// server that touches no device API, so the JVM tests can reach it.
plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "dev.bajutsu.android.server"
    compileSdk = 35

    defaultConfig {
        applicationId = "dev.bajutsu.android.server"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "1.0"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    lint {
        // Every check on and warnings fatal (BE-0595). Switched-off checks and their reasons: lint.xml.
        checkAllWarnings = true
        warningsAsErrors = true
        checkTestSources = true
        lintConfig = file("../../lint.xml")
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    // The whole server is androidx.test + UI Automator over a raw socket — no HTTP or JSON library,
    // so the instrumentation APK stays small and dependency-light.
    androidTestImplementation("androidx.test:runner:1.6.2")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
    androidTestImplementation("androidx.test.uiautomator:uiautomator:2.3.0")
    // The server's pure logic (src/main: settle, query parsing, replies) runs as plain JVM tests: no device.
    testImplementation("junit:junit:4.13.2")
}
