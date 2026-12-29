"""The FastAPI backend's routes are generated from the shared route registry (BE-0253 Part 3).

`make_app` iterates `ROUTES` and registers every entry that carries a `handle`, skipping the
`local_only` ones on a hosted deployment, so its route table is derived from the same source of
truth the stdlib handler dispatches from. These tests lock that the generated surface matches the
registry (the anti-drift guard the item exists to provide — the FastAPI twin of the stdlib
`test_off_loop_routes_are_intercepted_before_registry`), that the Part 4 `local_only` triage keeps
the local-only routes off a hosted deployment while one that is not hosted serves them (BE-0449),
that the endpoints previously missing here are now served, and that a generated route decodes a
percent-encoded path param exactly once. No mocks — a real `ServeState` with local seams.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from _shared import project, write_run
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from starlette.requests import Request

from bajutsu import serve as srv
from bajutsu.serve.handler import _StdlibCtx
from bajutsu.serve.operations import config as ops_config
from bajutsu.serve.routes import ROUTES
from bajutsu.serve.server.app import _FastapiCtx, make_app


def _state(tmp_path: Path, **kw: object) -> srv.ServeState:
    scn_dir, cfg, runs = project(tmp_path)
    return srv.ServeState(
        scenarios_dir=scn_dir,
        config=cfg,
        runs_dir=runs,
        root=tmp_path,
        cwd=tmp_path,
        **kw,  # type: ignore[arg-type]
    )


def _exposed(app: FastAPI) -> set[tuple[str, str]]:
    """Every (method, path) the FastAPI app actually serves — the generated routes plus the bespoke
    off_loop handlers. Starlette adds HEAD to GET routes, so a per-method flatten is fine; the
    assertions below only ever test membership of a specific (method, path)."""
    return {
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute)
        for method in route.methods or ()
    }


def test_fastapi_app_exposes_every_registry_route_when_not_hosted(tmp_path: Path) -> None:
    # The generated (uniform/text) routes and the bespoke off_loop ones together must cover every
    # entry in ROUTES on a deployment that is not hosted, `local_only` ones included (BE-0449). A
    # route added to the registry without a FastAPI counterpart (a generated handle, or a bespoke
    # off_loop handler for handle=None) fails here (BE-0253).
    exposed = _exposed(make_app(_state(tmp_path)))
    missing = [(r.method, r.path) for r in ROUTES if (r.method, r.path) not in exposed]
    assert missing == []


def test_hosted_fastapi_app_exposes_every_non_local_only_registry_route(tmp_path: Path) -> None:
    exposed = _exposed(make_app(_state(tmp_path, hosted=True)))
    missing = [
        (r.method, r.path) for r in ROUTES if not r.local_only and (r.method, r.path) not in exposed
    ]
    assert missing == []


def test_hosted_fastapi_app_skips_local_only_registry_routes(tmp_path: Path) -> None:
    # Part 4 triage: a hosted deployment deliberately does not serve the local-only routes.
    exposed = _exposed(make_app(_state(tmp_path, hosted=True)))
    leaked = [(r.method, r.path) for r in ROUTES if r.local_only and (r.method, r.path) in exposed]
    assert leaked == []


def test_make_app_declares_whether_it_serves_the_local_only_routes(tmp_path: Path) -> None:
    # The boot read's `capture` capability is keyed to this field, so the UI disables Capture only
    # where the capture routes 404 (issue 1721). It follows `hosted` (BE-0449): a local start or a
    # local `serve --asgi` sits at the device and serves them; a hosted deployment does not.
    (tmp_path / "hosted").mkdir()
    local = _state(tmp_path)
    make_app(local)
    assert local.serves_local_routes is True
    assert ops_config.serve_capabilities(local)["capture"] == {"available": True, "reason": None}

    hosted = _state(tmp_path / "hosted", hosted=True)
    make_app(hosted)
    assert hosted.serves_local_routes is False
    capture = ops_config.serve_capabilities(hosted)["capture"]
    assert capture == {"available": False, "reason": ops_config.CAPTURE_HOSTED_REASON}


def test_local_only_routes_are_not_found_on_a_hosted_deployment(tmp_path: Path) -> None:
    client = TestClient(make_app(_state(tmp_path, hosted=True)))
    assert client.get("/api/ant/login").status_code == 404
    assert client.post("/api/ant/login").status_code == 404
    assert client.post("/api/capture/start", json={}).status_code == 404
    assert client.get("/api/capture/screenshot").status_code == 404


def test_local_only_routes_reach_their_operations_when_not_hosted(tmp_path: Path) -> None:
    # Each answer comes from the operation itself, not the router's absent-route 404: the routes
    # are wired, and the screenshot's bespoke handler mirrors the stdlib one.
    client = TestClient(make_app(_state(tmp_path)))
    assert client.get("/api/ant/login").status_code == 200
    start = client.post("/api/capture/start", json={})
    assert start.status_code == 400 and "error" in start.json()
    shot = client.get("/api/capture/screenshot")
    assert shot.status_code == 404 and shot.json() == {"error": "no active capture session"}


def test_capture_screenshot_serves_the_session_png_to_its_owner_only(tmp_path: Path) -> None:
    state = _state(tmp_path)
    png = tmp_path / "shot.png"
    png.write_bytes(b"\x89PNG fake")
    state.capture = SimpleNamespace(screenshot_path=png, actor=None)  # type: ignore[assignment]
    client = TestClient(make_app(state))
    shot = client.get("/api/capture/screenshot")
    assert shot.status_code == 200
    assert shot.content == b"\x89PNG fake"
    assert shot.headers["content-type"] == "image/png"
    assert shot.headers["cache-control"] == "no-cache"
    # A session another user started stays theirs, as on the stdlib server.
    state.capture = SimpleNamespace(screenshot_path=png, actor="alice")  # type: ignore[assignment]
    other = client.get("/api/capture/screenshot")
    assert other.status_code == 403


def test_backfilled_flakiness_route_serves_html(tmp_path: Path) -> None:
    # Present in the stdlib handler but missing from app.py until PR-C; now generated as a text route.
    state = _state(tmp_path)
    write_run(tmp_path / "runs", "20260101-000000", ok=True, scenarios=[("alpha", True)])
    resp = TestClient(make_app(state)).get("/flakiness")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]


def test_backfilled_author_edit_routes_delegate_to_ops(tmp_path: Path) -> None:
    # apply-selector / enrich-apply were never mirrored into app.py (a silent drift the registry
    # closes). An empty body reaches each op's own validation 400 — proving the route is wired to the
    # op, not the router's absent-route 404.
    client = TestClient(make_app(_state(tmp_path)))
    sel = client.post("/api/scenario/apply-selector", json={})
    assert sel.status_code == 400 and sel.json() == {"error": "selector must be a non-empty object"}
    enr = client.post("/api/scenario/enrich-apply", json={})
    assert enr.status_code == 400 and enr.json() == {"error": "expect must be a list of assertions"}


def test_backfilled_respond_human_route_delegates_to_ops(tmp_path: Path) -> None:
    # An unknown job id reaches respond_human's own 404 ({"error": "no such job"}), distinct from the
    # FastAPI router's {"detail": "Not Found"} — so the route exists and dispatches to the op.
    resp = TestClient(make_app(_state(tmp_path))).post("/api/jobs/nosuchjob/respond-human", json={})
    assert resp.status_code == 404
    assert resp.json() == {"error": "no such job"}


# --- path_param decodes exactly once, symmetrically on both backends (BE-0253 PR-C) ---
#
# The registry closures no longer call `unquote` themselves; each ctx returns the decoded segment.
# The stdlib matcher runs on the raw (encoded) request path, so its ctx unquotes once; Starlette
# hands the FastAPI ctx an already-decoded param, so its ctx passes it straight through. A second
# `unquote` in either ctx (or a closure) would turn a literal "%20" in a name into a space. The two
# ctxs are unit-tested here rather than end-to-end because Starlette's TestClient over-decodes the
# path itself, which would mask the contract these pin.


def test_stdlib_ctx_decodes_a_path_param_exactly_once() -> None:
    # The matcher binds the raw encoded segment "a%2520b"; the ctx unquotes it exactly once.
    ctx = _StdlibCtx(
        {"name": "a%2520b"},
        {},
        lambda _key: None,
        actor=lambda: None,
        session=lambda: None,
        auth_method=lambda: None,
        machine_org=lambda: None,
        ci_job=lambda: None,
    )
    assert ctx.path_param("name") == "a%20b"


def test_fastapi_ctx_returns_the_starlette_decoded_param_without_re_decoding() -> None:
    # Starlette already decoded "a%2520b" down to "a%20b" once; the ctx must not unquote again (that
    # would give "a b"), so both backends deliver the same decoded value to a closure.
    request = Request({"type": "http", "path_params": {"name": "a%20b"}, "query_string": b""})
    ctx = _FastapiCtx(
        request,
        {},
        actor=lambda: None,
        session=lambda: None,
        auth_method=lambda: None,
        machine_org=lambda: None,
        ci_job=lambda: None,
    )
    assert ctx.path_param("name") == "a%20b"


def test_generated_post_route_rejects_malformed_body_with_400_not_422(tmp_path: Path) -> None:
    # `_register`'s manual body parse (BE-0253 PR-C) exists so a generated route rejects a malformed
    # body exactly like the stdlib handler — a typed `dict` body param would instead let FastAPI's
    # own validation 422 it, silently diverging from the stdlib side. Nothing pinned this down before.
    client = TestClient(make_app(_state(tmp_path)))
    bad_json = client.post("/api/lint", content=b"not json")
    assert bad_json.status_code == 400
    assert bad_json.json() == {"error": "bad json"}
    non_object = client.post("/api/lint", json=[1, 2, 3])
    assert non_object.status_code == 400
    assert non_object.json() == {"error": "expected a JSON object"}


def test_generated_bodyless_post_is_not_forced_through_422(tmp_path: Path) -> None:
    # cancel/activate/restore send no body; a typed `dict` param would 422 them before ever reaching
    # the op. Here the bodyless POST reaches cancel_job's own 404, not FastAPI's validation 422.
    resp = TestClient(make_app(_state(tmp_path))).post("/api/jobs/nosuchjob/cancel")
    assert resp.status_code == 404
    assert resp.json() == {"error": "no such job"}
