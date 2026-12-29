"""`reinstall: data` on iOS: the in-place wipe and its fallback to `clean` (BE-0592).

The fake Simulator keeps real container directories under `tmp_path`, so the wipe's file handling
runs for real while every `simctl` call is answered in-process.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path

import pytest
from test_xcuitest_environment import _fake_toolchain, _write_runner

from bajutsu.common.backend_cli import simctl
from bajutsu.common.config import Effective, load_config, resolve
from bajutsu.common.config.preconditions import ResolvedPreconditions
from bajutsu.common.platform_lifecycle import ProvisionProfile
from bajutsu.common.platform_lifecycle.environments.xcuitest import XcuitestEnvironment, _data_wipe

_PROVISIONED = ProvisionProfile(app_preinstalled=True)
_DATA = ResolvedPreconditions(reinstall="data")
_METADATA = _data_wipe._METADATA_FILE


class Device:
    """The containers of one installed app, answered to the `simctl` calls that name them."""

    def __init__(self, root: Path, run: simctl.RunFn) -> None:
        self.run = run
        containers = root / "set" / "UDID" / "data" / "Containers"
        self.data = containers / "Data" / "Application" / "D1"
        self.group = containers / "Shared" / "App Group" / "G1"
        self.bundle = containers / "Bundle" / "Application" / "B1" / "App.app"
        self.calls: list[list[str]] = []
        self.flush_exit = 0
        for path in (self.data, self.group, self.bundle):
            path.mkdir(parents=True)
        for container in (self.data, self.group):
            (container / _METADATA).write_text("owner")
        self.seed()

    def seed(self) -> None:
        for container in (self.data, self.group):
            (container / "Documents").mkdir(exist_ok=True)
            (container / "Documents" / "note").write_text("left over")

    def __call__(self, argv: list[str], env: Mapping[str, str] | None = None) -> str:
        self.calls.append(argv)
        if argv[2] == "get_app_container":
            return {"app": str(self.bundle), "data": str(self.data)}.get(
                argv[5], f"group.example\t{self.group}\n"
            )
        if "kill" in argv and self.flush_exit:
            raise subprocess.CalledProcessError(self.flush_exit, argv)
        return self.run(argv, env)

    def verbs(self) -> list[str]:
        return [c[2] for c in self.calls]


def _eff(tmp_path: Path, *, with_path: bool = True) -> Effective:
    app = tmp_path / "App.app"
    app.mkdir(exist_ok=True)
    (app / "App").write_bytes(b"binary")
    cfg = (
        "targets:\n"
        "  s:\n"
        "    platform: ios\n"
        + (
            f"    subject: {{id: com.x, path: {app}}}\n"
            if with_path
            else "    subject: {id: com.x}\n"
        )
        + "    driver:\n"
        f"      runner: {{testRunner: {_write_runner(tmp_path)}}}\n"
    )
    return resolve(load_config(cfg), "s")


@pytest.fixture
def started(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[XcuitestEnvironment, Device, Effective]:
    """A warm runner with the app installed by one `data` start, and the call log cleared."""
    _, _, run = _fake_toolchain(monkeypatch)
    device = Device(tmp_path, run)
    env = XcuitestEnvironment("xcuitest", "UDID", env_run=device)
    eff = _eff(tmp_path)
    env.start(eff, _DATA)
    device.seed()
    device.calls.clear()
    return env, device, eff


def test_data_empties_the_containers_and_keeps_the_install(
    started: tuple[XcuitestEnvironment, Device, Effective],
) -> None:
    env, device, eff = started
    env.start(eff, _DATA)

    assert not (device.data / "Documents" / "note").exists()
    assert not (device.group / "Documents" / "note").exists()
    assert (device.data / _METADATA).read_text() == "owner"
    assert (device.data / "Library" / "Caches").is_dir()
    assert (device.data / "tmp").is_dir()
    assert (device.group / "Library" / "Preferences").is_dir()
    # A steady run resolves no container again and installs nothing.
    assert [v for v in device.verbs() if v != "launch"] == [
        "terminate",
        "spawn",
        "privacy",
        "location",
    ]
    assert device.calls[1][5:7] == ["kill", "SIGKILL"]


def test_an_install_drops_the_cached_paths(
    started: tuple[XcuitestEnvironment, Device, Effective],
) -> None:
    env, device, eff = started
    env.install_member(eff, keep_data=True)
    device.calls.clear()
    env.start(eff, _DATA)

    assert "get_app_container" in device.verbs()


def test_a_daemon_that_is_not_running_has_nothing_to_flush(
    started: tuple[XcuitestEnvironment, Device, Effective],
) -> None:
    env, device, eff = started
    device.flush_exit = 3
    env.start(eff, _DATA)

    assert "uninstall" not in device.verbs()


def _extension(device: Device) -> None:
    (device.bundle / "PlugIns" / "Widget.appex").mkdir(parents=True)


def _no_bundle(device: Device) -> None:
    shutil.rmtree(device.bundle)


def _outside(device: Device) -> None:
    device.data = device.bundle.parents[5] / "elsewhere"
    (device.data / "Documents").mkdir(parents=True)
    (device.data / "Documents" / "note").write_text("not the app's")


def _flush_fails(device: Device) -> None:
    device.flush_exit = 1


@pytest.mark.parametrize(
    ("breakage", "why"),
    [
        (_extension, "embeds an extension"),
        (_no_bundle, "installed bundle"),
        (_outside, "not a container"),
        (_flush_fails, "exit status 1"),
    ],
)
def test_a_wipe_that_cannot_run_reinstalls_instead(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    breakage: object,
    why: str,
) -> None:
    _, _, run = _fake_toolchain(monkeypatch)
    device = Device(tmp_path, run)
    breakage(device)  # type: ignore[operator]
    env = XcuitestEnvironment("xcuitest", "UDID", env_run=device)

    with caplog.at_level(logging.WARNING):
        env.start(_eff(tmp_path), _DATA)

    assert why in caplog.text
    verbs = device.verbs()
    assert verbs.index("uninstall") < verbs.index("privacy")
    assert "install" in verbs[verbs.index("uninstall") :]


def test_an_app_that_always_falls_back_installs_once_per_start(
    started: tuple[XcuitestEnvironment, Device, Effective],
) -> None:
    env, device, eff = started
    _extension(device)
    env._containers.clear()
    for _ in range(2):
        device.calls.clear()
        env.start(eff, _DATA)
        assert device.verbs().count("install") == 1


def test_a_failed_wipe_with_nothing_to_reinstall_from_fails_the_start(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _, _, run = _fake_toolchain(monkeypatch)
    device = Device(tmp_path, run)
    _extension(device)
    env = XcuitestEnvironment("xcuitest", "UDID", env_run=device)

    with pytest.raises(simctl.DeviceError, match=r"no subject\.path.*extension"):
        env.start(_eff(tmp_path, with_path=False), _DATA)


@pytest.mark.parametrize("wipes", [True, False])
def test_a_provisioned_app_is_reinstalled_only_when_the_wipe_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, wipes: bool
) -> None:
    _, _, run = _fake_toolchain(monkeypatch)
    device = Device(tmp_path, run)
    if not wipes:
        _extension(device)
    env = XcuitestEnvironment("xcuitest", "UDID", env_run=device, provision=_PROVISIONED)

    env.start(_eff(tmp_path, with_path=False), _DATA)

    assert ("uninstall" in device.verbs()) is not wipes
    assert ("install" in device.verbs()) is not wipes


def test_the_directory_holding_every_apps_container_is_refused(tmp_path: Path) -> None:
    parent = tmp_path / "UDID" / "data" / "Containers" / "Data" / "Application"
    parent.mkdir(parents=True)
    with pytest.raises(_data_wipe.WipeUnavailable, match="not a container"):
        _data_wipe._container(str(parent), "UDID")


def test_a_path_outside_the_device_is_never_emptied(tmp_path: Path) -> None:
    (tmp_path / "keep").write_text("mine")
    with pytest.raises(_data_wipe.WipeUnavailable, match="not a container"):
        _data_wipe._container(str(tmp_path), "UDID")
    assert (tmp_path / "keep").exists()


def test_a_link_in_a_container_is_removed_not_followed(tmp_path: Path) -> None:
    container, outside = tmp_path / "container", tmp_path / "outside"
    container.mkdir()
    outside.mkdir()
    (outside / "keep").write_text("mine")
    (container / "link").symlink_to(outside)

    _data_wipe.wipe(_data_wipe.Containers(container, ()))

    assert not (container / "link").exists()
    assert (outside / "keep").exists()
