"""The slice of Playwright's page the driver uses, narrow enough for a fake to satisfy."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal, Protocol

from ._keyboard import _Keyboard
from ._mouse import _Mouse


class _FileInputHandle(Protocol):
    """The slice of Playwright's element handle `chooseFiles` uses (BE-0535)."""

    def set_input_files(self, files: list[dict[str, Any]], *, timeout: float | None = None) -> None:
        """Set the files of the `<input type=file>` and fire its `input` and `change` events."""

    def dispose(self) -> None:
        """Release the handle."""

    def as_element(self) -> _FileInputHandle | None:
        """The element behind a JS handle, or None when the handle is not an element."""
        ...


class _HandlePage(Protocol):
    """The one page member `chooseFiles` adds, apart from `_Page` so only a page used for it supplies it."""

    def evaluate_handle(self, expression: str, arg: Any = None) -> _FileInputHandle:
        """A handle to the value *expression* returns, evaluated in the page with *arg*."""
        ...


class _Page(Protocol):
    # Read-only members: the driver only ever calls through them, never rebinds them. A mutable
    # attribute would be invariant, which would reject any page whose own handles are typed more
    # precisely than the protocol (BE-0388).
    @property
    def mouse(self) -> _Mouse: ...

    @property
    def keyboard(self) -> _Keyboard: ...

    def evaluate(self, expression: str) -> Any:
        """Run *expression* in the page and return its result."""

    def goto(self, url: str) -> object:
        """Navigate to *url* and wait for it to load."""

    def set_viewport_size(self, viewport_size: dict[str, int]) -> None:
        """Resize the page to *viewport_size*'s `width` and `height` in CSS pixels."""

    def wait_for_function(
        self, expression: str, *, arg: Any = None, timeout: float | None = None
    ) -> object:
        """Wait until *expression*, called with *arg*, returns a truthy value, or *timeout* ms pass."""

    def go_back(self) -> object:
        """Navigate one entry back in the session history."""

    def screenshot(self, *, path: str, timeout: float | None = None) -> object:
        """Capture the viewport to *path*, giving up after *timeout* ms."""

    def wait_for_load_state(
        self, state: Literal["domcontentloaded"], *, timeout: float | None = None
    ) -> object:
        """Wait until the current document reaches *state*."""

    def wait_for_event(
        self, event: str, *, predicate: Callable[[Any], bool], timeout: float
    ) -> object:
        """Wait for the next *event* whose argument satisfies *predicate*."""

    def on(self, event: str, handler: Callable[[Any], None]) -> None:
        """Call *handler* with the argument of every *event* the page emits."""
