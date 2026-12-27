"""How the on-device Android suites adapt to the API level of the emulator they run on."""

from __future__ import annotations

import dataclasses
import subprocess

from bajutsu.common.backend_cli import adb
from bajutsu.common.config import Effective, require_android

API_33 = 33


def device_sdk(serial: str) -> int | None:
    """The emulator's API level, or None when it cannot be read."""
    try:
        return int(adb.real_run(adb.get_prop_cmd(serial, "ro.build.version.sdk")).strip())
    except (subprocess.CalledProcessError, OSError, ValueError):
        return None


def without_ungrantable_notifications(eff: Effective, sdk: int | None) -> Effective:
    """Skip the notification grant on an emulator below API 33 (BE-0537).

    `POST_NOTIFICATIONS` is a runtime permission only from API 33, so `pm grant` of it fails on
    API 32 and every launch errors. Notifications are on by default there, so the omitted grant
    leaves the app's preconditions unchanged.
    """
    if sdk is None or sdk >= API_33:
        return eff
    cfg = require_android(eff)
    kept = [p for p in cfg.grant_permissions if p != "android.permission.POST_NOTIFICATIONS"]
    return dataclasses.replace(
        eff, platform_config=dataclasses.replace(cfg, grant_permissions=kept)
    )
