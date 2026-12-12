# Glossary: concepts and architecture

This page defines the layer, runner, and determinism terms of Bajutsu in alphabetical order. Each entry links to the page that owns the topic. The main list of terms is [the glossary](glossary.md).

- **Alert guard**: The runner guard that clears system alerts and TipKit tips during a step or wait. It makes no model call. It retries a blocked step once per cleared blocker. `--no-system-alert-handling` turns it off. See [run pipeline](../internals/run-pipeline.md). Code: [`_interrupt_guard.py`](../../bajutsu/common/orchestrator/loop/_interrupt_guard.py).
- **Backend registry**: The module that maps each platform to its actuators. It picks the actuator from the target config, the scenario, and `--backend`. Then it builds the driver. See [drivers](../internals/drivers.md#backend-registry). Code: [`backends.py`](../../bajutsu/common/backends.py).
- **BajutsuKit**: The Swift in-app library for test builds. It offers network capture and mocks. It also holds the control channel, touch markers, a WebView bridge, and a z-order responder. The same package holds the resident XCUITest runner. See [architecture](../internals/architecture.md#on-device-components). Code: [`BajutsuKit`](../../BajutsuKit/Sources/BajutsuKit).
- **Cancel**: A cancel request raises `RunCancelled` at a step boundary or inside a poll. The run's `SIGTERM` handler makes one. The scenario ends with `failure: "cancelled"` and keeps its evidence. See [run pipeline](../internals/run-pipeline.md). Code: [`cancellation.py`](../../bajutsu/common/cancellation.py).
- **Control channel**: The inbound half of a network collector. The runner sends a mid-scenario command to the app through it and reads the confirmation. `setMocks` is one such command. A collector with no route to the app has no channel. The command then fails with a `control channel:` reason. See [network](scenario/network.md). Code: [`control_channel.py`](../../bajutsu/common/evidence/network/control_channel.py).
- **`Crash` recovery**: An abnormal backend exit counts as infrastructure. The runner re-runs the scenario on a fresh lease. `BAJUTSU_CRASH_RETRIES` sets the retry count. Two budget variables bound the time. Later attempts force `reinstall: erase`. See [run pipeline](../internals/run-pipeline.md). Code: [`recovery`](../../bajutsu/common/runner/recovery/_functions.py).
- **Cycle settle**: The rule that lets a screen with a repeating cycle of states count as settled. A blinking banner is one example. The wait settles when new states stop arriving. The target key `cycleSettle` tunes it. Both `settled` and `renderSettled` apply it. See [settle config](config-settle.md). Code: [`recurrence.py`](../../bajutsu/common/orchestrator/waits/recurrence.py).
- **Deterministic core**: The `bajutsu.common` packages that decide pass or fail. They include the runner, orchestrator, assertions, and evidence. They make no model call. They never import the periphery. See [architecture](../internals/architecture.md#layers). Code: [`runner`](../../bajutsu/common/runner/).
- **Determinism audit**: `bajutsu audit`, a device-free static score of a scenario's stability. It grades selectors on the stability ladder. It flags loose waits and coordinate gestures. See [CLI](cli.md). Code: [`audit`](../../bajutsu/analysis/audit/_functions.py).
- **`ElementNotTappable`**: The error for a unique match that another element covers. A tap on it scrolls a bounded distance to clear the element and retries once. See [selectors](scenario/selectors.md). Code: [`gestures.py`](../../bajutsu/common/orchestrator/actions/handlers/gestures.py).
- **Environment**: The per-platform protocol that installs, launches, and tears down an app. A driver talks to the screen and nothing else. `environment_for` picks the class. A new platform adds an environment and no runner branch. See [drivers](../internals/drivers.md#lifecycle-seam). Code: [`environment.py`](../../bajutsu/common/platform_lifecycle/protocols/environment.py).
- **Import contract**: A layering rule that `make lint-imports` (import-linter) checks. One rule says the deterministic core never imports the periphery. CI enforces the one-way layer diagram this way. See [architecture](../internals/architecture.md#import-contracts). Code: [`pyproject.toml`](../../pyproject.toml).
- **Minimum wait timeout**: `BAJUTSU_MIN_WAIT_TIMEOUT`, an environment floor that raises every `wait` timeout. Slow CI lanes set it so a short budget cannot flake. See [waits](scenario/waits.md). Code: [`_functions.py`](../../bajutsu/common/orchestrator/waits/_functions.py).
- **Orchestrator**: The deterministic Tier 2 run loop. Each step runs as act, wait, then verify. The run stops at the first error. Machine assertions decide pass or fail. See [run pipeline](../internals/run-pipeline.md). Code: [`orchestrator`](../../bajutsu/common/orchestrator/).
- **Periphery**: The model-backed and hosting code outside the deterministic core. It covers agents, AI providers, screenshots, and GitHub Actions helpers. A run never reaches it. See [architecture](../internals/architecture.md#layers). Code: [`agents`](../../bajutsu/common/agents/).
- **`ReadLagProvider`**: An opt-in protocol for a backend whose reads trail the last actuation. Android is one. It reports the seconds `scroll` waits before it decides the content ended. A backend without it stays fail-fast. See [drivers](../internals/drivers.md#optional-provider-protocols). Code: [`read_lag_provider.py`](../../bajutsu/common/drivers/base/read_lag_provider.py).
- **`renderSettled`**: A condition wait that reads the rendered screen, not the element tree. It compares luminance grids of two captures. It passes when the changed area is at rest. See [waits](scenario/waits.md). Code: [`render_settle.py`](../../bajutsu/common/orchestrator/waits/render_settle.py).
- **Settle config**: The target keys `renderSettle` and `cycleSettle`. They decide when the screen counts as settled for `until: renderSettled` and `until: settled`. A step cannot override them. See [settle config](config-settle.md).
- **Stability ladder**: The grade the audit gives a selector from its strongest field. `id` or `idMatches` without `index` is stable. Fields such as `label`, `traits`, and `within` are moderate. `index` or `css` is fragile. See [selectors](scenario/selectors.md#stability-ladder). Code: [`audit`](../../bajutsu/analysis/audit/_functions.py).
- **Stall diagnostics**: A bounded capture of simulator, device, and machine state when a backend stalls. `BAJUTSU_STALL_DIAGNOSTICS` turns it on. It writes files and never changes a verdict. See [run pipeline](../internals/run-pipeline.md). Code: [`stall_diagnostics.py`](../../bajutsu/common/stall_diagnostics.py).
- **System alert by role**: A `systemAlert` interrupt answers an OS prompt by kind and a `choice`. Kinds include `notifications` and `tracking`. It never matches button text. It works in any language the label table covers. See [interrupts](scenario/interrupts.md#system-alert-entries). Code: [`alert_guard_config.py`](../../bajutsu/common/orchestrator/types/alert_guard_config.py).

## References

- [`docs/internals/architecture.md`](../internals/architecture.md)
- [`docs/internals/drivers.md`](../internals/drivers.md)
- [`docs/internals/run-pipeline.md`](../internals/run-pipeline.md)
- [`docs/reference/config-settle.md`](config-settle.md)
- [`docs/reference/scenario/interrupts.md`](scenario/interrupts.md)
- [`docs/reference/scenario/selectors.md`](scenario/selectors.md)
- [`docs/reference/scenario/waits.md`](scenario/waits.md)
- [`bajutsu/common/orchestrator/`](../../bajutsu/common/orchestrator/)
- [`bajutsu/common/runner/`](../../bajutsu/common/runner/)
- [`bajutsu/common/platform_lifecycle/`](../../bajutsu/common/platform_lifecycle/)
- [`bajutsu/common/drivers/base/`](../../bajutsu/common/drivers/base/)
- [`bajutsu/analysis/audit/`](../../bajutsu/analysis/audit/)
