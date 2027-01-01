# Evidence in the scenario file

Evidence is what a run keeps to explain its verdict. This page covers where a scenario file asks for evidence. The places are the step `capture` list, `capturePolicy`, `redact`, and `network`. It gives the token grammar and the files each kind writes. It also lists the steps and assertions that write evidence on their own. The task view is in [capture and redact evidence](../../guides/evidence.md). The run directory layout is in [outputs](../outputs.md).

Evidence never decides a verdict. Assertions do ([concepts](../../concepts.md)).

## Where the scenario names evidence

| Key | Scope | Form |
|---|---|---|
| Step `capture` | That step | A list of [tokens](#capture-tokens) |
| `capturePolicy` | Each step whose trigger matches | A list of [rules](#capturepolicy) |
| `redact` | The scenario | `labels`, `headers`, `fields`. See [redact](#redact) |
| `network` | The report's Steps timeline | `filter.domains`. See [network](network.md#network) |

The config adds a baseline under `evidence.capture`. A run takes the union of that baseline, the step lists, and the matching rules ([`evidence_rules.py`](../../../bajutsu/common/orchestrator/evidence_rules.py)). A repeated token captures once.

## Capture tokens

A token is `<kind>` or `<kind>.<modifier>`. The loader refuses an unknown kind or modifier and names the token ([`_base.py`](../../../bajutsu/common/scenario/models/_base.py)).

The guide's [capture kinds](../../guides/evidence.md#capture-kinds) table says what each kind records and where it runs. This table gives the files.

| Kind | Files |
|---|---|
| `screenshot` | `before.png`, `after.png`, `<modifier>.png` |
| `elements` | `elements.json` |
| `rawTree` | `hierarchy.raw.<ext>`, `hierarchy.parsed-input.<ext>` |
| `actionLog` | None. The step's `actuations` in `manifest.json` |
| `video` | `scenario.mp4`, or `scenario.webm` on web |
| `webcam` | `webcam.mp4` |
| `deviceLog` | `device.log` |
| `appTrace` | `appTrace.raw`, `appTrace.json` |
| `network` | `network.json` |

On the iOS Simulator, `deviceLog` [leaves out XCTest's query trace](../../guides/evidence.md#filter-the-ios-device-log) by default.

[Outputs](../outputs.md#evidence-files) gives each file's directory and scope. [Capabilities](../generated/capabilities.md) list the kinds each backend declares. The backend may be unable to record a scenario-wide kind. The run then skips it and lists it under `skipped_captures` in the scenario entry of `manifest.json`. The step still passes.

The run deletes a recording that fails to stop or that it cannot mask. It still stops and masks the other recordings, and `skipped_captures` names the deleted one.

### Modifiers

| Modifier | Effect |
|---|---|
| `before` | `screenshot`: the screen before the action, as `before.png`. Every action step writes it already, so the token adds nothing |
| `after` | `screenshot`: the screen after the action, as `after.png`. A bare `screenshot` means this |
| `around`, `onError` | `screenshot`: one shot after the action, named `around.png` or `onError.png`. Neither reads the step's outcome, so `onError` captures on a passing step too. No other kind reads them |

- `elements` ignores its modifier. `elements.before` and `elements` make the same request.
- Write a token for what a step does not write by itself. The guide lists [what a run always captures](../../guides/evidence.md#what-a-run-always-captures).
- `video`, `deviceLog`, and `appTrace` record the whole scenario. They start once per scenario. A step, a rule, the config baseline, or a `setup` or `cleanup` step requests them ([`evidence_rules.py`](../../../bajutsu/common/orchestrator/evidence_rules.py)).
- On web, `video` keeps the recording of the scenario's main page. The run deletes every other recording, such as that of a popup or a new tab.
- On web, no step can drive a popup or a new tab. The step's [`warnings`](../outputs.md) record each one's opening, dialogs, and uncaught errors. The `screenshot`, `elements`, and `deviceLog` captures cover the original page alone.

## Step `capture`

```yaml
steps:
  - tap: { id: auth.submit }
    capture: [rawTree, deviceLog]
```

`capture` takes a list of tokens on any action step. It fails at load on a control-flow action, and on a `parallel` child. Put the token on a step inside an `if`, `forEach`, or `while` body instead. A `web`, `app`, or `group` body works too. A step in an interrupt entry's `steps` works too. An interval token there opens the scenario-wide recording.

The control-flow actions ([`_base.py`](../../../bajutsu/common/scenario/models/_base.py)) are:

- `if`, `forEach`, and `while`.
- `web`, `app`, and `group`.

## `capturePolicy`

`capturePolicy` is a list of rules. A rule has an `on` trigger and a `capture` list. When the trigger matches after a step, the rule's tokens join that step's evidence.

| Field | Meaning |
|---|---|
| `on` | The trigger: one of `action`, `event`, or `result`. Required |
| `capture` | The tokens to capture when the trigger matches. Required |
| `from` | The instruction the rule came from. `run` ignores it |

| `on` key | Matches when |
|---|---|
| `action: <name>` | A step runs this action, such as `tap`, `type`, `longPress`, or `handleSystemAlert` |
| `action` with `idMatches: <glob>` | The step's primary selector id also matches the glob. `idMatches` requires `action` |
| `event: screenChanged` | The step changed the screen |
| `result: failure` | The step did not pass |

- A rule holds one of `action`, `event`, and `result`. Two or none fails at load ([`trigger.py`](../../../bajutsu/common/scenario/models/evidence/trigger.py)).
- `result: error` fails at load with a message that names `failure`.
- The primary selector is the one the step acts on, such as the `tap` target or the `type` field. A step with no selector never matches an `idMatches` rule.
- The glob is case-sensitive. `*` matches any run of characters.
- `on:` is a key. YAML keeps `on` as text, so write it bare ([scenario file](README.md#yaml-booleans-and-strings)).

`bajutsu trace --explain <scenario>` prints how often each rule matches, without a run ([`trace.py`](../../../bajutsu/analysis/trace.py)). A rule that depends on the outcome prints `fires at runtime (conditional)`.

## `redact`

```yaml
redact:
  labels: ["Card Number"]
  headers: [X-Session]
  fields: [token]
```

A scenario's `redact` adds its `labels`, `headers`, and `fields` to the config's and removes none. A `patterns` list or an `unmask*` key fails at load. Declare those under `evidence.redact` in the config. The masking rules and their limits are in [capture and redact evidence](../../guides/evidence.md#redact-secrets).

## Evidence from steps and assertions

These write files whatever the `capture` lists say. The files every run writes are in the guide's [always-captured list](../../guides/evidence.md#what-a-run-always-captures).

| Source | File |
|---|---|
| `wait` with `until: renderSettled` or `settled` | `render-settle.json` or `settle.json`: the wait's trace |
| `visual` assertion, Visual Regression Testing (VRT) | `baseline-<name>` and, on a mismatch, `diff-<name>`. See [`visual`](assertions.md#visual) |
| `http` step with `saveEvents` | `events.json`, beside `network.json` |
| `http` step | An entry in `network.json` with `source: step` |

[Outputs](../outputs.md#evidence-files) gives the fields of the wait files.

## Example

This scenario records the run on video. A step that does not pass adds the raw tree, and a `checkout.*` tap adds the raw tree too. The `redact` key uses `fields`, because `redact.labels` stops `rawTree` from writing.

```yaml
scenarios:
  - name: checkout
    capturePolicy:
      - on: { result: failure }
        capture: [rawTree, deviceLog]
      - on: { action: tap, idMatches: "checkout.*" }
        capture: [rawTree]
      - on: { event: screenChanged }
        capture: [appTrace]
    redact:
      fields: [token]
    steps:
      - tap: { id: cart.open }
        capture: [video]
      - tap: { id: checkout.pay }
```

The `video` token starts one recording for the scenario. The `deviceLog` and `appTrace` tokens in rules also start scenario-wide recordings. A passing run keeps them.

## Troubleshooting

| Symptom | Cause |
|---|---|
| `unknown capture kind` at load | The kind is not in the table. Check the case: `actionLog`, `rawTree`, `deviceLog`, `appTrace` |
| `unknown capture modifier` at load | The modifier is not `before`, `after`, `around`, or `onError` |
| `capture` rejected on a step | The step is `if`, `forEach`, `while`, `web`, `app`, or `group`, or a `parallel` child |
| A kind is absent from the run | The backend cannot record it. Read `skipped_captures` in the manifest |
| `rawTree` writes nothing | `redact.labels` is set, or the step runs inside a `web` block |

## References

- [`bajutsu/common/scenario/models/evidence/`](../../../bajutsu/common/scenario/models/evidence/)
- [`bajutsu/common/scenario/models/_base.py`](../../../bajutsu/common/scenario/models/_base.py)
- [`bajutsu/common/orchestrator/evidence_rules.py`](../../../bajutsu/common/orchestrator/evidence_rules.py)
- [`bajutsu/common/evidence/core/`](../../../bajutsu/common/evidence/core/)
- [`bajutsu/analysis/trace.py`](../../../bajutsu/analysis/trace.py)
