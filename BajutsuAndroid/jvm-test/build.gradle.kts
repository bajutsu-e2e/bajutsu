plugins {
    // The showcase Android build's Kotlin version, so both compile BajutsuNet alike.
    id("org.jetbrains.kotlin.jvm") version "2.0.20"
}

sourceSets {
    main {
        kotlin.srcDir("../src/main/java")
        kotlin.include("android/util/Log.kt", "dev/bajutsu/android/BajutsuNet.kt", "dev/bajutsu/android/PushIdStore.kt")
    }
}

dependencies {
    // The versions ../build.gradle.kts compiles against.
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("com.squareup.okio:okio:3.9.0")
    implementation("org.json:json:20240303")
    testImplementation("com.squareup.okhttp3:mockwebserver:4.12.0")
    testImplementation(kotlin("test-junit"))
}

tasks.test {
    testLogging { events("passed", "failed", "skipped") }
}
