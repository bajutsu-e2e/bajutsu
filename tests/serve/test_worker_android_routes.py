"""A worker advertises a device route only while a device of that kind answers (BE-0518 unit 5).

Every check runs on a scripted `adb` and a scripted `devicectl` read: no device.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable

import pytest

from bajutsu.common.capability.route_tokens import route_tokens, worker_routes
from bajutsu.common.capability.settings_support import Route
from bajutsu.common.capability.worker_capability import (
    RESERVED_ROUTING_PREFIXES,
    WorkerCapability,
    WorkerCapabilityError,
    parse_worker_capability,
    reserved_routing_tokens,
)
from bajutsu.common.devices.facts import DeviceReadError, android_device_kinds
from bajutsu.serve.cli import worker_capabilities

EMULATOR = "route:android-emulator"
DEVICE = "route:android-device"
IOS_DEVICE = "route:ios-device"


def _adb(listing: str, props: dict[str, str] | None = None) -> Callable[[list[str]], str]:
    """A scripted adb: `devices` answers *listing*, `getprop <name>` answers from *props*."""

    def run(args: list[str]) -> str:
        if args[:2] == ["adb", "devices"]:
            return listing
        if "getprop" in args:
            return (props or {}).get(args[-1], "")
        raise AssertionError(args)

    return run


LISTING = "List of devices attached\nemulator-5554\tdevice\nR58M123\tdevice\nX1\tunauthorized\n"


def test_the_adb_listing_tells_an_emulator_from_a_phone() -> None:
    assert android_device_kinds(_adb(LISTING)) == {"emulator", "device"}
    assert android_device_kinds(_adb("List of devices attached\nemulator-5554\tdevice\n")) == {
        "emulator"
    }
    # An unauthorized phone is not answering, so it counts as absent.
    assert android_device_kinds(_adb("List of devices attached\nX1\tunauthorized\n")) == set()
    assert android_device_kinds(_adb("List of devices attached\n")) == set()


def test_a_phone_reached_over_a_network_serial_is_judged_by_its_property() -> None:
    listing = "List of devices attached\n10.0.0.5:5555\tdevice\n"
    assert android_device_kinds(_adb(listing, {"ro.kernel.qemu": "1"})) == {"emulator"}
    assert android_device_kinds(_adb(listing)) == {"device"}


def test_a_failed_adb_read_raises_rather_than_reading_as_no_device() -> None:
    def broken(args: list[str]) -> str:
        raise subprocess.CalledProcessError(1, args)

    with pytest.raises(DeviceReadError):
        android_device_kinds(broken)


def _cap(extra: str = "") -> WorkerCapability:
    return parse_worker_capability(f"version: 1\ndrivers: [adb]\n{extra}")


def _reader(
    cap: WorkerCapability, monkeypatch: pytest.MonkeyPatch, kinds: set[str]
) -> Callable[[], set[str]]:
    monkeypatch.setattr(worker_capabilities, "_drivable", lambda _c, _h: ["adb"])
    monkeypatch.setattr("bajutsu.common.devices.facts.android_device_kinds", lambda: kinds)
    reader = worker_capabilities._route_reader(None, cap, "linux")
    assert reader is not None
    return reader


def test_an_adb_worker_advertises_only_the_kinds_that_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert EMULATOR in _reader(_cap(), monkeypatch, {"emulator"})()
    assert DEVICE not in _reader(_cap(), monkeypatch, {"emulator"})()
    assert DEVICE in _reader(_cap(), monkeypatch, {"device"})()
    assert EMULATOR not in _reader(_cap(), monkeypatch, {"device"})()
    assert _reader(_cap(), monkeypatch, set())() == set()


def test_android_kinds_in_the_file_narrow_what_a_connected_device_routes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    only_phones = _cap("androidKinds: [device]\n")
    assert _reader(only_phones, monkeypatch, {"emulator"})() == set()
    assert DEVICE in _reader(only_phones, monkeypatch, {"emulator", "device"})()
    assert worker_routes(["adb"], android_kinds=["device"]) == ["android-device"]
    assert worker_routes(["adb"], android_kinds=[]) == []


def test_only_the_routes_a_reader_gates_leave_the_startup_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A Mac that offers both drivers but started for Android alone has no devicectl read, so its
    # `ios-device` route stays in the startup set while the Android routes move to the reader.
    monkeypatch.setattr(worker_capabilities, "_drivable", lambda _c, _h: ["xcuitest", "adb"])
    cap = parse_worker_capability("version: 1\ndrivers: [xcuitest, adb]\n")
    assert worker_capabilities._gated_routes(None, cap, "darwin") == [
        "android-emulator",
        "android-device",
    ]
    both = worker_capabilities._gated_routes(set, cap, "darwin")
    assert both == ["ios-device", "android-emulator", "android-device"]
    gated = worker_capabilities._device_gated_tokens(both)
    assert {EMULATOR, DEVICE, IOS_DEVICE} <= gated
    assert "route:ios-simulator" not in gated and "route:web" not in gated
    assert not any(t.startswith("cap:ios-simulator:") for t in gated)


def test_the_real_device_route_follows_what_devicectl_finds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cap = parse_worker_capability("version: 1\ndrivers: [xcuitest]\n")
    monkeypatch.setattr(worker_capabilities, "_drivable", lambda _c, _h: ["xcuitest"])
    found: set[str] = set()
    reader = worker_capabilities._route_reader(lambda: set(found), cap, "darwin")
    assert reader is not None
    assert reader() == set()
    found |= {"device:iphone", "kind:device"}
    assert IOS_DEVICE in reader()
    assert route_tokens("ios-device") <= reader()
    # A local worker that drives a real iPhone resolves the XCUITest runner itself (BE-0518).
    assert "runner:resolve" in reader()


def test_a_hand_written_runner_token_is_refused() -> None:
    assert reserved_routing_tokens(["runner:resolve", "ipad"]) == ["runner:resolve"]


def test_a_simulator_only_mac_never_advertises_the_real_device_route(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cap = parse_worker_capability("version: 1\ndrivers: [xcuitest]\nrealDevices: false\n")
    monkeypatch.setattr(worker_capabilities, "_drivable", lambda _c, _h: ["xcuitest"])
    reader = worker_capabilities._route_reader(lambda: {"device:iphone"}, cap, "darwin")
    assert reader is not None and IOS_DEVICE not in reader()


def test_a_device_cloud_keeps_its_file_stated_routes() -> None:
    cloud = WorkerCapability(version=1, environment="devicefarm", drivers=("adb",))

    def devices() -> set[str]:
        return {"x"}

    assert worker_capabilities._route_reader(devices, cloud, "linux") is devices


def test_the_route_prefix_is_reserved() -> None:
    assert "route:" in RESERVED_ROUTING_PREFIXES
    assert reserved_routing_tokens(["route:android-device", "ipad"]) == ["route:android-device"]


@pytest.mark.parametrize(
    "route",
    [
        pytest.param("ios-simulator", id="ios-simulator"),
        pytest.param("ios-device", id="ios-device"),
        pytest.param("android-emulator", id="android-emulator"),
        pytest.param("android-device", id="android-device"),
        pytest.param("web", id="web"),
    ],
)
def test_every_route_set_names_its_own_route(route: Route) -> None:
    assert f"route:{route}" in route_tokens(route)


def test_an_unknown_android_kind_is_refused() -> None:
    with pytest.raises(WorkerCapabilityError):
        _cap("androidKinds: [tablet]\n")


def test_a_lease_names_the_android_route_only_while_the_device_is_attached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The startup set keeps no Android route; each lease's set adds it back from the adb read.
    monkeypatch.setattr(worker_capabilities, "_drivable", lambda _c, _h: ["adb"])
    cap = _cap()
    startup = worker_capabilities._advertised_capabilities("android", "", cap, "linux")
    assert DEVICE in startup
    caps = sorted(
        set(startup)
        - worker_capabilities._device_gated_tokens(
            worker_capabilities._gated_routes(None, cap, "linux")
        )
    )
    assert not any(c.startswith(("route:android", "cap:android-")) for c in caps)
    attached: set[str] = set()
    monkeypatch.setattr("bajutsu.common.devices.facts.android_device_kinds", lambda: attached)
    before = worker_capabilities._route_reader(None, cap, "linux")
    assert before is not None
    assert worker_capabilities._advertised(caps, before) == caps
    # A fresh reader stands for the next re-read, past the cache interval.
    attached.add("device")
    after = worker_capabilities._route_reader(None, cap, "linux")
    assert after is not None
    assert DEVICE in worker_capabilities._advertised(caps, after)


def test_an_adb_that_times_out_or_is_missing_reads_as_a_device_error() -> None:
    def timed_out(args: list[str]) -> str:
        raise subprocess.TimeoutExpired(args, 1)

    def missing(args: list[str]) -> str:
        raise FileNotFoundError("adb")

    with pytest.raises(DeviceReadError, match="did not answer"):
        android_device_kinds(timed_out)
    with pytest.raises(DeviceReadError, match="could not be read"):
        android_device_kinds(missing)


def test_a_failed_adb_read_advertises_no_android_route_and_says_why(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(worker_capabilities, "_drivable", lambda _c, _h: ["adb"])

    def broken() -> set[str]:
        raise DeviceReadError("adb devices could not be read: gone")

    monkeypatch.setattr("bajutsu.common.devices.facts.android_device_kinds", broken)
    reader = worker_capabilities._route_reader(None, _cap(), "linux")
    assert reader is not None
    with caplog.at_level("WARNING", logger="bajutsu.worker"):
        assert reader() == set()
    assert "Android device read failed" in caplog.text
