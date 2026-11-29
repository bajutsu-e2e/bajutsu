**English** · [日本語](BE-XXXX-rerun-failed-scenarios-ja.md)

# BE-XXXX — Rerun the scenarios that did not pass in an earlier run, on the user's request

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-XXXX](BE-XXXX-rerun-failed-scenarios.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Approved** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| Topic | Authoring experience |
| Related | [BE-0370](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel.md), [BE-0021](../BE-0021-ai-triage/BE-0021-ai-triage.md), [BE-0110](../BE-0110-evidence-store-uri/BE-0110-evidence-store-uri.md), [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md), [BE-0102](../BE-0102-run-stats-dashboard/BE-0102-run-stats-dashboard.md) |
<!-- /BE-METADATA -->

## Introduction

`bajutsu run --rerun-failed <runId>` starts a new run from an earlier run's results. The new run holds
the scenarios and data rows that did not pass in the earlier run. It holds no others. A cancelled
scenario counts as one that did not pass.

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
exits non-zero. A rerun never reports green for scenarios it did not run.

## Detailed design

The design has four units. The first reads the earlier run. The second maps its entries onto the
current suite. The third starts and records the new run. The fourth keeps the rerun out of the
flakiness statistics.

### Reading the earlier run

`--rerun-failed` takes a run ID or an evidence-store Uniform Resource Identifier (URI). A store URI
looks like `s3://bucket/runs/<runId>`. The form comes from
[BE-0110](../BE-0110-evidence-store-uri/BE-0110-evidence-store-uri.md), which defined it for uploads.
A bare ID resolves under the local `runs/` directory. The command reads a store URI without writing.

The command reads the earlier run's `manifest.json`. It collects every scenario entry whose verdict
is not a pass. A run stopped abruptly before it finished leaves no `manifest.json`.
The command refuses such a run with an error that names the missing file.
That run records its unstarted scenarios nowhere, so the command cannot know the full set.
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

Suppose the earlier run passed everything. The command says so and exits 0.
It creates no run.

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
The current scenario gets the same hash at the same point.
That point comes after the run folds in the target's `setup` and `cleanup` steps.
It also comes after the run decides the conditional blocks. A scenario the author did not edit thus hashes the same. When the two differ, the command warns that the
definition changed after that run. The manifest schema does not change. The warning does not stop the rerun, because checking a fix is
the usual reason to rerun.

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
A file outside the collected set never refuses the rerun. `--tag` and `--exclude` still
apply as further filters.

The target comes from `--target`, or from the earlier run's manifest when it recorded one.
The command refuses a `--target` that differs from the recorded target.
Such a rerun would confirm a different app than the one that did not pass.

### Starting and recording the new run

The new run is an ordinary run with a new run ID. Its manifest gains one additive field,
`rerunOf: <runId>`. A manifest without the field reads as before, so existing readers need no change.
The command never opens the earlier run's directory or its store objects for writing.

The exit code follows the new run's verdict. A scenario in the "not found" list counts as not passing.
The command exits non-zero whenever that list is non-empty.
This follows prime directive 2.
A run that skipped what the user asked for must not look green.
The verdict stays the result of the deterministic assertions. No model call enters this path.

### Treatment in `stats` and `flakiness`

[`flakiness`](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md) groups
runs by `scenarioHash` and ranks scenarios by how often the verdict flips. The hash covers the whole run's
scenario list. A rerun of a subset forms its own group, apart from the full original run.
Two cases still mix a rerun into a group with a real verdict history. Repeated reruns of the same
subset share one group. A rerun of a run where every scenario did not pass shares the original's
group. In both cases a deliberate rerun reads as a flip from fail to pass.
The score rises although the user reran on purpose. By default, `flakiness`, `audit --history`, and the
[stats dashboard](../BE-0102-run-stats-dashboard/BE-0102-run-stats-dashboard.md) skip runs that carry
`rerunOf`. An opt-in flag counts them. The earlier run stays counted.

### Out of scope

A serve run-view button that reruns a run's non-passing scenarios waits for a later item. The button would call the same
selection logic. The command line needs to settle that logic first.

### Work breakdown

| Unit | Content |
|---|---|
| 1 | Read the earlier run, local or store URI, and collect the cells that did not pass |
| 2 | Name and cell filter before the self-declaring check, the not-found list, and the snapshot-hash warning |
| 3 | `--rerun-failed` flag, the target check, `rerunOf` in the manifest, and the exit-code rule |
| 4 | `stats`, `flakiness`, and `audit --history` skip rerun runs by default |
| 5 | `docs/cli.md`, `docs/reporting.md`, and their `docs/ja/` mirrors |

## Alternatives considered

- **A script that builds `--scenario` from the manifest.** This works for whole files. It breaks on
  data rows, because no flag selects one row. Each team would also keep its own copy.
- **Automatic retry inside the run.** The roadmap README lists it under *Not adopting*.
  A retry can hide a flaky scenario. This item keeps a human in the loop and records the link. The original
  result stays visible in its own run.
- **Select by `--tag`.** A tag describes a scenario. It never describes the outcome of one run, so it
  cannot express "did not pass on Tuesday".
- **Match rows by index alone.** A reordered data file would pair a result with the wrong row. Matching
  on the full recorded name reports a changed row as not found, which is safer.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [ ] Unit 1: read the earlier run and collect the scenarios that did not pass
- [ ] Unit 2: name and cell filter, not-found list, snapshot-hash warning
- [ ] Unit 3: `--rerun-failed`, `rerunOf`, exit-code rule
- [ ] Unit 4: `stats`, `flakiness`, and `audit --history` skip rerun runs by default
- [ ] Unit 5: docs in both languages

## References

- [BE-0370](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel.md): records a cancelled scenario as not passing.
- [BE-0021](../BE-0021-ai-triage/BE-0021-ai-triage.md): `triage --rerun` reruns one patched scenario.
- [BE-0110](../BE-0110-evidence-store-uri/BE-0110-evidence-store-uri.md): the evidence-store URI form.
- [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md) and
  [BE-0102](../BE-0102-run-stats-dashboard/BE-0102-run-stats-dashboard.md): `flakiness` and the stats dashboard.
- [`roadmaps/README.md`](../README.md): the *Not adopting* entry on automatic retry.
