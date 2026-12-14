#!/bin/bash
# Install the gate tools that uv cannot provide: gitleaks and actionlint, plus SwiftLint on macOS.
#
# `make lint-secrets` and `make lint-actions` fail when either is missing, so a fresh machine, a
# worktree, or a cloud session needs this once. It is idempotent and installs only what is absent.
#
#   macOS  -> Homebrew (the Brewfile pins nothing; CI pins its own release)
#   Linux  -> the same pinned release CI installs, checked against the same sha256 (x86_64), or
#             the matching arm64 release (aarch64)
#
# The x86_64 pins mirror .github/workflows/ci.yml; tests/test_install_lint_tools.py fails when the
# two drift apart, so bump both places together.
set -euo pipefail

GITLEAKS_VERSION="8.30.1"
GITLEAKS_SHA256_X64="551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"
GITLEAKS_SHA256_ARM64="e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080"
ACTIONLINT_VERSION="1.7.12"
ACTIONLINT_INSTALLER_SHA="914e7df21a07ef503a81201c76d2b11c789d3fca"
ACTIONLINT_SHA256_X64="c872d6db8c6bf83a8eaa704fc93999f027d55dffbc63b8a6abdccb47df5f4cd4"
ACTIONLINT_SHA256_ARM64="ac0323433c2853ec3fb978c611430c5b3dc5d43c58d1a1ec031b00ab572beb60"

log() { echo "[install-lint-tools] $*" >&2; }
have() { command -v "$1" >/dev/null 2>&1; }
# /usr/local/bin needs root on most Linux hosts; fall back to a user-writable dir. LINT_TOOLS_DIR
# overrides both, which the tests use to keep a fake install out of the real system.
dest_dir() {
	if [ -n "${LINT_TOOLS_DIR:-}" ]; then
		mkdir -p "$LINT_TOOLS_DIR"
		echo "$LINT_TOOLS_DIR"
	elif [ -w /usr/local/bin ]; then
		echo /usr/local/bin
	elif have sudo && sudo -n true 2>/dev/null; then
		echo /usr/local/bin
	else
		mkdir -p "$HOME/.local/bin"
		echo "$HOME/.local/bin"
	fi
}
place() { # place <file> <dir>
	if [ -w "$2" ]; then mv "$1" "$2/$(basename "$1")"; else sudo mv "$1" "$2/$(basename "$1")"; fi
}
retry_curl() { curl -fsSL --retry 4 --retry-all-errors --retry-delay 5 "$@"; }

install_macos() {
	have brew || { log "Homebrew is absent; install it from https://brew.sh, then rerun"; exit 1; }
	have gitleaks || brew install gitleaks
	have actionlint || brew install actionlint
	have swiftlint || brew install swiftlint
}

install_linux() {
	local gl_arch gl_sha al_sha
	case "$(uname -m)" in
	x86_64 | amd64)
		gl_arch="x64"
		gl_sha="$GITLEAKS_SHA256_X64"
		al_sha="$ACTIONLINT_SHA256_X64"
		;;
	aarch64 | arm64)
		gl_arch="arm64"
		gl_sha="$GITLEAKS_SHA256_ARM64"
		al_sha="$ACTIONLINT_SHA256_ARM64"
		;;
	*)
		log "no pinned release for Linux $(uname -m); install gitleaks and actionlint by hand"
		exit 1
		;;
	esac
	local dir
	# Global, not `local`: the EXIT trap runs after this function has returned.
	tmp="$(mktemp -d)"
	trap 'rm -rf "$tmp"' EXIT
	dir="$(dest_dir)"

	if ! have gitleaks; then
		log "installing gitleaks $GITLEAKS_VERSION into $dir"
		retry_curl -o "$tmp/gitleaks.tar.gz" \
			"https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_linux_${gl_arch}.tar.gz"
		echo "$gl_sha  $tmp/gitleaks.tar.gz" | sha256sum -c - >&2
		tar -xzf "$tmp/gitleaks.tar.gz" -C "$tmp" gitleaks
		place "$tmp/gitleaks" "$dir"
	fi

	if ! have actionlint; then
		log "installing actionlint $ACTIONLINT_VERSION into $dir"
		retry_curl -o "$tmp/download-actionlint.bash" \
			"https://raw.githubusercontent.com/rhysd/actionlint/${ACTIONLINT_INSTALLER_SHA}/scripts/download-actionlint.bash"
		(cd "$tmp" && bash download-actionlint.bash "$ACTIONLINT_VERSION" >&2)
		echo "$al_sha  $tmp/actionlint" | sha256sum -c - >&2
		place "$tmp/actionlint" "$dir"
	fi

	case ":$PATH:" in
	*":$dir:"*) ;;
	*)
		# The gate finds the tools through PATH. Reporting success here would send the developer
		# back to `make lint-tools` from a failing `make check`, re-downloading every time.
		log "installed into $dir, which is not on PATH — add it (export PATH=\"$dir:\$PATH\") and rerun"
		exit 1
		;;
	esac
}

# SwiftLint only on macOS: `make lint-swift` skips elsewhere.
if have gitleaks && have actionlint && { [ "$(uname -s)" != "Darwin" ] || have swiftlint; }; then
	log "lint tools already installed"
	exit 0
fi

case "$(uname -s)" in
Darwin) install_macos ;;
Linux) install_linux ;;
*) log "unsupported OS $(uname -s); install gitleaks and actionlint by hand"; exit 1 ;;
esac
log "done"
