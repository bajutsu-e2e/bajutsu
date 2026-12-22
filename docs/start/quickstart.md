# Quickstart

This tutorial takes you from a clone to a first `PASS` on the web backend. It runs on macOS and
Linux, and on [Windows through WSL2](windows.md). It needs no device, and ends with a report you can open. See [concepts](../concepts.md) for the rules the
runner follows.

## Prerequisites

- [git](https://git-scm.com) and [uv](https://docs.astral.sh/uv/). uv installs Python 3.13 on demand ([`pyproject.toml`](../../pyproject.toml)).
- Network access for the first run, which downloads Chromium ([`web-deps`](../../demos/web/Makefile)).

## Steps

1. Clone the repository.

    ```bash
    git clone https://github.com/bajutsu-e2e/bajutsu && cd bajutsu
    ```

2. Install the web backend.

    ```bash
    uv sync --extra web
    ```

    Expected output ends with `+ playwright==<version>`.

3. Run the demo.

    ```bash
    make -C demos/web e2e
    ```

    The recipe first installs Chromium and serves the demo app locally.
    It runs the demo scenarios on two parallel browser contexts, except those tagged `network` or
    `stream` ([`e2e`](../../demos/web/Makefile)). Then it stops the server.
    The last line reads as follows.

    ```text
    PASS  /path/to/bajutsu/runs/20261208-124137/manifest.json
    ```

    The exit code is 0 on `PASS` and 1 on `FAIL` ([exit codes](../reference/outputs.md#exit-codes)).

4. Open `runs/<run-id>/report.html` in a browser, using the run id printed above.

    The run directory also holds `manifest.json`, `junit.xml`, and `ctrf.json`. See
    [outputs](../reference/outputs.md).

## If Chromium is not found

Run `uv run playwright install chromium` ([`web-deps`](../../demos/web/Makefile)). If browsers live elsewhere, set
`PLAYWRIGHT_BROWSERS_PATH=<dir>`, which Playwright reads.

## Run one scenario

Serve the demo app with `cd demos/web/app && python3 -m http.server 8787`. Then run this from
the repository root. It prints one `PASS  <path>/runs/<run-id>/manifest.json` line.

```bash
uv run bajutsu run --target web --backend web --config demos/web/demo.config.yaml \
  --no-network --scenario demos/web/scenarios/smoke.yaml
```

## Draft from source with Claude Code

`record` needs a running app. Before the app runs, a coding agent can draft from its source instead. Copy Bajutsu's Claude Code skill into the app's repository, then ask Claude Code to draft scenarios.

```bash
uv run bajutsu skill install   # writes .claude/skills/bajutsu-scenario-author/
```

The [skill](../../bajutsu/scenario_author_skill/SKILL.md) reads each `data-testid` attribute in the app's source. It drafts from those identifiers alone.
When a goal needs an element with no identifier, it reports the one to add. It never guesses a selector.
It then checks the draft with four commands that need no device.
They are `lint`, `audit`, `trace --explain`, and `doctor --capabilities-only`.

A draft that passes is well-formed, not yet passing.
A `bajutsu doctor` probe and a first `bajutsu run` decide that. See [skill install](../reference/cli-rerun-skill.md#skill-install) and [AI authoring](../guides/ai-authoring.md#draft-from-source-with-claude-code).

## Next

[Your first scenario](first-scenario.md) writes one and breaks it on purpose.

## References

- [`demos/web/Makefile`](../../demos/web/Makefile)
- [`bajutsu/run/cli.py`](../../bajutsu/run/cli.py)
- [`bajutsu/cli/commands/skill.py`](../../bajutsu/cli/commands/skill.py)
- [`bajutsu/scenario_author_skill/`](../../bajutsu/scenario_author_skill/SKILL.md)
- [`pyproject.toml`](../../pyproject.toml)
- [`bajutsu/common/report/`](../../bajutsu/common/report/)
