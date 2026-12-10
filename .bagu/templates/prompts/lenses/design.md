## Design lens: debt with a concrete future-bug cost

Flag design debt only when you can tie it to a **concrete future bug or maintenance breakage**,
and name that cost. Look for the shapes you pay for on every later change:

- **Coupling across a seam.** A change that forces two previously independent modules to move
  together, a new hidden dependency, or logic that must now be edited in two places to stay
  correct.
- **A leak in an abstraction.** A layer that is meant to stay generic taking on knowledge of one
  concrete implementation, which makes every future implementation harder to add.
- **Premature abstraction** before a second caller justifies it, and **duplicated logic** that
  will silently drift out of sync.
- **Silent failures.** A swallowed error, a broad catch, or a weak fallback that hides a failure
  the caller needed to see. Fail loudly.
- **Type design.** An invariant the types could enforce but do not, or encapsulation broken so a
  caller can put an object into an invalid state.

Frame all of this as critique and suggestion, never as a verdict.
