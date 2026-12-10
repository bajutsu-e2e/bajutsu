The three prime directives of `AGENTS.md`:

1. **AI authors and investigates, never judges.** Flag any LLM call that reaches the `run` or CI
   verdict path. Pass and fail come only from machine-checkable assertions. An LLM is fine in the
   `record`, `triage`, and draft paths, never on the gate.
2. **Determinism first.** Flag a fixed `sleep` where a condition wait belongs. The explicit
   `sleep: { seconds, reason }` step (capped at 30 seconds, reason mandatory) is the one sanctioned
   exception: do not flag it as a violation, but question a `reason` a condition wait could express.
   Flag an ambiguous selector that taps whatever matched first instead of failing immediately.
3. **App-agnostic.** Flag a per-app difference hardcoded in the tool, a driver, or the runner
   instead of living in `targets.<name>` config.
