"""A stand-in for the Simulator log stream."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

if TYPE_CHECKING:
    from bajutsu.common.drivers.xcuitest.touch_log import TouchVerdict


class FakeTouchMonitor:
    """Stands in for the Simulator log stream (BE-0462), which the gate has none of.

    `verdicts` answers each synthesis id; an id it does not name is `delivered`.
    """

    def __init__(
        self, command: list[str] | None = None, journal: Path | None = None, **verdicts: str
    ) -> None:
        self.command = command
        self.journal = journal
        self.verdicts = dict(verdicts)
        self.asked: list[str] = []
        self.started = self.stopped = False

    def start(self) -> None:
        self.started = True

    @property
    def alive(self) -> bool:
        return self.started and not self.stopped

    def await_serving(self) -> None:
        pass

    def verdict(self, synthesis_id: str) -> TouchVerdict:
        self.asked.append(synthesis_id)
        return cast("TouchVerdict", self.verdicts.get(synthesis_id, "delivered"))

    def stop(self) -> None:
        self.stopped = True


def stub_touch_monitor(node: pytest.Item, monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace the log stream for *node*, unless *node* drives a real Simulator.

    An on-device test keeps the real monitor: the stub would answer `delivered` for every touch.
    """
    if node.get_closest_marker("ondevice") is not None:
        return
    from bajutsu.common.platform_lifecycle.environments.xcuitest import xcuitest_environment

    monkeypatch.setattr(xcuitest_environment, "TouchMonitor", FakeTouchMonitor)
