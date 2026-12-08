# Run outputs

A `bajutsu run` writes one run directory under the runs root, `runs/` by default. This page covers the directory tree and the `manifest.json` fields. It also covers the JUnit, CTRF, and HTML exports and the exit codes. To choose which evidence a step records, see [evidence](../guides/evidence.md).

Source: `bajutsu/common/report/`, `bajutsu/common/run_meta/`, `bajutsu/common/evidence/`

## Directory tree

A run of `ok.yaml` (two scenarios) on the `fake` backend, with `--runs-dir runs`:

```text
runs/20261208-124150/
  manifest.json          the run's single source of truth
  report.html            self-contained report
  junit.xml
  ctrf.json
  scenario.yaml          the executed scenarios, as normalized YAML
  00-ok/                 scenario sid: index, then the source file stem
    result.json          this scenario's entry, written when it ends
    step0/elements.json  per-step evidence
  01-ok/
    result.json
    step0/elements.json
```

| Path | Meaning |
|---|---|
| `<runId>` | UTC start time as `YYYYmmdd-HHMMSS`. `bajutsu audit` prefixes it with `audit-`. |
| `<sid>` | `NN-<stem>`: the zero-padded run-order index, a hyphen, then the scenario file's stem. Characters unsafe in a URL path become `_`. A scenario with no source file uses a slug of its name instead: lowercase ASCII letters and digits with `-` between runs. Either part is capped at 60 characters. |
| `<sid>/step<N>/` | Evidence of step `N`, counted from 0. |
| `<engine>/<sid>/` | A `--browsers` pass nests every scenario under its engine. A `runsOn` matrix nests under `run-NN`. The scenario's `evidence_prefix` records which. |
| `result.json` | `{ "schemaVersion": N, "scenario": {...} }`: the scenario entry of the manifest. A run killed midway still leaves one per finished scenario. |

The runs root is a plain directory. `--runs-dir` changes it, and `--zip` also writes `runs/<runId>.zip`.

## Evidence files

Which of these exist depends on the `capture` tokens in force. A step records `before.png` and `after.png` for `screenshot.before` and `screenshot.after`.

| Kind | File | Scope |
|---|---|---|
| `screenshot` | `step<N>/before.png`, `step<N>/after.png` | Step |
| `elements` | `step<N>/elements.json`: the element tree, masked | Step |
| `rawTree` | `step<N>/hierarchy.raw.<ext>`, `hierarchy.parsed-input.<ext>` | Step |
| `actionLog` | No file: the `actuations` of each step in `manifest.json` | Step |
| `video` | `scenario.mp4` on iOS and Android, `scenario.webm` on web | Scenario |
| `deviceLog` | `device.log` | Scenario |
| `appTrace` | `appTrace.raw` and `appTrace.json` | Scenario |
| `network` | `network.json`: observed exchanges, each with `startedAt` | Scenario |
| wait diagnostics | `wait-timeout.json` on a `for` wait that times out, `render-settle.json` for `renderSettled` | Step |
| `visual` | `baseline-<name>` and, on a mismatch, `diff-<name>` | Assertion |
| `saveEvents` | `events.json`, beside `network.json` | Scenario |
| `--trace-driver` | `driver_trace.json` | Scenario |
| app crash | `app-crash/`: the platform's own crash report | Run |

Text files pass the redactor first, so a configured secret never lands on disk.

## manifest.json

`schemaVersion` is the render-model version: 28. A loader reads only the fields it knows. An older run stays readable, and a section it lacks reads as not captured.

| Key | Meaning |
|---|---|
| `schemaVersion` | Render-model version |
| `runId` | The run directory name |
| `ok` | `true` when every scenario passed. A run whose every run was not applicable is `false`. |
| `backend` | The actuators that drove the run, joined by `, ` |
| `sourceName` | The label the report's YAML toggle shows |
| `target` | The target the run ran |
| `label` | The `--label` history tag |
| `scenarios` | One entry per scenario run, below |
| `provenance` | Identity stamp, below |
| `requestHeaders` | Each header injected into web requests and its scope, never a value |
| `matrix` | Engine by scenario verdict grid, present only on a `--browsers` run |
| `runMatrix` | Scenario by `runsOn` coordinates grid |
| `notApplicable` | Runs no available device could satisfy; neither pass nor fail |
| `redactionRules` | How often each `redact.patterns` rule matched, never what it matched |

`provenance` holds `scenarioHash`, `toolVersion`, `gitRevision`, and `configSource` for a Git config. `scenarioHash` is a SHA-256 of the executed scenario plus fixture digests. `targets.<name>` records the build and source each target ran. `toolSource` records Bajutsu's own commit. Equal hashes group runs for flakiness analysis.

### Scenario entry

| Key | Meaning |
|---|---|
| `scenario`, `ok`, `failure` | Name, verdict, and the first failure as `step N (action): reason` |
| `sid`, `evidence_prefix` | Directory name and the subtree a matrix pass wrote under |
| `steps` | Step entries, below |
| `expect_results` | One result per scenario-level `expect`: `ok`, `kind`, `detail`, `reason` |
| `before_outcomes`, `after_outcomes` | Step outcomes of the `setup` and `cleanup` phases, each numbered from 0 |
| `after_verdict` | `success` or `failure`: the outcome `cleanup` rules dispatched on, empty with no rules |
| `artifacts` | Scenario-level artifacts such as the video |
| `backend`, `engine` | Actuator and, on `--browsers`, rendering engine. Both are empty on a multi-target scenario. |
| `device`, `device_name`, `device_runtime` | Device id, model, and OS runtime |
| `target_devices` | One device row per target of a multi-target scenario |
| `coordinates`, `run_coordinates` | The `runsOn` coordinates of this run |
| `duration_s` | Wall-clock seconds |
| `video_anchor_s`, `target_video_anchors` | Epoch instant the video starts; subtract it from a `started_at` to seek |
| `expect_alerts`, `expect_actuations`, `dropped_expect_actuations` | System prompts cleared and gestures made while `expect` ran |
| `channel_notes`, `channel_degraded` | What the driver's read channel did, and why it had fallen back |
| `device_notes`, `skipped_captures`, `ignored_settings`, `injected_contexts` | Disclosures: what the run observed, could not capture, went without, or injected |
| `interactive` | Non-empty after a `run --step` command; forces the scenario to fail |

### Step entry

| Key | Meaning |
|---|---|
| `index`, `action`, `target` | Position, action name, and the declared target that ran it |
| `ok`, `reason` | Verdict and failure reason |
| `duration_s`, `started_at` | Seconds taken; absolute epoch start |
| `assertion_results` | Results of an inline `assert` |
| `artifacts` | Entries of `name`, `kind`, `provider`, `depicts`, and `target`. `depicts` is `<driver>:<moment>`; equal values mean the same screen. |
| `alerts`, `system_alert` | Prompts the guard cleared, and the button a `handleSystemAlert` step tapped |
| `actuations`, `dropped_actuations` | What the driver did: gesture, channel, coordinates, and their unit |
| `generated` | Value a `generate` step produced |
| `warnings` | Non-fatal notes such as a wall-clock jump during `totp` |
| `parallel_exchanges` | One record per request of a `parallel` step |
| `while_runs`, `while_checks` | Body run count and every condition check of a `while` step |
| `app_crashed` | `true` when the driver confirmed the app crashed |

The disclosure fields are evidence only: no verdict reads them.

## JUnit and CTRF

Both are projections of the same results, rewritten with the manifest.

| Manifest | `junit.xml` | `ctrf.json` |
|---|---|---|
| Scenario | `<testcase name classname="bajutsu">`; with an engine `classname="bajutsu.<engine>"` | `results.tests[]` with `name`, `status`, `duration` in ms |
| Failed scenario | `<failure message>` with one line per step, `expect`, `setup`, and `cleanup` | `message`, and `trace` with the same lines |
| Step | Inside the failure text | `steps[]`: `name`, `status`, and `extra` with `index`, `duration`, `reason`, `artifacts` |
| Engine and coordinates | Suffix in the name: `login [webkit]` | The same suffix, plus `browser` |
| Not applicable | `<skipped message="not applicable: ...">` | `status: skipped` |
| Artifacts | None | `attachments[]` with `name`, `contentType`, `path` |
| Backend, `sid`, phases, disclosures | `bajutsu.ignoredSettings` and `bajutsu.injectedContexts` properties | `extra` of each test |
| Provenance | None | `tool.version` and `environment.commit` |

CTRF has `reportFormat: "CTRF"`, `specVersion`, `generatedBy`, and `results`. `results` holds `tool`, `summary`, and `tests`. The summary counts tests by status and gives `start`, `stop`, and `duration`.

## report.html and regeneration

`report.html` is one self-contained file. `bajutsu report <runId|path>` rewrites it, `junit.xml`, and `ctrf.json` from the stored run. It uses the current template and needs no device. It never recomputes a verdict. `--all` covers every run under `--runs`.

## Exit codes

| Code | `run` | Other commands |
|---|---|---|
| 0 | Every scenario passed | Success |
| 1 | A scenario failed, including a scenario rejected by capability preflight | `lint` finding; `doctor` grade Blocked |
| 2 | Usage, config, or scenario-load error before any device work; or a failed `afterRun` hook | The same class of error |

`run` prints `PASS` or `FAIL` and the manifest path as its last line.
