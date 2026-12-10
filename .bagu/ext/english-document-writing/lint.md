## This repository's prose linter

The prose linter is textlint. Its configuration and runtime live in
[`tools/textlint/`](../../../tools/textlint/), and `make lint-prose` runs it on the documentation pages, `README.md`, and `CONTRIBUTING.md`. For any other
file you write, run it directly from the repository root:

```bash
npm --prefix tools/textlint ci --ignore-scripts
npx --prefix tools/textlint textlint --config tools/textlint/.textlintrc.json path/to/edited.md
```

Its `write-good`, `stop-words`, and `alex` rules flag the constructs above. Confirm a substitute
against [`.textlintrc.json`](../../../tools/textlint/.textlintrc.json) first: a near-synonym can trip
a different rule than the one you meant to dodge. `alex` also flags "trap" and "failure"; try "issue"
for "trap" and "what breaks" for "the failure mode". Clear every finding by revising the prose; a
well-known acronym goes into `ignore_acronyms` instead of an expansion. The rules enabled today and
how to change them are in [`tools/textlint/README.md`](../../../tools/textlint/README.md).
