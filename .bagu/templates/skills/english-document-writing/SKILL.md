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
grammar and typography need: choices with one right answer in English and no counterpart in other
languages. These mechanics never apply to prose in another language.

Apply both skills, before you write rather than after: `document-writing` for the technique every
language shares (top-down drafting, sentence stress, subject–verb proximity, active voice, cutting
filler), and this skill for the English mechanics below. Like the rest of the prose norm, this is a
review-time expectation checked by people, not a gate.

## English mechanics

- **Formal word choice.** "Many" or "much", not "a lot of". Spell out contractions in formal text.
  Reserve symbols and abbreviations for formulas; in prose, spell out the word ("for all", not "∀";
  "such that", not "s.t.").
- **Serial comma.** In a list of three or more, put a comma before the final "and" or "or": "the
  driver, the runner, and the reporter".
- **That versus which.** *That*, with no comma, introduces a restrictive clause that specifies which
  thing you mean; *which*, set off by commas, adds information not needed to identify the thing.
- **No bare "this" or "that" as a noun.** Name what it points to: "this behavior", "that
  constraint".
- **No singular "they" for an unspecified person.** Reword to the plural ("reviewers raise their
  hands") or a role.
- **Dashes.** A hyphen joins a compound adjective ("capability-aware selection"). An en dash marks a
  range ("steps 3–7") with no spaces. An em dash sets off an aside for emphasis; follow the
  project's convention on spaces around it (the Chicago style uses none).
- **Numbers.** Spell out a positive whole number below ten used as an adjective ("three drivers");
  use the numeral when it is a noun, or for ten and above.
- **Colon.** Introduce a list or an elaboration with a colon only after a complete sentence.

@@ext register@@

## Constructs prose linters commonly flag

Write around these from the start; do not wait to discover them at the verification pass.

- **Passive voice** ("is set", "are coupled"). Name the agent as the subject: "the caller sets the
  flag".
- **Weakening or wordy words** ("only", "therefore", "exclusively", "solely"). Try "purely",
  "merely", or a rewrite with "alone" ("that lane alone provides …"), or drop the word.
- **A sentence-initial "So".** It adds no meaning; drop the opener.
- **"It is" and "there is" openers.** Restate with a real subject.
- **Words flagged as insensitive** ("easy", "just", "dirty", "trap", "failure"). These rules target
  biased language, not technical prose, so they misfire. Reword when a clean substitute exists
  ("stale" for "dirty", "issue" for "trap", "what breaks" for "the failure mode"); keep the word
  when it is genuinely the clearest term.
- **Confirm a substitute against the linter's configuration.** A near-synonym can trip a different
  rule than the one you meant to dodge.

@@ext lint@@

## Verify your work

Reread the draft once against the mechanics above, alongside the rereads in `document-writing`,
@@if docs.prose_lint_command@@
then run the project's prose linter, `@@docs.prose_lint_command@@`, until it reports zero findings.
@@else@@
then run the project's prose linter when it has one, until it reports zero findings.
@@endif@@
The linter is a mechanical floor, not a substitute for the norm.

## References

- Jeffrey Scott Vitter, *Structure + Style = Communication* (The University of Kansas, 2011): the
  source of the mechanics above.
- `document-writing`: the language-independent norm above this layer.

## Extension points

| Point | What belongs there |
|---|---|
| `register` | The project's English conventions, such as spaces around an em dash, spelling variety, or preferred terms. |
| `lint` | English-specific advice for the project's prose linter: words its rules flag and substitutes that pass. |
