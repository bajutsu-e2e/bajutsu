"""Suite-wide hooks and fixtures: process-global state resets and host-independence gates.

Shared fakes and helpers live in `tests/_fakes/`; serve-only fixtures in `tests/serve/conftest.py`.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType

import pytest
from _fakes.clock import VirtualClock
from _fakes.touch_monitor import stub_touch_monitor

from bajutsu.common.analytics import ledger as usage_ledger
from bajutsu.common.evidence.sink import RunArtifactWriter


@pytest.hookimpl(tryfirst=True)
def pytest_xdist_make_scheduler(config: pytest.Config, log: object) -> object:
    """Hand idle xdist workers queued tests from busy ones instead of fixed up-front batches.

    The suite mixes a few multi-second tests (subprocess wrappers, bounded-retry waits) with
    thousands of millisecond ones, so xdist's default `load` leaves workers idle behind a straggler.
    Chosen here rather than via `--dist worksteal` in `addopts`, which `-n0` does not override. An
    explicit `--dist` on the command line (or any mode other than the coerced `load`) still wins:
    this hook is `firstresult`, so returning `None` falls through to xdist's own scheduler choice.
    """
    if config.option.dist != "load" or any(
        arg.startswith("--dist") for arg in config.invocation_params.args
    ):
        return None
    from xdist.scheduler import WorkStealingScheduling  # type: ignore[import-untyped]

    return WorkStealingScheduling(config, log)


@pytest.fixture(autouse=True)
def _no_real_touch_monitor(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep every environment test from spawning a real `log stream`."""
    stub_touch_monitor(request.node, monkeypatch)


def pytest_configure(config: pytest.Config) -> None:
    # When pytest runs inside a subprocess whose stdout pipe is in O_NONBLOCK mode (e.g. through
    # Claude Code's Bash tool, which captures output via non-blocking reads), pytest-cov's terminal
    # summary write throws BlockingIOError (EAGAIN / errno 35 on macOS) if the ~194 KB coverage
    # report overflows the ~64 KB pipe buffer. Only reset to blocking when O_NONBLOCK is actually
    # set — interactive terminals and normal CI runs are already blocking and are unaffected.
    try:
        import fcntl

        for stream in (sys.stdout, sys.stderr):
            try:
                fd = stream.fileno()
                flags = fcntl.fcntl(fd, fcntl.F_GETFL)
                if flags & os.O_NONBLOCK:
                    fcntl.fcntl(fd, fcntl.F_SETFL, flags & ~os.O_NONBLOCK)
            except (OSError, AttributeError):  # fileno() raises AttributeError on non-real streams
                pass
    except ImportError:  # fcntl is Unix-only; Windows is unaffected
        pass


@pytest.fixture(autouse=True)
def _reset_usage_ledger() -> Iterator[None]:
    """Detach the process-global usage ledger and attribution around every test (BE-0196).

    A CLI-command test installs the ledger and binds attribution via module globals that outlive
    the test; resetting on both sides keeps that state from leaking between tests in a worker.
    """
    usage_ledger.reset()
    yield
    usage_ledger.reset()


@pytest.fixture(autouse=True)
def _reset_oplog_context() -> Iterator[None]:
    """Clear the oplog correlation bindings around every test.

    `bind_actor` / `bind_request` bind without scoping, which is sound for a server that gives each
    request its own context but not for a test that calls them on the worker's own context.
    """
    from bajutsu.serve.oplog import _shared

    for _name, var in _shared._CONTEXT_KEYS:
        var.set(None)
    yield
    for _name, var in _shared._CONTEXT_KEYS:
        var.set(None)


@pytest.fixture(autouse=True)
def _reset_command_gate() -> Iterator[None]:
    """Drop the process-wide command gate a CLI-command test installed (BE-0492).

    `run` / `record` / `crawl` install the gate in a module global that outlives the test, so a
    later test in the same worker would otherwise inherit another test's policy.
    """
    from bajutsu.common.capability import command_gate

    command_gate._installed.clear()
    yield
    command_gate._installed.clear()


@pytest.fixture(autouse=True)
def _fresh_clone_resident_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin the Android resident read channel to a fresh clone's state for every test (BE-0245).

    `AndroidEnvironment.start` picks the read channel from ambient machine state — the
    `BAJUTSU_ADB_RESIDENT` override and whether `make -C BajutsuAndroidUIAutomatorServer build` left
    the server APKs on disk — so in a checkout that has built them it constructs a real
    `ResidentServer`, which pushes two `adb install` commands through the test's injected `run` and
    spawns a real background `adb instrument`. A unit test would then measure the machine rather than
    the code: the BE-0236 install-skip assertion saw the resident server's install and failed locally
    while CI, which never builds the APKs, stayed green. The four tests that cover the gate itself
    set both signals explicitly, so their own monkeypatching still wins.
    """
    import bajutsu.common.backend_cli.adb_resident as adb_resident

    built = adb_resident.server_apks_built
    monkeypatch.delenv("BAJUTSU_ADB_RESIDENT", raising=False)
    # A developer's own Redis URL would switch every queue-backed state to the Redis log bus, which
    # needs the redis package the gate does not install (BE-0449).
    monkeypatch.delenv("BAJUTSU_REDIS_URL", raising=False)
    # The two A/B read switches (BE-0537) change the request path, so an operator who exported one to
    # take a baseline would turn every exact-path assertion red. The tests that cover a switch set it.
    monkeypatch.delenv("BAJUTSU_ADB_TREE_READ", raising=False)
    monkeypatch.delenv("BAJUTSU_ADB_IDLE_WAIT", raising=False)
    # Only the gate's ambient, argument-less call is answered "not built"; an explicit-path call (the
    # function's own test) keeps the real logic, since the paths it asks about are its own fixtures.
    # Positional and keyword paths both forward, so naming them cannot silently land in the stub.
    monkeypatch.setattr(
        adb_resident,
        "server_apks_built",
        lambda *paths, **named: built(*paths, **named) if paths or named else False,
    )


@pytest.fixture(autouse=True)
def _fresh_checkout_bundled_runner_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin the xcuitest bundled-runner freshness check to "no BajutsuKit source" for every test.

    `ensure_bundled_runner_fresh` checks real
    ambient state — whether this checkout ships `BajutsuKit/` — before falling back to the
    wheel-bundled runner. On a machine that has it (this repo's own checkout, unlike an installed
    wheel), an unrelated test exercising the bundled tier would have it shell out to a real `make
    runner-bundle` (an `xcodebuild` invocation) instead of raising cleanly — the same ambient-state
    trap BE-0245 hit for the Android resident server (see `_fresh_clone_resident_gate` above).

    Only the ambient, argument-less call (what `ensure_bundled_runner_fresh` makes) is answered
    "absent"; an explicit-`root` call — `test_xcuitest_bundled_runner.py`'s own tests of
    `runner_source_present` itself — forwards to the real function, since the path it asks about is
    its own fixture, not this machine's checkout.
    """
    import bajutsu.common.platform_lifecycle.environments._bundled_runner as bundled_runner

    real = bundled_runner.runner_source_present
    monkeypatch.setattr(
        bundled_runner,
        "runner_source_present",
        lambda *a, **kw: real(*a, **kw) if a or kw else False,
    )


@pytest.fixture(autouse=True)
def _no_ambient_toolchain(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep a run from probing this machine's Xcode unless a test injects its own facts.

    `run_all` reads the real toolchain by default, so a test driving an `xcuitest` actuator would
    otherwise pass or fail by the Xcode the developer happens to have installed.
    """
    monkeypatch.setattr("bajutsu.common.runner.pipeline.current_toolchain_facts", lambda: None)
    monkeypatch.setattr("bajutsu.cli.commands.doctor.current_toolchain_facts", lambda: None)
    # `doctor` also names AVDs from the developer's SDK; no emulator keeps its output host-independent.
    monkeypatch.setattr(
        "bajutsu.cli.commands.doctor._locate_emulator", lambda: (None, Path("/nonexistent"))
    )


@pytest.fixture
def virtual_time(monkeypatch: pytest.MonkeyPatch) -> Callable[..., VirtualClock]:
    """Put the named modules' `time` on one virtual clock, for a test that waits a timeout out.

    Opt-in and per module, never autouse: the wait still polls to its full deadline, tick for tick,
    but a condition that needs real time to come true (a thread, a subprocess) would now time out
    at once. Use it where the outcome under test *is* the timeout, and nowhere a real wait is
    being measured.
    """

    def install(*modules: ModuleType) -> VirtualClock:
        clock = VirtualClock()
        for module in modules:
            monkeypatch.setattr(module, "time", clock)
        return clock

    return install


@pytest.fixture
def virtual_deadlines(virtual_time: Callable[..., VirtualClock]) -> VirtualClock:
    """`virtual_time` for `base.deadline_ticks`: the fake backend's readiness wait, which no screen
    ever satisfies, and every other condition wait built on it."""
    from bajutsu.common.drivers.base import _functions

    return virtual_time(_functions)


@pytest.fixture(autouse=True)
def _no_instance_metadata_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep botocore's credential chain off the network.

    A test that builds a real S3 client with no credentials in the environment otherwise falls
    through to the EC2 instance-metadata endpoint: two connects to 169.254.169.254 that answer in
    microseconds or time out after a second each, depending on the network the gate runs on.
    """
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")


# Enable the pytester fixture (BE-0334 recovery-plugin tests) and load the on-device conformance
# crash-recovery plugin (inert for any test not marked `backend_crash_recovery`) and the on-device
# evidence-capture plugin (inert for any test whose module never calls `ondevice_evidence.capture`).
# `_fakes.db_engines` disposes database engines after every test, not only the serve ones: CLI tests
# outside `tests/serve/` connect engines too (issue #2870).
pytest_plugins = ["pytester", "backend_crash_recovery", "ondevice_evidence", "_fakes.db_engines"]


@pytest.fixture
def no_position_rules() -> Iterator[None]:
    """Clear BE-0445's position rules for the test's duration.

    Every step-capable prompt has one today, so an uncovered language never reaches the step's loud
    `UncoveredSystemAlertLocale` failure any more. That failure still guards a prompt with no rule,
    and this is how a test drives it.
    """
    from unittest.mock import patch

    from bajutsu.common.scenario.system_alerts import _ROLES

    with patch.dict(_ROLES, clear=True):
        yield


@pytest.fixture
def run_sink(tmp_path: Path) -> RunArtifactWriter:
    """A run-directory sink over `tmp_path` with an unconfigured redactor (BE-0331).

    Unconfigured is the interesting default: the two element-level defaults and the pattern backstop
    run anyway, so a test that seeds no `redact:` still exercises the masking a real `crawl` gets.
    """
    from bajutsu.common.evidence.redaction import Redactor

    return RunArtifactWriter(tmp_path, Redactor(None))


@pytest.fixture(autouse=True)
def _release_state_dir_locks() -> Iterator[None]:
    """Release the state-directory locks a test's server start took (issue #2264).

    `claim_state_dir` keeps each lock's descriptor open for the life of the process, as a real
    server needs, so without this every test that builds a local server would leak one.
    """
    yield
    from bajutsu.serve.server import local_keys

    for fd in local_keys._held_locks.values():
        os.close(fd)
    local_keys._held_locks.clear()
