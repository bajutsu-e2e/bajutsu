"""Pick the handoff responder a `record` invocation gets, and read stdin under a deadline."""

from __future__ import annotations

import contextlib
import select
import sys
import threading

from bajutsu.common.handoff import Handoff
from bajutsu.common.native_windows import is_native_windows

from ._shared import Say


def _read_line_bounded(timeout: float) -> str | None:
    """Read one line from stdin, waiting at most *timeout* seconds; None on timeout or EOF."""
    if is_native_windows():
        return _read_line_in_thread(timeout)
    try:
        ready, _, _ = select.select([sys.stdin], [], [], timeout)
    except (OSError, ValueError):
        return None  # stdin has no waitable fd (closed / not a real stream): treat as no responder
    if not ready:
        return None
    line = sys.stdin.readline()
    return line if line else None  # readline == "" means EOF (the write end closed)


def _read_line_in_thread(timeout: float) -> str | None:
    """`_read_line_bounded` for native Windows, where `select` takes only sockets.

    A read that outlasts *timeout* stays blocked in its thread and would take the next line typed.
    That is harmless here: a timed-out handoff cancels the `record`.
    """
    lines: list[str] = []

    def read() -> None:
        # stdin closed or not a real stream: no line, as `_read_line_bounded` reports it.
        with contextlib.suppress(OSError, ValueError):
            lines.append(sys.stdin.readline())

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    reader.join(timeout)
    return lines[0] or None if lines else None


def make_handoff(mode: str, *, say: Say) -> Handoff | None:
    """The handoff responder for a `record` invocation, or None when there is no responder.

    `auto` (the default) is interactive when stdin is a TTY, else None — so CI, with no human,
    gets the clean labeled failure. `prompt` / `stream` force the terminal / `serve` responder;
    `off` forces no responder. An unknown mode raises rather than silently degrading to `auto`,
    so a typo (`--handoff promt`) fails loudly instead of quietly changing whether `record` can pause.
    """
    # Imported in the body, not at module load: both responders call `_read_line_bounded` above,
    # so rule 5 breaks the cycle the split creates on the factory's single edge rather than on
    # each responder's.
    from .prompt_handoff import PromptHandoff
    from .stream_handoff import StreamHandoff

    if mode == "off":
        return None
    if mode == "prompt":
        return PromptHandoff(say)
    if mode == "stream":
        return StreamHandoff()
    if mode == "auto":
        return PromptHandoff(say) if sys.stdin.isatty() else None
    raise ValueError(f"unknown handoff mode: {mode!r} (expected auto | prompt | stream | off)")
