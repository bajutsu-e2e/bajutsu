**English** · [日本語](BE-0257-layer-package-topology-ja.md)

# BE-0257 — Package the enforced architecture layers as directories

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0257](BE-0257-layer-package-topology.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0257") |
| Implementing PR | [#1045](https://github.com/bajutsu-e2e/bajutsu/pull/1045), [#1052](https://github.com/bajutsu-e2e/bajutsu/pull/1052), [#1172](https://github.com/bajutsu-e2e/bajutsu/pull/1172), [#1185](https://github.com/bajutsu-e2e/bajutsu/pull/1185) |
| Topic | Codebase quality & technical debt |
| Related | [BE-0112](../BE-0112-layer-boundary-enforcement/BE-0112-layer-boundary-enforcement.md), [BE-0135](../BE-0135-module-naming-debt/BE-0135-module-naming-debt.md), [BE-0092](../BE-0092-crawl-coordinator-extraction/BE-0092-crawl-coordinator-extraction.md) |
<!-- /BE-METADATA -->

## Introduction

`bajutsu/` holds roughly 71 top-level modules in a flat namespace. The codebase already has a
gate-enforced layering of deterministic core, contract, and periphery, from
[BE-0112](../BE-0112-layer-boundary-enforcement/BE-0112-layer-boundary-enforcement.md). Layer
membership is invisible in the directory tree. It exists only as hand-maintained module lists in the
`[tool.importlinter]` contracts of `pyproject.toml`, and as prose in `docs/architecture.md`.

This proposal groups the modules that already behave as a unit into packages. A module's layer and
its cluster then become legible from its path. The import-linter contracts can name one package
instead of enumerating members by hand.

## Motivation

A module's architecture layer should be visible from where the module lives. Today it is not. A
reader, and the linter config, must carry the layer map in their head. They cross-reference
`docs/architecture.md` against a flat file listing.

`pyproject.toml:216-316` shows the consequence. The three `[tool.importlinter.contracts]` blocks
enumerate close to 40 individual module names by hand. The layers have no package boundary to name
instead.

Several tight clusters already behave as a package in every way except the directory structure:

- **codegen**: `codegen.py` (401 lines) plus `codegen_common.py` (99), `codegen_emit.py` (55),
  `codegen_playwright.py` (521), and `codegen_uiautomator.py` (419). It is one generator with
  per-backend emitters, 1,495 lines in total. The files already share a `codegen_` prefix.
- **crawl**: `crawl.py` (1,256 lines) plus `crawl_flows.py`, `crawl_guide.py`, `crawl_report.py`,
  `crawl_repro.py`, and `crawl_tabs.py`. It is the largest module in the periphery. The `crawl_`
  prefix already splits it into flow, guide, report, repro, and tab concerns.
- **AI / agent periphery**: `agent.py`, `agents.py`, `claude_agent.py`, `claude_enrich_agent.py`,
  `claude_triage.py`, `anthropic_client.py`, `ai_availability.py`, `enrich.py`, and `alerts.py`.
  These nine modules are all periphery-layer AI/agent surface per the [BE-0112](../BE-0112-layer-boundary-enforcement/BE-0112-layer-boundary-enforcement.md) contract. They are
  scattered across the flat namespace today, with no shared prefix to signal the grouping.

Three name collisions exist across layers. Telling the two modules of each pair apart today
requires knowing which import path resolves where:

- `bajutsu/mailbox.py` and `bajutsu/runner/mailbox.py`
- `bajutsu/object_store.py` and `bajutsu/serve/server/object_store.py`
- `bajutsu/handoff.py` and `bajutsu/cli/handoff.py`

Packaging the top-level modules resolves each pair into a distinct, self-documenting path.

There is also one real import cycle. `bajutsu/config_source.py` defines `GitHubAccessError`
(`config_source.py:178`). It imports `bajutsu.github_app` lazily, inside a function body
(`config_source.py:274`), to avoid a cycle with `github_app.py`. `github_app.py` imports
`GitHubAccessError` from `config_source` at module level (`github_app.py:24`).

The deferred import works around a layering problem and does not fix it. Moving the shared error
type into a `github/` package resolves the cycle at its root instead of routing around it.

## Detailed design

The work is MECE by cluster. Each stage lands as its own follow-up PR. Each stage is independently
verifiable via `make lint-imports` (the [BE-0112](../BE-0112-layer-boundary-enforcement/BE-0112-layer-boundary-enforcement.md) gate), and no stage depends on another landing
first.

Every stage preserves public import paths through `__init__.py` re-exports. It follows the pattern
that `bajutsu/report/__init__.py` established ([BE-0043](../BE-0043-conflict-resistant-file-flow/BE-0043-conflict-resistant-file-flow.md)). Callers keep importing
`bajutsu.codegen.foo` and the like unchanged, and only the internal module layout moves. All stages
preserve behavior. No runtime logic changes, only module locations and import statements.

1. **`bajutsu/codegen/` package.** The package holds:
   - `codegen/__init__.py` (re-exporting the current public API);
   - `codegen/common.py` (was `codegen_common.py`);
   - `codegen/emit.py` (was `codegen_emit.py`);
   - `codegen/playwright.py` (was `codegen_playwright.py`);
   - `codegen/uiautomator.py` (was `codegen_uiautomator.py`).
2. **`bajutsu/crawl/` package.** The package holds `crawl/__init__.py` plus `crawl/flows.py`,
   `crawl/guide.py`, `crawl/report.py`, `crawl/repro.py`, and `crawl/tabs.py`.
   - The stage also extracts the roughly 150-line serialization group into `crawl/serialize.py`.
     The group is `action_to_dict`, `action_from_dict`, `screenmap_from_dict`, and `screenmap_dict`
     (currently `crawl.py:1106-1218`). It is a self-contained concern, dict (de)serialization for
     `Action` and `ScreenMap`, distinct from the crawl loop itself.
   - [BE-0092](../BE-0092-crawl-coordinator-extraction/BE-0092-crawl-coordinator-extraction.md)
     already pulled the crawl coordinator out into its own class. That extraction is out of scope
     here. This stage is purely a file-layout move of the remaining modules.
3. **`bajutsu/github/` package.** The package holds:
   - `github/__init__.py`;
   - `github/actions.py` (was `github.py`, the `bajutsu run` Actions-annotation integration);
   - `github/app.py` (was `github_app.py`, the GitHub App installation-token path).

   `GitHubAccessError` moves into `github/__init__.py` (or a small `github/errors.py`).
   `config_source.py` imports it from there, instead of `github_app` importing it *from*
   `config_source`. This breaks the cycle directly. The error type no longer lives in the module
   that must import the App path lazily to avoid the cycle.
4. **`bajutsu/agents/` periphery package.** The package holds:
   - `agents/__init__.py`;
   - `agents/base.py` (was `agent.py`);
   - `agents/registry.py` (was `agents.py`);
   - `agents/claude.py` (was `claude_agent.py`);
   - `agents/claude_enrich.py` (was `claude_enrich_agent.py`);
   - `agents/claude_triage.py` (was `claude_triage.py`);
   - `agents/anthropic_client.py` (was `anthropic_client.py`);
   - `agents/availability.py` (was `ai_availability.py`);
   - `agents/enrich.py` (was `enrich.py`);
   - `agents/alerts.py` (was `alerts.py`).

   This is the largest single cluster, with nine modules. Today it is also where the [BE-0112](../BE-0112-layer-boundary-enforcement/BE-0112-layer-boundary-enforcement.md)
   forbidden-module list is longest.
5. **`bajutsu/evidence/` and `bajutsu/analysis/` packages.** This stage splits the remaining
   evidence-adjacent flat modules into two packages by role.
   - `evidence/` holds today's `bajutsu/evidence.py`, moved to `evidence/core.py` and re-exported
     via `evidence/__init__.py`. It also holds `evidence/intervals.py`, `evidence/network.py`,
     `evidence/visual.py`, `evidence/golden.py`, and `evidence/redaction.py`. These modules cover
     evidence capture and redaction, all deterministic core per [BE-0112](../BE-0112-layer-boundary-enforcement/BE-0112-layer-boundary-enforcement.md).
   - `analysis/` holds `analysis/__init__.py` plus `analysis/coverage.py`, `analysis/audit.py`, and
     `analysis/stats.py`. These modules cover post-run analysis, which is reporting-adjacent.

   Two separate packages match the [BE-0112](../BE-0112-layer-boundary-enforcement/BE-0112-layer-boundary-enforcement.md) layer split better than one large package. `evidence` is
   core. `coverage`, `audit`, and `stats` consume a run's output and are not part of deriving the
   verdict.
6. **`bajutsu/analytics/` package.** The package holds `analytics/__init__.py` plus
   `analytics/usage.py` (was `usage.py`), `analytics/ledger.py` (was `usage_ledger.py`), and
   `analytics/stats.py` (was `usage_stats.py`). It is the token/cost accounting pipeline, a
   self-contained trio that shares a `usage_` prefix today.

Each stage that removes a module-list contract member lets the matching
`[[tool.importlinter.contracts]]` entry in `pyproject.toml` (`pyproject.toml:216-316`) name one
package (for example `bajutsu.agents`). The entry no longer enumerates each former top-level
module. The hand-maintained lists shrink as the packaging lands, stage by stage.

## Alternatives considered

- **Keep the flat layout and rely on the import-linter contracts alone.** Rejected. The contracts
  are verbose (close to 40 modules enumerated by hand across three blocks) because the layout has
  no package boundary to name instead. Packaging shrinks the contracts as a direct consequence.
  The alternative asks every future contributor to keep a mental map of which flat module belongs
  to which layer.
- **Do the whole regrouping in one PR.** Rejected. The six clusters are independent of one another.
  Each is sizable (the crawl cluster alone is over 2,200 lines). One combined PR would be difficult
  to review, and difficult to revert in isolation if a single stage needed rework. Staging keeps
  each move small, independently gate-verifiable, and independently revertable.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] `bajutsu/codegen/` package (`__init__`/`common`/`emit`/`playwright`/`uiautomator`).
- [x] `bajutsu/crawl/` package (`__init__`/`core`/`flows`/`guide`/`report`/`repro`/`tabs`/`serialize`).
- [x] `bajutsu/github/` package (`__init__`/`actions`/`app`/`errors`), resolving the `config_source`
  ↔ `github_app` cycle.
- [x] `bajutsu/agents/` periphery package (eleven modules).
- [x] `bajutsu/evidence/` and `bajutsu/analysis/` packages.
- [x] `bajutsu/analytics/` package (`usage`/`ledger`/`stats`).

**Log**

- 2026-07-14 ([#1045](https://github.com/bajutsu-e2e/bajutsu/pull/1045)): stage 1 — moved the flat
  `codegen*.py` modules into a `bajutsu/codegen/` package (`xcuitest`/`common`/`emit`/`playwright`/
  `uiautomator` + a re-export `__init__`), collapsed the three codegen import-linter entries to a
  single `bajutsu.codegen`, and retargeted the `Makefile`/`e2e_changes.py`/e2e-workflow path filters
  and the bilingual docs at the package.
- 2026-07-14 ([#1052](https://github.com/bajutsu-e2e/bajutsu/pull/1052)): stage 2 — moved the flat
  `crawl*.py` modules into a `bajutsu/crawl/` package (`core` engine + `flows`/`guide`/`report`/
  `repro`/`tabs` + a re-export `__init__`), and extracted the `Action`/`ScreenMap` (de)serialization
  group into `crawl/serialize.py`. Retargeted the `bajutsu.crawl_guide` import-linter entry to
  `bajutsu.crawl.guide`, the `Makefile`/`e2e_changes.py`/e2e-workflow path filters at
  `crawl/core.py` + `crawl/serialize.py` + `crawl/__init__.py` (the engine and the re-export the
  on-device run imports — the periphery siblings stay excluded), and the bilingual docs at the
  package.
- 2026-07-17 ([#1172](https://github.com/bajutsu-e2e/bajutsu/pull/1172)): stage 3 — moved the flat
  `github.py`/`github_app.py` modules into a `bajutsu/github/` package (`actions` CI emitter + `app`
  App-token path + `errors` + a re-export `__init__`), and moved `GitHubAccessError` into its own
  `github/errors.py` so `github.app` and `config_source` share it without importing each other —
  resolving the `config_source` ↔ `github_app` cycle at its root. Retargeted the core import-linter
  entry from `bajutsu.github` to `bajutsu.github.actions` (the periphery piece; `app`/`errors` stay
  core-safe), and the bilingual docs at the package.
- 2026-07-17 ([#1185](https://github.com/bajutsu-e2e/bajutsu/pull/1185)): stages 4-6, landed together
  as one PR with one commit per stage. Stage 4 moved the eleven-module AI/agent periphery cluster
  (`agent_protocols`/`agent_factory`/`claude_agent`/`claude_backed_agent`/`claude_enrich_agent`/
  `claude_triage`/`ai_config`/`anthropic_client`/`ai_availability`/`enrich`/`alerts` — the proposal's
  original nine-module list was stale, since `agent.py`/`agents.py` had already been renamed before
  the proposal was written and `claude_backed_agent`/`ai_config` joined the cluster since) into
  `bajutsu/agents/` (`protocols`/`factory`/`claude`/`claude_backed`/`claude_enrich`/`claude_triage`/
  `ai_config`/`anthropic_client`/`availability`/`enrich`/`alerts`), collapsing the eleven matching
  import-linter entries to a single `bajutsu.agents`. Stage 5 split `evidence.py` +
  `intervals`/`network`/`visual`/`golden`/`redaction` into `bajutsu/evidence/` (`core` + siblings, a
  re-exporting `__init__`) and `coverage`/`audit`/`stats` into `bajutsu/analysis/` (no re-export);
  packaging `network.py` under `evidence/` pulled `drivers/base.py`'s pre-existing
  `TYPE_CHECKING`-only `Collector` reference under the "Scenario schema and Driver Protocol" inner
  contract's whole-namespace `bajutsu.evidence` entry, resolved with one scoped `ignore_imports`
  exception rather than opening the whole namespace. Stage 6 moved `usage`/`usage_ledger`/
  `usage_stats` into `bajutsu/analytics/` (`usage`/`ledger`/`stats`) — the smallest, self-contained
  cluster, needing no import-linter or E2E-trigger changes. Every stage retargeted the
  `Makefile`/`e2e_changes.py`/bilingual-docs surface at its new package, matching stages 1-3.
  Completes the item's Progress checklist; flips `Status` to Implemented.

## References

- `pyproject.toml:216-316` — the three `[tool.importlinter.contracts]` blocks ([BE-0112](../BE-0112-layer-boundary-enforcement/BE-0112-layer-boundary-enforcement.md)) whose
  `source_modules` / `forbidden_modules` enumerate close to 40 individual module names by hand.
- `docs/architecture.md` — the prose description of the core / contract / periphery layers that a
  packaged layout would make visible in the directory tree instead.
- `bajutsu/codegen.py`, `bajutsu/codegen_common.py`, `bajutsu/codegen_emit.py`,
  `bajutsu/codegen_playwright.py`, `bajutsu/codegen_uiautomator.py` — the codegen cluster (1,495
  lines combined).
- `bajutsu/crawl.py:1106-1218` — the `action_to_dict` / `action_from_dict` / `screenmap_from_dict` /
  `screenmap_dict` serialization group proposed for `crawl/serialize.py`.
- `bajutsu/config_source.py:178` (`GitHubAccessError` definition), `bajutsu/config_source.py:274`
  (deferred `from bajutsu.github_app import installation_token`), `bajutsu/github_app.py:24`
  (`from bajutsu.config_source import GitHubAccessError`) — the real `config_source` ↔ `github_app`
  2-cycle broken today by a deferred import.
- `bajutsu/mailbox.py` vs. `bajutsu/runner/mailbox.py`, `bajutsu/object_store.py` vs.
  `bajutsu/serve/server/object_store.py`, `bajutsu/handoff.py` vs. `bajutsu/cli/handoff.py` — the
  three cross-layer name collisions a packaged layout disambiguates by directory.
- `bajutsu/report/__init__.py` — the existing re-export pattern ([BE-0043](../BE-0043-conflict-resistant-file-flow/BE-0043-conflict-resistant-file-flow.md)) this proposal's staged
  moves follow to keep public import paths stable.
- [BE-0112](../BE-0112-layer-boundary-enforcement/BE-0112-layer-boundary-enforcement.md) — the
  layer model and import-linter gate this proposal makes visible in the directory tree.
- [BE-0135](../BE-0135-module-naming-debt/BE-0135-module-naming-debt.md) — prior top-level module
  naming cleanup that this proposal continues at the package level.
- [BE-0092](../BE-0092-crawl-coordinator-extraction/BE-0092-crawl-coordinator-extraction.md) — the
  crawl coordinator was already extracted into its own class; this proposal's crawl-package stage
  covers only the remaining file layout, not that extraction.
- A sibling proposal cleaning up AI/agent module naming and taxonomy is under discussion separately
  and is not referenced here by ID.
