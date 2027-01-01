"""The role every serve route asks of a signed-in user, pinned one row per route.

A route added to the registry fails here until its role is written down. The values:

* ``none``: signing in and out, where no role applies.
* ``viewer``: any signed-in caller. Where such a route writes, its operation scopes the write to the
  caller (own API keys, own org, own capture session) or it stores nothing.
* ``editor`` / ``admin``: that role or higher.
* ``worker``: the worker protocol, which an OAuth deployment opens to the shared token alone.
"""

from __future__ import annotations

import re

import pytest

from bajutsu.serve import gate
from bajutsu.serve.authz import required_role
from bajutsu.serve.routes import ROUTES, Route, match_route

_ROLES: dict[tuple[str, str], str] = {
    ("GET", "/api/jobs/{job_id}/events"): "viewer",
    ("GET", "/runs/{run_id}/archive.zip"): "viewer",
    ("GET", "/api/collections/{slug}.zip"): "viewer",
    ("GET", "/api/capture/screenshot"): "viewer",
    ("GET", "/runs/{rel:path}"): "viewer",
    ("GET", "/"): "none",
    ("GET", "/index.html"): "none",
    ("GET", "/api/scenarios"): "viewer",
    ("GET", "/api/targets"): "viewer",
    ("GET", "/api/version"): "viewer",
    ("GET", "/api/version/checkout"): "admin",
    ("GET", "/api/config"): "viewer",
    ("GET", "/api/account"): "viewer",
    ("GET", "/api/account/keys"): "viewer",
    ("POST", "/api/account/keys"): "viewer",
    ("DELETE", "/api/account/keys/{key_id}"): "viewer",
    ("GET", "/api/config/content"): "admin",
    ("GET", "/api/server"): "viewer",
    ("GET", "/api/fs"): "viewer",
    ("GET", "/api/apikey"): "viewer",
    ("GET", "/api/claudecodetoken"): "viewer",
    ("GET", "/api/gitcredential"): "viewer",
    ("GET", "/api/secrets"): "viewer",
    ("GET", "/api/provider"): "viewer",
    ("GET", "/api/design-tokens"): "viewer",
    ("GET", "/api/ant/login"): "viewer",
    ("GET", "/api/simulators"): "viewer",
    ("GET", "/api/runs"): "viewer",
    ("GET", "/api/orgs"): "admin",
    ("GET", "/api/workers"): "admin",
    ("GET", "/api/orgs/{slug}/keys"): "admin",
    ("GET", "/api/orgs/{slug}/executors"): "admin",
    ("GET", "/api/metrics/targets"): "viewer",
    ("GET", "/api/crawl/runs"): "viewer",
    ("GET", "/api/runs/trash"): "viewer",
    ("GET", "/api/artifacts/exists"): "admin",
    ("GET", "/api/artifacts/binaries"): "editor",
    ("GET", "/api/compose/current"): "admin",
    ("GET", "/api/scenario"): "viewer",
    ("GET", "/api/schema"): "viewer",
    ("GET", "/api/jobs"): "viewer",
    ("GET", "/api/jobs/{job_id}"): "viewer",
    ("GET", "/api/run-set/{group_id}"): "viewer",
    ("GET", "/api/environments"): "viewer",
    ("GET", "/metrics"): "admin",
    ("GET", "/stats"): "viewer",
    ("GET", "/flakiness"): "viewer",
    ("GET", "/usage"): "viewer",
    ("GET", "/coverage"): "viewer",
    ("GET", "/api/oauth/login"): "none",
    ("GET", "/api/oauth/callback"): "none",
    ("POST", "/api/upload"): "admin",
    ("POST", "/api/runs/import"): "editor",
    ("POST", "/api/artifacts/config"): "admin",
    ("POST", "/api/artifacts/scenarios"): "admin",
    ("POST", "/api/artifacts/binary"): "admin",
    ("POST", "/api/artifacts/bundle"): "admin",
    ("POST", "/api/scenarios/upload"): "editor",
    ("POST", "/api/login"): "none",
    ("POST", "/api/logout"): "none",
    ("POST", "/api/oidc/exchange"): "none",
    ("POST", "/api/config"): "admin",
    ("POST", "/api/apikey"): "admin",
    ("POST", "/api/claudecodetoken"): "admin",
    ("POST", "/api/gitcredential"): "admin",
    ("POST", "/api/provider"): "admin",
    ("POST", "/api/secrets"): "admin",
    ("POST", "/api/compose"): "admin",
    ("POST", "/api/ant/login"): "admin",
    ("POST", "/api/run"): "editor",
    ("POST", "/api/run-set"): "editor",
    ("POST", "/api/config/restore"): "admin",
    ("POST", "/api/orgs"): "admin",
    ("POST", "/api/org"): "viewer",
    ("POST", "/api/orgs/{slug}/membership"): "admin",
    ("POST", "/api/orgs/{slug}/machine-sessions/revoke"): "admin",
    ("GET", "/api/collections"): "viewer",
    ("GET", "/api/collections/{slug}"): "viewer",
    ("POST", "/api/collections"): "editor",
    ("PATCH", "/api/collections/{slug}"): "editor",
    ("POST", "/api/collections/{slug}/members"): "editor",
    ("POST", "/api/collections/{slug}/protection"): "editor",
    ("DELETE", "/api/collections/{slug}/protection"): "admin",
    ("DELETE", "/api/collections/{slug}/members/{member}"): "editor",
    ("DELETE", "/api/collections/{slug}"): "editor",
    ("POST", "/api/orgs/{slug}/keys"): "admin",
    ("DELETE", "/api/orgs/{slug}/keys/{key_id}"): "admin",
    ("POST", "/api/orgs/{slug}/executors"): "admin",
    ("DELETE", "/api/orgs/{slug}/executors/{executor_id}"): "admin",
    ("POST", "/api/record"): "editor",
    ("POST", "/api/crawl"): "editor",
    ("POST", "/api/triage"): "editor",
    ("POST", "/api/scenario"): "editor",
    ("POST", "/api/lint"): "viewer",
    ("POST", "/api/scenario/apply-selector"): "viewer",
    ("POST", "/api/scenario/enrich-apply"): "viewer",
    ("POST", "/api/audit"): "viewer",
    ("POST", "/api/codegen"): "viewer",
    ("POST", "/api/approve"): "editor",
    ("POST", "/api/scenario/resolve"): "viewer",
    ("POST", "/api/enrich"): "editor",
    ("POST", "/api/doctor"): "editor",
    ("POST", "/api/coverage"): "viewer",
    ("POST", "/api/capture/start"): "editor",
    ("POST", "/api/capture/mark"): "editor",
    ("POST", "/api/capture/finish"): "editor",
    ("POST", "/api/capture/resolve"): "editor",
    ("POST", "/api/capture/close"): "viewer",
    ("POST", "/api/worker/lease"): "worker",
    ("POST", "/api/worker/decline"): "worker",
    ("POST", "/api/worker/heartbeat"): "worker",
    ("POST", "/api/worker/log"): "worker",
    ("POST", "/api/worker/artifact"): "worker",
    ("POST", "/api/runs/chain"): "editor",
    ("POST", "/api/worker/chain"): "worker",
    ("POST", "/api/worker/handoff"): "worker",
    ("POST", "/api/worker/handoff-response"): "worker",
    ("POST", "/api/worker/batch-run"): "worker",
    ("POST", "/api/worker/result"): "worker",
    ("POST", "/api/worker/artifact-urls"): "worker",
    ("POST", "/api/worker/scenario-url"): "worker",
    ("POST", "/api/run-set/{group_id}/cancel"): "editor",
    ("POST", "/api/jobs/{job_id}/cancel"): "editor",
    ("POST", "/api/jobs/{job_id}/respond-human"): "editor",
    ("POST", "/api/runs/{run_id}/upload-urls"): "worker",
    ("POST", "/api/runs/bulk-delete"): "editor",
    ("POST", "/api/runs/rescan"): "admin",
    ("POST", "/api/runs/{run_id}/restore"): "editor",
    ("GET", "/api/runs/{run_id}/hold"): "viewer",
    ("POST", "/api/runs/{run_id}/hold"): "editor",
    ("POST", "/api/crawl/runs/{run_id}/hold"): "editor",
    ("DELETE", "/api/runs/{run_id}/hold"): "admin",
    ("DELETE", "/api/crawl/runs/{run_id}/hold"): "admin",
    ("DELETE", "/api/crawl/runs/{run_id}"): "editor",
    ("DELETE", "/api/runs/{run_id}"): "editor",
    ("DELETE", "/api/orgs/{slug}"): "admin",
}


def _concrete(template: str) -> str:
    """The template with each ``{name}`` or ``{name:path}`` segment filled by a plain value."""
    return re.sub(r"\{[^}]+\}", "x", template)


def test_the_table_names_every_route() -> None:
    assert set(_ROLES) == {(r.method, r.path) for r in ROUTES}


@pytest.mark.parametrize(
    ("method", "template", "role"), [(m, p, role) for (m, p), role in _ROLES.items()]
)
def test_route_asks_for_the_pinned_role(method: str, template: str, role: str) -> None:
    declared = {(r.method, r.path): r.role for r in ROUTES}
    assert declared[method, template] == role
    path = _concrete(template)
    assert required_role(method, path) == (role if role in ("editor", "admin") else None)
    assert gate._is_worker_route(path) == (role == "worker")


def test_a_route_cannot_be_declared_without_a_role() -> None:
    with pytest.raises(TypeError, match="role"):
        Route("GET", "/api/new", off_loop=True)  # type: ignore[call-arg]


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_a_write_no_route_declares_asks_for_admin(method: str) -> None:
    assert required_role(method, "/api/no-such-route") == "admin"


def test_a_read_no_route_declares_asks_for_no_role() -> None:
    assert required_role("GET", "/api/no-such-route") is None


def test_the_collection_archive_matches_its_own_route() -> None:
    matched = match_route(ROUTES, "GET", "/api/collections/rel.zip")
    assert matched is not None
    assert (matched[0].path, matched[1]) == ("/api/collections/{slug}.zip", {"slug": "rel"})
