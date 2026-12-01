"""Capture full screenshots and screen recordings of the showcase app for BE-0547 Unit 1.

No product code is modified. The script drives the showcase app through Bajutsu's own drivers and,
in parallel, takes lossless full screenshots as fast as the platform tool allows. `analyze.py` turns
those frames into luminance grids offline, so one capture serves every cell size and tolerance.

Apply `motion-fixture.patch` and rebuild the showcase apps first (see README.md). Lease the device
through Simlock, export the lease's `environment`, then run from the repo root:

    uv run python roadmaps/BE-0547-rendered-screen-settle-signal/misc/render-settle/capture.py \\
        --platform android --udid emulator-5588 --out /tmp/render-settle/android
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Any

from bajutsu.common.backends import make_driver
from bajutsu.common.config import load_config, require_ios, resolve
from bajutsu.common.config.preconditions import ResolvedPreconditions
from bajutsu.common.platform_lifecycle import environment_for
from bajutsu.common.platform_lifecycle.environments.xcuitest._functions import (
    _patch_xctestrun_env,
)
from bajutsu.common.runner.launch import launch_driver

CONFIG = Path("demos/showcase/showcase.config.yaml")
TARGETS = {"ios": ("showcase-swiftui", "xcuitest"), "android": ("showcase-compose", "adb")}
# Pause after an actuation before the script treats the screen as at rest. A measurement script may
# pause for a fixed time; the product's waits never do.
REST_S = 3.0
TAB_LABELS = {
    "stable": "Stable",
    "search": "Search",
    "log": "Log",
    "notice": "Notices",
    "perm": "Permissions",
}


class Device:
    """The Simlock-leased device: screenshots and recordings go through `simlock`, never bare tools."""

    def __init__(self, platform: str, udid: str) -> None:
        self.platform = platform
        self.udid = udid

    def screenshot(self, path: Path) -> None:
        if self.platform == "ios":
            subprocess.run(
                ["simlock", "simctl", "io", self.udid, "screenshot", "--type=png", str(path)],
                check=True,
                capture_output=True,
                timeout=120,
            )
        else:
            # The raw framebuffer: skipping the PNG encode on the device makes capture about 4x
            # faster, which the short motions need.
            with path.open("wb") as handle:
                subprocess.run(
                    ["simlock", "adb", "-s", self.udid, "exec-out", "screencap"],
                    check=True,
                    stdout=handle,
                    timeout=120,
                )

    @contextmanager
    def recording(self, path: Path, seconds: int) -> Iterator[None]:
        if self.platform == "ios":
            proc = subprocess.Popen(
                ["simlock", "simctl", "io", self.udid, "recordVideo", "--force", str(path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
            # simctl announces the first frame on stderr; an action sent earlier would be missed.
            assert proc.stderr is not None
            for line in proc.stderr:
                if b"Recording started" in line:
                    break
            try:
                yield
                time.sleep(seconds)
            finally:
                _interrupt(proc)
        else:
            remote = "/sdcard/render-settle.mp4"
            adb = ["simlock", "adb", "-s", self.udid]
            proc = subprocess.Popen(
                [*adb, "shell", "screenrecord", "--time-limit", str(seconds + 8), remote],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            # `screenrecord` gives no ready signal, and a loaded host starts it late.
            time.sleep(4.0)
            yield
            proc.wait(timeout=180)
            subprocess.run([*adb, "pull", remote, str(path)], check=True, capture_output=True)


def _interrupt(proc: subprocess.Popen[bytes]) -> None:
    os.killpg(proc.pid, signal.SIGINT)
    proc.wait(timeout=120)


class Session:
    def __init__(self, device: Device, out: Path) -> None:
        self.device = device
        self.out = out
        target, self.actuator = TARGETS[device.platform]
        self.eff = resolve(load_config(CONFIG.read_text()), target).rebased(
            CONFIG.resolve().parent, confine=False
        )
        self.env = environment_for(self.actuator, device.udid)
        self.driver: Any = None

    def launch(self, extra_env: dict[str, str] | None = None) -> None:
        self.close()
        self.env = environment_for(self.actuator, self.device.udid)
        self.driver, _ = launch_driver(
            self.device.udid,
            self.eff,
            self.actuator,
            preconditions=ResolvedPreconditions(reinstall="overwrite"),
            extra_env=extra_env,
            environment=self.env,
            skip_readiness=bool(extra_env),
        )
        time.sleep(REST_S * 2)

    def close(self) -> None:
        if self.driver is not None:
            self.env.teardown(self.driver, self.eff)
            self.driver = None

    def tap(self, ident: str) -> None:
        # A screen that is still loading or animating may not hold the element yet.
        self.frame_of(ident)
        self.driver.tap({"id": ident})

    def tap_tab(self, tab: str) -> None:
        """Tap a tab by its lowest on-screen match; a tab item does not always carry its id."""
        deadline = time.monotonic() + 180
        while True:
            matches = [
                e["frame"]
                for e in self.driver.query()
                if e["identifier"] == tab or e["label"] == TAB_LABELS[tab]
            ]
            if matches:
                break
            if time.monotonic() > deadline:
                raise LookupError(f"no tab {tab}")
            time.sleep(2)
        x, y, w, h = max(matches, key=lambda f: f[1])
        self.driver.tap_point((x + w / 2, y + h / 2))

    def frame_of(self, ident: str) -> tuple[float, float, float, float]:
        deadline = time.monotonic() + 180
        while True:
            tree = self.driver.query()
            for element in tree:
                if element["identifier"] == ident:
                    x, y, w, h = element["frame"]
                    return (x, y, w, h)
            if time.monotonic() > deadline:
                seen = sorted({str(e["identifier"] or e["label"]) for e in tree})
                raise LookupError(f"{ident} not in the tree: {seen}")
            time.sleep(2)

    def screen_size(self) -> tuple[float, float]:
        frames = [e["frame"] for e in self.driver.query()]
        return (max(f[0] + f[2] for f in frames), max(f[1] + f[3] for f in frames))

    def back(self) -> None:
        if self.device.platform == "ios":
            self.tap("BackButton")
        else:
            self.driver.back()

    def swipe_up(self, box: tuple[float, float, float, float], travel: float) -> None:
        """Pan the content inside `box` upward by `travel` of the box height."""
        x, y, w, h = box
        cx = x + w / 2
        self.driver.swipe((cx, y + h * 0.85), (cx, y + h * (0.85 - travel)))

    def swipe_down(self, box: tuple[float, float, float, float], travel: float) -> None:
        x, y, w, h = box
        cx = x + w / 2
        self.driver.swipe((cx, y + h * 0.15), (cx, y + h * (0.15 + travel)))

    def frames(
        self,
        name: str,
        seconds: float,
        action: Callable[[], None] | None = None,
        lead_s: float = 1.0,
    ) -> None:
        """Screenshot continuously for `seconds` after `action`, starting `lead_s` before it."""
        folder = self.out / "frames" / name
        folder.mkdir(parents=True, exist_ok=True)
        shots: list[dict[str, float | str]] = []
        stop = threading.Event()

        def loop() -> None:
            while not stop.is_set():
                path = (
                    folder / f"{len(shots):04d}.{'png' if self.device.platform == 'ios' else 'raw'}"
                )
                start = time.monotonic()
                self.device.screenshot(path)
                shots.append({"file": path.name, "start": start, "end": time.monotonic()})

        thread = threading.Thread(target=loop)
        thread.start()
        try:
            time.sleep(lead_s)
            deadline = time.monotonic() + 180
            while not shots:
                if not thread.is_alive():
                    raise RuntimeError(f"{name}: the screenshot thread stopped before any frame")
                if time.monotonic() > deadline:
                    raise TimeoutError(f"{name}: no frame within 180 s")
                time.sleep(0.05)
            before = time.monotonic()
            if action is not None:
                action()
            after = time.monotonic()
            time.sleep(seconds)
            # A thread that died mid-run would leave a short capture that reads as complete.
            if not thread.is_alive():
                raise RuntimeError(
                    f"{name}: the screenshot thread stopped after {len(shots)} frames"
                )
        finally:
            stop.set()
            thread.join()
        meta = {"action_start": before, "action_end": after, "has_action": action is not None}
        (folder / "meta.json").write_text(json.dumps({**meta, "shots": shots}, indent=1))
        print(f"{name}: {len(shots)} frames", flush=True)

    def video(self, name: str, seconds: int, action: Callable[[], None]) -> None:
        folder = self.out / "video"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{name}.mp4"
        with self.device.recording(path, seconds):
            action()
        print(f"{name}: recorded {path.stat().st_size} bytes", flush=True)


class IosSession(Session):
    """The XCUITest runner, started by hand against a Simlock device.

    Bajutsu's own launch path calls `xcrun simctl`, which does not see Simlock's device set, so the
    script installs and launches through `simlock simctl` and points `xcodebuild` at the set.
    """

    RUNNER = Path("BajutsuKit/Runner/build/dd/Build/Products/BajutsuRunner.xctestrun")
    PORT = 8765

    def __init__(self, device: Device, out: Path) -> None:
        super().__init__(device, out)
        ios = require_ios(self.eff)
        self.bundle_id = ios.bundle_id
        self.simctl("install", device.udid, str(ios.app_path))
        runner = _patch_xctestrun_env(
            self.RUNNER.resolve(),
            {"BAJUTSU_RUNNER_PORT": str(self.PORT), "BAJUTSU_BUNDLE_ID": self.bundle_id},
        )
        self.log = (out / "runner.log").open("wb")
        self.proc = subprocess.Popen(
            [
                "xcodebuild",
                "test-without-building",
                "-xctestrun",
                str(runner),
                "-destination",
                f"platform=iOS Simulator,id={device.udid}",
                f"-DVTSimulatorSetLocation={os.environ['SIMLOCK_IOS_DEVICE_SET']}",
            ],
            stdout=self.log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        self.driver = make_driver("xcuitest", device.udid, runner_port=self.PORT)

    def simctl(self, *args: str, env: dict[str, str] | None = None) -> None:
        child = {f"SIMCTL_CHILD_{k}": v for k, v in (env or {}).items()}
        subprocess.run(
            ["simlock", "simctl", *args],
            check=True,
            capture_output=True,
            env={**os.environ, **child},
            timeout=600,
        )

    def launch(self, extra_env: dict[str, str] | None = None) -> None:
        # The runner activates the app itself while starting, which would replace a process launched
        # with `extra_env`, so wait for the runner to answer before launching.
        self._await_tree()
        env = {**self.eff.launch_env, **(extra_env or {})}
        self.simctl(
            "launch", "--terminate-running-process", self.device.udid, self.bundle_id, env=env
        )
        time.sleep(REST_S * 2)
        self._await_tree()

    def _await_tree(self) -> None:
        deadline = time.monotonic() + 600
        while True:
            try:
                if self.driver.query():
                    return
            except Exception:  # the runner is still starting
                if time.monotonic() > deadline:
                    raise
            time.sleep(2)

    def close(self) -> None:
        if self.proc.poll() is None:
            _interrupt(self.proc)
        self.log.close()


def caret_scenario(s: Session) -> None:
    s.tap("motion.field")
    time.sleep(REST_S * 2)
    s.frames("small-caret", 15)
    s.tap("motion.blur")
    time.sleep(REST_S)


def motion_scenarios(s: Session, reps: int) -> None:
    """Idle and small motion on the motion fixture, inside its small scrolled container."""
    s.launch({"SHOWCASE_MOTION": "1"})
    box = s.frame_of("motion.box")
    (s.out / "region.json").write_text(
        json.dumps({"box": box, "screen": s.screen_size()}, indent=1)
    )
    s.frames("idle-motion", 20)

    s.frames("onset-toggle-0", 3, lambda: s.tap("motion.toggle"))
    for rep in range(1, reps):
        time.sleep(REST_S)
        s.frames(f"onset-toggle-{rep}", 3, lambda: s.tap("motion.toggle"))

    s.tap("motion.spin")
    time.sleep(REST_S)
    s.frames("small-spinner", 15)
    s.tap("motion.spin")

    caret_scenario(s)

    for rep in range(reps):
        time.sleep(REST_S)
        move = s.swipe_up if rep % 2 == 0 else s.swipe_down
        s.frames(f"large-scrollbox-{rep}", 4, partial(move, box, 0.6))
    for rep in range(reps):
        time.sleep(REST_S)
        move = s.swipe_up if rep % 2 == 0 else s.swipe_down
        s.video(f"scrollbox-{rep}", 4, partial(move, box, 0.6))


def app_scenarios(s: Session, reps: int) -> None:
    """Idle screens, the caret on a real field, transitions, and a full-screen scroll."""
    rest_scenarios(s, reps)
    transition_scenarios(s, reps, ("tab", "push", "sheet", "cover"))
    scroll_scenarios(s, reps)


def idle_scenarios(s: Session) -> None:
    s.launch()
    s.frames("idle-stable", 70)
    for tab in ("search", "log", "notice", "perm"):
        s.tap_tab(tab)
        # A stalled emulator can draw the new tab long after the tap returns.
        time.sleep(REST_S * 4)
        s.frames(f"idle-{tab}", 12)


def rest_scenarios(s: Session, reps: int) -> None:
    idle_scenarios(s)
    s.tap_tab("search")
    time.sleep(REST_S)
    s.tap("search.field")
    time.sleep(REST_S * 2)
    s.frames("small-caret-search", 12)

    s.launch()
    s.tap_tab("log")
    time.sleep(REST_S)
    for rep in range(reps):
        time.sleep(REST_S)
        s.frames(f"onset-intense-{rep}", 3, lambda: s.tap("log.intense"))


def transition_scenarios(s: Session, reps: int, kinds: tuple[str, ...]) -> None:
    transitions: list[tuple[str, Callable[[], None], Callable[[], None]]] = [
        ("tab", lambda: s.tap_tab("stable"), lambda: s.tap_tab("log")),
        ("push", lambda: s.tap("stable.row.1"), s.back),
        ("sheet", lambda: s.tap("log.openFilter"), lambda: s.tap("log.sheet.close")),
        ("cover", lambda: s.tap("log.openGallery"), lambda: s.tap("log.cover.close")),
    ]
    for kind, go, back in (t for t in transitions if t[0] in kinds):
        s.launch()
        if kind != "push":
            s.tap_tab("log")
            time.sleep(REST_S)
        for rep in range(reps):
            time.sleep(REST_S)
            s.frames(f"large-{kind}-go-{rep}", 4, go)
            time.sleep(REST_S)
            s.frames(f"large-{kind}-back-{rep}", 4, back)
        for rep in range(reps):
            time.sleep(REST_S)
            s.video(f"{kind}-go-{rep}", 4, go)
            time.sleep(REST_S)
            s.video(f"{kind}-back-{rep}", 4, back)


def scroll_scenarios(s: Session, reps: int) -> None:
    s.launch()
    screen = s.screen_size()
    full = (0.0, 0.0, screen[0], screen[1])
    s.tap_tab("notice")
    time.sleep(REST_S)
    for rep in range(reps):
        time.sleep(REST_S)
        move = s.swipe_up if rep % 2 == 0 else s.swipe_down
        s.frames(f"large-scroll-{rep}", 4, partial(move, full, 0.5))
    for rep in range(reps):
        time.sleep(REST_S)
        move = s.swipe_up if rep % 2 == 0 else s.swipe_down
        s.video(f"scroll-{rep}", 4, partial(move, full, 0.5))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", choices=sorted(TARGETS), required=True)
    parser.add_argument("--udid", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--reps", type=int, default=4)
    parser.add_argument("--only", choices=("motion", "app", "caret", "cover", "scroll", "idle"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    kind = IosSession if args.platform == "ios" else Session
    session = kind(Device(args.platform, args.udid), args.out)
    try:
        if args.only == "caret":
            session.launch({"SHOWCASE_MOTION": "1"})
            caret_scenario(session)
        if args.only == "cover":
            transition_scenarios(session, args.reps, ("cover",))
        if args.only == "idle":
            idle_scenarios(session)
        if args.only == "scroll":
            scroll_scenarios(session, args.reps)
        if args.only in (None, "motion"):
            motion_scenarios(session, args.reps)
        if args.only in (None, "app"):
            app_scenarios(session, args.reps)
    finally:
        session.close()


if __name__ == "__main__":
    main()
