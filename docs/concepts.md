# Concepts

Bajutsu is an end-to-end testing tool. A YAML scenario drives one driver interface that has backends for iOS, Android, and the web. AI helps you author scenarios and investigate runs that did not pass. A deterministic runner alone decides pass or fail. Every other page links here for these principles.

## The two tiers

| | Tier 1: authoring and investigation | Tier 2: the deterministic runner |
|---|---|---|
| Purpose | Write scenarios, explore the app, diagnose runs that did not pass | Run scenarios as the regression gate |
| AI | Optional, advisory | Never called |
| Commands | `record`, `crawl`, `triage --ai`, `serve` | `run`, `lint`, `codegen`, `report`, and the rest |
| Output | A scenario file, a screen map, a diagnosis | A verdict, a manifest, evidence |

Tier 1 output is a proposal. A scenario that AI wrote is an ordinary YAML file. You review and commit it, and the runner treats it like any other.

## Determinism rules

- **Machine-checkable assertions only.** Pass or fail comes from assertions and each step's own outcome. No model judges a run.
- **Condition waits only.** A wait watches the element tree or the network log. The one fixed pause is the `sleep` step. It takes at most 30 `seconds` and a non-empty `reason`. The determinism audit lists it.
- **An ambiguous selector fails at once.** A selector matching two or more elements never taps the first. Add `within` or `index`.
- **A fresh environment per scenario.** `subject.reinstall` defaults to `clean`: uninstall, then install. `overwrite` keeps app data. `erase` wipes the device where the platform can. A web scenario gets a new browser context.
- **Unsupported work fails first.** [Preflight](reference/platform-support.md#capability-preflight) refuses a scenario its backend cannot run.

## Platform, backend, target, subject

| Term | Meaning | Example |
|---|---|---|
| Platform | The kind of system under test | `ios`, `android`, `web` |
| Backend (actuator) | The driver implementation for a platform | `xcuitest`, `adb`, `playwright`, `fake` |
| Target | One `targets.<name>` config entry: a platform plus everything specific to one app | `targets.shop` |
| Subject | What the target tests: bundle or package id, built app path, or page Uniform Resource Locator (URL) | `subject.id`, `subject.url` |

A scenario never names a platform or a backend. Per-app differences live in the target: ids, build commands, and evidence settings. The tool, the drivers, and the runner stay the same across apps. `--backend` accepts the target's platform, its actuator name, or `fake`.

## What calls an AI model

The commands below alone reach a model. Every other command, including `run`, never calls a model.

| Command or feature | Calls a model | Needs configured |
|---|---|---|
| `record` | Yes: authoring agent, plus the system-alert guard unless `--no-system-alert-handling` | A provider credential |
| `crawl` | Yes: action proposer, tab locator, and the system-alert guard unless turned off | A provider credential |
| `triage` | No: rule-based agent | Nothing |
| `triage --ai` | Yes: diagnosis agent | A provider credential |
| `triage --flaky` | Yes: cross-run diagnosis agent | A provider credential |
| `serve` UI: Record, Crawl, Triage, assertion enrichment | Yes, when you start one of those jobs | A provider credential for the target |
| `serve` UI: Run and everything else | No | Nothing |
| `mcp` | No: the connected agent calls `bajutsu_run` and `bajutsu_doctor` | Nothing |
| `doctor` | No: it only reports whether a credential is present | Nothing |
| `skill install` | No: it copies files into a project | Nothing |
| `run`, `lint`, `codegen`, `report`, `export`, `audit`, `approve`, `coverage`, `impact`, `flakiness`, `stats`, `trace`, `repl`, `bundle`, `worker` | No | Nothing |

The installed skill drafts scenarios inside Claude Code, an external coding agent. The drafting never runs inside the `bajutsu` process, so the table gives it no row. See [`skill install`](reference/cli-rerun-skill.md#skill-install).

A command that needs a credential and finds none exits 2 before it touches a device. The provider comes from the `ai` block of a target or of `defaults`, or from `BAJUTSU_AI_PROVIDER`.

| `ai.provider` | Authenticates with |
|---|---|
| `api-key` (default) | The key in the environment variable named by `ai.keyEnv`, default `ANTHROPIC_API_KEY` |
| `bedrock` | The Amazon Web Services (AWS) credential chain, plus a provider-prefixed model id in `ai.model` or `BAJUTSU_BEDROCK_MODEL` |
| `ant` | The Anthropic Command Line Interface (CLI), signed in with `ant auth login` |
| `claude-code` | The `claude` CLI, signed in |
| `none` | Nothing: every AI path is refused |

Keys never live in config: `ai.keyEnv` holds a variable name alone. See [config](reference/config.md) for the `ai` block.

## Out of scope

- Judging a run with a model.
- Fixed waits beyond the capped `sleep` step.
- Running iOS targets on a non-macOS machine: the `xcuitest` backend needs macOS.
- Unit testing. Bajutsu drives a running app through its accessibility tree or Document Object Model (DOM).

The [glossary](reference/glossary.md) defines the terms.
