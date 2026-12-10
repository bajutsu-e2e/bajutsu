# Maestro actuator

The `maestro` actuator drives an Android device through [Maestro](https://github.com/mobile-dev-inc/maestro). A run reaches it by name with `--backend maestro`. This page covers selection, the transport, and how the driver reads and acts. It also covers a silent Maestro and removal.

## Selection

`--backend android` resolves to `adb`, because the actuator stays out of `PLATFORMS`. The table in [`bajutsu/common/opt_in_actuators.py`](../../bajutsu/common/opt_in_actuators.py) maps `maestro` to the `android` platform. The same table names `adb` as the actuator whose environment `maestro` shares.

## Transport

Every Maestro call goes through one transport interface. The variable `BAJUTSU_MAESTRO_TRANSPORT` picks one of two transports.

| Value | Entry point | Screen read | Tap |
|---|---|---|---|
| `mcp` (default) | One long-lived `maestro mcp` server, spoken to over its standard input | about 0.1 seconds | about 0.9 seconds |
| `cli` | One `maestro` process per call | 4 to 6 seconds | 6 to 8 seconds |

The CLI starts a Java Virtual Machine (JVM) and a Maestro driver on every call. The Model Context Protocol (MCP) server pays both once. Each start opens a web viewer at port 9999. A machine runs one MCP transport at a time.

## Prerequisites

- **The `maestro` CLI on `PATH`.** Install it from Maestro's own Homebrew tap, `mobile-dev-inc/tap`. The core `maestro` formula installs an unrelated product.
- **The default adb server.** The device must sit on it. Maestro looks a serial up at port 5037 and never reads `ANDROID_ADB_SERVER_PORT`. The driver checks the serial first. A missing serial ends the run with a setup error. Without the check, Maestro probes the emulator ports and can wait on a console port forever.

Every Maestro process starts with `MAESTRO_CLI_NO_ANALYTICS` and `MAESTRO_DISABLE_UPDATE_CHECK` set. A run then depends on neither network call.

## Reading and acting

`query()` reads Maestro's view hierarchy, and the adb backend's own parser maps it to `Element` values. A scenario resolves the same element on either actuator. The mapper drops what System UI draws, such as the status bar, unless nothing else is on screen.

Selector resolution stays in the shared base layer. An ambiguous selector fails before Maestro sees it.

Each gesture becomes a Maestro flow that holds one command from an allowlist:

- **Taps:** `tapOn`, `doubleTapOn`, and `longPressOn`, each with `retryTapIfNoChange: false`. Maestro otherwise repeats a tap that changed nothing.
- **Other input:** `swipe`, `inputText`, `eraseText`, and `back`.
- **Refused:** `launchApp`, `clearState`, `runFlow`, and `repeat`. Each could reset the app or act twice. A unit test pins the refusal.

Maestro holds a long press for its own fixed time. The driver records a `longPress` step's duration but cannot apply it.

Maestro evaluates `${...}` in a command's text as JavaScript. The driver refuses to type text that holds `${`, and the step ends with an unsupported-action error.

What Maestro's commands lack goes through an `adb shell` side channel:

- `select` sends Ctrl+A with `input keycombination`. `copy` and `paste` send Ctrl+C and Ctrl+V the same way.
- `press` sends its key with `input keyevent`, every repetition in one call.
- `openUrl` and `app:` use `am start`, and the activity dump confirms the app in front.

The side channel never runs `uiautomator` or the resident server. Both contend with Maestro's on-device driver for the one UI automation connection. The environment skips the resident server for the same reason.

## When Maestro does not answer

A call into Maestro ends one of three ways, and each has its own rule.

| Outcome | Example | Driver action |
|---|---|---|
| The request never left | A process that never started | Restart the transport and retry once. |
| The request left and no reply came | A timeout | Log a warning and carry on as if the gesture landed. Never resend it. |
| Maestro replied with an error | A rejected command | End the step with Maestro's message. |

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

[`tests/test_maestro_removal_ledger.py`](../../tests/test_maestro_removal_ledger.py) is the removal ledger. It lists the lines under `bajutsu/` that name Maestro outside the package. It skips the flow translator's lines. A new reference fails it.

To remove the actuator:

1. Delete the package and its tests.
2. Delete this page, and its rows in [`README.md`](README.md) and [`mkdocs.yml`](../../mkdocs.yml).
3. Delete the package's entries in [`coverage-floors.json`](../../coverage-floors.json).
4. Delete the lines the ledger lists, then run `make check`.

## References

- [`bajutsu/common/drivers/maestro/`](../../bajutsu/common/drivers/maestro/): the driver, the transports, and the hierarchy mapper.
- [`bajutsu/common/opt_in_actuators.py`](../../bajutsu/common/opt_in_actuators.py): the opt-in actuator table.
- [`tests/test_maestro_removal_ledger.py`](../../tests/test_maestro_removal_ledger.py): the removal ledger.
- [Drivers](drivers.md): the Driver Protocol and backend registry.
