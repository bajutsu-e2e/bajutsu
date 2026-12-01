**English** · [日本語](BE-XXXX-hook-annotations-in-report-ja.md)

# BE-XXXX — Gather chosen `hooks` logs into the report as annotations that never affect the verdict

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-XXXX](BE-XXXX-hook-annotations-in-report.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Approved** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| Topic | Verification & coverage |
| Related | [BE-0040](../BE-0040-ai-assertions/BE-0040-ai-assertions.md), [BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary.md), [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks.md), [BE-0501](../BE-0501-scenario-command-hooks/BE-0501-scenario-command-hooks.md) |
<!-- /BE-METADATA -->

## Introduction

The `hooks` block of a config names external commands that run before or after a scenario or a run. [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks.md) introduced that block. This item lets an `afterScenario` or `afterRun` entry carry an annotation name under a new `annotate` key.

`report.html` gathers the named entries into a panel titled "Annotations (not part of the verdict)". Each row shows the name, how the command ended, and a link to that entry's log file.

Bajutsu does not parse the log, and it defines no schema for recording an annotation. An annotation entry may exit nonzero or time out, and the run's verdict stays the same.

## Motivation

A run's pass or fail comes from deterministic assertions alone. Teams also review outside that verdict. Examples are an accessibility checker and a perceptual comparison of screenshots. Another is a generative model that judges layouts.

An `afterScenario` entry can already run such a tool. Bajutsu saves the command's standard output and standard error in the run directory. The report links that log under `hook commands`. Two problems remain.

- The block covers the whole run. Review findings mix with teardown logs, such as stopping a server or deleting data. A reader has to search for the scenario a finding concerns.
- A reviewing tool that exits nonzero on a finding fails the scenario, as any `hooks` command does. Avoiding that takes a wrapper script that discards the exit code.

Receiving findings through a schema that Bajutsu defines does not solve this. External tools each have their own output format. Matching a schema takes a change to the tool or a conversion script. Teams cannot keep up that work as the number of tools grows.

**The outcome to check after shipping** is as follows. Suppose an `afterScenario` entry carries `annotate` and runs a tool that exits nonzero. The scenario's section of the report then shows the name, the exit code, and a link to the log. The tool needs no change. The run's verdict stays the same as in a run without the entry.

## Detailed design

The design has four units.

### 1. The config key

A `hooks` entry gains an optional string key, `annotate`. Its value is the name the report shows.

```yaml
targets:
  web:
    hooks:
      afterScenario:
        - cmd: "a11y-check --scenario \"$BAJUTSU_SCENARIO\""
          annotate: Accessibility
```

| Rule | Detail |
|---|---|
| Where it applies | `afterScenario` and `afterRun` entries. As with `on`, a `before` list that carries it fails to load. |
| Value | A non-empty string. Several entries may share one name. |
| Combination | `use`, `on`, `when`, `timeout`, `mask`, and the other existing keys keep their meaning. |
| Where it is declared | The target's config, a scenario's own `hooks` ([BE-0501](../BE-0501-scenario-command-hooks/BE-0501-scenario-command-hooks.md)), and a `hooks` component |

The external tool owes Bajutsu nothing. Its standard output and standard error become the annotation's log as they are. For a tool that writes its result to a file, the entry's command prints that file.

### 2. How an entry's ending counts

What the command does while it runs never fails the scenario or the run for an `annotate` entry.

| What happened | Effect on the verdict | Shown in the panel |
|---|---|---|
| Exit 0 | None | Exit code 0 |
| Nonzero exit | None | The exit code |
| `timeout` exceeded | None | Timed out |
| A refusal before the command starts (the worker's policy, an unknown `use`) | Fails, as in BE-0491 | The reason |
| A malformed `$BAJUTSU_OUTPUT` file | Fails, as in BE-0491 | The reason |

The last two rows keep failing. Each comes from a mistake in the config or the setup, not a review. Entries that lack the key behave as before.

A broken reviewing tool thus leaves the run passing. A reader notices through the exit code and the log. A team that requires the tool to run checks that in a separate entry that lacks the key.

### 3. The record

The run's `manifest.json` already holds a record for each `hooks` entry. Each record of an `annotate` entry adds the name and how the command ended: an exit code or a timeout.

Log capture reuses BE-0491 unchanged. Bajutsu writes the log under `hooks/`. The artifact sink of [BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary.md) masks secret values on the way. This item adds no directory, environment variable, or file format.

An offline `bajutsu report <run>` can draw the same panel again from the manifest alone.

### 4. Presentation

`report.html` gains the panel titled "Annotations (not part of the verdict)".

- An `afterScenario` entry appears in its scenario's section. An `afterRun` entry appears at run level.
- Each row shows the name, the entry's label, how the command ended, and the log link.
- The panel uses neutral styling, never the green and red of the verdict. No row counts toward the pass and fail totals.
- The name comes from a config, so the report escapes it like any other label.
- An entry that `on` or `when` skipped does not appear in the panel. The existing `hook commands` block still records the skip.

The `hook commands` block keeps listing annotation entries too. The JUnit and Common Test Report Format (CTRF) outputs carry no annotation.

A test pins this isolation. It runs one scenario four times. The first run has no annotation entry. The others end it with exit 0, exit 1, and a timeout. Three results must match every time: the manifest `ok`, each status, and the exit code.

### Out of scope

**Interpreting a log.** Bajutsu reads no status, severity, or finding count from it.

**Links to other files a tool writes.** HTML reports and images stay out. Opening external HTML in `serve` would need separate protection against running scripts.

**More input for a reviewing tool** stays out too. This item adds no variable for the scenario's evidence directory. A `sandbox` container gets no new access. A `sandbox` command still cannot read any of it.

**An annotation as a gate** is not offered. To block a merge on a finding, a team writes a deterministic assertion. An entry that lacks the key also works.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Define an annotation schema for a JSON file | Each external tool needs a change or a conversion script. Bajutsu would also maintain schema versions, validation, and caps. |
| Link every file that lands in a dedicated directory | Each tool needs an output path. Masking and safe serving of arbitrary formats come on top. |
| Use the existing `hook commands` block as it is | Findings mix with teardown logs. A nonzero exit fails the scenario. |
| Fail on a nonzero exit, as an ordinary entry does | Many tools report findings through a nonzero exit. Each would need a wrapper script. |
| AI assertions ([BE-0040](../BE-0040-ai-assertions/BE-0040-ai-assertions.md)) | A model would decide the verdict, which prime directive 1 rules out. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [ ] The `annotate` config key and its load-time checks.
- [ ] Keeping an annotation entry's ending off the verdict, with its test.
- [ ] The name and the ending in the manifest record.
- [ ] The report panel and the documentation (`docs/` and `docs/ja/`).

## References

- [DESIGN §2 / §3.1](../../DESIGN.md)
- [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks.md): the phases, how an entry fails, and the log capture this item reuses.
- [BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary.md): the artifact sink that masks the log.
