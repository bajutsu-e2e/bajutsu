**English** · [日本語](BE-0528-web-explicit-viewport-ja.md)

# BE-0528 — Set a web target's viewport size without changing its user agent

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0528](BE-0528-web-explicit-viewport.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0528") |
| Implementing PR | [#2678](https://github.com/bajutsu-e2e/bajutsu/pull/2678) |
| Topic | Platform support |
<!-- /BE-METADATA -->

## Introduction

A web [target](../../docs/reference/glossary.md) sets its browser window size by naming a Playwright device preset. A preset also replaces the user agent (UA), the touch input, and the mobile flag. This proposal sets the size without those side effects, in two places.

- **Target config.** `runsOn.browser` gains a `viewport` (width and height) and an optional `deviceScaleFactor`. Every scenario on the target starts at that size, with the desktop UA and pointer input.
- **A `setViewport` step.** A scenario resizes the page mid-run. The step waits until the page reports the new size. The step runs on the web alone, behind a new capability.

## Motivation

[BE-0228](../BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation.md) lets `runsOn.browser.emulate` name a Playwright device preset. A preset sets five properties together. Two describe the screen: the viewport and the scale. Three describe the device: `is_mobile`, `has_touch`, and the UA. The [BE-0228](../BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation.md) design also described an explicit mode with a custom viewport. The shipped item covers presets alone. A team cannot ask for "desktop, 768 pixels wide". [BE-0228](../BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation.md) also rejected a `setViewport` step by name. Its reason was that an imperative resize invites non-deterministic mid-scenario changes. This item reverses that decision and answers the reason in the design. A condition wait follows the resize. Each scenario starts in a fresh browser at the target's size.

Four needs follow from that gap.

- **Responsive breakpoints.** A team checks the layout around a Cascading Style Sheets (CSS) breakpoint. Typical ones are 768, 1024, and 1440 pixels. No preset sits on a chosen breakpoint.
- **Width without a UA change.** Some apps serve a mobile page based on the UA. A preset changes the UA with the width, so a width check and a UA check blur together. A team may also want a desktop UA at a narrow width.
- **Resize behavior.** Some pages react to a resize while they run. They collapse a menu or keep a draft, for example. A target-level size never changes during a scenario, so it cannot exercise that path.
- **Stable visual baselines.** A baseline image depends on the pixel size and the scale. A preset's contents can change when Playwright updates. A fixed number cannot.

Shipping the change gives two observable differences. Take a target with `viewport: { width: 768, height: 1024 }`. Its before and after screenshots have that size. The page still reports a desktop UA and no touch support. After a `setViewport` step, the next screenshot has the new size. The page's `window.innerWidth` reports the new width.

## Detailed design

### Target config

`runsOn.browser` gains two optional keys.

```yaml
targets:
  web-tablet-width:
    platform: web
    runsOn:
      browser:
        kind: [chromium, firefox, webkit]
        viewport: { width: 768, height: 1024 }
        deviceScaleFactor: 1
```

`viewport` takes a positive integer `width` and a positive integer `height`. A target must give both. `deviceScaleFactor` takes a positive number. Either key can appear alone. A target with neither key gets today's context, so existing targets run unchanged.

**Relation to `emulate`.** A preset already carries its own viewport and scale. Suppose a target names a preset in `emulate` and also sets one of the new keys. That target gives two answers to one question. Config load fails on the combination with an error that names both keys. An override would put a mobile UA at a size the preset never describes. This item removes that mixed state. The default `emulate: desktop` combines freely with the new keys.

**Context creation.** The driver passes `viewport` and `device_scale_factor` to `new_context`. They sit beside the existing `reduced_motion="reduce"`. The driver sets no other emulation field. The UA, `is_mobile`, and `has_touch` keep their desktop values. The driver resolves the values at start. Then `reset_context` and `relaunch` build an identical context. The values follow the path `emulate` already takes. That path runs through `make_driver`, `WebEnvironment.start`, and the doctor's screen probe.

**Browser matrix.** A `kind` list or `--browsers` runs the same target once per browser. Each browser gets the same `viewport`. The screenshots of one scenario then have the same size across the matrix.

### The `setViewport` step

```yaml
steps:
  - setViewport: { width: 375, height: 812, timeout: 5 }
  - assert:
      - visible: { id: menu-toggle }
```

The step takes the same `width` and `height` as the target key. The driver calls Playwright's `set_viewport_size` on the page. It then waits until `window.innerWidth` and `window.innerHeight` report the new size. The step requires a `timeout` in seconds that bounds the wait. Every other condition-wait step requires its bound the same way. The scenario thus always names the number an author can raise. The wait is a condition wait, so no fixed pause enters the run. A page that never reports the size fails the step with both sizes in the message.

The step changes the viewport alone. Playwright fixes the scale, the UA, and the touch input when it creates the context. A live page cannot change them. The step accepts no `deviceScaleFactor` for that reason. A step that switched presets would need a new context, which drops the page's state.

**Scope of a resize.** A resize lasts until the scenario ends. A `relaunch` step reopens the same page and keeps the new size. Each scenario runs in a fresh browser built from the target config. Every scenario thus starts at the target's size. The crawl's `reset_context` and `relaunch` build the context from the same values. Two scenarios never depend on the order they run in.

**Capability gating.** A new capability, `viewportResize`, gates the step. The Playwright driver lists it in its `CAPABILITIES`. The run's capability set leaves it out when the target's `emulate` names a preset. That set comes from `capabilities_for_run`. It already narrows by config for the iOS device backends. The live driver's `capabilities()` narrows the same way, so the two sets agree. A context with a preset in `emulate` sets `is_mobile`. The page's own viewport meta tag can then set the layout width. The reported size would not match the requested one. The wait would time out on a correct resize. The iOS and Android backends never advertise the capability. On another backend, the capability preflight fails a scenario that uses the step. The preflight stops it before the scenario starts. The step's locations come from `_deep_step_locations`, as for `navigate`. That walk also reaches steps nested in a `web:` or `app:` block and in interrupts. The shallow walk that `selectOption` uses misses a nested `setViewport`. The step would then stop the run late, after a device lease. The same check refuses the step on a target with a preset. Config load refuses the target keys with a preset in the same way. The serve routing surface stays static. A route carries no target config, so the `web` route advertises `viewportResize`. A job for a preset target routes to a web worker. That worker's run preflight refuses the step before the scenario starts.

**Code generation.** The Playwright generator emits `page.setViewportSize` for the step. The XCUITest and UI Automator generators emit a labeled comment line for the step. The comment says the step runs on the web and is not generated, as it does for `navigate`.

### Visual baselines

A baseline recorded at one size cannot match a screenshot of another size. The visual comparison already reports that case as a size mismatch. The baseline path comes from `paths.baselines` and the file name the scenario gives. Two targets that run one scenario read the same baseline unless each sets its own `paths.baselines`. A target that sets `viewport` or a preset in `emulate` gives itself its own `paths.baselines`. The docs state that rule, and this item leaves the baseline path unchanged. Within one scenario, each `visual` assertion names its baseline file. Assertions before and after a `setViewport` need different names. A shared name makes the comparison report a size mismatch.

### Work breakdown (MECE)

1. **Config surface.** Add `viewport` and `deviceScaleFactor` to the web browser model and check their ranges. Fail on a combination with a preset in `emulate`. Add both keys to the list of non-condition keys in `unpack_conditions`, next to `emulate`.
2. **Context wiring.** Pass the values to `new_context` and keep them across `reset_context` and `relaunch`.
3. **The `setViewport` step.** Add the step to the scenario schema and its handler. Resize, then wait on the reported size within the required `timeout`.
4. **Driver interface, capability, and code generation.** Add `set_viewport` to the `Driver` Protocol. Every other driver gets a stub that raises `UnsupportedAction`. The two XCUITest drivers and the adb driver get the stub. The WebView driver gets it as well. The fake driver instead records the resize and advertises `viewportResize`. It does the same for `selectOption` and `navigate`. The handler tests run against it. The tracing wrapper forwards the method: add `set_viewport` to `_TRACED_METHODS`. Add `viewportResize` to the Playwright driver's `CAPABILITIES`. Drop it in `capabilities_for_run` and in the live `capabilities()` for a preset target. Update the `capabilities_for_route` docstring, which claims the route and run sets never disagree. Collect the step's locations with `_deep_step_locations`. Emit the step in the Playwright generator. Emit the labeled comment line in the others.
5. **Tests.** Cover the context arguments, the unchanged default, and the conflict error. Cover the same size on every matrix browser. Cover stability across reset and relaunch. Cover the step's wait and its timeout message. Cover that the next scenario starts at the target's size. Cover the preflight on a mobile backend. Cover that `capabilities_for_run` leaves the token out for a preset target. Cover a `setViewport` nested in a `web:` block on a mobile target. Add a driver-conformance case for `viewportResize`. A backend without the capability passes it by raising `UnsupportedAction`.
6. **Docs.** Describe the keys in `docs/configuration.md` and `docs/drivers.md`. Describe the step in the scenario reference. Update the `docs/ja/` mirrors. State the rule against combining the keys with a preset. State the rule that a sized target keeps its own `paths.baselines`. State that `visual` assertions on each side of a `setViewport` need different baseline names.

The item stays within the prime directives. A viewport is constant data, and the step waits on a condition. No model enters the run or CI gate (directive 1). A constant size and a waited resize keep the layout reproducible (directive 2). The size lives in target config (directive 3). The step passes the same capability gate as the other steps that run on the web alone.

## Alternatives considered

| Option | Why it was not chosen |
|---|---|
| Use the nearest preset | The preset changes the UA and the touch input with the size. That mixing is what this item removes. |
| Let a preset keep its UA and take a `viewport` override | A mobile UA lands at a size the preset does not describe. A refused combination has one meaning and needs one test. |
| Define custom presets in config, such as `devices: { tablet-width: { viewport, userAgent } }` | The mechanism is flexible but heavy for the common need, a width alone. A later item can add it without breaking these keys. |
| Target config alone, with no step | [BE-0228](../BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation.md) rejected a step so that the environment stays stable during a run. A target-level size cannot test resize behavior. The step keeps that stability where it counts: it waits for the new size, and each scenario starts from the target's size. |
| A step that switches presets mid-run | A preset changes the UA and touch input, which need a new context. A new context drops the page's state, so the step would amount to a relaunch. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Config surface (`viewport` and `deviceScaleFactor`, conflict check against `emulate`)
- [x] Context wiring (`new_context` kwargs, stable across `reset_context` and `relaunch`)
- [x] The `setViewport` step (schema, handler, size wait, required `timeout`)
- [x] Driver interface, capability, and code generation
- [x] Tests
- [x] Docs (configuration, drivers, and the scenario reference in both languages, with the baseline rule)

Log:

- [#2678](https://github.com/bajutsu-e2e/bajutsu/pull/2678) — Shipped all six units in one change. The step's failure message names the size the page reports, not only the requested one. The actuation record gains a `setViewport` gesture over a new `window` channel. The `platform-parity.md` page gains a `viewportResize` row, because its test requires a row for every capability token.

## References

- [BE-0228 — Web device mode (desktop / mobile emulation)](../BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation.md)
- [BE-0076 — Selectable browser engines & cross-browser compatibility matrix (web backend)](../BE-0076-web-cross-browser-engines/BE-0076-web-cross-browser-engines.md)
- [Playwright — viewport and device scale factor](https://playwright.dev/python/docs/emulation#viewport)
- [configuration.md](../../docs/reference/config.md)
- [drivers.md](../../docs/internals/drivers.md)
