# Network observation and mocks

This page covers how bajutsu observes an app's HTTP traffic on each platform, what an iOS or Android
app must contain for that to work, and the scenario keys that use it: `network`, `mocks`, and the
`setMocks` step. It also covers how an observed exchange is recorded and what `request` and
`requestSequence` match against. The assertion forms are in [assertions.md](assertions.md).

Source: `bajutsu/common/evidence/network/`, `bajutsu/common/drivers/web_network.py`,
`bajutsu/common/assertions/network.py`, `bajutsu/common/orchestrator/control_channel.py`,
`bajutsu/common/scenario/models/mocks/`, `bajutsu/common/scenario/models/evidence/network.py`,
`BajutsuKit/Sources/BajutsuKit/`, `BajutsuAndroid/src/main/java/dev/bajutsu/android/`

## How traffic is observed

| Platform | Observation | The app must |
|---|---|---|
| Web | The run hooks the page's `requestfinished` event in Playwright. | Nothing. |
| iOS Simulator | The app POSTs each exchange to a collector bajutsu runs on `127.0.0.1`. | Link BajutsuKit and call `BajutsuNet.startIfEnabled()`. |
| iOS device | The same, with the collector bound to every interface. Requests are signed. | The same. |
| Android | An OkHttp interceptor POSTs to the collector, tunneled with `adb reverse`. | Add the BajutsuAndroid interceptor. |

Collection is on by default. `evidence.collectNetwork` sets it per target, and `--network` or
`--no-network` on `run` overrides it. With it off, `run` writes no `BAJUTSU_MOCKS` and refuses `setMocks`.

## The iOS app contract

BajutsuKit is a Swift package for test and debug builds only. It captures headers and bodies.

1. Add the package and call `BajutsuNet.startIfEnabled()` once at launch. It does nothing unless the
   launch environment asks for a feature.
2. Keep it out of release builds with a compilation condition. The launch keys are not a safe gate.

`run` writes these launch environment keys:

| Key | Purpose |
|---|---|
| `BAJUTSU_COLLECTOR` | The collector URL. A device gets one URL per host address, and the app keeps the first that answers. |
| `BAJUTSU_COLLECTOR_TOKEN` | A per-run token the collector requires on every request. |
| `BAJUTSU_COLLECTOR_AUTH` | `hmac`: the app signs each request with the token instead of sending it. |
| `BAJUTSU_MOCKS` | The scenario's `mocks`, as JSON. A value the scenario sets in `launch.env` wins. |
| `BAJUTSU_CONTROL_CHANNEL` | `1` for a scenario that uses `setMocks` or hides touch markers for a `visual` capture. |

- Capture is a `URLProtocol` on `URLSession.shared` and on app-built sessions. It misses raw sockets,
  `WKWebView`, `Network.framework`, and SDKs that bypass `URLSession`.
- Bodies are reported whole.
- Beyond the loopback, the collector accepts only signed requests. A BajutsuKit that predates signing
  records nothing on a device until the app is rebuilt.
- The collector also receives screen-transition reports on `/transitions`. They feed the readiness
  gate and the `settled` wait, never an assertion.

## The Android app contract

BajutsuAndroid is a test and debug library. Android has no single HTTP hook, so the app adds one.

1. Call `BajutsuNet.configure(launchEnv)` once at launch. The launch environment arrives as intent
   extras. It does nothing without `BAJUTSU_COLLECTOR`.
2. Add `.addInterceptor(BajutsuNet.interceptor())` to the `OkHttpClient.Builder`.
3. Allow cleartext HTTP to `127.0.0.1` with a `network_security_config`. Without it the report POST
   fails, and no exchange arrives.

- Only OkHttp traffic is seen, not `HttpURLConnection`, other clients, or a `WebView`.
- A response body is copied up to 64 KiB. A request body is skipped when it is one-shot, duplex,
  of unknown length, or over that limit.
- A transport failure is reported with no `status`, as iOS does.
- The library reads no `BAJUTSU_MOCKS` and has no control channel, so `mocks` and `setMocks` stub no
  Android traffic.

## Recorded exchanges

An app reports one record per completed exchange, holding the request and the response together.
No request is paired with a response afterwards.

| Field | Meaning |
|---|---|
| `method`, `url`, `path` | `path` is the URL path without the query. |
| `status` | The response status. Absent when no response arrived. |
| `requestHeaders`, `responseHeaders` | Header maps. |
| `requestBody`, `responseBody` | Text. Absent when empty or not text. |
| `durationMs` | How long the exchange took. |
| `mocked` | `true` when a mock served it. |
| `error` | Why no response arrived. Set only without a `status`. |

- **Order.** Exchanges are kept in arrival order, which is completion order. A request that finishes
  second is second, whatever its start time.
- **Scope.** The collector is cleared before each scenario. An assertion reads what has been reported
  so far, so wait for the exchange before asserting. A `wait: { until: { request: ... } }` is the
  condition wait.
- **Timing.** The collector stamps the receive time. `network.json` stores `startedAt`, the receive
  time minus `durationMs`, on the same wall clock as a step's start.
- **Web.** An exchange is recorded when Playwright reports the request finished. A body that is
  binary or unavailable is absent.
- **Step traffic.** An `http` step's own request is written to `network.json` with `source: step`, its
  step index, and its phase. A `request` assertion never matches it, since it reads the app's traffic.

`network.json` is written per scenario, redacted, in the scenario's evidence directory. Its path
and the redaction rules are in [outputs.md](../outputs.md).

## `network`

`network.filter.domains` is a list of domains. It limits which exchanges appear in the report's Steps
timeline. A host matches a domain when it equals it or ends with `.` and it, so `example.com` covers
`api.example.com`. An empty list shows all. The Network tab always lists every exchange.

## `mocks`

`mocks` is a list of stubs. A request matching `match` gets `respond` instead of the real server.

| Key | Meaning |
|---|---|
| `match` | `method`, `url`, `urlMatches`, `path`, `pathMatches`, `bodyMatches`, AND-ed. Set at least one: a `match` with none of them loads, then stubs every request on iOS and none on web. |
| `respond.status` | Default `200`. |
| `respond.headers` | A map of strings. |
| `respond.body` | A string. |
| `respond.delayMs` | An artificial latency, applied by the stub. |

- `match` is the request matcher of the assertions, minus `status` and `count`, which a mock ignores.
  `query` and `body` dictionaries are refused in a mock.
- The first stub in declared order that matches wins.
- `urlMatches`, `pathMatches`, and `bodyMatches` search the text, so they match unanchored. iOS
  evaluates them as ICU regular expressions and web as Python ones.
- A mocked request still appears in the observed exchanges, with `mocked: true`.
- Web fulfills a stub in the browser with `page.route`. iOS reads the table from `BAJUTSU_MOCKS`.

## `setMocks`

`setMocks: [<mock>, ...]` replaces the app's whole stub table in the middle of a scenario. An empty
list removes every stub. The step waits up to 5 seconds for the app to confirm.

- Failure: `control channel: ...`, when the app never confirms or refuses the table. A request already
  in flight may have used the old table.
- It needs the `xcuitest` backend with network collection on, and a BajutsuKit built with
  `-DBAJUTSU_ENABLE_CONTROL_CHANNEL`. `run` sets `BAJUTSU_CONTROL_CHANNEL=1` itself.
- `run` exits with code 2 before touching a device when a scenario uses it on another backend, with
  `--no-network`, inside a `web:` or `app:` block, or on a non-primary target.
- A target's `hooks` steps cannot use it.

## What `request` and `requestSequence` match

Both read the exchanges observed so far, as the matcher above sees them.

- **`request`.** Every set field must match: `method` (case-insensitive), `url` (exact), `urlMatches`,
  `path` (exact), `pathMatches`, `status`, `bodyMatches`, and the `query` and `body` dictionaries.
  Without `count` it passes when at least one exchange matches. With `count` it needs exactly that
  many.
- **One-to-one.** Several `request` entries without `count`, in one list, each need a distinct
  exchange. A broad matcher never takes the only exchange a narrower one needs.
- **`requestSequence`.** Each matcher takes a distinct exchange at a later position than the one
  before it. Unrelated traffic may sit between them. `count` is ignored.
- **Failure.** A failure reports how many exchanges were observed. A one-candidate `query` or `body`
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
