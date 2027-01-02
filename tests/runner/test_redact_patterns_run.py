"""`redact.patterns` end to end: one address seeded into every text artifact of a run (BE-0539)."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from _runner import _eff, _el

from bajutsu.common.config import Effective
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.evidence import FileSink, intervals
from bajutsu.common.evidence.network import NetworkCollector
from bajutsu.common.evidence.patterns import PatternCounter
from bajutsu.common.orchestrator import RunResult
from bajutsu.common.runner import Lease, run_and_report
from bajutsu.common.runner.options import ReportMeta, RunOptions
from bajutsu.common.runner.pipeline import report_run_matrix, run_matrix_and_report
from bajutsu.common.scenario import Redact, RedactPattern, Scenario
from bajutsu.serve.uploads.run_bundle import unpack_run

_ADDRESS = "alice@example.com"
_EMAIL = RedactPattern(name="email", regex=r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# A rule that matches nothing, so the manifest shows it loaded.
_UNUSED = RedactPattern(name="unused", regex="no-such-text-anywhere")
_OPAQUE = {".png", ".mp4", ".webm", ".zip"}


class _LogLane:
    """A driver interval lane whose device log and app trace hold the address."""

    def __call__(
        self,
        kind: str,
        path: Path,
        *,
        subsystem: str | None = None,
        json_path: Path | None = None,
    ) -> intervals.Interval | None:
        if kind == "video":
            return None

        def transform(raw: Path) -> Path:
            if kind == "deviceLog":
                raw.write_text(f"signed in as {_ADDRESS}\n", encoding="utf-8")
                return raw
            assert json_path is not None
            raw.write_text(f"{_ADDRESS} started\n", encoding="utf-8")
            entry = {"name": f"login {_ADDRESS}", "begin": "t0", "end": "t1", "durationMs": 1.0}
            json_path.write_text(json.dumps([entry]), encoding="utf-8")
            return json_path

        class _Proc:
            def signal(self, sig: int) -> None:
                pass

            def wait(self, timeout: float) -> None:
                pass

            def await_stderr(self, needle: str, timeout: float) -> float | None:
                return None

            def await_stdout(self, timeout: float) -> float | None:
                return None

        return intervals.Interval(
            kind=kind, path=path, provider="fake", _proc=_Proc(), _transform=transform
        )


class _Collector(NetworkCollector):
    def clear(self) -> None:
        """Keep what the test seeded; a run clears the collector before each scenario."""


def _scenario() -> Scenario:
    return Scenario.model_validate(
        {
            "name": "sign in",
            "steps": [{"tap": {"id": "ok"}, "capture": ["elements", "deviceLog", "appTrace"]}],
            "capturePolicy": [],
            "expect": [{"value": {"sel": {"id": "who"}, "equals": "nobody"}}],
        }
    )


def _lease(run_dir: Path, counter: PatternCounter | None) -> Callable[[Effective, Scenario], Lease]:
    def lease(eff: Effective, scenario: Scenario) -> Lease:
        collector = _Collector()
        collector.add(
            {
                "method": "POST",
                "url": f"https://api.example.test/users/{_ADDRESS}?who={_ADDRESS}",
                "path": f"/users/{_ADDRESS}",
                "status": 200,
                "requestHeaders": {"x-user": _ADDRESS},
                "requestBody": json.dumps({"email": _ADDRESS}),
                "responseBody": f"hello {_ADDRESS}",
            }
        )
        who = _el("who", f"Account {_ADDRESS}")
        who["value"] = _ADDRESS
        return Lease(
            driver=FakeDriver([_el("ok", "OK", ["button"]), who]),
            sink=FileSink(
                run_dir,
                redact=eff.redact,
                driver_interval=_LogLane(),
                log_subsystem="com.example",
                pattern_counter=counter,
            ),
            relaunch=None,
            control=None,
            collector=collector,
            release=lambda: None,
        )

    return lease


def _run(tmp_path: Path, patterns: list[RedactPattern], run_id: str = "run1") -> tuple[Path, str]:
    runs = tmp_path / "runs"
    run_dir = runs / run_id
    counter = PatternCounter()
    eff = replace(_eff(), redact=Redact(patterns=patterns))
    printed: list[str] = []
    (result,), manifest = run_and_report(
        eff,
        [_scenario()],
        _lease(run_dir, counter),
        runs,
        run_id,
        meta=ReportMeta(
            description=f"signs in {_ADDRESS}",
        ),
        options=RunOptions(
            progress=printed.append,
            pattern_counter=counter,
        ),
    )
    # The verdict is the run's own: a rule changes the written evidence, never pass/fail.
    assert not result.ok
    assert manifest.parent == run_dir
    return run_dir, "\n".join(printed)


def _holding_the_address(run_dir: Path) -> set[str]:
    return {
        p.relative_to(run_dir).as_posix()
        for p in run_dir.rglob("*")
        if p.is_file()
        and p.suffix not in _OPAQUE
        and p.name != "scenario.yaml"
        and _ADDRESS in p.read_text(encoding="utf-8", errors="replace")
    }


def test_the_address_reaches_every_artifact_without_a_rule(tmp_path: Path) -> None:
    # The control: without it, the test below could pass on a run that never held the address.
    run_dir, _ = _run(tmp_path, [])
    names = {Path(p).name for p in _holding_the_address(run_dir)}
    assert {
        "manifest.json",
        "result.json",
        "report.html",
        "junit.xml",
        "ctrf.json",
        "network.json",
        "elements.json",
        "appTrace.json",
        "appTrace.raw",
        "device.log",
    } <= names


def test_no_artifact_holds_the_address_under_a_rule(tmp_path: Path) -> None:
    run_dir, printed = _run(tmp_path, [_EMAIL, _UNUSED])

    assert _holding_the_address(run_dir) == set()
    assert _ADDRESS not in printed
    for path in run_dir.rglob("*.json"):
        json.loads(path.read_text(encoding="utf-8"))  # every artifact still parses
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    counts = manifest["redactionRules"]
    assert counts["email"] > 0
    assert counts["unused"] == 0
    # The snapshot records the author's own input, so it keeps it.
    assert _ADDRESS in (run_dir / "scenario.yaml").read_text(encoding="utf-8")


def test_a_run_without_rules_carries_no_counts(tmp_path: Path) -> None:
    run_dir, _ = _run(tmp_path, [])
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert "redactionRules" not in manifest


def test_element_identifiers_and_the_run_id_keep_their_values(tmp_path: Path) -> None:
    # A digit rule would rewrite a run id or an identifier if the pass did not skip them.
    digits = RedactPattern(name="digits", regex=r"[0-9]+")
    run_dir, _ = _run(tmp_path, [digits])
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["runId"] == "run1"
    assert manifest["scenarios"][0]["sid"].startswith("00-")
    assert manifest["scenarios"][0]["scenario"] == "sign in"
    scenario = manifest["scenarios"][0]
    for owner in (scenario, *scenario["steps"]):
        for artifact in owner["artifacts"]:
            if Path(artifact["name"]).suffix not in _OPAQUE:  # the fake driver writes no pixels
                assert (run_dir / artifact["name"]).exists()
    tree = next(run_dir.rglob("elements.json"))
    assert {e["identifier"] for e in json.loads(tree.read_text(encoding="utf-8"))} == {"ok", "who"}


def test_a_serve_import_still_reads_a_masked_run(tmp_path: Path) -> None:
    run_id = "20261201-093000"
    digits = RedactPattern(name="digits", regex=r"[0-9]{8}")
    run_dir, _ = _run(tmp_path, [digits], run_id)
    # The fake driver names screenshots it never writes, which an import refuses.
    stored = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    scenario = stored["scenarios"][0]
    for owner in (scenario, *scenario["steps"]):
        for artifact in owner["artifacts"]:
            if not (run_dir / artifact["name"]).exists():
                (run_dir / artifact["name"]).write_bytes(b"pixels")
    archive = shutil.make_archive(str(tmp_path / "run"), "zip", tmp_path / "runs", run_id)
    staging = tmp_path / "staging"
    staging.mkdir()

    imported = unpack_run(Path(archive), staging)

    assert imported.run_id == run_id


@pytest.mark.parametrize("path", ["browsers", "conditions"])
def test_the_matrix_reports_are_masked_and_counted(tmp_path: Path, path: str) -> None:
    eff = replace(_eff(), redact=Redact(patterns=[_EMAIL]))
    result = RunResult(scenario="sign in", ok=False, steps=[], failure=f"no {_ADDRESS}")
    counter = PatternCounter()
    if path == "browsers":
        run_matrix_and_report(
            eff,
            [_scenario()],
            ["chromium"],
            lambda _engine, _dir: [result],
            tmp_path,
            "run1",
            pattern_counter=counter,
        )
    else:
        report_run_matrix(
            eff, [_scenario()], [result], [0], tmp_path, "run1", pattern_counter=counter
        )

    assert _holding_the_address(tmp_path / "run1") == set()
    manifest = json.loads((tmp_path / "run1" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["redactionRules"]["email"] > 0
