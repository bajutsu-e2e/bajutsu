"""Which WebView source each platform's lease gets (BE-0482)."""

from __future__ import annotations

from collections.abc import Callable

from _runner import _eff, _web_eff

from bajutsu.common.config import Effective
from bajutsu.common.drivers.webview import WebViewBridge
from bajutsu.common.platform_lifecycle import WebEnvironment
from bajutsu.common.platform_lifecycle.environments.ios import _DeviceEnvironment
from bajutsu.common.platform_lifecycle.webview_source import (
    NO_WEBVIEW_SOURCE,
    WebViewSource,
    http_bridge_source,
)


def test_http_bridge_source_reserves_a_port_and_dials_the_host_port_that_reaches_it() -> None:
    reached: list[int] = []
    closed: list[int] = []

    def reach(_eff: Effective, port: int) -> tuple[int, Callable[[], None]]:
        reached.append(port)
        return port + 7, lambda: closed.append(port)

    webview = http_bridge_source(reach, _eff())
    source, device_port, release = webview
    assert device_port is not None and reached == [device_port]
    assert isinstance(source, WebViewBridge) and source.port == device_port + 7
    release()
    assert closed == [device_port]


def test_the_simulator_gets_the_http_bridge_on_its_own_port() -> None:
    source, device_port, _ = _DeviceEnvironment("fake", "U").webview_source(_eff())
    assert isinstance(source, WebViewBridge) and source.port == device_port


def test_the_web_backend_has_no_webview_source() -> None:
    env = WebEnvironment("playwright")
    assert env.webview_source(_web_eff(base_url="http://x/")) is NO_WEBVIEW_SOURCE


def _reach(_eff: Effective, port: int) -> tuple[int, Callable[[], None]]:
    return port, lambda: None


def test_http_bridge_source_launches_the_app_with_the_secret_its_client_presents() -> None:
    # The in-app bridge is a listener any co-resident process can reach, so the port is never sent
    # without the secret the bridge then requires — and the client holds that same secret.
    webview = http_bridge_source(_reach, _eff())
    assert isinstance(webview.source, WebViewBridge)
    assert len(webview.source.token) >= 32
    assert webview.launch_env() == {
        "BAJUTSU_WEBVIEW_PORT": str(webview.device_port),
        "BAJUTSU_WEBVIEW_TOKEN": webview.source.token,
    }


def test_each_lease_gets_its_own_secret() -> None:
    first, second = http_bridge_source(_reach, _eff()), http_bridge_source(_reach, _eff())
    assert isinstance(first.source, WebViewBridge) and isinstance(second.source, WebViewBridge)
    assert first.source.token != second.source.token


def test_a_source_the_app_binds_nothing_for_adds_no_launch_env() -> None:
    assert NO_WEBVIEW_SOURCE.launch_env() == {}


def test_a_source_with_no_secret_of_its_own_names_the_port_alone() -> None:
    # Only the HTTP bridge client holds a secret to hand the app; a port from any other source is
    # still announced, and the in-app bridge then refuses every request rather than serve it open.
    assert WebViewSource(None, 4321, lambda: None).launch_env() == {"BAJUTSU_WEBVIEW_PORT": "4321"}
