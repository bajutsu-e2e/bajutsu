"""Typed narrowing of values out of JSON documents and log records."""

from __future__ import annotations

import logging
from typing import Any


def log_field(record: logging.LogRecord, name: str) -> object:
    """One structured `extra=` field off a log record.

    `logging.LogRecord` declares no such attribute — the logging module sets it on the instance — so
    the read goes through `getattr` rather than a suppression at every assertion (BE-0388).
    """
    return getattr(record, name)


def json_obj(value: object) -> dict[str, Any]:
    """One nested object out of a JSON document."""
    assert isinstance(value, dict)
    return value


def json_list(value: object) -> list[Any]:
    """One nested array out of a JSON document."""
    assert isinstance(value, list)
    return value


def json_str(value: object) -> str:
    """One string value out of a JSON document."""
    assert isinstance(value, str)
    return value
