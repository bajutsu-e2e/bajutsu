from __future__ import annotations

from bajutsu.common.run_identity.executor import (
    Executor,
    api_key_executor,
    ci_job_executor,
    local_executor,
    unknown_executor,
    user_executor,
)


def test_a_block_round_trips_through_the_manifest_shape() -> None:
    signed = Executor("apiKey", "k1", "ci key", "verified", "k1", "sha256:d", "sig")
    assert Executor.parse(signed.to_dict()) == signed
    assert Executor.parse(local_executor().to_dict()) == local_executor()


def test_unsigned_drops_only_the_signature_fields() -> None:
    signed = Executor("apiKey", "k1", "ci key", "verified", "k1", "sha256:d", "sig")
    assert signed.unsigned().to_dict() == {
        "kind": "apiKey",
        "id": "k1",
        "label": "ci key",
        "trust": "verified",
    }


def test_a_malformed_block_reads_as_absent() -> None:
    assert Executor.parse(None) is None
    assert Executor.parse({"kind": "robot", "id": "x", "label": "x", "trust": "declared"}) is None
    assert Executor.parse({"kind": "user", "id": "", "label": "x", "trust": "declared"}) is None
    assert Executor.parse({"kind": "user", "id": "u", "label": "x", "trust": "maybe"}) is None
    assert (
        Executor.parse({"kind": "user", "id": "u", "label": "x", "trust": "declared", "keyId": 3})
        is None
    )


def test_constructors_pick_the_trust_the_design_names() -> None:
    assert user_executor("u1", "Ada").trust == "authenticated"
    assert api_key_executor("k1", "ci").trust == "authenticated"
    assert api_key_executor("k1", "ci", trust="verified").trust == "verified"
    assert local_executor().trust == "declared"
    assert unknown_executor().trust == "unknown"


def test_a_ci_job_is_named_by_repository_and_check_run() -> None:
    assert ci_job_executor("acme/app", "42").id == "acme/app#42"
    assert ci_job_executor("acme/app", None, run_id="7").id == "acme/app#7"
    assert ci_job_executor("acme/app", None).id == "acme/app"
