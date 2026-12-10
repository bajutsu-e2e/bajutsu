**English** · [日本語](BE-0533-websocket-step-ja.md)

# BE-0533 — Add a websocket step that sends messages, waits for a reply, and records the exchange

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0533](BE-0533-websocket-step.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0533") |
| Implementing PR | [#2780](https://github.com/bajutsu-e2e/bajutsu/pull/2780) |
| Topic | Verification & coverage |
| Related | [BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps.md), [BE-0048](../BE-0048-behavioral-protocol-assertions/BE-0048-behavioral-protocol-assertions.md), [BE-0153](../BE-0153-encode-aware-secret-redaction/BE-0153-encode-aware-secret-redaction.md), [BE-0482](../BE-0482-android-webview-cdp/BE-0482-android-webview-cdp.md), [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md) |
<!-- /BE-METADATA -->

## Introduction

This item adds a `websocket` step. The step opens a WebSocket connection from the runner. It sends
a fixed list of messages in order, then receives until one message satisfies a condition. It
records every message in both directions as run evidence.

The step is a runner-side protocol step, like the `http` step. It does not observe the app's own
WebSocket traffic. That job belongs to a separate item.

## Motivation

Real-time features use WebSocket. Examples are interactive sessions, collaborative editing, and
notifications. Their contract is a short conversation. The client sends a start message, and the
service answers with a ready message. A bad configuration draws an error message that carries a code.

Bajutsu cannot test this conversation today. The `http` step
([BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps.md)) speaks one request and one response.
No roadmap item tests a WebSocket conversation.
[BE-0027](../BE-0027-mock-server-external/BE-0027-mock-server-external.md) mentions WebSocket in a
mock-server example, and nothing more. The `network.json`
capture also misses a page's own WebSocket frames. It listens for finished requests.

The error cases matter most. A screen cannot send a malformed configuration in most apps. A
protocol-level step is the one way to check that the service answers with the agreed error code.

We can tell the change arrived when two scenarios behave as follows. The first sends a
configuration and passes once a `ready` message comes back. The second sends a malformed
configuration and passes once the agreed error code comes back. In both runs, the evidence directory holds the sent and received messages.

## Detailed design

### The step

```yaml
- websocket:
    url: wss://api.example.test/ws/session
    headers: { Origin: https://app.example.test }
    send:
      - json: { type: hello, version: 1 }
      - file: fixtures/sample.bin
      - json: { type: end }
    until:
      json:
        - { path: type, in: [ready, error] }
    timeout: 60
    saveMessages: ws
    saveMatched: reply
```

The step runs in this order:

1. The runner opens the connection with the given `headers`.
2. The runner sends each `send` entry in order, as one frame per entry.
3. The runner receives frames until one satisfies `until`. Frames that arrive while the runner
   still sends count too.
4. The step stores what the scenario asked for. It passes after step 5.
5. The runner closes the connection before the step ends, whichever ending the step takes. Closing
   never changes the verdict. The runner abandons a close that the peer does not acknowledge within
   a short fixed bound.

`url`, `until`, and `timeout` are mandatory. The other fields are optional. A step without
`send` waits and sends nothing.

Each `send` entry takes one of three forms:

| Form | Frame the runner sends |
|---|---|
| `text` | A text frame with the given string |
| `json` | A text frame with compact JavaScript Object Notation (JSON) |
| `file` | A binary frame with the bytes of the file |

Values support the usual `${...}` interpolation. The `file` path of a `send` entry is the exception. It takes no
substitution at run time, such as `${vars.*}`. Component parameters and data rows still fill it at
load time, before the containment check below. `url` must use `ws://` or `wss://`. The handler
checks that prefix after substitution, as the `http` step checks its own.

The loader resolves each `file` path through `contained_ref` after component and
data-row expansion. It then rewrites the
path to the resolved one, as `resolve_seed_photos` does for `seedPhotos`. A path in a scenario
resolves against the scenario file's directory. A path in a target's `hooks` resolves against the
config file's directory, as a `use:` there does.
`contained_ref` is the one containment check that `use:` and `dataFile` refs already share
([BE-0174](../BE-0174-scenario-ref-path-containment/BE-0174-scenario-ref-path-containment.md)). The
path must stay inside the suite root. That means no absolute path, no `..` escape, and no symlink pointing
outside. The `file` path takes no run-time substitution, so the load-time check covers it.

### The condition

`until` is mandatory, like `timeout`. It takes one of two forms.

| Form | Matches a message when |
|---|---|
| `json: [ <condition>... ]` | The frame is JSON text and every condition holds |
| `text: { contains }` or `text: { matches }` | The frame is text and holds the substring or matches the regular expression |

A JSON condition is `{ path, equals }` or `{ path, in }`. The `path` grammar is the one that
`parseJson` ([BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step.md)) uses: object keys
and zero-based `[n]` indexes. A frame that does not parse, or lacks the path, does not
match. Listing more than one condition lets a step wait for an error with a given code:

```yaml
until:
  json:
    - { path: type, equals: error }
    - { path: code, equals: INVALID_CONFIG }
```

The step compares the value at `path` in the text form that `parseJson` stores. It reads `equals` and
each `in` entry as text too. A string stays unchanged, and any other value becomes compact JSON.

Binary frames never match `until`. They still count in the record.

### Time, closing, and rejection

`timeout` is mandatory and counts seconds. The value must be greater than zero, with 300 as the ceiling. It bounds the
whole step, from the connection attempt through the sends to the match. The step fails when it
expires. A server that accepts the connection and never answers the handshake runs into the same
deadline. The message at that point gives the frame count. It also gives the last text frame, masked
and cut to the evidence cap. The wait is a condition wait. The step adds no fixed pause, and sending
is immediate.

Four other endings fail the step at once, and a cancelled run ends the wait:

- The server refuses the opening handshake. The message names the HTTP status, such as 403. It
  never quotes the response body.
- The peer closes the connection and no frame received before the close matches. A send can hit a
  connection the peer closed. Then the step stops sending. It tests the frames it already received
  against `until` before it fails. The message names the close code.
- The step receives a 1,001st frame that does not match `until`. The step tests each frame against
  `until` before applying this cap, so the cap never fails a matching frame. The message gives the
  cap and the last text frame, masked and cut to the evidence cap.
- A frame is larger than 1 MiB, the `max_size` limit of the client. The message gives the limit.
- A cancelled run leaves the wait, like every other condition wait.

### Results for later steps

`saveMessages` stores the received frames as a JSON array in `vars.<name>`. A text frame is a
string. A binary frame is the object `{ size, sha256 }`. Saved or not, the step keeps at most 1,000
frames that do not match, plus the matching frame. One more non-matching frame fails the step as the
section on time, closing, and rejection describes. A frame over 1 MiB fails the step too. The two
caps bound the number of frames and the size of each. A streaming peer cannot grow `vars`
without bound. `saveMatched` stores the matching frame alone, so a later `parseJson` step can read
its fields. A frame reaches `vars.<name>` as received. The `http` step
keeps a response body the same way through `saveBody`. A later step can then send a value back. The
run's secret masking applies to what the run writes out. Examples are the evidence file and the
report. The masking does not change the variable itself.

### Evidence

The step writes one file, `websocket-<n>.json`, into its own evidence directory. It does so under
every ending, a failing one included. That covers a match and each ending under time, closing, and
rejection. Here
`<n>` is the step's outcome index. A retry or a `forEach` iteration never overwrites another file,
as `visual-<n>` already works. Each entry has four fields:

| Field | Value |
|---|---|
| `time` | When the frame was sent or received |
| `direction` | `sent` or `received` |
| `kind` | `text` or `binary` |
| `payload` | The text, or for a binary frame its byte size and Secure Hash Algorithm 256 (SHA-256) digest |

The run's secret masking covers every payload first
([BE-0153](../BE-0153-encode-aware-secret-redaction/BE-0153-encode-aware-secret-redaction.md)).
The step then cuts a text payload at a fixed length, the evidence cap, and writes the file. With this order, the
masking sees a secret that straddles the cut as a whole. A cut made first could leave a prefix that
the masking no longer recognizes. No error message quotes a header value.

### Client and dependency

The Python standard library has no WebSocket client. The Android backend already adds the
[`websockets`](https://websockets.readthedocs.io/) package as an optional extra
([BE-0482](../BE-0482-android-webview-cdp/BE-0482-android-webview-cdp.md)). This item adds a
`websocket` extra. It holds `websockets>=13` as the one constraint on that package. The `android` extra then lists
`bajutsu[websocket]` in place of its own copy. The two extras can never pin different versions.
The `worker-web` and `worker-ios` closures list `websocket` too. [BE-0173](../BE-0173-slim-web-worker-image/BE-0173-slim-web-worker-image.md) defines a closure as the
one extra that names everything a backend's run reaches. A run on any backend can reach the step.
Each closure installs the package even when no scenario uses the step. A user with no closure
and no `websocket` or `android` extra installs nothing new.

A run whose scenarios use the step checks for the extra before it runs anything. That is ahead of
the target's `hooks.setup` and the scenario's own `setup` phase. The check counts a `websocket` step
wherever a step can sit. That includes a referenced component, an `if` branch, and a `forEach` body. It also
includes a `web` block, an `app` block, and a target group. An `interrupts` handler, a
`setup` list, and a `cleanup` rule count too.
The check is an `importlib.util.find_spec` lookup, not an import. Either extra satisfies the
check, because both install the same package. The run never stops midway, and the message gives
the install command for `bajutsu[websocket]`. Loading a scenario for codegen or editing does not need the extra.

### Out of scope

| Left out | Why |
|---|---|
| Alternating send and wait several times in one step | A first version covers the start-then-reply contract. A scenario can chain one step per phase, each on its own connection |
| Failing at once on a matching message (`failOn`) | A scenario that expects `ready` and gets `error` waits to the deadline, which is slow but correct |
| Frames of the page's own WebSocket in `network.json` | That is a capture problem in the collectors, a separate item |
| Codegen output | The step runs in the runner and has no XCUITest equivalent, so codegen emits a labeled placeholder comment ([BE-0026](../BE-0026-shrink-unsupported-syntax/BE-0026-shrink-unsupported-syntax.md)) |

### Prime directives

| Directive | How the design keeps it |
|---|---|
| No model on the verdict path | The verdict is a handshake result, a timeout, a close code, a frame cap or size limit, or a machine-checked match over frames. |
| Determinism | The wait ends at a match, a refused handshake, a peer close, a required deadline, or a fixed cap on frames or their size. No fixed sleep exists. |
| App-agnostic | Scenarios name the address, headers, and messages. The runner stays unchanged per app. |

### Where the step sits in the runner's scope

The step adds a protocol of the kind that the `http`, `email`, and `totp` steps already put in the
runner. Each of them runs beside the app, never inside it. Their results enter the run through
`vars.*`. The `websocket` step continues that line. Its priority sits below the more common `http`
needs. The reason is that most apps expose no WebSocket contract worth testing at this layer.

### Work breakdown

| # | Work | Main files | Done when | Depends on |
|---|---|---|---|---|
| 1 | Add the step model and load checks | `bajutsu/common/scenario/`, `bajutsu/run/cli.py`, `bajutsu/common/config/` | A scenario that breaks a rule stops loading | none |
| 2 | Add the client, the wait, and the error messages | `bajutsu/common/orchestrator/actions/handlers/websocket.py`, `bajutsu/common/orchestrator/loop/_functions.py` (dispatch with clock and cancel source) | Tests against a local server cover match, timeout, rejection, close, and both caps | 1 |
| 3 | Write the evidence file and the saved values | the same handler, `bajutsu/common/orchestrator/loop/_functions.py` (step evidence prefix) | The file masks secrets, and binary frames keep size and digest | 2 |
| 4 | Add the `websocket` extra, point `android` at it, add it to the worker closures, and add the pre-run check | `pyproject.toml`, provisioning, `docs/self-hosting.md` | A missing extra stops the run before it runs anything, with the install command | 1 |
| 5 | Update documents in both languages | `docs/scenarios.md`, `docs/dsl-grammar.md`, `docs/architecture.md`, and their `docs/ja/` mirrors | All six pages describe the step and its limits | 3 |
| 6 | Emit a labeled codegen placeholder | `bajutsu/codegen/common/_functions.py`, `bajutsu/codegen/{xcuitest,playwright,uiautomator}.py` | All three generators emit a placeholder comment specific to websocket | 1 |

## Alternatives considered

| Alternative | Why we did not take it |
|---|---|
| A lifecycle script does the exchange | The conversation and its checks leave the scenario and the evidence. |
| Test through the user interface | A malformed configuration usually cannot be sent from the screen. |
| Build on the `http` step | A WebSocket conversation has many frames over one connection, which one request cannot hold. |
| Write the client on the standard library | Handshake, the protocol's frame masking, and framing carry subtle errors, and the package exists already. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Step model and load checks
- [x] Client, wait, and error messages
- [x] Evidence file and saved values
- [x] Optional extra and pre-run check
- [x] Documents in both languages
- [x] Labeled codegen placeholder

Log:

- [#2780](https://github.com/bajutsu-e2e/bajutsu/pull/2780), 2026-12-06: Added the `websocket` step. The model and its load checks reuse the [BE-0535](../BE-0535-file-upload-http-web/BE-0535-file-upload-http-web.md) fixture resolver for `send: file` (containment, hook steps, fingerprint digests) and keep `until` as authored through substitution. The handler uses the `websockets` sync client on the run loop's clock and cancel source. It fails on a refused handshake, a peer close, the 1,001st unmatched frame, an oversize frame, or the deadline. It writes `websocket-<n>.json` through a new `EvidenceSink.write_step_document`, which masks before it cuts, and it flags `saveMessages` / `saveMatched` secret as `http` does for `saveBody`. A new `websocket` extra holds the one `websockets` pin, which `android` and both worker closures now name. `bajutsu run` checks the package before any hook runs. Every codegen target emits a labeled `// TODO`, and the documents move in both languages.

## References

| Item | Why it matters here |
|---|---|
| [BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps.md) | The `http` step, the model for a runner-side protocol step |
| [BE-0048](../BE-0048-behavioral-protocol-assertions/BE-0048-behavioral-protocol-assertions.md) | Assertions over the app's own captured traffic, which this step complements |
| [BE-0153](../BE-0153-encode-aware-secret-redaction/BE-0153-encode-aware-secret-redaction.md) | The masking every recorded frame passes through |
| [BE-0173](../BE-0173-slim-web-worker-image/BE-0173-slim-web-worker-image.md) | The worker runtime closures that gain the `websocket` extra |
| [BE-0482](../BE-0482-android-webview-cdp/BE-0482-android-webview-cdp.md) | The earlier use of the `websockets` package as an optional extra |
| [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md) | The condition wait with a required deadline |
