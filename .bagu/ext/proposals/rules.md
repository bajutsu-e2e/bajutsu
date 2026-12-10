## This repository's roadmap

A proposal here is a roadmap item, a Bajutsu Evolution (BE) item. The prose rules in
[`docs/AGENTS.md`](../docs/AGENTS.md) apply to it too. What a roadmap item is, and where unformed
ideas go, is in [`README.md`](README.md). The full procedure is in
[`docs/contributing/roadmap-items.md`](../docs/contributing/roadmap-items.md).

- **Unformed ideas go under `Unsorted ideas`** in both [`README.md`](README.md) and
  [`README-ja.md`](README-ja.md). Promote one to an item once its scope is clear.
- **The statuses by role.** `Approved` is accepted and not started, `In progress` is partly
  shipped, and the three closing statuses are as named. A skill that names the kit's default
  statuses means `Approved` by `Accepted` and `In progress` by `Implementing`; this roadmap has no
  `Proposed` status, because merging a proposal PR approves the item.
- **`Status` decides only the dashboard bucket.** The
  [roadmap dashboard](https://bajutsu-e2e.github.io/bajutsu/api/roadmap.html) reads it straight
  from the metadata, and no status table needs syncing. Announcing `Implemented` while units are
  open misreports the item there.
- **A rejected item opens with the reason in both languages.** The English file opens its
  `Introduction` with `> **Rejected — <reason>.**`; the `-ja.md` mirror opens `はじめに` with
  `> **却下。<理由>。**`. `make check` fails a `Rejected` item without the bold line and its reason.
- **Link every item you mention.** Write `[BE-NNNN](<relative path>)`, never a bare `BE-NNNN`, in
  both languages. `make lint-be-refs ARGS="--fix"` links the bare ones, and `make check` fails on
  any left.
- **The Japanese mirror writes its own words.** Beyond the metadata block, its `Progress` heading is
  `進捗`, a log line opens with `ログ：` (a fullwidth colon) in place of `Log:`, and `Unit N` is
  `単位 N`. Its prose is 敬体 under the `japanese-document-writing` skill.
- **A unit closed without code stays in the checklist.** Strike it through and nest the reason, and
  any follow-up item that took it over, beneath it.
  [`docs/contributing/roadmap-items.md`](../docs/contributing/roadmap-items.md) has two worked
  examples.
- **Who opens the PR.** The human opens a proposal PR, Ready for review; an agent only pushes. See
  [`.github/AGENTS.md`](../.github/AGENTS.md).
