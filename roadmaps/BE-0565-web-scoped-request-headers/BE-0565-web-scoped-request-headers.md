**English** · [日本語](BE-0565-web-scoped-request-headers-ja.md)

# BE-0565 — Send scoped request headers from the web browser on Chromium

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0565](BE-0565-web-scoped-request-headers.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0565") |
| Implementing PR | [#2826](https://github.com/bajutsu-e2e/bajutsu/pull/2826) |
| Topic | Platform support |
| Related | [BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md), [BE-0076](../BE-0076-web-cross-browser-engines/BE-0076-web-cross-browser-engines.md), [BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction.md), [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks.md), [BE-0529](../BE-0529-web-browser-context-auth-injection/BE-0529-web-browser-context-auth-injection.md) |
<!-- /BE-METADATA -->

## Introduction

This item lets a web target or a scenario add request headers to the requests of chosen origins. The
headers go under `subject.context.headers`. The default scope is the app's own origin. Bajutsu adds
the headers through the Chrome DevTools Protocol (CDP). CDP controls Chromium-based browsers. The feature thus works on Chromium alone.

[BE-0529](../BE-0529-web-browser-context-auth-injection/BE-0529-web-browser-context-auth-injection.md)
designed these headers together with Cookies and storage state. The Cookie half shipped. The header
half stopped at its technical spike. This item replaces the header design of [BE-0529](../BE-0529-web-browser-context-auth-injection/BE-0529-web-browser-context-auth-injection.md).

## Motivation

Apps switch behavior on a request header. Examples are a feature flag, an A/B bucket, and a tenant.
Another is a check that decides whether to serve the mobile site. A scenario cannot set such a header
today, so it cannot reach the screen that the header selects.

A header set on the whole browser context would solve that and leak at the same time. Map tiles, an
analytics tag, and an external identity provider would all receive the value. The header needs a
scope.

[BE-0529](../BE-0529-web-browser-context-auth-injection/BE-0529-web-browser-context-auth-injection.md) designed the scope on Playwright's route handler, a callback that intercepts requests. We
measured two ways to use that handler with Playwright 1.60 on Linux:

| Method | Chromium | Firefox | WebKit |
|---|---|---|---|
| Continue the request with headers added | Leaks them to a redirect target | Leaks them | Leaks them |
| Fetch and fulfill each hop, at a redirect | The next hop loses them | The next hop loses them | Cannot return a redirect |
| Fetch and fulfill, on an event stream | The page gets no event | The page gets no event | The page gets no event |

Neither method holds a scope on any engine. CDP has a `Fetch` domain that pauses a request before it
leaves the browser. That domain pauses each redirect hop separately, and it lets the response stream.
Firefox and WebKit offer no CDP.

Once this item ships, a reader can observe three differences on Chromium:

- A scenario reaches a screen that a request header selects.
- A redirect from the app to another origin carries no injected header.
- The file `network.json` lists, per exchange, the headers that Bajutsu added.

## Detailed design

### The `headers` group

The group joins `cookies` and `storageState` under `subject.context`. A web target writes it under
`targets.<name>.subject.context`. A scenario writes it under `preconditions.subject.context`.

```yaml
context:
  headers:
    values: { X-Feature-Variant: mobile }
    scope: sameOrigin        # sameOrigin (default) | all | ["https://api.example.test"]
```

| Scope | Requests that get the headers |
|---|---|
| `sameOrigin` | Requests to the origin of the target's `subject.url` |
| `all` | Every request |
| A list | The `sameOrigin` requests, plus the requests to each listed origin |

An origin is a protocol, a hostname, and a port. A list entry is a Uniform Resource Locator (URL) of an origin. An entry with a path or a query is a load error
that names the field. The scope tests the address of the request, not the page that sends it.

A header name that the Fetch standard forbids, such as `Cookie` or `Host`, is a load error. A Cookie
goes in `cookies`. A value accepts the same tokens as a Cookie value: `${hooks.*}`, `${secrets.*}`,
and `${row.*}`.

### Merging the two levels

The `values` map merges key by key, and header names compare case-insensitively. The scenario's
entry wins. A `scope` governs the headers written at its own level alone. An inherited header keeps
the target's scope. A scenario thus cannot widen where a header it never wrote travels.
`preconditions.subject.context: null` drops the whole inherited block, as it does today.

### Supported engines

The group works when the run's browser is `chromium`, `chrome`, or `edge`. On `firefox` or `webkit`,
a merged block with headers fails before the browser starts. The message names the field and the
browser. Sending the request without its header would fail later on an assertion and hide the cause.

The check uses the browser that the run resolves, including the `--browser` and `--browsers` flags. The design thus has a limit. A scenario that needs a header cannot run on Firefox or WebKit.
`context: null` is no way around it per engine. It drops the headers on Chromium too, and it drops
the Cookies and storage state as well.

### Adding the headers

The web driver opens one CDP connection on the browser, not on a page. We measured that a
connection on a page misses popups and Service Workers. A connection on the browser reaches both. It
also reaches Web Workers, frames from another origin, and each later browser context. The driver
opens the connection before the first page and opens it again after `relaunch`.

The driver enables the `Fetch` domain with one URL pattern per scoped origin, and `*` for the scope
`all`. A request outside every pattern never pauses. For a paused request, the handler works as
follows:

1. It picks the headers whose scope matches the origin of the request.
2. It removes a header of the same name that the page already sends.
3. It continues the request with the remaining headers and the picked ones.

We measured these properties on Chromium:

| Property | Result |
|---|---|
| Redirect to an origin outside the scope | The hop carries no injected header |
| Redirect from outside into the scope | The hop gets the header |
| The context's own cookies | The browser still sends them |
| An event stream | Events reach the page as the server sends them |
| The HTTP cache | It stays enabled in a scenario with no mocks |
| A Cross-Origin Resource Sharing preflight | The injected header triggers none |

The last row matters to an author. A listed origin receives the header even when its server never
allowed that header name. The scope is the single barrier.

The handler never continues a matching request without its headers. Suppose the continue call fails
on a live page. The driver then fails the request. The scenario fails and names the address. The
handler ignores an error from a page that already closed.

### Keeping paused requests moving

The runner uses the synchronous interface of Playwright. That interface delivers browser events
during a Playwright call alone. A paused request thus waits while the runner sleeps. We measured a request held for the whole
of a 2-second sleep. An email wait could then hold the request that sends the email. A `sleep` step would hold each
matching request for its whole length.

The web driver thus offers an idle wait that keeps delivering events. The run loop takes each pause
through the drivers of the scenario, not through the clock directly. It cuts the pause into short
slices and gives the slices to those drivers in turn. A pause thus keeps its duration with any
number of targets, and no new fixed wait appears. A paused request waits for its driver's next
slice at most. A driver with nothing to deliver sleeps through its slice. The web driver uses the
idle wait when its context carries headers.

The idle wait has one limit. Some calls block without touching the browser. Such a call still holds
a matching request until the call returns.

### Mocks

A mock keeps working as it does today, with no change to its handler. We measured the two together.
A mocked request never reaches the header handler and never leaves the browser. An unmocked request
gets its headers. Mocks still disable the HTTP cache, as they do today.

### Evidence and masking

The manifest records each injected header name and its scope, and no value.

Each `network.json` exchange gains an `injectedHeaders` list of names. The page's own view of a
request does not show the added headers. The CDP handler thus records what it added. It keys the
record on the method and the address. The network collector attaches that record to each exchange. Two requests with the same address always
get the same names. A missing or empty list means none. A mocked exchange lists none.

The collector adds each injected name to the exchange's `requestHeaders` with a masked value. The
names also join the run's masked-header set
([BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction.md)).
Suppose a header value reads a command's output through `${hooks.*}`. Bajutsu then masks that
output, as if the command entry set `mask: true`
([BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks.md)).

The evidence has one limit. The network collector listens on the page. A request from a Service
Worker or a popup gets the header but never becomes an exchange.

### What the design leaves out

- Firefox and WebKit.
- The WebSocket handshake. We measured that `Fetch` does not pause it, so it carries no injected
  header.

Headed mode and the installed `chrome` and `edge` browsers are not measured yet. The first unit of
work measures them. A browser that fails the measurement leaves the supported list.

### Prime directives

The group is plain data that the runner applies before the first step. Nothing in it branches or
calls a Large Language Model (LLM), so assertions keep the verdict. The idle wait adds no fixed
pause. The header names and values live in config and scenario files, so the tool stays app-agnostic.

## Alternatives considered

**Continue the request with headers on a route handler.** The headers follow each redirect. They
reach any origin on all three engines.

**Fetch and fulfill each hop on a route handler.** Redirects and streams break. The table under
*Motivation* shows how each engine fails.

**Set `extra_http_headers` on the context.** The call is one line, but it has no scope.

**Open the CDP connection per page.** Popups and Service Workers would miss the headers.

**Pause every request and filter in the handler.** Third parties would then wait too. The option
gains nothing.

**Handle the pauses on a separate thread over a remote debugging port.** This design needs no idle
wait. It also opens an unauthenticated control port on a browser that holds live credentials.

**Intercept through WebDriver BiDi.** BiDi is a newer browser protocol. Firefox implements its
request interception. Playwright 1.60 offers a public connection for CDP
and none for BiDi. This path would thus need a second browser connection outside Playwright. We did
not measure it. A later item should measure it before it takes the proxy path.

**Run a local proxy that adds the headers.** A proxy would cover all three engines. It must decrypt encrypted traffic. That needs a certificate that the browser accepts and a new dependency. We did not measure
it. A later item can take this path when a project needs headers on Firefox or WebKit.

**Drop the headers alone.** A `headers: null` form would keep the Cookies on Firefox and
WebKit. It would still drop the header on Chromium, so it gives no per-engine choice. We
accept the limit and add no such form.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Measure headed mode and the installed `chrome` and `edge` browsers
- [x] Schema, merge rules, and the engine check for `subject.context.headers`
- [x] The CDP connection and header handler in the web driver
- [x] The idle wait in the web driver and the run loop
- [x] Evidence: manifest names, `injectedHeaders`, and masking
- [x] Tests, a real-backend scenario, and the docs in both languages

Log:

- [#2826](https://github.com/bajutsu-e2e/bajutsu/pull/2826) — unit 1: measured the CDP `Fetch` handler on three browsers. They were
  headless Chromium, headed Chromium under Xvfb, and an installed Chrome 158.
  Each scoped the header to the app's origin and kept it off a cross-origin redirect hop. Each held
  a paused request for a whole `time.sleep`. The build environment has no Edge binary. Edge thus
  joins the supported list on its Chromium engine, and the docs call it unmeasured.
- [#2826](https://github.com/bajutsu-e2e/bajutsu/pull/2826) — units 2–5: added `WebHeaders` and its merge to `subject.context`. Added the engine check in
  `WebEnvironment.start` and `RequestHeaderInjector` over a browser-level CDP connection. Added
  `PumpingClock` for the run loop's pauses. Added the manifest's `requestHeaders`, `injectedHeaders`
  on each exchange, and the masked names and command-output values.
- [#2826](https://github.com/bajutsu-e2e/bajutsu/pull/2826) — unit 6: added unit tests and a `web`-marked test against real Chromium and two loopback origins.
  Updated the docs in both languages. The real-backend check is that pytest, not a demo scenario.
  The demo's static server cannot echo the headers it receives.

## References

- [BE-0529](../BE-0529-web-browser-context-auth-injection/BE-0529-web-browser-context-auth-injection.md),
  the Cookie and storage-state half and the first header spike
- `bajutsu/common/drivers/playwright/playwright_driver.py` (`_new_context`, `relaunch`)
- `bajutsu/common/drivers/web_network.py` (`WebNetworkCollector`)
- [Chrome DevTools Protocol, `Fetch` domain](https://chromedevtools.github.io/devtools-protocol/tot/Fetch/)
