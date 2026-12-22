"""What Bajutsu does differently on native Windows, and what it refuses to do there.

Web and Android runs work on Windows itself. The features that lean on POSIX process groups, file
locks, or file ownership (the server, the worker, hook commands) are refused with a pointer to
WSL2, where the Linux behavior applies unchanged. A refusal at the start beats an `AttributeError`
half way through, or a hook that nothing can stop.
"""

from __future__ import annotations

import os
import subprocess
import sys

WSL_GUIDE = "docs/start/windows.md"


def is_native_windows() -> bool:
    """Whether this process runs on Windows itself. Inside WSL2 the answer is False."""
    return os.name == "nt"


def unsupported_on_windows(feature: str) -> str | None:
    """Why *feature* cannot run on this host, or None anywhere but native Windows."""
    if not is_native_windows():
        return None
    return f"{feature} needs Linux or macOS; on Windows, run it inside WSL2 (see {WSL_GUIDE})"


def use_utf8_output() -> None:
    """Write standard output and error as UTF-8 on native Windows.

    A redirected stream otherwise takes the machine's legacy code page, which cannot encode the
    Japanese text and the symbols Bajutsu prints: `bajutsu --help | more` would end in a
    `UnicodeEncodeError`.
    """
    if not is_native_windows():
        return
    for stream in (sys.stdout, sys.stderr):
        # A test or an embedder may have swapped in a stream that has no encoding to change.
        if (reconfigure := getattr(stream, "reconfigure", None)) is not None:
            # Without `errors`, `reconfigure` resets it to strict, and standard error is meant to
            # escape what it cannot encode instead of raising.
            reconfigure(encoding="utf-8", errors=stream.errors)


def kill_process_tree(pid: int) -> None:
    """End *pid* and every process it started, on native Windows, which has no process groups."""
    subprocess.run(
        ["taskkill", "/F", "/T", "/PID", str(pid)],  # noqa: S607 — a Windows system tool
        capture_output=True,
        check=False,
    )
