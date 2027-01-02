"""Shared stand-in for the `http` step's network call."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from bajutsu.common.orchestrator.actions.handlers import http as http_handler


def fake_http_send(monkeypatch: pytest.MonkeyPatch, send: Callable[..., Any]) -> None:
    """Route the `http` step's request through *send* instead of the network."""
    monkeypatch.setattr(http_handler, "_send", send)
