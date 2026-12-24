"""The self-host images use the repository root as their build context, so `.dockerignore` alone
keeps secrets out of them."""

import re
from pathlib import Path

import pytest

_DOCKERIGNORE = Path(__file__).resolve().parents[1] / ".dockerignore"


def _regex(pattern: str) -> re.Pattern[str]:
    # The subset of Docker's matching this file uses: `**/` spans any number of directories
    # (including none), `*` and `?` stay inside one path segment, and `[...]` is a character class.
    stripped = pattern.rstrip("/")
    if re.search(r"\*\*(?!/)", stripped) or stripped.startswith("/"):
        raise ValueError(f".dockerignore pattern outside this matcher's subset: {pattern!r}")
    tokens = re.split(r"(\*\*/|\*|\?|\[[^\]]*\])", stripped)
    translated = {"**/": "(?:.*/)?", "*": "[^/]*", "?": "[^/]"}
    return re.compile(
        "".join(translated.get(t, t if t.startswith("[") else re.escape(t)) for t in tokens)
    )


def _excluded(path: str) -> bool:
    parts = path.split("/")
    prefixes = ["/".join(parts[: i + 1]) for i in range(len(parts))]
    excluded = False
    for raw in _DOCKERIGNORE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        rule = _regex(line.removeprefix("!"))
        # A rule that matches a directory covers everything beneath it; the last match wins.
        if any(rule.fullmatch(prefix) for prefix in prefixes):
            excluded = not line.startswith("!")
    return excluded


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        ".env.local",
        "deploy/self-host/.env",
        "deploy/self-host/.env.local",
        "demos/web/.env.production",
        ".envrc",
        "deploy/self-host/github-app.pem",
        ".claude/settings.local.json",
        "bajutsu.db-wal",
        "demos/web/runs/r/network.json",
        "demos/web/uploads/bundle.zip",
        ".aws/credentials",
        ".bajutsu/secrets.key",
        "deploy/self-host/.bajutsu/secrets.key",
        "bajutsu.db",
        "demos/provider-settings.json",
        "deploy/self-host/config/bajutsu.config.yaml",
    ],
)
def test_secret_bearing_files_stay_out_of_the_build_context(path: str) -> None:
    assert _excluded(path)


@pytest.mark.parametrize(
    "path",
    [
        "bajutsu/serve/__pycache__/x.cpython-313.pyc",
        "demos/web/.venv/bin/python",
        "demos/web/tmp/out.log",
    ],
)
def test_nested_caches_and_scratch_stay_out_of_the_build_context(path: str) -> None:
    assert _excluded(path)


@pytest.mark.parametrize("pattern", ["deploy/**", "deploy/**config", "/deploy"])
def test_matcher_refuses_a_pattern_it_cannot_model(pattern: str) -> None:
    with pytest.raises(ValueError, match="outside this matcher's subset"):
        _regex(pattern)


@pytest.mark.parametrize(
    "path",
    [
        ".env.example",
        "deploy/self-host/.env.example",
        "bajutsu/cli/dotenv.py",
        "bajutsu/common/config/__init__.py",
        "bajutsu/serve/uploads/__init__.py",
        "pyproject.toml",
    ],
)
def test_templates_and_sources_stay_in_the_build_context(path: str) -> None:
    assert not _excluded(path)
