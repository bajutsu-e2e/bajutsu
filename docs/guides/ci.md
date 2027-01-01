# Run Bajutsu in your app's CI

Run your scenarios on every pull request, keep the evidence, and let the exit code gate the merge. This page gives a minimal GitHub Actions workflow for web and for the iOS Simulator. It then covers the composite actions, artifacts, and scenario selection.

## What CI needs

- A config and scenarios in your repository ([onboard your app](../start/onboard-your-app.md)).
- Bajutsu installed on the runner. Clone it and sync with `uv`, as in the workflows below.
- Your app running when `run` starts. Start it in an earlier step, or declare `hooks.beforeRun` on the target ([config hooks](../reference/config-hooks.md)).
- No API key. `run` never calls a model ([concepts](../concepts.md)).

The codes are in the [command reference](../reference/cli.md#exit-codes).

| Exit code | Meaning |
|---|---|
| `0` | Every scenario passed |
| `1` | A scenario did not pass |
| `2` | The run could not start, for example a bad config, a bad flag, or no device |

## Web on Linux

```yaml
name: E2E (web)
on: [pull_request]
permissions:
  contents: read
  pull-requests: write
jobs:
  e2e:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v6
      - name: Install Bajutsu with the web backend
        run: |
          git clone --depth 1 https://github.com/bajutsu-e2e/bajutsu "$RUNNER_TEMP/bajutsu"
          uv sync --project "$RUNNER_TEMP/bajutsu" --extra web
          uv run --project "$RUNNER_TEMP/bajutsu" playwright install --with-deps chromium
      - name: Run scenarios
        run: |
          uv run --project "$RUNNER_TEMP/bajutsu" bajutsu run \
            --target web --backend web --config bajutsu.config.yaml
      - uses: bajutsu-e2e/bajutsu/.github/actions/post-evidence@main
        if: always()
```

## iOS Simulator on macOS

```yaml
name: E2E (iOS)
on: [pull_request]
permissions:
  contents: read
jobs:
  e2e:
    runs-on: macos-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v6
      - name: Install Bajutsu
        run: |
          git clone --depth 1 https://github.com/bajutsu-e2e/bajutsu "$RUNNER_TEMP/bajutsu"
          uv sync --project "$RUNNER_TEMP/bajutsu"
      - name: Build the app
        run: |
          xcodebuild -scheme MyApp -destination 'generic/platform=iOS Simulator' \
            -derivedDataPath build build
      - name: Boot a Simulator
        run: |
          udid=$(xcrun simctl list devices available -j \
            | jq -r '[.devices[][] | select(.name | startswith("iPhone"))][0].udid')
          xcrun simctl boot "$udid"
          xcrun simctl bootstatus "$udid" -b
      - name: Run scenarios
        run: |
          uv run --project "$RUNNER_TEMP/bajutsu" bajutsu run \
            --target myapp --backend xcuitest --config bajutsu.config.yaml
      - uses: actions/upload-artifact@v4
        if: always()
        with:
          name: bajutsu-run
          path: runs/
          if-no-files-found: ignore
```

Point `targets.myapp.subject.path` at the built `.app`. Pin each `uses:` to a commit SHA for a stable pipeline. [iOS](../start/ios.md) covers the target and runner settings. Android runs on `--backend adb` against an emulator you boot, and [android](../start/android.md) covers it.

## Parallelism and selection

The flags are in [`bajutsu run`](../reference/generated/cli.md#bajutsu-run).

| Flag | Effect |
|---|---|
| `--tag a,b` and `--exclude a,b` | Run or skip scenarios that carry any of these tags. Nothing selected exits 2 ([`run/cli.py`](../../bajutsu/run/cli.py)) |
| `--scenario <file>` | Run only these files. Repeat it for several. They share one warm runner |
| `--workers N` | Run scenarios on N devices or browser contexts at once |
| `--udid <id>` | Pick the Simulator. The default is `booted` |

To skip scenarios a change cannot affect, run `bajutsu impact` first. It reads the diff and lists the steps that reference a touched id, screen, or endpoint.

That covers `steps` plus the `setup`, `cleanup`, and `interrupts` phases, reported at step 0.

The result is advisory, and the exit code is 0 whatever it finds ([`impact.py`](../../bajutsu/analysis/cli/impact.py)).

```bash
bajutsu impact --target web --config bajutsu.config.yaml --range origin/main...HEAD --json > impact.json
jq -r '.complete' impact.json
jq -r '.affected[].step.scenario' impact.json | sort -u
```

Run the full suite when `complete` is `false`, because some changed file mapped to no known literal. The report names scenarios, not files, so map them to files yourself.

## Artifacts and annotations

- Upload `runs/` with `if: always()`. It holds `report.html`, `junit.xml`, `ctrf.json`, and the evidence ([outputs](../reference/outputs.md)).
- `--zip` writes one file for upload ([reports](reports.md#feed-ci-and-share)).
- Feed `runs/*/junit.xml` to any JUnit reporter. A failing scenario is a failing test case.
- Inside Actions, `run` prints an `::error` annotation per scenario that did not pass. A scenario that a cancel stopped gets `::warning` instead. It also adds a result table to the job summary ([`actions.py`](../../bajutsu/common/github/actions.py)).
- Read the report as in [reports](reports.md).

## Composite actions

The three actions below live under `.github/actions/` in the Bajutsu repository. Reference them as `bajutsu-e2e/bajutsu/.github/actions/<name>@<ref>`.

**[`post-evidence`](../../.github/actions/post-evidence/action.yml)** posts one sticky comment on the pull request. It lists each scenario that did not pass, with the step and the reason. It also links the uploaded evidence. It installs no Bajutsu and never changes the job result.

| Input | Default | Meaning |
|---|---|---|
| `run-dir` | `runs` | One run directory, or a root that holds several |
| `artifact-name` | `<workflow>-<job>` | Artifact name. A matrix job must add its matrix values |
| `retention-days` | `14` | Days GitHub keeps the artifacts |
| `upload` | `true` | `false` uploads nothing and links `artifact-url` |
| `artifact-url` | empty | An artifact you already uploaded, linked when `upload` is `false` |
| `issue-number` | The event's pull request | Without one, the action writes the job summary only |
| `comment-key` | `<workflow>-<job>` | Key of the sticky comment. A matrix job must add its matrix values |
| `max-failures` | `10` | Scenarios that did not pass, listed in full |

Its outputs are `artifact-url` and `artifact-name`. The remaining inputs are in [`action.yml`](../../.github/actions/post-evidence/action.yml).

**[`post-pr-artifact`](../../.github/actions/post-pr-artifact/action.yml)** publishes the run as a page in the pull request's Artifacts tab. The page lists every scenario and shows screenshots and videos in place. Each scenario section folds, and one that did not pass starts open. GitHub offers [pull request artifacts](https://docs.github.com/en/pull-requests/reference/pull-request-artifacts) as a preview. Each reader enables them under **Feature preview**.

Attaching files needs `contents: write`. Give that permission to a second job that runs no scenario:

```yaml
jobs:
  e2e:
    # … the job above, plus:
    outputs:
      name: ${{ steps.evidence.outputs.artifact-name }}
      url: ${{ steps.evidence.outputs.artifact-url }}
    steps:
      # …
      - uses: bajutsu-e2e/bajutsu/.github/actions/post-evidence@main
        id: evidence
        if: always()
  evidence:
    needs: e2e
    # A fork's token cannot publish, so skip there.
    if: >-
      ${{ !cancelled() && needs.e2e.outputs.name != '' &&
      github.event.pull_request.head.repo.full_name == github.repository }}
    runs-on: ubuntu-latest
    permissions:
      contents: write
      pull-requests: write
    steps:
      - uses: actions/download-artifact@v8
        with:
          name: ${{ needs.e2e.outputs.name }}
          path: runs
      - uses: bajutsu-e2e/bajutsu/.github/actions/post-pr-artifact@main
        with:
          artifact-url: ${{ needs.e2e.outputs.url }}
```

| Input | Default | Meaning |
|---|---|---|
| `run-dir` | `runs` | One run directory, or a root that holds several |
| `name` | `<workflow>-<job>` | Page name. Publishing the same name updates the page |
| `artifact-url` | empty | The whole-run artifact to link |
| `max-attachments` | `20` | Screenshots and videos attached in all, at most 50. Scenarios that did not pass come first |
| `max-video-mb` | `10` | A larger video is named but not attached. At most 100 |

It publishes on a `pull_request` event and on no other. When GitHub refuses a file, the action retries without videos, then without any file. The action never changes the job result. GitHub documents no expiry for the page or its files. The `retention-days` input of `post-evidence` does not bound them.

**[`bajutsu-e2e`](../../.github/actions/bajutsu-e2e/action.yml)** runs scenarios on an already booted Simulator with XCUITest and uploads `runs/`. It runs `uv sync --no-dev` in the workspace and refers to sibling actions by workspace path. Use it when the Bajutsu repository is the workspace root and in no other layout. In your own repository, call `bajutsu run` as above.

| Input | Default | Meaning |
|---|---|---|
| `scenarios` | required | Whitespace-separated scenario files. They run in one process |
| `target` | required | Target key in the config |
| `exclude` | empty | Tags to skip |
| `udid` | `booted` | Simulator device identifier |
| `backend` | `xcuitest` | Actuator backend |
| `config` | `bajutsu.config.yaml` | Config path |
| `log-predicate` | empty | `NSPredicate` that replaces the [default `deviceLog` filter](evidence.md#filter-the-ios-device-log), passed as `run --log-predicate`. `TRUEPREDICATE` applies no filter |
| `artifact-name` | `bajutsu-run` | Name of the uploaded artifact |

It outputs `artifact-url`, which you can pass to `post-evidence` with `upload: "false"`.

## References

- [`post-evidence`](../../.github/actions/post-evidence/)
- [`post-pr-artifact`](../../.github/actions/post-pr-artifact/)
- [`bajutsu-e2e`](../../.github/actions/bajutsu-e2e/)
- [`bajutsu/run/cli.py`](../../bajutsu/run/cli.py)
- [`actions.py`](../../bajutsu/common/github/actions.py)
- [`bajutsu/analysis/cli/impact.py`](../../bajutsu/analysis/cli/impact.py)
- [`bajutsu/common/report/`](../../bajutsu/common/report/)
