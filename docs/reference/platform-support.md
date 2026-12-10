# Platform support

A backend, also called an actuator, drives each platform through one driver interface. This page lists the backends and the operating system each needs. It also explains capability preflight and how iOS and Android behave differently. The capability matrix lives in [capabilities](generated/capabilities.md).

## Backends

| Platform | Backend | Drives | Machine OS | Available when |
|---|---|---|---|---|
| `ios` | `xcuitest` | iOS Simulator and real iPhone or iPad, through a resident XCUITest runner | macOS | `xcodebuild` is on `PATH` |
| `android` | `adb` | Android emulator and device, through `adb` and a resident UI Automator server | Any | `adb` is on `PATH` |
| `web` | `playwright` | Chromium, Chrome, Edge, Firefox, WebKit | Any | The `playwright` Python package is installed |
| `fake` | `fake` | An in-memory screen, for tests | Any | Always |

- A web run installs the Playwright package and the requested bundled engine on first use. Chrome and Edge are the machine's own installs and are never fetched ([`ensure_web_runtime`](../../bajutsu/common/backends.py)).
- `runsOn.<platform>.kind` selects the device kind. iOS takes `simulator`, `device`, or `any`. Android takes `emulator`, `device`, or `any`. `--kind` overrides it per run ([`kind_candidates.py`](../../bajutsu/common/capability/kind_candidates.py)).
- Backend selection takes the first implemented and available actuator. With none available, the command fails with `no available actuator among [...]` ([`select_actuator`](../../bajutsu/common/backends.py)).
- `--backend` accepts the target's platform, that platform's actuator name, or `fake`. Anything else is a usage error that lists the accepted values ([`backend_override`](../../bajutsu/common/backends.py)).

## Machine OS

Each driver declares `HOST_OS`, the operating systems it runs on. [`host_os_for`](../../bajutsu/common/backends.py) reads it without building a driver. `xcuitest` declares `darwin`. The other backends declare no restriction.

A worker reports its operating system as `linux`, `windows`, or `darwin` ([`current_host_os`](../../bajutsu/common/backends.py)). It advertises actuators whose `HOST_OS` includes that system. A Linux worker serves web and Android jobs, never iOS ([`worker_capability.py`](../../bajutsu/common/capability/worker_capability.py)).

## Capability preflight

Every backend declares capability tokens. Before any device work, preflight compares what a scenario needs with what its backend declares. The check is pure: it reads purely the scenario and the capability set ([`capability_preflight.py`](../../bajutsu/common/capability/capability_preflight.py)).

1. Preflight walks the scenario, including nested blocks and `interrupts`.
2. Each construct that needs a token the backend lacks adds one reason with its path in the scenario.
3. The scenario fails with every reason at once.

Gated constructs include these:

| Construct | Needs |
|---|---|
| `selectOption` | `selectOption` |
| `pinch`, `rotate` | `multiTouch` |
| `setPickerValue` | `pickerWheel` |
| `press: <Key>` | `pressKey.<Key>` |
| A device-state step | Its own `deviceControl.*` token |
| A `css` selector | `cssSelector` |
| A `tag` selector | `tagSelector` |

Every run needs `query` and `elements` ([`capability.py`](../../bajutsu/common/drivers/base/capability.py)).

| Where | What happens |
|---|---|
| `bajutsu run` | The scenario fails without leasing a device. Its `failure` reads `unsupported on backend '<actuator>': <reasons>`, and the run exits 1 ([`pipeline.py`](../../bajutsu/common/runner/pipeline.py)). |
| [`bajutsu lint <file> --config <cfg> --target <name>`](generated/cli.md#bajutsu-lint) | Prints the same reasons with file and line, and exits 1. |
| `bajutsu serve` and `bajutsu worker` | A job is routed only to a worker that advertises every token the scenario needs ([`route_tokens.py`](../../bajutsu/common/capability/route_tokens.py)). |

Preflight also checks launch settings per route, such as `erase` and `launchArgs`. The [generated table](generated/capabilities.md) marks each as supported or unsupported. An unsupported setting fails the scenario before device work. To run without it, declare it under `runsOn.ignoredSettings` with a reason. Declaring a supported setting is an error ([`settings_support.py`](../../bajutsu/common/capability/settings_support.py)).

A capture kind that no eligible backend can supply lands in `skipped_captures`. The scenario does not fail ([`capability_preflight.py`](../../bajutsu/common/capability/capability_preflight.py)).

## iOS and Android behavior

The rows come from [`xcuitest_driver.py`](../../bajutsu/common/drivers/xcuitest/xcuitest_driver.py) and [`adb_driver.py`](../../bajutsu/common/drivers/adb/adb_driver.py).

The capability matrix lists what each backend can do. These differences affect how a scenario behaves.

✅ supported, ❌ unsupported.

| Topic | iOS (`xcuitest`) | Android (`adb`) |
|---|---|---|
| Element id | The accessibility identifier | The `resource-id` without its `<package>:id/` prefix. A Compose `testTag` has no prefix and passes through unchanged. |
| Coordinate unit in the action log | `point` | `pixel` |
| Tap | Actuates a snapshot handle, and XCUITest picks the point | The device resolves the element and picks the point. Without the resident channel, the driver taps the element center by coordinate. |
| Double tap | One runner call with two taps | No native gesture. The resident server stamps the interval. Without it, two `input` taps can land as two single taps. |
| `press` keys | `Enter`, `Space`, `Backspace` | A wider set. The generated matrix lists each key. |
| `subject.reinstall: erase` | Wipes the whole device | Same as `clean`: each app's own uninstall and data clear, because Android has no device-wide wipe |
| `subject.launch.args` | ✅ | ❌ `am start` takes none |
| System prompts | `handleSystemAlert` and the reactive `systemAlert` guard | No `handleSystemAlert` token |
| Read channel | Resident runner | Resident server, with a `uiautomator dump` fallback. A fallback is recorded in `channel_degraded`. |
| Device state | `clearKeychain` and a status bar override | No keychain; the status bar uses System UI demo mode |

A web target reads ids from `data-testid` by default. `driver.idAttributes` lists other attributes to try in order ([`playwright`](../../bajutsu/common/drivers/playwright/)).

## References

- [`bajutsu/common/backends.py`](../../bajutsu/common/backends.py)
- [`bajutsu/common/capability/`](../../bajutsu/common/capability/)
- [`bajutsu/common/drivers/`](../../bajutsu/common/drivers/)
- [`capability_preflight.py`](../../bajutsu/common/capability/capability_preflight.py)
- [`settings_support.py`](../../bajutsu/common/capability/settings_support.py)
- [`worker_capability.py`](../../bajutsu/common/capability/worker_capability.py)
