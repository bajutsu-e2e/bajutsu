# Read and share run reports

Every `bajutsu run` writes `report.html` for people, plus `junit.xml` and `ctrf.json` for CI. This page covers reading, regenerating, and sharing the report. It also covers the commands that analyse run history.

## Read `report.html`

The tabs come from [`panels.py`](../../bajutsu/common/report/panels.py).

1. Find the run directory. The run prints `PASS <runs>/<runId>/manifest.json`, or `FAIL` with the same path.
2. Open `report.html` from that directory in a browser. Keep it beside the evidence files, because the video and screenshots load from there.
3. Open a scenario ([`html.py`](../../bajutsu/common/report/html.py)). Its row shows the verdict, the backend, the device, and the duration. A scenario that did not pass also shows its `failure` text there. The video player sits above the tabs.

| Tab | Shows | Appears |
|---|---|---|
| Result | Setup, steps, and cleanup with screenshots, element frames, and reasons a step did not pass, then the `expect` results. A toggle shows the scenario as a table or as YAML | Always |
| Environment | Device, OS, actuator, and ignored settings | Always |
| Network | Each exchange with headers and bodies | The run observed network traffic |
| Device Log | The device log for the scenario | The scenario captured `deviceLog` |
| App Trace | The app's timed spans | The scenario captured `appTrace` |

A multi-target scenario splits the Network, Device Log, and App Trace tabs by target. Each tab carries its target's name. The Result tab places every target's exchanges among the steps in the order they happened. Every row's time counts from its own target's recording, so two targets' times do not compare. A device group shares one Network tab. It carries no name and counts from the primary's recording ([`panels.py`](../../bajutsu/common/report/panels.py)).

## Cancelled runs

A scenario whose `failure` starts with `cancelled` shows `CANCELLED` instead of `FAIL`. The run shows `CANCELLED` when no scenario stopped for another reason ([`manifest.py`](../../bajutsu/common/report/manifest.py)). The report's `only failures` toggle hides a cancelled scenario. The web UI run list marks a cancelled run and offers a **Cancelled** filter. A collection cell reads `cancelled` by the scenario rule, and the live job status by the run rule. In GitHub Actions the cancelled scenario is a `::warning` annotation, not an `::error`. The manifest's `ok`, the exit code, `junit.xml`, and `ctrf.json` still count it as not passed.

History views treat a cancel as no result:

- [`stats`](#analyse-many-runs), [`flakiness`](#analyse-many-runs), and `audit --history` skip a cancelled scenario.
- `stats` keeps a cancelled run out of its run totals and reports that count apart.
- The `bajutsu serve` database marks a cancel when it records the run. A row without the mark counts as not passed.

## Aborted runs

An aborted run still counts against the pass rate. A scenario it never finished carries `did not finish: the run aborted`. `stats`, `flakiness`, and `audit --history` skip that scenario.

## Regenerate a report

[`bajutsu report`](../reference/generated/cli.md#bajutsu-report) rebuilds `report.html`, `junit.xml`, and `ctrf.json` from the stored `manifest.json`. Use it when a report is missing or out of date.

```bash
bajutsu report runs/<runId>
bajutsu report --all --runs runs
```

[outputs](../reference/outputs.md) describes each file.

## Feed CI and share

| File or command | Use |
|---|---|
| [`junit.xml`](../../bajutsu/common/report/manifest.py) | One test case per scenario. A failing one carries a `failure`. Characters XML 1.0 forbids, such as a terminal colour escape in a step's reason, become `U+FFFD`, so the file always parses. A cross-browser run names cases by engine |
| [`ctrf.json`](../../bajutsu/common/report/ctrf.py) | The [Common Test Report Format (CTRF)](https://ctrf.io/) JSON format, for PR-comment and dashboard tools |
| [`bajutsu run --zip`](../reference/generated/cli.md#bajutsu-run) | Also writes `runs/<runId>.zip`, one artifact with the report and evidence |
| [`bajutsu export <runId>`](../reference/generated/cli.md#bajutsu-export) | Zips an existing run. `-o` sets the path and `--force` overwrites |
| [`bajutsu run --evidence-store s3://bucket/prefix`](../reference/generated/cli.md#bajutsu-run) | Uploads the run tree to S3 after the run. `gs://` targets Google Cloud Storage (GCS) |
| [`scripts/upload_run.py <run> --server <url>`](../../scripts/upload_run.py) | Uploads a run to a `bajutsu serve` and prints its report URL. Uses the standard library alone. The key comes from `--key-file` or `BAJUTSU_SERVE_KEY` |
| [`post-evidence`](../../.github/actions/post-evidence/post_evidence.py) action | Posts a sticky pull request comment naming each scenario that did not pass, with artifact links |
| [`post-pr-artifact`](../../.github/actions/post-evidence/pr_artifact.py) action | Publishes a page in the pull request's Artifacts tab, with screenshots and videos shown in place ([ci](ci.md#composite-actions)) |

[ci](ci.md) shows the GitHub Actions workflow and its annotations.

## Analyse many runs

These commands read run history or the scenario files. They never change a verdict and exit 0 whatever they find. The `audit --repeat` command alone runs a scenario. A missing input exits 2. Flags are in [cli](../reference/generated/cli.md).

| Command | Answers | Main flags |
|---|---|---|
| [`bajutsu stats --runs runs`](../reference/generated/cli.md#bajutsu-stats) | Pass rate over time, durations, error hotspots, volume | `--json`, `--html <file>` |
| [`bajutsu flakiness --history runs`](../reference/generated/cli.md#bajutsu-flakiness) | Which scenarios flip verdict at the same content | `--window N`, `--json` |
| [`bajutsu coverage --target <t>`](../reference/generated/cli.md#bajutsu-coverage) | Which declared id namespaces the suite touches, and which it misses | `--runs`, `--crawl`, `--html`, `--json` |
| [`bajutsu impact --target <t>`](../reference/generated/cli.md#bajutsu-impact) | Which steps a source change touches, read from `git diff` | `--range`, `--diff`, `--json` |
| [`bajutsu audit <scenario>`](../reference/generated/cli.md#bajutsu-audit) | A determinism score, static by default | `--repeat K`, `--history <runs>` |
| [`bajutsu trace <runDir>`](../reference/generated/cli.md#bajutsu-trace) | A text timeline of steps, network, and app trace | `--scenario` |

`trace --explain <scenario>` previews which `capturePolicy` rules would run, without running anything. `flakiness` without `--history` reads the `bajutsu serve` database.

## References

- [`bajutsu/common/report/`](../../bajutsu/common/report/)
- [`bajutsu/analysis/`](../../bajutsu/analysis/)
- [`bajutsu/cli/commands/report.py`](../../bajutsu/cli/commands/report.py)
- [`scripts/upload_run.py`](../../scripts/upload_run.py)
- [`.github/actions/post-evidence/`](../../.github/actions/post-evidence/)
- [`bajutsu/run/cli.py`](../../bajutsu/run/cli.py)
