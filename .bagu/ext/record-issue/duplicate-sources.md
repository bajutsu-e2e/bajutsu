Skip every candidate labeled `roadmap-tracking`: the roadmap sync opens and closes those issues on
its own, so a comment on one lands nowhere. That leaves the roadmap itself to check, in two passes,
and run both every time:

```bash
make roadmap-find ARGS="--grep <keyword>"   # id, title, Topic, and status of each match
grep -ril "<keyword>" roadmaps/              # coverage inside an item's Detailed design
```

A `-ja.md` hit names the same item as its English sibling. Narrow a keyword that floods (a common
word matches nearly every item), but never past the finding's own wording; when no faithful keyword
discriminates, report the grep pass as inconclusive with the keywords tried and their hit counts.
Both passes cover every status, `Deferred` and `Rejected` included. On a roadmap hit, show the
invoker the item and ask whether to stop or proceed anyway. Never comment on a `roadmap-tracking`
issue, and never create a roadmap item from this skill.
