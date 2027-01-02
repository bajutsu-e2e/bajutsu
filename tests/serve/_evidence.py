"""Control-plane state and fakes for the evidence-upload and run-id binding tests."""

from __future__ import annotations

from pathlib import Path

from _shared import FakeObjectStore
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from bajutsu.common.run_meta.object_store import EvidenceTarget
from bajutsu.serve.server.db import SqlRepository
from bajutsu.serve.server.models import Base
from bajutsu.serve.state import ServeState


class _FakeStore(FakeObjectStore):
    """The slice of `ObjectStore` the endpoint uses: a signed PUT URL per key, carrying the bound
    content type so a test can assert it reached the signature."""

    def presigned_put_url(self, key: str, *, content_type: str = "", ttl: int = 3600) -> str:
        return f"https://signed.example/{key}?ct={content_type}"


_RUN_ID = "20260702-143000"


def _repo() -> SqlRepository:
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    repo.ensure_org("acme", slug="acme", name="acme")
    repo.ensure_org("other", slug="other", name="other")
    return repo


def _state(
    tmp_path: Path,
    *,
    evidence: EvidenceTarget | None,
    evidence_prefix: str = "",
    org: str = "acme",
) -> ServeState:
    """A control plane where worker ``w1`` holds the lease on job ``j1`` of *org*."""
    repo = _repo()
    repo.ensure_org(org, slug=org, name=org)
    repo.enqueue_job("j1", org_id=org, spec={"evidence_prefix": evidence_prefix})
    assert repo.lease_job("w1") is not None
    state = ServeState(runs_dir=tmp_path / "runs", cwd=tmp_path, repository=repo)
    state.evidence = evidence
    return state


def _target() -> EvidenceTarget:
    return EvidenceTarget(store=_FakeStore(), base_prefix="evidence/")


def _body(*files: object, **extra: object) -> dict[str, object]:
    return {"job_id": "j1", "worker_id": "w1", "files": list(files), **extra}
