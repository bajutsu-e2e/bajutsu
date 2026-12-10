**English** · [日本語](BE-0077-parallel-web-crawl-ja.md)

# BE-0077 — Parallel web crawl across multiple browsers

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0077](BE-0077-parallel-web-crawl.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0077") |
| Implementing PR | [#209](https://github.com/bajutsu-e2e/bajutsu/pull/209) |
| Topic | Autonomous crawl |
| Origin | User request (parallel web crawl) |
<!-- /BE-METADATA -->

## Introduction

This proposal runs the [BE-0066 web crawl](../BE-0066-web-crawl/BE-0066-web-crawl.md) across **N browsers at once**. Independent frontier work overlaps, and one screen map builds in a fraction of the wall-clock time. The proposal is the web counterpart of [BE-0064 (parallel crawl across simulators)](../BE-0064-parallel-crawl/BE-0064-parallel-crawl.md). Both that item and [BE-0066](../BE-0066-web-crawl/BE-0066-web-crawl.md) already flagged this intersection as a follow-on: "parallel web crawl … is the intersection of this item with the parallel-crawl axis and can follow once both land".

As on iOS, the crawl stays a Tier-1 discovery tool and never becomes a CI gate. Only its *scheduling* becomes concurrent. Screen identity, transitions, and crashes are decided exactly as before.

Each worker owns its own **browser process** (a launched Playwright `Browser`). It does not use a `BrowserContext` lane inside one shared browser. The goal is **speed**: one shared screen map, built faster. The goal is not cross-engine coverage. Running the same app on different engines (Chromium / Firefox / WebKit) to surface engine-specific differences is a distinct feature, and it stays out of scope below.

## Motivation

A web crawl is serial today. It explores one screen at a time in one browser. Two latency-bound waits dominate the per-screen cost and leave the machine idle. They are the same two waits that [BE-0064](../BE-0064-parallel-crawl/BE-0064-parallel-crawl.md) identifies on iOS, in their web form:

1. **AI guide round-trips.** With `--guide ai`, every newly discovered screen makes one or more model calls (the action proposer). These calls are network round-trips.
2. **Browser and page work.** Reaching an unexplored screen resets to a clean start and replays a recorded path, handling JS dialogs en route. The crawl then performs the action and observes. Each navigation, action, and observation waits on the browser and the network. The replay cost grows with the screen's depth.

Both waits overlap cleanly across independent browsers. Wall-clock time therefore falls roughly with the number of workers, until AI rate limits or coordinator contention dominate.

**Web is the lowest-friction place to make a parallel crawl pay off.** It needs no Mac and no emulator, and it runs on the existing Linux `make check` / CI gate ([BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md)). A fast crawl can run as a discovery step right inside CI. A browser process also starts in seconds with no device boot, so standing up N lanes is cheap.

`run` already scales across lanes. [BE-0054](../BE-0054-web-backend-completion/BE-0054-web-backend-completion.md) generalizes the web branch of the pool to N. Crawl is the one Tier-1 path still pinned to a single browser. That pin makes crawl slow to use as the front end to `record` and as the whole-app coverage run ([DESIGN §7.2](../../docs/concepts.md); [BE-0038](../BE-0038-autonomous-crawl-exploration/BE-0038-autonomous-crawl-exploration.md) motivation #2).

## Detailed design

### Coordinator + workers

A **coordinator** owns the shared screen map and frontier under a lock, exactly as in [BE-0064](../BE-0064-parallel-crawl/BE-0064-parallel-crawl.md). The shared state holds:

- `nodes` and `edges`
- `path_to` (a replayable path to each screen)
- `pending` (untried actions per screen)
- `visited`
- the budget counters

**N workers** each own one browser process with the target app loaded.

Each worker loops:

1. **Lock.** Pick the cheapest frontier entry by the same deterministic rule (shortest `path_to`, then fingerprint). Pop one action and mark it in-flight. **Unlock.**
2. In its own browser: `reset`, replay `path_to[fp]` (handling JS dialogs en route via the deterministic dialog auto-handler), perform the action, `observe`.
3. **Lock.** Record the edge, crash, or dialog. If the destination screen is new, add the node, `path_to`, and `pending`, and run the guide in that browser while it is positioned there. **Unlock.**

The guide's AI calls thus run concurrently across workers, which is the primary speedup. The **forward-walk** optimization is preserved per worker. A worker keeps operating on the screen it is on until no untried action remains. It backtracks (reset and replay) only to reach another frontier entry. This is today's single-browser strategy, now run on each worker.

### The lane is a browser process; the per-reset clean state is a fresh context

A worker's durable lane is a full **browser process**. It is the unit that the coordinator hard-kills and relaunches on a fault (below). The per-iteration `reset` is **not** a browser relaunch. It is a fresh `BrowserContext` inside that worker's browser. This is the `erase` equivalent, and it costs almost nothing.

The design reuses [BE-0066](../BE-0066-web-crawl/BE-0066-web-crawl.md)'s existing web reset seam. `reset` is already just `driver.navigate()` into a fresh context, mirroring `_web_relauncher` in [`runner/pool.py`](../../bajutsu/common/runner/pool.py). "Separate browser processes" therefore costs one browser launch per *worker* (and per fault), not per screen.

### The determinism boundary (the crux)

Screen *identity* (the fingerprint), transition detection, crash detection, and the screen map's content stay pure deterministic functions of the element tree. None of them changes. Web crash detection keeps [BE-0066](../BE-0066-web-crawl/BE-0066-web-crawl.md)'s deterministic signals:

- an uncaught JS exception via `page.on("pageerror")`
- an HTTP 4xx/5xx main-frame status
- a blank DOM

None of these is an LLM judgment. AI still only chooses *what to try* and never judges ([prime directive #1](../../AGENTS.md)).

Parallelism relaxes two things: the **exploration order** and the **recorded canonical `path_to`**. Which worker reaches a screen first depends on scheduling. For an app with its own non-determinism, the recorded paths (and the tie-broken discovery order) can therefore differ from run to run. For a deterministic app, the *set* of nodes and edges discovered is invariant, and only the ordering and path metadata vary.

The relaxation is acceptable because crawl is **Tier 1 and emits a discovery artifact, never a pass/fail**. [BE-0038](../BE-0038-autonomous-crawl-exploration/BE-0038-autonomous-crawl-exploration.md) and [BE-0064](../BE-0064-parallel-crawl/BE-0064-parallel-crawl.md) already give the same reason. The deterministic *byproducts* keep their guarantees. A recorded crash repro or flow path still replays AI-free under web `run` as a Tier-2 regression.

### Surface

* **CLI:** `bajutsu crawl --backend web --workers N` (default `1`, today's serial web crawl). Each worker launches its own browser process. Web has no devices. Unlike [BE-0064](../BE-0064-parallel-crawl/BE-0064-parallel-crawl.md)'s `--udid a,b,c` pool, the worker count alone sizes the lane set. The option generalizes [BE-0054](../BE-0054-web-backend-completion/BE-0054-web-backend-completion.md)'s single-lane web pool (one dummy udid, `workers = 1`) to N. All workers use the one configured engine. Cross-engine fan-out is out of scope (see Alternatives).
* **WebUI (serve):** the Crawl tab's web target gains a worker-count control. It is a number input, because the web has no device multi-select like the Simulator picker. The live screen map already streams from the shared map, so no rendering change is needed. [BE-0064](../BE-0064-parallel-crawl/BE-0064-parallel-crawl.md) works the same way.
* **Budgets & stop:** `--max-screens` and `--max-steps` become shared counters checked under the lock. The crawl stops when the frontier is empty or a budget is hit, and it reports the same `stop_reason`.
* **Failure isolation:** a worker whose browser wedges drops its current frontier entry. A wedge is a navigation that times out, a renderer crash, a hung page, or a replay that no longer resolves. The worker tears down its browser process and relaunches it before continuing, so one bad browser cannot sink the crawl. This is where process-level lanes earn their cost. The coordinator can hard-kill one worker's browser without touching the others. It is the web counterpart of [BE-0064](../BE-0064-parallel-crawl/BE-0064-parallel-crawl.md)'s per-simulator isolation.

### Reuse of the web pool ([BE-0054](../BE-0054-web-backend-completion/BE-0054-web-backend-completion.md))

This item builds on the web branch of [`runner/pool.py`](../../bajutsu/common/runner/pool.py), which [BE-0054](../BE-0054-web-backend-completion/BE-0054-web-backend-completion.md) generalizes to N lanes. The one difference is the lane's isolation unit:

- This item's crawl lane is a full browser process. It gives fault isolation, because a crawl deliberately provokes crashes and hangs.
- [BE-0054](../BE-0054-web-backend-completion/BE-0054-web-backend-completion.md)'s `run` lanes are `BrowserContext`s. They are cheaper, and they suit independent scenarios.

Both are "N lanes in the web pool", and the unit is chosen per use case.

## Alternatives considered

* **`BrowserContext` lanes ([BE-0054](../BE-0054-web-backend-completion/BE-0054-web-backend-completion.md)'s `run` model) instead of separate processes.** Rejected for crawl. N contexts share one browser process. A hung page, a runaway script, or a browser-process crash in one lane stalls or kills every lane. That outcome is unacceptable when the crawl's whole job is to provoke crashes and hangs. Separate processes give OS-level fault isolation and independent hard-kill and relaunch, mirroring [BE-0064](../BE-0064-parallel-crawl/BE-0064-parallel-crawl.md)'s per-simulator isolation. A fresh context is still used *within* each worker's browser for the cheap per-reset erase.
* **Cross-engine fan-out** (crawl the same app on Chromium / Firefox / WebKit at once). This is a different feature: cross-browser compatibility discovery, not speed. It wants N *independent* maps to diff, not one shared frontier. This item runs N processes of the one configured engine to build a single map faster. A future cross-browser-crawl item could compose with this one by running this parallel crawl per engine and then diffing the maps. Folding that feature in here would muddy both the shared-frontier model and the determinism story.
* **Static partitioning of the site** (give each worker a URL subtree). Rejected, as in [BE-0064](../BE-0064-parallel-crawl/BE-0064-parallel-crawl.md). The graph is discovered dynamically, so no one can compute a partition up front. A static partition would leave workers idle or exploring redundantly.
* **Independent crawls merged afterward** (each worker crawls from the entry, dedup at the end). Rejected, as in [BE-0064](../BE-0064-parallel-crawl/BE-0064-parallel-crawl.md). Shared screens would be re-explored massively. The shared frontier is what makes the work disjoint.
* **Async on a single browser** (overlap AI calls without more browsers). It helps AI latency but not browser and page work. It gives no fault isolation, and one page cannot act on two screens at once. The browser pool is the real lever. Combining the two later is worthwhile, but async is not a substitute.
* **Fold this into [BE-0064](../BE-0064-parallel-crawl/BE-0064-parallel-crawl.md).** Rejected. [BE-0064](../BE-0064-parallel-crawl/BE-0064-parallel-crawl.md) is framed around iOS simulators (simctl reset and replay, a booted-device pool). Web uses browser-process lanes, context reset, and [BE-0066](../BE-0066-web-crawl/BE-0066-web-crawl.md)'s web crash and dialog semantics. That is a distinct design surface. [BE-0066](../BE-0066-web-crawl/BE-0066-web-crawl.md) has the same "same axis, different platform → new item" relationship with [BE-0038](../BE-0038-autonomous-crawl-exploration/BE-0038-autonomous-crawl-exploration.md), and [BE-0066](../BE-0066-web-crawl/BE-0066-web-crawl.md) explicitly named parallel web crawl as the intersection to follow.

## Progress

- [x] Shipped — see the *Implementing PR* above.

## References

* [BE-0064 — Parallel crawl across multiple simulators](../BE-0064-parallel-crawl/BE-0064-parallel-crawl.md) — the concurrency model this mirrors on web.
* [BE-0066 — Web crawl (Playwright backend)](../BE-0066-web-crawl/BE-0066-web-crawl.md) — the serial web crawl this parallelizes; its reset seam, crash signals, and dialog handler carry over per worker.
* [BE-0054 — Web backend completion](../BE-0054-web-backend-completion/BE-0054-web-backend-completion.md) — generalizes the web pool to N lanes; this item's lane is a browser process rather than a context.
* [BE-0038 — Autonomous crawl exploration](../BE-0038-autonomous-crawl-exploration/BE-0038-autonomous-crawl-exploration.md) — the platform-neutral crawl engine.
* [BE-0041 — Web (Playwright) backend](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md) — the web driver and the deterministic web `run` path.
* [`bajutsu/runner/pool.py`](../../bajutsu/common/runner/pool.py), [`bajutsu/crawl.py`](../../bajutsu/crawl), `bajutsu/cli/commands/crawl.py`, [`bajutsu/drivers/playwright.py`](../../bajutsu/common/drivers/playwright).
* [CLAUDE.md](../../AGENTS.md) — prime directive #1 (AI never judges) and #2 (determinism first); [DESIGN §7.2](../../docs/concepts.md) — whole-app coverage from crawl dumps, which a faster crawl makes practical.
