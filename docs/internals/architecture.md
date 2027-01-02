# Architecture

Bajutsu is a Python core with thin on-device components. This page names the layers and the import rules that keep the deterministic core isolated. It also places the Swift and Kotlin parts. It lists where to start for each common change. It ends with the test layout. People and agents who change the code are the audience.

## Layers

Dependencies point downward, never upward. The deterministic core never imports the periphery.

```mermaid
flowchart TD
  CLI["bajutsu.cli (Typer app)"]
  FEAT["Feature packages<br/>run, record, crawl, triage, codegen,<br/>mcp, repl, serve, analysis"]
  PERI["Periphery in common<br/>agents, ai, screenshots, github.actions"]
  CORE["Deterministic core (bajutsu.common)<br/>runner, orchestrator, assertions, evidence,<br/>report, config, scenario, capability, doctor, lint"]
  SEAM["Driver seam<br/>common.drivers.base, drivers.actuation"]
  BACK["Backends and lifecycles<br/>common.drivers.*, platform_lifecycle, backend_cli"]
  DEV["On-device parts<br/>BajutsuKit, BajutsuAndroid, UIAutomator server"]
  CLI --> FEAT
  FEAT --> CORE
  FEAT --> PERI
  PERI --> CORE
  CORE --> SEAM
  BACK --> SEAM
  CORE -.->|"environment_for, make_driver"| BACK
  BACK -->|"HTTP, adb, CDP, WebDriver"| DEV
```

| Layer | Packages | Responsibility |
|---|---|---|
| Entry | [`bajutsu/cli/`](../../bajutsu/cli/__init__.py) | Builds the Typer app lazily. Mounts each feature's `register(app)`. Runs `bootstrap` (loads `.env`, configures logging; see [`dotenv.py`](../../bajutsu/cli/dotenv.py)). |
| Features | [`bajutsu/run/`](../../bajutsu/run/), [`record/`](../../bajutsu/record/), [`crawl/`](../../bajutsu/crawl/), [`triage/`](../../bajutsu/triage/), [`codegen/`](../../bajutsu/codegen/), [`mcp/`](../../bajutsu/mcp/), [`repl/`](../../bajutsu/repl/), [`serve/`](../../bajutsu/serve/), [`analysis/`](../../bajutsu/analysis/) | One command family each. `run` resolves inputs and calls the pipeline. `serve` is the control plane (see [serve](serve.md)). [`maestro/`](../../bajutsu/maestro/) is a translation library `run --maestro` calls; it has no command family of its own. |
| Packaged skill | [`bajutsu/scenario_author_skill/`](../../bajutsu/scenario_author_skill/) | No code. The Claude Code skill that [`skill install`](../reference/cli-rerun-skill.md#skill-install) copies into a project. `SKILL.md` is the drafting playbook. `references/` holds verbatim copies of eleven `docs/` pages that [`tests/test_scenario_author_skill.py`](../../tests/test_scenario_author_skill.py) keeps identical to their source. |
| Periphery | [`common/agents/`](../../bajutsu/common/agents/), [`common/ai/`](../../bajutsu/common/ai/), [`common/screenshots.py`](../../bajutsu/common/screenshots.py), [`common/github/actions.py`](../../bajutsu/common/github/actions.py) | Model-backed authoring and investigation (see [recording-agent](recording-agent.md)). Never reachable from `run`. |
| Core: contract | [`common/scenario/`](../../bajutsu/common/scenario/), [`common/config/`](../../bajutsu/common/config/) | Scenario schema, loading, expansion. Config schema and `resolve()` to `Effective`. |
| Core: execution | [`common/runner/`](../../bajutsu/common/runner/), [`common/orchestrator/`](../../bajutsu/common/orchestrator/) | Device pool and lease, per-scenario pipeline, step loop (see [run-pipeline](run-pipeline.md)). |
| Core: judgment and output | [`common/assertions/`](../../bajutsu/common/assertions/), [`common/evidence/`](../../bajutsu/common/evidence/), [`common/report/`](../../bajutsu/common/report/), [`common/run_meta/`](../../bajutsu/common/run_meta/) | Assertion evaluation, evidence capture and masking, manifest, JUnit, HTML. |
| Core: gates | [`common/capability/`](../../bajutsu/common/capability/), [`common/doctor/`](../../bajutsu/common/doctor/), [`common/lint.py`](../../bajutsu/common/lint.py), [`common/target_lint.py`](../../bajutsu/common/target_lint.py) | Capability preflight, worker capability, command policy, readiness score, lint. |
| Driver seam | [`common/drivers/base/`](../../bajutsu/common/drivers/base/), [`common/drivers/actuation/`](../../bajutsu/common/drivers/actuation/) | The `Driver` Protocol, `Element`, `Selector`, errors (see [drivers](drivers.md)). |
| Backends | [`common/drivers/`](../../bajutsu/common/drivers/) (`xcuitest`, `adb`, `playwright`, `fake`, `webview`, `xcuitest_live`), [`common/platform_lifecycle/`](../../bajutsu/common/platform_lifecycle/), [`common/backend_cli/`](../../bajutsu/common/backend_cli/), [`common/backends.py`](../../bajutsu/common/backends.py) | One driver and one lifecycle environment per actuator. Backend registry. |
| On-device | [`BajutsuKit/`](../../BajutsuKit/), [`BajutsuAndroid/`](../../BajutsuAndroid/), [`BajutsuAndroidUIAutomatorServer/`](../../BajutsuAndroidUIAutomatorServer/), [`IdentifierTool/`](../../IdentifierTool/) | Native code that runs on the device or inside the app (below). |

List the modules of any package with `make repo-map ARGS="--code"`. Add `--grep <word>` to narrow it. Use `ARGS="--methods <path>"` for a file's signatures.

## Import contracts

`make lint-imports` runs import-linter over the `[tool.importlinter]` table in [`pyproject.toml`](../../pyproject.toml). The target is in the [`Makefile`](../../Makefile). The table sets `root_package = "bajutsu"` and `include_external_packages = true`.

| # | Name | Type | Rule |
|---|---|---|---|
| 1 | Deterministic core is independent of the periphery | forbidden | The sources below must not import `bajutsu.serve`, `bajutsu.mcp`, `bajutsu.codegen`, `bajutsu.common.agents`, `bajutsu.triage`, `bajutsu.record`, `bajutsu.common.screenshots`, `bajutsu.crawl.guide`, `bajutsu.common.github.actions`, `bajutsu.run`, or `bajutsu.repl`. |
| 2 | Deterministic core stays free of the `db/oauth` hosting extras | forbidden | `bajutsu.common.config`, `bajutsu.common.drivers`, `bajutsu.common.runner`, and `bajutsu.common.scenario` must not import `sqlalchemy`, `alembic`, `psycopg`, `authlib`, `joserfc`, or `cryptography`. |
| 3 | Scenario schema and Driver Protocol stay a portable inner contract | forbidden | `bajutsu.common.scenario`, `bajutsu.common.drivers.base`, and `bajutsu.common.drivers.actuation` must not import the orchestrator, runner, assertions, evidence, report, config, `capability.preflight`, doctor, or lint modules. |
| 4 | Shared code is independent of the record, triage, and crawl features | forbidden | `bajutsu.common` must not import `bajutsu.record`, `bajutsu.triage`, or `bajutsu.crawl`. |
| 5 | Only the artifact sink can derive a writable run directory | protected | Only `bajutsu.common.evidence.sink` may import `bajutsu.common.run_meta.root`. |
| 6 | Bundle packaging stays provider-neutral | forbidden | `bajutsu.common.packaging`, `bajutsu.common.project_bundle`, and `bajutsu.cli.commands.bundle` must not import `bajutsu.common.cloud`. |

import-linter reads static imports, so an import made by name at run time slips past it. [`tests/agents/test_run_no_model_backend.py`](../../tests/agents/test_run_no_model_backend.py) covers the model modules on the run path. It drives a real `run` to its verdict. A run that imports the model SDK or a provider adapter, or calls a model entry point, fails it.

Contract 1 sources:

```text
common.orchestrator, common.runner, common.drivers.base, common.drivers.actuation,
common.assertions, common.evidence, common.report, common.run_identity, common.config,
common.scenario, common.doctor, common.lint, common.target_lint,
common.capability.{preflight, capability_preflight, capabilities, worker_capability, settings_support, route_tokens}
```

Contract 3 has one exception, a reference that exists for types:

```text
bajutsu.common.drivers.base.evidence_provider -> bajutsu.common.evidence.network
```

Practical consequences:

- A model call, HTTP server, or database import belongs in a feature or `common/agents`, never the core.
- Run-directory writes go through the evidence sink so masking applies. Reading goes through [`common/run_meta/files.py`](../../bajutsu/common/run_meta/files.py).

## On-device components

| Directory | Language | Role |
|---|---|---|
| [`BajutsuKit/`](../../BajutsuKit/Sources/BajutsuKit) (`Sources/BajutsuKit`) | Swift | In-app library for test builds: network capture (`URLProtocol`), mocks, control channel, touch markers, WebView bridge, z-order responder. |
| [`BajutsuKit/`](../../BajutsuKit/Sources/BajutsuRunner) (`Sources/BajutsuRunner`, `Runner/`) | Swift | The resident XCUITest runner. Serves the loopback HTTP API the iOS driver calls. [`Runner/project.yml`](../../BajutsuKit/Runner/project.yml) is the generic runner project. |
| [`BajutsuAndroid/`](../../BajutsuAndroid/) | Kotlin | In-app library for debug builds: clipboard, location, push, network capture, WebView debugging. |
| [`BajutsuAndroidUIAutomatorServer/`](../../BajutsuAndroidUIAutomatorServer/) | Kotlin | App-independent instrumentation that the Python side installs. Serves screen reads over a loopback socket. |
| [`IdentifierTool/`](../../IdentifierTool/) | Kotlin | Standalone Android library giving stable `resource-id` or `content-desc` (Compose `testTag`, Views `android:id`). |

[`Package.swift`](../../Package.swift) at the repository root exports the `BajutsuKit` and `BajutsuRunner` libraries. Each channel's Python side sits under [`bajutsu/common/drivers/`](../../bajutsu/common/drivers/) and [`bajutsu/common/evidence/network/`](../../bajutsu/common/evidence/network/).

## To change X, start in Y

| Change | Start in | Then |
|---|---|---|
| New step action | [`bajutsu/common/scenario/models/actions/`](../../bajutsu/common/scenario/models/actions/) (`<name>.py`), field on `Step` in [`models/steps/step.py`](../../bajutsu/common/scenario/models/steps/step.py) | Handler `@_handler("<field>")` in [`bajutsu/common/orchestrator/actions/handlers/`](../../bajutsu/common/orchestrator/actions/handlers/). Capability needs in [`bajutsu/common/capability/capability_preflight.py`](../../bajutsu/common/capability/capability_preflight.py). Add the kind to each codegen target's `_STEP_EMITTERS` table in [`bajutsu/codegen/`](../../bajutsu/codegen/). Run `make docs-reference`. |
| New assertion kind | [`bajutsu/common/scenario/models/assertions/`](../../bajutsu/common/scenario/models/assertions/) (`<name>.py`), field on `Assertion` in `assertion.py` | `@_evaluator` in [`bajutsu/common/assertions/evaluate/_functions.py`](../../bajutsu/common/assertions/evaluate/_functions.py). Run `make docs-reference`. |
| New CLI command (feature) | `bajutsu/<feature>/cli.py` (or a `cli/` package) with `register(app)` | Add the module to `_FEATURE_MODULE_NAMES` in [`bajutsu/cli/__init__.py`](../../bajutsu/cli/__init__.py). |
| New CLI command (no feature) | [`bajutsu/cli/commands/`](../../bajutsu/cli/commands/) (`<name>.py`) | Picked up by directory scan. Tests in `tests/`. |
| CLI option that several commands share | [`bajutsu/cli/options.py`](../../bajutsu/cli/options.py) (`Annotated` aliases) | `make docs-reference` leaves the command reference unchanged. |
| New backend | [`bajutsu/common/drivers/`](../../bajutsu/common/drivers/) (`<name>/`) and [`bajutsu/common/platform_lifecycle/environments/`](../../bajutsu/common/platform_lifecycle/environments/) | Checklist in [drivers](drivers.md#adding-a-backend). |
| New config key | [`bajutsu/common/config/schema/`](../../bajutsu/common/config/schema/) (`target_config.py`, `defaults.py`, or `platform/`) | Expose it in [`bajutsu/common/config/effective/`](../../bajutsu/common/config/effective/). Run `make docs-reference`. |
| New evidence kind | `_CAPTURE_KINDS` in [`bajutsu/common/scenario/models/_base.py`](../../bajutsu/common/scenario/models/_base.py) | Writer branch in `capture()` in [`bajutsu/common/evidence/core/_functions.py`](../../bajutsu/common/evidence/core/_functions.py). |
| New AI provider | [`bajutsu/common/ai/`](../../bajutsu/common/ai/) (`<name>.py`) | Register in [`bajutsu/common/ai/registry.py`](../../bajutsu/common/ai/registry.py) (see [recording-agent](recording-agent.md)). |
| New serve endpoint | `Route` in [`bajutsu/serve/routes/_shared.py`](../../bajutsu/serve/routes/_shared.py), logic in [`bajutsu/serve/operations/`](../../bajutsu/serve/operations/) | The `role` of the `Route`, which [`authz.py`](../../bajutsu/serve/authz.py) reads. |

Generated references under `docs/reference/generated/` come from `make docs-reference`. Never edit them by hand.

## Tests

`tests/` follows the package tree without matching it one to one.

| Path | Holds |
|---|---|
| [`tests/`](../../tests/) (`test_*.py`) | Most unit tests, one file per topic. |
| [`tests/scenario/`](../../tests/scenario/), [`orchestrator/`](../../tests/orchestrator/), [`runner/`](../../tests/runner/), [`report/`](../../tests/report/), [`run_identity/`](../../tests/run_identity/), [`serve/`](../../tests/serve/), [`ai/`](../../tests/ai/), [`maestro/`](../../tests/maestro/) | Tests grouped by package. |
| [`tests/fixtures/`](../../tests/fixtures/), [`tests/data/`](../../tests/data/) | Captured trees, language-neutral selector and protocol fixtures (`fixtures/be0408/`). |
| [`tests/driver_conformance.py`](../../tests/driver_conformance.py) | The `Driver` conformance contract. Not collected itself. |
| [`tests/drivers/test_driver_conformance.py`](../../tests/drivers/test_driver_conformance.py) and siblings | The contract run per backend. |

- The fake driver ([`bajutsu/common/drivers/fake/fake_driver.py`](../../bajutsu/common/drivers/fake/fake_driver.py)) is an in-memory `Driver`. Its `react` callback scripts how the screen changes after an action. The runner's tests run on it with no device.
- [`DriverConformanceContract`](../../tests/driver_conformance.py) states the invariants every backend meets. They are: ambiguity fails, capabilities match behavior, scroll is non-inertial. A backend implements `ConformanceHarness` and subclasses the contract. Pytest collects the inherited bodies.
- `make test` runs the default selection ([`Makefile`](../../Makefile)). Default `addopts` in [`pyproject.toml`](../../pyproject.toml) exclude these markers:
  - `web`, `ondevice` and `live`.
  - `postgres` and `mcp_wire`.
- `make check` is the full gate ([`Makefile`](../../Makefile)).

## References

- [`pyproject.toml`](../../pyproject.toml)
- [`bajutsu/`](../../bajutsu)
- [`tests/`](../../tests)
- [`Package.swift`](../../Package.swift)
- [`Makefile`](../../Makefile)
- [`BajutsuKit/`](../../BajutsuKit)
- [`BajutsuAndroid/`](../../BajutsuAndroid)
- [`BajutsuAndroidUIAutomatorServer/`](../../BajutsuAndroidUIAutomatorServer)
- [`IdentifierTool/`](../../IdentifierTool)
