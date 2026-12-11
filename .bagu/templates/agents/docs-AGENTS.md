# Documentation rules

Read this before you write or change a page under `@@docs.dir@@/`, `README.md`,
`CONTRIBUTING.md`, or an `AGENTS.md`. These rules outrank any existing page layout: when a page
does not fit them, change the page.
@@if pack:proposals@@
Proposals under `@@proposals.dir@@/` follow their own rules instead.
@@endif@@
`@@docs.lint_effective@@` enforces every rule marked **(gate)**.
@@ext intro@@

## Content

| Rule | Detail |
|---|---|
@@if pack:proposals@@
| Current facts only **(gate)** | State what the project does now, in the present tense. Never write a proposal id (`@@proposals.id_example@@`), what it did before, when or why a feature arrived, or a migration step from removed behavior. That record lives in the proposal and the commit message. |
@@else@@
| Current facts only **(gate)** | State what the project does now, in the present tense. Never write what it did before, when or why a feature arrived, or a migration step from removed behavior. That record lives in the commit message. |
@@endif@@
| No status and no plans | A page never says what is unfinished, planned, or experimental. A feature is documented when it works. |
| One fact, one place | Search the docs first. When another page owns the fact, link to it and do not restate it. |
| Verified against the code | Check every statement against the implementation before you write it. Never carry a sentence over from older text unchecked. |
| Rationale is one sentence | Give a reason only where a reader would otherwise misuse the feature. |
@@ext content@@

## Changing a page

1. Change the page in the same commit as the code that changes the behavior.
2. Rewrite the sentence or table row that states the old behavior. Never append a note, an
   "update" paragraph, or a second explanation beside the first.
3. Delete the text for a removed feature.
4. Reread the whole page after the edit. It must read as if written today in one pass.
5. Split a page by topic when it passes @@docs.max_lines@@ lines **(gate)**. A closing
   `## References` list does not count.
@@if docs.nav@@
6. Create a page only when no existing page owns the topic, and add it to the `nav` in
   `@@docs.nav@@` **(gate)**.
@@else@@
6. Create a page only when no existing page owns the topic.
@@endif@@
@@if docs.generated@@
7. Never edit a generated page (@@docs.generated@@). Change its source and regenerate it.
@@endif@@
@@ext changing@@

## Form

- **One type per page.** Each page is exactly one of these:

  | Type | Answers | Shape |
  |---|---|---|
  | Tutorial | How do I get a first result? | Numbered steps, one path, each with its expected output. |
  | Guide | How do I do one task? | Numbered steps, prerequisites first. |
  | Reference | What exactly does a construct do? | One entry per construct, in a fixed order. |
  | Internals | How is it built? | Components, contracts, and data flow. |

- **Structure before prose.** A table for fields, options, and defaults; a numbered list for a
  procedure; a bullet list for rules. Keep a paragraph to three sentences.
- **Open with a summary (gate).** Every page starts with one `#` title and one paragraph that says
  what the page covers.
- **Cite the origin.** Back every claim with a link to the code or to the page that owns it. Link
  at file level, never to a line number. A reference or internals page ends with a
  `## References` list, one link per source.
- **Paths exist (gate).** Every repository path a page writes in backticks exists.
- **Every folder has an index (gate).** A folder of pages holds a `README.md` or `index.md` that
  links each sibling page and each subfolder index.
- **Links resolve (gate).** A relative link points at an existing file, in every Markdown file of
  the repository.
- **Examples are minimal and real.** Take an example from the code or the tests, and cut it to the
  lines that show the construct.
- **Yes and no cells use marks (gate).** A yes-or-no cell holds ✅ or ❌, with an optional note
  after it. Put a legend line just above every table that uses a mark.
- **Acronyms.** Write a well-known acronym bare (API, HTTP, CLI). Expand any other on first use.
@@if docs.glossary@@
- **Plain terms.** Link the first use of a term to `@@docs.glossary@@` instead of redefining it.
@@endif@@
@@if languages.has_mirrors@@
- **Mirrors.** Where the project mirrors @@languages.mirror_targets@@ into
  @@languages.mirrors@@, a page and its `@@languages.mirror_suffix@@` mirror change in the same
  commit and state the same facts.
@@endif@@
@@ext form@@

## Before you finish

1. Run `@@docs.lint_effective@@` and clear every finding by rewriting the prose.
@@if docs.prose_lint_command@@
2. Run `@@docs.prose_lint_command@@` on every page you wrote or edited. It must report nothing,
   including findings the page already carried. Clear a finding by rewriting the prose; never
   loosen the linter's configuration, raise a threshold, or add a disable comment.
3. Apply the `document-writing` skill for what the linters cannot see.
4. Rerun the linters after the last edit.
@@else@@
2. Apply the `document-writing` skill for what the linter cannot see.
3. Rerun the linter after the last edit.
@@endif@@
@@ext finish@@
