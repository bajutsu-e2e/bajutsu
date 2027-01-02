"""A driver's `UNSUPPORTED` table stays in step with the defaults it words."""

from __future__ import annotations

from typing import ClassVar

import pytest

from bajutsu.common.drivers.base.unsupported_operations import UnsupportedOperations


def test_a_key_that_words_no_default_is_refused() -> None:
    with pytest.raises(TypeError, match=r"words no default.*swipee"):

        class _Stale(UnsupportedOperations):
            UNSUPPORTED: ClassVar[dict[str, str]] = {"swipee": "no"}


def test_a_default_neither_implemented_nor_worded_is_refused() -> None:
    with pytest.raises(TypeError, match=r"neither implements nor refuses.*swipe"):

        class _Silent(UnsupportedOperations):
            pass
