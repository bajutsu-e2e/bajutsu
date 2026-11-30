**English** · [日本語](BE-XXXX-http-sse-stream-events-ja.md)

# BE-XXXX — Receive a Server-Sent Events response in the http step and assert on its events

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-XXXX](BE-XXXX-http-sse-stream-events.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Approved** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| Topic | Verification & coverage |
<!-- /BE-METADATA -->

## Introduction

This item lets the `http` step receive a Server-Sent Events (SSE) response, a `text/event-stream` body that
the server keeps open and fills with events. The step parses the stream into events, stops at a chosen
event, and saves the event list as evidence. A new `streamEvents` assertion then checks which events
arrived, in what order, and how many. Every check is a pure function over the saved list, so the work
fits the Tier-2 run/CI gate and adds no model call.

## Motivation

APIs that answer with a stream are now common: generative-AI replies, progress feeds for long jobs, and
live updates. The final body alone cannot show whether such an API behaved. A scenario needs to know that a
terminal `done` event arrived, that no `error` event mixed in, that events came in a fixed order, that a
sequence number kept rising, and how many tool-result events appeared.

The `http` step cannot answer these questions today. It reads the whole response with one `read()` call
([`http.py`](../../bajutsu/common/orchestrator/actions/handlers/http.py)), so it never splits the body into
events. The request has no overall limit. The 30-second timeout applies to each socket read. A stream that keeps
sending keepalives holds `read()` open until the server closes it. A stream that never closes hangs the step.
No scenario construct receives SSE today. The existing SSE code (`bajutsu/serve/operations/sse.py`) serves
the web UI's live log only.

The page's own traffic does not fill the gap either. The web collector records an exchange when
Playwright fires `requestfinished`
([`web_network.py`](../../bajutsu/common/drivers/web_network.py)). From reading that code, an
`EventSource` that never closes produces no exchange at all, and a stream that does close yields one body
with no per-event arrival times. We have not run this against a live stream, so the first unit of work
measures it.

**What a reader can check after it ships.** A scenario that calls a chat API asserts that `done` arrived and
`error` did not. The run directory then holds an `events.json` with the received events, with secrets
masked, so a failed run shows the exact sequence the server sent.

Bajutsu's centre is driving a screen and checking what it shows. This
item reaches toward API testing. It stays small because the `http` step and the `email` and `otp` steps
([BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps.md),
[BE-0046](../BE-0046-otp-email-steps/BE-0046-otp-email-steps.md)) already call services next to the UI.
The item adds no new kind of step and no way to run a scenario without a UI.

## Detailed design

The work splits into six units. Each owns one concern, and none overlaps another.

### Measuring the web collector

Open an `EventSource` against a local stream that never closes, and against one that closes. Record what
`network.json` holds for each. The questions are whether an exchange appears and whether the body holds
every event. The result goes in Progress. It decides whether a later item runs `streamEvents` over page
traffic.

### The `stream` block on `http`

The `http` step gains an optional `stream` block. `kind: sse` is the only value in this item, and the key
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

- `until` ends the read at the first matching event. It takes `event`, `data`, or both. When both are given, both must match. An `until` with neither fails at load time.
  `until: { event: done }` stops at an event with that name. `until: { data: "[DONE]" }` stops at an event
  whose whole `data` equals the given text. That covers streams whose events all carry the default name
  `message` and end with `data: [DONE]`. Without `until`, the step reads until the server closes the stream.
- `timeout` is required and bounds the whole step. An unbounded wait would break the determinism rule.
- `idleTimeout` bounds the gap between two chunks. It defaults to `timeout`.
- `maxEvents` and `maxBytes` cap the event count and the total bytes received. They default to 10,000 events
  and 16 MiB, and a scenario raises them for a stream that legitimately sends more.
- `status` still checks the response status, once. A response whose status differs from `status`, or that is
  not 2xx when `status` is omitted, fails the step. So does a response whose content type's media type is not
  `text/event-stream`. The match ignores case and parameters, so a `text/event-stream; charset=utf-8`
  response passes. When the step has a `stream` block, a `status` outside 2xx fails at load time. A plain `http` step already pins a
  rejected request.
- `stream` rejects `http.timeout` ([BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md)'s status
  wait) and `saveBody` at load time. A stream cannot repeat, and the raw body has no single value to save.

#### Parsing and stopping

The reader follows the SSE wire format. A blank line ends an event. The fields `event`, `data`, `id`, and
`retry` are read, and a line that starts with `:` is a comment and dropped. Consecutive `data` lines join
with a newline. An event with no `event` field is named `message`.

The reader opens one connection and never reconnects, so it sends no `Last-Event-ID`. Reconnection is
client behavior that a test must observe, not hide.

The event that matches `until` is part of the saved list, so `include` and `count` see it.

| Outcome | Result |
|---|---|
| The `until` event arrives | The step passes and the reader closes the connection |
| The server closes the stream with no `until` set | The step passes |
| The server closes the stream before `until` arrives | The step fails as "stream ended before `done`" |
| No bytes arrive for `idleTimeout` seconds | The step fails |
| `timeout` runs out | The step fails |
| The response status or media type does not match | The step fails before reading events |
| The events or bytes cross `maxEvents` or `maxBytes` | The step fails |
| The run is cancelled | The step raises the usual cancellation ([BE-0370](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel.md)) |

The reader reads in short socket slices, so a cancellation and the clock are checked about once a second,
like the other waits on a remote service. It enforces `maxEvents` and `maxBytes`. Crossing a cap fails
the step. Silent truncation would hide the very events a test wants to count.

### Evidence in `events.json`

`saveEvents: <name>` stores the parsed list under `<name>`. The run writes every saved list to one
`events.json`, keyed by name. Each entry holds its position, event name, `id`, `data`, and the offset in
milliseconds from the request start. The offset is evidence for a human. No assertion reads it in this
item, because a latency check would make the verdict depend on timing.

The file passes through the same redaction as `network.json`, so a secret in an event's `data` is masked
before it reaches disk. The redaction applies to the file alone. `streamEvents` and `saveEventData` read the
unmasked list held in memory, the same split that `network.json` and the `event` assertion already use, so a
masked value never turns into a false failure or a `[REDACTED]` variable. When a failure points at a specific event (an excluded name that appeared, an event out of order, a value that did not rise, or `data` that is not JSON or lacks the key), the message names that event's position, so a reader finds the matching entry in `events.json`. A name that two steps can write fails at load time when both steps are visible
statically. A second write to the same name at run time, such as an `http` step inside `forEach`, fails the
step instead of overwriting the earlier list, because an overwrite would drop evidence silently. A name may interpolate `${...}`, so a step inside a loop
saves one list per iteration under a distinct name rather than failing on the second write. The load-time check compares only names that contain no `${...}`. An
interpolated name is checked at run time.

### The `streamEvents` assertion

The new assertion reads a saved list by name. It is called `streamEvents` because the `event` assertion
([BE-0048](../BE-0048-behavioral-protocol-assertions/BE-0048-behavioral-protocol-assertions.md)) already
means an analytics event the app sent, and a near-identical name would invite confusion.

```yaml
- assert:
    - streamEvents: { from: chat, include: [done], exclude: [error], order: [start, done] }
    - streamEvents: { from: chat, name: result, count: { atLeast: 1 } }
    - streamEvents: { from: chat, name: delta, monotonic: seq }
```

- `include` and `exclude` list event names that must, or must not, appear.
- `order` lists names that must appear in that relative order. Other events may sit between them.
- `name` with `count` reuses the existing count comparison (`equals`, `atLeast`, `atMost`).
- `monotonic` reads the JSON in the `data` of each checked event (events named `name` only, when given) and
  requires the number at the given key to rise strictly. The key uses the same path grammar as `parseJson`
  ([BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step.md)). A checked event whose `data` is not
  JSON, or lacks the key, fails the assertion, and so does a list with no checked event at all, so a misspelled `name`
  cannot pass by matching nothing. Scoping by `name` lets a stream whose non-JSON end marker carries its own event name still pass. In a stream
  where every event is `message`, the event that matched `until` is saved too, so `monotonic` over `message`
  fails on it.

A `from` name that no step saved fails the assertion. It is never read as an empty list. An assertion that
carries only `from`, with none of `include`, `exclude`, `order`, `count`, or `monotonic`, fails at load time,
like the `event` assertion's rule that it needs at least one criterion. A `name` with neither `count` nor
`monotonic` fails at load time too.

The assertion reads the saved in-memory list and nothing else, so the same list always gives the same verdict.

### Event data in later steps

`saveEventData: { event: done, which: last, var: finalData }` stores the `data` of the first or last
matching event as `vars.finalData`. A later `parseJson` step
([BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step.md)) reads single values out of it. This
route adds no expression grammar for events inside `${...}`. A missing event fails the step.

### Docs and demo

Update the scenario docs in English and Japanese, and add a demo that uses the local SSE server.

Tests run against a local SSE server built on the standard library, so they need no outside network. They
cover each row of the outcome table and each `streamEvents` operator, and a mutation check confirms each
fails when its fix is reverted.

### Out of scope

- WebSocket support. It gets its own item and shares the `stream.kind` key, so the two shapes line up.
- Reconnection, and the `retry` field's effect on timing.
- Capturing a page's own `EventSource` traffic into `network.json`. The first unit measures how much of it
  the collector already holds. If the answer is "enough", a later item can run `streamEvents` over that
  traffic too.
- Codegen for a streaming `http` step. Like every `http` step today, it falls through to codegen's
  generic `// TODO: unsupported step` comment rather than raising. A labeled TODO for `http` is a
  separate change.

## Alternatives considered

- **Check the on-screen text through the UI.** The screen shows the result of the stream, not the stream.
  An `error` event the page swallows, or an event order the page hides, stays invisible.
- **Run an outside script from a hook.** Sending and checking then happen outside the scenario and its
  evidence, and masking no longer applies.
- **Inspect the page's traffic in `network.json` alone.** This works for traffic the page itself makes, if
  the collector holds enough of the stream, which the first unit measures. It cannot cover a call the
  scenario makes on its own, such as a setup request, so it complements this item without replacing it.
- **Add a separate `sse` step.** It would copy the method, URL, header, body, and status fields of `http`.
  A `stream` block keeps one request model.
- **Extend `event` to cover stream events.** The two kinds differ in source, in meaning, and in the data
  they match, so a shared name would blur them.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [ ] Measure what the web collector holds for an open and a closed event stream, and record the result here.
- [ ] Add the `stream` block, its load-time checks, and the SSE reader with its caps.
- [ ] Add `saveEvents` with its duplicate-name checks, and write `events.json` through redaction.
- [ ] Add the `streamEvents` assertion.
- [ ] Add `saveEventData`.
- [ ] Update the scenario docs, English and Japanese, and add a demo with a local SSE server.

## References

- [BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps.md): the `http` step this item extends.
- [BE-0046](../BE-0046-otp-email-steps/BE-0046-otp-email-steps.md): the `email` and `otp` steps, a precedent for steps that call a service.
- [BE-0048](../BE-0048-behavioral-protocol-assertions/BE-0048-behavioral-protocol-assertions.md): the `event` assertion over captured traffic.
- [BE-0027](../BE-0027-mock-server-external/BE-0027-mock-server-external.md): the deferred external mock server, which names WebSocket as a case it would serve.
- [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md): the step-level `timeout` that `stream` rejects.
- [BE-0516](../BE-0516-parse-json-step/BE-0516-parse-json-step.md): the `parseJson` step that reads values out of saved event data.
- [BE-0370](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel.md): how a read honors run cancellation.
- [BE-0297](../BE-0297-codegen-xcuitest-dsl-coverage/BE-0297-codegen-xcuitest-dsl-coverage.md): how codegen treats a construct it cannot emit.
- [`web_network.py`](../../bajutsu/common/drivers/web_network.py): the web network collector.
