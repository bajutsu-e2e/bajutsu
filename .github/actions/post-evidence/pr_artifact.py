"""Publish a finished Bajutsu run as a pull request artifact.

A pull request artifact is a Markdown document GitHub shows in the pull request's Artifacts tab. It
is not an Actions artifact. Like ``post_evidence``, whose manifest reader this script shares, it
needs the standard library only and transports a verdict the deterministic run already fixed.

GitHub's ``gh-pr-artifact`` binary does the publishing: it owns the upload handshake, which is
undocumented while the feature is in preview. Every setting arrives through ``PE_*`` environment
variables.
"""

from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import post_evidence as pe

# The extension refuses more files per publish, larger or empty files, and any other file type.
MAX_FILES = 50
MAX_IMAGE_MB = 10
MAX_VIDEO_MB = 100
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"})
VIDEO_SUFFIXES = frozenset({".mp4", ".mov", ".webm"})
# Far above any real run; it only keeps a runaway manifest from producing an unreadable page.
MAX_BODY_CHARS = 1_000_000
PUBLISH_TIMEOUT_S = 600


@dataclass
class MediaFile:
    """One screenshot or video: where it is on disk, and where the whole-run zip holds it."""

    label: str
    path: Path
    where: str


@dataclass
class Media:
    """The files one scenario shows, and those it has but that do not fit."""

    attached: list[MediaFile] = field(default_factory=list)
    omitted: list[MediaFile] = field(default_factory=list)


@dataclass
class Document:
    """Everything the renderer needs besides the runs themselves."""

    sha: str
    run_url: str
    zip_url: str
    updated_at: str  # passed in, so the renderer stays free of the clock


def artifact_name(raw: str) -> str:
    """Reduce a name to the characters GitHub accepts, starting and ending with a letter or digit."""
    name = re.sub(r"[^\w .-]+", "-", raw).strip(" .-_")
    return name or "bajutsu-run"


def ordered_scenarios(runs: list[pe.RunView]) -> list[tuple[pe.RunView, pe.ScenarioView]]:
    """Every readable scenario, failed ones first, so they win the limited attachment slots."""
    pairs = [(r, s) for r in runs if r.schema_ok for s in r.scenarios]
    return sorted(pairs, key=lambda pair: pair[1].ok)


def _last_screenshot(scenario: pe.ScenarioView) -> str | None:
    """The screen a passing scenario ended on."""
    shots = [
        str(a["name"])
        for s in scenario.steps
        for a in s.get("artifacts") or []
        if a.get("kind") == "screenshot" and a.get("name")
    ]
    return shots[-1] if shots else None


def _fits(item: MediaFile, max_video_mb: int) -> bool:
    video = item.label == "Video"
    suffixes = VIDEO_SUFFIXES if video else IMAGE_SUFFIXES
    limit = (min(max_video_mb, MAX_VIDEO_MB) if video else MAX_IMAGE_MB) * 1024 * 1024
    return item.path.suffix.lower() in suffixes and 0 < item.path.stat().st_size <= limit


def select_media(
    scenarios: list[tuple[pe.RunView, pe.ScenarioView]], max_files: int, max_video_mb: int
) -> list[Media]:
    """Pick each scenario's screenshot and video, in order, until ``max_files`` are attached."""
    budget = max(0, min(max_files, MAX_FILES))
    picked = []
    for run, scenario in scenarios:
        media = Media()
        shot = _last_screenshot(scenario) if scenario.ok else scenario.screenshot()
        for label, name in (("Screenshot", shot), ("Video", scenario.video())):
            if not name or not (run.path / name).is_file():
                continue
            item = MediaFile(label, run.path / name, f"{run.key}/{name}")
            if budget > 0 and _fits(item, max_video_mb):
                media.attached.append(item)
                budget -= 1
            else:
                media.omitted.append(item)
        picked.append(media)
    return picked


def stage_media(media: list[Media], dest: Path) -> list[Media]:
    """Copy every attached file under a unique plain name the Markdown can reference safely."""
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    staged = []
    for index, item in enumerate(media, start=1):
        copies = []
        for file in item.attached:
            target = dest / f"{index:03d}-{file.label.lower()}{file.path.suffix.lower()}"
            shutil.copy2(file.path, target)
            copies.append(MediaFile(file.label, target, file.where))
        staged.append(Media(copies, item.omitted))
    return staged


def _without(item: Media, label: str) -> Media:
    """The same media with every file of one kind named instead of attached."""
    dropped = [file for file in item.attached if file.label == label]
    return Media([f for f in item.attached if f.label != label], [*dropped, *item.omitted])


def _cell(text: str) -> str:
    """A code span that survives a table cell: one line, with its pipes escaped."""
    return pe.code(" ".join(text.split()), 200).replace("|", "\\|")


def _has_section(scenario: pe.ScenarioView, media: Media) -> bool:
    return not scenario.ok or bool(media.attached or media.omitted)


def _section(scenario: pe.ScenarioView, media: Media, zip_url: str, anchor: str) -> list[str]:
    icon = "✅" if scenario.ok else "❌"
    name = " ".join(scenario.name.split())
    name = name if len(name) <= 200 else name[:200] + "…"
    # HTML, not a heading, so the section folds; Markdown is not read inside `<summary>`, hence the
    # escape. A failed scenario starts open.
    tag = "<details>" if scenario.ok else "<details open>"
    out = [
        "",
        tag,
        f'<summary><a id="{anchor}"></a>{icon} <code>{html.escape(name)}</code></summary>',
    ]
    if not scenario.ok:
        out += ["", *pe.failure_reason(scenario)]
    for file in media.attached:
        # Alone in its paragraph: the extension turns a video embed into a player only there.
        out += ["", f"**{file.label}**", "", f"![{file.label}](./{file.path.name})"]
    for file in media.omitted:
        home = pe.link("the whole-run artifact", zip_url)
        out += [
            "",
            f"**{file.label}** is not attached. It is {pe.code(file.where, 300)} in {home}.",
        ]
    return [*out, "", "</details>"]


def render(
    runs: list[pe.RunView],
    scenarios: list[tuple[pe.RunView, pe.ScenarioView]],
    media: list[Media],
    doc: Document,
) -> str:
    """Render the whole document: verdict, a table of every scenario, then one section each."""
    lines = [f"# {pe.verdict_line(runs)}", ""]
    meta = (
        f"commit `{doc.sha[:7]}`" if doc.sha else "",
        pe.link("workflow run", doc.run_url) if doc.run_url else "",
        pe.link("whole run (zip)", doc.zip_url) if doc.zip_url else "",
        f"last updated {doc.updated_at}",
    )
    lines.append(" · ".join(m for m in meta if m))
    for notice in pe.run_notices(runs, doc.run_url):
        lines += ["", notice]
    if scenarios:
        lines += ["", "| Scenario | Result | Steps |", "|---|---|---|"]
        for number, ((_, s), item) in enumerate(zip(scenarios, media, strict=True), start=1):
            # Numbered, not named: two runs can hold one scenario name.
            cell = _cell(s.name)
            if _has_section(s, item):
                cell = f"[{cell}](#scenario-{number})"
            result = "✅ passed" if s.ok else "❌ failed"
            lines.append(f"| {cell} | {result} | {len(s.steps)} |")
    body = "\n".join(lines)
    truncated = len(body) > MAX_BODY_CHARS
    body = body[:MAX_BODY_CHARS]
    # A section goes in whole or not at all: cutting inside one leaves its fold open over the
    # notice, and app text in a failure reason makes the tags unsafe to search for afterwards.
    for number, ((_, scenario), item) in enumerate(zip(scenarios, media, strict=True), start=1):
        if truncated or not _has_section(scenario, item):
            continue
        section = _section(scenario, item, doc.zip_url, f"scenario-{number}")
        longer = "\n".join([body, *section])
        truncated = len(longer) > MAX_BODY_CHARS
        if not truncated:
            body = longer
    body = body.rstrip() + "\n"
    if truncated:
        body += "\n…document truncated.\n"
    return body


def publish(pr_url: str, name: str, sha: str, body: Path, files: list[Path]) -> str | None:
    """Create or update the artifact. Returns the reason it failed, or ``None``."""
    command = [pe.env("PUBLISHER"), "publish", pr_url, "--name", name, "--body-file", str(body)]
    if sha:
        command += ["--commit", sha]
    for path in files:
        command += ["--attach", str(path)]
    try:
        done = subprocess.run(
            command, capture_output=True, text=True, timeout=PUBLISH_TIMEOUT_S, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"{type(exc).__name__}: {exc}"
    if done.returncode == 0:
        return None
    return " ".join((done.stdout + " " + done.stderr).split()) or f"exit {done.returncode}"


def _main() -> int:
    runs = pe.load_runs(Path(pe.env("RUN_DIR", "runs")))
    pr_url = pe.env("PR_URL")
    if not pr_url:
        pe.warn("no pull request to publish to; nothing was published")
        return 0
    scenarios = ordered_scenarios(runs)
    work = Path(os.environ.get("RUNNER_TEMP", ".")) / "post-pr-artifact"
    media = stage_media(
        select_media(scenarios, pe.env_int("MAX_FILES", 20), pe.env_int("MAX_VIDEO_MB", 10)), work
    )
    doc = Document(
        sha=pe.env("SHA"),
        run_url=pe.workflow_run_url(),
        zip_url=pe.env("ARTIFACT_URL"),
        updated_at=datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
    )
    name = artifact_name(pe.env("NAME"))
    body = work / "report.md"
    # A file refused before upload stops the publish with nothing saved; one that fails during upload
    # leaves a page with broken embeds. Either way, retry with less: a video is the likeliest to be
    # refused (the size limit depends on the plan), and the text needs no `contents: write`.
    attempts = [media]
    for label in ("Video", "Screenshot"):
        if any(file.label == label for item in attempts[-1] for file in item.attached):
            attempts.append([_without(item, label) for item in attempts[-1]])
    error: str | None = None
    for attempt in attempts:
        if error:
            pe.warn(f"could not attach every file ({error}); retrying with fewer")
        body.write_text(render(runs, scenarios, attempt, doc), encoding="utf-8")
        files = [file.path for item in attempt for file in item.attached]
        error = publish(pr_url, name, doc.sha, body, files)
        if error is None:
            break
    if error:
        pe.warn(f"could not complete the pull request artifact ({error})")
    else:
        sys.stdout.write(f"Pull request artifact {name!r} published to {pr_url}.\n")
    return 0


if __name__ == "__main__":
    sys.exit(pe.guarded("pr-artifact", _main)())
