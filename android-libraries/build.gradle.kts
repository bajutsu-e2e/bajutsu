// Plugin versions and the publishing setup both libraries share (BE-0486). AGP and Kotlin match
// demos/showcase/android, the toolchain the libraries are exercised against on device.
import com.vanniktech.maven.publish.AndroidSingleVariantLibrary
import com.vanniktech.maven.publish.MavenPublishBaseExtension

plugins {
    id("com.android.library") version "8.7.3" apply false
    id("org.jetbrains.kotlin.android") version "2.0.20" apply false
    // 0.35.0 and later need a newer Gradle than this build's wrapper provides.
    id("com.vanniktech.maven.publish.base") version "0.34.0" apply false
}

subprojects {
    apply(plugin = "com.vanniktech.maven.publish.base")

    plugins.withId("com.android.library") {
        extensions.configure<MavenPublishBaseExtension> {
            configure(
                AndroidSingleVariantLibrary(
                    variant = "release",
                    sourcesJar = true,
                    publishJavadocJar = true,
                ),
            )
            publishToMavenCentral()
            // Without a key, the pull-request check and a local publishToMavenLocal run unsigned.
            if (providers.gradleProperty("signingInMemoryKey").isPresent) {
                signAllPublications()
            }
            // Reads GROUP and VERSION_NAME from here, POM_* from each library's gradle.properties.
            pomFromGradleProperties()
            pom {
                url.set("https://github.com/bajutsu-e2e/bajutsu")
                licenses {
                    license {
                        name.set("Apache License, Version 2.0")
                        url.set("https://www.apache.org/licenses/LICENSE-2.0.txt")
                    }
                }
                developers {
                    developer {
                        id.set("bajutsu-e2e")
                        name.set("Bajutsu")
                        url.set("https://github.com/bajutsu-e2e")
                    }
                }
                scm {
                    url.set("https://github.com/bajutsu-e2e/bajutsu")
                    connection.set("scm:git:https://github.com/bajutsu-e2e/bajutsu.git")
                    developerConnection.set("scm:git:ssh://git@github.com/bajutsu-e2e/bajutsu.git")
                }
            }
        }
    }
}
