"""The lifecycle answers of a platform with nothing to add, shared by every concrete environment."""

# The parameters are the `Environment` shape; a default ignores them.
# ruff: noqa: ARG002

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable

from bajutsu.common.config import Effective
from bajutsu.common.crawl_seams import AliveCheck, ClearBlocking, Recover
from bajutsu.common.drivers import base
from bajutsu.common.evidence import intervals
from bajutsu.common.orchestrator import DeviceControl
from bajutsu.common.platform_lifecycle.prestart import Prestart
from bajutsu.common.platform_lifecycle.protocols import CollectorHost


class _BaseEnvironment(ABC):
    """No-op defaults for the `RunEnvironment` / `CrawlEnvironment` methods a platform may decline.

    Each answer reads as "no such thing here": no device, nothing to bridge, no warm resident, no
    crash evidence, no in-lane recovery. A concrete environment overrides only what differs. The
    contract of each method is documented on the protocol.
    """

    @abstractmethod
    def teardown(self, driver: base.Driver, eff: Effective) -> None:
        """Release what the lease holds; every platform has its own answer, so there is no default."""

    def resolve_device(self, udid: str) -> str:
        return udid

    def captures_video(self) -> bool:
        return False

    def device_catalog(self) -> dict[str, dict[str, str]]:
        return {}

    def observes_network_via_driver(self) -> bool:
        return False  # the app reports to an external collector

    def records_video_up_front(self) -> bool:
        return False

    def request_prestart(self, request: Prestart) -> None:
        """Ignored: only the XCUITest Simulator's warm path prestarts on request (BE-0586)."""
        del request  # no other platform has a warm path to start early

    def prestarted_intervals(self) -> list[intervals.Interval]:
        return []

    def bridge_collector(self, port: int) -> Callable[[], None]:
        return lambda: None  # the app already reaches the host's loopback, or none is collecting

    def collector_host(self, eff: Effective) -> CollectorHost:
        return CollectorHost()

    def reach_device_port(self, eff: Effective, port: int) -> tuple[int, Callable[[], None]]:
        return port, lambda: None  # nothing between the host and the port to bridge

    def mirrors_collector_port_on_device(self) -> bool:
        return False

    def controller(self, eff: Effective) -> DeviceControl | None:
        return None

    def end_member(self, driver: base.Driver, eff: Effective) -> None:
        return None

    def end_lease(self, driver: base.Driver, eff: Effective) -> None:
        self.teardown(driver, eff)  # no warm resident: a lease's end is its full teardown (BE-0291)

    def has_reusable_resident(self) -> bool:
        return False  # BE-0291

    def request_device_replacement(self) -> None:
        # Only a lifecycle that can mint a device serves this; the rest keep the crash retry's
        # forced erase or bare respawn as their strongest rung (BE-0354).
        return None

    def replaced_device(self) -> str | None:
        return None

    def take_crash_snapshot(self) -> Callable[[], list[tuple[str, bytes]]]:
        return list  # no host-side runner whose output or crash report to copy (BE-0421)

    def app_crash_artifacts(self) -> list[tuple[str, bytes]]:
        return []  # BE-0424

    def app_crash_tombstone(self) -> list[tuple[str, bytes]]:
        return []  # only Android has a tombstone to pull (BE-0424)

    def crawl_aliveness(self) -> AliveCheck | None:
        return None  # the engine reads the accessibility tree for crash detection

    def crawl_recover(self) -> Recover | None:
        return None  # no in-lane recovery: a wedged device surfaces as a DeviceError

    def crawl_dialog_clearer(self) -> ClearBlocking | None:
        return None  # OS prompts are handled by the optional alert guard, wired by the CLI
