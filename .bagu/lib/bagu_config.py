"""Load, validate, and flatten a project's `.bagu/config.toml`.

Every bagu tool reads configuration through this module, so the schema below is the single
definition of what a project can set. An unknown section or key is an error rather than a
warning: a typo that silently falls back to a default is the failure this kit most wants to
prevent, because generated files would then disagree with what the maintainer believes they set.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

if sys.version_info < (3, 11):  # pragma: no cover - exercised only on old interpreters
    sys.exit("bagu needs Python 3.11 or newer (for tomllib). Run it with `uv run --python 3.11`.")

import tomllib

CONFIG_PATH = Path(".bagu/config.toml")

PACKS = frozenset({"proposals", "ja"})

DEFAULT_PR_TYPES = ["feat", "fix", "docs", "refactor", "test", "chore", "ci", "build", "perf"]
DEFAULT_STATUSES = ["Proposed", "Accepted", "Implementing", "Implemented", "Deferred", "Rejected"]
DEFAULT_CLOSED_STATUSES = ["Implemented", "Deferred", "Rejected"]
DEFAULT_LENSES = ["security", "design", "tests", "comments", "prose-en"]


class ConfigError(ValueError):
    """The configuration is missing, malformed, or names an unknown setting."""


REQUIRED = object()

# section -> key -> (type, default). `REQUIRED` marks keys without a default.
SCHEMA: dict[str, dict[str, tuple[type, Any]]] = {
    "bagu": {
        "version": (str, REQUIRED),
        "packs": (list, []),
        "exclude": (list, []),
        "kit_dir": (str, ".bagu"),
    },
    "project": {
        "name": (str, REQUIRED),
        "repo": (str, ""),
        "default_branch": (str, "main"),
    },
    "commands": {
        "setup": (str, ""),
        "gate": (str, REQUIRED),
        "format": (str, ""),
    },
    "skills": {
        "dir": (str, ".claude/skills"),
    },
    "branches": {
        "prefix": (str, "claude/"),
        "worktree_dir": (str, ".claude/worktrees"),
    },
    "pr": {
        "types": (list, DEFAULT_PR_TYPES),
        "title_max": (int, 72),
        "body_language": (str, "en"),
    },
    "issues": {
        "bug_label": (str, "bug"),
        "enhancement_label": (str, "enhancement"),
    },
    "proposals": {
        "dir": (str, "proposals"),
        "prefix": (str, "P"),
        "digits": (int, 4),
        "placeholder": (str, "XXXX"),
        "tracking_label": (str, "proposal-tracking"),
        "topic_label_prefix": (str, "topic:"),
        "statuses": (list, DEFAULT_STATUSES),
        "closed_statuses": (list, DEFAULT_CLOSED_STATUSES),
        "topics": (list, []),
        "allow_manual": (bool, False),
    },
    "languages": {
        "primary": (str, "en"),
        "mirrors": (list, []),
        "mirror_suffix": (str, "-ja"),
        "mirror_targets": (list, []),
    },
    "docs": {
        "dir": (str, "docs"),
        "max_lines": (int, 250),
        "generated": (list, []),
        "nav": (str, ""),
        "glossary": (str, ""),
    },
    "review": {
        "model": (str, ""),
        "lenses": (list, DEFAULT_LENSES),
        "ledger_namespace": (str, "bagu-review"),
        "allowed_bots": (list, []),
    },
    "app": {
        "id_bot": (bool, False),
        "automation_bot": (bool, False),
        "environment": (str, "bagu-bots"),
        "id_bot_secret_prefix": (str, "BAGU_ID_BOT"),
        "automation_bot_secret_prefix": (str, "BAGU_AUTOMATION_BOT"),
    },
    "followup": {
        "max_wait_rounds": (int, 6),
    },
    "models": {
        "reviewer": (str, "opus"),
        "doc_fixer": (str, "sonnet"),
        "code_fixer": (str, "opus"),
    },
}

# Free-form tables: any string key, string value.
FREE_TABLES = frozenset({"workflow_files"})

_SLUG = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
# A file name directly under .github/workflows/: GitHub ignores subdirectories there.
_WORKFLOW_FILE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.ya?ml$")


@dataclass(frozen=True)
class Config:
    """A validated configuration plus the values derived from it."""

    data: dict[str, dict[str, Any]]
    # Values only the kit's manifest can compute, such as `workflows.<id>`; added by sync.
    extra: dict[str, Any] = field(default_factory=dict)

    def with_derived(self, values: dict[str, Any]) -> Config:
        """Return a copy whose `flat()` also holds `values`."""
        return replace(self, extra={**self.extra, **values})

    def get(self, dotted: str) -> Any:
        """Return the value at `section.key`, raising ConfigError for an unknown path."""
        flat = self.flat()
        if dotted not in flat:
            raise ConfigError(f"unknown setting `{dotted}`")
        return flat[dotted]

    def has_pack(self, name: str) -> bool:
        return name in self.data["bagu"]["packs"]

    def flat(self) -> dict[str, Any]:
        """Return every setting as `section.key`, including derived values."""
        out: dict[str, Any] = {}
        for section, values in self.data.items():
            for key, value in values.items():
                out[f"{section}.{key}"] = value
        out.update(derived(self.data))
        out.update(self.extra)
        return out


def derived(data: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Values computed from settings, so templates never repeat the computation."""
    p = data["proposals"]
    prefix, digits = p["prefix"], p["digits"]
    repo = data["project"]["repo"]
    owner, _, name = repo.partition("/")
    closed = {s.casefold() for s in p["closed_statuses"]}
    return {
        "proposals.open_statuses": [s for s in p["statuses"] if s.casefold() not in closed],
        "proposals.id_example": f"{prefix}-{1:0{digits}d}",
        "proposals.id_placeholder": f"{prefix}-{p['placeholder']}",
        "proposals.id_regex": rf"{re.escape(prefix)}-\d{{{digits}}}",
        "project.repo_owner": owner,
        "project.repo_name": name,
        "languages.has_mirrors": bool(data["languages"]["mirrors"]),
        "app.any": data["app"]["id_bot"] or data["app"]["automation_bot"],
    }


def _check_type(where: str, value: Any, expected: type) -> None:
    # bool is a subclass of int, so an int setting must reject True/False explicitly.
    if expected is int and isinstance(value, bool):
        raise ConfigError(f"`{where}` must be an integer, got a boolean")
    if not isinstance(value, expected):
        raise ConfigError(f"`{where}` must be {expected.__name__}, got {type(value).__name__}")
    if expected is list and not all(isinstance(v, str) for v in value):
        raise ConfigError(f"`{where}` must be a list of strings")


def _check_statuses(p: dict[str, Any]) -> None:
    # Statuses are matched case-insensitively (`find --status`, the tracking-issue decision), so
    # two names differing only in case would be one status to every tool.
    for key in ("statuses", "closed_statuses"):
        names = p[key]
        if not names or any(not n.strip() for n in names):
            raise ConfigError(f"`proposals.{key}` must be a non-empty list of non-blank names")
        folded = [n.casefold() for n in names]
        dupes = sorted({n for n in names if folded.count(n.casefold()) > 1})
        if dupes:
            raise ConfigError(f"`proposals.{key}` repeats {', '.join(dupes)}")
    known = {n.casefold() for n in p["statuses"]}
    stray = [n for n in p["closed_statuses"] if n.casefold() not in known]
    if stray:
        raise ConfigError(f"`proposals.closed_statuses` names {', '.join(stray)}, not in `proposals.statuses`")


def validate(raw: dict[str, Any]) -> Config:
    """Apply defaults and reject anything the schema does not define."""
    data: dict[str, dict[str, Any]] = {}
    for section, value in raw.items():
        if section not in SCHEMA and section not in FREE_TABLES:
            raise ConfigError(f"unknown section [{section}]")
        if not isinstance(value, dict):
            raise ConfigError(f"[{section}] must be a table")
    for section, keys in SCHEMA.items():
        given = raw.get(section, {})
        for key in given:
            if key not in keys:
                raise ConfigError(f"unknown setting `{section}.{key}`")
        resolved: dict[str, Any] = {}
        for key, (kind, default) in keys.items():
            if key in given:
                _check_type(f"{section}.{key}", given[key], kind)
                resolved[key] = given[key]
            elif default is REQUIRED:
                raise ConfigError(f"missing required setting `{section}.{key}`")
            else:
                resolved[key] = list(default) if isinstance(default, list) else default
        data[section] = resolved
    for section in FREE_TABLES:
        table = raw.get(section, {})
        for key, value in table.items():
            if not isinstance(value, str):
                raise ConfigError(f"`{section}.{key}` must be a string")
        data[section] = dict(table)
    for key, name in data["workflow_files"].items():
        if not _WORKFLOW_FILE.match(name):
            raise ConfigError(f"`workflow_files.{key}` must be a bare file name ending in .yml or .yaml, got `{name}`")

    unknown_packs = set(data["bagu"]["packs"]) - PACKS
    if unknown_packs:
        raise ConfigError(f"unknown pack(s): {', '.join(sorted(unknown_packs))}")
    if not _SLUG.match(data["proposals"]["prefix"]):
        raise ConfigError("`proposals.prefix` must start with a letter and hold only A-Z, 0-9, _ or -")
    if not 1 <= data["proposals"]["digits"] <= 8:
        raise ConfigError("`proposals.digits` must be between 1 and 8")
    _check_statuses(data["proposals"])
    kit_dir = data["bagu"]["kit_dir"]
    if not kit_dir or kit_dir.startswith("/") or ".." in kit_dir.split("/") or kit_dir.endswith("/"):
        raise ConfigError("`bagu.kit_dir` must be a relative path inside the repository, with no trailing slash")
    repo = data["project"]["repo"]
    if repo and repo.count("/") != 1:
        raise ConfigError("`project.repo` must be `owner/name`")
    if data["languages"]["mirrors"] and not data["languages"]["mirror_targets"]:
        raise ConfigError("`languages.mirror_targets` must name what is mirrored (proposals, docs)")
    bad_targets = set(data["languages"]["mirror_targets"]) - {"proposals", "docs"}
    if bad_targets:
        raise ConfigError(f"unknown mirror target(s): {', '.join(sorted(bad_targets))}")
    return Config(data)


def load(root: Path) -> Config:
    """Read and validate `<root>/.bagu/config.toml`."""
    path = root / CONFIG_PATH
    if not path.is_file():
        raise ConfigError(f"{path} not found; run `sync.py init` first")
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    return validate(raw)


def find_root(start: Path) -> Path:
    """Walk up from `start` to the directory that holds `.bagu/config.toml`."""
    for candidate in (start, *start.parents):
        if (candidate / CONFIG_PATH).is_file():
            return candidate
    raise ConfigError(f"no {CONFIG_PATH} found in {start} or any parent")
