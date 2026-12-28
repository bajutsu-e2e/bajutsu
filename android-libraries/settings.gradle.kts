// The Gradle build that publishes the two app-side Android libraries to Maven Central (BE-0486).
// Each library stays in its own top-level directory and is included by path, so the builds that
// consume them from source (the showcase, IdentifierTool/sample) never see the publishing plugin.
pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}

rootProject.name = "BajutsuAndroidLibraries"

// The project names are the published artifact ids, which the release tags also use.
include(":bajutsu-android")
project(":bajutsu-android").projectDir = file("../BajutsuAndroid")

include(":bajutsu-identifier-tool")
project(":bajutsu-identifier-tool").projectDir = file("../IdentifierTool")
