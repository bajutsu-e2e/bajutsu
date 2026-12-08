# Architecture

Bajutsu is a Python core with thin on-device components. This page names the layers and the import rules that keep the deterministic core isolated. It also places the Swift and Kotlin parts. It lists where to start for each common change. It ends with the test layout. People and agents who change the code are the audience.

Source: [`pyproject.toml`](../../pyproject.toml), [`bajutsu/`](../../bajutsu), [`tests/`](../../tests). Also [`BajutsuKit/`](../../BajutsuKit), [`BajutsuAndroid/`](../../BajutsuAndroid). Also [`BajutsuAndroidUIAutomatorServer/`](../../BajutsuAndroidUIAutomatorServer), [`IdentifierTool/`](../../IdentifierTool)

## Layers

Dependencies point downward, never upward. The deterministic core never imports the periphery.

```mermaid
flowchart TD
  CLI["bajutsu.cli (Typer app)"]
  FEAT["Feature packages<br/>run, record, crawl, triage, codegen,<br/>mcp, repl, serve, analysis, maestro"]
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
| Entry | `bajutsu/cli/` | Builds the Typer app lazily. Mounts each feature's `register(app)`. Runs `bootstrap` (loads `.env`, configures logging). |
| Features | `bajutsu/run/`, `record/`, `crawl/`, `triage/`, `codegen/`, `mcp/`, `repl/`, `serve/`, `analysis/`, `maestro/` | One command family each. `run` resolves inputs and calls the pipeline. `serve` is the control plane (see [serve](serve.md)). |
| Packaged skill | `bajutsu/scenario_author_skill/` | No code. The Claude Code skill that [`skill install`](../reference/cli-rerun-skill.md#skill-install) copies into a project. `SKILL.md` is the drafting playbook. `references/` holds verbatim copies of eleven `docs/` pages that a test keeps identical to their source. |
| Periphery | `common/agents/`, `common/ai/`, `common/screenshots.py`, `common/github/actions` | Model-backed authoring and investigation (see [recording-agent](recording-agent.md)). Never reachable from `run`. |
| Core: contract | `common/scenario/`, `common/config/` | Scenario schema, loading, expansion. Config schema and `resolve()` to `Effective`. |
| Core: execution | `common/runner/`, `common/orchestrator/` | Device pool and lease, per-scenario pipeline, step loop (see [run-pipeline](run-pipeline.md)). |
| Core: judgment and output | `common/assertions/`, `common/evidence/`, `common/report/`, `common/run_meta/` | Assertion evaluation, evidence capture and masking, manifest, JUnit, HTML. |
| Core: gates | `common/capability/`, `common/doctor/`, `common/lint.py`, `common/target_lint.py` | Capability preflight, worker capability, command policy, readiness score, lint. |
| Driver seam | `common/drivers/base/`, `common/drivers/actuation/` | The `Driver` Protocol, `Element`, `Selector`, errors (see [drivers](drivers.md)). |
| Backends | `common/drivers/{xcuitest,adb,playwright,fake,webview,xcuitest_live}/`, `common/platform_lifecycle/`, `common/backend_cli/`, `common/backends.py` | One driver and one lifecycle environment per actuator. Backend registry. |
| On-device | `BajutsuKit/`, `BajutsuAndroid/`, `BajutsuAndroidUIAutomatorServer/`, `IdentifierTool/` | Native code that runs on the device or inside the app (below). |

List the modules of any package with `make repo-map ARGS="--code"`. Add `--grep <word>` to narrow it. Use `ARGS="--methods <path>"` for a file's signatures.

## Import contracts

`make lint-imports` runs import-linter over the `[tool.importlinter]` table in `pyproject.toml`. The table sets `root_package = "bajutsu"` and `include_external_packages = true`.

| # | Name | Type | Rule |
|---|---|---|---|
| 1 | Deterministic core is independent of the periphery | forbidden | The sources below must not import `bajutsu.serve`, `bajutsu.mcp`, `bajutsu.codegen`, `bajutsu.common.agents`, `bajutsu.triage`, `bajutsu.record`, `bajutsu.common.screenshots`, `bajutsu.crawl.guide`, `bajutsu.common.github.actions`, `bajutsu.run`, or `bajutsu.repl`. |
| 2 | Deterministic core stays free of the `db/oauth` hosting extras | forbidden | `bajutsu.common.config`, `bajutsu.common.drivers`, `bajutsu.common.runner`, and `bajutsu.common.scenario` must not import `sqlalchemy`, `alembic`, `psycopg`, `authlib`, `joserfc`, or `cryptography`. |
| 3 | Scenario schema and Driver Protocol stay a portable inner contract | forbidden | `bajutsu.common.scenario`, `bajutsu.common.drivers.base`, and `bajutsu.common.drivers.actuation` must not import the orchestrator, runner, assertions, evidence, report, config, `capability.preflight`, doctor, or lint modules. |
| 4 | Only the artifact sink can derive a writable run directory | protected | Only `bajutsu.common.evidence.sink` may import `bajutsu.common.run_meta.root`. |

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
- Run-directory writes go through the evidence sink so masking applies. Reading goes through `common/run_meta/files.py`.

## On-device components

| Directory | Language | Role |
|---|---|---|
| `BajutsuKit/` (`Sources/BajutsuKit`) | Swift | In-app library for test builds: network capture (`URLProtocol`), mocks, control channel, touch markers, WebView bridge, z-order responder. |
| `BajutsuKit/` (`Sources/BajutsuRunner`, `Runner/`) | Swift | The resident XCUITest runner. Serves the loopback HTTP API the iOS driver calls. `Runner/project.yml` is the generic runner project. |
| `BajutsuAndroid/` | Kotlin | In-app library for debug builds: clipboard, location, push, network capture, WebView debugging. |
| `BajutsuAndroidUIAutomatorServer/` | Kotlin | App-independent instrumentation that the Python side installs. Serves screen reads over a loopback socket. |
| `IdentifierTool/` | Kotlin | Standalone Android library giving stable `resource-id` or `content-desc` (Compose `testTag`, Views `android:id`). |

`Package.swift` at the repository root exports the `BajutsuKit` and `BajutsuRunner` libraries. Each channel's Python side sits under `bajutsu/common/drivers/` and `bajutsu/common/evidence/network/`.

## To change X, start in Y

| Change | Start in | Then |
|---|---|---|
| New step action | `bajutsu/common/scenario/models/actions/<name>.py`, field on `Step` in `models/steps/step.py` | Handler `@_handler("<field>")` in `bajutsu/common/orchestrator/actions/handlers/`. Capability needs in `bajutsu/common/capability/capability_preflight.py`. Run `make docs-reference`. |
| New assertion kind | `bajutsu/common/scenario/models/assertions/<name>.py`, field on `Assertion` in `assertion.py` | `@_evaluator` in `bajutsu/common/assertions/evaluate/_functions.py`. Run `make docs-reference`. |
| New CLI command (feature) | `bajutsu/<feature>/cli.py` (or a `cli/` package) with `register(app)` | Add the module to `_FEATURE_MODULE_NAMES` in `bajutsu/cli/__init__.py`. |
| New CLI command (no feature) | `bajutsu/cli/commands/<name>.py` | Picked up by directory scan. Tests in `tests/`. |
| New backend | `bajutsu/common/drivers/<name>/` and `bajutsu/common/platform_lifecycle/environments/` | Checklist in [drivers](drivers.md#adding-a-backend). |
| New config key | `bajutsu/common/config/schema/` (`target_config.py`, `defaults.py`, or `platform/`) | Expose it in `bajutsu/common/config/effective/`. Run `make docs-reference`. |
| New evidence kind | `_CAPTURE_KINDS` in `bajutsu/common/scenario/models/_base.py` | Writer branch in `capture()` in `bajutsu/common/evidence/core/_functions.py`. |
| New AI provider | `bajutsu/common/ai/<name>.py` | Register in `bajutsu/common/ai/registry.py` (see [recording-agent](recording-agent.md)). |
| New serve endpoint | `Route` in `bajutsu/serve/routes/_shared.py`, logic in `bajutsu/serve/operations/` | Role in `bajutsu/serve/authz.py` (`required_role`). |

Generated references under `docs/reference/generated/` come from `make docs-reference`. Never edit them by hand.

## Tests

`tests/` follows the package tree without matching it one to one.

| Path | Holds |
|---|---|
| `tests/test_*.py` | Most unit tests, one file per topic. |
| `tests/{scenario,orchestrator,runner,report,run_identity,serve,ai,maestro}/` | Tests grouped by package. |
| `tests/fixtures/`, `tests/data/` | Captured trees, language-neutral selector and protocol fixtures (`fixtures/be0408/`). |
| `tests/driver_conformance.py` | The `Driver` conformance contract. Not collected itself. |
| `tests/test_driver_conformance*.py` | The contract run per backend. |

- The fake driver (`bajutsu/common/drivers/fake/fake_driver.py`) is an in-memory `Driver`. Its `react` callback scripts how the screen changes after an action. The runner's tests run on it with no device.
- `DriverConformanceContract` states the invariants every backend meets. They are: ambiguity fails, capabilities match behavior, scroll is non-inertial. A backend implements `ConformanceHarness` and subclasses the contract. Pytest collects the inherited bodies.
- `make test` runs the default selection. Default `addopts` exclude these markers:
  - `web`, `ondevice` and `live`.
  - `postgres`, `mcp_wire` and `roadmap_dates`.
- `make check` is the full gate.
