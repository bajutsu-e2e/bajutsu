5. Apply the [`english-document-writing`](../.apm/skills/english-document-writing/SKILL.md) skill
   for the mechanics textlint cannot see. Inline code and fenced blocks are exempt from textlint, so
   put identifiers, keys, and literal values there, and never an ordinary word to dodge a rule. A
   well-known acronym goes into `ignore_acronyms` of
   [`tools/textlint/.textlintrc.json`](../tools/textlint/.textlintrc.json) instead of an expansion.
6. Rerun steps 1 and 2 when step 5 changed the page.
