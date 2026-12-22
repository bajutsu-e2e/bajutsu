"""Drive one device through the adb command line, from shell calls up to synthesized touches."""

from __future__ import annotations

import base64
import json
import math
import re
import shlex
import subprocess
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timedelta
from pathlib import PurePosixPath
from typing import Any

from bajutsu.common.devices.id import is_valid_device_id

from ._shared import RunFn
from .device_error_type import DeviceError
from .device_timeout import DeviceTimeout
from .touch_device import TouchDevice

# The device-side path `screenrecord` writes to before it is pulled to the run dir. One fixed path is
# enough: a device runs one scenario at a time, and parallel lanes are distinct serials. Public so the
# interval starter pulls from and cleans up the same path it records to.
VIDEO_DEVICE_PATH = "/sdcard/bajutsu-scenario.mp4"


# --- raw touch injection for a reliable double-tap (BE-0208) ---
#
# `input tap x y ; input tap x y` starts a fresh JVM per tap, so the inter-tap gap overruns the
# platform's double-tap window even chained in one round-trip (BE-0210). `sendevent` is a tiny native
# binary, so two contacts fire well inside the window — but it writes `/dev/input` directly, so it
# needs root and the concrete touchscreen node (discovered from `getevent -lp`). The driver gates on
# `id -u` and falls back to `input tap` when either is unavailable, so a non-rooted device is
# unaffected. Linux input protocol B, one finger: type/code constants below name the raw events.
_EV_SYN, _EV_KEY, _EV_ABS = 0, 1, 3
_SYN_REPORT = 0
_BTN_TOUCH = 330
_ABS_MT_SLOT, _ABS_MT_POSITION_X, _ABS_MT_POSITION_Y = 47, 53, 54
_ABS_MT_TRACKING_ID, _ABS_MT_PRESSURE = 57, 58
_TOUCH_PRESSURE = 50  # a nominal non-zero pressure so the contact reads as a real finger
# sendevent parses values as unsigned, so the -1 that lifts a protocol-B contact wraps to 2**32-1.
_MT_TRACKING_ID_LIFT = (1 << 32) - 1
_TAP_TRACKING_IDS = (100, 101)  # a distinct contact id per tap of the double-tap

_ADD_DEVICE = re.compile(r"add device \d+:\s*(\S+)")
_AXIS_MAX = re.compile(r"\bmax (\d+)")
_EVENT_INDEX = re.compile(r"(\d+)$")


# --- two-contact raw gestures: pinch / rotate (BE-0232) ---
#
# A pinch or a rotate needs two contacts moving at once, which `input` cannot express — so, like the
# double-tap (BE-0210), they go through `sendevent` protocol B, extended from one slot to two. Both
# contacts go down, sweep together across several interleaved SYN_REPORT frames, then lift; a teleport
# reads as a tap, not a gesture, because the platform's GestureDetector needs the motion to classify a
# scale or a rotation. Unlike the double-tap there is no single-touch approximation of two fingers, so
# the driver requires a rooted device and fails loudly otherwise (BE-0232) rather than falling back.
_GESTURE_TRACKING_IDS = (200, 201)  # a distinct contact id per finger (slot 0 / slot 1)
# Interleaved move frames between the down and the up: enough travel for the platform to carry the
# gesture past its touch slop and classify it. A condition wait on the mirrored a11y value — not a
# fixed count — is what proves the gesture landed, so this only shapes the motion, never the verdict.
_GESTURE_STEPS = 8

# A point in tree (pixel) coordinates, and a (slot-0, slot-1) pair of them. Geometry is computed in
# pixel space (below) and scaled per-axis to the device's raw range by the driver, because the raw
# axes are square while the screen is not — rotating in raw space would distort the sweep.
_Point = tuple[float, float]
_Contacts = tuple[_Point, _Point]


# --- resident UI Automator server (BE-0245) ---

# The resident server's fixed loopback port on the device (matches
# BajutsuAndroidUIAutomatorServer's ResidentServerTest); bajutsu reaches it over `adb forward`.
RESIDENT_DEVICE_PORT = 6790

# The androidTest instrumentation that runs the resident server: the `.test` package (androidx adds
# the suffix to the server's applicationId) driven by AndroidJUnitRunner, scoped to the one blocking
# `serve()` method so `am instrument` starts nothing else.
RESIDENT_INSTRUMENTATION = "dev.bajutsu.android.server.test/androidx.test.runner.AndroidJUnitRunner"
RESIDENT_TEST_METHOD = "dev.bajutsu.android.server.ResidentServerTest#serve"
# The instrumentation argument that carries a launch's secret to its server (matches the server's
# `ChannelAuth.TOKEN_ARGUMENT`).
RESIDENT_TOKEN_ARGUMENT = "bajutsuChannelToken"  # noqa: S105 — an argument name, not a secret


# Clipboard runs through the app's in-app receiver (BajutsuAndroid), not `cmd clipboard`: on a real
# device / the google_apis image `cmd clipboard set/get-primary-clip` answers "No shell command
# implementation" (exit 0, a silent no-op), and since Android 10 only the foreground app / default
# IME may touch the clipboard, so a shell-uid process cannot (`service call clipboard` hits
# ClipboardService.checkAndSetPrimaryClip and is brittle across API levels) — BE-0233. The app under
# test *is* foreground while a scenario drives it, so bajutsu sends an ordered `am broadcast` to a
# receiver inside the app, which reads/writes the clipboard from the app process and returns the
# value in the broadcast result. `am broadcast` acts as the finish-receiver, so the receiver's
# `setResultCode`/`setResultData` come back on stdout.
CLIPBOARD_ACTION = "dev.bajutsu.CLIPBOARD"

# The receiver sets this result code so a run can tell "the app handled it" from "no receiver was
# present" (am leaves the code at 0). Must match BajutsuAndroid's receiver.
CLIPBOARD_RESULT_OK = 1
# The receiver ran but `getPrimaryClip()` returned null: Android 10+ hides the clipboard from an app
# without input focus, which is different from an empty clip. Must match BajutsuAndroid's receiver.
CLIPBOARD_RESULT_UNREADABLE = 6

# The location route a real device takes, where no emulator console answers `emu geo fix` (BE-0481):
# the same ordered broadcast as the clipboard, to BajutsuAndroid's location receiver, which mocks the
# `gps` and `network` providers from the app process once adb has granted it the mock-location app-op.
# The receivers share BajutsuAndroid's `RESULT_OK`; `RESULT_NO_MOCK_PERMISSION` names the missing grant.
LOCATION_ACTION = "dev.bajutsu.LOCATION"
LOCATION_RESULT_OK = CLIPBOARD_RESULT_OK
LOCATION_RESULT_NO_MOCK_PERMISSION = 2
# The platform rejected the mock itself (an `IllegalArgumentException` from a provider call); the
# receiver puts the platform's message in the result data.
LOCATION_RESULT_MOCK_FAILED = 3

# The `push` route (BE-0498): Android has no command that hands a notification to an app, so the same
# ordered broadcast reaches BajutsuAndroid's push receiver, which calls the app's handler or posts a
# local notification. The two failure codes follow the location receiver's, so no code changes
# meaning; all must match BajutsuAndroid's `Bajutsu`.
PUSH_ACTION = "dev.bajutsu.PUSH"
PUSH_RESULT_OK = CLIPBOARD_RESULT_OK
PUSH_RESULT_NO_NOTIFICATION_PERMISSION = 4
PUSH_RESULT_FAILED = 5
# The push receiver runs the app's handler, which is arbitrary app code that can block, so the push
# broadcast alone runs under a bound (the clipboard and location receivers answer at once).
PUSH_BROADCAST_TIMEOUT_S = 10

# How long `install` waits for the device to deliver the broadcasts the install queued. In issue
# #2520's failing run, the overlay manager committed its update 23 seconds after the install.
BROADCAST_WAIT_TIMEOUT_S = 60

# A property that reads "1" on an emulator image and is unset on a physical device: recent images set
# the first, older ones the second. Shared by the device-facts reader and the location route.
EMULATOR_PROPS = ("ro.boot.qemu", "ro.kernel.qemu")

# The serial adb gives a local emulator, the only kind whose console `adb emu` reaches; an emulator
# reached with `adb connect` carries `<host>:<port>` instead.
_EMULATOR_SERIAL_RE = re.compile(r"emulator-\d+")

_RESULT_CODE_RE = re.compile(r"result=(-?\d+)")
_RESULT_DATA_RE = re.compile(r'data="([^"]*)"')


def device_error(exc: subprocess.CalledProcessError) -> DeviceError:
    """Turn a raw adb failure into a clean DeviceError, keeping the command, exit code, and stderr."""
    cmd = exc.cmd if isinstance(exc.cmd, str) else " ".join(map(str, exc.cmd or []))
    # stderr is str under our text=True runs, but decode bytes too (a text=False caller) so the most
    # actionable part of the failure is never silently dropped.
    stderr = exc.stderr.decode(errors="replace") if isinstance(exc.stderr, bytes) else exc.stderr
    detail = ((stderr if isinstance(stderr, str) else "") or "").strip()
    msg = f"device operation failed (exit {exc.returncode}): {cmd}"
    return DeviceError(f"{msg}\n{detail}" if detail else msg)


# Every adb command not named below costs only adb's own bounded work, or a short device-side
# command (`input`, `dumpsys`, `uiautomator dump`, `pm clear`). It sits above the longest bounded
# device-side wait a shell command carries (`BROADCAST_WAIT_TIMEOUT_S`) and still catches a wedge
# long before a CI job's own `timeout-minutes` would.
ADB_TIMEOUT_S = 120.0

# Subcommands whose cost scales with a payload or with the device's own recovery: an install streams
# an APK and runs the package manager, `wait-for-device` blocks until adbd answers after a restart.
_DEVICE_BLOCKING_SUBCOMMANDS = frozenset(
    {"install", "install-multiple", "uninstall", "push", "pull", "wait-for-device", "connect"}
)
ADB_BLOCKING_TIMEOUT_S = 300.0


def _subcommand_of(args: list[str]) -> str:
    """The adb subcommand `args` names, past adb's global options (`-s <serial>`, `-d`, ...)."""
    i = 1
    while i < len(args):
        if args[i] in ("-s", "-t", "-P", "-H", "-L"):
            i += 2  # a global option that takes a value
        elif args[i] in ("-a", "-d", "-e"):
            i += 1  # a global flag
        else:
            break
    return args[i] if i < len(args) else ""


def timeout_for(args: list[str]) -> float:
    """The deadline `args` runs under, read off the adb subcommand it names.

    Classifying here rather than taking the bound from the caller lets a new call site inherit the
    right one without its author knowing a bound exists (the simctl counterpart, BE-0363).
    """
    if _subcommand_of(args) in _DEVICE_BLOCKING_SUBCOMMANDS:
        return ADB_BLOCKING_TIMEOUT_S
    return ADB_TIMEOUT_S


def bounded_run(
    args: list[str], *, text: bool = True, input: str | None = None
) -> subprocess.CompletedProcess[Any]:
    """Run an adb command under its subcommand's deadline.

    Raises:
        DeviceTimeout: the command ran past its deadline (a wedged adbd or emulator).
        subprocess.CalledProcessError: adb exited non-zero.
    """
    timeout = timeout_for(args)
    try:
        return subprocess.run(
            args,
            capture_output=True,
            text=text,
            encoding="utf-8" if text else None,
            errors="replace" if text else None,
            check=True,
            input=input,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise DeviceTimeout(
            f"device operation timed out after {timeout:g}s: {' '.join(args)}"
            " (adbd or the emulator may be wedged)"
        ) from exc


def real_run(args: list[str]) -> str:
    return str(bounded_run(args).stdout)


def bounded_push_run(args: list[str]) -> str:
    """Run the push broadcast under `PUSH_BROADCAST_TIMEOUT_S`, never quoting its argv on failure.

    The argv carries the base64 payload, which may hold substituted secrets, so the error is built
    here instead of by `device_error`, and raised `from None` so the traceback chain drops it too.

    Raises:
        DeviceError: the broadcast timed out, adb exited non-zero (an offline or missing device), or
            adb could not start. The message carries the exit code and stderr where there are any.
    """
    try:
        return subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
            timeout=PUSH_BROADCAST_TIMEOUT_S,
        ).stdout
    except subprocess.TimeoutExpired:
        raise DeviceError(
            f"push: the app's push receiver did not answer within {PUSH_BROADCAST_TIMEOUT_S}s; "
            "its handler may be blocking, or the app's process may be cached in the background"
        ) from None
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr if isinstance(exc.stderr, str) else "").strip()
        # adb or `am` can echo an argv element in a usage error; blank every `--es` value first.
        for i, arg in enumerate(args[:-2]):
            if arg == "--es":
                detail = detail.replace(args[i + 2], "<redacted>")
        msg = f"push: adb failed (exit {exc.returncode})"
        raise DeviceError(f"{msg}\n{detail}" if detail else msg) from None
    except OSError as exc:
        raise DeviceError(
            f"push: could not run adb: {exc.strerror or type(exc).__name__}"
        ) from None


def _num(v: float) -> str:
    return str(round(v))  # `input tap`/`swipe` take integer coordinates


# A device serial / emulator id follows the shared `device_id` policy (never leading with `-`,
# which adb would read as an option). Every command builder validates the serial through `_adb`,
# so an id from `--udid` / config can neither inject an adb option nor reach a subprocess argv
# unchecked. Raises adb's `DeviceError` so a bad serial surfaces as the CLI's clean exit-2.
def checked_serial(serial: str) -> str:
    if not is_valid_device_id(serial):
        raise DeviceError(f"invalid device serial: {serial!r}")
    return serial


def _adb(serial: str, *rest: str) -> list[str]:
    return ["adb", "-s", checked_serial(serial), *rest]


# `adb shell` (and `exec-out`) joins its arguments with spaces into one line the device's shell
# parses again, so a separate argv element is not a separate device-side word. Every builder that
# sends the device shell a value it did not write itself passes it through this, which leaves a
# plain word unchanged and keeps an empty one as `''` instead of letting it vanish in the join. The
# host-side builders (`install`, `uninstall`, `pull`, `push`, `forward`) hand adb a real argv, which
# reaches no shell, so they pass their value through unquoted.
_q = shlex.quote


# --- command builders ---


def devices_cmd() -> list[str]:
    """List attached devices/emulators (`adb devices`), one `<serial>\\t<state>` per line."""
    return ["adb", "devices"]


def get_prop_cmd(serial: str, prop: str) -> list[str]:
    return _adb(serial, "shell", "getprop", _q(prop))


def emu_avd_name_cmd(serial: str) -> list[str]:
    """Ask a local emulator's console for its AVD name; the reply's last line is `OK` (BE-0452)."""
    return _adb(serial, "emu", "avd", "name")


def dump_cmd(serial: str) -> list[str]:
    """Stream the current window's UI Automator hierarchy XML to stdout (no on-device temp file)."""
    return _adb(serial, "exec-out", "uiautomator", "dump", "/dev/tty")


def screencap_cmd(serial: str, display_id: str | None = None) -> list[str]:
    """Capture the screen as PNG bytes on stdout (`exec-out` keeps the stream binary-clean)."""
    display = [] if display_id is None else ["-d", _q(display_id)]
    return _adb(serial, "exec-out", "screencap", "-p", *display)


def screenrecord_cmd(
    serial: str,
    device_path: str = VIDEO_DEVICE_PATH,
    *,
    time_limit: int | None = None,
    size: str | None = None,
    bit_rate: int | None = None,
) -> list[str]:
    """Record the screen to `device_path` on the device (h264 mp4); the twin of simctl recordVideo.

    Writes device-side — `screenrecord` cannot stream to a host file — so the recording is pulled off
    after the process stops (the stop/pull lifecycle lives in `intervals.start_screenrecord`). The
    keyword-only options forward to `screenrecord`'s own flags and are omitted (device defaults) when
    left `None`: `time_limit` bounds a recording that would otherwise stop at the 180s default,
    `size`/`bit_rate` shrink the mp4 below the 20 Mbps full-resolution default — a caller with a
    multi-minute window and a size-conscious artifact upload (the Android CI codegen lane) sets all
    three; a scenario-length `bajutsu run` capture does not need them (BE-0350).
    """
    cmd = _adb(serial, "shell", "screenrecord")
    if time_limit is not None:
        cmd += ["--time-limit", str(time_limit)]
    if size is not None:
        cmd += ["--size", _q(size)]
    if bit_rate is not None:
        cmd += ["--bit-rate", str(bit_rate)]
    cmd.append(_q(device_path))
    return cmd


def logcat_cmd(serial: str) -> list[str]:
    """Stream the device log to stdout — the twin of simctl `log stream` for `deviceLog`.

    `-T 1` follows from the tail (one recent line), mirroring `log stream`'s new-events-only
    semantics. Unfiltered: a logcat tag/priority filterspec is a different syntax from the iOS
    `os_log` predicate, so it is not forwarded here.

    `-b main,system,crash,events` widens past bare `logcat`'s default by adding `events`: an
    `ActivityManager` kill for memory pressure logs only there (`am_kill`/`am_low_memory`), never
    through `crash`, so omitting it would make that cause indistinguishable from a silent failure.
    The kernel's own OOM/LMK path (`/proc/kmsg`) is left out here, not unreachable (docs/guides/evidence.md).
    """
    return _adb(serial, "logcat", "-b", "main,system,crash,events", "-T", "1")


def pull_cmd(serial: str, device_path: str, local_path: str) -> list[str]:
    """Copy a device-side file to the host (`adb pull`) — used to collect the recorded video."""
    return _adb(serial, "pull", device_path, local_path)


def rm_cmd(serial: str, device_path: str) -> list[str]:
    """Remove a device-side file (`rm -f`) — cleans up the pulled recording."""
    return _adb(serial, "shell", "rm", "-f", _q(device_path))


def screenrecord_pids_cmd(serial: str) -> list[str]:
    """Device-side `screenrecord` pids on stdout, empty once it has exited.

    Used to tell when the recording is finalized: on the stop signal `screenrecord` keeps writing
    the mp4's `moov` atom device-side after the local `adb shell` client returns, so a pull must
    wait for the process to exit. `|| true` makes a no-match `pgrep` (exit 1) still return 0, so the
    poll reads presence from stdout, not the exit code (the `RunFn` raises on a non-zero exit).
    """
    return _adb(serial, "shell", "pgrep -x screenrecord || true")


def interrupt_pids_cmd(serial: str, pids: Iterable[str]) -> list[str]:
    """Send SIGINT to device-side `pids` — stops a `screenrecord` so it finalizes its mp4.

    `screenrecord` handles one stop signal and then restores the default action, so a second one kills
    it before it writes the `moov` atom. Ending the local client already sends it a SIGHUP, and a slow
    device is still finalizing when this arrives. So a pid is skipped once it no longer catches
    SIGINT: signal 2 is bit 1 of the last hex digit of `SigCgt`. An unreadable status still sends.
    `|| true` keeps a pid that has already exited (`kill` exits 1) from raising in the `RunFn`. Each
    pid is quoted: the values come from device output, and an unquoted metacharacter would run as
    extra shell.
    """
    quoted = " ".join(shlex.quote(pid) for pid in pids)
    script = (
        f"for p in {quoted}; do "
        'case "$(grep SigCgt "/proc/$p/status" 2>/dev/null)" in '
        '*[014589cd]) ;; *) kill -INT "$p" 2>/dev/null ;; esac; done; true'
    )
    return _adb(serial, "shell", script)


def file_size_cmd(serial: str, device_path: str) -> list[str]:
    """The byte size of a device-side file on stdout — `stat -c %s`, falling back to `ls -l`.

    Used to tell whether a recording is actually producing bytes, not merely running (BE-0367).
    `stat` is toybox-provided on modern Android but not guaranteed on every image, so `ls -l`
    stands behind it and `parse_file_size` reads either shape. The trailing `|| true` keeps the
    exit code 0 when the file does not exist yet — the ordinary case before the first byte lands —
    so the poll reads the size from stdout rather than classifying an exception (the `RunFn` raises
    on a non-zero exit).
    """
    quoted = shlex.quote(device_path)
    return _adb(
        serial, "shell", f"stat -c %s {quoted} 2>/dev/null || ls -l {quoted} 2>/dev/null || true"
    )


def await_file_bytes_cmd(
    serial: str, device_path: str, timeout_s: float, poll_s: float = 0.05
) -> list[str]:
    """Block device-side until `device_path` holds a byte, then print `1`; print `0` at the deadline.

    One `adb shell` that waits on the device, rather than a host loop of `adb shell` round trips:
    the round trip is what would dominate the wait's resolution, and each one spawns a device-side
    shell competing with an app's cold start. Bounded on the device, because `adb`'s own run
    carries no timeout — the loop counts its sleeps against `timeout_s`. An image whose `sleep` takes
    whole seconds only still honours that bound: the fallback `sleep 1` advances the count by the
    polls one second is worth. Always exits 0, so the answer is read from stdout (the `RunFn` raises
    on a non-zero exit).
    """
    quoted = shlex.quote(device_path)
    polls = max(1, math.ceil(timeout_s / poll_s))
    per_second = max(1, round(1 / poll_s))
    return _adb(
        serial,
        "shell",
        f"i=0; while [ ! -s {quoted} ] && [ $i -lt {polls} ]; do "
        f"if sleep {poll_s:g} 2>/dev/null; then i=$((i+1)); else sleep 1; i=$((i+{per_second})); fi; "
        f"done; if [ -s {quoted} ]; then echo 1; else echo 0; fi",
    )


def parse_file_size(text: str) -> int | None:
    """The byte size in `file_size_cmd`'s output, or None when neither form answered.

    `stat -c %s` prints the size alone; toybox `ls -l` prints it as the fifth field (mode, links,
    owner, group, size). None means "no size to report" — an absent file, or an image where both
    probes failed — which a caller must not read as zero bytes.
    """
    for line in text.splitlines():
        fields = line.split()
        if not fields:
            continue
        candidate = fields[0] if len(fields) == 1 else fields[4] if len(fields) >= 5 else None
        # `isascii()` guards `isdigit()`, which is True for fullwidth and superscript digits that
        # `int()` then rejects or misreads.
        if candidate is not None and candidate.isascii() and candidate.isdigit():
            return int(candidate)
    return None


def dumpsys_surfaceflinger_latency_cmd(serial: str) -> list[str]:
    """SurfaceFlinger's per-frame latency table — the compositor's own view of recent frames.

    A stall-time probe (BE-0367): a wedged renderer shows no recent frames here, which separates it
    from a host that is merely starved.
    """
    return _adb(serial, "shell", "dumpsys", "SurfaceFlinger", "--latency")


def logcat_tail_cmd(serial: str, lines: int = 200) -> list[str]:
    """The most recent `lines` of the device's retained log — a dump (`-d`), not a follow.

    The stall-probe counterpart of `logcat_cmd`'s stream: it reads the ring buffer the device
    already holds, so it still has something to show at a moment no scenario-scoped stream covers.
    """
    return _adb(serial, "logcat", "-d", "-t", str(lines))


def tap_cmd(serial: str, x: float, y: float) -> list[str]:
    return _adb(serial, "shell", "input", "tap", _num(x), _num(y))


def wm_size_cmd(serial: str) -> list[str]:
    """`adb shell wm size` — the display resolution in raw pixels, the true viewport (BE-0326)."""
    return _adb(serial, "shell", "wm", "size")


def wm_density_cmd(serial: str) -> list[str]:
    """`adb shell wm density` — the display density in dpi, for gestures sized in dp (BE-0496)."""
    return _adb(serial, "shell", "wm", "density")


def double_tap_cmd(serial: str, x: float, y: float) -> list[str]:
    """Both taps of a double-tap in a single `adb shell` round-trip (BE-0210) — the non-root fallback.

    Two separate `adb shell input tap` invocations put a whole adb transport round-trip between the
    taps, widening the inter-tap gap past the platform's double-tap window. Chaining both `input tap`
    calls in one round-trip (`input tap x y ; input tap x y`, run by the device shell) removes that
    transport latency; the residual gap is the on-device `input` startup, which stock `input` cannot
    avoid. A rooted device closes that gap instead with `sendevent_double_tap_cmd` (BE-0208); this
    remains the fallback when root or the touchscreen node is unavailable.
    """
    xs, ys = _num(x), _num(y)
    return _adb(serial, "shell", "input", "tap", xs, ys, ";", "input", "tap", xs, ys)


def getevent_probe_cmd(serial: str) -> list[str]:
    """List input devices and their axes (`getevent -lp`) to find the touchscreen; needs no root."""
    return _adb(serial, "shell", "getevent", "-lp")


def id_u_cmd(serial: str) -> list[str]:
    """The shell user id (`id -u`); `"0"` means adbd runs as root, required to write `/dev/input`."""
    return _adb(serial, "shell", "id", "-u")


def focused_window_cmd(serial: str) -> list[str]:
    """Print the window that holds input focus (`mCurrentFocus=Window{… <package>/<activity>}`).

    A tree dump shows a window as soon as it is attached, but a coordinate tap lands on whichever
    window holds input focus, which can still be the one beneath during a transition. `|| true`
    keeps a grep with no match (focus momentarily null) from failing the command.
    """
    return _adb(serial, "shell", "dumpsys window | grep mCurrentFocus || true")


def pidof_cmd(serial: str, package: str) -> list[str]:
    """The package's live process ids, empty when it holds none (BE-0424).

    Note for the caller: toybox `pidof` exits 1 on no match rather than returning empty stdout, and
    the default `RunFn` is `check=True` — so the routine, expected outcome this probe exists to
    observe arrives as a `CalledProcessError`, not as an empty string.
    """
    return _adb(serial, "shell", "pidof", _q(package))


def exit_info_cmd(serial: str, package: str) -> list[str]:
    """The platform's own `ApplicationExitInfo` history for one package (BE-0424).

    Scoped to `package` deliberately: with no package argument `dumpsys activity exit-info` reports
    every package on the device, so the newest entry would be some other process's. API 30+ only —
    the caller checks that before reaching here rather than polling a signal that cannot exist.
    """
    return _adb(serial, "shell", "dumpsys", "activity", "exit-info", _q(package))


def launch_marker_cmd(serial: str) -> list[str]:
    """One device-clock read yielding the three renderings a launch marker needs (BE-0424).

    Epoch, `dumpsys activity exit-info`'s `timestamp=` rendering, and `logcat -t`'s — taken together
    in one call rather than as three `date` invocations, which would stamp three different instants
    and let the `logcat` one filter out a crash that landed in the gap between reads. The format
    string is quoted for the *device* shell, which would otherwise read the `|` as a pipe and
    word-split the rest.

    The three cannot be derived from one another on the host: resolving a device-side rendering into
    an epoch would run it through the *host's* timezone, so a UTC emulator driven from any other zone
    would place every fresh timestamp hours from the marker. Splitting these three fields is a plain
    string split, never a timezone resolution, which is what keeps that rule intact.
    """
    return _adb(serial, "shell", "date '+%s|%Y-%m-%d %H:%M:%S|%m-%d %H:%M:%S.000'")


def logcat_crash_dump_cmd(serial: str, since: str) -> list[str]:
    """A one-shot dump of the crash buffer since *since* (BE-0424).

    `-d` dumps and exits rather than following. `-t "<MM-DD hh:mm:ss.mmm>"` is a *time* bound only in
    its quoted-string form — `adb logcat -t` reads a bare integer as a line count instead, which is
    why the launch marker's epoch cannot be threaded through here. Nothing is cleared: the buffer is
    device-global and `scripts/collect_android_diagnostics.sh` still sweeps it whole at end of job.
    """
    return _adb(serial, "logcat", "-b", "crash", "-d", "-t", since)


def root_cmd(serial: str) -> list[str]:
    """Restart `adbd` as root (`adb root`); device-wide until `adb unroot` or a reboot."""
    return _adb(serial, "root")


def unroot_cmd(serial: str) -> list[str]:
    """Restart `adbd` unprivileged again (`adb unroot`), handing the device back as it was found."""
    return _adb(serial, "unroot")


def wait_for_device_cmd(serial: str) -> list[str]:
    """Block until `adbd` is answering again — the gate every `adb root`/`unroot` needs after it."""
    return _adb(serial, "wait-for-device")


def tombstones_cmd(serial: str) -> list[str]:
    """Device tombstones as `<device-epoch> <path>` lines, root-gated (BE-0424).

    `stat -c "%Y %n"` rather than `ls -lt`: the caller compares these against the epoch half of its
    launch marker, and both are then the device's own seconds-since-epoch — a plain number
    comparison, never a rendering the host would have to resolve through *its* timezone. An empty
    directory makes the glob fail, so the `|| true` keeps that routine case off the error path.
    """
    return _adb(serial, "shell", 'stat -c "%Y %n" /data/tombstones/tombstone_* 2>/dev/null || true')


def cat_cmd(serial: str, device_path: str) -> list[str]:
    """One device-side file's contents on stdout — the tombstone read, which needs root."""
    return _adb(serial, "shell", "cat", _q(device_path))


# The shared-storage directory `seedPhotos` owns. Android has no device-wide wipe, so the seed resets
# this one directory instead and leaves every other image on the device alone. The canonical path,
# not `/sdcard`, because the media scanner keys its rows by the path it walks.
SEED_PHOTOS_DIR = "/storage/emulated/0/Pictures/Bajutsu"

# The fixed modification time of the first seeded image; each later one is a minute newer, so the
# order a photo picker sorts by (newest first) follows the list, whatever the local files' own times
# were. A date ahead of any real capture puts the whole set in front of the device's own images, as
# `simctl addmedia` fixtures sit ahead of the Simulator's; 2037 stays inside a 32-bit `time_t`. The
# media store prefers an image's EXIF capture date to this time, so the order holds for images that
# carry none.
_SEED_PHOTOS_EPOCH = datetime(2037, 1, 1)  # noqa: DTZ001  # device-local wall time, by design

_SUFFIX = re.compile(r"\.[A-Za-z0-9]{1,8}")


def seed_photo_name(index: int, local_path: str) -> str:
    """The device-side name of the *index*-th seeded image: its ordinal, then its own extension.

    The ordinal keeps two sources with the same basename apart, and dropping the basename keeps a
    shell-unsafe character out of the `touch` command line. The extension stays, since the media
    scanner reads the type from it.

    Raises:
        DeviceError: The file's extension is not plain alphanumerics.
    """
    suffix = PurePosixPath(local_path.replace("\\", "/")).suffix
    if not _SUFFIX.fullmatch(suffix):
        raise DeviceError(f"seedPhotos: {local_path!r} needs an image file extension")
    return f"{index:03d}{suffix.lower()}"


def seed_photos_reset_cmd(serial: str) -> list[str]:
    """Empty the seed directory, so a run sees exactly the images it lists, never a past run's.

    The directory itself stays, so the media scan that follows walks it and drops the rows of the
    images just removed.
    """
    return _adb(serial, "shell", f"mkdir -p {SEED_PHOTOS_DIR} && rm -rf {SEED_PHOTOS_DIR}/*")


# Printed by `seed_photos_clear_cmd` when it emptied a directory an earlier seed left behind.
SEED_PHOTOS_CLEARED = "cleared"


def seed_photos_clear_cmd(serial: str) -> list[str]:
    """Empty the seed directory only if an earlier seed created it, printing `SEED_PHOTOS_CLEARED`.

    A device never seeded keeps its shared storage untouched: an `if` with no matched branch exits
    0, so the absent directory, the ordinary case, stays off the error path, while a failed `rm`
    still fails the command rather than leaving the previous scenario's images in place.
    """
    d = SEED_PHOTOS_DIR
    return _adb(
        serial, "shell", f"if [ -d {d} ]; then rm -rf {d}/* && echo {SEED_PHOTOS_CLEARED}; fi"
    )


def push_cmd(serial: str, local_path: str, device_path: str) -> list[str]:
    """Copy one host file to *device_path*."""
    return _adb(serial, "push", local_path, device_path)


def seed_photo_time_cmd(serial: str, index: int, name: str) -> list[str]:
    """Stamp the *index*-th seeded image with its fixed modification time (`touch -t`)."""
    stamp = (_SEED_PHOTOS_EPOCH + timedelta(minutes=index)).strftime("%Y%m%d%H%M.%S")
    return _adb(serial, "shell", "touch", "-t", stamp, _q(f"{SEED_PHOTOS_DIR}/{name}"))


def media_scan_cmd(serial: str) -> list[str]:
    """Ask the media scanner to rescan the seed directory, adding new images and dropping old rows.

    The broadcast reaches MediaProvider's manifest receiver only with
    `--receiver-include-background`, since Android 8 keeps implicit broadcasts off manifest receivers.
    """
    return _adb(
        serial,
        "shell",
        "am",
        "broadcast",
        "--receiver-include-background",
        "-a",
        "android.intent.action.MEDIA_SCANNER_SCAN_FILE",
        "-d",
        f"file://{SEED_PHOTOS_DIR}",
    )


# `AppExitInfoTracker.dumpLocked` (frameworks/base) prints entries newest first, each framed as its
# own `ApplicationExitInfo` block, one field per line — `timestamp=` and `reason=` among them, in an
# order and an exact punctuation around `reason=`'s value (`reasonCodeToString(mReason)` alone, or
# with the numeric `Reason` constant alongside it) that varies across AOSP revisions and cannot be
# pinned to one literal shape without a live capture off a real device. Splitting on this marker is
# what lets `timestamp=` and `reason=` be read in either order within the entry that actually carries
# them, rather than pairing one entry's reason with another's timestamp; matching `reason=`'s value by
# known token rather than by a fixed separator is what keeps the read from depending on a punctuation
# guess.
_EXIT_INFO_ENTRY = re.compile(r"ApplicationExitInfo")

# The token `reasonCodeToString` renders for each `ApplicationExitInfo.REASON_*` constant this item
# cares about. Matched as a substring of whatever follows `reason=` on its own line, not as the whole
# remainder, so a leading numeric code and/or surrounding punctuation (`4 CRASH`, `CRASH (4)`,
# `CRASH(4)`) all match the same way without needing to know which shape the device renders.
# `CRASH_NATIVE` is checked before `CRASH`, since it names a superset of the same characters.
_EXIT_INFO_REASON_TOKENS = ("CRASH_NATIVE", "CRASH", "ANR", "LOW_MEMORY", "USER_REQUESTED")


def _exit_info_reason(text: str) -> str | None:
    """The known reason token `text` (the remainder of a `reason=` line) names, or None."""
    upper = text.upper()
    return next((token for token in _EXIT_INFO_REASON_TOKENS if token in upper), None)


def newest_exit_info(text: str) -> tuple[str, str] | None:
    """The `(reason, timestamp)` of the newest `ApplicationExitInfo` entry, or None (BE-0424).

    `dumpsys activity exit-info` prints the history newest first, and the scan takes the first entry
    whose `reason=` names a token this item classifies — an unrecognised reason falls through to an
    older entry rather than ending the scan, so the pair returned is not always the newest entry's.
    The caller's time bound is the only thing that then rules an earlier lifetime's entry out.
    `timestamp=` is a wall-clock rendering in the *device's* own timezone carrying no offset, so it
    is returned as the string it is — resolving it into an epoch on the host would run it through
    the host's timezone instead.
    """
    starts = [m.start() for m in _EXIT_INFO_ENTRY.finditer(text)]
    ends = [*starts[1:], len(text)]
    blocks = [text] if not starts else [text[a:b] for a, b in zip(starts, ends, strict=True)]
    for block in blocks:  # newest first, per dumpsys's own ordering
        reason_line = re.search(r"\breason=([^\r\n]*)", block)
        stamp = re.search(r"\btimestamp=(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", block)
        if reason_line is None or stamp is None:
            continue
        reason = _exit_info_reason(reason_line.group(1))
        if reason is not None:
            return reason, stamp.group(1)
    return None


# What `ApplicationExitInfo` calls a crash, managed and native. `ANR`, `LOW_MEMORY` and
# `USER_REQUESTED` are deliberately not here: each is a real termination the app did not fault on.
EXIT_INFO_CRASH_REASONS = frozenset({"CRASH", "CRASH_NATIVE"})


def extract_crash_block(text: str, package: str) -> str | None:
    """The `logcat` crash block belonging to *package*, managed or native, or None (BE-0424).

    Two formats, because the crash buffer carries both: a managed (Java/Kotlin) `FATAL EXCEPTION`
    block, and an NDK crash's `Fatal signal` block under its own `>>> <process> <<<` header. Each is
    bounded to the app under test's own process, not to the caller's time window alone — the buffer
    is device-global across processes as well as across launches, so a system service faulting in the
    same window must never be written as this scenario's evidence.
    """
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if "FATAL EXCEPTION" in line or ">>> " in line]
    for i, start in enumerate(starts):
        # Bounded by whichever comes first: the next block's own header, or the line cap — never
        # past the next header, which is what keeps a block from absorbing a second crash that
        # follows it closely in the device-global buffer.
        end = min(start + _CRASH_BLOCK_LINES, starts[i + 1] if i + 1 < len(starts) else len(lines))
        body = "\n".join(lines[start:end])
        if f"Process: {package}," in body or f">>> {package} <<<" in body:
            return body
    return None


# How many lines of a `logcat` crash block are kept. A managed stack trace with its `Caused by`
# chain, or a native block through its backtrace, both fit comfortably; the cap is what keeps an
# unrelated flood after the block from being copied in as though it were part of it.
_CRASH_BLOCK_LINES = 200


def parse_touch_device(text: str) -> TouchDevice | None:
    """The touchscreen node from `getevent -lp`: the one exposing both ABS_MT_POSITION axes.

    The Android emulator lists several identical `virtio_input_multi_touch_*` nodes but wires only
    the lowest-numbered `/dev/input/eventN` to the display, so the lowest N among the candidates is
    chosen; a real device has one touchscreen, picked trivially. Returns None when no node carries
    both position axes — there is nothing to drive, and the caller falls back to `input tap`.
    """
    axes: dict[str, dict[str, int]] = {}
    path: str | None = None
    for line in text.splitlines():
        if m := _ADD_DEVICE.search(line):
            path = m.group(1)
        elif path is not None and (mm := _AXIS_MAX.search(line)):
            if "ABS_MT_POSITION_X" in line:
                axes.setdefault(path, {})["x"] = int(mm.group(1))
            elif "ABS_MT_POSITION_Y" in line:
                axes.setdefault(path, {})["y"] = int(mm.group(1))
    candidates = [
        TouchDevice(path=p, max_x=a["x"], max_y=a["y"])
        for p, a in axes.items()
        if "x" in a and "y" in a
    ]
    return min(candidates, key=lambda d: _event_index(d.path), default=None)


def _event_index(path: str) -> int:
    m = _EVENT_INDEX.search(path)
    return int(m.group(1)) if m else 0


def scale_to_touch(
    point: tuple[float, float], screen: tuple[float, float], dev: TouchDevice
) -> tuple[int, int]:
    """Screen-pixel (x, y) into the device's raw coordinate range, proportional on each axis.

    Points on a dense screen and the device's raw range differ per axis, so each is scaled
    independently against its own maximum (a degenerate zero screen extent scales to 0). The result
    is clamped to `[0, max]` so a point resolved just outside the screen extent never sends an
    out-of-range raw coordinate.
    """
    x, y = point
    w, h = screen
    raw_x = round(x / w * dev.max_x) if w else 0
    raw_y = round(y / h * dev.max_y) if h else 0
    return _clamp(raw_x, dev.max_x), _clamp(raw_y, dev.max_y)


def _clamp(value: int, maximum: int) -> int:
    return max(0, min(value, maximum))


def _tap_events(dev: str, x: int, y: int, tracking_id: int) -> list[str]:
    """One protocol-B slot-0 down/up contact at (x, y) as `sendevent` command lines."""
    dev = shlex.quote(dev)
    return [
        f"sendevent {dev} {_EV_ABS} {_ABS_MT_SLOT} 0",
        f"sendevent {dev} {_EV_ABS} {_ABS_MT_TRACKING_ID} {tracking_id}",
        f"sendevent {dev} {_EV_ABS} {_ABS_MT_POSITION_X} {x}",
        f"sendevent {dev} {_EV_ABS} {_ABS_MT_POSITION_Y} {y}",
        f"sendevent {dev} {_EV_KEY} {_BTN_TOUCH} 1",
        f"sendevent {dev} {_EV_ABS} {_ABS_MT_PRESSURE} {_TOUCH_PRESSURE}",
        f"sendevent {dev} {_EV_SYN} {_SYN_REPORT} 0",
        f"sendevent {dev} {_EV_ABS} {_ABS_MT_TRACKING_ID} {_MT_TRACKING_ID_LIFT}",
        f"sendevent {dev} {_EV_KEY} {_BTN_TOUCH} 0",
        f"sendevent {dev} {_EV_SYN} {_SYN_REPORT} 0",
    ]


def sendevent_double_tap_cmd(serial: str, device_path: str, raw_x: int, raw_y: int) -> list[str]:
    """A double-tap as two raw `sendevent` contacts in one `adb shell` round-trip (BE-0208).

    Both contacts fire in a single device shell, so only `sendevent`'s tiny native startup — not a
    per-tap JVM — sits between the taps, keeping the gap inside the platform's double-tap window.
    """
    script = " ; ".join(
        line
        for tracking_id in _TAP_TRACKING_IDS
        for line in _tap_events(device_path, raw_x, raw_y, tracking_id)
    )
    return _adb(serial, "shell", script)


def pinch_contacts(center: _Point, half: float, scale: float) -> tuple[_Contacts, _Contacts]:
    """The two contacts' start and end points for a pinch about `center` (BE-0232).

    Both fingers sit level on a line through the centre, `half` out to either side, and move to
    `half * scale`: `scale > 1` spreads them (zoom in), `scale < 1` closes them (zoom out).
    """
    cx, cy = center
    start = ((cx - half, cy), (cx + half, cy))
    end = ((cx - half * scale, cy), (cx + half * scale, cy))
    return start, end


def rotate_contacts(center: _Point, half: float, radians: float) -> tuple[_Contacts, _Contacts]:
    """The two contacts' start and end points for a rotation about `center` (BE-0232).

    Both fingers start level on a diameter, `half` out to either side, and sweep through `radians`
    about the centre (positive is clockwise in screen coordinates, where y grows downward). Only the
    endpoints are returned: `sendevent_gesture_cmd` interpolates each contact along the straight chord
    between them, not the arc — as the web backend's rotate does too. That approximates a real
    rotation for the sub-π turns a rotate gesture uses (the showcase drives ~1 rad); a `|radians| ≥ π`
    turn would collapse the chord through the centre, which is out of scope here.
    """
    cx, cy = center
    start = ((cx - half, cy), (cx + half, cy))
    end = (_rotate_point(start[0], center, radians), _rotate_point(start[1], center, radians))
    return start, end


def _rotate_point(point: _Point, origin: _Point, radians: float) -> _Point:
    """Rotate `point` about `origin` by `radians` (positive is clockwise in screen coordinates)."""
    px, py = point
    ox, oy = origin
    dx, dy = px - ox, py - oy
    c, s = math.cos(radians), math.sin(radians)
    return (ox + dx * c - dy * s, oy + dx * s + dy * c)


def sendevent_gesture_cmd(
    serial: str,
    device_path: str,
    start: _Contacts,
    end: _Contacts,
    steps: int = _GESTURE_STEPS,
) -> list[str]:
    """A two-finger gesture as a raw two-slot protocol-B sequence in one `adb shell` round-trip (BE-0232).

    Both contacts go down, sweep from `start` to `end` across `steps` interleaved SYN_REPORT frames —
    so the platform sees motion, not a teleport, and classifies a scale or a rotation — then lift.
    `start` and `end` are each a (slot-0, slot-1) pair of raw device coordinates. Contacts are already
    scaled into the touch device's raw range by the driver; this only formats the `sendevent` lines.
    """
    dev = shlex.quote(device_path)
    lines: list[str] = []
    for slot, ((x, y), tracking_id) in enumerate(zip(start, _GESTURE_TRACKING_IDS, strict=True)):
        lines += _contact_down(dev, slot, tracking_id, round(x), round(y))
    lines.append(f"sendevent {dev} {_EV_KEY} {_BTN_TOUCH} 1")  # one press for the whole gesture
    lines.append(f"sendevent {dev} {_EV_SYN} {_SYN_REPORT} 0")
    for k in range(1, steps + 1):
        t = k / steps
        for slot, ((sx, sy), (ex, ey)) in enumerate(zip(start, end, strict=True)):
            lines += _contact_move(dev, slot, round(sx + (ex - sx) * t), round(sy + (ey - sy) * t))
        lines.append(f"sendevent {dev} {_EV_SYN} {_SYN_REPORT} 0")
    for slot in (0, 1):
        lines.append(f"sendevent {dev} {_EV_ABS} {_ABS_MT_SLOT} {slot}")
        lines.append(f"sendevent {dev} {_EV_ABS} {_ABS_MT_TRACKING_ID} {_MT_TRACKING_ID_LIFT}")
    lines.append(f"sendevent {dev} {_EV_KEY} {_BTN_TOUCH} 0")  # release once both contacts are up
    lines.append(f"sendevent {dev} {_EV_SYN} {_SYN_REPORT} 0")
    return _adb(serial, "shell", " ; ".join(lines))


def _contact_down(dev: str, slot: int, tracking_id: int, x: int, y: int) -> list[str]:
    """Place one protocol-B contact in `slot` at (x, y). `dev` is already shell-quoted."""
    return [
        f"sendevent {dev} {_EV_ABS} {_ABS_MT_SLOT} {slot}",
        f"sendevent {dev} {_EV_ABS} {_ABS_MT_TRACKING_ID} {tracking_id}",
        f"sendevent {dev} {_EV_ABS} {_ABS_MT_POSITION_X} {x}",
        f"sendevent {dev} {_EV_ABS} {_ABS_MT_POSITION_Y} {y}",
        f"sendevent {dev} {_EV_ABS} {_ABS_MT_PRESSURE} {_TOUCH_PRESSURE}",
    ]


def _contact_move(dev: str, slot: int, x: int, y: int) -> list[str]:
    """Move the contact already down in `slot` to (x, y). `dev` is already shell-quoted."""
    return [
        f"sendevent {dev} {_EV_ABS} {_ABS_MT_SLOT} {slot}",
        f"sendevent {dev} {_EV_ABS} {_ABS_MT_POSITION_X} {x}",
        f"sendevent {dev} {_EV_ABS} {_ABS_MT_POSITION_Y} {y}",
    ]


def keyevent_cmd(serial: str, keycode: int) -> list[str]:
    """Inject a hardware/system key event (`input keyevent <code>`).

    The system back button (`KEYCODE_BACK`) has no on-screen element to tap — unlike iOS, whose OS
    back button is an on-screen element — so it is actuated as a key event rather than a coordinate.
    """
    return _adb(serial, "shell", "input", "keyevent", str(keycode))


def keyevents_cmd(serial: str, keycodes: list[int]) -> list[str]:
    """Inject a run of key events in one `input keyevent` call (BE-0265).

    `input keyevent` takes several keycodes at once, so a repeated backspace (delete / clear) is a
    single device round-trip rather than one per character.
    """
    return _adb(serial, "shell", "input", "keyevent", *(str(k) for k in keycodes))


def keycombination_cmd(serial: str, keycodes: list[int]) -> list[str]:
    """Inject a chord (modifier + key) via `input keycombination` (BE-0265).

    Backs the select-all (Ctrl+A) and copy (Ctrl+C) actions on a focused text field. `input
    keycombination` presses the keys together, which the text field reads as the editor shortcut —
    a single deterministic key chord rather than the locale-dependent long-press context menu.
    Needs Android 12 (API 31)+; the concrete select/copy mechanism is finalized per backend at build
    time (BE-0265, following BE-0052's per-primitive triage).
    """
    return _adb(serial, "shell", "input", "keycombination", *(str(k) for k in keycodes))


def swipe_cmd(serial: str, x1: float, y1: float, x2: float, y2: float, ms: int = 300) -> list[str]:
    # A finite duration makes it a real drag; a zero-duration swipe is a fling, not a pan.
    return _adb(serial, "shell", "input", "swipe", _num(x1), _num(y1), _num(x2), _num(y2), str(ms))


def shell_cmd(serial: str) -> list[str]:
    """An `adb shell` with no command — the device command is fed on stdin (see `text_script`)."""
    return _adb(serial, "shell")


def text_script(text: str) -> str:
    """The device-side `input text` command line, safe to feed to `adb shell` over stdin.

    Fed on stdin — not as an `adb` argv token — so a secret / OTP typed by a scenario never appears
    in the host process's command line where `ps` could read it (BE-0155). Spaces become `input`'s `%s`
    escape (it splits its argument on spaces), and the result is single-quoted for the device shell.

    `input` has no escape for its own escape, so a literal `%s` is split between its two characters
    into separate calls, where neither call sees the pair. `&&` stops at the first call that fails.
    """
    parts = text.split("%s")
    last = len(parts) - 1
    pieces = [("s" if i else "") + part + ("%" if i < last else "") for i, part in enumerate(parts)]
    return " && ".join(f"input text {shlex.quote(p.replace(' ', '%s'))}" for p in pieces)


def input_text_can_type(text: str) -> bool:
    """Whether `input text` can enter `text`.

    `input` turns each character into key events through the virtual keyboard's character map, which
    has no key for a non-ASCII character: the command dies with a NullPointerException instead, so
    that text has to take the resident server's `/type`.
    """
    return text.isascii()


def pm_clear_cmd(serial: str, package: str) -> list[str]:
    """Reset the app's data/state — the Android `erase` equivalent."""
    return _adb(serial, "shell", "pm", "clear", _q(package))


def force_stop_cmd(serial: str, package: str) -> list[str]:
    return _adb(serial, "shell", "am", "force-stop", _q(package))


def pm_grant_cmd(serial: str, package: str, permission: str) -> list[str]:
    """Grant a runtime permission up front (`pm grant`), so its prompt never blocks the run.

    Granting the permission deterministically before launch — rather than tapping the runtime
    dialog when it appears — keeps timing off the run path (BE-0210).
    """
    return _adb(serial, "shell", "pm", "grant", _q(package), _q(permission))


def pm_revoke_cmd(serial: str, package: str, permission: str) -> list[str]:
    """Revoke a runtime permission (`pm revoke`), the twin of `pm_grant_cmd` (BE-0276)."""
    return _adb(serial, "shell", "pm", "revoke", _q(package), _q(permission))


def install_cmd(serial: str, apk_path: str) -> list[str]:
    # -r reinstall keeping data, -t allow test/debug APKs (the showcase builds are debug).
    return _adb(serial, "install", "-r", "-t", apk_path)


def await_broadcasts_cmd(serial: str) -> list[str]:
    """Wait for the broadcasts already queued on the device, within a device-side bound.

    The barrier (API 34) ignores broadcasts queued after it, so a busy device cannot hold it open. A
    device without it waits for every queue to go idle instead, but a barrier that ran out (124) does
    not, since the stricter condition would only spend the bound again. `cmd activity` rather than its
    `am` wrapper: `timeout` signals its own child alone, and the wrapper's child would outlive it.
    """
    wait = f"timeout {BROADCAST_WAIT_TIMEOUT_S} cmd activity wait-for-broadcast"
    return _adb(
        serial,
        "shell",
        f"{wait}-barrier --flush-broadcast-loopers >/dev/null; s=$?; "
        f"[ $s -eq 0 ] || [ $s -eq 124 ] && exit $s; {wait}-idle >/dev/null",
    )


def uninstall_cmd(serial: str, package: str) -> list[str]:
    return _adb(serial, "uninstall", package)


def package_path_cmd(serial: str, package: str) -> list[str]:
    """Ask where a package's APK sits on the device; empty output means it is not installed.

    `pm path` rather than `pm list packages`, because it names one package directly instead of
    filtering a list the device has to build.
    """
    return _adb(serial, "shell", "pm", "path", _q(package))


def forward_cmd(serial: str, device_port: int = RESIDENT_DEVICE_PORT) -> list[str]:
    """Forward a free host port to the device's resident-server port; adb prints the host port on stdout.

    `tcp:0` asks adb to pick an unused host port, so parallel lanes on distinct serials never contend
    for one fixed port; the caller parses the chosen port from stdout.
    """
    return _adb(serial, "forward", "tcp:0", f"tcp:{device_port}")


def forward_abstract_cmd(serial: str, socket_name: str) -> list[str]:
    """Forward a free host port to the device's abstract socket `socket_name` (BE-0482).

    A WebView's DevTools socket lives in the abstract namespace rather than on a TCP port, so the
    device side is `localabstract:`; adb prints the chosen host port on stdout, as `forward_cmd` does.
    """
    return _adb(serial, "forward", "tcp:0", f"localabstract:{socket_name}")


def ps_names_cmd(serial: str) -> list[str]:
    """List every process's pid and name, so a package's `<package>:<name>` children show too."""
    return _adb(serial, "shell", "ps", "-A", "-o", "PID,NAME")


def proc_net_unix_cmd(serial: str) -> list[str]:
    """Read the device's Unix socket table, where each WebView DevTools socket is listed by name."""
    return _adb(serial, "shell", "cat", "/proc/net/unix")


def forward_remove_cmd(serial: str, host_port: int) -> list[str]:
    """Tear down the `adb forward` for `host_port`, paired with `forward_cmd` at lease end."""
    return _adb(serial, "forward", "--remove", f"tcp:{host_port}")


def reverse_cmd(serial: str, port: int) -> list[str]:
    """Tunnel a device-side port back to the same host port, so the app can reach the host collector.

    `adb reverse` is the opposite direction of `forward_cmd` (host → device, for the resident server):
    here the emulator's `127.0.0.1:<port>` reaches the `NetworkCollector` bajutsu started on the host's
    loopback (BE-0283). Device and host port are the same, so the injected `BAJUTSU_COLLECTOR` URL
    (`http://127.0.0.1:<port>`) resolves on-device unchanged — no URL rewrite.

    That sameness is what constrains the caller: adbd binds `port` inside the guest, so a port free on
    the host is not enough — `NetworkCollector.start_bridgeable` picks one outside both ephemeral
    ranges so the guest cannot already be holding it.
    """
    return _adb(serial, "reverse", f"tcp:{port}", f"tcp:{port}")


def reverse_remove_cmd(serial: str, port: int) -> list[str]:
    """Tear down the `adb reverse` for `port`, paired with `reverse_cmd` at lease end."""
    return _adb(serial, "reverse", "--remove", f"tcp:{port}")


def instrument_cmd(serial: str, token: str) -> list[str]:
    """Start the resident server by running its blocking `serve()` @Test under `am instrument -w`.

    `-w` keeps the instrumentation attached — `serve()` never returns, holding the `UiAutomation`
    session warm — and `-e class …#serve` scopes the run to that one method.

    Args:
        token: The secret this launch shares with its server, which signs every exchange with it.
            An instrumentation argument because it reaches the server's process alone; a file on
            the device would be readable by whatever the server is being protected from.
    """
    return _adb(
        serial,
        "shell",
        "am",
        "instrument",
        "-w",
        "-e",
        "class",
        RESIDENT_TEST_METHOD,
        "-e",
        RESIDENT_TOKEN_ARGUMENT,
        token,
        RESIDENT_INSTRUMENTATION,
    )


def resolve_activity_cmd(serial: str, package: str) -> list[str]:
    """Ask the package manager for the launcher component, so a launch needs no configured activity.

    `--brief` prints `<package>/<activity>` on the last line; parsed by `Env.resolve_activity`.
    """
    return _adb(serial, "shell", "cmd", "package", "resolve-activity", "--brief", _q(package))


def launcher_component(out: str) -> str | None:
    """The `<package>/<activity>` line in `resolve_activity_cmd`'s output, or None if it names none.

    A launcher component is `<package>/<activity>`: a `/` with a non-empty left side and no spaces.
    Requiring a non-empty left side rejects a stray absolute path (`/data/…`) in the manager's chatter
    that would otherwise be launched as a bogus component.
    """
    for raw in reversed(out.splitlines()):
        line = raw.strip()
        head, sep, tail = line.partition("/")
        if sep and head and tail and " " not in line:
            return line
    return None


def launch_cmd(serial: str, component: str, extras: Mapping[str, str] | None = None) -> list[str]:
    """Launch `component` (`<package>/<activity>`), forwarding launch env as intent extras.

    `-W` waits for the launch to complete (a bounded wait the platform owns, not a fixed sleep);
    each launchEnv key/value becomes a string extra the launcher Activity reads once (SPEC §3).
    Each key and value is quoted for the device's shell, so the app receives the value whole: with
    its spaces, its shell metacharacters as plain text, and an empty value still present.

    Raises:
        DeviceError: an extra's key is empty or starts with `-`.
    """
    cmd = _adb(serial, "shell", "am", "start", "-W", "-n", _q(component))
    for key, val in (extras or {}).items():
        # Quoting keeps any key one word, so `am` takes it as the extra's name whatever it holds.
        # It cannot stop `am` reading a leading `-` as one of its own options, or name an extra "".
        if not key or key.startswith("-"):
            raise DeviceError(
                f"invalid launch env key: {key!r} (it must not be empty or start with `-`)"
            )
        cmd += ["--es", _q(key), _q(val)]
    return cmd


_LINE_BREAKS = "\n\r\t"


def view_intent_cmd(serial: str, url: str, package: str, *, single_top: bool = False) -> list[str]:
    """Hand `url` to `package` as a `VIEW` intent and wait for `am start` to report on it (BE-0487).

    Scoped to `package` so the intent never raises the chooser between two apps that claim the URL.
    `adb shell` joins its arguments into one line the device's shell parses, so the URL and package
    are `shlex.quote`d: unquoted, a query string's `&` ends the command, and a crafted URL runs one.
    `-W` makes `am start` wait and print a `Status:` line, and `2>&1` folds the device-side stderr
    (where `am` may write its `Error:` line) into the stdout `real_run` returns, while adb's own
    transport faults stay on the host's stderr. Read the output with `view_intent_rejection`: the
    exit status reports neither an unresolved nor an undelivered intent.

    `single_top` adds `--activity-single-top`, so an activity already on top of its task receives
    the URL through `onNewIntent` even when it matches the intent that started the task — which
    Android otherwise answers by bringing the task forward and delivering nothing. The mid-scenario
    `openUrl` sets it; the launch deeplink, sent right after a fresh launch, does not need it.

    Raises:
        DeviceError: `url` holds a line break or tab, which would forge a line of `am`'s output.
    """
    if any(c in url for c in _LINE_BREAKS):
        # `am start` echoes the URL back in its `Starting:` line, so a line break inside it would
        # forge one of the lines `view_intent_rejection` reads the verdict from.
        raise DeviceError(f"a deep link must not contain a line break or tab: {url!r}")
    flags = "-W --activity-single-top" if single_top else "-W"
    line = (
        f"am start {flags} -a android.intent.action.VIEW -d {shlex.quote(url)} "
        f"{shlex.quote(package)} 2>&1"
    )
    return _adb(serial, "shell", line)


def deeplink_cmd(serial: str, url: str, package: str) -> list[str]:
    """Open the launch deeplink, scoped to `package` so the intent resolves to the app under test."""
    return view_intent_cmd(serial, url, package)


# What `am start -W` prints for an intent that reached a running activity without starting one.
_DELIVERED_TO_TOP = "Warning: Activity not started, intent has been delivered to currently running"
# Every other outcome that starts nothing prints this prefix and then, under `-W`, `Status: ok` all
# the same: the task brought forward, the switch canceled, the intent returned to the caller. None of
# them delivered the URL, so the prefix rejects and the delivered-to-top line alone is let through.
_NOT_STARTED = "Warning: Activity not started"


def view_intent_rejection(out: str) -> str | None:
    """Why `am start -W` did not deliver the `VIEW` intent, or None when it did (BE-0487).

    Acceptance needs a positive signal — `Status: ok`, or the warning that the running top-most
    activity received the intent — because `am start` exits 0 on an unresolved intent too. A
    rejecting line wins over `Status: ok`, since `-W` prints its status after a warning: an `Error`
    line, any `Activity not started` warning but the delivered-to-top one, or a line naming an
    exception, each returned as the reason. Anything else (`Status: timeout`, no output) is
    rejected with the whole output.
    """
    lines = [raw.strip() for raw in out.splitlines() if raw.strip()]
    for line in lines:
        # The `Starting: Intent { ... dat=<url> }` echo carries the URL, which may itself contain
        # "Exception"; and the delivered-to-top warning is the one `not started` line that did
        # deliver. Neither is read as a rejection.
        if line.startswith(("Starting:", _DELIVERED_TO_TOP)):
            continue
        if line.startswith(("Error", _NOT_STARTED)) or "Exception" in line:
            return line
    if "Status: ok" in lines or any(line.startswith(_DELIVERED_TO_TOP) for line in lines):
        return None
    return " / ".join(lines) or "am start printed nothing"


def send_view_intent(run: RunFn, cmd: list[str]) -> str | None:
    """Run a `view_intent_cmd` through *run* and read its output with `view_intent_rejection`.

    A non-zero exit that still carries `am`'s own output is read the same way, since that output
    names why the intent failed; one with no output on stdout is adb's own transport fault (`error:
    device offline`, on the host's stderr), re-raised for the caller to report as a `DeviceError`.

    Raises:
        subprocess.CalledProcessError: adb itself failed before `am start` printed anything.
    """
    try:
        out = run(cmd)
    except subprocess.CalledProcessError as exc:
        if not (isinstance(exc.stdout, str) and exc.stdout.strip()):
            raise
        out = exc.stdout
    return view_intent_rejection(out)


# --- device control (BE-0211): the emulator-backed subset of the DeviceControl family ---


def geo_fix_cmd(serial: str, lat: float, lon: float) -> list[str]:
    """Set the emulated GPS fix via the emulator console (`emu geo fix`).

    `geo fix` takes `<longitude> <latitude>`, the reverse of `set_location(lat, lon)`, so the two
    are swapped here — the one place the order matters.
    """
    return _adb(serial, "emu", "geo", "fix", str(lon), str(lat))


def _b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode("ascii")


def _clipboard_broadcast_cmd(serial: str, package: str, op: str, *extra: str) -> list[str]:
    # `-p <package>` limits delivery to the app under test's receiver. Payloads travel base64-encoded
    # (a shell-safe alphabet), so `adb shell`'s one-string argv join needs no quoting for them and no
    # scenario text can execute on the device — the same threat `text_script` guards with
    # `shlex.quote`. `package` comes from config, so it is quoted.
    return _adb(
        serial,
        "shell",
        "am",
        "broadcast",
        "-a",
        CLIPBOARD_ACTION,
        "-p",
        _q(package),
        "--es",
        "op",
        op,
        *extra,
    )


def set_primary_clip_cmd(serial: str, package: str, text: str) -> list[str]:
    """Broadcast a `set` of `text` to the app's clipboard receiver (base64-encoded, see above).

    Empty `text` omits the `b64` extra: `base64("")` is `""`, and `adb shell` drops an empty trailing
    argv element when it rejoins the command string, so the extra would reach `am` value-less and
    error. The receiver reads a missing `b64` as empty, seeding an empty clip.
    """
    extra = ("--es", "b64", _b64(text)) if text else ()
    return _clipboard_broadcast_cmd(serial, package, "set", *extra)


def get_primary_clip_cmd(serial: str, package: str) -> list[str]:
    """Broadcast a `get` to the app's clipboard receiver; the value comes back as broadcast result."""
    return _clipboard_broadcast_cmd(serial, package, "get")


def clear_primary_clip_cmd(serial: str, package: str) -> list[str]:
    """Broadcast a `clear` to the app's clipboard receiver."""
    return _clipboard_broadcast_cmd(serial, package, "clear")


def parse_clipboard_result(out: str) -> str:
    """The clipboard text from an `am broadcast` reply, raising loudly if the app had no receiver.

    `am broadcast` prints the ordered broadcast's final `result=<code>, data="<b64>"`. The
    BajutsuAndroid receiver sets `result=CLIPBOARD_RESULT_OK` and base64-encodes the clip into
    `data`; `get` returns the decoded text, `set` / `clear` return `""`.

    Raises:
        DeviceError: the code is `CLIPBOARD_RESULT_UNREADABLE`, so the app under test lacks input
            focus and the platform hid the clipboard; or any other code than
            `CLIPBOARD_RESULT_OK`, so the app under test embeds no BajutsuAndroid clipboard
            receiver and nothing was read or written. Surfaced loudly (prime directive 2) rather
            than the silent empty the old `cmd clipboard` path returned.
            Also raised when the returned data is not base64-encoded UTF-8.
    """
    m = _RESULT_CODE_RE.search(out)
    code = int(m.group(1)) if m else 0
    if code == CLIPBOARD_RESULT_UNREADABLE:
        raise DeviceError(
            "the clipboard could not be read: the app under test does not have input focus "
            "(Android 10+ hides the clipboard from a backgrounded app or one behind a system window). "
            "Bring the app to the foreground before reading the clipboard."
        )
    if code != CLIPBOARD_RESULT_OK:
        raise DeviceError(
            "clipboard broadcast was not handled: the app under test has no BajutsuAndroid "
            "clipboard receiver. adb clipboard needs the in-app SDK (see BajutsuAndroid/README.md)."
        )
    d = _RESULT_DATA_RE.search(out)
    if not d:
        return ""  # no data (set/clear) → empty read
    try:
        # Without `validate`, stray characters are dropped and a corrupt reply reads as plausible text.
        return base64.b64decode(d.group(1), validate=True).decode()
    except ValueError as e:  # covers binascii.Error and UnicodeDecodeError
        # The reply stays out of the message, because a clipboard can hold a secret.
        raise DeviceError("the clipboard reply could not be decoded as base64 UTF-8 text") from e


def map_push_payload(payload: Mapping[str, Any]) -> tuple[str | None, str | None, dict[str, str]]:
    """Map an APNs-shaped *payload* to the push receiver's title, body, and data (BE-0498).

    `aps.alert` as a string becomes the body; as an object, its `title` and `body` map across. Every
    top-level key other than `aps` becomes a `data` entry: a string as-is, any other value as its
    JSON text, like an FCM message's string-to-string data map. Every other `aps` key (`badge`,
    `sound`, `alert.subtitle`, …) has no Android counterpart and is dropped. The `Push` model has
    already checked that `aps` is an object and the alert fields are strings.
    """
    alert = payload["aps"].get("alert")
    title: str | None = None
    body: str | None = None
    if isinstance(alert, str):
        body = alert
    elif isinstance(alert, dict):
        title = alert.get("title")
        body = alert.get("body")
    data = {
        key: value if isinstance(value, str) else json.dumps(value)
        for key, value in payload.items()
        if key != "aps"
    }
    return title, body, data


def push_broadcast_cmd(
    serial: str, package: str, title: str | None, body: str | None, data: Mapping[str, str]
) -> list[str]:
    """Broadcast a push to the app's push receiver, every field base64-encoded (shell-safe).

    An unset or empty title or body omits its extra, since `adb shell` drops an empty trailing argv
    element (see `set_primary_clip_cmd`); the receiver reads a missing one as unset.
    """
    extra: list[str] = []
    if title:
        extra += ["--es", "title", _b64(title)]
    if body:
        extra += ["--es", "body", _b64(body)]
    extra += ["--es", "data", _b64(json.dumps(dict(data)))]
    return _adb(serial, "shell", "am", "broadcast", "-a", PUSH_ACTION, "-p", _q(package), *extra)


def parse_push_result(out: str) -> None:
    """Check an `am broadcast` reply from the push receiver, raising with the cause on failure.

    The message never carries the broadcast argv or the `am` reply, which echo the payload. A
    handler's own exception message (result `PUSH_RESULT_FAILED`) passes through verbatim: the app
    author controls it, and BajutsuAndroid's README forbids it to include the payload.

    Raises:
        DeviceError: notifications are disabled on the default path, the app's handler threw, or no
            receiver handled the broadcast at all.
    """
    m = _RESULT_CODE_RE.search(out)
    code = int(m.group(1)) if m else 0
    if code == PUSH_RESULT_OK:
        return
    if code == PUSH_RESULT_NO_NOTIFICATION_PERMISSION:
        raise DeviceError(
            "push: the app's notifications are not enabled, so no notification was posted. Grant them "
            "with the precondition `permissions: { notifications: grant }`, and declare "
            "android.permission.POST_NOTIFICATIONS in the app's debug manifest"
        )
    if code == PUSH_RESULT_FAILED:
        d = _RESULT_DATA_RE.search(out)
        try:
            message = base64.b64decode(d.group(1)).decode(errors="replace") if d else ""
        except ValueError:
            message = ""
        raise DeviceError(f"push: the app's push handler threw: {message or '(no message)'}")
    raise DeviceError(
        "push: the push broadcast was not handled: the app under test has no BajutsuAndroid push "
        "receiver, or is not running. Call `Bajutsu.startPush` in the app (see "
        "BajutsuAndroid/README.md), and launch the app before the push step"
    )


def is_emulator_target(serial: str, read_prop: Callable[[str], str]) -> bool:
    """Whether *serial* is an emulator rather than a physical device (BE-0518).

    An `emulator-<port>` serial settles it without a device call. Otherwise the emulator property
    does, which an emulator reached with `adb connect` still reports. The device facts and the
    run's kind check both read this one rule, so the planner and the run never disagree.
    """
    return serial.startswith("emulator-") or any(read_prop(p) == "1" for p in EMULATOR_PROPS)


def is_emulator_serial(serial: str) -> bool:
    """Whether *serial* names a local emulator (`emulator-<port>`), whose console adb can reach."""
    return _EMULATOR_SERIAL_RE.fullmatch(serial) is not None


def mock_location_appop_cmd(serial: str, package: str, mode: str) -> list[str]:
    """Set *package*'s mock-location app-op to *mode* (`allow` to grant, `default` to drop it).

    Raises:
        DeviceError: *mode* is neither `allow` nor `default`.
    """
    if mode not in ("allow", "default"):
        raise DeviceError(f"unknown mock-location app-op mode: {mode!r} (expected allow|default)")
    return _adb(serial, "shell", "appops", "set", _q(package), "android:mock_location", mode)


def location_broadcast_cmd(
    serial: str, package: str, op: str, lat: float | None = None, lon: float | None = None
) -> list[str]:
    """Broadcast a location *op* (`set` with *lat* / *lon*, or `clear`) to the app's receiver.

    The coordinates travel as strings (`--es`) that the receiver parses, so they need no quoting
    of their own; a float's `repr` round-trips exactly. `package` comes from config and is quoted
    for the device shell like every other value here.

    Raises:
        DeviceError: *op* is neither `set` nor `clear`, or `set` lacks a finite coordinate.
    """
    if op == "set":
        if lat is None or lon is None:
            raise DeviceError("a location set needs both lat and lon")
        # The receiver would leave `nan` / `inf` unhandled, which reads as a missing receiver.
        if not (math.isfinite(lat) and math.isfinite(lon)):
            raise DeviceError(f"setLocation needs finite coordinates, got lat={lat} lon={lon}")
        extra: tuple[str, ...] = ("--es", "lat", repr(float(lat)), "--es", "lon", repr(float(lon)))
    elif op == "clear":
        extra = ()
    else:
        raise DeviceError(f"unknown location op: {op!r} (expected set|clear)")
    return _adb(
        serial,
        "shell",
        "am",
        "broadcast",
        "-a",
        LOCATION_ACTION,
        "-p",
        _q(package),
        "--es",
        "op",
        op,
        *extra,
    )


def parse_location_result(out: str) -> None:
    """Check an `am broadcast` reply from the location receiver, raising with the cause on failure.

    Raises:
        DeviceError: the receiver reported that the platform refused the mock provider (the
            mock-location app-op is missing) or rejected the mock itself, or no receiver handled the
            broadcast at all — the app under test does not call `Bajutsu.startLocation`, or is not
            running. The `am` reply rides along, so a cause this does not name is still visible.
    """
    m = _RESULT_CODE_RE.search(out)
    code = int(m.group(1)) if m else 0
    if code == LOCATION_RESULT_OK:
        return
    if code == LOCATION_RESULT_NO_MOCK_PERMISSION:
        raise DeviceError(
            "setLocation: the platform refused the mock location provider; the app lacks the "
            "mock-location app-op (`appops set <package> android:mock_location allow`)"
        )
    reply = out.strip()
    if code == LOCATION_RESULT_MOCK_FAILED:
        raise DeviceError(f"setLocation: the platform rejected the mock location: {reply}")
    raise DeviceError(
        "setLocation: the location broadcast was not handled: the app under test has no "
        "BajutsuAndroid location receiver, or is not running. A real device needs "
        f"`Bajutsu.startLocation` in the app (see BajutsuAndroid/README.md). am replied: {reply!r}"
    )


# --- device catalog / serial resolution ---


def parse_devices(text: str) -> list[str]:
    """Serials in the `device` state from `adb devices` output (offline/unauthorized excluded)."""
    serials: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("List of devices"):
            continue
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            serials.append(parts[0])
    return serials


def booted_serials(run: RunFn = real_run) -> list[str]:
    """Serials of the currently-attached, ready devices/emulators (empty on any failure)."""
    try:
        return parse_devices(run(devices_cmd()))
    except (subprocess.CalledProcessError, OSError):
        return []


def resolve_serial(serial: str, run: RunFn = real_run) -> str:
    """Resolve the alias "booted" to a concrete serial (the first ready device).

    A concrete serial passes through unchanged; "booted" picks the single ready device (the first
    if several). Falls back to "booted" if resolution fails, so the caller fails loudly downstream
    rather than silently targeting the wrong device.
    """
    if serial != "booted":
        return serial
    found = booted_serials(run)
    return found[0] if found else serial


def device_catalog(run: RunFn = real_run) -> dict[str, dict[str, str]]:
    """Map serial -> {'name', 'runtime'} for the attached devices (best-effort, {} on any failure).

    Lets a run label which emulator (device model + Android version) each scenario ran on, the
    Android peer of `simctl.device_catalog`.
    """
    catalog: dict[str, dict[str, str]] = {}
    for serial in booted_serials(run):
        try:
            model = run(get_prop_cmd(serial, "ro.product.model")).strip()
            release = run(get_prop_cmd(serial, "ro.build.version.release")).strip()
        except (subprocess.CalledProcessError, OSError):
            continue
        catalog[serial] = {"name": model, "runtime": f"Android {release}" if release else "Android"}
    return catalog
