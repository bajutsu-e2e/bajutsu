# Unit 8 — the parts of an iOS element read

Measured with `scripts/step_bench.py` over `elements-read.yaml` (a tap, a wait, then ten `assert`
steps that each read the tree): 30 repetitions, no warm-up, so the log holds only measured reads.
The variant's `cmd` starts the `bajutsu` of a scratch worktree at the same commit as the baseline
(`8ba7067a9`) plus an uncommitted change that appends the time of each part to a log:

- in the runner's `queryElements()`, the time of `app.snapshot()` and of the
  `safariViewService.state` read;
- in the driver, the time of the `/zorder` round trip.

The scratch worktree is not part of this change. The config is `showcase.bundled-runner.config.yaml`,
which has no `testRunner` path, so the run builds and uses the runner from that worktree. Raw log:
`unit8/parts.log`; benchmark report: `unit8/bench.md`. `elements_parts.py` summarizes both.

Conditions: iPhone 17 Pro, iOS 26.5 Simulator, macOS 27.2.1 on arm64. All 30 repetitions passed.

| part | reads | p50 (ms) | p90 (ms) | low–high (ms) | 95% CI of p50 (ms) |
|---|---|---|---|---|---|
| snapshot | 489 | 51.7 | 91.4 | 28.9–150.2 | 47.2–57.9 |
| svsState | 489 | 0.0 | 0.0 | 0.0–3.7 | 0.0–0.0 |
| zorder | 459 | 1.5 | 3.0 | 1.1–49.4 | 1.5–1.6 |
| GET /elements (transport) | 330 | 59.0 | 96.6 | 44.0–195.6 | 50.7–63.1 |

## Reading

- `app.snapshot()` is the read. Its median is 51.7 ms against 59.0 ms for the whole `GET /elements`
  transport, so it accounts for roughly 88 percent of the median. This is not the 34 ms of
  [BE-0105](../../BE-0105-xcuitest-single-snapshot-query/BE-0105-xcuitest-single-snapshot-query.md), which the [BE-0407](../../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) report read as the share of the snapshot: on this device the snapshot
  alone takes longer than that.
- The `safariViewService.state` read costs nothing measurable. Its median and its 95 percent interval
  are both 0.0 ms, and the largest of 489 reads is 3.7 ms. The cross-process query that [BE-0407](../../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) unit 9
  tried to gate is not where the time goes, so a new gate would have no saving to weigh against the
  risk that #2117 reverted.
- The `/zorder` round trip is small: 1.5 ms at the median and 49.4 ms at the worst read. It runs
  after a public tree read, outside the 59 ms.
- The transport column holds one value per step, and a step that reads more than once sums its reads,
  so that figure is an upper bound on a single read. The counts differ for that reason and the
  log was not matched read by read: 489 runner reads against 330 transport values.
