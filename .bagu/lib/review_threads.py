#!/usr/bin/env python3
"""List and resolve a pull request's review threads through GraphQL, with a clear REST fallback.

Usage, from the project root:

    python3 .bagu/lib/review_threads.py list --pr N [--unresolved] [--repo OWNER/NAME]
    python3 .bagu/lib/review_threads.py resolve --thread THREAD_ID

`list` prints a JSON array, one object per thread: `id` (the node id `resolve` takes), `resolved`,
`outdated`, `path`, `line`, and the first comment's `comment_id` (the REST id replies go to),
`author`, `body`, and `url`. `resolve` marks one thread resolved and prints its id.

Resolving a review thread has no REST route, so threads go through `gh api graphql`. Some sessions
cannot reach GraphQL: when `gh` is missing, the call fails, or GitHub answers with errors, the tool
prints why on stderr and exits with status 3, the signal to fall back to REST (reply to each
comment and list the threads left for a human). Status 2 is a usage error. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Callable, Sequence
from typing import Any

EXIT_UNAVAILABLE = 3

LIST_QUERY = """
query($owner: String!, $name: String!, $pr: Int!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $pr) {
      reviewThreads(first: 100, after: $cursor) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id isResolved isOutdated path line
          comments(first: 1) { nodes { databaseId author { login } body url } }
        }
      }
    }
  }
}
"""

RESOLVE_MUTATION = """
mutation($thread: ID!) {
  resolveReviewThread(input: {threadId: $thread}) { thread { id isResolved } }
}
"""

Runner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]


class GraphQLUnavailable(Exception):
    """The GraphQL call could not be made or was refused; the caller falls back to REST."""


def _run(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(args), capture_output=True, text=True, check=False)


def graphql(
    query: str, fields: dict[str, str], typed: dict[str, str] | None = None, run: Runner = _run
) -> dict[str, Any]:
    """Run one `gh api graphql` call and return its `data`.

    `fields` go as strings (`-f`); `typed` go through `-F`, which converts integers and fills the
    `{owner}`/`{repo}` placeholders from the current repository.

    Raises:
        GraphQLUnavailable: `gh` is missing, exits non-zero, prints no JSON, or reports errors.
    """
    args = ["gh", "api", "graphql", "-f", f"query={query}"]
    for key, value in fields.items():
        args += ["-f", f"{key}={value}"]
    for key, value in (typed or {}).items():
        args += ["-F", f"{key}={value}"]
    try:
        proc = run(args)
    except OSError as exc:
        raise GraphQLUnavailable(f"cannot run gh: {exc}") from exc
    try:
        payload = json.loads(proc.stdout) if proc.stdout.strip() else None
    except json.JSONDecodeError:
        payload = None
    if isinstance(payload, dict) and payload.get("errors"):
        messages = "; ".join(str(e.get("message", e)) for e in payload["errors"])
        raise GraphQLUnavailable(f"GraphQL errors: {messages}")
    if proc.returncode != 0 or not isinstance(payload, dict) or "data" not in payload:
        detail = (proc.stderr or proc.stdout).strip() or f"exit {proc.returncode}"
        raise GraphQLUnavailable(detail)
    data = payload["data"]
    return data if isinstance(data, dict) else {}


def _thread(node: dict[str, Any]) -> dict[str, Any]:
    comments = (node.get("comments") or {}).get("nodes") or [{}]
    first = comments[0] or {}
    return {
        "id": node.get("id"),
        "resolved": bool(node.get("isResolved")),
        "outdated": bool(node.get("isOutdated")),
        "path": node.get("path"),
        "line": node.get("line"),
        "comment_id": first.get("databaseId"),
        "author": (first.get("author") or {}).get("login"),
        "body": first.get("body"),
        "url": first.get("url"),
    }


def list_threads(pr: int, repo: str | None = None, run: Runner = _run) -> list[dict[str, Any]]:
    """Return every review thread of a pull request, following pagination."""
    fields: dict[str, str] = {}
    typed = {"pr": str(pr)}
    if repo:
        fields["owner"], fields["name"] = repo.split("/", 1)
    else:
        typed.update(owner="{owner}", name="{repo}")
    threads: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        page_fields = {**fields, "cursor": cursor} if cursor else fields
        data = graphql(LIST_QUERY, page_fields, typed, run)
        pull = ((data.get("repository") or {}).get("pullRequest")) or None
        if pull is None:
            raise GraphQLUnavailable(f"pull request #{pr} not found")
        page = pull["reviewThreads"]
        threads += [_thread(n) for n in page.get("nodes") or []]
        info = page.get("pageInfo") or {}
        if not info.get("hasNextPage"):
            return threads
        cursor = info.get("endCursor")


def resolve_thread(thread_id: str, run: Runner = _run) -> str:
    """Mark one review thread resolved and return its id."""
    data = graphql(RESOLVE_MUTATION, {"thread": thread_id}, run=run)
    thread = ((data.get("resolveReviewThread") or {}).get("thread")) or {}
    if not thread.get("isResolved"):
        raise GraphQLUnavailable(f"thread {thread_id} was not resolved")
    return str(thread.get("id", thread_id))


def main(argv: Sequence[str] | None = None, run: Runner = _run) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p_list = sub.add_parser("list", help="print the PR's review threads as JSON")
    p_list.add_argument("--pr", type=int, required=True)
    p_list.add_argument("--repo", help="OWNER/NAME; default: the repository of the current directory")
    p_list.add_argument("--unresolved", action="store_true", help="only threads not yet resolved")
    p_resolve = sub.add_parser("resolve", help="resolve one review thread by node id")
    p_resolve.add_argument("--thread", required=True)
    args = parser.parse_args(argv)

    if args.command == "list" and args.repo and "/" not in args.repo:
        parser.error("--repo must be OWNER/NAME")
    try:
        if args.command == "list":
            threads = list_threads(args.pr, args.repo, run)
            if args.unresolved:
                threads = [t for t in threads if not t["resolved"]]
            print(json.dumps(threads, indent=2, ensure_ascii=False))
        else:
            print(resolve_thread(args.thread, run))
    except GraphQLUnavailable as exc:
        print(f"review_threads: GraphQL unavailable ({exc}); fall back to REST.", file=sys.stderr)
        return EXIT_UNAVAILABLE
    return 0


if __name__ == "__main__":
    sys.exit(main())
