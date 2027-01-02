"""Tests for a person's own API keys, and how an upload by key is recorded.

A personal key acts for its holder inside one org and is never wider than the role they hold there
right now. A run uploaded with any key is recorded as uploaded by key; with a personal key it is also
that user's run. Both serve backends are exercised, as in `test_api_keys`.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from _api_keys import Call, api_state, audit_rows, issue_key, run_zip, sql_repository
from _api_keys import backend as _backend
from _run_import import RUN_ID
from sqlalchemy import select
from sqlalchemy.orm import Session

from bajutsu.serve import operations as ops
from bajutsu.serve.server.models import ApiKey, Run
from bajutsu.serve.state import ServeState

# Re-exported under its own name so pytest finds the fixture here; importing it by that name
# would shadow it in every test that asks for it.
backend = _backend


def _member(state: ServeState, login: str, role: str, org: str = "acme") -> None:
    sql_repository(state).set_user_orgs(login, {org: role})


def _personal(state: ServeState, login: str, **body: object) -> tuple[str, str]:
    payload, status = ops.create_user_api_key(
        state, {"name": "mine", "role": "editor", **body}, actor=login
    )
    assert status == 200, payload
    return payload["id"], payload["key"]


def _run_row(state: ServeState) -> Run:
    with Session(sql_repository(state)._engine) as session:
        return session.scalars(select(Run).where(Run.id == RUN_ID)).one()


def test_a_user_issues_lists_and_revokes_their_own_key(tmp_path: Path) -> None:
    state = api_state(tmp_path)
    _member(state, "erin", "editor")
    key_id, value = _personal(state, "erin")
    assert value.startswith(f"bajutsu_{key_id}_")
    with Session(sql_repository(state)._engine) as session:
        row = session.get(ApiKey, key_id)
        assert row is not None and (row.user_id, row.org_id) == ("erin", "acme")
    listing, status = ops.list_user_api_keys(state, actor="erin")
    assert status == 200 and [k["id"] for k in listing["keys"]] == [key_id]
    assert "key" not in listing["keys"][0]
    assert ops.revoke_user_api_key(state, key_id, actor="erin")[1] == 200
    assert ops.list_user_api_keys(state, actor="erin")[0]["keys"] == []


def test_a_user_cannot_see_or_revoke_another_users_key(tmp_path: Path) -> None:
    state = api_state(tmp_path)
    _member(state, "erin", "editor")
    _member(state, "victor", "viewer")
    key_id, _ = _personal(state, "erin")
    assert ops.list_user_api_keys(state, actor="victor")[0]["keys"] == []
    assert ops.revoke_user_api_key(state, key_id, actor="victor")[1] == 404
    assert ops.list_user_api_keys(state, actor="erin")[0]["keys"] != []


def test_an_org_key_is_not_revocable_as_a_personal_key(tmp_path: Path) -> None:
    state = api_state(tmp_path)
    _member(state, "erin", "editor")
    org_key, _ = issue_key(state)
    assert ops.revoke_user_api_key(state, org_key, actor="erin")[1] == 404


def test_a_key_cannot_exceed_the_role_its_holder_has(tmp_path: Path) -> None:
    state = api_state(tmp_path)
    _member(state, "victor", "viewer")
    _payload, status = ops.create_user_api_key(
        state, {"name": "n", "role": "editor"}, actor="victor"
    )
    assert status == 403
    assert ops.create_user_api_key(state, {"name": "n", "role": "viewer"}, actor="victor")[1] == 200


def test_a_key_cannot_be_issued_for_an_org_the_user_may_not_act_as(tmp_path: Path) -> None:
    state = api_state(tmp_path)
    _member(state, "erin", "editor")
    _payload, status = ops.create_user_api_key(
        state, {"name": "n", "role": "editor", "org": "globex"}, actor="erin"
    )
    assert status == 403


def test_without_a_signed_in_user_there_are_no_personal_keys(tmp_path: Path) -> None:
    state = api_state(tmp_path)
    for actor in (None, "nobody"):
        assert (
            ops.create_user_api_key(state, {"name": "n", "role": "editor"}, actor=actor)[1] == 409
        )
        assert ops.list_user_api_keys(state, actor=actor)[1] == 409
        assert ops.revoke_user_api_key(state, "deadbeef", actor=actor)[1] == 409


def test_a_personal_key_upload_is_that_users_run_via_the_key(
    tmp_path: Path, backend: Callable[[ServeState], Call]
) -> None:
    state = api_state(tmp_path)
    _member(state, "erin", "editor")
    key_id, value = _personal(state, "erin")
    reply = backend(state)("POST", "/api/runs/import", bearer=value, raw=run_zip(tmp_path))
    assert reply.status == 200, reply.body
    row = _run_row(state)
    assert (row.org_id, row.created_by, row.uploaded_via_key) == ("acme", "erin", key_id)
    imported = next(r for r in audit_rows(state) if r.action == "run.import")
    assert imported.actor_id == "erin"
    assert imported.detail["apiKey"] == key_id


def test_an_org_key_upload_is_recorded_as_via_key_with_no_user(
    tmp_path: Path, backend: Callable[[ServeState], Call]
) -> None:
    state = api_state(tmp_path)
    key_id, value = issue_key(state)
    reply = backend(state)("POST", "/api/runs/import", bearer=value, raw=run_zip(tmp_path))
    assert reply.status == 200, reply.body
    row = _run_row(state)
    assert (row.created_by, row.uploaded_via_key) == (None, key_id)
    imported = next(r for r in audit_rows(state) if r.action == "run.import")
    assert imported.actor_id is None


def test_a_demotion_in_the_membership_record_narrows_a_personal_key(
    tmp_path: Path, backend: Callable[[ServeState], Call]
) -> None:
    state = api_state(tmp_path)
    _member(state, "erin", "editor")
    _key_id, value = _personal(state, "erin")
    _member(state, "erin", "viewer")
    reply = backend(state)("POST", "/api/runs/import", bearer=value, raw=run_zip(tmp_path))
    assert reply.status == 403
    assert sql_repository(state).get_run(RUN_ID) is None


def test_losing_the_membership_record_ends_a_personal_key(
    tmp_path: Path, backend: Callable[[ServeState], Call]
) -> None:
    state = api_state(tmp_path)
    _member(state, "erin", "editor")
    _key_id, value = _personal(state, "erin")
    sql_repository(state).set_user_orgs("erin", {})
    reply = backend(state)("POST", "/api/runs/import", bearer=value, raw=run_zip(tmp_path))
    assert reply.status == 401
    assert sql_repository(state).get_run(RUN_ID) is None


def test_an_org_admin_sees_and_revokes_a_personal_key_in_the_org_list(tmp_path: Path) -> None:
    state = api_state(tmp_path)
    _member(state, "erin", "editor")
    key_id, _ = _personal(state, "erin")
    listing, _status = ops.list_api_keys(state, "acme")
    assert [(k["id"], k["userId"]) for k in listing["keys"]] == [(key_id, "erin")]
    assert ops.revoke_api_key(state, "acme", key_id, actor="alice")[1] == 200
    assert ops.list_user_api_keys(state, actor="erin")[0]["keys"] == []


def test_a_key_cannot_reach_the_personal_key_routes(
    tmp_path: Path, backend: Callable[[ServeState], Call]
) -> None:
    state = api_state(tmp_path)
    _member(state, "erin", "editor")
    _key_id, value = _personal(state, "erin")
    call = backend(state)
    assert call("GET", "/api/account/keys", bearer=value).status == 403
    assert (
        call("POST", "/api/account/keys", bearer=value, body={"name": "n", "role": "viewer"}).status
        == 403
    )
