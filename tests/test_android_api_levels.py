"""The API-level adaptation the on-device Android suites share."""

from __future__ import annotations

from pathlib import Path

import pytest
from android_api_levels import without_ungrantable_notifications

from bajutsu.common.config import load_config_file, require_android, resolve

_CONFIG = Path("demos/showcase/showcase.config.yaml")
_GRANT = "android.permission.POST_NOTIFICATIONS"


@pytest.mark.parametrize(("sdk", "granted"), [(32, False), (33, True), (None, True)])
def test_notification_grant_follows_the_api_level(sdk: int | None, granted: bool) -> None:
    eff = resolve(load_config_file(_CONFIG), "showcase-compose")

    adjusted = without_ungrantable_notifications(eff, sdk)

    assert (_GRANT in require_android(adjusted).grant_permissions) is granted
