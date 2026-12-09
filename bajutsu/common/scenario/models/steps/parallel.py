"""The `parallel` step: several `http` requests sent at the same time (BE-0522)."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field, model_validator

from bajutsu.common.scenario.models._base import _Model

from ._shared import _MODIFIERS
from .step import Step

# A guard on one race's size, which a later item can raise.
_MAX_PARALLEL = 32

# What a child may carry besides its action: its own label and provenance, and the markers
# expansion stamps for the report. Every other modifier reads the screen or picks a device.
_CHILD_MODIFIERS = ("name", "from_", "report_group", "report_group_id", "component")

_Status = Annotated[int, Field(ge=100, le=599)]
_Count = Annotated[int, Field(ge=1)]


class Parallel(_Model):
    """`http` steps released together; the step waits until every one has finished.

    ``statusCounts`` names the expected statuses as a multiset, such as ``{201: 1, 409: 1}``. It
    never says which request receives which status, because the server picks that.
    """

    steps: list[Step] = Field(
        min_length=2, max_length=_MAX_PARALLEL, description="The `http` steps released together."
    )
    status_counts: dict[_Status, _Count] | None = Field(
        default=None,
        alias="statusCounts",
        description="Expected statuses as a multiset, such as `{201: 1, 409: 1}`; it does not say which request gets which status.",
    )

    @model_validator(mode="after")
    def _check_children(self) -> Parallel:
        saved: set[str] = set()
        for position, child in enumerate(self.steps, start=1):
            where = f"parallel: child {position}"
            http = child.http
            if http is None:
                raise ValueError(f"{where} must be an http step")
            for field in _MODIFIERS:
                if field not in _CHILD_MODIFIERS and getattr(child, field) is not None:
                    alias = type(child).model_fields[field].alias or field
                    raise ValueError(f"{where}: {alias} is not supported inside parallel")
            if http.timeout is not None:
                raise ValueError(f"{where}: timeout is not supported inside parallel")
            if http.stream is not None:
                # The parallel handler sends its children itself and reads each body whole.
                raise ValueError(f"{where}: stream is not supported inside parallel")
            if http.request_timeout is not None:
                raise ValueError(
                    f"{where}: requestTimeout is not supported inside parallel; each child keeps "
                    "the 30-second limit"
                )
            if http.status is not None:
                raise ValueError(
                    f"{where}: status is not supported inside parallel — the server picks which "
                    "request gets which status; use statusCounts on the parallel step"
                )
            for name in (http.save_body, http.save_status):
                if name is None:
                    continue
                if name in saved:
                    raise ValueError(
                        f"parallel: two saves name the variable {name!r}; its final value would "
                        "depend on timing"
                    )
                saved.add(name)
        return self

    @model_validator(mode="after")
    def _check_status_counts(self) -> Parallel:
        if self.status_counts is None:
            return self
        total = sum(self.status_counts.values())
        if total != len(self.steps):
            raise ValueError(
                f"parallel: statusCounts must sum to the number of steps "
                f"({len(self.steps)}), got {total}"
            )
        return self
