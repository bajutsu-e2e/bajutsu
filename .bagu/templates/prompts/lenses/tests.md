## Tests lens: coverage and determinism of the suite

- **Missing coverage.** New or changed logic that no test exercises. Name the case a test should
  pin, not just "add tests".
- **Brittleness.** An assertion pinned to incidental formatting (an exact quote style, exact
  whitespace, an ordering nothing guarantees) where the behavior is what matters.
- **Flakiness.** A test whose result depends on wall-clock time, a fixed sleep, network access,
  randomness without a seed, or execution order, which can flake under a slow or parallel CI run.
- **A test that cannot fail.** An assertion that holds whatever the code does, or a mock that
  replaces the very behavior under test.
