"""Scoped request headers on the web browser context (BE-0565): schema, merge, handler, evidence."""

from __future__ import annotations

import threading
import time
from typing import Any, cast

import pytest
from pydantic import ValidationError

from bajutsu.common.config import Effective, load_config, resolve
from bajutsu.common.config.preconditions import resolve_preconditions
from bajutsu.common.devices import errors as device_errors
from bajutsu.common.drivers.playwright import PlaywrightDriver, _Started
from bajutsu.common.drivers.playwright._bidi_headers import BidiHeaderInjector
from bajutsu.common.drivers.playwright._request_headers import RequestHeaderInjector, _patterns
from bajutsu.common.drivers.web_network import WebNetworkCollector
from bajutsu.common.orchestrator.types.pumping_clock import PumpingClock
from bajutsu.common.platform_lifecycle.environments.web import _check_header_browser
from bajutsu.common.report.manifest import manifest_dict
from bajutsu.common.runner.web_context_tokens import (
    hook_header_values,
    injected_header_names,
    request_header_records,
)
from bajutsu.common.scenario import Scenario, load_scenarios
from bajutsu.common.scenario.models.web_context import (
    WebContext,
    WebHeaders,
    merge_web_context,
    origin_of,
)

URL = "http://127.0.0.1:8787/"
OTHER = "https://api.example.test"


def _eff(headers: str) -> Effective:
    return resolve(
        load_config(
            f"targets:\n  web:\n    platform: web\n    subject: {{url: '{URL}', "
            f"context: {{headers: {headers}}}}}\n"
        ),
        "web",
    )


def _scenario(headers: str = "") -> Scenario:
    pre = (
        f"  preconditions:\n    subject:\n      context: {{headers: {headers}}}\n"
        if headers
        else ""
    )
    return load_scenarios(f"- name: t\n{pre}  steps:\n    - tap: {{id: go}}\n")[0]


def _ctx(values: dict[str, str], scope: Any = "sameOrigin") -> WebContext:
    return WebContext(headers=WebHeaders(values=values, scope=scope))


# --- Schema ---


def test_the_default_scope_is_the_apps_own_origin() -> None:
    assert WebHeaders(values={"X-A": "1"}).scope == "sameOrigin"


def test_a_target_and_a_scenario_both_load_the_group() -> None:
    eff = _eff("{values: {X-Variant: mobile}, scope: all}")
    ctx = resolve_preconditions(eff, _scenario().preconditions).web_context
    assert ctx is not None
    [group] = ctx.header_groups()
    assert (group.values, group.scope) == ({"X-Variant": "mobile"}, "all")
    over = _scenario("{values: {X-Tenant: acme}}")
    assert over.preconditions is not None
    assert over.preconditions.subject.context is not None


@pytest.mark.parametrize(
    "name", ["Cookie", "cookie", "Host", "Origin", "Referer", "Proxy-Foo", "Sec-Fetch-Mode"]
)
def test_a_forbidden_header_name_fails_the_load(name: str) -> None:
    with pytest.raises(ValidationError, match="forbidden"):
        WebHeaders(values={name: "x"})


def test_a_cookie_header_points_at_the_cookies_key() -> None:
    with pytest.raises(ValidationError, match="cookies"):
        WebHeaders(values={"Cookie": "a=b"})


@pytest.mark.parametrize("name", ["", "has space", "x:y"])
def test_a_malformed_header_name_fails_the_load(name: str) -> None:
    with pytest.raises(ValidationError, match="not a valid header name"):
        WebHeaders(values={name: "x"})


def test_two_spellings_of_one_name_fail_the_load() -> None:
    with pytest.raises(ValidationError, match="twice"):
        WebHeaders(values={"X-A": "1", "x-a": "2"})


def test_a_line_break_in_a_value_fails_the_load() -> None:
    with pytest.raises(ValidationError, match="line break"):
        WebHeaders(values={"X-A": "1\r\nX-B: 2"})


@pytest.mark.parametrize(
    "entry",
    [
        "https://api.example.test/v1",
        "https://api.example.test?x=1",
        "https://api.example.test#f",
        "https://u:p@api.example.test",
        "api.example.test",
        "ftp://api.example.test",
        7,
    ],
)
def test_a_scope_entry_that_is_not_an_origin_fails_the_load(entry: Any) -> None:
    with pytest.raises(ValidationError, match="scope entry"):
        WebHeaders(values={"X-A": "1"}, scope=[entry])


def test_a_scope_entry_is_normalized_to_scheme_host_and_port() -> None:
    h = WebHeaders(values={"X-A": "1"}, scope=["HTTPS://API.example.test/", "http://h.test:8080"])
    assert h.scope == ["https://api.example.test:443", "http://h.test:8080"]


def test_an_origin_spells_out_a_default_port() -> None:
    assert origin_of("http://h.test/x") == "http://h.test:80"
    assert origin_of("https://[::1]/") == "https://[::1]:443"
    assert origin_of("file:///x") is None
    assert origin_of("http://h.test:99999/") is None


def test_headers_alone_make_a_context_non_empty() -> None:
    assert WebContext().is_empty()
    assert not _ctx({"X-A": "1"}).is_empty()


# --- Scope ---


def test_scope_reaches() -> None:
    base = origin_of(URL)
    assert base is not None
    same = WebHeaders(values={"X-A": "1"})
    assert same.reaches(base, base)
    assert not same.reaches("https://api.example.test:443", base)
    listed = WebHeaders(values={"X-A": "1"}, scope=[OTHER])
    assert listed.reaches(base, base)
    assert listed.reaches("https://api.example.test:443", base)
    assert not listed.reaches("https://third.test:443", base)
    assert WebHeaders(values={"X-A": "1"}, scope="all").reaches("https://third.test:443", base)


# --- Merge ---


def test_a_scenario_header_wins_by_name_ignoring_case() -> None:
    merged = merge_web_context(
        _ctx({"X-A": "target", "X-B": "target"}),
        _ctx({"x-a": "scenario"}, scope="all"),
        default_domain="h",
    )
    assert merged is not None
    inherited, own = merged.header_groups()
    assert (inherited.values, inherited.scope) == ({"X-B": "target"}, "sameOrigin")
    assert (own.values, own.scope) == ({"x-a": "scenario"}, "all")


def test_an_inherited_header_keeps_the_targets_scope() -> None:
    merged = merge_web_context(
        _ctx({"X-A": "1"}, scope=[OTHER]), _ctx({"X-B": "2"}, scope="all"), default_domain="h"
    )
    assert merged is not None
    assert [g.scope for g in merged.header_groups()] == [["https://api.example.test:443"], "all"]


def test_a_scenario_that_overrides_every_header_leaves_nothing_inherited() -> None:
    merged = merge_web_context(_ctx({"X-A": "1"}), _ctx({"X-A": "2"}), default_domain="h")
    assert merged is not None
    [only] = merged.header_groups()
    assert only.values == {"X-A": "2"}


def test_one_level_alone_passes_through_and_null_drops_the_block() -> None:
    target, scenario = _ctx({"X-A": "1"}), _ctx({"X-B": "2"})
    assert merge_web_context(target, None, default_domain="h") is target
    assert merge_web_context(None, scenario, default_domain="h") is scenario
    assert merge_web_context(target, scenario, default_domain="h", dropped=True) is None


def test_the_merge_survives_the_default_domain_copy() -> None:
    eff = _eff("{values: {X-A: '1'}}")
    over = _scenario("{values: {X-B: '2'}}")
    ctx = resolve_preconditions(eff, over.preconditions).web_context
    assert ctx is not None
    assert [g.values for g in ctx.header_groups()] == [{"X-A": "1"}, {"X-B": "2"}]


# --- Engine check ---


@pytest.mark.parametrize("browser", ["chromium", "chrome", "edge", "firefox"])
def test_a_supported_engine_keeps_the_headers(browser: str) -> None:
    _check_header_browser(_ctx({"X-A": "1"}), browser)


def test_webkit_fails_before_the_browser_starts() -> None:
    with pytest.raises(device_errors.DeviceError, match=r"subject\.context\.headers.*webkit"):
        _check_header_browser(_ctx({"X-A": "1"}), "webkit")


def test_a_context_without_headers_runs_on_any_engine() -> None:
    _check_header_browser(None, "firefox")
    _check_header_browser(WebContext(), "webkit")


# --- Handler ---


class _Session:
    def __init__(self, fail: str | None = None) -> None:
        self.handlers: dict[str, Any] = {}
        self.sent: list[tuple[str, dict[str, Any]]] = []
        self._fail = fail

    def on(self, event: str, handler: Any) -> None:
        self.handlers[event] = handler

    def send(self, method: str, params: dict[str, Any] | None = None) -> None:
        self.sent.append((method, params or {}))
        if self._fail is not None and method == "Fetch.continueRequest":
            raise RuntimeError(self._fail)

    def pause(self, url: str, headers: dict[str, str] | None = None, method: str = "GET") -> None:
        self.handlers["Fetch.requestPaused"](
            {
                "requestId": "r1",
                "request": {"url": url, "method": method, "headers": headers or {}},
            }
        )


class _CdpBrowser:
    def __init__(self, session: _Session) -> None:
        self.session = session

    def new_browser_cdp_session(self) -> _Session:
        return self.session


def _injector(groups: list[WebHeaders], session: _Session | None = None) -> tuple[Any, _Session]:
    session = session or _Session()
    inj = RequestHeaderInjector(groups, URL)
    inj.attach(_CdpBrowser(session))
    return inj, session


def _continued(session: _Session) -> dict[str, str]:
    [(method, params)] = [s for s in session.sent if s[0].startswith("Fetch.continue")]
    assert method == "Fetch.continueRequest"
    return {h["name"]: h["value"] for h in params["headers"]}


def test_attaching_enables_fetch_for_the_scoped_origin_only() -> None:
    _, session = _injector([WebHeaders(values={"X-A": "1"})])
    [(method, params)] = session.sent
    assert method == "Fetch.enable"
    assert {p["urlPattern"] for p in params["patterns"]} == {"http://127.0.0.1:8787/*"}


def test_an_ipv6_origin_keeps_its_brackets_in_the_default_port_pattern() -> None:
    patterns = _patterns([WebHeaders(values={"X-A": "1"})], "http://[::1]/")
    assert "http://[::1]:80/*" in patterns
    assert "http://[::1]/*" in patterns


def test_a_default_port_is_matched_spelled_out_and_omitted() -> None:
    patterns = _patterns([WebHeaders(values={"X-A": "1"}, scope=[OTHER])], "http://app.test/")
    assert "https://api.example.test:443/*" in patterns
    assert "https://api.example.test/*" in patterns
    assert "http://app.test/*" in patterns


def test_the_scope_all_pauses_every_request() -> None:
    assert _patterns([WebHeaders(values={"X-A": "1"}, scope="all")], URL) == ["*"]


def test_an_in_scope_request_continues_with_the_header_added() -> None:
    inj, session = _injector([WebHeaders(values={"X-Variant": "mobile"})])
    session.pause(URL + "page", {"Accept": "text/html"})
    assert _continued(session) == {"Accept": "text/html", "X-Variant": "mobile"}
    assert inj.injected_names("get", URL + "page") == ["X-Variant"]


def test_a_request_outside_the_scope_continues_unchanged_and_records_nothing() -> None:
    inj, session = _injector([WebHeaders(values={"X-Variant": "mobile"})])
    session.pause(OTHER + "/redirected", {"Accept": "*/*"})
    assert _continued(session) == {"Accept": "*/*"}
    assert inj.injected_names("GET", OTHER + "/redirected") == []


def test_a_header_the_page_already_sends_is_replaced_not_duplicated() -> None:
    _, session = _injector([WebHeaders(values={"X-Variant": "mobile"})])
    session.pause(URL, {"x-variant": "page", "Accept": "*/*"})
    sent = [h["name"] for h in session.sent[-1][1]["headers"]]
    assert sorted(sent, key=str.lower) == ["Accept", "X-Variant"]
    assert _continued(session)["X-Variant"] == "mobile"


def test_each_group_keeps_its_own_scope() -> None:
    groups = [
        WebHeaders(values={"X-Target": "t"}),
        WebHeaders(values={"X-Scenario": "s"}, scope=[OTHER]),
    ]
    _, session = _injector(groups)
    session.pause(OTHER + "/x")
    assert _continued(session) == {"X-Scenario": "s"}


def test_a_failed_continue_fails_the_request_and_names_the_address() -> None:
    inj, session = _injector([WebHeaders(values={"X-A": "1"})], _Session(fail="protocol error"))
    session.pause(URL + "x")
    assert ("Fetch.failRequest", {"requestId": "r1", "errorReason": "Failed"}) in session.sent
    assert inj.pop_failures() == [URL + "x"]
    assert inj.pop_failures() == []


def test_a_page_that_closed_mid_request_is_not_a_failure() -> None:
    inj, session = _injector(
        [WebHeaders(values={"X-A": "1"})], _Session(fail="Target page, context or browser closed")
    )
    session.pause(URL + "x")
    assert inj.pop_failures() == []
    assert not any(m == "Fetch.failRequest" for m, _ in session.sent)


# --- The driver ---


class _Page:
    def __init__(self) -> None:
        self.waited: list[float] = []

    def on(self, event: str, handler: Any) -> None:
        pass

    def wait_for_timeout(self, ms: float) -> None:
        self.waited.append(ms)

    def goto(self, url: str) -> None:
        pass

    def evaluate(self, expression: str) -> Any:
        return []


class _Context:
    def __init__(self) -> None:
        self.page = _Page()

    def new_page(self) -> _Page:
        return self.page

    def close(self) -> None:
        pass


class _Pw:
    devices: dict[str, Any] = {}  # noqa: RUF012

    def stop(self) -> None:
        pass


class _Browser(_CdpBrowser):
    def new_context(self, **_kwargs: Any) -> _Context:
        return _Context()

    def close(self) -> None:
        pass


def _driver(session: _Session, context: WebContext | None) -> PlaywrightDriver:
    browser = _Browser(session)

    def starter(_headless: bool) -> _Started:
        ctx = browser.new_context()
        return _Started(_Pw(), browser, ctx, cast(Any, ctx.page))

    return PlaywrightDriver(URL, starter=starter, web_context=context)


def test_the_driver_attaches_before_the_first_page_and_again_after_a_relaunch() -> None:
    session = _Session()
    drv = _driver(session, _ctx({"X-A": "1"}))
    assert [m for m, _ in session.sent] == ["Fetch.enable"]
    drv.relaunch()
    assert [m for m, _ in session.sent] == ["Fetch.enable", "Fetch.enable"]


def test_a_context_without_headers_opens_no_cdp_connection() -> None:
    session = _Session()
    drv = _driver(session, WebContext())
    assert session.sent == []
    assert not drv.pumps_events()
    assert drv.injected_header_names("GET", URL) == []


def test_the_idle_wait_delivers_events_through_a_playwright_call() -> None:
    drv = _driver(_Session(), _ctx({"X-A": "1"}))
    assert drv.pumps_events()
    drv.idle(0.25)
    assert cast(_Page, drv._page).waited == [250.0]


def test_an_idle_wait_on_a_dead_page_is_a_browser_fault(monkeypatch: pytest.MonkeyPatch) -> None:
    from bajutsu.common.drivers.playwright import _functions

    class _PwError(Exception):
        pass

    monkeypatch.setattr(_functions, "_playwright_error_types", lambda: (_PwError,))
    drv = _driver(_Session(), _ctx({"X-A": "1"}))

    def closed(_ms: float) -> None:
        raise _PwError("Target page, context or browser has been closed")

    cast(Any, drv._page).wait_for_timeout = closed
    with pytest.raises(device_errors.DeviceError):
        drv.idle(0.05)


def test_a_relaunch_forgets_the_failures_and_records_of_the_dead_browser() -> None:
    session = _Session(fail="protocol error")
    drv = _driver(session, _ctx({"X-A": "1"}))
    session.pause(URL + "gone")
    drv.relaunch()
    drv.query()  # no failure from the replaced browser's request


def test_a_relaunch_step_keeps_a_failure_the_scenario_has_not_read_yet() -> None:
    session = _Session(fail="protocol error")
    drv = _driver(session, _ctx({"X-A": "1"}))
    session.pause(URL + "pending")
    drv.navigate()  # the `relaunch` step's body
    with pytest.raises(RuntimeError, match="pending"):
        drv.query()


def test_a_long_press_idles_instead_of_sleeping_when_headers_are_set() -> None:
    drv = _driver(_Session(), _ctx({"X-A": "1"}))
    calls: list[str] = []
    page = cast(Any, drv._page)
    page.mouse = type(
        "M",
        (),
        {
            "move": lambda s, x, y: None,
            "down": lambda s: calls.append("down"),
            "up": lambda s: calls.append("up"),
        },
    )()
    page.wait_for_timeout = lambda ms: calls.append(f"idle{ms:g}")
    cast(Any, drv)._point_target = lambda sel, timeout: ((1, 2), object(), False)
    cast(Any, drv)._log_coordinate = lambda *a, **k: None
    drv.long_press(cast(Any, object()), 0.5)
    assert calls == ["down", "idle500", "up"]


def test_the_scenario_fails_at_the_next_read_after_a_failed_request() -> None:
    session = _Session(fail="protocol error")
    drv = _driver(session, _ctx({"X-A": "1"}))
    session.pause(URL + "boom")
    with pytest.raises(RuntimeError, match="boom"):
        drv.query()


# --- The pumping clock ---


class _Clock:
    def __init__(self) -> None:
        self.slept: list[float] = []

    def now(self) -> float:
        return 0.0

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)


class _Pump:
    def __init__(self, pumps: bool = True) -> None:
        self.idles: list[float] = []
        self._pumps = pumps

    def pumps_events(self) -> bool:
        return self._pumps

    def idle(self, seconds: float) -> None:
        self.idles.append(seconds)


def test_a_pause_with_no_pumping_driver_sleeps_on_the_inner_clock() -> None:
    inner = _Clock()
    PumpingClock(inner, lambda: [_Pump(False), object()]).sleep(1.5)
    assert inner.slept == [1.5]


def test_a_pause_is_cut_into_slices_that_keep_its_duration() -> None:
    inner, pump = _Clock(), _Pump()
    PumpingClock(inner, lambda: [pump]).sleep(1.0)
    assert inner.slept == []
    assert len(pump.idles) == 10
    assert sum(pump.idles) == pytest.approx(1.0)


def test_slices_rotate_over_drivers_so_the_duration_holds_with_two_targets() -> None:
    a, b = _Pump(), _Pump()
    PumpingClock(_Clock(), lambda: [a, b]).sleep(1.0)
    assert len(a.idles) == len(b.idles) == 5
    assert sum(a.idles) + sum(b.idles) == pytest.approx(1.0)


def test_a_driver_that_answers_every_attribute_is_not_a_pumping_driver() -> None:
    from unittest.mock import MagicMock

    inner = _Clock()
    PumpingClock(inner, lambda: [MagicMock()]).sleep(1.0)
    assert inner.slept == [1.0]


def test_a_zero_pause_is_left_to_the_inner_clock() -> None:
    inner = _Clock()
    PumpingClock(inner, lambda: [_Pump()]).sleep(0)
    assert inner.slept == [0]


# --- Evidence ---


class _Req:
    def __init__(self, method: str, url: str, headers: dict[str, str] | None = None) -> None:
        self.method, self.url = method, url
        self.headers = headers or {"accept": "*/*"}
        self.post_data = None

    def response(self) -> None:
        return None


class _EvPage:
    def __init__(self) -> None:
        self.handlers: dict[str, Any] = {}

    def on(self, event: str, handler: Any) -> None:
        self.handlers[event] = handler

    def route(self, pattern: str, handler: Any) -> None:
        self.handlers["route"] = handler


def test_an_exchange_lists_the_names_bajutsu_added_with_a_masked_value() -> None:
    page = _EvPage()
    collector = WebNetworkCollector(
        page, injected=lambda m, u: ["X-Variant"] if u.startswith(URL) else []
    )
    page.handlers["requestfinished"](_Req("GET", URL + "a"))
    page.handlers["requestfinished"](_Req("GET", OTHER + "/b"))
    inside, outside = collector.snapshot()
    assert inside.injected_headers == ["X-Variant"]
    assert inside.request_headers == {"accept": "*/*", "X-Variant": "[REDACTED]"}
    assert outside.injected_headers is None
    assert "injectedHeaders" not in outside.model_dump(by_alias=True, exclude_none=True)


def test_a_mocked_exchange_lists_no_injected_header() -> None:
    from bajutsu.common.scenario.models.mocks import Mock, MockResponse

    page = _EvPage()
    mock = Mock.model_validate({"match": {"path": "/a"}, "respond": MockResponse(status=200)})
    collector = WebNetworkCollector(page, [mock], injected=lambda m, u: ["X-Variant"])
    request = _Req("GET", URL + "a")

    class _Route:
        def __init__(self) -> None:
            self.request = request

        def fulfill(self, **_: Any) -> None:
            pass

        def continue_(self) -> None:
            pass

    page.handlers["route"](_Route())
    page.handlers["requestfinished"](request)
    [ex] = collector.snapshot()
    assert ex.mocked and ex.injected_headers is None


def test_the_manifest_records_names_and_scopes_and_never_a_value() -> None:
    eff = _eff("{values: {X-Variant: secret-value}, scope: ['https://api.example.test']}")
    over = _scenario("{values: {X-Tenant: acme}}")
    records = request_header_records([eff], [over])
    assert records == [
        {"header": "X-Variant", "scope": ["https://api.example.test:443"], "level": "target"},
        {"header": "X-Tenant", "scope": "sameOrigin", "level": "scenario"},
    ]
    manifest = manifest_dict("r", [], request_headers=records)
    assert manifest["requestHeaders"] == records
    assert "secret-value" not in repr(manifest)
    assert "requestHeaders" not in manifest_dict("r", [])


def test_the_runs_masked_header_set_gains_each_injected_name() -> None:
    eff = _eff("{values: {X-Variant: v}}")
    assert injected_header_names([eff], [_scenario("{values: {X-Tenant: t}}")]) == [
        "x-tenant",
        "x-variant",
    ]


def test_a_header_that_reads_a_hook_output_is_masked_as_if_the_hook_set_mask() -> None:
    eff = _eff("{values: {X-Token: '${hooks.login.token}', X-Plain: lit}}")
    values = hook_header_values([eff], [_scenario()], {"hooks.login.token": "s3cret"})
    assert values == ["s3cret"]
    assert hook_header_values([eff], [_scenario()], {}) == []


# --- Firefox: WebDriver BiDi ---


class _BidiInjector(BidiHeaderInjector):
    """The BiDi handler with its connection replaced by a recorder."""

    def __init__(self, groups: list[WebHeaders], fail: bool = False) -> None:
        super().__init__(groups, URL, 9999)
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._fail = fail
        self._ws = object()

    def _call(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((method, params))
        if self._fail and method == "network.continueRequest":
            raise RuntimeError("boom")
        return {}


def _blocked(url: str, headers: dict[str, str] | None = None) -> dict[str, Any]:
    return {
        "isBlocked": True,
        "request": {
            "request": "r1",
            "url": url,
            "method": "GET",
            "headers": [
                {"name": k, "value": {"type": "string", "value": v}}
                for k, v in (headers or {}).items()
            ],
        },
    }


def test_bidi_patterns_name_each_scoped_origin_and_leave_out_a_default_port() -> None:
    inj = _BidiInjector([WebHeaders(values={"X-A": "1"}, scope=[OTHER])])
    # A default port is left out: the request's own URL carries none.
    assert {(p["protocol"], p["hostname"], p.get("port")) for p in inj._url_patterns()} == {
        ("http", "127.0.0.1", "8787"),
        ("https", "api.example.test", None),
    }


def test_bidi_scope_all_intercepts_every_request() -> None:
    assert _BidiInjector([WebHeaders(values={"X-A": "1"}, scope="all")])._url_patterns() == []


def test_bidi_adds_the_header_and_replaces_one_of_the_same_name() -> None:
    inj = _BidiInjector([WebHeaders(values={"X-Variant": "mobile"})])
    inj._on_blocked(_blocked(URL + "page", {"Accept": "text/html", "x-variant": "old"}))
    [(method, params)] = inj.calls
    assert method == "network.continueRequest"
    assert {h["name"]: h["value"]["value"] for h in params["headers"]} == {
        "Accept": "text/html",
        "X-Variant": "mobile",
    }
    assert inj.injected_names("get", URL + "page") == ["X-Variant"]


def test_bidi_continues_a_request_outside_the_scope_unchanged() -> None:
    inj = _BidiInjector([WebHeaders(values={"X-Variant": "mobile"})])
    inj._on_blocked(_blocked(OTHER + "/redirected", {"Accept": "*/*"}))
    [(_, params)] = inj.calls
    assert [h["name"] for h in params["headers"]] == ["Accept"]
    assert inj.injected_names("GET", OTHER + "/redirected") == []


def test_bidi_ignores_a_request_it_did_not_block() -> None:
    inj = _BidiInjector([WebHeaders(values={"X-A": "1"})])
    inj._on_blocked({**_blocked(URL), "isBlocked": False})
    assert inj.calls == []


def test_bidi_fails_a_request_it_could_not_give_its_header() -> None:
    inj = _BidiInjector([WebHeaders(values={"X-A": "1"})], fail=True)
    inj._on_blocked(_blocked(URL + "page"))
    assert [m for m, _ in inj.calls] == ["network.continueRequest", "network.failRequest"]
    assert inj.pop_failures() == [URL + "page"]


def test_bidi_stays_quiet_when_the_browser_is_already_gone() -> None:
    inj = _BidiInjector([WebHeaders(values={"X-A": "1"})], fail=True)
    inj._ws = None
    inj._on_blocked(_blocked(URL + "page"))
    assert inj.pop_failures() == []


def test_bidi_dispatch_resolves_a_waiting_call_and_survives_a_late_reply() -> None:
    inj = _BidiInjector([WebHeaders(values={"X-A": "1"})])
    done = threading.Event()
    inj._waiting[7] = done
    inj._dispatch({"id": 7, "type": "success", "result": {}})
    assert done.is_set()
    # The caller's timeout already removed its entry: a late reply is dropped, never a KeyError.
    inj._dispatch({"id": 8, "type": "success", "result": {}})


def test_bidi_dispatch_hands_a_blocked_request_to_the_handler() -> None:
    inj = _BidiInjector([WebHeaders(values={"X-A": "1"})])
    inj._dispatch({"method": "network.beforeRequestSent", "params": _blocked(URL + "page")})
    deadline = time.monotonic() + 5
    while not inj.calls and time.monotonic() < deadline:
        time.sleep(0.01)
    assert [m for m, _ in inj.calls] == ["network.continueRequest"]


def test_bidi_attach_forgets_the_previous_browsers_state() -> None:
    inj = _BidiInjector([WebHeaders(values={"X-A": "1"})])
    inj._failures.append("http://gone/")
    inj._injected[("GET", "http://gone/")] = {"X-A"}
    inj._reset()
    assert inj.pop_failures() == []
    assert inj.injected_names("GET", "http://gone/") == []
