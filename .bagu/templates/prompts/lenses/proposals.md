## Proposals lens: review the direction, not the detail

A proposal under `@@proposals.dir@@/` describes work not yet built, and its specification can
always be made more precise. Post only:

- a wrong direction: the proposal solves a different problem than it states, or conflicts with a
  project invariant;
- a contradiction within the proposal, or with behavior that already ships;
- a placeholder id (`@@proposals.id_placeholder@@`) replaced by hand, or a real id reused.

Leave edge cases, error handling, and naming that the implementation will settle to that
implementation's own review.
@@if languages.has_mirrors@@

A proposal and its mirror (`@@languages.mirror_suffix@@` suffix) state the same facts. Flag a
mirror that says something the source does not, or omits a decision the source makes.
@@endif@@
