"""BE-0576 unit 6: the run list shows who executed a run and filters by it."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from _shared import _get, _serve, project
from sqlalchemy import Engine

from bajutsu import serve as srv
from bajutsu.common.report.manifest import executor_summary, history_summary
from bajutsu.serve.operations import runs_payload
from bajutsu.serve.server.db import RunRecord, SqlRepository
from bajutsu.serve.server.models import Base

_KEY = {"kind": "apiKey", "id": "k1", "label": "ci key", "trust": "verified"}
_PERSON = {"kind": "user", "id": "ann", "label": "ann", "trust": "declared"}
_JOB = {"kind": "ciJob", "id": "acme/app#7", "label": "acme/app#7", "trust": "authenticated"}


def _repo(serve_engine: Callable[..., Engine]) -> SqlRepository:
    engine = serve_engine()
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    repo.ensure_org("default", slug="default", name="Default")
    return repo


def _record(
    repo: SqlRepository,
    run_id: str,
    executor: dict[str, str] | None,
    original: dict[str, str] | None,
) -> None:
    summary: dict[str, Any] = {"id": run_id, "ok": True, "scenarios": [], "passed": 0, "total": 0}
    if executor:
        summary["executor"] = executor
    if original:
        summary["originalExecutor"] = original
    repo.record_run(
        RunRecord(
            id=run_id,
            org_id="default",
            status="done",
            ok=True,
            summary=summary,
            executor=executor,
            original_executor=original,
        )
    )


def test_the_list_filters_by_either_identity(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    repo = _repo(serve_engine)
    _record(repo, "r1", _KEY, _PERSON)  # signed by k1, run by ann
    _record(repo, "r2", _JOB, None)
    _record(repo, "r3", None, None)  # recorded before the stamp
    scn_dir, cfg, runs = project(tmp_path)
    state = srv.ServeState(
        scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path, repository=repo
    )

    def ids(**query: str) -> list[str]:
        body, status = runs_payload(state, **query)
        assert status == 200
        return sorted(r["id"] for r in body)

    assert ids() == ["r1", "r2", "r3"]
    assert ids(executor="k1") == ["r1"]  # the key that vouched for it
    assert ids(executor="ann") == ["r1"]  # and the person who ran it
    assert ids(executor="acme/app#7") == ["r2"]
    assert ids(executor="nobody") == []
    body, _ = runs_payload(state, executor="k1")
    assert body[0]["executor"] == _KEY
    assert body[0]["originalExecutor"] == _PERSON


def test_the_local_listing_filters_by_the_manifest_stamp(tmp_path: Path) -> None:
    scn_dir, cfg, runs = project(tmp_path)
    for run_id, executor in (("20260101-1", _KEY), ("20260101-2", _JOB)):
        run_dir = runs / run_id
        run_dir.mkdir(parents=True)
        (run_dir / "manifest.json").write_text(
            json.dumps(
                {
                    "runId": run_id,
                    "ok": True,
                    "scenarios": [],
                    "provenance": {"executor": executor},
                }
            ),
            encoding="utf-8",
        )
        (run_dir / "report.html").write_text("<html></html>", encoding="utf-8")
    state = srv.ServeState(scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path)

    body, _ = runs_payload(state, executor="k1")

    assert [r["id"] for r in body] == ["20260101-1"]
    # No server checked this manifest, so the trust it claims reads as declared.
    assert body[0]["executor"] == {**_KEY, "trust": "declared"}


def test_a_local_listing_shows_no_uploader_and_no_signature_a_manifest_claims(
    tmp_path: Path,
) -> None:
    scn_dir, cfg, runs = project(tmp_path)
    run_dir = runs / "20260101-1"
    run_dir.mkdir(parents=True)
    signed = {**_KEY, "keyId": "k1", "contentDigest": "a" * 64, "signature": "b" * 128}
    (run_dir / "manifest.json").write_text(
        json.dumps(
            {
                "ok": True,
                "scenarios": [],
                "provenance": {"executor": signed, "uploader": _PERSON},
            }
        ),
        encoding="utf-8",
    )
    (run_dir / "report.html").write_text("<html></html>", encoding="utf-8")
    state = srv.ServeState(scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path)

    body, _ = runs_payload(state)

    assert "uploader" not in body[0]
    assert body[0]["executor"] == {**_KEY, "trust": "declared"}


def test_the_http_list_takes_an_executor_query(tmp_path: Path) -> None:
    scn_dir, cfg, runs = project(tmp_path)
    run_dir = runs / "20260101-1"
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text(
        json.dumps({"ok": True, "scenarios": [], "provenance": {"executor": _KEY}}),
        encoding="utf-8",
    )
    (run_dir / "report.html").write_text("<html></html>", encoding="utf-8")
    server, port = _serve(
        srv.ServeState(scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path)
    )
    try:
        hit = json.loads(_get(port, "/api/runs?executor=k1")[1])
        miss = json.loads(_get(port, "/api/runs?executor=other")[1])
    finally:
        server.shutdown()
        server.server_close()
    assert [r["id"] for r in hit] == ["20260101-1"]
    assert miss == []


def test_a_summary_shows_only_well_formed_blocks() -> None:
    manifest = {
        "scenarios": [],
        "provenance": {
            "executor": _KEY,
            "originalExecutor": {"kind": "robot"},
            "uploader": _PERSON,
        },
    }
    assert executor_summary(manifest, vetted=True) == {"executor": _KEY, "uploader": _PERSON}
    assert executor_summary(manifest) == {"executor": {**_KEY, "trust": "declared"}}
    assert executor_summary({"scenarios": []}) == {}
    assert "executor" not in history_summary({"scenarios": [], "provenance": {}})


def test_the_ui_marks_how_far_each_claim_can_be_believed(tmp_path: Path) -> None:
    scn_dir, cfg, runs = project(tmp_path)
    server, port = _serve(
        srv.ServeState(scenarios_dir=scn_dir, config=cfg, runs_dir=runs, cwd=tmp_path)
    )
    try:
        module = _get(port, "/serve.evidence.mjs")[1].decode("utf-8")
        compare = _get(port, "/serve.compare.mjs")[1].decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
    for trust in ("verified", "authenticated", "declared", "unknown"):
        assert re.search(rf"\b{trust}:\[", module), trust
    assert "evidence.executor" in module
    # The original executor is the key holder's word, so the pane says so.
    assert "ran as (claimed)" in module
    assert "uploaded by" in module
    assert "(r.executor||{}).label" in compare
