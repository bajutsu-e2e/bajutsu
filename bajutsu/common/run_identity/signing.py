"""Ed25519 signing for a run's executor claim (BE-0576).

An API key's bearer secret is stored only as a hash, which proves the bearer holds it but cannot
verify a signature. A shared HMAC key would make serve keep a recoverable copy of a secret, so a key
also gets an Ed25519 pair: serve keeps the public half beside the hash and the holder keeps the
seed, shown once and never sent to serve. The seed travels as its own token, so the bearer value
(`bajutsu_<id>_<secret>`) parses exactly as before and an older key simply has no signing token.

`cryptography` is imported inside each function: serve and the CLI must import without it.
"""

from __future__ import annotations

import re
from typing import Final

SIGNING_PREFIX: Final = "bajutsusign1"
# Where `bajutsu export --sign` reads the token: an environment variable, never an argument, so the
# seed stays out of shell history and process listings.
SIGNING_KEY_VARIABLE: Final = "BAJUTSU_SIGNING_KEY"
_ID_RE = re.compile(r"[0-9a-f]{16}")
_SEED_RE = re.compile(r"[0-9a-f]{64}")


def generate_signing_pair() -> tuple[str, str]:
    """`(seed, public_key)`, both hex: the seed stays with the key's holder, serve stores the other."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        NoEncryption,
        PrivateFormat,
        PublicFormat,
    )

    private = Ed25519PrivateKey.generate()
    seed = private.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    public = private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return seed.hex(), public.hex()


def format_signing_key(key_id: str, seed: str) -> str:
    return f"{SIGNING_PREFIX}_{key_id}_{seed}"


def parse_signing_key(value: str) -> tuple[str, str] | None:
    """`(key id, seed)` when *value* has the signing-token shape, else None."""
    parts = value.strip().split("_")
    if len(parts) != 3 or parts[0] != SIGNING_PREFIX:
        return None
    if not _ID_RE.fullmatch(parts[1]) or not _SEED_RE.fullmatch(parts[2]):
        return None
    return parts[1], parts[2]


def valid_key_id(value: object) -> bool:
    """Whether *value* has the shape of a key identifier, before it reaches a database lookup."""
    return isinstance(value, str) and _ID_RE.fullmatch(value) is not None


def sign(seed: str, message: bytes) -> str:
    """The hex signature of *message* under *seed*."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    return Ed25519PrivateKey.from_private_bytes(bytes.fromhex(seed)).sign(message).hex()


def verify(public_key: str, message: bytes, signature: str) -> bool:
    """Whether *signature* is *public_key*'s signature of *message*. Malformed input is just False."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key)).verify(
            bytes.fromhex(signature), message
        )
    except (InvalidSignature, ValueError):
        return False
    return True
