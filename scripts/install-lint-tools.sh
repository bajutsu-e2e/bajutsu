#!/bin/bash
# Install the two gate tools that uv cannot provide: gitleaks and actionlint.
#
# `make lint-secrets` and `make lint-actions` fail when either is missing, so a fresh machine, a
# worktree, or a cloud session needs this once. It is idempotent and installs only what is absent.
#
#   macOS  -> Homebrew (the Brewfile pins nothing; CI pins its own release)
#   Linux  -> the same pinned release CI installs, checked against the same sha256
#
# The pins mirror .github/workflows/ci.yml. Bump both places together.
set -euo pipefail

GITLEAKS_VERSION="8.30.1"
GITLEAKS_SHA256="551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"
ACTIONLINT_VERSION="1.7.12"
ACTIONLINT_INSTALLER_SHA="914e7df21a07ef503a81201c76d2b11c789d3fca"
ACTIONLINT_SHA256="c872d6db8c6bf83a8eaa704fc93999f027d55dffbc63b8a6abdccb47df5f4cd4"

log() { echo "[install-lint-tools] $*" >&2; }
have() { command -v "$1" >/dev/null 2>&1; }
# /usr/local/bin needs root on most Linux hosts; fall back to a user-writable dir on PATH.
dest_dir() {
	if [ -w /usr/local/bin ]; then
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
}

install_linux() {
	local arch
	arch="$(uname -m)"
	if [ "$arch" != "x86_64" ]; then
		log "no pinned release for Linux $arch; install gitleaks and actionlint by hand"
		exit 1
	fi
	local tmp dir
	tmp="$(mktemp -d)"
	trap 'rm -rf "$tmp"' EXIT
	dir="$(dest_dir)"

	if ! have gitleaks; then
		log "installing gitleaks $GITLEAKS_VERSION into $dir"
		retry_curl -o "$tmp/gitleaks.tar.gz" \
			"https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz"
		echo "$GITLEAKS_SHA256  $tmp/gitleaks.tar.gz" | sha256sum -c - >&2
		tar -xzf "$tmp/gitleaks.tar.gz" -C "$tmp" gitleaks
		place "$tmp/gitleaks" "$dir"
	fi

	if ! have actionlint; then
		log "installing actionlint $ACTIONLINT_VERSION into $dir"
		retry_curl -o "$tmp/download-actionlint.bash" \
			"https://raw.githubusercontent.com/rhysd/actionlint/${ACTIONLINT_INSTALLER_SHA}/scripts/download-actionlint.bash"
		(cd "$tmp" && bash download-actionlint.bash "$ACTIONLINT_VERSION" >&2)
		echo "$ACTIONLINT_SHA256  $tmp/actionlint" | sha256sum -c - >&2
		place "$tmp/actionlint" "$dir"
	fi

	case ":$PATH:" in
	*":$dir:"*) ;;
	*) log "add $dir to PATH so the gate finds the tools" ;;
	esac
}

if have gitleaks && have actionlint; then
	log "gitleaks and actionlint already installed"
	exit 0
fi

case "$(uname -s)" in
Darwin) install_macos ;;
Linux) install_linux ;;
*) log "unsupported OS $(uname -s); install gitleaks and actionlint by hand"; exit 1 ;;
esac
log "done"
