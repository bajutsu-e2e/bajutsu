**English** · [日本語](BE-0531-rerun-failed-scenarios-ja.md)

# BE-0531 — Rerun the scenarios that did not pass in an earlier run, on the user's request

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0531](BE-0531-rerun-failed-scenarios.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0531") |
| Implementing PR | [#2834](https://github.com/bajutsu-e2e/bajutsu/pull/2834) |
| Topic | Authoring experience |
| Related | [BE-0370](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel.md), [BE-0021](../BE-0021-ai-triage/BE-0021-ai-triage.md), [BE-0110](../BE-0110-evidence-store-uri/BE-0110-evidence-store-uri.md), [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md), [BE-0102](../BE-0102-run-stats-dashboard/BE-0102-run-stats-dashboard.md) |
<!-- /BE-METADATA -->

## Introduction

`bajutsu run --rerun-failed <runId>` starts a new run from an earlier run's results. The new run holds
the scenarios and data rows that did not pass in the earlier run. It holds no others. A cancelled
scenario counts as one that did not pass. A cell that no available device could run counts the same way.

The new run's `manifest.json` records `rerunOf: <runId>`, so a reader can walk back to the earlier run.
The command reads the earlier run's evidence and never rewrites it. The user decides to rerun and names
the run. Nothing retries on its own. The item stays apart from the *Not adopting* entry for
automatic retry in the roadmap README.

## Motivation

A large suite sometimes loses a handful of scenarios to a transient environment problem. A deployment
may still be in progress, or an external service may be briefly down. Once the environment recovers,
the operator wants to confirm those scenarios alone. Today the operator has two options, and both cost
time.

- Run the whole suite again. That spends the full duration re-checking scenarios that already passed.
- Read `manifest.json` and rebuild a `--scenario`, `--tag`, or `--exclude` selection by hand.

The second option breaks down on data-driven scenarios. A data-driven scenario expands into one
scenario per row, named `<name> [row N: k=v]`. No flag selects a single row. A hand-built list tends
to miss a scenario. It can also rerun every row of a scenario when one row did not pass.

`triage --rerun` does not cover this case. It reruns one scenario after `triage --write` patched it,
to confirm the patch. It does not read a run to find what did not pass.

After this ships, a reader can check the outcome directly.
A run from `--rerun-failed` holds the scenarios and rows that did not pass in the named run.
It contains no others. The manifest's
`rerunOf` leads back to that run. The command lists by name any scenario it cannot match, and it
exits non-zero. A rerun never reports green for scenarios it did not run. The user's own `--tag` and
`--exclude` are the one exception.

## Detailed design

The design has four units. The first reads the earlier run. The second maps its entries onto the
current suite. The third starts and records the new run. The fourth keeps the rerun out of the
flakiness statistics.

### Reading the earlier run

`--rerun-failed` takes a run ID or an evidence-store Uniform Resource Identifier (URI). A store URI
looks like `s3://bucket/runs/<runId>`. The form comes from
[BE-0110](../BE-0110-evidence-store-uri/BE-0110-evidence-store-uri.md), which defined it for uploads.
A bare ID resolves under the local `runs/` directory. It first passes the check for one path segment
that `valid_run_id` applies. The selection logic then stays safe when a serve request supplies the ID.
The command reads a store URI without writing.

The command reads the earlier run's `manifest.json`. It collects every scenario entry whose verdict
is not a pass. It also collects every cell under the manifest's top-level `notApplicable` key.
No available device ran that cell
([BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure.md)).
The cell is neither a pass nor a failing one. A rerun without it could report green for a cell that never
ran. A cell that still finds no device goes under `notApplicable` again.
Unlike in an ordinary run, the rerun then counts that cell as not passing.

A run stopped abruptly before it finished leaves no `manifest.json`.
The command refuses such a run with an error that names the missing file.
It does not fall back to the per-scenario `<sid>/result.json` files that such a run leaves.
Those files cover the finished scenarios alone.
A scenario that never started has no file and no
collected name. The "not found" list cannot catch such a scenario either.
A rerun built from the files could report green with that scenario unrun.

[BE-0370](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel.md) records a cancelled scenario
as not passing, with reason `"cancelled"`. Cancelled scenarios join the set with no separate
rule.

The collected key is the scenario name as the manifest recorded it. A data row's name carries the row
suffix `<name> [row N: k=v]`. The serve run pickers already use these recorded names.
The function `declared_name` in `bajutsu/common/scenario/expand.py` strips the suffix.
It recovers the declared name.

A matrix run adds one more part to the key. A `--browsers` run records the `engine` on each scenario
entry. A device-matrix run records the device coordinates. The same name can pass on one engine
and not on another. The key pairs the name with those coordinates.
The rerun replays each cell that did not pass on its own engine or device.
It leaves the passing cells alone.
The runner cannot do that today. A `--browsers` run runs one scenario list once for each engine.
The device matrix forms its cells from `runsOn` conditions, with no per-cell input. This item adds
both inputs to the runner:

- `run_matrix_and_report` takes a scenario list for each engine.
- `plan_device_matrix` takes an allow list of coordinates.

Suppose every scenario passed and the manifest lists no `notApplicable` cell.
The command says so and exits 0. It creates no run.

### Mapping onto the current suite

The command expands the current suite the way an ordinary run does, data rows included. It keeps the
scenarios whose expanded name equals a collected name.
It runs them in the collected cells alone. A row matches on its full recorded name, so the
row index and the values must both agree. Suppose a data file changes and a row's values differ. The
command reports that row as not found. It never guesses which new row the old one became.

Nothing keeps scenario names unique across a suite. Two files may declare the same name.
A collected name may match more than one current scenario.
The command then refuses the rerun and names every match. This follows prime directive 2, which fails an ambiguous match rather than guess.

The output lists each missing scenario or row under a "not found" heading. The manifest holds one `provenance.scenarioHash` for the whole run.
That run-level hash cannot show which scenario changed. The command computes a per-scenario hash instead. It reads the earlier run's `scenario.yaml` snapshot.
It hashes each matched scenario in the per-scenario form that the wait diagnostic uses.
The code for that form lives in `bajutsu/common/runner/pool.py`.
It passes one scenario through `dump_scenario_file` into `run_provenance`.
The current scenario gets the same hash at the same point.
That point comes after the run folds in the target's `setup` and `cleanup` steps.
It also comes after the run decides the conditional blocks
([BE-0513](../BE-0513-declarative-hook-conditions/BE-0513-declarative-hook-conditions.md)).

The hash covers the definition that ran, not the file as written.
A conditional block depends on the environment and on the routes the run resolved.
A different `--backend` or device is an example. A rerun under different facts can thus hash an
unedited scenario differently.
The earlier snapshot has already dropped the skipped blocks. The command cannot rebuild a hash that
keeps every block. The warning says so: the definition that ran differs from the earlier one.
It names these possible causes:

- an edit to the scenario or to the target's `setup` or `cleanup` steps
- a run flag that rewrites the scenario, such as `--erase` or the TipKit handling option
- a different condition outcome

The warning does not stop the rerun, because checking a fix is the usual reason to rerun.

Row-level selection needs one new internal capability.
The capability is a filter on expanded scenario names, applied after `expand_data`. The existing `--scenario`, `--tag`, and `--exclude` choose files and tags
before expansion. They cannot select a row.

`--scenario` names the files the rerun expands, in place of the target's scenarios directory.
The result list then narrows the scenarios within those files. Without `--scenario`, the rerun expands
the scenarios directory. Three kinds of earlier run need the flag.
One is a run of a target with no scenarios directory.
Another is a run of files outside that directory.
The last is a run of a scenario that declares its own `targets`.

The name filter runs before the check that refuses a self-declaring scenario in the directory.
That order keeps the check from refusing a rerun over a file the collected set never named.
`--tag` and `--exclude` still apply as further filters. These two filters can leave out a collected
cell. The cell does not join the "not found" list, because the user chose to skip it.
The filters may leave no cell while the list is empty. The command then stops, as an ordinary run
with an empty selection does. With a non-empty list and no cell to run, the command still creates a
run with no results. The evidence then records the list.

The target comes from `--target`, or from the earlier run's manifest when it recorded one.
The manifest fallback does not apply when every selected scenario declares its own `targets`.
The command then derives the primary target as an ordinary run does
([BE-0428](../BE-0428-multi-target-scenario-execution/BE-0428-multi-target-scenario-execution.md)).
The earlier run derived its recorded target the same way. Passing it back as `--target` could refuse a later
file that declares a disjoint set.
The command refuses a `--target` that differs from the recorded target.
Such a rerun would confirm a different app than the one that did not pass.
Some manifests record no target, such as one written before
[BE-0404](../BE-0404-collapse-project-layer/BE-0404-collapse-project-layer.md) added the field.
The command cannot make this check against such a manifest.
It then refuses the rerun unless every selected scenario declares its own `targets`.

### Starting and recording the new run

The new run is an ordinary run with a new run ID. Its manifest gains two fields and bumps
`schemaVersion`, because the report renders one of them.
One is `rerunOf: <runId>`. The other is `notFound`, which lists the scenarios the command could not
match. A manifest without these fields reads as before.
The rule that `manifest_dict` documents for `ok` changes with it. Today a run with passing results
and a `notApplicable` record is `ok: true`. A rerun is the exception.
The command never opens the earlier run's directory or its store objects for writing.

The exit code follows the new run's verdict. A scenario in the "not found" list counts as not passing.
The command exits non-zero whenever that list is non-empty.
The evidence has to agree with the exit code. The manifest reports `ok: false` while `notFound` is
non-empty. `report.html`, `junit.xml`, and the other reports show each entry as not passing.
`serve`, `stats`, and a continuous integration (CI) report reader then see the same verdict.
This follows prime directive 2.
A run that skipped what the user asked for must not look green.
The same rule covers a cell that the new run lists under `notApplicable`. The manifest reports
`ok: false` and the command exits non-zero, even when every other cell passed.
The verdict stays the result of the deterministic assertions. No model call enters this path.

### Treatment in `stats` and `flakiness`

[`flakiness`](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md) groups
runs by `scenarioHash` and ranks scenarios by how often the verdict flips. The hash covers the whole run's
scenario list. A rerun of a subset forms its own group, apart from the full original run.
Two cases still mix a rerun into a group with a real verdict history. Repeated reruns of the same
subset share one group. A rerun of a run where every scenario did not pass shares the original's
group. In both cases a deliberate rerun reads as a flip from fail to pass.
The score rises although the user reran on purpose.

Skipping has the opposite cost. A scenario that did not pass for a transient reason, then passed on
the rerun, may be a true flake. In those two cases, the history then keeps the earlier result alone.
The scenario reads as consistently not passing rather than flaky.
This item treats the false flaky reading as the worse error. The intended rerun follows an
environment repair. The flip then comes from the environment and not from the scenario.
The opt-in flag recovers the flip within those two groups. A single rerun of a subset shows no flip
either way. Its hash differs from the original run's.

By default, `flakiness`, `audit --history`, and the
[stats dashboard](../BE-0102-run-stats-dashboard/BE-0102-run-stats-dashboard.md) skip runs that carry
`rerunOf`. An opt-in flag counts them. The earlier run stays counted.

The manifest field alone does not reach every surface. The database-backed surfaces read the columns
of a run record. `rerunOf` thus joins the run record as its own column, mirrored at record time
beside `target`. A row older than the column reads as an ordinary run and stays counted.

### Out of scope

A serve run-view button that reruns a run's non-passing scenarios waits for a later item. The button would call the same
selection logic. The command line needs to settle that logic first.

### Work breakdown

| Unit | Content |
|---|---|
| 1 | Read the earlier run, local or store URI, and collect the cells that did not pass or did not apply |
| 2 | Name and cell filter (per-engine lists, coordinate allow list) before the self-declaring check, the not-found list, and the snapshot-hash warning |
| 3 | `--rerun-failed` flag, the target check, `rerunOf` and `notFound` with a schema bump, and the exit-code rule |
| 4 | Run record column, and `stats`, `flakiness`, `audit --history` skip rerun runs by default |
| 5 | `docs/cli.md`, `docs/reporting.md`, and their `docs/ja/` mirrors |

## Alternatives considered

- **A script that builds `--scenario` from the manifest.** This works for whole files. It breaks on
  data rows, because no flag selects one row. Each team would also keep its own copy.
- **Automatic retry inside the run.** The roadmap README lists it under *Not adopting*.
  A retry can hide a flaky scenario. This item keeps a human in the loop and records the link. The original
  result stays visible in its own run.
- **Count rerun runs and mark them.** The flip stays visible. A reader can attribute it.
  The score reads verdicts and not marks. A repaired environment would still rank the scenario as flaky.
- **Select by `--tag`.** A tag describes a scenario. It never describes the outcome of one run, so it
  cannot express "did not pass on Tuesday".
- **Match rows by index alone.** A reordered data file would pair a result with the wrong row. Matching
  on the full recorded name reports a changed row as not found, which is safer.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1: read the earlier run and collect the cells that did not pass or did not apply
- [x] Unit 2: name and cell filter, not-found list, snapshot-hash warning
- [x] Unit 3: `--rerun-failed` and target check, `rerunOf` and `notFound` in reports, exit-code rule
- [x] Unit 4: run record column, and rerun runs skipped by default
- [x] Unit 5: docs in both languages

Log:

- 2026-12-08 — All five units landed together ([#2834](https://github.com/bajutsu-e2e/bajutsu/pull/2834)).
  `bajutsu run --rerun-failed <run>` reads the earlier manifest without writing to it.
  It reruns the scenarios, data rows, and matrix cells that did not pass.
  The new manifest records `rerunOf` and `notFound` (schema 29).
  A not-found or not-applicable cell makes the rerun `ok: false` and exit 1.
  Every report, the CI summary, and the webhook carry that verdict.
  `flakiness`, `audit --history`, `stats`, and the serve panels skip reruns by default.
  `--include-reruns` counts them. The `serve` run view has no rerun button.

## References

- [BE-0370](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel.md): records a cancelled scenario as not passing.
- [BE-0021](../BE-0021-ai-triage/BE-0021-ai-triage.md): `triage --rerun` reruns one patched scenario.
- [BE-0110](../BE-0110-evidence-store-uri/BE-0110-evidence-store-uri.md): the evidence-store URI form.
- [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md) and
  [BE-0102](../BE-0102-run-stats-dashboard/BE-0102-run-stats-dashboard.md): `flakiness` and the stats dashboard.
- [BE-0404](../BE-0404-collapse-project-layer/BE-0404-collapse-project-layer.md): the recorded `target`.
- [BE-0428](../BE-0428-multi-target-scenario-execution/BE-0428-multi-target-scenario-execution.md): self-declaring scenarios.
- [BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure.md): the `notApplicable` records.
- [BE-0513](../BE-0513-declarative-hook-conditions/BE-0513-declarative-hook-conditions.md): conditional `setup` and `cleanup` blocks.
- [`roadmaps/README.md`](../README.md): the *Not adopting* entry on automatic retry.
