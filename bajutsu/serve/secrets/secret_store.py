"""The seam a named operator secret is written once and read through."""

from __future__ import annotations

from typing import Protocol

# What `describe` answers for a stored value the store cannot read back. It is longer than any
# `mask_secret` preview, so no real preview equals it.
UNREADABLE_MASK = "unreadable with the current key; enter it again"


def reaches_a_job(described: str | None) -> bool:
    """Whether `describe`'s answer means a job receives the value: set, and readable back."""
    return described is not None and described != UNREADABLE_MASK


class SecretStore(Protocol):
    """Write-once storage for a named operator secret."""

    def set(self, name: str, value: str, *, updated_by: str | None = None) -> str | None:
        """Set or replace secret *name* to *value* (an empty *value* clears it).

        *updated_by* is best-effort audit metadata (who wrote it) the hosted store persists and the
        local store ignores. Returns the masked preview of what was stored, or None when cleared.
        """

    def describe(self, name: str) -> str | None:
        """The masked preview of secret *name*, or None when it is unset — never the plaintext.

        A stored value the store cannot read back is `UNREADABLE_MASK`, not None: the secret is
        set, and reporting it as unset would hide that it must be entered again.
        """

    def values_for_job(self) -> dict[str, str]:
        """Every secret this store holds, by logical name, in plaintext — for a job's environment.

        The one plaintext read (BE-0449). It exists so a worker's lease can carry the values a user
        set in the UI to the job it runs, since the server runs no job itself. It
        is called only on the job-execution path (`serve.jobs`), never by an HTTP handler, so no
        response can disclose a value (BE-0136); a test locks that boundary.
        """
        # Raise rather than fall through: an implementation inheriting this body would return None
        # against the annotation and fail later, inside the job's environment build.
        raise NotImplementedError
