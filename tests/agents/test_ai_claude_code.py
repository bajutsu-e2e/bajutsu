"""The Claude Code CLI adapter turns a neutral request into a `claude -p` call (BE-0176).

Exercises the adapter with an injected runner (no subprocess, runs in the fast Linux gate): the
forced tool call maps to `--json-schema` structured output (single tool straight through, multi-tool
via the discriminator wrapper), images are written to a scratch dir and named in the prompt with
`Read` scoped to that dir, text-only turns allow no tool, the tool set is an allow list that ignores
the machine's own settings and MCP servers, and malformed / error envelopes are handled — plus the
subscription env strips the API key. The argv is checked against the CLI's documented flags; the
CLI's effective permissions are not exercised here (no subprocess).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from bajutsu.common.ai import claude_code
from bajutsu.common.ai.base import (
    DEFAULT_TIMEOUT_S,
    AnyTool,
    ImagePart,
    Message,
    MessageRequest,
    NamedTool,
    TextPart,
    ToolChoice,
    ToolDef,
    ToolUseBlock,
)

_ANY: ToolChoice = AnyTool()  # module-level singleton (ruff B008: no call in an argument default)
_DO = ToolDef(name="do", description="does a thing", input_schema={"type": "object"})
_TAP = ToolDef(name="tap", description="tap", input_schema={"type": "object"})
_FINISH = ToolDef(name="finish", description="finish", input_schema={"type": "object"})


def _request(
    *,
    tools: list[ToolDef] | None = None,
    tool_choice: ToolChoice = _ANY,
    image: bytes | None = None,
    effort: str | None = None,
    timeout_s: float | None = None,
) -> MessageRequest:
    content: list[Any] = []
    if image is not None:
        content.append(ImagePart(data=image))
    content.append(TextPart(text="observe this"))
    return MessageRequest(
        system="SYS",
        messages=[Message(role="user", content=content)],
        tools=tools or [_DO],
        tool_choice=tool_choice,
        model="claude-opus-4-8",
        max_tokens=256,
        effort=effort,
        timeout_s=timeout_s,
    )


def test_backend_forwards_request_timeout_to_the_runner() -> None:
    runner = FakeRunner(_envelope({"k": 1}))
    claude_code.ClaudeCodeBackend(runner=runner).create_message(_request(timeout_s=42))
    assert runner.timeout == 42


def test_backend_uses_the_default_timeout_when_unset() -> None:
    runner = FakeRunner(_envelope({"k": 1}))
    claude_code.ClaudeCodeBackend(runner=runner).create_message(_request())
    assert runner.timeout == DEFAULT_TIMEOUT_S


def test_command_passes_effort_only_when_set() -> None:
    schema = {"type": "object"}
    with_effort = claude_code._command(_request(effort="high"), schema, "note", "/tmp/s", False)
    assert "--effort" in with_effort and _flag(with_effort, "--effort") == "high"
    without = claude_code._command(_request(), schema, "note", "/tmp/s", False)
    assert "--effort" not in without


class FakeRunner:
    """Records argv + cwd + the stdin prompt, optionally probes the scratch dir, returns an envelope."""

    def __init__(self, envelope: dict[str, Any], *, probe: Any = None) -> None:
        self._stdout = json.dumps(envelope)
        self._probe = probe
        self.cmd: list[str] = []
        self.cwd: str = ""
        self.prompt: str = ""

    def __call__(self, cmd: list[str], cwd: str, prompt: str, timeout: float | None = None) -> str:
        self.cmd, self.cwd, self.prompt, self.timeout = cmd, cwd, prompt, timeout
        if self._probe is not None:
            self._probe(cmd, cwd)
        return self._stdout


def _flag(cmd: list[str], name: str) -> str:
    """The single value following *name* in the argv."""
    return cmd[cmd.index(name) + 1]


def _tools(cmd: list[str]) -> list[str]:
    """The built-in tool names after the trailing variadic ``--tools``."""
    return cmd[cmd.index("--tools") + 1 :]


def _envelope(structured_output: Any) -> dict[str, Any]:
    return {"is_error": False, "structured_output": structured_output}


def test_named_tool_uses_its_schema_and_attributes_the_result() -> None:
    runner = FakeRunner(_envelope({"k": "v"}))
    resp = claude_code.ClaudeCodeBackend(runner=runner).create_message(
        _request(tool_choice=NamedTool(name="do"))
    )
    assert json.loads(_flag(runner.cmd, "--json-schema")) == {"type": "object"}
    tool_use = resp.first_tool_use()
    assert tool_use is not None and tool_use.name == "do" and tool_use.input == {"k": "v"}


def test_single_anytool_is_treated_as_the_named_case() -> None:
    runner = FakeRunner(_envelope({"id": "a"}))
    resp = claude_code.ClaudeCodeBackend(runner=runner).create_message(
        _request(tools=[_DO], tool_choice=AnyTool())
    )
    tool_use = resp.first_tool_use()
    assert tool_use is not None and tool_use.name == "do" and tool_use.input == {"id": "a"}


def test_multi_anytool_wraps_the_schema_as_an_actions_list() -> None:
    # AnyTool over several tools → the CLI emits an ordered `actions` list (BE-0178), each entry a
    # {tool, arguments} pair, since the CLI returns one object rather than parallel tool calls.
    runner = FakeRunner(_envelope({"actions": [{"tool": "finish", "arguments": {"note": "done"}}]}))
    resp = claude_code.ClaudeCodeBackend(runner=runner).create_message(
        _request(tools=[_TAP, _FINISH], tool_choice=AnyTool())
    )
    schema = json.loads(_flag(runner.cmd, "--json-schema"))
    item = schema["properties"]["actions"]["items"]
    assert item["properties"]["tool"]["enum"] == ["tap", "finish"]
    assert "arguments" in item["properties"]
    tool_use = resp.first_tool_use()
    assert tool_use is not None and tool_use.name == "finish" and tool_use.input == {"note": "done"}


def test_multi_anytool_maps_several_actions_to_ordered_blocks() -> None:
    # A determinable batch: several actions in one turn → one ToolUseBlock each, in order.
    runner = FakeRunner(
        _envelope(
            {
                "actions": [
                    {"tool": "tap", "arguments": {"id": "email"}},
                    {"tool": "tap", "arguments": {"id": "password"}},
                    {"tool": "finish", "arguments": {"note": "done"}},
                ]
            }
        )
    )
    resp = claude_code.ClaudeCodeBackend(runner=runner).create_message(
        _request(tools=[_TAP, _FINISH], tool_choice=AnyTool())
    )
    blocks = [
        b for b in resp.content if isinstance(b, ToolUseBlock) and b.name in ("tap", "finish")
    ]
    assert [b.name for b in blocks] == ["tap", "tap", "finish"]
    assert blocks[0].input == {"id": "email"} and blocks[2].input == {"note": "done"}


def test_need_screenshot_action_maps_to_a_tool_use_block() -> None:
    # BE-0192: the CLI expresses the escalation as an `actions` entry naming need_screenshot; it maps
    # to a ToolUseBlock exactly like any other tool, so ClaudeAgent turns it into the same signal.
    need_shot = ToolDef(name="need_screenshot", description="ask", input_schema={"type": "object"})
    runner = FakeRunner(
        _envelope({"actions": [{"tool": "need_screenshot", "arguments": {"reason": "must see"}}]})
    )
    resp = claude_code.ClaudeCodeBackend(runner=runner).create_message(
        _request(tools=[_TAP, need_shot], tool_choice=AnyTool())
    )
    block = resp.first_tool_use()
    assert block is not None and block.name == "need_screenshot"
    assert block.input == {"reason": "must see"}


@pytest.mark.parametrize("output", [None, "not-a-dict", {"tool": "finish"}, {"arguments": {}}])
def test_malformed_structured_output_yields_no_tool_use(output: Any) -> None:
    runner = FakeRunner(_envelope(output))
    resp = claude_code.ClaudeCodeBackend(runner=runner).create_message(
        _request(tools=[_TAP, _FINISH], tool_choice=AnyTool())
    )
    assert resp.first_tool_use() is None


def test_named_tool_not_among_the_offered_tools_raises() -> None:
    runner = FakeRunner(_envelope({"k": "v"}))
    with pytest.raises(RuntimeError, match="not among the offered tools"):
        claude_code.ClaudeCodeBackend(runner=runner).create_message(
            _request(tools=[_DO], tool_choice=NamedTool(name="missing"))
        )


def test_no_tools_offered_raises() -> None:
    runner = FakeRunner(_envelope({"k": "v"}))
    req = MessageRequest(  # built directly: the _request helper substitutes a default tool for []
        system="SYS",
        messages=[Message(role="user", content=[TextPart(text="observe this")])],
        tools=[],
        tool_choice=_ANY,
        model="claude-opus-4-8",
        max_tokens=256,
    )
    with pytest.raises(RuntimeError, match="no tools"):
        claude_code.ClaudeCodeBackend(runner=runner).create_message(req)


def test_non_object_json_envelope_raises() -> None:
    def a_list(cmd: list[str], cwd: str, prompt: str, timeout: float | None = None) -> str:
        return "[1, 2, 3]"  # valid JSON, but not the object envelope the CLI documents

    with pytest.raises(RuntimeError, match="non-object JSON"):
        claude_code.ClaudeCodeBackend(runner=a_list).create_message(
            _request(tool_choice=NamedTool(name="do"))
        )


def test_image_is_written_named_in_prompt_and_read_allowed_then_cleaned_up() -> None:
    seen: dict[str, Any] = {}

    def probe(cmd: list[str], cwd: str) -> None:
        # The scratch dir exists during the call and holds the PNG the prompt points at.
        pngs = list(Path(cwd).glob("*.png"))
        seen["png_bytes"] = pngs[0].read_bytes()
        seen["png_path"] = str(pngs[0])

    runner = FakeRunner(_envelope({"k": "v"}), probe=probe)
    resp = claude_code.ClaudeCodeBackend(runner=runner).create_message(
        _request(tool_choice=NamedTool(name="do"), image=b"\x89PNG\r\n\x1a\n bytes")
    )
    assert seen["png_bytes"] == b"\x89PNG\r\n\x1a\n bytes"
    # The prompt (fed on stdin, never in argv) names the PNG path so the CLI can Read it.
    assert seen["png_path"] in runner.prompt
    assert runner.prompt not in runner.cmd
    assert _flag(runner.cmd, "--add-dir") == runner.cwd
    # The allow rule is path-scoped to the scratch dir (`//` = filesystem-absolute), never a bare
    # `Read`, and `Read` is the only built-in tool offered.
    assert _flag(runner.cmd, "--allowedTools") == f"Read(/{runner.cwd}/**)"
    assert _tools(runner.cmd) == ["Read"]
    assert resp.first_tool_use() is not None
    # The per-call scratch dir is removed once the call returns.
    assert not Path(runner.cwd).exists()


def test_read_rule_names_the_resolved_scratch_dir(tmp_path: Path, monkeypatch: Any) -> None:
    # A temp root behind a symlink (macOS: `/var` → `/private/var`): the CLI works from the real
    # path, so the scoped rule, `--add-dir` and the cwd must all name that one.
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)

    def mkdtemp(prefix: str = "") -> str:
        scratch = link / f"{prefix}x"
        scratch.mkdir()
        return str(scratch)

    monkeypatch.setattr("tempfile.mkdtemp", mkdtemp)
    runner = FakeRunner(_envelope({"k": "v"}))
    claude_code.ClaudeCodeBackend(runner=runner).create_message(
        _request(tool_choice=NamedTool(name="do"), image=b"png")
    )
    scratch = str(real.resolve() / "bajutsu-cc-x")
    assert runner.cwd == scratch
    assert _flag(runner.cmd, "--add-dir") == scratch
    assert _flag(runner.cmd, "--allowedTools") == f"Read(/{scratch}/**)"


def test_text_only_turn_allows_no_tool_and_writes_no_file() -> None:
    def probe(cmd: list[str], cwd: str) -> None:
        assert list(Path(cwd).glob("*.png")) == []

    runner = FakeRunner(_envelope({"k": "v"}), probe=probe)
    claude_code.ClaudeCodeBackend(runner=runner).create_message(
        _request(tool_choice=NamedTool(name="do"))
    )
    assert "--add-dir" not in runner.cmd
    assert "--allowedTools" not in runner.cmd
    # `--tools ""` offers no built-in tool; it is the trailing variadic flag, so no positional
    # prompt trails it.
    assert _tools(runner.cmd) == [""]


@pytest.mark.parametrize("image", [None, b"\x89PNG\r\n\x1a\n bytes"])
def test_tool_set_is_an_allow_list_independent_of_the_machine(image: bytes | None) -> None:
    runner = FakeRunner(_envelope({"k": "v"}))
    claude_code.ClaudeCodeBackend(runner=runner).create_message(
        _request(tool_choice=NamedTool(name="do"), image=image)
    )
    # No deny list to fall behind: the tools are named, not subtracted.
    assert "--disallowedTools" not in runner.cmd
    assert "--tools" in runner.cmd
    # No user / project / local settings file and no configured MCP server reaches the call.
    assert _flag(runner.cmd, "--setting-sources") == ""
    assert "--strict-mcp-config" in runner.cmd
    assert "--mcp-config" not in runner.cmd


def test_model_and_fail_closed_permission_mode_pass_through() -> None:
    runner = FakeRunner(_envelope({"k": "v"}))
    claude_code.ClaudeCodeBackend(runner=runner).create_message(
        _request(tool_choice=NamedTool(name="do"))
    )
    assert _flag(runner.cmd, "--model") == "claude-opus-4-8"
    assert _flag(runner.cmd, "--permission-mode") == "default"
    assert _flag(runner.cmd, "--append-system-prompt").startswith("SYS")


def test_usage_passes_through_and_is_error_and_non_json_raise() -> None:
    runner = FakeRunner({"is_error": False, "structured_output": {"k": "v"}, "usage": {"in": 1}})
    resp = claude_code.ClaudeCodeBackend(runner=runner).create_message(
        _request(tool_choice=NamedTool(name="do"))
    )
    assert resp.usage == {"in": 1}

    err = FakeRunner({"is_error": True, "result": "boom"})
    with pytest.raises(RuntimeError, match="reported an error"):
        claude_code.ClaudeCodeBackend(runner=err).create_message(
            _request(tool_choice=NamedTool(name="do"))
        )

    def junk(cmd: list[str], cwd: str, prompt: str, timeout: float | None = None) -> str:
        return "not json"

    with pytest.raises(RuntimeError, match="non-JSON"):
        claude_code.ClaudeCodeBackend(runner=junk).create_message(
            _request(tool_choice=NamedTool(name="do"))
        )


def test_child_env_strips_the_api_key(monkeypatch: Any) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-leak")
    monkeypatch.setenv("PATH", os.environ.get("PATH", ""))
    env = claude_code._child_env()
    assert "ANTHROPIC_API_KEY" not in env
    assert "PATH" in env  # the rest of the environment is preserved


def test_child_env_strips_inherited_backend_routing(monkeypatch: Any) -> None:
    # The desktop app's Bedrock env (and any API-key/Vertex routing) must not reach the child, or the
    # adapter runs against a backend it never chose — and off-cloud hangs in AWS credential resolution.
    for var in ("CLAUDE_CODE_USE_BEDROCK", "AWS_PROFILE", "ANTHROPIC_MODEL", "AWS_REGION"):
        monkeypatch.setenv(var, "x")
    env = claude_code._child_env()
    assert not any(v in env for v in claude_code._ROUTING_ENV)


def test_child_env_passes_the_oauth_token_through(monkeypatch: Any) -> None:
    # BE-0215: CLAUDE_CODE_OAUTH_TOKEN is the headless subscription credential the `claude` CLI reads,
    # not backend routing — so it must NOT be in _ROUTING_ENV and must reach the child unchanged. This
    # documents the contract so a future edit to _ROUTING_ENV can't silently start stripping it.
    assert claude_code.OAUTH_TOKEN_ENV == "CLAUDE_CODE_OAUTH_TOKEN"
    assert claude_code.OAUTH_TOKEN_ENV not in claude_code._ROUTING_ENV
    monkeypatch.setenv(claude_code.OAUTH_TOKEN_ENV, "sk-ant-oat01-headless")
    env = claude_code._child_env()
    assert env[claude_code.OAUTH_TOKEN_ENV] == "sk-ant-oat01-headless"


def test_auth_summary_is_a_fixed_subscription_statement(monkeypatch: Any) -> None:
    # Bajutsu drives the CLI from its configured provider, not the ambient env, so the summary is
    # fixed — it never inspects (nor narrates) any inherited backend routing.
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "1")
    summary = claude_code.auth_summary()
    assert "subscription login" in summary
    assert "Bedrock" not in summary and "ignoring" not in summary


def test_default_runner_bounds_the_cli_with_the_given_timeout(monkeypatch: Any) -> None:
    seen: dict[str, Any] = {}

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen.update(kwargs)
        return subprocess.CompletedProcess(cmd, 0, stdout="out", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert claude_code._default_runner(["claude"], ".", "prompt", timeout=60.0) == "out"
    assert seen["timeout"] == 60.0


def test_default_runner_keeps_a_reply_with_a_stray_byte(tmp_path: Path) -> None:
    # A strict decode would raise UnicodeDecodeError past the RuntimeError contract.
    script = "import sys; sys.stdout.buffer.write(b'ok \\xff')"
    out = claude_code._default_runner([sys.executable, "-c", script], str(tmp_path), "")
    assert out == "ok \N{REPLACEMENT CHARACTER}"


def test_default_runner_reports_a_hung_cli_as_a_bounded_error(monkeypatch: Any) -> None:
    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(RuntimeError, match="timed out after 60s"):
        claude_code._default_runner(["claude"], ".", "prompt", timeout=60.0)
