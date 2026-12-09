"""Tests for the AWS Device Farm batch submitter (BE-0235, `bajutsu.common.cloud.devicefarm`).

The submitter is CI-side glue, decoupled from the deterministic core: it packages Bajutsu +
scenarios, renders a Device Farm custom-environment test spec that runs `bajutsu run --backend adb`,
uploads/polls/downloads via the AWS SDK, and derives pass/fail from **Bajutsu's own manifest** — not
from Device Farm's run classification. These tests cover every piece that does not touch AWS: spec
rendering, package assembly, manifest → verdict, and the upload/poll/collect state machine driven by
a hand-written fake client (no real network, no mock library — the AWS SDK is the only external
seam, and it is replaced by an in-memory fake).
"""

from __future__ import annotations

import io
import json
import os
import stat
import time
import zipfile
from pathlib import Path
from typing import Any

import pytest
import yaml

from bajutsu.common.cloud.devicefarm import (
    _POLL_INITIAL_SECONDS,
    _POLL_INTERVAL_SECONDS,
    DeviceFarmError,
    Platform,
    TestType,
    Verdict,
    _next_poll_delay,
    _safe_extract,
    _store_artifact,
    _wait_run,
    build_package,
    check_pool_kind,
    device_selection_for,
    pool_device_type,
    render_test_spec,
    schedule_run,
    submit_and_collect,
    upload,
    verdict_from_manifest,
)
from bajutsu.common.config import AndroidConfig, IosConfig
from scripts.devicefarm_submit import main


def _zip_bytes(members: dict[str, str]) -> bytes:
    """Build an in-memory zip archive from arcname → text, as Device Farm's CUSTOMER_ARTIFACT is."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for name, text in members.items():
            zf.writestr(name, text)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# render_test_spec
# ---------------------------------------------------------------------------


def test_test_spec_is_valid_yaml_with_the_four_phases() -> None:
    spec = render_test_spec(
        ["demos/showcase/scenarios/smoke.yaml"],
        target="showcase-compose",
        config="demos/showcase/showcase.config.yaml",
    )
    doc = yaml.safe_load(spec)
    assert doc["version"] == 0.1
    assert set(doc["phases"]) == {"install", "pre_test", "test", "post_test"}


def test_test_spec_runs_bajutsu_over_adb_for_each_scenario() -> None:
    spec = render_test_spec(
        ["a.yaml", "b.yaml"],
        target="showcase-compose",
        config="showcase.config.yaml",
    )
    test_cmds = yaml.safe_load(spec)["phases"]["test"]["commands"]
    runs = [c for c in test_cmds if "bajutsu" in c and " run " in c]
    assert len(runs) == 2
    assert all("--backend adb" in c for c in runs)
    assert all("--target showcase-compose" in c for c in runs)
    assert any("a.yaml" in c for c in runs)
    assert any("b.yaml" in c for c in runs)


def test_one_scenario_renders_exactly_one_run_the_fan_out_unit() -> None:
    # BE-0336's fan-out unit is one Device Farm run per scenario: serve renders a spec for a
    # single-scenario list and submits it once. Pin that a one-element list produces exactly one
    # `bajutsu run` — the invariant serve's per-scenario fan-out depends on, distinct from the
    # batch submitter's multi-scenario spec. `submit_and_collect` then drives a single run for that
    # one-scenario package (its single-run behavior is covered by the submit tests below).
    spec = render_test_spec(["only.yaml"], target="showcase-compose", config="c.yaml")
    runs = [c for c in yaml.safe_load(spec)["phases"]["test"]["commands"] if " run " in c]
    assert len(runs) == 1
    assert "only.yaml" in runs[0]


def test_test_spec_bootstraps_python_with_uv_not_the_device_farm_runtime() -> None:
    # Device Farm's host tops out at Python 3.12, but Bajutsu requires >=3.13, so the install phase
    # can't `devicefarm-cli use` a runtime — it must fetch 3.13 with uv instead.
    spec = render_test_spec(["s.yaml"], target="t", config="c.yaml", python_version="3.13")
    install = " ".join(yaml.safe_load(spec)["phases"]["install"]["commands"])
    assert "devicefarm-cli use python" not in install
    assert "pip install --user" in install and "uv" in install
    assert "uv python install 3.13" in install
    assert "uv venv --python 3.13" in install
    assert "uv pip install" in install and "$DEVICEFARM_TEST_PACKAGE_PATH" in install


def test_test_spec_runs_bajutsu_from_the_uv_venv() -> None:
    # The base runtime can't run Bajutsu, so every `run` must go through the 3.13 venv, not a bare
    # `bajutsu` that would resolve to nothing (the real failure: `bajutsu: command not found`).
    spec = render_test_spec(["s.yaml"], target="t", config="c.yaml")
    test_cmds = yaml.safe_load(spec)["phases"]["test"]["commands"]
    assert all("bajutsu-venv/bin/bajutsu" in c for c in test_cmds)


def test_test_spec_copies_runs_into_the_device_farm_log_dir() -> None:
    # Artifact retrieval hinges on runs/ landing under $DEVICEFARM_LOG_DIR in post_test.
    spec = render_test_spec(["s.yaml"], target="t", config="c.yaml")
    doc = yaml.safe_load(spec)
    post = " ".join(doc["phases"]["post_test"]["commands"])
    assert "runs" in post
    assert "DEVICEFARM_LOG_DIR" in post
    assert "DEVICEFARM_LOG_DIR" in " ".join(doc["artifacts"])


def test_test_spec_installs_the_requested_python_version() -> None:
    spec = render_test_spec(["s.yaml"], target="t", config="c.yaml", python_version="3.14")
    install = " ".join(yaml.safe_load(spec)["phases"]["install"]["commands"])
    assert "uv python install 3.14" in install
    assert "uv venv --python 3.14" in install


def test_test_spec_quotes_a_python_version_with_shell_metacharacters() -> None:
    spec = render_test_spec(
        ["s.yaml"], target="t", config="c.yaml", python_version="3.13; touch pwned"
    )
    install = " ".join(yaml.safe_load(spec)["phases"]["install"]["commands"])
    assert "'3.13; touch pwned'" in install


def test_test_spec_rejects_an_empty_scenario_list() -> None:
    # A spec with no scenario would run nothing and silently "pass" — fail loud instead.
    with pytest.raises(ValueError, match="scenario"):
        render_test_spec([], target="t", config="c.yaml")


def test_test_spec_rejects_a_bare_string_scenario() -> None:
    # `Sequence[str]` matches a bare `str`, and a non-empty one is truthy (so the empty-list guard
    # above never catches it) — it would silently splice one `--scenario` command per character.
    with pytest.raises(TypeError, match="not a single string"):
        render_test_spec("s.yaml", target="t", config="c.yaml")


def test_android_is_the_default_platform_running_over_adb_against_booted() -> None:
    # The pre-iOS behavior is the default: no platform argument runs the adb backend against the
    # host's single reserved device (serial `booted`).
    spec = render_test_spec(["s.yaml"], target="t", config="c.yaml")
    test_cmds = yaml.safe_load(spec)["phases"]["test"]["commands"]
    assert all("--backend adb" in c for c in test_cmds)
    assert all("--udid booted" in c for c in test_cmds)


# ---------------------------------------------------------------------------
# render_test_spec — iOS (XCUITest backend against the reserved real device)
# ---------------------------------------------------------------------------


def test_ios_test_spec_runs_bajutsu_over_xcuitest_for_each_scenario() -> None:
    # iOS reuses the same custom-environment machinery but drives the XCUITest backend (BE-0019,
    # generalized to a real device in Unit 1) rather than adb — one `bajutsu run` per scenario.
    spec = render_test_spec(
        ["a.yaml", "b.yaml"], target="showcase-swiftui", config="c.yaml", platform="ios"
    )
    test_cmds = yaml.safe_load(spec)["phases"]["test"]["commands"]
    runs = [c for c in test_cmds if "bajutsu" in c and " run " in c]
    assert len(runs) == 2
    assert all("--backend xcuitest" in c for c in runs)
    assert not any("--backend adb" in c for c in runs)
    assert any("a.yaml" in c for c in runs)
    assert any("b.yaml" in c for c in runs)


def test_ios_test_spec_targets_the_device_farm_device_udid() -> None:
    # A real-device cloud has no `booted` alias; Device Farm exposes the reserved device's UDID as
    # $DEVICEFARM_DEVICE_UDID, which the XCUITest backend validates at run time.
    spec = render_test_spec(["s.yaml"], target="t", config="c.yaml", platform="ios")
    test_cmds = yaml.safe_load(spec)["phases"]["test"]["commands"]
    assert all("$DEVICEFARM_DEVICE_UDID" in c for c in test_cmds)
    assert not any("--udid booted" in c for c in test_cmds)


@pytest.mark.parametrize("platform", ["android", "ios"])
def test_test_spec_passes_a_worker_config_to_every_run(platform: Platform) -> None:
    # The serve fan-out's package names a `devicefarm-host` worker file (BE-0465), so every run takes
    # its device as Device Farm handed it over: booted, with the uploaded app installed.
    spec = render_test_spec(
        ["a.yaml", "b.yaml"],
        target="t",
        config="c.yaml",
        platform=platform,
        worker_config="host worker.yaml",
    )
    runs = yaml.safe_load(spec)["phases"]["test"]["commands"]
    assert len(runs) == 2
    assert all(c.endswith(" --worker-config 'host worker.yaml'") for c in runs)


def test_test_spec_names_no_worker_config_unless_given() -> None:
    # The headless submitter's configs name no `subject.path`, so its runs keep the default worker file.
    spec = render_test_spec(["s.yaml"], target="t", config="c.yaml")
    assert "--worker-config" not in spec


def test_ios_test_spec_probe_is_not_adb() -> None:
    # The visibility probe proves the reserved device is reachable; on iOS there is no adb, so it
    # lists devices through the Xcode toolchain instead.
    spec = render_test_spec(["s.yaml"], target="t", config="c.yaml", platform="ios")
    pre = " ".join(yaml.safe_load(spec)["phases"]["pre_test"]["commands"])
    assert "adb devices" not in pre
    assert "xctrace list devices" in pre


# ---------------------------------------------------------------------------
# render_test_spec — an XCTEST_UI run, whose runner Device Farm re-signs (BE-0465)
# ---------------------------------------------------------------------------


def _xctest_phases() -> dict[str, list[str]]:
    spec = render_test_spec(
        ["bundle/s.yaml"],
        target="t",
        config="bundle/c.yaml",
        platform="ios",
        worker_config="host.worker.yaml",
        xctest_runner="bundle/products/Runner.xctestrun",
    )
    return {name: phase["commands"] for name, phase in yaml.safe_load(spec)["phases"].items()}


def test_xctest_spec_installs_bajutsu_from_the_package_directory_device_farm_unpacked() -> None:
    install = _xctest_phases()["install"]
    copy = next(c for c in install if "-name bajutsu-package" in c)
    assert '"$DEVICEFARM_XCTEST_BUILD_DIRECTORY"' in copy
    assert copy.endswith('cp -R "$PKG" "$HOME/bajutsu-work"')
    assert install[-1].endswith('pip install --python $HOME/bajutsu-venv "$HOME/bajutsu-work"')


def test_xctest_spec_puts_the_re_signed_runner_where_the_config_names_it() -> None:
    pre_test = _xctest_phases()["pre_test"]
    assert (
        'cp "$DEVICEFARM_XCUITESTRUN_FILE" "$HOME/bajutsu-work"/bundle/products/Runner.xctestrun'
        in pre_test
    )
    assert (
        'ditto "$(dirname "$DEVICEFARM_XCUITESTRUN_FILE")/Debug-iphoneos"'
        ' "$HOME/bajutsu-work"/bundle/products/Debug-iphoneos'
    ) in pre_test


def test_xctest_spec_runs_from_the_work_directory_and_keeps_its_runs() -> None:
    phases = _xctest_phases()
    (run,) = phases["test"]
    assert run.startswith('cd "$HOME/bajutsu-work" && $HOME/bajutsu-venv/bin/bajutsu run')
    assert "--scenario bundle/s.yaml" in run
    assert run.endswith('--udid "$DEVICEFARM_DEVICE_UDID" --worker-config host.worker.yaml')
    assert phases["post_test"] == ['cp -r "$HOME/bajutsu-work/runs" "$DEVICEFARM_LOG_DIR"/ || true']


def test_xctest_spec_quotes_a_runner_path_with_shell_metacharacters() -> None:
    spec = render_test_spec(
        ["s.yaml"], target="t", config="c.yaml", platform="ios", xctest_runner="my run/R.xctestrun"
    )
    pre_test = " ".join(yaml.safe_load(spec)["phases"]["pre_test"]["commands"])
    assert "\"$HOME/bajutsu-work\"/'my run/R.xctestrun'" in pre_test


def test_an_xctest_runner_is_refused_off_ios() -> None:
    with pytest.raises(ValueError, match="iOS"):
        render_test_spec(["s.yaml"], target="t", config="c.yaml", xctest_runner="R.xctestrun")


# ---------------------------------------------------------------------------
# render_test_spec — the pre_test extension hook (BE-0432)
# ---------------------------------------------------------------------------


def test_default_pre_test_commands_render_output_identical_to_no_argument() -> None:
    # The hook's default `()` must change nothing: an explicit empty list renders byte-identical to
    # omitting the argument, so every existing caller keeps generating the same spec.
    with_default = render_test_spec(["s.yaml"], target="t", config="c.yaml")
    with_empty = render_test_spec(["s.yaml"], target="t", config="c.yaml", pre_test_commands=())
    assert with_empty == with_default


def test_pre_test_commands_append_verbatim_in_order_after_the_probe() -> None:
    # Caller-supplied setup runs after the visibility probe, in the given order, spliced through
    # unquoted (the caller owns shell safety, as with build_package's extra_texts).
    spec = render_test_spec(
        ["s.yaml"],
        target="t",
        config="c.yaml",
        pre_test_commands=["bash configure-proxy.sh", "echo 'ready to go'"],
    )
    commands = yaml.safe_load(spec)["phases"]["pre_test"]["commands"]
    assert commands == ["adb devices", "bash configure-proxy.sh", "echo 'ready to go'"]


def test_pre_test_commands_rejects_a_bare_string() -> None:
    # `Sequence[str]` matches a bare `str`, which would splice one pre_test command per character and
    # silently skip the caller's setup. Fail loud on the single-command-as-string mistake instead.
    with pytest.raises(TypeError, match="not a single string"):
        render_test_spec(
            ["s.yaml"], target="t", config="c.yaml", pre_test_commands="bash configure-proxy.sh"
        )


# ---------------------------------------------------------------------------
# The Device Farm config (Device Farm pre-installs the app, so the config carries no appPath)
# ---------------------------------------------------------------------------


def test_devicefarm_config_skips_app_install_for_the_pre_installed_app() -> None:
    # Device Farm installs the uploaded APK on the reserved device itself, so the config it uploads
    # must carry no appPath: an appPath makes the adb backend try to `adb install` a file absent from
    # the test package (the "subject.path not found" failure this config avoids). A None app_path is the
    # runner's existing "run against the already-installed app" path — package is enough to launch.
    from bajutsu.common.config import load_config, resolve

    cfg = Path("demos/showcase/devicefarm/showcase.devicefarm.config.yaml")
    eff = resolve(load_config(cfg.read_text(encoding="utf-8")), "showcase-compose")
    assert isinstance(eff.platform_config, AndroidConfig)
    assert eff.platform_config.app_path is None
    assert eff.platform_config.package == "com.bajutsu.showcase.android.compose"
    assert eff.backend == ["android"]


def test_devicefarm_ios_config_targets_a_real_device() -> None:
    # Device Farm installs the uploaded .ipa on the reserved device itself and the XCUITest backend
    # skips simctl bring-up for real devices, so the config must carry no subject.path and must set
    # runsOn.ios.kind: device — a typo in either silently breaks the batch run.
    from bajutsu.common.config import load_config, resolve

    cfg = Path("demos/showcase/devicefarm/showcase.devicefarm.ios.config.yaml")
    eff = resolve(load_config(cfg.read_text(encoding="utf-8")), "showcase-swiftui")
    assert isinstance(eff.platform_config, IosConfig)
    assert eff.platform_config.app_path is None
    assert eff.platform_config.xcuitest is not None
    assert eff.platform_config.xcuitest.device_type == "device"
    assert eff.backend == [
        "ios"
    ]  # the submitter's `--backend xcuitest` is that platform's actuator


# ---------------------------------------------------------------------------
# build_package
# ---------------------------------------------------------------------------


def test_package_bundles_files_and_directories_under_their_arcnames(tmp_path: Path) -> None:
    (tmp_path / "showcase.config.yaml").write_text("targets: {}")
    scenarios = tmp_path / "scenarios"
    scenarios.mkdir()
    (scenarios / "smoke.yaml").write_text("scenarios: []")
    (scenarios / "nested").mkdir()
    (scenarios / "nested" / "deep.yaml").write_text("scenarios: []")
    out = tmp_path / "package.zip"

    build_package(
        [
            (tmp_path / "showcase.config.yaml", "showcase.config.yaml"),
            (scenarios, "scenarios"),
        ],
        out,
    )

    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
    assert "showcase.config.yaml" in names
    assert "scenarios/smoke.yaml" in names
    assert "scenarios/nested/deep.yaml" in names


def test_package_raises_when_a_source_is_missing(tmp_path: Path) -> None:
    with pytest.raises(DeviceFarmError, match="not found"):
        build_package([(tmp_path / "ghost.whl", "ghost.whl")], tmp_path / "p.zip")


def test_package_skips_symlinks_under_a_packaged_directory(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "real.yaml").write_text("scenarios: []")
    # A symlink pointing at the real file must not be zipped (a link could point outside the tree).
    (src / "link.yaml").symlink_to(src / "real.yaml")
    out = tmp_path / "package.zip"

    build_package([(src, "src")], out)

    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
    assert "src/real.yaml" in names
    assert "src/link.yaml" not in names


def test_package_excludes_vcs_and_build_noise_dirs(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "keep.yaml").write_text("scenarios: []")
    # Noise dirs (VCS metadata, build caches, scratch output) must never reach the upload.
    (src / ".git").mkdir()
    (src / ".git" / "config").write_text("[core]")
    (src / "__pycache__").mkdir()
    (src / "__pycache__" / "x.pyc").write_bytes(b"\x00")
    (src / "runs").mkdir()
    (src / "runs" / "leftover.log").write_text("noise")
    out = tmp_path / "package.zip"

    build_package([(src, "src")], out)

    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
    assert "src/keep.yaml" in names
    assert "src/.git/config" not in names
    assert "src/__pycache__/x.pyc" not in names
    assert "src/runs/leftover.log" not in names


def test_package_leaves_out_the_bundled_simulator_runner(tmp_path: Path) -> None:
    # A source checkout's `make runner-bundle` output: an XCTEST_UI package refuses a second .app.
    app = tmp_path / "bajutsu" / "_xcuitest_runner" / "Debug-iphonesimulator" / "Host.app"
    app.mkdir(parents=True)
    (app / "Host").write_bytes(b"\x00")
    (tmp_path / "bajutsu" / "__init__.py").write_text("")
    out = tmp_path / "package.zip"

    build_package([(tmp_path / "bajutsu", "bajutsu")], out)

    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
    assert "bajutsu/__init__.py" in names
    assert not any("_xcuitest_runner" in n for n in names)


def test_package_excludes_credential_files(tmp_path: Path) -> None:
    # When the package root is the Bajutsu checkout, `.env`, `.env.local`, and `.aws/` can carry live
    # API keys that must never reach a shared Device Farm host. The build strips any path component
    # that starts with `.env` or `.aws`.
    src = tmp_path / "src"
    src.mkdir()
    (src / "keep.py").write_text("pass")
    (src / ".env").write_text("ANTHROPIC_API_KEY=sk-live")
    (src / ".env.local").write_text("SECRET=x")
    aws_dir = src / ".aws"
    aws_dir.mkdir()
    (aws_dir / "credentials").write_text("[default]")
    out = tmp_path / "package.zip"

    build_package([(src, ".")], out)

    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
    assert "keep.py" in names
    assert ".env" not in names
    assert ".env.local" not in names
    assert ".aws/credentials" not in names


def test_package_root_arcname_places_contents_at_the_zip_root(tmp_path: Path) -> None:
    # `--package .=.` puts the repo (its real tests/ + pyproject.toml) at the zip root, which
    # Device Farm's APPIUM_PYTHON_TEST_PACKAGE validation requires: the tests/ directory must sit
    # at the root, and `pip install <root>` needs pyproject.toml there too.
    src = tmp_path / "repo"
    src.mkdir()
    (src / "pyproject.toml").write_text("[project]\nname = 'x'")
    (src / "tests").mkdir()
    (src / "tests" / "test_x.py").write_text("def test_x() -> None: ...")
    out = tmp_path / "package.zip"

    build_package([(src, ".")], out)

    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
    assert "pyproject.toml" in names
    assert "tests/test_x.py" in names
    # Nothing is nested under a "./" or "repo/" prefix — contents land directly at the root.
    assert not any(n.startswith(("./", "repo/")) for n in names)


def test_package_writes_synthesized_extra_texts_at_their_arcnames(tmp_path: Path) -> None:
    # Device Farm's APPIUM_PYTHON_TEST_PACKAGE validation requires a root requirements.txt the repo
    # doesn't carry; build_package synthesizes it from `extra_texts` rather than a real file.
    src = tmp_path / "src"
    src.mkdir()
    (src / "keep.yaml").write_text("scenarios: []")
    out = tmp_path / "package.zip"

    build_package([(src, ".")], out, extra_texts={"requirements.txt": "# empty\n"})

    with zipfile.ZipFile(out) as zf:
        assert "requirements.txt" in set(zf.namelist())
        assert zf.read("requirements.txt").decode() == "# empty\n"


def test_package_bytes_do_not_depend_on_the_clock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The archive's sha256 keys a run-set's compat key (BE-0484), so unchanged inputs must hash alike.
    src = tmp_path / "src"
    src.mkdir()
    (src / "keep.yaml").write_text("scenarios: []")
    digests = []
    for i, now in enumerate((1_700_000_000.0, 1_800_000_000.0)):
        monkeypatch.setattr(time, "time", lambda now=now: now)
        out = tmp_path / f"p{i}.zip"
        build_package([(src, ".")], out, extra_texts={"requirements.txt": "# empty\n"})
        digests.append(out.read_bytes())

    assert digests[0] == digests[1]


def test_package_exclude_arcnames_skips_individual_file_entry(tmp_path: Path) -> None:
    # An individual-file source entry whose arcname is in exclude_arcnames must be omitted.
    config = tmp_path / "bajutsu.config.yaml"
    config.write_text("targets: {}")
    out = tmp_path / "p.zip"

    build_package(
        [(config, "bajutsu.config.yaml")],
        out,
        exclude_arcnames={"bajutsu.config.yaml"},
    )

    with zipfile.ZipFile(out) as zf:
        assert "bajutsu.config.yaml" not in zf.namelist()


def test_package_never_zips_the_output_archive_into_itself(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "keep.yaml").write_text("scenarios: []")
    # The output zip commonly lands inside the tree being packaged: `--out` defaults into the
    # repo root that `--package .=.` walks. Zipping the archive into itself reads back its
    # own growing bytes and blows the file up without bound, so it must be skipped.
    out = src / "package.zip"

    build_package([(src, "src")], out)

    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
    assert "src/keep.yaml" in names
    assert "src/package.zip" not in names


# ---------------------------------------------------------------------------
# verdict_from_manifest
# ---------------------------------------------------------------------------


def _write_manifest(run_dir: Path, scenarios: list[tuple[str, bool]]) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "manifest.json").write_text(
        json.dumps(
            {
                "schemaVersion": 4,
                "ok": all(ok for _, ok in scenarios),
                "scenarios": [{"scenario": name, "ok": ok} for name, ok in scenarios],
            }
        )
    )


def test_verdict_is_pass_when_every_scenario_passed(tmp_path: Path) -> None:
    _write_manifest(tmp_path / "runs" / "20260714-100000", [("smoke", True), ("search", True)])
    v = verdict_from_manifest(tmp_path / "runs")
    assert v == Verdict(ok=True, passed=2, total=2, failures=[])


def test_verdict_is_fail_and_names_the_failing_scenario(tmp_path: Path) -> None:
    _write_manifest(tmp_path / "runs" / "20260714-100000", [("smoke", True), ("search", False)])
    v = verdict_from_manifest(tmp_path / "runs")
    assert not v.ok
    assert v.passed == 1
    assert v.total == 2
    assert v.failures == ["search"]


def test_verdict_aggregates_across_multiple_run_manifests(tmp_path: Path) -> None:
    _write_manifest(tmp_path / "runs" / "20260714-100000", [("smoke", True)])
    _write_manifest(tmp_path / "runs" / "20260714-100100", [("search", False)])
    v = verdict_from_manifest(tmp_path / "runs")
    assert not v.ok
    assert v.total == 2
    assert v.failures == ["search"]


def test_verdict_fails_loud_when_no_manifest_was_produced(tmp_path: Path) -> None:
    # No manifest means the run never produced a verdict — that is a failure, not a silent pass.
    (tmp_path / "runs").mkdir()
    v = verdict_from_manifest(tmp_path / "runs")
    assert not v.ok
    assert v.total == 0


def test_verdict_fails_loud_when_a_manifest_is_unreadable(tmp_path: Path) -> None:
    # A corrupted/truncated manifest must count as a failure, not vanish from the tally — otherwise
    # a broken run would silently drop from total/passed and flip the verdict to a false pass.
    run_dir = tmp_path / "runs" / "20260714-100000"
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text('{"scenarios": [')  # truncated, invalid JSON
    v = verdict_from_manifest(tmp_path / "runs")
    assert not v.ok
    assert v.total >= 1
    assert any("manifest.json" in f for f in v.failures)


# ---------------------------------------------------------------------------
# _safe_extract (zip-slip guard on downloaded artifacts)
# ---------------------------------------------------------------------------


def test_safe_extract_extracts_a_benign_artifact(tmp_path: Path) -> None:
    # A well-formed artifact zip extracts normally under `dest`.
    zip_path = tmp_path / "artifact.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("runs/20260714/manifest.json", '{"scenarios": []}')
    dest = tmp_path / "out"
    dest.mkdir()
    with zipfile.ZipFile(zip_path) as zf:
        _safe_extract(zf, dest)
    assert (dest / "runs" / "20260714" / "manifest.json").read_text() == '{"scenarios": []}'


def test_safe_extract_rejects_a_traversal_member(tmp_path: Path) -> None:
    # A crafted `../escape` member must be rejected loud (DeviceFarmError) and never written outside
    # `dest` — a zip-slip attempt from a compromised artifact source must not escape the run dir.
    zip_path = tmp_path / "malicious.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("../escape.txt", "pwned")
    dest = tmp_path / "out"
    dest.mkdir()
    with zipfile.ZipFile(zip_path) as zf, pytest.raises(DeviceFarmError, match="unsafe path"):
        _safe_extract(zf, dest)
    assert not (tmp_path / "escape.txt").exists()


def test_safe_extract_rejects_a_symlink_member(tmp_path: Path) -> None:
    # A symlink member could point outside `dest`; it must be rejected loud (DeviceFarmError) before
    # extraction, mirroring how serve's extract_bundle refuses symlink entries.
    zip_path = tmp_path / "symlink.zip"
    link = zipfile.ZipInfo("runs/link")
    link.external_attr = stat.S_IFLNK << 16
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(link, "/etc/passwd")
    dest = tmp_path / "out"
    dest.mkdir()
    with zipfile.ZipFile(zip_path) as zf, pytest.raises(DeviceFarmError, match="symlink"):
        _safe_extract(zf, dest)


# ---------------------------------------------------------------------------
# _store_artifact (zip vs. plain-file artifacts from list_artifacts)
# ---------------------------------------------------------------------------


def test_store_artifact_extracts_a_zip_artifact(tmp_path: Path) -> None:
    # The CUSTOMER_ARTIFACT is a zip of the runs/ tree; it is extracted so the verdict can read the
    # manifests it holds.
    dest = tmp_path / "out"
    dest.mkdir()
    _store_artifact(
        {"name": "Customer Artifacts", "type": "CUSTOMER_ARTIFACT", "extension": "zip"},
        _zip_bytes({"runs/20260714/manifest.json": '{"scenarios": []}'}),
        dest,
        index=0,
    )
    assert (dest / "runs" / "20260714" / "manifest.json").read_text() == '{"scenarios": []}'


def test_store_artifact_writes_a_non_zip_artifact_as_a_file(tmp_path: Path) -> None:
    # list_artifacts(type="FILE") also returns plain-file logs/screenshots. Feeding one to zipfile
    # raised BadZipFile and aborted the whole collection; a non-zip must be written verbatim instead.
    dest = tmp_path / "out"
    dest.mkdir()
    _store_artifact(
        {"name": "Test spec output", "type": "TESTSPEC_OUTPUT", "extension": "txt"},
        b"adb devices\nemulator-5554\tdevice\n",
        dest,
        index=2,
    )
    written = list((dest / "logs").glob("*.txt"))
    assert len(written) == 1
    assert "adb devices" in written[0].read_text()


def test_store_artifact_neutralizes_separators_in_the_artifact_extension(tmp_path: Path) -> None:
    # `name` and `extension` are untrusted Device Farm fields spliced into one filename; a separator in
    # `extension` must be stripped like one in `name`, so the write can't escape dest/logs/.
    dest = tmp_path / "out"
    dest.mkdir()
    _store_artifact(
        {"name": "log", "type": "DEVICE_LOG", "extension": "../../evil"},
        b"payload",
        dest,
        index=0,
    )
    # Nothing lands outside dest/logs/ — the only file written is under it.
    assert not (tmp_path / "evil").exists()
    written = list((dest / "logs").iterdir())
    assert len(written) == 1
    assert written[0].parent == dest / "logs"
    assert written[0].read_bytes() == b"payload"


def test_store_artifact_names_non_zip_files_uniquely_by_index(tmp_path: Path) -> None:
    # Device Farm artifact names are not unique across a run's jobs; index-prefixing keeps one
    # job's log from overwriting another's.
    dest = tmp_path / "out"
    dest.mkdir()
    artifact = {"name": "Device Log", "type": "DEVICE_LOG", "extension": "log"}
    _store_artifact(artifact, b"job-1", dest, index=0)
    _store_artifact(artifact, b"job-2", dest, index=1)
    written = sorted((dest / "logs").glob("*.log"))
    assert len(written) == 2
    assert {p.read_text() for p in written} == {"job-1", "job-2"}


# ---------------------------------------------------------------------------
# submit_and_collect (fake AWS SDK seam)
# ---------------------------------------------------------------------------


class _FakeClient:
    """An in-memory stand-in for the boto3 `devicefarm` client.

    Records the calls the submitter makes and returns canned responses. Uploads report SUCCEEDED and
    the run reports COMPLETED so the happy path drives straight through; individual tests override
    `run_status`/`upload_status` to exercise the failure branches.
    """

    def __init__(
        self,
        *,
        upload_status: str = "SUCCEEDED",
        run_status: str = "COMPLETED",
        upload_message: str | None = None,
    ) -> None:
        self.upload_status = upload_status
        self.run_status = run_status
        self.upload_message = upload_message
        self.scheduled: dict[str, Any] | None = None
        self.upload_types: list[str] = []
        self._n = 0

    def create_upload(self, *, projectArn: str, name: str, type: str) -> dict[str, Any]:  # noqa: N803 - boto3 kwargs
        self._n += 1
        self.upload_types.append(type)
        return {"upload": {"arn": f"arn:upload/{self._n}/{name}", "url": f"https://s3/{name}"}}

    def get_upload(self, *, arn: str) -> dict[str, Any]:
        upload: dict[str, Any] = {"arn": arn, "status": self.upload_status}
        if self.upload_message is not None:
            upload["message"] = self.upload_message
        return {"upload": upload}

    def schedule_run(self, **kwargs: Any) -> dict[str, Any]:
        self.scheduled = kwargs
        return {"run": {"arn": "arn:run/1"}}

    def get_run(self, *, arn: str) -> dict[str, Any]:
        return {"run": {"arn": arn, "status": self.run_status, "result": "PASSED"}}

    def stop_run(self, *, arn: str) -> dict[str, Any]:
        return {"run": {"arn": arn, "status": "STOPPING"}}

    def list_artifacts(self, *, arn: str, type: str) -> dict[str, Any]:
        return {
            "artifacts": [
                {
                    "name": "Customer Artifacts",
                    "type": "CUSTOMER_ARTIFACT",
                    "extension": "zip",
                    "url": "https://s3/runs.zip",
                }
            ]
        }


class _FakeTransfer:
    """Records uploads; on download returns the artifact bytes.

    By default it returns a CUSTOMER_ARTIFACT runs/ zip carrying the given verdict; pass `payloads`
    to map each url to specific bytes (used to exercise the mixed zip/plain-file collection path).
    """

    def __init__(
        self, *, downloaded_ok: bool = True, payloads: dict[str, bytes] | None = None
    ) -> None:
        self.uploaded: list[str] = []
        self.downloaded_ok = downloaded_ok
        self.payloads = payloads

    def upload(self, url: str, path: Path) -> None:
        self.uploaded.append(url)

    def download(self, url: str) -> bytes:
        if self.payloads is not None:
            return self.payloads[url]
        manifest = json.dumps(
            {
                "schemaVersion": 4,
                "ok": self.downloaded_ok,
                "scenarios": [{"scenario": "smoke", "ok": self.downloaded_ok}],
            }
        )
        return _zip_bytes({"runs/20260714-120000/manifest.json": manifest})


def _submit(
    client: _FakeClient,
    transfer: _FakeTransfer,
    tmp_path: Path,
    *,
    app_upload_type: str = "ANDROID_APP",
    test_type: TestType = "APPIUM_PYTHON",
    device_selection: dict[str, Any] | None = None,
) -> Verdict:
    package = tmp_path / "package.zip"
    package.write_bytes(b"zip")
    spec = tmp_path / "testspec.yml"
    spec.write_text("version: 0.1")
    apk = tmp_path / "app.apk"
    apk.write_bytes(b"apk")
    return submit_and_collect(
        client,
        transfer,
        project_arn="arn:project/1",
        device_pool_arn=None if device_selection is not None else "arn:pool/1",
        device_selection=device_selection,
        app_path=apk,
        package_zip=package,
        spec_yaml=spec,
        dest=tmp_path / "out",
        app_upload_type=app_upload_type,
        test_type=test_type,
        sleep=lambda _: None,
    )


def test_submit_and_collect_uploads_schedules_and_returns_the_manifest_verdict(
    tmp_path: Path,
) -> None:
    client = _FakeClient()
    transfer = _FakeTransfer(downloaded_ok=True)

    verdict = _submit(client, transfer, tmp_path)

    # App APK, test package, and test spec are each uploaded (three presigned PUTs).
    assert len(transfer.uploaded) == 3
    assert client.scheduled is not None
    assert verdict.ok
    assert verdict.passed == 1


# ---------------------------------------------------------------------------
# poll backoff
# ---------------------------------------------------------------------------


def test_poll_backoff_grows_then_caps_at_the_interval_ceiling() -> None:
    # A short upload/run should settle after a small first wait rather than the fixed 30s poll, while
    # a long one still polls no more often than the ceiling: start small, double, cap at the ceiling.
    delays: list[float] = [_POLL_INITIAL_SECONDS]
    for _ in range(7):
        delays.append(_next_poll_delay(delays[-1]))
    assert delays[0] == _POLL_INITIAL_SECONDS
    assert (
        _POLL_INITIAL_SECONDS < _POLL_INTERVAL_SECONDS
    )  # there is room to back off before the cap
    assert delays == sorted(delays)  # monotonically non-decreasing
    assert max(delays) == _POLL_INTERVAL_SECONDS  # never polls faster than the ceiling
    assert delays[-1] == _POLL_INTERVAL_SECONDS  # eventually pinned at the ceiling


class _SlowUploadClient(_FakeClient):
    """Reports IN_PROGRESS for the first `pending` polls, then SUCCEEDED."""

    def __init__(self, *, pending: int) -> None:
        super().__init__()
        self._pending = pending
        self._polls = 0

    def get_upload(self, *, arn: str) -> dict[str, Any]:
        self._polls += 1
        status = "IN_PROGRESS" if self._polls <= self._pending else "SUCCEEDED"
        return {"upload": {"arn": arn, "status": status}}


def test_upload_poll_starts_with_the_short_initial_wait(tmp_path: Path) -> None:
    # An upload that finishes on the second poll must have waited only the short initial backoff for
    # the first poll — not the fixed 30s ceiling, which is the whole point of backing off.
    waits: list[float] = []
    apk = tmp_path / "app.apk"
    apk.write_bytes(b"apk")
    upload(
        _SlowUploadClient(pending=1),
        _FakeTransfer(),
        project_arn="arn:project/1",
        name="app",
        upload_type="ANDROID_APP",
        path=apk,
        sleep=waits.append,
    )
    assert waits == [_POLL_INITIAL_SECONDS]  # one poll waited, at the short initial interval


def test_wait_run_still_raises_at_the_hard_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    # Backing off must not weaken the 150-minute hard cap. A run that never COMPLETEs still raises
    # once the deadline passes; the fake clock advances by each backed-off sleep so no real waiting.
    clock = {"t": 0.0}
    monkeypatch.setattr(time, "monotonic", lambda: clock["t"])

    def advance(seconds: float) -> None:
        clock["t"] += seconds

    with pytest.raises(DeviceFarmError, match="150-minute cap"):
        _wait_run(_FakeClient(run_status="RUNNING"), "arn:run/1", sleep=advance)


def test_device_selection_for_pins_the_platform_and_a_single_device() -> None:
    # BE-0336's serve fan-out reserves exactly one shared-pool device per run through
    # deviceSelectionConfiguration (devicePoolArn would run on *every* pool device). The Bajutsu-side
    # budget K governs how many such runs are in flight; each run itself takes one device.
    selection = device_selection_for("ios")
    assert selection["maxDevices"] == 1
    assert selection["filters"] == [
        {"attribute": "PLATFORM", "operator": "EQUALS", "values": ["IOS"]}
    ]
    assert device_selection_for("android")["filters"][0]["values"] == ["ANDROID"]


def test_submit_and_collect_schedules_with_device_selection_not_a_pool(tmp_path: Path) -> None:
    # The serve fan-out path passes deviceSelectionConfiguration + maxDevices:1 instead of a static
    # devicePoolArn (the two are mutually exclusive in ScheduleRun). Assert the run is scheduled with
    # the selection and no pool, so one run reserves one device from the shared platform pool
    # (BE-0336).
    client = _FakeClient()
    transfer = _FakeTransfer(downloaded_ok=True)
    package = tmp_path / "package.zip"
    package.write_bytes(b"zip")
    spec = tmp_path / "testspec.yml"
    spec.write_text("version: 0.1")
    apk = tmp_path / "app.apk"
    apk.write_bytes(b"apk")

    submit_and_collect(
        client,
        transfer,
        project_arn="arn:project/1",
        device_selection=device_selection_for("android"),
        app_path=apk,
        package_zip=package,
        spec_yaml=spec,
        dest=tmp_path / "out",
        sleep=lambda _: None,
    )

    assert client.scheduled is not None
    assert client.scheduled["deviceSelectionConfiguration"] == device_selection_for("android")
    assert "devicePoolArn" not in client.scheduled


def test_submit_and_collect_requires_exactly_one_of_pool_or_selection(tmp_path: Path) -> None:
    # devicePoolArn and deviceSelectionConfiguration are exclusive in ScheduleRun; passing both or
    # neither is a caller bug that must fail loud rather than schedule an ambiguous or empty run.
    client = _FakeClient()
    transfer = _FakeTransfer()
    package = tmp_path / "package.zip"
    package.write_bytes(b"zip")
    spec = tmp_path / "testspec.yml"
    spec.write_text("version: 0.1")
    apk = tmp_path / "app.apk"
    apk.write_bytes(b"apk")
    kwargs: dict[str, Any] = {
        "project_arn": "arn:project/1",
        "app_path": apk,
        "package_zip": package,
        "spec_yaml": spec,
        "dest": tmp_path / "out",
        "sleep": lambda _: None,
    }
    with pytest.raises(DeviceFarmError, match="exactly one"):
        submit_and_collect(client, transfer, **kwargs)
    with pytest.raises(DeviceFarmError, match="exactly one"):
        submit_and_collect(
            client,
            transfer,
            device_pool_arn="arn:pool/1",
            device_selection=device_selection_for("android"),
            **kwargs,
        )


def test_schedule_run_requires_exactly_one_of_pool_or_selection() -> None:
    # Scheduled on uploads another job made (BE-0484), the run never passes `submit_and_collect`'s
    # own check, so `schedule_run` refuses the same caller bug before any call to Device Farm.
    client = _FakeClient()
    arns: dict[str, Any] = {"app_arn": "arn:a", "package_arn": "arn:p", "spec_arn": "arn:s"}
    with pytest.raises(DeviceFarmError, match="exactly one"):
        schedule_run(client, project_arn="arn:project/1", **arns)
    with pytest.raises(DeviceFarmError, match="exactly one"):
        schedule_run(
            client,
            project_arn="arn:project/1",
            device_pool_arn="arn:pool/1",
            device_selection=device_selection_for("android"),
            **arns,
        )
    assert client.scheduled is None


def test_submit_and_collect_uploads_the_android_app_type_by_default(tmp_path: Path) -> None:
    # The app is uploaded first; its type defaults to the Android APK type when unspecified.
    client = _FakeClient()
    _submit(client, _FakeTransfer(), tmp_path)
    assert client.upload_types[0] == "ANDROID_APP"


def test_submit_and_collect_uploads_the_ios_app_type_when_requested(tmp_path: Path) -> None:
    # An iOS submission uploads the app as an .ipa; Device Farm rejects an ANDROID_APP .ipa, so the
    # app upload type must switch with the platform.
    client = _FakeClient()
    _submit(client, _FakeTransfer(), tmp_path, app_upload_type="IOS_APP")
    assert client.upload_types[0] == "IOS_APP"


def test_submit_and_collect_runs_an_appium_python_test_by_default(tmp_path: Path) -> None:
    client = _FakeClient()
    _submit(client, _FakeTransfer(), tmp_path)
    assert client.upload_types[1:] == ["APPIUM_PYTHON_TEST_PACKAGE", "APPIUM_PYTHON_TEST_SPEC"]
    assert client.scheduled is not None
    assert client.scheduled["test"]["type"] == "APPIUM_PYTHON"


def test_submit_and_collect_runs_an_xctest_ui_test_when_requested(tmp_path: Path) -> None:
    # An XCTEST_UI run is the one whose test package Device Farm re-signs for the reserved iPhone.
    client = _FakeClient()
    _submit(
        client,
        _FakeTransfer(),
        tmp_path,
        app_upload_type="IOS_APP",
        test_type="XCTEST_UI",
        device_selection=device_selection_for("ios"),
    )
    assert client.upload_types == ["IOS_APP", "XCTEST_UI_TEST_PACKAGE", "XCTEST_UI_TEST_SPEC"]
    assert client.scheduled is not None
    assert client.scheduled["test"] == {
        "type": "XCTEST_UI",
        "testPackageArn": "arn:upload/2/package.zip",
        "testSpecArn": "arn:upload/3/testspec.yml",
    }


def test_submit_and_collect_reports_bajutsus_verdict_not_device_farms(tmp_path: Path) -> None:
    # Device Farm's own run.result is PASSED, but Bajutsu's manifest says the scenario failed.
    # The submitter must surface Bajutsu's verdict.
    client = _FakeClient(run_status="COMPLETED")
    transfer = _FakeTransfer(downloaded_ok=False)

    verdict = _submit(client, transfer, tmp_path)

    assert not verdict.ok
    assert verdict.failures == ["smoke"]


def test_submit_and_collect_handles_mixed_zip_and_log_artifacts(tmp_path: Path) -> None:
    # A real run returns the CUSTOMER_ARTIFACT zip plus plain-file logs (e.g. the pre_test
    # `adb devices` output). The zip yields the verdict; the logs are kept for diagnostics and must
    # not abort collection by being fed to zipfile (which raised BadZipFile).
    manifest = json.dumps({"scenarios": [{"scenario": "smoke", "ok": True}]})
    payloads = {
        "https://s3/runs.zip": _zip_bytes({"runs/r1/manifest.json": manifest}),
        "https://s3/spec.txt": b"adb devices\nemulator-5554\tdevice\n",
    }

    class _MixedClient(_FakeClient):
        def list_artifacts(self, *, arn: str, type: str) -> dict[str, Any]:
            return {
                "artifacts": [
                    {
                        "name": "Customer Artifacts",
                        "type": "CUSTOMER_ARTIFACT",
                        "extension": "zip",
                        "url": "https://s3/runs.zip",
                    },
                    {
                        "name": "Test spec output",
                        "type": "TESTSPEC_OUTPUT",
                        "extension": "txt",
                        "url": "https://s3/spec.txt",
                    },
                ]
            }

    verdict = _submit(_MixedClient(), _FakeTransfer(payloads=payloads), tmp_path)

    assert verdict.ok
    out = tmp_path / "out"
    assert list(out.rglob("manifest.json"))
    spec_logs = list((out / "logs").glob("*.txt"))
    assert len(spec_logs) == 1
    assert "adb devices" in spec_logs[0].read_text()


def test_submit_and_collect_fails_loud_on_a_failed_upload(tmp_path: Path) -> None:
    client = _FakeClient(upload_status="FAILED")
    transfer = _FakeTransfer()
    with pytest.raises(DeviceFarmError, match="upload"):
        _submit(client, transfer, tmp_path)


def test_failed_upload_surfaces_device_farms_reason(tmp_path: Path) -> None:
    # Device Farm records *why* an upload failed in the upload's message/metadata; the error must
    # carry it so the operator isn't left guessing at an opaque, remote validation failure.
    client = _FakeClient(upload_status="FAILED", upload_message="invalid test package structure")
    transfer = _FakeTransfer()
    with pytest.raises(DeviceFarmError, match="invalid test package structure"):
        _submit(client, transfer, tmp_path)


# ---------------------------------------------------------------------------
# main (argv parsing — --package-only build path)
# ---------------------------------------------------------------------------


def test_main_package_only_builds_from_source_arcname_entries(tmp_path: Path) -> None:
    # `--package-only` walks the whole argv path: parse `--package SRC=ARCNAME`, split on `=`, and
    # build the zip — no AWS credentials needed. Regression guard for the `--package` type: an entry
    # must arrive as a str so `raw.partition("=")` works (parsing it as a Path would crash here).
    config = tmp_path / "showcase.config.yaml"
    config.write_text("targets: {}")
    scenarios = tmp_path / "scenarios"
    scenarios.mkdir()
    (scenarios / "smoke.yaml").write_text("scenarios: []")
    out = tmp_path / "package.zip"

    exit_code = main(
        [
            "--scenario",
            "scenarios/smoke.yaml",
            "--target",
            "showcase-compose",
            "--config",
            "showcase.config.yaml",
            "--app-apk",
            str(tmp_path / "app.apk"),
            "--package",
            f"{config}=showcase.config.yaml",
            "--package",
            f"{scenarios}=scenarios",
            "--out",
            str(out),
            "--package-only",
        ]
    )

    assert exit_code == 0
    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
    assert "showcase.config.yaml" in names
    assert "scenarios/smoke.yaml" in names
    # A root requirements.txt is synthesized so the package clears Device Farm's validation.
    assert "requirements.txt" in names


def test_main_package_only_renders_an_ios_spec_via_platform_and_app_alias(tmp_path: Path) -> None:
    # `--platform ios` renders an XCUITest spec, and `--app` is the platform-neutral alias for
    # `--app-apk` (the app is an .ipa on iOS, not an APK).
    config = tmp_path / "c.yaml"
    config.write_text(_IOS_TARGET.format(kind="device"))
    out = tmp_path / "package.zip"

    exit_code = main(
        [
            "--scenario",
            "scenarios/smoke.yaml",
            "--target",
            "showcase-swiftui",
            "--config",
            "c.yaml",
            "--app",
            str(tmp_path / "app.ipa"),
            "--package",
            f"{config}=c.yaml",
            "--out",
            str(out),
            "--platform",
            "ios",
            "--package-only",
        ]
    )

    assert exit_code == 0
    spec = (out.parent / "testspec.yml").read_text(encoding="utf-8")
    assert "--backend xcuitest" in spec
    assert "$DEVICEFARM_DEVICE_UDID" in spec


def test_main_still_accepts_the_legacy_app_apk_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `--app-apk` is the pre-iOS spelling that `.github/workflows/devicefarm.yml` still invokes; the
    # `--app` rename keeps it as an alias. Drive the submit path (not --package-only) so a regression
    # that dropped the alias would surface as argparse rejecting a required arg here, and assert the
    # path it resolves to is forwarded to the upload. The AWS SDK seam is faked (the only mock point).
    import scripts.devicefarm_submit as mod

    config = tmp_path / "c.yaml"
    config.write_text("targets: {}")
    apk = tmp_path / "app.apk"
    apk.write_bytes(b"apk")
    captured: dict[str, Any] = {}

    def _fake_submit(*_args: Any, app_path: Path, app_upload_type: str, **_kwargs: Any) -> Verdict:
        captured["app_path"] = app_path
        captured["app_upload_type"] = app_upload_type
        return Verdict(ok=True, passed=1, total=1)

    # `_devicefarm_client`/`HttpTransfer` are called only to build args for the faked
    # submit_and_collect; `object` is a callable that yields a throwaway instance, so it stands in.
    monkeypatch.setattr(mod, "submit_and_collect", _fake_submit)
    monkeypatch.setattr(mod, "_devicefarm_client", object)
    monkeypatch.setattr(mod, "HttpTransfer", object)

    exit_code = main(
        [
            "--scenario",
            "scenarios/smoke.yaml",
            "--target",
            "showcase-compose",
            "--config",
            "c.yaml",
            "--app-apk",
            str(apk),
            "--package",
            f"{config}=c.yaml",
            "--out",
            str(tmp_path / "package.zip"),
            "--project-arn",
            "arn:project/1",
            "--device-pool-arn",
            "arn:pool/1",
            "--dest",
            str(tmp_path / "out"),
        ]
    )

    assert exit_code == 0
    assert captured["app_path"] == apk
    # The default platform (android) must thread through to the Android app upload type end to end.
    assert captured["app_upload_type"] == "ANDROID_APP"


# --- a reproducible package (BE-0530) -------------------------------------------------------


def _tree(root: Path) -> None:
    (root / "scenarios").mkdir(parents=True)
    (root / "scenarios" / "b.yaml").write_text("b", encoding="utf-8")
    (root / "scenarios" / "a.yaml").write_text("a", encoding="utf-8")
    (root / "tool.sh").write_text("#!/bin/sh\n", encoding="utf-8")


def test_build_package_writes_identical_bytes_whatever_the_files_times_and_modes(
    tmp_path: Path,
) -> None:
    first, second = tmp_path / "one", tmp_path / "two"
    _tree(first)
    _tree(second)
    for path in (p for p in second.rglob("*") if p.is_file()):
        os.utime(path, (1_900_000_000, 1_900_000_000))
        path.chmod(0o600)
    (first / "tool.sh").chmod(0o755)
    (second / "tool.sh").chmod(0o700)

    one = build_package([(first, ".")], tmp_path / "one.zip", extra_texts={"cfg.yaml": "x"})
    two = build_package([(second, ".")], tmp_path / "two.zip", extra_texts={"cfg.yaml": "x"})

    assert one.read_bytes() == two.read_bytes()


def test_build_package_pins_each_entrys_metadata_and_sorts_them(tmp_path: Path) -> None:
    _tree(tmp_path / "src")
    (tmp_path / "src" / "tool.sh").chmod(0o755)
    out = build_package(
        [(tmp_path / "src", ".")], tmp_path / "out.zip", extra_texts={"bajutsu.config.yaml": "x"}
    )

    with zipfile.ZipFile(out) as zf:
        infos = zf.infolist()
    assert [i.filename for i in infos] == [
        "bajutsu.config.yaml",
        "scenarios/a.yaml",
        "scenarios/b.yaml",
        "tool.sh",
    ]
    modes = {i.filename: stat.S_IMODE(i.external_attr >> 16) for i in infos}
    assert modes == {
        "bajutsu.config.yaml": 0o644,
        "scenarios/a.yaml": 0o644,
        "scenarios/b.yaml": 0o644,
        "tool.sh": 0o755,
    }
    for info in infos:
        assert info.date_time == (1980, 1, 1, 0, 0, 0)
        assert info.extra == b""
        assert info.compress_type == zipfile.ZIP_DEFLATED


def test_build_package_never_zips_an_earlier_archive_it_left_in_the_source(tmp_path: Path) -> None:
    # The walk now runs before the archive opens, so only an archive from an earlier build sits in
    # the tree; it must stay out, or every rebuild would nest the previous one.
    _tree(tmp_path / "src")
    out = tmp_path / "src" / "out.zip"
    first = build_package([(tmp_path / "src", ".")], out).read_bytes()
    second = build_package([(tmp_path / "src", ".")], out).read_bytes()
    assert first == second
    with zipfile.ZipFile(out) as zf:
        assert "out.zip" not in zf.namelist()


# ---------------------------------------------------------------------------
# A Simulator route on Device Farm (BE-0557)
# ---------------------------------------------------------------------------


def test_a_simulator_spec_names_the_test_host_device_farm_runs_simulators_on() -> None:
    spec = yaml.safe_load(
        render_test_spec(
            ["s.yaml"], target="t", config="c.yaml", platform="ios", ios_kind="simulator"
        )
    )
    assert spec["ios_test_host"] == "macos_tahoe"
    assert spec["phases"]["pre_test"]["commands"][0] == "xcrun simctl list devices booted"


def test_a_device_spec_lets_device_farm_pick_the_test_host_for_its_ios_version() -> None:
    # The legacy fallback an omitted key selects is unavailable on iOS 26 and later (#2740).
    spec = yaml.safe_load(render_test_spec(["s.yaml"], target="t", config="c.yaml", platform="ios"))
    assert spec["ios_test_host"] == "default"
    assert spec["phases"]["pre_test"]["commands"][0] == "xcrun xctrace list devices"


def test_an_android_spec_names_no_ios_test_host() -> None:
    spec = yaml.safe_load(render_test_spec(["s.yaml"], target="t", config="c.yaml"))
    assert "ios_test_host" not in spec


def test_a_simulator_xctest_spec_copies_the_simulator_products() -> None:
    spec = render_test_spec(
        ["s.yaml"],
        target="t",
        config="c.yaml",
        platform="ios",
        xctest_runner="products/Runner.xctestrun",
        ios_kind="simulator",
    )
    pre_test = yaml.safe_load(spec)["phases"]["pre_test"]["commands"]
    assert (
        'ditto "$(dirname "$DEVICEFARM_XCUITESTRUN_FILE")/Debug-iphonesimulator"'
        ' "$HOME/bajutsu-work"/products/Debug-iphonesimulator'
    ) in pre_test


def test_a_simulator_kind_applies_to_ios_alone() -> None:
    with pytest.raises(ValueError, match="iOS alone"):
        render_test_spec(["s.yaml"], target="t", config="c.yaml", ios_kind="simulator")


def test_a_device_type_narrows_the_selection_beside_the_platform() -> None:
    filters = device_selection_for("ios", device_type="VIRTUAL")["filters"]
    assert {"attribute": "DEVICE_TYPE", "operator": "EQUALS", "values": ["VIRTUAL"]} in filters
    assert filters[0]["attribute"] == "PLATFORM"
    assert len(device_selection_for("ios")["filters"]) == 1


class _Pools:
    """A device-pool reader holding one pool's rules and each device's type."""

    def __init__(self, rules: list[dict[str, str]], devices: dict[str, str] | None = None) -> None:
        self.rules = rules
        self.devices = devices or {}
        self.read: list[str] = []

    def get_device_pool(self, *, arn: str) -> dict[str, Any]:
        return {"devicePool": {"arn": arn, "rules": self.rules}}

    def get_device(self, *, arn: str) -> dict[str, Any]:
        self.read.append(arn)
        return {"device": {"arn": arn, "type": self.devices[arn]}}


def test_a_pool_type_rule_decides_the_pools_device_type() -> None:
    pools = _Pools([{"attribute": "DEVICE_TYPE", "operator": "EQUALS", "value": '"VIRTUAL"'}])
    assert pool_device_type(pools, "pool") == "VIRTUAL"


def test_a_pool_of_listed_devices_is_read_device_by_device() -> None:
    pools = _Pools(
        [{"attribute": "ARN", "operator": "IN", "value": '["d1", "d2"]'}],
        {"d1": "PHYSICAL", "d2": "PHYSICAL"},
    )
    assert pool_device_type(pools, "pool") == "PHYSICAL"
    assert pools.read == ["d1", "d2"]


def test_a_pool_that_names_no_type_is_undecided() -> None:
    pools = _Pools([{"attribute": "PLATFORM", "operator": "EQUALS", "value": '"IOS"'}])
    assert pool_device_type(pools, "pool") is None
    check_pool_kind(pools, "pool", "simulator")  # an undecided pool is let through


def test_a_pool_of_the_other_device_type_is_refused() -> None:
    pools = _Pools([{"attribute": "DEVICE_TYPE", "operator": "EQUALS", "value": '"PHYSICAL"'}])
    with pytest.raises(DeviceFarmError, match=r"runsOn\.ios\.kind is 'simulator'"):
        check_pool_kind(pools, "pool", "simulator")
    check_pool_kind(pools, "pool", "device")


_IOS_TARGET = (
    "targets:\n  showcase-swiftui:\n    platform: ios\n    subject: {{ id: com.example }}\n"
    "    runsOn: {{ ios: {{ kind: {kind} }} }}\n"
)


def _ios_argv(tmp_path: Path, kind: str, *extra: str) -> list[str]:
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "c.yaml").write_text(_IOS_TARGET.format(kind=kind))
    return [
        "--scenario",
        "s.yaml",
        "--target",
        "showcase-swiftui",
        "--config",
        "c.yaml",
        "--app",
        str(tmp_path / "app.ipa"),
        "--package",
        f"{bundle}=.",
        "--out",
        str(tmp_path / "package.zip"),
        "--platform",
        "ios",
        *extra,
    ]


def test_main_renders_a_simulator_spec_for_a_simulator_target(tmp_path: Path) -> None:
    assert main(_ios_argv(tmp_path, "simulator", "--package-only")) == 0
    spec = yaml.safe_load((tmp_path / "testspec.yml").read_text(encoding="utf-8"))
    assert spec["ios_test_host"] == "macos_tahoe"


def test_main_refuses_a_pool_of_the_other_device_type_before_any_upload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import scripts.devicefarm_submit as mod

    pools = _Pools([{"attribute": "DEVICE_TYPE", "operator": "EQUALS", "value": '"PHYSICAL"'}])
    monkeypatch.setattr(mod, "_devicefarm_client", lambda: pools)
    monkeypatch.setattr(mod, "submit_and_collect", pytest.fail)
    argv = _ios_argv(tmp_path, "simulator", "--project-arn", "p", "--device-pool-arn", "pool")
    with pytest.raises(DeviceFarmError, match="reserves PHYSICAL devices"):
        main(argv)


def test_main_refuses_an_ios_config_outside_the_package(tmp_path: Path) -> None:
    argv = _ios_argv(tmp_path, "device", "--package-only")
    argv[argv.index("c.yaml")] = "elsewhere.yaml"
    with pytest.raises(SystemExit):
        main(argv)


def test_main_refuses_a_target_that_may_run_on_either_kind(tmp_path: Path) -> None:
    with pytest.raises(DeviceFarmError, match="one kind"):
        main(_ios_argv(tmp_path, "any", "--package-only"))


@pytest.mark.parametrize(
    ("layout", "arcname"),
    [
        ({"c.yaml": "c.yaml"}, "c.yaml"),
        ({"pkg": "sub"}, "sub/c.yaml"),
        ({"pkg": "."}, "c.yaml"),
    ],
    ids=["exact-file", "nested-dir", "root-dir"],
)
def test_local_path_resolves_a_packaged_config(
    tmp_path: Path, layout: dict[str, str], arcname: str
) -> None:
    import scripts.devicefarm_submit as mod

    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "c.yaml").write_text("x")
    (tmp_path / "c.yaml").write_text("x")
    entries = [(tmp_path / src, arc) for src, arc in layout.items()]
    found = mod._local_path(entries, arcname)
    assert found is not None
    assert found.read_text() == "x"


def test_local_path_takes_the_later_entry_at_a_shared_arcname(tmp_path: Path) -> None:
    import scripts.devicefarm_submit as mod

    (tmp_path / "c.yaml").write_text("root")
    (tmp_path / "override.yaml").write_text("override")
    entries = [(tmp_path, "."), (tmp_path / "override.yaml", "c.yaml")]
    found = mod._local_path(entries, "c.yaml")
    assert found is not None
    assert found.read_text() == "override"


def test_local_path_is_none_outside_every_entry(tmp_path: Path) -> None:
    import scripts.devicefarm_submit as mod

    (tmp_path / "c.yaml").write_text("x")
    assert mod._local_path([(tmp_path, "sub")], "other/c.yaml") is None
