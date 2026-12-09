"""Where a target's files live, as written under `paths:` (BE-0452)."""

from __future__ import annotations

from pydantic import Field

from ._model import _Model


class Paths(_Model):
    """`paths`: the directories a target reads, each relative to the config file (BE-0242).

    `scenarios` holds the scenario files `run` reads and `record` writes; `baselines`, `schemas`, and
    `goldens` override the default directory beside each scenario file for `visual`,
    `responseSchema`, and `golden` assertions.
    """

    scenarios: str | None = Field(
        default=None,
        description="Directory of the scenario files `run` reads and `record` writes, relative to the config file.",
    )
    baselines: str | None = Field(
        default=None,
        description="Directory of `visual` baseline images, overriding the default beside each scenario file.",
    )
    schemas: str | None = Field(
        default=None,
        description="Directory of `responseSchema` JSON Schemas, overriding the default beside each scenario file.",
    )
    goldens: str | None = Field(
        default=None,
        description="Directory of `golden` files, overriding the default beside each scenario file.",
    )
