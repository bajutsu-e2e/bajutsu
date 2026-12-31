"""Playwright films every page of a recording context, which only a browser shows."""

from __future__ import annotations

from pathlib import Path

import pytest

from bajutsu.common.drivers.playwright import PlaywrightDriver


@pytest.mark.web
def test_popup_recording_is_not_left_behind(tmp_path: Path) -> None:
    pytest.importorskip("playwright.sync_api")
    staging = tmp_path / "staging"
    target = tmp_path / "scenario.webm"
    url = "data:text/html,<a data-testid=go href=about:blank target=_blank>go</a>"
    drv = PlaywrightDriver(url, record_video_dir=staging)
    try:
        drv.navigate()
        with drv._page.context.expect_page():  # the new tab must exist before the context closes
            drv.tap({"id": "go"})
        interval = drv.driver_interval("video", target)
        assert interval is not None
        interval.stop()
    finally:
        drv.close()
    assert target.stat().st_size > 0
    assert list(staging.iterdir()) == []
