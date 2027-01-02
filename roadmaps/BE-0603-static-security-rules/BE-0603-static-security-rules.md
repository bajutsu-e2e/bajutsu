**English** · [日本語](BE-0603-static-security-rules-ja.md)

# BE-0603 — Project-specific static security rules in the gate

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0603](BE-0603-static-security-rules.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Approved** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0603%22) |
| Topic | Security hardening |
| Related | [BE-0067](../BE-0067-code-quality-gate-hardening/BE-0067-code-quality-gate-hardening.md), [BE-0387](../BE-0387-ruff-lint-rule-expansion/BE-0387-ruff-lint-rule-expansion.md) |
<!-- /BE-METADATA -->

## Introduction

We propose a project-specific static security check that `make check` runs, written as one stdlib-only AST script, `scripts/lint_security.py`, plus a committed exemption ledger that grows only under a human-applied label. The generic tools in the gate cannot express the rules that follow from how Bajutsu itself is built: which URL schemes the tool may open, which paths a `serve` request may reach, which argv elements a subprocess may receive unvalidated, and where a YAML loader may be called. The script encodes those rules, and the ledger turns every existing exception into a counted, justified entry instead of a scattered `noqa`.

## Motivation

`make check` and CI together already audit dependencies (pip-audit), scan for secrets (gitleaks), lint workflows (zizmor), and run CodeQL at the `security-extended` level. Ruff's `S` rules ([BE-0067](../BE-0067-code-quality-gate-hardening/BE-0067-code-quality-gate-hardening.md)) cover the generic Bandit patterns. Each of those tools answers a question about code in general. None of them knows what is unsafe in Bajutsu specifically, and three facts show the cost.

1. **Exceptions are scattered and uncounted.** At the time of writing, `bajutsu/` carries 49 lines with a Bandit-family `# noqa: S<digit>` marker (the `SLF` and `SIM` rules share the `S` prefix but are not security rules, and a plain `# noqa: S` search matches 64 lines) (27 of them `S310`, which covers `Request(...)` as well as `urlopen`, in 14 files), plus file-level ignores in `pyproject.toml` for `S506`, `S607`, and `S310`. The `S310` ignore names `bajutsu/common/runner/launch_server.py`, a file that no longer exists, which shows how an uncounted exception outlives its code. `pyproject.toml` also ignores `S603` for every subprocess call (38 direct calls under `bajutsu/`). Adding a marker costs no more than one diff line a reviewer glances past, and nothing reports that the total has grown.
2. **The recurring defects were project-shaped.** Several hardening items fixed a pattern that a generic rule could not name. [BE-0116](../BE-0116-udid-argument-validation/BE-0116-udid-argument-validation.md) closed a hole where a value starting with `-` reached a subprocess argv. [BE-0121](../BE-0121-serve-csrf-host-allowlist/BE-0121-serve-csrf-host-allowlist.md) added origin and Host checks to a request surface. [BE-0174](../BE-0174-scenario-ref-path-containment/BE-0174-scenario-ref-path-containment.md) contained scenario references inside the suite root. [BE-0131](../BE-0131-run-artifact-permissions/BE-0131-run-artifact-permissions.md) restricted artifact file modes. Each was found by a person reading code and fixed once. For the argv, path, and file-mode shapes, nothing stops the same shape from reappearing in a new module.
3. **Safe-by-construction code is invisible to generic tools.** `bajutsu/common/_yaml.py` calls `yaml.load` with a `SafeLoader` subclass. Ruff flags the call by name, so the repository suppresses `S506` for the whole file, which would also hide a later switch to an unsafe loader in that file.

The observable outcome: after this item ships, a pull request that adds a `urlopen` outside the sanctioned path, a `yaml.load` with a non-safe loader, a `shell=True` call, a request-derived path join in `serve` without containment, or one more `# noqa: S<digit>` marker fails `make check` with a message naming the rule and the file. The ledger's total is a number a reviewer can read in the diff, and it grows only under a human-applied label.

Out of scope: dynamic negative tests against the running `serve` HTTP surface, the token scope of the automation GitHub App, and OpenSSF Scorecard. [BE-0121](../BE-0121-serve-csrf-host-allowlist/BE-0121-serve-csrf-host-allowlist.md) and [BE-0129](../BE-0129-serve-scope-boundary/BE-0129-serve-scope-boundary.md) already fix the runtime defenses and the scope boundary that the rules below protect.

## Detailed design

The prime directives hold: the check is a static analysis of source with no model call, deterministic, and offline. It judges code, not scenarios, so it touches no per-app configuration.

### 1. The checker: a stdlib AST script, not Semgrep

`scripts/lint_security.py` parses every `.py` file under `bajutsu/` with `ast` and reports findings as `path:line: SECnnn message`. It follows the pattern of `scripts/lint_be_refs.py` and the other `scripts/lint_*.py` gates: pure, offline, run by a `make lint-security` target that joins the `check:` list. `ci.yml` lists each gate step by hand, so it gains a `make lint-security` step, which `tests/ci/test_ci_mirrors_gate.py` requires.

We choose this over Semgrep for four reasons.

- **No new toolchain.** The repository installs everything through `uv sync`. Semgrep is on PyPI, so a dev-group entry would work, but it brings a large native engine, a rule-pack and metrics network path that must be switched off for an offline gate, and a version cadence that can change findings without a code change. The script has none of these.
- **The rules need repository knowledge.** Several rules reference this repository's own helpers (the containment helper, the validated-identifier helpers, the sanctioned URL opener). Expressing that in Python is direct. Expressing it in Semgrep patterns means mirroring the helper names in a second language.
- **No capability gap at this scope.** Semgrep's open-source taint analysis is intra-procedural, and so is what a per-function AST pass can do. The rules below are deliberately written at that depth, which is why `SEC004` flags every non-literal join instead of tracing request values.
- **The ratchet is shared code.** The exemption ledger (unit 2) needs a counting and rewriting step that we would write in Python either way.

We would revisit Semgrep if the rule set outgrows about fifteen rules or a rule needs inter-procedural taint. The rules sit behind one small interface (a function from a parsed module to findings), so a later move would reuse the ledger unchanged.

### 2. The exemption ledger and its ratchet

`security-exemptions.json` at the repository root records every accepted exception as `{rule, path, scope, count, reason}`, where `scope` is the qualified name of the enclosing function or class, not a line number, so unrelated edits do not churn it. The rule family includes `SEC000`, which counts the existing Bandit-family markers per file in `bajutsu/` (`# noqa: S<digit>`, not the `SLF` and `SIM` rules that share the prefix; its entries carry no `scope`), so today's 49 markers enter the ledger on day one and cannot grow without the label.

The ratchet mirrors the coverage ratchet in [`docs/contributing/gate-and-ci.md`](../../docs/contributing/gate-and-ci.md):

- A finding with no ledger entry fails.
- A ledger entry whose count is higher than the findings found (a fixed exception) also fails, with the instruction to run `make security-exemptions`. The ledger therefore shrinks in the same pull request that removes the exception, and a stale entry can never hide a later regression in the same scope.
- Adding an entry or raising a count is a ledger diff against the merge base. It passes only on a pull request carrying a human-applied label of the same kind as `accept-coverage-drop`, and every entry needs a non-empty `reason`. A new entry needs no label when the same change removes an entry with the same `rule`, `count`, and `reason` that differs only in `scope` or `path`, and each removed entry excuses at most one new entry, which is what renaming or moving the enclosing scope looks like.
- The comparison also runs locally. It uses `git merge-base HEAD origin/main`, skips the comparison and says so when `origin/main` is absent, and honors `ACCEPT_SECURITY_EXEMPTION=1` to report a new entry instead of failing, mirroring `ACCEPT_COVERAGE_DROP=1`. A contributor adding a justified exemption therefore never meets a pre-push hook with no way through, and the label still gates the merge in CI.

### 3. The initial rules

Each rule ships first in report-only mode, so the first run measures false positives before any rule can fail the gate. The set below is the starting candidate list. Unit 3 may drop or reshape a rule that proves too noisy.

| Rule | Flags | Why ruff or CodeQL does not cover it |
|---|---|---|
| `SEC001` network opens | `urlopen`, `build_opener(...).open`, and `http.client` connections outside the sanctioned opener, which checks the scheme (http/https) and, for config-driven URLs, the redirect chain | Ruff `S310` flags every call and cannot tell a guarded call from an unguarded one. All 13 `urlopen` calls carry a `noqa`, and ruff does not flag the 4 `build_opener` calls at all. |
| `SEC002` subprocess argv | A non-literal executable (element 0), and, under `bajutsu/serve/`, a non-literal argv element that is neither a ledger entry nor the result of a named validator. It matches direct `subprocess.*` calls and the injected spawners (`state.popen(...)` and `popen=` parameters), through which `serve` starts most processes | Ruff `S603` is ignored globally because the calls are argv lists. [BE-0116](../BE-0116-udid-argument-validation/BE-0116-udid-argument-validation.md) shows the cost of a validator that was too weak. This rule forces every such value through a named, reviewable validator. |
| `SEC003` deserialization | `yaml.load` whose `Loader` is not a class defined with a `SafeLoader` base, and `marshal`/`shelve` use | The file-level `S506` ignore for `_yaml.py` stays, because ruff rejects any custom loader. This rule covers what the ignore hides, by checking the loader's base class. |
| `SEC004` serve path joins | In `bajutsu/serve/`, a `/` join, `Path(...)`, `os.path.join`, or `open` where any operand is a non-literal `str` that is not the return value of a named containment helper | Handlers hand values to stores and operations, and the join happens elsewhere (for example in an artifact store's `_resolve`), so a per-function taint check would find almost nothing. We invert the rule: every non-literal join in `serve` needs the helper or a ledger entry, and we accept a larger initial ledger. |
| `SEC005` artifact modes | A write to a run-artifact directory that bypasses the helper that sets restrictive modes | Encodes [BE-0131](../BE-0131-run-artifact-permissions/BE-0131-run-artifact-permissions.md) as a regression check. |

The rules repeat nothing that ruff already fails on (`shell=True`, `os.system`, `pickle`, `yaml.unsafe_load`), so one rule never has two sources that can drift apart. Rules are suppressed only through the ledger, never by an inline marker, so the count stays the single source of truth.

### 4. Units of work

1. **Checker skeleton and `SEC000`.** The script, the `make lint-security` target, its place in `check:` and in `ci.yml`, and the ledger with `SEC000` seeded from today's markers. Tests under `tests/` use small positive and negative source snippets per rule.
2. **Ratchet semantics.** The three ledger checks (also run locally, with the rename allowance and the `ACCEPT_SECURITY_EXEMPTION=1` escape), `make security-exemptions` to rewrite the ledger down, and the label-gated raise. The `ci.yml` step reads the label and compares against the base commit, as the coverage-floors step does, and `auto-approve.yml` withholds automatic approval when the label is present, so the label is a human gate.
3. **`SEC001` to `SEC005`.** One rule at a time, each first report-only, then enforced once its findings are either fixed or in the ledger with a reason. If `SEC001` needs a single sanctioned opener helper, introducing it belongs to this unit.
4. **Documentation.** A section in [`docs/contributing/gate-and-ci.md`](../../docs/contributing/gate-and-ci.md), and a short page or section listing each rule with the safe form to write instead.

### Glossary

The glossary describes only shipped behavior, so the implementation pull request writes these entries in the category page `docs/reference/glossary-tooling.md`.

- **Security rule**: a project-specific static check, identified as `SECnnn`, that `scripts/lint_security.py` runs over `bajutsu/`.
- **Exemption ledger**: `security-exemptions.json`, the committed list of accepted exceptions to the security rules, which may only shrink without a human-applied label.

## Alternatives considered

- **Semgrep custom rules.** Rejected for now, for the four reasons in section 1 of the design. It stays the named fallback if the rule set or the taint depth outgrows the AST script.
- **More ruff rules or a ruff plugin.** Ruff has no plugin API, and its rules cannot reference repository helpers. [BE-0387](../BE-0387-ruff-lint-rule-expansion/BE-0387-ruff-lint-rule-expansion.md) already took the generic gain there.
- **Import-linter contracts.** Good for layering (see [BE-0129](../BE-0129-serve-scope-boundary/BE-0129-serve-scope-boundary.md)), but a contract constrains imports, not the arguments of a call.
- **A custom CodeQL query pack.** It would express taint well, but CodeQL runs on GitHub only and not in the local `make check`, so a contributor would learn of a violation after the push.
- **Dynamic negative tests of `serve`.** Chosen out of scope by the proposal's author. They test behavior, and this item tests the source that produces it.
- **Fail on any `noqa: S<digit>`, with no ledger.** Cleaner, but it forces 49 fixes or rewrites in one pull request, which violates the one-topic rule. The ledger reaches the same end state gradually.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [ ] Unit 1: Checker skeleton, `make lint-security` in the gate and in `ci.yml`, and `SEC000` seeded from the existing markers.
- [ ] Unit 2: Ratchet semantics, `make security-exemptions`, and the label-gated raise, including the `ci.yml` and `auto-approve.yml` changes.
- [ ] Unit 3: `SEC001` to `SEC005`, each report-only first, then enforced.
- [ ] Unit 4: Documentation in `gate-and-ci.md` and the rule reference.

## References

- [BE-0067](../BE-0067-code-quality-gate-hardening/BE-0067-code-quality-gate-hardening.md): enabled ruff's `S` rules and set the global `S603` ignore that `SEC002` compensates for.
- [BE-0387](../BE-0387-ruff-lint-rule-expansion/BE-0387-ruff-lint-rule-expansion.md): broadened ruff's generic selection, the point where generic rules stop paying off.
- [BE-0116](../BE-0116-udid-argument-validation/BE-0116-udid-argument-validation.md), [BE-0121](../BE-0121-serve-csrf-host-allowlist/BE-0121-serve-csrf-host-allowlist.md), [BE-0129](../BE-0129-serve-scope-boundary/BE-0129-serve-scope-boundary.md), [BE-0131](../BE-0131-run-artifact-permissions/BE-0131-run-artifact-permissions.md), [BE-0174](../BE-0174-scenario-ref-path-containment/BE-0174-scenario-ref-path-containment.md): `SEC002`, `SEC004`, and `SEC005` generalize the defects of 0116, 0174, and 0131. 0121 and 0129 are the runtime defenses and the scope boundary the rules sit beside.
- [`scripts/lint_be_refs.py`](../../scripts/lint_be_refs.py): the precedent for a stdlib gate script.
- [`pyproject.toml`](../../pyproject.toml): the ruff `S` configuration and per-file ignores.
