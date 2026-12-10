"""The `maestro` actuator: Android, read and driven through Maestro behind the transport seam.

The driver reads Maestro's view hierarchy, resolves a selector in the shared base layer, and acts
with one-command flows at the resolved point. Maestro never chooses among candidates: an ambiguous
selector fails in `resolve_unique` exactly as on every other backend. What Maestro's commands lack
goes through the `adb shell` side channel, which never contends for UI automation.

Every transport call ends one of three ways (BE-0339's rule for the adb actuator): a request that
never left is retried once on a fresh transport; a request that left with no reply is logged and
treated as landed, never resent; and a reply naming an error fails the step.
"""

from __future__ import annotations

import logging
import math
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TypeVar

from bajutsu.common.backend_cli import adb
from bajutsu.common.drivers import base
from bajutsu.common.drivers.actuation import Actuation, ActuationLog, Drained
from bajutsu.common.drivers.adb import _parse_wm_size
from bajutsu.common.drivers.coordinate_tree import CoordinateTreeDriver
from bajutsu.common.evidence import intervals

from . import flows, hierarchy
from .errors import MaestroActUncertain, MaestroTransportError
from .shell import ShellChannel
from .transport import MaestroTransport

logger = logging.getLogger("bajutsu.common.drivers.maestro")

_UNIT = "pixel"
# How long one flow may run before the request counts as uncertain. A tap took 1.5 s at worst on
# the MCP transport and 8 s on the CLI in step 0, so this leaves room for a slow device.
FLOW_TIMEOUT_S = 30.0
# The same non-inertial pan speed the adb actuator uses (BE-0326), so a scroll step travels the
# same distance per gesture on either actuator.
_SCROLL_SPEED_PX_PER_S = 550
_SCROLL_MIN_DURATION_MS = 400
_SWIPE_DURATION_MS = 300
_APP_FRONT_TIMEOUT_S = 30.0
_APP_FRONT_POLL_S = 0.2
_APP_FRONT_POLL_MAX_S = 1.0

_T = TypeVar("_T")


class MaestroDriver(CoordinateTreeDriver):
    """Android through Maestro: hierarchy reads and one-command flows, plus the shell side channel."""

    name = "maestro"

    def __init__(
        self,
        serial: str,
        transport: MaestroTransport,
        shell: ShellChannel,
        *,
        package: str,
        flow_timeout: float = FLOW_TIMEOUT_S,
    ) -> None:
        super().__init__()
        self.serial = serial
        self._transport = transport
        self._shell = shell
        # The app under test. Every flow names it in its `appId` header, and `leave_app` returns to it.
        self._package = package
        self._flow_timeout = flow_timeout
        self._app_stack: list[str] = []
        self._actuations = ActuationLog()
        self._screen: base.Point | None = None

    # -- the transport ----------------------------------------------------------------------------

    def _retrying(self, call: Callable[[], _T]) -> _T:
        """`call()`, retried once on a fresh transport when it failed in a way safe to repeat.

        That is a request that never reached Maestro, or a read, which changes nothing on the device.
        """
        try:
            return call()
        except MaestroTransportError as exc:
            logger.warning("maestro transport failed (%s); retrying on a fresh transport", exc)
            self._transport.close()
        try:
            return call()
        except MaestroTransportError as exc:
            raise adb.DeviceError(f"maestro transport failed twice: {exc}") from exc

    def _run(self, yaml: str) -> None:
        try:
            self._retrying(lambda: self._transport.run_flow(yaml, self._flow_timeout))
        except MaestroActUncertain as exc:
            # The gesture may have landed. Resending could land it twice, which can corrupt the rest
            # of the scenario; carrying on costs at most one failed wait if it did not.
            logger.warning(
                "maestro gave no answer for a sent flow (%s); treating it as landed", exc
            )

    def _describe(self) -> list[base.Element]:
        text = self._retrying(self._transport.hierarchy)
        try:
            return hierarchy.parse(text)
        except hierarchy.HierarchyUnreadable as exc:
            # Read as an empty tree, which the shared transient-empty retry rides over once a real
            # screen has been seen, and which fails a selector loudly otherwise.
            logger.warning("unreadable maestro hierarchy: %s", exc)
            return []

    @property
    def app_id(self) -> str:
        """The package every flow's `appId` header names: the innermost entered app, else the app."""
        return self._app_stack[-1] if self._app_stack else self._package

    def maestro_version(self) -> str:
        """The Maestro version the transport reports."""
        return self._transport.describe()

    def close(self) -> None:
        """Release the transport and Maestro's on-device driver."""
        self._transport.close()

    # -- reads ------------------------------------------------------------------------------------

    def is_tappable(self, sel: base.Selector) -> bool:
        tree = self.query()
        try:
            target = base.resolve_unique(tree, sel)
        except base.ElementNotFound:
            return False
        return base.topmost_at_point(tree, base.frame_center(target["frame"]), target) is None

    def viewport(self) -> base.Point:
        # `wm size`, not the tree's extent: a lazy list keeps rows beyond the screen in the tree.
        if self._screen is None:
            self._screen = _parse_wm_size(self._shell.display_size())
        return self._screen

    def screenshot(self, path: str) -> None:
        self._shell.screenshot(path)

    def capabilities(self) -> set[str]:
        return set(self.CAPABILITIES)

    def driver_interval(
        self,
        kind: str,
        path: Path,
        *,
        subsystem: str | None = None,
        json_path: Path | None = None,
    ) -> intervals.Interval | None:
        """A whole-scenario recording over adb, which needs no UI automation, or None for a kind."""
        del subsystem, json_path  # appTrace alone reads them, and this driver records none
        if kind == "video":
            return intervals.start_screenrecord(self.serial, path, confirm_started=True)
        if kind == "deviceLog":
            return intervals.start_logcat(self.serial, path)
        return None

    def drain_actuations(self) -> Drained:
        """The concrete actuations performed since the last drain (`ActuationReporter`)."""
        return self._actuations.drain()

    # -- gestures ---------------------------------------------------------------------------------

    def _target(self, sel: base.Selector, gesture: str, **extra: float) -> base.Point:
        el, tree = self._resolve(sel)
        base.raise_if_covered(tree, el, sel)
        point = base.frame_center(el["frame"])
        self._actuations.record(
            Actuation(
                gesture=gesture,
                via="coordinate",
                unit=_UNIT,
                points=(point,),
                frame=el["frame"],
                target=el["identifier"],
                duration_s=extra.get("duration_s"),
            )
        )
        return point

    def tap(
        self,
        sel: base.Selector,
        *,
        timeout: float | None = None,  # noqa: ARG002  # css only; preflight keeps it off here (BE-0525)
    ) -> None:
        x, y = self._target(sel, "tap")
        self._run(flows.tap(self.app_id, x, y))

    def tap_point(self, p: base.Point) -> None:
        self._actuations.record(Actuation(gesture="tap", via="coordinate", unit=_UNIT, points=(p,)))
        self._run(flows.tap(self.app_id, *p))

    def double_tap(
        self,
        sel: base.Selector,
        *,
        timeout: float | None = None,  # noqa: ARG002  # css only; preflight keeps it off here (BE-0525)
    ) -> None:
        x, y = self._target(sel, "doubleTap")
        self._run(flows.double_tap(self.app_id, x, y))

    def long_press(
        self,
        sel: base.Selector,
        duration: float,
        *,
        timeout: float | None = None,  # noqa: ARG002  # css only; preflight keeps it off here (BE-0525)
    ) -> None:
        # Maestro holds a long press for its own fixed time; `duration` is recorded, not honored.
        x, y = self._target(sel, "longPress", duration_s=duration)
        self._run(flows.long_press(self.app_id, x, y))

    def swipe(self, frm: base.Point, to: base.Point) -> None:
        self._actuations.record(
            Actuation(gesture="swipe", via="coordinate", unit=_UNIT, points=(frm, to))
        )
        self._run(flows.swipe(self.app_id, frm, to, _SWIPE_DURATION_MS))

    def scroll(self, frm: base.Point, to: base.Point) -> None:
        # A non-inertial pan (BE-0326): a long drag leaves no fling, so content stops where it ends.
        distance = math.hypot(to[0] - frm[0], to[1] - frm[1])
        duration_ms = max(_SCROLL_MIN_DURATION_MS, round(distance / _SCROLL_SPEED_PX_PER_S * 1000))
        self._actuations.record(
            Actuation(
                gesture="scroll",
                via="coordinate",
                unit=_UNIT,
                points=(frm, to),
                duration_s=duration_ms / 1000,
            )
        )
        self._run(flows.swipe(self.app_id, frm, to, duration_ms))

    def back(self) -> None:
        self._actuations.record(Actuation(gesture="back", via="key", unit=_UNIT))
        self._run(flows.back(self.app_id))

    # -- text and keys ----------------------------------------------------------------------------

    def type_text(self, text: str) -> None:
        self._actuations.record(Actuation(gesture="typeText", via="focused", unit=_UNIT))
        self._run(flows.input_text(self.app_id, text))

    def delete_text(self, count: int) -> None:
        self._actuations.record(Actuation(gesture="deleteText", via="focused", unit=_UNIT))
        self._run(flows.erase_text(self.app_id, count))

    def select_all(self, sel: base.Selector) -> None:
        # Focus through Maestro, then Ctrl+A over the side channel (BE-0265).
        self.tap(sel)
        self._actuations.record(Actuation(gesture="selectAll", via="focused", unit=_UNIT))
        self._shell.keycombination([adb.KEYCODE_CTRL_LEFT, adb.KEYCODE_A])

    def copy_selection(self, sel: base.Selector) -> None:  # noqa: ARG002  # Driver shape
        self._actuations.record(Actuation(gesture="copy", via="focused", unit=_UNIT))
        self._shell.keycombination([adb.KEYCODE_CTRL_LEFT, adb.KEYCODE_C])

    def paste(self, sel: base.Selector) -> None:
        self.tap(sel)
        self._actuations.record(Actuation(gesture="paste", via="focused", unit=_UNIT))
        self._shell.keycombination([adb.KEYCODE_CTRL_LEFT, adb.KEYCODE_V])

    def press_key(self, key: str, count: int) -> None:
        # Every `press` key over the side channel: `input keyevent` sends `count` presses in one call,
        # where Maestro would need one flow per press.
        code = adb.PRESS_KEYCODES.get(key)
        if code is None:
            raise base.UnsupportedAction(f"press {key} has no Android key code")
        self._actuations.record(
            Actuation(gesture="pressKey", via="key", unit=_UNIT, key=key, count=count)
        )
        self._shell.keyevents([code] * count)

    # -- apps and URLs ----------------------------------------------------------------------------

    def open_url(self, url: str) -> None:
        """Hand `url` to the addressed app as a `VIEW` intent, then wait for that app in front.

        Raises:
            SelectorError: Android did not deliver the intent; the reason is `am start`'s own line.
            ElementNotFound: The app never reached the foreground after accepting the intent.
        """
        package = self.app_id
        self._actuations.record(Actuation(gesture="openUrl", via="url", unit=_UNIT))
        problem = self._shell.view_intent(url, package)
        if problem is not None:
            raise base.SelectorError(f"openUrl: {package} did not receive the URL: {problem}")
        self._await_front(package)

    def enter_app(self, bundle_id: str) -> None:
        """Bring the installed package `bundle_id` forward and address it until `leave_app`.

        Raises:
            ElementNotFound: `bundle_id` has no launcher activity, or never reached the front.
        """
        self._bring_forward(bundle_id)
        self._app_stack.append(bundle_id)

    def leave_app(self) -> None:
        """Leave the innermost entered app and bring back the one beneath it.

        Raises:
            UnsupportedAction: No `app:` block is open.
            ElementNotFound: The app beneath never reached the front again.
        """
        if not self._app_stack:
            raise base.UnsupportedAction("leave_app without a matching enter_app")
        self._app_stack.pop()
        self._bring_forward(self.app_id)

    def _bring_forward(self, package: str) -> None:
        component = self._shell.launcher_component(package)
        if component is None:
            raise base.ElementNotFound(
                f"app: no launcher activity for {package!r} (is it installed?)"
            )
        self._shell.launch(component)
        self._await_front(package)

    def _await_front(self, package: str) -> None:
        for _ in base.deadline_ticks(
            _APP_FRONT_TIMEOUT_S, _APP_FRONT_POLL_S, _APP_FRONT_POLL_MAX_S
        ):
            try:
                if package in self._shell.resumed_packages():
                    return
            except (subprocess.CalledProcessError, OSError, adb.DeviceError) as exc:
                logger.debug("activity dump unreadable while waiting for %s: %s", package, exc)
        raise base.ElementNotFound(
            f"app did not reach the foreground within {_APP_FRONT_TIMEOUT_S:g}s: {package!r}"
        )

    # -- not on this actuator ---------------------------------------------------------------------

    def goto(self, url: str) -> None:  # noqa: ARG002  # Driver shape
        raise base.UnsupportedAction("navigate is web-backend-only; Android uses openUrl")

    def set_viewport(self, width: int, height: int, timeout: float) -> None:  # noqa: ARG002  # Driver shape
        raise base.UnsupportedAction("setViewport is web-backend-only; a device's screen is fixed")

    def pinch(self, sel: base.Selector, scale: float) -> None:  # noqa: ARG002  # Driver shape
        raise base.UnsupportedAction("pinch needs two fingers, which the maestro actuator lacks")

    def rotate(self, sel: base.Selector, radians: float) -> None:  # noqa: ARG002  # Driver shape
        raise base.UnsupportedAction("rotate needs two fingers, which the maestro actuator lacks")

    def select_option(self, sel: base.Selector, option: str) -> None:  # noqa: ARG002  # Driver shape
        raise base.UnsupportedAction("selectOption is web-backend-only")

    def choose_files(self, sel: base.Selector, files: Sequence[base.UploadFile]) -> None:  # noqa: ARG002  # Driver shape
        raise base.UnsupportedAction(
            "chooseFiles is web-backend-only, for a file input; Android has no file input to fill"
        )

    def read_attributes(
        self,
        reads: Sequence[tuple[base.Selector, str]],  # noqa: ARG002  # Driver shape
    ) -> list[str | None | base.SelectorError]:
        raise base.UnsupportedAction("element attributes are web-backend-only")

    def query_css(
        self,
        css: Sequence[str],  # noqa: ARG002  # Driver shape
    ) -> list[list[base.Element] | base.SelectorError]:
        raise base.UnsupportedAction("CSS selectors are web-backend-only")

    def set_picker_value(self, sel: base.Selector, value: str) -> None:  # noqa: ARG002  # Driver shape
        raise base.UnsupportedAction(
            "a picker wheel needs the resident server, which the maestro actuator never starts"
        )

    def select_photos(self, indices: list[int], *, timeout: float) -> None:  # noqa: ARG002  # Driver shape
        raise base.UnsupportedAction(
            "selectPhotos needs each node's package, which Maestro's hierarchy leaves out"
        )

    def handle_system_alert(self, sel: base.Selector, timeout: float) -> None:  # noqa: ARG002  # Driver shape
        raise base.UnsupportedAction("handleSystemAlert is iOS-only; tap Android's dialog instead")

    def system_alert_labels(self) -> list[str]:
        return []

    def dismiss_blocking_tip(self, tree: list[base.Element] | None = None) -> bool:  # noqa: ARG002  # Driver shape
        return False

    def notification_banner_frame(self) -> base.Frame | None:
        return None

    HOST_OS: frozenset[str] | None = None

    # The adb set minus every token with no route beside Maestro. PICKER_WHEEL and RENDER_GRID need
    # the resident server, MULTI_TOUCH needs root for its only route, SELECT_PHOTOS finds the picker
    # by each node's package (absent from Maestro's hierarchy), DEVICE_GROUP would run one MCP server
    # per member against one viewer port, APP_TRACE is a tag-filtered logcat this driver's intervals
    # do not record, and HANDLE_NOTIFICATION_BANNER waits for an observed heads-up banner. Device control, permissions, and evidence stay: the
    # environment serves them over adb, outside the driver.
    CAPABILITIES = (
        frozenset(
            {
                base.Capability.QUERY,
                base.Capability.ELEMENTS,
                base.Capability.SCREENSHOT,
                base.Capability.TEXT_SELECTION,
                base.Capability.DC_SET_LOCATION,
                base.Capability.DC_CLIPBOARD,
                base.Capability.DC_PUSH,
                base.Capability.DC_FOREGROUND,
                base.Capability.DC_BACKGROUND,
                base.Capability.DC_STATUS_BAR,
                base.Capability.APP_CONTEXT,
                base.Capability.OPEN_URL,
                base.Capability.VIDEO,
                base.Capability.DEVICE_LOG,
            }
        )
        | base.ANDROID_PERMISSION_CAPABILITIES
        | base.PRESS_KEY_CAPABILITIES
    )
