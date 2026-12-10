# Bajutsu documentation

Bajutsu is a natural-language-driven end-to-end testing tool for iOS, Android, and the web. A YAML
scenario drives one driver interface, and a deterministic runner decides pass or fail. Pick the
entrance that matches what you want to do.

| I want to... | Start here |
|---|---|
| Use the tool: install it, write scenarios, run them | [Quickstart](start/quickstart.md) |
| Understand the internals: components, contracts, data flow | [Architecture](internals/architecture.md) |
| Contribute: set up, pass the gate, open a pull request | [Contributing](contributing/README.md) |

## Learn

1. [Quickstart](start/quickstart.md) runs the web demo to a first `PASS`.
2. [Your first scenario](start/first-scenario.md) writes, breaks, and fixes one.
3. [Onboard your app](start/onboard-your-app.md) adds your own app as a target.
4. [iOS Simulator](start/ios.md) and [Android emulator](start/android.md) cover the extra setup.

## Look up

| Page | Holds |
|---|---|
| [Concepts](concepts.md) | The rules every other page assumes |
| [Cookbook](guides/cookbook.md) | Task recipes, each a complete scenario |
| [Cheatsheet](reference/cheatsheet.md) | The grammar on one page |

## All sections

| Section | Holds |
|---|---|
| [Start](start/README.md) | Tutorials from install to a first passing scenario |
| [Guides](guides/README.md) | Task-oriented steps for authoring, reporting, and CI, plus advanced usage: multiple targets, device clouds, hardware, and self-hosting |
| [Reference](reference/README.md) | Exact behavior of the scenario language, CLI, config, and outputs |
| [Internals](internals/README.md) | How the layers, run pipeline, drivers, and server are built |
| [Contributing](contributing/README.md) | The path from idea to merged change |
| [Python API](api/README.md) | The public surface of the Python core, built from docstrings |
