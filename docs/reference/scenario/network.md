# Network observation and mocks

This page covers how bajutsu observes an app's HTTP traffic on each platform. It also covers what an
iOS or Android app must contain for that to work. The scenario keys that use it are `network`,
`mocks`, and the `setMocks` step. Last, it covers how bajutsu records an observed exchange. It also covers what
`request` and `requestSequence` match against. The assertion forms are in
[assertions.md](assertions.md).

## How traffic is observed

| Platform | Observation | The app must |
|---|---|---|
| Web | The run subscribes to the browser context's `requestfinished` and `requestfailed` events in Playwright, so popups and new tabs count too ([`web_network.py`](../../../bajutsu/common/drivers/web_network.py)). A Service Worker's own requests are left out. Chromium reports a bodiless response the page never reads as `requestfailed`, and the run records that exchange too. | Nothing. |
| iOS Simulator | The app sends each exchange by `POST` to a [collector](../../../bajutsu/common/evidence/network/collector.py) bajutsu runs on `127.0.0.1`. | Link BajutsuKit and call `BajutsuNet.startIfEnabled()`. |
| iOS device | The same, with the collector bound to every interface. Requests are signed ([`_hmac_auth.py`](../../../bajutsu/common/evidence/network/_hmac_auth.py)). | The same. |
| Android | An OkHttp interceptor sends a `POST` to the collector, tunneled with `adb reverse` ([`pool.py`](../../../bajutsu/common/runner/pool.py)). | Add the BajutsuAndroid interceptor. |

Collection is on by default. [`evidence.collectNetwork`](../../../bajutsu/common/config/schema/evidence.py) sets it per target, and `--network` or
`--no-network` on [`run`](../generated/cli.md#bajutsu-run) overrides it. With it off, `run` writes no `BAJUTSU_MOCKS` and refuses `setMocks` ([`run/cli.py`](../../../bajutsu/run/cli.py)).
It also exits 2 before the first scenario when a scenario reads the network:

- an assertion of kind `request`, `event`, `requestSequence`, or `responseSchema`;
- a `wait: { until: { request } }` step.

Entries under the target's `hooks` count too. Without a collector, a check such as `count: 0` proves nothing.

## Web request headers

On Chromium or Firefox, `subject.context.headers` adds request headers to scoped origins ([phases](phases.md)). Chromium uses the Chrome DevTools Protocol. Firefox uses WebDriver BiDi on a local port. A `webkit` run fails before launch, since WebKit cannot scope an interception. A WebSocket handshake carries no injected header. It makes no difference whether the page or a Web Worker opens the socket. A context-wide header would reach the handshake and every other origin too.

To check how a server answers a header on a socket, use the [`websocket` step](steps-data.md#websocket). It opens a separate socket from the runner and sends its own `headers`. The page's own socket still carries no injected header.

## The iOS app contract

[BajutsuKit](../../../BajutsuKit/Sources/BajutsuKit/BajutsuNet.swift) is a Swift package for test and debug builds alone. It captures headers and bodies.

1. Add the package and call `BajutsuNet.startIfEnabled()` once at launch. It does nothing unless the
   launch environment asks for a feature.
2. Keep it out of release builds with a compilation condition. The launch keys are not a safe gate.

`run` writes these launch environment keys ([`pool.py`](../../../bajutsu/common/runner/pool.py), [`serialize.py`](../../../bajutsu/common/scenario/serialize.py)):

| Key | Purpose |
|---|---|
| `BAJUTSU_COLLECTOR` | The collector URL. A device gets one per machine address, and the app keeps the first that answers. |
| `BAJUTSU_COLLECTOR_TOKEN` | A per-run token the collector requires on every request. |
| `BAJUTSU_COLLECTOR_AUTH` | `hmac`: the app signs each request with the token instead of sending it. |
| `BAJUTSU_MOCKS` | The scenario's `mocks`, as JSON. A value the scenario sets in `launch.env` wins. |
| `BAJUTSU_CONTROL_CHANNEL` | `1` for a scenario that uses `setMocks` or hides touch markers for a `visual` capture. |

- Capture is a [`URLProtocol`](../../../BajutsuKit/Sources/BajutsuKit/BajutsuURLProtocol.swift) on `URLSession.shared` and on app-built sessions. It misses raw sockets,
  `WKWebView`, `Network.framework`, and SDKs that bypass `URLSession`.
- The app reports bodies whole.
- Beyond the loopback, the [collector](../../../bajutsu/common/evidence/network/_hmac_auth.py) accepts signed requests alone. A BajutsuKit that predates signing
  records nothing on a device until the app is rebuilt.
- The collector also receives screen-transition reports on `/transitions` ([`screen_transition.py`](../../../bajutsu/common/evidence/network/screen_transition.py)). They feed the readiness
  gate and the `settled` wait, never an assertion.

## The Android app contract

[BajutsuAndroid](../../../BajutsuAndroid/src/main/java/dev/bajutsu/android/BajutsuNet.kt) is a test and debug library. Android has no single HTTP interception point, so the app adds one.

1. Call `BajutsuNet.configure(launchEnv)` once at launch. The launch environment arrives as intent
   extras. It does nothing without `BAJUTSU_COLLECTOR`.
2. Add `.addInterceptor(BajutsuNet.interceptor())` to the `OkHttpClient.Builder`.
3. Allow cleartext HTTP to `127.0.0.1` with a `network_security_config`. Without it the report `POST`
   fails, and no exchange arrives.

- bajutsu sees OkHttp traffic alone, not `HttpURLConnection`, other clients, or a `WebView`.
- The library (same file) copies up to 64 KiB of a response body as the app reads it. It reports the
  exchange when the body ends or reaches that limit. A read error or the app closing the body also
  sends the report. A read error adds `error` beside the `status`.
- A body the app closes unread has no `responseBody`. A `responseSchema` assertion on it fails.
- The app may read less than 64 KiB and leave the body open. That exchange never arrives.
- Some exchanges skip that wait and carry no `responseBody`. These are `text/event-stream`, `101`,
  `204`, and `304` responses. A `HEAD` response and a zero-length one skip it too.
- The library skips a request body that is one-shot, duplex, of unknown length, or over 64 KiB.
- The app reports a transport error with `error` and no `status`, as iOS does.
- The library reads no `BAJUTSU_MOCKS` and has no control channel. `mocks` and `setMocks` stub no
  Android traffic.

## Recorded exchanges

An app reports one record per completed exchange, with request and response together ([source](../../../bajutsu/common/evidence/network/network_exchange.py)).
bajutsu never pairs a request with a response afterwards.

| Field | Meaning |
|---|---|
| `method`, `url`, `path` | `path` is the URL path without the query. |
| `status` | The response status. Absent when no response arrived. |
| `requestHeaders`, `responseHeaders` | Header maps. |
| `requestBody`, `responseBody` | Text. Absent when empty or not text. |
| `durationMs` | How long the exchange took. |
| `mocked` | `true` when a mock served it. |
| `error` | Why the exchange did not complete, for example a refused connection. The exchange keeps its `status` when the response arrived before the transfer broke off (web, iOS, and Android). |

- **Order.** The collector keeps exchanges in arrival order. `BajutsuKit` and `BajutsuAndroid` each
  send one report at a time. Arrival then follows the order in which the app reports. On iOS that is
  completion order: the app reports an exchange when it completes. Android differs. The app
  reports at the point [the Android app contract](#the-android-app-contract) states. For a response
  the app keeps reading, that point comes before the exchange ends. Examples are an event stream, a
  `101` upgrade, and a body past 64 KiB.
- **Scope.** bajutsu clears the collector before each scenario ([`pool.py`](../../../bajutsu/common/runner/pool.py)). Wait for the exchange before asserting.
  An assertion reads what the app has reported so far. A `wait: { until: { request: ... } }` is the
  condition wait.
- **Timing.** The collector stamps the receive time. `network.json` stores `startedAt` on the same wall
  clock as a step's start. The value is the receive time minus `durationMs`.
- **Web.** bajutsu records the exchange once Playwright reports that the request ended, complete or not. A body that is
  binary or unavailable is absent. An incomplete exchange has no `responseBody` and carries `error`. A
  request the page itself aborts is not recorded, so no `request` assertion counts it.
- **Step traffic.** An `http` step's request goes to `network.json` ([`step_exchanges.py`](../../../bajutsu/common/orchestrator/step_exchanges.py)). It carries `source: step`, a
  step index, and a phase. A `request` assertion never matches it. It reads the app's traffic.

bajutsu writes `network.json` per scenario, with masking applied, in the evidence directory.
Its path and the masking rules are in [outputs.md](../outputs.md).

## `network`

`network.filter.domains` is a list of domains. It limits which exchanges appear in the report's Steps
timeline ([`NetworkFilter`](../../../bajutsu/common/scenario/models/evidence/network_filter.py), [`panels.py`](../../../bajutsu/common/report/panels.py)). A server name matches a domain when it equals the domain or ends with `.` plus the domain. For
example, `example.com` covers `api.example.com`. An empty list shows all. The Network tab always lists every exchange.

## `mocks`

`mocks` is a list of stubs ([`Mock`](../../../bajutsu/common/scenario/models/mocks/mock.py)). A request matching `match` gets `respond` instead of the real server.

| Key | Meaning |
|---|---|
| `match` | `method`, `url`, `urlMatches`, `path`, `pathMatches`, `bodyMatches`, each must match. Set at least one: a `match` with none of them is a load error. |
| `respond.status` | Default `200` ([`MockResponse`](../../../bajutsu/common/scenario/models/mocks/mock_response.py)). |
| `respond.headers` | A map of strings. |
| `respond.body` | A string. |
| `respond.delayMs` | An artificial latency, applied by the stub. On the web, the page and other requests keep running while a response is held, so wait for its effect before asserting. |

- `match` is the request matcher of the assertions, minus `status` and `count`, which a mock ignores.
  A mock refuses `query` and `body` dictionaries, and a `match` needs at least one of `method`, `url`,
  `urlMatches`, `path`, `pathMatches`, or `bodyMatches`.
  An empty `urlMatches`, `pathMatches`, or `bodyMatches` fails to load, because it matches every
  request.
- The first stub in declared order that matches wins.
- `urlMatches`, `pathMatches`, and `bodyMatches` search the text, so they match unanchored. iOS
  evaluates them as International Components for Unicode (ICU) regular expressions. Web uses Python ones.
- A mocked request still appears in the observed exchanges, with `mocked: true`.
- Web fulfills a stub in the browser with the context's `route`. Popups and new tabs get it too, except a Service Worker's own requests ([`web_network.py`](../../../bajutsu/common/drivers/web_network.py)). iOS reads the table from `BAJUTSU_MOCKS` ([`BajutsuMocks.swift`](../../../BajutsuKit/Sources/BajutsuKit/BajutsuMocks.swift)).

## `setMocks`

`setMocks: [<mock>, ...]` replaces the app's whole stub table in the middle of a scenario. An empty
list removes every stub. The step waits up to 5 seconds for the app to confirm ([`control_channel.py`](../../../bajutsu/common/orchestrator/control_channel.py)).

- Failure: `control channel: ...`, when the app never confirms or refuses the table. A request already
  in flight may have used the old table.
- It needs the `xcuitest` backend with network collection on, and a BajutsuKit built with
  `-DBAJUTSU_ENABLE_CONTROL_CHANNEL`. `run` sets `BAJUTSU_CONTROL_CHANNEL=1` itself.
- [`run`](../../../bajutsu/run/cli.py) exits with code 2 before touching a device when a scenario uses it on another backend, with
  `--no-network`, inside a `web:` or `app:` block, or on a non-primary target.
- A target's `hooks` steps cannot use it ([`hooks.py`](../../../bajutsu/common/config/schema/hooks.py)).

## What `request` and `requestSequence` match

Both read the exchanges observed so far, as the [matcher](../../../bajutsu/common/assertions/network.py) above sees them.

- **`request`.** Every set field must match: `method` (case-insensitive), `url` (exact), `urlMatches`,
  `path` (exact), `pathMatches`, `status`, `bodyMatches`, and the `query` and `body` dictionaries.
  Without `count` it passes when at least one exchange matches. With `count` the number of matching
  exchanges must equal it.
- **One-to-one.** Each `request` entry without `count`, in one list, needs a distinct
  exchange. A broad matcher never takes the sole exchange a narrower one needs.
- **`requestSequence`.** Each matcher takes a distinct exchange at a later position than the previous
  one. Unrelated traffic may sit between them. `requestSequence` ignores `count`.
- **Mismatch.** A mismatch reports the number of exchanges seen. A one-candidate `query` or `body`
  mismatch names the first key that differs.

## Example

```yaml
- name: log submit answered by a mock, then by a failing one
  network:
    filter: { domains: [example.com] }
  mocks:
    - match: { method: POST, pathMatches: "/post$" }
      respond: { status: 201, body: "{\"ok\":true}" }
  steps:
    - tap: { id: log.submit }
    - wait: { until: { request: { method: POST, path: /post, status: 201 } }, timeout: 6 }
    - setMocks:
        - match: { method: POST, path: /post }
          respond: { status: 500 }
    - tap: { id: log.submit }
  expect:
    - requestSequence:
        - { method: POST, path: /post, status: 201 }
        - { method: POST, path: /post, status: 500 }
```

## References

- [`bajutsu/common/evidence/network/`](../../../bajutsu/common/evidence/network)
- [`bajutsu/common/drivers/web_network.py`](../../../bajutsu/common/drivers/web_network.py)
- [`bajutsu/common/assertions/network.py`](../../../bajutsu/common/assertions/network.py)
- [`bajutsu/common/orchestrator/control_channel.py`](../../../bajutsu/common/orchestrator/control_channel.py)
- [`bajutsu/common/scenario/models/mocks/`](../../../bajutsu/common/scenario/models/mocks)
- [`bajutsu/common/scenario/models/evidence/network.py`](../../../bajutsu/common/scenario/models/evidence/network.py)
- [`BajutsuKit/Sources/BajutsuKit/`](../../../BajutsuKit/Sources/BajutsuKit)
- [`BajutsuAndroid/src/main/java/dev/bajutsu/android/`](../../../BajutsuAndroid/src/main/java/dev/bajutsu/android)
