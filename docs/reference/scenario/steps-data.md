# Scenario steps: data

These steps work with data instead of the screen. They cover network calls, parsing, mocks, and codes.
They also cover mail, generated values, and string pipelines. Most write a result into `${vars.<name>}` for later
steps. The step frame is in [input steps](steps-input.md). Each action links to its key table in
the [generated step schema](../generated/scenario-steps.md).

Source: `bajutsu/common/scenario/models/actions/`, `bajutsu/common/orchestrator/actions/handlers/`,
`bajutsu/common/scenario/json_path.py`

All steps here except `setMocks` run in the runner process, beside the device, on every backend.
They need no capability token. `${vars.*}` and `${secrets.*}` tokens are allowed in their values.

## http

Form: `http: { url, method?, headers?, body?, status?, saveBody?, saveStatus?, ... }`. Keys:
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

- A fixture ref in `bodyFile`, `multipart`, or a `websocket` `send` entry resolves against the
  scenario file's directory. It stays inside the root that file loads under.
- A refused connection, a status mismatch, and a read past the time limit each fail the step.
- Each step leaves one exchange in the run's network record.

**Wait form.** Add `timeout` (seconds) with `status` or `until`. The request repeats every
`interval` seconds (0.5 to 60, default 1) until the deadline.

- `until` and `failOn` are body conditions: `{ bodyMatches: <regex> }` or
  `{ json: { path, equals | in | matches } }`. They need `timeout` and `method: GET`.
- `failOn` fails the step at once when it holds, whatever the status.
- `timeout` needs method `GET` or `HEAD`, and cannot go with `bodyFile` or `multipart`.

**Stream form.** `stream: { kind: sse, timeout, until?, idleTimeout?, maxEvents?, maxBytes? }`.

- `timeout` (at most 3600 seconds) bounds the whole step. `idleTimeout` bounds the gap between
  chunks and defaults to `timeout`.
- `until` is `{ event?, data? }` and needs at least one. The read stops at the first matching event.
- `maxEvents` defaults to 10000 and `maxBytes` to 16 MiB. Crossing either fails the step.
- `saveEvents: <name>` keeps the parsed events for the `streamEvents` assertion and `events.json`.
  A name can be saved once per run.
- `saveEventData: { event, which: first | last, var }` stores one event's `data`.
- A stream accepts only 2xx `status` values, and rejects `timeout`, `requestTimeout`, and `saveBody`.

## parallel

Form: `parallel: { steps: [<http>, <http>, ...], statusCounts? }`. Keys:
[Parallel](../generated/scenario-steps.md#parallel).

- It releases 2 to 32 `http` steps together and waits for every one.
- `statusCounts` maps a status to how many responses must carry it, for example `{ 201: 1, 409: 1 }`.
  The counts must sum to the number of steps. The server decides which request gets which status.
- A child takes only `name` and `from` as modifiers. A child cannot use `status`, `timeout`,
  `requestTimeout`, or `stream`, and two children cannot save into one variable.

## websocket

Form: `websocket: { url, until, timeout, send?, headers?, saveMessages?, saveMatched? }`. Keys:
[Websocket](../generated/scenario-steps.md#websocket).

- `url` starts with `ws://` or `wss://`. `timeout` is required, above 0 and at most 300 seconds.
- `send` frames go out in order. Each entry holds exactly one of `text`, `json`, or `file`. A
  `file` entry is a binary frame.
- `until` holds exactly one of `json` or `text`. `json` is a non-empty list of `{ path, equals | in }`
  that must all hold on one frame. `text` is `{ contains | matches }`.
- `saveMessages` stores every received frame as a JSON array. `saveMatched` stores the matching
  frame.
- The step fails on a handshake error, a close code, or the deadline. It also fails on a frame over
  1 MiB or more than 1000 unmatched frames. Every outcome writes `websocket-<n>.json` as evidence.
- It needs the `websocket` extra: `pip install 'bajutsu[websocket]'`.

## parseJson

Form: `parseJson: { from, extract: [{ var, path }, ...] }`. Keys:
[ParseJson](../generated/scenario-steps.md#parsejson).

- `path` is object keys and zero-based indexes, as in `data.items[0].id`. The grammar is
  fixed, not a query language.
- A string value is stored as is. Any other value is stored as compact JSON text.
- All entries resolve together, or none is written. A bad path or an unresolved path fails the
  step. So does text over 1,048,576 characters. Each `var` appears once.

## setMocks

Form: `setMocks: [<mock>, ...]`. Keys: [Mock](../generated/scenario-steps.md#mock). Match and
response keys are in [network](network.md).

- It replaces the app's whole stub table, so `[]` removes every stub. The step waits for the app to
  confirm.
- It fails when the run has no in-app control channel, or when the app never confirms.
- A `mock` `match` takes the request-side fields only. `query` and `body` dictionaries are refused;
  use `urlMatches` or `bodyMatches`.
- Config `hooks` steps refuse it. Put it in a scenario's own steps.

## totp and otp

Forms: `totp: { secret, into?, name?, minRemaining? }`, `otp: { from, into, minRemaining? }`. Keys:
[Totp](../generated/scenario-steps.md#totp), [Otp](../generated/scenario-steps.md#otp).

- `totp` computes an RFC 6238 code with a 30-second window from a base32 `secret`, usually
  `${secrets.<name>}`. An invalid secret fails the step.
- Give `into: { var }`, `name`, or both. `name` registers the secret as a generator, so a later
  `otp` step reads a fresh code with `from: <name>` and no secret. Reusing a name with a different
  secret fails.
- `otp` fails when its generator has not run yet in execution order.
- `minRemaining` (1 to 30) waits for the next window when the current one has fewer seconds left.
  `totp` allows it only with `into`.

## email

Form: `email: { match, extract, timeout }`. Keys: [Email](../generated/scenario-steps.md#email).

- The mailbox comes from the target's `services.mailbox` config. Without one the step fails.
- `match` takes `to`, `subject`, and `subjectMatches` (a regex), combined with AND. At least one
  is required.
- Only mail that arrives after the step starts counts. The step polls about once a second until
  `timeout` seconds pass.
- `extract: { var, bodyMatches }` stores the first capture group of the regex. With no group it
  stores the whole match. A matched message the regex does not hit fails the step.

## generate

Form: `generate: { random | datetime, into: { var } }`. Exactly one generator. Keys:
[Generate](../generated/scenario-steps.md#generate).

| Generator | Keys | Result |
|---|---|---|
| `random.string` | `length` (above 0), `charset`: `alnum` (default), `alpha`, `numeric`, `hex` | Random text. |
| `random.int` | `min`, `max` | An integer in the inclusive range. |
| `random.float` | `min`, `max`, `precision?` | A number in the range, rounded to `precision` places. |
| `random.uuid` | `{}` | A version 4 UUID. |
| `datetime` | `format?`, `offsetSeconds?`, `offsetMinutes?`, `offsetHours?`, `offsetDays?`, `timezone?` | The current time. |

- `random` holds exactly one generator, and `min` must not exceed `max`.
- `datetime` formats with a `strftime` pattern and defaults to ISO 8601.
- The offsets are signed and combine. `timezone` is an IANA name and defaults to UTC.
- A bad pattern or zone fails at load.

## eval

Form: `eval: { from, ops, into }`. Keys: [Eval](../generated/scenario-steps.md#eval).

- It runs a fixed pipeline of operations over `from` and runs no code. A list result is stored as
  compact JSON array text. `from` and results are limited to 1,048,576 characters.
- `into` is `{ var }`, or `{ vars: [a, b] }` to spread a list over names in order. `vars` needs a
  list result, and a shorter list fails the step. A failed pipeline writes nothing.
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

Form: `manual: { label, bypass? }`. Keys: [Manual](../generated/scenario-steps.md#manual).

`record` writes it when a human performed an operation the AI could not, such as a CAPTCHA. It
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
