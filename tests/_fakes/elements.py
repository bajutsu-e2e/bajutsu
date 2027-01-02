"""A query element factory for fake screens."""

from __future__ import annotations

from bajutsu.common.drivers import base


def el(
    identifier: str | None = None,
    label: str | None = None,
    traits: list[str] | None = None,
    value: str | None = None,
    frame: tuple[float, float, float, float] = (0.0, 0.0, 10.0, 10.0),
) -> base.Element:
    """A query element with sensible defaults; override only what a test cares about."""
    return {
        "identifier": identifier,
        "label": label,
        "traits": traits or [],
        "value": value,
        "frame": frame,
        "nativeZ": None,
    }
