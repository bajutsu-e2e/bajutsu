"""The pre-run and `doctor` checks for a webcam capture: platform, ffmpeg, camera name, permission."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
import typer

from bajutsu.common.capability import webcam_preflight as wp
from bajutsu.common.capability.preflight import Check
from bajutsu.common.config import Effective, WebConfig
from bajutsu.common.config.schema import WebcamSettings
from bajutsu.common.scenario import Redact, Scenario
from bajutsu.run import cli as run_cli

_CAMS = ["FaceTime HD Camera", "Capture screen 0"]
# Kept before any test patches the module attribute, so the helper below never calls its own stub.
_REAL_CHECKS = wp.webcam_checks
_RIG = WebcamSettings(device="FaceTime HD Camera")


def _eff(
    *, capture: list[str] | None = None, device: str | None = "FaceTime HD Camera"
) -> Effective:
    eff = Effective(
        target="rig",
        platform_config=WebConfig(base_url="https://x.test"),
        backend=["playwright"],
        locale="en_US",
        launch_env={},
        launch_args=[],
        id_namespaces=[],
        capture=capture or [],
        redact=Redact(),
    )
    return replace(eff, webcam=WebcamSettings(device=device) if device is not None else None)


def _scenario(**body: Any) -> Scenario:
    return Scenario.model_validate({"name": "s", "steps": [{"tap": {"id": "go"}}], **body})


def _checks(
    settings: WebcamSettings | None = _RIG,
    *,
    platform: str = "darwin",
    ffmpeg: str | None = "/opt/homebrew/bin/ffmpeg",
    cams: list[str] | None = None,
    frame: str | None = None,
) -> list[Check]:
    return _REAL_CHECKS(
        settings,
        platform=platform,
        which=lambda exe: ffmpeg,
        list_cameras=lambda: _CAMS if cams is None else cams,
        frame=lambda dev, size, fps: frame,
    )


def _failed(checks: list[Check]) -> Check:
    return next(c for c in checks if not c.ok)


def test_a_ready_host_passes_every_check() -> None:
    checks = _checks()
    assert all(c.ok for c in checks)
    assert [c.name for c in checks] == [
        "platform",
        "ffmpeg",
        "webcam device",
        "camera permission",
    ]


def test_another_platform_stops_the_run_naming_it() -> None:
    checks = _checks(platform="linux")
    assert len(checks) == 1 and "macOS" in checks[0].detail and "linux" in checks[0].detail


def test_a_missing_ffmpeg_names_the_tool_and_how_to_install_it() -> None:
    bad = _failed(_checks(ffmpeg=None))
    assert "ffmpeg" in bad.detail and "brew install ffmpeg" in bad.detail


def test_an_unset_device_is_refused() -> None:
    assert "evidence.webcam.device" in _failed(_checks(None)).detail


@pytest.mark.parametrize(
    ("cams", "fragment"),
    [([], "no camera named"), (["FaceTime HD Camera"] * 2, "2 cameras are named")],
)
def test_a_name_matching_no_camera_or_several_is_refused(cams: list[str], fragment: str) -> None:
    assert fragment in _failed(_checks(cams=cams)).detail


def test_a_camera_that_delivers_no_frame_names_the_permission() -> None:
    bad = _failed(_checks(frame="Input/output error"))
    assert bad.name == "camera permission"
    assert "Privacy & Security > Camera" in bad.detail and "Input/output error" in bad.detail


def test_the_run_stops_only_when_a_webcam_is_requested(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wp, "webcam_checks", lambda s, **kw: _checks(ffmpeg=None))
    effs = {"rig": _eff()}
    # Nothing asks for it: a machine without the camera still runs the scenario.
    assert wp.webcam_problem([_scenario()], effs, "rig") is None
    # The scenario's own step, a capture rule, and the target's capture list each ask.
    step = _scenario(steps=[{"tap": {"id": "go"}, "capture": ["webcam"]}])
    rule = _scenario(capturePolicy=[{"on": {"result": "failure"}, "capture": ["webcam"]}])
    for scn, eff in ((step, _eff()), (rule, _eff()), (_scenario(), _eff(capture=["webcam"]))):
        assert "ffmpeg" in (wp.webcam_problem([scn], {"rig": eff}, "rig") or "")


def test_the_run_exits_2_before_any_hook(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    monkeypatch.setattr(wp, "webcam_checks", lambda s, **kw: _checks(platform="linux"))
    with pytest.raises(typer.Exit) as exc:
        run_cli._require_webcam_or_exit([_scenario()], {"rig": _eff(capture=["webcam"])}, "rig")
    assert exc.value.exit_code == 2
    assert "macOS" in capsys.readouterr().err
    run_cli._require_webcam_or_exit([_scenario()], {"rig": _eff()}, "rig")


def test_doctor_adds_the_checks_only_for_a_config_that_requests_a_webcam(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(wp, "webcam_checks", lambda s, **kw: _checks())
    assert wp.doctor_checks(_eff()) == []
    names = [c.name for c in wp.doctor_checks(_eff(capture=["screenshot.after", "webcam"]))]
    assert names == ["platform", "ffmpeg", "webcam device", "camera permission"]


def test_a_requested_webcam_runs_one_scenario_at_a_time(capsys: Any) -> None:
    cap = _eff(capture=["webcam"])
    assert run_cli._single_worker_for_webcam([_scenario()], cap, 4) == 1
    assert "1 worker instead of 4" in capsys.readouterr().err
    # One worker already, or no webcam asked for: nothing is capped and nothing is said.
    assert run_cli._single_worker_for_webcam([_scenario()], cap, 1) == 1
    assert run_cli._single_worker_for_webcam([_scenario()], _eff(), 4) == 4
    assert capsys.readouterr().err == ""
