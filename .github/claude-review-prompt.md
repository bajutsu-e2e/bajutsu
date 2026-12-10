# Bajutsu PR review contract

The review contract is assembled from four parts. Read all four, in this order, or print the
assembled text with `uv run python .bagu/lib/review_ledger.py contract`:

1. [`.github/bagu/review/core.md`](bagu/review/core.md): the output format, the severity floor, and
   the full and verification passes.
2. [`.bagu/invariants.md`](../.bagu/invariants.md): the three prime directives, the
   highest-priority rules.
3. The lenses under [`.github/bagu/review/lenses/`](bagu/review/lenses/) that `review.lenses` in
   [`.bagu/config.toml`](../.bagu/config.toml) enables, in that order.
4. [`.bagu/review/lenses.md`](../.bagu/review/lenses.md): this repository's own lenses.

The "Claude review" workflow (`.github/workflows/claude-review.yml`) and the `claude-review` skill
apply the same assembled contract.
