**English** · [日本語](BE-0586-ios-prestart-video-and-log-capture-ja.md)

# BE-0586 — Start the iOS per-scenario video and device log before the app launches, and start and stop them together

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0586](BE-0586-ios-prestart-video-and-log-capture.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **In progress** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0586%22) |
| Implementing PR | [#3285](https://github.com/bajutsu-e2e/bajutsu/pull/3285) |
| Topic | Platform support |
| Related | [BE-0346](../BE-0346-video-timing-sync/BE-0346-video-timing-sync.md), [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md), [BE-0291](../BE-0291-xcuitest-runner-reuse-across-scenarios/BE-0291-xcuitest-runner-reuse-across-scenarios.md), [BE-0520](../BE-0520-stalled-video-note-on-red-result/BE-0520-stalled-video-note-on-red-result.md) |
<!-- /BE-METADATA -->

## Introduction

This item shortens the scenario switch on the iOS Simulator. Today the runner starts the scenario video and the device log late. It waits until the app has launched and passed its readiness wait. Each start then waits for its recorder's first signal, one after the other.

We move both starts in front of the app launch, so the waits overlap the launch. We also start the two captures together and stop them together. A target opts in under `targets.<name>.evidence`, and the default keeps today's footage.

Moving the video start changes the video, because the recording now opens before the app does. The item settles how step offsets stay correct and what the extra footage means for reports. It also settles how the start orders against the launch and how a missed start surfaces.

## Motivation

A scenario switch on a warm runner takes about 4.9 seconds. The measurement ran the showcase suite on an iPhone 17 Pro Simulator with iOS 27.3. The suite has 11 scenarios in 4 files. The run used `--no-erase` and `--touch-markers`. The 10 scenario boundaries took 56 of the 94 seconds of the run.

Evidence start takes about 0.84 seconds of each boundary, after the readiness wait. Three calls make it up:

1. `simctl io <udid> enumerate` finds the lit display in about 0.2 seconds.
2. `simctl io recordVideo` starts. The runner polls its stderr for `Recording started` every 0.05 seconds, up to 5 seconds.
3. `simctl spawn log stream` starts, and the runner waits for its first output byte. The ceiling is 10 seconds.

`FileSink.start_scenario_intervals` runs these steps in sequence. `finish_scenario_intervals` stops the captures in sequence too. Each device log stop also runs one `lsof` check for an orphaned `log` process. Both start waits are pure I/O. Neither depends on the app, so neither has to follow the launch.

Android already starts ahead of the launch. `AndroidEnvironment._prestart_video` starts `screenrecord` before `am start`. The sink adopts the running interval at scenario start. The Android recording then spans the cold start.

[BE-0346](../BE-0346-video-timing-sync/BE-0346-video-timing-sync.md) left the same change on iOS out of scope. It called the change a separate design question. Launch footage would cost latency on the critical path. This item answers with a measurement. The evidence start costs 0.84 seconds per warm boundary today. The prestart recovers the part that overlaps the launch, which is the video's confirmation wait. The `enumerate` call and the log's first-byte wait stay ahead of the launch request. Unit 1 splits the 0.84 seconds across the three calls before this item claims a figure. A cold respawn follows every third warm resume by default, so 8 of the 10 boundaries are warm. Overlapping the stops saves up to 2 seconds more.

A reader can check three outcomes after the change ships:

- With a target opted in, the showcase boundary drops by the part of the start that overlaps launch.
- A scenario's `deviceLog` holds the lines the app wrote while it launched.
- A step's seek offset in `report.html` lands on the frame that shows the step.

The benchmark of [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md) measures step latency inside a scenario. The cost here sits between scenarios, so unit 1 adds the boundary timing that proves the saving.

[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) cut the same kind of cost per step. [BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md) supplies the call trace that located this cost. [BE-0291](../BE-0291-xcuitest-runner-reuse-across-scenarios/BE-0291-xcuitest-runner-reuse-across-scenarios.md) made the warm switch possible. [BE-0290](../BE-0290-xcuitest-default-ios-backend/BE-0290-xcuitest-default-ios-backend.md) made XCUITest the iOS backend this item changes.

## Detailed design

The design makes six decisions, and the units at the end deliver them.

### Where the prestart sits

The XCUITest warm resume prepares the Simulator, ends the old app, and launches the new one. The prestart spawns the captures once the old app ends. The spawn precedes the launch request. Android places its prestart alike: after its preconditions, before `am start`.

The placement is a trade. A spawn at the top of the resume would overlap more work. It would also film the reinstall and the previous app's teardown, and it would log them. The late spawn keeps the footage and the log to this scenario's own launch.

The pool passes `record_video_dir` into `start` today. Android and web use it. The pool withholds it from XCUITest, where `records_video_up_front()` is false. We flip that gate when the target opts in. We widen the argument into a staging directory and a kind set. Staging files carry the udid, as Android's carry the serial.

`prestarted_intervals` returns the running intervals. The sink adopts them through `intervals.adopt`. A prestart that never reaches adoption must not leak. Three paths stop their captures and delete the staging files. They are a warm resume that errors, a readiness gate that errors, and a kind skipped as unavailable. A Simulator records one video at a time, so a leaked recorder blocks the next scenario.

The prestart applies to the warm path alone. A cold spawn launches the app inside the `xcodebuild` test runner. That boot shows nothing worth filming, so a cold spawn keeps the on-demand start. The default budget allows three warm resumes between cold respawns. CI sets it to one. The saving scales with the warm share.

The scenario and the config baseline fix the set of kinds before launch, via `requested_intervals`. A kind that a later step requests keeps its on-demand start.

### Step offsets into the video

[BE-0346](../BE-0346-video-timing-sync/BE-0346-video-timing-sync.md) already resolves the anchor from the finished recording. `_resolve_video_start_offset` prefers `Interval.measured_start`. That value is the stop instant minus the duration the file states. The function trusts a negative offset, as on Android and web. The report floors a step that lands before the first frame at zero.

`intervals.adopt` carries `true_start`, `spawned_at`, and `measure_origin` forward. A recording that opens before `scenario_start` is a case the anchor handles. The step loop and `video_anchor_s` need no change.

Two parts need a change. The first is the `true_start` stamp. Today `await_stderr` returns the instant it finds the line. A confirmation that waits until adoption finds the line seconds after the recorder wrote it. The stamp then sits later than the true start. The function trusts a negative offset without a warning. The fix reads stderr in a reader that stamps the arrival of the line. The confirmation returns that stamp whenever the caller asks.

The second is the fallback. With no readable duration and no confirmed start, the offset falls to zero. Zero is close when the recording opens a moment before `scenario_start`. Zero misses by the whole launch when the recording opens seconds ahead. An `Interval` gains a flag that marks adoption. For an adopted interval the fallback becomes `spawned_at`, which needs no confirmation. The recorder opens a fraction of a second after it.

### What launch footage means for reports and baselines

- **Visual baselines.** A `visual` assertion compares a screenshot with a stored image. No baseline reads the video, so baselines stay as they are.
- **Touch markers.** The in-app markers draw at the touches the app receives. The launch footage holds no touch, so it holds no marker.
- **Report playback.** Seek offsets stay correct through the anchor above. The player starts at the first frame, which now shows the launch. A viewer sees the launch for a couple of seconds before the first step.
- **The opening frames and lines.** The recorder opens on whatever is on screen at the spawn. That can be the home screen, or the last screen of the previous scenario. The device log opens with the lines of the same moment. No scrubber reads the recording, and [BE-0151](../BE-0151-screenshot-secret-capture-warning/BE-0151-screenshot-secret-capture-warning.md) already warns about it. The documentation names these cases, and they are one reason the behavior is opt-in.

### Opt-in per target

The prestart is a config key, never app-specific code. A target lists the kinds under `targets.<name>.evidence`, for example `prestart: [video, deviceLog]`. The kinds are `video` and `deviceLog`, the two the ordering below settles. `appTrace` keeps its on-demand start until an item settles the same questions for it. The default is the empty list, and a target's value replaces the one in `defaults.evidence`.

The key holds on the iOS Simulator. Android and web start the video before launch already, and Android's device log has no prestart. The config validation refuses the key on those targets, following the settings table of [BE-0467](../BE-0467-environment-specific-settings/BE-0467-environment-specific-settings.md). A key never promises what its backend does not do.

The default stays empty for one reason. An iOS target's videos and logs have never held launch footage. Reports, golden files, and artifact size budgets depend on that. A later item can flip the default once opted-in suites show no regression. The showcase config opts in, so the dogfood suite exercises the path.

Two parts of the speedup need no opt-in, because they change timing and not content. The start waits of the on-demand captures overlap each other, and the stops overlap each other. These ship as defaults.

### Ordering in the start and the stop

The start has two phases.

1. **Spawn.** The environment spawns the captures back to back. A spawn forks the child and returns. The step needs no thread.
2. **Confirm.** The log stream must attach before the launch request. Otherwise the first launch lines go missing. The environment waits for the log's first byte before it requests the launch. The ten-second ceiling bounds that wait, and the video recorder starts meanwhile. The video confirmation moves to adoption. Its five-second ceiling counts from the spawn instant. The arrival stamp keeps the anchor exact.

The first byte is the nearest signal the log stream offers, and it may precede the subscription. Unit 5 begins with a spike on a Simulator. The spike emits a line right after the first byte and checks that the line reaches the file. If it does not, the unit adds a marker line that the stream must show before the launch.

The start must not hide a miss. A log stream may write no byte, or its process may exit. The launch still goes ahead, because evidence never blocks a scenario. A non-passing result carries a note. It travels through the channel that [BE-0520](../BE-0520-stalled-video-note-on-red-result/BE-0520-stalled-video-note-on-red-result.md) built for a stalled video start. The note text names the log. The note leaves alone the lease flag that the recovery of [BE-0354](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement.md) reads. A passing scenario keeps the logger warning.

The stop signals the video (`SIGINT`) and the log (`SIGTERM`) together, then waits for both. `Proc.stop` signals and waits in one call today, so unit 3 splits it into a signal and a wait. The split passes through `Interval.stop`, the adopt relocation, and the following recorder.

One `lsof` call then names the orphaned `log` processes of the scenario's log files. That list includes the raw `appTrace` file. The call gets existing paths. It runs after every `log` process stops. It also runs before any transform reads its file. The `appTrace` parse then never reads a file that an orphan still appends to. It matches processes named `log`, so it cannot signal the recorder.

Per-interval error handling stays, and a fault drops that artifact alone. The artifact list keeps the order of the requested kinds. The manifest stays deterministic.

### A recording that never reports started

The behavior stays and the timing changes. A recorder that has not written `Recording started` by the ceiling logs a warning. It also runs the stall capture of [BE-0361](../BE-0361-ios-ci-simulator-diagnostics/BE-0361-ios-ci-simulator-diagnostics.md) and the `on_video_start_stall` callback once per scenario. It leaves `start_confirmed` false.

The stall capture must sample the Simulator while the stall persists. `start_video` runs it inside the wait today. A deferred confirmation would sample after the launch and the readiness wait. Unit 2 arms a timer at the spawn that runs the capture at the ceiling. The arrival of the line cancels the timer. A stop that abandons the prestart before adoption cancels it too. The `start_confirmed` verdict alone waits for adoption.

A recorder whose process has exited ends the wait at once, so it no longer spends the whole ceiling. In both cases the anchor falls back to the measured duration, then to `spawned_at`. The scenario never fails on evidence.

A foldable posture change follows today's rule. `_FollowingRecorder` moves to the lit display when a posture step runs. The prestart picks the display that is lit at spawn.

### Out of scope

`lit_display` asks `simctl io enumerate` at every start. Caching that answer per lease is a small, independent change. [Issue #3093](https://github.com/bajutsu-e2e/bajutsu/issues/3093) tracks it, and this item does not absorb it. The prestart reads the same function, so it gains when that issue lands.

The other findings of the same investigation stay in their own issues: [#3091](https://github.com/bajutsu-e2e/bajutsu/issues/3091), [#3092](https://github.com/bajutsu-e2e/bajutsu/issues/3092), and [#3094](https://github.com/bajutsu-e2e/bajutsu/issues/3094).

### Glossary

- **Prestart.** Starting a scenario-wide capture before the app launches. The evidence and reporting glossary page holds it, next to the entry for an interval capture.
- **`evidence.prestart`.** The target key that lists the kinds an iOS Simulator target prestarts. The configuration glossary page holds it.

### Units

1. **Boundary timing.** Attribute a scenario switch to its phases, so the saving has a baseline.
2. **Two-phase start.** Return from the spawn without waiting. Stamp the start line's arrival, mark adopted intervals, and anchor at `spawned_at`.
3. **Prestart on the warm path.** Spawn before launch, adopt the intervals, and split `Proc.stop`. Clean up on error.
4. **Config key.** Add `evidence.prestart` with its validation, and opt the showcase config in.
5. **Ordering and defaults.** Run the spike, confirm the log first, and overlap the on-demand captures. Batch `lsof`.
6. **Miss disclosure.** Add the log note to a non-passing result, and end the video wait at recorder exit.
7. **Documentation.** Update the evidence guide, the config reference, and the glossary with the behavior.

## Alternatives considered

- **Prestart for every target, with no key.** Android works this way, so iOS would match it. This option changes the video and log of every existing iOS suite at once. The key lets a suite adopt the change after it checks its reports.
- **Run the starts together, after readiness.** This keeps today's footage and saves one wait. The prestart hides the remaining wait behind the launch. Concurrency stays in the plan, since it needs no key.
- **Confirm the log lazily, like the video.** The launch would start before the log attaches. The first launch lines would then depend on a race between two processes. A log that promises launch lines has to attach first.
- **Overlap one scenario's stop with the next scenario's start.** A Simulator records one video at a time. The next recorder cannot start until the previous one writes out. The stop saving stays inside one boundary.
- **Prestart on a cold spawn too.** The recording would hold the `xcodebuild` boot, which shows no app. The cold path costs far more than the capture start.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1 — Boundary timing.
- [x] Unit 2 — Two-phase start.
- [x] Unit 3 — Prestart on the warm path.
- [x] Unit 4 — Config key.
- [ ] Unit 5 — Ordering and defaults.
- [x] Unit 6 — Miss disclosure.
- [x] Unit 7 — Documentation.

Log:

- 2026-12-15: Proposed after a scenario-speed investigation of the showcase suite.
- 2026-12-21: Units 1–4, 6 and 7 landed in [#3285](https://github.com/bajutsu-e2e/bajutsu/pull/3285). Unit 5 stays open: the log-first ordering, the overlapped
  starts and stops, and the batched `lsof` are in, but the Simulator spike on the log stream's first
  output has not run. No saving is measured yet.

## References

- [BE-0346](../BE-0346-video-timing-sync/BE-0346-video-timing-sync.md): the anchor correction this item reuses, and the question it left open.
- [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) and [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md): the step-latency work this item extends to the scenario boundary.
- [BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md): the driver call trace.
- [BE-0290](../BE-0290-xcuitest-default-ios-backend/BE-0290-xcuitest-default-ios-backend.md) and [BE-0291](../BE-0291-xcuitest-runner-reuse-across-scenarios/BE-0291-xcuitest-runner-reuse-across-scenarios.md): the XCUITest backend and its warm runner.
- [BE-0520](../BE-0520-stalled-video-note-on-red-result/BE-0520-stalled-video-note-on-red-result.md): the disclosure channel for a stalled start.
- [`file_sink.py`](../../bajutsu/common/evidence/core/file_sink.py) and [`_functions.py`](../../bajutsu/common/evidence/intervals/_functions.py): the sink and the interval starters.
