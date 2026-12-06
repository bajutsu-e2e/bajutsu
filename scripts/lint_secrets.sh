#!/bin/bash
# Re-scan for a committed secret: this branch's commits locally, every tracked file in CI.
#
# `gitleaks dir .` walks the directory, not the repository: it ignores .gitignore, so on a working
# machine it also reads .venv/, SwiftPM and DerivedData checkouts, run artifacts, and every sibling
# worktree under .claude/worktrees/ — gigabytes that can never be committed, at ~1 CPU-second per
# MB across all cores, once per concurrent `make check`.
#
# Scope:
#   - CI (`CI` set) and `LINT_SECRETS_FULL=1`: every tracked file, in a copy that leaves out
#     whatever git does not track — the authoritative sweep.
#   - Otherwise: the diff of each commit in origin/main..HEAD. This is the content a push carries,
#     and unlike a final-state scan it also sees a secret added in one commit and removed in the
#     next, which stays in the pushed history. A merge commit is diffed against its first parent
#     (git log shows no patch for a merge otherwise), so a conflict resolution is scanned, and a
#     merge of origin/main re-scans what it brings in. Uncommitted changes are not scanned: the pre-commit
#     hook covers them when they are committed, and a push carries only commits.
#   - A change to .gitleaks.toml widens a local run to every tracked file, because new or removed
#     rules and allowlists can change the verdict on files nobody touched.
#
# Skips with a notice when gitleaks is not installed (CI installs it), like lint-actions.
set -euo pipefail

if ! command -v gitleaks >/dev/null 2>&1; then
	echo "lint-secrets: gitleaks not installed — skipping (CI enforces it); see docs/ai-development.md"
	exit 0
fi

# git exports its own location into hooks; this runs from `make check` inside the pre-push hook.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_COMMON_DIR
root=$(git rev-parse --show-toplevel)
cd "$root"
config="$root/.gitleaks.toml"

# Locally: lowest priority and two threads, so a scan never starves a build, a simulator, or the
# other sessions' own gates (it runs once either way, only for longer). CI owns its runner.
scan() {
	if [ -n "${CI:-}" ]; then
		gitleaks "$@" --no-banner --redact --config "$config"
	else
		GOMAXPROCS=2 nice -n 10 gitleaks "$@" --no-banner --redact --config "$config"
	fi
}

sweep() {
	local tree
	# Global, not `local`: the EXIT trap runs after this function returns, and `set -u` would turn
	# an unset `work` into an error. The trap also covers Ctrl-C and a failing `tar` under `set -e`.
	work=$(mktemp -d "${TMPDIR:-/tmp}/lint-secrets.XXXXXX")
	trap 'rm -rf "$work"' EXIT
	tree="$work/tree"
	mkdir "$tree"
	# A tracked file deleted in the working tree is still listed; tar would fail on it.
	git ls-files -z | while IFS= read -r -d '' f; do
		if [ -e "$f" ] || [ -L "$f" ]; then printf '%s\0' "$f"; fi
	done >"$work/files"
	tar -cf - --null -T "$work/files" | tar -xf - -C "$tree"
	echo "lint-secrets: scanning $1"
	(cd "$tree" && scan dir .)
}

if [ -n "${CI:-}" ] || [ "${LINT_SECRETS_FULL:-}" = 1 ]; then
	sweep "every tracked file"
elif ! git rev-parse --verify --quiet origin/main >/dev/null; then
	sweep "every tracked file (no origin/main to diff against)"
elif git diff --name-only origin/main...HEAD -- .gitleaks.toml | grep -q .; then
	sweep "every tracked file (.gitleaks.toml changed)"
elif [ -z "$(git rev-list -1 origin/main..HEAD)" ]; then
	echo "lint-secrets: no commits ahead of origin/main — nothing to scan"
else
	echo "lint-secrets: scanning the commits in origin/main..HEAD"
	scan git . --log-opts="--diff-merges=first-parent origin/main..HEAD"
fi
