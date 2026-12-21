"""Tests for the wheel-bundled XCUITest runner resolution (BE-0292).

BE-0019 required `driver.runner.testRunner` (or a `build` command) in config; this adds a third,
lowest-priority tier — a runner shipped in the wheel — so a Simulator run with neither configured
resolves to it. The resolution and the version-keyed materialize-to-cache are pure file-path logic,
so both are exercised here without a Simulator (the sanctioned gate boundary). A real device stays
explicit, since its runner must be signed and is not bundled (BE-0288).
"""

from __future__ import annotations

import hashlib
import os
import plistlib
import shutil
import subprocess
import threading
import time
from collections.abc import Buffer
from pathlib import Path
from typing import Any

import pytest

from bajutsu.common.backend_cli import simctl
from bajutsu.common.config import XcuitestConfig
from bajutsu.common.platform_lifecycle.environments import _bundled_runner, xcuitest

# The spawn reads `bundled_products_dir` from `_functions`'s own globals since BE-0411 split
# the package, so patching the package's re-export would not reach it.
from bajutsu.common.platform_lifecycle.environments.device_runner.errors import DeviceRunnerError
from bajutsu.common.platform_lifecycle.environments.device_runner.signing import SIGNING_FILE_ENV
from bajutsu.common.platform_lifecycle.environments.xcuitest import _functions as xcuitest_impl


def _products(dir_: Path) -> Path:
    """Write a minimal products directory (a `.xctestrun` beside a stub bundle) and return it."""
    dir_.mkdir(parents=True, exist_ok=True)
    with (dir_ / "BajutsuRunner.xctestrun").open("wb") as f:
        plistlib.dump({"Target": {"TestingEnvironmentVariables": {}}}, f)
    (dir_ / "BajutsuRunner-Runner.app").mkdir(exist_ok=True)
    return dir_


# --- precedence: an explicit testRunner wins, and its build fallback still runs --- #


def test_explicit_test_runner_is_used(tmp_path: Path) -> None:
    runner = tmp_path / "Explicit.xctestrun"
    runner.write_bytes(b"")
    cfg = XcuitestConfig.model_validate({"testRunner": str(runner)})
    assert xcuitest._resolve_runner(cfg, "simulator") == runner


def test_explicit_test_runner_wins_over_the_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Even with a bundle present, an explicit path takes precedence — the bundle is the fallback.
    bundle = _products(tmp_path / "bundle")
    monkeypatch.setattr(xcuitest_impl, "bundled_products_dir", lambda: bundle)
    runner = tmp_path / "Explicit.xctestrun"
    runner.write_bytes(b"")
    cfg = XcuitestConfig.model_validate({"testRunner": str(runner)})
    assert xcuitest._resolve_runner(cfg, "simulator") == runner


def test_missing_test_runner_runs_the_build_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = tmp_path / "Built.xctestrun"
    cfg = XcuitestConfig.model_validate({"testRunner": str(runner), "build": "make runner"})

    def _fake_run(argv: list[str], cwd: Path | None = None, timeout: float = 0) -> None:
        runner.write_bytes(b"")  # the build produces the configured path

    monkeypatch.setattr(xcuitest_impl, "run_bounded", _fake_run)
    assert xcuitest._resolve_runner(cfg, "simulator") == runner


def test_the_build_command_runs_in_build_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # #2277: the build runs where the config's relative paths resolve, not the shell's directory —
    # a `make runner-build` only the config's own Makefile defines must still find it.
    runner = tmp_path / "Built.xctestrun"
    cfg = XcuitestConfig.model_validate({"testRunner": str(runner), "build": "make runner"})
    seen: list[Path | None] = []

    def _fake_run(argv: list[str], cwd: Path | None = None, timeout: float = 0) -> None:
        seen.append(cwd)
        runner.write_bytes(b"")

    monkeypatch.setattr(xcuitest_impl, "run_bounded", _fake_run)
    assert xcuitest._resolve_runner(cfg, "simulator", build_cwd=tmp_path) == runner
    assert seen == [tmp_path]


def _install_deny() -> object:
    from bajutsu.common.capability import command_gate
    from bajutsu.common.capability.command_policy import CommandExecution, CommandPolicy

    return command_gate.install(
        command_gate.CommandGate(
            policy=CommandPolicy(source="uploaded", execution=CommandExecution(uploaded="deny"))
        )
    )


def test_a_build_the_policy_does_not_run_is_refused_without_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # BE-0492: the worker's command policy keeps an untrusted config's `driver.runner.build` off the
    # host's shell, and the failure names the mode rather than a bare missing testRunner.
    cfg = XcuitestConfig.model_validate(
        {"testRunner": str(tmp_path / "Built.xctestrun"), "build": "make runner"}
    )
    ran: list[list[str]] = []
    monkeypatch.setattr(xcuitest_impl, "run_bounded", lambda argv, **_kw: ran.append(argv))
    gate = _install_deny()
    with pytest.raises(simctl.DeviceError, match=r"driver\.runner\.build .*uploaded: deny"):
        xcuitest._resolve_runner(cfg, "simulator", build_cwd=tmp_path)
    assert ran == []
    assert [e["decision"] for e in gate.records] == ["refused"]  # type: ignore[attr-defined]


def test_a_refused_build_still_uses_an_existing_test_runner(tmp_path: Path) -> None:
    # The policy only stops the build; a bundle that ships its runner prebuilt still runs.
    runner = tmp_path / "Built.xctestrun"
    runner.write_bytes(b"")
    cfg = XcuitestConfig.model_validate({"testRunner": str(runner), "build": "make runner"})
    _install_deny()
    assert xcuitest._resolve_runner(cfg, "simulator") == runner


def test_a_failing_build_command_is_a_device_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = XcuitestConfig.model_validate(
        {"testRunner": str(tmp_path / "Built.xctestrun"), "build": "make runner"}
    )

    def _fake_run(argv: list[str], cwd: Path | None = None, timeout: float = 0) -> None:
        raise subprocess.CalledProcessError(2, argv)

    monkeypatch.setattr(xcuitest_impl, "run_bounded", _fake_run)
    with pytest.raises(simctl.DeviceError, match="xcuitest build command failed: make runner"):
        xcuitest._resolve_runner(cfg, "simulator", build_cwd=tmp_path)


def test_a_mis_quoted_build_command_is_a_device_error(tmp_path: Path) -> None:
    cfg = XcuitestConfig.model_validate(
        {"testRunner": str(tmp_path / "Built.xctestrun"), "build": 'make "runner'}
    )
    with pytest.raises(simctl.DeviceError, match="not valid shell syntax"):
        xcuitest._resolve_runner(cfg, "simulator", build_cwd=tmp_path)


def test_missing_test_runner_without_build_fails(tmp_path: Path) -> None:
    cfg = XcuitestConfig.model_validate({"testRunner": str(tmp_path / "nope.xctestrun")})
    with pytest.raises(simctl.DeviceError, match="testRunner not found"):
        xcuitest._resolve_runner(cfg, "simulator")


def test_build_without_a_test_runner_fails_instead_of_using_the_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `build` only ever refreshes the file at `testRunner`; without that path configured, silently
    # falling back to the bundled runner would drop the configured build on the floor.
    bundle = _products(tmp_path / "bundle")
    monkeypatch.setattr(xcuitest_impl, "bundled_products_dir", lambda: bundle)
    cfg = XcuitestConfig.model_validate({"build": "make runner"})
    with pytest.raises(
        simctl.DeviceError, match=r"driver\.runner\.build requires driver\.runner\.testRunner"
    ):
        xcuitest._resolve_runner(cfg, "simulator")


# --- the bundled default tier (no testRunner, no build) --- #


def test_simulator_falls_back_to_the_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = _products(tmp_path / "bundle")
    materialized = tmp_path / "cache" / "BajutsuRunner.xctestrun"
    seen: dict[str, Path] = {}

    def _fake_materialize(source: Path) -> Path:
        seen["source"] = source
        return materialized

    monkeypatch.setattr(xcuitest_impl, "bundled_products_dir", lambda: bundle)
    monkeypatch.setattr(xcuitest_impl, "materialize", _fake_materialize)

    # Both "no xcuitest block" and an empty one resolve to the bundle on the Simulator.
    assert xcuitest._resolve_runner(None, "simulator") == materialized
    assert xcuitest._resolve_runner(XcuitestConfig.model_validate({}), "simulator") == materialized
    assert seen["source"] == bundle


def test_simulator_checks_freshness_before_falling_back_to_the_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = _products(tmp_path / "bundle")
    calls: list[None] = []
    monkeypatch.setattr(xcuitest_impl, "ensure_bundled_runner_fresh", lambda: calls.append(None))
    monkeypatch.setattr(xcuitest_impl, "bundled_products_dir", lambda: bundle)
    monkeypatch.setattr(
        xcuitest_impl, "materialize", lambda source: source / "BajutsuRunner.xctestrun"
    )

    xcuitest._resolve_runner(None, "simulator")

    assert calls == [None]


def test_explicit_test_runner_never_checks_bundle_freshness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # An explicit testRunner resolves to that path, not the bundle, so the freshness check — which
    # would shell out to rebuild an unrelated bundle — must never even run.
    monkeypatch.setattr(xcuitest_impl, "ensure_bundled_runner_fresh", _boom)
    runner = tmp_path / "Explicit.xctestrun"
    runner.write_bytes(b"")
    cfg = XcuitestConfig.model_validate({"testRunner": str(runner)})
    assert xcuitest._resolve_runner(cfg, "simulator") == runner


def _no_device_build() -> Path:
    raise DeviceRunnerError("no device runner is built; run `bajutsu runner build --device`")


def test_device_tier_never_checks_bundle_freshness(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(xcuitest_impl, "ensure_bundled_runner_fresh", _boom)
    monkeypatch.setattr(xcuitest_impl, "resolve_device_runner", _no_device_build)
    cfg = XcuitestConfig.model_validate({"deviceType": "device"})
    with pytest.raises(simctl.DeviceError, match="bajutsu runner build --device"):
        xcuitest._resolve_runner(cfg, "device")


def test_simulator_without_a_bundle_fails_clearly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(xcuitest_impl, "bundled_products_dir", lambda: None)
    with pytest.raises(simctl.DeviceError, match="no bundled runner"):
        xcuitest._resolve_runner(None, "simulator")


def test_device_without_a_test_runner_never_uses_the_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A real device must not silently take a Simulator runner it cannot install (BE-0288).
    bundle = _products(tmp_path / "bundle")
    monkeypatch.setattr(xcuitest_impl, "bundled_products_dir", lambda: bundle)
    monkeypatch.setattr(xcuitest_impl, "resolve_device_runner", _no_device_build)
    cfg = XcuitestConfig.model_validate({"deviceType": "device"})
    with pytest.raises(simctl.DeviceError, match="bajutsu runner build --device"):
        xcuitest._resolve_runner(cfg, "device")


def test_device_without_a_test_runner_uses_the_signed_device_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # BE-0456: the cached per-user build fills the gap an explicit testRunner used to.
    built = tmp_path / "Products" / "BajutsuRunner.xctestrun"
    monkeypatch.setattr(xcuitest_impl, "resolve_device_runner", lambda: built)
    cfg = XcuitestConfig.model_validate({"deviceType": "device"})
    assert xcuitest._resolve_runner(cfg, "device") == built


def test_an_explicit_test_runner_wins_over_the_device_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(xcuitest_impl, "resolve_device_runner", _no_device_build)
    explicit = tmp_path / "Signed.xctestrun"
    explicit.write_bytes(b"")
    cfg = XcuitestConfig.model_validate({"deviceType": "device", "testRunner": str(explicit)})
    assert xcuitest._resolve_runner(cfg, "device") == explicit


# --- materialize-to-cache: copy once, reuse a warm, version-keyed cache --- #


def test_materialize_copies_once_and_reuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _products(tmp_path / "bundle")
    cache = tmp_path / "cache"

    # Count actual copies by the single os.replace each materialize does (copytree recurses into
    # subdirectories, so counting it would over-count a multi-file bundle).
    copies = {"n": 0}
    real_replace = os.replace

    def _counting_replace(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        copies["n"] += 1
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", _counting_replace)

    first = _bundled_runner.materialize(source, version="1.2.3", cache_root=cache)
    assert first.is_file()
    # The cache directory is keyed by version *and* a content digest, so it stays stable for the
    # same products and reuses the warm copy without recopying.
    digest = _bundled_runner._products_digest(source)
    assert first == cache / f"1.2.3-{digest}" / "BajutsuRunner.xctestrun"
    assert copies["n"] == 1

    # A warm cache is reused without recopying.
    second = _bundled_runner.materialize(source, version="1.2.3", cache_root=cache)
    assert second == first
    assert copies["n"] == 1


def test_materialize_refreshes_on_changed_content(tmp_path: Path) -> None:
    # Updated runner products must land in a fresh directory even when the version string is
    # unchanged — the pre-release version is a static placeholder (BE-0272), so the content digest
    # is what detects a rebuild and prevents silently reusing stale products.
    source = _products(tmp_path / "bundle")
    cache = tmp_path / "cache"

    first = _bundled_runner.materialize(source, version="1.2.3", cache_root=cache)

    # Add a file to the products tree: the digest shifts, so a new cache directory is used.
    (source / "Added.bundle").mkdir()
    (source / "Added.bundle" / "payload").write_bytes(b"x")
    second = _bundled_runner.materialize(source, version="1.2.3", cache_root=cache)

    assert second != first
    assert second.is_file()
    assert second.parent != first.parent


def test_products_digest_skips_rehashing_an_unchanged_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A cheap per-file (size, mtime) signature gates the expensive full-content hash, so a repeat
    # call against the same unchanged tree (e.g. one materialize() per simulator in a device-pool
    # run) must not re-read every file's bytes.
    source = _products(tmp_path / "bundle")

    calls = {"n": 0}
    real_sha256 = hashlib.sha256

    def _counting_sha256(data: Buffer = b"", **kwargs: Any) -> hashlib._Hash:
        calls["n"] += 1
        return real_sha256(data, **kwargs)

    monkeypatch.setattr(hashlib, "sha256", _counting_sha256)

    first = _bundled_runner._products_digest(source)
    second = _bundled_runner._products_digest(source)

    assert first == second
    assert calls["n"] == 1


def test_materialize_refreshes_on_same_size_content_change(tmp_path: Path) -> None:
    # A rebuild that changes a file's bytes while its size stays identical (e.g. a recompiled
    # binary, or a plist value swapped for another of equal length) must still shift the digest —
    # hashing path + size alone would miss it and silently reuse the stale cached runner.
    source = _products(tmp_path / "bundle")
    cache = tmp_path / "cache"

    first = _bundled_runner.materialize(source, version="1.2.3", cache_root=cache)

    plist_path = source / "BajutsuRunner.xctestrun"
    plist_path.write_bytes(plist_path.read_bytes()[:-1] + b"\x00")  # same size, different bytes
    second = _bundled_runner.materialize(source, version="1.2.3", cache_root=cache)

    assert second != first
    assert second.is_file()
    assert second.parent != first.parent


def test_materialize_sweeps_a_stale_partial(tmp_path: Path) -> None:
    # A hard kill can leave a `.partial-*` temp dir that nothing else cleans; a materialize that
    # copies must sweep such siblings before creating its own temp dir, once they are old enough
    # to no longer be a plausibly in-flight concurrent copy.
    source = _products(tmp_path / "bundle")
    cache = tmp_path / "cache"
    cache.mkdir(parents=True)
    stale = cache / f"1.2.3-deadbeef{_bundled_runner._PARTIAL_MARKER}orphan"
    stale.mkdir()
    (stale / "leftover").write_bytes(b"x")
    old = time.time() - _bundled_runner._STALE_PARTIAL_AGE_SECONDS - 1
    os.utime(stale, (old, old))

    _bundled_runner.materialize(source, version="1.2.3", cache_root=cache)

    assert not stale.exists()
    assert not list(cache.glob(f"*{_bundled_runner._PARTIAL_MARKER}*"))


def test_materialize_does_not_sweep_a_fresh_partial(tmp_path: Path) -> None:
    # A partial younger than the staleness threshold could be another lane's in-flight copytree —
    # sweeping it would corrupt that concurrent process's copy, so it must survive untouched.
    source = _products(tmp_path / "bundle")
    cache = tmp_path / "cache"
    cache.mkdir(parents=True)
    other_digest = _bundled_runner._products_digest(source) + "-different"
    fresh = cache / f"1.2.3-{other_digest}{_bundled_runner._PARTIAL_MARKER}inflight"
    fresh.mkdir()
    (fresh / "leftover").write_bytes(b"x")

    _bundled_runner.materialize(source, version="1.2.3", cache_root=cache)

    assert fresh.exists()


def test_materialize_survives_a_concurrent_winner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Two lanes on the same host + version race: the loser's os.replace lands on a dest another
    # process already materialized. It must keep the winner's copy, return the runner, and not leak
    # its own temp dir.
    source = _products(tmp_path / "bundle")
    cache = tmp_path / "cache"
    dest = cache / f"1.2.3-{_bundled_runner._products_digest(source)}"

    def _racing_replace(src: object, dst: object) -> object:
        # Simulate the winner filling *dest* just before our rename, so os.replace onto a
        # non-empty directory fails.
        _products(dest)
        raise OSError("directory not empty")

    monkeypatch.setattr(os, "replace", _racing_replace)

    result = _bundled_runner.materialize(source, version="1.2.3", cache_root=cache)
    assert result == dest / "BajutsuRunner.xctestrun"
    assert result.is_file()
    # No `.partial-*` temp directory is left behind.
    assert not list(cache.glob(f"*{_bundled_runner._PARTIAL_MARKER}*"))


def test_materialize_reraises_a_real_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A failure that is not a lost race (dest never appears) propagates, with the temp dir cleaned.
    source = _products(tmp_path / "bundle")
    cache = tmp_path / "cache"

    def _failing_replace(src: object, dst: object) -> object:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", _failing_replace)

    with pytest.raises(OSError, match="disk full"):
        _bundled_runner.materialize(source, version="1.2.3", cache_root=cache)
    assert not list(cache.glob(f"*{_bundled_runner._PARTIAL_MARKER}*"))


def test_bundled_products_dir_absent_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A Linux wheel ships no compiled runner, so resolution treats it as absent. Point at an empty
    # directory rather than the real package one: `make runner-bundle` stages the gitignored
    # products into a dev checkout, which would otherwise fail this test on that developer's Mac.
    monkeypatch.setattr(_bundled_runner, "_BUNDLE_DIR", tmp_path / "_xcuitest_runner")
    assert _bundled_runner.bundled_products_dir() is None


def test_bundled_products_dir_found_when_staged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = _products(tmp_path / "_xcuitest_runner")
    monkeypatch.setattr(_bundled_runner, "_BUNDLE_DIR", bundle)
    assert _bundled_runner.bundled_products_dir() == bundle


# --- source_hash / runner_source_present: detecting a dev checkout and its freshness --- #


def _write_bajutsukit_fixture(root: Path) -> dict[str, bytes]:
    """Write a minimal BajutsuKit tree covering every `HASH_SOURCE_PATHS` entry.

    Returns the relative-path -> content map, so a test can flip one entry and know exactly which
    hashed line that changes.
    """
    contents = {
        "Package.swift": b"swift-tools-version: 5.9",
        "BajutsuKit/Sources/Foo.swift": b"struct Foo {}",
        "BajutsuKit/Runner/Host/main.m": b"int main() {}",
        "BajutsuKit/Runner/Sources/Runner.swift": b"class Runner {}",
        "BajutsuKit/Runner/project.yml": b"name: Runner",
    }
    for rel, data in contents.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return contents


def test_source_hash_matches_the_shasum_of_shasums_algorithm(tmp_path: Path) -> None:
    # Computed independently of `source_hash`'s own helpers, so a bug in the algorithm itself (not
    # just a typo'd path) would still be caught. Mirrors `scripts/xcuitest-runner-hash.sh`'s
    # `find | sort -z | xargs shasum -a 256 | shasum -a 256`.
    contents = _write_bajutsukit_fixture(tmp_path)
    blob = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {rel}\n"
        for rel, data in sorted(contents.items(), key=lambda kv: kv[0])
    )
    expected = hashlib.sha256(blob.encode()).hexdigest()

    assert _bundled_runner.source_hash(root=tmp_path) == expected


def test_source_hash_changes_when_a_hashed_file_changes(tmp_path: Path) -> None:
    _write_bajutsukit_fixture(tmp_path)
    before = _bundled_runner.source_hash(root=tmp_path)

    (tmp_path / "BajutsuKit" / "Runner" / "Sources" / "Runner.swift").write_bytes(
        b"class Runner2 {}"
    )

    assert _bundled_runner.source_hash(root=tmp_path) != before


def test_source_hash_ignores_files_outside_the_hashed_paths(tmp_path: Path) -> None:
    _write_bajutsukit_fixture(tmp_path)
    before = _bundled_runner.source_hash(root=tmp_path)

    (tmp_path / "BajutsuKit" / "README.md").write_bytes(b"not part of the hashed set")

    assert _bundled_runner.source_hash(root=tmp_path) == before


def test_source_hash_raises_on_a_missing_hashed_path(tmp_path: Path) -> None:
    # A `HASH_SOURCE_PATHS` entry that moves or is renamed (this project's own history hit exactly
    # this with `BajutsuKit/Package.swift` -> `Package.swift`) must fail loudly rather than silently
    # shrink the hashed set — a quietly smaller input would stop noticing edits under the moved path.
    contents = _write_bajutsukit_fixture(tmp_path)
    (tmp_path / "Package.swift").unlink()

    with pytest.raises(FileNotFoundError, match=r"Package\.swift"):
        _bundled_runner.source_hash(root=tmp_path)

    assert "Package.swift" in contents  # sanity: the fixture really did write this path


def test_runner_source_present_true_for_a_dev_checkout(tmp_path: Path) -> None:
    _write_bajutsukit_fixture(tmp_path)
    assert _bundled_runner.runner_source_present(root=tmp_path) is True


def test_runner_source_present_false_without_bajutsukit(tmp_path: Path) -> None:
    # A wheel install never ships `BajutsuKit/` (pyproject's `packages = ["bajutsu"]`), so an empty
    # directory must read the same way.
    assert _bundled_runner.runner_source_present(root=tmp_path) is False


# --- ensure_bundled_runner_fresh: rebuild the bundle when BajutsuKit's source has moved past it --- #


def _boom(*args: Any, **kwargs: Any) -> object:
    raise AssertionError("must not run a rebuild here")


def test_ensure_fresh_noops_without_bajutsukit_source(monkeypatch: pytest.MonkeyPatch) -> None:
    # A wheel install has no BajutsuKit source to compare against, so the shipped bundle is
    # definitionally current — never even reached to check a hash.
    monkeypatch.setattr(_bundled_runner, "runner_source_present", lambda: False)
    monkeypatch.setattr(_bundled_runner, "source_hash", _boom)
    monkeypatch.setattr(_bundled_runner, "run_bounded", _boom)
    _bundled_runner.ensure_bundled_runner_fresh()


def test_ensure_fresh_noops_when_skip_env_var_is_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The escape hatch scripts/serve.sh already offered, extended to this call site.
    monkeypatch.setattr(_bundled_runner, "runner_source_present", lambda: True)
    monkeypatch.setenv("BAJUTSU_SKIP_RUNNER_BUNDLE", "1")
    monkeypatch.setattr(_bundled_runner, "source_hash", _boom)
    monkeypatch.setattr(_bundled_runner, "run_bounded", _boom)
    _bundled_runner.ensure_bundled_runner_fresh()


def test_ensure_fresh_noops_when_the_bundle_already_matches(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    bundle = _products(tmp_path / "bundle")
    monkeypatch.setattr(_bundled_runner, "runner_source_present", lambda: True)
    monkeypatch.setattr(_bundled_runner, "source_hash", lambda: "abc123")
    monkeypatch.setattr(_bundled_runner, "bundled_products_dir", lambda: bundle)
    monkeypatch.setattr(
        _bundled_runner, "bundled_runner_build_info", lambda: {"sourceHash": "abc123"}
    )
    monkeypatch.setattr(_bundled_runner, "run_bounded", _boom)
    _bundled_runner.ensure_bundled_runner_fresh()


def _recording_run(calls: list[list[str]]) -> Any:
    def _run(argv: list[str], **kwargs: Any) -> None:
        calls.append(list(argv))

    return _run


def test_ensure_fresh_rebuilds_when_the_hash_differs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    bundle = _products(tmp_path / "bundle")
    state = {"built": False}
    monkeypatch.setattr(_bundled_runner, "runner_source_present", lambda: True)
    monkeypatch.setattr(_bundled_runner, "source_hash", lambda: "new-hash")
    monkeypatch.setattr(_bundled_runner, "bundled_products_dir", lambda: bundle)
    monkeypatch.setattr(
        _bundled_runner,
        "bundled_runner_build_info",
        lambda: {"sourceHash": "new-hash" if state["built"] else "old-hash"},
    )
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}")
    calls: list[list[str]] = []

    def _run(argv: list[str], **kwargs: Any) -> None:
        calls.append(list(argv))
        state["built"] = True  # a real `make runner-bundle` would stamp the matching sourceHash

    monkeypatch.setattr(_bundled_runner, "run_bounded", _run)

    _bundled_runner.ensure_bundled_runner_fresh()

    assert calls == [["make", "runner-bundle"]]


def test_ensure_fresh_rebuilds_when_no_bundle_is_staged_yet(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # build-info.json can agree with the current source while no bundle products exist at all — a
    # fresh checkout that never ran `make runner-bundle` — so "no bundle" must also trigger a build.
    state = {"built": False}
    bundle = _products(tmp_path / "bundle")
    monkeypatch.setattr(_bundled_runner, "runner_source_present", lambda: True)
    monkeypatch.setattr(_bundled_runner, "source_hash", lambda: "abc123")
    monkeypatch.setattr(
        _bundled_runner, "bundled_products_dir", lambda: bundle if state["built"] else None
    )
    monkeypatch.setattr(
        _bundled_runner,
        "bundled_runner_build_info",
        lambda: {"sourceHash": "abc123"} if state["built"] else None,
    )
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}")
    calls: list[list[str]] = []

    def _run(argv: list[str], **kwargs: Any) -> None:
        calls.append(list(argv))
        state["built"] = True  # a real `make runner-bundle` would stage the products and the hash

    monkeypatch.setattr(_bundled_runner, "run_bounded", _run)

    _bundled_runner.ensure_bundled_runner_fresh()

    assert calls == [["make", "runner-bundle"]]


def test_ensure_fresh_raises_when_the_rebuild_leaves_a_mismatch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # `make runner-bundle` can exit 0 without actually stamping a matching sourceHash — e.g. the
    # Makefile's `"$(uv run python -c '...')"` substitution fails inside a `printf` that still
    # succeeds, stamping an empty hash. That must raise immediately rather than leave every later
    # call silently paying another full rebuild for a mismatch that will never resolve.
    bundle = _products(tmp_path / "bundle")
    monkeypatch.setattr(_bundled_runner, "runner_source_present", lambda: True)
    monkeypatch.setattr(_bundled_runner, "source_hash", lambda: "new-hash")
    monkeypatch.setattr(_bundled_runner, "bundled_products_dir", lambda: bundle)
    # Build info never reflects the rebuild — simulating the mis-stamped-empty-hash failure mode.
    monkeypatch.setattr(
        _bundled_runner, "bundled_runner_build_info", lambda: {"sourceHash": "old-hash"}
    )
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}")
    calls: list[list[str]] = []
    monkeypatch.setattr(_bundled_runner, "run_bounded", _recording_run(calls))

    with pytest.raises(simctl.DeviceError, match="still does not match"):
        _bundled_runner.ensure_bundled_runner_fresh()

    assert calls == [["make", "runner-bundle"]]  # it did try, and only tried once


def test_ensure_fresh_raises_naming_the_missing_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_bundled_runner, "runner_source_present", lambda: True)
    monkeypatch.setattr(_bundled_runner, "source_hash", lambda: "new-hash")
    monkeypatch.setattr(_bundled_runner, "bundled_products_dir", lambda: None)
    monkeypatch.setattr(_bundled_runner, "bundled_runner_build_info", lambda: None)
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(_bundled_runner, "run_bounded", _boom)

    with pytest.raises(simctl.DeviceError, match=r"xcodebuild.*install Xcode"):
        _bundled_runner.ensure_bundled_runner_fresh()


def test_ensure_fresh_raises_when_the_build_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_bundled_runner, "runner_source_present", lambda: True)
    monkeypatch.setattr(_bundled_runner, "source_hash", lambda: "new-hash")
    monkeypatch.setattr(_bundled_runner, "bundled_products_dir", lambda: None)
    monkeypatch.setattr(_bundled_runner, "bundled_runner_build_info", lambda: None)
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}")

    def _failing_run(argv: list[str], **kwargs: Any) -> None:
        raise subprocess.CalledProcessError(1, argv)

    monkeypatch.setattr(_bundled_runner, "run_bounded", _failing_run)

    with pytest.raises(simctl.DeviceError, match="rebuild failed"):
        _bundled_runner.ensure_bundled_runner_fresh()


def test_ensure_fresh_rebuilds_only_once_under_concurrent_callers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # The device pool fans `ensure_bundled_runner_fresh` out across simulator lanes concurrently; a
    # cold/stale bundle must trigger exactly one `xcodebuild`, not one per lane.
    bundle = _products(tmp_path / "bundle")
    state = {"built": False}
    start = threading.Barrier(2, timeout=30)

    monkeypatch.setattr(_bundled_runner, "runner_source_present", lambda: True)
    monkeypatch.setattr(_bundled_runner, "source_hash", lambda: "new-hash")
    monkeypatch.setattr(_bundled_runner, "bundled_products_dir", lambda: bundle)
    monkeypatch.setattr(
        _bundled_runner,
        "bundled_runner_build_info",
        lambda: {"sourceHash": "new-hash" if state["built"] else "old-hash"},
    )
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}")

    calls: list[list[str]] = []

    def _slow_run(argv: list[str], **kwargs: Any) -> None:
        # Long enough that the second thread's outer (unlocked) freshness check — run before either
        # thread reaches the lock — still sees the stale hash, forcing it through the lock instead of
        # short-circuiting before ever contending for it.
        time.sleep(0.05)
        calls.append(list(argv))
        state["built"] = True

    monkeypatch.setattr(_bundled_runner, "run_bounded", _slow_run)

    def _call() -> None:
        start.wait()
        _bundled_runner.ensure_bundled_runner_fresh()

    threads = [threading.Thread(target=_call) for _ in range(2)]
    for t in threads:
        t.start()

    # A single monotonic deadline for both joins — comfortably above the barrier's own 30s timeout
    # so a stalled rendezvous still fails ordinarily via BrokenBarrierError inside the thread, rather
    # than racing a background watchdog. Only once every thread has had its full share of that budget
    # and `is_alive()` confirms it is still running do we treat it as a genuine deadlock: `os._exit`
    # then kills every thread in the process immediately, so a real hang can never survive past this
    # point (and past monkeypatch's teardown) to call the *real* subprocess.run/shutil.which against
    # this checkout's real BajutsuKit source — exactly what leaked a real `bajutsu/_xcuitest_runner/`
    # onto disk under a loaded full-suite run.
    deadline = time.monotonic() + 90
    for t in threads:
        t.join(timeout=max(0.0, deadline - time.monotonic()))
    if any(t.is_alive() for t in threads):
        os._exit(1)

    assert calls == [["make", "runner-bundle"]]


# --- runner_source: the same precedence, disclosed without acting on it (BE-0292) --- #


def test_runner_source_reports_bundled(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    bundle = _products(tmp_path / "bundle")
    monkeypatch.setattr(xcuitest_impl, "bundled_products_dir", lambda: bundle)
    assert xcuitest.runner_source(None, "simulator") == "bundled (wheel-shipped Simulator runner)"


def test_runner_source_reports_no_bundle_present(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(xcuitest_impl, "bundled_products_dir", lambda: None)
    assert xcuitest.runner_source(None, "simulator") == (
        "none: no bundled runner in this build (set driver.runner.testRunner)"
    )


def test_runner_source_reports_a_device_without_a_signing_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        xcuitest_impl, "bundled_products_dir", lambda: _products(tmp_path / "bundle")
    )
    monkeypatch.delenv(SIGNING_FILE_ENV, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    source = xcuitest.runner_source(None, "device")
    assert source.startswith("none: runsOn.ios.kind: device needs driver.runner.testRunner")
    assert str(tmp_path / "xdg" / "bajutsu" / "signing.yaml") in source


def test_runner_source_reports_the_device_build_signing_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    signing = tmp_path / "signing.yaml"
    signing.write_text("bundleIdPrefix: com.acme\nteamId: T\n")
    monkeypatch.setenv(SIGNING_FILE_ENV, str(signing))
    assert xcuitest.runner_source(None, "device") == (
        "device build: would use the signed runner `bajutsu runner build --device` caches "
        f"(signing file {signing}; not validated here)"
    )


def test_an_invalid_signing_file_fails_a_device_run_loudly(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    signing = tmp_path / "signing.yaml"
    signing.write_text("teamId: T\n")
    monkeypatch.setenv(SIGNING_FILE_ENV, str(signing))
    cfg = XcuitestConfig.model_validate({"deviceType": "device"})
    with pytest.raises(simctl.DeviceError, match="invalid signing file"):
        xcuitest._resolve_runner(cfg, "device")


def test_runner_source_reports_a_signing_file_env_pointing_nowhere(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(SIGNING_FILE_ENV, str(tmp_path / "missing.yaml"))
    assert xcuitest.runner_source(None, "device").startswith("none: signing file not found")


def test_runner_source_reports_an_existing_test_runner(tmp_path: Path) -> None:
    runner = tmp_path / "Explicit.xctestrun"
    runner.write_bytes(b"")
    cfg = XcuitestConfig.model_validate({"testRunner": str(runner)})
    assert xcuitest.runner_source(cfg, "simulator") == f"testRunner: {runner}"


def test_runner_source_reports_a_missing_test_runner_with_build(tmp_path: Path) -> None:
    runner = tmp_path / "Built.xctestrun"
    cfg = XcuitestConfig.model_validate({"testRunner": str(runner), "build": "make runner"})
    assert xcuitest.runner_source(cfg, "simulator") == (
        f"testRunner: {runner} (missing, built on demand via: make runner)"
    )


def test_runner_source_reports_a_missing_test_runner_without_build(tmp_path: Path) -> None:
    runner = tmp_path / "nope.xctestrun"
    cfg = XcuitestConfig.model_validate({"testRunner": str(runner)})
    assert xcuitest.runner_source(cfg, "simulator") == (
        f"testRunner: {runner} (missing, no build configured)"
    )


def test_runner_source_reports_build_without_test_runner_as_misconfigured() -> None:
    cfg = XcuitestConfig.model_validate({"build": "make runner"})
    assert xcuitest.runner_source(cfg, "simulator") == (
        "misconfigured: driver.runner.build requires driver.runner.testRunner"
    )


def test_runner_source_never_runs_build_or_materializes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # The whole point of `runner_source` is to disclose without acting: it must not shell out to a
    # configured `build`, nor materialize the bundled runner into the cache.
    bundle = _products(tmp_path / "bundle")
    monkeypatch.setattr(xcuitest_impl, "bundled_products_dir", lambda: bundle)

    def _boom(*args: object, **kwargs: Any) -> object:
        raise AssertionError("runner_source must not run build or materialize")

    monkeypatch.setattr(xcuitest_impl, "run_bounded", _boom)
    monkeypatch.setattr(xcuitest_impl, "materialize", _boom)

    assert xcuitest.runner_source(None, "simulator") == "bundled (wheel-shipped Simulator runner)"
    missing = tmp_path / "missing.xctestrun"
    cfg = XcuitestConfig.model_validate({"testRunner": str(missing), "build": "make runner"})
    assert xcuitest.runner_source(cfg, "simulator") == (
        f"testRunner: {missing} (missing, built on demand via: make runner)"
    )


# --- build-info: the toolchain the bundled runner was built against (BE-0292) --- #


def test_build_info_reads_recorded_metadata(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    bundle = _products(tmp_path / "bundle")
    (bundle / "build-info.json").write_text('{"xcode": "16.0", "sdk": "18.0"}')
    monkeypatch.setattr(_bundled_runner, "bundled_products_dir", lambda: bundle)
    assert _bundled_runner.bundled_runner_build_info() == {"xcode": "16.0", "sdk": "18.0"}


def test_build_info_is_none_without_a_bundle(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_bundled_runner, "bundled_products_dir", lambda: None)
    assert _bundled_runner.bundled_runner_build_info() is None


def test_build_info_is_none_when_absent_or_malformed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # An older bundle predating this metadata (file absent) and a corrupt file both mean "nothing to
    # compare"; both collapse to None so the mismatch note simply doesn't fire.
    bundle = _products(tmp_path / "bundle")
    monkeypatch.setattr(_bundled_runner, "bundled_products_dir", lambda: bundle)
    assert _bundled_runner.bundled_runner_build_info() is None
    (bundle / "build-info.json").write_text("}{ not json")
    assert _bundled_runner.bundled_runner_build_info() is None
    # Valid JSON that isn't an object (a scalar / array) is also "nothing to compare".
    (bundle / "build-info.json").write_text("42")
    assert _bundled_runner.bundled_runner_build_info() is None


def test_build_info_coerces_non_string_values(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # A field written as a JSON number must reach the version comparison as a string, not an int.
    bundle = _products(tmp_path / "bundle")
    monkeypatch.setattr(_bundled_runner, "bundled_products_dir", lambda: bundle)
    (bundle / "build-info.json").write_text('{"xcode": 16, "sdk": 18.0}')
    assert _bundled_runner.bundled_runner_build_info() == {"xcode": "16", "sdk": "18.0"}


# --- toolchain mismatch: a pure disclosure the doctor summary appends (BE-0292) --- #


def test_toolchain_warning_is_none_without_build_info() -> None:
    assert xcuitest.bundled_runner_toolchain_warning(None, "16.0", "18.0") is None


def test_toolchain_warning_is_none_when_majors_agree() -> None:
    # A point-release difference stays compatible, so it must not warn.
    info = {"xcode": "16.0", "sdk": "18.0"}
    assert xcuitest.bundled_runner_toolchain_warning(info, "16.2", "18.4") is None


def test_toolchain_warning_flags_an_xcode_major_mismatch() -> None:
    info = {"xcode": "16.0", "sdk": "18.0"}
    warning = xcuitest.bundled_runner_toolchain_warning(info, "15.4", "18.0")
    assert warning is not None
    assert "Xcode 16.0 (bundled runner) vs 15.4 (host)" in warning
    # Names the escape hatch so a mismatched host has a concrete next step.
    assert "driver.runner.testRunner" in warning and "driver.runner.build" in warning


def test_toolchain_warning_flags_an_sdk_major_mismatch() -> None:
    info = {"xcode": "16.0", "sdk": "18.0"}
    warning = xcuitest.bundled_runner_toolchain_warning(info, "16.0", "17.5")
    assert warning is not None
    assert "iphonesimulator SDK 18.0 (bundled runner) vs 17.5 (host)" in warning


def test_toolchain_warning_is_none_when_host_is_unknown() -> None:
    # A non-macOS host (or one without Xcode) probes to None; with nothing to compare, stay quiet.
    info = {"xcode": "16.0", "sdk": "18.0"}
    assert xcuitest.bundled_runner_toolchain_warning(info, None, None) is None


def test_toolchain_note_fires_only_for_the_bundled_tier(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        xcuitest_impl, "bundled_runner_build_info", lambda: {"xcode": "16.0", "sdk": "18.0"}
    )

    def mismatch() -> tuple[str | None, str | None]:
        return ("15.4", "18.0")

    # Bundled tier (no testRunner, simulator): the mismatch note is disclosed.
    note = xcuitest.bundled_runner_toolchain_note(None, "simulator", mismatch)
    assert note is not None and "Xcode 16.0 (bundled runner) vs 15.4 (host)" in note

    # An explicit testRunner resolves to that runner, not the bundle — so no note; the probe is never
    # even called, so a raising stub proves the tier gate short-circuits before any subprocess.
    def _unreachable() -> tuple[str | None, str | None]:
        raise AssertionError("host toolchain must not be probed off the bundled tier")

    runner = tmp_path / "Explicit.xctestrun"
    runner.write_bytes(b"")
    cfg = XcuitestConfig.model_validate({"testRunner": str(runner)})
    assert xcuitest.bundled_runner_toolchain_note(cfg, "simulator", _unreachable) is None
    # A device target's runner is signed and not bundled — so no bundled-runner note either.
    assert xcuitest.bundled_runner_toolchain_note(None, "device", _unreachable) is None
