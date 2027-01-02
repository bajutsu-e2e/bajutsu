"""The status colouring the report gives a recorded response status."""

import pytest

from bajutsu.common.report.format import _status_class


@pytest.mark.parametrize(
    ("status", "expected"),
    [(200, "ok"), (399, "ok"), (404, "ng"), (101, ""), (True, ""), ("200", ""), (None, "")],
)
def test_status_class(status: object, expected: str) -> None:
    assert _status_class(status) == expected
