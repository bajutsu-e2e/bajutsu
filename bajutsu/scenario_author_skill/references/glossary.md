# Glossary

The Bajutsu CLI, config, and scenario files use these terms. This page holds the core terms in alphabetical order. The category pages below cover the concepts, architecture, and features behind them. Each entry gives a short definition and links to the page that owns the topic.

## Categories

| Page | Covers |
|---|---|
| [Concepts and architecture](glossary-concepts-architecture.md) | The tiers, the layers, and how the runner stays deterministic |
| [Scenario language](glossary-scenario.md) | Steps, assertions, selectors, waits, and control flow |
| [Drivers and platforms](glossary-drivers-platforms.md) | Backends, drivers, and platform-specific machinery |
| [Evidence and reporting](glossary-evidence-reporting.md) | What a run captures and how reports are built |
| [AI authoring and triage](glossary-ai-authoring.md) | The AI paths that author scenarios and diagnose broken runs |
| [Configuration](glossary-configuration.md) | Config layers, targets, and settings |
| [Server and workers](glossary-server-workers.md) | The serve API, queues, workers, and hosting |
| [CLI and contributor tooling](glossary-tooling.md) | Commands and the contributor workflow |

## Core terms

- **Actuator**: The concrete driver implementation of a platform: `xcuitest`, `adb`, `playwright`, or `fake`. See [`backends.py`](../../bajutsu/common/backends.py) and [platform support](platform-support.md#backends).
- **Assertion**: One machine check of the screen, tree, or network log, such as `exists` or `request`. See [assertions](scenario/assertions.md).
- **Backend**: The `--backend` value that picks the driver of a run: a platform name or an actuator name. Treat it as a synonym of actuator ([`backends.py`](../../bajutsu/common/backends.py)). See [platform support](platform-support.md#backends).
- **Capability**: A token such as `multiTouch` or `deviceControl.push` that a backend declares. See [`capabilities.py`](../../bajutsu/common/capability/capabilities.py) and [capability matrix](generated/capabilities.md).
- **Capture policy**: The `capturePolicy` rules that record extra evidence when a trigger runs. See [evidence](../guides/evidence.md).
- **Cleanup**: The scenario phase that runs after the steps, with rules chosen by the scenario's outcome. See [phases](scenario/phases.md).
- **Codegen**: `bajutsu codegen`, which maps a scenario to a native test without AI ([`codegen`](../../bajutsu/codegen/cli.py)). See [codegen](../guides/codegen.md).
- **Component**: A reusable step list that a `use` step invokes with `with` parameters. See [control flow](scenario/control-flow.md).
- **Config**: The `bajutsu.config.yaml` file: team `defaults` plus `targets`. See [config](config.md).
- **Crawl**: `bajutsu crawl`, an AI-guided breadth-first exploration that writes a screen map ([`crawl`](../../bajutsu/crawl/cli.py)). See [AI authoring](../guides/ai-authoring.md).
- **Doctor**: `bajutsu doctor`, which checks the environment and grades the screen ([`doctor.py`](../../bajutsu/cli/commands/doctor.py)). See [CLI](cli.md).
- **Driver**: The implementation of the one `Driver` interface for a backend. The `driver:` block of a target holds its settings, such as the iOS runner. See [drivers](../internals/drivers.md).
- **Erase, clean, overwrite**: The three `subject.reinstall` levels, weakest first. `overwrite` installs over the app, `clean` uninstalls first, and `erase` wipes the device. See [concepts](../concepts.md#determinism-rules).
- **Evidence**: The artifacts a run captures: screenshots, element trees, video, and network logs. See [evidence](../guides/evidence.md) and [outputs](outputs.md#evidence-files).
- **Expect**: The scenario-level list of assertions checked after the steps. See [assertions](scenario/assertions.md).
- **Fake backend**: The in-memory backend for tests, selected with `--backend fake` ([`fake_driver.py`](../../bajutsu/common/drivers/fake/fake_driver.py)). See [platform support](platform-support.md#backends).
- **`hooks`**: Commands or components that run at `beforeRun`, `afterRun`, `beforeScenario`, or `afterScenario`. See [phases](scenario/phases.md).
- **Interrupt**: A handler for a screen that can appear at any point, such as a system alert. See [interrupts](scenario/interrupts.md).
- **Label**: The `--label` free-text tag on a run's history entry. See [outputs](outputs.md#manifestjson).
- **Lease**: Two meanings. A device lease is the device one scenario holds while it runs. A job lease is the claim a worker takes on a queued job from the server ([`worker.py`](../../bajutsu/serve/operations/worker.py)). See [workers](../guides/self-hosting/workers.md).
- **Lint**: `bajutsu lint` ([`lint.py`](../../bajutsu/cli/commands/lint.py)) validates a scenario file. With `--config` it also checks the targets. See [CLI](cli.md).
- **Manifest**: `manifest.json`, the versioned record of a run and the source for every report. See [outputs](outputs.md#manifestjson).
- **MCP server**: The Model Context Protocol (MCP) server `bajutsu mcp`. It exposes `bajutsu_run` and `bajutsu_doctor` to an AI agent ([`tools.py`](../../bajutsu/mcp/tools.py)). See [CLI](cli.md).
- **Multi-target scenario**: A scenario that declares `targets` and drives more than one app. See [multi-target](scenario/multi-target.md).
- **Not applicable**: A run for which no available device qualifies. It neither passes nor fails. See [outputs](outputs.md#manifestjson).
- **Platform**: The kind of system under test: `ios`, `android`, or `web`. A target names one. See [concepts](../concepts.md#platform-backend-target-subject).
- **Preconditions**: The scenario block that merges over the target's `subject` before the first step. See [phases](scenario/phases.md).
- **Preflight**: The check that refuses a scenario needing a capability its backend lacks ([`preflight.py`](../../bajutsu/common/capability/preflight.py)). See [platform support](platform-support.md#capability-preflight).
- **Provenance**: The `from:` field that records why a step exists. The manifest's `provenance` block fingerprints the run. See [outputs](outputs.md#manifestjson).
- **Record**: `bajutsu record`, which explores the app with AI toward a goal and writes a scenario ([`record`](../../bajutsu/record/cli.py)). See [AI authoring](../guides/ai-authoring.md).
- **Redact**: The rules that mask configured values in evidence before it lands on disk ([`redaction.py`](../../bajutsu/common/evidence/redaction.py)). See [evidence](../guides/evidence.md).
- **Route**: The environment path a target resolves to, such as `ios-simulator` or `android-device`. See [platform support](platform-support.md#capability-preflight).
- **Run**: One `bajutsu run` invocation and the directory it writes. See [outputs](outputs.md).
- **Run id**: The run directory name, the UTC start time as `YYYYmmdd-HHMMSS` ([`id.py`](../../bajutsu/common/run_meta/id.py)). See [outputs](outputs.md#directory-tree).
- **Run set**: A scenario set that `bajutsu serve` fans out as one request of queued jobs. See [server](../guides/self-hosting/server.md).
- **`runsOn`**: The target block with the conditions a device or browser must meet. See [config](config.md).
- **Scenario**: A YAML file entry with a `name`, `steps`, and optional `expect`. See [scenario file](scenario/README.md).
- **Selector**: The fields that identify one element, such as `id`, `label`, or `index`. See [selectors](scenario/selectors.md).
- **Setup**: The scenario phase that runs before the steps. See [phases](scenario/phases.md).
- **Sid**: The scenario's evidence directory name, `NN-<file stem>`. See [outputs](outputs.md#directory-tree).
- **Sleep**: The one fixed pause: at most 30 seconds, with a required `reason` ([`sleep.py`](../../bajutsu/common/scenario/models/actions/sleep.py)). See [concepts](../concepts.md#determinism-rules).
- **Step**: One action of a scenario, such as `tap` or `wait`. See [steps](scenario/steps-input.md).
- **Subject**: What a target tests: `subject.id`, `subject.url`, the built app path, and how to launch it. See [config](config.md).
- **Tag**: A scenario label that `--tag` and `--exclude` filter on. See [control flow](scenario/control-flow.md).
- **Target**: A `targets.<name>` config entry: a platform plus everything specific to one app. See [concepts](../concepts.md#platform-backend-target-subject).
- **Tier 1 and Tier 2**: Tier 1 is AI authoring and investigation, Tier 2 is the deterministic runner. See [concepts](../concepts.md#the-two-tiers).
- **Triage**: `bajutsu triage`, which diagnoses a run that did not pass. It suggests a fix by rules or with `--ai`. It never decides pass or fail. See [AI authoring](../guides/ai-authoring.md).
- **Vars**: The runtime variables `vars.<name>` that `extract`, `generate`, and `parseJson` fill. See [control flow](scenario/control-flow.md).
- **Worker**: A `bajutsu worker` process that leases queued jobs from a server and runs them ([`worker.py`](../../bajutsu/serve/cli/worker.py)). See [workers](../guides/self-hosting/workers.md).
- **`worker.yaml`**: A worker's capability file: its environment, drivers, and limits. See [`worker_capability.py`](../../bajutsu/common/capability/worker_capability.py) and [workers](../guides/self-hosting/workers.md).

## References

- [`bajutsu/common/config/schema/`](../../bajutsu/common/config/schema/)
- [`bajutsu/common/scenario/models/`](../../bajutsu/common/scenario/models/)
- [`bajutsu/cli/commands/`](../../bajutsu/cli/commands/)
- [`bajutsu/common/backends.py`](../../bajutsu/common/backends.py)
- [`bajutsu/common/capability/`](../../bajutsu/common/capability/)
- [`bajutsu/serve/cli/worker.py`](../../bajutsu/serve/cli/worker.py)
- [`bajutsu/record/`](../../bajutsu/record/)
- [`bajutsu/crawl/`](../../bajutsu/crawl/)
- [`bajutsu/codegen/`](../../bajutsu/codegen/)
- [`bajutsu/mcp/`](../../bajutsu/mcp/)
