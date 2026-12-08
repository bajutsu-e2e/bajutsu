<p align="center">
  <img src="assets/icons/logo.png" alt="Bajutsu logo" width="200" height="200">
</p>

# Bajutsu

**Describe the test in plain language. AI writes it. A deterministic runner decides.**

Bajutsu (馬術) is an end-to-end testing tool for iOS, Android, and the web. A scenario is a YAML file
that drives one backend-agnostic driver interface. AI authors scenarios and investigates runs that
did not pass. A machine-checked runner alone decides `pass` or `fail`.

## The idea: AI writes, a machine judges

Most AI testing tools let a model decide whether a run passed. The verdict then changes from run to
run, and nobody can trust the gate. Bajutsu splits the work into two tiers and keeps AI out of the
second one.

```mermaid
flowchart LR
  subgraph T1["Tier 1: author and investigate (AI, advisory)"]
    GOAL["Goal in plain language"] -->|record| SC
    MAP["Screens of the app"] -->|crawl| SC
    TRI["Diagnosis of a run"]
  end
  SC["Scenario (YAML)<br/>you review and commit it"]
  subgraph T2["Tier 2: run (no AI, ever)"]
    RUN["Deterministic runner"] --> V["pass or fail<br/>plus evidence"]
  end
  SC -->|run| RUN
  V -->|did not pass| TRI
  TRI -.->|proposes a fix| SC
```

- **Tier 1 proposes.** `record` turns a goal into steps. `crawl` maps the screens.
- **Tier 1 explains.** `triage --ai` diagnoses a run that did not pass.
- **Tier 1 output is a file.** You read it, edit it, and commit it.
- **Tier 2 decides.** `run` reads the scenario and nothing else.
- **Tier 2 never calls a model.** The same scenario gives the same verdict on every machine.

## Why you can trust a verdict

- **Machine-checkable assertions only.** Assertions and step outcomes produce the verdict.
- **Condition waits only.** A wait watches the element tree or the network log.
- **One capped pause.** The `sleep` step needs a reason, and the determinism audit lists it.
- **An ambiguous selector stops the run.** A selector matching two elements never taps the first.
- **A fresh environment per scenario.** The app reinstalls, or the web scenario gets a new context.
- **Unsupported work is refused up front.** Preflight turns away a scenario the backend cannot run.

## A scenario reads like a test plan

```yaml
scenarios:
  - name: sign in and count one tap
    steps:
      - tap: { id: onboarding.start }
      - type: { text: "a@b.com", into: { id: auth.email } }
      - type: { text: "pw", into: { id: auth.password } }
      - tap: { id: auth.submit }
      - wait: { for: { id: home.title }, timeout: 5 }
      - tap: { id: counter.increment }
    expect:
      - value: { sel: { id: counter.value }, equals: "1" }
```

The file names no platform, and selectors use accessibility ids. The `targets.<name>` config entry
holds everything specific to one app.

## Architecture

One scenario drives one driver interface. Each backend implements that interface for a platform.
The runner, the assertions, and the evidence code stay the same on every platform.

```mermaid
flowchart TD
  S["Scenario (YAML)"] --> R["Deterministic runner<br/>steps, waits, assertions"]
  C["Config: targets.name<br/>per-app differences"] --> R
  R --> D{{"One driver interface"}}
  D --> X["XCUITest<br/>iOS Simulator and device"]
  D --> A["adb<br/>Android emulator and device"]
  D --> P["Playwright<br/>Chromium"]
  R --> O["manifest.json, report.html, junit.xml<br/>screenshots, trees, video, logs"]
```

Details are in [docs/internals/architecture.md](docs/internals/architecture.md) and
[docs/concepts.md](docs/concepts.md).

## What you get

| Capability | What it gives you | Read |
|---|---|---|
| Evidence | Screenshots, element trees, video, and logs, with secrets masked | [evidence](docs/guides/evidence.md) |
| Reports | `report.html` for people, `junit.xml` for Continuous Integration (CI) | [reports](docs/guides/reports.md) |
| Code generation | A native XCUITest, Playwright, or UI Automator test with no Bajutsu runtime | [codegen](docs/guides/codegen.md) |
| Web UI | `serve` runs scenarios, shows reports, and authors new scenarios | [web-ui](docs/guides/web-ui.md) |
| Agents | A Model Context Protocol (MCP) server lets an agent run scenarios | [cli](docs/reference/cli.md#mcp) |
| Device cloud | Physical devices and Amazon Web Services (AWS) Device Farm | [device-cloud](docs/guides/device-cloud.md) |

## Try it

Install [git](https://git-scm.com) and [uv](https://docs.astral.sh/uv/) first. This runs the
web demo through Playwright on any OS.

```bash
git clone https://github.com/bajutsu-e2e/bajutsu && cd bajutsu
uv sync --extra web
make -C demos/web e2e
```

A passing run ends with `PASS  <path>/runs/<run-id>/manifest.json`. The report is `report.html`
beside it.

Then let AI write a scenario. Install the `ai` extra and set `ANTHROPIC_API_KEY`:

```bash
bajutsu record --target web --backend web --config demos/web/demo.config.yaml \
  --goal "get started, sign in, increment twice, check the counter shows 2" \
  --out tmp/counter.yaml --no-erase
bajutsu run --scenario tmp/counter.yaml --target web --backend web --config demos/web/demo.config.yaml
```

The second command replays the recorded file with no model involved.
[AI authoring](docs/guides/ai-authoring.md) covers providers, handoff, and secrets.

## Where to go next

| I want to... | Start here |
|---|---|
| Use the tool | [docs/start/quickstart.md](docs/start/quickstart.md) |
| Author scenarios with AI | [docs/guides/ai-authoring.md](docs/guides/ai-authoring.md) |
| Understand the rules behind a verdict | [docs/concepts.md](docs/concepts.md) |
| Understand the internals | [docs/internals/architecture.md](docs/internals/architecture.md) |
| Contribute | [CONTRIBUTING.md](CONTRIBUTING.md) |

## Supported platforms

| Platform | Backend | Needs |
|---|---|---|
| iOS Simulator | XCUITest | macOS with Xcode |
| Android | adb | Android toolchain and an emulator |
| Web | Playwright | Chromium, on any OS |

## License

Apache-2.0. See [LICENSE](LICENSE).
