"""Where the resident server's two APKs live, and the logger its lifecycle reports through."""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger("bajutsu.adb.resident")


# The pair's file names, shared by a checkout's build output and a `driver.runner.apkDir` directory
# (BE-0563).
SERVER_APK_NAME = "server-debug.apk"
TEST_APK_NAME = "server-debug-androidTest.apk"

# APK build outputs of `make -C BajutsuAndroidUIAutomatorServer build` (gitignored; the paths gradle
# writes).
_REPO_ROOT = Path(__file__).resolve().parents[4]
_APK_OUTPUTS = _REPO_ROOT / "BajutsuAndroidUIAutomatorServer/server/build/outputs/apk"
_SERVER_APK = _APK_OUTPUTS / "debug" / SERVER_APK_NAME
_TEST_APK = _APK_OUTPUTS / "androidTest/debug" / TEST_APK_NAME
