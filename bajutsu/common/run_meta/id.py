"""The run-id format, named once (BE-0200).

A run id is a zero-padded UTC timestamp — `20260613-153045` — and that exact shape is a
cross-surface contract, not a local detail: the Web UI sorts run history lexicographically
(chronological *only because* the ids are zero-padded UTC timestamps), and `report/ctrf.py`
parses the shape back into a run start time. Minting it independently at each call site let a
well-meaning tweak (a timezone, a precision bump, a separator change) at one site silently
break ordering or parsing at another. This module owns the format so it changes in one place.

Being a pure timestamp helper, it carries no LLM and no verdict — it stays firmly on the
deterministic side of the run/CI contract.

`valid_run_id` is a *different* thing and stays separate from the timestamp shape: it's a
path-safety check that intentionally accepts client-supplied ids that aren't timestamps.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

from bajutsu.common.run_meta.artifact_perms import RUN_DIR_MODE, make_run_dir

# The single source of truth for the run-id timestamp shape. `strftime`/`strptime` compatible.
RUN_ID_FORMAT = "%Y%m%d-%H%M%S"

# A run id is a single safe path segment (timestamps like 20260610-153045): alphanumeric start,
# then [A-Za-z0-9._-]. Blocks "..", path separators, and absolute paths, so a client-supplied run
# id (a resumed crawl, a rerun's source run) can't redirect a path outside runs_dir.
_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def new_run_id(prefix: str = "") -> str:
    """Mint a run id: the current UTC time in `RUN_ID_FORMAT`, optionally prefixed.

    Args:
        prefix: Prepended verbatim (e.g. ``"audit-"`` for `bajutsu audit`). A prefixed id is no
            longer a bare timestamp, so `parse_run_id_timestamp` returns None for it.
    """
    return f"{prefix}{datetime.now(tz=UTC).strftime(RUN_ID_FORMAT)}"


def reserve_run_id(runs_dir: str | Path, prefix: str = "") -> str:
    """Mint a run id and claim its directory under *runs_dir* so no other run can take it.

    The timestamp has one-second resolution, so two runs started in the same second against one
    runs directory would otherwise share a directory and overwrite each other's verdict files.
    `mkdir` without `exist_ok` is the atomic claim; on a clash the id keeps its sortable timestamp
    prefix and gains a zero-padded ``-02``, ``-03``… suffix (so ids still sort in mint order).

    Args:
        runs_dir: The runs root; created if absent.
        prefix: As in `new_run_id`.

    Returns:
        The reserved run id; its directory already exists, owner-only (BE-0131).
    """
    # The root is the operator's own tree (possibly a symlink to a bigger disk, shared with other
    # accounts): create it but leave its mode alone. The owner-only rule is per run dir (BE-0131).
    root = Path(runs_dir)
    root.mkdir(parents=True, exist_ok=True)
    base = new_run_id(prefix)
    attempt = 1
    while True:
        run_id = base if attempt == 1 else f"{base}-{attempt:02d}"
        try:
            (root / run_id).mkdir(mode=RUN_DIR_MODE)
        except FileExistsError:
            attempt += 1
            continue
        make_run_dir(root / run_id)  # mkdir's mode is umask-masked; re-pin it owner-only
        return run_id


def parse_run_id_timestamp(run_id: str) -> datetime | None:
    """The UTC-aware start time encoded in *run_id*, or None if it isn't a bare timestamp.

    Run ids are stamped in UTC, so they parse as UTC — exact to the second. A non-timestamp id
    (a test id, or a prefixed one like ``audit-…``) yields None rather than a fabricated time.
    """
    # A same-second collision appends ``-<n>`` (`reserve_run_id`); the timestamp is still the start.
    stamp = re.sub(r"^(\d{8}-\d{6})-\d+$", r"\1", run_id)
    try:
        return datetime.strptime(stamp, RUN_ID_FORMAT).replace(tzinfo=UTC)
    except ValueError:
        return None


def valid_run_id(run_id: str) -> bool:
    """Whether `run_id` is a single safe path segment, so ``runs_dir / run_id`` can't escape
    ``runs_dir`` — a resumed crawl and `run --rerun-failed` take the run id from the caller."""
    return bool(_RUN_ID_RE.fullmatch(run_id))
