"""The Authoring editor never carries one file's text into another target, in a real browser.

The path, YAML and unsaved-edit state live in the page's own script, so only a browser can check
them. The `web` marker keeps it out of `make check`.
"""

from __future__ import annotations

import importlib.util
import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from _shared import SCENARIO, _serve, project

from bajutsu import serve as srv

if importlib.util.find_spec("playwright") is None:
    pytest.skip("Playwright (the web extra) is not installed", allow_module_level=True)

from playwright.sync_api import Dialog, Page, Request, sync_playwright

pytestmark = pytest.mark.web


@pytest.fixture
def base_url(tmp_path: Path) -> Iterator[str]:
    _, cfg, runs = project(tmp_path)
    other = tmp_path / "other-scenarios"
    other.mkdir()
    (other / "other.yaml").write_text(SCENARIO, encoding="utf-8")
    # `other` is the last target in the config, so this lands in its block.
    cfg.write_text(cfg.read_text() + f"    paths: {{scenarios: {other}}}\n", encoding="utf-8")
    server, port = _serve(
        # No `scenarios_dir`: it would override every target's own directory.
        srv.ServeState(config=cfg, runs_dir=runs, cwd=tmp_path)
    )
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


class _Editor:
    """The loaded Edit screen, with the dialogs it raised and the saves it sent."""

    def __init__(self, page: Page, base_url: str) -> None:
        self.page = page
        self.accept = False
        self.dialogs: list[str] = []
        self.saves: list[str] = []
        page.on("dialog", self._dialog)
        page.on("request", self._request)
        page.goto(base_url + "/?tab=authoring&mode=edit")
        page.locator("#au-scenario option", has_text="smoke").first.wait_for(state="attached")
        self.load()

    def _dialog(self, dialog: Dialog) -> None:
        self.dialogs.append(dialog.message)
        if self.accept:
            dialog.accept()
        else:
            dialog.dismiss()

    def _request(self, request: Request) -> None:
        if request.method == "POST" and request.url.endswith("/api/scenario"):
            self.saves.append(request.post_data or "")

    def load(self) -> None:
        self.page.click("#au-load")
        self.page.locator("#au-save:enabled").wait_for()

    def edit(self) -> str:
        self.page.locator("#au-yaml").press_sequentially("# mine\n")
        return self.page.input_value("#au-yaml")

    def assert_reset(self) -> None:
        assert self.page.input_value("#au-yaml") == ""
        assert self.page.is_disabled("#au-save")
        assert self.page.locator("#au-steplist li").count() == 0


@pytest.fixture
def editor(base_url: str) -> Iterator[_Editor]:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        yield _Editor(browser.new_page(), base_url)
        browser.close()


def _switch_target(editor: _Editor, target: str, file: str) -> None:
    editor.page.select_option("#au-target", target)
    editor.page.locator("#au-scenario option", has_text=file).first.wait_for(state="attached")


def test_a_target_change_empties_the_editor(editor: _Editor) -> None:
    _switch_target(editor, "other", "other.yaml")
    editor.assert_reset()
    assert editor.dialogs == []


def test_a_target_change_asks_before_dropping_edits(editor: _Editor) -> None:
    text = editor.edit()
    editor.page.select_option("#au-target", "other")
    assert editor.page.input_value("#au-target") == "demo"
    assert editor.page.input_value("#au-yaml") == text
    editor.accept = True
    _switch_target(editor, "other", "other.yaml")
    editor.assert_reset()
    assert len(editor.dialogs) == 2


def test_a_config_change_empties_the_editor(editor: _Editor) -> None:
    editor.page.evaluate("async () => (await import('/serve.core.mjs')).loadShared()")
    editor.assert_reset()


def test_a_config_change_can_keep_edits_but_not_save_them(editor: _Editor) -> None:
    text = editor.edit()
    editor.page.evaluate("async () => (await import('/serve.core.mjs')).loadShared()")
    assert editor.page.input_value("#au-yaml") == text
    editor.page.locator("#au-yaml").press_sequentially("x")
    editor.page.click("#au-save")
    editor.page.get_by_text("Nothing to save yet").wait_for()
    assert editor.saves == []


def test_save_is_refused_when_the_target_differs_from_the_loaded_one(editor: _Editor) -> None:
    # A value set by script raises no change event, so only Save's own check can catch it.
    editor.edit()
    editor.page.evaluate("() => { document.querySelector('#au-target').value = 'other'; }")
    editor.page.click("#au-save")
    editor.page.get_by_text("loaded from another target").wait_for()
    assert editor.saves == []


def test_a_failed_load_keeps_the_save_on_the_file_shown(editor: _Editor) -> None:
    editor.page.evaluate(
        """() => {
            const s = document.querySelector('#au-scenario');
            s.add(new Option('missing', 'missing.yaml|missing'));
            s.value = 'missing.yaml|missing';
        }"""
    )
    with editor.page.expect_response("**/api/scenario?**"):
        editor.page.click("#au-load")
    with editor.page.expect_response("**/api/scenario"):
        editor.page.click("#au-save")
    assert json.loads(editor.saves[0])["path"].endswith("smoke.yaml")


def test_load_and_reload_ask_only_while_edits_are_unsaved(editor: _Editor) -> None:
    leave_blocked = """() => {
        const e = new Event('beforeunload', {cancelable: true});
        window.dispatchEvent(e);
        return e.defaultPrevented;
    }"""
    assert editor.page.evaluate(leave_blocked) is False
    text = editor.edit()
    assert editor.page.evaluate(leave_blocked) is True
    editor.page.click("#au-load")
    assert editor.page.input_value("#au-yaml") == text
    assert len(editor.dialogs) == 1
    editor.page.click("#au-save")
    editor.page.get_by_text("Saved ✓").wait_for()
    assert editor.page.evaluate(leave_blocked) is False
    editor.load()
    assert len(editor.dialogs) == 1


def test_open_in_authoring_asks_before_dropping_edits(editor: _Editor) -> None:
    text = editor.edit()
    editor.page.evaluate(
        """async () => (await import('/serve.author.mjs')).authorOpenAt(
            {target: 'other', scenario: 'alpha', runId: '', step: ''})"""
    )
    assert editor.page.input_value("#au-target") == "demo"
    assert editor.page.input_value("#au-yaml") == text
    assert len(editor.dialogs) == 1


def test_finish_asks_before_replacing_edits(editor: _Editor) -> None:
    finishes: list[str] = []
    page = editor.page
    page.route(
        "**/api/capture/start",
        lambda r: r.fulfill(content_type="application/json", body="{}"),
    )
    page.on("request", lambda r: finishes.append(r.url) if "capture/finish" in r.url else None)
    page.route(
        "**/api/capture/finish",
        lambda r: r.fulfill(content_type="application/json", body="{}"),
    )
    editor.edit()
    page.click('[data-testid="authoring.mode-capture"]')
    page.click("#au-start")
    page.click("#au-finish")
    assert len(editor.dialogs) == 1
    assert finishes == []
