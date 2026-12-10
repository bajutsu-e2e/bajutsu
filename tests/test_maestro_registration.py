"""`--backend maestro` resolves through the opt-in table, and `--backend android` never does."""

from __future__ import annotations

import collections
from pathlib import Path

import pytest

from bajutsu.common import backends
from bajutsu.common.capability import preflight
from bajutsu.common.capability.capability_preflight import unsupported
from bajutsu.common.drivers.adb import AdbDriver
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.drivers.maestro import MaestroDriver
from bajutsu.common.opt_in_actuators import host_actuator, opt_in_for, opt_in_platform
from bajutsu.common.platform_lifecycle.factories import environment_for
from bajutsu.common.scenario.load import load_scenarios


def test_the_android_platform_still_resolves_to_adb_alone() -> None:
    assert backends.PLATFORMS["android"] == ("adb",)
    assert backends.resolve_actuators(["android"]) == ["adb"]


def test_maestro_is_known_implemented_and_on_android() -> None:
    assert "maestro" in backends.KNOWN_ACTUATORS
    assert "maestro" in backends.IMPLEMENTED
    assert backends.platform_of("maestro") == "android"
    assert opt_in_platform("adb") is None
    assert opt_in_for("android") == ("maestro",)
    assert host_actuator("maestro") == "adb"
    assert host_actuator("xcuitest") == "xcuitest"
    assert host_actuator(None) is None


def test_backend_override_accepts_maestro_for_an_android_target_alone() -> None:
    assert backends.backend_override("maestro", ["android"]) == ["maestro"]
    with pytest.raises(ValueError, match="maestro"):
        backends.backend_override("maestro", ["ios"])


def test_selection_by_name() -> None:
    assert backends.select_actuator(["maestro"], available=lambda _a: True) == "maestro"


def test_capabilities_and_host_os_come_from_the_driver_constants() -> None:
    assert backends.capabilities_for("maestro") == MaestroDriver.CAPABILITIES
    assert backends.host_os_for("maestro") is MaestroDriver.HOST_OS


def test_make_driver_needs_the_package() -> None:
    with pytest.raises(ValueError, match="package"):
        backends.make_driver("maestro", "emulator-5554")


def test_make_driver_builds_through_the_package_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    from bajutsu.common.drivers import maestro as maestro_pkg

    built: list[tuple[str, str]] = []

    sentinel = FakeDriver([])

    def fake(serial: str, *, package: str) -> FakeDriver:
        built.append((serial, package))
        return sentinel

    monkeypatch.setattr(maestro_pkg, "make_maestro_driver", fake)
    assert backends.make_driver("maestro", "emulator-5554", package="com.p") is sentinel
    assert built == [("emulator-5554", "com.p")]


def test_the_environment_skips_the_resident_server() -> None:
    from bajutsu.common.drivers.maestro.environment import MaestroEnvironment

    env = environment_for("maestro", "emulator-5554")
    assert isinstance(env, MaestroEnvironment)
    assert env._make_resident() is None


def test_doctor_checks_the_maestro_cli_too() -> None:
    present = {"adb"}
    checks = preflight.runnability("maestro", which=lambda exe: exe if exe in present else None)
    assert [c.ok for c in checks] == [True, False]
    assert "mobile-dev-inc/tap/maestro" in checks[1].detail


def test_preflight_share_of_the_showcase_scenarios(capsys: pytest.CaptureFixture[str]) -> None:
    """Print how many adb-runnable showcase scenarios also pass preflight on `maestro`.

    Asserts nothing about the share: adoption is a maintainer's call, so a lower share never fails
    the gate. It prints what each other scenario lacks, which is the measurement.
    """
    runnable = []
    for path in sorted(Path("demos/showcase/scenarios").glob("*.yaml")):
        scenarios = load_scenarios(path.read_text(encoding="utf-8"))
        runnable += [s for s in scenarios if not unsupported(s, AdbDriver.CAPABILITIES)]
    lacking: collections.Counter[str] = collections.Counter()
    passing = 0
    for scenario in runnable:
        missing = unsupported(scenario, MaestroDriver.CAPABILITIES)
        if missing:
            lacking.update({m.split(":", 1)[-1].strip() for m in missing})
        else:
            passing += 1
    assert runnable
    with capsys.disabled():
        print(f"\nmaestro preflight: {passing}/{len(runnable)} adb-runnable showcase scenarios")
        for reason, count in lacking.most_common():
            print(f"  {count:3d}  {reason}")
