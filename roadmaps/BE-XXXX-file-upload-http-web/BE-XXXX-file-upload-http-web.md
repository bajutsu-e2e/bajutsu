**English** · [日本語](BE-XXXX-file-upload-http-web-ja.md)

# BE-XXXX — Send files with the http step and hand them to a web file input

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-XXXX](BE-XXXX-file-upload-http-web.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Approved** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| Topic | Scenario authoring features |
| Related | [BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps.md), [BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md), [BE-0090](../BE-0090-uploaded-config-command-execution/BE-0090-uploaded-config-command-execution.md), [BE-0174](../BE-0174-scenario-ref-path-containment/BE-0174-scenario-ref-path-containment.md), [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md), [BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence.md) |
<!-- /BE-METADATA -->

## Introduction

A scenario cannot send a file today. The `http` step sends a text body, and the web backend cannot fill a file input. This item closes both gaps.

The `http` step gains two ways to send file contents. One is a raw binary body (`bodyFile`), and the other is a `multipart` form. A new web step, `chooseFiles`, hands files to an `<input type=file>`. It never opens the operating system's file dialog. Each step reads fixed files from disk, so the run stays deterministic.

## Motivation

Services often accept images, audio, documents, or Comma Separated Values (CSV) files. A flow that begins with an upload (ingest, process, show the result) has no test path. Neither an Application Programming Interface (API) call nor the UI can start it. The `http` step encodes its `body` string as Unicode Transformation Format 8-bit (UTF-8) text. A binary file or a multipart form never reaches the server intact.

On the web, a "choose a file and upload" screen often leads into a main feature. A scenario stops at that screen. Mobile has `selectPhotos` for the system photo picker. The web backend answers that step with an unsupported-action error. A page has no photo picker.

The change works when two scenarios pass. The first sends an audio file through the `http` step as `audio/wav`. The step's record lists the file name, the size, and a Secure Hash Algorithm 256 (SHA-256) digest. The record holds no bytes. The second scenario hands a Portable Document Format (PDF) file to a web file input. The scenario then continues to the screen after the upload.

## Detailed design

### The `http` step: `bodyFile` and `multipart`

A step takes at most one of three body forms. The load check fails a step that sets two or more.

| Form | Meaning |
|---|---|
| `body` | A text body, encoded as UTF-8 (today's behavior) |
| `bodyFile` | The bytes of one file, sent unchanged |
| `multipart` | A list of parts, each with a `name` and either a `value` or a `file` |

A `multipart` part may carry its own `contentType` and `filename`. The filename defaults to the file's base name. The step fails a `name`, `filename`, or `contentType` that holds a line break or a double quote. A line break here means a carriage return or a line feed. With this check, no `${...}` substitution can forge a part header. The step derives the boundary from the SHA-256 digests of the file parts alone. A run thus sends the same bytes every time. A `value` can carry a substituted secret. The request's `Content-Type` records the boundary unmasked. A boundary derived from a `value` would be the guessing oracle that BE-0524's hash rule rules out. The step fails by name when the bytes of any part, a file's or a `value`'s, hold the boundary. Otherwise it sets the request's `Content-Type` itself.

A scenario that sets a `Content-Type` header together with `multipart` fails to load. The check ignores the header name's case. A hand-written header cannot carry the boundary that the step generates. With `bodyFile`, the scenario sets `Content-Type` in `headers`. The step ignores the case of that header's name too. The default is `application/octet-stream`.

```yaml
- http: { method: POST, url: "https://api.example.test/v1/audio", bodyFile: fixtures/sample.wav,
          headers: { Content-Type: audio/wav }, status: 201, saveBody: uploaded }

- http:
    method: POST
    url: https://api.example.test/v1/documents
    multipart:
      - { name: file, file: fixtures/sample.pdf, contentType: application/pdf }
      - { name: title, value: "sample" }
    status: 201
```

The step reads each file when it runs. The `timeout` wait ([BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md)) keeps its restriction to `GET` and `HEAD`. The load check also fails a step that sets `timeout` together with `bodyFile` or `multipart`. An upload is never repeated.

### Paths

A file path resolves from the directory of the scenario file. The result must stay inside the suite root, the scenarios directory the load started from. Components under `use:` and `dataFile` already follow this rule ([BE-0174](../BE-0174-scenario-ref-path-containment/BE-0174-scenario-ref-path-containment.md)). The new fields reuse its check, `contained_ref`. Like `seedPhotos`, the loader rewrites each path through that check in place. Both scenario loaders, `load_expanded.py` and `run/cli.py`, call the same resolver. The rewrite reaches every step list a scenario holds. Those lists are `setup`, `steps`, `cleanup`, and `interrupts`. The rewrite covers nested bodies too. A step in a config's `hooks` resolves the same way. The base is the config file's directory. The root is the suite root, as `hooks.use` already has it. A step that a `hooks.use` component file brings resolves from that file's directory instead. The component's own nested `use:` and its commands already do. The rewrite runs while the component applies, after its `with` values substitute. A path fails when it leaves the root through `..` segments, an absolute path, or a symbolic link.

A file path may hold no `${...}` token once components and data rows have expanded. The load check fails a path that does. The tokens `${params.*}` and `${row.*}` substitute first. A component or a data-driven scenario can thus name its fixture. A surviving token such as `${vars.*}` fails. The load check covers every path before the run starts. A step at run time knows no suite root, so a later check would have nothing to compare against.

The containment rule matters for a hosted run, which unpacks an uploaded bundle ([BE-0090](../BE-0090-uploaded-config-command-execution/BE-0090-uploaded-config-command-execution.md)). Without it, a bundle could make the worker read a file the bundle did not ship. The load check also requires each path to name an existing, readable file. A missing fixture thus fails before the run starts. A fixture that a setup command writes during the run is out of scope. The files must exist when the scenario loads. A read that fails at run time fails the step by name. The error never escapes the handler. An unreadable file never becomes an empty body.

### Evidence

[BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence.md) records each `http` step's request and response. Each step gets one `NetworkExchange` in the scenario's `network.json`. The entry passes through BE-0524's masking boundary. This item adds a `requestFiles` list to that entry. It holds four facts for each file sent:

- the file name
- the size in bytes
- the SHA-256 digest
- the `Content-Type`

The function `redact_exchange` gains `requestFiles` among the fields it scrubs. It masks each entry's file name and `Content-Type` as free text. A part's `filename` or `contentType` can carry a substituted secret. The entry stores no request body for `bodyFile` or `multipart`. A reader can tell which fixture a run sent, and the evidence directory holds no copy of it. A fixture is content the scenario author wrote, not a secret. Its digest is thus no guessing oracle in the sense of BE-0524's hash rule. A text `body` keeps the treatment BE-0524 gives it. The same boundary keeps a `${secrets.X}` value masked. A `${secrets.*}` value in any part field makes the request secret-bearing in BE-0524's sense. The fields are `name`, `value`, `filename`, and `contentType`. The step then registers its response body with `DerivedSecrets`. This part of the item lands after BE-0524, and the entry format is BE-0524's.

### The web step: `chooseFiles`

```yaml
- chooseFiles: { into: { id: upload-input }, files: [fixtures/sample.pdf] }
```

The `into` field is a selector. The `files` field lists paths under the same rules as above. The load check fails an empty `files` list. An empty list tells `set_input_files` to clear the input, so the step would pass sending nothing. The step also fails two or more paths against an input without the `multiple` attribute. The error names the input, rather than letting Playwright's own message surface. The step resolves once and does not wait. Suppose the page mounts its upload control late. The scenario then waits on a visible element that appears with it, such as the styled button. The Playwright driver gains a `choose_files` method. It resolves the selector with a dedicated query. The query covers every `input[type=file]`, hidden ones included. The ordinary snapshot skips an element with no box, so it would never find a hidden input. The uniqueness check still applies to the query's matches. The method then calls Playwright's `set_input_files` on the matched element handle. That call sets the files and triggers the page's `input` and `change` events without a dialog.

The selector may match a hidden input, a common layout behind a styled button. The occlusion check refuses to act on a covered element. It does not apply here, because `set_input_files` sends no pointer input. An ambiguous selector still fails at once (prime directive 2). The check counts matches among the file inputs the query returned, not the whole snapshot. A selector that is ambiguous for `tap` can thus be unique here. A selector that matches no file input fails as not found, naming the selector.

Every other driver raises the unsupported-action error that `select_photos` raises on the web backend. Preflight refuses a scenario that uses `chooseFiles` on a backend without the capability. It treats the step like other capability-bound steps.

### Prime directives

| Directive | How this item meets it |
|---|---|
| AI never judges | Both steps send fixed files. A check stays a status code or an assertion |
| Determinism | No new wait or pause exists. The dialog never opens, so no operating-system timing enters the run |
| App-agnostic | The steps name no app. Per scenario, the Uniform Resource Locator (URL), the selector, and the fixture paths differ |

### Work breakdown

| # | Work | Main files | Done when | Depends on |
|---|---|---|---|---|
| 1 | Add `bodyFile` and `multipart` with load checks and path containment | `http_request.py`, `scenario/load_expanded.py`, `run/cli.py`, `config/schema/hooks.py`, `scenario/hook_components.py` | A step fails to load when it sets two or more body forms. It also fails when a part has both or neither of `value` and `file`. A `Content-Type` header in any letter case beside `multipart` fails it too, as does `timeout` beside `bodyFile` or `multipart`. A path that leaves the suite root through `..`, an absolute path, or a symbolic link fails to load. A path naming a missing or unreadable file fails to load. A path built from `${params.*}` or `${row.*}` loads and is contained. A path holding `${vars.*}` fails. A path in a nested body, in `setup`, `cleanup`, or `interrupts`, or in a config's `hooks` is contained too. A path in a `hooks.use` component file resolves from that file's directory | none |
| 2 | Send the new bodies and record file evidence on BE-0524's exchange | `handlers/http.py`, `evidence/network/network_exchange.py`, `evidence/redaction.py` | A stub server receives identical bytes and correct parts. A part header with a line break or a double quote fails the step. A `bodyFile` step with a lowercase `content-type` header sends that media type, not `application/octet-stream`. A part whose bytes hold the boundary fails by name. Changing only a `value` part leaves the boundary unchanged. A fixture that fails to read at run time fails the step by name. A `bodyFile` or `multipart` entry stores no `requestBody`. A `${secrets.*}` value in a part's `filename` or `contentType` stays masked in `network.json`. A `multipart` `value` that carries `${secrets.*}` leaves the received token masked too. The file shows each `requestFiles` entry | 1, and BE-0524 |
| 3 | Add `chooseFiles` with its capability, preflight entry, and Playwright method | `scenario/models`, `scenario/load_expanded.py`, `run/cli.py`, `config/schema/hooks.py`, `scenario/hook_components.py`, `handlers/gestures.py`, `drivers/base/driver.py`, `drivers/dom.py`, `drivers/base/capability.py`, `capability/capability_preflight.py`, `drivers/tracing.py`, `playwright_driver.py` | A test page's `change` handler gets the file through a hidden input. A `files` path that leaves the suite root or holds `${...}` fails to load. A `files` path in a nested body, in `setup`, `cleanup`, or `interrupts`, or in a config's `hooks` is rewritten and contained too. A `files` path naming a missing file fails to load. A `files` path in a `hooks.use` component file resolves from that file's directory. An empty `files` list and extra paths on a single-file input fail. A selector that matches two file inputs fails as ambiguous, and one ambiguous only among other elements still resolves. A selector that matches no file input fails as not found, naming the selector. Preflight refuses the step elsewhere | 1 |
| 4 | Update the documents in both languages | `docs/scenarios.md`, `docs/dsl-grammar.md`, `docs/architecture.md` | The three pages describe both steps and their limits | 2, 3 |

### Open questions

| Question | State |
|---|---|
| A size limit for one file | A large file read at once could exhaust memory. The handler's 30-second socket timeout (`_REQUEST_TIMEOUT`) applies to an upload too, and no scenario field raises it, so an upload that takes longer than 30 seconds to send, or to get a response, fails as a generic request error. Streaming the file and a config cap are candidates |
| `chooseFiles` in a mobile web view | It needs a mechanism other than `set_input_files`, so this item leaves it out |

## Alternatives considered

| Alternative | Why not |
|---|---|
| Run `curl` from a config lifecycle command | The exchange leaves the scenario, and the evidence and masking boundary no longer cover it |
| Put base64 text in `body` | It works when the server accepts base64, and no other time |
| Drive the file dialog with the pointer | The dialog belongs to the operating system, outside the page, and its timing varies |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [ ] Model and load checks for `bodyFile` and `multipart`
- [ ] Sending the new bodies with file evidence
- [ ] `chooseFiles` with its capability, preflight, and Playwright driver
- [ ] Documents in both languages

## References

| Item | Why it matters here |
|---|---|
| [BE-0036](../BE-0036-utility-steps/BE-0036-utility-steps.md) | The origin of the `http` step |
| [BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md) | The web backend that gains `chooseFiles` |
| [BE-0090](../BE-0090-uploaded-config-command-execution/BE-0090-uploaded-config-command-execution.md) | Why a hosted run must keep file paths inside the bundle |
| [BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md) | The preflight that refuses a step a backend cannot run |
| [BE-0174](../BE-0174-scenario-ref-path-containment/BE-0174-scenario-ref-path-containment.md) | The suite-root containment that `use:` and `dataFile` already follow |
| [BE-0515](../BE-0515-http-status-wait/BE-0515-http-status-wait.md) | The `timeout` wait that repeats the request |
| [BE-0524](../BE-0524-http-step-exchange-evidence/BE-0524-http-step-exchange-evidence.md) | The `NetworkExchange` that carries the per-file record |
