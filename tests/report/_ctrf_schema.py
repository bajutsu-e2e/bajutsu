"""Validate a CTRF document against the vendored schema."""

from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft7Validator

_SCHEMA = json.loads((Path(__file__).parent / "ctrf.schema.json").read_text(encoding="utf-8"))


def validate_ctrf(doc: dict[str, object]) -> None:
    """Fail with every schema violation at once (clearer than the first-error default)."""
    # `e.path` is a deque of mixed str keys / int indices; stringify each element so the sort key is
    # always orderable (comparing a str to an int would raise and hide the real violations).
    errors = sorted(
        Draft7Validator(_SCHEMA).iter_errors(doc), key=lambda e: [str(p) for p in e.path]
    )
    assert not errors, "\n".join(f"{list(e.path)}: {e.message}" for e in errors)
