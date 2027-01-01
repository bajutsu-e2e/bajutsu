"""A run opens from the keyboard, Back returns to what was on view, and a modal holds focus.

Real browser, since focus and session history are browser behavior; `web` keeps it out of the gate.
"""

from __future__ import annotations

import importlib.util
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from _shared import _serve, project, write_run

from bajutsu import serve as srv

if importlib.util.find_spec("playwright") is None:
    pytest.skip("Playwright (the web extra) is not installed", allow_module_level=True)

from playwright.sync_api import Page, expect, sync_playwright

pytestmark = pytest.mark.web

OLDER, NEWER = "20260101-000000", "20260102-000000"


@pytest.fixture
def base_url(tmp_path: Path) -> Iterator[str]:
    scn_dir, cfg, runs = project(tmp_path)
    for run_id in (OLDER, NEWER):
        write_run(runs, run_id, ok=True, scenarios=[("smoke", True)])
    server, port = _serve(
        srv.ServeState(scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path)
    )
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def page(base_url: str) -> Iterator[Page]:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        opened = browser.new_page()
        errors: list[str] = []
        opened.on("pageerror", lambda e: errors.append(str(e)))
        opened.goto(base_url + "/")
        yield opened
        assert errors == []
        browser.close()


def _open_with_keyboard(page: Page, run_id: str) -> None:
    page.locator(f'#ev-list li[data-id="{run_id}"] button.evmain').press("Enter")
    expect(page).to_have_url(re.compile(f"run={run_id}"))


def _selected(page: Page, run_id: str) -> None:
    expect(page.locator(f'#ev-list li[data-id="{run_id}"]')).to_have_class(re.compile(r"\bsel\b"))


def test_back_returns_to_the_previous_run_and_then_to_the_list(page: Page) -> None:
    _open_with_keyboard(page, OLDER)
    _open_with_keyboard(page, NEWER)

    page.go_back()
    expect(page).to_have_url(re.compile(f"run={OLDER}"))
    _selected(page, OLDER)

    page.go_back()
    expect(page).not_to_have_url(re.compile("run="))
    expect(page.locator("#ev-list li.sel")).to_have_count(0)

    page.go_forward()
    _selected(page, OLDER)


def test_back_returns_to_the_previous_tab(page: Page) -> None:
    _open_with_keyboard(page, OLDER)
    page.click('.toptab[data-view="run"]')
    expect(page).to_have_url(re.compile("tab=run"))
    page.click('.toptab[data-view="trash"]')
    expect(page).to_have_url(re.compile("tab=trash"))

    page.go_back()
    expect(page.locator("#view-replay")).to_be_visible()

    page.go_back()
    expect(page.locator("#view-evidence")).to_be_visible()
    expect(page).to_have_url(re.compile(f"run={OLDER}"))
    _selected(page, OLDER)


def test_back_from_settings_returns_to_the_run(page: Page) -> None:
    _open_with_keyboard(page, OLDER)
    page.click('[data-screen="settings"]')
    expect(page).to_have_url(re.compile("tab=settings"))

    page.go_back()

    expect(page.locator("#view-evidence")).to_be_visible()
    expect(page).to_have_url(re.compile(f"run={OLDER}"))
    _selected(page, OLDER)


def test_a_modal_takes_focus_keeps_it_and_gives_it_back(page: Page) -> None:
    page.goto(page.url.split("?")[0] + "?tab=run&section=replay")
    page.locator("#scn option").first.wait_for(state="attached")
    opener = page.locator("#viewscn")
    opener.press("Enter")
    modal = page.locator("#scnviewmodal")
    expect(modal).to_be_visible()
    inside = "document.getElementById('scnviewmodal').contains(document.activeElement)"
    assert page.evaluate(inside)
    for _ in range(6):
        page.keyboard.press("Tab")
        assert page.evaluate(inside)

    page.keyboard.press("Escape")

    expect(modal).to_be_hidden()
    expect(opener).to_be_focused()
