**English** · [日本語](BE-XXXX-maestro-actuator-spike-ja.md)

# BE-XXXX — Maestro actuator behind a removable transport seam

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-XXXX](BE-XXXX-maestro-actuator-spike.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| Implementing PR | [#2902](https://github.com/bajutsu-e2e/bajutsu/pull/2902) |
| Topic | Driver & backend architecture |
<!-- /BE-METADATA -->

## Introduction

This item adds an opt-in Android actuator named `maestro`. The actuator reads and drives the screen through Maestro instead of Bajutsu's own resident server. Maestro is an open-source mobile UI automation tool.

The item does not propose to replace Bajutsu's own runners with Maestro. A review of the dependency risks found that replacement would cost more than it saves today. The item builds a reversible experiment instead. The experiment measures whether Bajutsu can sit on Maestro. Every Maestro-specific line can leave again through a deletion that `make check` verifies.

The actuator sits behind one small transport interface with two implementations. The first starts the Maestro Command Line Interface (CLI) once per call. The second keeps a Model Context Protocol (MCP) server running. The driver talks to it over standard streams. The first stage measures speed and idempotence. It also counts the existing scenarios that fit Maestro's reach.

## Motivation

Bajutsu drives Android through a resident on-device server and a Python driver that talks to it. The Python driver spans 19 files and about 4,100 lines (`bajutsu/common/drivers/adb/`). The server-management code adds about 1,600 more (`bajutsu/common/backend_cli/adb_resident/`). iOS carries the same cost in its resident XCUITest runner.

Maestro maintains its own on-device drivers for the same job. They read the accessibility tree and inject gestures. Handing that job to Maestro looks like a way to shed maintenance. The subsections below weigh that idea before this item commits to anything.

### What building on Maestro would add

Maestro does not remove a dependency. It drives the same platform frameworks as Bajutsu's runners. Those are UI Automator on Android and XCTest on iOS. Building on Maestro adds a third-party layer between Bajutsu and those frameworks. The layer brings real benefits:

- Maestro absorbs new Android, iOS, and Xcode releases for a broad user base. Its users often hit a break before Bajutsu would.
- Maestro uses the Apache-2.0 license, so its current version stays forkable whatever happens later.
- With Bajutsu on top, the scenario format, selector resolution, and the verdict stay Bajutsu's own.

The same layer brings risks:

- **Maintenance may grow.** Some `adb` features have no Maestro counterpart. One is device-side re-resolution (BE-0339). Picker wheels are another. Two-finger gestures on a device without root are a third. Those features keep Bajutsu's own runner alive, so adoption could leave two paths to maintain.
- **Undocumented contracts.** The hierarchy JSON and the on-device protocol are internal. The public contract covers the flow YAML syntax and the CLI.
- **Priorities belong to someone else.** One company leads Maestro and sells Maestro Cloud. Bajutsu's needs, such as determinism and at-most-once actuation, carry no weight in that roadmap.
- **A different stance on flakiness.** Maestro absorbs flakiness through built-in waits and retries. Bajutsu fails fast instead (BE-0049).
- **A wider supply chain.** A JVM and the Maestro distribution join the toolchain.

### Whether the Maestro community will last

On 2026-12-03, Maestro's public repository showed an active project. It published a CLI release in almost every month of the year. Over the last 26 weeks, 31 authors made 238 commits. The same window showed concentration: two authors made about 62 percent of those commits. The project held 340 open issues, and 32 of them had no comment after more than six months.

The license keeps a fork possible. A fork means owning the on-device Kotlin and Swift code. That burden exceeds what adoption meant to save. Fairness requires one more figure: Bajutsu's own commits concentrate in two human authors as well. In-house work buys control over priorities. That control helps when the team has hands to use it.

The repository already holds a precedent. BE-0290 retired idb, a third-party actuator that Bajutsu kept as a second backend. Its capability set was a subset of XCUITest's, and two paths no longer justified the upkeep. A Maestro actuator could land in the same place.

### Where other tools can fill the gaps

One reply to those risks says that other tools can cover whatever Maestro cannot. A check against both codebases on 2026-12-03 found the claim true for most gaps. The dividing line is not the action path. The line falls where a mechanism needs Android's UI automation connection.

Android allows one UI automation client per device. Maestro's on-device driver holds that connection for as long as it runs. Bajutsu's resident server holds it as well, and so does `uiautomator dump`. Neither can run beside Maestro. Plain shell commands need no such connection. Examples are `input`, `am`, and `cmd`. The commands `pm`, `screencap`, and `sendevent` belong with them. They run beside Maestro on the same device.

Most gaps close with Maestro's own commands or with those shell commands:

| Gap | How it closes | Evidence |
|---|---|---|
| Uniform Resource Locator (URL) launch | Maestro's `openLink`, or `am start` with a view intent | `AndroidDriver.openLink` |
| Another app's screen | `am start`, then a screen read through Maestro | Bajutsu's `_bring_forward` uses `am start` |
| Photo selection | Maestro's `addMedia`, then taps on the picker | `AndroidDriver.addMedia` |
| Multibyte text input | Maestro's `inputText` through its own input method | Maestro PR #3211, merged 2026-07-01 |
| Text selection | `input keycombination` with Ctrl+A, Ctrl+C, and Ctrl+V | Bajutsu's own text selection uses this |
| Keys Maestro lacks | `input keyevent` with the key code | Bajutsu's own `press` uses this |
| Two-finger gestures | `sendevent` on a device with root | Bajutsu's own fallback uses this |

Three gaps stay open. Picker wheels need Bajutsu's resident server, and Maestro offers no picker command. Swiping the wheel and reading it again is possible but slow. Two-finger gestures on a device without root have no route. Maestro's on-device protocol carries a single pointer. Issue #1489 has asked for multi-touch since 2023 and is still open. Banner detection is the third gap. Step 0 found the system UI in Maestro's hierarchy. Step 6 checks that a heads-up banner shows up there as well.

A measurement shows the size of each tier. Of the 93 showcase scenarios that run on `adb`, the table counts those that pass preflight.

| Capability set | Scenarios that fit | What the rest lack |
|---|---|---|
| Maestro commands alone | 85 | Text selection 5, picker 2, two-finger 1 |
| Plus shell commands | 90 | Picker 2, two-finger 1 |
| Plus root on the emulator | 91 | Picker 2 |

The last column counts scenarios, and each of them lacks one capability alone. An earlier count of 78 had treated three capabilities as gaps. Those were URL launch, another app's screen, and photo selection. The first two have a Maestro command or a shell command that does the same. Photo selection does not: finding the picker needs each node's package, which Maestro's hierarchy omits. So *Capabilities* below drops `SELECT_PHOTOS`, and the shipped set admits 88 scenarios rather than the 90 this table counts.

### Who coordinates the run

Every composition of tools needs one coordinator. The coordinator checks capabilities before a run. It loops through act, wait, and verify. It resolves selectors and waits on conditions. It handles alerts and app exits, and it ties network traffic to the step that caused it. It captures evidence by rule and folds every result into one verdict. In Bajutsu, that work lives in `bajutsu/common/orchestrator/`.

With Maestro as the coordinator, Maestro's waits and retries decide the run. Observations from other tools then need hand-written glue to reach the verdict. That glue grows into an in-house tool. With Bajutsu as the coordinator, Maestro reads the screen and taps a point. Bajutsu's principles still decide. This item keeps Bajutsu as the coordinator.

### What this item contributes

These findings rule out a commitment and leave room for a measurement. This item builds the smallest experiment that answers the open questions. It adds nothing that makes the answer hard to act on. It contributes four parts:

- An opt-in Android actuator behind a transport interface.
- A harness that measures speed and idempotence for both transports.
- A preflight count of the scenarios that fit the actuator's capability set.
- A removal path whose cost a test pins.

Two unknowns remained open when this item began. Step 0 took a first measurement of each, and step 6 measures both in full. The first is latency. Neither Maestro entry point has a one-shot tap command, so every action costs one flow run. The CLI starts a Java Virtual Machine (JVM) per run. It also restarts the on-device driver per run. By default it reinstalls that driver too, and `--reinstall-driver=false` turns the reinstall off. The MCP server keeps one driver connection per device across calls. The second unknown is idempotence. Suppose the reply to a flow run gets lost after the request went out. The gesture may or may not have landed. A transport that cannot tell which should not carry a run.

The observable outcome is a short report. After this item ships, one command on an Android emulator prints three results. It prints them for each transport and for `adb`:

- The median and 95th-percentile latency of a screen read.
- The same two latencies for a tap.
- The number of taps the device received under an injected transport fault. The number must be 0 or 1, never 2.

A unit test prints the share of showcase scenarios that pass preflight under the actuator's set. A maintainer can then adopt a transport, keep the actuator as a side path, or remove it. Deleting the package and the listed registration lines leaves `make check` green. That result shows the actuator stayed removable.

## Detailed design

### Scope

The first stage covers Android alone. The `adb` actuator already has an emulator lane (`android-e2e.yml`). It also has a conformance harness to compare against. The actuator is opt-in. `--backend android` still resolves to `adb`. A run uses `maestro` when asked with `--backend maestro`.

iOS and web stay out. iOS carries the largest maintenance cost. Simulator runs take longer to verify, so iOS waits for the Android result. Maestro Cloud and the Cloud tools of the MCP server stay out as well.

Importing Maestro flow files as Bajutsu scenarios stays out of this item. That idea depends on the flow syntax alone, Maestro's most stable public contract. It carries the lowest lock-in of every option. It deserves its own item. Direct calls to Maestro's on-device drivers stay out, for the reasons in *Alternatives considered*. Nothing changes in the `adb` actuator, the scenario syntax, or the default backend resolution.

### Where the actuator sits

`bajutsu/common/backends.py` resolves a platform to its actuators in stability order. The `maestro` actuator stays out of that expansion, so `PLATFORMS["android"]` keeps `adb` alone. A second Android candidate would change the default. The scenario-aware selection of BE-0240 escalates to the last candidate as the richest. That candidate would be `maestro`, the poorer one.

A small table of opt-in actuators maps `maestro` to the `android` platform instead. It lives in `bajutsu/common/opt_in_actuators.py`, outside the driver package. `KNOWN_ACTUATORS`, `backend_override`, and `platform_of` read that table. `--backend maestro` then resolves, while `--backend android` never sees `maestro`. The same module offers `host_actuator`, which maps `maestro` to `adb`. The preflight, settings, pipeline, and doctor modules compared the actuator name with `"adb"` before. They now compare `host_actuator(name)`, so none of them names `maestro`. The default worker of the server does not advertise an opt-in actuator.

Launch, permissions, device control, and evidence do not pass through the `Driver` interface. They belong to the environment (`AndroidEnvironment`). It stays adb-based, and the new actuator reuses it. The bring-up starts the resident server, so step 5 added the subclass `MaestroEnvironment`. It skips that server and closes the drivers it built at teardown. The parent stays unchanged.

The design adds no configuration schema field. The variable `BAJUTSU_MAESTRO_TRANSPORT` (`cli` or `mcp`) selects the transport. The switch serves the experiment and is not a per-app setting. Leaving the schema alone means a removal needs no config migration.

Every Maestro process starts with `MAESTRO_CLI_NO_ANALYTICS` and `MAESTRO_DISABLE_UPDATE_CHECK` set. These switches turn off analytics and the update check. A run then depends on neither network call. The driver reports the output of `maestro --version` through `maestro_version()`.

### The transport seam

All Maestro access goes through one `Protocol`. The driver never learns which entry point it uses. The protocol has four methods:

- `hierarchy()` returns the raw view hierarchy text. The CLI transport runs `maestro hierarchy`, and the MCP transport calls `inspect_screen`.
- `run_flow(yaml, timeout)` runs one flow and reports the outcome. The CLI transport runs `maestro --device <serial> test`. The MCP transport calls `run` with `yaml`.
- `describe()` returns the Maestro version for the manifest.
- `close()` releases the process and the device. It closes the MCP server's input, which lets the server stop Maestro's on-device driver. It then runs `am force-stop dev.mobile.maestro` through the shell side channel. A leftover package does no harm, because Maestro reinstalls both at its next start. The CLI transport keeps that default reinstall and never passes `--reinstall-driver=false`. That flag left the driver running after a normal exit in step 0.

Screenshots stay with the existing adb evidence provider. The protocol needs no screenshot method.

Both transports name the device on every call. The CLI takes `--device`, and the MCP tools take `device_id`. Maestro looks the serial up on the adb server at port 5037 alone. It ignores `ANDROID_ADB_SERVER_PORT`. When the serial is missing there, Maestro probes the emulator ports one by one. In step 0 that probe stopped responding at an emulator console port, with no timeout. The transport checks the serial against the port 5037 server before it starts Maestro. It refuses with a clear error when the serial is missing.

A Maestro process that exits mid-call can leave its on-device driver running. That driver keeps the UI automation connection, and Bajutsu's `adb` reads stop responding. The transport runs the same `am force-stop` after any abnormal exit. The MCP replies also carry a text part addressed to a language model. The MCP transport keeps the JSON part and drops the rest. The server also opens a web viewer at port 9999 on every start. Two MCP servers on one machine would collide there. This experiment runs one MCP transport per machine. Parallel runs stay out of scope.

### Reading the screen

A mapper turns the raw hierarchy into `Element` values. Each value carries an identifier, a label, traits, and a frame. Maestro does not document the JSON schema of `hierarchy` or `inspect_screen`. Step 0 committed real output as fixtures under `tests/fixtures/maestro/`, and the mapper follows them. The two entry points use two formats. The CLI prints full attribute names. `inspect_screen` abbreviates them, as in `rid` and `txt`. It also leaves out each value that equals a stated default. The mapper normalizes both into one form.

Each node carries `resource-id`, `text`, and `accessibilityText`. It also carries `hintText`, `bounds`, and `class`. The state flags are `clickable`, `enabled`, and `focused`. Three more are `checked`, `selected`, and `scrollable`. No node names its package. The shell side channel reads `dumpsys activity activities` to find the app in front. The hierarchy includes the system UI. Step 0 found the status bar and the open notification shade in it.

Selector resolution stays in the shared base layer. `resolve_unique` fails on an ambiguous or empty match as it does for every other backend. Maestro never chooses among candidates.

### Acting

The actuator declares no `SEMANTIC_TAP`. The shared base layer resolves a selector to a frame and calls `tap_point`. Each action becomes a flow that holds one command. A builder module generates the YAML from an allowlist. A unit test asserts that no builder output contains `launchApp`, `clearState`, `runFlow`, or `repeat`. Those commands would change the app under test as a side effect of a tap. Every `tapOn` carries `retryTapIfNoChange: false`, and the same test asserts it. A retried tap would break the at-most-once rule. The builder writes the `appId` header from the target's config, so the driver never names an app.

The allowlist maps each driver method to one flow command:

- `tap_point(p)` becomes `tapOn` with `point: "x,y"`.
- `double_tap` and `long_press` become `doubleTapOn` and `longPressOn` at the resolved center. Maestro holds a long press for its own fixed time. The driver records the requested duration but cannot honor it.
- `swipe` and `scroll` become `swipe` with a start, an end, and a long duration. The duration keeps the scroll non-inertial (BE-0326).
- `type_text` becomes `inputText`. Maestro 2.7.0 and later types multibyte text through its own input method.
- `delete_text` becomes `eraseText`.
- `press_key` goes through the shell side channel for every key. One `input keyevent` call sends every press a step asks for. Maestro would need one flow per press.
- `back` becomes `back`.

Step 0 ran `tapOn`, `inputText`, `scrollUntilVisible`, and `extendedWaitUntil` on Maestro 2.13.0. Step 6 runs every other command in the allowlist against the installed version.

A shell side channel covers what Maestro's commands lack. It runs `adb shell` commands that need no UI automation connection. Text selection becomes `input keycombination`, and the remaining keys become `input keyevent`. URL launch and app switching become `am start`. The front-app check reads `dumpsys activity activities`. Cleanup runs `am force-stop dev.mobile.maestro`. The side channel never runs `uiautomator` or starts Bajutsu's resident server. Those would contend with Maestro for the connection. A unit test pins the allowlist of shell commands.

A transport call ends in one of three ways, and the driver treats each differently. The rule mirrors the one BE-0339 settled for the `adb` actuator.

- **The request never left.** A spawn error or a pipe closed before the write is a transport error. The driver restarts the transport and retries once. Nothing reached the device, so the retry is safe.
- **The request left and no reply came.** A timeout or a late pipe closure can hide a landed tap. The transport raises `MaestroActUncertain`. The driver catches it, logs a warning, and continues as if the gesture landed. It never resends. A missed gesture fails one condition wait. An extra gesture can corrupt the rest of the scenario.
- **Maestro replied with an error.** The command did not complete. The step fails with Maestro's message.

### Capabilities

The actuator starts from the `adb` capability set. It drops every token that has no route beside Maestro. The dropped tokens are these:

- `PICKER_WHEEL` and `RENDER_GRID`, which have no route outside the resident server.
- `MULTI_TOUCH`, whose one route beside Maestro needs root. The experiment does not assume root.
- `HANDLE_NOTIFICATION_BANNER`, until a run observes a heads-up banner in Maestro's hierarchy. Step 0 confirmed the notification shade but not the banner. The emulator in step 6 still carried a showcase build without the button that posts one.
- `SELECT_PHOTOS`, whose picker lookup depends on each node's package. Maestro's hierarchy names no package.
- `DEVICE_GROUP`, which would start one MCP server per member. Every server opens its viewer at the same port.
- `APP_TRACE`, which the `adb` actuator records as a tag-filtered `logcat` in its own interval code. The new driver records video and the device log in its intervals, and no trace.

The actuator keeps `TEXT_SELECTION`, `OPEN_URL`, `APP_CONTEXT`, and every `press` key token. Maestro's commands or the shell side channel serve each of them.

The `adb` set never held `SEMANTIC_TAP`, `HANDLE_SYSTEM_ALERT`, or `network`, so the new set lacks them too. The `network` token means native observation, which neither actuator offers. A `request` assertion still runs, because the app-side collector serves it.

The query and screenshot tokens stay declared: `QUERY`, `ELEMENTS`, and `SCREENSHOT`. So do the evidence tokens `VIDEO` and `DEVICE_LOG`. The device-control and permission tokens stay declared too. The environment serves them over adb, outside the driver. A step that needs a dropped token fails in preflight before the run starts, as for any backend.

### The comparison harness

One `ondevice` test module runs against a booted emulator and reports three measurements. It adds no CLI command and no Makefile target, so a removal deletes the module and nothing else.

- **Latency.** The harness runs `query()` and `tap_point` 30 times on the MCP transport and on `adb`. The CLI transport runs 5 times, because each call takes seconds. The `adb` row measures the dump path, since the resident server would contend with Maestro. The harness prints p50 and p95 in a table. No threshold applies.
- **Read purity.** The harness calls `query()` 20 times in a row on a static screen. All 20 element lists must be equal.
- **Act at most once.** A button increments a counter. The harness taps it 50 times and expects the counter to read 50 afterward. It then taps once and terminates the transport right after the request goes out. The count must stay at 0 or 1 in that case. The transport must raise `MaestroActUncertain`, and the driver must not resend.

Latency has no pass line, because adoption is a maintainer's decision and not a gate verdict. The two idempotence measurements pass or fail. The harness adds its own injection that terminates the transport after the write. The fault-injection lanes of BE-0305 serve as its model. It reuses the screen reseeding from BE-0114 and BE-0270. Step 0 used the counter on the showcase Log screen, and step 6 reuses it.

A fourth measurement needs no device. A unit test runs preflight over `demos/showcase/scenarios/` against the actuator's capability set. It prints the share that passes and the capability each other scenario lacks. The test asserts nothing about the share, so a lower share never fails the gate.

### Removing the actuator

The removal cost is a design goal, so a test pins it. The coupling points are:

- The new package, `bajutsu/common/drivers/maestro/`.
- The opt-in actuator table in `opt_in_actuators.py` and the `backends.py` lines that read it.
- One branch each in `factories.py` and in the provisioning requirements. The preflight, settings, pipeline, and doctor modules read `host_actuator` and need no change.
- The documentation sections.

Step 5 enumerated the exact lines and recorded 21 of them as a ledger inside a test. That test scans `bajutsu/` for the word `maestro` outside the package. It fails when the result differs from the ledger. A new reference elsewhere fails the gate until someone decides the coupling is worth it.

To remove the actuator, delete the package and the ledger lines. Delete the new tests and the documentation sections too. Then run `make check`. BE-0290 took the same path when it retired the idb actuator.

### What step 0 found

Step 0 ran Maestro 2.13.0 on an Android 15 emulator with the showcase Compose app. The three questions have answers:

- **A one-command flow leaves the app alone.** Its process ID did not change. The screen kept its state too. The flow still needs its `appId` header, on the MCP path as well.
- **The hierarchy covers the system UI as well.** It shows the status bar and the open shade. Step 0 did not test a heads-up banner. The installed showcase build predates the button that posts one.
- **Shell input lands beside Maestro.** Taps and key events took effect. Step 0 sent them with `input tap`, `input keycombination`, and `input keyevent`. `uiautomator dump` stopped responding until a 40-second timeout ended it.

Multibyte text with an emoji typed through `inputText` came out intact. The original input method returned afterward.

| Transport | Screen read | Tap |
|---|---|---|
| CLI | 4.1 to 5.9 seconds | 6.4 to 8.0 seconds |
| MCP | median 0.09 seconds, first call 2.6 | median 0.89 seconds, worst 1.53 |

The CLI pays for a JVM start and a driver start on each call. Skipping the driver reinstall saved little. Fifteen MCP taps on a counter raised it by fifteen.

Eight runs terminated the Maestro process right after a tap request went out. Four ended the MCP server, and four ended the CLI. The delays ranged from 0.1 to 7 seconds. Each time the counter rose by zero or one and never by two. Eight runs cannot prove the property, so step 6 keeps the full measurement.

Every terminated MCP server left the on-device driver running. Some terminated CLI runs left the driver or one of its two packages behind. `maestro hierarchy --reinstall-driver=false` left the driver running even after a normal exit. The cleanup in the transport seam answers these cases.

Two more observations bear on the design. Homebrew's own `maestro` formula installs an unrelated product. Maestro's documented tap is `mobile-dev-inc/tap`. The MCP server also starts a local web viewer at port 9999 on every start.

### Work breakdown

Each step is an independent unit. A reviewer can read one step alone, and each step makes one commit.

- **Step 0, probe Maestro.** No product code. Files: `tests/fixtures/maestro/` and this item. Done when the fixtures of `hierarchy` and `inspect_screen` are in the tree. The Progress log must also answer three questions. The first asks whether a one-command flow relaunches or resets the app. The second asks whether Maestro's hierarchy includes the system UI. The third asks whether shell `input` commands land while Maestro's driver runs. No prerequisite.
- **Step 1, the transport seam.** The step adds the protocol and the flow builders. It also adds the shell side channel and the errors. Files: `transport.py`, `flows.py`, `shell.py`, and `errors.py` under `bajutsu/common/drivers/maestro/`. Done when unit tests with a fake transport pass. They include the single-command allowlist test and the shell allowlist test. Prerequisite: step 0.
- **Step 2, hierarchy mapper.** File: `hierarchy.py` in the same package. Done when golden tests turn the step 0 fixtures of both formats into the same elements. Prerequisite: step 0.
- **Step 3, CLI and MCP transports.** Files: `cli_transport.py` and `mcp_transport.py`. Done when unit tests drive a stub `maestro` executable through both transports. One case terminates the process. Prerequisite: step 1.
- **Step 4, `MaestroDriver` and its capability set.** File: `maestro_driver.py`. Done when unit tests over a fake transport pass and `capabilities()` equals the declared constant. The preflight count test also prints its share. Prerequisites: steps 1 and 2.
- - **Step 5, registration and documentation.** The step registers the actuator and reuses the environment. It adds the ledger test and updates doctor and the documentation. Files: `backends.py`, the other ledger files, and `docs/internals/maestro-actuator.md` with its navigation rows in `mkdocs.yml` and `docs/internals/README.md`. Done when `--backend maestro` resolves to the actuator. The ledger test passes, and `make check` is green. Prerequisites: steps 3 and 4.
- **Step 6, on-device harness.** The step adds conformance, idempotence, and latency checks. They live in `tests/test_maestro_ondevice_android.py`, beside the other on-device modules. Done when the harness runs on an emulator. Its table and results land in the Progress log. Prerequisites: steps 3 and 5.

After step 6, a maintainer records one of three decisions in this item's Progress log. The first adopts a transport for the cases it covers. The second keeps the actuator as an opt-in side path. The third removes it through a separate change that follows the removal procedure above.

## Alternatives considered

| Alternative | Summary | Why not |
|---|---|---|
| Move to Maestro and drop Bajutsu | Rewrite the test assets as Maestro flows | Bajutsu's reason to exist goes with it: determinism, the AI-free verdict, and deep checks |
| Replace the runners, fill gaps with other tools | Maestro acts, and shell commands cover the rest | Picker wheels and two-finger gestures without root still need Bajutsu's own runner, so two paths remain |
| Call the on-device drivers directly | Use the iOS HTTP server and the Android gRPC server from Python | The protocol is internal and undocumented, so a Maestro update can break it silently |
| CLI transport alone | Call the CLI per step and stop | It cannot answer the question for a warm process, so the CLI stays as one transport |
| Hybrid | Maestro acts and the resident server keeps reading | The two contend for the UI automation connection |
| Maestro's JVM library in process | Load the client library through a Java bridge | A bridge adds a second runtime and a build dependency |
| Import Maestro flows | Translate flow files into Bajutsu scenarios | A different goal: it welcomes Maestro users without a runtime dependency |

The first row trades Bajutsu's principles for a smaller codebase. The trade fits a team that values a mainstream tool above determinism and verification depth. Bajutsu exists for the opposite priority.

The import row does not compete with this item. It depends on the flow syntax alone, Maestro's most stable public contract. It carries the lowest lock-in of every row. It belongs in a separate item.

We also dropped a fixed latency threshold for adoption. Any number chosen before the measurement would be a guess. The decision belongs to a maintainer.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Step 0: probe Maestro and commit the output fixtures
- [x] Step 1: transport protocol, flow builders, and errors
- [x] Step 2: hierarchy mapper
- [x] Step 3: CLI and MCP transports
- [x] Step 4: `MaestroDriver`, its capability set, and the preflight count
- [x] Step 5: registration, ledger test, doctor, and documentation
- [x] Step 6: on-device conformance, idempotence, and latency harness

The log follows.

- 2026-12-03: The proposal settled on a reversible experiment, not a replacement of Bajutsu's runners. A preflight count found that 78 of 93 showcase scenarios fit the declared capability set.
- 2026-12-03: A check of Maestro's source at cli-2.13.0 corrected the gap list. URL launch, app switching, photo selection, and multibyte text input have Maestro commands. Text selection and the remaining keys run as shell commands beside Maestro. The actuator's set grew to match, and 90 of 93 scenarios now fit. Picker wheels and two-finger gestures without root remain out of reach.
- 2026-12-03: Step 0 ran on an emulator and committed the fixtures. The MCP transport read the screen in 0.09 seconds and tapped in 0.89 seconds at the median. The CLI took 5 to 8 seconds per call. A terminated Maestro process left its driver holding the UI automation connection. The transport seam gained a cleanup step for that case. Maestro also reaches devices through the adb server at port 5037 and no other. The details are in *What step 0 found*.
- 2026-12-03: Steps 1 to 5 landed in one change. The actuator resolves with `--backend maestro` and never with `--backend android`. A ledger test pins the 21 lines outside the package that name it. Preflight admits 88 of the 93 showcase scenarios that the `adb` actuator runs. Two lack picker wheels, two lack photo selection, and one lacks a two-finger gesture. The count fell from 90 because the design dropped photo selection.
- 2026-12-03: Step 6 ran with Maestro 2.13.0 on an Android 15 emulator. Twenty reads in a row returned equal element lists. Each of fifty taps raised the counter by one. A tap cut off right after its request left landed zero times in five of five runs. Each time the transport raised `MaestroActUncertain`. The driver did not resend. Every command in the allowlist ran, multibyte text included. The latency table follows, in seconds.

  | Actuator | Runs | Read p50 | Read p95 | Tap p50 | Tap p95 |
  |---|---|---|---|---|---|
  | `maestro`, MCP | 30 | 0.22 | 0.42 | 1.13 | 1.48 |
  | `maestro`, CLI | 5 | 5.67 | 7.89 | 8.89 | 9.88 |
  | `adb`, dump path | 30 | 2.13 | 2.28 | 0.05 | 0.05 |

  The MCP server twice stopped replying for 30 seconds. The first stall followed a long press. The second came during the latency run, while the full test suite loaded the machine. A fresh server stalled as well, so the read ended in an error after one retry. Reruns on an idle machine passed. A maintainer's decision among the three outcomes is still open.

## References

- [Maestro MCP documentation](https://docs.maestro.dev/get-started/maestro-mcp): the tool list and the stdio transport.
- [Maestro CLI commands and options](https://docs.maestro.dev/maestro-cli/maestro-cli-commands-and-options): the `--device` flag, `test`, and the subcommands.
- [Maestro CLI environment variables](https://docs.maestro.dev/maestro-cli/environment-variables): the analytics and update-check switches.
- [Maestro repository](https://github.com/mobile-dev-inc/maestro): the license, the release history, and the commit activity cited above.
- [Maestro PR #3211](https://github.com/mobile-dev-inc/maestro/pull/3211): multibyte text input on Android.
- [Maestro issue #1489](https://github.com/mobile-dev-inc/maestro/issues/1489): the open request for multi-touch.
- [Maestro issue #3797](https://github.com/mobile-dev-inc/maestro/issues/3797): an open report that the driver fails on Android 17 with 2.13.0.
- [BE-0007](../BE-0007-android-backend/BE-0007-android-backend.md): the Android backend that this actuator parallels.
- [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md): Bajutsu's stance on flakiness, set against retry-based tools.
- [BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite.md) and [BE-0270](../BE-0270-android-adb-driver-conformance/BE-0270-android-adb-driver-conformance.md): the conformance contract and its adb harness.
- [BE-0240](../BE-0240-ios-capability-aware-actuator-selection/BE-0240-ios-capability-aware-actuator-selection.md): the scenario-aware selection that keeps `maestro` out of the platform expansion.
- [BE-0339](../BE-0339-adb-device-side-actuation/BE-0339-adb-device-side-actuation.md): the at-most-once rule for an uncertain act.
- [BE-0305](../BE-0305-driver-resilience-fault-injection/BE-0305-driver-resilience-fault-injection.md): the fault-injection lanes.
- [BE-0290](../BE-0290-xcuitest-default-ios-backend/BE-0290-xcuitest-default-ios-backend.md): the precedent for retiring a third-party actuator.
