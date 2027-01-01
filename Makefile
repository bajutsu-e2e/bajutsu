.PHONY: step-bench ios-reset-probe setup hooks git-guard-install install deps deps-check serve worktree preflight test lint lint-docstrings lint-imports format format-check lint-swift lint-swift-analyze lint-android lint-android-sdk typecheck typecheck-tests typecheck-ty \
        lock-check lint-tools lint-sh lint-actions lint-zizmor lint-js lint-roadmap lint-proposals lint-be-refs lint-source-paths lint-pr lint-secrets skills lint-skills lint-bagu \
        lint-docs lint-prose docs-reference \
        lint-coverage-floors coverage-floors coverage-floors-new lint-maestro-compat maestro-compat \
        check new-roadmap-item \
        roadmap-status roadmap-find ja-register-check roadmap-dashboard docs docs-serve docs-diagrams runner-bundle runner-source runner-archive-ios runner-archive-android

# One-command bootstrap for a fresh clone (cross-platform; the dev gate needs no
# Simulator). Installs the Python toolchain, wires the tracked git hooks, and best-effort
# installs the personal `git push --no-verify` guard (git-guard-install below) — so a fresh
# worktree is protected from the moment development starts, not from a separate step a session
# can forget to run under time pressure. `|| true`: this edits the caller's shell rc, a file
# `setup` doesn't otherwise touch, so a failure here (unwritable rc, unrecognized $SHELL) must
# never block the toolchain install that follows it. The same holds for the lint-tools install
# above it: enforcement lives in `check`, so a failed install here must not skip the guard.
setup: hooks
	uv sync --group dev
	@./scripts/install-lint-tools.sh || true
	@./scripts/install-no-verify-guard.sh || true

# Wire per-clone local git settings that clone/pull never carry over, so this self-heals
# existing clones too — `check` runs it before every gate, right when it matters. Idempotent:
#   - core.hooksPath    -> the tracked hooks dir (pre-push gate + commit-msg scope check, BE-0069;
#                          pre-commit/prepare-commit-msg/commit-msg secret scan, via .gitleaks.toml
#                          — a tracked file, so no local git-config registration is needed here)
#   - merge.uv-lock     -> regenerate uv.lock from pyproject.toml on conflict (BE-0043)
#   - merge.apm-generated -> regenerate apm.lock.yaml and .claude/skills/ from .apm/skills/ (BE-0390)
#   - rerere            -> replay a once-resolved conflict automatically (BE-0043)
# It also refuses to proceed when a per-worktree setting has been written to the shared config
# (issue #1803) — first, before anything else reads or writes this repository, because that
# misconfiguration silently redirects every git command in every worktree.
hooks:
	@./scripts/check_worktree_config.sh
	@[ -d .githooks ] && git config core.hooksPath .githooks && echo "hooks: core.hooksPath -> .githooks" || true
	@git config merge.uv-lock.name "regenerate uv.lock from pyproject.toml" \
	  && git config merge.uv-lock.driver "./scripts/merge-uv-lock.sh %A" \
	  && git config merge.apm-generated.name "regenerate APM's generated output from .apm/skills/" \
	  && git config merge.apm-generated.driver "./scripts/merge-apm-generated.sh %A %P" \
	  && git config rerere.enabled true \
	  && echo "hooks: uv.lock + apm generated-output merge drivers + rerere wired"

# Personal safeguard against `git push --no-verify`. `setup` above already runs this
# automatically (best-effort) on a fresh checkout; this target exists to (re)run it standalone —
# on a clone set up before this existed, after deleting the installed block, or with a
# non-default rc file via BAJUTSU_GUARD_RC_FILE. It edits the caller's shell rc, a file `hooks`
# never touches, because `--no-verify` skips every git hook unconditionally and git refuses to
# let a config alias override an existing subcommand name — a personal `git()` shell function is
# the only thing left that can see the flag before git acts on it. Scoped to repos carrying
# .githooks/no-verify-guard-marker, so it never fires outside this one. See scripts/install-no-
# verify-guard.sh and docs/contributing/gate-and-ci.md for the full reasoning and limits.
git-guard-install:
	@./scripts/install-no-verify-guard.sh

# Config-aware one-command bootstrap (BE-0164): the base toolchain (`setup`) PLUS exactly the
# backend deps a project's config needs — not "every backend unconditionally", not "everything".
# Meant to run right after `git clone`, the same moment `make setup` does. Pass a config or a forced
# backend through ARGS, e.g. `make install ARGS="--config demos/showcase/showcase.config.yaml"`. With
# no config in cwd it installs nothing beyond the base (the dev gate needs no backend).
install: setup
	@./scripts/install.sh $(ARGS)

# Install the external tools an on-device iOS run needs (idempotent). Superseded by `make install`
# (config-aware); kept as the iOS-forced shortcut. The iOS backend (XCUITest) needs only Xcode's
# `xcodebuild` (a system tool, no pip extra); the Brewfile holds the sample-app build tool
# (xcodegen), which is not a bajutsu backend requirement.
deps:
	@./scripts/install.sh --backend ios
	@if command -v brew >/dev/null 2>&1; then \
	  brew bundle --file=Brewfile; \
	else \
	  echo "deps: Homebrew absent — skipping xcodegen (brew bundle); see https://brew.sh"; \
	fi

# Verify the required tools are on PATH without installing anything.
deps-check:
	@command -v xcodebuild >/dev/null 2>&1 && echo "xcodebuild (Xcode): ok" || echo "xcodebuild (Xcode): MISSING (install Xcode)"
	@command -v xcodegen >/dev/null 2>&1 && echo "xcodegen: ok" || echo "xcodegen: MISSING (make deps)"
	@command -v xcrun >/dev/null 2>&1 && echo "xcrun (Xcode): ok" || echo "xcrun (Xcode): MISSING (install Xcode)"

# Launch the web UI, installing the configured backend's deps on demand (see scripts/serve.sh). On
# macOS it also stages the bundled XCUITest Simulator runner (BE-0292) when a source checkout ships
# none, so XCUITest works out of the box; set BAJUTSU_SKIP_RUNNER_BUNDLE=1 to skip that.
# Pass flags through ARGS, e.g. `make serve ARGS="--port 8766"`.
serve:
	@./scripts/serve.sh $(ARGS)

# Create an isolated worktree + branch for a focused session, off the latest origin/main, and
# bootstrap it (the docs/contributing/git-workflow.md worktree recipe as one command, BE-0069 C). The
# `git fetch origin` is baked in so the "branched off a stale origin/main" foot-gun can't happen.
# Branch prefix defaults to `claude`; override for a human, e.g. PREFIX=<user>. Usage:
#   make worktree TOPIC=<topic> [PREFIX=<user>]
worktree:
	@./scripts/worktree.sh "$(TOPIC)"

# Run-it-early pre-push routine: fetch + rebase onto origin/main + run the gate, then print the
# "definition of done" reminder (BE-0069 C). Advisory and human-initiated — the pre-push hook
# already GATES `make check`; this is the do-it-early version, not a second hard gate or a hook.
preflight:
	@./scripts/preflight.sh

# Shell scripts the gate lints. The git hooks have no .sh suffix, so they're listed explicitly, as
# are the hook drop-ins under .bagu/hooks/.
SHELL_SCRIPTS := .githooks/pre-push .githooks/commit-msg .githooks/pre-commit .githooks/prepare-commit-msg .bagu/hooks/prepare-commit-msg.d/10-roadmap-refs.sh scripts/serve.sh scripts/install.sh scripts/worktree.sh scripts/preflight.sh scripts/worktree_cleanup.sh scripts/check_worktree_config.sh scripts/merge-uv-lock.sh scripts/merge-apm-generated.sh scripts/install-no-verify-guard.sh scripts/install-lint-tools.sh scripts/lint_secrets.sh scripts/lint_swift.sh scripts/lint_android.sh scripts/collect_android_diagnostics.sh scripts/android_pin_display_cutout.sh scripts/android_pool_e2e.sh scripts/gradle_retry_429.sh scripts/install_android_sdk_packages.sh scripts/repl_attach_e2e.sh scripts/windows_e2e.sh deploy/self-host/backup.sh deploy/self-host/restore.sh deploy/self-host/object-backup.sh .claude/hooks/session-start.sh demos/tour/demo.sh demos/serve-ui/scripts/start-inner-serve.sh demos/serve-ui/scripts/stop-inner-serve.sh .github/actions/reduce-simulator-services/apply.sh .github/actions/reduce-simulator-services/counts.sh

# Modules whose public surface has migrated to the Google-style docstring standard (BE-0065),
# enforced by `lint-docstrings`. This list GROWS module-by-module as more migrate; keep it the
# allowlist (not an ignore list) so an unmigrated module never accidentally falls under the gate.
DOCSTRING_PATHS := bajutsu/common/ai bajutsu/common/drivers/base bajutsu/common/drivers/actuation bajutsu/common/drivers/coordinate_tree.py bajutsu/common/drivers/fake bajutsu/common/drivers/xcuitest bajutsu/common/drivers/adb bajutsu/common/drivers/playwright bajutsu/common/drivers/xcuitest_live bajutsu/common/assertions bajutsu/common/evidence/network bajutsu/common/runner bajutsu/common/scenario bajutsu/mcp bajutsu/cli bajutsu/common/doctor bajutsu/analysis/audit bajutsu/analysis/coverage bajutsu/analysis/stats bajutsu/analysis/trace.py bajutsu/triage/heuristic bajutsu/common/report bajutsu/common/evidence/core bajutsu/common/evidence/intervals bajutsu/common/evidence/redaction.py bajutsu/common/config bajutsu/common/config_source bajutsu/codegen/xcuitest.py bajutsu/codegen/common bajutsu/codegen/playwright.py bajutsu/common/backends.py bajutsu/common/capability/capability_preflight.py bajutsu/common/provisioning/requirements bajutsu/common/provisioning/provision bajutsu/crawl/core bajutsu/crawl/serialize.py bajutsu/crawl/guide bajutsu/crawl/tabs bajutsu/common/agents/protocols bajutsu/common/agents/factory.py bajutsu/common/agents/claude bajutsu/common/agents/claude_backed.py bajutsu/common/agents/claude_triage bajutsu/common/agents/alerts bajutsu/common/agents/ai_config.py bajutsu/common/agents/anthropic_client.py bajutsu/record/loop.py bajutsu/common/screenshots.py bajutsu/common/evidence/visual.py bajutsu/common/drivers/web_network.py bajutsu/common/report/from_grouping.py

# An environment that exports PYTHONDONTWRITEBYTECODE=1 (some agent harnesses do) leaves no `.pyc`
# behind, so every xdist worker re-runs pytest's assertion rewriter over all of `tests/` and
# recompiles `bajutsu/` on each run: ~20-30s of pure overhead, and the 10 workers each pay it. CI and
# a plain terminal already cache bytecode; this makes the gate behave the same everywhere.
# Dropping the variable here is safe: caches are validated by source mtime and size, and
# `__pycache__/` is gitignored.
unexport PYTHONDONTWRITEBYTECODE

# Run the suite with a coverage floor — a regression that quietly drops coverage fails the gate.
# The floor itself is `fail_under` in pyproject.toml's [tool.coverage.report], not a flag here
# (BE-0385): pytest-cov adopts that key when `--cov-fail-under` is absent, so the gate, the drift
# advisory (`lint-pr`), and CI's job summary all read one declarative source.
# The JSON report is a gitignored side artifact two later steps read — `lint-coverage-floors` below,
# and CI's job summary (scripts/coverage_summary.py).
test:
	uv run pytest -q --cov=bajutsu --cov=.github/actions/post-evidence --cov-report=term-missing:skip-covered --cov-report=json:coverage.json

lint:
	uv run ruff check .

# BE-0065 phase 5: enforce the Google-style docstring standard on the migrated public surface
# ($(DOCSTRING_PATHS)). Scoped (not repo-wide) because the migration is phased — unmigrated modules
# keep their prose docstrings until their turn. D102/D105/D107 are excluded by design: D102 would
# force docstrings onto the compact `Driver`/`Collector` Protocol `: ...` stubs, and D105/D107
# (magic methods / __init__) are noise. The google convention is set in pyproject's pydocstyle.
# The guard is not decoration: ruff exits 0 both on a path that is not there and on a directory
# holding no Python file, so a DOCSTRING_PATHS entry left pointing at a file BE-0411 split into a
# package would silently stop checking that surface instead of failing.
lint-docstrings:
	@for p in $(DOCSTRING_PATHS); do \
		[ -f "$$p" ] || [ -n "$$(find "$$p" -name '*.py' -print -quit 2>/dev/null)" ] || \
			{ echo "DOCSTRING_PATHS entry checks no Python file: $$p"; exit 1; }; \
	done
	uv run ruff check --select D --ignore D102,D105,D107 $(DOCSTRING_PATHS)

# BE-0112: enforce the core / contract / periphery layer model as a static import contract
# ([tool.importlinter] in pyproject). Fails when a deterministic-core module imports the periphery,
# keeping the verdict/evidence path free of the serve / AI / codegen stacks. Static analysis on the
# import graph — no Simulator, no model, nothing on the run/CI verdict path (prime directives 1 & 3).
lint-imports:
	uv run lint-imports

# Apply the formatter; `format-check` (in the gate) only verifies, never rewrites.
format:
	uv run ruff format .
	@scripts/lint_swift.sh --fix
	@scripts/lint_android.sh --fix

format-check:
	uv run ruff format --check .

# SwiftLint and swift-format over BajutsuKit, every rule on. Skips off macOS, where
# .github/workflows/swift.yml runs it (scripts/lint_swift.sh).
lint-swift:
	@scripts/lint_swift.sh

# SwiftLint's analyzer rules. They need clean builds, so they stay out of `check`; the Swift
# workflow runs them.
lint-swift-analyze:
	@scripts/lint_swift.sh analyze

# ktlint and detekt over the Android sources, every rule on. Needs a JVM but no Android SDK; skips
# locally without Java (scripts/lint_android.sh).
lint-android:
	@scripts/lint_android.sh

# Android Lint, every check on. It needs the Android SDK and Gradle builds, so it stays out of
# `check`; .github/workflows/android-lint.yml runs it. The two libraries have no Gradle build of
# their own, so the showcase build lints them.
lint-android-sdk:
	cd demos/showcase/android && ../../../scripts/gradle_retry_429.sh ./gradlew \
		:bajutsu-android:lintDebug :identifier-tool:lintDebug --continue
	cd BajutsuAndroidUIAutomatorServer && ../scripts/gradle_retry_429.sh ./gradlew :server:lintDebug --continue
	cd IdentifierTool/sample && ../../scripts/gradle_retry_429.sh ./gradlew :app:lintDebug --continue

# BE-0388: `tests/` runs under the same strict mypy as the rest, with one setting relaxed for the
# pattern a pytest suite conventionally uses — a bare `def test_x():` carries no return annotation,
# because pytest never inspects one. It is a second invocation rather than a
# `[[tool.mypy.overrides]]` block because `tests/` has no `__init__.py` (its helper modules are
# imported by bare name, the way pytest's prepend import mode puts `tests/` on `sys.path`), so mypy
# names every module under it by basename and no per-module pattern can select them: mypy requires
# `*` to be a whole component, so neither `tests.*` nor `test_*` matches. Basename naming has a
# second consequence: no two files under `tests/` may share a name, because a collision aborts the
# whole run with `Duplicate module named …` and reports no errors at all.
#
# `--cache-dir` keeps the two runs off each other's cache. `--allow-untyped-defs` is per-module, and
# mypy stores the options in every module's cache metadata, so a shared directory would make each
# run abandon the other's metadata ("options differ") and re-analyse from source — over all of
# `bajutsu/` too, which `tests` imports. Nesting the second cache under `.mypy_cache/` keeps
# `.gitignore` as is.
typecheck:
	uv run mypy bajutsu demos scripts .github/actions/post-evidence/post_evidence.py .github/actions/post-evidence/pr_artifact.py
	uv run mypy --cache-dir=.mypy_cache/tests --allow-untyped-defs tests
	$(MAKE) typecheck-ty

# BE-0388: the same strict mypy, over `tests/`, with the two settings a pytest suite conventionally
# needs relaxed. A bare `def test_x():` carries no return annotation because pytest never inspects
# one, and `--no-warn-unused-ignores` holds only while the existing `# type: ignore` comments are
# swept directory by directory. It is a second invocation rather than a `[[tool.mypy.overrides]]`
# block because `tests/` has no `__init__.py` — its helper modules are imported by bare name, the way
# pytest's prepend import mode puts `tests/` on `sys.path` — so mypy names every module under it by
# basename, and a per-module pattern cannot select them (mypy requires `*` to be a whole component,
# so neither `tests.*` nor `test_*` matches). Basename naming has a second consequence: no two files
# under `tests/` may share a name, because a collision aborts the whole run with `Duplicate module
# named …` and reports no errors at all.
#
# `--cache-dir` keeps the two runs off each other's cache. Both relaxed settings are per-module, and
# mypy stores the options in every module's cache metadata, so a shared directory makes each run
# abandon the other's metadata ("options differ") and re-analyse from source — over all of `bajutsu/`
# too, which `tests` imports. Nesting the second cache under `.mypy_cache/` keeps `.gitignore` as is.
#
# Not in `check` yet: it joins `typecheck` once every directory is clean.
typecheck-tests:
	uv run mypy --cache-dir=.mypy_cache/tests --allow-untyped-defs --no-warn-unused-ignores tests

# ty (Astral) over `bajutsu`, `demos`, and `scripts`; `tests/` and the post-evidence action stay
# mypy-only. It runs inside `typecheck`, so `check` and CI gate on it; the standalone target is for
# iterating: `make typecheck-ty ARGS="--output-format concise"`.
typecheck-ty:
	uv run ty check bajutsu demos scripts $(ARGS)

# The committed uv.lock must already satisfy pyproject — a dependency edit that forgets
# to re-lock fails here instead of silently resolving something else in CI.
lock-check:
	uv lock --check

lint-sh:
	uv run shellcheck $(SHELL_SCRIPTS)

# actionlint is a standalone Go binary (not pip/uv installable), so it needs a separate install —
# as does gitleaks (lint-secrets). Neither step skips when its tool is absent: a gate that passes by
# not running proves nothing, and a cloud session or fresh worktree is exactly where the tool is
# missing. Run `make lint-tools` (scripts/install-lint-tools.sh) once to install both.
lint-tools:
	@./scripts/install-lint-tools.sh

lint-actions:
	@command -v actionlint >/dev/null 2>&1 || { echo "lint-actions: actionlint not installed — run 'make lint-tools'" >&2; exit 1; }
	actionlint -color

# Security counterpart of lint-actions: credential persistence, excessive permissions, dangerous
# triggers, secrets inheritance. `--offline` skips the audits that need a GitHub token, so the gate
# runs the same everywhere; `--min-severity low` leaves out Informational noise. Exceptions live,
# each with a reason, in .github/zizmor.yml.
lint-zizmor:
	uv run zizmor --offline --min-severity low .github

# BE-0129: a proportionate guardrail for the serve Web UI's vanilla JS. Since BE-0247 the section
# files bajutsu/templates/serve.*.mjs (~3.2k lines total, no build step) are native ES modules —
# `.mjs` so `node --check` parses them with the module goal (not the default script goal, under which
# top-level `import`/`export` is a SyntaxError). `node --check` catches syntax errors and runs
# wherever Node is present (including CI runners) — one file at a time, so we loop over the modules.
# There is no combined-script check anymore: each module has its own scope, so BE-0202's cross-file
# duplicate-`const` hazard (only visible once inlined into one scope) no longer exists — a collision
# would now be a per-file duplicate, which the per-file pass already catches. The roadmap dashboard's
# embedded filter script (build_roadmap_dashboard.py `_SCRIPT`) lives inline in a Python string, not
# under templates/, so the glob misses it; we emit it (`--emit-script`) and `node --check` it too
# (as a plain script — it uses no modules), so a typo there fails the gate rather than only surfacing
# in a browser. The run report's script, bajutsu/templates/report.js, needs no such emit: it is a
# plain script under templates/, so the per-file loop and eslint reach it directly. The uv-driven
# dashboard emit skips with a notice when uv isn't set up (no non-uv fallback — the glob never
# touched it), so it goes unchecked — CI always has uv, so the gate is unaffected. The flat-config eslint (eslint.config.mjs) adds the structural checks `node --check`
# cannot see (an undeclared name, a duplicated key). Its version is pinned in tools/eslint/ and
# installed there on first use, as lint-prose does for textlint, so the rules run wherever Node does
# and never depend on an eslint someone happened to install. A host without Node or npm skips with a
# notice — so `check` runs there, unlike the actionlint and gitleaks steps, which fail.
lint-js:
	@set -e; \
	if ! command -v node >/dev/null 2>&1 || ! command -v npm >/dev/null 2>&1; then \
		echo "lint-js: node/npm not installed — skipping (CI enforces it)"; \
	else \
		for f in bajutsu/templates/serve.*.mjs bajutsu/templates/report.js; do node --check "$$f"; done; \
		if command -v uv >/dev/null 2>&1; then \
			dir="$$(mktemp -d)"; trap 'rm -rf "$$dir"' EXIT; \
			uv run --no-sync python scripts/build_roadmap_dashboard.py --emit-script > "$$dir/dashboard.js"; \
			node --check "$$dir/dashboard.js"; \
		else \
			echo "lint-js: uv not available — skipping the dashboard check (ran per-file node --check on the modules)"; \
		fi; \
		if [ ! -d tools/eslint/node_modules/.bin ]; then \
			npm --prefix tools/eslint ci --ignore-scripts --no-audit --no-fund >/dev/null; \
		fi; \
		npx --prefix tools/eslint eslint 'bajutsu/templates/serve.*.mjs' bajutsu/templates/report.js; \
	fi

# Lint roadmap items: every item-to-item markdown link resolves, and each Author is a handle link
# (BE-0069). Folded into `check` so a broken cross-reference fails the gate, not a reader's click.
# Pass flags through ARGS, e.g. `make lint-roadmap ARGS="--fix"` rewrites broken item links to the
# target item's current path.
lint-roadmap:
	uv run python scripts/lint_roadmap.py $(ARGS)

# Check every roadmap item against the bagu proposal format: shape, metadata, statuses, topics, the
# two languages agreeing, relative links, and placeholder links (roadmaps/AGENTS.md). On a pull
# request CI passes BASE=<the merge commit's first parent>, the `main` that was merged, not the
# event's `base.sha`; with it the check also fails an item numbered by hand in that PR.
lint-proposals:
	uv run python .bagu/lib/proposals.py check $(if $(BASE),--base "$(BASE)")

# Every roadmap-item id (BE-NNNN) in hand-written Markdown outside docs/ must be a link. Pass
# `ARGS="--fix"` to wrap each bare id in a link to the item's file.
lint-be-refs:
	uv run python scripts/lint_be_refs.py $(ARGS)

# Every `bajutsu/….py` and `docs/….md` path a source file cites must exist (scripts/lint_source_paths.py).
lint-source-paths:
	uv run python scripts/lint_source_paths.py

# Enforce the mechanical documentation rules of docs/AGENTS.md: no roadmap ids or history wording,
# the per-page line budget, a title and summary, existing paths and link targets, nav registration,
# and generated reference files that match the code. Offline and deterministic.
lint-docs:
	uv run python scripts/build_reference_docs.py --check
	uv run python scripts/lint_docs.py

# Run textlint over every hand-written documentation page, README.md and CONTRIBUTING.md. The bar is
# zero findings (docs/AGENTS.md). The generated reference pages are machine-written and skipped.
# Installs the pinned textlint runtime on first use; skips only when node is absent.
lint-prose:
	@if ! command -v npm >/dev/null 2>&1; then \
		echo "lint-prose: node not installed — skipping"; exit 0; \
	fi; \
	if [ ! -d tools/textlint/node_modules/.bin ]; then \
		npm --prefix tools/textlint ci --ignore-scripts --no-audit --no-fund >/dev/null || exit 1; \
	fi; \
	files=$$(find docs -name '*.md' -not -path 'docs/reference/generated/*' -not -path 'docs/api/*' \
		-not -name AGENTS.md | sort); \
	npx --prefix tools/textlint textlint --config tools/textlint/.textlintrc.json \
		$$files README.md CONTRIBUTING.md

# Regenerate docs/reference/generated/ from the scenario and config models, the CLI commands, and
# the drivers' declared capabilities. Run it after changing any of those; `lint-docs` fails on drift.
docs-reference:
	uv run python scripts/build_reference_docs.py

# The Maestro compatibility ratchet (BE-0567): translate the command-form corpus and fail when fewer
# forms translate than maestro-compat-floors.json records. `make maestro-compat` prints the scores;
# `make maestro-compat ARGS=--write` records new floors after the count rises.
maestro-compat:
	uv run python scripts/maestro_compat.py $(ARGS)

lint-maestro-compat:
	uv run python scripts/maestro_compat.py

# Scaffold a new roadmap (BE) item — both language files from roadmaps/TEMPLATE*.md, with the
# literal BE-XXXX placeholder (the real id is allocated after the merge). A wrapper over
# `proposals.py new` (BE-0069). Usage:
#   make new-roadmap-item SLUG=<slug> TITLE="<title>" TOPIC="<topic>" [STATUS=Approved] [HANDLE=<handle>]
new-roadmap-item:
	uv run python .bagu/lib/proposals.py new "$(SLUG)" --title "$(TITLE)" \
	  $(if $(TOPIC),--topic "$(TOPIC)") $(if $(STATUS),--status "$(STATUS)") $(if $(HANDLE),--author "$(HANDLE)")

# Check the mechanical PR-metadata conventions on this branch vs origin/main (BE-0069):
# conventional scoped commit subjects, a [BE-NNNN] PR-title prefix on a roadmap change, and a
# behaviour-change-without-test reminder. ADVISORY and deliberately NOT in `check` — it needs
# branch/PR context (the gate runs on any checkout) and most of it is a reminder, not a gate. It
# exits nonzero only on a clear violation (a non-scoped commit; in CI with $PR_TITLE, a roadmap PR
# missing the prefix). Run before pushing; CI can run it with PR_TITLE set to validate the title.
lint-pr:
	uv run python scripts/lint_pr.py
	uv run python scripts/coverage_drift.py

# Re-scan for a committed secret with gitleaks: defense-in-depth alongside the pre-commit hook,
# which a `--no-verify` commit or a clone that skipped `make setup` never runs. CI sweeps every
# tracked file; a local run scans the diff of each commit in origin/main..HEAD, so ignored build
# trees and sibling worktrees are never read (scripts/lint_secrets.sh has the scope rules and why).
# Config is the tracked .gitleaks.toml. Fails when gitleaks isn't on PATH (CI installs a pinned
# release of https://github.com/gitleaks/gitleaks; locally `make lint-tools` does) rather than
# skipping, so the scan cannot pass by not running.
lint-secrets:
	@scripts/lint_secrets.sh

# Deploy the agent skills: APM reads apm.yml, copies each .apm/skills/<name>/ source tree to
# .claude/skills/<name>/, and records a SHA-256 per deployed file in apm.lock.yaml (BE-0390).
# Both the lockfile and the deployed tree are committed, so a fresh clone has a working skill set
# without running this; run it after editing a source skill, then commit what it rewrote. A rename
# needs no extra step: `apm install` prunes the deployment it no longer owns.
# --no-policy for the same reason lint-skills passes it, and so the deploy and the audit that
# replays it run under one configuration: org-policy discovery would otherwise reach api.github.com,
# which only warns when it fails but leaves this offline-resolvable install needing the network.
skills:
	uv run apm install --no-policy

# Fail when a deployed skill file no longer matches its source. `apm audit --ci` replays the
# install and compares against the lockfile's hashes, so it catches drift in both directions: a
# deployed file edited by hand, and a source edit whose `make skills` was forgotten. apm-cli is a
# `dev` dependency (pyproject.toml), so uv resolves the pinned version on any clone with no
# separate install, and this step cannot pass by not running. The audit goes through scripts/audit_skills.py, which first mirrors the paths APM reads
# into a scratch tree holding only git-visible files: the `claude` target's governed prefix is
# `.claude/` whole, which would otherwise pull every concurrent session's `.claude/worktrees/`
# checkout — and its vendored `.venv` and `node_modules` — into the content scan, reddening the
# local gate over files CI never sees (issue #1775).
lint-skills:
	uv run python scripts/audit_skills.py

# Fail when a bagu-generated file (skill sources, the review contract and workflows, the git hooks,
# the AGENTS.md files) differs from what .bagu/config.toml and .bagu/ext/ render, or when a skill source
# carries invisible Unicode or a malformed frontmatter. bagu-generated skill sources are then
# deployed by `make skills` like any other; docs/contributing/agent-kit.md has the split.
lint-bagu:
	uv run python .bagu/sync.py check
	uv run python .bagu/lib/skills_audit.py

# Filter roadmap (BE) items by Status into one small table — ID / Proposal / Topic / Path — so an
# AI session surveys just the rows it needs without opening each item file (BE-0162). Pure and
# offline: `proposals.py find` reads roadmaps/ metadata only. The `proposal-find` skill wraps it.
#   make roadmap-status STATUS="Approved"
#   STATUS is one of: Approved / In progress / Implemented / Deferred / Rejected
roadmap-status:
	uv run python .bagu/lib/proposals.py find --status "$(STATUS)"

# Find roadmap (BE) items by keyword, topic, or id — the same small table as `roadmap-status`, for
# the question "is there already an item about X". Matches each item's id, title, Topic, and
# Introduction excerpt, never the body. Composes with a status, and refuses an unfiltered scan.
#   make roadmap-find ARGS="--grep scroll"
#   make roadmap-find ARGS="--status Implemented --topic driver"
#   make roadmap-find ARGS="--id BE-0349"
roadmap-find:
	uv run python .bagu/lib/proposals.py find $(ARGS)

# BE-0538: repeat one scenario on one device and report step latency with 95% confidence
# intervals, optionally alternating two variants so both see the same device drift. Diagnostic only,
# like --trace-driver; it drives a real device, so it stays out of `check`.
#   make step-bench ARGS="--config demos/showcase/showcase.config.yaml --scenario <file> --target <t>"
step-bench:
	uv run python scripts/step_bench.py $(ARGS)

# BE-0592: seed an app's state on a booted Simulator, run `clean` and a prototype in-place wipe, and
# report what survived each. Diagnostic only; it drives a real Simulator, so it stays out of `check`.
#   make -C demos/reset-fixture build
#   make ios-reset-probe ARGS="--udid <udid> --app-path demos/reset-fixture/build/ResetFixture.app"
ios-reset-probe:
	uv run python -m scripts.ios_reset_probe $(ARGS)

# BE-0434: list candidate 敬体 register drift in `*-ja.md` roadmap items, by
# file and line. A review aid, not a gate — it always exits 0 and stays out of `check`, because the
# corpus still carries thousands of candidates. `uv run <script>` (no `python`) is what reads the
# script's PEP 723 block and installs the morphological analyzer for this one invocation, keeping it
# out of pyproject and uv.lock. No ARGS scans the whole ja corpus.
#   make ja-register-check ARGS="roadmaps/BE-0089-merge-time-be-id-allocation/"
ja-register-check:
	uv run scripts/ja_register_check.py $(ARGS)

# Map the repository for a session that does not yet know where something lives: one line per
# docs/ page, or per bajutsu/ package and top-level module, or per heading of one file with its
# line span. Printed, never committed — a committed index drifts from the tree it describes, and a
# session that trusts a stale index searches in the wrong place. Needs only the standard library,
# so `python3 scripts/repo_map.py --docs` runs on any 3.11+ interpreter, with no virtualenv built.
#   make repo-map ARGS="--docs"
#   make repo-map ARGS="--code --grep driver"
#   make repo-map ARGS="--headings docs/reference/cli.md"
repo-map:
	uv run python scripts/repo_map.py $(ARGS)

# BE-0385: fail when a source file's branch coverage drops below the floor recorded for it in
# coverage-floors.json, when a measured file has no floor, or when a floor names a file that is gone
# — so a new file cannot land unmeasured against anything and a rename cannot shed a floor. The global `fail_under` is one number over the whole package, so a file can
# fall from 65% to 40% while the total stays above the floor and the rest of the tree absorbs the
# loss; a per-file floor catches that. Check-only — it never writes the snapshot, mirroring the
# `format` / `format-check` split so the gate can't quietly move the bar it enforces. A rise never
# fails: blocking a PR for improving coverage would punish what the ratchet exists to encourage.
# `test` is a prerequisite, not just an earlier line in `check`, so the coverage.json this reads is
# the one this invocation produced — and since make builds a phony target once per run, `make check`
# still runs the suite exactly once.
# It also compares the snapshot with the branch point, since a check against the branch's own snapshot
# cannot see a floor the branch lowered. Without `origin/main` there is no branch point, so the
# comparison is skipped and says so. `ACCEPT_COVERAGE_DROP=1` reports a lowered floor instead of
# failing; CI takes it from the `accept-coverage-drop` label, which a person's approval goes with.
COVERAGE_BASE = $(shell git merge-base HEAD origin/main 2>/dev/null)
lint-coverage-floors: test
	@if [ -z "$(COVERAGE_BASE)" ]; then echo "lint-coverage-floors: no origin/main; skipping the branch-point comparison"; fi
	uv run python scripts/coverage_floors.py $(if $(COVERAGE_BASE),--base $(COVERAGE_BASE)) $(if $(ACCEPT_COVERAGE_DROP),--accept-drop)

# The deliberate counterpart to the check above: rewrite coverage-floors.json to what the suite just
# measured, then commit it. Normally run once coverage has risen; it is also the escape hatch for a
# drop a human decides to accept, so it prints rises and drops separately. Deliberately NOT in
# `check` — a gate that rewrote its own bar would ratchet in both directions.
# Both write targets refuse to record a new file below `fail_under`; `ARGS=--allow-below-minimum`
# records it anyway, for a rename of a file that was already below it.
coverage-floors: test
	uv run python scripts/coverage_floors.py --write $(ARGS)

# The write for a change that adds, renames, or deletes a module: record a floor for each unrecorded
# file and drop each stale entry, leaving every existing floor alone. It touches only that change's
# own lines of the snapshot, so two branches that each add a file do not rewrite each other's floors.
coverage-floors-new: test
	uv run python scripts/coverage_floors.py --write-new $(ARGS)

# The full gate. CI (.github/workflows/ci.yml) mirrors these steps so "green locally"
# predicts "green in CI". The uv-native checks run identically everywhere; actionlint and gitleaks
# are the exceptions — CI installs each one, and locally `make lint-tools` does. Both steps fail
# when the tool is absent (see lint-actions / lint-secrets above).
check: hooks lint-tools format-check lint lint-swift lint-android lint-docstrings lint-imports lint-sh lint-actions lint-zizmor lint-js lint-roadmap lint-proposals lint-be-refs lint-source-paths lint-skills lint-bagu lint-docs lint-prose lint-maestro-compat lint-secrets lock-check typecheck test lint-coverage-floors

# Generated API reference (BE-0065). Deliberately NOT in `check`: like on-device E2E, the
# reference build is a separate, heavier path (it pulls the `docs` extra) and must not slow the
# gate. `--strict` fails on a broken reference (e.g. an unresolved symbol). `docs-serve` previews
# it locally with live reload.
# Regenerate the roadmap dashboard page from live BE metadata (BE-0094). A docs build artifact
# (gitignored), so every `docs` / `docs-serve` regenerates it first — the page can never drift from
# the committed roadmap. Needs only stdlib, so it runs without the docs extra.
roadmap-dashboard:
	uv run python scripts/build_roadmap_dashboard.py

docs: roadmap-dashboard
	uv run --extra docs mkdocs build --strict
docs-serve: roadmap-dashboard
	uv run --extra docs mkdocs serve

# Re-render every ```mermaid diagram in docs/ to its checked-in SVG (scripts/render_diagrams.py).
# Manual and opt-in — NOT part of `docs` or `check` — because it shells out to Node
# (`npx @mermaid-js/mermaid-cli`), a dependency this Python/uv-native repo otherwise has none of,
# and needs a one-time `npx puppeteer browsers install chrome-headless-shell`. Run it after editing
# a mermaid fence; the rendered SVGs are committed, so a plain `make docs` never needs Node.
docs-diagrams:
	uv run python scripts/render_diagrams.py

# Build the generic XCUITest Simulator runner into the package (BE-0292), so a wheel built after
# this ships it and `xcuitest.testRunner` becomes optional. macOS + Xcode only, run at release
# time — NOT part of `check` (the deterministic gate runs anywhere and never touches the runner).
# The whole products directory is copied so the `.xctestrun`'s `__TESTROOT__` still resolves beside
# its test bundles. The output is gitignored and force-included via pyproject `artifacts`. A
# build-info.json records the Xcode / Simulator SDK the runner was built against, so `doctor` can warn
# when the host toolchain differs from it (BE-0292) rather than surfacing an opaque xcodebuild error;
# it also records a content hash of the runner's own sources
# (bajutsu.common.platform_lifecycle.environments._bundled_runner.source_hash), so
# `scripts/serve.sh` can tell a stale bundle from a current one without re-running xcodebuild.
runner-bundle:
	$(MAKE) -C demos/showcase runner-build
	rm -rf bajutsu/_xcuitest_runner
	mkdir -p bajutsu/_xcuitest_runner
	cp -R BajutsuKit/Runner/build/dd/Build/Products/. bajutsu/_xcuitest_runner/
	printf '{"xcode": "%s", "sdk": "%s", "sourceHash": "%s"}\n' \
		"$$(xcodebuild -version | awk 'NR==1 {print $$2}')" \
		"$$(xcodebuild -version -sdk iphonesimulator SDKVersion 2>/dev/null | tr -d '[:space:]')" \
		"$$(uv run python -c 'from bajutsu.common.platform_lifecycle.environments._bundled_runner import source_hash; print(source_hash())')" \
		> bajutsu/_xcuitest_runner/build-info.json

# Copy the XCUITest runner's sources into the package (BE-0456), so a wheel built after this can run
# `bajutsu runner build --device` without a checkout. The copied set is the one `source_hash` covers
# (`HASH_SOURCE_PATHS`), which keeps the shipped tree and the device cache key in step. Pure file
# copying, any host; run at release time beside `runner-bundle`. Gitignored, force-included via
# pyproject `artifacts`.
runner-source:
	rm -rf bajutsu/_runner_source
	uv run python -c 'from pathlib import Path; from bajutsu.common.platform_lifecycle.environments.device_runner.staging import WHEEL_SOURCE_DIR, copy_runner_sources; copy_runner_sources(Path.cwd(), WHEEL_SOURCE_DIR)'

# One downloadable archive per runner, with its checksum (BE-0563), as the runner release publishes
# them. Outputs land in $(RUNNER_DIST)/<platform>/. The iOS one starts from clean build products, so
# no slice or bundle of an earlier build ships, and builds for Apple silicon alone. `ditto` keeps the
# products' symbolic links and executable bits.
RUNNER_DIST := build/runner-release

runner-archive-ios:
	rm -rf BajutsuKit/Runner/build/dd/Build/Products $(RUNNER_DIST)/ios
	$(MAKE) runner-bundle RUNNER_BUILD_FLAGS=ARCHS=arm64
	mkdir -p $(RUNNER_DIST)/ios/stage
	ditto bajutsu/_xcuitest_runner $(RUNNER_DIST)/ios/stage/bajutsu-runner-ios-simulator
	# Xcode also leaves the macOS-host build tools in Products; nothing in the .xctestrun names them.
	rm -rf $(RUNNER_DIST)/ios/stage/bajutsu-runner-ios-simulator/Debug \
		$(RUNNER_DIST)/ios/stage/bajutsu-runner-ios-simulator/PluginExecutables
	name=$$(uv run python scripts/runner_release.py archive-name --platform ios) && \
		ditto -c -k --norsrc --noextattr --keepParent $(RUNNER_DIST)/ios/stage/bajutsu-runner-ios-simulator $(RUNNER_DIST)/ios/$$name && \
		cd $(RUNNER_DIST)/ios && shasum -a 256 $$name > $$name.sha256
	rm -rf $(RUNNER_DIST)/ios/stage

runner-archive-android:
	rm -rf $(RUNNER_DIST)/android
	$(MAKE) -C BajutsuAndroidUIAutomatorServer build
	mkdir -p $(RUNNER_DIST)/android/stage/bajutsu-runner-android
	cp BajutsuAndroidUIAutomatorServer/server/build/outputs/apk/debug/server-debug.apk \
		BajutsuAndroidUIAutomatorServer/server/build/outputs/apk/androidTest/debug/server-debug-androidTest.apk \
		$(RUNNER_DIST)/android/stage/bajutsu-runner-android/
	name=$$(uv run python scripts/runner_release.py archive-name --platform android) && \
		(cd $(RUNNER_DIST)/android/stage && zip -qr ../$$name bajutsu-runner-android) && \
		cd $(RUNNER_DIST)/android && shasum -a 256 $$name > $$name.sha256
	rm -rf $(RUNNER_DIST)/android/stage

# Showcase build / on-device targets live with the fixture (demos/showcase/, the single iOS app):
#   make -C demos/showcase swiftui-build|uikit-build|run-swiftui|doctor|record|ui-test|vrt
