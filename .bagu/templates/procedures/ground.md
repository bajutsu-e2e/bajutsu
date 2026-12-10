**Ground yourself before the first edit.** Build the real picture from the spec and the code, not
from the title.

- Read the spec in full: the issue body, or the proposal's design and its rejected alternatives.
  An alternative the spec already rejected is not yours to re-propose.
- Find before you read. Locate the files with search (`git grep`, the editor's symbol search, or a
  repository map the project provides), then read only the ranges you need, plus the tests around
  them.
- Assume the spec has gone stale, and check. Look up every file, symbol, flag, and command it names
  and confirm it still exists as described. Where it does not, build the spec's intent against
  today's code and record each deviation in the plan.
- Check prerequisites. Work the spec depends on that has not shipped is a blocker: surface it and
  ask how to proceed instead of building on an assumption.
- For a large change, fan discovery out to read-only subagents and keep only their synthesis in the
  main thread.
