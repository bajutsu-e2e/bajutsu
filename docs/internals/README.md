# Internals

How Bajutsu works inside: layers, the run pipeline, the drivers, and the server. Read the architecture page first, then the page for the part you change.

| Page | Covers |
|---|---|
| [Architecture](architecture.md) | The layers, the import rules, the on-device parts, where to start for each change, and the test layout. |
| [Run pipeline](run-pipeline.md) | `bajutsu run` from the command line to the verdict. |
| [Drivers](drivers.md) | The `Driver` protocol, optional provider protocols, capability registration, and a checklist for a new backend. |
| [Maestro actuator](maestro-actuator.md) | The opt-in `maestro` actuator for Android: selection, transport, how it reads and acts, failure handling, and removal. |
| [Selector resolution](selector-resolution.md) | The algorithm that turns a selector and a screen snapshot into one element. |
| [Recording agent](recording-agent.md) | The agent protocol behind `bajutsu record` and `bajutsu crawl`. |
| [Serve and workers](serve-and-workers.md) | How the server and a worker split one job: roles, layouts, job states, leases, and what happens when a worker stops. |
| [Serve](serve.md) | The control plane behind `bajutsu serve` and `bajutsu worker`: processes, HTTP API, queue, leases, storage, and auth. |
