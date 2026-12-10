---
name: english-document-writing
model: sonnet
description: Apply the English prose mechanics when writing, translating, or revising English documentation. Use it together with document-writing.
---

<!--
The English mechanics below are distilled from Jeffrey Scott Vitter,
"Structure + Style = Communication" (The University of Kansas, 2011).
-->

# Technical-writing norm for English prose

This skill is the English layer beneath `document-writing`. It holds only the mechanics English
grammar and typography need. Apply both skills, before you write rather than after. Like the rest of
the prose norm, this is a review-time expectation, not a gate.

## English mechanics

- **Formal word choice.** "Many" or "much", not "a lot of". No contractions. In prose, spell out
  what a symbol abbreviates ("for all", not "∀"; "such that", not "s.t.").
- **Serial comma.** "The driver, the runner, and the reporter."
- **That versus which.** *That*, with no comma, restricts; *which*, set off by commas, adds
  information not needed to identify the thing.
- **No bare "this" or "that" as a noun.** Name what it points to: "this behavior".
- **No singular "they" for an unspecified person.** Use the plural or a role.
- **Dashes.** A hyphen joins a compound adjective ("capability-aware selection"); an en dash marks a
  range ("steps 3–7") with no spaces; an em dash sets off an aside.
- **Numbers.** Spell out a whole number below ten used as an adjective ("three drivers"); use the
  numeral for ten and above, or as a noun.
- **Colon.** Introduce a list or an elaboration with a colon only after a complete sentence.

## Constructs prose linters commonly flag

Write around these from the start.

- **Passive voice** ("is set", "are coupled"). Name the agent: "the caller sets the flag".
- **Weakening or wordy words** ("only", "therefore", "solely", a sentence-initial "So"). Try
  "purely", "merely", or "alone", or drop the word.
- **"It is" and "there is" openers.** Restate with a real subject.
- **Words flagged as insensitive** ("easy", "just", "dirty"). Reword when a clean substitute exists
  ("stale" for "dirty"); keep the word when it is genuinely the clearest term.

@@ext lint@@

## Verify your work

Reread the draft once against the mechanics above, alongside the rereads in `document-writing`,
then run the project's prose linter when it has one, until it reports zero findings.

## Extension points

| Point | What belongs there |
|---|---|
| `lint` | English-specific advice for the project's prose linter: words its rules flag and substitutes that pass. |
