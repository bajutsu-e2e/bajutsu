#!/usr/bin/env python3
"""Seed an iOS app's state, reset it, and report what survived (BE-0592 unit 1).

Runs the current ``reinstall: clean`` sequence and a prototype of the in-place wipe against one
booted Simulator, one row of the proposal's isolation table at a time. The bar for the wipe is every
row that ``clean`` leaves pristine. A row is pristine only when the probe first read its own seed
back, so a seed that never landed cannot pass for a reset that cleared it.

The wipe here is a measuring prototype, not the product's: nothing on the ``run`` / CI path imports
it, and no model is involved. Rows the host cannot seed or read (keychain, notifications, the
simulated location) are reported ``unprobed`` and stay open.

The preference row seeds through ``defaults`` inside the Simulator, addressed by the plist's path,
not from the app itself. Under ``clean`` the reinstall moves that path, so the row only tests the
daemon's cache under the wipe. ``--flush`` names a command to try as the cache flush.

Usage::

    make ios-reset-probe ARGS="--udid <udid> --bundle-id com.bajutsu.showcase.ios.swiftui \\
        --app-path <path to the .app>"
    make ios-reset-probe ARGS="... --flush 'launchctl kickstart -k system/com.apple.cfprefsd.xpc.daemon'"
"""

from __future__ import annotations

import argparse
import json
import plistlib
import shlex
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from bajutsu.common.backend_cli import simctl

SENTINEL = "be0592-probe"
DEFAULTS_KEY = "BE0592Probe"
# The container manager's own record of which app owns the directory; the wipe must keep it.
METADATA_FILE = ".com.apple.mobile_container_manager.metadata.plist"
# Any TCC service works; `photos` is one whose row name in TCC.db is stable.
_SERVICE, _TCC_NAME = "photos", "kTCCServicePhotos"
_DEVICES_ROOT = Path.home() / "Library" / "Developer" / "CoreSimulator" / "Devices"
_SANDBOX_DIRS = ("Documents", "Library", "tmp")


class Verdict(StrEnum):
    PRISTINE = "pristine"
    LEAKED = "leaked"
    ABSENT = "absent"  # the app under test has nothing of this kind to leak
    UNPROBED = "unprobed"
    SEED_FAILED = "seed_failed"
    ERROR = "error"


_BROKEN = (Verdict.SEED_FAILED, Verdict.ERROR)


class ProbeError(RuntimeError):
    """The probe cannot trust what it would report."""


@dataclass(frozen=True)
class Result:
    verdict: Verdict
    detail: str = ""


@dataclass
class Device:
    """One booted Simulator and the app under test on it."""

    udid: str
    bundle_id: str
    app_path: str
    run: simctl.RunFn = simctl.real_run
    devices_root: Path = _DEVICES_ROOT
    env: simctl.Env = field(init=False)

    def __post_init__(self) -> None:
        self.env = simctl.Env(self.udid, self.run)

    def run_simctl(self, *args: str) -> str:
        return self.run([*simctl.simctl_command(), *args], None)

    def _inside_device(self, raw: str) -> Path:
        """`raw` as a path, refused unless it lies inside this device: the wipe deletes under it."""
        root = (self.devices_root / self.udid).resolve()
        path = Path(raw.strip()).resolve()
        if not raw.strip() or root not in path.parents:
            raise ProbeError(f"simctl named a container outside {root}: {raw.strip()!r}")
        return path

    def data_container(self, bundle_id: str | None = None) -> Path:
        cmd = simctl.data_container_cmd(self.udid, bundle_id or self.bundle_id)
        return self._inside_device(self.run(cmd, None))

    def group_containers(self) -> list[Path]:
        out = self.run_simctl("get_app_container", self.udid, self.bundle_id, "groups")
        paths = []
        for line in out.splitlines():
            if line.strip():
                parts = line.split(maxsplit=1)
                paths.append(self._inside_device(parts[-1]))
        return paths

    def extension_containers(self) -> list[Path]:
        app = self._inside_device(
            self.run(simctl.get_app_container_cmd(self.udid, self.bundle_id), None)
        )
        paths = []
        for info in sorted(app.glob("PlugIns/*.appex/Info.plist")):
            bundle_id = plistlib.loads(info.read_bytes())["CFBundleIdentifier"]
            paths.append(self.data_container(str(bundle_id)))
        return paths

    def permission_rows(self) -> int:
        db = self.devices_root / self.udid / "data" / "Library" / "TCC" / "TCC.db"
        if not db.is_file():
            raise ProbeError(f"no permission database at {db}")
        with closing(sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)) as conn:
            query = "SELECT COUNT(*) FROM access WHERE client = ? AND service = ?"
            return int(conn.execute(query, (self.bundle_id, _TCC_NAME)).fetchone()[0])

    def defaults_domain(self) -> str:
        return str(self.data_container() / "Library" / "Preferences" / self.bundle_id)

    def read_default(self) -> str | None:
        """The seeded preference as the daemon answers it, or None when it says there is none."""
        try:
            out = self.run_simctl(
                "spawn", self.udid, "defaults", "read", self.defaults_domain(), DEFAULTS_KEY
            )
        except subprocess.CalledProcessError as exc:
            # Only this message means "gone"; any other failure must not read as pristine.
            if "does not exist" in (exc.stderr or ""):
                return None
            raise
        return out.strip()


# --------------------------------------------------------------------------- rows


@dataclass(frozen=True)
class Row:
    """One line of the isolation table: put state there, then ask whether it is still there."""

    name: str
    # Returns False when the app has nothing of this kind.
    seed: Callable[[Device], bool]
    survives: Callable[[Device], bool]


def _sentinels(roots: Sequence[Path]) -> list[Path]:
    return [root / sub / SENTINEL for root in roots for sub in _SANDBOX_DIRS]


def _plant(paths: Sequence[Path]) -> bool:
    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(SENTINEL, encoding="utf-8")
    return bool(paths)


def _group_sentinels(device: Device) -> list[Path]:
    return [root / SENTINEL for root in device.group_containers()]


def _seed_permission(device: Device) -> bool:
    device.env.apply_permissions(device.bundle_id, {_SERVICE: "grant"})
    return True


def _seed_pasteboard(device: Device) -> bool:
    device.env.set_clipboard(SENTINEL)
    return True


def _seed_default(device: Device) -> bool:
    domain = device.defaults_domain()
    device.run_simctl("spawn", device.udid, "defaults", "write", domain, DEFAULTS_KEY, SENTINEL)
    return True


ROWS: tuple[Row, ...] = (
    Row(
        "files",
        lambda d: _plant(_sentinels([d.data_container()])),
        lambda d: any(p.exists() for p in _sentinels([d.data_container()])),
    ),
    Row("permission_grant", _seed_permission, lambda d: d.permission_rows() > 0),
    Row("pasteboard", _seed_pasteboard, lambda d: d.env.get_clipboard().strip() == SENTINEL),
    Row(
        "app_group",
        lambda d: _plant(_group_sentinels(d)),
        lambda d: any(p.exists() for p in _group_sentinels(d)),
    ),
    Row(
        "extension_data",
        lambda d: _plant(_sentinels(d.extension_containers())),
        lambda d: any(p.exists() for p in _sentinels(d.extension_containers())),
    ),
    Row("preference_cache", _seed_default, lambda d: d.read_default() == SENTINEL),
)

UNPROBED_ROWS: Mapping[str, str] = {
    "location": "the host cannot read the simulated location back",
    "keychain": "only the app can write and read its keychain items",
    "notifications": "only the app can read its authorization and pending requests",
}


# --------------------------------------------------------------------------- resets


def _empty(container: Path) -> None:
    for child in container.iterdir():
        if child.name == METADATA_FILE:
            continue
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child)
        else:
            child.unlink()


def _clean(device: Device) -> None:
    # Not `Env.uninstall`: it swallows failures, and a probe must not measure a reset that never ran.
    device.run(simctl.uninstall_cmd(device.udid, device.bundle_id), None)
    device.env.install(device.app_path)


def _wipe(device: Device) -> None:
    # An app sandbox gets these directories when its container is created. Emptying one has to put
    # them back, or the app may launch and then fail to write, which `clean` never does.
    sandboxes = [device.data_container(), *device.extension_containers()]
    for root in [*sandboxes, *device.group_containers()]:
        _empty(root)
    for root in sandboxes:
        for sub in _SANDBOX_DIRS:
            (root / sub).mkdir()


RESETS: Mapping[str, Callable[[Device], None]] = {"clean": _clean, "wipe": _wipe}

_STEP_ERRORS = (
    ProbeError,
    simctl.DeviceError,
    # The base class: `pbcopy` bypasses `real_run`, so its hang arrives as a raw `TimeoutExpired`.
    subprocess.SubprocessError,
    OSError,
    sqlite3.Error,
    KeyError,
    plistlib.InvalidFileException,
)


def _describe(exc: BaseException) -> str:
    stderr = getattr(exc, "stderr", None)
    return f"{exc}: {stderr.strip()}" if isinstance(stderr, str) and stderr.strip() else str(exc)


def _launch(device: Device) -> None:
    device.env.launch(device.bundle_id)
    device.env.terminate(device.bundle_id)


def probe(device: Device, reset: str, flush: Sequence[str] = ()) -> dict[str, Result]:
    """Seed every row, run one reset, and report each row's fate.

    Raises:
        subprocess.CalledProcessError: the reset or the flush itself failed, so no row means anything.
        ProbeError: simctl named a container the wipe must not touch.
    """
    # A first launch creates the container layout the seeds write into.
    _launch(device)
    results: dict[str, Result] = {}
    seeded: list[Row] = []
    for row in ROWS:
        try:
            if not row.seed(device):
                results[row.name] = Result(Verdict.ABSENT, "the app declares none")
            elif not row.survives(device):
                results[row.name] = Result(Verdict.SEED_FAILED, "the seed did not read back")
            else:
                seeded.append(row)
        except _STEP_ERRORS as exc:
            results[row.name] = Result(Verdict.SEED_FAILED, _describe(exc))

    device.env.terminate(device.bundle_id)
    RESETS[reset](device)
    device.env.reset_permissions(device.bundle_id)
    device.env.clear_location()
    if flush:
        device.run_simctl("spawn", device.udid, *flush)

    for row in seeded:
        try:
            verdict = Verdict.LEAKED if row.survives(device) else Verdict.PRISTINE
            results[row.name] = Result(verdict)
        except _STEP_ERRORS as exc:
            results[row.name] = Result(Verdict.ERROR, _describe(exc))

    try:
        _launch(device)
        results["launch_after_reset"] = Result(Verdict.PRISTINE, "simctl spawned the app")
    except _STEP_ERRORS as exc:
        results["launch_after_reset"] = Result(Verdict.ERROR, _describe(exc))
    for name, why in UNPROBED_ROWS.items():
        results[name] = Result(Verdict.UNPROBED, why)
    return results


def regressions(clean: Mapping[str, Result], wipe: Mapping[str, Result]) -> list[str]:
    """The rows where the wipe falls short of ``clean``, or where either side measured nothing."""
    return [
        name
        for name, base in clean.items()
        if base.verdict in _BROKEN
        or wipe[name].verdict in _BROKEN
        or (base.verdict is Verdict.PRISTINE and wipe[name].verdict is not Verdict.PRISTINE)
    ]


def open_rows(wipe: Mapping[str, Result]) -> list[str]:
    """The rows this run could not decide, which still need a fixture app or a manual check."""
    return [n for n, r in wipe.items() if r.verdict in (Verdict.ABSENT, Verdict.UNPROBED)]


def render(clean: Mapping[str, Result], wipe: Mapping[str, Result]) -> str:
    lines = ["| row | clean | wipe | detail |", "|---|---|---|---|"]
    for name, base in clean.items():
        detail = wipe[name].detail or base.detail
        lines.append(f"| {name} | {base.verdict} | {wipe[name].verdict} | {detail} |")
    short = regressions(clean, wipe)
    unmeasured = [n for n in short if {clean[n].verdict, wipe[n].verdict} & set(_BROKEN)]
    leaks = [n for n in short if n not in unmeasured]
    lines.append("")
    if leaks:
        lines.append(f"wipe falls short of clean: {', '.join(leaks)}")
    if unmeasured:
        lines.append(f"not measured (seed or read failed): {', '.join(unmeasured)}")
    if not short:
        lines.append("wipe matches clean on every probed row")
    lines.append(f"still open: {', '.join(open_rows(wipe))}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None, *, run: simctl.RunFn = simctl.real_run) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--udid", required=True, help="a booted Simulator")
    parser.add_argument("--bundle-id", required=True, help="the app under test, already installed")
    parser.add_argument("--app-path", required=True, help="the .app that `clean` reinstalls")
    parser.add_argument("--flush", default="", help="command to spawn after the wipe")
    parser.add_argument("--json", type=Path, help="also write the results here")
    args = parser.parse_args(argv)
    try:
        device = Device(args.udid, args.bundle_id, args.app_path, run)
        clean = probe(device, "clean")
        wipe = probe(device, "wipe", shlex.split(args.flush))
    except _STEP_ERRORS as exc:
        print(f"probe failed: {_describe(exc)}", file=sys.stderr)
        return 2
    print(render(clean, wipe))
    if args.json:
        payload = {
            name: {
                reset: str(side[name].verdict) for reset, side in (("clean", clean), ("wipe", wipe))
            }
            for name in clean
        }
        args.json.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return 1 if regressions(clean, wipe) else 0


if __name__ == "__main__":
    sys.exit(main())
