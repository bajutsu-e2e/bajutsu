"""The hold record that keeps every purge away from a run's evidence (BE-0594).

One shape for both homes a hold lives in: the `runs` row's ``hold_*`` columns and the ``.hold``
entry an artifact store keeps beside a run's tombstone. A plain value with no verdict in it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

#: The longest reason a hold accepts, in characters.
HOLD_REASON_MAX = 500


def hold_reason(body: dict[str, Any]) -> str | None:
    """The request *body*'s trimmed ``reason`` when it is 1 to `HOLD_REASON_MAX` characters."""
    raw = body.get("reason")
    if not isinstance(raw, str):
        return None
    reason = raw.strip()
    return reason if 1 <= len(reason) <= HOLD_REASON_MAX else None


@dataclass(frozen=True)
class RunHold:
    """Who held a run, when (ISO-8601 UTC), and why."""

    by: str | None
    at: str
    reason: str

    def as_dict(self) -> dict[str, Any]:
        """The JSON shape the API and the ``.hold`` entry carry."""
        return {"by": self.by, "at": self.at, "reason": self.reason}

    def to_json(self) -> str:
        return json.dumps(self.as_dict(), sort_keys=True)

    @classmethod
    def from_json(cls, raw: str | bytes | None) -> RunHold | None:
        """Parse a ``.hold`` entry, or None when it is absent or unreadable.

        A hand-corrupted entry still reads as a hold: losing the guard on a parse error would let a
        purge through, so an unreadable body keeps the run held with an empty reason.
        """
        if raw is None:
            return None
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            data = None
        if not isinstance(data, dict):
            return cls(by=None, at="", reason="")
        by = data.get("by")
        return cls(
            by=by if isinstance(by, str) else None,
            at=str(data.get("at") or ""),
            reason=str(data.get("reason") or ""),
        )
