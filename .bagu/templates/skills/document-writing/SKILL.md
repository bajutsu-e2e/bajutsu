---
name: document-writing
model: sonnet
description: Apply the language-independent prose rules when writing or revising documentation or design prose. Use it together with the matching language skill, before drafting rather than after.
---

<!--
The language-agnostic principles below are distilled from Jeffrey Scott Vitter,
"Structure + Style = Communication" (The University of Kansas, 2011).
-->

# Technical-writing norm

Invoke this skill **before** you write or revise: it shapes the draft; it is not a proofreading
pass. Load [`references/structure.md`](references/structure.md) together with this file and apply
both in full.

@@if pack:proposals@@
**Scope.** Pages under `@@docs.dir@@/`, the README, contributor guides, and every proposal under
`@@proposals.dir@@/`. Code docstrings keep their own standard.
@@else@@
**Scope.** Pages under `@@docs.dir@@/`, the README, and contributor guides. Code docstrings keep
their own standard.
@@endif@@

- **Two kinds of prose.** Documentation states current facts in a structured form: it links to the
  page that owns a fact instead of restating it, and gives no motivation. When
  `@@docs.dir@@/AGENTS.md` exists, it governs documentation pages and wins over this skill; from
  this skill they take the sentence technique and the anaphora rule.
@@if pack:proposals@@
  A proposal is argued prose: it makes a case the reader must be able to follow, and all of this
  skill applies.
@@endif@@
- **Language layers.** These principles hold in every language. On top of them, apply the layer for
  the language you write: `english-document-writing` for English.
@@if pack:ja@@
  `japanese-document-writing` for Japanese.
@@endif@@
  Where a layer's wording overlaps a principle here, the layer governs for its language.
- **Keep each page under @@docs.max_lines@@ lines.** Split a longer page by reader task.
- **A review-time norm, not a gate.** Judging clarity needs semantic judgment, and the gate stays
  deterministic.

## Principles

- **Draft top-down, in versions:** an outline of the points in order, then section titles and each
  section's main idea, then subideas, then near-final prose.
- **Cut every word that carries no meaning.** Streamlining is a required pass.
- **State the contribution up front.** A reader who stops after two paragraphs still gets the
  point: the problem, the contribution, and why it matters.
@@if pack:proposals@@
- **Name the observable outcome.** A proposal's motivation names one difference a later reader
  could check against the shipped result: a behavior, an output, or a quantity.
@@endif@@
- **Use a sentence's two stress points.** The end carries the most weight, so put the new or
  important element there. Move from known to unknown; put transitions at the front.
- **Keep the verb close to its subject.** Let qualifications follow the verb.
- **Prefer the active voice, and write as "we".**
- **Cut filler:** "actually", "basically", "essentially", "note that", "it is important to note
  that".

## Paragraphs

- **One topic per paragraph**, announced in its first sentence.
- **Open on the relation to the previous paragraph** ("therefore", "however", "in fact").
- **Argue in one direction:** conclude, dispose of objections, stop. Do not restate the conclusion.
- **Keep asides out of the climax.** Handle an objection at a paragraph or section boundary.
- **Name a likely misreading before correcting it**, and quote the exact claim you deny.
- **Justify a denial in the same sentence:** "A, not B, because …".
- **Do not preview the payoff**, and put forward references at a boundary.

## Self-contained prose

A reader who has read nothing else in the repository must be able to follow the piece.

- **Never assume prior reading.** Give each piece the background it needs in place.
- **Expand an unfamiliar acronym on first use:** "role-based access control (RBAC)". Use one a
  developer meets daily (HTTP, API, CLI) bare. Project jargon never counts as well known.
- **Define a term where you introduce it.** A link sends the reader further; it never replaces the
  context the sentence depends on.
- **Omit nothing** because it "should be obvious" or "is covered elsewhere".

## Minimize anaphora

A pronoun or demonstrative ("it", "this", "the former") costs the reader a lookup. Use one only for
an antecedent that is unmistakable, one sentence back, in the same paragraph. Repeat the noun once
the antecedent is further back, across a paragraph, list, or heading, or when two candidates are
nearby. Never chain one anaphor onto another.

## Mechanical floor

Draft short from the start: one clause per sentence, at most three commas, and a list or a table in
place of a long enumeration. When the project configures a prose linter, run it on every file you
write or edit, section by section while drafting, until it reports zero findings. Clear a finding by
revising the prose; never loosen the linter's configuration, raise a threshold, or add a disable
comment.

@@ext lint@@

## Verify your work

Reread the draft five times, once per lens: sentence technique (contribution first, stress at the
end, verb near subject, no filler); paragraph structure; self-containment; anaphora; and document
structure (`references/structure.md`). Then run the language layer's reread and the mechanical
floor. The rereads and the linter complement each other: run both.

## Extension points

| Point | What belongs there |
|---|---|
| `lint` | The project's prose-linter command and any rule-specific advice for passing it. |
