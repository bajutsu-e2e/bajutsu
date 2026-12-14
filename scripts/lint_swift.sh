#!/bin/bash
# Lint the Swift sources with SwiftLint (.swiftlint.yml) and swift-format (.swift-format), or with
# `--fix` rewrite what the two can correct on their own. Zero findings is the bar.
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
