"""What the Maestro translator could not carry over faithfully, entry by entry (BE-0567)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Disposition(StrEnum):
    """The three report classes; only `UNSUPPORTED` stops the run."""

    UNSUPPORTED = "unsupported"
    STRICTER = "strictness divergence"
    NARROWED = "narrowed"


@dataclass(frozen=True)
class Finding:
    """One report entry: where in the flow, which command, and why."""

    disposition: Disposition
    file: str
    line: int
    command: str
    reason: str

    def render(self) -> str:
        return f"{self.file}:{self.line}: [{self.disposition.value}] {self.command}: {self.reason}"


class Unsupported(Exception):
    """Raised inside a command's translation; the translator turns it into a finding and goes on,
    so one run of the translator lists every command in the way.
    """


def flag(value: object, name: str) -> bool:
    """A Maestro boolean, which `${VAR}` substitution delivers as a string.

    Raises:
        Unsupported: *value* is neither, so reading its truthiness could flip what the flow means.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in ("true", "false"):
        return value.strip().lower() == "true"
    raise Unsupported(f"`{name}` must be true or false, got {value!r}")
