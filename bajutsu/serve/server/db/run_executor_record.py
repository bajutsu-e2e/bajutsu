"""A registered execution environment as the seam exchanges it (BE-0581)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass
class RunExecutorRecord:
    """One worker or runner an org registered: the public key its attestations are checked against."""

    id: str
    org_id: str
    name: str
    kind: str
    public_key: str
    created_by: str | None = None
    created_at: datetime | None = None
    revoked_at: datetime | None = None
