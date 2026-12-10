#!/bin/bash
# SessionStart hook for Claude Code.
#
# Three independent jobs:
#   1. Ensure the official `pr-review-toolkit` plugin is installed. The implement-be skill's step-6
#      review pass launches its agents.
#   2. Wire the git hooks and sync the venv, the in-repo half of the `make setup` that AGENTS.md
#      requires at session start, so local, worktree, and web sessions all start from the same
#      state. The other half, the `--no-verify` shell guard, edits the user's shell rc outside the
#      repository, so it stays with the explicit `make setup` the contributor runs.
#   3. Install gitleaks and actionlint when absent. This one does touch state outside the
#      repository (a binary in /usr/local/bin or ~/.local/bin, or a `brew install`), which the
#      gate needs and a cloud session starts without. It installs tools only and never edits a rc.
#
# This hook must never abort a session: every step is best-effort, and project-dir discovery skips
# cleanly when it can't be determined. Progress goes to stderr to keep the agent's context (stdout)
# clean.
set -euo pipefail

log() { echo "[session-start] $*" >&2; }

# 1. `enabledPlugins` in .claude/settings.json only enables an already-installed plugin; it does not
#    install a missing one (anthropics/claude-code#23737), so a fresh clone needs this. Idempotent.
if command -v claude >/dev/null 2>&1; then
  log "ensuring pr-review-toolkit@claude-plugins-official is installed"
  claude plugin install pr-review-toolkit@claude-plugins-official </dev/null >&2 \
    || log "pr-review-toolkit install skipped (non-fatal)"
fi

# 2. Resolve the project dir non-fatally; skip the bootstrap if it can't be determined or entered,
#    rather than letting `set -e` abort the hook (and the session).
project_dir="${CLAUDE_PROJECT_DIR:-}"
if [ -z "$project_dir" ]; then
  project_dir="$(git rev-parse --show-toplevel 2>/dev/null || true)"
fi
if [ -z "$project_dir" ] || ! cd "$project_dir" 2>/dev/null; then
  log "project dir unavailable — skipping hooks and venv sync"
  exit 0
fi

# Both are idempotent: `make hooks` rewrites a few config values, and `uv sync` is a no-op once the
# venv matches the lockfile.
log "make hooks && uv sync --group dev"
make hooks >&2 || log "make hooks failed (non-fatal) — run 'make setup' by hand before editing"
uv sync --group dev >&2 || log "uv sync failed (non-fatal) — run 'make setup' by hand before editing"

# gitleaks and actionlint are not uv-installable and the gate fails without them, so a fresh cloud
# session or worktree installs them here. Best-effort: a failure surfaces again at `make check`.
./scripts/install-lint-tools.sh >&2 || log "install-lint-tools failed (non-fatal) — run 'make lint-tools' by hand"

log "ready — run 'make check' before calling a change done"
