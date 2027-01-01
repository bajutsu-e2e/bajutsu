# Capture and redact evidence

Choose which evidence a run keeps. Mask secrets before they reach disk. Evidence covers screenshots, trees, recordings, and logs. Evidence explains a verdict and never decides one ([concepts](../concepts.md)).

## Request evidence

Three places request evidence. The run takes the union of all three ([`core/`](../../bajutsu/common/evidence/core/)).

| Where | Scope | Use it for |
|---|---|---|
| Step `capture:` | That step | One screen you want to inspect |
| Scenario `capturePolicy:` | Steps a rule matches | Capture on an error or a screen change |
| Config `evidence.capture:` | Every step of every scenario | A team-wide baseline |

A token is `<kind>` or `<kind>.<modifier>`. The [scenario reference](../reference/scenario/evidence.md) owns the token grammar, the modifiers, and the `capturePolicy` triggers. The config [schema](../reference/generated/config.md#evidence) lists the config keys.

```yaml
steps:
  - tap: { id: auth.submit }
    capture: [rawTree, deviceLog]
capturePolicy:
  - on: { result: failure }
    capture: [rawTree]
  - on: { action: tap, idMatches: "checkout.*" }
    capture: [deviceLog]
```

`bajutsu trace --explain <scenario>` previews which rules would trigger. It runs nothing ([`trace.py`](../../bajutsu/analysis/trace.py)).

## Capture kinds

Instant kinds capture at one step. Interval kinds record the whole scenario. They start once when any step, rule, or config entry requests them.

| Kind | Type | Content | Platforms |
|---|---|---|---|
| `screenshot` | Instant | `before.png` or `after.png`. A bare token means `after` | All |
| `elements` | Instant | The element tree, `elements.json` | All |
| `rawTree` | Instant | The device's own tree reply, untouched | Android and iOS (XCUITest) |
| `actionLog` | Instant | What each step did to the screen, in the manifest | All |
| `video` | Interval | The scenario recording | iOS, Android, web |
| `webcam` | Interval | A camera plugged into the Mac, as `webcam.mp4` | macOS, any target |
| `deviceLog` | Interval | The device log | iOS, Android, web |
| `appTrace` | Interval | The app's started and finished log markers as timed spans | iOS, Android |
| `network` | Collector | Request and response exchanges, `network.json` | Web natively. iOS and Android through the in-app helper |

Pick a kind by what you need to know after a run.

| You need | Kind |
|---|---|
| The look of the screen | `screenshot` |
| The ids and values of the elements | `elements` |
| The gestures a step made | `actionLog`, plus `rawTree` for a wrong coordinate |
| What happened between two steps | `video`, sought with `video_anchor_s` in the manifest |
| Whether physical equipment moved | `webcam`, played beside `video` in the report |
| The app's own errors and exits | `deviceLog`, `appTrace` |
| What the app sent and received | `network` |

`rawTree` is for diagnosing a wrong coordinate. It writes nothing when you set `redact.labels` ([`_functions.py`](../../bajutsu/common/evidence/core/_functions.py)). The collector is in [`network/`](../../bajutsu/common/evidence/network/), and interval kinds are in [`intervals/`](../../bajutsu/common/evidence/intervals/). Network observation is in [network](../reference/scenario/network.md). Per-backend tokens are in [capabilities](../reference/generated/capabilities.md).

The config default is `capture: [screenshot.after, elements, actionLog]` ([`evidence.py`](../../bajutsu/common/config/schema/evidence.py)). A `capture` list on a target replaces the one from `defaults`.

`evidence.collectNetwork` defaults to `true` ([`evidence.py`](../../bajutsu/common/config/schema/evidence.py)). The run flag `--no-network` turns collection off, and `--network` turns it on ([`cli.py`](../../bajutsu/run/cli.py)).

## Filter the iOS device log

On the iOS Simulator, `device.log` holds the whole Simulator's log, minus one category. The category is XCTest's accessibility-query trace, which Bajutsu's own queries cause. The capture passes this predicate ([`_functions.py`](../../bajutsu/common/evidence/intervals/_functions.py)):

```text
NOT (subsystem == "com.apple.dt.xctest" AND category == "Default")
```

A non-empty `run --log-predicate` replaces this filter.

| You need | `--log-predicate` |
|---|---|
| The default | Leave it unset |
| Every line the level admits, to debug XCTest itself (add `--log-level debug` for the rest) | `TRUEPREDICATE` |
| Some processes only | `process IN {"MyApp", "SpringBoard"}` |

To see when the runner called the driver and how long each call took, run with [`--trace-driver`](../reference/outputs.md#evidence-files). `run --log-level` sets the stream's level, `info` by default. The filter does not apply to Android or web.

## Record the app launch on iOS

By default, an iOS Simulator records from scenario start, after the app launches. List a kind under `evidence.prestart` to start it before the launch. The video and the device log then hold the app's startup. The video confirms its start while the app launches. The device log waits for its first output before the launch, so it keeps its opening lines.

```yaml
targets:
  shop-ios:
    evidence:
      prestart: [video, deviceLog]
```

1. The scenario or `defaults.evidence.capture` must request the kind. Any step's inline `capture` counts, the same as a `capturePolicy` rule.
2. It applies when the run reuses a warm runner. A cold runner start records from scenario start.
3. The video player opens on the launch. A step's seek offset still lands on that step.
4. The first frames and log lines can show the home screen or the previous scenario's last screen.

The loader refuses the key on Android and web, which record video before launch without it. A physical device or a live connection also refuses it. The target can ignore `prestart` there ([`settings_support.py`](../../bajutsu/common/capability/settings_support.py)).

Every scenario's interval captures start together and stop together. A log stream that writes nothing at its start adds a note to a result that did not pass.

## Record a webcam

A scenario that drives equipment through `http` steps can keep footage of that equipment. `webcam` records one camera plugged into the Mac for the whole scenario. It runs `ffmpeg` ([`_webcam.py`](../../bajutsu/common/evidence/intervals/_webcam.py)). The camera supplies evidence. Assertions decide pass or fail.

Name the camera on the target that one machine runs. A device name belongs to that machine, so keep it out of `defaults`. A scenario against another target never requests `webcam`. A machine without the camera still runs those scenarios.

```yaml
targets:
  shop-rig:
    extends: shop-web
    evidence:
      capture: [screenshot.after, elements, actionLog, video, webcam]
      webcam: { device: "FaceTime HD Camera", size: 1280x720, fps: 30 }
```

`device` must equal the camera name AVFoundation lists. A name that matches no camera, or two, stops the run. `size` and `fps` default to `1280x720` and `30`.

The run stops before it starts in four cases. The machine is not a Mac. `ffmpeg` is missing. No camera matches the name. The camera delivers no frame, which often means your terminal lacks the macOS camera permission. `bajutsu doctor` checks the same four. It ignores scenario-level requests ([`webcam_preflight.py`](../../bajutsu/common/capability/webcam_preflight.py)).

`report.html` shows the clip in its own panel under the screen recording. A click on a step seeks both players. One set of controls plays them together. The clip keeps its own start instant (`webcam_anchor_s` in the manifest). If neither the clip's duration nor a confirmed first frame places that start, the panel says so.

One camera records one scenario at a time. A run that requests `webcam` uses one worker whatever `--workers` says, and prints a note saying so.

A clip that never confirmed its start adds a note to a result that did not pass. A clip lost while finalizing appears as a skipped capture.

## What a run always captures

The step loop ([`_step_runner.py`](../../bajutsu/common/orchestrator/loop/_step_runner.py)) and the sink ([`core/`](../../bajutsu/common/evidence/core/)) write these.

- Every action step writes `before.png`, `after.png`, and `elements.json`, passing or failing.
- When a step fails without a screenshot or a tree, the run adds `after.png` and `elements.json`. Examples are an `if` block and a device fault ([`failure_evidence.py`](../../bajutsu/common/orchestrator/loop/failure_evidence.py)).
- When `expect` fails, the run writes both files under `<sid>/expect/` before `cleanup`. A multi-target scenario gets one `<sid>/expect/<target>/` per running target that `expect` names. The primary's folder stands for a target that is not running.
- This capture is best-effort. A device that cannot answer leaves the file out, and the verdict stays the same.
- A `wait` with `for:` that times out writes `wait-timeout.json`. It holds the element tree, readiness, and poll counts.
- An abnormal exit of the app under test writes the platform's report under `app-crash/`.
- An abnormal exit of the backend's own runner writes `crash-diagnostics/`.

Files land in the run directory, one folder per scenario and step. [outputs](../reference/outputs.md) lists every name.

### Where before.png comes from

A step's `before.png` is fresh, or copies the previous `after.png`. The report names which ([`before_capture.py`](../../bajutsu/common/orchestrator/loop/before_capture.py)). A recovery step, a `handleSystemAlert` step, and a step holding an unbound token capture a fresh one.

| Run | Under `reuseBeforeScreenshot: auto`, a step copies the previous image when |
|---|---|
| No alert guard, no screen `interrupts` entry | Always |
| No alert guard, a screen `interrupts` entry | Never |
| Alert guard on Playwright, adb, or the live XCUITest grid (they handle no system alerts), no screen `interrupts` entry | Always |
| Any other alert guard | The step's own first read proves the screen is unchanged |

Where the step's own read has to prove it, that read must meet these conditions:
- The backend answers alerts inside its reads, as XCUITest does.
- The read ran its SpringBoard check, and reports no alert or banner since the previous step.
- Its element tree matches the previous step's tree in every field a selector reads.

The proving read depends on the step:

- In a scenario with a screen `interrupts` entry, the interrupt check before an action.
- For a `wait` with `for` or `gone`, its first poll.
- For a `scroll`, its first read.

Other steps, such as a `tap` in a scenario with no `interrupts`, capture a fresh image.

The tree cannot show a change in pixels, such as a video frame or a canvas. A step captures `after.png` before it reads its tree. A copy can show a transition that was still running. For pixel-exact images, set `evidence.reuseBeforeScreenshot: never` in the [config](../reference/config.md).

## Redact secrets

Masking happens before the writer saves text ([`redaction.py`](../../bajutsu/common/evidence/redaction.py), [`sink.py`](../../bajutsu/common/evidence/sink.py)). Set it under `evidence.redact` in the config. A target's lists join those from `defaults`, so a target never removes a team rule.

```yaml
evidence:
  secrets: [LOGIN_PASSWORD]
  redact:
    labels: ["Card Number"]
    headers: [X-Session]
    fields: [token, password]
    patterns:
      - { name: email, regex: '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}' }
```

| Key | Masks |
|---|---|
| `secrets` | Each named env var's value in any text. Bind one with `${secrets.NAME}` |
| `labels` | The value of an element with this accessibility label |
| `headers` | The value of a request or response header, added to the defaults |
| `fields` | A JSON, form, query, or XML field by name, and the same `name: value` text in logs |
| `patterns` | Any text that matches a regex, one line at a time |
| `unmaskHeaders` | Releases a default header, for example `authorization` |
| `unmaskSecureFields`, `unmaskCredentialNames` | Release the matching default below |

A scenario's `redact:` adds its `labels`, `headers`, and `fields` to the config's and removes none. A header it names stays masked even when the config released it. The load refuses a scenario that declares `patterns` or any `unmask*` key ([`scenario.py`](../../bajutsu/common/scenario/models/scenario/scenario.py)). Put those in the config.

**Patterns.** Rules ([`patterns.py`](../../bajutsu/common/evidence/patterns.py)) use RE2 syntax, which has no backreference or lookaround. `replace` is a literal and defaults to `[masked:<name>]`. A rule with a malformed regex, an empty match, or a repeated name stops the load. `manifest.json` counts the matches per rule and never records what matched.

**Default masking**, with no configuration ([`redaction.py`](../../bajutsu/common/evidence/redaction.py)):

- These headers: `authorization`, `proxy-authorization`, `cookie`, `set-cookie`.
- These headers too: `x-api-key` and `x-auth-token`.
- The value of a password-type field, and text typed into one.
- The value of an element whose id or label has one of these words.
  - `password`, `passwd`, `secret`
  - `token`, `apikey`, `api_key`
  - `credential`, `otp`, `pin`
- Text shaped like one of five credentials:
  - An Anthropic key or an AWS key id
  - A GitHub token or a JWT
  - A Privacy Enhanced Mail (PEM) private key

The run also masks a secret value's percent-encoded, HTML-escaped, JSON-escaped, and base64 forms. It masks a Basic auth token that carries one too. A value under six bytes gets no base64 form. In a JSON artifact, a number that holds a secret value becomes the string `[REDACTED]`. The file still parses.

In a network body, a name in `headers` or `fields` masks the whole value. Names match JSON keys, form and query pairs, and XML elements and attributes ([`body_redaction.py`](../../bajutsu/common/evidence/body_redaction.py)). Any other body, including one that does not parse, falls back to a text pattern. That pattern reaches one scalar after the name.

Run directories are mode `0700`, and sensitive files such as `network.json` and `elements.json` are `0600`. See [`artifact_perms.py`](../../bajutsu/common/run_meta/artifact_perms.py). Native Windows ignores these modes, so the files take the permissions of the folder that holds them.

### What masking does not cover

- **Images.** Screenshots, video, and the webcam clip are never masked. A password on screen stays in the pixels, including in an image sent to a model. A webcam may also film people and rooms, so point it at the equipment alone.
- **Unmarked values.** An undeclared secret in an ordinary field passes through unless a rule matches it.
- **Other encodings.** A pattern rule sees text as the artifact holds it. It does not decode base64 or percent-encoding.
- **Unlisted shapes.** A credential format outside the five default shapes passes through.
- **Over-masking.** A `fields` name also matches inside longer strings. Naming `app` masks the tail of `com.example.app:id/login`. Name body fields.
- **The scenario snapshot.** `scenario.yaml` keeps its literals, and a re-render copies them. Write `${secrets.NAME}` instead. The tool masks a literal `totp` seed there.
- **Crawl output.** A crawl's screen map and `crashes/` and `flows/` scenarios keep the values they replay.

## Group runs into a collection

A collection is a named, ordered list of references to runs, scenarios, and steps. It answers one question, such as a release sign-off or a bug report. It stores references, so a run stays the single copy of its evidence and keeps its masking. Every role reads collections. The editor role creates and edits them through `/api/collections`. A protected collection also keeps every purge away from its members' runs. See [trash and holds](self-hosting/operations.md#trash-and-holds).

| Member | Reference | What it adds |
|---|---|---|
| Run | `run` | The whole run. |
| Scenario | `run`, `scenario` | One scenario's evidence directory and the run's `manifest.json`. `scenario` is the name the run's `manifest.json` records, not the `<sid>` directory a share address names. |
| Step | `run`, `scenario`, `step` | One step, such as `main-3`, addressed within its scenario. |

1. Create the collection with `POST /api/collections` and a lowercase slug.
2. Add members with `POST /api/collections/<slug>/members`. Pass `"includeReruns": true` to bring in every `run --rerun-failed` run of an added run.
3. Read `GET /api/collections/<slug>`. A run and its reruns form one chain. Each scenario cell shows its latest recorded outcome and keeps the earlier ones as history. A cell that a cancel stopped reads `cancelled` and still counts as not passing. A member whose run is in the Trash or deleted reads as `missing`. It returns when you restore the run.
4. Share the group with `/?tab=evidence&collection=<slug>`. Download it with `GET /api/collections/<slug>.zip` or `bajutsu export --collection <slug>`. The archive holds `<slug>/collection.json`, `index.html`, and one `<runId>/` folder per run. It carries no hold and no protection.

The `consistency` field of the view and of `collection.json` compares recorded hashes, never a device:

| State | Meaning |
|---|---|
| `mismatch` | Two runs record different `provenance.targets.<name>.app.hash` for one target, or one scenario in a chain hashes differently across its runs. |
| `unchecked` | No two app hashes differ, and some run records no readable app hash. A collection whose runs are all missing, or an empty one, reads `unchecked`. |
| `consistent` | At least one run is readable, every readable run records an app hash, and the hashes agree. |

A mismatch never blocks grouping or export. The CLI prints a warning and still writes the archive. Moving a run that a collection holds to the Trash names the collections in the reply and proceeds.

## References

- [Scenario evidence reference](../reference/scenario/evidence.md)
- [`bajutsu/common/evidence/`](../../bajutsu/common/evidence/)
- [`bajutsu/serve/collections/`](../../bajutsu/serve/collections/)
- [`bajutsu/serve/operations/collections.py`](../../bajutsu/serve/operations/collections.py)
- [`bajutsu/analysis/cli/export.py`](../../bajutsu/analysis/cli/export.py)
- [`bajutsu/common/config/schema/evidence.py`](../../bajutsu/common/config/schema/evidence.py)
- [`bajutsu/common/evidence/redaction.py`](../../bajutsu/common/evidence/redaction.py)
- [`bajutsu/common/evidence/body_redaction.py`](../../bajutsu/common/evidence/body_redaction.py)
- [`bajutsu/common/scenario/models/scenario/scenario.py`](../../bajutsu/common/scenario/models/scenario/scenario.py)
