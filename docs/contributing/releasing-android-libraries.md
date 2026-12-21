# Releasing the Android libraries

Guide to publishing [`BajutsuAndroid`](../../BajutsuAndroid/) and
[`IdentifierTool`](../../IdentifierTool/) to Maven Central. A release tag drives the whole upload.
A maintainer sets up the accounts and secrets once.

## Libraries, tags, and versions

| Library | Coordinates | Tag |
|---|---|---|
| BajutsuAndroid | `io.github.bajutsu-e2e:bajutsu-android` | `bajutsu-android-v<major>.<minor>.<patch>` |
| IdentifierTool | `io.github.bajutsu-e2e:bajutsu-identifier-tool` | `bajutsu-identifier-tool-v<major>.<minor>.<patch>` |

- Each library has its own version. The first one is `0.1.0`.
- The tag is the only source of the version, so a release needs no version-bump commit. A local
  build is `0.0.0-SNAPSHOT`.
- Below `1.0.0`, a new minor version may break the API.
- Maven Central never deletes or overwrites a release. Fix a bad one with the next patch version.

## One-time manual setup

Each step needs account access that no workflow has.

1. Create a [Central Portal](https://central.sonatype.com/) account for the project, and request the
   `io.github.bajutsu-e2e` namespace. The portal issues a verification key. An owner of the
   `bajutsu-e2e` organization creates a temporary public repository named after that key, and
   deletes it once the portal marks the namespace verified.
2. Generate a GNU Privacy Guard (GPG) key pair for signing. Publish the public key to
   `keys.openpgp.org`.
3. Generate a Central Portal user token.
4. Create the GitHub environment `maven-central`. Restrict its deployment branches and tags to two
   tag patterns alone: `bajutsu-android-v*` and `bajutsu-identifier-tool-v*`.
5. Store these four secrets in that environment, not in the repository.

   | Secret | Value |
   |---|---|
   | `MAVEN_CENTRAL_USERNAME` | The user token's username |
   | `MAVEN_CENTRAL_PASSWORD` | The user token's password |
   | `SIGNING_IN_MEMORY_KEY` | The GPG private key, exported as ASCII-armored text |
   | `SIGNING_IN_MEMORY_KEY_PASSWORD` | The key's passphrase, which must not be empty |

6. Add a repository ruleset that restricts who may create, update, or delete tags matching the two
   patterns.

To rotate the key or the token, replace the matching secrets in the environment.

## Release a version

1. Pick a commit on `main`.
2. Tag it and push the tag:

   ```bash
   git tag bajutsu-android-v0.1.0 <commit>
   git push origin bajutsu-android-v0.1.0
   ```

3. Watch the `release` job of [`android-libraries.yml`](../../.github/workflows/android-libraries.yml).
   It validates the tag, signs and uploads the library, and creates a GitHub Release with the
   Android Archive (AAR) attached.
4. After the first release of a library, create an Android Studio project from the default template.
   Add the coordinates, and confirm it builds with `google()` and `mavenCentral()` alone.

The job refuses a tag whose version is not three numbers, or whose commit is not on `main`
([`android_release_tag.py`](../../scripts/android_release_tag.py)). When the upload succeeds but the
GitHub Release step fails, do not re-run the job, because the portal refuses a version twice. Create
the GitHub Release by hand for the same tag.

## Check the publications without releasing

A pull request that touches either library, or the publishing build in
[`android-libraries/`](../../android-libraries/), runs the `verify` job. It publishes unsigned to the
local Maven repository and checks each AAR, sources jar, Javadoc jar, and Project Object Model
(POM) file. The same build runs on a machine with JDK 17 and the Android SDK:

```bash
cd android-libraries && ./gradlew publishToMavenLocal
```
