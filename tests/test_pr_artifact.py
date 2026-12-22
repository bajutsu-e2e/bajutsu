"""Tests for the post-pr-artifact composite action's script.

Fixtures come from Bajutsu's own manifest writer, as in ``test_post_evidence``.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

from bajutsu.common.evidence import Artifact
from bajutsu.common.orchestrator import RunResult, StepOutcome
from bajutsu.common.report import manifest_dict, scenario_result_dict

_ROOT = Path(__file__).resolve().parent.parent
_ACTIONS = _ROOT / ".github/actions"


def _load(name: str) -> ModuleType:
    # `pr_artifact` imports `post_evidence` by name, as it does when the action runs it.
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, _ACTIONS / f"post-evidence/{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


pe: Any = _load("post_evidence")
pa: Any = _load("pr_artifact")


def _scenario(sid: str, *, ok: bool, name: str | None = None, reason: str = "no id") -> RunResult:
    return RunResult(
        scenario=name or sid,
        ok=ok,
        failure=None if ok else reason,
        sid=sid,
        steps=[
            StepOutcome(
                index=0,
                action="tap",
                ok=ok,
                reason="" if ok else reason,
                artifacts=[Artifact(f"{sid}/step0/after.png", "screenshot", "driver")],
            )
        ],
        artifacts=[Artifact(f"{sid}/scenario.webm", "video", "playwright")],
    )


def _make_run(root: Path, results: list[RunResult], *, manifest: bool = True) -> Path:
    run = root / "20261216-120000"
    for r in results:
        (run / r.sid).mkdir(parents=True)
        (run / r.sid / "result.json").write_text(json.dumps(scenario_result_dict(r)))
        for a in [*r.artifacts, *[a for s in r.steps for a in s.artifacts]]:
            (run / a.name).parent.mkdir(parents=True, exist_ok=True)
            (run / a.name).write_bytes(b"x")
    if manifest:
        (run / "manifest.json").write_text(json.dumps(manifest_dict(run.name, results)))
    return run


class _Gh:
    """Records each `gh` call with the document it was handed, and answers from a script."""

    def __init__(self, *codes: int) -> None:
        self.codes = list(codes)
        self.calls: list[list[str]] = []
        self.bodies: list[str] = []

    def __call__(self, command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append(command)
        body = Path(command[command.index("--body-file") + 1])
        self.bodies.append(body.read_text(encoding="utf-8"))
        attached = [Path(command[i + 1]) for i, a in enumerate(command) if a == "--attach"]
        assert all(p.is_file() and p.parent == body.parent for p in attached)
        return subprocess.CompletedProcess(command, self.codes.pop(0), "", "refused")

    def attached(self, call: int = 0) -> list[str]:
        command = self.calls[call]
        return [Path(command[i + 1]).name for i, a in enumerate(command) if a == "--attach"]


@pytest.fixture
def action_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    runs = tmp_path / "runs"
    runs.mkdir()
    temp = tmp_path / "temp"
    temp.mkdir()
    for key, value in {
        "RUNNER_TEMP": str(temp),
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_RUN_ID": "7",
        "GITHUB_SERVER_URL": "https://github.com",
        "PE_RUN_DIR": str(runs),
        "PE_NAME": "Web E2E (Playwright)-smoke",
        "PE_ARTIFACT_URL": "https://example.test/zip",
        "PE_PR_URL": "https://github.com/o/r/pull/1",
        "PE_SHA": "a" * 40,
        "PE_PUBLISHER": "/bin/gh-pr-artifact",
        "PE_MAX_FILES": "20",
        "PE_MAX_VIDEO_MB": "10",
    }.items():
        monkeypatch.setenv(key, value)
    return runs


def _run(monkeypatch: pytest.MonkeyPatch, gh: Any) -> int:
    monkeypatch.setattr(pa.subprocess, "run", gh)
    code: int = pe.guarded("pr-artifact", pa._main)()
    return code


def test_publishes_every_scenario_with_failures_first(
    action_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _make_run(action_env, [_scenario("00-home", ok=True), _scenario("01-login", ok=False)])
    gh = _Gh(0)
    assert _run(monkeypatch, gh) == 0
    command, body = gh.calls[0], gh.bodies[0]
    assert command[:3] == ["/bin/gh-pr-artifact", "publish", "https://github.com/o/r/pull/1"]
    assert command[command.index("--name") + 1] == "Web E2E -Playwright--smoke"
    assert command[command.index("--commit") + 1] == "a" * 40
    assert gh.attached() == [
        "001-screenshot.png",
        "001-video.webm",
        "002-screenshot.png",
        "002-video.webm",
    ]
    assert body.startswith("# Bajutsu run failed: 1 passed, 1 failed\n")
    assert "Failed at step 0 `tap`: ` no id `" in body
    assert body.index("❌ <code>01-login</code>") < body.index("✅ <code>00-home</code>")
    # The extension makes a player only of a video embed alone in its paragraph.
    assert "\n\n![Video](./001-video.webm)\n\n" in body
    assert "[whole run (zip)](https://example.test/zip)" in body
    assert "https://github.com/o/r/actions/runs/7" in body


def test_a_refused_video_keeps_the_screenshots(
    action_env: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run = _make_run(action_env, [_scenario("00-login", ok=False)])
    gh = _Gh(1, 0)
    assert _run(monkeypatch, gh) == 0
    assert gh.attached(1) == ["001-screenshot.png"]
    assert "![Video]" not in gh.bodies[1]
    assert f"{run.name}/00-login/scenario.webm" in gh.bodies[1]
    out = capsys.readouterr().out
    assert "could not attach every file (refused)" in out
    assert "published to" in out


def test_a_token_that_cannot_attach_falls_back_to_text(
    action_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _make_run(action_env, [_scenario("00-login", ok=False)])
    gh = _Gh(1, 1, 0)
    assert _run(monkeypatch, gh) == 0
    assert gh.attached(2) == []
    assert "![" not in gh.bodies[2]
    assert "Failed at step 0" in gh.bodies[2]


def test_a_failed_publish_warns_and_exits_zero(
    action_env: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _make_run(action_env, [_scenario("00-login", ok=False)])
    assert _run(monkeypatch, _Gh(1, 1, 1)) == 0
    assert "::warning::could not complete the pull request artifact (refused)" in (
        capsys.readouterr().out
    )


def test_a_missing_publisher_is_a_warning(
    action_env: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def missing(*_: Any, **__: Any) -> None:
        raise FileNotFoundError("gh-pr-artifact")

    assert _run(monkeypatch, missing) == 0
    assert "FileNotFoundError" in capsys.readouterr().out


def test_without_a_pull_request_nothing_is_published(
    action_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PE_PR_URL", "")
    gh = _Gh()
    assert _run(monkeypatch, gh) == 0
    assert gh.calls == []


def test_an_empty_run_directory_still_says_so(
    action_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gh = _Gh(0)
    assert _run(monkeypatch, gh) == 0
    assert "No results found" in gh.bodies[0]
    assert "| Scenario |" not in gh.bodies[0]


def test_an_incomplete_run_is_named(action_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _make_run(action_env, [_scenario("00-home", ok=True)], manifest=False)
    gh = _Gh(0)
    assert _run(monkeypatch, gh) == 0
    assert gh.bodies[0].startswith("# Bajutsu run incomplete")
    assert "The run did not complete" in gh.bodies[0]


def test_the_attachment_budget_goes_to_failures(tmp_path: Path) -> None:
    _make_run(tmp_path, [_scenario("00-home", ok=True), _scenario("01-login", ok=False)])
    scenarios = pa.ordered_scenarios(pe.load_runs(tmp_path))
    failed, passed = pa.select_media(scenarios, max_files=2, max_video_mb=10)
    assert [f.label for f in failed.attached] == ["Screenshot", "Video"]
    assert passed.attached == []
    assert [f.label for f in passed.omitted] == ["Screenshot", "Video"]


def test_an_oversize_video_or_an_unknown_type_is_named_not_attached(tmp_path: Path) -> None:
    run = _make_run(tmp_path, [_scenario("00-login", ok=False)])
    (run / "00-login/scenario.webm").write_bytes(b"x" * (1024 * 1024 + 1))
    scenarios = pa.ordered_scenarios(pe.load_runs(tmp_path))
    assert [f.label for f in pa.select_media(scenarios, 20, 1)[0].omitted] == ["Video"]
    item = pa.MediaFile("Screenshot", run / "manifest.json", "x")
    assert not pa._fits(item, 10)


def test_what_the_extension_refuses_outright_is_never_attached(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    video = tmp_path / "v.webm"
    video.write_bytes(b"")
    item = pa.MediaFile("Video", video, "x")
    assert not pa._fits(item, 10)
    monkeypatch.setattr(pa, "MAX_VIDEO_MB", 1)
    video.write_bytes(b"x" * (1024 * 1024 + 1))
    assert not pa._fits(item, 200)


def test_a_missing_file_is_left_out(tmp_path: Path) -> None:
    run = _make_run(tmp_path, [_scenario("00-login", ok=False)])
    (run / "00-login/scenario.webm").unlink()
    media = pa.select_media(pa.ordered_scenarios(pe.load_runs(tmp_path)), 20, 10)[0]
    assert [f.label for f in media.attached] == ["Screenshot"]
    assert media.omitted == []


def test_a_passing_scenario_without_media_stays_in_the_table_only(
    action_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bare = RunResult(
        scenario="bare", ok=True, sid="00-bare", steps=[StepOutcome(index=0, action="tap", ok=True)]
    )
    _make_run(action_env, [bare])
    gh = _Gh(0)
    assert _run(monkeypatch, gh) == 0
    assert "| ` bare ` | ✅ passed | 1 |" in gh.bodies[0]
    assert "<details" not in gh.bodies[0]


def test_a_passing_scenario_beyond_the_budget_names_its_files(
    action_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = _make_run(action_env, [_scenario("00-home", ok=True), _scenario("01-login", ok=False)])
    monkeypatch.setenv("PE_MAX_FILES", "2")
    gh = _Gh(0)
    assert _run(monkeypatch, gh) == 0
    assert '<summary><a id="scenario-2"></a>✅ <code>00-home</code></summary>' in gh.bodies[0]
    assert f"{run.name}/00-home/scenario.webm" in gh.bodies[0]


def test_app_text_cannot_break_the_table(action_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _make_run(action_env, [_scenario("00-x", ok=True, name="a | b\n| @team")])
    gh = _Gh(0)
    assert _run(monkeypatch, gh) == 0
    assert "| [` a \\| b \\| @team `](#scenario-1) | ✅ passed | 1 |" in gh.bodies[0]


def test_a_runaway_document_is_cut(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pa, "MAX_BODY_CHARS", 40)
    body = pa.render([], [], [], pa.Document("", "", "", "now"))
    assert body.endswith("…document truncated.\n")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("web smoke", "web smoke"), ("(a/b)", "a-b"), ("日本語.", "日本語"), ("--", "bajutsu-run")],
)
def test_artifact_names_keep_to_what_github_accepts(raw: str, expected: str) -> None:
    assert pa.artifact_name(raw) == expected


def _writes_contents(permissions: Any) -> bool:
    if isinstance(permissions, str):
        return permissions == "write-all"
    return (permissions or {}).get("contents") == "write"


def test_only_the_publishing_job_can_write_contents() -> None:
    """The job that runs scenarios executes app code, so it never holds `contents: write`."""
    workflow = yaml.safe_load((_ROOT / ".github/workflows/web-e2e.yml").read_text("utf-8"))
    writers = {
        name
        for name, job in workflow["jobs"].items()
        if _writes_contents(job.get("permissions", workflow["permissions"]))
    }
    assert writers == {"web-evidence"}
    steps = workflow["jobs"]["web-evidence"]["steps"]
    assert all("run" not in step for step in steps)


def test_each_scenario_folds_and_a_failed_one_starts_open(
    action_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _make_run(
        action_env,
        [_scenario("00-home", ok=True), _scenario("01-login", ok=False, name="a </summary> b")],
    )
    gh = _Gh(0)
    assert _run(monkeypatch, gh) == 0
    body = gh.bodies[0]
    assert (
        '<details open>\n<summary><a id="scenario-1"></a>❌ <code>a &lt;/summary&gt; b</code></summary>\n\n'
        in body
    )
    assert (
        '<details>\n<summary><a id="scenario-2"></a>✅ <code>00-home</code></summary>\n\n' in body
    )
    assert body.count("\n\n</details>") == 2


def test_a_truncated_page_keeps_its_notice_outside_every_fold(
    action_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _make_run(action_env, [_scenario("00-login", ok=False), _scenario("01-home", ok=False)])
    gh = _Gh(0, 0)
    assert _run(monkeypatch, gh) == 0
    whole = gh.bodies[0]
    # Cut in the middle of the second section, then in the middle of the first.
    for limit in (whole.rindex("</details>") - 5, whole.index("</details>") - 5):
        monkeypatch.setattr(pa, "MAX_BODY_CHARS", limit)
        gh = _Gh(0)
        assert _run(monkeypatch, gh) == 0
        body = gh.bodies[0]
        assert body.count("<details") == body.count("</details>")
        assert body.endswith("…document truncated.\n")


def test_app_text_with_tags_cannot_mislead_the_truncation(
    action_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reason = "a\n<details>\n</details>\n</details>\nb"
    _make_run(action_env, [_scenario("00-login", ok=False, reason=reason)])
    gh = _Gh(0)
    assert _run(monkeypatch, gh) == 0
    monkeypatch.setattr(pa, "MAX_BODY_CHARS", len(gh.bodies[0]) - 5)
    gh = _Gh(0)
    assert _run(monkeypatch, gh) == 0
    assert "<details" not in gh.bodies[0]
    assert gh.bodies[0].endswith("…document truncated.\n")


def test_the_table_links_each_scenario_to_its_section(
    action_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _make_run(action_env, [_scenario("00-home", ok=True), _scenario("01-login", ok=False)])
    gh = _Gh(0)
    assert _run(monkeypatch, gh) == 0
    body = gh.bodies[0]
    assert "| [` 01-login `](#scenario-1) | ❌ failed |" in body
    assert "| [` 00-home `](#scenario-2) | ✅ passed |" in body
    assert body.index('<a id="scenario-1"></a>❌') < body.index('<a id="scenario-2"></a>✅')
