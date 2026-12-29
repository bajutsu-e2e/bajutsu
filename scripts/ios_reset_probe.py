#!/usr/bin/env python3
"""Seed an iOS app's state, reset it, and report what survived (BE-0592 unit 1).

Runs the current ``reinstall: clean`` sequence and a prototype of the in-place wipe against one
booted Simulator, one row of the proposal's isolation table at a time. The bar for the wipe is every
row that ``clean`` leaves pristine. A row is pristine only when the probe first read its own seed
back, so a seed that never landed cannot pass for a reset that cleared it.

The app under test is ``demos/reset-fixture``: the preference, keychain, and notification rows are
state only an app can write and read, so the fixture seeds them and reports them in
``tmp/report.json``. The wipe here is a measuring prototype, not the product's: nothing on the
``run`` / CI path imports it, and no model is involved. The host cannot read the simulated location
back, so that row stays ``unprobed``.

Usage::

    make -C demos/reset-fixture build
    make ios-reset-probe ARGS="--udid <udid> --app-path demos/reset-fixture/build/ResetFixture.app"

``--repeat`` matters for the preference rows: without the cache flush (``--no-flush``) they survive
a wipe on some rounds and not on others. A Simulator outside Xcode's own device set needs
``--devices-root``, and ``BAJUTSU_SIMCTL`` names the ``simctl`` that reaches it.
"""

from __future__ import annotations

import argparse
import json
import plistlib
import shutil
import sqlite3
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from bajutsu.common.backend_cli import simctl

SENTINEL = "be0592-probe"
FIXTURE_BUNDLE_ID = "dev.bajutsu.resetfixture"
REPORT_FILE = "report.json"  # in the app's `tmp`, written by the fixture on every launch
# The Simulator's preference daemon, which keeps answering for a plist the wipe deleted. Killed
# rather than `kickstart -k`ed: launchd throttles a kickstart for seconds.
_PREFS_DAEMON = "user/foreground/com.apple.cfprefsd.xpc.daemon"
_NO_PROCESS = 3  # `launchctl kill` on a service that is not running: nothing is cached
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
    report_timeout: float = 30.0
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

    def app_report(self, mode: str) -> dict[str, bool]:
        """Relaunch the fixture in `mode` (``seed`` or ``read``) and return what it can see.

        Raises:
            ProbeError: the app never reported, so it is not the fixture or did not run.
        """
        self.env.terminate(self.bundle_id)
        report = self.data_container() / "tmp" / REPORT_FILE
        report.unlink(missing_ok=True)
        self.env.launch(self.bundle_id, [mode])
        deadline = time.monotonic() + self.report_timeout
        while not report.is_file():
            if time.monotonic() >= deadline:
                raise ProbeError(f"{self.bundle_id} wrote no {REPORT_FILE} after `{mode}`")
            time.sleep(0.1)
        seen = json.loads(report.read_text(encoding="utf-8"))
        self.env.terminate(self.bundle_id)
        return {str(name): bool(value) for name, value in seen.items()}

    def flush_preferences(self) -> None:
        try:
            self.run_simctl("spawn", self.udid, "launchctl", "kill", "SIGKILL", _PREFS_DAEMON)
        except subprocess.CalledProcessError as exc:
            if exc.returncode != _NO_PROCESS:
                raise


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
)

# The rows the fixture seeds and reads itself, keyed as its report names them.
APP_ROWS = (
    "preference",
    "group_preference",
    "keychain",
    "notification_authorization",
    "pending_notifications",
)

UNPROBED_ROWS: Mapping[str, str] = {"location": "the host cannot read the simulated location back"}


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


def _wipe(device: Device, *, flush: bool = True) -> None:
    # An app sandbox gets these directories when its container is created. Emptying one has to put
    # them back, or the app may launch and then fail to write, which `clean` never does.
    sandboxes = [device.data_container(), *device.extension_containers()]
    for root in [*sandboxes, *device.group_containers()]:
        _empty(root)
    for root in sandboxes:
        for sub in _SANDBOX_DIRS:
            (root / sub).mkdir()
    if flush:
        device.flush_preferences()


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


def _app_verdicts(
    before: Mapping[str, bool], after: Mapping[str, bool] | None
) -> dict[str, Result]:
    """Judge the fixture's rows from what it saw before the reset and after it (None: silent)."""
    results: dict[str, Result] = {}
    for name in APP_ROWS:
        if not before.get(name):
            results[name] = Result(Verdict.SEED_FAILED, "the seed did not read back")
        elif after is None:
            results[name] = Result(Verdict.ERROR, "the app did not report after the reset")
        else:
            results[name] = Result(Verdict.LEAKED if after.get(name) else Verdict.PRISTINE)
    return results


def probe(device: Device, reset: str, *, flush: bool = True) -> dict[str, Result]:
    """Seed every row, run one reset (``clean`` or ``wipe``), and report each row's fate.

    Raises:
        subprocess.CalledProcessError: the reset or the flush itself failed, so no row means anything.
        ProbeError: simctl named a container the wipe must not touch, or the app never reported.
    """
    # The app's seed comes first: its launch also creates the container layout the others write into.
    device.app_report("seed")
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
    # Read back from a fresh process, so a value only the seeding process held does not count.
    before = device.app_report("read")

    device.env.terminate(device.bundle_id)
    if reset == "clean":
        _clean(device)
    else:
        _wipe(device, flush=flush)
    device.env.reset_permissions(device.bundle_id)
    device.env.clear_location()

    for row in seeded:
        try:
            verdict = Verdict.LEAKED if row.survives(device) else Verdict.PRISTINE
            results[row.name] = Result(verdict)
        except _STEP_ERRORS as exc:
            results[row.name] = Result(Verdict.ERROR, _describe(exc))

    try:
        after = device.app_report("read")
        results["launch_after_reset"] = Result(Verdict.PRISTINE, "the app ran and reported")
    except _STEP_ERRORS as exc:
        after = None
        results["launch_after_reset"] = Result(Verdict.ERROR, _describe(exc))
    results.update(_app_verdicts(before, after))
    for name, why in UNPROBED_ROWS.items():
        results[name] = Result(Verdict.UNPROBED, why)
    return results


# Worst first: one bad round decides the row.
_SEVERITY = (Verdict.ERROR, Verdict.SEED_FAILED, Verdict.LEAKED)


def combine(rounds: Sequence[Mapping[str, Result]]) -> dict[str, Result]:
    """Fold repeated probes into one result per row, keeping the worst verdict any round gave."""
    combined: dict[str, Result] = {}
    for name, first in rounds[0].items():
        results = [r[name] for r in rounds]
        verdict = next((v for v in _SEVERITY if any(r.verdict is v for r in results)), None)
        if verdict is None:
            combined[name] = first
            continue
        worst = [r for r in results if r.verdict is verdict]
        counted = f"{len(worst)}/{len(rounds)} rounds" if len(rounds) > 1 else ""
        detail = " ".join(part for part in (worst[0].detail, counted) if part)
        combined[name] = Result(verdict, detail)
    return combined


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
    parser.add_argument("--app-path", required=True, help="the fixture .app to install and probe")
    parser.add_argument("--bundle-id", default=FIXTURE_BUNDLE_ID, help="the fixture's bundle id")
    parser.add_argument("--devices-root", type=Path, default=_DEVICES_ROOT, help="the device set")
    parser.add_argument("--repeat", type=int, default=1, help="rounds; a row leaks if any one does")
    parser.add_argument("--no-flush", action="store_true", help="leave the preference daemon alone")
    parser.add_argument("--json", type=Path, help="also write the results here")
    args = parser.parse_args(argv)
    try:
        device = Device(args.udid, args.bundle_id, args.app_path, run, args.devices_root)
        device.env.install(args.app_path)
        cleans, wipes = [], []
        for _ in range(max(args.repeat, 1)):
            cleans.append(probe(device, "clean"))
            wipes.append(probe(device, "wipe", flush=not args.no_flush))
        clean, wipe = combine(cleans), combine(wipes)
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
