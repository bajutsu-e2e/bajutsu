# Run outputs

A [`bajutsu run`](generated/cli.md#bajutsu-run) writes one run directory under the runs root, `runs/` by default. This page covers the directory tree and the `manifest.json` fields. It also covers the JUnit, Common Test Report Format (CTRF), and HTML exports and the exit codes. To choose which evidence a step records, see [evidence](../guides/evidence.md).

## Directory tree

A run of `ok.yaml` (two scenarios) on the `fake` backend, with `--runs-dir runs`:

```text
runs/20261208-124150/
  run.json               the plan, written as the run starts
  manifest.json          the run's single source of truth, written when the run ends
  report.html            self-contained report
  junit.xml
  ctrf.json
  scenario.yaml          the scenarios that ran, as normalized YAML
  00-ok/                 scenario sid: index, then the source file stem
    result.json          this scenario's entry, written when it ends
    step0/elements.json  per-step evidence
  01-ok/
    result.json
    step0/elements.json
```

| Path | Meaning |
|---|---|
| `<runId>` | UTC start time as `YYYYmmdd-HHMMSS`. `bajutsu audit` prefixes it with `audit-`. See [`new_run_id`](../../bajutsu/common/run_meta/id.py). |
| `run.json` | `schemaVersion` (the manifest's, see [manifest versions](manifest-versions.md)), `runId`, `target`, `sourceName`, `label`, the planned `scenarios` names, and `provenance` (tool, Git, and config source). It holds no verdict. See [`abort.py`](../../bajutsu/run/abort.py). |
| `<sid>` | `NN-<stem>`: the zero-padded run-order index, a hyphen, then the scenario file's stem. Characters unsafe in a URL path become `_`. A scenario with no source file uses a slug of its name instead: lowercase `ASCII` letters and digits with `-` between runs. The stem or slug is capped at 60 characters. See [`scenario_slug`](../../bajutsu/common/orchestrator/types/_functions.py), [`evidence_sid`](../../bajutsu/common/runner/pipeline.py). |
| `<sid>/step<N>/` | Evidence of an unnamed step `N`, counted from 0. |
| `<sid>/<NNN>-<name>/` | Evidence of a step with a `name`: `NNN` is the same count, zero-padded to three digits. A name over 100 UTF-8 bytes is cut and ends with a short hash. See [`step_dir_name`](../../bajutsu/common/orchestrator/types/_functions.py). |
| `<sid>/expect/` | The screen when `expect` does not pass, with one `<target>/` folder per target in a multi-target scenario. See [what a run always captures](../guides/evidence.md#what-a-run-always-captures). |
| `<engine>/<sid>/` | A `--browsers` pass nests every scenario under its engine. A `runsOn` matrix nests under `run-NN`. The scenario's `evidence_prefix` records which. |
| `result.json` | `{ "schemaVersion": N, "scenario": {...} }`: the scenario entry of the manifest. A run stopped midway still leaves one per finished scenario. See [`_write_result`](../../bajutsu/common/runner/pipeline.py). |

The runs root is a plain directory ([`runs_root`](../../bajutsu/common/run_meta/files.py)). `--runs-dir` changes it, and `--zip` also writes `runs/<runId>.zip` ([`bajutsu run`](generated/cli.md#bajutsu-run)).

## Evidence files

Which of these exist depends on the `capture` tokens in force ([`evidence_rules.py`](../../bajutsu/common/orchestrator/evidence_rules.py)). A step records `before.png` and `after.png` for `screenshot.before` and `screenshot.after`. `<step dir>` below is the step's own directory, named as the [directory tree](#directory-tree) table shows.

| Kind | File | Scope |
|---|---|---|
| `screenshot` | `<step dir>/before.png`, `<step dir>/after.png`. See [where `before.png` comes from](../guides/evidence.md#where-beforepng-comes-from) | Step |
| `elements` | `<step dir>/elements.json`: the element tree, masked | Step |
| `rawTree` | `<step dir>/hierarchy.raw.<ext>`, `hierarchy.parsed-input.<ext>` | Step |
| `actionLog` | No file: the `actuations` of each step in `manifest.json` | Step |
| `video` | `scenario.mp4` on iOS and Android, `scenario.webm` on web | Scenario |
| `webcam` | `webcam.mp4`, recorded on the Mac with `ffmpeg` | Scenario |
| `deviceLog` | `device.log` | Scenario |
| `appTrace` | `appTrace.raw` and `appTrace.json` | Scenario |
| `network` | `network.json`: observed exchanges, each with `startedAt` | Scenario |
| wait diagnostics | `wait-timeout.json` on a `for` wait that times out, `render-settle.json` for `renderSettled`, `settle.json` for `settled` | Step |
| `visual` | `baseline-<name>` and, on a mismatch, `diff-<name>` | Assertion |
| `saveEvents` | `events.json`, beside `network.json` | Scenario |
| `--trace-driver` | `driver_trace.json` | Scenario |
| abnormal app exit | `app-crash/`: the platform's own report | Run |

`driver_trace.json` lists each step's wall time and the calls made inside it. Each call has a duration and a `category`:

| `category` | Call |
|---|---|
| `driver` | A `Driver` method. |
| `transport` | A round trip to the device, or to the app's `nativeZ` responder (`GET /zorder`). |
| `subprocess` | A command run on the computer (Android). |
| `evidence` | Evidence work on the computer. |
| `boundary` | A phase of the scenario switch, outside any step. |

An `evidence` call is one of these:

- The screenshot file write (iOS).
- The masked `elements.json` write.
- The step-chain hash, when the run reports one.

On iOS, `response.phases_ms` holds the runner's own timings in milliseconds:

| Call | Phases |
|---|---|
| Screenshot | `app_state`, `grab`, `encode`, plus `frame` when the app is in the foreground |
| Tap | `synthesis`, `ledger_log` (the runner's log lines around the touch), `resolve` (the rest) |

Under `inApp`, `synthesis` includes what the app draws while it handles the touch. The `--touch-markers` overlay is one such drawing.

`render-settle.json` and `settle.json` hold the wait's trace alone. With `cycleSettle` on, a `settled` wait writes `settle.json` after a repeating screen or a timeout. The screen-transition signal path writes none.

| Field | Meaning |
|---|---|
| `timeoutSeconds` | The wait's timeout. |
| `captures` or `polls` | Grids captured (`render-settle.json`) or trees read (`settle.json`). |
| `onsetExit`, `quietComparisons`, `maxChangedFraction` | `render-settle.json` alone: how onset ended and the quiet phase's evidence. |
| `closedBy` | What closed the wait: `quiet` or `cycle`. Null when the wait timed out. |
| `statesSeen`, `recurrences`, `overflows` | The distinct states, the returns since the last new one, and the restarts at `maxStates`. |

Text files pass the redactor first ([`redaction.py`](../../bajutsu/common/evidence/redaction.py)), so a configured secret never lands on disk.

## manifest.json

`schemaVersion` is the model version ([`SCHEMA_VERSION`](../../bajutsu/common/report/manifest.py)), one row per version on [versions](manifest-versions.md). A loader skips fields it does not know. An older run stays readable, and a section it lacks reads as not captured.

| Key | Meaning |
|---|---|
| `schemaVersion` | Render-model version |
| `runId` | The run directory name |
| `ok` | `true` when every scenario passed. A run whose every run was not applicable, and an aborted run, are `false`. |
| `aborted` | Only on an [aborted run](#aborted-runs): why it stopped |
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
| `rerunOf` | On a rerun alone: the id or store location of the run it reran |
| `notFound` | On a rerun alone: the `{ scenario, engine, coordinates }` cells it could not form again |
| `redactionRules` | How often each `redact.patterns` rule matched, never what it matched |

[`provenance`](../../bajutsu/common/run_identity/stamp.py) holds `scenarioHash`, `toolVersion`, `gitRevision`, and `configSource` for a Git config. `scenarioHash` is a `SHA-256` digest of the scenario as run plus fixture digests. `targets.<name>` records the build and source each target ran. `toolSource` records Bajutsu's own commit. Equal hashes group runs for flakiness analysis.

`provenance.unboundSecrets` lists the `evidence.secrets` names that the worker's policy left unbound. Each entry is `{name, source}`. The report shows it as a run notice. The record holds no values. It does not say whether the worker sets the variable. See [server](../guides/self-hosting/server.md).

### Executor

`provenance.executor` names who the run belongs to. It holds `kind`, `id`, `label`, and `trust`. The `kind` is `user`, `apiKey`, or `ciJob`. A CLI run is `local`, and a registered environment is `executor`. The `id` is stable. The label is a display name or a key name, never an email address. The block never enters the scenario hash or a verdict.

| `trust` | Web UI mark | Meaning |
|---|---|---|
| `attested` | ✓✓ | A registered environment signed the manifest and its files. |
| `verified` | ✓ | A key of the org signed the manifest and its files. |
| `authenticated` | ● | Serve recorded the caller it authenticated. |
| `declared` | ~ | A CLI run or an unsigned import stated it. Read it as a claim. |
| `unknown` | – | The run has no `executor`. |

A signed run also carries `originalExecutor`, the identity it ran under. Its `executor` then names the signing key and holds `keyId`, `contentDigest`, and `signature`. The key's holder wrote `originalExecutor`, so it stays a claim. An import adds `uploader` when the authenticated uploader differs from the executor. See [sign a run](../guides/self-hosting/api-keys.md#sign-a-run).

A run signed on a registered environment carries `provenance.attestation`. It names the signer with `executorId`, `orgId`, and `deployment`. A `contentDigest` and a `signature` follow. Serve adds `trust` and `executorName` on import. It may also rewrite `executor`, `originalExecutor`, `uploader`, and `source`. The signature covers none of these six fields. See [registered environments](../guides/self-hosting/executors.md).

`provenance.chain` records the step hash chain. It holds `algorithm` (`sha256`) and a `scenarios` list with one entry per scenario run. Each entry has a `key` (the evidence prefix and the `sid`), a `length`, and a `head`. A scenario's chain starts from a seed that depends on its key. Each hash covers the previous hash and one record. A record holds a step's kind, target, and verdict. It also holds the kind and result of each assertion and the digest of each evidence file. It holds no free text, because a later masking pass can rewrite text. Records run through `setup`, `steps`, `expect`, and `cleanup` in order. A last record holds the scenario's verdict and its own evidence, such as its video. Evidence binds by content and not by file name. An absent file of a type that serve keeps on import hashes as `missing`. A file of any other type hashes as `not-retained` when it exists and when it does not. An imported run still verifies. Changing, dropping, or reordering a record changes `head`. A chain that one party computed alone shows that the manifest and its files agree. A signer who omits a step can compute the chain over the shorter list.

A run that a worker supervises has a second holder of the hashes. The run prints each hash as its step ends. The worker relays it to serve through `POST /api/worker/chain`. Serve stores it under the job.

Serve compares the manifest's chain with those hashes when a run arrives through import. It refuses the run at the first record that differs. A record past the end of the manifest's chain counts as a difference. The closing record is not reported, so the comparison leaves it out. A scenario's own evidence is complete when the scenario ends.

A run with no reported hashes passes. That covers a run no worker supervised and a run whose hashes serve never received.

A dispatched worker's run never arrives through import, so serve has nothing to refuse. Serve compares when the run's files sit on the server's own disk. It audits a mismatch as `run.chain.mismatch`.

A CI job that runs `bajutsu run` itself reports its hashes under its machine login. See [the registered environments guide](../guides/self-hosting/executors.md#report-a-ci-jobs-step-hashes).

Serve writes `provenance.chainCheck` on an import. It reads `{"compared": true, "records": N}` when `N` hashes agreed. It reads `{"compared": false}` when the runner sent none.

A dispatched worker's run carries no block. Serve compares it and records a mismatch, and nothing else. No signature covers the block.

The block never enters the scenario hash or a verdict.

### Scenario entry

The keys are the fields of [`RunResult`](../../bajutsu/common/orchestrator/types/run_result.py), serialized by [`_scenario_dict`](../../bajutsu/common/report/manifest.py).

| Key | Meaning |
|---|---|
| `scenario`, `ok`, `failure` | Name, verdict, and the first error as `step N (action): reason` |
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
| `webcam_anchor_s`, `webcam_anchor_approximate` | Epoch instant the webcam clip starts, and whether that instant is a fallback rather than a measurement |
| `expect_alerts`, `expect_actuations`, `dropped_expect_actuations`, `expect_warnings` | System prompts cleared, gestures made, and web page events (as in a step's `warnings`) seen after the last step, while `expect` ran |
| `channel_notes`, `channel_degraded` | What the driver's read channel did, and why it had fallen back |
| `device_notes`, `skipped_captures`, `ignored_settings`, `injected_contexts` | Disclosures: what the run observed, could not capture, went without, or injected |
| `interactive` | Non-empty after a `run --step` command; forces the scenario to fail |

### Step entry

The keys are the fields of [`StepOutcome`](../../bajutsu/common/orchestrator/types/step_outcome.py).

| Key | Meaning |
|---|---|
| `index`, `action`, `target` | Position, action name, and the declared target that ran it |
| `declared_index` | Position in the scenario's own step list, which `index` stops matching once a nested step runs. Null on a nested, `setup`, or `cleanup` step |
| `ok`, `reason` | Verdict and reason it did not pass |
| `duration_s`, `started_at` | Seconds taken; absolute epoch start |
| `assertion_results` | Results of an inline `assert` |
| `artifacts` | Entries of `name`, `kind`, `provider`, `depicts`, `target`, `copied_from`, and `shared`. `depicts` is `<driver>:<moment>`; equal values mean the same screen. `copied_from` names the artifact whose bytes this file copies, or is null. `shared` marks a file holding several targets' evidence, as a device group's `network.json` does. |
| `alerts`, `system_alert` | Prompts the guard cleared, and the button a `handleSystemAlert` step tapped |
| `actuations`, `dropped_actuations` | What the driver did: gesture, channel, coordinates, and their unit |
| `before_screenshot` | Where `before.png` came from: `source` (`fresh` or `reused`), and `declined`, why a previous image was not copied |
| `generated` | Value a `generate` step produced |
| `warnings` | Non-fatal notes such as a wall-clock jump during `totp`. On the web, also each popup or new tab that opened, each JavaScript dialog the run dismissed, and each uncaught page error, up to 20 per step |
| `parallel_exchanges` | One record per request of a `parallel` step |
| `while_runs`, `while_checks` | Body run count and every condition check of a `while` step |
| `app_crashed` | `true` when the driver confirmed the app crashed |

The disclosure fields are merely evidence: no verdict reads them.

## JUnit and CTRF

Both are projections of the same results, rewritten with the manifest ([`junit_xml`](../../bajutsu/common/report/manifest.py), [`ctrf_json`](../../bajutsu/common/report/ctrf.py)).

| Manifest | `junit.xml` | `ctrf.json` |
|---|---|---|
| Scenario | `<testcase name classname="bajutsu">`; with an engine `classname="bajutsu.<engine>"` | `results.tests[]` with `name`, `status`, `duration` in ms |
| Scenario that did not pass | `<failure message>` with one line per step, `expect`, `setup`, and `cleanup` | `message`, and `trace` with the same lines |
| Step | Inside the `<failure>` text | `steps[]`: `name`, `status`, and `extra` with `index`, `duration`, `reason`, `artifacts` |
| Engine and coordinates | Suffix in the name: `login [webkit]` | The same suffix, plus `browser` |
| Not applicable | `<skipped message="not applicable: ...">` | `status: skipped` |
| Artifacts | None | `attachments[]` with `name`, `contentType`, `path` |
| Backend, `sid`, phases, disclosures | `bajutsu.ignoredSettings` and `bajutsu.injectedContexts` properties | `extra` of each test |
| Provenance | None | `tool.version` and `environment.commit` |

CTRF has `reportFormat: "CTRF"`, `specVersion`, `generatedBy`, and `results`. `results` holds `tool`, `summary`, and `tests`. The summary counts tests by status and gives `start`, `stop`, and `duration`.

## A rerun's report

`run --rerun-failed` writes an ordinary manifest plus `rerunOf` and `notFound`. Both fields start at `schemaVersion` 29. Other runs carry neither. The command is in [cli](cli-rerun-skill.md).

One function, [`run_ok`](../../bajutsu/common/report/manifest.py), computes the verdict, so every output agrees. A `notFound` or `notApplicable` record makes a rerun `ok: false`.

| Output | A rerun's `notFound` and `notApplicable` records |
|---|---|
| `manifest.json` | The top-level `ok` is `false` while either list has an entry. |
| `report.html` | A "rerun of" line under the title, a "not found" section, and a `FAIL` verdict. |
| `junit.xml` | One `<failure>` case per record, in place of an ordinary run's `<skipped>` case. |
| `ctrf.json` | One `failed` test per record, counted in `summary.failed`. |
| `serve` run history | The run row keeps `rerun_of`. The stats and flakiness panels skip a rerun. |

The history views of the command line skip a rerun by default. `stats`, `flakiness`, and `audit --history` take `--include-reruns` to count it ([`bajutsu stats`](generated/cli.md#bajutsu-stats)).

## Aborted runs

A device error or an unexpected exception can abort a run. `run` then writes a manifest and reports that do not pass ([`run/cli.py`](../../bajutsu/run/cli.py)). `ok` is `false`, and `aborted` holds the reason. A finished scenario keeps its verdict in its `result.json`. A scenario that raised before reaching a verdict keeps the reason it raised for. Every other scenario does not pass. JUnit and CTRF add a `run aborted` case. `SIGKILL` and an out-of-memory stop leave no time to write any of this. That directory keeps `run.json` and each finished `result.json`.

## report.html and regeneration

`report.html` is one self-contained file ([`html.py`](../../bajutsu/common/report/html.py)). It carries each distinct element tree once, compressed ([`tree_store.py`](../../bajutsu/common/report/tree_store.py)). So the element viewer needs `DecompressionStream` (Chrome and Edge 80, Firefox 113, Safari 16.4). An older browser gets a link to `elements.json`. [`bajutsu report <runId|path>`](generated/cli.md#bajutsu-report) rewrites `report.html`, `junit.xml`, and `ctrf.json` from the stored run. It uses the current template and needs no device. It never recomputes a verdict. `--all` covers every run under `--runs`. `bajutsu serve` keeps the last eight local reports it rendered. It renders a run again after that run's `manifest.json` or `scenario.yaml` changes ([`report_cache.py`](../../bajutsu/serve/artifacts/report_cache.py)).

## Exit codes

`run` prints `PASS` or `FAIL` and the manifest path as its last line. The codes are in the [command reference](cli.md#exit-codes).

## References

- [`bajutsu/common/report/`](../../bajutsu/common/report/)
- [`bajutsu/common/run_meta/`](../../bajutsu/common/run_meta/)
- [`bajutsu/common/evidence/`](../../bajutsu/common/evidence/)
- [`bajutsu/common/runner/pipeline.py`](../../bajutsu/common/runner/pipeline.py)
- [`bajutsu/run/cli.py`](../../bajutsu/run/cli.py)
- [`bajutsu/run/rerun.py`](../../bajutsu/run/rerun.py)
- [`bajutsu/common/orchestrator/types/`](../../bajutsu/common/orchestrator/types/)
