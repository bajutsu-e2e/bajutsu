"""Render bagu templates: substitutions, conditionals, includes, and extension points.

The template language is line-oriented on purpose. Directives sit alone on a line, so they can
live inside a YAML comment, a Markdown comment, or a shell comment without breaking the host
format's own tooling, and a reader can see at a glance which lines a project setting controls.

Syntax (see docs/templates.md for the full contract):

    @@section.key@@              value substitution, anywhere in a line
    @@section.key|json@@         value as JSON (strings quoted, lists as arrays)
    @@section.key|regex@@        value with regex metacharacters escaped
    @@section.key|lines@@        a list value, one item per line
    @@if EXPR@@ / @@else@@ / @@endif@@     conditional block (directive lines are dropped)
    @@include procedures/NAME.md@@         rendered contents of another template
    @@ext POINT@@                          the project's `.bagu/ext/<scope>/<POINT>.md`, or nothing

EXPR is `KEY`, `!KEY`, `pack:NAME`, `!pack:NAME`, or `KEY==VALUE` / `KEY!=VALUE`.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bagu_config import Config

_SUB = re.compile(r"@@([a-z_]+\.[a-z_]+)(?:\|([a-z]+))?@@")
_DIRECTIVE = re.compile(r"@@(if|else|endif|include|ext)(?:\s+([^@]+?))?\s*@@")


class RenderError(ValueError):
    """A template is malformed or names a setting the schema does not define."""


@dataclass
class RenderContext:
    """What a render needs beyond the template text."""

    config: Config
    templates_root: Path
    ext_root: Path
    ext_scope: str = ""
    # Extension points each scope declares, collected so `check` can reject stray ext files.
    declared_points: dict[str, set[str]] = field(default_factory=dict)
    _include_stack: list[str] = field(default_factory=list)


def _format(value: Any, fmt: str | None, where: str) -> str:
    if fmt is None:
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, list):
            return ", ".join(value)
        return str(value)
    if fmt == "json":
        return json.dumps(value, ensure_ascii=False)
    if fmt == "regex":
        if isinstance(value, list):
            return "|".join(re.escape(v) for v in value)
        return re.escape(str(value))
    if fmt == "lines":
        if not isinstance(value, list):
            raise RenderError(f"{where}: `|lines` needs a list setting")
        return "\n".join(value)
    raise RenderError(f"{where}: unknown filter `|{fmt}`")


def _substitute(line: str, ctx: RenderContext, where: str) -> str:
    flat = ctx.config.flat()

    def repl(match: re.Match[str]) -> str:
        key, fmt = match.group(1), match.group(2)
        if key not in flat:
            raise RenderError(f"{where}: unknown setting `@@{key}@@`")
        return _format(flat[key], fmt, where)

    return _SUB.sub(repl, line)


def evaluate(expr: str, config: Config, where: str = "<expr>") -> bool:
    """Evaluate a condition expression against the configuration."""
    expr = expr.strip()
    negate = expr.startswith("!")
    if negate:
        expr = expr[1:].strip()
    if expr.startswith("pack:"):
        result = config.has_pack(expr[len("pack:") :])
    else:
        flat = config.flat()
        op = "==" if "==" in expr else "!=" if "!=" in expr else None
        if op:
            key, _, want = (part.strip() for part in expr.partition(op))
            if key not in flat:
                raise RenderError(f"{where}: unknown setting `{key}` in condition")
            equal = str(_format(flat[key], None, where)) == want
            result = equal if op == "==" else not equal
        else:
            if expr not in flat:
                raise RenderError(f"{where}: unknown setting `{expr}` in condition")
            result = bool(flat[expr])
    return not result if negate else result


def render(text: str, ctx: RenderContext, where: str) -> str:
    """Render one template's text."""
    out: list[str] = []
    # Each frame: (this branch active, any branch taken, parent active).
    stack: list[tuple[bool, bool, bool]] = []
    active = True
    for lineno, line in enumerate(text.splitlines(keepends=True), start=1):
        here = f"{where}:{lineno}"
        match = _DIRECTIVE.search(line)
        if match:
            kind, arg = match.group(1), (match.group(2) or "").strip()
            if kind == "if":
                cond = evaluate(arg, ctx.config, here) if active else False
                stack.append((cond, cond, active))
                active = active and cond
                continue
            if kind == "else":
                if not stack:
                    raise RenderError(f"{here}: @@else@@ without @@if@@")
                _, taken, parent = stack[-1]
                stack[-1] = (not taken, True, parent)
                active = parent and not taken
                continue
            if kind == "endif":
                if not stack:
                    raise RenderError(f"{here}: @@endif@@ without @@if@@")
                _, _, parent = stack.pop()
                active = parent
                continue
            if not active:
                continue
            if kind == "include":
                out.append(_include(arg, ctx, here))
                continue
            if kind == "ext":
                out.append(_extension(arg, ctx, here))
                continue
        if active:
            out.append(_substitute(line, ctx, here))
    if stack:
        raise RenderError(f"{where}: @@if@@ without @@endif@@")
    return "".join(out)


def _include(name: str, ctx: RenderContext, where: str) -> str:
    if not re.fullmatch(r"procedures/[a-z0-9-]+\.md", name):
        raise RenderError(f"{where}: includes must name procedures/<name>.md, got `{name}`")
    if name in ctx._include_stack:
        raise RenderError(f"{where}: include cycle through {name}")
    path = ctx.templates_root / name
    if not path.is_file():
        raise RenderError(f"{where}: missing include {name}")
    ctx._include_stack.append(name)
    try:
        body = render(path.read_text(encoding="utf-8"), ctx, name)
    finally:
        ctx._include_stack.pop()
    return body if body.endswith("\n") or not body else body + "\n"


def _extension(point: str, ctx: RenderContext, where: str) -> str:
    if not re.fullmatch(r"[a-z0-9-]+", point):
        raise RenderError(f"{where}: bad extension point name `{point}`")
    if not ctx.ext_scope:
        raise RenderError(f"{where}: @@ext@@ used in a file with no ext_scope")
    ctx.declared_points.setdefault(ctx.ext_scope, set()).add(point)
    path = ctx.ext_root / ctx.ext_scope / f"{point}.md"
    if not path.is_file():
        return ""
    body = path.read_text(encoding="utf-8")
    return body if body.endswith("\n") or not body else body + "\n"
