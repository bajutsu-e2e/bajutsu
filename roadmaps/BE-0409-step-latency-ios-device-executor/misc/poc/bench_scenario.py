"""BE-0409 harness: host-driven tap+wait versus the on-device `POST /scenario` executor, per tap synthesis.

Runs against an already-leased Simulator that lives in a non-default device set (simlock). It does
not use `XcuitestEnvironment.start`, whose `xcrun simctl` / `xcodebuild -destination id=` calls see
only the default device set. Instead it installs the app through `simlock simctl`, patches a copy of
the runner `.xctestrun` with the same env the real environment injects, spawns
`xcodebuild test-without-building` itself (with `-DVTSimulatorSetLocation`), waits for `/health`,
and measures. It terminates only the xcodebuild process group it started.

Workload: alternate the showcase app's `search` and `stable` tabs, so every step pair is a real screen
change. One "pair" is `tap tab` + `wait for <landmark>`. One iteration is two pairs; the first
iteration is a discarded warm-up.

  (A) baseline: `XcuitestDriver.tap(selector)`, then a host loop polling `driver.query()` every
      50 ms (the orchestrator's cadence) until the selector resolves via `find_all`.
  (B) executor: one `POST /scenario` carrying both steps; the reply's numeric fields are aggregated
      generically (median per dotted field name per step index).
  (C) handle: the host driver's wire shape spelled out: `GET /elements`, pick the tab's handle on
      the host, `POST /tap {handle}`, then poll `GET /elements` every 50 ms for the landmark.

Usage (from the repository root):

  uv run python roadmaps/BE-0409-step-latency-ios-device-executor/misc/poc/bench_scenario.py \\
      --udid 3E9C1747-678C-433F-B46F-4146EF94D342 \\
      --device-set /Users/akiramatsuda/.simlock/devices/ios \\
      --mode both --iterations 20 --json /tmp/be0409-samples.json

`--tap-synthesis MODE` (`public`, `hid`, `inApp`) starts the runner the way
`driver.runner.tapSynthesis` does: `BAJUTSU_TAP_SYNTHESIS` for the runner and, for `inApp`, the
channel's port and token in the app's launch env. `--omit-in-app-env` leaves the latter out, so an
`inApp` runner must refuse to start. `--runner-env KEY=VALUE` (repeatable) reaches the runner
process through the patched xctestrun; `--runner-log PATH` keeps the runner log.

`--app-env KEY=VALUE` reaches the app under test. `--bundle-steps N` sends N alternating tap/wait
steps per call (20 = a 10-pair bundle); `--verify` checks after every pair, unmeasured, that the
tapped tab is selected and only its landmark shows, then at the end of each launch that element taps
still switch tabs, that an off-screen and a keyboard-covered element are refused, and that the
search field takes typed text after the fast taps; `--launches K` repeats the run over K runner
launches.

`--xctestrun` and `--app` default to the in-tree build products (`BajutsuKit/Runner/build/dd/...`,
`demos/showcase/ios/swiftui/build/dd/...`). A runner without `/scenario` answers 404; mode B is then
skipped with a clear message. Only simlock is used for device commands; never
`xcrun simctl`.
"""

from __future__ import annotations

import argparse
import contextlib
import http.client
import json
import os
import plistlib
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

from bajutsu.common.config import XcuitestConfig
from bajutsu.common.drivers import base
from bajutsu.common.drivers.xcuitest import XcuitestDriver
from bajutsu.common.platform_lifecycle.environments.xcuitest._functions import (
    _allocate_port,
    _forwarded_launch,
    _forwarded_tap_synthesis,
    _in_app_tap_env,
    _patch_xctestrun_env,
    _terminate_process_group,
)

BUNDLE_ID = "com.bajutsu.showcase.ios.swiftui"
RUNNER_HOST_BUNDLE = "com.bajutsu.runner.uitests.xctrunner"
POLL_S = 0.05  # the orchestrator's wait cadence
WAIT_TIMEOUT_S = 10.0

# (tab id, landmark that appears once the tab is showing)
PAIRS: list[tuple[str, str]] = [("search", "search.field"), ("stable", "stable.row.1")]

DEFAULT_XCTESTRUN = "BajutsuKit/Runner/build/dd/Build/Products/BajutsuRunner.xctestrun"
DEFAULT_APP = (
    "demos/showcase/ios/swiftui/build/dd/Build/Products/Debug-iphonesimulator/"
    "BajutsuShowcaseSwiftUI.app"
)


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


# --- device + runner launch -------------------------------------------------------------------


def simlock_simctl(
    device_set: str, *args: str, check: bool = True
) -> subprocess.CompletedProcess[str]:
    """Run `simlock simctl <args>` for the leased device (never plain `xcrun simctl`)."""
    env = {**os.environ, "SIMLOCK_IOS_DEVICE_SET": device_set}
    proc = subprocess.run(
        ["simlock", "simctl", *args], capture_output=True, text=True, env=env, check=False
    )
    if check and proc.returncode != 0:
        raise SystemExit(
            f"simlock simctl {' '.join(args)} failed ({proc.returncode}): {proc.stderr.strip()}"
        )
    return proc


def patched_xctestrun(src: Path, forwarded: Mapping[str, str], workdir: Path) -> Path:
    """Copy *src* into *workdir* with `__TESTROOT__` made absolute, then merge *forwarded* env.

    The real helper writes the patched copy beside the original so `__TESTROOT__` still resolves;
    here the copy lives in a scratch dir (the build tree may belong to someone else), so the root is
    pinned to the products directory first and the real `_patch_xctestrun_env` does the env merge.
    """
    root = str(src.resolve().parent)

    def pin(node: Any) -> Any:
        if isinstance(node, str):
            return node.replace("__TESTROOT__", root)
        if isinstance(node, list):
            return [pin(x) for x in node]
        if isinstance(node, dict):
            return {k: pin(v) for k, v in node.items()}
        return node

    with src.open("rb") as f:
        plist = pin(plistlib.load(f))
    pinned = workdir / "pinned.xctestrun"
    with pinned.open("wb") as out:
        plistlib.dump(plist, out)
    return _patch_xctestrun_env(pinned, forwarded)


def http_json(
    port: int, method: str, path: str, body: Any | None = None, timeout: float = 60.0
) -> tuple[int, Any]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        payload = None if body is None else json.dumps(body).encode()
        conn.request(method, path, body=payload, headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        raw = resp.read()
    finally:
        conn.close()
    try:
        return resp.status, json.loads(raw) if raw else None
    except ValueError:
        return resp.status, raw.decode("utf-8", "replace")


@contextlib.contextmanager
def launched_runner(args: argparse.Namespace, workdir: Path) -> Iterator[int]:
    """Install the app, spawn the runner on a free port, yield the port once `/health` is ready."""
    xctestrun = Path(args.xctestrun)
    app = Path(args.app)
    if not xctestrun.is_file():
        raise SystemExit(
            f"runner .xctestrun not found: {xctestrun} (build it first, or pass --xctestrun)"
        )
    if not app.is_dir():
        raise SystemExit(f"app bundle not found: {app} (pass --app)")
    log(f"installing {app.name} on {args.udid} via simlock")
    simlock_simctl(args.device_set, "install", args.udid, str(app))

    port = _allocate_port()
    xcfg = XcuitestConfig(tapSynthesis=args.tap_synthesis)
    in_app = {} if args.omit_in_app_env else _in_app_tap_env(xcfg)
    forwarded = {
        "BAJUTSU_RUNNER_PORT": str(port),
        "BAJUTSU_BUNDLE_ID": BUNDLE_ID,
        **_forwarded_launch({"SHOWCASE_UITEST": "1", **in_app, **args.app_env}, []),
        **_forwarded_tap_synthesis(xcfg),
        **args.runner_env,
    }
    patched = patched_xctestrun(xctestrun, forwarded, workdir)
    log_path = Path(args.runner_log) if args.runner_log else workdir / "runner.log"
    cmd = [
        "xcodebuild",
        "test-without-building",
        "-xctestrun",
        str(patched),
        "-destination",
        f"platform=iOS Simulator,id={args.udid}",
        f"-DVTSimulatorSetLocation={args.device_set}",
    ]
    log(f"spawning: {' '.join(cmd)}\n  log: {log_path}")
    out: Any = log_path.open("wb")
    proc = subprocess.Popen(
        cmd,
        env={**os.environ, **forwarded},
        stdout=out,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    out.close()
    try:
        deadline = time.monotonic() + args.startup_timeout
        t0 = time.monotonic()
        last_error = "no answer yet"
        while True:
            if proc.poll() is not None:
                tail = log_path.read_text(errors="replace")[-3000:]
                raise SystemExit(f"xcodebuild exited ({proc.returncode}) before /health:\n{tail}")
            try:
                status, body = http_json(port, "GET", "/health", timeout=2.0)
                if status == 200 and "ready" in json.dumps(body):
                    reported = body.get("tapSynthesis") if isinstance(body, dict) else None
                    if reported != args.tap_synthesis:
                        raise SystemExit(
                            f"/health reports tapSynthesis {reported!r}, not {args.tap_synthesis!r}"
                        )
                    break
            except (
                ConnectionRefusedError,
                ConnectionResetError,
                TimeoutError,
                http.client.HTTPException,
            ) as exc:
                # The runner binds its port only once it is ready, so a refused or cut connection
                # before then is the condition this loop waits out; kept as the last reason seen.
                last_error = f"{type(exc).__name__}: {exc}"
            if time.monotonic() > deadline:
                tail = log_path.read_text(errors="replace")[-3000:]
                raise SystemExit(
                    f"runner /health not ready in {args.startup_timeout}s (last: {last_error}):\n{tail}"
                )
            time.sleep(0.5)
        log(
            f"runner ready on port {port} after {time.monotonic() - t0:.1f}s "
            f"(tapSynthesis {args.tap_synthesis})"
        )
        yield port
    finally:
        _terminate_process_group(proc)
        log(
            f"runner log -> {log_path}"
            + ("" if args.runner_log else " (deleted with the temp dir)")
        )
        # The runner app inside the simulator can outlive xcodebuild; best-effort terminate it.
        simlock_simctl(args.device_set, "terminate", args.udid, RUNNER_HOST_BUNDLE, check=False)
        simlock_simctl(args.device_set, "terminate", args.udid, BUNDLE_ID, check=False)


# --- measurement ------------------------------------------------------------------------------


def ms(seconds: float) -> float:
    return seconds * 1000.0


class CountingDriver:
    """An `XcuitestDriver` whose `GET /elements` round trips are counted."""

    def __init__(self, port: int) -> None:
        self.driver = XcuitestDriver(port=port)
        self.elements_calls = 0
        inner = self.driver._transport  # noqa: SLF001

        def counting(method: str, path: str, body: Any = None) -> Any:
            if method == "GET" and path.startswith("/elements"):
                self.elements_calls += 1
            return inner(method, path, body)

        self.driver._transport = counting  # noqa: SLF001


def wait_for_host(
    driver: XcuitestDriver, sel: base.Selector, sleep: Callable[[float], None] = time.sleep
) -> bool:
    """Host-side `wait for`: poll `query()` every 50 ms until *sel* resolves (orchestrator cadence)."""
    deadline = time.monotonic() + WAIT_TIMEOUT_S
    while True:
        if base.find_all(driver.query(), sel):
            return True
        if time.monotonic() >= deadline:
            return False
        sleep(POLL_S)


def run_baseline(port: int, iterations: int) -> list[dict[str, Any]]:
    cd = CountingDriver(port)
    d = cd.driver
    # The app may still be launching when `/health` goes ready; wait for the tab bar, and say what
    # is on screen when it never shows up.
    if not wait_for_host(d, {"id": "stable"}):
        ids = [e.get("identifier") or e.get("label") for e in d.query()][:40]
        raise SystemExit(f"showcase tab bar never appeared; on screen: {ids}")
    # Unmeasured reset so the first measured pair really changes screen.
    d.tap({"id": "stable", "traits": ["button"]})
    wait_for_host(d, {"id": "stable.row.1"})
    samples: list[dict[str, Any]] = []
    for it in range(iterations + 1):
        for tab, landmark in PAIRS:
            before = cd.elements_calls
            t0 = time.perf_counter()
            d.tap({"id": tab, "traits": ["button"]})
            t1 = time.perf_counter()
            ok = wait_for_host(d, {"id": landmark})
            t2 = time.perf_counter()
            if not ok:
                raise SystemExit(f"baseline wait for {landmark} timed out")
            if it == 0:
                continue  # warm-up
            samples.append(
                {
                    "iteration": it,
                    "tab": tab,
                    "pair_ms": ms(t2 - t0),
                    "tap_ms": ms(t1 - t0),
                    "wait_ms": ms(t2 - t1),
                    "elements_calls": cd.elements_calls - before,
                }
            )
    return samples


def scenario_body(tab: str, landmark: str) -> dict[str, Any]:
    return {
        "steps": [
            {"kind": "tap", "payload": {"selector": {"id": tab, "traits": ["button"]}}},
            {
                "kind": "wait",
                "payload": {
                    "mode": "for",
                    "selector": {"id": landmark},
                    "timeoutMs": 10000,
                    "pollBudgetMs": 1500,
                },
            },
        ]
    }


def numeric_fields(node: Any, prefix: str = "") -> Iterator[tuple[str, float]]:
    """Every numeric leaf under *node* as (dotted name, value); bools and the `status` strings skipped."""
    if isinstance(node, bool):
        return
    if isinstance(node, (int, float)):
        yield prefix, float(node)
    elif isinstance(node, dict):
        for k, v in node.items():
            yield from numeric_fields(v, f"{prefix}.{k}" if prefix else str(k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from numeric_fields(v, f"{prefix}[{i}]")


def tap_step(tab: str) -> dict[str, Any]:
    return {"kind": "tap", "payload": {"selector": {"id": tab, "traits": ["button"]}}}


def wait_step(landmark: str, timeout_ms: int = 10000) -> dict[str, Any]:
    return {
        "kind": "wait",
        "payload": {
            "mode": "for",
            "selector": {"id": landmark},
            "timeoutMs": timeout_ms,
            "pollBudgetMs": 1500,
        },
    }


def verify_body(tab: str, landmark: str) -> dict[str, Any]:
    """Unmeasured check after a pair: the tapped tab is selected and only its landmark is on screen."""
    other = next(lm for t, lm in PAIRS if t != tab)
    return {
        "steps": [
            wait_step(landmark, 5000),
            {
                "kind": "assert",
                "payload": {"kind": "selected", "selector": {"id": tab, "traits": ["button"]}},
            },
            {"kind": "assert", "payload": {"kind": "exists", "selector": {"id": landmark}}},
            {
                "kind": "assert",
                "payload": {"kind": "exists", "negate": True, "selector": {"id": other}},
            },
        ]
    }


def bundle(current: int, bundle_steps: int) -> tuple[list[dict[str, Any]], int]:
    """*bundle_steps* alternating tap/wait steps starting from the tab that is not *current*, and
    the index of the tab the last tap selects."""
    steps: list[dict[str, Any]] = []
    pair = 1 - current
    last_tab = current
    while len(steps) < bundle_steps:
        tab, landmark = PAIRS[pair]
        steps.append(tap_step(tab))
        last_tab = pair
        if len(steps) < bundle_steps:
            steps.append(wait_step(landmark))
        pair = 1 - pair
    return steps, last_tab


def verified_after(port: int, tab_index: int) -> bool:
    status, reply = http_json(port, "POST", "/scenario", verify_body(*PAIRS[tab_index]))
    results = reply.get("results", []) if isinstance(reply, dict) else []
    ok = status == 200 and len(results) == 4 and all(r.get("status") == "ok" for r in results)
    if not ok:
        log(f"verify failure after {PAIRS[tab_index][0]}: {reply!r}")
    return ok


def step_fields(results: list[dict[str, Any]]) -> dict[str, float]:
    fields: dict[str, float] = {}
    for idx, res in enumerate(results):
        for name, val in numeric_fields(res):
            fields[f"step{idx}.{name}"] = val
    return fields


def reset_body() -> dict[str, Any]:
    # The app may still be launching when `/health` goes ready (mode B alone has no baseline run
    # ahead of it), so the unmeasured reset first waits on-device for the tab bar.
    return {
        "steps": [
            {
                "kind": "wait",
                "payload": {
                    "mode": "for",
                    "selector": {"id": "stable"},
                    "timeoutMs": 30000,
                    "pollBudgetMs": 1500,
                },
            },
            tap_step("stable"),
            wait_step("stable.row.1"),
        ]
    }


def reset_ok(port: int, reset: dict[str, Any]) -> bool:
    """Runs the reset; False when the runner lacks `/scenario`, exits on any other failure."""
    status, reply = http_json(port, "POST", "/scenario", reset)
    if status == 404:
        return False
    if status != 200:
        raise SystemExit(f"POST /scenario answered {status} on the reset call")
    reset_results = reply.get("results", []) if isinstance(reply, dict) else []
    if len(reset_results) != 3 or any(
        not isinstance(r, dict) or r.get("status") != "ok" for r in reset_results
    ):
        raise SystemExit(f"/scenario reset call failed: {reply!r}")
    return True


def run_executor(
    port: int, iterations: int, bundle_steps: int = 2, verify: bool = False
) -> list[dict[str, Any]] | None:
    """Mode B. Each sample is one `POST /scenario` of *bundle_steps* steps cycling `tap tab` /
    `wait for landmark` over the two tabs, starting from the tab that is not showing."""
    reset = reset_body()
    if not reset_ok(port, reset):
        return None
    current = 1  # index into PAIRS of the tab showing
    samples: list[dict[str, Any]] = []
    failures: list[str] = []
    for it in range(iterations + 1):
        for _ in range(2 if bundle_steps <= 2 else 1):
            steps, last_tab = bundle(current, bundle_steps)
            t0 = time.perf_counter()
            status, reply = http_json(port, "POST", "/scenario", {"steps": steps})
            t1 = time.perf_counter()
            if status != 200:
                raise SystemExit(f"POST /scenario answered {status}: {reply!r}")
            results = reply.get("results", []) if isinstance(reply, dict) else []
            bad = [r for r in results if not isinstance(r, dict) or r.get("status") != "ok"]
            tab = PAIRS[last_tab][0]
            current = last_tab
            if bad or len(results) != len(steps):
                failures.append(f"iteration {it} tab {tab}: {reply!r}")
                log(f"step failure: {reply!r}")
                if len(failures) >= MAX_FAILURES:
                    samples_failures.extend(failures)
                    raise SystemExit(f"giving up after {len(failures)} failed calls")
                # Recover to a known screen so the run continues and the failure is counted.
                http_json(port, "POST", "/scenario", reset)
                current = 1
                continue
            verified = not verify or verified_after(port, last_tab)
            if not verified:
                failures.append(f"iteration {it} tab {tab}: verify failed")
            if it == 0:
                continue
            samples.append(
                {
                    "iteration": it,
                    "tab": tab,
                    "pair_ms": ms(t1 - t0),
                    "per_step_ms": ms(t1 - t0) / len(steps),
                    "steps": len(steps),
                    "verified": verified,
                    "fields": step_fields(results),
                }
            )
    if failures:
        log(f"{len(failures)} failures")
    for s_ in samples:
        s_["failures_in_run"] = len(failures)
    samples_failures.extend(failures)
    return samples


samples_failures: list[str] = []
MAX_FAILURES = 5


def run_host_check(port: int, pairs: int = 4) -> bool:
    """After the measured run: plain XCUITest element taps still switch tabs (no leaked touch)."""
    d = XcuitestDriver(port=port)
    for i in range(pairs):
        tab, landmark = PAIRS[i % 2]
        d.tap({"id": tab, "traits": ["button"]})
        if not wait_for_host(d, {"id": landmark}):
            log(f"host check: wait for {landmark} after a plain tap timed out")
            return False
    return True


def elements(port: int) -> list[dict[str, Any]]:
    status, reply = http_json(port, "GET", "/elements")
    if status != 200 or not isinstance(reply, dict):
        raise SystemExit(f"GET /elements answered {status}: {reply!r}")
    return list(reply.get("elements", []))


def handle_of(tree: list[dict[str, Any]], ident: str, trait: str | None = None) -> str | None:
    """The one handle whose identifier is *ident* (and carries *trait*), as the host resolves it."""
    found = [
        e["handle"]
        for e in tree
        if e.get("identifier") == ident and (trait is None or trait in e.get("traits", []))
    ]
    return found[0] if len(found) == 1 else None


def poll_elements(port: int, ident: str) -> tuple[bool, int]:
    """Poll `GET /elements` at the orchestrator's cadence until *ident* shows; (shown, reads)."""
    deadline = time.monotonic() + WAIT_TIMEOUT_S
    reads = 0
    while True:
        reads += 1
        if handle_of(elements(port), ident) is not None:
            return True, reads
        if time.monotonic() >= deadline:
            return False, reads
        time.sleep(POLL_S)


def tab_shows(port: int, tab_index: int) -> bool:
    """Unmeasured: the tab is selected, its landmark shows, and the other tab's does not."""
    tab, landmark = PAIRS[tab_index]
    other = PAIRS[1 - tab_index][1]
    ok, _ = poll_elements(port, landmark)
    tree = elements(port)
    selected = any(e.get("identifier") == tab and "selected" in e.get("traits", []) for e in tree)
    return ok and selected and handle_of(tree, other) is None


def run_handle(port: int, iterations: int, verify: bool) -> list[dict[str, Any]]:
    """Mode C: the host driver's own wire shape for `tap` then `wait for`, spelled out."""
    if not poll_elements(port, "stable")[0]:
        raise SystemExit("showcase tab bar never appeared")
    samples: list[dict[str, Any]] = []
    failures: list[str] = []
    current = 1
    handle = handle_of(elements(port), "stable", "button")
    http_json(port, "POST", "/tap", {"handle": handle})
    poll_elements(port, "stable.row.1")
    for it in range(iterations + 1):
        for _ in range(2):
            target = 1 - current
            tab, landmark = PAIRS[target]
            t0 = time.perf_counter()
            handle = handle_of(elements(port), tab, "button")
            if handle is None:
                failures.append(f"iteration {it}: tab {tab} did not resolve to one handle")
                continue
            t1 = time.perf_counter()
            status, reply = http_json(port, "POST", "/tap", {"handle": handle})
            t2 = time.perf_counter()
            shown, reads = poll_elements(port, landmark)
            t3 = time.perf_counter()
            current = target
            tapped = status == 200 and isinstance(reply, dict) and reply.get("status") == "ok"
            if not tapped or not shown:
                failures.append(f"iteration {it} tab {tab}: tap {status} {reply!r}, shown {shown}")
                log(failures[-1])
                if len(failures) >= MAX_FAILURES:
                    samples_failures.extend(failures)
                    raise SystemExit(f"giving up after {len(failures)} failures")
                continue
            verified = not verify or tab_shows(port, target)
            if not verified:
                failures.append(f"iteration {it} tab {tab}: verify failed")
                log(failures[-1])
            if it == 0:
                continue
            samples.append(
                {
                    "iteration": it,
                    "tab": tab,
                    "pair_ms": ms(t3 - t0),
                    "resolve_ms": ms(t1 - t0),
                    "tap_ms": ms(t2 - t1),
                    "wait_ms": ms(t3 - t2),
                    "elements_calls": 1 + reads,
                    "verified": verified,
                    "synthesis_id": reply.get("synthesisId"),
                }
            )
    samples_failures.extend(failures)
    for s_ in samples:
        s_["failures_in_run"] = len(failures)
    return samples


def run_refusal_and_typing_checks(port: int) -> dict[str, Any]:
    """Unmeasured, after the run: what a fast tap must still refuse, and that typing still lands.

    - on the Notices list, a row whose center is below the screen, and one whose center sits
      under the tab bar, are answered by `POST /isHittable` and then tapped by handle;
    - with the keyboard up, a tab-bar button it covers is asked the same;
    - the search field, focused by a handle tap, takes `POST /type`.
    """
    out: dict[str, Any] = {}
    # What the reachability check costs on its own: `POST /isHittable` runs the same check a tap
    # by handle runs before it synthesizes.
    visible = handle_of(elements(port), "search", "button")
    costs = []
    for _ in range(20):
        t0 = time.perf_counter()
        http_json(port, "POST", "/isHittable", {"handle": visible})
        costs.append(ms(time.perf_counter() - t0))
    out["isHittable_median_ms"] = round(statistics.median(costs), 1)
    http_json(port, "POST", "/tap", {"handle": handle_of(elements(port), "notice", "button")})
    poll_elements(port, "notice.row.1")
    tree = elements(port)
    screen = http_json(port, "GET", "/screen")[1]
    height = float(screen.get("height", 0)) if isinstance(screen, dict) else 0.0
    bar = next((e["frame"] for e in tree if "tabBar" in e.get("traits", [])), None)
    rows = [e for e in tree if str(e.get("identifier", "")).startswith("notice.row.")]

    def center_y(e: dict[str, Any]) -> float:
        return float(e["frame"][1] + e["frame"][3] / 2)

    picks = {
        "below_screen": [e for e in rows if center_y(e) > height],
        "under_tab_bar": [e for e in rows if bar and bar[1] <= center_y(e) <= height],
    }
    for name, found in picks.items():
        if not found:
            out[name] = "none in the tree"
            continue
        e = found[0]
        _, hittable = http_json(port, "POST", "/isHittable", {"handle": e["handle"]})
        _, tapped = http_json(port, "POST", "/tap", {"handle": e["handle"]})
        detail = handle_of(elements(port), "notice.detail.title") is not None
        out[name] = {
            "id": e["identifier"],
            "isHittable": (hittable or {}).get("status"),
            "tap": (tapped or {}).get("status"),
            "opened_detail": detail,
        }
        if detail:
            http_json(
                port, "POST", "/tap", {"handle": handle_of(elements(port), "notice", "button")}
            )
            poll_elements(port, "notice.row.1")
    http_json(port, "POST", "/tap", {"handle": handle_of(elements(port), "search", "button")})
    poll_elements(port, "search.field")
    field = handle_of(elements(port), "search.field")
    _, reply = http_json(port, "POST", "/tap", {"handle": field})
    out["field_tap"] = (reply or {}).get("status")
    # The keyboard comes up as the field takes focus; wait for it instead of sleeping.
    deadline = time.monotonic() + 5
    keyboard = False
    while time.monotonic() < deadline and not keyboard:
        keyboard = any("keyboard" in e.get("traits", []) for e in elements(port))
        if not keyboard:
            time.sleep(POLL_S)
    out["keyboard_up"] = keyboard
    _, reply = http_json(port, "POST", "/type", {"text": "fast tap"})
    out["type"] = (reply or {}).get("status")
    tree = elements(port)
    out["field_value"] = next(
        (e.get("value") for e in tree if e.get("identifier") == "search.field"), None
    )
    covered = handle_of(tree, "stable", "button")
    _, hittable = http_json(port, "POST", "/isHittable", {"handle": covered})
    out["tab_under_keyboard_isHittable"] = (hittable or {}).get("status")
    return out


# --- reporting --------------------------------------------------------------------------------


def stats(values: list[float]) -> tuple[float, float, float, float, float]:
    s = sorted(values)
    p90 = s[min(len(s) - 1, round(0.9 * (len(s) - 1)))]
    p99 = s[min(len(s) - 1, round(0.99 * (len(s) - 1)))]
    return statistics.median(s), p90, p99, s[0], s[-1]


def row(label: str, values: list[float]) -> str:
    med, p90, p99, lo, hi = stats(values)
    return f"| {label} | {med:.1f} | {p90:.1f} | {p99:.1f} | {lo:.1f} | {hi:.1f} |"


def report(
    baseline: list[dict[str, Any]] | None,
    executor: list[dict[str, Any]] | None,
    handle: list[dict[str, Any]] | None = None,
) -> str:
    head = (
        "| metric | median ms | p90 ms | p99 ms | min ms | max ms |\n|---|---:|---:|---:|---:|---:|"
    )
    out: list[str] = []
    if baseline:
        out += [f"### Baseline (host-driven, n={len(baseline)} pairs)", "", head]
        out += [
            row("tap+wait pair", [s["pair_ms"] for s in baseline]),
            row("tap", [s["tap_ms"] for s in baseline]),
            row("wait (50 ms poll)", [s["wait_ms"] for s in baseline]),
            row(
                "/elements round trips per pair (count)",
                [float(s["elements_calls"]) for s in baseline],
            ),
        ]
        for tab, _ in PAIRS:
            out.append(row(f"pair, tab={tab}", [s["pair_ms"] for s in baseline if s["tab"] == tab]))
        out.append("")
    if executor:
        out += [f"### Executor (one POST /scenario, n={len(executor)} pairs)", "", head]
        out.append(row("one POST /scenario (HTTP round trip)", [s["pair_ms"] for s in executor]))
        out.append(row("per step (round trip / steps)", [s["per_step_ms"] for s in executor]))
        out.append(
            f"\nfailures: {len(samples_failures)}; unverified samples: "
            f"{sum(1 for s in executor if not s.get('verified', True))}; steps per call: "
            f"{executor[0]['steps']}\n"
        )
        for tab, _ in PAIRS:
            # An even-tap bundle always ends on the same tab, leaving the other row empty.
            if by_tab := [s["pair_ms"] for s in executor if s["tab"] == tab]:
                out.append(row(f"pair, tab={tab}", by_tab))
        names = sorted({n for s in executor for n in s["fields"]})
        if names:
            out += [
                "",
                "Device-reported numeric fields (median per field per step index):",
                "",
                head,
            ]
            for n in names:
                vals = [s["fields"][n] for s in executor if n in s["fields"]]
                out.append(row(n, vals))
        out.append("")
    if handle:
        out += [
            f"### Handle path (GET /elements, POST /tap {{handle}}, poll, n={len(handle)} pairs)",
            "",
            head,
        ]
        out += [
            row("tap+wait pair", [s["pair_ms"] for s in handle]),
            row("resolve (GET /elements + host pick)", [s["resolve_ms"] for s in handle]),
            row("POST /tap {handle}", [s["tap_ms"] for s in handle]),
            row("wait (50 ms poll)", [s["wait_ms"] for s in handle]),
            row(
                "/elements round trips per pair (count)",
                [float(s["elements_calls"]) for s in handle],
            ),
        ]
        out.append(
            f"\nunverified samples: {sum(1 for s in handle if not s.get('verified', True))}; "
            f"replies with a synthesisId: {sum(1 for s in handle if s.get('synthesis_id'))}\n"
        )
    if baseline and executor:
        b = statistics.median(s["pair_ms"] for s in baseline)
        e = statistics.median(s["pair_ms"] for s in executor)
        out.append(
            f"Median pair: baseline {b:.1f} ms vs executor {e:.1f} ms ({b - e:+.1f} ms saved, {b / e:.2f}x)."
        )
    return "\n".join(out)


def parse_pairs(ap: argparse.ArgumentParser, flag: str, items: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in items:
        key, sep, value = item.partition("=")
        if not sep or not key:
            ap.error(f"{flag} expects KEY=VALUE, got {item!r}")
        out[key] = value
    return out


Samples = list[dict[str, Any]]


def one_launch(
    args: argparse.Namespace, modes: set[str], host_checks: list[Any]
) -> tuple[Samples | None, Samples | None, Samples | None]:
    """One runner launch: the selected modes, then the end-of-launch checks under `--verify`."""
    lb: Samples | None = None
    le: Samples | None = None
    lh: Samples | None = None
    with (
        tempfile.TemporaryDirectory(prefix="be0409-") as tmp,
        launched_runner(args, Path(tmp)) as port,
    ):
        if "baseline" in modes:
            log("running baseline")
            lb = run_baseline(port, args.iterations)
        if "executor" in modes:
            log("running executor")
            le = run_executor(port, args.iterations, args.bundle_steps, args.verify)
            if le is None:
                log("POST /scenario answered 404: this runner build lacks it; skipping mode B")
        if "handle" in modes:
            log("running handle path")
            lh = run_handle(port, args.iterations, args.verify)
        if args.verify:
            host_checks.append({"element_taps_switch_tabs": run_host_check(port)})
            host_checks.append(run_refusal_and_typing_checks(port))
    return lb, le, lh


def run_launches(
    args: argparse.Namespace,
) -> tuple[Samples | None, Samples | None, Samples | None, Samples, list[Any]]:
    """Runs the selected modes once per runner launch and pools the samples."""
    baseline: list[dict[str, Any]] | None = None
    executor: list[dict[str, Any]] | None = None
    handle: list[dict[str, Any]] | None = None
    per_launch: list[dict[str, Any]] = []
    host_checks: list[Any] = []
    modes = set(args.mode.replace("both", "baseline+executor").split("+"))
    runner_log = args.runner_log
    for launch in range(args.launches):
        if runner_log and args.launches > 1:
            args.runner_log = f"{runner_log}.{launch}"
        lb, le, lh = one_launch(args, modes, host_checks)
        for s_ in lb or []:
            s_["launch"] = launch
        for s_ in le or []:
            s_["launch"] = launch
        for s_ in lh or []:
            s_["launch"] = launch
        if lh is not None:
            handle = (handle or []) + lh
        if lb is not None:
            baseline = (baseline or []) + lb
        if le is not None:
            executor = (executor or []) + le
        per_launch.append(
            {
                "launch": launch,
                "baseline_median": statistics.median(s_["pair_ms"] for s_ in lb) if lb else None,
                "executor_median": statistics.median(s_["pair_ms"] for s_ in le) if le else None,
                "handle_median": statistics.median(s_["pair_ms"] for s_ in lh) if lh else None,
            }
        )

    return baseline, executor, handle, per_launch, host_checks


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--udid", required=True, help="leased Simulator UDID")
    ap.add_argument(
        "--device-set", required=True, help="simlock device set path (SIMLOCK_IOS_DEVICE_SET)"
    )
    ap.add_argument(
        "--mode",
        choices=["baseline", "executor", "handle", "both", "executor+handle"],
        default="both",
    )
    ap.add_argument("--tap-synthesis", choices=["public", "hid", "inApp"], default="public")
    ap.add_argument(
        "--omit-in-app-env",
        action="store_true",
        help="start an inApp runner without the channel's port and token (it must refuse to start)",
    )
    ap.add_argument("--iterations", type=int, default=20)
    ap.add_argument("--xctestrun", default=DEFAULT_XCTESTRUN)
    ap.add_argument("--app", default=DEFAULT_APP)
    ap.add_argument("--startup-timeout", type=float, default=180.0)
    ap.add_argument("--json", help="write raw samples to this path")
    ap.add_argument(
        "--runner-env",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="extra env for the runner process (repeatable), via the patched xctestrun",
    )
    ap.add_argument("--runner-log", help="keep the runner's xcodebuild log at this path")
    ap.add_argument(
        "--app-env",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="extra launch env for the app under test (repeatable)",
    )
    ap.add_argument(
        "--bundle-steps",
        type=int,
        default=2,
        help="steps per POST /scenario in mode B (tap/wait alternating; 20 = a 10-pair bundle)",
    )
    ap.add_argument(
        "--verify",
        action="store_true",
        help="after every mode-B call, assert (unmeasured) that the right tab is selected and only "
        "its landmark shows, then check plain XCUITest taps still work at the end",
    )
    ap.add_argument(
        "--launches",
        type=int,
        default=1,
        help="repeat the whole run over this many runner launches",
    )
    args = ap.parse_args()
    args.app_env = parse_pairs(ap, "--app-env", args.app_env)
    args.runner_env = parse_pairs(ap, "--runner-env", args.runner_env)
    baseline, executor, handle, per_launch, host_checks = run_launches(args)
    print(report(baseline, executor, handle))
    if args.launches > 1:
        print("\nPer launch medians: " + json.dumps(per_launch))
    if host_checks:
        print(f"End-of-launch checks: {json.dumps(host_checks)}")
    if args.json:
        Path(args.json).write_text(
            json.dumps(
                {
                    "baseline": baseline,
                    "executor": executor,
                    "handle": handle,
                    "tap_synthesis": args.tap_synthesis,
                    "failures": samples_failures,
                    "per_launch": per_launch,
                    "host_checks": host_checks,
                    "runner_env": args.runner_env,
                    "app_env": args.app_env,
                },
                indent=2,
            )
        )
        log(f"raw samples -> {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
