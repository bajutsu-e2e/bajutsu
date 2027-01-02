"""Shared stand-ins for the CLI's pre-launch gates."""

from __future__ import annotations

from types import ModuleType

import pytest


def skip_launch_hooks(monkeypatch: pytest.MonkeyPatch, module: ModuleType) -> None:
    """Make *module*'s launch-hook gate start nothing.

    *module* is the one whose global the command resolves: `bajutsu.cli._shared`, or a command
    module that imported the name.
    """
    monkeypatch.setattr(module, "_start_hooks_or_exit", lambda *_a, **_k: None)
