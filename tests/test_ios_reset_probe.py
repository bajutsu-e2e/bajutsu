"""Tests for scripts/ios_reset_probe.py — the reset isolation probe (BE-0592 unit 1).

A fake Simulator keeps real directories under `tmp_path`, so the wipe's file handling is exercised
for real while every `simctl` call is answered in-process.
"""

from __future__ import annotations

import json
import plistlib
import shutil
import sqlite3
import subprocess
import time
from collections.abc import Mapping
from contextlib import closing
from pathlib import Path

import pytest

from bajutsu.common.backend_cli import simctl
from bajutsu.common.scenario import load_scenario_file
from scripts import ios_reset_probe as probe

UDID = "0000-PROBE"
BUNDLE = probe.FIXTURE_BUNDLE_ID
EXTENSION = f"{BUNDLE}.widget"
ROOT = Path(__file__).resolve().parents[1]


class FakeSimulator:
    def __init__(
        self, root: Path, *, groups: bool = True, extension: bool = True, caching: bool = False
    ) -> None:
        self.root = root
        self.device = root / UDID
        self.groups = groups
        self.extension = extension
        self.caching = caching  # the preference daemon keeps answering for a deleted file
        self.clipboard = ""
        self.cache: set[str] = set()
        self.keychain = False
        self.notifications = False
        self.unseeded: set[str] = set()  # report rows a `seed` launch fails to store
        self.reports = True  # False once the app stops writing its report
        self.grants = True
        self.calls: list[list[str]] = []
        self.fail: set[str] = set()
        tcc = self.device / "data" / "Library" / "TCC"
        tcc.mkdir(parents=True)
        self.tcc = tcc / "TCC.db"
        self._sql("CREATE TABLE access (client TEXT, service TEXT)")
        self.installs = 0
        self._install()

    def _sql(self, query: str, *args: str) -> None:
        with closing(sqlite3.connect(self.tcc)) as conn, conn:
            conn.execute(query, args)

    def _preferences(self) -> dict[str, Path]:
        return {
            "preference": self.data / "Library" / "Preferences" / "app.plist",
            "group_preference": self.group / "Library" / "Preferences" / "group.plist",
        }

    def _launch(self, mode: str) -> None:
        if mode == "seed":
            for name, plist in self._preferences().items():
                plist.parent.mkdir(parents=True, exist_ok=True)
                plist.write_text("seeded")
                self.cache.add(name)
            self.keychain = self.notifications = True
        if not self.reports:
            return
        seen = {
            name: plist.exists() or (self.caching and name in self.cache)
            for name, plist in self._preferences().items()
        }
        seen |= {
            "keychain": self.keychain,
            "notification_authorization": self.notifications,
            "pending_notifications": self.notifications,
        }
        seen |= dict.fromkeys(self.unseeded, False)
        (self.data / "tmp" / probe.REPORT_FILE).write_text(json.dumps(seen))

    def _install(self) -> None:
        self.installs += 1
        containers = self.device / "data" / "Containers"
        self.data = containers / f"Data-{self.installs}"
        self.group = containers / f"Group-{self.installs}"
        self.ext_data = containers / f"Ext-{self.installs}"
        self.app = containers / f"App-{self.installs}"
        for path in (self.data, self.group, self.ext_data, self.app):
            path.mkdir(parents=True)
            (path / probe.METADATA_FILE).write_text("owner")
        for sandbox in (self.data, self.ext_data):
            for name in ("Documents", "Library", "tmp"):
                (sandbox / name).mkdir()
        if self.extension:
            appex = self.app / "PlugIns" / "Widget.appex"
            appex.mkdir(parents=True)
            (appex / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": EXTENSION}))

    def __call__(self, args: list[str], env: Mapping[str, str] | None = None) -> str:
        self.calls.append(args)
        verb, rest = args[2], args[3:]
        if verb in self.fail:
            raise subprocess.CalledProcessError(1, args, stderr="boom")
        if verb == "get_app_container":
            return self._container(rest[1], rest[2])
        if verb == "uninstall":
            for path in (self.data, self.group, self.ext_data, self.app):
                shutil.rmtree(path)
            self.cache.clear()
            self.notifications = False  # the keychain outlives an uninstall
        elif verb == "install":
            self._install()
        elif verb == "launch":
            self._launch(args[-1])
        elif verb == "privacy":
            _, action, _service, bundle = rest
            if action == "grant" and self.grants:
                self._sql("INSERT INTO access VALUES (?, ?)", bundle, "kTCCServicePhotos")
            elif action == "reset":
                self._sql("DELETE FROM access WHERE client = ?", bundle)
        elif verb == "spawn":
            self.cache.clear()  # the only spawned command is the preference daemon's kill
        elif verb == "pbpaste":
            return self.clipboard
        return ""

    def _container(self, bundle: str, kind: str) -> str:
        if kind == "groups":
            return f"group.com.example\t{self.group}\n" if self.groups else ""
        if kind == "app":
            return f"{self.app}\n"
        return f"{self.ext_data if bundle == EXTENSION else self.data}\n"


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeSimulator:
    return _make(tmp_path, monkeypatch)


def _make(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **kwargs: bool) -> FakeSimulator:
    sim = FakeSimulator(tmp_path, **kwargs)

    def pbcopy(cmd: list[str], text: str = "") -> None:
        sim.clipboard = text

    monkeypatch.setattr(simctl.Env, "_run_pbcopy", staticmethod(pbcopy))
    return sim


def _device(
    sim: FakeSimulator, run: simctl.RunFn | None = None, *, report_timeout: float = 0.0
) -> probe.Device:
    return probe.Device(
        UDID, BUNDLE, "/build/App.app", run or sim, sim.root, report_timeout=report_timeout
    )


def _verdicts(results: Mapping[str, probe.Result]) -> dict[str, str]:
    return {name: str(r.verdict) for name, r in results.items()}


@pytest.mark.parametrize(("reset", "notifications"), [("clean", "pristine"), ("wipe", "leaked")])
def test_each_reset_reports_every_row(fake: FakeSimulator, reset: str, notifications: str) -> None:
    assert _verdicts(probe.probe(_device(fake), reset)) == {
        "files": "pristine",
        "permission_grant": "pristine",
        "pasteboard": "leaked",
        "app_group": "pristine",
        "extension_data": "pristine",
        "preference": "pristine",
        "group_preference": "pristine",
        "keychain": "leaked",
        "notification_authorization": notifications,
        "pending_notifications": notifications,
        "launch_after_reset": "pristine",
        "location": "unprobed",
    }


def test_wipe_keeps_the_install_the_metadata_and_the_sandbox_layout(fake: FakeSimulator) -> None:
    (fake.data / "link").symlink_to(fake.app)
    probe.probe(_device(fake), "wipe")

    assert fake.installs == 1
    for sandbox in (fake.data, fake.ext_data):
        assert sorted(p.name for p in sandbox.iterdir()) == sorted(
            [probe.METADATA_FILE, "Documents", "Library", "tmp"]
        )
        assert not any((sandbox / "Documents").iterdir())
    assert [p.name for p in fake.group.iterdir()] == [probe.METADATA_FILE]
    assert (fake.app / probe.METADATA_FILE).exists()  # the link was removed, not followed
    assert not any(call[2] in ("uninstall", "install") for call in fake.calls)


def test_a_cached_preference_is_a_regression_until_the_flush_clears_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sim = _make(tmp_path, monkeypatch, caching=True)
    clean = probe.probe(_device(sim), "clean")

    wipe = probe.probe(_device(sim), "wipe", flush=False)
    assert probe.regressions(clean, wipe) == [
        "preference",
        "group_preference",
        "notification_authorization",
        "pending_notifications",
    ]
    assert "falls short of clean: preference" in probe.render(clean, wipe)

    flushed = probe.probe(_device(sim), "wipe")
    assert probe.regressions(clean, flushed) == [
        "notification_authorization",
        "pending_notifications",
    ]


def test_the_flush_tolerates_a_daemon_that_is_not_running_and_nothing_else(
    fake: FakeSimulator,
) -> None:
    def exits(code: int) -> simctl.RunFn:
        def run(args: list[str], env: Mapping[str, str] | None = None) -> str:
            raise subprocess.CalledProcessError(code, args)

        return run

    _device(fake, exits(3)).flush_preferences()
    with pytest.raises(subprocess.CalledProcessError):
        _device(fake, exits(1)).flush_preferences()


def test_one_leaking_round_decides_a_repeated_row() -> None:
    clear, leak = probe.Result(probe.Verdict.PRISTINE), probe.Result(probe.Verdict.LEAKED)
    combined = probe.combine([{"a": clear, "b": clear}, {"a": leak, "b": clear}])

    assert combined == {"a": probe.Result(probe.Verdict.LEAKED, "1/2 rounds"), "b": clear}


def test_an_app_without_groups_or_extensions_leaves_those_rows_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sim = _make(tmp_path, monkeypatch, groups=False, extension=False)
    wipe = probe.probe(_device(sim), "wipe")

    assert probe.open_rows(wipe) == [
        "app_group",
        "extension_data",
        "location",
    ]


def test_a_seed_that_never_lands_is_not_pristine(
    fake: FakeSimulator, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(simctl.Env, "_run_pbcopy", staticmethod(lambda cmd, text="": None))
    fake.grants = False
    clean = probe.probe(_device(fake), "clean")

    assert clean["pasteboard"].verdict == "seed_failed"
    assert clean["permission_grant"].verdict == "seed_failed"
    assert "permission_grant" in probe.regressions(clean, clean)
    report = probe.render(clean, clean)
    assert "not measured (seed or read failed): permission_grant, pasteboard" in report
    assert "falls short" not in report


def test_a_value_the_app_never_stored_is_not_pristine(fake: FakeSimulator) -> None:
    fake.unseeded.add("keychain")
    results = probe.probe(_device(fake), "clean")

    assert results["keychain"].verdict == "seed_failed"
    assert "keychain" in probe.regressions(results, results)


def test_a_hung_pasteboard_loses_only_its_own_row(
    fake: FakeSimulator, monkeypatch: pytest.MonkeyPatch
) -> None:
    def hang(cmd: list[str], text: str = "") -> None:
        raise subprocess.TimeoutExpired(cmd, 1)

    monkeypatch.setattr(simctl.Env, "_run_pbcopy", staticmethod(hang))
    results = probe.probe(_device(fake), "clean")

    assert results["pasteboard"].verdict == "seed_failed"
    assert results["files"].verdict == "pristine"


def test_an_app_that_never_reports_fails_the_probe(fake: FakeSimulator) -> None:
    fake.reports = False
    with pytest.raises(probe.ProbeError, match="wrote no"):
        probe.probe(_device(fake), "clean")


def test_a_report_that_arrives_on_a_later_poll_is_waited_for(
    fake: FakeSimulator, monkeypatch: pytest.MonkeyPatch
) -> None:
    pending: list[str] = []

    def slow_launch(args: list[str], env: Mapping[str, str] | None = None) -> str:
        if args[2] != "launch":
            return fake(args, env)
        pending.append(args[-1])
        return ""

    # The app reports only once the probe has slept, as a real launch does.
    monkeypatch.setattr(time, "sleep", lambda _: fake._launch(pending.pop()))
    report = _device(fake, slow_launch, report_timeout=60.0).app_report("seed")

    assert report["preference"] is True


def test_a_silent_app_after_the_reset_is_an_error(fake: FakeSimulator) -> None:
    def silence_after_reset(args: list[str], env: Mapping[str, str] | None = None) -> str:
        if args[2] == "location":
            fake.reports = False
        return fake(args, env)

    results = probe.probe(_device(fake, silence_after_reset), "wipe")

    assert results["preference"].verdict == "error"
    assert results["launch_after_reset"].verdict == "error"


def test_wipe_refuses_a_container_outside_the_device(fake: FakeSimulator, tmp_path: Path) -> None:
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "keep").write_text("mine")
    fake.data = outside

    with pytest.raises(probe.ProbeError, match="outside"):
        probe.probe(_device(fake), "wipe")
    assert (outside / "keep").exists()


def test_main_reports_and_writes_json(
    fake: FakeSimulator,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    out = tmp_path / "result.json"
    argv = ["--udid", UDID, "--app-path", "/build/App.app", "--devices-root", str(fake.root)]

    # Notifications survive the wipe, so the probe reports the shortfall.
    assert probe.main([*argv, "--repeat", "2", "--json", str(out)], run=fake) == 1
    assert (
        "falls short of clean: notification_authorization, pending_notifications"
        in capsys.readouterr().out
    )
    assert json.loads(out.read_text())["pasteboard"] == {"clean": "leaked", "wipe": "leaked"}

    fake.fail.add("privacy")
    assert probe.main(argv, run=fake) == 2
    assert "probe failed" in capsys.readouterr().err


def test_the_scenario_family_pairs_each_seed_with_its_check() -> None:
    path = ROOT / "demos/showcase/ios/scenarios-reset/reset_isolation.yaml"
    scenarios = load_scenario_file(path.read_text(encoding="utf-8")).scenarios

    # Keyed on the tag each half carries, so renaming a scenario cannot break this.
    halves = [[t for t in s.tags if t in ("seed", "check")] for s in scenarios]
    assert halves == [["seed"], ["check"], ["seed"], ["check"]]
    # The level under test is the target's, so no scenario may pin its own.
    assert all(s.preconditions.subject.reinstall is None for s in scenarios)
