"""The defaults a driver inherits for every operation its backend does not offer."""

# The parameters are the `Driver` shape; a default ignores them.
# ruff: noqa: ARG002

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import ClassVar

from ._shared import Frame, Point
from .element import Element
from .selector import Selector
from .selector_error import SelectorError
from .unsupported_action import UnsupportedAction
from .upload_file import UploadFile


class UnsupportedOperations:
    """`Driver` methods that refuse, or answer "nothing there", until a backend overrides them.

    A driver overrides only what its backend supports, and words each refusal in `UNSUPPORTED`,
    keyed by method name. The opportunistic reads (`system_alert_labels`,
    `notification_banner_frame`, `dismiss_blocking_tip`) answer empty instead of raising, since the
    runner calls them on every backend.
    """

    UNSUPPORTED: ClassVar[Mapping[str, str]] = {}

    def _unsupported(self, method: str) -> UnsupportedAction:
        fallback = f"{method} is not supported by {type(self).__name__}"
        return UnsupportedAction(self.UNSUPPORTED.get(method, fallback))

    def __init_subclass__(cls) -> None:
        """Refuse a driver whose `UNSUPPORTED` is stale, or silent about a default it inherits."""
        super().__init_subclass__()
        # The opportunistic reads answer empty on every backend, so they word no refusal.
        empty = {"system_alert_labels", "notification_banner_frame", "dismiss_blocking_tip"}
        defaults = {
            name
            for name, value in vars(UnsupportedOperations).items()
            if callable(value) and not name.startswith("_")
        }
        if stray := set(cls.UNSUPPORTED) - defaults:
            raise TypeError(f"{cls.__name__}.UNSUPPORTED words no default: {sorted(stray)}")
        kept = {n for n in defaults if getattr(cls, n) is getattr(UnsupportedOperations, n)}
        if silent := kept - set(cls.UNSUPPORTED) - empty:
            raise TypeError(f"{cls.__name__} neither implements nor refuses: {sorted(silent)}")

    def double_tap(self, sel: Selector, *, timeout: float | None = None) -> None:
        raise self._unsupported("double_tap")

    def long_press(self, sel: Selector, duration: float, *, timeout: float | None = None) -> None:
        raise self._unsupported("long_press")

    def swipe(self, frm: Point, to: Point) -> None:
        raise self._unsupported("swipe")

    def scroll(self, frm: Point, to: Point) -> None:
        raise self._unsupported("scroll")

    def back(self) -> None:
        raise self._unsupported("back")

    def goto(self, url: str) -> None:
        raise self._unsupported("goto")

    def open_url(self, url: str) -> None:
        raise self._unsupported("open_url")

    def set_viewport(self, width: int, height: int, timeout: float) -> None:
        raise self._unsupported("set_viewport")

    def pinch(self, sel: Selector, scale: float) -> None:
        raise self._unsupported("pinch")

    def rotate(self, sel: Selector, radians: float) -> None:
        raise self._unsupported("rotate")

    def delete_text(self, count: int) -> None:
        raise self._unsupported("delete_text")

    def select_all(self, sel: Selector) -> None:
        raise self._unsupported("select_all")

    def copy_selection(self, sel: Selector) -> None:
        raise self._unsupported("copy_selection")

    def paste(self, sel: Selector) -> None:
        raise self._unsupported("paste")

    def press_key(self, key: str, count: int) -> None:
        raise self._unsupported("press_key")

    def select_option(self, sel: Selector, option: str) -> None:
        raise self._unsupported("select_option")

    def choose_files(self, sel: Selector, files: Sequence[UploadFile]) -> None:
        raise self._unsupported("choose_files")

    def read_attributes(
        self, reads: Sequence[tuple[Selector, str]]
    ) -> list[str | None | SelectorError]:
        raise self._unsupported("read_attributes")

    def query_css(self, css: Sequence[str]) -> list[list[Element] | SelectorError]:
        raise self._unsupported("query_css")

    def set_picker_value(self, sel: Selector, value: str) -> None:
        raise self._unsupported("set_picker_value")

    def select_photos(self, indices: list[int], *, timeout: float) -> None:
        raise self._unsupported("select_photos")

    def handle_system_alert(self, sel: Selector, timeout: float) -> None:
        raise self._unsupported("handle_system_alert")

    def enter_app(self, bundle_id: str) -> None:
        raise self._unsupported("enter_app")

    def leave_app(self) -> None:
        raise self._unsupported("leave_app")

    def screenshot(self, path: str) -> None:
        raise self._unsupported("screenshot")

    def system_alert_labels(self) -> list[str]:
        return []

    def notification_banner_frame(self) -> Frame | None:
        return None

    def dismiss_blocking_tip(self, tree: list[Element] | None = None) -> bool:
        return False
