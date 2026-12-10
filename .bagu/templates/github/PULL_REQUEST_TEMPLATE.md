<!--
  Pull request body template. This file is yours: bagu wrote it once and never overwrites it.

  Fill the sections that apply and DELETE the rest; depth is proportional to the diff. A one-file
  fix needs only `## Summary` and `## Verification`. Describe what the change *is*, in the present
  tense, not how you got there.

  The TITLE lives outside this body: one conventional subject in English, imperative, no trailing
  period, `type(scope): summary`.
@@if pack:proposals@@
  Prefix `[@@proposals.id_example@@] ` only when the PR implements an already-numbered proposal.
  A PR that introduces a proposal carries no prefix: its id is allocated after the merge.
@@endif@@
  Title and body are in English, whatever language the work happened in.
-->

## Summary

<!--
  MANDATORY. One to three short paragraphs or tight bullets: what this PR does and why it
  matters. Open with the change itself. Link the issue (`Closes #N` only when this resolves it,
  `Refs #N` otherwise).
-->

## What changed

<!--
  One bullet per file or component: **path or component** in bold, then what it does and why
  this seam. Mark new files `(new)`. Delete this section if the summary already covers it.
-->

- **`path/to/file`** — …

## Scope

<!-- What is deliberately NOT in this PR. Delete if there is nothing to bound. -->

## Invariants

<!--
  Keep only the project invariants (.bagu/invariants.md) the change bears on, one line each on
  how it keeps them. A docs-only or infrastructure PR replaces this block with one sentence.
-->

## Verification

<!--
  MANDATORY. Paste the result of the gate with the numbers it printed, then a sentence on what
  any new tests cover. Name anything the gate cannot exercise; never claim a path was tested when
  it was not.
-->

```
@@commands.gate@@
  <result>
```

<!--
  When an AI agent drafts the PR, end the body with the attribution line its tool asks for.
-->
