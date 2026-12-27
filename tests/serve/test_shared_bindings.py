"""Every replica answers with one config binding and one provider selection (BE-0521).

Two `ServeState`s over one database, as two processes behind a load balancer. Git is faked at
`materialize`, so a test moves a branch and watches which commit each replica serves.
"""

from __future__ import annotations

import hashlib
import shutil
import urllib.error
import zipfile
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from _shared import _get, _serve
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from bajutsu import serve as srv
from bajutsu.serve import operations as ops
from bajutsu.serve.operations import config as config_ops
from bajutsu.serve.provider_store import (
    LocalProviderSettingsStore,
    PersistedProviderSettings,
    ProviderSettingsError,
    decode,
)
from bajutsu.serve.server.app import make_app
from bajutsu.serve.server.db import SqlRepository
from bajutsu.serve.server.models import Base, ConfigBindingRow
from bajutsu.serve.server.provider_store import DbProviderSettingsStore
from bajutsu.serve.server.sessions import SqlSessionStore
from bajutsu.serve.state import (
    ConfigUnavailable,
    ProviderSettings,
    SharedBindings,
    StoreBundle,
    launch_digest,
)

_CONFIG = "targets:\n  {target}:\n    platform: ios\n    subject: {{id: com.example.demo}}\n"
_SPEC = "github:acme/shop@main"


class _Git:
    """A repository whose `main` moves; every materialized ref is recorded."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.head = "1" * 40
        self.fetched: list[str | None] = []
        self.broken = False

    def materialize(self, spec: Any, **_kw: Any) -> Any:
        if self.broken:
            raise OSError("network unreachable")
        self.fetched.append(spec.ref)
        sha = self.head if spec.ref == "main" else spec.ref
        tree = self.root / sha
        tree.mkdir(parents=True, exist_ok=True)
        config = tree / "bajutsu.config.yaml"
        config.write_text(_CONFIG.format(target=f"t{sha[0]}"), encoding="utf-8")
        return type("Mat", (), {"config_path": config, "root": tree, "sha": sha})()


@pytest.fixture
def git(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _Git:
    fake = _Git(tmp_path / "git")
    monkeypatch.setattr(config_ops, "materialize", fake.materialize)
    return fake


@pytest.fixture
def engine(serve_engine: Callable[..., Engine]) -> Engine:
    built = serve_engine()
    Base.metadata.create_all(built)
    return built


def _replica(engine: Engine, tmp_path: Path, launch: str = "launch") -> srv.ServeState:
    config = tmp_path / f"{launch}.yaml"
    config.write_text(_CONFIG.format(target=launch), encoding="utf-8")
    repo = SqlRepository(engine)
    state = srv.ServeState(
        runs_dir=tmp_path / "runs",
        config=config,
        repository=repo,
        hosted=True,
        uploads_dir=tmp_path / "uploads",
    )
    state.restore_binding = partial(config_ops.restore_org_binding, state)
    state.shared_bindings = SharedBindings(
        repo,
        partial(config_ops.materialize_binding, state),
        launch=launch_digest(config),
        capacity=8,
    )
    return state


def _targets(state: srv.ServeState, session: str | None) -> list[str]:
    return state.targets_for("default", session)


def test_a_session_bind_is_served_by_every_replica_at_one_commit(
    engine: Engine, tmp_path: Path, git: _Git
) -> None:
    a, b = _replica(engine, tmp_path), _replica(engine, tmp_path)
    assert ops.bind_git_config(a, _SPEC, session="s1")[1] == 200
    git.head = "2" * 40  # the branch moves before the other replica is asked

    assert _targets(b, "s1") == ["t1"]
    assert git.fetched[-1] == "1" * 40  # fetched at the commit, not the branch
    provenance = b.binding_for("s1", "default").provenance
    assert provenance is not None and provenance["ref"] == "main"


def test_a_rebind_reaches_a_replica_that_had_materialized_the_earlier_one(
    engine: Engine, tmp_path: Path, git: _Git
) -> None:
    a, b = _replica(engine, tmp_path), _replica(engine, tmp_path)
    ops.bind_git_config(a, _SPEC, session="s1")
    assert _targets(b, "s1") == ["t1"]
    fetches = len(git.fetched)
    assert _targets(b, "s1") == ["t1"] and len(git.fetched) == fetches  # cached while unchanged

    git.head = "2" * 40
    ops.bind_git_config(a, _SPEC, session="s1")

    assert _targets(b, "s1") == ["t2"]


def test_a_sessionless_bind_survives_a_restart_until_the_launch_config_changes(
    engine: Engine, tmp_path: Path, git: _Git
) -> None:
    a, b = _replica(engine, tmp_path), _replica(engine, tmp_path)
    assert _targets(b, None) == ["launch"]
    ops.bind_git_config(a, _SPEC)

    assert _targets(b, None) == ["t1"]
    assert _targets(_replica(engine, tmp_path), None) == ["t1"]  # a restarted replica
    assert _targets(_replica(engine, tmp_path, "redeployed"), None) == ["redeployed"]


def test_a_binding_this_replica_cannot_materialize_fails_until_it_is_replaced(
    tmp_path: Path, git: _Git
) -> None:
    # A file, not `sqlite://`: the app answers on another thread, which would see an empty database.
    engine = create_engine(f"sqlite:///{tmp_path / 'serve.db'}")
    Base.metadata.create_all(engine)
    a, b = _replica(engine, tmp_path), _replica(engine, tmp_path)
    ops.bind_git_config(a, _SPEC)
    git.broken = True

    with pytest.raises(ConfigUnavailable, match="try again or bind it again"):
        _targets(b, None)
    response = TestClient(make_app(b), base_url="http://127.0.0.1").get("/api/config")
    assert response.status_code == 503
    assert "network" not in response.json()["error"]  # the detail stays in the log
    # Worker leases name the AI key's variable from it, and they carry on.
    assert config_ops.active_key_env(b) == "ANTHROPIC_API_KEY"

    server, port = _serve(b)  # the stdlib transport answers the same way
    try:
        with pytest.raises(urllib.error.HTTPError) as refused:
            _get(port, "/api/config")
        assert refused.value.code == 503
    finally:
        server.shutdown()
        server.server_close()

    git.broken = False
    git.head = "2" * 40
    assert ops.bind_git_config(b, _SPEC)[1] == 200
    assert _targets(b, None) == ["t2"]


def test_a_session_with_nothing_to_inherit_stays_on_the_fallback_everywhere(
    engine: Engine, tmp_path: Path, git: _Git
) -> None:
    a, b = _replica(engine, tmp_path), _replica(engine, tmp_path)
    assert a.repository is not None
    a.repository.ensure_org("default", slug="default", name="default")
    assert _targets(a, "early") == ["launch"]

    ops.bind_git_config(a, _SPEC, session="colleague")

    assert _targets(b, "early") == ["launch"]
    assert _targets(b, "late") == ["t1"]  # a later session inherits, and every replica agrees
    assert _targets(a, "late") == ["t1"]
    assert b.binding_for("late", "default").origin == "inherited"


def test_an_inherited_binding_yields_to_one_already_chosen(
    engine: Engine, tmp_path: Path, git: _Git
) -> None:
    a, b = _replica(engine, tmp_path), _replica(engine, tmp_path)
    ops.bind_git_config(a, _SPEC, session="s1")
    assert b.shared_bindings is not None

    b.shared_bindings.write("s1", "default", None, inherited=True)

    assert _targets(b, "s1") == ["t1"]


def test_an_uploaded_bundle_reaches_the_other_replica(engine: Engine, tmp_path: Path) -> None:
    a, b = _replica(engine, tmp_path), _replica(engine, tmp_path)
    bundle = tmp_path / "bundle.zip"
    with zipfile.ZipFile(bundle, "w") as zf:
        zf.writestr("bajutsu.config.yaml", _CONFIG.format(target="uploaded"))

    assert ops.bind_upload_config(a, bundle, "b.zip", sha256="a" * 64, session="s1")[1] == 200

    assert _targets(b, "s1") == ["uploaded"]


def test_a_local_file_bind_is_not_outranked_by_an_earlier_shared_one(
    engine: Engine, tmp_path: Path, git: _Git
) -> None:
    a = _replica(engine, tmp_path)
    ops.bind_git_config(a, _SPEC, session="s1")
    local = a.binding

    a.rebind("s1", "default", local)

    assert _targets(a, "s1") == ["launch"]


def test_the_session_sweep_drops_bindings_no_session_holds(engine: Engine, tmp_path: Path) -> None:
    repo = SqlRepository(engine)
    sessions = SqlSessionStore(engine)
    live = sessions.issue("alice")
    for session_id in (live, "gone", ""):
        repo.put_config_binding(
            session_id, "o" if session_id else "", source=None, origin="session"
        )

    sessions._last_sweep = None
    sessions.issue("bob")

    assert repo.get_config_binding("gone", "o") is None
    assert repo.get_config_binding(live, "o") is not None
    assert repo.get_config_binding("", "") is not None


def _with_provider_store(state: srv.ServeState, engine: Engine) -> srv.ServeState:
    state.org_stores = lambda org: StoreBundle(
        artifacts=state.artifacts,
        scenarios=state.scenarios,
        baselines=state.baselines,
        secrets=state.secrets,
        provider_settings=DbProviderSettingsStore(engine, org),
        collections=state.collections,
    )
    return state


def test_a_provider_saved_on_one_replica_is_read_and_kept_by_the_other(
    engine: Engine, tmp_path: Path
) -> None:
    a, b = (_with_provider_store(_replica(engine, tmp_path), engine) for _ in range(2))
    assert a.repository is not None
    a.repository.ensure_org("default", slug="default", name="default")
    assert ops.provider_info(b, None)[0]["provider"] != "bedrock"  # b has read the empty selection

    ops.set_provider(a, {"provider": "api-key", "aiModel": "m-a", "language": "ja"}, None)
    info = ops.provider_info(b, None)[0]
    assert (info["provider"], info["language"]) == ("api-key", "ja")

    ops.set_provider(b, {"provider": "bedrock", "model": "m-b"}, None)
    stored = DbProviderSettingsStore(engine, "default").load()
    assert stored is not None and stored.settings["api-key"].model == "m-a"


def test_a_composed_binding_keeps_the_scenario_file_name_on_the_other_replica(
    engine: Engine, tmp_path: Path
) -> None:
    a, b = _replica(engine, tmp_path), _replica(engine, tmp_path)
    shas = {}
    for kind, text in {
        "config": _CONFIG.format(target="composed") + "    paths: {scenarios: scenarios}\n",
        "scenarios": "- name: s\n  steps: []\n",
    }.items():
        source = tmp_path / f"{kind}.blob"
        source.write_text(text, encoding="utf-8")
        shas[kind] = hashlib.sha256(source.read_bytes()).hexdigest()
        ops.bind_artifact(a, kind, source, sha256=shas[kind])  # type: ignore[arg-type]

    body = {**shas, "scenariosName": "login.yaml"}
    assert ops.bind_composition(a, body, session="s1")[1] == 200

    assert b.binding_for("s1", "default").config == a.binding_for("s1", "default").config

    # The composed tree alone is enough: no leg is resolved for one already on disk.
    shutil.rmtree(tmp_path / "uploads" / "artifacts")
    assert b.shared_bindings is not None
    fresh = _replica(engine, tmp_path)
    assert fresh.binding_for("s1", "default").config == a.binding_for("s1", "default").config


def test_a_zip_composition_named_like_a_yaml_restores_from_its_tree_alone(
    engine: Engine, tmp_path: Path
) -> None:
    a = _replica(engine, tmp_path)
    shas = {}
    config = tmp_path / "config.blob"
    config.write_text(
        _CONFIG.format(target="composed") + "    paths: {scenarios: scenarios}\n", encoding="utf-8"
    )
    scenarios = tmp_path / "scenarios.blob"
    with zipfile.ZipFile(scenarios, "w") as zf:
        zf.writestr("scenarios/a.yaml", "- name: s\n  steps: []\n")
    for kind, source in {"config": config, "scenarios": scenarios}.items():
        shas[kind] = hashlib.sha256(source.read_bytes()).hexdigest()
        ops.bind_artifact(a, kind, source, sha256=shas[kind])  # type: ignore[arg-type]

    body = {**shas, "scenariosName": "login.yaml"}
    assert ops.bind_composition(a, body, session="s1")[1] == 200
    shutil.rmtree(tmp_path / "uploads" / "artifacts")

    fresh = _replica(engine, tmp_path)
    assert fresh.binding_for("s1", "default").config == a.binding_for("s1", "default").config


def test_a_slot_written_only_if_absent_keeps_the_row_it_found(
    engine: Engine, tmp_path: Path
) -> None:
    repo = SqlRepository(engine)
    first = repo.put_config_binding("s", "o", source=None, origin="session")

    assert (
        repo.put_config_binding("s", "o", source=None, origin="inherited", if_absent=True) is None
    )
    row = repo.get_config_binding("s", "o")
    assert row is not None and (row["version"], row["origin"]) == (first, "session")
    repo.delete_config_binding("s", "o")
    assert repo.get_config_binding("s", "o") is None


def test_the_file_store_round_trips_the_output_language(tmp_path: Path) -> None:
    store = LocalProviderSettingsStore(tmp_path / "provider.json")
    data = PersistedProviderSettings(provider="api-key", language="ja")

    store.save(data)

    assert store.load() == data
    with pytest.raises(ProviderSettingsError, match="language"):
        decode({"provider": "api-key", "language": 1}, "here")


def test_a_bind_discarded_by_a_new_launch_config_stays_discarded(
    engine: Engine, tmp_path: Path, git: _Git
) -> None:
    ops.bind_git_config(_replica(engine, tmp_path), _SPEC)
    _replica(engine, tmp_path, "redeployed")

    assert _targets(_replica(engine, tmp_path), None) == ["launch"]  # rolled back


def test_a_read_during_a_save_cannot_undo_it(engine: Engine, tmp_path: Path) -> None:
    a, b = (_with_provider_store(_replica(engine, tmp_path), engine) for _ in range(2))
    assert a.repository is not None
    a.repository.ensure_org("default", slug="default", name="default")
    ops.set_provider(a, {"provider": "api-key", "aiModel": "m-a"}, None)

    ops.set_provider(b, {"provider": "bedrock", "model": "m-b"}, None)
    ops.provider_info(a, None)

    stored = DbProviderSettingsStore(engine, "default").load()
    assert stored is not None and stored.provider == "bedrock"
    assert sorted(stored.settings) == ["api-key", "bedrock"]
    assert a.providers.org_provider_settings("default") is None  # nothing cached to put back


def test_a_save_the_database_refuses_answers_503_and_changes_nothing(
    engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = _with_provider_store(_replica(engine, tmp_path), engine)
    assert a.repository is not None
    a.repository.ensure_org("default", slug="default", name="default")

    def _refuse(*_args: Any, **_kw: Any) -> None:
        raise OSError("database is down")

    monkeypatch.setattr(DbProviderSettingsStore, "merge", _refuse)

    for body in ({"provider": "api-key"}, {"provider": "bedrock", "model": "m"}):
        payload, status = ops.set_provider(a, body, None)
        assert status == 503 and "earlier one is still active" in payload["error"]


@pytest.mark.parametrize("if_absent", [False, True])
def test_a_slot_another_replica_inserts_first_is_taken_or_left(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, if_absent: bool
) -> None:
    repo = SqlRepository(engine)
    commit = Session.commit
    raced: list[bool] = []

    def _insert_first(session: Session) -> None:
        if not raced:
            raced.append(True)
            with Session(engine) as other:
                other.add(
                    ConfigBindingRow(session_id="s", org_id="o", version="theirs", origin="session")
                )
                commit(other)
        commit(session)

    monkeypatch.setattr(Session, "commit", _insert_first)

    version = repo.put_config_binding("s", "o", source=None, origin="session", if_absent=if_absent)

    row = repo.get_config_binding("s", "o")
    assert row is not None
    assert (version, row["version"] == "theirs") == (
        (None, True) if if_absent else (row["version"], False)
    )


def test_an_unknown_saved_language_is_dropped_out_loud(
    engine: Engine, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    a = _with_provider_store(_replica(engine, tmp_path), engine)
    assert a.repository is not None
    a.repository.ensure_org("default", slug="default", name="default")
    DbProviderSettingsStore(engine, "default").merge(
        provider="api-key", slot=ProviderSettings(), language="tlh"
    )

    assert ops.provider_info(a, None)[0]["language"] != "tlh"
    assert "persisted AI output language" in caplog.text
