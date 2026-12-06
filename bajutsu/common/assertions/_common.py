"""Shared leaf for the assertion evaluators.

Holds the `AssertionResult` every evaluator returns plus the tiny helpers used across the
package (regex caching, selector formatting, single-element resolution). Kept dependency-free
so the per-kind modules (`network`, `visual`, `schema`, `evaluate`) can all import it without
forming a cycle.
"""

from __future__ import annotations

import functools
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from bajutsu.common.drivers import base
from bajutsu.common.scenario import Selector
from bajutsu.common.scenario.models.assertions.count_op import CountOp

if TYPE_CHECKING:
    from bajutsu.common.assertions.visual import VisualEvidence


@functools.lru_cache(maxsize=128)
def _compile(pattern: str) -> re.Pattern[str]:
    """Cached re.compile — avoids recompiling the same pattern on every poll iteration."""
    return re.compile(pattern)


@dataclass(frozen=True)
class AssertionResult:
    """The outcome of one assertion check, carried into the manifest/report."""

    ok: bool
    kind: str
    detail: str  # what was checked (for the report)
    reason: str = ""  # failure reason (empty when ok)
    visual: VisualEvidence | None = None  # set only for `visual` assertions
    # The declared target this assertion was evaluated against (BE-0428). Set only for a scenario's
    # trailing `expect` block, whose entries may each name a different target; an inline `assert:`
    # result is already scoped by its own step's `target`, so it stays empty here.
    target: str = ""


def sel_str(sel: Selector) -> str:
    """Render a selector as `key=value` pairs for report/progress detail.

    Shared by the assertion report and the wait progress line so the two never drift.
    """
    return ", ".join(f"{k}={v!r}" for k, v in sel.as_selector().items())


# What the runner read for each `css` selector of a block, beside the tree it polled (BE-0542): the
# visible matches, or the error the browser gave for a string it rejects. The evaluator never calls
# the driver, so a `css` selector is judged against this and nothing else.
CssMatches = Mapping[str, "list[base.Element] | base.SelectorError"]


def css_candidates(sel: Selector, css: CssMatches | None) -> list[base.Element] | None:
    """The page-side matches of a `css` selector, or None when `sel` is a snapshot selector.

    Raises:
        base.SelectorError: the browser rejected the CSS string.
        RuntimeError: the runner did not read this selector, a programming error kept outside
            `SelectorError` so no caller turns it into a miss or a passing fault.
    """
    raw = sel.as_selector()
    if "css" not in raw:
        return None
    got = (css or {}).get(raw["css"])
    if got is None:
        raise RuntimeError(f"css selector {raw['css']!r} reached the evaluator without a page read")
    if isinstance(got, base.SelectorError):
        raise got
    return got


def find_all_of(
    elements: list[base.Element], sel: Selector, css: CssMatches | None = None
) -> list[base.Element]:
    """Every element `sel` matches: the snapshot's for a plain selector, the page's for `css`."""
    cand = css_candidates(sel, css)
    return base.find_all(elements, sel.as_selector()) if cand is None else cand


def _resolve_one(
    elements: list[base.Element], sel: Selector, css: CssMatches | None = None
) -> tuple[base.Element | None, str]:
    """Resolve a single element. On failure returns (None, reason).

    Ambiguous / not-found are treated as assertion failures. A `css` selector follows the same
    one-match rule over the page's own matches (BE-0542).
    """
    try:
        cand = css_candidates(sel, css)
        if cand is None:
            return base.resolve_unique(elements, sel.as_selector()), ""
        return base.only_css_match(cand, sel.as_selector()["css"]), ""
    except base.SelectorError as e:
        return None, str(e)


def count_op_label(c: CountOp) -> str:
    """Render a count operator as `==n`, `>=n`, or `<=n`."""
    if c.equals is not None:
        return f"=={c.equals}"
    if c.at_least is not None:
        return f">={c.at_least}"
    return f"<={c.at_most}"


def count_op_holds(n: int, c: CountOp) -> bool:
    """Whether a count of `n` satisfies the operator; one definition for every count-taking kind."""
    if c.equals is not None:
        return n == c.equals
    if c.at_least is not None:
        return n >= c.at_least
    return c.at_most is not None and n <= c.at_most
