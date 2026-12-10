#!/usr/bin/env python3
"""Keep GitHub in step with the proposals: one tracking issue per proposal, and topic labels.

Usage (from anywhere inside a project that enables the `proposals` pack):

    python3 .bagu/lib/issues.py sync [--dry-run]
        Open a tracking issue for every open proposal that lacks one, reopen a closed one whose
        proposal is open again, close the issue of a proposal that shipped or was shelved (with
        GitHub's `completed` or `not_planned` reason), keep titles current, and reconcile each
        issue's topic label.

    python3 .bagu/lib/issues.py pr-labels --pr N --base SHA --head SHA [--dry-run]
        Reconcile a pull request's topic labels with the proposals its diff adds or re-topics.

The sync is a pure function of each proposal's current `Status` and `Topic`, so running it twice
is a no-op. GitHub owns the facts it tracks (who is assigned, whether an issue exists), so nothing
is written back to the repository and the default workflow token is enough.

GitHub is reached through REST only, with the token in `GH_TOKEN` or `GITHUB_TOKEN`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Protocol
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bagu_config import ConfigError, find_root, load  # noqa: E402
from proposals import (  # noqa: E402
    Layout,
    ProposalError,
    iter_proposals,
    status_class,
    status_of,
    section_body,
    title_of,
)

API = "https://api.github.com"
TRACKING_COLOR = "0e8a16"
TOPIC_COLOR = "5319e7"
MARKER_RE = re.compile(r"<!-- bagu-proposal: (\S+) -->")


def marker(proposal_id: str) -> str:
    """The hidden comment that ties an issue to its proposal, whatever its title becomes."""
    return f"<!-- bagu-proposal: {proposal_id} -->"


class Client(Protocol):
    """The GitHub operations the sync needs; tests substitute an in-memory fake."""

    def list_issues(self, label: str) -> list[dict[str, Any]]: ...
    def list_labels(self) -> list[str]: ...
    def create_label(self, name: str, color: str, description: str) -> None: ...
    def create_issue(self, title: str, body: str, labels: list[str]) -> dict[str, Any]: ...
    def update_issue(self, number: int, **fields: Any) -> None: ...
    def add_labels(self, number: int, labels: list[str]) -> None: ...
    def remove_label(self, number: int, label: str) -> None: ...
    def issue_labels(self, number: int) -> list[str]: ...
    def pr_files(self, pr: int) -> list[dict[str, Any]]: ...
    def file_text(self, path: str, ref: str) -> str | None: ...


class GitHub:
    """A minimal REST client over urllib."""

    def __init__(self, repo: str, token: str, api: str = API) -> None:
        if repo.count("/") != 1:
            raise ProposalError("no repository: set `project.repo` or $GITHUB_REPOSITORY")
        self.repo, self.token, self.api = repo, token, api.rstrip("/")

    def _request(
        self, method: str, path: str, body: Any = None, accept: str = "application/vnd.github+json"
    ) -> tuple[Any, dict[str, str]]:
        url = path if path.startswith("http") else f"{self.api}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Accept", accept)
        request.add_header("X-GitHub-Api-Version", "2022-11-28")
        request.add_header("User-Agent", "bagu-issues")
        if self.token:
            request.add_header("Authorization", f"Bearer {self.token}")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - https API
            raw = response.read()
            headers = dict(response.headers.items())
        if accept.endswith("raw"):
            return raw.decode("utf-8"), headers
        return (json.loads(raw) if raw else None), headers

    def _paginate(self, path: str) -> list[Any]:
        items: list[Any] = []
        url: str | None = path
        while url:
            page, headers = self._request("GET", url)
            items += page
            url = None
            for part in headers.get("Link", headers.get("link", "")).split(","):
                if 'rel="next"' in part:
                    url = part[part.find("<") + 1 : part.find(">")]
        return items

    def _repo(self, rest: str) -> str:
        return f"/repos/{self.repo}{rest}"

    def list_issues(self, label: str) -> list[dict[str, Any]]:
        path = self._repo(f"/issues?labels={quote(label, safe='')}&state=all&per_page=100")
        return [i for i in self._paginate(path) if "pull_request" not in i]

    def list_labels(self) -> list[str]:
        return [label["name"] for label in self._paginate(self._repo("/labels?per_page=100"))]

    def create_label(self, name: str, color: str, description: str) -> None:
        try:
            self._request("POST", self._repo("/labels"), {"name": name, "color": color, "description": description})
        except urllib.error.HTTPError as exc:
            if exc.code != 422:  # 422: it already exists, created by a concurrent run
                raise

    def create_issue(self, title: str, body: str, labels: list[str]) -> dict[str, Any]:
        issue, _ = self._request("POST", self._repo("/issues"), {"title": title, "body": body, "labels": labels})
        return issue

    def update_issue(self, number: int, **fields: Any) -> None:
        self._request("PATCH", self._repo(f"/issues/{number}"), fields)

    def add_labels(self, number: int, labels: list[str]) -> None:
        self._request("POST", self._repo(f"/issues/{number}/labels"), {"labels": labels})

    def remove_label(self, number: int, label: str) -> None:
        try:
            self._request("DELETE", self._repo(f"/issues/{number}/labels/{quote(label, safe='')}"))
        except urllib.error.HTTPError as exc:
            if exc.code != 404:  # already gone, removed by hand
                raise

    def issue_labels(self, number: int) -> list[str]:
        return [label["name"] for label in self._paginate(self._repo(f"/issues/{number}/labels?per_page=100"))]

    def pr_files(self, pr: int) -> list[dict[str, Any]]:
        return self._paginate(self._repo(f"/pulls/{pr}/files?per_page=100"))

    def file_text(self, path: str, ref: str) -> str | None:
        try:
            text, _ = self._request(
                "GET",
                self._repo(f"/contents/{quote(path)}?ref={quote(ref, safe='')}"),
                accept="application/vnd.github.raw",
            )
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            raise
        return text


# ---------------------------------------------------------------------------------------------
# Tracking issues


@dataclass(frozen=True)
class Info:
    """What a tracking issue needs from one numbered proposal."""

    id: str
    stem: str
    title: str
    status: str
    topic: str
    intro: str


def scan(layout: Layout) -> list[Info]:
    """Numbered proposals with a readable Status, sorted by id.

    A placeholder has no permanent id yet, so it gets its issue on the run after allocation.
    """
    infos = []
    for p in iter_proposals(layout):
        if p.is_placeholder or not p.file().is_file():
            continue
        text = p.file().read_text(encoding="utf-8")
        fields = layout.fields(text)
        status = status_of(fields)
        if status is None:
            continue
        infos.append(
            Info(
                id=p.id,
                stem=p.name,
                title=title_of(text, p.id) or p.slug,
                status=status,
                topic=fields.get("Topic", ""),
                intro=section_body(text),
            )
        )
    return sorted(infos, key=lambda i: i.id)


@dataclass(frozen=True)
class Action:
    """One change to make on GitHub. `number` is None for an issue that does not exist yet."""

    kind: str  # create | reopen | close | retitle | adopt | add-labels | remove-label
    id: str
    number: int | None = None
    payload: dict[str, Any] = field(default_factory=dict)

    def describe(self) -> str:
        target = f"#{self.number}" if self.number is not None else "new issue"
        detail = ", ".join(f"{k}={v!r}" for k, v in self.payload.items() if k != "body")
        return f"{self.kind} {target} for {self.id}" + (f" ({detail})" if detail else "")


def issue_id(layout: Layout, issue: dict[str, Any]) -> str | None:
    """The proposal id an issue tracks: its hidden marker, else the id in its title."""
    if m := MARKER_RE.search(issue.get("body") or ""):
        return m.group(1)
    pattern = re.compile(rf"(?<![\w-]){re.escape(layout.prefix)}-\d{{{layout.digits}}}(?!\w)")
    m = pattern.search(issue.get("title") or "")
    return m.group(0) if m else None


def index_issues(layout: Layout, issues: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Map each proposal id to its tracking issue; an open one wins, then the newest."""
    chosen: dict[str, dict[str, Any]] = {}
    for issue in issues:
        pid = issue_id(layout, issue)
        if pid is None:
            continue
        current = chosen.get(pid)
        rank = (issue["state"] == "open", issue["number"])
        if current is None or rank > (current["state"] == "open", current["number"]):
            chosen[pid] = issue
    return chosen


def issue_title(info: Info) -> str:
    return f"[{info.id}] {info.title}"


def issue_body(layout: Layout, info: Info) -> str:
    href = f"https://github.com/{layout.repo}/blob/{layout.default_branch}/{layout.rel_dir}/{info.stem}/{info.stem}.md"
    lines = [
        f"Tracking issue for proposal **[{info.id}]({href})**.",
        "",
        "Assign yourself when you pick the proposal up; leave it unassigned while it is up for grabs. "
        "This issue opens, closes, and reopens automatically from the proposal's `Status`: "
        "do not close it by hand.",
    ]
    if info.intro:
        lines += ["", *(f"> {line}" if line else ">" for line in info.intro.splitlines())]
    lines += ["", marker(info.id)]
    return "\n".join(lines)


def topic_label(layout: Layout, prefix: str | None, topic: str) -> str | None:
    # A None prefix means the project turned topic labels off (`proposals.topic_labels`).
    if prefix is None:
        return None
    return f"{prefix}{topic}" if topic and topic in layout.topics else None


def plan_tracking(
    layout: Layout, infos: list[Info], issues: list[dict[str, Any]], topic_prefix: str | None
) -> list[Action]:
    """The actions that make GitHub's tracking issues match the proposals. Pure."""
    by_id = index_issues(layout, issues)
    actions: list[Action] = []
    for info in infos:
        cls = status_class(info.status, layout.closed_statuses)
        issue = by_id.get(info.id)
        wanted_topic = topic_label(layout, topic_prefix, info.topic)
        if issue is None:
            if cls == "open":
                labels = [layout.tracking_label] + ([wanted_topic] if wanted_topic else [])
                actions.append(
                    Action("create", info.id, None, {"title": issue_title(info), "body": issue_body(layout, info), "labels": labels})
                )
            continue
        number = issue["number"]
        is_open = issue["state"] == "open"
        if cls == "open" and not is_open:
            actions.append(Action("reopen", info.id, number, {"state": "open", "state_reason": "reopened"}))
            is_open = True
        elif cls != "open" and is_open:
            actions.append(Action("close", info.id, number, {"state": "closed", "state_reason": cls}))
            is_open = False
        if is_open and issue.get("title") != issue_title(info):
            actions.append(Action("retitle", info.id, number, {"title": issue_title(info)}))
        body = issue.get("body") or ""
        if not MARKER_RE.search(body):
            # Found by title alone: stamp the marker so a later retitle cannot lose the issue.
            actions.append(Action("adopt", info.id, number, {"body": f"{body.rstrip()}\n\n{marker(info.id)}".lstrip()}))
        if layout.topics and topic_prefix is not None:
            names = {label["name"] if isinstance(label, dict) else label for label in issue.get("labels", [])}
            current = {n for n in names if n.startswith(topic_prefix)}
            desired = {wanted_topic} if wanted_topic else set()
            if desired - current:
                actions.append(Action("add-labels", info.id, number, {"labels": sorted(desired - current)}))
            for extra in sorted(current - desired):
                actions.append(Action("remove-label", info.id, number, {"label": extra}))
    return actions


def ensure_labels(client: Client, layout: Layout, needed: set[str], topic_prefix: str) -> list[str]:
    """Create any needed label that does not exist yet; return the names created."""
    existing = set(client.list_labels())
    created = []
    for name in sorted(needed - existing):
        if name == layout.tracking_label:
            client.create_label(name, TRACKING_COLOR, "Tracks who works on an open proposal")
        else:
            client.create_label(name, TOPIC_COLOR, f"Proposal topic: {name[len(topic_prefix):]}")
        created.append(name)
    return created


def apply(client: Client, actions: list[Action]) -> None:
    for a in actions:
        if a.kind == "create":
            client.create_issue(a.payload["title"], a.payload["body"], a.payload["labels"])
        elif a.kind in {"reopen", "close", "retitle", "adopt"}:
            assert a.number is not None
            client.update_issue(a.number, **a.payload)
        elif a.kind == "add-labels":
            assert a.number is not None
            client.add_labels(a.number, a.payload["labels"])
        elif a.kind == "remove-label":
            assert a.number is not None
            client.remove_label(a.number, a.payload["label"])
        else:  # pragma: no cover - plan_tracking emits only the kinds above
            raise ProposalError(f"unknown action {a.kind}")


def sync(client: Client, layout: Layout, topic_prefix: str | None, *, dry_run: bool = False) -> list[Action]:
    """Reconcile tracking issues and their topic labels; return the actions taken (or planned)."""
    actions = plan_tracking(layout, scan(layout), client.list_issues(layout.tracking_label), topic_prefix)
    needed: set[str] = set()
    if any(a.kind == "create" for a in actions):
        needed.add(layout.tracking_label)
    for a in actions:
        if a.kind in {"create", "add-labels"}:
            needed |= {n for n in a.payload["labels"] if topic_prefix and n.startswith(topic_prefix)}
    for a in actions:
        print(("would " if dry_run else "") + a.describe())
    if not dry_run:
        if needed:
            ensure_labels(client, layout, needed, topic_prefix)
        apply(client, actions)
    if not actions:
        print("Tracking issues already match every proposal's Status; nothing to do.")
    return actions


# ---------------------------------------------------------------------------------------------
# Pull request topic labels


EDIT_STATUSES = frozenset({"modified", "renamed", "changed"})


def primary_file(layout: Layout, path: str) -> bool:
    """Whether `path` is a proposal's primary file (not a mirror, not a nested file)."""
    rel = PurePosixPath(path)
    inside = PurePosixPath(layout.rel_dir)
    if rel.parent.parent != inside:
        return False
    d = rel.parent.name
    is_proposal = layout.numbered_re.match(d) or layout.placeholder_re.match(d)
    return bool(is_proposal) and rel.name == f"{d}.md"


def plan_pr_labels(
    layout: Layout,
    files: list[dict[str, Any]],
    read_head: Callable[[str], str | None],
    read_base: Callable[[str], str | None],
    current_labels: set[str],
    topic_prefix: str,
) -> tuple[list[str], list[str], list[str]]:
    """(labels to add, labels to remove, warnings) for a pull request. Pure.

    Reconciles toward the set the whole base-to-head diff calls for, rather than replaying a
    delta, so a proposal re-topicked mid-review never keeps its old label: the topic of every added
    proposal, plus the new topic of every proposal whose Topic changed. A shipped proposal has no
    open review left to triage and contributes nothing.
    """
    desired: set[str] = set()
    warnings: list[str] = []
    for entry in files:
        path = entry["filename"]
        if not primary_file(layout, path):
            continue
        head = read_head(path)
        if head is None:
            continue
        fields = layout.fields(head)
        status = status_of(fields)
        if status is not None and status_class(status, layout.closed_statuses) == "completed":
            continue
        topic = fields.get("Topic")
        if entry["status"] in EDIT_STATUSES:
            before = read_base(entry.get("previous_filename") or path)
            if before is not None and layout.fields(before).get("Topic") == topic:
                continue
        elif entry["status"] != "added":
            continue
        if not topic:
            continue
        label = topic_label(layout, topic_prefix, topic)
        if label is None:
            warnings.append(f"{path}: Topic {topic!r} is not in proposals.topics; no label for it")
            continue
        desired.add(label)
    current = {n for n in current_labels if n.startswith(topic_prefix)}
    return sorted(desired - current), sorted(current - desired), warnings


def pr_labels(
    client: Client, layout: Layout, topic_prefix: str, pr: int, base: str, head: str, current: set[str],
    *, dry_run: bool = False,
) -> tuple[list[str], list[str]]:
    adds, removes, warnings = plan_pr_labels(
        layout,
        client.pr_files(pr),
        lambda p: client.file_text(p, head),
        lambda p: client.file_text(p, base),
        current,
        topic_prefix,
    )
    for w in warnings:
        print(f"::warning::{w}", file=sys.stderr)
    for label in adds:
        print(f"{'would add' if dry_run else 'add'} {label}")
    for label in removes:
        print(f"{'would remove' if dry_run else 'remove'} {label}")
    if not dry_run:
        if adds:
            ensure_labels(client, layout, set(adds), topic_prefix)
            client.add_labels(pr, adds)
        for label in removes:
            client.remove_label(pr, label)
    return adds, removes


# ---------------------------------------------------------------------------------------------
# CLI


def main(argv: list[str] | None = None, client: Client | None = None) -> int:
    parser = argparse.ArgumentParser(prog="issues.py", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sync", help="reconcile tracking issues and their topic labels")
    s.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("pr-labels", help="reconcile a pull request's topic labels")
    p.add_argument("--pr", type=int, required=True)
    p.add_argument("--base", required=True, help="the pull request's base commit")
    p.add_argument("--head", required=True, help="the pull request's head commit")
    p.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        root = find_root(Path.cwd())
        config = load(root)
        if not config.has_pack("proposals"):
            raise ProposalError("the `proposals` pack is not enabled in .bagu/config.toml")
        layout = Layout.from_config(root, config)
        labels_on = config.data["proposals"]["topic_labels"]
        prefix = config.data["proposals"]["topic_label_prefix"] if labels_on else None
        if client is None:
            token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
            if not token and not args.dry_run:
                raise ProposalError("set GH_TOKEN or GITHUB_TOKEN")
            client = GitHub(layout.repo, token)
        if args.cmd == "sync":
            sync(client, layout, prefix, dry_run=args.dry_run)
            return 0
        if args.cmd == "pr-labels":
            if not layout.topics or prefix is None:
                print("proposals.topics is empty or proposals.topic_labels is off; no topic labels to manage.")
                return 0
            current = set(client.issue_labels(args.pr))
            pr_labels(client, layout, prefix, args.pr, args.base, args.head, current, dry_run=args.dry_run)
            return 0
    except (ProposalError, ConfigError) as exc:
        print(f"issues: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    sys.exit(main())
