# Agent skill rules

Read this before you create or change an agent skill. Skills are managed with the Agent Package
Manager (APM, BE-0390). Rationale:
[`docs/ai-development.md`](../docs/ai-development.md#agent-skills-one-source-one-deployment-be-0390).

- **Edit only the source.** A skill is `.apm/skills/<name>/SKILL.md`. Its frontmatter (`name`,
  `description`, `model`) and its whole procedure live there.
- **Move depth into `references/`.** Keep `SKILL.md` within about 500 lines and 5,000 tokens. Put a
  long procedure or rule set in `.apm/skills/<name>/references/` and point to it at the step that
  needs it.
- **Exception: norm sets load whole.** `document-writing`, `english-document-writing`, and
  `japanese-document-writing` open by telling the host to load every `references/` file before
  drafting, so no rule gets skipped.
- **Never hand-edit the deployed tree.** `.claude/skills/<name>/` is written by `apm install` and
  committed so a fresh clone works without APM. After editing the source, run `make skills` and
  commit both trees and `apm.lock.yaml`.
- **The gate checks the pairing.** `make lint-skills` runs `apm audit --ci` and fails when a
  deployed file differs from its source.
