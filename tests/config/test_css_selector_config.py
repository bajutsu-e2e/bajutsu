"""A `css` selector in a target's config: the readiness wait resolves it, and a non-web target refuses it (BE-0542)."""

from __future__ import annotations

import pytest
from _fakes.elements import el

from bajutsu.common.config import load_config, resolve
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake.fake_driver import FakeDriver
from bajutsu.common.platform_lifecycle.readiness import await_ready

_SUBJECT = {
    "web": "{url: 'http://127.0.0.1:1/'",
    "ios": "{id: com.x",
    "android": "{id: com.x",
}


def _config(platform: str, *, start_when: str | None = None, interrupts: str | None = None) -> str:
    subject = _SUBJECT[platform] + (f", startWhen: {start_when}" if start_when else "") + "}"
    hooks = f"    hooks: {{interrupts: {interrupts}}}\n" if interrupts else ""
    return f"targets:\n  t:\n    platform: {platform}\n    subject: {subject}\n{hooks}"


_START_WHEN = "{exists: {css: '.ready'}}"
_INTERRUPTS = "[{condition: {exists: {css: '.modal'}}, steps: [{tap: {id: close}}]}]"


def _driver() -> FakeDriver:
    return FakeDriver([el("a"), el("b")])


def test_start_when_css_passes_once_it_matches() -> None:
    d = _driver()
    d.css_matches[".ready"] = [el("x")]
    result = await_ready(d, timeout=1.0, poll_init=0.01, poll_max=0.02, ready_sel={"css": ".ready"})
    assert result.ready and result.signal == "readyWhen"


def test_start_when_css_times_out_when_nothing_matches() -> None:
    # Two elements on screen would satisfy the count fallback, so a timeout proves `css` was used.
    result = await_ready(
        _driver(), timeout=0.2, poll_init=0.01, poll_max=0.02, ready_sel={"css": ".never"}
    )
    assert not result.ready and result.signal == "timeout"


def test_start_when_invalid_css_fails_naming_the_string() -> None:
    d = _driver()
    d.invalid_css.add("[[")
    with pytest.raises(base.SelectorError, match=r"startWhen css '\[\['"):
        await_ready(d, timeout=1.0, poll_init=0.01, poll_max=0.02, ready_sel={"css": "[["})


@pytest.mark.parametrize("platform", ["ios", "android"])
@pytest.mark.parametrize(
    ("kwargs", "where"),
    [
        ({"start_when": _START_WHEN}, "subject.startWhen"),
        ({"interrupts": _INTERRUPTS}, "hooks.interrupts[0]"),
    ],
)
def test_a_non_web_config_refuses_css(platform: str, kwargs: dict[str, str], where: str) -> None:
    with pytest.raises(ValueError, match=r"`css` selector is web-only") as exc:
        load_config(_config(platform, **kwargs))
    assert where in str(exc.value)


def test_a_web_config_accepts_css_in_start_when_and_interrupts() -> None:
    cfg = load_config(_config("web", start_when=_START_WHEN, interrupts=_INTERRUPTS))
    assert resolve(cfg, "t").start_when == {"css": ".ready"}


def test_non_css_start_when_still_loads_off_the_web() -> None:
    cfg = load_config(_config("ios", start_when="{exists: {id: home.title}}"))
    assert resolve(cfg, "t").start_when == {"id": "home.title"}


def test_platform_schema_flag_matches_the_backend_capabilities() -> None:
    from bajutsu.common import backends
    from bajutsu.common.config.schema.platform.registry import PLATFORM_SCHEMAS

    for platform, actuators in backends.PLATFORMS.items():
        implemented = [a for a in actuators if a in backends.IMPLEMENTED]
        advertised = {
            base.Capability.CSS_SELECTOR in backends.capabilities_for(a) for a in implemented
        }
        assert advertised <= {PLATFORM_SCHEMAS[platform].css_selector}, platform
