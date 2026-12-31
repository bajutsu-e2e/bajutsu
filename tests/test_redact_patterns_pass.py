"""The `redact.patterns` pass: the Redactor, the sink, and the consumers that read evidence back.

BE-0539 units 2 and 3.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from bajutsu.analysis.coverage import screen_fingerprints
from bajutsu.analysis.flakiness import records_from_manifests
from bajutsu.cli import app
from bajutsu.common.agents.claude_backed import ClaudeBackedAgent
from bajutsu.common.ai import (
    AnyTool,
    Message,
    MessageRequest,
    MessageResponse,
    TextPart,
    ToolUseBlock,
)
from bajutsu.common.drivers import base
from bajutsu.common.evidence.patterns import PatternCounter
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.evidence.sink import RunArtifactWriter
from bajutsu.common.orchestrator import RunResult
from bajutsu.common.report import html as report_html
from bajutsu.common.run_meta.files import RunArtifactReader
from bajutsu.common.scenario import Redact, RedactPattern, Selector, load_scenarios
from bajutsu.crawl.core import Action, Crash, Node, ScreenMap
from bajutsu.crawl.flows import write_flows
from bajutsu.crawl.report import write_html
from bajutsu.crawl.repro import write_repros
from bajutsu.crawl.serialize import screenmap_dict, screenmap_from_dict
from bajutsu.record.capture import step_for_type
from bajutsu.run.notify._functions import _find_prior_verdict

_EMAIL = RedactPattern(name="email", regex=r"[a-z]+@[a-z]+\.com")
_DIGITS = RedactPattern(name="digits", regex=r"[0-9]{8}")
_ADDRESS = "alice@example.com"


def _redactor(*patterns: RedactPattern, counter: PatternCounter | None = None) -> Redactor:
    return Redactor(Redact(patterns=list(patterns or (_EMAIL,))), counter=counter)


def _element(identifier: str | None, label: str) -> base.Element:
    return {
        "identifier": identifier,
        "label": label,
        "traits": [],
        "value": None,
        "frame": (0.0, 0.0, 1.0, 1.0),
        "nativeZ": None,
    }


def test_a_redactor_with_rules_alone_is_active() -> None:
    assert _redactor().active


def test_the_other_redact_methods_never_apply_a_rule() -> None:
    # A scenario step `record` writes, or a crawl repro, keeps the real value.
    assert _redactor().redact_text(_ADDRESS) == _ADDRESS


def test_no_rule_spans_lines() -> None:
    across = RedactPattern(name="two", regex=r"a\sb")
    assert _redactor(across).mask_patterns("a\nb a b") == "a\nb [masked:two]"


def test_a_zero_length_match_inserts_nothing() -> None:
    boundary = RedactPattern(name="edge", regex=r"\b")
    counter = PatternCounter()
    assert _redactor(boundary, counter=counter).mask_patterns("one two") == "one two"
    assert counter.snapshot() == {"edge": 0}


def test_the_replacement_is_literal() -> None:
    echo = RedactPattern(name="echo", regex=r"(secret)", replace=r"\1")
    assert _redactor(echo).mask_patterns("a secret") == r"a \1"


def test_with_values_clones_share_the_counter() -> None:
    counter = PatternCounter()
    red = _redactor(counter=counter)
    red.with_values(["x1234"]).mask_patterns(_ADDRESS)
    red.mask_patterns(_ADDRESS)
    assert counter.snapshot() == {"email": 2}


def test_the_credential_backstop_runs_before_a_rule_that_would_break_the_token() -> None:
    token = "sk-ant-" + "a1" * 12
    breaker = RedactPattern(name="prefix", regex=r"sk-ant-")
    assert _redactor(breaker).mask_leaf(token) == "[REDACTED]"


def test_the_element_writer_keeps_identifiers_so_coverage_still_matches(tmp_path: Path) -> None:
    # Two identifiers that match the rule: a masked one would change the screen's fingerprint.
    elements = [_element(f"row.{_ADDRESS}", _ADDRESS), _element("ok", "OK")]
    writer = RunArtifactWriter(tmp_path / "run", _redactor())
    path = writer.write_elements("elements.json", elements)

    stored = json.loads(path.read_text(encoding="utf-8"))

    assert stored[0]["identifier"] == f"row.{_ADDRESS}"
    assert stored[0]["label"] == "[masked:email]"
    assert screen_fingerprints([stored]) == screen_fingerprints([list(elements)])


def test_an_exchange_path_is_masked(tmp_path: Path) -> None:
    writer = RunArtifactWriter(tmp_path / "run", _redactor())
    path = writer.write_exchanges(
        "network.json", [{"method": "GET", "url": "https://x.test/", "path": f"/u/{_ADDRESS}"}]
    )
    assert json.loads(path.read_text(encoding="utf-8"))[0]["path"] == "/u/[masked:email]"


def test_an_unparseable_app_trace_takes_the_free_text_path(tmp_path: Path) -> None:
    writer = RunArtifactWriter(tmp_path / "run", _redactor())
    writer.reserve("appTrace.json").write_text(f"not json {_ADDRESS}", encoding="utf-8")

    assert writer.scrub_reserved_json("appTrace.json")

    assert writer.reserve("appTrace.json").read_text(encoding="utf-8") == "not json [masked:email]"


def _crawl_map() -> ScreenMap:
    action = Action(kind="type", label=_ADDRESS, value=_ADDRESS)
    node = Node(fingerprint="abc", kind="id", ids=("ok",), actions=(action.key,))
    return ScreenMap(
        nodes={"abc": node},
        plan={"abc": [action.describe()]},
        paths={"abc": (action,)},
        stop_reason=f"stopped on {_ADDRESS}",
    )


def test_a_stored_screen_map_still_replays_on_continue(tmp_path: Path) -> None:
    writer = RunArtifactWriter(tmp_path / "run", _redactor())
    path = writer.write_screen_map("screenmap.json", screenmap_dict(_crawl_map()))

    resumed = screenmap_from_dict(json.loads(path.read_text(encoding="utf-8")))

    (action,) = resumed.paths["abc"]
    assert (action.label, action.value) == (_ADDRESS, _ADDRESS)
    assert resumed.plan["abc"] == [action.describe()]  # what `--continue` matches on
    assert resumed.stop_reason == "stopped on [masked:email]"


def test_a_crawl_flow_keeps_the_values_it_replays(tmp_path: Path) -> None:
    writer = RunArtifactWriter(tmp_path / "run", _redactor())
    (name,) = write_flows(writer, _crawl_map())

    (scenario,) = load_scenarios(writer.reserve(name).read_text(encoding="utf-8"))

    assert scenario.steps[0].type is not None
    assert scenario.steps[0].type.text == _ADDRESS


def _digit_run(tmp_path: Path) -> Path:
    """A manifest written under a digit rule, which a run id such as this one matches."""
    run_dir = tmp_path / "20261201-093000"
    writer = RunArtifactWriter(run_dir, _redactor(_DIGITS))
    writer.write_json(
        "manifest.json",
        {
            "runId": run_dir.name,
            "ok": False,
            "provenance": {"scenarioHash": "sha256:" + "12345678" * 8},
            "scenarios": [
                {
                    "scenario": "member 12345678",
                    "ok": False,
                    "failure": "member 12345678 not found",
                    "expect_results": [
                        {
                            "ok": False,
                            "kind": "visual",
                            "visual": {
                                "baseline_name": "20261201.png",
                                "actual": "00-m/visual-actual.png",
                            },
                        }
                    ],
                }
            ],
        },
    )
    writer.write_bytes("00-m/visual-actual.png", b"pixels")
    return run_dir


def test_flakiness_still_reads_a_masked_run(tmp_path: Path) -> None:
    run_dir = _digit_run(tmp_path)
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))

    (record,) = records_from_manifests([manifest])

    assert record.id == "20261201-093000"
    assert record.created_at is not None
    assert record.summary["scenarios"] == ["member 12345678"]
    assert record.scenario_hash == "sha256:" + "12345678" * 8
    assert manifest["scenarios"][0]["failure"] == "member [masked:digits] not found"


def test_approve_still_reads_a_masked_run(tmp_path: Path) -> None:
    baselines = tmp_path / "baselines"
    result = CliRunner().invoke(
        app, ["approve", str(_digit_run(tmp_path)), "--baselines", str(baselines)]
    )
    assert result.exit_code == 0, result.output
    assert (baselines / "20261201.png").read_bytes() == b"pixels"


class _Echo:
    """A model that answers with the first placeholder it was shown."""

    def __init__(self) -> None:
        self.seen = ""

    def create_message(self, request: MessageRequest) -> MessageResponse:
        part = request.messages[0].content[0]
        assert isinstance(part, TextPart)
        self.seen = part.text
        return MessageResponse(
            content=[ToolUseBlock(name="tap", input={"label": "[masked:email#2]"})]
        )


def test_the_model_sees_numbered_placeholders_and_returns_real_values() -> None:
    backend = _Echo()
    agent = ClaudeBackedAgent(
        backend=backend,
        ai=None,
        default_model="m",
        model="m",
        redactor=_redactor().numbered(),
    )
    request = MessageRequest(
        system="s",
        messages=[Message(role="user", content=[TextPart(text=f"{_ADDRESS} bob@x.com")])],
        tools=[],
        tool_choice=AnyTool(),
        model="m",
        max_tokens=1,
    )

    response = agent._ensure_backend().create_message(request)

    assert backend.seen == "[masked:email#1] [masked:email#2]"
    tool_use = response.first_tool_use()
    assert tool_use is not None
    assert tool_use.input == {"label": "bob@x.com"}


def test_evidence_from_a_numbered_redactor_takes_the_rules_own_replacement() -> None:
    numbered = _redactor().numbered()
    assert numbered.for_evidence().mask_patterns(_ADDRESS) == "[masked:email]"


@pytest.mark.parametrize("text", ["plain", "", "a\n\nb"])
def test_text_without_a_match_is_unchanged(text: str) -> None:
    assert _redactor().mask_patterns(text) == text


def test_a_crash_repro_keeps_the_values_it_replays(tmp_path: Path) -> None:
    writer = RunArtifactWriter(tmp_path / "run", _redactor())
    crashed = ScreenMap(
        crashes=[Crash(("type",), (Action(kind="type", label="a", value=_ADDRESS),))]
    )

    (name,) = write_repros(writer, crashed)

    (scenario,) = load_scenarios(writer.reserve(name).read_text(encoding="utf-8"))
    assert scenario.steps[0].type is not None
    assert scenario.steps[0].type.text == _ADDRESS


def test_a_recorded_type_step_keeps_the_real_value() -> None:
    step = step_for_type(Selector(id="mail"), _ADDRESS, _redactor().numbered())
    assert step.type is not None
    assert step.type.text == _ADDRESS


def test_a_model_sees_a_whole_value_rule_applied_to_each_element() -> None:
    # Rendered into a prompt line, the value no longer starts or ends the line.
    anchored = RedactPattern(name="card", regex=r"^[0-9]{16}$")
    element = _element("card", "Card")
    element["value"] = "4111111111111111"
    (masked,) = _redactor(anchored).numbered().redact_elements([element])
    assert masked["value"] == "[masked:card#1]"
    # Evidence keeps going through the sink, where each leaf is masked once.
    (kept,) = _redactor(anchored).redact_elements([element])
    assert kept["value"] == "4111111111111111"


def test_the_crawl_page_is_masked_but_still_links_its_screenshots(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    both = RedactPattern(name="both", regex=r"[a-z]+@[a-z]+\.com|deadbeef")
    writer = RunArtifactWriter(run_dir, _redactor(both))
    node = Node(fingerprint="deadbeef", kind="id", ids=("ok",), actions=(_ADDRESS,))
    writer.write_bytes("screens/deadbeef.png", b"pixels")

    write_html(writer, RunArtifactReader(run_dir), ScreenMap(nodes={"deadbeef": node}))

    page = (run_dir / "screenmap.html").read_text(encoding="utf-8")
    assert _ADDRESS not in page
    assert "screens/deadbeef.png" in page


def test_a_rule_matching_the_source_name_leaves_the_prior_verdict_findable(tmp_path: Path) -> None:
    name = "suite-12345678.yaml"
    writer = RunArtifactWriter(tmp_path / "runs" / "r1", _redactor(_DIGITS))
    writer.write_json("manifest.json", {"sourceName": name, "ok": True})

    assert _find_prior_verdict(tmp_path / "runs", name, "r2") is True


def test_a_render_that_raises_still_leaves_a_manifest_with_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_args: object, **_kwargs: object) -> str:
        raise RuntimeError("render")

    monkeypatch.setattr(report_html, "html_report", boom)
    writer = RunArtifactWriter(tmp_path / "run", _redactor(counter=PatternCounter()))
    result = RunResult(scenario="s", ok=False, steps=[], failure=_ADDRESS)

    with pytest.raises(RuntimeError, match="render"):
        report_html.write_report(tmp_path / "run", "run", [result], writer=writer)

    manifest = json.loads((tmp_path / "run" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["scenarios"][0]["failure"] == "[masked:email]"
    assert manifest["redactionRules"]["email"] > 0


def test_writing_a_redacted_document_again_counts_nothing_more(tmp_path: Path) -> None:
    counter = PatternCounter()
    writer = RunArtifactWriter(tmp_path / "run", _redactor(counter=counter))
    document = writer.redact_document({"failure": _ADDRESS})
    writer.write_redacted_document("manifest.json", document)
    writer.write_redacted_document("manifest.json", document)
    assert counter.snapshot() == {"email": 1}


def test_a_plain_redactor_is_its_own_evidence_redactor() -> None:
    plain = _redactor()
    assert plain.for_evidence() is plain


def test_a_missing_app_trace_is_safe_and_an_unreadable_one_is_not(tmp_path: Path) -> None:
    writer = RunArtifactWriter(tmp_path / "run", _redactor())
    assert writer.scrub_reserved_json("absent.json")
    writer.reserve("folder.json").mkdir()  # reading a directory raises `OSError`
    assert not writer.scrub_reserved_json("folder.json")


def test_a_redactor_with_nothing_to_mask_leaves_the_app_trace_as_written(tmp_path: Path) -> None:
    writer = RunArtifactWriter(tmp_path / "run", Redactor(None))
    writer.reserve("appTrace.json").write_text('[{"name": "hunter2"}]', encoding="utf-8")
    assert writer.scrub_reserved_json("appTrace.json")
    assert writer.reserve("appTrace.json").read_text(encoding="utf-8") == '[{"name": "hunter2"}]'


def test_a_secret_value_masks_the_app_trace_without_rules(tmp_path: Path) -> None:
    writer = RunArtifactWriter(tmp_path / "run", Redactor(None, values=["hunter2"]))
    writer.reserve("appTrace.json").write_text('[{"name": "hunter2"}]', encoding="utf-8")
    assert writer.scrub_reserved_json("appTrace.json")
    assert "hunter2" not in writer.reserve("appTrace.json").read_text(encoding="utf-8")
