# Step latency benchmark

- Scenario: `roadmaps/BE-0538-step-latency-benchmark/misc/scroll-0.3.yaml` (sha256 `759ab43685ee`)
- Host: macOS-27.2.1-arm64-arm-64bit-Mach-O (arm64)
- Variant `base`: commit `8ba7067a95e365f8b99bf0ba95dea3d2537b55e1`, devices simlock-3e6d0f1f-130a-4ecc-86eb-ed6b104210cf (iOS 26.5)

## Variant `base`

30 repetitions, 30 passed, 0 kept partial.

### Step duration (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| scroll-0.3 · 00:tap | 30 | 0.862 | 0.925 | 0.799 | 1.125 | 0.845–0.876 |
| scroll-0.3 · 01:wait | 30 | 0.346 | 0.407 | 0.318 | 0.432 | 0.340–0.369 |
| scroll-0.3 · 02:scroll | 30 | 5.076 | 5.526 | 4.964 | 6.067 | 5.002–5.121 |

### Driver call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| scroll-0.3 · 00:tap capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.3 · 00:tap drain_interruptions | 30 | 0.003 | 0.004 | 0.002 | 0.006 | 0.003–0.003 |
| scroll-0.3 · 00:tap notification_banner_frame | 30 | 0.100 | 0.122 | 0.091 | 0.226 | 0.099–0.105 |
| scroll-0.3 · 00:tap query | 30 | 0.129 | 0.142 | 0.119 | 0.163 | 0.125–0.132 |
| scroll-0.3 · 00:tap screenshot | 30 | 0.389 | 0.423 | 0.352 | 0.472 | 0.378–0.397 |
| scroll-0.3 · 00:tap tap | 30 | 0.677 | 0.742 | 0.625 | 0.891 | 0.671–0.692 |
| scroll-0.3 · 01:wait capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.3 · 01:wait drain_interruptions | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.3 · 01:wait screenshot | 30 | 0.359 | 0.403 | 0.327 | 0.444 | 0.352–0.366 |
| scroll-0.3 · 02:scroll capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.3 · 02:scroll drain_interruptions | 30 | 0.001 | 0.003 | 0.001 | 0.014 | 0.001–0.001 |
| scroll-0.3 · 02:scroll notification_banner_frame | 30 | 0.096 | 0.123 | 0.076 | 0.133 | 0.091–0.099 |
| scroll-0.3 · 02:scroll query | 30 | 0.138 | 0.221 | 0.122 | 0.283 | 0.133–0.143 |
| scroll-0.3 · 02:scroll screenshot | 30 | 0.371 | 0.421 | 0.339 | 0.442 | 0.365–0.383 |
| scroll-0.3 · 02:scroll scroll | 30 | 4.361 | 4.610 | 4.273 | 5.125 | 4.315–4.391 |

### Round trips per driver call

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| scroll-0.3 · 00:tap capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.3 · 00:tap drain_interruptions | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.3 · 00:tap notification_banner_frame | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.3 · 00:tap query | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.3 · 00:tap screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| scroll-0.3 · 00:tap tap | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| scroll-0.3 · 01:wait capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.3 · 01:wait drain_interruptions | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.3 · 01:wait screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| scroll-0.3 · 02:scroll capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.3 · 02:scroll drain_interruptions | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.3 · 02:scroll notification_banner_frame | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.3 · 02:scroll query | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.3 · 02:scroll screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| scroll-0.3 · 02:scroll scroll | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |

### Transport round trip (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| scroll-0.3 · 00:tap GET /elements | 30 | 0.211 | 0.245 | 0.194 | 0.273 | 0.206–0.218 |
| scroll-0.3 · 00:tap GET /screenshot | 30 | 0.388 | 0.422 | 0.352 | 0.471 | 0.377–0.396 |
| scroll-0.3 · 00:tap POST /interruptionPolicy/drain | 30 | 0.003 | 0.004 | 0.002 | 0.006 | 0.003–0.003 |
| scroll-0.3 · 00:tap POST /notificationBanner/query | 30 | 0.100 | 0.122 | 0.091 | 0.226 | 0.099–0.105 |
| scroll-0.3 · 00:tap POST /tap | 30 | 0.590 | 0.636 | 0.547 | 0.761 | 0.580–0.601 |
| scroll-0.3 · 01:wait GET /elements?resolveAlerts=true | 30 | 0.165 | 0.200 | 0.149 | 0.220 | 0.161–0.176 |
| scroll-0.3 · 01:wait GET /screenshot | 30 | 0.358 | 0.402 | 0.326 | 0.441 | 0.351–0.365 |
| scroll-0.3 · 02:scroll GET /elements | 30 | 0.135 | 0.213 | 0.118 | 0.272 | 0.130–0.140 |
| scroll-0.3 · 02:scroll GET /elements?resolveAlerts=true | 30 | 0.526 | 0.671 | 0.480 | 0.698 | 0.506–0.537 |
| scroll-0.3 · 02:scroll GET /screen | 30 | 0.003 | 0.004 | 0.002 | 0.006 | 0.003–0.003 |
| scroll-0.3 · 02:scroll GET /screenshot | 30 | 0.370 | 0.420 | 0.338 | 0.441 | 0.364–0.383 |
| scroll-0.3 · 02:scroll POST /interruptionPolicy/drain | 30 | 0.001 | 0.003 | 0.001 | 0.014 | 0.001–0.001 |
| scroll-0.3 · 02:scroll POST /notificationBanner/query | 30 | 0.096 | 0.123 | 0.076 | 0.132 | 0.091–0.099 |
| scroll-0.3 · 02:scroll POST /scroll | 30 | 4.361 | 4.610 | 4.273 | 5.125 | 4.315–4.391 |

