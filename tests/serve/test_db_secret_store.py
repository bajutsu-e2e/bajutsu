"""The hosted encrypted SecretStore (BE-0136 write-once secrets), on in-memory SQLite in the gate
and, behind the `postgres` marker, against a real Postgres service in the serve-db.yml lane (BE-0309).

Exercises the `DbSecretStore` contract the same way the gate exercises the rest of the system of
record: real Fernet encryption, a real database, no mocks. The load-bearing guarantee
is that the stored ciphertext never contains the plaintext, and that no operation ever hands the
plaintext back — only a masked preview.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from bajutsu.serve.helpers import mask_secret
from bajutsu.serve.secrets import (
    UNREADABLE_MASK,
    EnvSecretStore,
    SecretStore,
    reaches_a_job,
)
from bajutsu.serve.server.db import engine_from_url
from bajutsu.serve.server.models import Base, Org, Secret, User
from bajutsu.serve.server.secrets import DbSecretStore, fernet_from_env

# The orgs these tests store secrets for, and the writers the audit tests record through
# `updated_by` (a users.id FK). Seeded so both FKs hold on Postgres — the SQLite gate leaves FKs
# off, so it never needed the parent rows; seeding keeps each test dialect-agnostic.
_ORGS = ("default", "acme", "globex")
_USERS = ("alice", "bob")


def _engine(serve_engine: Callable[..., Engine]) -> Engine:
    eng = serve_engine()
    Base.metadata.create_all(eng)
    with Session(eng) as session:
        session.add_all(Org(id=org_id, slug=org_id, name=org_id) for org_id in _ORGS)
        session.flush()  # orgs must exist before the users' org_id FK resolves
        session.add_all(
            User(id=uid, org_id="default", email=f"{uid}@example.com") for uid in _USERS
        )
        session.commit()
    return eng


def test_set_then_describe_returns_masked_only(serve_engine: Callable[..., Engine]) -> None:
    store = DbSecretStore(_engine(serve_engine), "default", Fernet(Fernet.generate_key()))
    assert store.describe("aiApiKey") is None  # unset

    masked = store.set("aiApiKey", "sk-ant-secret-12345", updated_by="alice")
    assert masked == "sk…45"
    assert store.describe("aiApiKey") == "sk…45"


def test_scenario_declared_secret_round_trips_encrypted(
    serve_engine: Callable[..., Engine],
) -> None:
    # BE-0274: a scenario's own declared secret name (an env-var name, not one of the three fixed
    # operator-credential logical names) is stored per org through the same generic store — set →
    # describe returns the mask, and the ciphertext column never holds the plaintext. This pins the
    # BE-0136 generalization the hosted storage path relies on.
    engine = _engine(serve_engine)
    store = DbSecretStore(engine, "acme", Fernet(Fernet.generate_key()))
    assert store.describe("LOGIN_PASSWORD") is None  # unset

    assert store.set("LOGIN_PASSWORD", "hunter2-secret") == "•" * 8
    assert store.describe("LOGIN_PASSWORD") == "•" * 8
    with engine.connect() as conn:
        stored = conn.execute(select(Secret.ciphertext)).all()[0][0]
    assert "hunter2-secret" not in stored and "secret" not in stored


def test_stored_ciphertext_never_holds_the_plaintext(serve_engine: Callable[..., Engine]) -> None:
    engine = _engine(serve_engine)
    store = DbSecretStore(engine, "default", Fernet(Fernet.generate_key()))
    store.set("aiApiKey", "sk-ant-secret-12345")

    with engine.connect() as conn:
        rows = conn.execute(select(Secret.ciphertext)).all()
    assert rows  # a row was written
    stored = rows[0][0]
    assert "sk-ant-secret-12345" not in stored
    assert "secret" not in stored


def test_overwrite_rotates_without_reading_the_old_value(
    serve_engine: Callable[..., Engine],
) -> None:
    store = DbSecretStore(_engine(serve_engine), "default", Fernet(Fernet.generate_key()))
    store.set("aiApiKey", "sk-ant-first-11111")
    store.set("aiApiKey", "sk-ant-second-22222")
    assert store.describe("aiApiKey") == "sk…22"


def test_empty_value_clears_the_secret(serve_engine: Callable[..., Engine]) -> None:
    engine = _engine(serve_engine)
    store = DbSecretStore(engine, "default", Fernet(Fernet.generate_key()))
    store.set("aiApiKey", "sk-ant-secret-12345")

    assert store.set("aiApiKey", "") is None
    assert store.describe("aiApiKey") is None
    with engine.connect() as conn:
        assert conn.execute(select(Secret.ciphertext)).all() == []  # the row is gone


def test_secrets_are_scoped_per_org(serve_engine: Callable[..., Engine]) -> None:
    engine = _engine(serve_engine)
    fernet = Fernet(Fernet.generate_key())
    DbSecretStore(engine, "acme", fernet).set("aiApiKey", "sk-ant-acme-11111")

    # A second org sees nothing the first org set — the store is keyed by (org_id, name).
    assert DbSecretStore(engine, "globex", fernet).describe("aiApiKey") is None
    assert DbSecretStore(engine, "acme", fernet).describe("aiApiKey") == "sk…11"


def test_set_persists_the_updated_by_audit_provenance(serve_engine: Callable[..., Engine]) -> None:
    # `updated_by` is best-effort audit metadata: who last wrote the secret. There is no reader on
    # the seam yet, so assert it lands in the row directly (BE-0136).
    engine = _engine(serve_engine)
    store = DbSecretStore(engine, "acme", Fernet(Fernet.generate_key()))
    store.set("aiApiKey", "sk-ant-first-11111", updated_by="alice")
    store.set("aiApiKey", "sk-ant-second-22222", updated_by="bob")  # overwrite by a different user
    with Session(engine) as session:
        row = session.get(Secret, {"org_id": "acme", "name": "aiApiKey"})
        assert row is not None
        assert row.updated_by == "bob"  # the latest identified writer wins

    # An overwrite by an unidentified caller (token/Bearer request, no actor) rotates the value but
    # keeps the last known writer, rather than erasing the audit trail with None.
    store.set("aiApiKey", "sk-ant-third-33333", updated_by=None)
    with Session(engine) as session:
        row = session.get(Secret, {"org_id": "acme", "name": "aiApiKey"})
        assert row is not None
        assert row.updated_by == "bob"


def test_describe_reports_a_row_the_key_cannot_decrypt_as_set_but_unreadable(
    serve_engine: Callable[..., Engine], caplog: pytest.LogCaptureFixture
) -> None:
    # A replaced BAJUTSU_SECRETS_KEY must not read as "unset" (which would mislead an admin into
    # thinking no key is configured), and must not raise either: the status view has to answer so
    # the admin can see which value to enter again.
    engine = _engine(serve_engine)
    DbSecretStore(engine, "acme", Fernet(Fernet.generate_key())).set("aiApiKey", "sk-ant-secret-1")
    DbSecretStore(engine, "acme", Fernet(Fernet.generate_key())).set("other", "sk-ant-secret-2")

    rotated = DbSecretStore(engine, "acme", Fernet(Fernet.generate_key()))  # a different master key
    with caplog.at_level("WARNING"):
        assert rotated.describe("aiApiKey") == UNREADABLE_MASK
    assert "'aiApiKey'" in caplog.text
    assert "sk-ant-secret-1" not in caplog.text
    assert "'other'" not in caplog.text  # only the row asked about is read and logged
    assert rotated.describe("unset") is None

    # Entering the value again under the current key makes it readable.
    rotated.set("aiApiKey", "sk-ant-secret-12345")
    assert rotated.describe("aiApiKey") == "sk…45"


def test_the_unreadable_marker_is_no_possible_masked_preview() -> None:
    # `mask_secret` reveals at most four characters a side, so a preview is never this long.
    assert len(UNREADABLE_MASK) > len(mask_secret("x" * 1000))


def test_only_a_readable_stored_value_reaches_a_job() -> None:
    assert reaches_a_job("sk…45")
    assert not reaches_a_job(None)
    assert not reaches_a_job(UNREADABLE_MASK)


def test_the_seams_own_job_read_body_fails_at_the_call() -> None:
    # An implementation that inherited the protocol's body would otherwise return None.
    with pytest.raises(NotImplementedError):
        SecretStore.values_for_job(EnvSecretStore(lambda name: name))


def test_no_plaintext_get_reachable() -> None:
    # Like the local store, the hosted store exposes no plaintext read (BE-0136).
    assert not hasattr(DbSecretStore, "get")


def test_fernet_from_env_requires_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BAJUTSU_SECRETS_KEY", raising=False)
    assert fernet_from_env() is None
    monkeypatch.setenv("BAJUTSU_SECRETS_KEY", Fernet.generate_key().decode("ascii"))
    assert fernet_from_env() is not None


def test_fernet_from_env_rejects_a_malformed_key_with_a_named_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A malformed key fails loud, but the message names the offending variable so a startup failure
    # is diagnosable rather than a bare cryptography error.
    monkeypatch.setenv("BAJUTSU_SECRETS_KEY", "not-a-valid-fernet-key")
    with pytest.raises(ValueError, match="BAJUTSU_SECRETS_KEY"):
        fernet_from_env()


def test_engine_from_url_is_the_shared_helper() -> None:
    # DbSecretStore rides the same engine the Repository does, so a server wires one engine.
    engine = engine_from_url("sqlite://")
    Base.metadata.create_all(engine)
    store = DbSecretStore(engine, "default", Fernet(Fernet.generate_key()))
    store.set("aiApiKey", "sk-ant-shared-33333")
    assert store.describe("aiApiKey") == "sk…33"
