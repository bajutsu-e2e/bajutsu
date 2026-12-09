"""The `relaunch` action: restart the app process, optionally with a new launch environment."""

from __future__ import annotations

from pydantic import Field

from bajutsu.common.scenario.models._base import _Model


class Relaunch(_Model):
    """`relaunch` action — restart the app process, optionally overriding its launch env/args."""

    env: dict[str, str] | None = Field(
        default=None,
        description="Environment variables merged over the launch environment, key by key.",
    )
    args: list[str] | None = Field(
        default=None, description="Launch arguments appended to the target's for this launch."
    )
