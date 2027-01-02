"""The web browser context's cookies and storage state (BE-0529): schema, merge, tokens, driver."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest
from _playwright_fakes import use_playwright_errors
from pydantic import ValidationError

from bajutsu.common.config import Effective, WebConfig, load_config, resolve
from bajutsu.common.config.preconditions import resolve_preconditions
from bajutsu.common.devices import errors as device_errors
from bajutsu.common.devices.errors import PreconditionError
from bajutsu.common.drivers.playwright import PlaywrightDriver, _Started
from bajutsu.common.platform_lifecycle.environments.web import _resolved_context
from bajutsu.common.runner.web_context_tokens import context_hook_names, resolve_context_tokens
from bajutsu.common.scenario import Scenario, load_scenarios
from bajutsu.common.scenario.models.web_context import WebContext, WebCookie, merge_web_context

URL = "http://127.0.0.1:8787/"


def _eff(context: str = "") -> Effective:
    block = f"    subject: {{url: '{URL}', context: {context}}}\n" if context else ""
    return resolve(
        load_config(
            "targets:\n  web:\n    platform: web\n" + (block or f"    subject: {{url: '{URL}'}}\n")
        ),
        "web",
    )


def _scenario(pre: str = "") -> Scenario:
    body = f"  preconditions:\n    subject:\n      {pre}\n" if pre else ""
    return load_scenarios(f"- name: t\n{body}  steps:\n    - tap: {{id: go}}\n")[0]


def _web(eff: Effective) -> WebConfig:
    assert isinstance(eff.platform_config, WebConfig)
    return eff.platform_config


# --- Schema ---


def test_context_resolves_onto_the_web_config() -> None:
    eff = _eff("{cookies: [{name: session, value: abc, httpOnly: true}], storageState: s.json}")
    ctx = _web(eff).context
    assert ctx is not None
    assert ctx.storage_state == "s.json"
    assert (ctx.cookies[0].name, ctx.cookies[0].http_only, ctx.cookies[0].path) == (
        "session",
        True,
        "/",
    )


@pytest.mark.parametrize("domain", ["a b", "https://x.test/p", "..", ""])
def test_a_cookie_domain_that_is_not_a_host_fails_the_load(domain: str) -> None:
    with pytest.raises(ValidationError, match="domain"):
        WebCookie(name="s", value="v", domain=domain)


def test_an_unknown_cookie_key_is_refused() -> None:
    with pytest.raises(ValidationError):
        WebCookie.model_validate({"name": "s", "value": "v", "bogus": 1})


def test_context_on_a_non_web_target_fails_the_load() -> None:
    with pytest.raises(ValueError, match="context"):
        load_config(
            "targets:\n  app:\n    platform: ios\n"
            "    subject: {id: com.x.app, context: {storageState: s.json}}\n"
        )


# --- Merge ---


def _ck(name: str, value: str, domain: str | None = None) -> WebCookie:
    return WebCookie(name=name, value=value, domain=domain)


def test_a_scenario_cookie_replaces_the_target_one_with_the_same_triple() -> None:
    base = WebContext(cookies=[_ck("session", "target", "app.test"), _ck("keep", "k")])
    over = WebContext(cookies=[_ck("session", "scenario")])  # domain omitted: defaults to the host
    merged = merge_web_context(base, over, default_domain="app.test")
    assert merged is not None
    assert {c.name: c.value for c in merged.cookies} == {"session": "scenario", "keep": "k"}


def test_a_scenario_storage_state_replaces_the_target_s_whole() -> None:
    base = WebContext(storageState="a.json", cookies=[_ck("x", "1")])
    over = WebContext(storageState="b.json")
    merged = merge_web_context(base, over, default_domain="h")
    assert merged is not None
    assert (merged.storage_state, [c.name for c in merged.cookies]) == ("b.json", ["x"])


def test_a_scenario_with_cookies_only_keeps_the_target_storage_state() -> None:
    base = WebContext(storageState="a.json")
    merged = merge_web_context(base, WebContext(cookies=[_ck("x", "1")]), default_domain="h")
    assert merged is not None
    assert merged.storage_state == "a.json"


def test_a_null_scenario_context_drops_the_target_block() -> None:
    eff = _eff("{cookies: [{name: s, value: v}]}")
    pre = resolve_preconditions(eff, _scenario("context: null").preconditions)
    assert pre.web_context is None
    kept = resolve_preconditions(eff, _scenario().preconditions)
    assert kept.web_context is not None


def test_resolve_preconditions_lays_the_scenario_over_the_target() -> None:
    eff = _eff("{cookies: [{name: s, value: target}]}")
    sc = _scenario("context: {cookies: [{name: s, value: scenario}]}")
    ctx = resolve_preconditions(eff, sc.preconditions).web_context
    assert ctx is not None
    assert [(c.name, c.value) for c in ctx.cookies] == [("s", "scenario")]


def test_a_scenario_context_on_a_non_web_target_is_refused() -> None:
    from bajutsu.common.config.preconditions import check_preconditions

    ios = resolve(
        load_config("targets:\n  app:\n    platform: ios\n    subject: {id: com.x.app}\n"), "app"
    )
    sc = _scenario("context: {storageState: s.json}")
    assert sc.preconditions is not None
    problems = check_preconditions(sc.preconditions, [ios])
    assert any("subject.context" in m for m in problems)
    web = _eff()
    assert check_preconditions(sc.preconditions, [web]) == []


# --- Tokens ---


def test_tokens_resolve_into_copies_and_leave_the_originals() -> None:
    eff = _eff("{cookies: [{name: s, value: '${secrets.tok}'}]}")
    sc = _scenario("context: {cookies: [{name: t, value: '${hooks.login.token}'}]}")
    eff2, sc2 = resolve_context_tokens(
        eff, sc, {"secrets.tok": "SECRET", "hooks.login.token": "HOOK"}
    )
    assert _web(eff2).context is not None
    assert _web(eff2).context.cookies[0].value == "SECRET"  # type: ignore[union-attr]
    assert sc2.preconditions is not None and sc2.preconditions.subject.context is not None
    assert sc2.preconditions.subject.context.cookies[0].value == "HOOK"
    assert _web(eff).context.cookies[0].value == "${secrets.tok}"  # type: ignore[union-attr]
    assert sc.preconditions is not None and sc.preconditions.subject.context is not None
    assert sc.preconditions.subject.context.cookies[0].value == "${hooks.login.token}"


def test_no_bindings_returns_the_inputs_untouched() -> None:
    eff, sc = _eff(), _scenario()
    assert resolve_context_tokens(eff, sc, None) == (eff, sc)


def test_context_hook_names_gathers_both_levels_and_drops_a_target_scope() -> None:
    eff = _eff("{cookies: [{name: s, value: '${hooks.login.token}'}]}")
    scoped = _scenario("context: {cookies: [{name: t, value: '${hooks.web:auth.sso.token}'}]}")
    assert context_hook_names([eff], [scoped]) == {"login", "auth.sso"}


def test_context_hook_names_is_empty_without_hook_tokens() -> None:
    eff = _eff("{cookies: [{name: s, value: '${secrets.tok}'}]}")
    assert context_hook_names([eff, _eff()], [_scenario()]) == frozenset()


# --- storageState path ---


def test_a_storage_state_path_resolves_inside_the_suite(tmp_path: Path) -> None:
    (tmp_path / "s.json").write_text("{}")
    out = _resolved_context(WebContext(storageState="s.json"), tmp_path)
    assert out is not None
    assert out.storage_state == str((tmp_path / "s.json").resolve())


def test_a_storage_state_outside_the_suite_is_refused(tmp_path: Path) -> None:
    suite = tmp_path / "suite"
    suite.mkdir()
    (tmp_path / "s.json").write_text("{}")
    with pytest.raises(device_errors.DeviceError, match="outside the suite root"):
        _resolved_context(WebContext(storageState="../s.json"), suite)


def test_a_missing_storage_state_is_refused(tmp_path: Path) -> None:
    with pytest.raises(device_errors.DeviceError, match="not a file"):
        _resolved_context(WebContext(storageState="nope.json"), tmp_path)


# --- Driver ---


class _Page:
    def goto(self, url: str) -> object:
        return None

    def on(self, event: str, handler: object) -> None:
        pass


class _Context:
    def __init__(self) -> None:
        self.cookies: list[dict[str, Any]] = []
        self.page = _Page()

    def add_cookies(self, cookies: list[dict[str, Any]]) -> None:
        for c in cookies:  # Playwright's own contract
            assert "url" in c or ("domain" in c and "path" in c), (
                "Cookies should have a url or a domain/path pair"
            )
        self.cookies.extend(cookies)

    def new_page(self) -> _Page:
        return self.page

    def close(self) -> None:
        pass


class _Browser:
    def __init__(self) -> None:
        self.kwargs: list[dict[str, Any]] = []
        self.contexts: list[_Context] = []

    def new_context(self, **kwargs: Any) -> _Context:
        self.kwargs.append(kwargs)
        ctx = _Context()
        self.contexts.append(ctx)
        return ctx

    def close(self) -> None:
        pass


class _Pw:
    devices: dict[str, Any] = {}  # noqa: RUF012

    def stop(self) -> None:
        pass


def _driver(browser: _Browser, context: WebContext) -> PlaywrightDriver:
    def starter(_headless: bool) -> _Started:
        ctx = browser.new_context(reduced_motion="reduce")
        return _Started(_Pw(), browser, ctx, cast(Any, ctx.page))

    return PlaywrightDriver(URL, starter=starter, web_context=context)


def test_a_reset_context_re_applies_the_storage_state_and_cookies() -> None:
    browser = _Browser()
    ctx = WebContext(
        storageState="/s/state.json",
        cookies=[
            WebCookie(name="session", value="v", domain="app.test", httpOnly=True, sameSite="Lax")
        ],
    )
    drv = _driver(browser, ctx)
    drv.reset_context()
    assert browser.kwargs[-1]["storage_state"] == "/s/state.json"
    assert browser.contexts[-1].cookies == [
        {
            "name": "session",
            "value": "v",
            "domain": "app.test",
            "path": "/",
            "secure": False,
            "httpOnly": True,
            "sameSite": "Lax",
        }
    ]


def test_a_cookie_the_browser_refuses_is_named_without_its_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from playwright.sync_api import Error

    def refuse(_self: _Context, _cookies: list[dict[str, Any]]) -> None:
        raise Error("Invalid cookie fields: s3cret")

    # The error types are memoized for the process, and another test's fake Playwright can fill them.
    use_playwright_errors(monkeypatch, None)
    monkeypatch.setattr(_Context, "add_cookies", refuse)
    drv = _driver(
        _Browser(), WebContext(cookies=[WebCookie(name="a=b", value="s3cret", domain="app.test")])
    )
    with pytest.raises(PreconditionError, match="refused cookie 'a=b'") as exc:
        drv.reset_context()
    assert "s3cret" not in str(exc.value)


@pytest.mark.parametrize("name", ["TargetClosedError", "TimeoutError"])
def test_a_browser_that_died_or_hung_is_not_reported_as_a_bad_cookie(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    from playwright.sync_api import Error

    fault = type(name, (Error,), {})

    def fail(_self: _Context, _cookies: list[dict[str, Any]]) -> None:
        raise fault("Target page, context or browser has been closed")

    use_playwright_errors(monkeypatch, None)
    monkeypatch.setattr(_Context, "add_cookies", fail)
    drv = _driver(
        _Browser(), WebContext(cookies=[WebCookie(name="a", value="v", domain="app.test")])
    )
    with pytest.raises(Exception) as exc:  # noqa: PT011  # whatever the wedge guard makes of it
        drv.reset_context()
    assert not isinstance(exc.value, PreconditionError)


def test_a_context_with_no_block_adds_nothing() -> None:
    browser = _Browser()
    drv = _driver(browser, WebContext())
    drv.reset_context()
    assert "storage_state" not in browser.kwargs[-1]
    assert browser.contexts[-1].cookies == []


def test_an_unresolved_token_fails_without_quoting_the_value() -> None:
    browser = _Browser()
    drv = _driver(
        browser, WebContext(cookies=[WebCookie(name="s", value="${hooks.x.y}", domain="app.test")])
    )
    with pytest.raises(PreconditionError, match=r"cookie 's' still holds an unresolved") as exc:
        drv.reset_context()
    assert "hooks.x.y" not in str(exc.value)


def test_a_cookie_with_a_domain_and_an_expiry_passes_both_to_playwright() -> None:
    browser = _Browser()
    cookie = WebCookie(name="s", value="v", domain="app.test", secure=True, expires=1893456000)
    _driver(browser, WebContext(cookies=[cookie])).reset_context()
    sent = browser.contexts[-1].cookies[0]
    assert (sent["domain"], sent["expires"], sent["secure"]) == ("app.test", 1893456000, True)
    assert "sameSite" not in sent


def test_an_unresolved_token_in_a_domain_fails_too() -> None:
    browser = _Browser()
    cookie = WebCookie(name="s", value="v", domain="${hooks.a.b}")
    with pytest.raises(PreconditionError, match="unresolved"):
        _driver(browser, WebContext(cookies=[cookie])).reset_context()


# --- Review follow-ups ---


def test_the_default_domain_lands_on_the_cookie_itself() -> None:
    eff = _eff("{cookies: [{name: s, value: v}]}")
    ctx = resolve_preconditions(eff, _scenario().preconditions).web_context
    assert ctx is not None
    assert ctx.cookies[0].domain == "127.0.0.1"
    over = _scenario("context: {cookies: [{name: t, value: v, domain: other.test}]}")
    merged = resolve_preconditions(eff, over.preconditions).web_context
    assert merged is not None
    assert {c.name: c.domain for c in merged.cookies} == {"s": "127.0.0.1", "t": "other.test"}


@pytest.mark.parametrize("domain", ["app.test:8080", "user@app.test"])
def test_a_domain_with_a_port_or_userinfo_is_not_a_hostname(domain: str) -> None:
    with pytest.raises(ValidationError, match="not a hostname"):
        WebCookie(name="s", value="v", domain=domain)


@pytest.mark.parametrize("domain", ["app.test", ".app.test", "APP.TEST"])
def test_a_plain_hostname_domain_passes(domain: str) -> None:
    assert WebCookie(name="s", value="v", domain=domain).domain == domain


def test_a_scenario_storage_state_must_be_relative() -> None:
    with pytest.raises(ValidationError, match="relative path"):
        _scenario("context: {storageState: /etc/passwd}")


def test_a_rebased_target_storage_state_passes_through_absolute(tmp_path: Path) -> None:
    (tmp_path / "s.json").write_text("{}")
    eff = _eff("{storageState: s.json}").rebased(tmp_path)
    stored = _web(eff).context
    assert stored is not None and stored.storage_state == str(tmp_path / "s.json")
    assert _resolved_context(stored, tmp_path) == stored.model_copy(
        update={"storage_state": str((tmp_path / "s.json").resolve())}
    )


def test_a_target_storage_state_that_escapes_the_config_dir_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="escapes the confinement root"):
        _eff("{storageState: ../s.json}").rebased(tmp_path)


def test_rebasing_a_web_target_without_a_storage_state_changes_nothing(tmp_path: Path) -> None:
    assert _web(_eff().rebased(tmp_path)).context is None
    cookies_only = _eff("{cookies: [{name: s, value: v}]}").rebased(tmp_path)
    ctx = _web(cookies_only).context
    assert ctx is not None and ctx.storage_state is None


def test_a_storage_state_path_holds_no_token_but_a_hooks_one() -> None:
    # A literal path is confined before substitution, so only a hooks token, confined after, passes.
    for path in ("${secrets.p}", "${hooks.auth.dir}/${row.name}.json", "${hooks.auth.dir"):
        with pytest.raises(ValidationError, match="other than"):
            WebContext(storageState=path)
    with pytest.raises(ValidationError, match="other than"):
        _scenario("context: {storageState: '${secrets.p}'}")
    with pytest.raises(ValueError, match="other than"):
        _eff("{storageState: '${secrets.p}'}")
    assert WebContext(storageState="${hooks.auth.state}").storage_state == "${hooks.auth.state}"
