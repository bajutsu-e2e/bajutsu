**English** · [日本語](BE-0568-web-headers-firefox-webkit-ja.md)

# BE-0568 — Send scoped request headers from Firefox and WebKit

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0568](BE-0568-web-headers-firefox-webkit.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0568") |
| Implementing PR | [#2841](https://github.com/bajutsu-e2e/bajutsu/pull/2841) |
| Topic | Platform support |
| Related | [BE-0076](../BE-0076-web-cross-browser-engines/BE-0076-web-cross-browser-engines.md), [BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction.md), [BE-0529](../BE-0529-web-browser-context-auth-injection/BE-0529-web-browser-context-auth-injection.md), [BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers.md) |
<!-- /BE-METADATA -->

## Introduction

This item lets a scenario send scoped request headers from Firefox and WebKit. Today
`subject.context.headers` works on Chromium alone. A merged block with headers on any other engine
fails before the browser starts. The item first measures two ways to intercept requests outside
Chromium. Then it builds the one that holds the scope, or it records that none does.

[BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers.md) shipped the
headers on Chromium. It used the Chrome DevTools Protocol (CDP), which Firefox and WebKit do not
offer. That item named two candidates for the other engines. It measured neither.

## Motivation

A scenario that needs a request header cannot run on Firefox or WebKit today. The author has one option:
to drop the engine from the run. Writing `context: null` is no way around the limit.
That value drops the header on Chromium too, along with the Cookies and the storage state. The engine matrix of
[BE-0076](../BE-0076-web-cross-browser-engines/BE-0076-web-cross-browser-engines.md) thus loses
the scenarios that sign in or select a variant by header.

Plain Playwright cannot close the gap. [BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers.md) measured two route-handler methods on all three
engines. One method leaks the header to a redirect target. The other loses the header at the next
hop and breaks event streams.

Once this item ships, a reader can observe three differences:

- A scenario with `context.headers` starts under `--browser firefox` and `--browser webkit`.
  No error appears before launch.
- A request to the scoped origin carries the header, and a request to another origin carries none.
  A redirect from the scoped origin to another origin keeps the header off the second hop.
- One such scenario run with `--browsers chromium,firefox,webkit` returns three matrix cells.
  Today two of them are engine errors.

Suppose the measurement shows that no candidate holds the scope. The item then ends with the
measured table and no code. The item becomes `Rejected`. It carries the rejection line that
`roadmaps/AGENTS.md` requires. A dated Progress entry keeps the table. The engine check stays, and
its message cites the table.

## Detailed design

### Two candidates to measure

Neither candidate has a measurement, so the first unit measures both on Firefox and WebKit.

| Candidate | Engines | What it needs |
|---|---|---|
| WebDriver BiDi request interception | Firefox | A second browser connection outside Playwright, because Playwright 1.60 exposes no public BiDi connection |
| A local proxy that adds the headers | Firefox and WebKit | A certificate that the browser accepts for encrypted traffic, and a new dependency |

WebKit implements no BiDi interception that we know of. The measurement confirms that absence
before the item relies on BiDi.

### The measurement and its gate

The first unit runs each candidate against a local server on each engine. It records the same
properties that [BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers.md) recorded on Chromium:

- A redirect to an origin outside the scope carries no injected header.
- A redirect from outside into the scope gets the header.
- The context's own Cookies still travel.
- An event stream reaches the page as the server sends it.
- The HTTP cache stays enabled in a scenario with no mocks.
- A cross-origin preflight does not appear.

A candidate passes on an engine when it holds all six. The result gates the rest of the item.
An engine with no passing candidate stays off the supported list. The engine check keeps rejecting
that engine.

### What stays as designed

The `headers` group, its scopes, its merge rules, and its evidence follow [BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers.md) unchanged. The
manifest, `network.json`, and the masking names behave the same on every supported engine. The
header names join the masked-header set of
[BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction.md).

The engine check of [BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers.md) uses a fixed list of Chromium browsers. This item replaces that list
with the one that the measurement produces. The error message keeps naming the field and the
browser.

### Prime directives

The feature adds headers to requests. No Large Language Model (LLM) enters the run. The headers
live in `targets.<name>` config, and the runner stays the same across targets. The feature adds no
fixed wait.

A proxy would carry decrypted traffic with live credentials. Suppose the measurement picks it.
The design then binds the proxy to the loopback interface. It gives the proxy a certificate of its
own for each run. It refuses any client except the run's browser.

## Alternatives considered

**Plain Playwright route handlers.** [BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers.md) measured both methods. Neither holds the scope.

**Set `extra_http_headers` on the context.** The call has no scope and leaks every header.

**Keep the Chromium-only limit.** This choice costs nothing. The engine matrix keeps losing the
scenarios that need a header.

**A `headers: null` form per engine.** It would drop the header on Chromium too. [BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers.md) declined it.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Measure both candidates on Firefox and WebKit, and record the go/no-go result
- [x] Interception for each engine that passes, behind the existing `headers` group
- [x] Engine check that follows the measured list
- [x] Evidence on every supported engine
- [x] Tests, a real-backend scenario, and the docs in both languages

Log:

- [#2841](https://github.com/bajutsu-e2e/bajutsu/pull/2841) — unit 1: measured both candidates on Firefox 150 and WebKit 26.4 against two loopback
  origins, over HTTP and over HTTPS, on the six properties.
  - WebDriver BiDi passes all six on Firefox, and keeps the HTTPS certificate checks as they are. Two
    constraints apply. Firefox answers `session.new` only while Playwright keeps delivering events.
    A context that existed when the session subscribed loses Playwright's script world, so the
    driver opens its scenario context after the session. Firefox allows one BiDi session, so no
    other local process can take the connection over.
  - WebKit has no BiDi: Playwright's WebKit fails to start with the flag.
  - The local proxy passes all six on both engines over plain HTTP. Over HTTPS, neither engine
    trusts a per-run certificate authority without a system-wide change, so the proxy needs the
    context to ignore every certificate error. That is the no-go for WebKit.
- [#2841](https://github.com/bajutsu-e2e/bajutsu/pull/2841) — units 2–5: added `BidiHeaderInjector` (`_bidi_headers.py`) with the interface of the
  CDP one, so the driver picks one per engine. Firefox joined `HEADER_BROWSERS`. The engine check
  now refuses WebKit alone, with the measured reason. The evidence path needed no change: the
  driver reads `injected_header_names` from whichever injector it holds. Added unit tests with a
  recorded connection, the Firefox runs of the `web`-marked test, a CI step for it, and the docs in
  both languages. The `web` extra gained `websockets`.
- WebKit stays unsupported. A scenario that needs the header there fails before launch. The
  proxy form is the revival path, and it needs a decision on trusting the run's certificate
  authority.

## References

- [BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers.md): the Chromium design and the two unmeasured candidates
- [BE-0076](../BE-0076-web-cross-browser-engines/BE-0076-web-cross-browser-engines.md): the engine axis
- `bajutsu/common/drivers/playwright/_request_headers.py`
- [WebDriver BiDi network module](https://w3c.github.io/webdriver-bidi/#module-network)
