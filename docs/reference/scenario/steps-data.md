# Scenario steps: data

These steps work with data instead of the screen. They cover network calls, parsing, mocks, and codes.
They also cover mail, generated values, and string pipelines. Most write a result into `${vars.<name>}` for later
steps. The step frame is in [input steps](steps-input.md). Each action links to its key table in
the [generated step schema](../generated/scenario-steps.md).

All steps here except `setMocks` run in the runner process, beside the device, on every [backend](../../../bajutsu/common/orchestrator/actions/handlers).
They need no capability token ([`capabilities.py`](../../../bajutsu/common/capability/capabilities.py)). Their values accept `${vars.*}` and `${secrets.*}` tokens.

## http

Form: `http: { url, method?, headers?, body?, status?, saveBody?, saveStatus?, ... }`. Code: [model](../../../bajutsu/common/scenario/models/actions/http_request.py), [handler](../../../bajutsu/common/orchestrator/actions/handlers/http.py). Keys:
[HttpRequest](../generated/scenario-steps.md#httprequest).

| Key group | Behavior |
|---|---|
| `method` | Default `GET`. Sent as written, so it is case-sensitive. |
| Body | At most one of `body` (text), `bodyFile` (one fixture file, sent as is), `multipart` (list of parts). A multipart part holds exactly one of `value` or `file`. `multipart` sets its own `Content-Type`; a hand-written one fails at load. |
| `status` | One code or a list, each 100 to 599. A response outside it fails the step. Without `status`, any response status passes. |
| `saveBody`, `saveStatus` | Store the body text and the decimal status in `${vars.<name>}`. The two names must differ. |
| `requestTimeout` | One request's time limit in seconds, 1 to 300. Default 30. |
| `timeout` | Turns the step into a condition wait: the request repeats until the status matches and `until` holds. |
| `stream` | Reads a Server-Sent Events response instead of one body. |

- A fixture ref ([`fixture_refs.py`](../../../bajutsu/common/scenario/fixture_refs.py)) in `bodyFile`, `multipart`, or `websocket` `send` is a path.
  It resolves against the scenario file's directory and stays inside the root that file loads under.
- A refused connection, a status mismatch, and a read past the time limit each fail the step.
- Each step leaves one exchange in the run's network record.
- The step converts a non-ASCII `url`: `IDNA` for the domain, UTF-8 percent codes elsewhere.
- A `url` must start with `http://` or `https://`. When it does not, the message and the record name its protocol at most.
- A URL, method, header, or body that HTTP cannot carry fails the step. The message quotes no value.
- A redirect that changes the origin (protocol, domain, or port) drops every header in `headers`.
- A redirect to anything but `http` or `https` fails the step
  ([`http_open.py`](../../../bajutsu/common/orchestrator/actions/handlers/http_open.py)).
- Without `stream`, the step keeps the first 1,048,576 bytes of a response body.
  `saveBody` gets that part, and `until` or `failOn` never holds on a cut body.
  The network record then holds the body's length in place of its text.

**Wait form.** Add `timeout` (seconds) with `status` or `until`. The request repeats every
`interval` seconds (0.5 to 60, default 1) until the deadline.

- `until` and `failOn` ([`http_condition.py`](../../../bajutsu/common/scenario/models/actions/http_condition.py)) are body conditions: `{ bodyMatches: <regex> }` or
  `{ json: { path, equals | in | matches } }`. They need `timeout` and `method: GET`.
- `failOn` fails the step at once when it holds, whatever the status.
- `timeout` needs method `GET` or `HEAD`, and cannot go with `bodyFile` or `multipart`.

**Stream form.** `stream: { kind: sse, timeout, until?, idleTimeout?, maxEvents?, maxBytes? }`. Code: [model](../../../bajutsu/common/scenario/models/actions/http_stream.py), [handler](../../../bajutsu/common/orchestrator/actions/handlers/http_sse.py).

- `timeout` (at most 3600 seconds) bounds the whole step. `idleTimeout` bounds the gap between
  chunks and defaults to `timeout`.
- `until` is `{ event?, data? }` and needs at least one. The read stops at the first matching event.
- `maxEvents` defaults to 10000 and `maxBytes` to 16 MiB. Crossing either fails the step.
- `saveEvents: <name>` keeps the parsed events for the `streamEvents` assertion and `events.json`.
  A run accepts a name for `saveEvents` once.
- `saveEventData: { event, which: first | last, var }` stores one event's `data`.
- A stream accepts 2xx `status` values alone. It turns down `timeout`, `requestTimeout`, and `saveBody`.

## parallel

Form: `parallel: { steps: [<http>, <http>, ...], statusCounts? }` ([`parallel.py`](../../../bajutsu/common/scenario/models/steps/parallel.py), [`parallel.py`](../../../bajutsu/common/orchestrator/actions/handlers/parallel.py)). Keys:
[Parallel](../generated/scenario-steps.md#parallel).

- It releases 2 to 32 `http` steps together and waits for every one.
- `statusCounts` maps a status to the count of responses that carry it, for example `{ 201: 1, 409: 1 }`.
  The counts must sum to the number of steps. The server decides which request gets which status.
- A child takes `name` and `from` as its sole modifiers. A child cannot use `status`, `timeout`,
  `requestTimeout`, or `stream`, and two children cannot save into one variable.

## websocket

Form: `websocket: { url, until, timeout, send?, headers?, saveMessages?, saveMatched? }`. Code: [model](../../../bajutsu/common/scenario/models/actions/websocket.py), [handler](../../../bajutsu/common/orchestrator/actions/handlers/websocket.py). Keys:
[Websocket](../generated/scenario-steps.md#websocket).

- `url` starts with `ws://` or `wss://`. The step requires `timeout`, above 0 and at most 300 seconds.
- `send` frames go out in order. Each entry holds a single key from `text`, `json`, or `file`. A
  `file` entry is a binary frame.
- `until` holds a single key, `json` or `text`. `json` is a non-empty list of `{ path, equals | in }`
  that must all hold on one frame. `text` is `{ contains | matches }`.
- `saveMessages` stores every received frame as a JSON array. `saveMatched` stores the matching
  frame.
- The step fails on a handshake error, a close code, or the deadline. It also fails on a frame over
  1 MiB or more than 1000 unmatched frames. Every outcome writes `websocket-<n>.json` as evidence.
- A `send` text that is not valid Unicode (a lone surrogate) fails the step before it connects.
- A server that closes before every `send` frame went out fails the step, even after a match.
- A frame from the server that breaks the protocol also fails the step, which names the close code.
  Text that is not UTF-8 is one example.
- The step's reason quotes the last text frame. The run masks that frame whole, then cuts it to 4096
  characters.
- A step that sends a secret leaves the frame out of the reason. The evidence file still records it,
  masked.
- A step that meets an unusable proxy address in the environment fails and never quotes that address.
- A frame nested too deeply to read as JSON never satisfies `until.json`.
- It needs the `websocket` extra: `pip install 'bajutsu[websocket]'`.

## parseJson

Form: `parseJson: { from, extract: [{ var, path }, ...] }` ([model](../../../bajutsu/common/scenario/models/actions/parse_json.py), [handler](../../../bajutsu/common/orchestrator/actions/handlers/parse_json.py), [path](../../../bajutsu/common/scenario/json_path.py)). Keys:
[ParseJson](../generated/scenario-steps.md#parsejson).

- `path` is object keys and zero-based indexes, as in `data.items[0].id`. The grammar
  stays fixed, not a query language.
- The step stores a string value as is. It stores any other value as compact JSON text.
- All entries resolve together, or the step writes none. A bad path or an unresolved path fails the
  step. Text over 1,048,576 characters fails it too. Each `var` appears once.

## setMocks

Form: `setMocks: [<mock>, ...]`. Keys: [Mock](../generated/scenario-steps.md#mock).

It replaces the app's whole stub table mid-scenario. The match fields, the control-channel need,
and the errors are in [network](network.md#setmocks).

## totp and otp

Forms: `totp: { secret, into?, name?, minRemaining? }`, `otp: { from, into, minRemaining? }`. Code: [`totp`](../../../bajutsu/common/scenario/models/actions/totp.py), [`otp`](../../../bajutsu/common/scenario/models/actions/otp.py), [handler](../../../bajutsu/common/orchestrator/actions/handlers/totp.py). Keys:
[Totp](../generated/scenario-steps.md#totp), [Otp](../generated/scenario-steps.md#otp).

- `totp` computes an `RFC 6238` code with a 30-second window from a base32 `secret`, such as
  `${secrets.<name>}`. A malformed secret fails the step.
- Give `into: { var }`, `name`, or both. `name` registers the secret as a generator, so a later
  `otp` step reads a fresh code with `from: <name>` and no secret. Reusing a name with a different
  secret fails.
- `otp` fails when its generator has not run yet in run order.
- `minRemaining` (1 to 30) waits for the next window when the current one has fewer seconds left.
  `totp` allows it with `into` alone.

## email

Form: `email: { match, extract, timeout }` ([`email.py`](../../../bajutsu/common/scenario/models/actions/email.py), [`mailbox.py`](../../../bajutsu/common/mailbox.py)). Keys: [Email](../generated/scenario-steps.md#email).

- The mailbox comes from the target's `services.mailbox` config ([`services.py`](../../../bajutsu/common/config/schema/services.py)). Without one the step fails.
- `match` takes `to`, `subject`, and `subjectMatches` (a regex). Every set field must match, and
  the step needs at least one.
- Mail counts if it arrives after the step starts, and not before. The step polls about once a second until
  `timeout` seconds pass ([`loop/_functions.py`](../../../bajutsu/common/orchestrator/loop/_functions.py)).
- `extract: { var, bodyMatches }` stores the first capture group of the regex. With no group it
  stores the whole match. A matched message the regex does not hit fails the step.

## generate

Form: `generate: { random | datetime, into: { var } }` ([`generate.py`](../../../bajutsu/common/scenario/models/actions/generate.py), [`generate.py`](../../../bajutsu/common/orchestrator/actions/handlers/generate.py)). A single generator. Keys:
[Generate](../generated/scenario-steps.md#generate).

| Generator | Keys | Result |
|---|---|---|
| `random.string` | `length` (above 0), `charset`: `alnum` (default), `alpha`, `numeric`, `hex` | Random text. |
| `random.int` | `min`, `max` | An integer in the inclusive range. |
| `random.float` | `min`, `max`, `precision?` | A number in the range, rounded to `precision` places. |
| `random.uuid` | `{}` | A version 4 UUID. |
| `datetime` | `format?`, `offsetSeconds?`, `offsetMinutes?`, `offsetHours?`, `offsetDays?`, `timezone?` | The current time. |

- `random` holds a single generator, and `min` must not exceed `max`.
- `datetime` formats with a `strftime` pattern and defaults to `ISO 8601`.
- Offsets take a sign and combine. `timezone` is an Internet Assigned Numbers Authority (IANA) name and defaults to UTC.
- A bad pattern or zone fails at load.

## eval

Form: `eval: { from, ops, into }` ([`eval_step.py`](../../../bajutsu/common/scenario/models/actions/eval_step.py), [`eval_ops.py`](../../../bajutsu/common/scenario/models/actions/eval_ops.py), [`eval_.py`](../../../bajutsu/common/orchestrator/actions/handlers/eval_.py)). Keys: [Eval](../generated/scenario-steps.md#eval).

- It runs a fixed pipeline of operations over `from` and runs no code. The step stores a list result as
  compact JSON array text. It limits `from` and results to 1,048,576 characters.
- `into` is `{ var }`, or `{ vars: [a, b] }` to spread a list over names in order. `vars` needs a
  list result, and a shorter list fails the step. A pipeline that errors writes nothing.
- The loader checks every operation, its argument, and the string-or-list type flow before the run.

| Operation | Argument | In, out |
|---|---|---|
| `split` | separator string, or `{ by, regex? }` | string, list |
| `join` | separator string | list, string |
| `filter` | `{ matches \| equals \| contains \| notEmpty: true, not? }` | list, list |
| `pick` | `first`, `last`, or a zero-based index | list, string |
| `sort` | none, `asc`, `desc`, or `{ order, numeric? }` | list, list |
| `regex` | `{ pattern, group? }`, default group 0 | string, string |
| `replace` | `{ find, with, regex? }` | string, string |
| `substring` | `{ start, end? }` | string, string |
| `case` | `lower` or `upper` | string, string |
| `trim` | none | string, string |
| `json` | none | string, list |
| `count`, `unique`, `reverse` | none | list, string for `count`, list for the others |

## manual

Form: `manual: { label, bypass? }` ([`manual.py`](../../../bajutsu/common/scenario/models/actions/manual.py), [`manual.py`](../../../bajutsu/common/orchestrator/actions/handlers/manual.py)). Keys: [Manual](../generated/scenario-steps.md#manual).

[`record`](../../../bajutsu/record/loop.py) writes it when a human performed an operation the AI could not, such as a CAPTCHA. It
never passes at `run`: the step fails with `label` and the `bypass` hint. Replace it with a
deterministic step to make the scenario replayable.

## Example

```yaml
- name: create an order and wait until it is ready
  steps:
    - http:
        method: POST
        url: https://api.example.com/orders
        headers: { Content-Type: application/json }
        body: '{"item":"horse"}'
        status: [200, 201]
        saveBody: order
    - parseJson:
        from: "${vars.order}"
        extract:
          - { var: orderId, path: "data.id" }
    - http:
        url: https://api.example.com/orders/${vars.orderId}
        timeout: 30
        status: 200
        until: { json: { path: state, equals: ready } }
    - totp: { secret: "${secrets.otp_seed}", name: login, into: { var: code } }
    - otp: { from: login, into: { var: next } }
```

## References

- [`bajutsu/common/scenario/models/actions/`](../../../bajutsu/common/scenario/models/actions)
- [`bajutsu/common/orchestrator/actions/handlers/`](../../../bajutsu/common/orchestrator/actions/handlers)
- [`bajutsu/common/scenario/json_path.py`](../../../bajutsu/common/scenario/json_path.py)
- [`bajutsu/common/mailbox.py`](../../../bajutsu/common/mailbox.py)
- [`bajutsu/common/totp.py`](../../../bajutsu/common/totp.py)
- [`bajutsu/common/scenario/models/steps/parallel.py`](../../../bajutsu/common/scenario/models/steps/parallel.py)
