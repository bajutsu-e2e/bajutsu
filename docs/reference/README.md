# Reference

Exact behavior of the scenario language, the command line, the config, and the outputs. Each page holds one entry per construct. The generated pages hold the exhaustive key and option tables.

| Page | Covers |
|---|---|
| [Scenario file](scenario/README.md) | The scenario file forms, top-level keys, load rules, and a page per step, wait, and assertion family. |
| [Cheatsheet](cheatsheet.md) | The grammar on one page, with a link to the page that owns each full list. |
| [CLI](cli.md) | Every `bajutsu` command grouped by job, including what `--help` leaves out. |
| [CLI: rerun and skill](cli-rerun-skill.md) | `run --rerun-failed` and `skill install` in depth. |
| [Config](config.md) | How Bajutsu finds, layers, and validates `bajutsu.config.yaml`. |
| [Config: hooks](config-hooks.md) | External commands that a target's `hooks` block runs around a run and each scenario. |
| [Config: settle](config-settle.md) | The `renderSettle` and `cycleSettle` keys that decide when the screen counts as settled. |
| [Config: posture](config-posture.md) | The `posture` key that picks the route `setPosture` poses a foldable Simulator's hinge through. |
| [Config: tap synthesis](config-tap-synthesis.md) | The iOS `driver.runner.tapSynthesis` key that picks how the runner delivers a tap. |
| [Config: tap resolution](config-step-execution.md) | The iOS `driver.runner.stepExecution` key that picks where a single tap resolves its selector. |
| [Config: scroll speed](config-scroll-velocity.md) | The iOS `driver.runner.scrollVelocity` key that pins one speed for every `scroll` drag. |
| [Outputs](outputs.md) | The run directory tree, the `manifest.json` fields, the JUnit, Common Test Report Format, and HTML exports, and the exit codes. |
| [Manifest schema versions](manifest-versions.md) | The `manifest.json` fields each `schemaVersion` carries. |
| [Platform support](platform-support.md) | The backends, the operating system each needs, and capability preflight. |
| [Glossary](glossary.md) | Definitions of the terms the CLI, config, and scenario files use, with category pages for concepts, architecture, and features. |
| [Glossary: concepts and architecture](glossary-concepts-architecture.md) | The tiers, the layers, and how the runner stays deterministic. |
| [Glossary: scenario language](glossary-scenario.md) | Steps, assertions, selectors, waits, and control flow. |
| [Glossary: drivers and platforms](glossary-drivers-platforms.md) | Backends, drivers, and platform-specific machinery. |
| [Glossary: evidence and reporting](glossary-evidence-reporting.md) | What a run captures and how reports are built. |
| [Glossary: AI authoring and triage](glossary-ai-authoring.md) | The AI paths that author scenarios and diagnose broken runs. |
| [Glossary: configuration](glossary-configuration.md) | Config layers, targets, and settings. |
| [Glossary: server and workers](glossary-server-workers.md) | The serve API, queues, workers, and hosting. |
| [Glossary: CLI and contributor tooling](glossary-tooling.md) | Commands and the contributor workflow. |
| [Generated reference](generated/README.md) | Key, option, and capability tables built from the code. |
