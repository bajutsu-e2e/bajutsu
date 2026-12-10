The prose linter is textlint; its configuration and runtime live in
[`tools/textlint/`](../../../tools/textlint/). `make lint-prose` covers the documentation pages,
`README.md`, and `CONTRIBUTING.md`. Run it directly on any other file you write, such as a roadmap
item, from the repository root:

```bash
npm --prefix tools/textlint ci --ignore-scripts   # once; honors the lockfile's integrity hashes
npx --prefix tools/textlint textlint --config tools/textlint/.textlintrc.json path/to/edited.md
```

- **Its limits.** `ja-technical-writing/sentence-length` caps a sentence near 100 characters, in
  both languages. `ja-technical-writing/max-comma` fails an English sentence on a fourth comma, and
  `max-ten` does the same for a fourth 読点 in Japanese prose.
- **Well-known acronyms** live in `ignore_acronyms` of
  [`.textlintrc.json`](../../../tools/textlint/.textlintrc.json). Add a term there instead of
  expanding it when a typical reader knows it; Bajutsu's own jargon never qualifies.
- **Japanese prose keeps 敬体; list items take the plain style.** `no-mix-dearu-desumasu` requires
  the plain style in a bulleted or numbered list, so a plain list item is the norm, not register
  mixing. A `## Progress` / `## 進捗` checklist bullet is exempt, like a heading.
- Fix auto-fixable findings with `--fix`, then eyeball the result. The rules enabled today, why
  each was chosen, and how to add or retire one are in
  [`tools/textlint/README.md`](../../../tools/textlint/README.md).
