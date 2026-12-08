# Cookbook

Each recipe is a complete scenario for one task, checked with `bajutsu lint`. The web recipes use the
demo app under `demos/web` and pass there. The others use ids from the showcase app under
`demos/showcase`. Replace the ids with your app's own.

Source: [`bajutsu/common/scenario/models/`](../../bajutsu/common/scenario/models/), [`bajutsu/common/assertions/`](../../bajutsu/common/assertions/).
Also [`bajutsu/common/orchestrator/actions/handlers/`](../../bajutsu/common/orchestrator/actions/handlers/).
Also [`bajutsu/common/orchestrator/waits/`](../../bajutsu/common/orchestrator/waits/).
Also [`bajutsu/common/scenario/expand.py`](../../bajutsu/common/scenario/expand.py), [`system_alerts/`](../../bajutsu/common/scenario/system_alerts/).
Also [`bajutsu/common/evidence/network/`](../../bajutsu/common/evidence/network/).
Also [`demos/web/scenarios/`](../../demos/web/scenarios/), [`demos/showcase/scenarios/`](../../demos/showcase/scenarios/).

## Fill in a login form

```yaml
scenarios:
  - name: sign in with email and password
    steps:
      - tap: { id: onboarding.start }
      - type: { text: "a@b.com", into: { id: auth.email } }
      - type: { text: "pw", into: { id: auth.password } }
      - tap: { id: auth.submit }
      - wait: { for: { id: home.title }, timeout: 5 }
    expect:
      - exists: { id: home.title }
```

`type` takes the text and the field to type into ([`TypeText`](../reference/generated/scenario-steps.md#typetext)). See [input steps](../reference/scenario/steps-input.md).

## Wait for a navigation

```yaml
scenarios:
  - name: open a page by address and come back
    steps:
      - wait: { for: { id: onboarding.title }, timeout: 5 }
      - navigate: /help.html
      - wait: { for: { id: help.title }, timeout: 5 }
      - navigate: index.html
      - wait: { for: { id: onboarding.title }, timeout: 5 }
    expect:
      - exists: { id: help.title, negate: true }
```

`wait` polls a condition until it holds or the timeout ends ([`waits/`](../../bajutsu/common/orchestrator/waits/)). The scenario needs no fixed pause. `navigate` loads a URL ([`navigation.py`](../../bajutsu/common/orchestrator/actions/handlers/navigation.py)). See [waits](../reference/scenario/waits.md).

## Scroll to find an element

```yaml
scenarios:
  - name: scroll the Log tab until the segment value is on screen
    steps:
      - tap: { label: "Log", traits: [button] }
      - wait: { for: { id: log.note }, timeout: 10 }
      - scroll: { to: { id: log.segment.value }, direction: down, maxScrolls: 15 }
    expect:
      - exists: { id: log.segment.value }
```

`scroll` re-reads the screen after each swipe and stops once `to` is visible. It fails after `maxScrolls` or when the region stops moving ([`scroll.py`](../../bajutsu/common/orchestrator/actions/handlers/scroll.py)). See [input steps](../reference/scenario/steps-input.md).

## Assert a network request

```yaml
scenarios:
  - name: Sync sends one POST to /api/sync
    mocks:
      - match: { method: POST, pathMatches: "/api/sync$" }
        respond: { status: 201, body: "{\"ok\":true}" }
    steps:
      - tap: { id: onboarding.start }
      - type: { text: "a@b.com", into: { id: auth.email } }
      - type: { text: "pw", into: { id: auth.password } }
      - tap: { id: auth.submit }
      - wait: { for: { id: home.title }, timeout: 5 }
      - tap: { id: sync.button }
        capture: [network]
      - wait: { until: { request: { method: POST, pathMatches: "/api/sync$", status: 201 } }, timeout: 6 }
    expect:
      - request: { method: POST, pathMatches: "/api/sync$", status: 201, count: 1 }
```

The `request` assertion matches captured traffic, so run without `--no-network` ([network collection](../reference/scenario/network.md)). See [network](../reference/scenario/network.md).

## Mock a response

```yaml
scenarios:
  - name: the app shows synced when the backend answers 201
    mocks:
      - match: { method: POST, pathMatches: "/api/sync$" }
        respond: { status: 201, body: "{\"ok\":true}" }
    steps:
      - tap: { id: onboarding.start }
      - type: { text: "a@b.com", into: { id: auth.email } }
      - type: { text: "pw", into: { id: auth.password } }
      - tap: { id: auth.submit }
      - wait: { for: { id: home.title }, timeout: 5 }
      - tap: { id: sync.button }
      - wait: { for: { id: sync.status, value: "synced" }, timeout: 6 }
    expect:
      - value: { sel: { id: sync.status }, equals: "synced" }
```

A scenario's `mocks` answer matching requests with a fixed response ([`mock.py`](../../bajutsu/common/scenario/models/mocks/mock.py)). The app needs no backend. See [network](../reference/scenario/network.md).

## Run the same scenario for several rows

```yaml
scenarios:
  - name: each list item flips to done when tapped
    data:
      - { n: "1" }
      - { n: "2" }
      - { n: "3" }
    steps:
      - tap: { id: onboarding.start }
      - type: { text: "a@b.com", into: { id: auth.email } }
      - type: { text: "pw", into: { id: auth.password } }
      - tap: { id: auth.submit }
      - wait: { for: { id: home.title }, timeout: 5 }
      - tap: { id: "list.item.${row.n}" }
    expect:
      - value: { sel: { id: "list.state.${row.n}" }, equals: "done" }
```

`data` runs the scenario once per row, and `${row.<key>}` reads a column ([`expand.py`](../../bajutsu/common/scenario/expand.py)). See [control flow](../reference/scenario/control-flow.md).

## Reuse steps as a component

```yaml
components:
  sign-in:
    params: [email, password]
    steps:
      - tap: { id: onboarding.start }
      - type: { text: "${params.email}", into: { id: auth.email } }
      - type: { text: "${params.password}", into: { id: auth.password } }
      - tap: { id: auth.submit }
      - wait: { for: { id: home.title }, timeout: 5 }
scenarios:
  - name: increment after signing in
    steps:
      - use: { component: sign-in, with: { email: "a@b.com", password: "pw" } }
      - tap: { id: counter.increment }
    expect:
      - value: { sel: { id: counter.value }, equals: "1" }
```

`use` runs a named component and fills its declared `params` from `with` ([`use.py`](../../bajutsu/common/scenario/models/steps/use.py)). See [control flow](../reference/scenario/control-flow.md).

## Answer a system permission alert

```yaml
scenarios:
  - name: grant the notification prompt
    interrupts:
      - { systemAlert: notifications, choice: grant }
    steps:
      - tap: { label: "Permissions", traits: [button] }
      - wait: { for: { id: perm.requestNotif }, timeout: 10 }
      - tap: { id: perm.requestNotif }
      - wait: { for: { id: perm.notif.authorized }, timeout: 10 }
    expect:
      - value: { sel: { id: perm.notif.value }, equals: "authorized" }
```

A `systemAlert` interrupt answers the OS prompt when it blocks a step ([`system_alerts/`](../../bajutsu/common/scenario/system_alerts/)). It makes no model call. See [interrupts](../reference/scenario/interrupts.md).

## Check a screen visually

```yaml
scenarios:
  - name: Stable catalog matches its baseline
    steps:
      - wait: { for: { id: stable.row.1 }, timeout: 10 }
    expect:
      - visual: { baseline: stable.png, threshold: 4.0 }
```

`visual` compares a screenshot with a stored baseline ([`visual/`](../../bajutsu/common/assertions/visual/_functions.py)). The first run has none, so approve one with `bajutsu approve` ([`approve`](../reference/generated/cli.md#bajutsu-approve)). See [assertions](../reference/scenario/assertions.md).

## Open a deep link

```yaml
scenarios:
  - name: a deep link opens the Log tab
    steps:
      - wait: { for: { id: stable.row.3 }, timeout: 10 }
      - openUrl: "showcaseswiftui://log"
      - wait: { for: { id: log.note }, timeout: 5 }
    expect:
      - exists: { id: stable.row.3, negate: true }
```

`openUrl` hands an absolute URL to the OS, on iOS and Android ([`navigation.py`](../../bajutsu/common/orchestrator/actions/handlers/navigation.py)). See [app and device steps](../reference/scenario/steps-app-device.md).
