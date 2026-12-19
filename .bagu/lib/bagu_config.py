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
    sys.exit(
        f"bagu needs Python 3.11 or newer (for tomllib); this is {sys.version.split()[0]}. "
        "Run it with a newer interpreter, and set `bagu.python` in .bagu/config.toml to that "
        "interpreter so generated hooks and skills use it too."
    )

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
        "python": (str, "python3"),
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
        "cleanup": (str, ""),
    },
    "skills": {
        "dir": (str, ".claude/skills"),
    },
    "branches": {
        "prefix": (str, "claude/"),
        "worktree_dir": (str, ".claude/worktrees"),
        "worktree_command": (str, ""),
    },
    "pr": {
        "types": (list, DEFAULT_PR_TYPES),
        "title_max": (int, 72),
        "body_language": (str, "en"),
        "scopes": (list, []),
        "scope_optional": (list, ["docs"]),
        "id_prefix": (str, ""),
        "id_digits": (int, 0),
        "title_pattern": (str, ""),
        "docs_only_ready": (bool, True),
        "all_ready": (bool, False),
        "ready_reviewers": (list, []),
        "auto_merge_types": (list, []),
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
        "topic_labels": (bool, True),
        "statuses": (list, DEFAULT_STATUSES),
        "closed_statuses": (list, DEFAULT_CLOSED_STATUSES),
        "topics": (list, []),
        "allow_manual": (bool, False),
        "metadata_marker": (str, "proposal-metadata"),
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
        "lint_command": (str, ""),
        "prose_lint_command": (str, ""),
    },
    "review": {
        "model": (str, ""),
        "lenses": (list, DEFAULT_LENSES),
        "ledger_namespace": (str, "bagu-review"),
        "allowed_bots": (list, []),
        "fail_on_findings": (bool, False),
        "provider": (str, "anthropic"),
        "bedrock_role_secret": (str, "AWS_BEDROCK_ROLE_ARN"),
        "bedrock_model_var": (str, "BEDROCK_MODEL_ID"),
        "bedrock_region_var": (str, "AWS_REGION"),
        "bedrock_region": (str, "us-east-1"),
    },
    "app": {
        "id_bot": (bool, False),
        "automation_bot": (bool, False),
        "environment": (str, "bagu-bots"),
        "id_bot_secret_prefix": (str, "BAGU_ID_BOT"),
        "automation_bot_secret_prefix": (str, "BAGU_AUTOMATION_BOT"),
    },
    "hooks": {
        "require_gitleaks": (bool, False),
    },
    "commit": {
        "msg_lint_command": (str, ""),
    },
    "followup": {
        "max_wait_rounds": (int, 6),
        "max_ci_wait_rounds": (int, 0),
        "max_review_wait_rounds": (int, 0),
    },
    "models": {
        "reviewer": (str, "opus"),
        "doc_fixer": (str, "sonnet"),
        "code_fixer": (str, "opus"),
    },
}

# Free-form tables: any string key, string value.
FREE_TABLES = frozenset({"workflow_files"})

# A GitHub Actions secret or variable name, less the `_CLIENT_ID` / `_PRIVATE_KEY` suffix the
# workflows append.
_SECRET_PREFIX = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_SLUG = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
# The marker sits inside an HTML comment and is matched literally: `--`, `>`, or a space would
# end or blur the comment, and a leading `/` would read as the closing marker.
_MARKER = re.compile(r"^[A-Za-z](?:[A-Za-z0-9_]|-(?!-))*$")
# A secret or variable name GitHub accepts: letters, digits, and `_`, not starting with a digit.
_ACTIONS_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_REGION = re.compile(r"^[a-z0-9-]+$")
REVIEW_PROVIDERS = ("anthropic", "bedrock", "auto")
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
    kit = f"{data['bagu']['python']} {data['bagu']['kit_dir']}"
    app, followup = data["app"], data["followup"]
    id_prefix, id_digits = pr_id(data)
    return {
        "docs.lint_effective": data["docs"]["lint_command"] or f"{kit}/lib/lint_docs.py",
        "commit.msg_lint_effective": data["commit"]["msg_lint_command"] or f"{kit}/lib/pr_lint.py --commit-msg",
        "proposals.manage_topic_labels": bool(p["topics"]) and p["topic_labels"],
        "proposals.open_statuses": [s for s in p["statuses"] if s.casefold() not in closed],
        "proposals.id_example": f"{prefix}-{1:0{digits}d}",
        "proposals.id_placeholder": f"{prefix}-{p['placeholder']}",
        "proposals.id_regex": rf"{re.escape(prefix)}-\d{{{digits}}}",
        "project.repo_owner": owner,
        "project.repo_name": name,
        "languages.has_mirrors": bool(data["languages"]["mirrors"]),
        "app.any": app["id_bot"] or app["automation_bot"],
        # GitHub matches secret names case-insensitively, so one prefix spelled twice is one App.
        "app.shared": app["id_bot_secret_prefix"].upper() == app["automation_bot_secret_prefix"].upper(),
        "pr.id_example": f"{id_prefix}-{1:0{id_digits}d}" if id_prefix else "",
        "followup.ci_wait_limit": followup["max_ci_wait_rounds"] or followup["max_wait_rounds"],
        "followup.review_wait_limit": followup["max_review_wait_rounds"] or followup["max_wait_rounds"],
    }


def pr_id(data: dict[str, dict[str, Any]]) -> tuple[str, int]:
    """The id prefix and width a PR title carries: `pr.id_*`, else the proposals pack's, else none."""
    pr, p = data["pr"], data["proposals"]
    if pr["id_prefix"]:
        return pr["id_prefix"], pr["id_digits"] or p["digits"]
    if "proposals" in data["bagu"]["packs"]:
        return p["prefix"], p["digits"]
    return "", 0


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


def _check_review(r: dict[str, Any]) -> None:
    # These names land unquoted in `${{ secrets.X }}` / `${{ vars.X }}` expressions, so anything
    # GitHub would not accept as a name must fail here rather than as a broken workflow.
    if r["provider"] not in REVIEW_PROVIDERS:
        raise ConfigError(f"`review.provider` must be one of {', '.join(REVIEW_PROVIDERS)}, got `{r['provider']}`")
    for key in ("bedrock_role_secret", "bedrock_model_var", "bedrock_region_var"):
        name = r[key]
        if not _ACTIONS_NAME.match(name) or name.upper().startswith("GITHUB_"):
            raise ConfigError(f"`review.{key}` must be a secret or variable name (letters, digits, `_`; no `GITHUB_` prefix)")
    if not _REGION.match(r["bedrock_region"]):
        raise ConfigError("`review.bedrock_region` must be an AWS region such as `us-east-1`")


def _check_pr(pr: dict[str, Any]) -> None:
    if pr["title_max"] < 0:
        raise ConfigError("`pr.title_max` must be 0 (no limit) or a positive length")
    if pr["id_prefix"] and not _SLUG.match(pr["id_prefix"]):
        raise ConfigError("`pr.id_prefix` must start with a letter and hold only A-Z, 0-9, _ or -")
    if pr["id_digits"] and not 1 <= pr["id_digits"] <= 8:
        raise ConfigError("`pr.id_digits` must be 0 (the proposals pack's width) or between 1 and 8")
    if pr["all_ready"] and not pr["docs_only_ready"]:
        raise ConfigError("`pr.all_ready` covers documentation too, so `pr.docs_only_ready` cannot be false")
    stray = [t for t in pr["auto_merge_types"] if t not in pr["types"]]
    if stray:
        raise ConfigError(f"`pr.auto_merge_types` names {', '.join(stray)}, not in `pr.types`")
    if pr["title_pattern"]:
        try:
            re.compile(pr["title_pattern"])
        except re.error as exc:
            raise ConfigError(f"`pr.title_pattern` is not a valid regular expression: {exc}") from exc


def _check_app_and_followup(data: dict[str, dict[str, Any]]) -> None:
    for key in ("id_bot_secret_prefix", "automation_bot_secret_prefix"):
        value = data["app"][key]
        # GitHub rejects secret names outside this alphabet and reserves the GITHUB_ prefix.
        if not _SECRET_PREFIX.match(value) or value.upper().startswith("GITHUB_"):
            raise ConfigError(f"`app.{key}` must be a secret name prefix (letters, digits, `_`; not `GITHUB_`)")
    for key in ("max_wait_rounds", "max_ci_wait_rounds", "max_review_wait_rounds"):
        if data["followup"][key] < 0:
            raise ConfigError(f"`followup.{key}` must not be negative")
    if data["followup"]["max_wait_rounds"] < 1:
        raise ConfigError("`followup.max_wait_rounds` must be at least 1")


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
    _check_pr(data["pr"])
    _check_app_and_followup(data)
    if not _MARKER.match(data["proposals"]["metadata_marker"]):
        raise ConfigError("`proposals.metadata_marker` must be one word of letters, digits, `_` or `-`, starting with a letter")
    _check_review(data["review"])
    kit_dir = data["bagu"]["kit_dir"]
    if not kit_dir or kit_dir.startswith("/") or ".." in kit_dir.split("/") or kit_dir.endswith("/"):
        raise ConfigError("`bagu.kit_dir` must be a relative path inside the repository, with no trailing slash")
    # The command is run once per topic, so without the placeholder every topic would collide.
    worktree_command = data["branches"]["worktree_command"]
    if worktree_command and "{topic}" not in worktree_command:
        raise ConfigError("`branches.worktree_command` must contain the `{topic}` placeholder")
    if not data["bagu"]["python"].strip():
        raise ConfigError("`bagu.python` must name an interpreter, such as `python3`")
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
