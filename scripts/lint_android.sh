#!/bin/bash
# Lint the Android Kotlin sources with ktlint (.editorconfig) and detekt (detekt.yml), or with
# `--fix` rewrite what ktlint can correct. Zero findings is the bar.
#
# Both tools are plain JVM jars that need no Android SDK. They are downloaded once into a cache,
# pinned by version and sha256: every rule is on, so a newer release would switch new rules on under
# an unrelated pull request. A host without Java skips with a notice unless CI is set, where a gate
# that passes by not running would prove nothing. Android Lint needs the SDK and a Gradle build, so
# `make lint-android-sdk` and .github/workflows/android-lint.yml run it instead.
set -euo pipefail

cd "$(dirname "$0")/.."

KTLINT_VERSION="1.8.0"
KTLINT_SHA256="369ad2b789f95a011f807e1fcb690ccef80bd7cd014fd139e73ae82dcc0baeab"
DETEKT_VERSION="1.23.8"
DETEKT_SHA256="3afe89a11120303c73c9bdda3d8fe558dd9070a6937d27819ddc04b275381245"
ANDROID_DIRS=(BajutsuAndroid BajutsuAndroidUIAutomatorServer IdentifierTool)

if ! command -v java >/dev/null 2>&1 || ! java -version >/dev/null 2>&1; then
	if [ -n "${CI:-}" ]; then
		echo "lint-android: java not found" >&2
		exit 1
	fi
	echo "lint-android: no Java — skipping (CI runs it)"
	exit 0
fi

cache="${BAJUTSU_TOOL_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/bajutsu}"
maven="https://repo1.maven.org/maven2"

sha256() {
	if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1
}

# fetch <url> <sha256> <jar>: download once, and never keep a file that fails the checksum.
fetch() {
	[ -f "$3" ] && [ "$(sha256 "$3")" = "$2" ] && return 0
	mkdir -p "$cache"
	local part="$3.part.$$"
	curl -fsSL --retry 4 --retry-all-errors --retry-delay 5 -o "$part" "$1"
	if [ "$(sha256 "$part")" != "$2" ]; then
		rm -f "$part"
		echo "lint-android: checksum mismatch for $1" >&2
		return 1
	fi
	mv "$part" "$3"
}

ktlint_jar="$cache/ktlint-$KTLINT_VERSION.jar"
detekt_jar="$cache/detekt-$DETEKT_VERSION.jar"
fetch "$maven/com/pinterest/ktlint/ktlint-cli/$KTLINT_VERSION/ktlint-cli-$KTLINT_VERSION-all.jar" \
	"$KTLINT_SHA256" "$ktlint_jar"

patterns=()
for dir in "${ANDROID_DIRS[@]}"; do
	patterns+=("$dir/**/*.{kt,kts}")
done
patterns+=('!**/build/**')

if [ "${1:-}" = "--fix" ]; then
	java -jar "$ktlint_jar" --format "${patterns[@]}"
	exit
fi

fetch "$maven/io/gitlab/arturbosch/detekt/detekt-cli/$DETEKT_VERSION/detekt-cli-$DETEKT_VERSION-all.jar" \
	"$DETEKT_SHA256" "$detekt_jar"

# Both run before either fails, so one pass reports every finding.
status=0
java -jar "$ktlint_jar" "${patterns[@]}" || status=1
java -jar "$detekt_jar" --all-rules --config detekt.yml --excludes '**/build/**' \
	--input "$(IFS=,; echo "${ANDROID_DIRS[*]}")" || status=1
exit "$status"
