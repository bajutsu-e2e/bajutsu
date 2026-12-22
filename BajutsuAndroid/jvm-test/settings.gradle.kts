// Runs BajutsuNet on a plain JVM. The library itself is an Android module, but BajutsuNet touches the
// platform only through `Log` (stubbed here) and `org.json`, so no Android SDK is needed.
pluginManagement {
    repositories {
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositories {
        mavenCentral()
    }
}

rootProject.name = "bajutsu-android-jvm-test"
