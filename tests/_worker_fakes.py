"""Shared stand-ins for the `bajutsu worker` seams that tests replace."""

from __future__ import annotations

from typing import Any

import pytest

from bajutsu.serve.cli import worker as worker_mod
from bajutsu.serve.cli import worker_http


def fake_advertised_capabilities(
    monkeypatch: pytest.MonkeyPatch, caps: tuple[str, ...] = ("platform:ios",)
) -> None:
    """Fix the worker's startup capability set, so no test shells out to `simctl` or `devicectl`."""
    monkeypatch.setattr(worker_mod, "_advertised_capabilities", lambda *_a, **_k: list(caps))


def answer_posts(monkeypatch: pytest.MonkeyPatch, code: int = 200, body: Any = None) -> None:
    """Answer every control-plane POST with *code* and *body* (an empty object by default)."""
    reply = {} if body is None else body
    monkeypatch.setattr(worker_http, "post_json", lambda *_a, **_k: (code, reply))
