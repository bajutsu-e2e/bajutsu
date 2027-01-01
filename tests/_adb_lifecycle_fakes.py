"""An Android `Effective` config and a recording adb `run` for launch tests."""

from __future__ import annotations

from bajutsu.common.backend_cli import adb
from bajutsu.common.config import AndroidConfig, Effective
from bajutsu.common.scenario import Redact


def android_eff(
    *,
    package: str = "com.bajutsu.showcase.android.compose",
    app_path: str | None = None,
    grant_permissions: list[str] | None = None,
    device_kind: str = "device",
    resident_apk_dir: str | None = None,
) -> Effective:
    # The Android platform sub-config (BE-0126) carries package / app_path / grant_permissions.
    return Effective(
        target="showcase-compose",
        platform_config=AndroidConfig(
            package=package,
            app_path=app_path,
            grant_permissions=grant_permissions or [],
            # Most tests drive a bare serial, which reads as a physical device (BE-0518).
            device_kind=device_kind,
            resident_apk_dir=resident_apk_dir,
        ),
        backend=["android"],
        locale="en_US",
        launch_env={"SHOWCASE_UITEST": "1"},
        launch_args=[],
        id_namespaces=[],
        capture=[],
        redact=Redact(),
    )


def resolve_activity_run(calls: list[list[str]]) -> adb.RunFn:
    """An adb `run` that records every argv and answers the two queries the launch makes."""

    def run(args: list[str]) -> str:
        calls.append(args)
        if "sys.boot_completed" in args:
            return "1\n"
        if "resolve-activity" in args:
            return "com.bajutsu.showcase.android.compose/.MainActivity\n"
        if args == adb.devices_cmd():
            return ""  # make_driver's AdbDriver only queries on demand; start does not query
        if "android.intent.action.VIEW" in " ".join(args):
            return "Status: ok\n"  # the deeplink is read for a positive verdict (BE-0487)
        return ""

    return run
