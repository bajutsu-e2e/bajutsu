# Unit 7 — iOS `POST /scroll` time by scroll step size

Measured with `scripts/step_bench.py`: 30 repetitions per step size after 3 warm-ups, one scenario
file per size (`scroll-<size>.yaml`, each scrolling the Notices list from row 1 to row 20 with
`amount` set to the size). The reports are in `unit7/<size>/`. `scroll_per_call.py` pools every
`POST /scroll` record of the measured repetitions, because the benchmark sums the calls of one step.

Conditions: iPhone 17 Pro, iOS 26.5 Simulator (874-point viewport), macOS 27.2.1 on arm64, commit
`8ba7067a9`, runner `scrollVelocity` at its shipped 200 points per second. All 120 repetitions passed.

| step size | repetitions | `POST /scroll` calls | calls per run (min–max) | p50 (s) | p90 (s) | low–high (s) | 95% CI of p50 (s) |
|---|---|---|---|---|---|---|---|
| 0.05 | 30 | 270 | 9–9 | 0.861 | 0.899 | 0.697–1.072 | 0.856–0.866 |
| 0.125 | 30 | 120 | 4–4 | 1.161 | 1.216 | 1.002–1.235 | 1.152–1.184 |
| 0.3 | 30 | 60 | 2–2 | 2.302 | 2.426 | 1.957–2.720 | 2.012–2.340 |
| 0.6 | 30 | 30 | 1–1 | 3.578 | 3.604 | 3.534–3.701 | 3.565–3.582 |

## Reading

- Every repetition of a size made the same number of calls (9, 4, 2, and 1), so the overshoot recovery
  that halves a step stayed idle at every size, as [BE-0400](../../BE-0400-scroll-step-amount/BE-0400-scroll-step-amount.md) predicted at this speed.
- Time per call grows with drag length but not in proportion to it. From the smallest to the largest
  step the drag grows twelvefold (about 44 to 524 points) while the call grows 4.2 times (0.86 to
  3.58 seconds). A fixed cost of roughly 0.6 to 1 second sits under every call. The drag itself is the
  rest: about 0.22 seconds for the smallest step and about 2.6 seconds for the largest at 200 points
  per second.
- The 0.3 samples form two clusters, one near 1.97 and one near 2.35 seconds, which widens its
  interval to 2.012–2.340. The other three sizes stay within about ±0.02 seconds. The measurement
  does not show what separates the clusters. With two calls per repetition, the first and the second
  call of a repetition are the first thing to compare.
- Reaching `notice.row.20` costs 7.7 seconds of `POST /scroll` at the 0.05 step (nine calls) against
  3.6 seconds at the 0.6 step (one call). The calls stop once the row is on screen, so the drags
  differ in total length; this is the cost of the goal, not of an equal distance.
