"""A decoded response from the resident runner."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from bajutsu.common.drivers import base


@dataclass(frozen=True)
class _Reply:
    """A decoded runner response.

    `elements` carries the `GET /elements` payload (each item is the normalized element fields plus
    its `handle`); `png` carries raw `GET /screenshot` bytes. `raw` is the undecoded JSON body — kept
    alongside the parsed fields (not just for `/elements`; cheap, it is the same bytes already read)
    so `_query_with_handles` can hand the tree query's body to `RawSourceProvider` without a second
    round trip.
    """

    status: str
    elements: list[dict[str, Any]] | None = None
    png: bytes | None = field(default=None, repr=False)
    size: base.Point | None = None  # the `GET /screen` viewport (w, h), BE-0326
    # `XCUIApplication.state` from `/app/state` (BE-0424), absent on every other endpoint. Carried as
    # the runner's own spelling rather than a bool, so the driver decides what counts as a crash and
    # `unknown` stays distinguishable from a confirmed answer either way.
    app_state: str | None = None
    # Why `/app/openUrl` did not open its URL, set with `not-opened` alone (BE-0487).
    reason: str | None = None
    # The runner's protocol number from `/health` (BE-0563); None when the reply states none.
    protocol: int | None = None
    # The id the runner marked this request's touch with (BE-0462); None when it synthesized none.
    synthesis_id: str | None = None
    # The runner's own phase timings in milliseconds, for `--trace-driver` (BE-0590).
    phases_ms: dict[str, float] | None = None
    raw: bytes | None = field(default=None, repr=False)
