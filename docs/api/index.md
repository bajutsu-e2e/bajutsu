# Python API reference

The public surface of the Python core, rendered by `make docs` from docstrings and typed
signatures. The build reads the source statically and imports no module.

| Page | Covers |
|---|---|
| [Configuration](config.md) | The config schema and its resolution to one target's effective config. |
| [Scenario schema](scenario.md) | The scenario models and the loaders. |
| [Driver & selectors](drivers.md) | The `Driver` protocol and the `Selector` and `Element` types. |
| [Runner](runner.md) | Running scenarios through a device pool and writing the report. |
| [Assertions](assertions.md) | The assertions the deterministic runner evaluates. |
| [Network](network.md) | The `NetworkExchange` model that request assertions match. |
