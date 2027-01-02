"""The `leased` environment and device provider (BE-0511), against a stub lease command."""

from __future__ import annotations

import json
import os
import threading
from dataclasses import replace
from pathlib import Path
from typing import IO

import pytest
import typer
from _lease_stub import events, lease_command

from bajutsu.common.capability.worker_capability import (
    WorkerCapability,
    WorkerCapabilityError,
    parse_worker_capability,
)
from bajutsu.common.config import Effective, load_config, resolve
from bajutsu.common.runner import device_provider as dp
from bajutsu.common.runner.device_provider import lease_command as broker
from bajutsu.common.runner.device_provider.tagged_udid import entries_for_platform, tag_addresses
from bajutsu.serve.cli import worker_capabilities
from bajutsu.serve.server.one_shot import environment_refusal

_CONFIG = """
targets:
  ios: { platform: ios, subject: { id: com.x }, runsOn: { ios: { model: "iPhone 16" } } }
  droid: { platform: android, subject: { id: com.x } }
"""


def _yaml(command: list[str], *, platforms: str = "[ios, android]", extra: str = "") -> str:
    return (
        "version: 1\nenvironment: leased\ndrivers: [xcuitest, adb, playwright, fake]\n"
        f"platforms: {platforms}\n"
        f"lease:\n  command: {json.dumps(command)}\n{extra}"
    )


def _worker(command: list[str], **kwargs: str) -> WorkerCapability:
    return parse_worker_capability(_yaml(command, **kwargs))


def _eff(target: str, worker: WorkerCapability) -> Effective:
    eff = resolve(load_config(_CONFIG), target)
    return replace(eff, device_provider=worker.device_provider_for(eff.platform))


def _borrow(command: list[str], **kwargs: float) -> broker.BorrowedDevice:
    return broker.borrow_device(
        command,
        platform="ios",
        device=None,
        acquire_timeout=kwargs.get("acquire_timeout", 10.0),
        release_timeout=kwargs.get("release_timeout", 5.0),
    )


# --- worker.yaml ---------------------------------------------------------------------------


def test_leased_environment_reads_its_broker_and_runs_one_job() -> None:
    cap = _worker(["b", "--device", "{device}"], extra="  acquireTimeout: 2m\n")
    assert cap.is_local
    assert cap.lease is not None
    assert cap.lease.acquire_timeout == 120
    assert cap.lease.release_timeout == 10
    provider = cap.device_provider_for("ios")
    assert provider is not None
    assert (provider.kind, provider.command) == ("leased", ("b", "--device", "{device}"))
    assert cap.device_provider_for("web") is None
    assert _worker(["b"], platforms="[ios]").device_provider_for("android") is None


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("version: 1\ndrivers: [fake]\nenvironment: leased\n", "needs a `lease:` block"),
        ("version: 1\ndrivers: [fake]\nplatforms: [ios]\n", "belongs to environment 'leased'"),
        (_yaml([]), "command"),
        (_yaml(["b", "{host}"]), "unknown placeholder"),
        (_yaml(["b", "--device={device}"]), "whole element"),
        (_yaml(["{device}"]), "follow the flag"),
        (_yaml(["b", "{device}"]), "follow the flag"),
        (_yaml(["b", "{platform}", "{device}"]), "follow the flag"),
        (_yaml(["b"], platforms="[web]"), "platforms"),
        (_yaml(["b"], platforms="[]"), "platforms"),
        (_yaml(["b"], extra="  acquireTimeout: soon\n"), "duration"),
        (_yaml(["b"], extra="maxJobConcurrency: 2\n"), "one job at a time"),
    ],
)
def test_leased_environment_refuses_a_bad_file(text: str, reason: str) -> None:
    with pytest.raises(WorkerCapabilityError, match=reason):
        parse_worker_capability(text)


def test_leased_worker_advertises_the_platforms_of_its_file() -> None:
    cap = _worker(["b"], platforms="[android]")
    caps = worker_capabilities._advertised_capabilities("", "", cap, "linux")
    assert "platform:android" in caps
    assert "platform:ios" not in caps
    assert not [c for c in caps if c.startswith("environment:")]
    with pytest.raises(typer.BadParameter, match="takes no --platform"):
        worker_capabilities._advertised_capabilities("ios", "", cap, "darwin")
    # Its real devices belong to the broker, and it registers no batch provider.
    assert worker_capabilities._device_reader(["platform:ios"], _worker(["b"])) is None
    worker_capabilities._register_environment_or_exit("leased")


def test_leased_worker_routes_only_the_platforms_it_borrows_for() -> None:
    drivable = worker_capabilities._drivable(_worker(["b"], platforms="[android]"), "darwin")
    assert "xcuitest" not in drivable
    assert {"adb", "playwright"} <= set(drivable)


def test_leased_worker_takes_a_run_spec_and_no_batch() -> None:
    assert environment_refusal({"cmd": []}, "leased") is None
    assert environment_refusal({"batch": {"provider": "devicefarm"}}, "leased") is not None


# --- the lease command ---------------------------------------------------------------------


def test_argv_fills_placeholders_and_drops_an_unnamed_device() -> None:
    command = ["b", "--on={platform}", "--device", "{device}"]
    assert broker.lease_argv(command, "ios", "iPhone 16") == [
        "b",
        "--on=ios",
        "--device",
        "iPhone 16",
    ]
    assert broker.lease_argv(command, "ios", None) == ["b", "--on=ios"]
    with pytest.raises(ValueError, match="begins with '-'"):
        broker.lease_argv(command, "ios", "--all")


def test_borrow_reads_the_answer_and_release_ends_the_command(tmp_path: Path) -> None:
    command, log = lease_command(tmp_path)
    borrowed = _borrow(command)
    assert borrowed.address == "AAAA-1111"
    assert borrowed.env == {"STUB_PORT": "5038"}
    borrowed.release()
    borrowed.release()  # a second release does nothing
    assert events(log)[1:] == ["terminated ios"]


def test_release_forces_a_command_that_ignores_the_signal(tmp_path: Path) -> None:
    command, _ = lease_command(tmp_path, "stubborn")
    borrowed = _borrow(command, release_timeout=0.3)
    borrowed.release()  # returns rather than waiting out the wedged command


def test_a_broker_that_logs_past_its_answer_never_blocks(tmp_path: Path) -> None:
    command, log = lease_command(tmp_path, "chatty")
    borrowed = _borrow(command)
    # 800 KB past the answer fills any pipe buffer, so reaching this line proves it was drained.
    for _ in range(200):
        if "logged past its answer" in events(log):
            break
        threading.Event().wait(0.05)
    borrowed.release()
    assert "logged past its answer" in events(log)


def test_a_command_that_exits_first_declines_with_its_reason(tmp_path: Path) -> None:
    command, _ = lease_command(tmp_path, "decline")
    with pytest.raises(broker.LeaseDeclinedError, match="no device free"):
        _borrow(command)


def test_a_silent_command_declines_after_the_timeout(tmp_path: Path) -> None:
    command, log = lease_command(tmp_path, "silent")
    with pytest.raises(broker.LeaseDeclinedError, match="printed no line"):
        _borrow(command, acquire_timeout=2.0)
    assert "terminated ios" in events(log)


def test_a_missing_command_declines(tmp_path: Path) -> None:
    with pytest.raises(broker.LeaseDeclinedError, match="cannot start"):
        _borrow([str(tmp_path / "absent")])


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (b"nope\n", "not a JSON object"),
        (b"[]\n", "device.address"),
        (b'{"device": {}}\n', "device.address"),
        (b'{"device": {"address": "a,b"}}\n', "device.address"),
        (b'{"device": {"address": "a"}, "environment": {"P": 5}}\n', "string values"),
    ],
)
def test_a_malformed_answer_is_an_error_not_a_decline(answer: bytes, reason: str) -> None:
    with pytest.raises(ValueError, match=reason) as caught:
        broker._parse_answer(answer)
    assert not isinstance(caught.value, broker.LeaseDeclinedError)


# --- the provider and the tagged `--udid` --------------------------------------------------


def test_tagged_entries_are_split_by_platform() -> None:
    udid = tag_addresses([("ios", "AAAA"), ("ios", "BBBB"), ("android", "192.0.2.7:5555")])
    assert entries_for_platform(udid, "ios") == "AAAA,BBBB"
    assert entries_for_platform(udid, "android") == "192.0.2.7:5555"
    # An untagged entry serves every platform, so a hand-written list still works.
    assert entries_for_platform("CCCC", "android") == "CCCC"
    with pytest.raises(ValueError, match="unknown platform 'tv'"):
        entries_for_platform("tv=1", "ios")
    with pytest.raises(ValueError, match="no entry for platform 'ios'"):
        entries_for_platform("android=1", "ios")


def test_provider_borrows_for_a_run_with_no_udid(tmp_path: Path) -> None:
    command, log = lease_command(tmp_path)
    lease = dp.acquire_device(_eff("ios", _worker(command)), "booted")
    assert (lease.udid_spec, lease.env) == ("AAAA-1111", {"STUB_PORT": "5038"})
    lease.release()
    assert events(log) == ["argv --platform ios --device iPhone 16", "terminated ios"]


def test_provider_takes_addresses_a_worker_already_borrowed(tmp_path: Path) -> None:
    command, log = lease_command(tmp_path)
    lease = dp.acquire_device(_eff("droid", _worker(command)), "ios=AAAA,android=emulator-1")
    assert (lease.udid_spec, lease.env) == ("emulator-1", {})
    lease.release()
    assert events(log) == []  # nothing borrowed


def test_conflicting_lease_variables_are_refused() -> None:
    merged: dict[str, str] = {}
    dp.merge_lease_env(merged, {"P": "1"})
    dp.merge_lease_env(merged, {"P": "1", "Q": "2"})
    with pytest.raises(dp.LeaseEnvConflictError, match="values for P"):
        dp.merge_lease_env(merged, {"P": "3"})


def test_a_run_applies_each_lease_env_and_releases_on_a_conflict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bajutsu.run import cli as run_cli

    command, log = lease_command(tmp_path, "per-device-env")
    worker = _worker(command)
    effs = {name: _eff(name, worker) for name in ("ios", "droid")}
    monkeypatch.setattr(
        run_cli,
        "_select_actuator",
        lambda _backend, eff, _engines, _worker: (eff.platform, [eff.platform]),
    )

    class _Env:
        def resolve_device(self, udid: str) -> str:
            assert os.environ["STUB_PORT"]  # applied before any device is resolved
            return udid

    monkeypatch.setattr(run_cli, "environment_for", lambda _actuator, _udid: _Env())
    monkeypatch.setenv("STUB_PORT", "before")
    with pytest.raises(typer.Exit):
        run_cli._acquire_targets(effs, "", [], "booted", 1, worker)
    assert sorted(e for e in events(log) if e.startswith("terminated")) == [
        "terminated android",
        "terminated ios",
    ]


def test_a_device_command_releases_its_lease_when_it_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import click

    from bajutsu.cli._shared import _device_udid_or_exit

    command, log = lease_command(tmp_path)
    monkeypatch.setenv("STUB_PORT", "before")
    with click.Context(click.Command("record")):
        assert _device_udid_or_exit(_eff("ios", _worker(command)), "booted") == "AAAA-1111"
        assert os.environ["STUB_PORT"] == "5038"
        assert "terminated ios" not in events(log)
    assert "terminated ios" in events(log)


def test_the_mcp_probe_releases_its_lease_and_restores_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bajutsu.mcp.tools import _probe_device

    command, log = lease_command(tmp_path)
    worker = _worker(command)
    monkeypatch.setattr("bajutsu.mcp.tools.select_actuator", lambda *_a, **_k: "xcuitest")
    monkeypatch.setattr(
        "bajutsu.mcp.tools.first_run_device", lambda eff, _actuator, spec: (eff, spec)
    )
    monkeypatch.delenv("STUB_PORT", raising=False)
    eff = resolve(load_config(_CONFIG), "ios")
    with _probe_device(eff, "booted", worker) as (_, spec):
        assert (spec, os.environ["STUB_PORT"]) == ("AAAA-1111", "5038")
    assert "STUB_PORT" not in os.environ
    assert "terminated ios" in events(log)


def test_a_lease_that_ends_early_is_reported(tmp_path: Path) -> None:
    command, _ = lease_command(tmp_path, "dies")
    borrowed = _borrow(command)
    for _ in range(200):
        if borrowed.problem() is not None:
            break
        threading.Event().wait(0.05)
    problem = borrowed.problem()
    assert problem is not None
    assert "ended before the run released it" in problem
    assert "revoked" in problem
    borrowed.release()


def test_an_early_end_waits_for_the_output_still_being_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The command's exit can be seen before its standard error is read. Holding the reader until
    # someone joins it makes that order certain instead of a matter of scheduling.
    joined = threading.Event()
    keep_tail = broker._keep_tail

    def held(stream: IO[bytes], tail: bytearray) -> None:
        joined.wait(10)
        keep_tail(stream, tail)

    class Joinable(threading.Thread):
        def join(self, timeout: float | None = None) -> None:
            if self.name == "lease-stderr":
                joined.set()
            super().join(timeout)

    monkeypatch.setattr(broker, "_keep_tail", held)
    monkeypatch.setattr(threading, "Thread", Joinable)
    # The join returns at end of file, so a wide bound keeps a loaded host from deciding the verdict.
    monkeypatch.setattr(broker, "_STDERR_DRAIN_SECONDS", 30.0)
    command, _ = lease_command(tmp_path, "dies")
    borrowed = _borrow(command)
    problem: str | None = None
    for _ in range(200):
        if (problem := borrowed.problem()) is not None:
            break
        threading.Event().wait(0.05)
    joined.set()
    borrowed.release()
    assert problem is not None
    assert "revoked" in problem


def test_a_released_lease_has_no_problem(tmp_path: Path) -> None:
    command, _ = lease_command(tmp_path)
    borrowed = _borrow(command)
    assert borrowed.problem() is None
    borrowed.release()
    assert borrowed.problem() is None


def test_a_forced_release_is_logged(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    command, _ = lease_command(tmp_path, "stubborn")
    _borrow(command, release_timeout=0.3).release()
    assert "ignored the termination signal" in caplog.text


def test_a_silent_commands_reason_reaches_the_decline(tmp_path: Path) -> None:
    command, _ = lease_command(tmp_path, "queued")
    with pytest.raises(broker.LeaseDeclinedError, match="3 requests ahead"):
        _borrow(command, acquire_timeout=2.0)


def test_the_provider_without_a_command_or_for_another_platform_refuses() -> None:
    from bajutsu.common.config import DeviceProvider

    eff = resolve(load_config(_CONFIG), "ios")
    bare = replace(eff, device_provider=DeviceProvider(kind="leased"))
    with pytest.raises(ValueError, match="needs a lease command"):
        dp.acquire_device(bare, "booted")
    with pytest.raises(ValueError, match="no entry for platform"):
        dp.acquire_device(bare, "android=x")
    assert entries_for_platform("AAAA,,", "ios") == "AAAA"


def test_a_fake_run_on_a_leased_worker_borrows_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bajutsu.run import cli as run_cli

    command, log = lease_command(tmp_path)
    worker = _worker(command)
    effs = {"ios": _eff("ios", worker)}
    monkeypatch.setattr(run_cli, "_select_actuator", lambda *_a: ("fake", ["fake"]))
    setups = run_cli._acquire_targets(effs, "fake", [], "booted", 1, worker)
    assert setups["ios"].device.udid_spec == "booted"
    assert events(log) == []


def test_lease_block_rejects_an_empty_program_and_duplicate_platforms() -> None:
    for text, reason in [
        (_yaml([" "]), "needs a program"),
        (_yaml(["b"], platforms="[ios, ios]"), "twice"),
        ("version: 1\ndrivers: [fake]\nlease: {command: [b]}\n", "belongs to environment"),
    ]:
        with pytest.raises(WorkerCapabilityError, match=reason):
            parse_worker_capability(text)
    assert _worker(["b"], extra="  releaseTimeout: 3\n").lease is not None


def test_the_mcp_probe_restores_a_variable_that_was_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bajutsu.mcp.tools import _probe_device

    command, _ = lease_command(tmp_path)
    monkeypatch.setattr("bajutsu.mcp.tools.select_actuator", lambda *_a, **_k: "xcuitest")
    monkeypatch.setattr(
        "bajutsu.mcp.tools.first_run_device", lambda eff, _actuator, spec: (eff, spec)
    )
    monkeypatch.setenv("STUB_PORT", "before")
    with _probe_device(resolve(load_config(_CONFIG), "ios"), "booted", _worker(command)):
        assert os.environ["STUB_PORT"] == "5038"
    assert os.environ["STUB_PORT"] == "before"


def test_a_run_refuses_an_untagged_platform_and_a_declined_borrow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bajutsu.common.scenario import Scenario
    from bajutsu.run import checks
    from bajutsu.run import cli as run_cli

    command, _ = lease_command(tmp_path, "decline")
    worker = _worker(command)
    effs = {"ios": _eff("ios", worker)}
    monkeypatch.setattr(run_cli, "_select_actuator", lambda *_a: ("xcuitest", ["xcuitest"]))
    with pytest.raises(typer.Exit):  # a direct run the broker declines
        run_cli._acquire_targets(effs, "", [], "booted", 1, worker)
    grouped = Scenario.model_validate({"name": "g", "targets": [["ios", "droid"]], "steps": []})
    effs["droid"] = _eff("droid", worker)
    with pytest.raises(typer.Exit):
        checks._reject_unshareable_groups([grouped], effs, "", [], "tv=1", worker)


def test_the_demand_re_infers_the_primary_a_filter_or_the_worker_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bajutsu.run import cli as run_cli
    from bajutsu.run.demand import run_demand

    (tmp_path / "c.yaml").write_text(_CONFIG, encoding="utf-8")
    scenarios = tmp_path / "s.yaml"
    scenarios.write_text(
        "- name: a\n  targets: [ios]\n  tags: [skip]\n  steps: []\n  expect:\n    - exists:\n        id: none\n        negate: true\n"
        "- name: b\n  targets: [droid]\n  steps: []\n  expect:\n    - exists:\n        id: none\n        negate: true\n",
        encoding="utf-8",
    )
    command, _ = lease_command(tmp_path)
    worker_file = tmp_path / "w.yaml"
    worker_file.write_text(_yaml(command), encoding="utf-8")
    monkeypatch.setattr(run_cli, "select_actuator", lambda _b: "adb")
    monkeypatch.setattr(run_cli, "_worker_backends", lambda backends, _worker: backends)
    flags = [
        *("--config", str(tmp_path / "c.yaml"), "--scenario", str(scenarios)),
        *("--worker-config", str(worker_file)),
    ]
    only_droid = {
        "pools": [{"platform": "android", "count": 1, "models": [], "unnamed": 0}],
        "workers": 1,
    }
    monkeypatch.setattr(run_cli, "_worker_capability_failures", lambda *_a: {})
    assert run_demand([*flags, "--exclude", "skip"]) == only_droid
    monkeypatch.setattr(run_cli, "_worker_capability_failures", lambda *_a: {0: "cannot"})
    assert run_demand(flags) == only_droid
    monkeypatch.setattr(run_cli, "_worker_capability_failures", lambda *_a: {0: "no", 1: "no"})
    assert run_demand(flags) == {"pools": [], "workers": 1}


def test_a_decline_logs_no_lost_lease_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    command, _ = lease_command(tmp_path, "decline")
    with pytest.raises(broker.LeaseDeclinedError):
        _borrow(command)
    assert "already exited" not in caplog.text


def test_a_granted_lease_that_exited_is_warned_about_by_program_alone(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    command, _ = lease_command(tmp_path, "dies")
    borrowed = _borrow(command)
    for _ in range(200):
        if borrowed.problem() is not None:
            break
        threading.Event().wait(0.05)
    borrowed.release()
    assert "already exited" in caplog.text
    assert "broker_stub.py" not in caplog.text


def test_the_commands_argument_values_are_masked_in_the_brokers_words() -> None:
    command = [
        *("broker-cli", "--token", "s3cret", "--key=k3y", "0123456789abcdef"),
        *("lease", "--platform", "{platform}"),
    ]
    echoed = bytearray(
        b"usage: broker-cli --token s3cret --key=k3y 0123456789abcdef lease --platform ios\n"
    )
    assert broker._said(echoed, command) == (
        "usage: broker-cli --token *** --key=*** *** lease --platform ios"
    )
