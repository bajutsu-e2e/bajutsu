**English** · [日本語](BE-0540-http-sse-stream-events-ja.md)

# BE-0540 — Receive a Server-Sent Events response in the http step and assert on its events

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0540](BE-0540-http-sse-stream-events.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0540") |
| Implementing PR | [#2779](https://github.com/bajutsu-e2e/bajutsu/pull/2779) |
| Topic | Verification & coverage |
<!-- /BE-METADATA -->

## Introduction

This item lets the `http` step receive a Server Sent Events (SSE) response. Such a response is a
`text/event-stream` body that the server keeps open and fills with events. The step parses the stream
into events and stops at a chosen event. It then saves the event list as evidence.

A new `streamEvents` assertion checks which events arrived, their order, and their count. Every check
is a pure function over the saved list. The work thus fits the Tier-2 run/CI gate and adds no model
call.

## Motivation

An Application Programming Interface (API) now often streams its response. Examples include
generative-AI replies, progress feeds for long jobs, and live updates. The final body alone cannot
show whether such an API behaved. A scenario needs to know these facts:

- A terminal `done` event arrived, with no `error` event mixed in.
- The events came in a fixed order.
- A sequence number kept rising.
- A certain count of tool-result events arrived.

The `http` step cannot answer these questions today. It reads the whole response with one `read()`
call ([`http.py`](../../bajutsu/common/orchestrator/actions/handlers/http.py)). It never splits the
body into events.

The request also has no total limit. The 30-second timeout applies to each socket read. A stream that
keeps sending keepalives holds `read()` open until the server closes it. A stream that never closes
hangs the step.

No scenario construct receives SSE today. The existing SSE code (`bajutsu/serve/operations/sse.py`)
serves the live log of the web UI alone.

The page's own traffic does not fill the gap either. The web collector records an exchange when
Playwright emits `requestfinished`
([`web_network.py`](../../bajutsu/common/drivers/web_network.py)). We read that code and expect no
exchange at all from an `EventSource` that never closes. A stream that does close should yield one
body with no per-event arrival times. We have not run this code against a live stream. The first unit
of work thus measures the behavior.

**What a reader can check after it ships.**
A scenario that calls a chat API asserts that `done` arrived. The same scenario asserts that `error`
did not. The run directory then holds an `events.json` file. That file lists the received events with
secrets masked. A reader of an unsuccessful run can see the exact sequence that the server sent.

Bajutsu's center is driving a screen and checking what it shows. This item reaches toward API
testing. It stays small because some steps already call services next to the UI. Those steps are
`http`, `email`, and `otp`
([BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps.md),
[BE-0046](../BE-0046-otp-email-steps/BE-0046-otp-email-steps.md)). The item adds no new kind of step.
It also adds no way to run a scenario without a UI.

## Detailed design

The work splits into six units. Each owns one concern, and none overlaps another.

### Measuring the web collector

Open an `EventSource` against two local streams, one that never closes and one that closes. Record
what `network.json` holds for each. The questions are whether an exchange appears and whether the
body holds every event.

The result goes in Progress. It decides whether a later item runs `streamEvents` over page traffic.

### The `stream` block on `http`

The `http` step gains an optional `stream` block. `kind: sse` is the sole value in this item. The key
leaves room for other protocols.

```yaml
- http:
    method: POST
    url: https://api.example.test/v1/stream
    headers: { Content-Type: application/json, Accept: text/event-stream }
    body: '{"message":"hello"}'
    stream:
      kind: sse
      until: { event: done }
      idleTimeout: 90
      timeout: 600
    saveEvents: chat
```

| Key or rule | Behavior |
|---|---|
| `until` | Ends the read at the first matching event. It takes `event`, `data`, or both. With both keys, both must match. An `until` with neither key fails at load time. Without `until`, the step reads until the server closes the stream. |
| `until: { event: done }` | Stops at an event with that name. |
| `until: { data: "[DONE]" }` | Stops at an event whose whole `data` equals the given text. This form covers streams whose events all carry the default name `message` and end with `data: [DONE]`. |
| `timeout` | A required bound on the whole step. An unbounded wait would break the determinism rule. |
| `idleTimeout` | Bounds the gap between two chunks. It defaults to `timeout`. |
| `maxEvents`, `maxBytes` | Cap the event count and the total bytes received. The defaults are 10,000 events and 16 MiB. A scenario raises them for a stream that legitimately sends more. |
| `status` | The step checks the response status once. A response whose status differs from the configured value fails the step. With the key omitted, any status outside 2xx fails it instead. This departs on purpose from a plain `http` step, which skips the check then ([`http.py`](../../bajutsu/common/orchestrator/actions/handlers/http.py)). A stream must not parse an error body as events. A configured value outside 2xx on a step with a `stream` block fails at load time, since a plain `http` step already covers a request that the server turns down. |
| Media type | A media type other than `text/event-stream` fails the step. The match ignores case and parameters, so a `text/event-stream; charset=utf-8` response passes. |
| `http.timeout`, `saveBody` | The `stream` block refuses both at load time. `http.timeout` is the status wait of [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md). A stream cannot repeat, and the raw body has no single value to save. |

#### Parsing and stopping

The reader follows the SSE wire format:

- A blank line ends an event.
- The reader reads the fields `event`, `data`, and `id`. It discards a `retry` field, since reconnection is out of scope.
- A line that starts with `:` is a comment, and the reader drops it.
- Consecutive `data` lines join with a newline.
- An event with no `event` field gets the name `message`.

The reader opens one connection and never reconnects. It thus sends no `Last-Event-ID`. Reconnection
is client behavior that a test must observe, not hide.

The saved list includes the event that matches `until` and records which event that was. The
`include`, `exclude`, `order`, and `count` checks see that event. A `monotonic` check skips it when `until` specifies `data`.

| Outcome | Result |
|---|---|
| The `until` event arrives | The step passes and the reader closes the connection |
| The server closes the stream with no `until` set | The step passes |
| The server closes the stream before `until` arrives | The step fails as "stream ended before `done`" |
| No bytes arrive for `idleTimeout` seconds | The step fails |
| `timeout` runs out | The step fails |
| The response status or media type does not match | The step fails before reading events |
| The events or bytes cross `maxEvents` or `maxBytes` | The step fails |
| Cancellation reaches the run | The step raises the usual cancellation ([BE-0370](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel.md)) |

The reader works in short socket slices. It checks the clock and any cancellation about once a
second, like other waits on a remote service.

The reader enforces `maxEvents` and `maxBytes`. Crossing a cap fails the step. Silent
truncation would hide the events that a test wants to count.

A step that fails while reading still saves the events that arrived before that point. A reader
needs them to see why the step did not pass. A response refused on its status or media type has no events to
save.

### Evidence in `events.json`

`saveEvents: <name>` stores the parsed list under that name for the current scenario. The loader refuses
it on a step with no `stream` block. The runner writes
the lists of a scenario to one `<sid>/events.json` file, keyed by name. The file sits next to
`network.json`. A retry under `crash_retries` starts with no saved lists. Each entry holds these
fields:

- Position
- Event name
- `id`
- `data`
- Offset in milliseconds from the request start

The offset is evidence for a human. No assertion reads it in this item. A latency check would make
the verdict depend on timing.

The file passes through the same masking as `network.json`. A secret in an event's `data` is thus
hidden before it reaches disk. The masking applies to the file alone.

`streamEvents` and `saveEventData` read the unmasked list held in memory. `network.json` and the
`event` assertion already use the same split. A masked value thus never turns into a false fail verdict or a
`[REDACTED]` variable.

When a check fails on one event, the message names that event's position. A reader can find the
matching entry in `events.json`. These cases point at one event:

- An excluded name appeared.
- A value did not rise.
- The `data` is not JSON, lacks the key, or holds a non-number at the key.

An `order` check that does not pass has no single event to point at. Its message names the first listed name that
found no match.

Bajutsu also guards each saved name against a second write:

| Case | Behavior |
|---|---|
| Two statically visible steps can write the same name | Fails at load time. This check compares only names that contain no `${...}`. It exempts a pair split between the `then` and `else` branches of one `if` step, since a run takes only one branch. It runs after `hooks` expansion, so a component applied twice needs distinct names, such as `chat-${params.tag}`. |
| A second write happens at run time, such as an `http` step inside `forEach` | The step fails instead of overwriting the earlier list. An overwrite would drop evidence without notice. |
| A name interpolates `${...}` | A step inside a loop saves one list per iteration under a distinct name. The runner checks such a name at run time. |

### The `streamEvents` assertion

The new assertion reads a saved list by name.

Its name is `streamEvents` to avoid confusion with the `event` assertion. That assertion already
means an analytics event from the app
([BE-0048](../BE-0048-behavioral-protocol-assertions/BE-0048-behavioral-protocol-assertions.md)).

```yaml
- assert:
    - streamEvents: { from: chat, include: [done], exclude: [error], order: [start, done] }
    - streamEvents: { from: chat, name: result, count: { atLeast: 1 } }
    - streamEvents: { from: chat, name: delta, monotonic: seq }
```

| Key | Check |
|---|---|
| `include`, `exclude` | List the event names that must, or must not, appear. |
| `order` | Lists names to find as a subsequence of the saved list. Each name must appear after the match for the name before it. Other events, repeats included, may sit between them. A name with no such match fails the assertion. |
| `count` | Reuses the existing count comparison (`equals`, `atLeast`, `atMost`). Without a `name`, it counts every saved event. With a `name`, it counts the events of that name alone. |
| `monotonic` | Reads the JSON in the `data` of each checked event and requires the number at the given key to rise strictly. |

By default, `monotonic` checks all events. With a `name`, it checks the events of that name alone.
When `until` specifies `data`, either form skips the event that matched it. An `until` with `event`
alone skips nothing. The key uses the path grammar of the
`parseJson` step from [BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step.md). The assertion
does not pass in these cases:

- A checked event's `data` is not JSON.
- A checked event lacks the key.
- A checked event's value at the key is not a number.
- The list holds no checked event, so a misspelled `name` cannot pass by matching nothing.

The `until` match often carries a non-JSON marker such as `[DONE]`. Because of the skip, a stream
where every event is `message` can still check its sequence numbers. The skip covers that one event
alone. Any other checked event with non-JSON `data` still fails the assertion.

Scoping by `name` helps with a marker that the skip does not cover. A marker under its own event name
stays outside the check.

A `from` name that no step saved fails the assertion. The assertion never reads it as an empty list.

The loader also refuses a check that would test nothing:

- An assertion with `from` alone. It lacks every one of the operators in the table above.
- A `name` with neither `count` nor `monotonic`.
- An empty `include`, `exclude`, or `order` list. Such a list requires nothing.

The `event` assertion has a similar rule that it needs at least one criterion.

The assertion reads the saved in-memory list and nothing else. The same list always gives the same
verdict.

### Event data in later steps

The `saveEventData` key stores the `data` of one matching event in a variable. It sits on an `http`
step with a `stream` block and reads the list that the step parsed. The loader refuses it on any
other step. For example,
`saveEventData: { event: done, which: last, var: finalData }` sets `vars.finalData`. The `which`
key has no default and picks the first or the last match. The loader refuses a `saveEventData` without it. A later `parseJson` step
([BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step.md)) reads single values out of it.
This route adds no expression grammar for events inside `${...}`. A missing event fails the step.

An `until` with `data` names an end marker, such as `[DONE]`. In that case `saveEventData` skips the event that matched `until`.
A `which: last` thus returns the last match before the marker. An `until` with
`event` alone skips nothing, so the example above can read the `done` event.

### Docs and demo

Update the scenario docs in both languages. Add a demo that uses the local SSE server.

Tests run against a local SSE server built on the standard library. They need no outside network.
They cover each row of the outcome table and each `streamEvents` operator. A mutation check confirms
that each test fails when someone breaks the behavior it covers.

### Out of scope

- WebSocket support. It gets its own item and shares the `stream.kind` key, so the two shapes line up.
- Reconnection, and the timing effect of the `retry` field.
- Capture of a page's own `EventSource` traffic into `network.json`. The first unit measures how much
  of it the collector already holds. If the answer is "enough", a later item can run `streamEvents`
  over that traffic too.
- Codegen for a streaming `http` step.
  Codegen does not raise on it. Like every `http` step today, it gets the generic comment
  `// TODO: unsupported step`. A labeled comment for `http` is a separate change.

## Alternatives considered

| Alternative | Why we did not take it |
|---|---|
| Check the on-screen text through the UI | The screen shows the result of the stream, not the stream. A page can hide an `error` event or the event order. |
| Run an outside script from a `hooks` entry (`beforeScenario` or `afterScenario`) | Sending and checking would happen outside the scenario and its evidence. Masking would no longer apply. |
| Inspect the page's traffic in `network.json` alone | This works for the page's own traffic, if the collector holds enough of the stream. The first unit measures that. It cannot cover a call that the scenario makes on its own, such as a setup request. The route complements this item without replacing it. |
| Add a separate `sse` step | It would copy the method, Uniform Resource Locator (URL), header, body, and status fields of `http`. A `stream` block keeps one request model. |
| Extend `event` to cover stream events | The two kinds differ in source, meaning, and matched data. A shared name would blur them. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Measure what the web collector holds for an open and a closed stream. Record the result here.
  - An `EventSource` that never closes leaves no exchange in `network.json`.
  - A stream that closes leaves one exchange. Its body holds every event as raw text, with no per-event arrival time.
  - The page's own traffic thus cannot replace the `http` step's reader. A later item can still run `streamEvents` over a closed stream's body.
- [x] Add the `stream` block, its load-time checks, and the SSE reader with its caps.
- [x] Add `saveEvents` with its duplicate-name checks, and write `events.json` through masking. Include steps that fail.
- [x] Add the `streamEvents` assertion.
- [x] Add `saveEventData`.
- [x] Update the scenario docs in both languages, and add a demo with a local SSE server.

Log:

- 2026-12-06 — All six units landed together ([#2779](https://github.com/bajutsu-e2e/bajutsu/pull/2779)).
  - The reader runs on a daemon thread that feeds a queue.
  - The step thus owns every deadline and the cancel check, not a socket timeout.
  - `requestTimeout` is also refused beside `stream`, which the proposal did not list.
  - The reason: `stream.timeout` already bounds the whole step.
  - A stream refused on status or media type saves no list.
  - A stream that fails mid-read keeps the events that arrived.

## References

| Item | Why it matters here |
|---|---|
| [BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps.md) | The `http` step that this item extends |
| [BE-0046](../BE-0046-otp-email-steps/BE-0046-otp-email-steps.md) | The `email` and `otp` steps, a precedent for steps that call a service |
| [BE-0048](../BE-0048-behavioral-protocol-assertions/BE-0048-behavioral-protocol-assertions.md) | The `event` assertion over captured traffic |
| [BE-0027](../BE-0027-mock-server-external/BE-0027-mock-server-external.md) | The deferred external mock server, which names WebSocket as a case it would serve |
| [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md) | The step-level `timeout` that `stream` refuses |
| [BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step.md) | The `parseJson` step that reads values out of saved event data |
| [BE-0370](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel.md) | How a read honors run cancellation |
| [BE-0297](../BE-0297-codegen-xcuitest-dsl-coverage/BE-0297-codegen-xcuitest-dsl-coverage.md) | How codegen treats a construct that it cannot emit |
| [`web_network.py`](../../bajutsu/common/drivers/web_network.py) | The web network collector |
