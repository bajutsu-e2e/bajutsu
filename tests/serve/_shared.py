"""Shared fixtures for the `bajutsu serve` test split (helpers / jobs / http).

Kept tiny and local so each split test file stays self-contained except for this one
project-layout builder, which every section needs (BE-0043: split so new serve tests add a
file instead of appending to a 1000-line monolith)."""

from __future__ import annotations

import json
import re
import threading
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from _fakes.documents import log_field as log_field
from _fakes.stores import FakeObjectStore as FakeObjectStore
from _fakes.stores import StubArtifactStore as StubArtifactStore

from bajutsu import serve as srv

SCENARIO = "- name: alpha\n  steps:\n    - tap: { id: home.title }\n- name: beta\n  steps:\n    - tap: { id: x }\n"


def project(tmp_path: Path) -> tuple[Path, Path, Path]:
    """A scenarios dir + config + runs dir. `demo` declares its scenarios dir in config (so the
    config-driven listing works without a `--scenarios` override); `other` declares none."""
    scn_dir = tmp_path / "scenarios"
    scn_dir.mkdir()
    (scn_dir / "smoke.yaml").write_text(SCENARIO, encoding="utf-8")
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        (
            "targets:\n"
            "  demo:\n"
            "    platform: ios\n"
            f"    subject: {{id: com.example.demo}}\n"
            f"    paths: {{scenarios: {scn_dir}}}\n"
            "  other:\n"
            "    platform: ios\n"
            f"    subject: {{id: com.example.other}}\n"
        ),
        encoding="utf-8",
    )
    runs = tmp_path / "runs"
    runs.mkdir()
    return scn_dir, cfg, runs


def write_run(
    runs: Path,
    run_id: str,
    *,
    ok: bool,
    scenarios: list[tuple[str, bool]],
    label: str = "",
    target: str = "",
) -> None:
    """Write a minimal run dir (manifest.json + report.html) for the listing/HTTP tests.

    `label` / `target` stamp the run's partition and its target axis (BE-0404); both are omitted
    from the manifest when empty, which is what a run recorded before those stamps looks like.
    """
    d = runs / run_id
    d.mkdir(parents=True)
    manifest: dict[str, Any] = {
        "runId": run_id,
        "ok": ok,
        "scenarios": [{"scenario": n, "ok": o} for n, o in scenarios],
    }
    if label:
        manifest["label"] = label
    if target:
        manifest["target"] = target
    (d / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (d / "report.html").write_text("<html></html>", encoding="utf-8")


class FakeProc:
    """A stand-in for subprocess.Popen that yields canned stdout lines and a return code."""

    def __init__(self, lines: list[str], code: int = 0) -> None:
        self.stdout: Iterator[str] = iter(lines)
        self.returncode = code

    def wait(self) -> None:
        pass


def fake_popen(lines: list[str], code: int = 0) -> Callable[..., FakeProc]:
    def popen(_cmd: list[str], **_kw: Any) -> FakeProc:
        return FakeProc(lines, code)

    return popen


class WorkerStandIn:
    """A test executor that runs each job through `run_job` on a thread, as a worker would.

    The server never runs a job itself (BE-0449), so production has no such executor. A worker
    leases the job and runs it through the same `run_job` body (`execute_job_spec`), so a test of
    what an HTTP request makes a job do (its argv, its stream, its run id) wires this in place of
    the queue and a live worker. The secrets a lease would relay are not read here.
    """

    def dispatch(self, state: srv.ServeState, job: srv.Job) -> None:
        threading.Thread(target=srv.run_job, args=(state, job), daemon=True).start()


def _serve(state: srv.ServeState) -> tuple[ThreadingHTTPServer, int]:
    """Start the serve HTTP handler on an ephemeral port; return (server, port)."""
    server = srv.make_server(state, port=0)
    # serve_forever polls the shutdown flag every `poll_interval` (default 0.5s), so each test's
    # `server.shutdown()` in teardown blocked ~0.5s waiting for the loop to notice — and with ~70
    # http tests that fixed wait dominated the suite. A short interval makes shutdown near-instant;
    # request handling is unaffected (the interval is only the select() timeout between flag checks).
    threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
    ).start()
    port = server.server_address[1]
    assert isinstance(port, int)
    return server, port


def _get(port: int, path: str) -> tuple[int, bytes, str]:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}") as r:
        return r.status, r.read(), r.headers.get("Content-Type", "")


def _get_json(port: int, path: str) -> Any:
    return json.loads(_get(port, path)[1])


def _post(port: int, path: str, payload: dict[str, Any]) -> tuple[int, Any]:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


# Historic alias — `_post` already returns parsed JSON, so the two are identical.
_post_json = _post


class FakeGCSBucket:
    """A `google.cloud.storage.Bucket` stand-in with no real behavior — enough for `GCSObjectStore`
    to wrap, when a test only cares that a `gs://` URI resolved to a `GCSObjectStore`, not that it
    can read/write objects."""


class FakeGCSClient:
    """A `google.cloud.storage.Client` stand-in whose `bucket()` hands back a `FakeGCSBucket`, so
    `object_store_from_uri`'s ``gs://`` branch builds a real `GCSObjectStore` without a network call
    or real GCP credentials (BE-0204). Records its constructor kwargs so a test can assert what
    `object_store_from_uri` passed (e.g. that a falsy project was omitted, not forwarded as None)."""

    last_init_kwargs: dict[str, object] | None = None

    def __init__(self, *args: object, **kwargs: object) -> None:
        FakeGCSClient.last_init_kwargs = kwargs

    def bucket(self, name: str) -> FakeGCSBucket:
        return FakeGCSBucket()


class _FakeADCCredentials:
    """Stand-in for what `google.auth.default()` returns — enough for `GCSObjectStore` to hold
    without ever refreshing or signing for real."""


# Kwargs the `google.auth.default` stub below was last called with — a test reads this to assert
# `object_store_from_uri` requested the `cloud-platform` scope `signBlob` needs.
last_google_auth_default_kwargs: dict[str, object] = {}


def patch_gcs_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """Patches `google.cloud.storage.Client` to `FakeGCSClient` and `google.auth.default` to a fake
    credential, so a `gs://` URI resolves through the real `object_store_from_uri` without a network
    call or real GCP credentials (BE-0204). The fake credential resolves no project — the shape a
    Workload Identity Federation credential typically takes — so a test can assert that a falsy
    project is left out of the `storage.Client(...)` call rather than passed through as `None`."""
    import google.auth
    from google.cloud import storage

    def fake_default(**kwargs: object) -> tuple[_FakeADCCredentials, str | None]:
        last_google_auth_default_kwargs.clear()
        last_google_auth_default_kwargs.update(kwargs)
        return _FakeADCCredentials(), None

    monkeypatch.setattr(storage, "Client", FakeGCSClient)
    monkeypatch.setattr(google.auth, "default", fake_default)


def queue_repository() -> Any:
    """An empty in-memory jobs database, for a state that must count as having a queue (BE-0449).

    A test that wires a recording executor still needs a repository: the server refuses a fan-out
    or an artifact override on a state with no queue, since nothing there could run the job.
    """
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool

    from bajutsu.serve.server.db import SqlRepository
    from bajutsu.serve.server.models import Base

    # One shared connection, so an HTTP handler thread sees the tables this thread created.
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    return SqlRepository(engine)


def _admitted(target: Any, job: srv.Job, **caps: int) -> srv.Job | None:
    """*job* when submitting it admits it, None when the caps hold it (BE-0170)."""
    return job if job in target.submit(job, **caps) else None


_TEMPLATES = Path(srv.__file__).parents[1] / "templates"
# BE-0560 unit 5 split serve.css into layers; read the concatenated layer set in served order
# so the checks below keep covering every rule the shell serves.
_SERVE_CSS = "".join(
    (_TEMPLATES / name).read_text(encoding="utf-8")
    for name in ("serve.base.css", "serve.components.css", "serve.views.css")
)
# Comments quote declarations verbatim (rationale comments included), so strip them before
# matching or a quoted `flex:0 0 auto` would read as a live rule.
_NO_COMMENTS = re.sub(r"/\*.*?\*/", "", _SERVE_CSS, flags=re.DOTALL)


def _without_media_blocks(css: str) -> str:
    """`css` with every `@media` block removed, so only the unconditional rules remain.

    The narrow tier overrides some of these selectors for its single-column stack, where the tiler
    is skipped and the page itself scrolls. Only the desktop rules describe the tiled-panel
    layout the callers pin, so a narrow-tier override must not be mistaken for one of them.
    """
    out: list[str] = []
    i = 0
    while True:
        opening = re.search(r"@media[^{]*\{", css[i:])
        if not opening:
            out.append(css[i:])
            return "".join(out)
        out.append(css[i : i + opening.start()])
        depth = 0
        j = i + opening.end() - 1
        while j < len(css):
            if css[j] == "{":
                depth += 1
            elif css[j] == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        i = j + 1


_DESKTOP_RULES = _without_media_blocks(_NO_COMMENTS)


def stylesheet_declarations(selector: str) -> str:
    """The declaration body of the one unconditional rule with this exact selector."""
    pattern = re.escape(selector).replace(r"\ ", r"\s+").replace(">", r"\s*>\s*")
    matches: list[str] = re.findall(rf"(?:^|[}}\n]){pattern}\s*{{([^}}]*)}}", _DESKTOP_RULES)
    assert matches, f"serve.css has no unconditional rule for `{selector}`"
    assert len(matches) == 1, f"serve.css declares `{selector}` {len(matches)} times; expected one"
    return matches[0]
