**English** · [日本語](BE-0009-cross-platform-abstractions-ja.md)

# BE-0009 — Cross-platform abstractions

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0009](BE-0009-cross-platform-abstractions.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0009") |
| Implementing PR | [#346](https://github.com/bajutsu-e2e/bajutsu/pull/346), [#364](https://github.com/bajutsu-e2e/bajutsu/pull/364), [#369](https://github.com/bajutsu-e2e/bajutsu/pull/369) |
| Topic | Driver & backend architecture |
<!-- /BE-METADATA -->

## Introduction

Bajutsu's documented scope today is the iOS Simulator ([DESIGN §1](../../docs/concepts.md), [README](../../README.md)). Its core, on the other hand, was built behind a backend-agnostic `Driver` interface on purpose. This item is the cross-cutting abstraction work that lets the same deterministic core also drive Android (emulator) and Web (browser). The work has three parts:

- extracting the iOS-specific seams behind platform-neutral protocols;
- generalizing the config schema with a `platform` discriminator;
- auditing the runner and orchestrator for leaked iOS assumptions.

The per-platform backends themselves are separate items:

- Android is [BE-0007](../BE-0007-android-backend/BE-0007-android-backend.md).
- Web is [BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md) (web-playwright-backend).
- The selector and registry slice, which has already landed, is [BE-0042](../BE-0042-platform-backend-registry/BE-0042-platform-backend-registry.md) (platform-backend-registry).

This item is the shared substrate that every one of these items builds on.

## Motivation

### The abstraction is already platform-shaped

The deterministic spine never names iOS. The spine consists of six parts:

- the scenario domain-specific language (DSL);
- selector resolution;
- machine assertions;
- the orchestrator loop;
- the evidence subsystem;
- the reporter.

Just **three seams** are iOS-specific today:

1. **The actuator** (`drivers/idb.py`) — drives the UI via `idb` + frame-center coordinate taps.
2. **The environment manager** (`env.py`) — `simctl` boot / erase / launch / openurl.
3. **The stable-id convention** (`accessibilityIdentifier`, [DESIGN §7](../../docs/concepts.md)). It is the app-side source that makes `Selector.id` resolution deterministic.

Adding multi-platform support means **adding a new triple** of actuator, environment, and id convention for each platform. The deterministic core stays byte-for-byte the same.

The design already anticipates the same move for a second iOS actuator (XCUITest, [BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend.md)). This item generalizes the move across operating systems.

#### What stays unchanged vs. what each platform adds

| Layer | Status when adding a platform |
|---|---|
| Scenario DSL & grammar | **Unchanged.** Steps, waits, assertions, capture tokens are platform-neutral |
| Selector model & resolution (`drivers/base.py` `resolve_unique`) | **Unchanged.** 0/1/2+ semantics and ambiguous-fails-fast are backend-agnostic |
| Machine assertions (`assertions.py`) | **Unchanged.** `exists`/`value`/`label`/`count`/`enabled`/… evaluate the normalized `Element` tree |
| Orchestrator loop (`orchestrator.py`) | **Unchanged.** observe → act → verify; condition-waits poll `query()` |
| Evidence subsystem (`evidence.py`, capturePolicy, `manifest.json`) | **Mostly unchanged.** Capture *tokens* stay; *providers* gain per-platform sources |
| Reporter (`report.py`) | **Unchanged.** manifest / JUnit / HTML are platform-neutral |
| Config layering (`config.py`, `defaults × apps`) | **Extended.** A `platform` field + per-platform target fields (below) |
| **Driver backend** (`drivers/*.py`, `capabilities()`) | **New per platform** — the actuator |
| **Environment/lifecycle manager** (`env.py` peer) | **New per platform** — boot / clean / launch / deeplink |
| **doctor convention checks** (`doctor.py`) | **New per platform** — the §7-equivalent score |
| **codegen emitter** (`codegen.py`) | **New per platform** — the native test it transpiles to |

The first new platform is the most expensive to add. It forces any latent iOS-specific assumption in the "unchanged" column out into the open. The second platform is cheaper. Doing the abstraction work as its own item pays that cost once, with no device involved.

## Detailed design

### The crux: selector portability

A scenario is portable across platforms **exactly as far as its selectors use `id`**. Each platform has a native counterpart of `accessibilityIdentifier`: a **non-localized, developer-assigned, data-derived** handle. The per-platform id convention ([DESIGN §7.3](../../docs/concepts.md)) maps onto that handle:

| `Selector` field | iOS | Android | Web |
|---|---|---|---|
| `id` (primary) | `accessibilityIdentifier` | `resource-id` (Compose: `Modifier.testTag` + `testTagsAsResourceId`) | `data-testid` |
| `label` (auxiliary) | `accessibilityLabel` | `content-desc` / `text` | accessible name / `aria-label` / text |
| `traits` (role filter) | UI traits (`button`, `link`, …) | widget class (`android.widget.Button`) | ARIA (Accessible Rich Internet Applications) `role` (`button`, `link`, `textbox`) |
| `value` | accessibility value | `text` / checked state | input `value` / `aria-*` |

The key property is that **the YAML selector `{ id: settings.reindex }` is already platform-neutral.** What differs is *which app-side attribute the backend reads to satisfy the selector*. That difference lives entirely inside the new Driver and never appears in the scenario.

**Honest stance on shared scenarios.** Three apps for the same product seldom have identical screens. The realistic model is **per-platform scenarios that share one DSL, one runner, and one toolchain**, not one YAML run three times.

Cross-platform *reuse* is an **opt-in** for the slices that genuinely match. The existing **reserved/shared id namespaces** (`auth.*`, `nav.*`, [DESIGN §7.3](../../docs/concepts.md)) express the opt-in. A login `setup:` component can run on all three platforms if and only if the team keeps those ids in parity.

The tool provides *portable tooling*. It provides *portable scenarios* in one case alone: where the team maintains an id contract. A single YAML is not automatically a tri-platform test.

### Configuration changes

`apps.<name>` gains a **`platform`** discriminator and per-platform target fields. The deterministic resolution order (`defaults < app < scenario`) does not change.

```yaml
defaults:
  platform: ios                 # default; per-app override below
  locale:  ja_JP

apps:
  sample-ios:
    platform:       ios
    backend:        [idb]
    bundleId:       com.bajutsu.sample
    deeplinkScheme: bajutsusample
    idNamespaces:   [home, settings]

  sample-android:
    platform:       android
    backend:        [adb]
    package:        com.bajutsu.sample          # ← bundleId's peer
    deeplinkScheme: bajutsusample
    idNamespaces:   [home, settings]

  sample-web:
    platform:       web
    backend:        [playwright]
    baseUrl:        https://app.example.test     # ← bundleId's peer
    idNamespaces:   [home, settings]
```

`platform` selects which **environment manager** and **backend registry** are in play. The rest of the schema (namespaces, redact, setup, capture) stays shared.

The selector slice of this registry has already landed (see [BE-0042](../BE-0042-platform-backend-registry/BE-0042-platform-backend-registry.md)):

- `bajutsu/backends.py` keys off a platform registry.
- `--backend` and `backend:` accept a platform token.

This item covers the remaining cross-cutting work: the `platform` config field and the `Environment` protocol that the registry hands off to.

> **The web backend's v1 took a shortcut here.** The first Web (Playwright) slice ([BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md)) needed a target URL but not yet a `platform` discriminator, so it added a single `baseUrl` field to `apps.<name>` and kept the environment lifecycle (fresh `BrowserContext` = `erase`, `goto(baseUrl)` = `launch`) **inside the driver**, branching the runner on `actuator == "playwright"` instead of going through a neutral `Environment` protocol. That was the smallest correct change to land a working web `run`. This item generalizes it: the `platform` field subsumes the `bundleId`-vs-`baseUrl` choice, and the per-platform lifecycle moves behind the `Environment` protocol so the runner stops branching on the actuator name.

### Determinism is preserved per platform

The four mechanisms hold on every backend. Their *implementation* differs, and nothing else does:

| Principle | iOS | Android | Web |
|---|---|---|---|
| Ambiguous selector fails fast | `resolve_unique` (shared) | `resolve_unique` (shared) | `resolve_unique` (shared) |
| Condition waits, no fixed sleep | poll `query()` | poll `uiautomator dump` | Playwright auto-wait + poll |
| Clean environment per test | `simctl erase` | `pm clear` | fresh `new_context()` |
| Pass/fail machine-checkable only | normalized `Element` | normalized `Element` | normalized `Element` |

`resolve_unique` and `assertions.py` are shared code. No platform re-implements the determinism guarantees. Avoiding that duplication is the whole point of normalizing every backend's tree into the common `Element`.

### Phase 0 — abstract the seams

This item is **Phase 0** of the multi-platform rollout. The generalization must happen before any second platform can land.

| Phase | Scope | Why this order |
|---|---|---|
| **0 — Abstract the seams** | Extract an `Environment` Protocol (today `simctl` is concrete); add `platform` to config + platform-scoped backend registry; audit `runner.py` / `orchestrator.py` for leaked iOS-isms | Pays the generalization cost once, with no device involved |

Concretely, Phase 0 is three pieces of work:

- **Extract an `Environment` Protocol.** `simctl` is concrete and iOS-specific today. The protocol covers five operations: erase, boot, launch, deeplink, and screenshot. It must fit a browser context, where "erase" and "boot" are nearly no-ops, without leaking device assumptions.
- **Add `platform` to config + a platform-scoped backend registry.** The registry slice ([BE-0042](../BE-0042-platform-backend-registry/BE-0042-platform-backend-registry.md)) already routes `--backend` and `backend:` through a platform token. The remaining work is the explicit `platform` config field, and wiring that field to environment-manager selection.
- **Audit `runner.py` / `orchestrator.py` for leaked iOS-isms.** The "unchanged" column above is a claim, and the audit must verify it. The first abstraction pass forces any latent iOS-specific assumption into the open.

Separate items track the per-platform backends that build on Phase 0 (Web first, then Android): Web in [BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md), and Android in [BE-0007](../BE-0007-android-backend/BE-0007-android-backend.md).

### The `Environment` seam (implementation)

The audit confirms the "unchanged core" claim. No iOS assumption leaked into `resolve_unique`, `assertions`, the orchestrator loop, or the reporter. The sole platform leakage is **control flow that branches on the actuator name**, and it sits in three places:

- `runner/launch.py`: the per-run bring-up fork, `if actuator == "playwright"`.
- `runner/pool.py`: the parallel-lane `is_web` split, plus `cast(PlaywrightDriver, …)` for network and relaunch on the web.
- `cli/commands/crawl.py`: the reset and recovery split.

The web v1 shortcut ([BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md)) kept its lifecycle inside the driver. The shortcut reached that lifecycle through those branches.

The fix is a single Protocol the runner calls instead of branching:

```python
class Environment(Protocol):
    def start(self, eff, pre, *, extra_env=None, record_video_dir=None) -> Driver: ...
```

`start` owns a platform's whole per-run startup and returns a ready-to-poll driver. The caller never knows whether that meant a `simctl` device sequence or a fresh browser context. Each implementation does the following:

- `IosEnvironment` runs the simctl sequence (erase → boot → install → launch → deeplink). It then builds the idb driver.
- `WebEnvironment` builds the Playwright driver and calls `navigate()`. The web-only call is now confined to that class, off the runner.
- `FakeEnvironment` is a no-op.

`environment_for(actuator, udid, env_run)` is the factory.

A future `AndroidEnvironment` ([BE-0007](../BE-0007-android-backend/BE-0007-android-backend.md)) implements the same Protocol over `adb` (`pm clear` → AVD → `am start` → deeplink intent).

Phase 0 lands incrementally so each PR stays small and the gate stays green:

- **Slice 1 (shipped):** the `Environment` Protocol, its three implementations (`IosEnvironment`, `WebEnvironment`, `FakeEnvironment`), and `environment_for`. `launch_driver` delegates to them, which removes the `actuator == "playwright"` fork in `launch.py`.
- **Slice 2 (shipped, [#364](https://github.com/bajutsu-e2e/bajutsu/pull/364)):** fold `runner/pool.py`'s `is_web` lease split and the `cast(PlaywrightDriver, …)` network and relaunch behind the Protocol. The per-scenario relaunch and the per-release teardown become Environment methods.
- **Slice 3 (shipped, [#369](https://github.com/bajutsu-e2e/bajutsu/pull/369)):** fold `cli/commands/crawl.py`'s actuator-name branches behind the Protocol. The folded branches are:
  - the lane sizing (`plan_lanes` / `has_devices`);
  - the crawl `reset` (a fresh context on web, a relaunch on iOS);
  - the web crash signal, dialog auto-clear, and wedged-browser recovery (`crawl_aliveness` / `crawl_dialog_clearer` / `crawl_recover`).

  The iOS alert guard (an AI, flag-gated crawl feature) stays in the CLI, layered on the seam.
- **Slice 4 (shipped):** the explicit `platform` config discriminator.
  - `platform` is added to `defaults`, `targets.<name>`, and `Effective`. `package`, the Android identifier, is added too.
  - The field is optional. When unset, the backend determines it, so existing configs do not change.
  - A `Config` validator requires the platform's identifier (`bundleId` for ios, `baseUrl` for web, `package` for android) and refuses an unknown token.

  This completes BE-0009 Phase 0. Separate items track the per-platform backends that build on the seam ([BE-0007](../BE-0007-android-backend/BE-0007-android-backend.md), [BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md)).

## Alternatives considered

- **Per-platform forks of the runner.** Rejected on the core premise. Re-implementing `resolve_unique` and `assertions.py` per platform would duplicate the very determinism guarantees that a common `Element` tree exists to share. The abstraction's whole value is that the deterministic spine stays single-sourced.
- **One YAML run thrice as the portability model.** Rejected as dishonest about real apps, because three apps for the same product seldom share screens. The chosen model is per-platform scenarios over one shared DSL, runner, and toolchain. Cross-platform reuse is opt-in through shared id namespaces.
- **Defer the abstraction until a second platform is actually built.** Rejected, because the first platform pays the abstraction cost regardless. A device-free Phase 0 surfaces leaked iOS-isms at the lowest cost and de-risks the second-platform work.

## Progress

- [x] Shipped — see the *Implementing PR* above.

## References

- [DESIGN §5](../../docs/concepts.md) (backend-agnostic `Driver` interface), [DESIGN §7 / §7.3](../../docs/concepts.md) (stable-id convention)
- `bajutsu/drivers/` (`base.py` `resolve_unique`, `idb.py`), `bajutsu/backends.py` (platform registry)
- [architecture.md](../../docs/internals/architecture.md)
- Related items: [BE-0007](../BE-0007-android-backend/BE-0007-android-backend.md) (Android backend), [BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md) (web Playwright backend), [BE-0042](../BE-0042-platform-backend-registry/BE-0042-platform-backend-registry.md) (platform backend registry), [BE-0010](../BE-0010-update-scope-statement/BE-0010-update-scope-statement.md) (scope-statement update), [BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend.md) (XCUITest backend)
