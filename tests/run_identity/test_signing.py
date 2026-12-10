from __future__ import annotations

from bajutsu.common.run_identity.signing import (
    format_signing_key,
    generate_signing_pair,
    parse_signing_key,
    sign,
    verify,
)


def test_a_signature_verifies_only_for_its_message_and_key() -> None:
    seed, public = generate_signing_pair()
    other_seed, other_public = generate_signing_pair()
    signature = sign(seed, b"digest")
    assert verify(public, b"digest", signature)
    assert not verify(public, b"another digest", signature)
    assert not verify(other_public, b"digest", signature)
    assert sign(other_seed, b"digest") != signature


def test_malformed_input_is_just_unverified() -> None:
    _, public = generate_signing_pair()
    assert not verify(public, b"m", "not-hex")
    assert not verify("zz", b"m", "00" * 64)
    assert not verify(public, b"m", "00" * 10)


def test_the_signing_token_round_trips_and_rejects_other_shapes() -> None:
    seed, _ = generate_signing_pair()
    token = format_signing_key("0123456789abcdef", seed)
    assert parse_signing_key(token) == ("0123456789abcdef", seed)
    assert parse_signing_key(f" {token}\n") == ("0123456789abcdef", seed)
    # A bearer value is not a signing token, and neither is a truncated or altered seed.
    assert parse_signing_key("bajutsu_0123456789abcdef_secret") is None
    assert parse_signing_key(token[:-1]) is None
    assert parse_signing_key("") is None
