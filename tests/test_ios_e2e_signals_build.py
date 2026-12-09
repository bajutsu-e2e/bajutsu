"""The iOS signal workflow's `make` lanes install the `build` job's products (BE-0561 unit 4).

`visual`, `network` and `device-group` drive `make` targets whose build prerequisites always
rebuild. Each half can drift on its own: a job that forgets `PREBUILT=1` silently pays a cold Xcode
build again, and a `build` job that stops packaging a product the target installs fails only on a
macOS runner. These tests pin both halves without one.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "ios-e2e-signals.yml"
SHOWCASE = ROOT / "demos" / "showcase"
PREBUILT_TARGETS = ("e2e-visual", "e2e-network", "e2e-device-group")
_MAKE_RE = re.compile(r"make -C demos/showcase (e2e-[\w-]+)(.*)")


def _jobs() -> dict[str, Any]:
    jobs: dict[str, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    return jobs


def _make_invocations() -> dict[str, tuple[str, str]]:
    found: dict[str, tuple[str, str]] = {}
    for job_id, job in _jobs().items():
        for step in job.get("steps", []):
            match = _MAKE_RE.search(str(step.get("run", "")))
            if match:
                found[job_id] = (match.group(1), match.group(2))
    return found


def test_every_make_lane_installs_the_build_jobs_products() -> None:
    invocations = _make_invocations()
    assert {target for target, _ in invocations.values()} == set(PREBUILT_TARGETS)
    jobs = _jobs()
    for job_id, (_, args) in invocations.items():
        assert "PREBUILT=1" in args.split(), job_id
        assert jobs[job_id]["needs"] == ["changes", "build"], job_id
        uses = [step.get("uses", "") for step in jobs[job_id]["steps"]]
        assert "./.github/actions/download-ios-build" in uses, job_id
        assert not any(u.startswith("actions/cache@") for u in uses), job_id


def test_the_build_job_packages_every_product_the_make_lanes_install() -> None:
    steps = {s.get("name"): s for s in _jobs()["build"]["steps"]}
    built = steps["Build the apps + runner"]["run"]
    packaged = steps["Package the build products"]["run"]
    for scheme in ("swiftui-build", "swiftui-previous-build", "uikit-build"):
        assert f"make -C demos/showcase {scheme}" in built, scheme
    for app in (
        "BajutsuShowcaseSwiftUI.app",
        "BajutsuShowcaseSwiftUIPrevious.app",
        "BajutsuShowcaseUIKit.app",
    ):
        assert f"Debug-iphonesimulator/{app}" in packaged, app
    assert "BajutsuKit/Runner/build/dd/Build/Products" in packaged


@pytest.mark.skipif(shutil.which("make") is None, reason="needs make")
@pytest.mark.parametrize("target", PREBUILT_TARGETS)
@pytest.mark.parametrize("prebuilt", [True, False])
def test_prebuilt_drops_the_targets_build_prerequisites(target: str, prebuilt: bool) -> None:
    args = ["make", "-n", "-C", str(SHOWCASE), target, "SIM=sim"]
    if prebuilt:
        args.append("PREBUILT=1")
    out = subprocess.run(args, capture_output=True, text=True, check=True).stdout
    assert ("xcodebuild" in out) is not prebuilt
    assert "bajutsu run" in out
