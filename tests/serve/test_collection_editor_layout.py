"""The collection editor's fields keep their own height inside a tiled panel.

The tiler gives every field in a `.tile-leaf` a `flex-basis` so it claims the free width of a row.
`.colnote` stacks its fields in a column, where the same basis is a height, so the title input and
note textarea stretched into tall boxes that pushed Save out of view. Only a browser observes layout,
so this pins the declaration that opts the column out, and the fix was measured in one.
"""

from __future__ import annotations

import re

from _shared import stylesheet_declarations


def test_the_collection_editor_column_opts_out_of_the_tiler_field_basis() -> None:
    """The override must outrank `.tile-leaf :is(input:not(…),…)`, so it names both ancestors."""
    rule = stylesheet_declarations(
        ".tile-root .tile-leaf .colnote :is(input,select,textarea,button)"
    )
    assert re.search(r"\bflex\s*:\s*none\b", rule)


def test_the_note_keeps_its_two_rows() -> None:
    """Without the tiler's basis the component's one-line height would clip the second row."""
    rule = stylesheet_declarations(".colnote textarea")
    assert re.search(r"\bheight\s*:\s*auto\b", rule)
