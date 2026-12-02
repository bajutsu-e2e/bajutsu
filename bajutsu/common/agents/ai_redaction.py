"""The redactor for AI inputs, shared by every surface that hands text to a model (BE-0047).

It lives beside the agents rather than in `cli` because `serve` builds an agent in its own process
and may not import the CLI.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

from bajutsu.common.config import Effective
from bajutsu.common.evidence.redaction import Redactor


def secret_values(eff: Effective, env: Mapping[str, str] | None = None) -> list[str]:
    """The declared secrets resolved to the literal values to mask.

    Evidence redaction and AI-input redaction share this rule so they never drift in how they read
    secrets.

    Args:
        eff: The target's effective config, which declares the secret names.
        env: Where the values come from; the process environment when omitted.
    """
    source = os.environ if env is None else env
    return [source[n] for n in eff.secrets if n in source]


def ai_redactor(eff: Effective, env: Mapping[str, str] | None = None) -> Redactor:
    """The redactor for AI inputs, built like evidence's.

    Same construction as `FileSink`/`pipeline`: the target's `redact` keys plus the literal secret
    values, so a secret in an element or instruction the model would see is masked exactly as it is
    in written evidence. `redact.patterns` matches are numbered rather than replaced, so a step the
    model writes can get its real value back (BE-0539).

    Args:
        eff: The target's effective config.
        env: Where the secret values come from; the process environment when omitted.
    """
    return Redactor(eff.redact, values=secret_values(eff, env)).numbered()
