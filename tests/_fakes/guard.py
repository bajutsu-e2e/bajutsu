"""Fake drivers and rules for the alert-guard and screenshot paths."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver, ResolvingFakeDriver
from bajutsu.common.orchestrator.types import ResolvedAlertRule


class ShotDriver(FakeDriver):
    """A FakeDriver whose screenshot writes real PNG bytes, so callers that read the
    capture back (the alert guard, the crawl guide's vision path) get an image."""

    def screenshot(self, path: str) -> None:
        Path(path).write_bytes(b"\x89PNG\r\n\x1a\n fake")
        self.actions.append(("screenshot", path))


# The dismissive button `AlertingDriver` shows by default; every guard test that does not care which
# button it is names this one.
GUARD_LABEL = "Not Now"


def guard_rule(
    label: str = GUARD_LABEL,
    *,
    identifying: tuple[str, ...] | None = None,
    native: bool = True,
    in_tree: bool = True,
) -> ResolvedAlertRule:
    """The rule a guard test declares so that `label` may be tapped.

    BE-0406 made `rules` the guard's only declaration, so a test that used to hand it a candidate
    label names a resolved rule instead. Identified by the label it taps alone, which is exactly what
    `AlertingDriver`'s single-button prompt offers; both answer surfaces are armed by default, since
    most tests care which path acted rather than which one was permitted to.
    """
    return ResolvedAlertRule(
        identifying_labels=frozenset(identifying or (label,)),
        tap_label=label,
        native=native,
        in_tree=in_tree,
    )


class AlertingDriver(ResolvingFakeDriver):
    """A fake showing one SpringBoard prompt the backend answers inside its next resolving read.

    The way a test makes the reactive guard actually *clear* something: since BE-0461 the backend
    answers the alert where a request reads the screen, so the prompt is seeded where that read finds
    it (`system_alert_buttons`). It is answered whatever policy was pushed — the tests driving
    `run_scenario` directly push none — and answering it runs `on_dismiss`, which is where a test
    scripts what the screen does next. A `handleSystemAlert` step's own tap answers it the same way.
    """

    def __init__(
        self,
        screen: list[base.Element] | None = None,
        *,
        label: str = GUARD_LABEL,
        on_dismiss: Callable[[AlertingDriver], None] | None = None,
    ) -> None:
        super().__init__(screen if screen is not None else [])
        self._on_dismiss = on_dismiss
        self._label = label
        self.dismissals = 0
        self.system_alert_buttons = [
            {
                "identifier": None,
                "label": label,
                "traits": ["button"],
                "value": None,
                "frame": (0.0, 0.0, 10.0, 10.0),
                "nativeZ": None,
            }
        ]

    def handle_system_alert(self, sel: base.Selector, timeout: float) -> None:
        super().handle_system_alert(sel, timeout)
        self._dismiss()

    def _resolve_springboard(self) -> tuple[base.DrainedInterruptions, bool]:
        labels = self.system_alert_labels()
        if not labels:
            return base.DrainedInterruptions.empty(), True
        self._record("resolve_press", self._label)
        self._dismiss()
        return self._answered(self._label, labels, "native"), False

    def _dismiss(self) -> None:
        self.dismissals += 1
        self.system_alert_buttons = []  # answered, so the next read finds no alert
        if self._on_dismiss is not None:
            self._on_dismiss(self)
