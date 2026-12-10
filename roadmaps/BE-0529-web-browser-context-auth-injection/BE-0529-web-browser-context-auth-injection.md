**English** · [日本語](BE-0529-web-browser-context-auth-injection-ja.md)

# BE-0529 — Inject cookies, storage state, and scoped headers into the web browser context

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0529](BE-0529-web-browser-context-auth-injection.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0529") |
| Implementing PR | [#2782](https://github.com/bajutsu-e2e/bajutsu/pull/2782) (spike, schema, context wiring), [#2804](https://github.com/bajutsu-e2e/bajutsu/pull/2804) (evidence, demo, docs), [#2818](https://github.com/bajutsu-e2e/bajutsu/pull/2818) (scratch directories, token check) |
| Topic | Platform support |
| Related | [BE-0031](../BE-0031-data-driven-scenarios/BE-0031-data-driven-scenarios.md), [BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md), [BE-0076](../BE-0076-web-cross-browser-engines/BE-0076-web-cross-browser-engines.md), [BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction.md), [BE-0174](../BE-0174-scenario-ref-path-containment/BE-0174-scenario-ref-path-containment.md), [BE-0228](../BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation.md), [BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure.md), [BE-0464](../BE-0464-web-navigate-step/BE-0464-web-navigate-step.md), [BE-0468](../BE-0468-runson-family-and-any-of/BE-0468-runson-family-and-any-of.md), [BE-0469](../BE-0469-runson-destination-blocks/BE-0469-runson-destination-blocks.md), [BE-0470](../BE-0470-subject-group-rename/BE-0470-subject-group-rename.md), [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks.md), [BE-0501](../BE-0501-scenario-command-hooks/BE-0501-scenario-command-hooks.md) |
<!-- /BE-METADATA -->

## Introduction

This item lets a web target start a scenario already signed in. A `subject.context` block holds
cookies, a Playwright storage-state file, and extra request headers. The web backend applies the
block to the browser context before the first step runs. The `headers` group carries a scope. The
default scope sends the headers to the app's own origin alone.

[BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md) lists seeded `localStorage` and cookies as launch inputs of the web backend. No code applies
them. Today a scenario reaches a screen behind a login by driving the login screen through the UI.

## Motivation

A deterministic test cannot always sign in through the UI. Some logins cannot run on every build.
Examples are logins behind single sign-on, an external identity provider, or a CAPTCHA. Multi-factor
authentication is another obstacle. Some organizations forbid automated sign-in against
production-like systems. Teams in that position issue tokens for test sessions out of band, with a
script. They hand such a token to the browser as a Cookie.

Bajutsu gives that token no way in. The `new_context` call of the web driver receives
`reduced_motion` and a device descriptor ([BE-0228](../BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation.md)). Nothing in the code calls `add_cookies`,
`storage_state`, or `extra_http_headers`.

Headers raise a second need. Apps switch behavior on a request header. Examples are a feature flag,
an A/B bucket, and a tenant. Another is a check that decides whether to serve the mobile site.

A header set on the whole context would also reach every third-party request. Map tiles, an analytics
tag, and a fetch from a Web Worker are examples. A custom header can break a cross-origin request.
It triggers a Cross-Origin Resource Sharing preflight there. Such a broad header also hands an
internal value to a server that must never see it. The header needs a scope that defaults to the app's own origin.

Once this item ships, three differences are observable. A scenario with no login step starts on an
authenticated page and passes. The report lists the names of the injected cookies and headers, and
none of their values. The file `network.json` marks which exchanges carried an injected header. A
reader can then confirm that no request the page itself made carried a header outside its scope.

## Detailed design

### The `subject.context` block

The block belongs to the web target's `subject` group, which describes the page under test
([BE-0470](../BE-0470-subject-group-rename/BE-0470-subject-group-rename.md)). A scenario writes the block under
`preconditions.subject.context`. One field thus has one spelling at both levels, as
[BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure.md) requires. The block does not go under `runsOn`, which
[BE-0469](../BE-0469-runson-destination-blocks/BE-0469-runson-destination-blocks.md) limits to where a run happens.

```yaml
# targets.web.subject.context, or preconditions.subject.context
context:
  cookies:
    - name: session
      value: "${hooks.session.token}"
      domain: app.example.test          # default: the host of subject.url
      path: /                           # default: /
      secure: true
      httpOnly: true
      sameSite: Lax
  storageState: "${hooks.session.statePath}"   # a Playwright storage-state JSON file
  headers:
    values: { X-Feature-Variant: mobile }
    scope: sameOrigin                   # sameOrigin (default) | all | ["https://api.example.test"]
```

| Field | Meaning |
|---|---|
| `cookies` | Cookies for Playwright's `add_cookies` call, with the entry keys listed below |
| `storageState` | The path of a Playwright storage-state file with cookies and per-origin `localStorage` |
| `headers.values` | Header names and values to add to matching requests |
| `headers.scope` | Which requests get the headers: `sameOrigin`, `all`, or a list of exact origins |

A Cookie entry takes these keys:

- `name` and `value`
- `domain` and `path`
- `secure` and `httpOnly`
- `sameSite` and `expires`

`cookies` and `storageState` combine. The context starts from the state file. The listed cookies then
overlay that state. A Cookie without `domain` takes the hostname of the target's `subject.url`. A `domain`
or origin that does not parse is a load error that names the field.

A `headers.values` name that the Fetch standard forbids, such as `Cookie` or `Host`, is a load
error. The handler under *Redirects* merges the injected names over `request.all_headers()`. An
injected `Cookie` would replace the context's own cookies for signed-in sessions. A Cookie goes in
`cookies`.

### Merging the two levels

A target sets the baseline, and a scenario overrides it, because the account changes per scenario.
Cookies merge by the triple of `name`, `domain`, and `path`, and the scenario's entry wins. Each
part of the triple takes its default before the comparison. A scenario may omit `domain`. Its entry
still overrides a target entry that spells out the hostname of `subject.url`.

The `headers.values` map merges key by key. A scenario that writes `storageState` replaces the
target's value whole. This behavior follows the merge rule of `subject.launch.env` in [BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure.md) and
[BE-0470](../BE-0470-subject-group-rename/BE-0470-subject-group-rename.md).

A `headers.scope` governs the headers written at its own level alone. A level that omits the field
uses `sameOrigin`. An inherited header keeps the target's scope. A header that the scenario writes takes
the scenario's scope. A scenario thus cannot widen where a header it never wrote travels.

A scenario can drop the inherited block with `preconditions.subject.context: null`. A scenario with
`inheritSetup: false` skips the target's `beforeScenario` entries. It still inherits the block. A
token that names a skipped entry fails the load if it survives the merge. Such a scenario overrides
each Cookie, header, or `storageState` that holds the token, or writes `null`.

The two-level merge also departs from [BE-0228](../BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation.md), which limits device emulation to the target.
Emulation is the same for every scenario of a target, while credentials are not.

### Values resolved after the commands run

A value accepts three tokens: `${hooks.<name>.<key>}`, `${secrets.<name>}`, and `${row.<column>}`.
[BE-0501](../BE-0501-scenario-command-hooks/BE-0501-scenario-command-hooks.md) runs the `beforeScenario` commands before the device lease and the launch. Their outputs
exist before the browser context does. The runner resolves the block after the commands and before
`new_context`. A command that issues tokens for new sessions can thus feed a Cookie directly. A key that
the command never wrote fails the scenario before the launch. The message names the command entry and the key.

The loader checks each `${hooks.*}` token statically, as it does for steps. The check covers the
visible `beforeRun` and `beforeScenario` entries. A token naming no visible entry is a load error.
The loader runs this check on each scenario's merged block. An overridden target token thus does not
count.

The `record`, `crawl`, and `repl` commands run no `beforeScenario` entry. A target token naming one
fails their load. Such a target can be neither recorded nor crawled. A target that needs those
commands reads a `beforeRun` entry instead, which all three run. A `storageState` path resolves
against the suite root after token substitution.

The resolved path must sit in one of two places:

- A path with no `${hooks.*}` token stays inside the suite root ([BE-0174](../BE-0174-scenario-ref-path-containment/BE-0174-scenario-ref-path-containment.md)).
- A path that a `${hooks.*}` token resolves to must sit inside a scratch directory. It may be the
  run's or the scenario's. The containment check accepts both as extra roots.

Any other resolved path fails the check, and the error names the field.

A state file that a command generates goes into a scratch directory. Commands receive its path as
`BAJUTSU_SCRATCH_DIR`. Bajutsu keeps two kinds of scratch directory:

| Directory | Receives its path | Lifetime |
|---|---|---|
| Run scratch directory | `beforeRun` and `afterRun` commands | From before `beforeRun` to after `afterRun` |
| Scenario scratch directory | `beforeScenario` and `afterScenario` commands | One scenario |

A `beforeRun` command can thus sign in once, and every scenario reads the same state file. Bajutsu
deletes each directory on every path out of its lifetime. Both kinds sit outside the suite tree and
the run directory. A live token thus never reaches a Git checkout or the evidence.

[BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks.md)'s `sandbox` mode runs the commands in a container. That container starts before
`beforeRun`. In this mode, both scratch directories sit under one
parent. Bajutsu mounts that parent with write access. It
rewrites `BAJUTSU_SCRATCH_DIR` to the in-container path, the way [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks.md) rewrites `BAJUTSU_OUTPUT`.
A resolved `storageState` path may point under that in-container path. Such a path maps back outside
the container. The mapping happens before the containment check and before the driver reads the path.
The check then sees the scratch directory outside the container. The driver also reads the file that
the command wrote.

[BE-0031](../BE-0031-data-driven-scenarios/BE-0031-data-driven-scenarios.md) expands a `data` row into its own scenario at load time. Each derived scenario launches its
own browser context, and rows never share state.

A data row must not carry a credential. [BE-0031](../BE-0031-data-driven-scenarios/BE-0031-data-driven-scenarios.md) renames each derived scenario
`"<name> [row N: col=val, …]"`. A row value thus reaches the report and the JUnit output in the
clear. A `dataFile` holding one also sits inside the suite root. A credential comes from
`${hooks.*}` or `${secrets.*}` instead.

### Applying the state to the context

The web driver keeps the resolved block next to the device descriptor. It applies the block wherever
it builds a context:

- the starter's initial context
- `_new_context`
- `reset_context`
- `relaunch`

The `storage_state` option goes into the `new_context` arguments. The `add_cookies` call runs right
after the context exists. The resolved values stay in driver memory for the run and nowhere else. The
invariant of [BE-0228](../BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation.md) holds: a fresh context keeps the identity of the context it replaces.

The web target alone declares `context` in its `subject` group. On another platform's target,
`subject.context` fails at load as an unknown field. A scenario's `preconditions.subject.context`
follows the existing rule for `preconditions.subject`. The block applies to each web target that the
scenario drives. Suppose the scenario drives no web target. The preconditions check then fails before
any device work, and the message names the field.

### Scoping the headers

The scope decides which requests get a header.

| Scope | Requests that get the headers |
|---|---|
| `sameOrigin` | Requests **to** the origin of the target's `subject.url` |
| `all` | Every request |
| A list | The `sameOrigin` requests, plus each listed origin with its protocol, hostname, and port |

The implementation is a context-level route handler. It adds to each request the headers whose scope matches
it. It follows redirects itself, as the next subsection describes. For any other request, it calls
`route.fallback()`. It does not use `set_extra_http_headers`, which has no scope.

Routing disables the browser's HTTP cache. A target with `headers` thus runs uncached, and the
manifest records this fact next to the scopes.

The web network collector already registers a page-level handler when a scenario declares mocks. That
handler ends with `route.continue_()`, which ends the handler chain. An unmocked request would never
reach the context-level handler. The mock handler switches to `route.fallback()` for an unmocked
request. A mocked request never leaves the browser. It carries no injected header, and evidence still
records it as mocked.

### Redirects

A plain `route.continue_(headers=…)` cannot hold the scope across a redirect. Playwright applies the
`headers` option to the routed request and to every redirect it starts. Meanwhile, a route handler sees the
first address of a redirect chain alone. Suppose a same-origin request redirects to an external
identity provider. Every injected header would travel there, and the handler would never see the hop.

The handler thus follows redirects itself. For a matching request, it calls
`route.fetch` with `max_redirects=0`:

```python
route.fetch(
    headers={**request.all_headers(), **{k.lower(): v for k, v in values.items()}},
    max_redirects=0,
)
```

The call merges the injected headers over the request's full header set. The shorter
`request.headers` omits the `Cookie` header, which would drop the signed-in state. The injected names
are lower-cased, so they replace a header that the page already sends. The handler then returns the
response with `route.fulfill`.

A `3xx` response goes back to the browser unchanged. The browser follows the `Location` as a new
request. That request reaches the handler again and gets its own origin check. A hop that no scope matches
falls to `route.fallback()` and leaves with no injected header.

This design rests on one behavior. A redirect that the handler fulfills must reach the route handler
again on every engine. The spike unit measures that behavior on Chromium, Firefox, and WebKit. The
result gates the implementation. If any engine skips the handler for a fulfilled redirect, the item
stops. It returns to design before it claims `sameOrigin` on that engine.

The design has a second cost. `route.fetch` runs the request from Playwright's own request context.
It reads the whole response before `route.fulfill` returns it. The default timeout is 30 seconds.
A matching request that exceeds it fails the scenario. The message names the request and the
timeout. The handler never falls back on a timeout. A request sent without its header would fail
later on an assertion and hide the cause.

Some matching responses stream. Examples are a Server-Sent Events stream and a long poll. A
chunked response and a large download are others. Such a response reaches the page all
at once, or its timeout fails the scenario. The spike measures these responses too. They may break a page that works without the block. In
that case, the item returns to design, as it does for redirects.

### Evidence and masking

The manifest records the names of the injected cookies and headers, plus each header's scope. It
records no value. Each `network.json` exchange gains an `injectedHeaders` list. The list names the headers
that the handler added to that request. A missing or empty list means none, so older evidence stays
valid. A scope breach shows up as an
exchange that lists a header whose scope excludes its origin.

The handler sends the injected headers, so the page's own request object never carries them. The
collector thus merges each one into the exchange's `requestHeaders` and masks its value.
A `request` assertion has no header criterion, so it cannot match such a header.

The check has a limit. The web network collector listens on the page alone. A request from a Service
Worker or a popup page never becomes an exchange. A missing entry thus proves nothing about such
a request. The spike measures whether a Web Worker's request becomes one.

Four rules keep the values out of evidence.

- The injected header names join the run's masked-header set ([BE-0130](../BE-0130-default-network-secret-redaction/BE-0130-default-network-secret-redaction.md)). Their values stay masked in
  `network.json` by default.
- The existing defaults for the `cookie` and `set-cookie` headers apply to each exchange. They mask
  an injected Cookie value.
- The run never copies a storage-state file into the run directory. The file holds live tokens.
- A `context` value may read an entry's output. Bajutsu masks such an entry as if it set
  `mask: true`. The reason is [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks.md), which copies each entry's log and output file to the run.

### Prime directives

The block holds plain data that the runner applies before the first step. Nothing in it waits,
branches, or calls a Large Language Model (LLM). The run stays deterministic, and the assertions keep
the verdict. The values belong to the app under test and live in config and scenario files. The tool
thus stays app-agnostic.

### What the design leaves out

The block does not save a browser's state back into a file. A later item can add a `saveState` step
for that. The block also does not write `document.cookie` or run script in the page. A target with
`headers` pays one more cost. A matching response does not stream to the page, as
*Redirects* describes.

## Alternatives considered

**Sign in through the UI.** Single sign-on and a CAPTCHA rule this path out. So does multi-factor
authentication. Where it works, it adds time and a point of breakage to every scenario. That part of
the flow is also not what the scenario tests.

**Sign in with an `http` step and pass the Cookie on.** That step keeps the values it reads in
variables. No path moves them into the browser context. Building that path is this item's feature
under another name.

**Write `document.cookie` from a script step.** No script step exists. Page script also cannot set an
`httpOnly` Cookie, which is the form most cookies for sessions take.

**Accept a `storageState` file alone.** A command writes the file, and the config points at it. This
option is the smallest change, and this item keeps it as one field. It carries no headers and gives
no per-scenario override. Both motivating cases would stay open.

**Set headers with `extra_http_headers` on the context.** The call is one line, but it has no scope.
It sends every header to every origin, which is the leak the Motivation describes.

**Default the scope to `all`.** This default matches what most test tools do. A wrong default here
sends a secret outside the app's origin. With a `sameOrigin` default, an author who wants `all` adds
one line. The default thus favors the safe side.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work). The log records what changed and when
> (oldest first), linking the PRs.

- [x] Spike (go/no-go gate). It ran on Chromium alone. The cloud proxy blocked the Firefox and WebKit downloads, so both stay unmeasured.
  On Chromium, a fulfilled redirect does not re-enter the route handler. The scoped header handler thus cannot hold its scope across a redirect.
  An endless Server-Sent Events stream breaks, because `route.fetch` buffers until its timeout.
  `Set-Cookie` on a fetched and fulfilled response reaches the Cookie jar.
  Long-poll, chunked, and 20 MiB responses work, and each arrives whole.
  A Web Worker's request passes the handler and reaches the network collector.
  A Service Worker's request passes the handler but never reaches the collector.
- [x] Schema and merge rules for `subject.context` (`cookies` and `storageState`).
  The runner substitutes its tokens before the lease.
  A later slice added the static `${hooks.*}` check and the scratch directories.
- [x] Context wiring: `storage_state` and `add_cookies`, applied again on `reset_context` and `relaunch`.
  A literal `storageState` path stays inside the suite root. A `${hooks.*}`-built one stays inside a scratch directory.
- [x] ~~Scoped header handler with manual redirect following, and the mock handler's switch to
  `fallback()`~~
  - In the spike, a fulfilled redirect skipped the handler. A streaming response broke.
    The header half moves to a follow-up item. That item is *Send scoped
    request headers from the web browser on Chromium*. This item keeps Cookies and storage state.
    That item supersedes the `headers` parts of *Detailed design* above. They include
    *Scoping the headers*, *Redirects*, and the `headers` rows of the block. The header sentences of
    *Merging the two levels* and *Evidence and masking* count too. This item no longer plans any of them.
- [x] Evidence: manifest names and default masking. The manifest, the HTML report, JUnit, and CTRF
  name the injected Cookies and say whether a state file seeded the context. A hook that a `context`
  value reads is masked as if it set `mask: true`. The `injectedHeaders` list belonged to the header
  half and did not ship.
- [x] Tests, a real-backend scenario with no login step, and the docs in both languages

Log:

- [#2782](https://github.com/bajutsu-e2e/bajutsu/pull/2782) — Ran the spike on Chromium. A fulfilled redirect skips the route handler, and a streaming response breaks. The header unit thus returns to design. This PR ships `subject.context` with Cookies and storage state.
  It adds the schema and merge rules.
  It substitutes tokens before the lease on the single- and multi-target paths.
  The driver applies the block on every context it builds.
- [#2804](https://github.com/bajutsu-e2e/bajutsu/pull/2804) — adds the evidence unit, the `demos/web` scenario `signed_in.yaml`, and the docs. Two
  parts of the design did not ship: a `storageState` path built from a `${hooks.*}` token (with its
  scratch directories), and the load-time check of the block's `${hooks.*}` tokens.
  [#2805](https://github.com/bajutsu-e2e/bajutsu/issues/2805) tracks both.
- [#2818](https://github.com/bajutsu-e2e/bajutsu/pull/2818) — A `storageState` path can come from a `${hooks.*}` token. Commands receive
  `BAJUTSU_SCRATCH_DIR`, and the load checks the tokens of each merged block.

## References

- `bajutsu/common/drivers/playwright/playwright_driver.py` (`_new_context`)
- `bajutsu/common/drivers/web_network.py` (`WebNetworkCollector._on_route`)
- [Playwright `BrowserContext` reference](https://playwright.dev/python/docs/api/class-browsercontext)
