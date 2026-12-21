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
from collections.abc import Mapping
from contextlib import closing
from pathlib import Path

import pytest

from bajutsu.common.backend_cli import simctl
from bajutsu.common.scenario import load_scenario_file
from scripts import ios_reset_probe as probe

UDID = "0000-PROBE"
BUNDLE = "com.example.app"
EXTENSION = "com.example.app.widget"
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
        self.prefs: dict[str, str] = {}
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
        elif verb == "install":
            self._install()
        elif verb == "privacy":
            _, action, _service, bundle = rest
            if action == "grant" and self.grants:
                self._sql("INSERT INTO access VALUES (?, ?)", bundle, "kTCCServicePhotos")
            elif action == "reset":
                self._sql("DELETE FROM access WHERE client = ?", bundle)
        elif verb == "spawn":
            return self._spawn(args, rest[1:])
        elif verb == "pbpaste":
            return self.clipboard
        return ""

    def _container(self, bundle: str, kind: str) -> str:
        if kind == "groups":
            return f"group.com.example\t{self.group}\n" if self.groups else ""
        if kind == "app":
            return f"{self.app}\n"
        return f"{self.ext_data if bundle == EXTENSION else self.data}\n"

    def _spawn(self, args: list[str], command: list[str]) -> str:
        if command[0] != "defaults":
            self.prefs.clear()  # any other spawned command stands in for a working flush
            return ""
        _, action, domain, key, *value = command
        plist = Path(f"{domain}.plist")
        if action == "write":
            plist.parent.mkdir(parents=True, exist_ok=True)
            plist.write_text(value[0])
            self.prefs[domain] = value[0]
            return ""
        if domain in self.prefs and (self.caching or plist.exists()):
            return f"{self.prefs[domain]}\n"
        raise subprocess.CalledProcessError(
            1, args, stderr=f"The domain/default pair of ({domain}, {key}) does not exist"
        )


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeSimulator:
    return _make(tmp_path, monkeypatch)


def _make(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **kwargs: bool) -> FakeSimulator:
    sim = FakeSimulator(tmp_path, **kwargs)

    def pbcopy(cmd: list[str], text: str = "") -> None:
        sim.clipboard = text

    monkeypatch.setattr(simctl.Env, "_run_pbcopy", staticmethod(pbcopy))
    return sim


def _device(sim: FakeSimulator) -> probe.Device:
    return probe.Device(UDID, BUNDLE, "/build/App.app", sim, sim.root)


def _verdicts(results: Mapping[str, probe.Result]) -> dict[str, str]:
    return {name: str(r.verdict) for name, r in results.items()}


@pytest.mark.parametrize("reset", ["clean", "wipe"])
def test_reset_clears_everything_but_the_pasteboard(fake: FakeSimulator, reset: str) -> None:
    assert _verdicts(probe.probe(_device(fake), reset)) == {
        "files": "pristine",
        "permission_grant": "pristine",
        "pasteboard": "leaked",
        "app_group": "pristine",
        "extension_data": "pristine",
        "preference_cache": "pristine",
        "launch_after_reset": "pristine",
        "location": "unprobed",
        "keychain": "unprobed",
        "notifications": "unprobed",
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


def test_a_cached_preference_is_a_regression_until_a_flush_clears_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sim = _make(tmp_path, monkeypatch, caching=True)
    clean = probe.probe(_device(sim), "clean")

    wipe = probe.probe(_device(sim), "wipe")
    assert probe.regressions(clean, wipe) == ["preference_cache"]
    assert "falls short of clean: preference_cache" in probe.render(clean, wipe)

    flushed = probe.probe(_device(sim), "wipe", ["flush-prefs"])
    assert probe.regressions(clean, flushed) == []


def test_an_app_without_groups_or_extensions_leaves_those_rows_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sim = _make(tmp_path, monkeypatch, groups=False, extension=False)
    wipe = probe.probe(_device(sim), "wipe")

    assert probe.open_rows(wipe) == [
        "app_group",
        "extension_data",
        "location",
        "keychain",
        "notifications",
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


def test_a_hung_pasteboard_loses_only_its_own_row(
    fake: FakeSimulator, monkeypatch: pytest.MonkeyPatch
) -> None:
    def hang(cmd: list[str], text: str = "") -> None:
        raise subprocess.TimeoutExpired(cmd, 1)

    monkeypatch.setattr(simctl.Env, "_run_pbcopy", staticmethod(hang))
    results = probe.probe(_device(fake), "clean")

    assert results["pasteboard"].verdict == "seed_failed"
    assert results["files"].verdict == "pristine"


def test_an_unanswerable_preference_read_is_not_pristine(fake: FakeSimulator) -> None:
    device = _device(fake)
    fake.fail.add("spawn")
    results = probe.probe(device, "clean")

    assert results["preference_cache"].verdict == "seed_failed"
    assert "boom" in results["preference_cache"].detail


def test_a_failed_read_or_launch_after_the_reset_is_an_error(fake: FakeSimulator) -> None:
    def break_reads_after_reset(args: list[str], env: Mapping[str, str] | None = None) -> str:
        if args[2] == "location":
            fake.fail.update({"spawn", "launch"})
        return fake(args, env)

    device = probe.Device(UDID, BUNDLE, "/build/App.app", break_reads_after_reset, fake.root)
    results = probe.probe(device, "wipe")

    assert results["preference_cache"].verdict == "error"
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
    device_type = probe.Device

    def at_tmp(udid: str, bundle_id: str, app_path: str, run: simctl.RunFn) -> probe.Device:
        return device_type(udid, bundle_id, app_path, run, fake.root)

    monkeypatch.setattr(probe, "Device", at_tmp)
    out = tmp_path / "result.json"
    argv = ["--udid", UDID, "--bundle-id", BUNDLE, "--app-path", "/build/App.app"]

    assert probe.main([*argv, "--json", str(out)], run=fake) == 0
    assert "wipe matches clean" in capsys.readouterr().out
    assert json.loads(out.read_text())["pasteboard"] == {"clean": "leaked", "wipe": "leaked"}

    fake.caching = True
    assert probe.main(argv, run=fake) == 1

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
