# Concepts

Bajutsu is an end-to-end testing tool. A YAML scenario drives one driver interface that has backends for iOS, Android, and the web. AI helps you author scenarios and investigate runs that did not pass. A deterministic runner alone decides pass or fail. Every other page links here for these principles.

## The two tiers

| | Tier 1: authoring and investigation | Tier 2: the deterministic runner |
|---|---|---|
| Purpose | Write scenarios, explore the app, diagnose runs that did not pass | Run scenarios as the regression gate |
| AI | Optional, advisory | Never called |
| Commands | `record`, `crawl`, `triage --ai`, `serve` | `run`, `lint`, `codegen`, `report`, and the rest |
| Output | A scenario file, a screen map, a diagnosis | A verdict, a manifest, evidence |

Tier 1 output is a proposal ([`record/`](../bajutsu/record/), [`crawl/`](../bajutsu/crawl/), [`triage/`](../bajutsu/triage/)). A scenario that AI wrote is an ordinary YAML file. You review and commit it, and the runner treats it like any other.

## Determinism rules

- **Machine-checkable assertions only.** Pass or fail comes from [assertions](../bajutsu/common/assertions/) and each step's own outcome. No model judges a run.
- **Condition waits only.** A wait watches the element tree or the network log ([`waits/`](../bajutsu/common/orchestrator/waits/)). The one fixed pause is the [`sleep`](../bajutsu/common/scenario/models/actions/sleep.py) step. It takes at most 30 `seconds` and a non-empty `reason`. The determinism audit lists it.
- **An [ambiguous selector](../bajutsu/common/drivers/base/ambiguous_selector.py) fails at once.** A selector matching two or more elements never taps the first. Add `within` or `index`.
- **A fresh environment per scenario.** [`subject.reinstall`](../bajutsu/common/config/preconditions.py) defaults to `clean`: uninstall, then install. `overwrite` keeps app data. `data` empties the app's containers and keeps the app installed ([what survives](reference/platform-support.md#what-reinstall-data-leaves-on-ios)). `erase` wipes the device where the platform can. A web scenario gets a new browser context.
- **Unsupported work fails first.** [Preflight](reference/platform-support.md#capability-preflight) refuses a scenario its backend cannot run.

## Platform, backend, target, subject

| Term | Meaning | Example |
|---|---|---|
| Platform | The kind of system under test | `ios`, `android`, `web` |
| Backend (actuator) | The driver implementation for a platform | `xcuitest`, `adb`, `playwright`, `fake` |
| Target | One `targets.<name>` config entry: a platform plus everything specific to one app | `targets.shop` |
| Subject | What the target tests: bundle or package id, built app path, or page URL | `subject.id`, `subject.url` |

A scenario never names a platform or a backend. Per-app differences live in the [target](../bajutsu/common/config/schema/target_config.py): ids, build commands, and evidence settings. The tool, the drivers, and the runner stay the same across apps. `--backend` accepts the target's platform, its actuator name, or `fake` ([source](../bajutsu/common/backends.py)).

## What calls an AI model

The commands below alone reach a model. Every other command, including `run`, never calls a model.

✅ calls a model, ❌ calls none.

| Command or feature | Calls a model | Needs configured |
|---|---|---|
| [`record`](../bajutsu/record/cli.py) | ✅ authoring agent, plus the system-alert guard unless `--no-system-alert-handling` | A provider credential |
| [`crawl`](../bajutsu/crawl/cli.py) | ✅ action proposer, tab locator, and the system-alert guard unless turned off | A provider credential |
| [`triage`](../bajutsu/triage/cli.py) | ❌ rule-based agent | Nothing |
| `triage --ai` | ✅ diagnosis agent | A provider credential |
| `triage --flaky --ai` | ✅ cross-run diagnosis agent | A provider credential |
| [`serve`](../bajutsu/serve/) UI: Record, Crawl, Triage, assertion enrichment | ✅ when you start one of those jobs | A provider credential for the target |
| `serve` UI: Run and everything else | ❌ | Nothing |
| [`mcp`](../bajutsu/mcp/tools.py) | ❌ the connected agent calls `bajutsu_run` and `bajutsu_doctor` | Nothing |
| [`doctor`](../bajutsu/cli/commands/doctor.py) | ❌ it only reports whether a credential is present | Nothing |
| [`skill install`](../bajutsu/cli/commands/skill.py) | ❌ it copies files into a project | Nothing |
| `run`, `lint`, `codegen`, `report`, `export`, `audit`, `approve`, `coverage`, `impact`, `flakiness`, `stats`, `trace`, `repl`, `bundle`, `worker` | ❌ | Nothing |

The installed skill drafts scenarios inside Claude Code, an external coding agent. The drafting never runs inside the `bajutsu` process, so the table gives it no row. See [`skill install`](reference/cli-rerun-skill.md#skill-install).

A command that needs a credential and finds none exits 2 before it touches a device ([source](../bajutsu/cli/_shared.py)). The provider comes from the [`ai` block](../bajutsu/common/config/schema/ai_settings.py) of a target or of `defaults`, or from [`BAJUTSU_AI_PROVIDER`](../bajutsu/common/agents/ai_config.py).

| `ai.provider` | Authenticates with |
|---|---|
| `api-key` (default) | The key in the environment variable named by `ai.keyEnv`, default `ANTHROPIC_API_KEY` |
| `bedrock` | The AWS credential chain, plus a provider-prefixed model id in `ai.model` or `BAJUTSU_BEDROCK_MODEL` |
| `ant` | The Anthropic CLI, signed in with `ant auth login` |
| `claude-code` | The `claude` CLI, signed in |
| `none` | Nothing: every AI path is refused |

Keys never live in config: [`ai.keyEnv`](../bajutsu/common/config/schema/ai_settings.py) holds a variable name alone. See [config](reference/config.md) for the `ai` block.

## Out of scope

- Judging a run with a model.
- Fixed waits beyond the capped `sleep` step.
- Running iOS targets on a non-macOS machine: the [`xcuitest`](../bajutsu/common/drivers/xcuitest/) backend needs macOS.
- Unit testing. Bajutsu drives a running app through its accessibility tree or DOM.

The [glossary](reference/glossary.md) defines the terms.

## References

- [`bajutsu/run/`](../bajutsu/run/)
- [`bajutsu/common/orchestrator/`](../bajutsu/common/orchestrator/)
- [`bajutsu/common/backends.py`](../bajutsu/common/backends.py)
- [`bajutsu/common/agents/ai_config.py`](../bajutsu/common/agents/ai_config.py)
- [`bajutsu/common/ai/registry.py`](../bajutsu/common/ai/registry.py)
- [`bajutsu/common/config/preconditions.py`](../bajutsu/common/config/preconditions.py)
- [`bajutsu/record/`](../bajutsu/record/)
- [`bajutsu/crawl/`](../bajutsu/crawl/)
- [`bajutsu/triage/`](../bajutsu/triage/)
- [`bajutsu/mcp/`](../bajutsu/mcp/)
