"""Build, validate, and edit collection documents (BE-0574)."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from bajutsu.common.run_meta.hold import RunHold

# \Z, not $: $ also matches before a trailing newline, which would admit "abc\n".
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}\Z")
TITLE_MAX = 200
NOTE_MAX = 4000
MEMBERS_MAX = 500

RUN, SCENARIO, STEP = "run", "scenario", "step"
_STEP_RE = re.compile(r"^(setup|main|cleanup)-\d+\Z")


def now_iso() -> str:
    """The current UTC time, as the documents record it."""
    return datetime.now(UTC).isoformat()


def new_document(slug: str, title: str, note: str) -> dict[str, Any]:
    """An empty collection document."""
    stamp = now_iso()
    return {
        "slug": slug,
        "title": title,
        "note": note,
        "members": [],
        "protection": None,
        "createdAt": stamp,
        "updatedAt": stamp,
    }


def protection_of(doc: Mapping[str, Any]) -> RunHold | None:
    """The protection on collection *doc*, or None.

    Any stored value but null reads as protected: losing the guard on a hand-damaged record would
    let a purge through (BE-0594).
    """
    raw = doc.get("protection")
    return None if raw is None else RunHold.from_json(json.dumps(raw))


def member_runs(doc: dict[str, Any]) -> set[str]:
    # A hand-edited file may hold anything; only a well-formed member names a run.
    members = doc.get("members")
    return {
        m["run"]
        for m in (members if isinstance(members, list) else [])
        if isinstance(m, dict) and isinstance(m.get("run"), str)
    }


def protections(docs: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Each run a protected collection among *docs* holds, with those protections (BE-0594).

    A purge removes a whole run, so a scenario or step member holds its whole run.
    """
    out: dict[str, list[dict[str, Any]]] = {}
    for doc in docs:
        if (protection := protection_of(doc)) is None:
            continue
        entry = {"slug": str(doc.get("slug")), **protection.as_dict()}
        for run_id in member_runs(doc):
            out.setdefault(run_id, []).append(entry)
    return out


def member_id(kind: str, run: str, scenario: str = "", step: str = "") -> str:
    """A stable id for one reference, so adding the same member twice is a no-op."""
    raw = "\0".join((kind, run, scenario, step))
    return "m-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:10]


def parse_member(raw: object) -> dict[str, str] | str:
    """A normalized member from a request entry, or the reason it is not one."""
    from bajutsu.common.run_meta.id import valid_run_id

    if not isinstance(raw, dict):
        return "a member must be an object"
    run, scenario, step = (raw.get(k) for k in ("run", "scenario", "step"))
    if not isinstance(run, str) or not valid_run_id(run):
        return "a member needs a valid run id"
    if scenario is None and step is None:
        return {"id": member_id(RUN, run), "kind": RUN, "run": run}
    if not isinstance(scenario, str) or not scenario or len(scenario) > 500:
        return "a member with a step needs a scenario"
    if step is None:
        return {
            "id": member_id(SCENARIO, run, scenario),
            "kind": SCENARIO,
            "run": run,
            "scenario": scenario,
        }
    if not isinstance(step, str) or not _STEP_RE.match(step):
        return "step must look like main-3"
    return {
        "id": member_id(STEP, run, scenario, step),
        "kind": STEP,
        "run": run,
        "scenario": scenario,
        "step": step,
    }


def check_text(body: dict[str, Any], key: str, limit: int) -> str | None:
    """The refusal for a present *key* that is not text within *limit*, else None."""
    value = body.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > limit:
        return f"{key} must be text of at most {limit} characters"
    return None
