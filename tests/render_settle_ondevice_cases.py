"""The on-device cases of BE-0547, shared by the iOS and Android modules.

Each case drives the real capture of one backend against the showcase app, whose focused search
field blinks a caret: motion of the screen's own that an exact checksum cannot tell from scrolling.
The showcase has no screen that animates in full, so the failing wait uses thresholds strict enough
to count the caret as large motion.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from bajutsu.common.config import Effective, load_config_file, resolve, resolve_preconditions
from bajutsu.common.drivers import base
from bajutsu.common.orchestrator.actions.handlers import scroll
from bajutsu.common.orchestrator.waits import ActuationMark, WaitTrace, wait_render_settled
from bajutsu.common.platform_lifecycle import environment_for
from bajutsu.common.scenario import RenderSettle

_CONFIG = Path("demos/showcase/showcase.config.yaml")


class RealClock:
    def now(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


class Showcase:
    """The showcase app launched on one device, with the driver that reaches it."""

    def __init__(
        self,
        actuator: str,
        udid: str,
        target: str,
        *,
        adjust: Callable[[Effective], Effective] = lambda eff: eff,
    ) -> None:
        self.eff = adjust(
            resolve(load_config_file(_CONFIG), target).rebased(
                _CONFIG.parent.resolve(), confine=False
            )
        )
        self.env = environment_for(actuator, udid)
        self.driver: Any = self.env.start(
            self.eff, resolve_preconditions(self.eff), extra_env={"SHOWCASE_UITEST": "1"}
        )
        self.wait({"idMatches": ["stable.row.1", "stable_row_1"]})

    def close(self) -> None:
        self.env.teardown(self.driver, self.eff)

    def wait(self, sel: base.Selector) -> base.Element:
        deadline = time.monotonic() + 30
        while True:
            try:
                return base.resolve_unique(self.driver.query(), sel)
            except base.ElementNotFound:
                if time.monotonic() > deadline:
                    raise

    def tap(self, sel: base.Selector) -> ActuationMark:
        self.wait(sel)
        self.driver.tap(sel)
        return ActuationMark(self.driver.render_clock_ms(), time.monotonic())

    def focus_search(self) -> None:
        self.tap({"label": "Search", "traits": ["button"]})
        self.tap({"idMatches": ["search.field", "search_field"]})
        # The keyboard's own entrance must be over before the caret is the only motion left.
        ok, reason = wait_render_settled(self.driver, RenderSettle(), 15, RealClock())
        assert ok, reason


def check_a_wait_returns_once_a_transition_ends(app: Showcase) -> None:
    mark = app.tap({"idMatches": ["stable.row.1", "stable_row_1"]})
    trace = WaitTrace()

    ok, reason = wait_render_settled(
        app.driver, RenderSettle(), 15, RealClock(), mark=mark, trace=trace
    )

    assert ok, reason
    app.wait({"idMatches": ["horse.title", "horse_title"]})


def check_a_wait_fails_naming_the_area_that_keeps_changing(app: Showcase) -> None:
    app.focus_search()
    # A blink every half second or so cannot leave a 2 s window quiet at this area.
    strict = RenderSettle(onsetArea=0.00001, quietArea=0.00001, quietWindow=2.0)

    ok, reason = wait_render_settled(app.driver, strict, 6, RealClock())

    assert not ok, "a blinking caret passed a wait whose quiet area is below it"
    assert "of the screen still changing in" in reason, reason


def check_a_scroll_judges_a_screen_with_a_caret(app: Showcase) -> None:
    app.focus_search()
    elements = app.driver.query()
    viewport = scroll._viewport(app.driver, elements)

    first = scroll._settled_render(app.driver, elements, None, viewport)
    # Past a caret blink, so an exact checksum would have two different frames to compare.
    time.sleep(0.7)
    second = scroll._settled_render(app.driver, elements, None, viewport)

    assert isinstance(first, scroll._GridRender), "the grid did not settle beside the caret"
    assert isinstance(second, scroll._GridRender), "the grid did not settle beside the caret"
    assert scroll._same_render(first, second), "the caret alone was read as the content moving"
