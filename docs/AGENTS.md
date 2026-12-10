# Documentation rules

Read this before you write or change a `docs/` page, `README.md`, `CONTRIBUTING.md`, or an
`AGENTS.md`. These rules outrank any existing page layout: when a page or a directory does not
fit them, change the page. Roadmap items follow [`roadmaps/AGENTS.md`](../roadmaps/AGENTS.md)
instead. `make lint-docs` enforces every rule marked **(gate)**.

## Content

| Rule | Detail |
|---|---|
| Current facts only | State what the tool does now, in the present tense. |
| No history **(gate)** | Never write a roadmap id, what the tool did before, when or why a feature arrived, or a migration step from removed behavior. That record lives in the roadmap item and the commit message. |
| No status and no plans | A page never says what is unfinished, planned, or experimental. A feature is documented when it works. |
| One fact, one place | Run `make repo-map ARGS="--docs --grep <word>"` first. When another page owns the fact, link to that page and do not restate the fact. |
| Verified against the code | Check every statement against the implementation before you write it. Never carry a sentence over from older text unchecked. |
| Rationale is one sentence | Give a reason only where a reader would otherwise misuse the feature. |

## Changing a page

1. Change the page in the same commit as the code that changes the behavior.
2. Rewrite the sentence or table row that states the old behavior. Never append a note, an
   "update" paragraph, or a second explanation beside the first.
3. Delete the text for a removed feature. A loader error message tells users about a removed key.
4. Reread the whole page after the edit. It must read as if written today in one pass, with no
   repeated statement.
5. Split a page by topic when the edit takes it past 250 lines **(gate)**.
6. Create a page only when no existing page owns the topic, and add it to the `nav` in
   [`mkdocs.yml`](../mkdocs.yml) **(gate)**.
7. Never edit a file under `docs/reference/generated/`. Change the code it comes from, then run
   `make docs-reference` **(gate)**.
8. A page that `bajutsu/scenario_author_skill/references/` mirrors must be copied there again after
   every edit. `tests/test_scenario_author_skill.py` names the pairs and fails on drift **(gate)**.

## Form

- **One type per page.** Each page is exactly one of the types below.

  | Type | Answers | Shape |
  |---|---|---|
  | Tutorial | How do I get a first result? | Numbered steps, one path, each step with its expected output. |
  | Guide | How do I do one task? | Numbered steps, prerequisites first. |
  | Reference | What exactly does a construct do? | One entry per construct, in a fixed order. |
  | Internals | How is the tool built? | Components, contracts, and data flow. |

- **Reference entries keep one order:** form, fields, behavior, failure, platform support,
  example. Omit a part that does not apply.
- **Structure before prose.** Use a table for fields, options, and defaults. Use a numbered list
  for a procedure and a bullet list for rules. Keep a paragraph to three sentences.
- **Open with a summary (gate).** Every page starts with one `#` title and one paragraph that says
  what the page covers. `make repo-map` prints that paragraph as the index entry.
- **Cite the origin.** Back every explanation and claim with a source: a link to the code or to
  another page that owns it, so a reader can reach the original. Link at file level, never to a line
  number, and never into `roadmaps/`. Cite a claim you could not check against the code as unverified,
  or drop it. When you add citations across many pages, split the pages among sub-agents.
- **Close with References (gate).** A reference or internals page ends with a `## References`
  section: a bullet list with one link per source, as the last section. That list does not count
  toward the 250-line limit. Every repository path a page writes in backticks must exist.
- **Every folder has an index (gate).** A `docs/` folder with pages holds a `README.md` that links
  each sibling page and each subfolder `README.md`.
- **Links resolve (gate).** A relative link points at an existing file.
- **Examples are minimal and real.** Take an example from `demos/` or `tests/`, and cut it to the
  lines that show the construct.
- **Yes and no cells use emoji.** A table cell that answers yes or no holds ✅ or ❌ with an optional
  note after it, such as "❌ no keychain". Never repeat the words yes and no down a column. Put a legend line just above every table that
  uses a mark, such as "✅ required, ❌ optional." **(gate)**
- **Acronyms.** Write a well-known acronym bare and never explain it (API, HTTP, GPS, CLI). Expand
  any other acronym on first use in the file. `ignore_acronyms` in `tools/textlint/.textlintrc.json`
  lists the bare ones. When you change the rule or that list, update the skills and the linter
  config together, and rewrite every page the change affects.
- **English only.** Use plain terms, and link the first use of a term to
  [`reference/glossary.md`](reference/glossary.md) instead of redefining it.

## Before you finish

1. Run `make lint-docs`.
2. Run `make lint-prose` on every page you wrote or edited. It must print nothing. Never stop at
   "fewer findings than before", and clear the findings a file already carried.
3. Clear a finding by rewriting the prose. Never loosen
   [`tools/textlint/.textlintrc.json`](../tools/textlint/.textlintrc.json), raise a threshold, or add
   a disable comment. A well-known acronym goes into `ignore_acronyms` instead of an expansion.
4. Apply the [`english-document-writing`](../.apm/skills/english-document-writing/SKILL.md) skill
   for the mechanics textlint cannot see. Inline code and fenced blocks are exempt from textlint, so
   put identifiers, keys, and literal values there, and never an ordinary word to dodge a rule.
5. Rerun steps 1 and 2 after the last edit.
