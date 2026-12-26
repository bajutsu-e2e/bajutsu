"""The costs `--trace-driver` records beyond the driver's own calls (BE-0590 Unit 1)."""

from __future__ import annotations

import http.client
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from bajutsu.common.drivers import tracing
from bajutsu.common.drivers.xcuitest import (
    XcuitestDriver,
    _parse_phases,
    _raw_http_transport,
    _Reply,
)
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.evidence.sink import RunArtifactWriter
from bajutsu.common.orchestrator.loop._emitting_outcomes import _EmittingOutcomes
from bajutsu.common.orchestrator.types import StepOutcome
from bajutsu.common.run_identity.step_chain import ScenarioChainEmitter

_PHASES = {"grab": 41.2, "encode": 38.0}


def _transport(method: str, path: str, body: Mapping[str, Any] | None) -> _Reply:
    if path == "/screenshot":
        return _Reply(status="ok", png=b"png", phases_ms=_PHASES)
    return _Reply(status="ok", elements=[])


class _ZOrder:
    def positions(self) -> dict[str, float]:
        return {}


def _emitter(run_dir: Path) -> ScenarioChainEmitter:
    return ScenarioChainEmitter("key", run_dir, lambda item: item, lambda *_args: None)


def test_parse_phases_reads_each_pair_and_drops_what_will_not_parse() -> None:
    assert _parse_phases("grab=41.200,encode=38.000") == _PHASES
    assert _parse_phases("grab=41.2,junk,encode=x") == {"grab": 41.2}
    assert _parse_phases(None) is None
    assert _parse_phases("") is None


def test_a_traced_run_records_the_runner_phases_zorder_and_evidence_work(tmp_path: Path) -> None:
    with tracing.open_trace() as ctx:
        driver = XcuitestDriver(transport=_transport, zorder=_ZOrder(), sleep=lambda _s: None)
        elements = driver.query()
        driver.screenshot(str(tmp_path / "after.png"))
        RunArtifactWriter(tmp_path, Redactor(None)).write_elements("elements.json", elements)
        _EmittingOutcomes(emitter=_emitter(tmp_path), phase="steps").append(
            StepOutcome(index=0, action="tap")
        )

    by_name = {(r.category, r.name): r for r in ctx.records}
    assert ("transport", "GET /zorder") in by_name
    assert by_name["transport", "GET /screenshot"].response == {"phases_ms": _PHASES}
    for work in ("write png", "write elements", "step chain"):
        assert ("evidence", work) in by_name


def test_an_untraced_run_writes_the_same_evidence_and_records_nothing(tmp_path: Path) -> None:
    driver = XcuitestDriver(transport=_transport, zorder=_ZOrder(), sleep=lambda _s: None)
    driver.query()
    driver.screenshot(str(tmp_path / "after.png"))
    RunArtifactWriter(tmp_path, Redactor(None)).write_elements("elements.json", [])
    _EmittingOutcomes(emitter=_emitter(tmp_path), phase="steps").append(
        StepOutcome(index=0, action="tap")
    )

    assert (tmp_path / "after.png").read_bytes() == b"png"
    assert (tmp_path / "elements.json").is_file()


def test_the_raw_transport_reads_the_phases_off_the_reply_header(monkeypatch: Any) -> None:
    class _Response:
        status = 200

        def read(self) -> bytes:
            return b"png"

        def getheader(self, name: str) -> str | None:
            return "grab=41.2" if name == "Bajutsu-Phases" else None

    class _Connection:
        sock = None

        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            pass

        def connect(self) -> None:
            pass

        def request(self, *_args: Any, **_kwargs: Any) -> None:
            pass

        def getresponse(self) -> _Response:
            return _Response()

        def close(self) -> None:
            pass

    # Scoped to the call: a fixture teardown that builds a urllib opener needs the real class.
    with monkeypatch.context() as patch:
        patch.setattr(http.client, "HTTPConnection", _Connection)
        reply = _raw_http_transport("127.0.0.1", 1)("GET", "/screenshot", None)

    assert reply.phases_ms == {"grab": 41.2}
