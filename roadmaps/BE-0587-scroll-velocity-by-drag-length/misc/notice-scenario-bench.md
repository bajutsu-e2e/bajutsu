# Notice scenario timings

Step durations in seconds from `scripts/step_bench.py`. The Simulator was an iPhone 17 Pro on iOS 27.3. The two variants alternated, with one warmup and ten recorded runs each. Every run passed.

## Every drag at 200 points per second

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| 00:tap | 10 | 0.533 | 0.551 | 0.523 | 0.666 | 0.529–0.538 |
| 01:wait | 10 | 0.154 | 0.155 | 0.147 | 0.155 | 0.153–0.154 |
| 02:assert_ | 10 | 0.137 | 0.138 | 0.131 | 0.139 | 0.135–0.138 |
| 03:scroll | 10 | 13.267 | 13.296 | 13.218 | 13.315 | 13.250–13.283 |
| 04:tap | 10 | 0.587 | 0.602 | 0.580 | 0.702 | 0.583–0.591 |
| 05:wait | 10 | 0.115 | 0.116 | 0.112 | 0.117 | 0.114–0.115 |

## Length bands

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| 00:tap | 10 | 0.534 | 0.547 | 0.520 | 0.558 | 0.528–0.543 |
| 01:wait | 10 | 0.154 | 0.154 | 0.153 | 0.154 | 0.154–0.154 |
| 02:assert_ | 10 | 0.136 | 0.137 | 0.135 | 0.138 | 0.135–0.137 |
| 03:scroll | 10 | 9.773 | 9.805 | 9.743 | 9.891 | 9.759–9.786 |
| 04:tap | 10 | 0.589 | 0.592 | 0.581 | 0.604 | 0.586–0.590 |
| 05:wait | 10 | 0.115 | 0.117 | 0.112 | 0.118 | 0.115–0.116 |

## Scenario

```yaml
- name: scroll to an off-screen notice and open it
  preconditions:
    subject:
      launch:
        env: { SHOWCASE_UITEST: "1" }
  steps:
    - tap: { label: "Notices", traits: [button] }
      capture: [deviceLog]
    - wait: { for: { id: notice.row.1 }, timeout: 10 }
    - assert:
        - exists: { id: notice.row.50, negate: true }   # off-screen before scrolling
    - scroll: { to: { id: notice.row.50 }, direction: down }   # non-inertial: reveal, don't overshoot
    - tap: { id: notice.row.50 }
    - wait: { for: { id: notice.detail.title }, timeout: 5 }
  expect:
    - exists: { id: notice.detail.title }
```
