"""Tests for scripts/step_bench.py — the repeatable step-latency benchmark (BE-0538).

Fixture manifests and traces stand in for a device, so the collection and the statistics run inside
the gate; the repetition loop is exercised with a stub runner instead of a real `bajutsu run`.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

import pytest

from scripts import step_bench as sb


def _write_run(
    root: Path,
    *,
    ok: bool = True,
    tap: float = 1.0,
    attempts: tuple[int, ...] = (1,),
) -> Path:
    run = root / "20260101-000000"
    (run / "00-s").mkdir(parents=True)
    steps = [
        {"index": 0, "action": "tap", "ok": True, "duration_s": tap},
        {"index": 1, "action": "scroll", "ok": ok, "duration_s": 5.0},
    ]
    (run / "manifest.json").write_text(
        json.dumps(
            {
                "scenarios": [
                    {
                        "scenario": "s",
                        "ok": ok,
                        "sid": "00-s",
                        "device_name": "pixel",
                        "device_runtime": "Android 14",
                        "steps": steps,
                    }
                ]
            }
        )
    )
    records = []
    for att in attempts:
        records += [
            {
                "category": "driver",
                "step": "00:tap",
                "name": "tap",
                "started_at": 10.0,
                "elapsed_s": 0.5 * att,
                "attempt": att,
            },
            {
                "category": "transport",
                "step": "00:tap",
                "name": "POST /tap",
                "started_at": 10.1,
                "elapsed_s": 0.2,
                "attempt": att,
            },
            {
                "category": "transport",
                "step": "00:tap",
                "name": "GET /source",
                "started_at": 99.0,
                "elapsed_s": 0.3,
                "attempt": att,
            },
        ]
    (run / "00-s" / "driver_trace.json").write_text(
        json.dumps({"scenario": "s", "steps": [], "records": records})
    )
    return run


def test_parse_variant_env_args_and_cmd() -> None:
    v = sb.parse_variant("fast=A=1,B=x=y,args=--foo 'a b',cmd=uv run bajutsu")
    assert v.name == "fast"
    assert v.env == {"A": "1", "B": "x=y"}
    assert v.args == ("--foo", "a b")
    assert v.cmd == ("uv", "run", "bajutsu")


@pytest.mark.parametrize(
    "bad",
    ["=A=1", "v=A", "v=A=1,A=2", "v=1BAD=x", "v=A=1,2", "v=cmd="],
)
def test_parse_variant_rejects_bad_specs(bad: str) -> None:
    with pytest.raises(sb.SpecError):
        sb.parse_variant(bad)


def test_default_variant_and_duplicate_names() -> None:
    assert [v.name for v in sb.parse_variants([])] == ["base"]
    assert sb.parse_variants(["a"])[0].env == {}
    with pytest.raises(sb.SpecError):
        sb.parse_variants(["a=X=1", "a=X=2"])


def test_collect_reads_steps_driver_and_transport(tmp_path: Path) -> None:
    s = sb.collect(_write_run(tmp_path, tap=1.5))
    assert s.ok and not s.partial
    assert s.steps == {"s · 00:tap": 1.5, "s · 01:scroll": 5.0}
    assert s.drivers == {"s · 00:tap tap": 0.5}
    # Only the round trip that starts inside the driver call's window counts.
    assert s.trips == {"s · 00:tap tap": 1.0}
    assert s.transports["s · 00:tap POST /tap"] == 0.2
    assert s.devices == {"pixel (Android 14)"}


def test_collect_reads_final_attempt_only(tmp_path: Path) -> None:
    s = sb.collect(_write_run(tmp_path, attempts=(1, 2)))
    assert s.drivers == {"s · 00:tap tap": 1.0}


def test_failed_repetition_is_excluded_unless_keep_partial(tmp_path: Path) -> None:
    run = _write_run(tmp_path, ok=False)
    dropped = sb.collect(run)
    assert not dropped.ok and dropped.steps == {}
    kept = sb.collect(run, keep_partial=True)
    assert kept.partial and kept.steps == {"s · 00:tap": 1.0}


def test_percentile_and_median() -> None:
    assert sb.median([1, 2, 3, 4]) == 2.5
    assert sb.percentile([1, 2, 3, 4, 5], 0.9) == pytest.approx(4.6)
    assert sb.percentile([7], 0.9) == 7


def test_summarize_is_deterministic_and_brackets_the_median() -> None:
    xs = [1.0, 1.1, 0.9, 1.2, 1.05, 0.95, 1.3, 1.0]
    a, b = sb.summarize(xs), sb.summarize(xs)
    assert a == b
    assert a.n == 8 and a.low == 0.9 and a.high == 1.3
    assert a.ci_low <= a.p50 <= a.ci_high


def test_summarize_single_sample_has_a_degenerate_interval() -> None:
    st = sb.summarize([2.0])
    assert st.ci_low == st.ci_high == st.p50 == 2.0


def test_compare_flags_noise_and_real_differences() -> None:
    base = [1.0, 1.1, 0.9, 1.05, 0.95, 1.0, 1.1, 0.9]
    same = [1.02, 0.98, 1.08, 0.92, 1.0, 1.05, 0.95, 1.0]
    slower = [2.0, 2.1, 1.9, 2.05, 1.95, 2.0, 2.1, 1.9]
    noisy = sb.compare(base, same)
    real = sb.compare(base, slower)
    assert noisy is not None and noisy.within_noise
    assert real is not None and not real.within_noise and real.ratio > 1.5
    assert sb.compare([0.0, 0.0], [1.0, 1.0]) is None


def test_schedule_warms_up_then_alternates() -> None:
    a, b = sb.Variant("a"), sb.Variant("b")
    plan = [(v.name, i, w) for v, i, w in sb.schedule([a, b], runs=2, warmup=1)]
    assert plan == [
        ("a", 0, True), ("b", 0, True),
        ("a", 0, False), ("b", 0, False), ("a", 1, False), ("b", 1, False),
    ]  # fmt: skip


def test_run_command_threads_flags_and_variant_command() -> None:
    args = sb.Args("c.yaml", Path("s.yaml"), "t", 1, 0, (), False, Path("out"))
    v = sb.Variant("x", args=("--workers", "1"), cmd=("uv", "run", "bajutsu"))
    cmd = sb.run_command(v, args, Path("rd"))
    assert cmd[:3] == ["uv", "run", "bajutsu"]
    assert "--trace-driver" in cmd and cmd[-2:] == ["--workers", "1"]
    assert cmd[cmd.index("--target") + 1] == "t"


def test_execute_with_a_stub_runner_and_report(tmp_path: Path) -> None:
    scenario = tmp_path / "s.yaml"
    scenario.write_text("name: s\n")
    variants = tuple(sb.parse_variants(["a", "b=X=1"]))
    args = sb.Args("c.yaml", scenario, "", 3, 1, variants, False, tmp_path / "out")
    calls: list[str] = []

    def runner(cmd: list[str], env: Mapping[str, str]) -> int:
        runs_dir = Path(cmd[cmd.index("--runs-dir") + 1])
        calls.append(runs_dir.name)
        _write_run(runs_dir, tap=1.0 if "X" not in env else 2.0)
        return 0

    samples = sb.execute(args, runner)
    assert len(calls) == 2 + 6
    assert [len(samples[n]) for n in ("a", "b")] == [3, 3]
    cond = sb.conditions(variants, samples, scenario, tmp_path)
    report = sb.build_report(variants, samples, cond)
    cmp = report["comparison"]["steps"]["s · 00:tap"]
    assert cmp["ratio"] == pytest.approx(2.0) and not cmp["withinNoise"]
    sb.write_report(tmp_path / "out", report)
    md = (tmp_path / "out" / "bench.md").read_text()
    assert "Comparison: `b` over `a`" in md and "s · 00:tap" in md
    assert json.loads((tmp_path / "out" / "bench.json").read_text())["conditions"]["scenarioSha256"]


def test_execute_counts_a_run_with_no_manifest_as_failed(tmp_path: Path) -> None:
    args = sb.Args("c", tmp_path / "s", "", 1, 0, (sb.Variant("base"),), False, tmp_path / "o")
    samples = sb.execute(args, lambda _c, _e: 1)
    assert samples["base"][0].ok is False


def test_a_nonzero_exit_fails_the_repetition_even_with_a_passing_manifest(tmp_path: Path) -> None:
    args = sb.Args("c", tmp_path / "s", "", 1, 0, (sb.Variant("base"),), False, tmp_path / "o")

    def runner(cmd: list[str], env: Mapping[str, str]) -> int:
        _write_run(Path(cmd[cmd.index("--runs-dir") + 1]))
        return 1  # e.g. a post-verdict --zip failure

    assert sb.execute(args, runner)["base"][0].ok is False


def test_subprocess_records_get_their_own_series(tmp_path: Path) -> None:
    run = _write_run(tmp_path)
    trace = run / "00-s" / "driver_trace.json"
    doc = json.loads(trace.read_text())
    doc["records"].append(
        {
            "category": "subprocess",
            "step": "00:tap",
            "name": "adb shell",
            "started_at": 10.2,
            "elapsed_s": 0.4,
            "attempt": 1,
        }
    )
    trace.write_text(json.dumps(doc))
    assert sb.collect(run).subprocesses == {"s · 00:tap adb shell": 0.4}


def test_duplicate_scenario_names_are_keyed_by_sid(tmp_path: Path) -> None:
    run = _write_run(tmp_path)
    manifest = json.loads((run / "manifest.json").read_text())
    other = dict(manifest["scenarios"][0], sid="01-s")
    manifest["scenarios"].append(other)
    (run / "manifest.json").write_text(json.dumps(manifest))
    keys = set(sb.collect(run).steps)
    assert {"s [00-s] · 00:tap", "s [01-s] · 00:tap"} <= keys


def test_main_exits_one_when_nothing_was_measured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = tmp_path / "s.yaml"
    scenario.write_text("name: s\n")
    monkeypatch.setattr(sb, "_subprocess_runner", lambda _c, _e: 1)
    monkeypatch.setattr(sb, "execute", lambda a: {"base": [sb.Sample(ok=False)]})
    argv = ["--config", "c", "--scenario", str(scenario), "--out", str(tmp_path / "o")]
    assert sb.main(argv) == 1
    assert (tmp_path / "o" / "bench.md").is_file()


def test_parse_args_rejects_bad_input(tmp_path: Path) -> None:
    sc = tmp_path / "s.yaml"
    sc.write_text("x")
    with pytest.raises(SystemExit):
        sb.parse_args(["--config", "c", "--scenario", str(sc), "--variant", "a=oops"])
    with pytest.raises(SystemExit):
        sb.parse_args(["--config", "c", "--scenario", str(tmp_path / "missing")])
    ok = sb.parse_args(
        ["--config", "c", "--scenario", str(sc), "--runs", "2", "--out", str(tmp_path)]
    )
    assert ok.runs == 2 and ok.variants[0].name == "base"
