**English** · [日本語](BE-0181-crawl-continuation-ja.md)

# BE-0181 — Resumable crawl continuation (Web UI + full-frontier resume)

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0181](BE-0181-crawl-continuation.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0181") |
| Implementing PR | [#765](https://github.com/bajutsu-e2e/bajutsu/pull/765) |
| Topic | Autonomous crawl |
<!-- /BE-METADATA -->

## Introduction

This item lets a crawl ([BE-0038](../BE-0038-autonomous-crawl-exploration/BE-0038-autonomous-crawl-exploration.md)) be picked back up later from the Web UI, against the run it produced.
Today a crawl can be extended within the live browser tab that started it, and nowhere else.

Two things are missing.

1. The Web UI's "resume a pruned branch" affordance works *only* while `crawlRunId` is still set in that
   tab's in-memory state. A page reload, or reopening a different run, makes it unusable.
2. Nothing continues exploring *past* a `--max-screens`/`--max-steps` stop. A single named pruned
   branch can be resumed, never the whole remaining frontier.

This proposal closes both gaps. The underlying engine already reuses its backtrack machinery for
anything seeded from a saved map, so parallel workers for the continuation come for free.

## Motivation

[BE-0038](../BE-0038-autonomous-crawl-exploration/BE-0038-autonomous-crawl-exploration.md) shipped
crawl resume for exactly one case: a **pruned global control**
([`Pruned`](../../bajutsu/crawl)), meaning a tab or nav skipped because another screen already
claimed it. `bajutsu crawl --resume-src <fp> --resume-key <key> --out <existing run>` replays to
that screen and explores the one skipped operation
(`bajutsu/cli/commands/crawl.py`). The Web UI's crawl graph
shows every pruned op struck through, and tapping one fires the same request
(`bajutsu/templates/serve.js`, `resumePruned`).

Two real gaps remain once you try to use this after the fact.

**1. The Web UI resume works inside the tab that just ran the crawl, and nowhere else.**
`resumePruned` sends `runId: crawlRunId`. That module-level JS variable is set by the response of
the `/api/crawl` call that started (or last resumed) a crawl in *that page*. A reader cannot open
the Crawl tab, load a run that finished five minutes or five days ago from
`runs/<id>/screenmap.json`, and tap one of its pruned branches. `crawlRunId` is `null`, and every
tap fails with "no active run to resume".

The Replay tab already solves the analogous problem for scenario runs, with a run picker fed by
`history` (`serve.js`, `loadHistory`). The Crawl tab has no
equivalent for reopening a past screen map.

**2. A crawl that stops on a budget cannot keep exploring.** On any app past toy size, `stop_reason`
is `"max_screens"` or `"max_steps"` far more often than `"completed"`. That is what the budgets are
*for*. Today "I want to go deeper" means re-running the whole crawl from scratch with a bigger
`--max-screens`/`--max-steps`. That discards the map position of every discovered screen and
re-walks from the entry screen.

`--resume-src`/`--resume-key` cannot help here. It takes exactly one named branch, not "everything
this run left on the table."

Both gaps share one fix. The engine gains a **full-frontier continuation** mode, which resumes
*every* screen with outstanding untried operations rather than one. The Web UI gains a way to load
an arbitrary past run into the state the resume affordances already assume.

Once continuation is not restricted to a single named branch, nothing justifies restricting it to a
single worker. The existing multi-worker pool
([BE-0064](../BE-0064-parallel-crawl/BE-0064-parallel-crawl.md) /
[BE-0077](../BE-0077-parallel-web-crawl/BE-0077-parallel-web-crawl.md)) applies unchanged.

## Detailed design

### Reconstructing the frontier without new persisted state

`ScreenMap` already persists everything a full-frontier resume needs. [BE-0038](../BE-0038-autonomous-crawl-exploration/BE-0038-autonomous-crawl-exploration.md) designed it that way
for the report and the live-graph view:

- `paths: dict[fingerprint, tuple[Action, ...]]` — the canonical replayable path to every
  discovered screen.
- `plan: dict[fingerprint, list[str]]` — the human-readable description of each screen's
  still-untried operations, kept live for the graph view.

No schema change is needed. To resume screen `fp` with a non-empty `plan[fp]`, the engine runs four
steps:

1. Replay `paths[fp]` from a clean `reset()`. This is the same replay that `select_next_work`'s
   existing backtrack path already does for a live crawl.
2. Call `driver.query()`.
3. Compute the deterministic candidates with `candidate_actions(elements)`
   ([`bajutsu/crawl.py`](../../bajutsu/crawl)).
4. Keep the candidates whose `.describe()` matches an entry still listed in `plan[fp]`.

The kept set is exactly what the original crawl had not yet tried when it stopped. Screen identity
and candidate ordering are pure functions of the element tree
([`crawl.py`](../../bajutsu/crawl) module docstring). Re-deriving them on resume reproduces the
candidates the first run would have tried next, with no risk of drifting from what `plan` promised.

### Engine: a full-frontier continuation mode

`crawl()` already accepts `base_map` for a warm start. The single-branch resume also passes
`seed_path`/`seed_ops` to seed exactly one screen's frontier, and deliberately drops `extra_workers`
for it ("a resume is a single branch walk").

Add a second way to use `base_map`: supply it *without* `seed_path`/`seed_ops`. In that mode,
`crawl()` skips `_bootstrap()`, because the map's nodes are already known. It seeds `coord.pending[fp]`
for every node reconstructed as above.

From there, the existing `select_next_work` backtrack loop picks the cheapest pending entry,
replays to it, and continues. That loop already drives an arbitrary number of workers over a
multi-root frontier, exactly as it does mid-crawl today. `extra_workers` needs no special-casing for
this mode.

The stop conditions (`max_screens`/`max_steps`/`completed`) are unchanged. A continuation typically
pairs with raising whichever budget the prior run hit. Continuing at the same `--max-screens` is
still useful when the prior `stop_reason` was `max_steps` with screen budget left.

### CLI: `--continue`

Add `bajutsu crawl --out <existing run> --continue [--max-screens N] [--max-steps N] [--workers N]`.
The flag is distinct from `--resume-src`/`--resume-key`, which keeps its single-branch meaning.
`--continue` and `--resume-src`/`--resume-key` are mutually exclusive: the CLI rejects both being
set.

`--continue` loads `screenmap.json` and reconstructs the full frontier. It then runs the normal
worker pool, sized by `--udid`/`--workers`, exactly like a fresh crawl. That is the parallel
continuation the single-branch resume never supported.

### Web UI

- **Reopen a past run into the Crawl tab.** Add a run picker to the Crawl panel, mirroring the
  Replay tab's `history`-fed picker (`loadHistory` in
  `serve.js`). Choosing a run loads its `screenmap.json` via
  the existing `loadGraph(runId)` and sets `crawlRunId = runId`. The pruned-branch "tap to resume"
  affordance then works on any past run, not just the tab that produced it.
- **A "continue exploring" control.** Next to the pruned-branch rows in the plan tree, add a
  "continue exploring" action. It posts the new `continue: true` mode instead of a single
  `resumeSrc`/`resumeKey`, and it reuses the existing `#crawl-maxscreens`/`#crawl-maxsteps` inputs,
  so the user can raise the budget in the same request. `start_crawl`
  ([`bajutsu/serve/operations/dispatch.py`](../../bajutsu/serve/operations/dispatch.py)) grows a
  `continue` branch alongside its existing `resuming` branch. The branch threads a `continue_crawl`
  flag through `crawl_command` to the CLI's `--continue`.

## Alternatives considered

- **Auto-continue until the crawl is truly exhausted, dropping the budgets.** Rejected. The budgets
  exist to bound device time and AI-guide calls on purpose. An explicit, reviewable continue step
  keeps the same "spend more only when asked" gate that the single-branch resume already established.
- **Persist a fully materialized list of pending `Action`s in `screenmap.json` instead of
  reconstructing them from `paths` + `plan` on resume.** This would work, but it doubles the state
  that must stay in sync with the live element tree, and it adds a schema change. Re-deriving via
  `candidate_actions` on replay costs one extra query per resumed screen. It reuses the determinism
  guarantee (identical elements give identical candidates) that the whole engine already relies on,
  with no schema change.
- **Fix the Web UI's "resume only works in the originating tab" bug alone, without the full-frontier
  continuation.** That handles the pruned-branch gap but not "explore deeper", which is the more
  common way an app outgrows its first crawl's budget. The two are cheap to ship together once the
  run picker exists, because the continuation button is a variant of the same request.
- **A client-side fix (persist `crawlRunId` to `localStorage`).** This solves reload in the same tab.
  It does not solve reopening a *different* run's map days later, which is the actual use case ("go
  back to that crawl and push further"). A real run picker backed by `runs/` is needed regardless.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Engine: full-frontier reconstruction from `paths` + `plan` (no schema change) and the
      `base_map`-without-`seed_ops` continuation path in `crawl()`.
- [x] Engine: allow `extra_workers` for a full-frontier continuation (parallel resume).
- [x] CLI: `--continue` flag on `bajutsu crawl`, mutually exclusive with `--resume-src`/`--resume-key`.
- [x] Web UI: reopen a past run's `screenmap.json` into the Crawl tab and resume a pruned branch on
      it ([BE-0180](../BE-0180-crawl-history-viewer/BE-0180-crawl-history-viewer.md) shipped the read-only run picker; this adds the explicit un-lock to explore it).
- [x] Web UI: "continue exploring" control wired through `dispatch.py`'s `start_crawl`.

Log:

- Implemented the full-frontier continuation end to end: engine reconstruction + continuation path
  and parallel-continuation support in [`crawl.py`](../../bajutsu/crawl); the `--continue` flag
  (mutually exclusive with `--resume-src`/`--resume-key`) in
  `cli/commands/crawl.py`; the `continue` branch through
  [`dispatch.py`](../../bajutsu/serve/operations/dispatch.py) / `crawl_command`; and a Web UI
  "continue exploring" control plus pruned-branch resume that consciously leave [BE-0180](../BE-0180-crawl-history-viewer/BE-0180-crawl-history-viewer.md)'s read-only
  history view (`serve.js`). Reconciles with
  [BE-0180](../BE-0180-crawl-history-viewer/BE-0180-crawl-history-viewer.md), which had already
  added the Crawl-tab run picker (deliberately read-only), so gap #1 became an explicit un-lock
  rather than arming the picker on selection.
- Added deterministic Web-UI e2e coverage ([BE-0189](../BE-0189-serve-ui-dogfood-ci-gate/BE-0189-serve-ui-dogfood-ci-gate.md) serve-UI dogfood): a committed crawl-history
  fixture (`demos/serve-ui/fixtures/crawl-runs`) the inner serve's `--runs` points at, and
  `demos/serve-ui/scenarios/crawl-history.yaml` asserting a past run reopens read-only (past-crawl
  badge) and, with a remaining frontier, offers the *continue exploring* control — the AI-driven
  continue/resume click stays out of the deterministic net, only the control's presence is asserted.

## References

- [`bajutsu/crawl.py`](../../bajutsu/crawl) — `ScreenMap` (`paths`, `plan`, `pruned`),
  `candidate_actions`, `_Coordinator.select_next_work`, `crawl()`.
- `bajutsu/cli/commands/crawl.py` — the existing
  `--resume-src`/`--resume-key` single-branch resume this proposal extends.
- [`bajutsu/serve/operations/dispatch.py`](../../bajutsu/serve/operations/dispatch.py),
  `bajutsu/templates/serve.js` — `start_crawl`,
  `resumePruned`, `loadHistory` (the run-picker precedent from the Replay tab).
- [BE-0038 — Autonomous crawl exploration](../BE-0038-autonomous-crawl-exploration/BE-0038-autonomous-crawl-exploration.md)
  — introduced pruned-branch resume, which this item generalizes.
- [BE-0064 — Parallel crawl across multiple simulators](../BE-0064-parallel-crawl/BE-0064-parallel-crawl.md),
  [BE-0077 — Parallel web crawl across multiple browsers](../BE-0077-parallel-web-crawl/BE-0077-parallel-web-crawl.md)
  — the worker pool a full-frontier continuation reuses unchanged.
- [BE-0092 — Extract the crawl coordinator into a class](../BE-0092-crawl-coordinator-extraction/BE-0092-crawl-coordinator-extraction.md)
  — the `_Coordinator` this item's frontier-seeding hooks into.
