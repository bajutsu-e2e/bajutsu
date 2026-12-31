"""The element selector — how a step or assertion addresses a UI element."""

from __future__ import annotations

import re
from typing import Any, Self, cast

from pydantic import BaseModel, ConfigDict, Field, model_validator

from bajutsu.common.drivers import base
from bajutsu.common.scenario.models._base import _Model, check_regex

# An element name: letters, digits, and hyphens, starting with a letter, so a custom element
# (`my-widget`) and an SVG element (`svg`) pass while a namespace prefix or a selector fragment does
# not (BE-0577).
_TAG_NAME = re.compile(r"[A-Za-z][A-Za-z0-9-]*")


class Selector(_Model):
    """How to address an element. Provided fields are combined with AND.

    `id` / `idMatches` accept a single value or a list of candidates; a list matches an element whose
    identifier equals (or glob-matches) *any* candidate — an OR. This lets one shared scenario carry
    every platform's form of an id (`id: [stable.refresh, stable_refresh]`), so it runs unchanged
    where the native id syntax differs — e.g. Android's `android:id`, which allows neither `.` nor
    `-`, surfaces `stable.refresh` as `stable_refresh` (BE-0221). Ambiguity is unchanged: 2+ matching
    elements on screen still fail fast.

    **List the canonical (dotted SPEC) form first.** OR matching is order-independent, but single-id
    consumers take the *first* candidate as the representative — `first_id()`, `audit.referenced_ids`
    coverage bucketing (`namespace_of` splits on `.`), and the XCUITest / Playwright codegen emitters.
    Leading with the dotted SPEC id keeps their output correct; an underscore-first list would still
    resolve at runtime but skew coverage and generate the non-portable id.
    """

    id: str | list[str] | None = Field(
        default=None,
        description="Exact element identifier; a list matches an element with any of the candidates, canonical dotted form first.",
    )
    id_matches: str | list[str] | None = Field(
        default=None,
        alias="idMatches",
        description="Glob matched against the element identifier; a list matches any candidate.",
    )
    label: str | None = Field(default=None, description="Exact element label.")
    label_matches: str | None = Field(
        default=None, alias="labelMatches", description="Regex matched against the element label."
    )
    traits: list[str] | None = Field(
        default=None, description="Traits the element must have, such as `button`."
    )
    value: str | None = Field(default=None, description="Exact element value.")
    within: Selector | None = Field(
        default=None,
        description="Scopes matches to elements spatially contained in the container this selector resolves to.",
    )
    index: int | None = Field(
        default=None,
        description="Zero-based position among several matches, negative counting from the end; a last resort.",
    )
    tag: str | None = Field(
        default=None,
        description="HTML element name such as `dialog`, `nav`, or `h2`, matched ignoring case; matches any visible element and needs a backend with tag selectors (web).",
    )

    # Only `ElementSelector` may carry `css`, and only `PointSelector` `timeout` (BE-0525, BE-0542).
    # Pydantic accepts a subclass instance into a `Selector` field as-is by default, which would let
    # an `ElementSelector` built in code carry `css` past the check below; revalidate it instead.
    model_config = ConfigDict(**_Model.model_config, revalidate_instances="subclass-instances")

    @model_validator(mode="before")
    @classmethod
    def _css_only_in_point_actions(cls, data: Any) -> Any:
        # An allow-list, not a deny-list: a position takes `css` only by declaring `ElementSelector`,
        # so a new action or assertion refuses it without being listed anywhere. The message names
        # the rule; pydantic's error location names the step and field.
        if not isinstance(data, dict):
            return data
        fields = cls.model_fields
        for key in ("css", "timeout"):
            if key not in fields and data.get(key) is not None:
                raise ValueError(
                    f"`{key}` is accepted only where a selector may carry it (BE-0525, BE-0542)"
                )
        # A revalidated subclass instance arrives as a full dump, its unset `css` / `timeout` as
        # None; drop what this class lacks so `extra="forbid"` does not reject keys that carry nothing.
        return {k: v for k, v in data.items() if k in fields or k not in ("css", "timeout")}

    @model_validator(mode="after")
    def _non_empty(self) -> Self:
        # `timeout` bounds a `css` tap's wait; it addresses nothing, so it is not a condition.
        if not self.model_dump(exclude_none=True, by_alias=True, exclude={"timeout"}):
            raise ValueError(
                "selector requires at least one condition (see docs/reference/scenario/selectors.md)"
            )
        # Reject a malformed candidate list (empty / blank / non-canonical-first) the same way a
        # config `startWhen` is checked — shared in `base` so the rule holds wherever a selector is
        # authored (BE-0221). See `base.validate_id_candidates` for why the order is enforced.
        base.validate_id_candidates("id", self.id)
        base.validate_id_candidates("idMatches", self.id_matches)
        if self.label_matches is not None:
            check_regex(self.label_matches, "labelMatches")
        if self.tag is not None and not _TAG_NAME.fullmatch(self.tag):
            raise ValueError(
                f"`tag` must be an HTML element name (letters, digits, hyphens; starts with a"
                f" letter), got {self.tag!r} (BE-0577)"
            )
        return self

    def as_selector(self) -> base.Selector:
        """Convert to the TypedDict consumed by base.resolve_unique.

        A `css` tap's `timeout` is dropped: it is a wait bound the runner passes to the driver, not
        a condition any matcher or audit description should see (BE-0525).
        """
        return cast(
            "base.Selector",
            self.model_dump(exclude_none=True, by_alias=True, exclude={"timeout"}),
        )

    def first_id(self) -> str | None:
        """The primary id candidate (the first when `id` is a list), or None (BE-0221).

        For single-id consumers — triage rename suggestions, capturePolicy `on:` matching, the
        WebView host — that want one representative id rather than the whole OR set. Selectors list
        the canonical (dotted SPEC) form first (see the class docstring), so "first" is the portable id.
        """
        if self.id is None:
            return None
        return self.id if isinstance(self.id, str) else self.id[0]


Selector.model_rebuild()  # resolve the `within: Selector` self-reference


def find_tag(node: object, *, skip: frozenset[str] = frozenset()) -> str | None:
    """The first `tag` any `Selector` inside `node` carries, `within` chains included, or None (BE-0577).

    Walks the typed models, as `find_css` does, so a `tag` key inside a free-form matcher body is
    not mistaken for a selector. `skip` names fields to leave unvisited, such as the nested step
    lists a caller visits at their own paths.
    """
    if isinstance(node, Selector):
        return node.tag if node.tag is not None else find_tag(node.within)
    if isinstance(node, BaseModel):
        return next(
            (
                t
                for name, v in node
                if name not in skip and (t := find_tag(v, skip=skip)) is not None
            ),
            None,
        )
    if isinstance(node, list):
        return next((t for v in node if (t := find_tag(v, skip=skip)) is not None), None)
    if isinstance(node, dict):
        return next((t for v in node.values() if (t := find_tag(v, skip=skip)) is not None), None)
    return None
