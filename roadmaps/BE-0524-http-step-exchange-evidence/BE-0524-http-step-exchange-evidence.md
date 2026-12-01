**English** · [日本語](BE-0524-http-step-exchange-evidence-ja.md)

# BE-0524 — Record the http step's request and response in the run's evidence

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0524](BE-0524-http-step-exchange-evidence.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0524") |
| Implementing PR | [#2666](https://github.com/bajutsu-e2e/bajutsu/pull/2666) |
| Topic | Verification & coverage |
| Related | [BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps.md), [BE-0048](../BE-0048-behavioral-protocol-assertions/BE-0048-behavioral-protocol-assertions.md), [BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction.md), [BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary.md), [BE-0348](../BE-0348-absolute-timestamp-recording/BE-0348-absolute-timestamp-recording.md), [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md), [BE-0444](../BE-0444-multi-target-evidence-per-target-folders/BE-0444-multi-target-evidence-per-target-folders.md), [BE-0472](../BE-0472-eval-step-value-operations/BE-0472-eval-step-value-operations.md) |
<!-- /BE-METADATA -->

## Introduction

The `http` step sends a request through the Hypertext Transfer Protocol (HTTP) and keeps nothing of
the exchange. A failed step reports `http: expected status 200, got 403`, and the run directory holds
no trace of the URL, the headers, or the response body. This item records each `http` step's request
and response as an entry in the scenario's `network.json`, the file that already holds the traffic of
the app under test. The entry passes through the same redaction as every other network entry, and the
report shows it on the step's row.

## Motivation

A scenario uses the `http` step to prepare test data, to trigger a webhook, to fetch a value for a
later step, or to check an API response. When such a step fails in CI, the first question is what the
runner sent and what came back. Today the run answers neither.

- The step reads the status and the body into memory and discards the rest
  (`bajutsu/common/orchestrator/actions/handlers/http.py`).
- `network.json` holds only the app's own traffic: the exchanges a collector observed, or Playwright
  reported, during the scenario. The step's traffic never reaches the collector.
- `scenario.yaml` keeps the definition before `${vars.*}` interpolation, so the values actually sent
  are unrecoverable.
- With the `timeout` of [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md), the step
  repeats the request. The run does not say how many times it sent, or what the last response was.

A reader must then reproduce the call by hand. That is hard when the data depends on time or on a
credential only CI holds. The gap also leaves the evidence uneven. [BE-0048](../BE-0048-behavioral-protocol-assertions/BE-0048-behavioral-protocol-assertions.md)
made the contracts an app observes part of what a run can check. The runner's own calls to the same
services are the one kind of traffic a run does not show.

After this item ships, a reader opens a failed `http` step's row in `report.html` and sees the status,
the duration, and the start of the masked response body. The same exchange sits in `network.json` with
`source: "step"`. A run whose step carries a `${secrets.*}` value in its URL or headers leaves no
plaintext of that value anywhere in the run directory.

## Detailed design

### What a step exchange is

Each `http` step produces one `NetworkExchange` (`bajutsu/common/evidence/network/network_exchange.py`)
in the scenario's `network.json`. The model gains eight optional fields. A page exchange leaves them
unset, so existing files keep their shape.

| Field | Meaning |
|---|---|
| `source` | `"step"` for an exchange the `http` step made. Absent means the app's own traffic. |
| `stepIndex` | The `index` of the step outcome this request belongs to, as the manifest records it |
| `phase` | `setup` or `cleanup` for an `http` step in those phases. Absent for the main steps |
| `attempts` | How many requests the step sent. Set only when it sent more than one |
| `error` | Why the request got no response. Set only when there is no `status` |
| `bodyTruncated`, `responseBodyBytes`, `responseBodySha256` | What the stored body omits (see the body rules) |

Each phase numbers its step outcomes from zero, so `stepIndex` alone is ambiguous.

An example entry:

```json
{
  "source": "step",
  "stepIndex": 3,
  "method": "POST",
  "url": "https://api.example.test/v1/items",
  "status": 201,
  "requestHeaders": { "Authorization": "[REDACTED]", "Content-Type": "application/json" },
  "requestBody": "{\"name\":\"fixture-1\"}",
  "responseHeaders": { "Content-Type": "application/json" },
  "responseBody": "{\"id\":\"…\"}",
  "startedAt": 1764200000.12,
  "durationMs": 412
}
```

`startedAt` is absolute wall-clock time, on the same footing as a step's own start
([BE-0348](../BE-0348-absolute-timestamp-recording/BE-0348-absolute-timestamp-recording.md)). The
recorder stamps the same monotonic instant a collector entry carries. `_write_network`'s existing
conversion (`received + wall_offset_s - duration`) then stays the one place a wall clock enters the
file. A request that got no response is recorded with no `status` and an `error` string, which the report's
network panel already renders.

### Recording is always on

The step records its exchange whether or not the run asked for network evidence. The `--network` option
controls capture of the app's traffic. The step is a deliberate request the scenario author wrote, so
omitting its record saves nothing. The scenario's `network.json` is written when either source has an
entry, and the entries of both sources share the file, ordered by `startedAt`.

A scenario can declare more than one target. The run then writes one `network.json` per target
folder and no file at the scenario's root. An `http` step is not bound to a target, so its exchange
goes into the primary target's `network.json`.

### How the exchange reaches the pipeline

Every step handler shares one signature, and that signature returns nothing. It also carries neither
the step's phase nor its outcome index. The handler signature therefore stays as it is.

Instead, the run loop owns a per-scenario recorder for step exchanges. The loop already assigns each
step outcome its `index`, and it knows which phase it is running. Before it dispatches an `http`
step, the loop hands the recorder the phase and index. The handler reaches the recorder through an
ambient `ContextVar`, the channel `bajutsu/common/drivers/tracing.py` already uses for the same
problem. Each worker thread holds its own context, so two scenarios running under `workers > 1`
never share a recorder. A caller with no run loop, such as the REPL, finds no recorder and records
nothing. The `http` handler adds its exchange to the
recorder, and the recorder stamps `phase` and `stepIndex` onto it. When the scenario ends, the
pipeline reads the recorder and passes its entries to the sink along with the collector's exchanges.

The change stays inside the run loop, the `http` handler, and the pipeline. No other handler sees the
recorder.

### Repeated requests

With `timeout`, the step keeps one entry for the last request, with `attempts` set to the number of
requests sent. Recording every attempt would put about one entry per second into the file for the
whole wait, and the earlier responses carry the same information as the last in the common case: a
status other than the expected one. When the deadline passes, the last response or error is the entry.

### Bodies

Redaction runs before anything shortens a body. A secret cut in half by truncation could slip past a
masker that matches whole values, so the writer masks the full text first and cuts afterward.
The binary check decodes the body before `redact_exchange`, so a text body reaches the redactor as text.
Truncation and hashing run as a new stage in the sink, after `redact_exchange`.

- **Limit.** A body whose UTF-8 encoding exceeds 64 KiB is cut to its first 64 KiB of encoded
  bytes, at a character boundary. `bodyTruncated` is `true`. `responseBodyBytes` carries the encoded
  length of the masked body before the cut, the length this stage can still measure. The limit is a fixed constant in this
  item; making it configurable is left for a later item.
- **Hash.** `responseBodySha256` exists only for text bodies. It is the hash of the masked, untruncated text. The hash of the raw
  body would let a reader test guesses against a low-entropy secret, so the hash follows the masking.
- **Binary content.** A body that does not decode as UTF-8 is not stored and gets no hash. The entry
  carries only `responseBodyBytes`. Raw bytes cannot be masked, so their hash would be the same
  guessing oracle the Hash bullet rules out. The step today decodes with replacement characters.
  `saveBody` keeps that lenient decode, so no scenario's variable changes. The strict decode belongs
  to the recorder alone and decides only what the entry stores.

### Redaction

Entries go through `RunArtifactWriter.write_exchanges`, the sink entry point that
[BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary.md) made the only
way to write an exchange. The configured `redact.headers` and `redact.fields`, the known
`${secrets.*}` values in their common encodings, the default credential headers of
[BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction.md), and
the credential patterns therefore apply to these entries as they do to the app's traffic. The URL is
stored after interpolation, so the redactor also masks a secret in a query string. `redact_exchange`
gains `error` among the keys it scrubs as free text, since the step's failure text can quote the URL.

A credential the step *receives* is the one secret those rules cannot reach. An opaque access token
in a `POST /oauth/token` response matches no configured name, no known `${secrets.*}` value, and no
credential shape. An `http` step whose request carried a `${secrets.*}` value therefore registers its
response body with the scenario's `DerivedSecrets`
([BE-0472](../BE-0472-eval-step-value-operations/BE-0472-eval-step-value-operations.md)). Today
`saveBody` registers nothing, and `parseJson` propagates a secret only from a secret input, so the
taint chain breaks at the `http` step. With the registration, the redactor masks the body in this
entry and in everything else the scenario writes.

The failure reason keeps its current text. The response body goes into the exchange alone, because
the reason travels through more writers than the exchange does.

### The report

The report already renders `network.json` in its Network panel, including headers and bodies, so a
step exchange appears there with no change. This item adds a link from the step's row: a step whose
(`phase`, `stepIndex`) pair has an exchange shows its status, its duration, and the first lines of the masked response
body, and the row opens the matching panel entry.

### Consumers of `network.json`

Four surfaces decide what to do with `source: "step"`, besides the Network panel above, which renders
every entry unchanged. The first three read the file. The fourth reads the collector's live exchanges.

- **Endpoint coverage** compares observed endpoints with the endpoints the suite asserts on. A call
  the runner made to a fixture service is not the app's endpoint, so coverage skips step entries.
  Coverage reads the file through two readers, `read_exchanges` (`bajutsu/analysis/coverage/`)
  and `read_exchanges_via_store` for `serve` (`bajutsu/serve/operations/coverage/`).
  The skip goes in one helper both call, so the two views cannot disagree.
- **The trace timeline** merges every `network.json` entry into its list of events. It keeps step
  entries and marks them as step traffic.
- **The report's Result table** interleaves every entry with the step rows. It skips `source: "step"`
  entries, because the step row's own summary shows them. A setup or cleanup exchange does not belong
  on the main timeline.
- **The `request` and `responseSchema` assertions** read the collector's live exchanges, not the
  file. They keep ignoring step exchanges, so a match count never changes because a step ran. Letting
  an assertion see step exchanges, selected by `source`, is a separate item.

### Prime directives

| Directive | How this item honors it |
|---|---|
| AI never judges | No model is involved. The verdict still comes from assertions and step results |
| Determinism first | Recording adds no wait and changes no step outcome |
| App-agnostic | The step and the file format are the same for every target |

### Work breakdown

| # | Work | Done when | Depends on |
|---|---|---|---|
| 1 | Add the model fields | A page exchange serializes as before, and a step exchange carrying `error` round-trips | none |
| 2 | Add the run loop's step-exchange recorder, and capture the exchange in the `http` step, with `attempts` and errors, where the recorder alone decodes the body as strict UTF-8, keeping text as a string, or recording only the byte length when the body does not decode. `saveBody` keeps its lenient decode | The recorder stamps the right `phase` and `stepIndex`, and a fake server shows the exchange for success, a wrong status, a timeout, and a refused connection | 1 |
| 3 | Merge step exchanges into the scenario's `network.json` through the sink (the primary target's file in a multi-target scenario), with recording always on. Truncate and hash after `redact_exchange`, and `redact_exchange` scrubs `error`. Register a secret-bearing step's response body with `DerivedSecrets` | A run without `--network` writes the file, a `${secrets.*}` value or a token received in exchange for one never appears in plaintext, and step and collector entries sort into one `startedAt` order | 2 |
| 4 | Teach the readers about `source` and add the step-row summary | Coverage skips step entries in both readers, the Result table skips them too, and a failed step's row shows the masked body start | 3 |
| 5 | Update the documents in both languages | `docs/scenarios.md`, `docs/architecture.md`, and their Japanese mirrors describe the entry | 4 |

## Alternatives considered

| Alternative | Why it was not chosen |
|---|---|
| Save the body to a variable and write it from an `afterScenario` hook | A hook receives no variables, only a few environment variables such as `BAJUTSU_RUN_ID` and `BAJUTSU_VERDICT`. Whatever it wrote would also sit outside the redaction boundary |
| Write a separate `http.json` | The report panel and the coverage reader would each need a second code path for the same shape of data |
| Record only when `--network` is set | The step is an explicit request, and its record is what a failed step needs most |
| Record every attempt of a `timeout` wait | One entry per second for the whole wait buries the entries that matter. The last response and the count carry the useful part |
| Put the response body in the failure reason | The reason travels through more writers than an exchange does. The exchange is the single place the redactor owns |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Model fields
- [x] Capture in the `http` step
- [x] Merge into `network.json` through the sink
- [x] Readers and the step-row summary
- [x] Documents in both languages

Log:

- [#2666](https://github.com/bajutsu-e2e/bajutsu/pull/2666), 2026-11-30: Recorded each `http` step's exchange in `network.json` through the sink, with truncation and hashing after masking, secret registration of a secret-bearing response, the coverage and report readers, and the documents.

## References

| Item | Why it matters here |
|---|---|
| [BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps.md) | The origin of the `http` step |
| [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md) | The `timeout` wait whose repeated requests this item summarizes |
| [BE-0048](../BE-0048-behavioral-protocol-assertions/BE-0048-behavioral-protocol-assertions.md) | The network assertions that read the app's exchanges |
| [BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction.md) | The default masking of credential headers |
| [BE-0331](../BE-0331-artifact-redaction-boundary/BE-0331-artifact-redaction-boundary.md) | The sink every exchange must pass through |
| [BE-0348](../BE-0348-absolute-timestamp-recording/BE-0348-absolute-timestamp-recording.md) | The absolute timestamps a step exchange shares |
| [BE-0444](../BE-0444-multi-target-evidence-per-target-folders/BE-0444-multi-target-evidence-per-target-folders.md) | The per-target evidence folders a multi-target scenario writes |
| [BE-0472](../BE-0472-eval-step-value-operations/BE-0472-eval-step-value-operations.md) | The `DerivedSecrets` a received credential registers with |
