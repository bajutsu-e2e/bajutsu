"""The report's webcam panel: its player, offset, notice, and the rows it must never claim."""

from __future__ import annotations

import importlib.util
from collections.abc import Iterator
from typing import Any

import pytest

from bajutsu.common.evidence import Artifact
from bajutsu.common.orchestrator import RunResult, StepOutcome
from bajutsu.common.report import html_report


def _run(*, approximate: bool = False, screen: bool = True) -> RunResult:
    arts = [Artifact("00-s1/webcam.mp4", "webcam", "ffmpeg")]
    if screen:
        arts.insert(0, Artifact("00-s1/scenario.mp4", "video", "simctl"))
    return RunResult(
        scenario="s1",
        ok=True,
        steps=[
            StepOutcome(index=0, action="tap", ok=True, started_at=100.0),
            StepOutcome(index=1, action="tap", ok=True, started_at=104.0),
        ],
        artifacts=arts,
        video_anchor_s=100.0,
        webcam_anchor_s=101.5,
        webcam_anchor_approximate=approximate,
    )


def test_the_webcam_is_its_own_panel_with_an_offset_against_the_screen_recording() -> None:
    out = html_report("run1", [_run()])
    assert out.count("<video ") == 2
    assert 'src="00-s1/webcam.mp4"' in out and 'type="video/mp4"' in out
    # 101.5 - 100.0: the webcam's first frame came 1.5s after the screen recording's.
    assert '<div class="player" data-target="" data-offset="1.5" data-kind="webcam">' in out
    assert '<span class="tgtlbl">webcam</span>' in out
    # The screen recording stays the reference and the only player that can be expanded.
    assert '<div class="player" data-target="" data-offset="0.0">' in out
    assert out.count('aria-label="expand video"') == 1


def test_step_rows_stay_on_the_screen_recording_timeline() -> None:
    out = html_report("run1", [_run()])
    # A step's `data-t` is a position on its own target's screen recording, never the webcam's.
    assert "data-t='0.000'" in out and "data-t='4.000'" in out


def test_a_run_without_a_webcam_clip_renders_no_webcam_panel() -> None:
    r = _run()
    r.artifacts = [a for a in r.artifacts if a.kind != "webcam"]
    out = html_report("run1", [r])
    # The stylesheet and script name the kind too, so look for a player carrying it.
    assert '<div class="player" data-target="" data-offset="1.5" data-kind="webcam">' not in out
    assert 'data-kind="webcam">' not in out.split("<main>", 1)[1]
    assert out.count("<video ") == 1


def test_an_unmeasured_origin_carries_a_notice_of_approximate_alignment() -> None:
    assert "alignment approximate" not in html_report("run1", [_run()])
    assert "alignment approximate" in html_report("run1", [_run(approximate=True)])


def test_a_webcam_alone_is_its_own_reference() -> None:
    out = html_report("run1", [_run(screen=False)])
    assert '<div class="player" data-target="" data-offset="0.0" data-kind="webcam">' in out


if importlib.util.find_spec("playwright") is not None:

    @pytest.fixture(scope="module")
    def page() -> Iterator[Any]:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                yield browser.new_page()
            finally:
                browser.close()

    @pytest.mark.web
    def test_a_row_click_seeks_the_screen_recording_and_never_the_webcam(page: Any) -> None:
        page.set_content(html_report("run1", [_run()]))
        page.eval_on_selector(
            "details.scn", "d => { d.open = true; }"
        )  # a passing run starts closed
        # One screen recording plus the webcam is not a multi-recording stack: no lane colors.
        assert page.eval_on_selector_all("[class*='lane-']", "es => es.length") == 0
        page.click("tr.srow >> nth=1")
        times = page.eval_on_selector_all(
            ".player", "ps => ps.map(p => p.querySelector('video').currentTime)"
        )
        assert times[0] == pytest.approx(4.0, abs=0.01)
        assert times[1] == 0

    @pytest.mark.web
    def test_expanding_the_screen_recording_brings_the_webcam_along_and_back(page: Any) -> None:
        page.set_content(html_report("run1", [_run()]))
        page.eval_on_selector(
            "details.scn", "d => { d.open = true; }"
        )  # a passing run starts closed
        page.click(".player:not([data-kind]) .vexpand")
        assert page.eval_on_selector(
            ".vz-cam", "e => e.classList.contains('on') && e.querySelector('video') !== null"
        )
        # Only the screen recording gets a tab; the webcam rides beside it.
        assert page.eval_on_selector_all(".vz-tab", "es => es.length") == 0
        page.click(".vz-close")
        assert page.eval_on_selector_all(".vz-cam video", "es => es.length") == 0
        assert page.eval_on_selector(
            '.player[data-kind="webcam"]', "p => !p.hidden && !!p.querySelector('video')"
        )


def test_a_lost_screen_recording_is_still_disclosed_beside_the_webcam() -> None:
    from bajutsu.common.orchestrator import SkippedCapture

    r = _run(screen=False)
    r.skipped_captures = [SkippedCapture("video", "the backend crashed")]
    assert "video unavailable: the backend crashed" in html_report("run1", [r])
