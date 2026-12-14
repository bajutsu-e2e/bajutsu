#!/bin/bash
# Lint the Swift sources with SwiftLint (.swiftlint.yml) and swift-format (.swift-format), or with
# `--fix` rewrite what the two can correct on their own. Zero findings is the bar. `analyze` runs
# SwiftLint's analyzer rules, which read a compiler log and so need clean builds (minutes).
#
# Both tools need an Apple toolchain to match CI (swift-format ships inside Xcode), so a non-macOS
# host skips with a notice and .github/workflows/swift.yml runs it instead. On macOS a missing
# tool fails: a gate that passes by not running proves nothing.
set -euo pipefail

cd "$(dirname "$0")/.."
SWIFT_PATHS=(BajutsuKit Package.swift)

if [ "$(uname -s)" != "Darwin" ]; then
	echo "lint-swift: not macOS — skipping (the Swift workflow runs it)"
	exit 0
fi
command -v swiftlint >/dev/null 2>&1 || { echo "lint-swift: swiftlint not installed — run 'make lint-tools'" >&2; exit 1; }
xcrun --find swift-format >/dev/null 2>&1 || { echo "lint-swift: swift-format not found — install Xcode 16 or later" >&2; exit 1; }

swift_format() { xcrun swift-format "$@" --configuration .swift-format --recursive --parallel "${SWIFT_PATHS[@]}"; }

# Every compile configuration that reaches a different set of declarations: macOS with the tests,
# iOS for the UIKit code, and the Xcode project that alone compiles the runner.
analyze() {
	work="$(mktemp -d)"
	trap 'rm -rf "$work"' EXIT
	# $(inherited) is xcodebuild's own syntax, so the shell must not expand it.
	# shellcheck disable=SC2016
	local channel='OTHER_SWIFT_FLAGS=$(inherited) -DBAJUTSU_ENABLE_CONTROL_CHANNEL'
	local ios='generic/platform=iOS Simulator'
	build "$work/macos.log" clean build-for-testing -scheme BajutsuKit-Package \
		-destination 'platform=macOS' -derivedDataPath "$work/macos" "$channel"
	build "$work/ios.log" clean build -scheme BajutsuKit -destination "$ios" \
		-derivedDataPath "$work/ios" "$channel"
	(cd BajutsuKit/Runner && xcodegen generate --quiet)
	build "$work/runner.log" clean build-for-testing -project BajutsuKit/Runner/BajutsuRunner.xcodeproj \
		-scheme BajutsuRunner -destination "$ios" -derivedDataPath "$work/runner"
	local status=0 log
	for log in "$work"/*.log; do
		swiftlint analyze --strict --quiet --compiler-log-path "$log" || status=1
	done
	return "$status"
}
build() {
	local log=$1
	shift
	xcodebuild "$@" -skipPackagePluginValidation >"$log" 2>&1 || { tail -n 50 "$log" >&2; return 1; }
}

if [ "${1:-}" = "analyze" ]; then
	command -v xcodegen >/dev/null 2>&1 || { echo "lint-swift: xcodegen not installed — run 'make deps'" >&2; exit 1; }
	analyze
	exit
fi

if [ "${1:-}" = "--fix" ]; then
	swiftlint lint --fix --quiet
	# Last, so the layout SwiftLint's corrections leave behind is swift-format's.
	swift_format format --in-place
	exit 0
fi

# Both run before either fails, so one pass reports every finding.
status=0
swiftlint lint --strict --quiet || status=1
swift_format lint --strict || status=1
exit "$status"
