## English prose lens (full pass only)

This lens keeps its own strict floor in place of the functional-impact floor: a `suggestion`
block makes the fix a one-click apply, and nothing else in the gate judges wording.

Any English prose the PR adds or edits in documentation, `README.md`, `CONTRIBUTING.md`, or an
`AGENTS.md` follows the project's `document-writing` skill. Flag only a **clear, nameable
violation**:

- the point buried instead of stated up front;
- the verb stranded far from its subject, or a sentence's key element misplaced;
- passive voice with no reason for it;
- filler that adds no information;
- a broken mechanic (serial comma, *that* / *which*, dashes, numbers);
- history, status, or a plan in a page that must state current facts only;
- a sentence a reader would actually find confusing or ambiguous.

Attach a concrete rewrite. Do **not** flag a sentence that already reads clearly and correctly
because another phrasing would be marginally smoother: that is taste, not a finding.
