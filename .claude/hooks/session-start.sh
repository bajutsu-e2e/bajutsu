#!/bin/bash
# SessionStart hook for Claude Code.
#
# Two independent jobs:
#   1. Ensure the official `pr-review-toolkit` plugin is installed. The implement-be skill's step-6
#      review pass launches its agents.
#   2. Run `make setup`, the bootstrap AGENTS.md requires at the start of every session, so local,
#      worktree, and web sessions all start from the same state (hooks wired, venv synced).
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
  log "project dir unavailable — skipping make setup"
  exit 0
fi

# Idempotent: `uv sync` is a no-op once the venv matches the lockfile.
log "make setup"
make setup >&2 || log "make setup failed (non-fatal) — run it by hand before editing"

log "ready — run 'make check' before calling a change done"
