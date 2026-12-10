**English** · [日本語](BE-0569-web-headers-websocket-handshake-ja.md)

# BE-0569 — Send scoped request headers on the WebSocket handshake

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0569](BE-0569-web-headers-websocket-handshake.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Rejected** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0569") |
| Implementing PR | [#2840](https://github.com/bajutsu-e2e/bajutsu/pull/2840) |
| Topic | Platform support |
| Related | [BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction.md), [BE-0529](../BE-0529-web-browser-context-auth-injection/BE-0529-web-browser-context-auth-injection.md), [BE-0533](../BE-0533-websocket-step/BE-0533-websocket-step.md), [BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers.md) |
<!-- /BE-METADATA -->

## Introduction

> **Rejected — no Chromium mechanism adds a header to a page's WebSocket handshake inside a scope.**
> We measured six mechanisms on Chromium. The `Fetch` domain never pauses the handshake. The
> context-wide extra-header call of the Chrome DevTools Protocol (CDP) reaches every origin.
> Playwright's WebSocket routing takes no header for the real connection. A relay behind that routing
> sends the handshake from the runner instead of the browser and never sees a Web Worker's socket.
> We chose `Rejected` over `Deferred` because no browser feature exists that we could wait for. A
> future handshake-header method in CDP or in Playwright would start a fresh item.

This item lets the scoped headers of `subject.context.headers` reach a WebSocket handshake.
The page opens the socket on Chromium, and today the handshake carries no injected header.
The item first measures which Chromium mechanism can add a scoped header to the handshake.
Then it builds that mechanism. If none exists, it records the result and documents the limit.

## Motivation

[BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers.md) adds headers
through the `Fetch` domain of the Chrome DevTools Protocol (CDP). We measured that this domain does
not pause a WebSocket handshake. The handshake thus leaves the browser with no injected header.

An app that selects a variant, a tenant, or a feature flag by header gets inconsistent behavior. The
page's HTTP requests carry the header. Its live-update socket does not. The scenario then reaches
the right screen and receives the wrong data. The run then fails on an assertion far from
the cause.

The `websocket` step of
[BE-0533](../BE-0533-websocket-step/BE-0533-websocket-step.md) does not cover this case. That step
opens a socket from the runner and sends its own headers. A socket that the page opens is a
different connection.

Once this item ships, a reader can observe two differences:

- The handshake request of a page socket to the scoped origin carries the injected header. The run
  shows it in the evidence, with its value masked.
- A handshake to an origin outside the scope carries no injected header.

If the measurement finds no mechanism that holds the scope, the item ends with the measured table.
The docs then state the limit. An author no longer learns it from an assertion that did not pass.

## Detailed design

### Candidates to measure

The first unit measures each candidate against a local server that logs the handshake headers.

| Candidate | Scope | Open question |
|---|---|---|
| Playwright's WebSocket routing | Per socket address | Whether the handshake to the real server can take extra headers |
| A context-wide extra-header call of CDP | None | It would leak to every origin, so it qualifies only with a way to scope it |

A candidate qualifies when it adds the header to a handshake inside the scope and to none outside.
The measurement also checks three cases:

- A handshake after a redirect
- A `wss` address
- A socket opened from a Web Worker

### The gate

A qualifying candidate gets a build unit. If none qualifies, the item stops after the measurement.
It records the table and adds the limit to the docs of the `headers` group. The item then becomes
`Rejected`. Its Introduction opens with the rejection line that `roadmaps/AGENTS.md` requires.
A dated Progress entry keeps the measurement.

### Measured result

On 2026-12-08, Playwright 1.60 drove headless Chromium, release 158 of Chrome for Testing. A
local server logged the headers of every handshake. Its addresses were the scoped origin ("in"), a
second origin ("out"), and a scoped `wss` address. A page opened each
socket from its main frame and from a dedicated Web Worker. Each cell tells whether the server saw
the header. A cell reading `Leak` marks a header that arrived outside the scope. A cell reading
`Removed` marks a method that Chromium no longer offers.

| Candidate | Page, in | Page, out | `wss`, in | Worker, in | Worker, out |
|---|---|---|---|---|---|
| `Fetch` domain of [BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers.md) | No | No | No | No | No |
| `Network.setExtraHTTPHeaders` | Yes | Leak | Yes | Yes | Leak |
| The same call, switched on `Network.webSocketCreated` | No | Leak | No | Yes | Leak |
| `Network.setRequestInterception` | Removed | Removed | Removed | Removed | Removed |
| Playwright `route_web_socket` with `connect_to_server` | No | No | No | No | No |
| A relay behind `route_web_socket` | Yes | No | Yes | No | No |

No candidate qualifies, for these reasons:

- **The context-wide call.** `Network.setExtraHTTPHeaders` sends the value to every origin.
- **The switched call.** The handshake leaves before the event reaches the runner. Each value thus
  lands on the next socket, and the outcome depends on timing.
- **The removed method.** Chromium no longer offers `Network.setRequestInterception` at all.
- **Playwright's routing.** The page opens the real connection itself. The call that connects
  it, `connect_to_server`, takes no headers. The route never saw the two Worker sockets.
- **The relay.** The page got a mock socket, and Python opened the real connection with the header.
  The scope held for the page's sockets. The Worker sockets stayed unrouted, and an in-scope
  handshake thus carried no header. That gap alone fails the gate. The handshake also lost the
  browser's `Origin`, cookies, and user agent. This shape is the runner's `websocket` step (see
  Alternatives considered) placed behind the route.

The three extra cases add no candidate. The browser's WebSocket standard fails a handshake
answered with a redirect, and Chromium did so. No later handshake exists to carry a header. A `wss` address
behaved like a `ws` address in every row. Worker sockets got the header in the two
`Network.setExtraHTTPHeaders` rows alone.

The handshake evidence has nothing to record. The page's CDP connection did report the page's handshakes
with their headers. The report arrives as `Network.webSocketWillSendHandshakeRequest` events. No
injected header exists to list there.

### What stays as designed

The `headers` group, its scopes, and its merge rules follow [BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers.md) unchanged. The values join the masked set of
[BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction.md).

### Evidence for the handshake

The network collector builds each `network.json` exchange from the page's `requestfinished` event.
Playwright emits no such event for a WebSocket handshake. No exchange exists to carry the
`injectedHeaders` list.

The driver thus keeps a separate handshake record. It reads the CDP event
`Network.webSocketWillSendHandshakeRequest`. For each socket address, it lists the injected header
names. Each value stays masked. The record stays outside `request` assertions and mock matching.
No existing assertion changes meaning.

The record has one limit. A socket that a Web Worker opens may not reach the CDP target that the
record listens on. The measurement checks this case. The docs state the result.

### Prime directives

The change adds a header to a request. No Large Language Model (LLM) enters the run, and no fixed
wait appears. The headers stay in `targets.<name>` config, so the runner is the same across targets.

## Alternatives considered

**Treat the handshake as out of scope.** This choice costs nothing. It keeps the gap between a
page's HTTP requests and its socket.

**Send the header on every handshake.** A context-wide call would reach the handshake. It would also
send the value to every origin, which is the leak that the scope exists to prevent.

**A browser-launch setting.** A launch flag reaches every handshake.
The browser offers no scope for it.

**Use the runner's `websocket` step.** The step covers a socket that the runner opens. It cannot
change the socket that the page opens.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Measure the candidates on Chromium and record the go/no-go result
- [x] ~~The mechanism that qualifies, behind the existing `headers` group~~
  - Rejected: no candidate qualified (see Measured result).
- [x] ~~Evidence for the handshake, with masking~~
  - Rejected: with no injected header, the handshake record has nothing to list.
- [x] ~~Tests, a real-backend scenario, and the docs in both languages~~
  - Rejected: no code shipped. The docs of the `headers` group now state the measured limit.

Log:

- [#2840](https://github.com/bajutsu-e2e/bajutsu/pull/2840) — 2026-12-08, unit 1: measured six mechanisms on headless Chromium through Playwright. None added
  the header inside the scope alone, so the item became `Rejected`. The docs of the `headers` group
  now state the measured limit in both languages.

## References

- [BE-0565](../BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers.md): the Chromium design and its `Fetch` measurement
- [BE-0533](../BE-0533-websocket-step/BE-0533-websocket-step.md): the runner's `websocket` step
- `bajutsu/common/drivers/playwright/_request_headers.py`
- [Playwright `WebSocketRoute` reference](https://playwright.dev/python/docs/api/class-websocketroute)
