"""BE-0409 PoC harness: host-driven tap+wait versus the on-device `POST /scenario` executor.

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

Usage (from the repository root):

  uv run python roadmaps/BE-0409-step-latency-ios-device-executor/misc/poc/bench_scenario.py \\
      --udid 3E9C1747-678C-433F-B46F-4146EF94D342 \\
      --device-set /Users/akiramatsuda/.simlock/devices/ios \\
      --mode both --iterations 20 --json /tmp/be0409-samples.json

`--runner-env KEY=VALUE` (repeatable) reaches the runner process through the patched xctestrun,
e.g. the private-API tap experiments in `BajutsuKit/Runner/Sources/QuiescenceBypassImpl.m`
(`BAJUTSU_POC_TRACE_QUIESCENCE=1`, `BAJUTSU_POC_SKIP_QUIESCENCE=1`, `BAJUTSU_POC_TAP=eventpath`);
`--runner-log PATH` keeps the runner log, whose `bajutsu poc:` lines time each tap's phases.

`--xctestrun` and `--app` default to the in-tree build products (`BajutsuKit/Runner/build/dd/...`,
`demos/showcase/ios/swiftui/build/dd/...`). A runner without the PoC answers `/scenario` with 404;
mode B is then skipped with a clear message. Only simlock is used for device commands; never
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

from bajutsu.common.drivers import base
from bajutsu.common.drivers.xcuitest import XcuitestDriver
from bajutsu.common.platform_lifecycle.environments.xcuitest._functions import (
    _allocate_port,
    _forwarded_launch,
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
    forwarded = {
        "BAJUTSU_RUNNER_PORT": str(port),
        "BAJUTSU_BUNDLE_ID": BUNDLE_ID,
        **_forwarded_launch({"SHOWCASE_UITEST": "1"}, []),
        # Experiment switches for the runner process itself (e.g. BAJUTSU_POC_SKIP_QUIESCENCE=1).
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
        while True:
            if proc.poll() is not None:
                tail = log_path.read_text(errors="replace")[-3000:]
                raise SystemExit(f"xcodebuild exited ({proc.returncode}) before /health:\n{tail}")
            try:
                status, body = http_json(port, "GET", "/health", timeout=2.0)
                if status == 200 and "ready" in json.dumps(body):
                    break
            except (OSError, http.client.HTTPException):
                pass
            if time.monotonic() > deadline:
                tail = log_path.read_text(errors="replace")[-3000:]
                raise SystemExit(f"runner /health not ready in {args.startup_timeout}s:\n{tail}")
            time.sleep(0.5)
        log(f"runner ready on port {port} after {time.monotonic() - t0:.1f}s")
        yield port
    finally:
        _terminate_process_group(proc)
        log(f"runner log -> {log_path}" + ("" if args.runner_log else " (deleted with the temp dir)"))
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


def run_executor(port: int, iterations: int) -> list[dict[str, Any]] | None:
    # The app may still be launching when `/health` goes ready (mode B alone has no baseline run
    # ahead of it), so the unmeasured reset first waits on-device for the tab bar.
    reset = scenario_body("stable", "stable.row.1")
    reset["steps"].insert(
        0,
        {
            "kind": "wait",
            "payload": {
                "mode": "for",
                "selector": {"id": "stable"},
                "timeoutMs": 30000,
                "pollBudgetMs": 1500,
            },
        },
    )
    status, reply = http_json(port, "POST", "/scenario", reset)
    if status == 404:
        return None
    if status != 200:
        raise SystemExit(f"POST /scenario answered {status} on the reset call")
    reset_results = reply.get("results", []) if isinstance(reply, dict) else []
    if len(reset_results) != 3 or any(
        not isinstance(r, dict) or r.get("status") != "ok" for r in reset_results
    ):
        raise SystemExit(f"/scenario reset call failed: {reply!r}")
    samples: list[dict[str, Any]] = []
    for it in range(iterations + 1):
        for tab, landmark in PAIRS:
            t0 = time.perf_counter()
            status, reply = http_json(port, "POST", "/scenario", scenario_body(tab, landmark))
            t1 = time.perf_counter()
            if status != 200:
                raise SystemExit(f"POST /scenario answered {status}: {reply!r}")
            results = reply.get("results", []) if isinstance(reply, dict) else []
            bad = [r for r in results if not isinstance(r, dict) or r.get("status") != "ok"]
            if bad or len(results) != 2:
                raise SystemExit(f"/scenario step failed on {tab}: {reply!r}")
            if it == 0:
                continue
            fields: dict[str, float] = {}
            for idx, res in enumerate(results):
                for name, val in numeric_fields(res):
                    fields[f"step{idx}.{name}"] = val
            samples.append({"iteration": it, "tab": tab, "pair_ms": ms(t1 - t0), "fields": fields})
    return samples


# --- reporting --------------------------------------------------------------------------------


def stats(values: list[float]) -> tuple[float, float, float, float]:
    s = sorted(values)
    p90 = s[min(len(s) - 1, round(0.9 * (len(s) - 1)))]
    return statistics.median(s), p90, s[0], s[-1]


def row(label: str, values: list[float]) -> str:
    med, p90, lo, hi = stats(values)
    return f"| {label} | {med:.1f} | {p90:.1f} | {lo:.1f} | {hi:.1f} |"


def report(baseline: list[dict[str, Any]] | None, executor: list[dict[str, Any]] | None) -> str:
    head = "| metric | median ms | p90 ms | min ms | max ms |\n|---|---:|---:|---:|---:|"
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
        out.append(row("tap+wait pair (HTTP round trip)", [s["pair_ms"] for s in executor]))
        for tab, _ in PAIRS:
            out.append(row(f"pair, tab={tab}", [s["pair_ms"] for s in executor if s["tab"] == tab]))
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
    if baseline and executor:
        b = statistics.median(s["pair_ms"] for s in baseline)
        e = statistics.median(s["pair_ms"] for s in executor)
        out.append(
            f"Median pair: baseline {b:.1f} ms vs executor {e:.1f} ms ({b - e:+.1f} ms saved, {b / e:.2f}x)."
        )
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--udid", required=True, help="leased Simulator UDID")
    ap.add_argument(
        "--device-set", required=True, help="simlock device set path (SIMLOCK_IOS_DEVICE_SET)"
    )
    ap.add_argument("--mode", choices=["baseline", "executor", "both"], default="both")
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
    args = ap.parse_args()
    runner_env: dict[str, str] = {}
    for item in args.runner_env:
        key, sep, value = item.partition("=")
        if not sep or not key:
            ap.error(f"--runner-env expects KEY=VALUE, got {item!r}")
        runner_env[key] = value
    args.runner_env = runner_env

    baseline: list[dict[str, Any]] | None = None
    executor: list[dict[str, Any]] | None = None
    with (
        tempfile.TemporaryDirectory(prefix="be0409-poc-") as tmp,
        launched_runner(args, Path(tmp)) as port,
    ):
        if args.mode in ("baseline", "both"):
            log("running baseline")
            baseline = run_baseline(port, args.iterations)
        if args.mode in ("executor", "both"):
            log("running executor")
            executor = run_executor(port, args.iterations)
            if executor is None:
                log("POST /scenario answered 404: this runner build lacks the PoC; skipping mode B")

    print(report(baseline, executor))
    if args.json:
        Path(args.json).write_text(
            json.dumps({"baseline": baseline, "executor": executor}, indent=2)
        )
        log(f"raw samples -> {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
