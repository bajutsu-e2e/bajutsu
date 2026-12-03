"""The `adb shell` side channel: what Maestro's commands lack, through commands that leave it alone.

Maestro's on-device driver holds the device's one UI automation connection while it runs. A command
that needs that connection too (`uiautomator dump`, Bajutsu's resident server) would contend with it:
step 0 measured `uiautomator dump` hanging until its timeout. So this channel runs only commands that
need no connection: key events and key chords, `am start` for a URL or an app switch, the activity
dump that says which app is in front, the display size, a screenshot, and the force-stop that
clears Maestro's driver. `check_shell` pins that list; every argv this module sends goes through it
first.
"""

from __future__ import annotations

import os
import subprocess

from bajutsu.common.backend_cli import adb

# Maestro's on-device driver package. Its test APK shares the prefix, and a force-stop of the main
# package ends the instrumentation that holds UI automation, which is what cleanup needs.
MAESTRO_DRIVER_PACKAGE = "dev.mobile.maestro"

# Maestro looks a serial up on this adb server alone and ignores ANDROID_ADB_SERVER_PORT.
MAESTRO_ADB_PORT = "5037"

# Each allowed command, matched against the joined device-side command line `adb shell` runs, so a
# command `adb shell` receives as one quoted string (the `VIEW` intent) and one received word by word
# are checked the same way. The commands whose arguments vary match by prefix; the rest match whole,
# so `wm size` cannot become its setter and the force-stop cannot name another package.
_ALLOWED_SHELL_PREFIXES = (
    "input keyevent ",
    "input keycombination ",
    "am start ",
    "cmd package resolve-activity ",
)
_ALLOWED_SHELL_LINES = frozenset(
    {
        "dumpsys activity activities",
        "wm size",
        f"am force-stop {MAESTRO_DRIVER_PACKAGE}",
    }
)


class ShellRefused(ValueError):
    """An argv outside the side channel's allowlist. Always a bug in this package."""


def check_shell(argv: list[str], serial: str | None = None) -> None:
    """Refuse any adb argv the side channel does not allow.

    Args:
        serial: When given, the one device `argv` may address.

    Raises:
        ShellRefused: `argv` is not `adb -s <serial> shell <allowed>` or the screenshot capture.
    """
    if argv[:2] != ["adb", "-s"] or len(argv) < 5:
        raise ShellRefused(f"not a serial-scoped adb command: {argv!r}")
    if serial is not None and argv[2] != serial:
        raise ShellRefused(f"addresses {argv[2]!r}, not this channel's {serial!r}: {argv!r}")
    rest = argv[3:]
    line = " ".join(rest[1:])
    if rest == ["exec-out", "screencap", "-p"]:
        return
    allowed = line in _ALLOWED_SHELL_LINES or line.startswith(_ALLOWED_SHELL_PREFIXES)
    if rest[0] != "shell" or not allowed:
        raise ShellRefused(f"not an allowlisted side-channel command: {argv!r}")


def serials_on_default_server(run: adb.RunFn) -> list[str]:
    """The serials in the `device` state on the adb server Maestro reads (port 5037)."""
    out = run(["adb", "-P", MAESTRO_ADB_PORT, "devices"])
    serials: list[str] = []
    for raw in out.splitlines():
        fields = raw.split()
        if len(fields) == 2 and fields[1] == "device":  # `<serial>\t<state>`
            serials.append(fields[0])
    return serials


def default_server_run(argv: list[str]) -> str:
    """Run an adb argv with ANDROID_ADB_SERVER_PORT removed, so it reaches the port Maestro reads."""
    env = {k: v for k, v in os.environ.items() if k != "ANDROID_ADB_SERVER_PORT"}
    return subprocess.run(argv, capture_output=True, text=True, check=True, env=env).stdout


class ShellChannel:
    """The allowlisted `adb shell` commands one Maestro-driven device may receive."""

    def __init__(self, serial: str, run: adb.RunFn = adb.real_run) -> None:
        self.serial = serial
        self._raw_run = run

    def run(self, argv: list[str]) -> str:
        """Run `argv` after `check_shell` admits it for this channel's device."""
        check_shell(argv, self.serial)
        return self._raw_run(argv)

    def keyevents(self, codes: list[int]) -> None:
        """Send each key code in turn, in one `input keyevent` call."""
        self.run(adb.keyevents_cmd(self.serial, codes))

    def keycombination(self, codes: list[int]) -> None:
        """Hold the key codes together as one chord (Ctrl+A, Ctrl+C, Ctrl+V)."""
        self.run(adb.keycombination_cmd(self.serial, codes))

    def view_intent(self, url: str, package: str) -> str | None:
        """Hand `url` to `package`; None when Android delivered it, else Android's reason."""
        return adb.send_view_intent(
            self.run, adb.view_intent_cmd(self.serial, url, package, single_top=True)
        )

    def launcher_component(self, package: str) -> str | None:
        """`package`'s launcher component, or None when it has none (not installed)."""
        return adb.launcher_component(self.run(adb.resolve_activity_cmd(self.serial, package)))

    def launch(self, component: str) -> None:
        """Start `component` with the bare `am start -n` every app switch uses."""
        self.run(adb.launch_cmd(self.serial, component))

    def resumed_packages(self) -> set[str]:
        """Every package holding a resumed activity, from the activity dump."""
        return set(adb.resumed_packages(self.run(adb.resumed_activities_cmd(self.serial))))

    def display_size(self) -> str:
        """The raw `wm size` output: the physical size, and an override when one is set."""
        return self.run(adb.wm_size_cmd(self.serial))

    def screenshot(self, path: str) -> None:
        """Write a PNG of the screen to `path` with `screencap`, which needs no UI automation."""
        check_shell(adb.screencap_cmd(self.serial), self.serial)
        adb.Env(self.serial, run=self._raw_run).screenshot(path)

    def stop_maestro_driver(self) -> None:
        """Force-stop Maestro's on-device driver, releasing the UI automation it holds."""
        self.run(adb.force_stop_cmd(self.serial, MAESTRO_DRIVER_PACKAGE))
