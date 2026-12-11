# Roadmap items

Reference for roadmap items, also called Bajutsu Evolution (BE) items. It covers the file layout,
id allocation, status values, and the commands that enforce the format. The agent-facing short
form is [`roadmaps/AGENTS.md`](../../roadmaps/AGENTS.md); the file format is in
[`roadmaps/README.md`](../../roadmaps/README.md). An item is a proposal, and the implementation follows it as its spec. Work that needs no design
is a GitHub Issue. The prose rules in [`docs/AGENTS.md`](../AGENTS.md) apply too.

## Files and directory

- One directory per item: `roadmaps/BE-NNNN-<slug>/`, flat under `roadmaps/`.
- It holds the English file `BE-NNNN-<slug>.md` and the `ja` mirror `BE-NNNN-<slug>-ja.md`.
  Both share one id and slug. Write both in the same change.
- The path never changes after allocation, whatever the `Status`.
- `NNNN` is a zero-padded four-digit number. Ids are permanent and never renumbered or reused.
- Write the `-ja.md` title heading in `ja`, not as a copy of the English one.

## Create an item

```bash
make new-roadmap-item SLUG=<slug> TITLE="<title>" TOPIC="<topic>" [STATUS=Approved] [HANDLE=<handle>]
```

The command wraps `uv run python .bagu/lib/proposals.py new`. It writes both files with the
literal id `BE-XXXX`. The skeletons are [`roadmaps/TEMPLATE.md`](../../roadmaps/TEMPLATE.md) and
[`roadmaps/TEMPLATE-ja.md`](../../roadmaps/TEMPLATE-ja.md). `TOPIC` is one of `proposals.topics` in
[`.bagu/config.toml`](../../.bagu/config.toml), and `STATUS` defaults to `Approved`. `HANDLE`
defaults to `$GITHUB_ACTOR`, then `git config github.user`. Fill every section and mark unknowns
`TBD`.

## Ids

- A new item keeps `BE-XXXX` through authoring, review, and merge. Never pick a number by hand.
- A proposal PR has no `[BE-NNNN]` title prefix and a topic-slug branch name.
- On a PR, `make lint-proposals` fails an item numbered by hand.
- After the PR merges, [`proposal-id.yml`](../../.github/workflows/proposal-id.yml) runs
  `proposals.py allocate` on `main`, with the token of the repository's GitHub App.
- It renames each `BE-XXXX-<slug>` directory and its files to the next free `BE-NNNN`.
- It rewrites the id inside them, commits to `main`, and comments the id on the PR.
- `proposals.py guard` stops that job unless the commit is a pure placeholder-to-id rename inside
  `roadmaps/` and the renumbered tree passes the bagu format check.
- The allocator rewrites the item's own directory and nothing else. Never reference a new item
  by `BE-XXXX` from another file.
- Never write `BE-XXXX-<concrete-slug>` elsewhere.
  Never write a `](…BE-XXXX…)` link target elsewhere either.
  The format check reports both ([`check_roadmap_format.py`](../../scripts/check_roadmap_format.py)).

## File shape

Line order in each file:

1. The language switch line.
2. `# BE-NNNN — <title>`, with an em dash.
3. The metadata block, fenced by `<!-- BE-METADATA -->` and `<!-- /BE-METADATA -->`.
4. The six sections.

Metadata is a table that opens with `| Field | Value |` and `|---|---|`. Fields keep this order ([`check_roadmap_format.py`](../../scripts/check_roadmap_format.py)):

✅ required, ❌ optional.

| Field | Required | Value |
|---|---|---|
| `Proposal` | ✅ | Link to the item's own file |
| `Author` | ✅ | `[@handle](https://github.com/handle)` of whoever first authored it |
| `Status` | ✅ | One of the values below, in bold |
| `Tracking issue` | ✅ | A search link derived from the id; `make new-roadmap-item` writes it |
| `Implementing PR` | ❌ | Every PR that delivers the item |
| `Topic` | ✅ | A known topic; groups the item on the dashboard |
| `Related` | ❌ | Links to related items |
| `Superseded by` | ❌ | Link to the replacing item |
| `Origin` | ❌ | Link to the item it came from |

Sections appear in this order:

| Language | Headings |
|---|---|
| English | `Introduction`, `Motivation`, `Detailed design`, `Alternatives considered`, `Progress`, `References` |
| `ja` | `はじめに`, `動機`, `詳細設計`, `検討した代替案`, `進捗`, `参考` |

The `-ja.md` file translates the metadata field names. `make test` checks their order too ([test](../../tests/test_roadmap_format.py)).

- `Detailed design` enumerates the work in mutually exclusive, collectively exhaustive units.
- `Progress` holds a checklist with one `- [ ]` box per unit, and you tick it `- [x]` as the unit
  lands. It also holds a short dated log with PR links. A new item has one placeholder box.
- Tick and strike through a unit closed without code, and nest the reason beneath it. Name the
  follow-up item when a unit moves there.

## Status

`Status` decides the dashboard bucket. It never decides the path ([`check_roadmap_format.py`](../../scripts/check_roadmap_format.py)).

| Status | Meaning |
|---|---|
| `Approved` | Reviewed, not started. A proposal with no code stays here |
| `In progress` | Part of the work has shipped |
| `Implemented` | Shipped |
| `Deferred` | Parked, with a named condition that would revive it |
| `Rejected` | Decided against, with no condition expected to reopen it |

- The code decides the status. The PR that ships an item's code sets `Status` in that change.
  Use `Implemented`, or `In progress` for a partial slice.
- That PR also ticks the `Progress` boxes and adds itself to `Implementing PR`, in both languages.
- Never leave `Approved` on an item whose code has shipped.
- A rejection records its reason in the item. The `Introduction` opens with
  `> **Rejected — <reason>.**` (`> **却下。<理由>。**` in the `-ja.md` file), and the blockquote
  continues on the next line with why `Rejected` fits better than `Deferred`. Add a dated
  `Progress` entry, link any replacing item, and add its `Superseded by` row.
- The English and `ja` `Status` values must agree.

## Links

- `Related` and `Superseded by` point both ways. The successor lists the old item under
  `Related`, and the old item names its successor under `Superseded by`. Review enforces this.
- Link another item by relative path, such as `../BE-NNNN-<slug>/BE-NNNN-<slug>.md`.
- **Link every item you mention.** Never write a bare id outside `docs/`.
  - A `-ja.md` page links the `-ja.md` file.
  - An item may name its own id in its own files.
  - Code blocks and `BE-XXXX` stay plain. Inline code stays plain unless the span is an existing item's id alone.
  - `make lint-be-refs ARGS="--fix"` links the bare ids.

## Tracking issues

- Every item with `Status` `Approved` or `In progress` has a GitHub Issue labelled
  `roadmap-tracking`, with the item's `BE-NNNN` in its title. Its Assignees record who works on the
  item, and nothing else does.
- Before starting, search `label:roadmap-tracking BE-NNNN in:title` and self-assign it.
- [`proposal-issues.yml`](../../.github/workflows/proposal-issues.yml) runs `issues.py sync`. It
  runs on every push to `main` that touches `roadmaps/**`. It creates the missing issue for an open item and
  reopens one whose item is open again. It closes the issue of an item that is `Implemented`,
  `Deferred`, or `Rejected`. It keeps the title and the `topic:<Topic>` label current. It skips
  `BE-XXXX` items. An issue carries a hidden `<!-- bagu-proposal: BE-NNNN -->` marker.
  Never close a tracking issue by hand.

## Enforcement

| Command | Checks |
|---|---|
| [`make lint-roadmap`](../../scripts/lint_roadmap.py) | Every relative link in an item resolves to an existing file; each `Author` is a handle link. `ARGS="--fix"` rewrites broken item links |
| [`make lint-be-refs`](../../scripts/lint_be_refs.py) | No bare `BE-NNNN` in prose or headings of hand-written Markdown outside `docs/`. `ARGS="--fix"` wraps each in a link |
| `make lint-proposals` | The bagu format check, `proposals.py check`: shape, metadata, `Status` and `Topic` values, the two languages agreeing, relative links, and dangling `BE-XXXX` links. The vocabulary of each language is in [`.bagu/metadata/`](../../.bagu/metadata/) |
| `make test` | [`tests/test_roadmap_format.py`](../../tests/test_roadmap_format.py) runs [`scripts/check_roadmap_format.py`](../../scripts/check_roadmap_format.py): header, title, metadata block, field set and order, `Status` values and pairing, section order, the rejection banner, dangling `BE-XXXX` references |
| `make roadmap-find ARGS="--grep <word>"`, `make roadmap-status STATUS="Approved"` | Find items by keyword or list by status, through `proposals.py find` |

Review judges whether `Detailed design` is exhaustive and each `Progress` box honest.

## References

- [`scripts/check_roadmap_format.py`](../../scripts/check_roadmap_format.py)
- [`scripts/lint_roadmap.py`](../../scripts/lint_roadmap.py)
- [`scripts/lint_be_refs.py`](../../scripts/lint_be_refs.py)
- [`.bagu/lib/proposals.py`](../../.bagu/lib/proposals.py)
- [`.bagu/lib/issues.py`](../../.bagu/lib/issues.py)
- [`proposal-id.yml`](../../.github/workflows/proposal-id.yml)
- [`proposal-issues.yml`](../../.github/workflows/proposal-issues.yml)
- [`tests/test_roadmap_format.py`](../../tests/test_roadmap_format.py)
