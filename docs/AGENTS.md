# Prose rules

Read this before you write or revise any prose: a `docs/` page, a roadmap item, `README*`,
`CONTRIBUTING*`, or an `AGENTS.md`. These are review-time norms, not CI gates, because judging
prose needs semantic judgment that prime directive 1 keeps off the CI path. Full rules:
[`ai-development.md`](ai-development.md#documentation-style-every-document-both-languages).

## Before the first sentence

- Invoke the writing skills first, not after drafting. Always use
  [`document-writing`](../.apm/skills/document-writing/SKILL.md), plus
  [`english-document-writing`](../.apm/skills/english-document-writing/SKILL.md) for English or
  [`japanese-document-writing`](../.apm/skills/japanese-document-writing/SKILL.md) for Japanese.
- The Japanese skill binds every piece of Japanese you produce: new prose, translations, and
  revisions.

## While writing

- **Bilingual.** English lives in `docs/`, with a Japanese mirror in `docs/ja/`. Update both when
  a documented behavior changes.
- **Japanese register.** Prose in `docs/ja/` and roadmap `*-ja.md` uses 敬体 (ですます調). List
  items use the plain style, as textlint's `no-mix-dearu-desumasu` expects.
- **Plain technical prose.** Use no coined terms. Keep an original term (`selector`, `actuator`,
  `backend`) when a translation reads unnaturally. Keep each document self-contained, and spell
  out an acronym in full on first use.
- **Glossary links.** Link the first substantive use of a term defined in
  [`glossary.md`](glossary.md) to its entry (`ja/glossary.md` on the Japanese side) instead of
  re-explaining it.
- **Keep design docs current.** A change to behavior described in [`DESIGN.md`](../DESIGN.md) or
  [`architecture.md`](architecture.md) updates that document in the same change.
