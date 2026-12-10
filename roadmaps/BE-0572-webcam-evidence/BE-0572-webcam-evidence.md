**English** · [日本語](BE-0572-webcam-evidence-ja.md)

# BE-0572 — Record an external webcam as synchronized evidence

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0572](BE-0572-webcam-evidence.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0572") |
| Implementing PR | [#2920](https://github.com/bajutsu-e2e/bajutsu/pull/2920) |
| Topic | Verification & coverage |
| Related | [BE-0151](../BE-0151-screenshot-secret-capture-warning/BE-0151-screenshot-secret-capture-warning.md), [BE-0164](../BE-0164-config-aware-environment-installer/BE-0164-config-aware-environment-installer.md), [BE-0346](../BE-0346-video-timing-sync/BE-0346-video-timing-sync.md), [BE-0348](../BE-0348-absolute-timestamp-recording/BE-0348-absolute-timestamp-recording.md), [BE-0412](../BE-0412-video-start-confirmation-signal/BE-0412-video-start-confirmation-signal.md), [BE-0428](../BE-0428-multi-target-scenario-execution/BE-0428-multi-target-scenario-execution.md), [BE-0442](../BE-0442-report-video-expand/BE-0442-report-video-expand.md), [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks.md), [BE-0520](../BE-0520-stalled-video-note-on-red-result/BE-0520-stalled-video-note-on-red-result.md) |
<!-- /BE-METADATA -->

## Introduction

This item adds `webcam` as a new interval evidence kind. On a Mac, a run records one attached webcam for the whole scenario. The clip sits beside the screen `video`.

`report.html` shows the clip in its own panel next to the screen recording. One set of playback controls drives both players. A click on a step seeks both players to that step.

The webcam sees what the app cannot show: the physical world the app acts on. A scenario that drives a robot arm through `http` steps can keep video proof that the arm moved. The camera supplies evidence and never a verdict. Deterministic assertions still decide pass or fail, as [`concepts`](../../docs/concepts.md) requires.

## Motivation

A scenario that controls physical equipment has two halves. A request goes out, and the equipment moves. Bajutsu records the first half today. The `video` kind captures the app's screen, and the manifest records each step. Nothing records the second half. A reviewer who sees a green run cannot tell whether the arm moved. The screen recording shows that a request returned and nothing more.

Three workarounds exist, and none of them fits.

- **A phone propped up by hand.** The footage has no link to the steps. A reviewer scrubs through it to find the moment a step ran.
- **An `ffmpeg` command in `hooks`.** [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks.md) runs each `hooks` command to completion. A `beforeScenario` command can start a detached recorder, and an `afterScenario` command can stop it. The clip still never becomes a run artifact that the report shows. Bajutsu also never learns when the first frame arrived.
- **A separate recording tool.** The footage lives outside the run directory. Its clock has no relation to the step timestamps.

All three lose the position of each step inside the footage. [BE-0346](../BE-0346-video-timing-sync/BE-0346-video-timing-sync.md) and [BE-0348](../BE-0348-absolute-timestamp-recording/BE-0348-absolute-timestamp-recording.md) solved that problem for the screen recording. They anchor each step to the recording's confirmed start, in absolute wall-clock time. This item applies the same anchor to a second recording.

**The outcome to check after shipping** is as follows. Take a scenario that moves a robot arm through `http` steps and requests `webcam`. Open its `report.html`. A webcam panel sits beside the screen recording. Click the step that commands the arm, and both players seek to that step. The arm starts to move within a second of the seek position in the webcam panel. The scenario needs no `hooks` command and no recording script.

## Detailed design

The design has six units. Units 1 to 4 build the recording and the report panel. Units 5 and 6 guard a run against a bad setup and keep the documentation current.

### 1. Configuration

The camera is a physical device on one machine, and its name differs from machine to machine. The settings sit on the target that the rig's machine alone runs, under `targets.<name>.evidence`. They do not sit under `defaults.evidence`, which the whole team shares. A target is one app and declares `platform`, `subject`, `runsOn`, and `driver`. The rig's target reaches that block through a template and adds the camera alone.

```yaml
templates:
  shop-web:
    platform: web
    subject: { url: "http://127.0.0.1:8787/index.html" }
    runsOn: { browser: { kind: [chromium] } }
    driver: { headless: true }
targets:
  shop:
    extends: shop-web
  shop-rig:
    extends: shop-web
    evidence:
      capture: [screenshot.after, elements, actionLog, video, webcam]
      webcam:
        device: "FaceTime HD Camera"
        size: 1280x720
        fps: 30
```

A scenario that runs against another target never requests `webcam`. A machine without the camera, such as a laptop or a CI runner, still runs those scenarios. A run against the rig's target alone needs the camera.

| Key | Meaning |
|---|---|
| `device` | The camera's name as AVFoundation lists it. Required when `webcam` is requested. |
| `size` | Width and height in pixels. Default `1280x720`. |
| `fps` | Frames per second. Default `30`. |

A scenario or a capture rule requests the kind with the token `webcam`, as it requests `video`. The orchestrator adds `webcam` to its scenario-wide interval kinds. A request from any step, rule, or config entry starts one recording for the scenario.

A `device` name that matches no camera, or more than one, stops the run before it starts. An ambiguous match fails instead of picking the first camera. Selectors follow the same determinism rule.

### 2. Recording

A new function in `bajutsu/common/evidence/intervals/` starts `ffmpeg`. It reads the `avfoundation` input and writes `webcam.mp4`. It returns the same `Interval` object that `start_video` returns. The sink then handles the clip through the path the screen recording uses.

- **Start.** The function waits for the first frame that `ffmpeg` reports. That moment is the confirmed start. A start that stays silent past a bounded wait counts as unconfirmed.
- **Stop.** The sink sends `SIGINT` and waits for the file to close. Forcing the process to end would leave an mp4 without its index and make the clip unplayable.
- **Encoding.** H.264 in an mp4 container. The report's `<video>` element plays it in every browser that plays the screen recording.

### 3. Time anchor

The result gains `webcam_anchor_s`, the absolute wall-clock instant of the webcam's first frame. It mirrors `video_anchor_s`. The finished clip's duration places its origin, as [BE-0412](../BE-0412-video-start-confirmation-signal/BE-0412-video-start-confirmation-signal.md) specifies. The confirmed first frame is the fallback that [BE-0346](../BE-0346-video-timing-sync/BE-0346-video-timing-sync.md) specifies.

`Interval.stop()` measures that origin for the `video` kind alone today. This item extends the measurement to `webcam`. Without that extension, the webcam falls back to its confirmed first frame. It never gains the duration-measured origin that outranks the first frame.

The two recordings start at different moments, so each keeps its own anchor. The report never assumes a shared start.

### 4. Report panel

[BE-0428](../BE-0428-multi-target-scenario-execution/BE-0428-multi-target-scenario-execution.md) already keeps the scenario-wide recordings of a multi-target run in step. The report gives each recording a small offset against the first one. The `syncSiblings()` function in `report.js` then keeps the players together on play, pause, and seek. This item reuses that mechanism and adds no second sync path.

- **Group membership.** The function that lists a result's recordings admits the webcam clip. Its offset comes from `webcam_anchor_s`, as the other offsets come from their anchors. The webcam owns no step rows. A row click seeks the recording that owns the row. Then `syncSiblings()` carries the webcam to the same instant through its offset. The row assignment must not count the webcam's player as the primary's player.
- **Panel.** The webcam renders in a separate panel beside the screen recording. A step row's `data-t` stays a position on its own target's screen recording. A click seeks that recording, and the group follows it.
- **Playback.** The existing play, pause, and scrub controls drive the group. The existing drift rule of `syncSiblings()` governs the webcam too.
- **A missing recording.** A scenario without a webcam recording renders no panel. A clip with neither a measured duration nor a confirmed first frame lacks an exact origin. The panel then carries a notice of approximate alignment.

[BE-0442](../BE-0442-report-video-expand/BE-0442-report-video-expand.md) enlarges a recording beside the step list. Its expanded view shows both players side by side.

### 5. Preflight and error handling

A bad setup stops the run before it starts. A run without the requested footage cannot answer the question the footage exists for.

- `webcam` requested on a platform other than macOS stops the run with an error that names the platform.
- A missing `ffmpeg` binary stops the run with an error that names the tool.
- A camera without macOS camera permission stops the run with an error that names the permission.
- `bajutsu doctor` checks the same three conditions when a config requests `webcam`. [BE-0164](../BE-0164-config-aware-environment-installer/BE-0164-config-aware-environment-installer.md) can install `ffmpeg`.

A recording that breaks mid-scenario appears on the result as a skipped capture, with its reason. A passing run shows it too, as for a lost screen recording.

A start that never confirms also earns the note that [BE-0520](../BE-0520-stalled-video-note-on-red-result/BE-0520-stalled-video-note-on-red-result.md) defines for a red result. The assertions alone decide the verdict. Evidence explains a verdict and never decides one.

### 6. Documentation and privacy

The change updates [`docs/guides/evidence.md`](../../docs/guides/evidence.md) with the new kind and its platform. The `evidence.webcam` key, type, and default rows come from the config model. They land in the generated [config reference](../../docs/reference/generated/config.md), which `make docs-reference` regenerates. The hand-written [config page](../../docs/reference/config.md) gains what those tables cannot state. It also states that the rig's target carries `webcam`. The device name belongs to one machine.

The webcam may film people and rooms as well as equipment. Masking cannot reach pixels, as the evidence guide states for screenshots and video. The guide gains a matching sentence for `webcam`. The warning of [BE-0151](../BE-0151-screenshot-secret-capture-warning/BE-0151-screenshot-secret-capture-warning.md) also names the new kind.

### Out of scope

- Linux and Windows capture. This item implements the `avfoundation` input alone. Another input adds one branch to the function in unit 2, and the report stays unchanged.
- More than one camera.
- Audio.
- Analysis of the footage. A model may read it in `triage` one day, but that belongs to a separate item.

## Alternatives considered

**A `hooks` command that runs `ffmpeg`.** This needs no new code. It fails for two reasons. The clip stays outside the run's artifacts, so the report cannot show it. It also gives no confirmed first frame, so the footage cannot align with the steps.

**A camera driver beside the iOS, web, and Android drivers.** A driver acts on a device. It also reads that device's element tree. A webcam does neither. A webcam observes, and an evidence kind already models observation.

**Capture through OpenCV in Python.** It gives frame-level control. It also adds a heavy native dependency to the core install. `ffmpeg` is one external binary that the environment installer can provide on demand.

**A camera step in the scenario.** A step-scoped recording misses everything before its starting step. It also puts a machine-specific device into a scenario that never names one.

**Ending the run when the recording stalls mid-scenario.** This lets an evidence tool change a verdict. The skipped-capture disclosure keeps the note and leaves the verdict alone.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] 1. Configuration: the `evidence.webcam` keys and the `webcam` capture token
- [x] 2. Recording: the `ffmpeg` `avfoundation` interval with a confirmed first frame
- [x] 3. Time anchor: `webcam_anchor_s` in the result and the manifest
- [x] 4. Report panel: the webcam panel joins the existing synchronized playback group
- [x] 5. Preflight and error handling: platform, tool, permission, and `doctor`
- [x] 6. Documentation and privacy: the evidence guide, the config reference, and the [BE-0151](../BE-0151-screenshot-secret-capture-warning/BE-0151-screenshot-secret-capture-warning.md) warning

Log:

- [#2920](https://github.com/bajutsu-e2e/bajutsu/pull/2920) — units 1 to 6: added the `webcam` interval kind end to end. Configuration is
  `evidence.webcam` (`device`, `size`, `fps`) on the target one machine runs. `ffmpeg`'s
  `avfoundation` input records `webcam.mp4`, started and confirmed on its first frame and stopped
  with SIGINT. The result gains `webcam_anchor_s` and `webcam_anchor_approximate`, and the manifest
  moves to schema version 30. The report shows the clip in its own panel in the existing playback
  group, and the expanded view shows it beside the screen recording. `run` stops before any hook
  when the host is not macOS, `ffmpeg` is missing, the camera name matches none or several, or no
  frame arrives. `bajutsu doctor` and the installer plan cover the same ground. A real recording
  on a Mac's built-in camera, over the web demo with one worker, wrote a clip for every scenario
  with a measured anchor, and one click on a step sought both players. A run that requests
  `webcam` uses one worker, since one camera records one scenario at a time.

## References

- [BE-0346](../BE-0346-video-timing-sync/BE-0346-video-timing-sync.md): anchors steps to the recording's confirmed start.
- [BE-0348](../BE-0348-absolute-timestamp-recording/BE-0348-absolute-timestamp-recording.md): records those anchors in absolute wall-clock time.
- [BE-0412](../BE-0412-video-start-confirmation-signal/BE-0412-video-start-confirmation-signal.md): places a recording's origin from the finished file's duration.
- [BE-0428](../BE-0428-multi-target-scenario-execution/BE-0428-multi-target-scenario-execution.md): the scenario-wide recording group and its sync, which the webcam joins.
- [BE-0442](../BE-0442-report-video-expand/BE-0442-report-video-expand.md): the expanded video view that syncs with the step panel.
- [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks.md): the `hooks` commands that this item does not use for recording.
- [BE-0520](../BE-0520-stalled-video-note-on-red-result/BE-0520-stalled-video-note-on-red-result.md): a stalled recording start becomes a note on a red result and never a verdict.
- [BE-0151](../BE-0151-screenshot-secret-capture-warning/BE-0151-screenshot-secret-capture-warning.md): the on-screen secret warning that gains the new kind.
- [BE-0164](../BE-0164-config-aware-environment-installer/BE-0164-config-aware-environment-installer.md): the installer that can provide `ffmpeg`.
- [`docs/guides/evidence.md`](../../docs/guides/evidence.md): the evidence kinds as they ship today.
