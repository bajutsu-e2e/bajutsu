"""Tests for `hooks` annotations (`annotate` / `files`, BE-0546)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from bajutsu.common.capability.command_gate import CommandGate
from bajutsu.common.capability.command_policy import CommandExecution, CommandPolicy, NamedCommand
from bajutsu.common.config.schema.hook_command import HookCommand
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.evidence.sink import RunArtifactWriter
from bajutsu.common.runner import hook_commands as hc
from bajutsu.common.scenario import Redact

_RUN_ID = "20260101-000000"


def _script(tmp_path: Path, name: str, body: str) -> str:
    path = tmp_path / name
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(0o755)
    return str(path)


def _run(
    tmp_path: Path,
    entry: HookCommand,
    *,
    gate: CommandGate | None = None,
    named: dict[str, NamedCommand] | None = None,
    **context: object,
) -> tuple[hc.HookPhaseResult, Path]:
    """Run one `afterScenario` entry against a real run directory."""
    run_dir = tmp_path / "runs" / _RUN_ID
    raw = hc.raw_root(tmp_path / "runs", _RUN_ID)
    runner = hc.HookRunner(
        raw_dir=raw,
        base_dir=tmp_path,
        writer=RunArtifactWriter(run_dir, Redactor(Redact(), ["s3cr3t"])),
        gate=gate or CommandGate(),
        named_commands=named or {},
    )
    ctx = hc.HookContext(
        run_id=_RUN_ID,
        target="web",
        run_dir=run_dir,
        verdict="success",
        scenario_index=0,
        scenario_id="00-checkout",
        **context,  # type: ignore[arg-type]
    )
    return runner.run_list("afterScenario", [entry], ctx), run_dir


# A 0.5 s cap on the exiting cases times out on a loaded machine before `sh` even starts.
@pytest.mark.parametrize(
    ("body", "timeout", "exit_code", "timed_out"),
    [("exit 0", 30, 0, False), ("exit 3", 30, 3, False), ("sleep 5", 0.5, None, True)],
)
def test_the_ending_of_an_annotation_entry_fails_nothing(
    tmp_path: Path, body: str, timeout: float, exit_code: int | None, timed_out: bool
) -> None:
    entry = HookCommand(
        cmd=_script(tmp_path, "check.sh", body), annotate="Accessibility", timeout=timeout
    )
    result, _ = _run(tmp_path, entry)
    assert result.ok
    (record,) = hc.hook_record_dicts(result.records)
    assert record["annotate"] == "Accessibility"
    assert record.get("exitCode") == exit_code
    assert record.get("timedOut", False) == timed_out
    assert record["scenarioId"] == "00-checkout"
    assert "failure" not in record


@pytest.mark.parametrize(
    ("body", "why"),
    [
        ('echo "oops" > $BAJUTSU_OUTPUT; exit 3', "malformed $BAJUTSU_OUTPUT"),
        ('rm "$BAJUTSU_OUTPUT"', "could not be read"),
    ],
)
def test_a_broken_output_file_still_fails_an_annotation_entry(
    tmp_path: Path, body: str, why: str
) -> None:
    entry = HookCommand(cmd=_script(tmp_path, "check.sh", body), annotate="Layout")
    result, _ = _run(tmp_path, entry)
    assert not result.ok and why in result.reason


def test_an_annotation_entry_that_never_starts_still_fails(tmp_path: Path) -> None:
    entry = HookCommand(cmd=str(tmp_path / "missing"), annotate="Layout", files=["report.html"])
    (tmp_path / "report.html").write_text("stale", encoding="utf-8")
    result, _ = _run(tmp_path, entry)
    assert not result.ok and "could not start" in result.reason
    (record,) = result.records
    assert record.annotate == "Layout" and record.exit_code is None and record.files == ()


def test_a_refused_annotation_entry_still_fails(tmp_path: Path) -> None:
    gate = CommandGate(
        policy=CommandPolicy(source="uploaded", execution=CommandExecution(uploaded="deny"))
    )
    result, _ = _run(tmp_path, HookCommand(cmd="true", annotate="Layout"), gate=gate)
    assert not result.ok and "does not run" in result.reason
    assert result.records[0].annotate == "Layout"


def test_files_are_copied_with_text_masked_and_binaries_uninspected(tmp_path: Path) -> None:
    body = "echo token=s3cr3t > out.html; printf '\\000\\001' > shot.png; exit 1"
    entry = HookCommand(
        cmd=_script(tmp_path, "check.sh", body),
        annotate="A11y",
        files=["out.html", str(tmp_path / "shot.png")],
    )
    result, run_dir = _run(tmp_path, entry)
    text, binary = result.records[0].files
    assert text.stored == "annotations/afterScenario/web/00/0/0/out.html"
    assert "s3cr3t" not in (run_dir / text.stored).read_text()
    assert not text.uninspected
    assert binary.stored == "annotations/afterScenario/web/00/0/1/shot.png"
    assert (run_dir / binary.stored).read_bytes() == b"\x00\x01"
    assert binary.uninspected


def test_a_path_expands_bajutsu_variables(tmp_path: Path) -> None:
    entry = HookCommand(
        cmd=_script(tmp_path, "check.sh", 'echo ok > "w$BAJUTSU_WORKER.txt"'),
        annotate="A11y",
        files=["w$BAJUTSU_WORKER.txt", "w${BAJUTSU_WORKER}.txt", "$BAJUTSU_NOPE.txt"],
    )
    result, _ = _run(tmp_path, entry, worker=2)
    plain, braced, unset = result.records[0].files
    assert plain.stored is not None and plain.stored.endswith("/w2.txt")
    assert braced.stored is not None and braced.stored.endswith("/w2.txt")
    assert unset.stored is None and unset.reason == "$BAJUTSU_NOPE is not set for this entry"


def test_a_relative_path_starts_at_the_entry_s_cwd(tmp_path: Path) -> None:
    (tmp_path / "work").mkdir()
    entry = HookCommand(
        cmd=_script(tmp_path, "check.sh", "echo ok > out.txt"),
        cwd="work",
        annotate="A11y",
        files=["out.txt"],
    )
    result, _ = _run(tmp_path, entry)
    assert result.records[0].files[0].stored is not None


@pytest.mark.parametrize(
    ("make", "why"),
    [
        (lambda p: None, "no file at this path"),
        (lambda p: p.mkdir(), "only a regular file"),
        (lambda p: p.symlink_to("/etc/hosts"), "symbolic link"),
        (os.mkfifo, "only a regular file"),
    ],
)
def test_only_a_regular_file_is_collected(tmp_path: Path, make: object, why: str) -> None:
    make(tmp_path / "target")  # type: ignore[operator]
    entry = HookCommand(cmd="true", annotate="A11y", files=["target"])
    result, _ = _run(tmp_path, entry)
    assert result.ok
    (attached,) = result.records[0].files
    assert attached.stored is None and why in (attached.reason or "")


@pytest.mark.parametrize("mode", ["sandbox", "named"])
def test_files_are_not_collected_without_host_access(tmp_path: Path, mode: str) -> None:
    # A `use` entry still runs under these modes, but a config-named path must not be read.
    (tmp_path / "out.txt").write_text("ok", encoding="utf-8")
    script = tmp_path.parent / f"{tmp_path.name}-named.sh"
    script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    script.chmod(0o755)
    gate = CommandGate(
        policy=CommandPolicy(
            source="uploaded",
            execution=CommandExecution(uploaded=mode),  # type: ignore[arg-type]
        )
    )
    entry = HookCommand(use="review", annotate="A11y", files=["out.txt"])
    result, run_dir = _run(
        tmp_path, entry, gate=gate, named={"review": NamedCommand(path=str(script))}
    )
    assert result.ok, result.reason
    (attached,) = result.records[0].files
    assert attached.stored is None and mode in (attached.reason or "")
    assert not (run_dir / "annotations").exists()


@pytest.mark.parametrize(
    ("fields", "why"),
    [
        ({"cmd": "x", "annotate": ""}, "needs a name"),
        ({"cmd": "x", "annotate": None}, "needs a name"),
        ({"cmd": "x", "files": ["a"]}, "needs `annotate`"),
        ({"cmd": "x", "annotate": "n", "files": [" "]}, "empty path"),
    ],
)
def test_the_annotation_keys_are_checked_at_load(fields: dict[str, object], why: str) -> None:
    with pytest.raises(ValueError, match=why):
        HookCommand.model_validate(fields)


def test_a_component_s_use_entry_starts_at_the_component_directory(tmp_path: Path) -> None:
    (tmp_path / "parts").mkdir()
    (tmp_path / "parts" / "out.txt").write_text("ok", encoding="utf-8")
    entry = HookCommand.model_validate(
        {
            "use": "review",
            "annotate": "A11y",
            "files": ["out.txt"],
            "_origin": {"component": str(tmp_path / "parts" / "c.yaml")},
        }
    )
    # A named script may not live inside the config's directory.
    script = tmp_path.parent / f"{tmp_path.name}-component.sh"
    script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    script.chmod(0o755)
    result, _ = _run(tmp_path, entry, named={"review": NamedCommand(path=str(script))})
    assert result.ok, result.reason
    (attached,) = result.records[0].files
    assert attached.stored is not None, attached.reason


def test_a_masked_value_never_reaches_a_stored_file_name(tmp_path: Path) -> None:
    entry = HookCommand(
        cmd=_script(tmp_path, "check.sh", "echo ok > s3cr3t.txt"),
        annotate="A11y",
        files=["s3cr3t.txt"],
    )
    result, run_dir = _run(tmp_path, entry)
    (attached,) = result.records[0].files
    assert attached.stored is not None and "s3cr3t" not in attached.stored
    assert (run_dir / attached.stored).read_text(encoding="utf-8") == "ok\n"


def test_a_file_over_the_size_cap_is_not_collected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(hc, "_ATTACHMENT_MAX_BYTES", 4)
    (tmp_path / "fits.txt").write_text("1234", encoding="utf-8")
    (tmp_path / "over.txt").write_text("12345", encoding="utf-8")
    entry = HookCommand(cmd="true", annotate="A11y", files=["fits.txt", "over.txt"])
    result, _ = _run(tmp_path, entry)
    assert result.ok, result.reason
    fits, over = result.records[0].files
    assert fits.stored is not None
    assert over.stored is None and "larger than the 4-byte cap" in (over.reason or "")


def test_an_annotation_entry_stopped_by_a_cancel_records_the_cancel_not_a_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bajutsu.common.capability.route_tokens import report_annotations

    monkeypatch.setenv("BAJUTSU_CANCEL_GRACE", "5")
    monkeypatch.setattr(hc, "not_cancelled", lambda: True)  # a runner built now starts cancelled
    entry = HookCommand(
        cmd=_script(tmp_path, "check.sh", "sleep 5"), annotate="Accessibility", timeout=30
    )
    result, _ = _run(tmp_path, entry)
    (record,) = hc.hook_record_dicts(result.records)
    assert record["cancelled"] is True
    assert "timedOut" not in record
    (row,) = report_annotations([record])
    assert "cancelled" in str(row)
