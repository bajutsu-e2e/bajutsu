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
| [Outputs](outputs.md) | The run directory tree, the `manifest.json` fields, the JUnit, Common Test Report Format, and HTML exports, and the exit codes. |
| [Platform support](platform-support.md) | The backends, the operating system each needs, and capability preflight. |
| [Glossary](glossary.md) | Short definitions of the terms the CLI, config, and scenario files use. |
| [Generated reference](generated/README.md) | Key, option, and capability tables built from the code. |
