"""One artifact a run produced, as the API surfaces it."""

from __future__ import annotations

from dataclasses import dataclass
from posixpath import normpath

# The policy a sandboxed artifact is served under: an opaque origin, with scripts disabled.
SANDBOX_POLICY = "sandbox"


def is_attachment(rel: str) -> bool:
    """Whether *rel* names a file a hook attached to an annotation (BE-0546).

    Any bytes can sit there, an HTML page with scripts among them. Compared after normalizing and
    without case, so no other spelling of the path a filesystem resolves slips past.
    """
    return "annotations" in normpath(rel).lower().split("/")


@dataclass
class Artifact:
    content_type: str
    body: bytes | None = None  # inline bytes (local filesystem)
    redirect: str | None = None  # a signed URL to 302 to (object storage)
    # Inline bytes whose scripts must not act with `serve`'s authority (BE-0546).
    sandbox: bool = False
