# Roadmap item rules

Read this before you create or change a roadmap (Bajutsu Evolution, BE) item. The prose rules in
[`docs/AGENTS.md`](../docs/AGENTS.md) apply too. The file format and metadata fields are in
[`README.md`](README.md). The full procedure is in
[`docs/contributing/roadmap-items.md`](../docs/contributing/roadmap-items.md).

- **One directory per item.** `roadmaps/BE-NNNN-<slug>/` holds both `BE-NNNN-<slug>.md` and
  `BE-NNNN-<slug>-ja.md`. The path never moves once allocated.
- **New items use the `BE-XXXX` placeholder.** The number is allocated on `main` after merge
  ([BE-0089](BE-0089-merge-time-be-id-allocation/BE-0089-merge-time-be-id-allocation.md)). IDs are permanent: never renumber.
- **`Status` is one of** `Implemented`, `In progress`, `Approved`, `Deferred`, or `Rejected`. It
  decides only the dashboard bucket. No status table needs syncing.
- **Ship the status with the code.** The PR that ships an item's code sets its `Status` in the
  same change and adds itself to the `Implementing PR` row in both languages.
- **Rejecting an item keeps its body.** Open the `Introduction` with
  `> **Rejected — <reason>.**` (`> **却下。<理由>。**` in `-ja.md`), continue the blockquote with
  why `Rejected` fits better than `Deferred`, and add a dated `Progress` entry. Link a replacing
  item and add a `Superseded by` row. `make check` fails a `Rejected` item without the bold line
  and its reason.
- **Link every item you mention.** Write `[BE-NNNN](<relative path>)`, never a bare `BE-NNNN`, in
  both languages. `make lint-be-refs ARGS="--fix"` links the bare ones, and `make check` fails on any left.
- **Keep links reciprocal.** `Related` and `Superseded by` rows point both ways.
- **Who opens the PR.** A proposal PR is opened by the human. See
  [`.github/AGENTS.md`](../.github/AGENTS.md).
