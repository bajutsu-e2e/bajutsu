"""The lifecycle defaults a platform inherits when it has nothing of its own to add."""

from __future__ import annotations

from typing import Any, cast

import pytest

from bajutsu.common.platform_lifecycle.environments._base import _BaseEnvironment


class _Bare(_BaseEnvironment):
    def teardown(self, driver: Any, eff: Any) -> None:
        return None


def test_defaults_decline_quietly() -> None:
    env = _Bare()
    env.request_prestart(cast(Any, None))
    env.request_device_replacement()
    assert env.replaced_device() is None


def test_an_environment_without_teardown_cannot_be_built() -> None:
    class _NoTeardown(_BaseEnvironment):
        pass

    with pytest.raises(TypeError, match="teardown"):
        _NoTeardown()  # type: ignore[abstract]
