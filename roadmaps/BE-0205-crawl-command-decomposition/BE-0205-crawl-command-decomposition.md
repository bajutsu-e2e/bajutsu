**English** · [日本語](BE-0205-crawl-command-decomposition-ja.md)

# BE-0205 — Decompose the crawl CLI command like run

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0205](BE-0205-crawl-command-decomposition.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0205") |
| Implementing PR | [#866](https://github.com/bajutsu-e2e/bajutsu/pull/866) |
| Topic | Codebase quality & technical debt |
<!-- /BE-METADATA -->

## Introduction

The `crawl` function in `bajutsu/cli/commands/crawl.py` runs hundreds of lines beyond its option
declarations (currently ~250). [BE-0143](../BE-0143-run-command-decomposition/BE-0143-run-command-decomposition.md) already solved the same problem for the `run` command and
shipped the fix: a frozen plan record plus small `_resolve_*` helpers, which leave a thin, readable
sequence. This item applies that established pattern to `crawl`, with behavior unchanged.

## Motivation

The body mixes several self-contained phases, which today share one function scope:

- **Warm-start resolution** (lines ~190–232): `_load_base_map` plus the resume/continue
  branching that produces `(base_map, seed_path, seed_ops)`. It has clear inputs and outputs and
  its own error handling.
- **Lane planning** (~234–247), **progress/persist callbacks** (~295–310), and **alert-guard
  wiring** (~327–339): each is a small unit with an obvious name.

`run.py` after [BE-0143](../BE-0143-run-command-decomposition/BE-0143-run-command-decomposition.md) shows both the target shape and the constraint. The ~135-line typer
option signature stays inline, because serve introspects the exact typer metadata via the [BE-0134](../BE-0134-serve-cli-flag-mirror-drift/BE-0134-serve-cli-flag-mirror-drift.md)
flag mirror (`crawl_command` in `serve/helpers.py` builds the `python -m bajutsu crawl …` argv the
same way it does for run). The body, in turn, becomes a plan record and a helper sequence. The same
constraint and the same solution apply to `crawl`, so the decomposition is mostly naming and
moving, not redesign.

## Detailed design

1. A `_CrawlPlan` frozen record capturing the resolved inputs the phases hand each other.
2. `_resolve_warm_start(…)` extracting the resume/continue block (base map, seed path, seed
   ops).
3. Lane-planning, callback, and guard-wiring helpers (one each, plain data in/out).
4. `crawl` becomes options + a thin sequence over the helpers; the typer signature is untouched
   ([BE-0134](../BE-0134-serve-cli-flag-mirror-drift/BE-0134-serve-cli-flag-mirror-drift.md) mirror constraint).
5. Unit tests for the extracted helpers (they take plain data, so no Simulator is needed);
   existing CLI tests keep covering the composed command.

## Alternatives considered

- **Leave it.** The ~250-line body has the costs [BE-0143](../BE-0143-run-command-decomposition/BE-0143-run-command-decomposition.md) documented for run. The body is hard to read
  end to end and testable merely at whole-command granularity. Editing it is also risky, because
  every line can touch state built up hundreds of lines earlier.
- **Share plan machinery with `run.py`.** The two plans have almost no common fields, so a shared
  abstraction would be forced. What the two commands share is the *pattern*, not the code.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] `_CrawlPlan` record
- [x] `_resolve_warm_start` extraction
- [x] Lane-planning / callback / guard-wiring helpers
- [x] `crawl` body reduced to options + thin sequence (typer signature untouched)
- [x] Unit tests for the extracted helpers

**Log**

- [#866](https://github.com/bajutsu-e2e/bajutsu/pull/866): decomposed `crawl` into a frozen
  `_CrawlPlan` record plus `_resolve_warm_start` / `_plan_lanes` / `_make_callbacks` / `_wire_health`
  helpers and an `_execute` sequence, matching the shape [BE-0143](../BE-0143-run-command-decomposition/BE-0143-run-command-decomposition.md) gave `run`; added
  `tests/crawl/test_crawl_lanes.py` for the extracted helpers. Behavior unchanged; the typer signature
  stays inline ([BE-0134](../BE-0134-serve-cli-flag-mirror-drift/BE-0134-serve-cli-flag-mirror-drift.md) mirror).

## References

- `bajutsu/cli/commands/crawl.py`
- [BE-0143](../BE-0143-run-command-decomposition/BE-0143-run-command-decomposition.md) — the shipped pattern this item applies to crawl
- [BE-0134](../BE-0134-serve-cli-flag-mirror-drift/BE-0134-serve-cli-flag-mirror-drift.md) — why the typer option signature must stay inline
