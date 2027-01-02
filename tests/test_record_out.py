"""Tests for where `record` writes, and the read-only-Git-source guard (BE-0063)."""

from __future__ import annotations

from pathlib import Path

import pytest
import typer
import yaml
from typer.testing import CliRunner

from bajutsu.cli import _shared as cli_shared
from bajutsu.cli import app
from bajutsu.cli._shared import _refuse_out_in_checkout
from bajutsu.common.agents.protocols import Observation, Proposal
from bajutsu.common.config import Effective, load_config, resolve
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.scenario import Assertion, Step
from bajutsu.record import cli as record_cli
from bajutsu.record.cli import _record_out_path, _secret_tokens


def _eff(scenarios: str) -> Effective:
    cfg = load_config(
        "targets:\n"
        "  x:\n"
        "    platform: ios\n"
        f"    subject: {{id: com.x}}\n"
        f"    paths: {{scenarios: {scenarios}}}\n"
    )
    return resolve(cfg, "x")


def test_record_no_out_and_no_scenarios_dir_exits_2() -> None:
    # With neither --out nor a configured scenarios dir there is nowhere to auto-name: a usage
    # error (exit 2), not a guess.
    eff = resolve(load_config("targets:\n  x:\n    platform: ios\n    subject: {id: com.x}\n"), "x")
    with pytest.raises(typer.Exit) as exc:
        _record_out_path(eff, "", "name", "goal", "x", checkout_root=None)
    assert exc.value.exit_code == 2


def test_record_out_explicit_path_is_used_as_is(tmp_path: Path) -> None:
    out = tmp_path / "scn.yaml"
    assert _record_out_path(_eff("e2e"), str(out), "name", "goal", "x", checkout_root=None) == out


def test_record_auto_names_under_the_configured_dir_for_a_local_config() -> None:
    # A local config keeps today's behavior: the auto-named file lands under the configured dir.
    p = _record_out_path(_eff("scn/dir"), "", "login", "goal", "x", checkout_root=None)
    assert p.parent == Path("scn/dir")


def test_record_auto_names_under_cwd_for_a_git_source(tmp_path: Path) -> None:
    # A Git source is read-only: with no --out the recorded scenario defaults under the current
    # directory, NOT under the configured scenarios dir (which is inside the SHA-keyed cache).
    checkout = tmp_path / "cache" / "co"
    eff = _eff(str(checkout / "e2e"))  # configured dir is inside the checkout
    p = _record_out_path(eff, "", "login", "goal", "x", checkout_root=checkout)
    assert not p.resolve().is_relative_to(checkout.resolve())  # not written into the cache
    assert p.parent == Path()  # under cwd


def test_record_out_inside_the_checkout_is_refused(tmp_path: Path) -> None:
    checkout = tmp_path / "co"
    inside = checkout / "e2e" / "scn.yaml"
    with pytest.raises(typer.Exit) as exc:
        _record_out_path(_eff("e2e"), str(inside), "n", "g", "x", checkout_root=checkout)
    assert exc.value.exit_code == 2


def test_refuse_out_in_checkout_allows_local_and_no_source(tmp_path: Path) -> None:
    # No Git source → never refuses. A path outside the checkout → allowed.
    _refuse_out_in_checkout(tmp_path / "x.yaml", None)
    _refuse_out_in_checkout(tmp_path / "out" / "x.yaml", tmp_path / "co")
    with pytest.raises(typer.Exit) as exc:
        _refuse_out_in_checkout(tmp_path / "co" / "x.yaml", tmp_path / "co")
    assert exc.value.exit_code == 2  # the exit-2 CLI contract used across this file


def test_record_auto_name_inside_the_checkout_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # If `record` is run from inside the materialized checkout (cwd under it), even the auto-named
    # (no --out) path would land in the read-only cache — it is refused, not silently written.
    checkout = tmp_path / "co"
    (checkout / "sub").mkdir(parents=True)
    monkeypatch.chdir(checkout / "sub")  # cwd is now inside the checkout
    with pytest.raises(typer.Exit) as exc:
        _record_out_path(_eff("e2e"), "", "n", "g", "x", checkout_root=checkout)
    assert exc.value.exit_code == 2


# --- _secret_tokens: resolving declared secrets from the environment (BE-0120) ---


def _eff_with_secrets(*names: str) -> Effective:
    decl = "".join(f"        - {n}\n" for n in names)
    return resolve(
        load_config(
            f"targets:\n  x:\n    platform: ios\n    subject: {{id: com.x}}\n    evidence:\n      secrets:\n{decl}"
        ),
        "x",
    )


def test_secret_tokens_maps_set_env_vars_to_their_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PASSWORD", "hunter2")
    monkeypatch.delenv("API_KEY", raising=False)  # declared but unset: not bindable, so skipped
    assert _secret_tokens(_eff_with_secrets("PASSWORD", "API_KEY")) == [
        ("hunter2", "${secrets.PASSWORD}")
    ]


def test_secret_tokens_skips_an_empty_value(monkeypatch: pytest.MonkeyPatch) -> None:
    # An empty env value has no literal to tokenize, and matching "" would splice the token
    # between every character — so a present-but-empty secret is skipped, not bound.
    monkeypatch.setenv("EMPTY", "")
    monkeypatch.setenv("REAL", "hunter2")
    assert _secret_tokens(_eff_with_secrets("EMPTY", "REAL")) == [("hunter2", "${secrets.REAL}")]


def test_secret_tokens_orders_longest_value_first(monkeypatch: pytest.MonkeyPatch) -> None:
    # Longest value first so a value that is a substring of another is substituted before it.
    monkeypatch.setenv("SHORT", "abc")
    monkeypatch.setenv("LONG", "abcdef")
    assert _secret_tokens(_eff_with_secrets("SHORT", "LONG")) == [
        ("abcdef", "${secrets.LONG}"),
        ("abc", "${secrets.SHORT}"),
    ]


class _TypingAgent:
    """Types the password, then finishes with a check — the model, scripted."""

    def __init__(self) -> None:
        self._turn = 0

    def next_action(self, observation: Observation) -> Proposal:
        self._turn += 1
        if self._turn == 1:
            step = {"type": {"text": "hunter2", "into": {"id": "password"}}}
            return Proposal(steps=[Step.model_validate(step)])
        return Proposal(
            done=True, expect=[Assertion.model_validate({"exists": {"id": "password"}})]
        )

    def plan(self, goal: str) -> list[str]:
        return []


@pytest.mark.parametrize(
    ("name_args", "written_name", "leased"),
    [
        ([], "log in with password PASSWORD.yaml", False),
        (["--name", "pw hunter2"], "pw PASSWORD.yaml", False),
        # A device lease supplies the secret only after the file was named, so the name keeps
        # what the user typed while the scenario is still masked.
        (["--name", "login"], "login.yaml", True),
    ],
)
def test_record_masks_a_secret_in_the_auto_named_file_and_the_console(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    name_args: list[str],
    written_name: str,
    leased: bool,
) -> None:
    # The file is named from --name, or from the goal without one, so a secret in either would
    # land in the path; the progress line quotes the goal too (issue #2994).
    monkeypatch.setattr("bajutsu.cli.load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "unused: the agent below is a fake")
    if leased:
        monkeypatch.delenv("PASSWORD", raising=False)

        def lease(_eff: Effective, udid: str) -> str:
            monkeypatch.setenv("PASSWORD", "hunter2")  # as `os.environ.update(lease.env)` does
            return udid

        monkeypatch.setattr(cli_shared, "_device_udid_or_exit", lease)
    else:
        monkeypatch.setenv("PASSWORD", "hunter2")
    field: base.Element = {
        "identifier": "password",
        "label": "Password",
        "traits": ["textField"],
        "value": None,
        "frame": (0.0, 0.0, 10.0, 10.0),
        "nativeZ": None,
    }
    driver = FakeDriver([field])
    monkeypatch.setattr(record_cli, "make_agent", lambda **_: _TypingAgent())
    monkeypatch.setattr(record_cli, "launch_driver", lambda *a, **k: (driver, None))
    scenarios = tmp_path / "scn"
    config = tmp_path / "bajutsu.config.yaml"
    config.write_text(
        "targets:\n"
        "  x:\n"
        "    platform: ios\n"
        "    subject: {id: com.x}\n"
        f"    paths: {{scenarios: {scenarios}}}\n"
        "    evidence:\n"
        "      secrets:\n"
        "        - PASSWORD\n",
        encoding="utf-8",
    )
    argv = ["record", "--goal", "log in with password hunter2", "--target", "x"]
    argv += ["--backend", "fake", "--no-system-alert-handling", "--config", str(config)]
    result = CliRunner().invoke(app, argv + name_args)

    assert result.exit_code == 0, result.output
    assert "hunter2" not in result.output
    written = list(scenarios.glob("*.yaml"))
    assert [p.name for p in written] == [written_name]
    text = written[0].read_text(encoding="utf-8")
    assert "hunter2" not in text
    # The scenario's own `name:` keeps the token the stem drops. It comes from the goal, not from
    # `--name`, so every case carries the masked goal.
    assert yaml.safe_load(text)[0]["name"] == "log in with password ${secrets.PASSWORD}"
    assert ("type", "hunter2") in driver.actions
