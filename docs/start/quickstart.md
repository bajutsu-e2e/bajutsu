# Quickstart

This tutorial takes you from a clone to a first `PASS` on the web backend. It runs on any OS, needs
no device, and ends with a report you can open. See [concepts](../concepts.md) for the rules the
runner follows.

## Prerequisites

- [git](https://git-scm.com) and [uv](https://docs.astral.sh/uv/). uv installs Python 3.13 on demand.
- Network access for the first run, which downloads Chromium.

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
    `stream`. Then it stops the server.
    The last line reads as follows.

    ```text
    PASS  /path/to/bajutsu/runs/20261208-124137/manifest.json
    ```

    The exit code is 0 on `PASS` and 1 on `FAIL`.

4. Open `runs/<run-id>/report.html` in a browser, using the run id printed above.

    The run directory also holds `manifest.json`, `junit.xml`, and `ctrf.json`. See
    [outputs](../reference/outputs.md).

## If Chromium is not found

Run `uv run playwright install chromium`. If browsers live elsewhere, set
`PLAYWRIGHT_BROWSERS_PATH=<dir>`.

## Run one scenario

Serve the demo app with `cd demos/web/app && python3 -m http.server 8787`. Then run this from
the repository root. It prints one `PASS  <path>/runs/<run-id>/manifest.json` line.

```bash
uv run bajutsu run --target web --backend web --config demos/web/demo.config.yaml \
  --no-network --scenario demos/web/scenarios/smoke.yaml
```

## Next

[Your first scenario](first-scenario.md) writes one and breaks it on purpose.
