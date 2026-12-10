**English** · [日本語](BE-0220-flaky-suggestion-and-cross-run-fix-ja.md)

# BE-0220 — Flaky-test suggestion and cross-run fix proposals from DB run history

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0220](BE-0220-flaky-suggestion-and-cross-run-fix.md) |
| Author | [@hirosassa](https://github.com/hirosassa) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0220") |
| Implementing PR | [#904](https://github.com/bajutsu-e2e/bajutsu/pull/904), [#907](https://github.com/bajutsu-e2e/bajutsu/pull/907), [#919](https://github.com/bajutsu-e2e/bajutsu/pull/919), [#922](https://github.com/bajutsu-e2e/bajutsu/pull/922) |
| Topic | Self-healing triage |
<!-- /BE-METADATA -->

## Introduction

A hosted or self-hosted `serve` accumulates a database (DB) of run history. This item mines that
history in two steps.

1. **Surface** the [scenarios](../../docs/reference/glossary.md) that are actually flaky,
   meaning their verdict flips while the scenario itself is unchanged.
2. **Investigate** each surfaced scenario. The AI investigator reads the evidence across *both* the
   passing and the failing runs and explains what varies between them. It then proposes a concrete
   fix, up to a full rewrite of the scenario YAML.

The suggestion side is fully deterministic and needs no AI. It decides which scenarios are flaky,
how flaky they are, and their ranking. The fix side is an advisory proposal that a human reviews and
applies. It never edits a file on its own and never sits on the verdict path.

This item is the longitudinal, history-wide counterpart to two shipped commands.

- It extends the `audit --history` classification of
  [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md) from "here
  is each scenario's class" into a **ranked, actionable surface**.
- It extends the triage of [BE-0021](../BE-0021-ai-triage/BE-0021-ai-triage.md) and
  [BE-0022](../BE-0022-update-structured-fixes/BE-0022-update-structured-fixes.md) from "diagnose one
  failed run" into "diagnose the *pattern* across many runs of the same scenario".

## Motivation

Bajutsu already detects flakiness in two ways.

- `audit` runs a scenario `K` times and diffs the outcomes. This is a point-in-time proof.
- `audit --history` groups accumulated runs by `(scenarioHash, name)` and classifies each group as
  `flaky`, `deterministic`, or `unproven` ([BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md)).

Detection stops at classification, though. A team that runs a hosted `serve` with hundreds of
scenarios and a growing DB of runs still has two chores.

1. It must go looking for the classification, one scenario at a time.
2. For each flaky scenario it finds, it must do the tedious cross-run reading by hand. That means
   opening a passing run and a failing run side by side and working out what differed.

Two gaps follow from these chores.

**Gap 1: flakiness is classified but not surfaced.** Nothing ranks the suite by how flaky each
scenario is. Nothing puts "these five scenarios are your worst offenders this week" in front of a team
where it will act. The signal exists in the DB, but nothing presents it.

**Gap 2: triage is per-failure, not per-pattern.** `triage` reads the evidence of *one* failed run and
explains that failure. Intermittent failure raises a different question. The team does not ask "why
did this run fail". It asks "why does this scenario sometimes pass and sometimes fail under the same
content hash".

Answering that question well means reading the evidence of several runs at once, passing and failing,
and reasoning about the *delta*. The delta might be a selector that resolved in run A but was
ambiguous in run B. It might be a wait that beat a spinner four times out of five, or a network
response that varied.

Cross-run reading is the judgement-free investigator work an LLM does well. It is also the natural
extension of the existing triage boundary.

Closing both gaps makes the determinism-first stance *maintainable* as well as provable ([BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md)). The
team sees its flakiest tests ranked and gets a concrete, reviewable fix for each. The pass/fail
verdict stays entirely in the deterministic runner.

**Boundary note.** Like [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md), this item strengthens determinism-first rather than straining it.

- The suggestion half *reports* flakiness mined from history. It never retries a test to green and
  never changes a verdict.
- The fix half *proposes* an edit for a human to review. Per
  [BE-0023](../BE-0023-self-healing-guards/BE-0023-self-healing-guards.md), a proposal that would
  weaken an assertion is flagged as laxer and never offered silently. Weakening means deleting an
  `expect`, loosening a `value`, or widening a selector past uniqueness.

Nothing here puts an LLM on the `run` / CI verdict path.

## Detailed design

This design stays at proposal altitude. It has two halves. The first half is deterministic and is the
prerequisite for the second.

### Prerequisite — run provenance on the DB run record

Cross-run flaky detection over the DB needs each run stamped, so that "the same scenario" is
well-defined. [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md) already stamps `manifest.json` with a `provenance` block (`scenarioHash`,
`toolVersion`, `gitRevision`). As a follow-up, it notes that the same provenance must land on the
serve DB run record, tracked under
[BE-0015](../BE-0015-web-ui-public-hosting/BE-0015-web-ui-public-hosting.md).

This item depends on that stamp existing on the DB record. If the stamp has not shipped, delivering it
is the first unit of work here. That means adding the columns and, where possible, backfilling from
stored `manifest.json` files.

### Half 1 — flaky suggestion (deterministic, no AI)

- **Cross-run flakiness score over the DB.** Group DB run records by `(scenarioHash, name)`. Compute a
  per-scenario flakiness metric over a configurable window, such as the last `N` runs or the last `D`
  days. The metric is the verdict-flip rate while the content hash is unchanged. It is kept separate
  from two other causes of change: an edited scenario (the hash changed) and an app or tool version
  that moved. This is [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md)'s exact distinction, reused. The base is the classification of
  `bajutsu audit --history` (`flaky` / `deterministic` / `unproven`), with the ranking layered on top.
- **Ranked surface in the serve Web UI.** A panel lists scenarios sorted by flakiness. Each row shows
  the pass/fail counts, the window, and the class. Each row also links to the evidence of the
  representative passing and failing runs. This applies the "Surfacing CLI features in the serve Web
  UI" pattern to the history view. A `--json` / CLI form of the same ranking is available for CI and
  scripting.
- **No verdict impact.** The surface is read-only over the run history. It computes no pass/fail and
  gates nothing.

### Half 2 — cross-run fix proposal (AI investigator, advisory)

- **Cross-run TriageContext.** Extend the existing `assemble` step ([BE-0021](../BE-0021-ai-triage/BE-0021-ai-triage.md)). Today it reads "the
  first failed scenario of one run". The extension reads "one flaky scenario across a set of its
  runs". The step gathers the failure message, failed step, element tree, and screenshot from
  representative *failing* runs. It also gathers the corresponding evidence from representative
  *passing* runs, plus the scenario definition and the selector ids involved. This context is the delta
  material.
- **Pattern diagnosis and fix proposal behind a parallel protocol.** Mirror the `TriageAgent` pattern
  with a `CrossRunTriageAgent` protocol, whose `triage_flaky` takes the cross-run context. A
  `ClaudeTriageAgent`-style implementation reads that context. A structured tool call forces it to
  return two things.
  - A root-cause category for the *intermittency*: `selector-ambiguity`, `timing`,
    `network-variance`, `state-leak`, or `unknown`.
  - A proposed fix.

  The fix ranges from a targeted structured edit to a **full rewrite of the scenario YAML**. The
  targeted edits are promoting a `label` selector to `id`, adding or tightening a `wait` condition, and
  adding a `within` scope to disambiguate. The full rewrite applies when the scenario is structurally
  fragile.
- **Always a reviewable proposal, never an auto-edit.** Consistent with [BE-0022](../BE-0022-update-structured-fixes/BE-0022-update-structured-fixes.md) and DESIGN §6.5, the
  output is a proposal diff that a human reviews and applies. The committed YAML never changes on its
  own. A full rewrite is presented as a diff against the current scenario, not as a silent overwrite.
- **Laxer guard.** Per [BE-0023](../BE-0023-self-healing-guards/BE-0023-self-healing-guards.md), a proposed edit that weakens the test's assertions is flagged as making
  the test laxer. Weakening includes removing an `expect`, loosening a `value` / `label` match,
  widening a selector past uniqueness, and dropping a `wait` timeout. A reviewer sees the trade-off
  explicitly, instead of a fix that quietly reduces coverage to "make it pass".

### Surfaces

The Half 2 surface is deferred to adoption. It could be a new subcommand (for example, `bajutsu triage
--flaky <scenario>`), a mode of the existing `audit --history`, or purely a serve Web UI action. That
choice is an implementation detail.

The serve panel (Half 1) is the primary surface. The CLI form keeps CI and scripting first-class.

## Alternatives considered

* **Automatic retry or quarantine of flaky tests (the common industry answer).** Rejected for the gate,
  as in [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md), because retry-to-pass hides flakiness. This item does the opposite: it surfaces and
  fixes.
* **Let the AI auto-apply the rewrite.** Rejected. A non-deterministic model would silently change a
  committed test. That violates DESIGN §6.5 ("AI output is always a proposed diff") and the [BE-0023](../BE-0023-self-healing-guards/BE-0023-self-healing-guards.md)
  laxer guard. The rewrite is always a reviewable diff.
* **Point-in-time repeat-and-diff alone (status quo, [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md) `audit`).** Acceptable but incomplete.
  Running `K` times proves flakiness for one scenario on demand. It does not mine the flakiness that a
  team's real run history already contains. It does not rank the suite. It does not reason across the
  accumulated passing/failing pairs.
* **Per-failure triage alone (status quo, [BE-0021](../BE-0021-ai-triage/BE-0021-ai-triage.md)).** It diagnoses a single failure well. It cannot see
  intermittency, where the same scenario passes and fails under one content hash. Only the cross-run
  view exposes intermittency.
* **A separate flakiness store instead of the DB run records.** Rejected. The run history already
  accumulates in the DB, and a parallel store would duplicate the system of record. This item adds a
  query and a surface over existing records, plus the provenance stamp that [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md) already scoped.
* **Split into two items, one for the flaky suggestion surface (Half 1) and one for the cross-run fix
  proposal (Half 2).** This is worth considering, because the parallel triage work in this topic
  ([BE-0021](../BE-0021-ai-triage/BE-0021-ai-triage.md), [BE-0022](../BE-0022-update-structured-fixes/BE-0022-update-structured-fixes.md), [BE-0023](../BE-0023-self-healing-guards/BE-0023-self-healing-guards.md)) shipped as three separate items. Bundling was deliberate here, for two
  reasons.
  - Half 1 delivers limited value on its own. A ranked list of flaky scenarios is most useful when a
    user can act on it at once, and that action (reviewing a cross-run fix proposal) is Half 2.
  - The two halves share the same cross-run evidence assembly step: the prerequisite DB provenance
    stamp and the `TriageContext` extension. Splitting would require coordinating that prerequisite
    across two proposals.

  If the AI-agent design of Half 2 takes significantly longer to mature than Half 1, splitting at that
  point is the right call. The Progress checklist is already structured so that Half 1 can land and
  flip its boxes independently.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Prerequisite — run provenance (`scenarioHash` / `toolVersion` / `gitRevision`) stamped onto the DB run record (delivered here; not previously shipped under [BE-0015](../BE-0015-web-ui-public-hosting/BE-0015-web-ui-public-hosting.md)).
- [x] Half 1 — cross-run flakiness score over the DB run history, reusing the `audit --history` classification.
- [x] Half 1 — ranked flaky-scenario panel in the serve Web UI (+ `--json` / CLI form) linking to representative passing / failing run evidence.
- [x] Half 2 — cross-run `TriageContext` assembling evidence from both passing and failing runs of one flaky scenario.
- [x] Half 2 — pattern diagnosis + fix proposal (targeted structured edit — full YAML rewrite deferred to a follow-up) behind a `CrossRunTriageAgent` protocol, as a reviewable proposal diff.
- [x] Half 2 — laxer guard ([BE-0023](../BE-0023-self-healing-guards/BE-0023-self-healing-guards.md)) flagging any proposal that weakens assertions.

### Log

- 2026-07-11 — Prerequisite: stamped run provenance onto the serve DB `Run` record. Added nullable
  `scenario_hash` / `tool_version` / `git_revision` columns (indexed on `scenario_hash`, the
  flakiness grouping key) with alembic migration `0008`, threaded them through `RunRecord`, and
  populated them in `_persist_run` from the run's `manifest.json` provenance block ([BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md)). A
  pre-provenance run records with null provenance — ungroupable, never blocking. Historical backfill
  of already-stored runs is deferred (it needs artifact-store access, not a schema migration).
- 2026-07-11 — Half 1: added the deterministic cross-run flakiness score
  (`bajutsu/serve/flakiness.py:rank_flakiness`) over the DB run records. It groups runs by
  `scenario_hash`, reuses the `audit --history` classification (extracted as the shared
  `audit.classify_stability`), and ranks scenarios flaky-first then by verdict flip rate
  (`2·min(passed, failed)/runs`), with a configurable window (`window_runs` / `since`) and the
  newest passing/failing run ids for evidence linking. A run with no `scenario_hash` or no verdict
  is skipped, mirroring `audit --history`. Read-only over history: it computes no verdict and gates
  nothing. The Web UI / CLI surface for this score is the next Half 1 unit.
- 2026-07-11 — Half 1: surfaced the score. Added the serve **Flaky** tab (`GET /flakiness`,
  `flakiness_html` operation, self-contained `flakiness.html.j2` panel rendered into the tab's shadow
  root like `/stats`) and the `bajutsu flakiness` CLI (`--json` / text, `--window`, `--org`). Both
  reuse `rank_flakiness`: the panel groups straight from the DB provenance stamp when a repository is
  wired (else from each run's `manifest.json`), and the CLI reads a `--history` runs dir or the serve
  database (`BAJUTSU_DATABASE_URL`). Added `records_from_manifests` + `render` / `render_html` to
  `serve/flakiness.py` so the file-backed and DB paths feed one ranking, each row linking to the
  representative passing / failing runs' evidence. Read-only and org-scoped; no verdict, no gate.
  This completes Half 1; Half 2 (the AI cross-run fix proposal) remains.
- 2026-07-11 — Half 2: the AI cross-run fix proposal, as a CLI-only surface (`bajutsu triage
  --flaky --scenario <name> --history <runs-dir> --ai`). Added the cross-run `TriageContext`
  (`RunEvidence` / `CrossRunTriageContext` + `assemble_cross_run`, contrasting a scenario's passing
  and failing runs), the `ClaudeCrossRunTriageAgent` behind a `CrossRunTriageAgent` protocol
  (forced to a `selector-ambiguity` / `timing` / `network-variance` / `state-leak` / `unknown`
  intermittency category plus a structured fix, reasoning over the delta), the `flag_laxer` guard
  ([BE-0023](../BE-0023-self-healing-guards/BE-0023-self-healing-guards.md) — a deterministic structural before/after comparison, not trusting the fix's declared
  kind) wired into every triage result, and the surface (`render_cross_run` proposal diff /
  `cross_run_payload` JSON, `--flaky` / `--history` on `triage`). Cross-run diagnosis is AI-only (no
  rule-based agent), so `--flaky` requires `--ai`; it stays advisory (the runs decided pass/fail,
  this only explains and proposes — never the verdict path). The fix set is the targeted structured
  edits (`renameId` / `addIndex` / `raiseTimeout`); a full YAML rewrite is deferred to a follow-up.
  This completes Half 2 and the item ([#922](https://github.com/bajutsu-e2e/bajutsu/pull/922)).

## References

[BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md) — the
`audit` / `audit --history` classification and run provenance this builds on;
[BE-0021](../BE-0021-ai-triage/BE-0021-ai-triage.md) — the `triage` `assemble` → `TriageAgent`
→ `render` flow the cross-run diagnosis extends;
[BE-0022](../BE-0022-update-structured-fixes/BE-0022-update-structured-fixes.md) — structured
fixes as reviewable proposal diffs;
[BE-0023](../BE-0023-self-healing-guards/BE-0023-self-healing-guards.md) — guards against
making tests laxer;
[BE-0015](../BE-0015-web-ui-public-hosting/BE-0015-web-ui-public-hosting.md) — the DB-backed
run records this mines (and where the provenance stamp lands);
`bajutsu/triage.py` · `bajutsu/claude_triage.py` · `bajutsu/doctor.py`,
[DESIGN §3.1 / §6.5 / §10 / §11](../../docs/concepts.md)
