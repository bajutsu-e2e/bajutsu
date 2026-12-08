# Your first scenario

This tutorial writes a small scenario against the demo web app. You lint it, run it, and read
the report. You then break one assertion on purpose, read the error, and fix it. Finish the
[quickstart](quickstart.md) first so the web backend is available.

Source: [`bajutsu/run/cli.py`](../../bajutsu/run/cli.py), [`bajutsu/common/lint.py`](../../bajutsu/common/lint.py).
Also [`bajutsu/analysis/trace.py`](../../bajutsu/analysis/trace.py), [`bajutsu/common/report/`](../../bajutsu/common/report/).
Also [`bajutsu/common/drivers/playwright/`](../../bajutsu/common/drivers/playwright/).
Also [`bajutsu/common/scenario/`](../../bajutsu/common/scenario/).

## Steps

1. Serve the demo app in a second terminal. Leave it running.

    ```bash
    cd demos/web/app && python3 -m http.server 8787
    ```

2. Create a file named `my-first.yaml` in `demos/web/scenarios/`.

    ```yaml
    description: My first scenario — sign in and count one tap.
    scenarios:
      - name: sign in and tap once
        steps:
          - tap: { id: onboarding.start }
          - type: { text: "a@b.com", into: { id: auth.email } }
          - type: { text: "pw", into: { id: auth.password } }
          - tap: { id: auth.submit }
          - wait: { for: { id: home.title }, timeout: 5 }
          - tap: { id: counter.increment }
        expect:
          - exists: { id: home.title }
          - value: { sel: { id: counter.value }, equals: "1" }
    ```

    Each `id` is the `data-testid` of an element in the app. The `wait` blocks until the
    home screen exists, with no fixed pause ([waits](../reference/scenario/waits.md)). See [selectors](../reference/scenario/selectors.md).

3. Lint it. [`lint`](../../bajutsu/common/lint.py) reads the file and runs nothing.

    ```bash
    uv run bajutsu lint demos/web/scenarios/my-first.yaml
    ```

    ```text
    ok
    provenance: 0/6 step(s) carry `from:`
    ```

4. Run it from the repository root.

    ```bash
    uv run bajutsu run --target web --backend web --config demos/web/demo.config.yaml \
      --no-network --scenario demos/web/scenarios/my-first.yaml
    ```

    ```text
    PASS  /path/to/bajutsu/runs/20261208-124203/manifest.json
    ```

5. Open `runs/<run-id>/report.html` in a browser. The run id is in the `PASS` line.
   The run directory holds one folder per scenario, here `00-my-first/`.
   Each folder has a `stepN/` folder per step ([directory tree](../reference/outputs.md#directory-tree)).

6. Break the assertion. Change `equals: "1"` to `equals: "2"` and run step 4 again.

    ```text
    FAIL  /path/to/bajutsu/runs/20261208-124207/manifest.json
    ```

    The exit code is 1 ([exit codes](../reference/outputs.md#exit-codes)). The deterministic runner judged the run, and no model took part.

7. Read the error as a timeline with [`trace`](../../bajutsu/analysis/trace.py). Pass the run directory from the `FAIL` line.

    ```bash
    uv run bajutsu trace runs/<run-id>
    ```

    ```text
    bajutsu trace · run 20261208-124207 · FAIL · driver: playwright

    ▸ sign in and tap once   FAIL   [playwright]
      timeline:
          0.0s  ✓ tap        (0.07s)   tap (89.5781, 93) [coordinate] +0.06s
          ...
      expectations:
        ✓ exists   present: id='home.title'
        ✗ value    value equals='2': id='counter.value'   ✗ expected equals='2' but actual='1'
      failure: expect: expected equals='2' but actual='1'
    ```

    The steps all passed, and the one assertion shows the expected and the actual value.

8. Look at the evidence. `runs/<run-id>/00-my-first/step5/` holds `before.png`, `after.png`, and
   `elements.json` for the last step. `after.png` shows the page when the runner judged the assertion ([evidence files](../reference/outputs.md#evidence-files)).
   `result.json` in the scenario folder records every step ([directory tree](../reference/outputs.md#directory-tree)). See
   [evidence](../guides/evidence.md) and [outputs](../reference/outputs.md).

9. Fix it. Change `equals: "2"` back to `equals: "1"` and run step 4 again. The line starts with
   `PASS` again.

## Next

- [Cookbook](../guides/cookbook.md) has recipes for common tasks.
- [Onboard your app](onboard-your-app.md) points the same flow at your own app.
