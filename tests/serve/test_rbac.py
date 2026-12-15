"""RBAC helpers (BE-0015 7c-2): the role policy, the endpoint→role map, the rank check, and the
gate's `forbidden_for_role` (which reads the user's stored role). The stored-role case runs against
in-memory SQLite in the gate and, behind the `postgres` marker, against a real Postgres service in
the serve-db.yml lane (BE-0309)."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

import pytest
from sqlalchemy import Engine

from bajutsu.serve import operations as ops
from bajutsu.serve.routes import ROUTES, Route
from bajutsu.serve.server.db import SqlRepository
from bajutsu.serve.server.models import Base
from bajutsu.serve.state import ServeState


def test_role_for_derives_the_role_from_team_membership() -> None:
    # BE-0313: admin follows the server-wide admin Teams, editor the org's editor Teams, else viewer.
    teams = ["acme-gh/scenario-maintainers", "acme-gh/ops"]
    assert (
        ops.role_for(
            teams=teams, editor_teams=["acme-gh/scenario-maintainers"], admin_teams=("acme-gh/ops",)
        )
        == "admin"
    )
    assert (
        ops.role_for(
            teams=teams,
            editor_teams=["acme-gh/scenario-maintainers"],
            admin_teams=("acme-gh/absent",),
        )
        == "editor"
    )
    # Every entry promotes, not only the first — the half of BE-0375 unit 9's widening that grants
    # the role. Without this, an implementation reading `editor_teams[0]` alone still passes: the
    # admission side is checked through `identity_matches_org`, which never calls `role_for`.
    assert (
        ops.role_for(
            teams=["acme-gh/leads"],
            editor_teams=["acme-gh/scenario-maintainers", "acme-gh/leads"],
            admin_teams=("acme-gh/absent",),
        )
        == "editor"
    )
    # The base role: signed in, but a member of neither Team.
    assert (
        ops.role_for(teams=teams, editor_teams=["acme-gh/absent"], admin_teams=("acme-gh/none",))
        == "viewer"
    )
    # An empty editor list never matches, even against an empty-string team name in the list.
    assert ops.role_for(teams=[""], editor_teams=[], admin_teams=()) == "viewer"
    # The editor Team is matched case-insensitively, like the admin list: `editorTeams` now admits at
    # the sign-in gate too, so a case-mismatched entry that once cost only the editor role would
    # cost sign-in — and matching one way but not the other would admit a login and hand it viewer.
    assert (
        ops.role_for(
            teams=["Acme-GH/Scenario-Maintainers"],
            editor_teams=["acme-gh/scenario-maintainers"],
            admin_teams=(),
        )
        == "editor"
    )
    # Nested-Team names don't match the configured flat Team (exact match only) — for the admin
    # list too, where a false match now clears the sign-in gate and not only the role.
    assert (
        ops.role_for(
            teams=["acme-gh/parent/child"], editor_teams=["acme-gh/parent"], admin_teams=()
        )
        == "viewer"
    )
    assert (
        ops.role_for(
            teams=["acme-gh/parent/child"], editor_teams=[], admin_teams=("acme-gh/parent",)
        )
        == "viewer"
    )
    # A login matching any of several configured admin Teams resolves to admin.
    assert (
        ops.role_for(
            teams=["acme-gh/ops"], editor_teams=[], admin_teams=("other-gh/root", "acme-gh/ops")
        )
        == "admin"
    )


def test_role_for_admin_match_is_case_insensitive() -> None:
    # GitHub resolves an org login and a Team slug case-insensitively, and a real org login can be
    # stored mixed-case -- an `admin_teams` entry and a login's reported Team must still match
    # regardless of which side carries the different case.
    assert ops.role_for(teams=["Acme-GH/ops"], editor_teams=[], admin_teams=("acme-gh/ops",)) == (
        "admin"
    )
    assert ops.role_for(teams=["acme-gh/ops"], editor_teams=[], admin_teams=("Acme-GH/OPS",)) == (
        "admin"
    )
    # Folding case never turns an empty team name into a spurious match.
    assert ops.role_for(teams=[""], editor_teams=[], admin_teams=("acme-gh/ops",)) == "viewer"


def test_required_role_maps_endpoints() -> None:
    assert ops.required_role("GET", "/api/runs") is None  # reads need no role
    assert ops.required_role("POST", "/api/run") == "editor"
    # Triage writes into the run, so a viewer may not start it (BE-0554 review mode).
    assert ops.required_role("POST", "/api/triage") == "editor"
    assert ops.required_role("POST", "/api/jobs/abc/cancel") == "editor"
    assert ops.required_role("POST", "/api/jobs/abc/respond-human") == "editor"  # BE-0179 handoff
    assert ops.required_role("POST", "/api/run-set/g-1/cancel") == "editor"  # BE-0484 group cancel
    assert ops.required_role("POST", "/api/apikey") == "admin"
    assert ops.required_role("POST", "/api/gitcredential") == "admin"  # BE-0224 secret-setting
    assert ops.required_role("POST", "/api/secrets") == "admin"  # BE-0274 scenario-secret write
    assert ops.required_role("GET", "/api/secrets") is None  # describe-only read stays ungated
    assert ops.required_role("POST", "/api/login") is None  # auth endpoints aren't role-gated
    # The one gated read: the config body is a wider disclosure than the path-only /api/config.
    assert ops.required_role("GET", "/api/config/content") == "admin"
    assert ops.required_role("GET", "/api/config") is None  # the path-only read stays ungated
    # Rebinding the org's remembered config (BE-0404 unit 1) repoints what the whole deployment
    # serves, so it sits at the same admin tier as binding one.
    assert ops.required_role("POST", "/api/config/restore") == "admin"
    # Choosing which org you act as is nobody's admin action: it moves the caller between orgs that
    # already admit them, and `set_active_org` refuses a non-member itself. Pinned because the
    # org-lifecycle branch one line away matches `/api/orgs` by prefix — narrowing that to
    # `/api/org` would admin-gate the switch and hide the header switcher from every non-admin.
    assert ops.required_role("POST", "/api/org") is None
    # Run lifecycle (BE-0239): soft-delete (DELETE), restore, and bulk-delete are editor actions;
    # permanent purge (?purge=true) is admin, but the query isn't in `path`, so its gate lives in the
    # operation, not here. The worker upload-urls POST keeps its own no-role handling.
    assert ops.required_role("DELETE", "/api/runs/20260101-000000") == "editor"
    assert ops.required_role("DELETE", "/api/crawl/runs/20260101-000000") == "editor"
    assert ops.required_role("POST", "/api/runs/20260101-000000/restore") == "editor"
    assert ops.required_role("POST", "/api/runs/bulk-delete") == "editor"
    # Evidence collections (BE-0574): every role reads, an editor writes — including the PATCH and
    # DELETE verbs the POST-only guard below would otherwise let through ungated.
    assert ops.required_role("GET", "/api/collections") is None
    assert ops.required_role("GET", "/api/collections/rel") is None
    assert ops.required_role("GET", "/api/collections/rel.zip") is None
    assert ops.required_role("POST", "/api/collections") == "editor"
    assert ops.required_role("PATCH", "/api/collections/rel") == "editor"
    assert ops.required_role("POST", "/api/collections/rel/members") == "editor"
    assert ops.required_role("DELETE", "/api/collections/rel/members/m-1") == "editor"
    assert ops.required_role("DELETE", "/api/collections/rel") == "editor"
    assert ops.required_role("POST", "/api/runs/20260101-000000/upload-urls") is None
    # Per-artifact uploads (BE-0268) are admin, like /api/upload; the exists check is a GET so it
    # needs its own early case (a GET path in `_ADMIN_PATHS` alone would never gate — the generic
    # membership check only runs past the `method != "POST"` guard).
    assert ops.required_role("POST", "/api/artifacts/config") == "admin"
    assert ops.required_role("POST", "/api/artifacts/scenarios") == "admin"
    assert ops.required_role("POST", "/api/artifacts/binary") == "admin"
    # A stored project bundle (BE-0530) is what a run naming it executes, so a viewer may not store one.
    assert ops.required_role("POST", "/api/artifacts/bundle") == "admin"
    assert ops.required_role("GET", "/api/artifacts/exists") == "admin"
    # The stored-binary picker (BE-0555): an editor names a stored binary but cannot upload one, so
    # the digests the org holds are an editor read while the upload above stays admin.
    assert ops.required_role("GET", "/api/artifacts/binaries") == "editor"
    # A scenario zip added straight to a bound config's scope (BE-0340) sits at the same tier as
    # /api/scenario, not the content-addressed compose leg above.
    assert ops.required_role("POST", "/api/scenarios/upload") == "editor"
    # Compose-picker resume seed: per-leg shas of the active composed bind — admin GET early case,
    # same reason as `/api/artifacts/exists`.
    assert ops.required_role("GET", "/api/compose/current") == "admin"
    # Server identity (BE-0272): the version string is open, but the Git checkout (commit/branch/
    # dirty) is admin — a branch name leaks the in-progress topic. Same GET early-case reason.
    assert ops.required_role("GET", "/api/version") is None
    assert ops.required_role("GET", "/api/version/checkout") == "admin"
    # Enrichment replays steps on a device and calls the model, like a record.
    assert ops.required_role("POST", "/api/enrich") == "editor"
    # The verbs that drive a capture session are an editor's, the ownership-guarded resolve included.
    for verb in ("start", "mark", "finish", "resolve"):
        assert ops.required_role("POST", f"/api/capture/{verb}") == "editor"
    # Close is the teardown escape hatch: an owner downgraded since the start must still be able to
    # release the runner (BE-0290), and the ownership guard already refuses everyone else.
    assert ops.required_role("POST", "/api/capture/close") is None


# Every state-changing route `required_role` deliberately leaves without a role, each with the
# guard that stands in for one. A new POST / PATCH / DELETE route must either get a role in `authz`
# or be added here with its reason, so no route ends up ungated by omission.
_UNGATED_BY_DESIGN: dict[tuple[str, str], str] = {
    # Sign-in and sign-out: the caller has no role yet, or is giving one up.
    ("POST", "/api/login"): "auth endpoint",
    ("POST", "/api/logout"): "auth endpoint",
    ("POST", "/api/oidc/exchange"): "auth endpoint, verifies the OIDC token itself",
    # The caller's own account: the operation scopes every key to its holder and caps its role.
    ("POST", "/api/account/keys"): "own keys only, role capped by the operation",
    ("DELETE", "/api/account/keys/{key_id}"): "own keys only",
    ("POST", "/api/org"): "moves the caller between orgs that already admit them",
    # Teardown only: a role here could refuse no one but a since-downgraded owner, who must still be
    # able to release the runner (BE-0290).
    ("POST", "/api/capture/close"): "owner-only teardown escape hatch",
    # The worker protocol authenticates on the shared token or a machine session, not a user role.
    ("POST", "/api/worker/lease"): "worker protocol",
    ("POST", "/api/worker/decline"): "worker protocol",
    ("POST", "/api/worker/heartbeat"): "worker protocol",
    ("POST", "/api/worker/log"): "worker protocol",
    ("POST", "/api/worker/artifact"): "worker protocol",
    ("POST", "/api/worker/chain"): "worker protocol",
    ("POST", "/api/worker/handoff"): "worker protocol",
    ("POST", "/api/worker/handoff-response"): "worker protocol",
    ("POST", "/api/worker/batch-run"): "worker protocol",
    ("POST", "/api/worker/result"): "worker protocol",
    ("POST", "/api/worker/artifact-urls"): "worker protocol",
    ("POST", "/api/worker/scenario-url"): "worker protocol",
    ("POST", "/api/runs/{run_id}/upload-urls"): "worker protocol",
    # POST only to carry a body: each computes an answer from its input and stores nothing.
    ("POST", "/api/lint"): "pure computation",
    ("POST", "/api/audit"): "pure computation",
    ("POST", "/api/codegen"): "pure computation",
    ("POST", "/api/coverage"): "read-only aggregation",
    ("POST", "/api/scenario/apply-selector"): "pure text edit, returned not saved",
    ("POST", "/api/scenario/enrich-apply"): "pure text edit, returned not saved",
    ("POST", "/api/scenario/resolve"): "reads stored elements.json, no live driver",
    ("POST", "/api/doctor"): "environment check and a screen read, no actuation",
}


def _concrete(path: str) -> str:
    """*path* with each `{param}` filled in, the shape `required_role` sees at request time."""
    return re.sub(r"\{[^}]+\}", "x", path)


@pytest.mark.parametrize(
    "route",
    [r for r in ROUTES if r.method != "GET"],
    ids=lambda r: f"{r.method} {r.path}",
)
def test_every_state_changing_route_has_a_role_decision(route: Route) -> None:
    role = ops.required_role(route.method, _concrete(route.path))
    listed = (route.method, route.path) in _UNGATED_BY_DESIGN
    if role is None:
        assert listed, (
            f"{route.method} {route.path} has no role: gate it in bajutsu/serve/authz.py, or list it "
            "in _UNGATED_BY_DESIGN with the guard that replaces a role"
        )
    else:
        assert not listed, f"{route.method} {route.path} is gated at {role}; drop its exemption"


def test_the_ungated_exemptions_name_only_real_routes() -> None:
    registered = {(r.method, r.path) for r in ROUTES}
    assert set(_UNGATED_BY_DESIGN) <= registered


def test_role_allows_ranks_viewer_editor_admin() -> None:
    assert ops.role_allows("admin", "editor")
    assert ops.role_allows("editor", "editor")
    assert not ops.role_allows("viewer", "editor")
    assert not ops.role_allows("editor", "admin")


def test_forbidden_for_role_without_a_database_is_allowed(tmp_path: Path) -> None:
    assert (
        ops.forbidden_for_role(ServeState(runs_dir=tmp_path), "alice", "POST", "/api/run") is False
    )


def test_the_boot_read_says_whether_the_caller_may_edit(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    """The evidence library offers review mode from this flag alone (BE-0554)."""
    engine = serve_engine()
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    repo.ensure_org("default", slug="default", name="Default")
    repo.upsert_user("v", org_id="default", github_login="v", email="v@x", role="viewer")
    repo.upsert_user("e", org_id="default", github_login="e", email="e@x", role="editor")
    state = ServeState(runs_dir=tmp_path, repository=repo)
    assert ops.config_info(state, actor="v")[0]["canEdit"] is False
    assert ops.config_info(state, actor="e")[0]["canEdit"] is True
    # No signed-in identity (local serve) means no role gate, so every control is offered.
    assert ops.config_info(ServeState(runs_dir=tmp_path), actor=None)[0]["canEdit"] is True


def test_forbidden_for_role_reads_the_stored_role(
    serve_engine: Callable[..., Engine], tmp_path: Path
) -> None:
    engine = serve_engine()
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    repo.ensure_org("default", slug="default", name="Default")
    repo.upsert_user("v", org_id="default", github_login="v", email="v@x", role="viewer")
    repo.upsert_user("e", org_id="default", github_login="e", email="e@x", role="editor")
    state = ServeState(runs_dir=tmp_path, repository=repo)
    assert ops.forbidden_for_role(state, "v", "POST", "/api/run") is True  # viewer can't run
    assert ops.forbidden_for_role(state, "e", "POST", "/api/run") is False  # editor can
    assert ops.forbidden_for_role(state, "e", "POST", "/api/apikey") is True  # editor isn't admin
    assert ops.forbidden_for_role(state, "v", "GET", "/api/runs") is False  # reads are open
    # A viewer may not start an enrichment, which drives a device and spends the model key.
    assert ops.forbidden_for_role(state, "v", "POST", "/api/enrich") is True
    assert ops.forbidden_for_role(state, "e", "POST", "/api/enrich") is False
    # BE-0272: version stays open to a viewer, the checkout detail is admin-only.
    assert ops.forbidden_for_role(state, "v", "GET", "/api/version") is False
    assert ops.forbidden_for_role(state, "e", "GET", "/api/version/checkout") is True
    assert ops.forbidden_for_role(state, "v", "GET", "/api/version/checkout") is True
