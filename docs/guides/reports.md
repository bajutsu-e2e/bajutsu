# Read and share run reports

Every `bajutsu run` writes `report.html` for people, plus `junit.xml` and `ctrf.json` for CI. This page covers reading, regenerating, and sharing the report. It also covers the commands that analyse run history.

## Read `report.html`

1. Find the run directory. The run prints `PASS <runs>/<runId>/manifest.json`, or `FAIL` with the same path.
2. Open `report.html` from that directory in a browser. Keep it beside the evidence files, because the video and screenshots load from there.
3. Open a scenario. Its row shows PASS or FAIL, the backend, the device, and the duration. The video player sits above the tabs.

| Tab | Shows | Appears |
|---|---|---|
| Result | Setup, steps, and cleanup with screenshots, element frames, and failure reasons, then the `expect` results. A toggle shows the scenario as a table or as YAML | Always |
| Environment | Device, OS, actuator, and ignored settings | Always |
| Network | Each exchange with headers and bodies | The run observed network traffic |
| Device Log | The device log for the scenario | The scenario captured `deviceLog` |
| App Trace | The app's timed spans | The scenario captured `appTrace` |

## Regenerate a report

`bajutsu report` rebuilds `report.html`, `junit.xml`, and `ctrf.json` from the stored `manifest.json`. Use it when a report is missing or out of date.

```bash
bajutsu report runs/<runId>
bajutsu report --all --runs runs
```

[outputs](../reference/outputs.md) describes each file.

## Feed CI and share

| File or command | Use |
|---|---|
| `junit.xml` | One test case per scenario. A failing one carries a `failure`. A cross-browser run names cases by engine |
| `ctrf.json` | The [CTRF](https://ctrf.io/) JSON format, for PR-comment and dashboard tools |
| `bajutsu run --zip` | Also writes `runs/<runId>.zip`, one artifact with the report and evidence |
| `bajutsu export <runId>` | Zips an existing run. `-o` sets the path and `--force` overwrites |
| `bajutsu run --evidence-store s3://bucket/prefix` | Uploads the run tree to S3 after the run. `gs://` targets GCS |
| `scripts/upload_run.py <run> --server <url>` | Uploads a run to a `bajutsu serve` and prints its report URL. Uses the standard library only. The key comes from `--key-file` or `BAJUTSU_SERVE_KEY` |
| `post-evidence` action | Posts a sticky pull request comment naming each failed scenario, with artifact links |

Inside GitHub Actions, `run` prints an `::error` annotation per failed scenario. It also adds a result table to the job summary. [ci](ci.md) shows the workflow.

## Analyse many runs

These commands read run history or the scenario files. They never run a scenario, never change a verdict, and exit 0 whatever they find. A missing input exits 2. Flags are in [cli](../reference/generated/cli.md).

| Command | Answers | Main flags |
|---|---|---|
| `bajutsu stats --runs runs` | Pass rate over time, durations, failure hotspots, volume | `--json`, `--html <file>` |
| `bajutsu flakiness --history runs` | Which scenarios flip verdict at the same content | `--window N`, `--json` |
| `bajutsu coverage --target <t>` | Which declared id namespaces the suite touches, and which it misses | `--runs`, `--crawl`, `--html`, `--json` |
| `bajutsu impact --target <t>` | Which steps a source change touches, read from `git diff` | `--range`, `--diff`, `--json` |
| `bajutsu audit <scenario>` | A determinism score, static by default | `--repeat K`, `--history <runs>` |
| `bajutsu trace <runDir>` | A text timeline of steps, network, and app trace | `--scenario` |

`trace --explain <scenario>` previews which `capturePolicy` rules would fire, without running anything. `flakiness` without `--history` reads the `bajutsu serve` database.
