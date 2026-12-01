**English** · [日本語](BE-XXXX-hook-annotations-in-report-ja.md)

# BE-XXXX — Attach external tools' findings to a run as annotations that never affect the verdict

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-XXXX](BE-XXXX-hook-annotations-in-report.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Approved** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| Topic | Verification & coverage |
| Related | [BE-0040](../BE-0040-ai-assertions/BE-0040-ai-assertions.md), [BE-0099](../BE-0099-webhook-run-notifications/BE-0099-webhook-run-notifications.md), [BE-0196](../BE-0196-ai-usage-cost-ledger/BE-0196-ai-usage-cost-ledger.md), [BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary.md), [BE-0392](../BE-0392-scenario-before-after-hooks/BE-0392-scenario-before-after-hooks.md), [BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure.md), [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks.md), [BE-0492](../BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy.md), [BE-0501](../BE-0501-scenario-command-hooks/BE-0501-scenario-command-hooks.md) |
<!-- /BE-METADATA -->

## Introduction

A run's pass or fail comes from deterministic assertions alone. Teams also run reviews outside that verdict. Examples are an accessibility checker, a perceptual comparison of screenshots, a human reviewer, and a generative model that judges whether a layout looks broken.

This item lets an `afterScenario` or `afterRun` hook write such findings as annotation files. Bajutsu validates the files, masks them, and stores them in the run directory. It then shows them in `report.html` and in `serve`, under a heading that says they are not part of the verdict.

An annotation never changes the manifest's `ok`, the exit code, or the JUnit and Common Test Report Format (CTRF) results. Bajutsu calls no model and reads no annotation when it decides the verdict. It parses a file that a hook wrote and nothing more, so prime directive 1 (AI never judges) holds by construction.

## Motivation

Some qualities resist a deterministic assertion. Examples are whether a message reads well, whether a footer overlaps the body, and what an accessibility checker reports. Teams review these anyway, with tools Bajutsu does not run.

Today those findings live elsewhere, apart from the run that produced them. A reader cannot tell which run, scenario, or screenshot a finding concerns without searching.

Hooks already receive the run directory through `BAJUTSU_RUN_DIR`, so a hook can write a file next to the evidence. Bajutsu does not read that file, and no report shows it.

A finding cannot join the verdict. [BE-0040](../BE-0040-ai-assertions/BE-0040-ai-assertions.md) stays Deferred because a model that decides pass or fail makes the verdict non-reproducible. This item takes the other path: Bajutsu displays the finding and never decides on it.

**The outcome to check after shipping.** A hook writes an annotation with status `concern` and a link to a screenshot. The scenario's section in `report.html` then shows that annotation beside the screenshot. The verdict stays the same as in a run whose hook wrote no annotation. The comparison covers the manifest `ok` and each scenario's status, the exit code, and each test's status in JUnit and CTRF. It normalizes timing fields and the run id first.

## Detailed design

The design has five units. Each unit owns one concern, and no two overlap.

### 1. The channel: where a hook writes

Every `afterScenario` and `afterRun` entry gets a new environment variable, `BAJUTSU_ANNOTATIONS_DIR`. It names a fresh, empty directory, as `BAJUTSU_OUTPUT` names a fresh file. A hook writes up to a capped number of `<name>.json` files there.

- **The phase sets the scope.** Files from an `afterScenario` entry belong to that scenario. Files from an `afterRun` entry belong to the run. A file cannot claim a different scope.
- **The directory works under `sandbox`.** [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks.md) leaves `BAJUTSU_RUN_DIR` unset there and mounts the raw `out/` area writable. The annotations directory is a directory under that `out/` area, and Bajutsu rewrites `BAJUTSU_ANNOTATIONS_DIR` to its path inside the container. Bajutsu hands the directory to the container's user (`grant_container_access`) the same way it hands over the `BAJUTSU_OUTPUT` file, so a root worker's `nobody` container can write into it.
- **The worker controls evidence access.** The `sandbox` mode of [BE-0492](../BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy.md) keeps a distrusted config's commands away from the host. Run evidence includes screenshots, video, and archives that Bajutsu writes without masking. The container also keeps outbound network access. A command that reads the run directory can send that evidence elsewhere. Hence the config cannot turn the mount on. `worker.yaml` gains an optional `sandboxEvidence` list that names config sources (`uploaded`, `remote`, `operator`). The list is empty by default.
- **A listed source gets a mount.** Bajutsu mounts the run directory read-only as it starts a target's container. That container serves the whole run. Bajutsu first creates the run directory owner-only (`prepare_run_dir`), because Docker would create a missing bind-mount source as root. It points `BAJUTSU_RUN_DIR` at the mount for `afterScenario` and `afterRun` entries alone. The container cannot change any evidence through a read-only mount. Every entry in the container can still read the mount, whatever its phase. The variable names the path for after-phase entries, and it is not an access boundary.
- **No mount otherwise.** Bajutsu skips the mount for a source that the list leaves out. A root worker gets no mount either. Its `nobody` container cannot read the owner-only run directory. In both cases Bajutsu leaves `BAJUTSU_RUN_DIR` and `BAJUTSU_SCENARIO_DIR` unset and logs a warning. The hook can still write annotations, but it cannot read the evidence.
- **The scenario's evidence directory.** An `afterScenario` entry also gets `BAJUTSU_SCENARIO_DIR`, the scenario's directory inside the run directory, as a container path under `sandbox`.
- **No other phase gets the variable.** A `beforeRun` or `beforeScenario` entry has no evidence to review yet.
- **A run with no artifact sink gets no variable.** A run whose hooks have no run artifact writer (`repl`) sets no `BAJUTSU_ANNOTATIONS_DIR`, since Bajutsu has nowhere to store the annotations. The ingest in unit 3 writes through that sink alone.

### 2. The schema

Each file holds one JSON object. Bajutsu validates it against a schema and requires nothing beyond that.

```json
{
  "source": "layout-review",
  "items": [
    {
      "id": "layout_intact",
      "status": "concern",
      "note": "The footer overlaps the body text.",
      "evidence": ["after.png"]
    }
  ]
}
```

| Field | Rule |
|---|---|
| `source` | A short string naming the tool or reviewer. Shown as the label, escaped on display like `note`, in text and attribute context alike. |
| `items[].id` | A short identifier, unique within the file, escaped on display the same way. |
| `items[].status` | `ok`, `concern`, `info`, or `error`. `error` means the reviewing tool failed, not the app. |
| `items[].note` | Plain text. Bajutsu escapes it on display and never renders markup. |
| `items[].evidence` | Optional paths inside the run directory, relative to the scenario's directory for an `afterScenario` entry and to the run directory for an `afterRun` entry. A path that resolves outside the run directory, or names no regular file, is dropped with a warning. Bajutsu escapes the path text it renders, the same way. |

The status words avoid `pass` and `fail` on purpose. Next to the verdict, a `fail` reads as a verdict. That misreading is what this item exists to prevent. The file size, the number of files per entry, the item count, and the note length have caps. Bajutsu reads the files in sorted name order, and a file past the file-count cap is recorded as skipped like any other refusal.

### 3. Ingest and storage

After an entry ends, Bajutsu reads the directory and validates each file. Bajutsu opens each file the way [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks.md) opens a raw log. It refuses a symbolic link or any file that is not a regular file. It accepts a `<name>` that is a single safe path segment, ignores subdirectories, and refuses `skipped.json` as a reserved name. Bajutsu records each refusal as a skipped file. It writes the parsed, validated object, never the file's raw text. The write goes through the structured JSON write (`write_json`) of the artifact sink that [BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary.md) defines. The sink masks bound secret values in the note text. Bajutsu then removes the entry's annotations directory from the raw area.

The written file lands in one of two places under the run directory:

- `annotations/run/<owner>/<entry>/` for a run-level entry
- `annotations/[<pass>/]scenario/<NN-slug>/<owner>/<entry>/` for a scenario-level entry

| Segment | Meaning |
|---|---|
| `<pass>` | One pass of a matrix run: the engine under `--browsers`, or `run-NN` under a `runsOn` matrix ([BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure.md)). It applies to scenario-level entries alone, and a run without a matrix omits it. |
| `<NN-slug>` | The scenario's evidence id. |
| `<owner>` | The entry's target, or the fixed name `_scenario` for a scenario's own list ([BE-0501](../BE-0501-scenario-command-hooks/BE-0501-scenario-command-hooks.md)). |
| `<entry>` | The entry's name (`<alias>.<name>` for a component's entry), or its position in the list when it has none. |

Today the hook context carries the pass under `--browsers` alone. This item also hands it `run-NN` under a `runsOn` matrix. No two entries, owners, or passes then overwrite each other.

A file that fails validation does not fail the run. Bajutsu skips the file and logs a warning. It also lists the file name and the reason in that entry's own `skipped.json`, beside the annotations it accepted. The report shows what Bajutsu left out. The list stays out of the hook record, because the hook record goes into `manifest.json`.

The ingest is a pure function of the files. An offline `bajutsu report <run>` re-render reads the stored `annotations/` directory and shows the same panels. `afterRun` runs before the report assembly, so the first render already includes run-level annotations.

### 4. Presentation

`report.html` and the `serve` run view get a panel titled "External annotations (not part of the verdict)". The panel sits at scenario level and at run level.

- The panel uses a neutral color, never the green and red of the verdict.
- No annotation counts toward the pass and fail totals, and none appears in the verdict row.
- Each item shows its `source`, status, note, and evidence links. A link opens the evidence inside the run.
- A `concern` looks distinct from an `info`, yet it stays one visual step away from the verdict.

### 5. Verdict isolation

The code that computes the verdict never reads the annotations directory. The same holds for the exit code, the manifest `ok`, and the JUnit and CTRF output. A test enforces this. It runs one scenario four times: with no annotation, with an `ok` annotation, with a `concern` annotation, and with a malformed file. It asserts that the verdict is the same across the four runs: the manifest `ok` and each scenario's status, the exit code, and each test's status in JUnit and CTRF, with timing fields and the run id normalized.

The hook's own exit code keeps the meaning that [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks.md) gives it. A reviewing tool that exits nonzero on a finding would fail the scenario under `afterScenario`, or make the run exit 2 under `afterRun`. A hook script reports findings through the annotation file and reserves a nonzero exit for a tool it could not run at all. A tool that ran and could not reach a conclusion is an `error` item, which leaves the verdict alone. The documentation shows an example.

### Out of scope

- **Feeding `usage` into the AI usage ledger.** An earlier sketch carried a `usage` object so the ledger from [BE-0196](../BE-0196-ai-usage-cost-ledger/BE-0196-ai-usage-cost-ledger.md) could record a hook's token spend. The ledger records calls that Bajutsu measured itself. Bajutsu never observed a figure that a hook reports. Recording it would let the ledger vouch for the figure. A later item can add a labeled source if teams ask.
- **Writing annotations from a scenario step or from `record`.** The two hook phases alone write annotations.
- **Any use of an annotation as a gate.** A team that wants a finding to block a merge writes a deterministic assertion for it.

## Alternatives considered

- **AI assertions ([BE-0040](../BE-0040-ai-assertions/BE-0040-ai-assertions.md)).** A model decides the verdict, which prime directive 1 rules out. This item shares BE-0040's goal of covering qualities that resist assertions. It puts no model in Bajutsu and gives no annotation any effect on the verdict.
- **Do nothing.** Findings from reviews outside the verdict stay scattered across other tools, apart from the run's evidence.
- **Let the config turn on the evidence mount.** A field under `hooks.sandbox` would keep the choice beside the reviewing tool. The sandbox distrusts the config, though, so a hostile config would set the field itself.
- **Send the findings out through `notify` ([BE-0099](../BE-0099-webhook-run-notifications/BE-0099-webhook-run-notifications.md)).** A webhook posts a summary elsewhere. The finding then sits away from the run's screenshots, so a reader cannot see both together.
- **Keep `pass` and `fail` as the status words.** They match what a checker reports. A `fail` on a run page reads as the run's verdict, though. The four neutral words cost a small mapping in the hook script and remove that reading.
- **Store annotations in `manifest.json`.** The manifest carries the verdict. A separate directory keeps the verdict file free of anything an external tool wrote.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [ ] Channel: `BAJUTSU_ANNOTATIONS_DIR` for `afterScenario` and `afterRun`, and `BAJUTSU_SCENARIO_DIR` for `afterScenario`.
- [ ] Sandbox: the directory's hand-over to the container's user, and the read-only run-directory mount for a source that `sandboxEvidence` lists (none for a root worker).
- [ ] Schema, validation, and caps, with skipped files recorded in each entry's own `skipped.json`.
- [ ] Ingest into `annotations/` through the artifact sink, the `run-NN` pass for a `runsOn` matrix, and the offline re-render.
- [ ] Report and `serve` panels, with the neutral styling.
- [ ] Verdict-isolation test, and the documentation with the exit-code example (`docs/` and `docs/ja/`).

## References

- [DESIGN §2 / §3.1](../../DESIGN.md)
- [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks.md): the hook phases, the environment, and the raw-to-masked copy this item reuses.
- [BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary.md): the artifact sink that masks the note text.
