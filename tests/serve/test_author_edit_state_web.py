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

from playwright.sync_api import Dialog, Page, Request, Route, sync_playwright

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


def test_hidden_picker_feedback_is_not_shown(editor: _Editor) -> None:
    assert editor.page.get_attribute("#au-feedback", "hidden") is not None
    assert editor.page.is_hidden("#au-apply")


_SWITCH = "async () => (await import('/serve.core.mjs')).switchOrg('beta')"


def _org_posts(editor: _Editor, reply: str = "{}") -> list[str]:
    posts: list[str] = []
    editor.page.on("request", lambda r: posts.append(r.url) if r.url.endswith("/api/org") else None)
    editor.page.route(
        "**/api/org", lambda r: r.fulfill(content_type="application/json", body=reply)
    )
    return posts


def test_a_cancelled_org_switch_does_not_switch(editor: _Editor) -> None:
    posts = _org_posts(editor)
    text = editor.edit()
    assert editor.page.evaluate(_SWITCH) is False
    assert posts == []
    assert editor.page.input_value("#au-yaml") == text
    assert len(editor.dialogs) == 1


def test_a_confirmed_org_switch_asks_once_and_reloads(editor: _Editor) -> None:
    posts = _org_posts(editor)
    editor.edit()
    editor.accept = True
    with editor.page.expect_navigation():
        editor.page.evaluate(f"() => {{ ({_SWITCH})(); }}")
    assert len(posts) == 1
    assert editor.dialogs == ["Discard the unsaved YAML edits?"]


def test_a_refused_org_switch_keeps_the_edits(editor: _Editor) -> None:
    _org_posts(editor, '{"error": "not yours"}')
    text = editor.edit()
    editor.accept = True
    assert editor.page.evaluate(_SWITCH) is False
    assert editor.page.input_value("#au-yaml") == text


@pytest.mark.parametrize(
    ("module", "follow", "host"),
    [
        ("evidence", "followShareLink({run: 'r1', org: 'beta'})", "#ev-report"),
        ("collections", "followCollectionLink({slug: 's', org: 'beta'})", "#ev-collection"),
    ],
)
def test_a_link_to_another_org_keeps_the_edits_when_declined(
    editor: _Editor, module: str, follow: str, host: str
) -> None:
    posts = _org_posts(editor)

    # An org-less server has no org to act as, so give the page one through the boot payload.
    def with_orgs(route: Route) -> None:
        body = route.fetch().json() | {"actor": "me", "org": "alpha", "orgs": ["alpha", "beta"]}
        route.fulfill(content_type="application/json", body=json.dumps(body))

    editor.page.route("**/api/config", with_orgs)
    with editor.page.expect_response("**/api/config"):
        editor.page.reload()
    editor.page.locator("#au-scenario option", has_text="smoke").first.wait_for(state="attached")
    editor.page.locator("#orgsw").wait_for()
    editor.load()
    text = editor.edit()
    # Accept the link's own question, then decline to drop the edits.
    answers = iter([True, False])
    editor.page.remove_listener("dialog", editor._dialog)
    editor.page.on("dialog", lambda d: d.accept() if next(answers) else d.dismiss())
    editor.page.evaluate(f"async () => (await import('/serve.{module}.mjs')).{follow}")
    assert posts == []
    assert editor.page.input_value("#au-yaml") == text
    assert 'organization "beta"' in (editor.page.text_content(host) or "")


def test_a_load_that_lands_after_a_target_change_is_dropped(editor: _Editor) -> None:
    held: list[Route] = []

    def keep(route: Route) -> None:  # Playwright cannot take `held.append` itself
        held.append(route)

    editor.page.route("**/api/scenario?**", keep)
    with editor.page.expect_request("**/api/scenario?**"):
        editor.page.click("#au-load")
    _switch_target(editor, "other", "other.yaml")
    with editor.page.expect_request_finished(lambda r: r == held[0].request):
        held[0].continue_()
    editor.page.evaluate("() => new Promise(done => setTimeout(done, 500))")
    editor.assert_reset()


def test_a_confirmed_org_switch_ends_the_live_session_first(editor: _Editor) -> None:
    calls: list[str] = []

    def answer(route: Route) -> None:
        calls.append(route.request.url.split("/api/")[1])
        route.fulfill(content_type="application/json", body="{}")

    editor.page.route("**/api/capture/*", answer)
    editor.page.route("**/api/org", answer)
    editor.page.click("#au-live-start")
    editor.page.locator("#au-live-stop").wait_for()
    with editor.page.expect_navigation():
        editor.page.evaluate(f"() => {{ ({_SWITCH})(); }}")
    assert [c for c in calls if c in ("org", "capture/close")] == ["org", "capture/close"]
