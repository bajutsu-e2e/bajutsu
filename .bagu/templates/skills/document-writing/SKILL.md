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
pass.

**Load every file under [`references/`](references/) before drafting, together with this file,**
and apply the norm in full. A session that loads references on demand can apply a subset and still
believe it followed the norm.

- [`references/structure.md`](references/structure.md): the layout of a whole document: the title
  and opening, heading order, the units of a procedure step, how terms relate, the main path versus
  the extras, and visual versus semantic breaks.

@@if pack:proposals@@
**Scope.** Pages under `@@docs.dir@@/`, the README, contributor guides, and every proposal under
`@@proposals.dir@@/`. Code docstrings keep their own standard.
@@else@@
**Scope.** Pages under `@@docs.dir@@/`, the README, and contributor guides. Code docstrings keep
their own standard.
@@endif@@

@@ext scope@@
- **Two kinds of prose.** Documentation states current facts in a structured form: it links to the
  page that owns a fact instead of restating it, and gives no motivation. When
  `@@docs.dir@@/AGENTS.md` exists, it governs documentation pages and wins over this skill; from
  this skill they take the sentence technique, the anaphora rule, and the mechanical floor.
@@if pack:proposals@@
  A proposal is argued prose: it makes a case the reader must be able to follow, and all of this
  skill applies.
@@endif@@
- **Language layers.** These principles hold in every language. On top of them, apply the layer for
  the language you write: `english-document-writing` for English.
@@if pack:ja@@
  `japanese-document-writing` for Japanese.
@@endif@@
  A layer holds only what its own grammar and typography need, and never applies to another
  language. Where a layer's wording overlaps a principle here (filler, redundancy, paragraph
  structure, self-containment, anaphora), the layer governs for its language.
- **Keep each page under @@docs.max_lines@@ lines.** Split a longer page by reader task.
- **A review-time norm, not a gate.** Judging clarity, emphasis, and argument order needs semantic
  judgment, and the gate stays deterministic. People check it.

## Principles

- **Draft top-down, in versions.** Do not write a long section linearly from its first sentence.
  Build it in passes: an outline of the points in order, then section titles and each section's
  main idea, then subideas and a story line, then near-final prose.
- **Cut every word that carries no meaning.** Streamlining is a required pass, not a nicety.
- **State the contribution up front.** A reader who stops after two paragraphs still gets the
  point: the problem, the background, the contribution, and why it matters.
@@if pack:proposals@@
- **Name the observable outcome.** A proposal's motivation names one difference a later reader
  could check against the shipped result: a behavior, an output, or a quantity. That outcome is not
  the progress checklist, which tracks whether the work landed, not whether the effect followed. A
  number is optional, as long as a reader can tell whether the outcome held.
@@endif@@
- **Use a sentence's two stress points.** The end carries the most weight, so put the new or
  important element there. Move from known to unknown, from background to result; put transitions
  ("therefore", "however", "in the last section") at the front.
- **Keep the verb close to its subject.** Let qualifications follow the verb.
- **Prefer the active voice, and write as "we".** The first-person plural keeps the voice active
  without the "I" of a personal essay.
- **Cut filler:** "actually", "basically", "essentially", "note that", "it is important to note
  that", a bare "now". Keep "thus" and "therefore" only where they signal a conclusion.

@@ext register@@

## Paragraphs

Treat the paragraph, not only the sentence, as the unit of argument.

- **One topic per paragraph**, announced in its first sentence. A paragraph that mixes several beats
  (investigating, reporting, verifying, evaluating) is several paragraphs.
- **Open on the relation to the previous paragraph** ("therefore", "in fact", "however").
- **Argue in one direction:** conclude, dispose of objections, stop. Do not restate the conclusion.
- **Keep asides out of the climax.** Handle an objection at a paragraph or section boundary.
- **Name a likely misreading before correcting it**, and quote the exact claim you deny: a vague
  denial ("not everything is solved") tells the reader nothing.
- **Justify a denial in the same sentence:** "A, not B, because …".
- **Do not preview the payoff.** A fact meant to land belongs in the paragraph where it lands.
- **Put a forward reference at a boundary**, once the point in hand is settled, never mid-argument.

## Self-contained prose

A reader who has read nothing else in the repository must be able to follow the piece.

- **Never assume prior reading** of a linked document or an earlier section. Give each piece the
  background it needs in place.
- **Expand an unfamiliar acronym on first use:** "role-based access control (RBAC)", then the
  acronym alone. Use one a developer meets daily outside this project (HTTP, API, CLI) bare.
  Project jargon never counts as well known. When the prose linter keeps a list of well-known
  acronyms, add a term there instead of expanding it. Expand again in a later section of a long
  document that a reader could plausibly read on its own.
- **Define a term where you introduce it.** A link sends the reader further, for depth or the
  canonical wording of a rule; it never replaces the context the sentence depends on.
- **Omit nothing** because it "should be obvious" or "is covered elsewhere". If a reader would have
  to guess or go looking, the piece is not yet self-contained.

## Minimize anaphora

A pronoun or demonstrative ("it", "this", "the former") costs the reader a lookup: hold the
antecedent, then resolve the pointer. Use one only for an antecedent that is unmistakable, one
sentence back, in the same paragraph.

- **Repeat the noun** once the antecedent is further back, or across a paragraph, list, or heading.
- **Repeat the noun when two candidates are nearby**, so the reader never has to guess.
- **Never chain one anaphor onto another.** Resolve each reference to the concrete noun.
- **Disambiguate in place.** When an abstract phrase's referent is not obvious from the immediate
  context, name it in a parenthetical aside at the point of use instead of sending the reader back.

## Mechanical floor

Draft to pass the linter the first time. A short paragraph fixed right away costs less than a
finished document with dozens of findings.

- **One clause per sentence.** Split a sentence that needs "because", "which", or "so that". Turn a
  sentence that needs a colon before a list into the list.
- **At most three commas per sentence.** A fourth is the same signal as a long sentence: split it,
  or turn the enumeration into a list.
- **Prefer a list or a table.** A two-item list beats one long sentence naming both options. Put a
  comparison across options in a table; a long caveat per option fits a table cell.

When the project configures a prose linter, run it on every file you write or edit, section by
section while drafting, until it reports **zero findings**. The linter is a floor, not a substitute
for the norm: clearing it does not mean the piece satisfies the rest of this skill.

- **Zero is the bar for every file you touch.** An existing file ends at zero too, including the
  findings it already carried. Do not stop at "no more than I started with", and do not calibrate
  against merged files.
- **Clear a finding by revising the prose.** Never loosen the linter's configuration, raise a
  threshold, or add a disable comment. Change the configuration only for a structural reason:
  adopting or retiring a rule, or stopping two rules from reporting the same thing.
- **Eyeball every automatic fix.** Revert a rewrite that breaks the norm above.
- **Sentence-length rules miss some boundaries.** A rule that splits on a period may read a table
  row, or a paragraph whose sentences end in inline code or a digit, as one sentence. End each
  sentence on a plain word, and keep table rows short.
- **Inclusive-language rules flag plain technical words** ("dirty", "failed", "executed"). Reword
  ("stale", "did not pass", "ran"); rename a key you own rather than keep a flagged word in it.
@@if docs.prose_lint_command@@

This project's prose linter is `@@docs.prose_lint_command@@`.
@@endif@@

@@ext lint@@

## Verify your work

Reread the draft five times, once per lens:

1. **Sentence technique:** contribution first, stress at the end, verb near subject, no filler.
2. **Paragraphs:** one topic each, announced first, an argument that moves one way.
3. **Self-containment:** every unfamiliar acronym expanded, every term defined where it first
   appears.
4. **Anaphora:** every pronoun resolves to one nearby, unambiguous antecedent.
5. **Document structure** ([`references/structure.md`](references/structure.md)): the reader finds
   the order to read and work in, how the terms relate, the exact operation and input, and the sign
   of success, without guessing.

Then run the language layer's reread and the mechanical floor. The rereads are human judgment and
the linter is mechanical: run both.

## References

- Jeffrey Scott Vitter, *Structure + Style = Communication* (The University of Kansas, 2011): the
  source of the principles above and of the English mechanics in `english-document-writing`.
- nakamura001, "Making the technical documents Codex writes easier to read" (2026-10-09): the
  source of [`references/structure.md`](references/structure.md).

## Extension points

| Point | What belongs there |
|---|---|
| `scope` | Project scope rules, as list items: more files the norm covers, or a link form every mention of an id must take. |
| `register` | Project register rules that hold in every language: the voice, the person, terms to prefer or avoid. |
| `lint` | The project's prose-linter command and any rule-specific advice for passing it. |
