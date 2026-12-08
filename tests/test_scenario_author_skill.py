"""Tests for the bundled scenario-authoring skill and `bajutsu skill install` (BE-0330).

The bundle keeps verbatim copies of the docs pages it reads so an installed skill reads the grammar with no
network and no repository. Those copies are a mirror, not a fork: `docs/` stays the one source of
truth, so a copy that drifts from its page fails here and, through `make check`, blocks the change.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from bajutsu import __version__
from bajutsu.cli import app
from bajutsu.cli.commands.skill import BUNDLE, MARKER, install_bundle, protected_reason

ROOT = Path(__file__).resolve().parent.parent
# bundle name -> the docs page it mirrors
REFERENCES = {
    "config.md": "reference/config.md",
    "onboarding.md": "start/onboard-your-app.md",
    "scenario.md": "reference/scenario/README.md",
    "selectors.md": "reference/scenario/selectors.md",
    "steps-input.md": "reference/scenario/steps-input.md",
    "steps-app-device.md": "reference/scenario/steps-app-device.md",
    "steps-data.md": "reference/scenario/steps-data.md",
    "control-flow.md": "reference/scenario/control-flow.md",
    "waits.md": "reference/scenario/waits.md",
    "assertions.md": "reference/scenario/assertions.md",
    "glossary.md": "reference/glossary.md",
}

runner = CliRunner()


@pytest.mark.parametrize("name", REFERENCES)
def test_each_reference_is_a_byte_for_byte_copy_of_its_docs_page(name: str) -> None:
    page = REFERENCES[name]
    copy = (BUNDLE / "references" / name).read_bytes()
    assert copy == (ROOT / "docs" / page).read_bytes(), (
        f"bajutsu/scenario_author_skill/references/{name} drifted from docs/{page}; "
        f"re-copy it: cp docs/{page} bajutsu/scenario_author_skill/references/{name}"
    )


def test_the_bundle_holds_the_playbook_and_only_the_named_references() -> None:
    assert (BUNDLE / "SKILL.md").is_file()
    assert sorted(p.name for p in (BUNDLE / "references").iterdir()) == sorted(REFERENCES)


def test_the_playbook_names_every_self_check_in_order() -> None:
    """The four device-free checks are the skill's whole verdict, so none may silently drop out."""
    text = (BUNDLE / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\nname: bajutsu-scenario-author\n")
    checks = ["bajutsu lint ", "bajutsu audit ", "bajutsu trace --explain ", "--capabilities-only"]
    positions = [text.index(c) for c in checks]
    assert positions == sorted(positions)


def test_install_copies_the_bundle_and_marks_it(tmp_path: Path) -> None:
    dest = tmp_path / ".claude" / "skills" / "bajutsu-scenario-author"
    r = runner.invoke(app, ["skill", "install", "--dest", str(dest)])
    assert r.exit_code == 0, r.stdout
    assert (dest / "SKILL.md").read_bytes() == (BUNDLE / "SKILL.md").read_bytes()
    for name in REFERENCES:
        assert (dest / "references" / name).is_file()
    assert (dest / MARKER).read_text(encoding="utf-8") == f"bajutsu {__version__}\n"


def test_install_defaults_to_the_project_skills_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    r = runner.invoke(app, ["skill", "install"])
    assert r.exit_code == 0, r.stdout
    assert (tmp_path / ".claude/skills/bajutsu-scenario-author/SKILL.md").is_file()


def test_a_rerun_refreshes_a_prior_install_without_force(tmp_path: Path) -> None:
    """A re-run after an upgrade must replace the old bundle, stale files included."""
    dest = tmp_path / "skill"
    install_bundle(dest)
    (dest / "SKILL.md").write_text("stale", encoding="utf-8")
    (dest / "leftover.md").write_text("from an older bundle", encoding="utf-8")
    r = runner.invoke(app, ["skill", "install", "--dest", str(dest)])
    assert r.exit_code == 0, r.stdout
    assert (dest / "SKILL.md").read_bytes() == (BUNDLE / "SKILL.md").read_bytes()
    assert not (dest / "leftover.md").exists()


def test_an_unrelated_existing_destination_is_left_alone(tmp_path: Path) -> None:
    dest = tmp_path / "skill"
    dest.mkdir()
    (dest / "mine.md").write_text("hand-written", encoding="utf-8")
    r = runner.invoke(app, ["skill", "install", "--dest", str(dest)])
    assert r.exit_code == 1
    assert "--force" in r.stdout
    assert (dest / "mine.md").read_text(encoding="utf-8") == "hand-written"
    assert not (dest / "SKILL.md").exists()


def test_force_replaces_an_unrelated_destination(tmp_path: Path) -> None:
    dest = tmp_path / "skill"
    dest.write_text("a file in the way", encoding="utf-8")
    r = runner.invoke(app, ["skill", "install", "--dest", str(dest), "--force"])
    assert r.exit_code == 0, r.stdout
    assert (dest / "SKILL.md").is_file()


@pytest.fixture
def no_deletion(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make any removal a test failure, so a broken guard cannot delete a real directory."""

    def boom(*_a: object, **_k: object) -> None:
        raise AssertionError("a protected destination reached deletion")

    monkeypatch.setattr("bajutsu.cli.commands.skill.shutil.rmtree", boom)
    monkeypatch.setattr("bajutsu.cli.commands.skill.shutil.copytree", boom)


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A cwd two levels under tmp_path, with home pointed inside tmp_path too."""
    cwd = tmp_path / "work" / "proj"
    cwd.mkdir(parents=True)
    (cwd / "keep.txt").write_text("project file", encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: home))
    monkeypatch.chdir(cwd)
    return cwd


@pytest.mark.usefixtures("no_deletion")
@pytest.mark.parametrize(
    ("dest", "reason"),
    [
        (".", "the current directory"),
        ("..", "an ancestor of the current directory"),
        ("../..", "an ancestor of the current directory"),
        ("../../home", "the home directory"),
    ],
)
def test_force_refuses_a_destination_that_would_wipe_more_than_a_skill(
    project: Path, dest: str, reason: str
) -> None:
    r = runner.invoke(app, ["skill", "install", "--dest", dest, "--force"])
    assert r.exit_code == 1
    assert f"it is {reason}, even with --force" in r.stdout
    assert (project / "keep.txt").read_text(encoding="utf-8") == "project file"


@pytest.mark.usefixtures("no_deletion")
def test_a_planted_marker_does_not_unlock_the_current_directory(project: Path) -> None:
    (project / MARKER).write_text("bajutsu 0\n", encoding="utf-8")
    r = runner.invoke(app, ["skill", "install", "--dest", "."])
    assert r.exit_code == 1
    assert "the current directory" in r.stdout
    assert (project / "keep.txt").is_file()


@pytest.mark.usefixtures("no_deletion")
def test_a_filesystem_root_is_refused(project: Path) -> None:
    """Only the guard is exercised: `no_deletion` turns any removal into a failure first."""
    root = Path(project.anchor)
    assert protected_reason(root) == "a filesystem root"
    r = runner.invoke(app, ["skill", "install", "--dest", str(root), "--force"])
    assert r.exit_code == 1
    assert "a filesystem root" in r.stdout


def test_a_sibling_of_the_current_directory_is_still_replaceable(project: Path) -> None:
    sibling = project.parent / "other"
    sibling.mkdir()
    assert protected_reason(sibling) is None
    r = runner.invoke(app, ["skill", "install", "--dest", str(sibling), "--force"])
    assert r.exit_code == 0, r.stdout
    assert (sibling / "SKILL.md").is_file()


def test_skill_lands_in_the_claude_free_help_panel() -> None:
    panels = {group.name: group.rich_help_panel for group in app.registered_groups}
    assert panels["skill"] == "Claude-free (zero-config)"


def test_a_dangling_symlink_destination_is_replaceable_with_force(tmp_path: Path) -> None:
    dest = tmp_path / "skill"
    dest.symlink_to(tmp_path / "gone")
    assert runner.invoke(app, ["skill", "install", "--dest", str(dest)]).exit_code == 1
    r = runner.invoke(app, ["skill", "install", "--dest", str(dest), "--force"])
    assert r.exit_code == 0, r.stdout
    assert not dest.is_symlink()
    assert (dest / "SKILL.md").is_file()
