# CLI reference

Every `bajutsu` CLI command grouped by job. It covers what `--help` leaves out.
That covers shared flags, exit codes, and environment variables. It also covers what each command reads and writes.
Option tables are in the [generated CLI options](generated/cli.md).

## Commands

✅ calls an AI model, ❌ calls none.

| Job | Command | Purpose | AI model | Source |
|---|---|---|---|---|
| Run | [`run`](generated/cli.md#bajutsu-run) | Run scenarios deterministically and write the run tree | ❌ | [`run/cli.py`](../../bajutsu/run/cli.py) |
| Run | [`approve`](generated/cli.md#bajutsu-approve) | Promote a run's screenshots to `visual` baselines | ❌ | [`serve/cli/approve.py`](../../bajutsu/serve/cli/approve.py) |
| Run | [`runner build`](generated/cli.md#bajutsu-runner-build) | Build the signed XCUITest runner for a real device | ❌ | [`cli/commands/runner.py`](../../bajutsu/cli/commands/runner.py) |
| Author | [`record`](generated/cli.md#bajutsu-record) | Explore the app toward a goal and write a scenario | ✅ | [`record/cli.py`](../../bajutsu/record/cli.py) |
| Author | [`crawl`](generated/cli.md#bajutsu-crawl) | Explore breadth-first and write a screen map | ✅ | [`crawl/cli.py`](../../bajutsu/crawl/cli.py) |
| Author | [`codegen`](generated/cli.md#bajutsu-codegen) | Emit a native test from a scenario | ❌ | [`codegen/cli.py`](../../bajutsu/codegen/cli.py) |
| Author | [`repl`](generated/cli.md#bajutsu-repl) | Read the element tree and act on an id by hand | ❌ | [`repl/cli.py`](../../bajutsu/repl/cli.py) |
| Analyze | [`triage`](generated/cli.md#bajutsu-triage) | Diagnose a run that did not pass and suggest a fix | with `--ai` | [`triage/cli.py`](../../bajutsu/triage/cli.py) |
| Analyze | [`audit`](generated/cli.md#bajutsu-audit) | Score a scenario's determinism | ❌ | [`analysis/cli/audit.py`](../../bajutsu/analysis/cli/audit.py) |
| Analyze | [`coverage`](generated/cli.md#bajutsu-coverage) | Map which id namespaces the suite touches | ❌ | [`analysis/cli/coverage.py`](../../bajutsu/analysis/cli/coverage.py) |
| Analyze | [`impact`](generated/cli.md#bajutsu-impact) | Map a source diff to the steps it may affect | ❌ | [`analysis/cli/impact.py`](../../bajutsu/analysis/cli/impact.py) |
| Analyze | [`stats`](generated/cli.md#bajutsu-stats) | Aggregate a runs directory into a trend | ❌ | [`analysis/cli/stats.py`](../../bajutsu/analysis/cli/stats.py) |
| Analyze | [`flakiness`](generated/cli.md#bajutsu-flakiness) | Rank scenarios by verdict flips | ❌ | [`analysis/cli/flakiness.py`](../../bajutsu/analysis/cli/flakiness.py) |
| Analyze | [`trace`](generated/cli.md#bajutsu-trace) | Print a run as a text timeline | ❌ | [`analysis/cli/trace.py`](../../bajutsu/analysis/cli/trace.py) |
| Analyze | [`report`](generated/cli.md#bajutsu-report) | Re-render a run's report files | ❌ | [`cli/commands/report.py`](../../bajutsu/cli/commands/report.py) |
| Analyze | [`export`](generated/cli.md#bajutsu-export) | Archive a run into one `.zip` | ❌ | [`analysis/cli/export.py`](../../bajutsu/analysis/cli/export.py) |
| Author | [`skill install`](cli-rerun-skill.md#skill-install) | Copy the scenario-authoring skill into a project for Claude Code | ❌ | [`cli/commands/skill.py`](../../bajutsu/cli/commands/skill.py) |
| Serve | [`serve`](generated/cli.md#bajutsu-serve) | Start the web UI and job queue | ❌ | [`serve/cli/serve.py`](../../bajutsu/serve/cli/serve.py) |
| Serve | [`worker`](generated/cli.md#bajutsu-worker) | Lease and run queued jobs | ❌ | [`serve/cli/worker.py`](../../bajutsu/serve/cli/worker.py) |
| Serve | [`mcp`](generated/cli.md#bajutsu-mcp) | Start the Model Context Protocol (MCP) server for agents | ❌ | [`mcp/cli.py`](../../bajutsu/mcp/cli.py) |
| Serve | [`bundle`](generated/cli.md#bajutsu-bundle) | Zip a project for a CI dispatch | ❌ | [`cli/commands/bundle.py`](../../bajutsu/cli/commands/bundle.py) |
| Serve | [`executor-key`](generated/cli.md#bajutsu-executor-key) | Make a registered environment's signing key and its run token | ❌ | [`cli/commands/executor_key.py`](../../bajutsu/cli/commands/executor_key.py) |
| Serve | [`verify`](generated/cli.md#bajutsu-verify) | Check a run's signatures and step chain without serve | ❌ | [`cli/commands/verify.py`](../../bajutsu/cli/commands/verify.py) |
| Utility | [`doctor`](generated/cli.md#bajutsu-doctor) | Check the environment, then score the screen | ❌ | [`cli/commands/doctor.py`](../../bajutsu/cli/commands/doctor.py) |
| Utility | [`lint`](generated/cli.md#bajutsu-lint) | Validate a scenario file | ❌ | [`cli/commands/lint.py`](../../bajutsu/cli/commands/lint.py) |
| Utility | [`schema`](generated/cli.md#bajutsu-schema) | Print the scenario JSON Schema | ❌ | [`cli/commands/schema.py`](../../bajutsu/cli/commands/schema.py) |
| Utility | [`config schema`](generated/cli.md#bajutsu-config-schema) | Print the config JSON Schema | ❌ | [`cli/commands/config.py`](../../bajutsu/cli/commands/config.py) |

`bajutsu --help` shows two panels, Claude-free and Uses Claude ([`bajutsu/cli/__init__.py`](../../bajutsu/cli/__init__.py)). [`concepts.md`](../concepts.md)
explains why `run` never calls a model.

## Shared flags

| Flag | Meaning |
|---|---|
| `--config` | A local path (default `bajutsu.config.yaml` in the working directory) or a Git spec. See [config.md](config.md#file-discovery-and-sources). |
| `--target` | A key under `targets` in the config. Optional for `audit`, `lint`, and `triage`. `run` may omit it when every `--scenario` file declares its own `targets:`. Required elsewhere. An unknown name exits 2 and lists the known targets. |
| `--backend` | A check, not a fallback list: one token that is the target's platform, its actuator (`xcuitest`, `adb`, `playwright`), or `fake`. Anything else, including a comma list, exits 2 ([`backend_override`](../../bajutsu/common/backends.py), [`_shared.py`](../../bajutsu/cli/_shared.py)). |
| `--udid` | The device to use. Default `booted` ([`triage/cli.py`](../../bajutsu/triage/cli.py)). |
| `--worker-config` | The [`worker.yaml`](../../bajutsu/common/capability/worker.yaml) this machine runs under. See [self-hosting workers](../guides/self-hosting/workers.md). |

The target's platform picks the actuator: `ios` to `xcuitest`, `android` to `adb`, `web` to
`playwright`. `--backend fake` runs any target on the fake driver. The shipped worker file decides
which actuators this machine may use. A target with no usable actuator exits 2 ([`backends.py`](../../bajutsu/common/backends.py)).

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Success. For `run`, every scenario passed. Analysis commands exit 0 even with findings. |
| 1 | `run` verdict did not pass, no run was applicable, or a rerun has a not-found or not-applicable cell. `lint` found errors. `doctor` graded Blocked or an environment check did not pass. `approve` had nothing to approve. `record` ended before the agent finished with an assertion. An unexpected error [aborted](outputs.md#aborted-runs) a `run`. |
| 2 | Usage, config, or precondition error: missing file, no scenario selected to run, unknown target, bad flag combination, refused command in `hooks`, device error, or an `afterRun` command that did not pass. |
| 3 | `record` needs a human and none is available. |
| 128 + n | `run` was cancelled by signal n (`SIGINT` 130, `SIGTERM` 143, `SIGHUP` 129). |

Each command section lists the codes it adds. A cancelled `run` stops at the next safe point and still writes its manifest and report ([`run/cli.py`](../../bajutsu/run/cli.py)).

## Environment variables and `.env`

Every command loads a `.env` file from the working directory at start ([`dotenv.py`](../../bajutsu/cli/dotenv.py)). The file holds `KEY=VALUE` lines. The loader skips blank lines and `#` lines.
It drops a leading `export ` and removes one pair of matching quotes around a value.
A variable already set to a non-empty value in the real environment always wins.
`BAJUTSU_DOTENV` names a different file.
`.env.example` is the template.

| Variable | Used by | Effect |
|---|---|---|
| `ANTHROPIC_API_KEY` | `record`, `crawl`, `triage --ai` | Credential for the `api-key` provider ([`ai_config.py`](../../bajutsu/common/agents/ai_config.py)). |
| `CLAUDE_CODE_OAUTH_TOKEN` | AI commands | Credential for the `claude-code` provider on a headless machine ([`claude_code.py`](../../bajutsu/common/ai/claude_code.py)). |
| `BAJUTSU_AI_PROVIDER` | AI commands | Provider when `ai.provider` is unset: `api-key`, `bedrock`, `ant`, `claude-code`, or `none` ([`ai_config.py`](../../bajutsu/common/agents/ai_config.py)). |
| `BAJUTSU_AI_MODEL`, `BAJUTSU_AI_EFFORT`, `BAJUTSU_AI_LANGUAGE`, `BAJUTSU_BEDROCK_MODEL` | AI commands | Fallbacks for `ai.model`, `ai.effort`, `ai.language`, and the Bedrock model id ([`ai_config.py`](../../bajutsu/common/agents/ai_config.py)). |
| `BAJUTSU_LOG_LEVEL` | all | Level for `bajutsu.*` logging to stderr. An unknown name means `WARNING`; unset, logging is not configured. `serve` logs at `INFO` when unset and refuses an unknown name ([`diagnostics.py`](../../bajutsu/common/diagnostics.py), [`serve/__init__.py`](../../bajutsu/serve/__init__.py)). |
| `BAJUTSU_GIT_CONFIG_TOKEN`, `GITHUB_TOKEN`, `GH_TOKEN` | Git `--config` | Token for a private repository, tried in this order before `gh auth token` ([`config_source/_functions.py`](../../bajutsu/common/config_source/_functions.py)). |
| `BAJUTSU_SERVE_TOKEN` | `serve` | Same as `--token` ([`serve.py`](../../bajutsu/serve/cli/serve.py)). |
| `BAJUTSU_SERVER_URL`, `BAJUTSU_TOKEN` | `worker` | Control-plane URL (default `http://localhost:8765`) and operator token ([`worker.py`](../../bajutsu/serve/cli/worker.py)). |
| `BAJUTSU_EVIDENCE_STORE` | `serve` | Same as `--evidence-store` ([`serve.py`](../../bajutsu/serve/cli/serve.py)). |
| `BAJUTSU_SIGNING_FILE` | `runner build` | Signing file, else `~/.config/bajutsu/signing.yaml` ([`signing.py`](../../bajutsu/common/platform_lifecycle/environments/device_runner/signing.py)). |
| Names under `evidence.secrets` | `run` | Each present variable binds `${secrets.<NAME>}` and is masked in evidence ([`run/cli.py`](../../bajutsu/run/cli.py)). |

## Per-command behavior

### run

- Reads the config and the scenarios, then writes `runs/<id>/` under `--runs-dir`. [outputs.md](outputs.md) has the layout ([`run/cli.py`](../../bajutsu/run/cli.py)).
- The scenarios are the files of `paths.scenarios`, or each `--scenario` file.
- Prints `PASS  <manifest path>` or `FAIL  <manifest path>` last. `--zip` and `--evidence-store` run after the verdict and cannot change it.
- Exits 2 before device work for these causes:
  - the scenarios directory is missing or empty;
  - `--tag` and `--exclude` select nothing;
  - the runner refuses a `hooks` command, or a `beforeRun` command does not pass.
- Exits 2 after the verdict when `afterRun` fails. Exits 1 when every run record is not applicable.
- `--erase` and `--no-erase` override the scenario's and the target's `subject.reinstall`.
- `--no-network` stops collection. A [network check](scenario/network.md) then exits 2. `--no-system-alert-handling` turns the alert guard off.
- `--rerun-failed <run>` reruns what an earlier run left unconfirmed. See [rerun](cli-rerun-skill.md#run---rerun-failed).
- `--step`, `--break`, and `--break-on-fail` open a terminal prompt. `notify` webhooks never change the verdict.

### approve

- Reads a run's `manifest.json`. Copies each failing or baseline-less `visual` screenshot into `--baselines` ([`approve.py`](../../bajutsu/serve/cli/approve.py)).
- `--all` also refreshes the passing ones. It needs no device.
- Exits 2 when it finds no run, and 1 when it promotes nothing.

### runner build

- Builds the signed device runner once and prints the `.xctestrun` path. `--device` is mandatory, else exit 2 ([`runner.py`](../../bajutsu/cli/commands/runner.py)).
- Exits 1 for a missing signing file, a build error, or an `--out` that is a non-empty directory.

### record

- Needs an AI credential. A missing one exits 2 before the device starts ([`record/cli.py`](../../bajutsu/record/cli.py)).
- Warns that on-screen secrets stay in the screenshots sent to the model.
- Erases the device by default. `--no-erase` keeps it.
- Runs the target's `beforeRun` and `afterRun` commands and no `beforeScenario` command.
- Writes the scenario to `--out`. Otherwise it writes a never-overwriting file under `paths.scenarios`.
- It takes its name from `--name` or the goal. For a Git `--config` it lands in the working directory.
- Stops after `--max-steps` turns (default 30). A finished recording prints `recorded N steps -> <path>`. Every recording prints token usage.
- Exits 1 and writes no scenario when the agent never finishes with an assertion ([`loop.py`](../../bajutsu/record/loop.py)). Exits 3 when a step needs a human and no handoff responder exists, as under a non-interactive stdin.

### crawl

- Needs an AI credential. Never judges pass or fail ([`crawl/cli.py`](../../bajutsu/crawl/cli.py)).
- Writes `runs/<id>/screenmap.json` and `screenmap.html` under the run directory.
- Also writes `crashes/crash-NNN.yaml` and `flows/flow-NNN.yaml` scenarios that `run` can run.
- `--continue` resumes a run's whole frontier. `--resume-src` with `--resume-key` resumes one pruned branch.
- Both resume modes need `--out` and exclude each other (exit 2).
- Stops at `--max-screens` or `--max-steps`. `--workers` shares one map across more than one device.

### codegen

- Reads one scenario and writes a native test to `--out` or stdout. See [codegen](../guides/codegen.md) ([`codegen/cli.py`](../../bajutsu/codegen/cli.py)).
- `--emit` is `xcuitest`, `playwright`, or `uiautomator`.
- Exits 2 for a scenario with `targets:`, an unknown `--emit`, or a platform the emitter does not fit.

### repl

- Opens a prompt on the running app. No model call, and the command writes no scenario ([`repl/cli.py`](../../bajutsu/repl/cli.py)).
- `tree` prints the elements with the `id`, `label`, and `traits` a selector matches. `tap <id>` acts on one.
- `--attach` joins the app running on the booted Simulator without erasing or reinstalling it.

### triage

- Reads a run directory (default: the latest under `runs/`) and prints a rule-based diagnosis ([`cli.py`](../../bajutsu/triage/cli.py)).
- `--ai` asks a model instead and needs a credential.
- `--apply <scenario>` shows a diff of the suggested fix. `--write` applies it. `--write` exits 2 and writes nothing when the fix makes the scenario check less. `--write` does the same when the patched text fails to load ([`_functions.py`](../../bajutsu/triage/heuristic/_functions.py)). `--json` also writes the diagnosis.
- `--rerun` runs the patched scenario with `--no-erase`. It needs `--write` and `--target`.
- `--flaky` contrasts passing and failing runs under `--history`. It needs `--scenario`, `--history`, and `--ai`, else exit 2.
- Exits 0 when the run has no scenario with verdict `failed`. It never decides a verdict.

### audit

- The static mode scores one scenario file for determinism risks ([`audit.py`](../../bajutsu/analysis/cli/audit.py)).
- `--repeat K` (K at least 2) runs the scenario K times on a device and diffs the outcomes.
- Lists each `settled` or `renderSettled` wait as a `cycle-settle` finding. It shows the effective [`cycleSettle`](config-settle.md#cyclesettle) values and changes no grade.
- `--history <dir>` groups past runs by scenario fingerprint instead. It takes no scenario. `--include-reruns` counts rerun runs, which it skips otherwise.
- Exits 0 even with findings. Exits 2 for missing input or for `--repeat` with `--history`.

### coverage

- Reads the target's scenarios and `subject.idNamespaces`, and never runs a scenario ([`coverage.py`](../../bajutsu/analysis/cli/coverage.py)).
- `--runs` adds endpoint and observed-id coverage from run evidence. `--crawl` adds screens-visited coverage.
- Exits 0 even with gaps. Exits 2 for a missing config or scenarios directory.

### impact

- Maps a diff to the scenario steps that reference the touched ids, screens, or endpoints ([`impact.py`](../../bajutsu/analysis/cli/impact.py)).
- The diff comes from `git diff --range` (default: the working tree against `HEAD`) or from `--diff`.
- The report marks itself incomplete when part of the change matches no step.
- Exits 2 when `git` or the diff fails.

### stats

- Reads every `manifest.json` under `--runs`. Prints pass rate, durations, hotspots of failing scenarios, and flakiness ([`stats.py`](../../bajutsu/analysis/cli/stats.py)).
- `--html` also writes a dashboard. Exits 2 for a missing directory.
- `--include-reruns` counts the runs that `run --rerun-failed` wrote, which `stats` otherwise skips. The `serve` stats panel always skips them.

### flakiness

- Ranks each scenario of a file by its own verdict flips at one fingerprint ([`flakiness.py`](../../bajutsu/analysis/cli/flakiness.py)).
- The source is `--history`, or the serve database of `--org` when you omit `--history`.
- `--window N` keeps each scenario's newest N runs. Rerun runs stay out unless you pass `--include-reruns`. The `serve` panel always skips them.
- Exits 2 for a missing source or a negative window.

### trace

- Prints steps, network, and `appTrace` for a run directory, else for the latest run ([`trace.py`](../../bajutsu/analysis/cli/trace.py)).
- `--explain <scenario>` previews how its capture policy would trigger, with no run.

### report

- Rebuilds `report.html`, `junit.xml`, and `ctrf.json` from a run's stored data ([`report.py`](../../bajutsu/cli/commands/report.py)).
- It uses the current template and never recomputes the verdict. Give one run or `--all`.
- Exits 2 for a missing run or an error in a single re-render. Exits 1 when a run of `--all` fails.

### export

- Writes `<id>.zip` beside the run directory. Refuses to overwrite without `--force` (exit 2) ([`export.py`](../../bajutsu/analysis/cli/export.py)).

### serve

- Starts the UI and the API ([`serve.py`](../../bajutsu/serve/cli/serve.py)).
- It binds `--host` (default `127.0.0.1`) and `--port` (default 8765).
- Every job waits in the queue for a `bajutsu worker`. `make serve` starts one beside the server.
- A non-loopback address needs `--token` or `BAJUTSU_SERVE_TOKEN` of 16 characters or more, else exit 2.
- See [serve internals](../internals/serve.md) and [web UI](../guides/web-ui.md).

### worker

- Polls the control plane for jobs, runs each, uploads the run tree, and posts the result ([`worker.py`](../../bajutsu/serve/cli/worker.py)).
- `--once <job.json>` runs one job spec with no server and exits with the job's code.
- See [self-hosting workers](../guides/self-hosting/workers.md).

### mcp

- Serves the config's targets to an agent over `stdio` (default) or `sse` ([`mcp/cli.py`](../../bajutsu/mcp/cli.py)). Exits 2 for another transport or when `fastmcp` is missing.
- The `bajutsu_run` tool cancels a run still going after 600 seconds. It then returns `FAIL` with a line that names the timeout.

### bundle

- Zips the config's directory deterministically and prints the sha256 ([`bundle.py`](../../bajutsu/cli/commands/bundle.py)).
- `--no-app` leaves out each target's `subject.path`. Exits 2 when it cannot bundle.

### doctor

- Prints an `environment:` checklist ([`doctor.py`](../../bajutsu/cli/commands/doctor.py)). An optional Claude section never changes the exit code.
- Then grades the current screen as `Ready`, `Partial`, or `Blocked` ([thresholds](config.md#doctor)).
- `--environment-only` stops after the checklist. `--scenario` adds a capability preflight.
- `--capabilities-only` (needs `--scenario`, excludes `--environment-only`) stops after that preflight. It acquires no device and skips the environment gate. It exits 0 when the backend supports every construct and 1 otherwise. A target error still exits 2.
- Exits 2 for a config error. Exits 1 for a check that did not pass or a `Blocked` screen.

### lint

- Validates a scenario file offline. `--config` also checks each step against the target's capabilities and preconditions ([`lint.py`](../../bajutsu/cli/commands/lint.py)). `--target` picks the target for a scenario that declares none. It needs `--config`.
- Exits 1 on any finding or a missing file. Exits 2 when it cannot check the config.

### schema and config schema

- Print the JSON Schema for scenario and config files, for editors ([`schema.py`](../../bajutsu/cli/commands/schema.py), [`config.py`](../../bajutsu/cli/commands/config.py)).

## References

- [`bajutsu/cli/__init__.py`](../../bajutsu/cli/__init__.py)
- [`bajutsu/cli/_shared.py`](../../bajutsu/cli/_shared.py)
- [`bajutsu/cli/dotenv.py`](../../bajutsu/cli/dotenv.py)
- [`bajutsu/cli/commands/`](../../bajutsu/cli/commands)
- [`bajutsu/run/cli.py`](../../bajutsu/run/cli.py)
- [`bajutsu/record/cli.py`](../../bajutsu/record/cli.py)
- [`bajutsu/crawl/cli.py`](../../bajutsu/crawl/cli.py)
- [`bajutsu/triage/cli.py`](../../bajutsu/triage/cli.py)
- [`bajutsu/analysis/cli/`](../../bajutsu/analysis/cli)
- [`bajutsu/serve/cli/`](../../bajutsu/serve/cli)
- [`.env.example`](../../.env.example)
- [`bajutsu/mcp/cli.py`](../../bajutsu/mcp/cli.py)
- [`bajutsu/codegen/cli.py`](../../bajutsu/codegen/cli.py)
- [`bajutsu/repl/cli.py`](../../bajutsu/repl/cli.py)
