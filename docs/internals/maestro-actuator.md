# Maestro actuator

The `maestro` actuator drives an Android device through [Maestro](https://github.com/mobile-dev-inc/maestro). A run reaches it by name with `--backend maestro`. This page lists how it is selected, how it reads and acts on a device, what it does when Maestro does not answer, and how to remove it.

## Selection

`--backend android` resolves to `adb`, because the actuator stays out of `PLATFORMS`. The table in [`bajutsu/common/opt_in_actuators.py`](../../bajutsu/common/opt_in_actuators.py) maps `maestro` to the `android` platform. The same table names `adb` as the actuator whose environment `maestro` shares.

## Transport

Every Maestro call goes through one transport interface. The variable `BAJUTSU_MAESTRO_TRANSPORT` picks one of two transports.

| Value | Entry point | Screen read | Tap |
|---|---|---|---|
| `mcp` (default) | One long-lived `maestro mcp` server, spoken to over its standard input | about 0.1 seconds | about 0.9 seconds |
| `cli` | One `maestro` process per call | 4 to 6 seconds | 6 to 8 seconds |

The CLI starts a Java Virtual Machine (JVM) and a Maestro driver on every call. The Model Context Protocol (MCP) server pays both once. The server opens a web viewer at port 9999 on every start, so a machine runs one MCP transport at a time.

## Prerequisites

- **The `maestro` CLI on `PATH`.** Install it from Maestro's own Homebrew tap, `mobile-dev-inc/tap`. The core `maestro` formula installs an unrelated product.
- **The device on the default adb server.** Maestro looks a serial up at port 5037 and ignores `ANDROID_ADB_SERVER_PORT`. The driver checks the serial before it starts Maestro, and a missing serial ends the run with a setup error. Without the check, Maestro probes the emulator ports and can wait on a console port forever.

Every Maestro process starts with `MAESTRO_CLI_NO_ANALYTICS` and `MAESTRO_DISABLE_UPDATE_CHECK` set, so a run depends on neither network call.

## Reading and acting

`query()` reads Maestro's view hierarchy, and the adb backend's own parser maps it to `Element` values. A scenario resolves the same element on either actuator. The mapper drops what System UI draws, such as the status bar, unless nothing else is on screen.

Selector resolution stays in the shared base layer, so an ambiguous selector fails before Maestro sees it.

Each gesture becomes a Maestro flow that holds one command from an allowlist:

- **Taps:** `tapOn`, `doubleTapOn`, and `longPressOn`, each with `retryTapIfNoChange: false`. Maestro otherwise repeats a tap that changed nothing.
- **Other input:** `swipe`, `inputText`, `eraseText`, and `back`.
- **Refused:** `launchApp`, `clearState`, `runFlow`, and `repeat`, which could reset the app or act twice. A unit test pins the refusal.

Maestro holds a long press for its own fixed time. The driver records a `longPress` step's duration but cannot apply it.

What Maestro's commands lack goes through an `adb shell` side channel:

- `select` sends Ctrl+A with `input keycombination`. `copy` and `paste` send Ctrl+C and Ctrl+V the same way.
- `press` sends its key with `input keyevent`, every repetition in one call.
- `openUrl` and `app:` use `am start`, and the activity dump confirms the app in front.

The side channel never runs `uiautomator` or the resident server, because both contend with Maestro's on-device driver for the one UI automation connection. The environment skips the resident server for the same reason.

## When Maestro does not answer

A call into Maestro ends one of three ways, and each has its own rule.

| Outcome | Example | Driver action |
|---|---|---|
| The request never left | A process that never started | Restart the transport and retry once. |
| The request left and no reply came | A timeout | Log a warning and carry on as if the gesture landed. Never resend it. |
| Maestro replied with an error | A command failure | Fail the step with Maestro's message. |

A Maestro process that ends mid-call can leave its on-device driver holding UI automation. The transport then runs `am force-stop dev.mobile.maestro`, as it does at teardown.

## Capabilities

The actuator declares the adb capability set minus the tokens that have no route beside Maestro.

| Token | Why it is absent |
|---|---|
| `pickerWheel`, `renderGrid` | They need the resident server. |
| `multiTouch` | Its one route needs a rooted device. |
| `selectPhotos` | It finds the picker by each node's package, and Maestro's hierarchy has none. |
| `deviceGroup` | It would start one MCP server per member against one viewer port. |
| `handleNotificationBanner` | No heads-up banner appears in Maestro's hierarchy. |
| `appTrace` | It is a tag-filtered `logcat` that this driver's intervals do not record. |

A scenario that needs one of these fails in preflight, as on any backend. A serve worker does not advertise the actuator, so it runs from a local `bajutsu run` alone.

## Removal

[`tests/test_maestro_removal_ledger.py`](../../tests/test_maestro_removal_ledger.py) lists every line outside the package that names Maestro, and it fails when a new reference appears. To remove the actuator, delete the package and its tests. Then delete this page and the lines the ledger lists, and run `make check`.

## References

- [`bajutsu/common/drivers/maestro/`](../../bajutsu/common/drivers/maestro/): the driver, the transports, and the hierarchy mapper.
- [`bajutsu/common/opt_in_actuators.py`](../../bajutsu/common/opt_in_actuators.py): the opt-in actuator table.
- [`tests/test_maestro_removal_ledger.py`](../../tests/test_maestro_removal_ledger.py): the removal ledger.
- [Drivers](drivers.md): the Driver Protocol and backend registry.
