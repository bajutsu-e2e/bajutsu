"""The strategies that pose a foldable simulator's hinge for `setPosture` (BE-0582).

A strategy poses the device and reads the angle back. The target's `posture.strategy` names it, and
selection never falls back to another: a route that cannot run fails the step with its own reason
rather than posing the device through a route the config did not name.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol, cast

from bajutsu.common.drivers import base
from bajutsu.common.scenario import PostureStrategyName


class PostureStrategy(Protocol):
    """One route to a foldable simulator's hinge."""

    name: str

    def set(self, angle: float) -> None:
        """Pose the hinge at *angle* degrees.

        Raises:
            base.UnsupportedAction: The route cannot run on this device or toolchain.
        """
        raise NotImplementedError

    def get(self) -> float:
        """The hinge angle in degrees, as the route reads it back."""
        raise NotImplementedError


class XcuitestHingeStrategy:
    """Pose the hinge through the runner's `XCUIDevice.hinge` (needs the iOS 27.3 runtime).

    The lease's own driver serves it, so the driver is read at call time, since the control is built
    before a lease has one.
    """

    name = "xcuitest-hinge"

    def __init__(self, driver: Callable[[], base.Driver | None]) -> None:
        self._driver = driver

    def set(self, angle: float) -> None:
        cast("Callable[[float], float]", self._route("set_posture"))(angle)

    def get(self) -> float:
        return cast("Callable[[], float]", self._route("get_posture"))()

    def _route(self, method: str) -> Callable[..., object]:
        call = getattr(self._driver(), method, None)
        if not callable(call):
            raise base.UnsupportedAction("setPosture needs the XCUITest runner")
        return cast("Callable[..., object]", call)


def select_posture_strategy(
    name: PostureStrategyName, *, driver: Callable[[], base.Driver | None]
) -> PostureStrategy:
    """The strategy a target's `posture.strategy` names.

    Args:
        name: The configured strategy.
        driver: The lease's driver, read when a strategy needs the runner.

    Raises:
        ValueError: *name* is not a known strategy.
    """
    if name == "xcuitest-hinge":
        return XcuitestHingeStrategy(driver)
    raise ValueError(f"unknown posture strategy: {name!r}")
