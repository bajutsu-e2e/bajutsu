#!/usr/bin/env python3
"""Repeat one scenario and report step latency with confidence intervals (BE-0538).

Step-latency work needs more than three runs per side: a modest real gain hides inside the noise of
a device. This script repeats ``bajutsu run --trace-driver`` on one scenario, optionally alternating
two *variants* so both see the same device drift, then reports the median of every step, driver
call, and transport round trip with a 95 percent bootstrap confidence interval.

Diagnostic only, like ``--trace-driver`` itself: it reads ``manifest.json`` and ``driver_trace.json``
as the run writes them and never touches a verdict. Nothing here sits on the ``run`` / CI path, and
no model is involved. The bootstrap uses a fixed seed, so the same samples always give the same
report.

Usage::

    make step-bench ARGS="--config demos/showcase/showcase.config.yaml \\
        --scenario demos/showcase/scenarios/controls.yaml --target showcase-compose"
    make step-bench ARGS="... --variant base= --variant traverse=BAJUTSU_ADB_TREE_READ=traverse"
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import random
import re
import shlex
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_RUNS = 30
DEFAULT_WARMUP = 3
BOOTSTRAP_RESAMPLES = 2000
BOOTSTRAP_SEED = 538  # fixed, so one set of samples always yields one report
_ENV_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
# The run command when a variant does not replace it.
DEFAULT_CMD = (sys.executable, "-m", "bajutsu")


class SpecError(ValueError):
    """A variant spec or argument that cannot run; reported before any device time is spent."""


# --------------------------------------------------------------------------- variants (unit 2)


@dataclass(frozen=True)
class Variant:
    """One named way of running ``bajutsu``: extra environment, extra arguments, or another command."""

    name: str
    env: Mapping[str, str] = field(default_factory=dict)
    args: tuple[str, ...] = ()
    cmd: tuple[str, ...] | None = None


def parse_variant(text: str) -> Variant:
    """Parse ``NAME`` or ``NAME=KEY=VALUE,KEY=VALUE``.

    ``args`` and ``cmd`` carry extra ``bajutsu run`` arguments and a replacement command (shell
    quoting applies); every other key becomes an environment variable. A pair splits at its first
    ``=``, so a value may hold ``=`` but not a comma.

    Raises:
        SpecError: the name is empty, a pair has no ``=``, a key repeats or is not a valid
            environment name, or ``cmd`` is empty.
    """
    name, _, spec = text.partition("=")
    if not name.strip():
        raise SpecError(f"variant {text!r}: the name before the first '=' is empty")
    name = name.strip()
    env: dict[str, str] = {}
    args: tuple[str, ...] = ()
    cmd: tuple[str, ...] | None = None
    seen: set[str] = set()
    for pair in spec.split(",") if spec else []:
        key, eq, value = pair.partition("=")
        if not eq:
            raise SpecError(
                f"variant {name!r}: {pair!r} is not KEY=VALUE (a value cannot contain a comma)"
            )
        if key in seen:
            raise SpecError(f"variant {name!r}: key {key!r} is given twice")
        seen.add(key)
        if key == "args":
            args = tuple(shlex.split(value))
        elif key == "cmd":
            cmd = tuple(shlex.split(value))
            if not cmd:
                raise SpecError(f"variant {name!r}: cmd is empty")
        elif _ENV_KEY.match(key):
            env[key] = value
        else:
            raise SpecError(f"variant {name!r}: {key!r} is not a valid environment variable name")
    return Variant(name=name, env=env, args=args, cmd=cmd)


def parse_variants(texts: Sequence[str]) -> list[Variant]:
    """Parse every spec up front. No ``--variant`` means one variant named ``base``."""
    variants = [parse_variant(t) for t in texts] or [Variant(name="base")]
    names = [v.name for v in variants]
    if len(set(names)) != len(names):
        raise SpecError(f"variant names must be unique, got {names}")
    return variants


# ------------------------------------------------------------------------- collection (unit 3)


@dataclass
class Sample:
    """What one repetition measured. Each dict maps a metric key to one value for this repetition."""

    steps: dict[str, float] = field(default_factory=dict)
    drivers: dict[str, float] = field(default_factory=dict)
    trips: dict[str, float] = field(default_factory=dict)
    transports: dict[str, float] = field(default_factory=dict)
    subprocesses: dict[str, float] = field(default_factory=dict)
    devices: set[str] = field(default_factory=set)
    ok: bool = True
    partial: bool = False  # the scenario stopped, and its passing steps were kept anyway


def _num(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _step_key(scenario: str, index: object, action: object) -> str:
    """The key a step is known by in both files: the manifest's index and action, formatted the way
    the trace's ``traced_step`` formats its own (``03:tap``), under the scenario's name."""
    idx = index if isinstance(index, int) and not isinstance(index, bool) else 0
    return f"{scenario} · {idx:02d}:{action}"


def _final_attempt(doc: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The records of the last crash-recovery attempt alone: earlier attempts are not what a user waits on."""
    records = [r for r in doc.get("records", []) if isinstance(r, Mapping)]
    last = max((a for r in records if isinstance(a := r.get("attempt"), int)), default=1)
    return [r for r in records if r.get("attempt", 1) == last]


def _collect_trace(scenario: str, doc: Mapping[str, Any], sample: Sample) -> None:
    """Fold one ``driver_trace.json`` into ``sample``: time and round trips per driver call, time per transport."""
    records = _final_attempt(doc)
    transports = [r for r in records if r.get("category") == "transport"]
    for rec in records:
        step, name = rec.get("step"), rec.get("name")
        elapsed = _num(rec.get("elapsed_s"))
        if not isinstance(step, str) or not isinstance(name, str) or elapsed is None:
            continue
        key_step = f"{scenario} · {step}"
        if rec.get("category") == "driver":
            key = f"{key_step} {name}"
            sample.drivers[key] = sample.drivers.get(key, 0.0) + elapsed
            start = _num(rec.get("started_at"))
            if start is not None:
                # A round trip belongs to the call whose time window it starts inside.
                n = sum(
                    1
                    for t in transports
                    if t.get("step") == step
                    and (ts := _num(t.get("started_at"))) is not None
                    and start <= ts <= start + elapsed
                )
                sample.trips[key] = sample.trips.get(key, 0.0) + n
        elif rec.get("category") == "transport":
            key = f"{key_step} {name}"
            sample.transports[key] = sample.transports.get(key, 0.0) + elapsed
        elif rec.get("category") == "subprocess":
            # An adb call outside a resident channel: its time sits inside the enclosing driver
            # call, so without its own row a shift in the driver figure has no visible cause.
            key = f"{key_step} {name}"
            sample.subprocesses[key] = sample.subprocesses.get(key, 0.0) + elapsed


def collect(run_dir: Path, *, keep_partial: bool = False) -> Sample:
    """Read one repetition's run directory (the folder holding ``manifest.json``).

    A repetition whose scenario did not pass reports ``ok=False`` and contributes no steps, unless
    ``keep_partial`` keeps the steps that passed; the sample is then flagged ``partial``.
    """
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    sample = Sample()
    scenarios = list(manifest.get("scenarios", []))
    names = [str(s.get("scenario", "")) for s in scenarios]
    for scen in scenarios:
        # One scenario file can yield several runs (`runsOn` conditions, a `--browsers` matrix). The
        # sid keeps their keys apart instead of letting them overwrite and sum into one.
        name = str(scen.get("scenario", ""))
        if names.count(name) > 1:
            name = f"{name} [{scen.get('sid', '')}]"
        scen_ok = bool(scen.get("ok"))
        sample.ok = sample.ok and scen_ok
        if not scen_ok and not keep_partial:
            continue
        if not scen_ok:
            sample.partial = True
        if device := scen.get("device_name"):
            sample.devices.add(f"{device} ({scen.get('device_runtime', '')})".strip())
        for step in scen.get("steps", []):
            dur = _num(step.get("duration_s"))
            if dur is None or not step.get("ok"):
                continue
            sample.steps[_step_key(name, step.get("index"), step.get("action"))] = dur
        trace = run_dir / str(scen.get("sid", "")) / "driver_trace.json"
        if trace.is_file():
            _collect_trace(name, json.loads(trace.read_text(encoding="utf-8")), sample)
    return sample


# ------------------------------------------------------------------------- statistics (unit 4)


def percentile(values: Sequence[float], q: float) -> float:
    """The ``q`` quantile (0..1) of ``values`` by linear interpolation; ``values`` must be non-empty."""
    xs = sorted(values)
    pos = q * (len(xs) - 1)
    lo, hi = math.floor(pos), math.ceil(pos)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def median(values: Sequence[float]) -> float:
    return percentile(values, 0.5)


def _rng() -> random.Random:
    return random.Random(BOOTSTRAP_SEED)  # noqa: S311 — a seeded resampler, not cryptography


def _bootstrap_medians(values: Sequence[float], rng: random.Random) -> list[float]:
    n = len(values)
    return [
        median([values[rng.randrange(n)] for _ in range(n)]) for _ in range(BOOTSTRAP_RESAMPLES)
    ]


@dataclass(frozen=True)
class Stat:
    n: int
    p50: float
    p90: float
    low: float
    high: float
    ci_low: float
    ci_high: float


def summarize(values: Sequence[float]) -> Stat:
    """The five figures of one series. Same values, same interval: the bootstrap seed is fixed."""
    boots = _bootstrap_medians(values, _rng())
    return Stat(
        n=len(values),
        p50=median(values),
        p90=percentile(values, 0.9),
        low=min(values),
        high=max(values),
        ci_low=percentile(boots, 0.025),
        ci_high=percentile(boots, 0.975),
    )


@dataclass(frozen=True)
class Ratio:
    ratio: float
    ci_low: float
    ci_high: float

    @property
    def within_noise(self) -> bool:
        return self.ci_low <= 1.0 <= self.ci_high


def compare(base: Sequence[float], other: Sequence[float]) -> Ratio | None:
    """Median of ``other`` over median of ``base``, each side resampled on its own.

    Returns ``None`` when the base median is zero, where a ratio means nothing.
    """
    if median(base) == 0:
        return None
    rng = _rng()
    a, b = _bootstrap_medians(base, rng), _bootstrap_medians(other, rng)
    ratios = [y / x for x, y in zip(a, b, strict=True) if x != 0]
    if not ratios:
        return None
    return Ratio(median(other) / median(base), percentile(ratios, 0.025), percentile(ratios, 0.975))


_SECTIONS: tuple[tuple[str, str], ...] = (
    ("steps", "Step duration (s)"),
    ("drivers", "Driver call (s)"),
    ("trips", "Round trips per driver call"),
    ("transports", "Transport round trip (s)"),
    ("subprocesses", "Subprocess call (s)"),
)


def series(samples: Iterable[Sample], section: str) -> dict[str, list[float]]:
    """Group one metric section's values by key across repetitions."""
    out: dict[str, list[float]] = defaultdict(list)
    for s in samples:
        for key, value in getattr(s, section).items():
            out[key].append(value)
    return dict(out)


# --------------------------------------------------------------------------- report (unit 5)


def _git_commit(where: Path) -> str:
    try:
        done = subprocess.run(
            ["git", "-C", str(where), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return done.stdout.strip() or "unknown"


def variant_commit(variant: Variant, repo: Path) -> str:
    """The commit of the ``bajutsu`` a variant ran: this checkout, or the one its ``cmd`` points into."""
    if variant.cmd is None:
        return _git_commit(repo)
    for token in variant.cmd:
        path = Path(token).expanduser()
        if path.exists():
            return _git_commit(path if path.is_dir() else path.parent)
    return "unknown"


def conditions(
    variants: Sequence[Variant], samples: Mapping[str, list[Sample]], scenario: Path, repo: Path
) -> dict[str, Any]:
    """What a reader needs to judge whether two reports are comparable."""
    return {
        "scenarioSha256": hashlib.sha256(scenario.read_bytes()).hexdigest(),
        "scenario": str(scenario),
        "host": {"platform": platform.platform(), "machine": platform.machine()},
        "variants": {
            v.name: {
                "commit": variant_commit(v, repo),
                "devices": sorted({d for s in samples[v.name] for d in s.devices}),
                "env": dict(v.env),
                "args": list(v.args),
                "cmd": list(v.cmd) if v.cmd else None,
            }
            for v in variants
        },
    }


def build_report(
    variants: Sequence[Variant], samples: Mapping[str, list[Sample]], cond: Mapping[str, Any]
) -> dict[str, Any]:
    """The full report document: every sample, every statistic, and the comparison of two variants."""
    out: dict[str, Any] = {"conditions": cond, "variants": {}, "comparison": {}}
    for v in variants:
        counted = [s for s in samples[v.name] if s.ok or s.partial]
        section_stats: dict[str, Any] = {}
        for section, _title in _SECTIONS:
            groups = series(counted, section)
            section_stats[section] = {
                key: {"samples": vals, **summarize(vals).__dict__}
                for key, vals in sorted(groups.items())
            }
        out["variants"][v.name] = {
            "repetitions": len(samples[v.name]),
            "passed": sum(1 for s in samples[v.name] if s.ok),
            "partial": sum(1 for s in samples[v.name] if s.partial),
            "sections": section_stats,
        }
    if len(variants) == 2:
        a, b = variants
        for section, _title in _SECTIONS:
            ga = series([s for s in samples[a.name] if s.ok or s.partial], section)
            gb = series([s for s in samples[b.name] if s.ok or s.partial], section)
            rows: dict[str, Any] = {}
            for key in sorted(ga.keys() & gb.keys()):
                if (r := compare(ga[key], gb[key])) is not None:
                    rows[key] = {**r.__dict__, "withinNoise": r.within_noise}
            out["comparison"][section] = rows
    return out


def _fmt(x: float) -> str:
    return f"{x:.3f}"


def render_markdown(report: Mapping[str, Any]) -> str:
    """``bench.md``: the conditions, one table per variant and section, and the comparison."""
    cond = report["conditions"]
    lines = ["# Step latency benchmark", ""]
    lines += [f"- Scenario: `{cond['scenario']}` (sha256 `{cond['scenarioSha256'][:12]}`)"]
    lines += [f"- Host: {cond['host']['platform']} ({cond['host']['machine']})"]
    for name, info in cond["variants"].items():
        lines += [
            f"- Variant `{name}`: commit `{info['commit']}`, devices {', '.join(info['devices']) or 'unknown'}"
        ]
    lines.append("")
    for name, data in report["variants"].items():
        lines += [
            f"## Variant `{name}`",
            "",
            f"{data['repetitions']} repetitions, {data['passed']} passed, {data['partial']} kept partial.",
            "",
        ]
        for section, title in _SECTIONS:
            rows = data["sections"][section]
            if not rows:
                continue
            lines += [
                f"### {title}",
                "",
                "| key | n | p50 | p90 | low | high | ci95 |",
                "|---|---|---|---|---|---|---|",
            ]
            for key, st in rows.items():
                lines.append(
                    f"| {key} | {st['n']} | {_fmt(st['p50'])} | {_fmt(st['p90'])} | {_fmt(st['low'])} | {_fmt(st['high'])} | {_fmt(st['ci_low'])}–{_fmt(st['ci_high'])} |"
                )
            lines.append("")
    if report["comparison"]:
        names = list(report["variants"])
        lines += [f"## Comparison: `{names[1]}` over `{names[0]}` (ratio of medians)", ""]
        for section, title in _SECTIONS:
            rows = report["comparison"].get(section, {})
            if not rows:
                continue
            lines += [f"### {title}", "", "| key | ratio | ci95 | verdict |", "|---|---|---|---|"]
            for key, r in rows.items():
                verdict = (
                    "within the noise"
                    if r["withinNoise"]
                    else ("slower" if r["ratio"] > 1 else "faster")
                )
                lines.append(
                    f"| {key} | {r['ratio']:.3f} | {r['ci_low']:.3f}–{r['ci_high']:.3f} | {verdict} |"
                )
            lines.append("")
    return "\n".join(lines) + "\n"


def write_report(out: Path, report: Mapping[str, Any]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "bench.json").write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    (out / "bench.md").write_text(render_markdown(report), encoding="utf-8")


# ----------------------------------------------------------------------------- loop (unit 1)


@dataclass(frozen=True)
class Args:
    config: str
    scenario: Path
    target: str
    runs: int
    warmup: int
    variants: tuple[Variant, ...]
    keep_partial: bool
    out: Path


def run_command(variant: Variant, args: Args, runs_dir: Path) -> list[str]:
    """The argv of one repetition: ``bajutsu run`` on the scenario, traced, into its own run tree."""
    cmd = [
        *(variant.cmd or DEFAULT_CMD),
        "run",
        "--config",
        args.config,
        "--scenario",
        str(args.scenario),
    ]
    if args.target:
        cmd += ["--target", args.target]
    return [*cmd, "--trace-driver", "--runs-dir", str(runs_dir), *variant.args]


def schedule(
    variants: Sequence[Variant], runs: int, warmup: int
) -> list[tuple[Variant, int, bool]]:
    """The fixed order of repetitions: warm-ups first, then variants round-robin.

    Returns ``(variant, repetition index, is_warmup)``. Alternating (not blocking) is what lets two
    variants share the same device drift.
    """
    plan = [(v, i, True) for v in variants for i in range(warmup)]
    plan += [(v, i, False) for i in range(runs) for v in variants]
    return plan


def find_run_dir(runs_dir: Path) -> Path | None:
    """The one run folder (the one holding ``manifest.json``) a repetition wrote under ``runs_dir``."""
    found = sorted(p.parent for p in runs_dir.glob("*/manifest.json"))
    return found[-1] if found else None


Runner = Callable[[list[str], Mapping[str, str]], int]


def _subprocess_runner(cmd: list[str], env: Mapping[str, str]) -> int:
    return subprocess.run(cmd, env={**os.environ, **env}, check=False).returncode


def execute(args: Args, runner: Runner = _subprocess_runner) -> dict[str, list[Sample]]:
    """Run the whole schedule and return the measured (non-warm-up) samples per variant.

    A repetition that exits non-zero but still wrote a manifest is collected as a failed one; one
    that wrote nothing counts as failed with no steps. The loop never aborts on a bad repetition.
    """
    samples: dict[str, list[Sample]] = {v.name: [] for v in args.variants}
    for variant, i, warm in schedule(args.variants, args.runs, args.warmup):
        label = f"{variant.name}-{'warmup' if warm else 'run'}{i:03d}"
        runs_dir = args.out / "runs" / label
        runs_dir.mkdir(parents=True, exist_ok=True)
        started = time.monotonic()
        code = runner(run_command(variant, args, runs_dir), variant.env)
        run_dir = find_run_dir(runs_dir)
        sample = collect(run_dir, keep_partial=args.keep_partial) if run_dir else Sample(ok=False)
        if code != 0:
            sample.ok = False
        print(f"{label}: exit {code}, {time.monotonic() - started:.1f}s", file=sys.stderr)
        if not warm:
            samples[variant.name].append(sample)
    return samples


def parse_args(argv: Sequence[str] | None = None) -> Args:
    p = argparse.ArgumentParser(
        description="Repeat one scenario and report step latency with confidence intervals (BE-0538)."
    )
    p.add_argument("--config", required=True, help="the config file `bajutsu run` takes")
    p.add_argument("--scenario", required=True, type=Path, help="the scenario file to repeat")
    p.add_argument("--target", default="", help="the target to run on (default: the config's)")
    p.add_argument(
        "--runs", type=int, default=DEFAULT_RUNS, help="measured repetitions per variant"
    )
    p.add_argument(
        "--warmup",
        type=int,
        default=DEFAULT_WARMUP,
        help="warm-up repetitions per variant, left out of the result",
    )
    p.add_argument(
        "--variant",
        action="append",
        default=[],
        metavar="NAME=SPEC",
        help="a named variant, KEY=VALUE pairs joined by commas; args= and cmd= are reserved",
    )
    p.add_argument(
        "--keep-partial", action="store_true", help="keep the passing steps of a stopped repetition"
    )
    p.add_argument(
        "--out", type=Path, default=None, help="output directory (default: runs/bench/<timestamp>)"
    )
    ns = p.parse_args(argv)
    if ns.runs < 1 or ns.warmup < 0:
        p.error("--runs must be at least 1 and --warmup at least 0")
    if not ns.scenario.is_file():
        p.error(f"--scenario {ns.scenario} is not a file")
    try:
        variants = parse_variants(ns.variant)
    except SpecError as exc:
        p.error(str(exc))
    out = ns.out or Path("runs/bench") / time.strftime("%Y%m%d-%H%M%S")
    return Args(
        ns.config, ns.scenario, ns.target, ns.runs, ns.warmup, tuple(variants), ns.keep_partial, out
    )


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    samples = execute(args)
    repo = Path(__file__).resolve().parent.parent
    report = build_report(
        args.variants, samples, conditions(args.variants, samples, args.scenario, repo)
    )
    write_report(args.out, report)
    print(f"wrote {args.out / 'bench.md'}", file=sys.stderr)
    if not any(s.ok or s.partial for runs in samples.values() for s in runs):
        print("no repetition produced a usable sample; the report is empty", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
