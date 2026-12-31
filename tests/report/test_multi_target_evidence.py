"""A multi-target report shows every target's evidence, with one timeline across them."""

from __future__ import annotations

import json
import re
from pathlib import Path

from bajutsu.common.evidence import Artifact
from bajutsu.common.orchestrator import RunResult, StepOutcome
from bajutsu.common.report import html_report

_SID = "00-cross"
_EPOCH = 1_000.0


def _write(run_dir: Path, name: str, body: str) -> None:
    (run_dir / name).parent.mkdir(parents=True, exist_ok=True)
    (run_dir / name).write_text(body, encoding="utf-8")


def _exchange(url: str, at: float, **extra: object) -> dict[str, object]:
    return {"method": "GET", "url": url, "status": 200, "startedAt": _EPOCH + at, **extra}


def _report(run_dir: Path) -> str:
    _write(
        run_dir,
        f"{_SID}/app/network.json",
        json.dumps([_exchange("https://app.example/first", 2.0)]),
    )
    _write(
        run_dir,
        f"{_SID}/web/network.json",
        json.dumps(
            [
                _exchange("https://web.example/second", 4.0),
                _exchange("https://web.example/sent", 4.5, source="step", stepIndex=1),
            ]
        ),
    )
    for name in ("app", "web"):
        _write(run_dir, f"{_SID}/{name}/device.log", f"{name} booted\n")
        _write(run_dir, f"{_SID}/{name}/appTrace.json", "[]")
    result = RunResult(
        scenario="cross",
        sid=_SID,
        ok=True,
        # The web recording starts five seconds after the app's, so its step's offset into its own
        # video is smaller than the app step's although it ran later.
        video_anchor_s=_EPOCH,
        target_video_anchors={"web": _EPOCH + 5.0},
        steps=[
            StepOutcome(index=0, action="tap", ok=True, target="app", started_at=_EPOCH + 1.0),
            StepOutcome(index=1, action="tap", ok=True, target="web", started_at=_EPOCH + 6.0),
        ],
        artifacts=[
            Artifact(f"{_SID}/{name}/{file}", kind, "driver")
            for name in ("app", "web")
            for file, kind in (
                ("network.json", "network"),
                ("device.log", "deviceLog"),
                ("appTrace.json", "appTrace"),
            )
        ],
    )
    return html_report("run1", [result], run_dir)


def test_each_target_gets_its_own_evidence_tabs(tmp_path: Path) -> None:
    out = _report(tmp_path)
    for label in ("Network", "Device Log", "App Trace"):
        assert f">{label} (app)</button>" in out
        assert f">{label} (web)</button>" in out
    assert "web booted" in out
    keys = re.findall(r'data-panel="([^"]+)"', out)
    assert len(keys) == len(set(keys))


def test_the_timeline_orders_both_targets_by_the_instant_things_happened(tmp_path: Path) -> None:
    out = _report(tmp_path)
    timeline = out[out.index('data-panel="steps"') : out.index('data-panel="env"')]
    app_step = timeline.index("data-step='main-0'")
    first = timeline.index("https://app.example/first")
    second = timeline.index("https://web.example/second")
    web_step = timeline.index("data-step='main-1'")
    assert app_step < first < second < web_step


def test_an_http_steps_jump_names_the_panel_holding_its_exchange(tmp_path: Path) -> None:
    assert 'data-nxpanel="net-1" data-nx="1"' in _report(tmp_path)


def test_each_targets_times_count_from_its_own_recording(tmp_path: Path) -> None:
    out = _report(tmp_path)
    web = out[out.index('data-panel="net-1"') : out.index('data-panel="log"')]
    # `web`'s own recording starts after this exchange, so its offset clamps to zero; measured
    # against the primary's anchor instead, the same exchange would read 4.0s.
    assert ">0.0s<" in web
    assert ">4.0s<" not in web
    row = next(r for r in out.split("<tr ") if "nrow" in r and "web.example/second" in r)
    assert ">0.0s<" in row
    assert "this exchange belongs to the &#39;web&#39; target" in row


def test_a_shared_collectors_file_is_credited_to_no_single_target(tmp_path: Path) -> None:
    name = f"{_SID}/app/network.json"
    _write(tmp_path, name, json.dumps([_exchange("https://app.example/first", 2.0)]))
    result = RunResult(
        scenario="cross",
        sid=_SID,
        ok=True,
        video_anchor_s=_EPOCH,
        steps=[],
        artifacts=[Artifact(name, "network", "collector", shared=True)],
    )
    out = html_report("run1", [result], tmp_path)
    assert ">Network</button>" in out
    assert "Network (app)" not in out
    row = next(r for r in out.split("<tr ") if "nrow" in r and "app.example/first" in r)
    assert "data-target=''" in row
    assert 'class="tgt"' not in row
