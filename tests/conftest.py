"""Shared test helpers: an element factory, a fake Anthropic client, and a conformant BE-item body
builder.

These were copy-pasted across many test modules; centralising them keeps the fakes in
one place. Plain functions/classes (not fixtures) so they can be used at module level
(e.g. building screen constants). Imported as `from conftest import ...`.
"""

from __future__ import annotations

import logging
import os
import sys
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, cast

import pytest

from bajutsu.common.ai.base import MessageRequest, MessageResponse, ToolUseBlock
from bajutsu.common.analytics import ledger as usage_ledger
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver, ResolvingFakeDriver
from bajutsu.common.evidence.sink import RunArtifactWriter
from bajutsu.common.orchestrator.types import ResolvedAlertRule
from bajutsu.common.run_meta.hold import RunHold
from scripts.build_roadmap_index import tracking_issue_url

if TYPE_CHECKING:
    from sqlalchemy import Connection, Engine

    from bajutsu.common.drivers.xcuitest.touch_log import TouchVerdict
    from bajutsu.serve.artifacts import Artifact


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


class FakeTouchMonitor:
    """Stands in for the Simulator log stream (BE-0462), which the gate has none of.

    `verdicts` answers each synthesis id; an id it does not name is `delivered`.
    """

    def __init__(
        self, command: list[str] | None = None, journal: Path | None = None, **verdicts: str
    ) -> None:
        self.command = command
        self.journal = journal
        self.verdicts = dict(verdicts)
        self.asked: list[str] = []
        self.started = self.stopped = False

    def start(self) -> None:
        self.started = True

    @property
    def alive(self) -> bool:
        return self.started and not self.stopped

    def await_serving(self) -> None:
        pass

    def verdict(self, synthesis_id: str) -> TouchVerdict:
        self.asked.append(synthesis_id)
        return cast("TouchVerdict", self.verdicts.get(synthesis_id, "delivered"))

    def stop(self) -> None:
        self.stopped = True


def stub_touch_monitor(node: pytest.Item, monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace the log stream for *node*, unless *node* drives a real Simulator.

    An on-device test keeps the real monitor: the stub would answer `delivered` for every touch.
    """
    if node.get_closest_marker("ondevice") is not None:
        return
    from bajutsu.common.platform_lifecycle.environments.xcuitest import xcuitest_environment

    monkeypatch.setattr(xcuitest_environment, "TouchMonitor", FakeTouchMonitor)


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


# Every engine that opened a connection since the last test teardown. Held strongly on purpose: an
# engine the code under test builds and drops mid-test (a CLI call, a local start) must survive to
# teardown, or the collector closes its connection first and the warning returns. The tracking
# assumes test engines are function-scoped: an engine that outlives one test is disposed at that
# test's teardown.
_connected_engines: set[Engine] = set()


def _remember_engine(connection: Connection) -> None:
    """Keep the engine alive until teardown disposes it (issue #2870)."""
    _connected_engines.add(connection.engine)


def dispose_test_engines() -> None:
    """Dispose every engine that connected since the last call (issue #2870).

    A test engine left for the garbage collector closes its pooled SQLite connection late and emits
    a `ResourceWarning: unclosed database` that names whichever test was running then, not the one
    that leaked it.
    """
    while _connected_engines:
        _connected_engines.pop().dispose()


@pytest.fixture(scope="session", autouse=True)
def _track_connected_engines() -> Iterator[None]:
    """Record each SQLAlchemy engine on its first connection, whoever created it."""
    from sqlalchemy import Engine, event

    event.listen(Engine, "engine_connect", _remember_engine)
    yield
    # An engine can connect after the last test's teardown (a wider fixture's teardown, a background
    # thread), so dispose once more before the listener goes away.
    dispose_test_engines()
    event.remove(Engine, "engine_connect", _remember_engine)


@pytest.fixture(autouse=True)
def _dispose_connected_engines(_track_connected_engines: None) -> Iterator[None]:
    """Close the test's pooled database connections at its own teardown, after its other fixtures."""
    yield
    dispose_test_engines()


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


class VirtualClock:
    """A stand-in for a module's `time`: `sleep` advances `monotonic` instead of blocking.

    Everything else (`time()`, `perf_counter()`, ...) stays the real clock, so only a
    sleep-to-a-deadline loop is affected.
    """

    def __init__(self) -> None:
        self.now = time.monotonic()

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        # Never stand still: a zero poll under a clock that only sleep advances would spin forever.
        self.now += max(seconds, 0.001)

    def __getattr__(self, name: str) -> Any:
        return getattr(time, name)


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


class ShotDriver(FakeDriver):
    """A FakeDriver whose screenshot writes real PNG bytes, so callers that read the
    capture back (the alert guard, the crawl guide's vision path) get an image."""

    def screenshot(self, path: str) -> None:
        Path(path).write_bytes(b"\x89PNG\r\n\x1a\n fake")
        self.actions.append(("screenshot", path))


# The dismissive button `AlertingDriver` shows by default; every guard test that does not care which
# button it is names this one.
GUARD_LABEL = "Not Now"


def guard_rule(
    label: str = GUARD_LABEL,
    *,
    identifying: tuple[str, ...] | None = None,
    native: bool = True,
    in_tree: bool = True,
) -> ResolvedAlertRule:
    """The rule a guard test declares so that `label` may be tapped.

    BE-0406 made `rules` the guard's only declaration, so a test that used to hand it a candidate
    label names a resolved rule instead. Identified by the label it taps alone, which is exactly what
    `AlertingDriver`'s single-button prompt offers; both answer surfaces are armed by default, since
    most tests care which path acted rather than which one was permitted to.
    """
    return ResolvedAlertRule(
        identifying_labels=frozenset(identifying or (label,)),
        tap_label=label,
        native=native,
        in_tree=in_tree,
    )


class AlertingDriver(ResolvingFakeDriver):
    """A fake showing one SpringBoard prompt the backend answers inside its next resolving read.

    The way a test makes the reactive guard actually *clear* something: since BE-0461 the backend
    answers the alert where a request reads the screen, so the prompt is seeded where that read finds
    it (`system_alert_buttons`). It is answered whatever policy was pushed — the tests driving
    `run_scenario` directly push none — and answering it runs `on_dismiss`, which is where a test
    scripts what the screen does next. A `handleSystemAlert` step's own tap answers it the same way.
    """

    def __init__(
        self,
        screen: list[base.Element] | None = None,
        *,
        label: str = GUARD_LABEL,
        on_dismiss: Callable[[AlertingDriver], None] | None = None,
    ) -> None:
        super().__init__(screen if screen is not None else [])
        self._on_dismiss = on_dismiss
        self._label = label
        self.dismissals = 0
        self.system_alert_buttons = [
            {
                "identifier": None,
                "label": label,
                "traits": ["button"],
                "value": None,
                "frame": (0.0, 0.0, 10.0, 10.0),
                "nativeZ": None,
            }
        ]

    def handle_system_alert(self, sel: base.Selector, timeout: float) -> None:
        super().handle_system_alert(sel, timeout)
        self._dismiss()

    def _resolve_springboard(self) -> tuple[base.DrainedInterruptions, bool]:
        labels = self.system_alert_labels()
        if not labels:
            return base.DrainedInterruptions.empty(), True
        self._record("resolve_press", self._label)
        self._dismiss()
        return self._answered(self._label, labels, "native"), False

    def _dismiss(self) -> None:
        self.dismissals += 1
        self.system_alert_buttons = []  # answered, so the next read finds no alert
        if self._on_dismiss is not None:
            self._on_dismiss(self)


ROADMAP_HEADINGS_EN = ("Introduction", "Motivation", "Detailed design", "Alternatives considered")
ROADMAP_HEADINGS_JA = ("はじめに", "動機", "詳細設計", "検討した代替案")


def valid_roadmap_item_en(id_token: str = "BE-XXXX", slug: str = "a-thing") -> str:
    """A canonically-shaped English BE item body — the fixture the format checker, the mechanical
    fixer, and the stale-PR re-checker's tests all build drift on top of."""
    body = "\n\n".join(f"## {h}\n\nTBD" for h in ROADMAP_HEADINGS_EN)
    return (
        f"**English** · [日本語]({id_token}-{slug}-ja.md)\n\n"
        f"# {id_token} — A test item\n\n"
        "<!-- BE-METADATA -->\n"
        "| Field | Value |\n"
        "|---|---|\n"
        f"| Proposal | [{id_token}]({id_token}-{slug}.md) |\n"
        "| Author | [@0x0c](https://github.com/0x0c) |\n"
        "| Status | **Approved** |\n"
        f"| Tracking issue | [Search]({tracking_issue_url(id_token)}) |\n"
        "| Topic | Contributor workflow |\n"
        "<!-- /BE-METADATA -->\n\n"
        f"{body}\n\n## Progress\n\nTBD\n\n## References\n\nTBD\n"
    )


def valid_roadmap_item_ja(id_token: str = "BE-XXXX", slug: str = "a-thing") -> str:
    """The Japanese mirror of :func:`valid_roadmap_item_en`."""
    body = "\n\n".join(f"## {h}\n\nTBD" for h in ROADMAP_HEADINGS_JA)
    return (
        f"[English]({id_token}-{slug}.md) · **日本語**\n\n"
        f"# {id_token} — A test item\n\n"
        "<!-- BE-METADATA -->\n"
        "| 項目 | 値 |\n"
        "|---|---|\n"
        f"| 提案 | [{id_token}]({id_token}-{slug}-ja.md) |\n"
        "| 提案者 | [@0x0c](https://github.com/0x0c) |\n"
        "| 状態 | **承認済み** |\n"
        f"| トラッキング Issue | [検索]({tracking_issue_url(id_token)}) |\n"
        "| トピック | コントリビューターワークフロー |\n"
        "<!-- /BE-METADATA -->\n\n"
        f"{body}\n\n## 進捗\n\nTBD\n\n## 参考\n\nTBD\n"
    )


def el(
    identifier: str | None = None,
    label: str | None = None,
    traits: list[str] | None = None,
    value: str | None = None,
    frame: tuple[float, float, float, float] = (0.0, 0.0, 10.0, 10.0),
) -> base.Element:
    """A query element with sensible defaults; override only what a test cares about."""
    return {
        "identifier": identifier,
        "label": label,
        "traits": traits or [],
        "value": value,
        "frame": frame,
        "nativeZ": None,
    }


# Several public helpers return `dict[str, object]` — an honest type for a JSON document, and one an
# assertion cannot index into. These narrow a value out of such a document with a real runtime check,
# so a malformed document fails the test loudly instead of being cast away (BE-0388).


def json_obj(value: object) -> dict[str, Any]:
    """One nested object out of a JSON document."""
    assert isinstance(value, dict)
    return value


def json_list(value: object) -> list[Any]:
    """One nested array out of a JSON document."""
    assert isinstance(value, list)
    return value


def json_str(value: object) -> str:
    """One string value out of a JSON document."""
    assert isinstance(value, str)
    return value


class FakeBlock:
    """A single Anthropic `tool_use` content block."""

    def __init__(self, name: str, inp: dict[str, Any]) -> None:
        self.type = "tool_use"
        self.name = name
        self.input = inp


class FakeUsage:
    """Mimics an Anthropic response's `usage` block (the token accounting)."""

    def __init__(
        self,
        input_tokens: int = 10,
        output_tokens: int = 5,
        cache_creation_input_tokens: int = 0,
        cache_read_input_tokens: int = 3,
    ) -> None:
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.cache_creation_input_tokens = cache_creation_input_tokens
        self.cache_read_input_tokens = cache_read_input_tokens


# Per-call token total of the default FakeUsage (10 in + 5 out + 3 cache-read), so tests that
# assert on the usage tracker can compute the expected sum from the number of create() calls.
FAKE_USAGE_PER_CALL = 18


class _FakeMessage:
    def __init__(self, blocks: list[FakeBlock]) -> None:
        self.content = list(blocks)
        self.usage = FakeUsage()


class FakeAnthropic:
    """Mimics `anthropic.Anthropic` for `client.messages.create(...)`.

    Each positional block is returned as its own single-block message on successive
    `create()` calls (the last repeats once exhausted). With no blocks, `create()` returns
    an empty message — the "model proposed no tool call" path. Used by the Anthropic-adapter
    tests, which drive the raw SDK shape; call-site tests use `FakeBackend` instead.
    """

    def __init__(self, *blocks: FakeBlock) -> None:
        self.calls: list[dict[str, Any]] = []
        self._messages = [_FakeMessage([b]) for b in blocks] or [_FakeMessage([])]
        self._i = 0
        self.messages = self  # client.messages.create(...) resolves back here

    def create(self, **kwargs: Any) -> _FakeMessage:
        self.calls.append(kwargs)
        message = self._messages[min(self._i, len(self._messages) - 1)]
        self._i += 1
        return message


class FakeBackend:
    """A vendor-neutral `AiBackend` for call-site tests (BE-0104).

    Each scripted `FakeBlock` tool-use is returned as its own single-block `MessageResponse` on
    successive `create_message()` calls (the last repeats once exhausted). With none, returns an
    empty response — the "model proposed no tool call" path. Records each `MessageRequest` so tests
    assert on the neutral request the call site built (not any vendor's wire shape).
    """

    def __init__(self, *blocks: FakeBlock) -> None:
        self.requests: list[MessageRequest] = []
        self._responses = [
            MessageResponse(content=[ToolUseBlock(name=b.name, input=b.input)], usage=FakeUsage())
            for b in blocks
        ] or [MessageResponse(content=[], usage=FakeUsage())]
        self._i = 0

    def create_message(self, request: MessageRequest) -> MessageResponse:
        self.requests.append(request)
        response = self._responses[min(self._i, len(self._responses) - 1)]
        self._i += 1
        return response


# --------------------------------------------------------------------------------------------------
# Real-Postgres serve DB harness (BE-0309)
#
# The fast `check` gate runs the serve DB tests against in-memory SQLite alone — the dialect the
# hosted, multi-tenant deployment does not use. The `serve_engine` fixture parametrizes a requesting
# test over both dialects: the SQLite parameter runs everywhere; the Postgres parameter carries the
# `postgres` marker, so the default gate (which runs `-m 'not … and not postgres'`, excluding
# Postgres-marked tests) stays SQLite-only, while the serve-db.yml lane runs it with `-m postgres`
# against a real Postgres service container.
# A test opts in simply by requesting `serve_engine`; every other test is unaffected. This lives in
# the top-level conftest rather than a second `tests/serve/conftest.py` because the suite imports
# helpers by bare module name (`from conftest import el`), and a second `conftest` module collides
# under xdist's prepend import.
# --------------------------------------------------------------------------------------------------

_POSTGRES_URL_ENV = "BAJUTSU_TEST_POSTGRES_URL"
_REQUIRE_POSTGRES_ENV = "BAJUTSU_REQUIRE_POSTGRES"

# Both dialects run the same assertions. The Postgres parameter carries the `postgres` marker so the
# default gate stays SQLite-only, while the serve-db.yml lane selects it with `-m postgres`.
_DIALECTS = [
    pytest.param("sqlite", id="sqlite"),
    pytest.param("postgresql", id="postgresql", marks=pytest.mark.postgres),
]


def _require_postgres_url() -> str:
    """Resolve the Postgres service URL under the same double opt-in `test_db_migrations.py` uses.

    Both env vars must be set together: the URL alone skips rather than running the destructive
    schema reset, so a developer who accidentally exports it against a non-throwaway database can't
    lose data; the flag alone with the URL missing fails loudly so the lane can't report a false
    green. The dedicated lane sets both.
    """
    url = os.environ.get(_POSTGRES_URL_ENV)
    if not url:
        if os.environ.get(_REQUIRE_POSTGRES_ENV):
            pytest.fail(
                f"{_REQUIRE_POSTGRES_ENV} is set but {_POSTGRES_URL_ENV} is missing — the "
                "Postgres lane is misconfigured (it must run against a real Postgres service)."
            )
        pytest.skip(f"{_POSTGRES_URL_ENV} not set")
    if not os.environ.get(_REQUIRE_POSTGRES_ENV):
        pytest.skip(
            f"{_POSTGRES_URL_ENV} is set but {_REQUIRE_POSTGRES_ENV} is not — set it explicitly "
            "to confirm the database is throwaway before the destructive schema reset runs."
        )
    return url


def _reset_public_schema(url: str) -> None:
    """Drop every table so the next test starts from an empty database. The shared Postgres service
    persists across tests, unlike SQLite's throwaway in-memory database, so each test must clear it
    explicitly to avoid leftover rows or tables from a prior test."""
    from sqlalchemy import create_engine, text

    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(text("DROP SCHEMA public CASCADE"))
            conn.execute(text("CREATE SCHEMA public"))
    finally:
        engine.dispose()


class _EngineFactory:
    """Builds a fresh, empty engine for the parametrized dialect.

    Callable so a test (or its helper) can build the engine exactly where it did before — SQLite
    returns a new in-memory database per call; Postgres returns the shared, already-reset service.
    `foreign_keys=True` turns on ON DELETE enforcement, which SQLite only enacts under a
    per-connection `PRAGMA foreign_keys=ON` — Postgres enforces it natively, so the flag is a no-op
    there.
    """

    def __init__(self, dialect: str, url: str) -> None:
        self._dialect = dialect
        self._url = url

    def __call__(self, *, foreign_keys: bool = False) -> Engine:
        from sqlalchemy import create_engine, event

        # NullPool for Postgres: each `Session` closes its connection immediately on commit/rollback,
        # so the suite doesn't accumulate idle pooled connections that can exhaust the service
        # container's limit across the many small per-test engines the fixture creates.
        kwargs: dict[str, object] = {}
        if self._dialect == "postgresql":
            from sqlalchemy.pool import NullPool

            kwargs["poolclass"] = NullPool
        engine = create_engine(self._url, **kwargs)
        if foreign_keys and self._dialect == "sqlite":
            event.listen(engine, "connect", lambda conn, _: conn.execute("PRAGMA foreign_keys=ON"))
        return engine


@pytest.fixture(params=_DIALECTS)
def serve_engine(request: pytest.FixtureRequest) -> _EngineFactory:
    """A per-dialect engine factory: SQLite in the gate, real Postgres in the serve-db.yml lane."""
    dialect: str = request.param
    if dialect == "postgresql":
        url = _require_postgres_url()
        _reset_public_schema(url)
    else:
        url = "sqlite://"
    return _EngineFactory(dialect, url)


# Enable the pytester fixture (BE-0334 recovery-plugin tests) and load the on-device conformance
# crash-recovery plugin (inert for any test not marked `backend_crash_recovery`) and the on-device
# evidence-capture plugin (inert for any test whose module never calls `ondevice_evidence.capture`).
pytest_plugins = ["pytester", "backend_crash_recovery", "ondevice_evidence"]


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


def log_field(record: logging.LogRecord, name: str) -> object:
    """One structured `extra=` field off a log record.

    `logging.LogRecord` declares no such attribute — the logging module sets it on the instance — so
    the read goes through `getattr` rather than a suppression at every assertion (BE-0388).
    """
    return getattr(record, name)


class FakeObjectStore:
    """An in-memory `ObjectStore` (BE-0204) for the uploaded-bundle durable-storage tests (BE-0243):
    holds objects in a plain dict, and every method raises whatever `fail_with` is set to (if any) —
    used to exercise a store failure (read or write) without a real S3/GCS client.

    It implements the whole `ObjectStore` protocol, not just the slice one test needs, so a serve
    test subclasses it for its own specialization instead of redefining a partial store that no
    longer type-checks against the seam (BE-0388)."""

    def __init__(self, objects: dict[str, bytes] | None = None) -> None:
        self.objects: dict[str, bytes] = dict(objects or {})
        self.put_calls: list[str] = []
        self.fail_with: Exception | None = None

    def _fail_if_armed(self) -> None:
        """Raise the armed failure, when this store is armed to fail.

        Read through a local so what is raised is unambiguously an exception, never the `None` the
        attribute also admits.
        """
        failure = self.fail_with
        if failure is not None:
            raise failure

    def exists(self, key: str) -> bool:
        self._fail_if_armed()
        return key in self.objects

    def get_bytes(self, key: str) -> bytes | None:
        self._fail_if_armed()
        return self.objects.get(key)

    def put_bytes(self, key: str, data: bytes, *, content_type: str = "") -> None:
        self._fail_if_armed()
        self.put_calls.append(key)
        self.objects[key] = data

    def put_file(self, key: str, path: Path, *, content_type: str = "") -> None:
        self._fail_if_armed()
        self.put_calls.append(key)
        self.objects[key] = path.read_bytes()

    def presigned_url(self, key: str, *, download: bool = False) -> str:
        self._fail_if_armed()
        return f"https://signed.example/{key}{'?download=1' if download else ''}"

    def presigned_put_url(self, key: str, *, content_type: str = "", ttl: int = 900) -> str:
        self._fail_if_armed()
        return f"https://signed.example/put/{key}"

    def list_keys(self, prefix: str) -> list[str]:
        self._fail_if_armed()
        return [k for k in self.objects if k.startswith(prefix)]

    def delete_key(self, key: str) -> None:
        self._fail_if_armed()
        self.objects.pop(key, None)

    def delete_keys(self, keys: Iterable[str]) -> None:
        for key in keys:
            self.delete_key(key)


class StubArtifactStore:
    """An `ArtifactStore` that answers "nothing here" to everything (BE-0388).

    A serve test that needs one behavior subclasses this and overrides that method alone, rather
    than defining a partial store that satisfies neither the protocol nor the next reader.
    """

    def get(self, rel: str) -> Artifact | None:
        return None

    def open_bytes(self, rel: str) -> bytes | None:
        return None

    def exists(self, rel: str) -> bool:
        return False

    def list_runs(self) -> list[dict[str, Any]]:
        return []

    def list_crawl_runs(self) -> list[dict[str, Any]]:
        return []

    def render_report(self, run_id: str) -> Artifact | None:
        return None

    def archive(self, run_id: str) -> Artifact | None:
        return None

    def soft_delete_run(self, run_id: str) -> bool:
        return False

    def restore_run(self, run_id: str) -> bool:
        return False

    def purge_run(self, run_id: str) -> bool:
        return False

    def list_trashed_runs(self) -> list[dict[str, Any]]:
        return []

    def hold_run(self, run_id: str, hold: RunHold) -> bool:
        return False

    def release_run(self, run_id: str) -> bool:
        return False

    def run_hold(self, run_id: str) -> RunHold | None:
        return None

    def held_runs(self) -> dict[str, RunHold]:
        return {}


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
