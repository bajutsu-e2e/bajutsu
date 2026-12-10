---
name: proposal-find
model: haiku
description: Find proposals by status, keyword, topic, or id. Use for read-only surveys, "is there already a proposal about X", and path lookup.
---

# Find proposals

Survey the proposals under `@@proposals.dir@@/` without reading them. This skill is read-only: it
prints one table so you can pick the proposals to open in full. It never authors, implements, or
edits a proposal.

## Run the query

Grepping proposal prose costs as much as reading it. Run the deterministic query instead, with the
filter that matches the question:

```bash
@@bagu.python@@ @@bagu.kit_dir@@/lib/proposals.py find --status <status>              # one status
@@bagu.python@@ @@bagu.kit_dir@@/lib/proposals.py find --grep scroll                  # is there already one about X?
@@bagu.python@@ @@bagu.kit_dir@@/lib/proposals.py find --status <status> --topic cli      # a topic within a status
@@bagu.python@@ @@bagu.kit_dir@@/lib/proposals.py find --id @@proposals.id_example@@              # one proposal, by id
```

| Filter | Matches |
|---|---|
| `--status` | the proposal's `Status`, case-insensitively, against @@proposals.statuses@@ |
| `--grep` | a word, case-insensitively, against the id, title, `Topic`, and introduction excerpt |
| `--topic` | a substring of the proposal's `Topic`, case-insensitively |
| `--id` | one proposal, as `@@proposals.id_example@@`, its bare number, or `@@proposals.id_placeholder@@` for one not yet numbered |

The filters compose: `--status <status> --topic cli` returns the intersection. Give at least one
filter, because an unfiltered dump of every proposal is the cost the query exists to avoid. An
unknown status prints the valid values and exits non-zero.

`--grep` never reads a proposal's body. An empty table means the phrase is in no title or
introduction, not that no proposal covers the subject. Before you conclude a topic is new, follow
up with `grep -ril <keyword> @@proposals.dir@@/`.

The query reads only the proposals' own metadata: no network, no `gh`, no model.

## Read the result

The output is a Markdown table with the columns `ID`, `Proposal` (the title), `Status` (omitted when `--status`
fixed it), `Topic`, and `Path`, sorted by topic and then id.

1. Pick the rows the task needs.
2. Open the file at `Path` for the full text. Open only the proposals that matter.
@@if languages.has_mirrors@@
3. The `Path` is the primary-language file. A `@@languages.mirror_suffix@@` mirror holds nothing
   the primary file lacks, so read the mirror only when you must edit it.
@@endif@@

## Extension points

This skill has none.
