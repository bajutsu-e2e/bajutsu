"""A file attached to an annotation is served so its scripts cannot act as `serve` (BE-0546)."""

from __future__ import annotations

import urllib.request
from pathlib import Path

import pytest
from _shared import FakeObjectStore, _serve, project, write_run
from fastapi.testclient import TestClient

from bajutsu import serve as srv
from bajutsu.serve import operations as ops
from bajutsu.serve.artifacts import LocalArtifactStore, is_attachment
from bajutsu.serve.server.app import make_app
from bajutsu.serve.server.artifacts import ObjectStorageArtifactStore
from bajutsu.serve.state import SessionManager

_ATTACHED = "r1/annotations/afterRun/web/0/0/page.html"


@pytest.mark.parametrize(
    ("rel", "attached"),
    [
        (_ATTACHED, True),
        ("r1//Annotations/x.svg", True),
        ("r1/hooks/../annotations/x.html", True),
        ("r1/report.html", False),
        ("r1/hooks/afterRun/web/0.log", False),
    ],
)
def test_is_attachment(rel: str, attached: bool) -> None:
    assert is_attachment(rel) is attached


def _runs(tmp_path: Path) -> srv.ServeState:
    _scn_dir, cfg, runs = project(tmp_path)
    write_run(runs, "r1", ok=True, scenarios=[("smoke", True)])
    path = runs / _ATTACHED
    path.parent.mkdir(parents=True)
    path.write_text("<script>alert(1)</script>", encoding="utf-8")
    return srv.ServeState(
        config=cfg, runs_dir=runs, root=tmp_path, cwd=tmp_path, auth=SessionManager(token=None)
    )


def test_an_attached_file_is_served_sandboxed(tmp_path: Path) -> None:
    client = TestClient(make_app(_runs(tmp_path)))
    attached = client.get(f"/runs/{_ATTACHED}")
    assert attached.status_code == 200
    assert "sandbox" in attached.headers.get_list("Content-Security-Policy")
    ranged = client.get(f"/runs/{_ATTACHED}", headers={"Range": "bytes=0-3"})
    assert "sandbox" in ranged.headers.get_list("Content-Security-Policy")
    report = client.get("/runs/r1/report.html")
    assert "sandbox" not in report.headers.get_list("Content-Security-Policy")


def test_the_stdlib_handler_serves_an_attached_file_sandboxed(tmp_path: Path) -> None:
    server, port = _serve(_runs(tmp_path))
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/runs/{_ATTACHED}") as attached:
            assert "sandbox" in attached.headers.get_all("Content-Security-Policy")
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/runs/r1/report.html") as report:
            assert "sandbox" not in report.headers.get_all("Content-Security-Policy")
    finally:
        server.shutdown()
        server.server_close()


def test_the_local_store_marks_only_attachments(tmp_path: Path) -> None:
    store = LocalArtifactStore(_runs(tmp_path).runs_dir)
    attached = ops.run_file(store, _ATTACHED)
    manifest = ops.run_file(store, "r1/manifest.json")
    assert attached is not None and attached.sandbox
    assert manifest is not None and not manifest.sandbox


def test_an_object_store_downloads_an_attached_file() -> None:
    # A signed URL carries no header of ours, so the file must not open in the browser.
    objects = {f"runs/{_ATTACHED}": b"<html></html>", "runs/r1/manifest.json": b"{}"}
    store = ObjectStorageArtifactStore(FakeObjectStore(objects), prefix="runs/")
    attached, manifest = store.get(_ATTACHED), store.get("r1/manifest.json")
    assert attached is not None and (attached.redirect or "").endswith("?download=1")
    assert manifest is not None and not (manifest.redirect or "").endswith("?download=1")
