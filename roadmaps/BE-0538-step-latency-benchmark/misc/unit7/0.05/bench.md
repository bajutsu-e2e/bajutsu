# Step latency benchmark

- Scenario: `roadmaps/BE-0538-step-latency-benchmark/misc/scroll-0.05.yaml` (sha256 `83d48902f4e9`)
- Host: macOS-27.2.1-arm64-arm-64bit-Mach-O (arm64)
- Variant `base`: commit `8ba7067a95e365f8b99bf0ba95dea3d2537b55e1`, devices simlock-3e6d0f1f-130a-4ecc-86eb-ed6b104210cf (iOS 26.5)

## Variant `base`

30 repetitions, 30 passed, 0 kept partial.

### Step duration (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| scroll-0.05 · 00:tap | 30 | 0.712 | 0.754 | 0.507 | 0.962 | 0.683–0.734 |
| scroll-0.05 · 01:wait | 30 | 0.273 | 0.298 | 0.141 | 0.338 | 0.257–0.283 |
| scroll-0.05 · 02:scroll | 30 | 9.371 | 9.672 | 7.304 | 11.085 | 8.811–9.529 |

### Driver call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| scroll-0.05 · 00:tap capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.05 · 00:tap drain_interruptions | 30 | 0.002 | 0.004 | 0.001 | 0.010 | 0.002–0.003 |
| scroll-0.05 · 00:tap notification_banner_frame | 30 | 0.074 | 0.085 | 0.037 | 0.112 | 0.072–0.077 |
| scroll-0.05 · 00:tap query | 30 | 0.102 | 0.110 | 0.048 | 0.128 | 0.095–0.105 |
| scroll-0.05 · 00:tap screenshot | 30 | 0.294 | 0.326 | 0.179 | 0.397 | 0.271–0.303 |
| scroll-0.05 · 00:tap tap | 30 | 0.572 | 0.610 | 0.421 | 0.780 | 0.552–0.592 |
| scroll-0.05 · 01:wait capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.05 · 01:wait drain_interruptions | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.05 · 01:wait screenshot | 30 | 0.275 | 0.302 | 0.147 | 0.345 | 0.258–0.289 |
| scroll-0.05 · 02:scroll capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.05 · 02:scroll drain_interruptions | 30 | 0.001 | 0.001 | 0.000 | 0.005 | 0.001–0.001 |
| scroll-0.05 · 02:scroll notification_banner_frame | 30 | 0.069 | 0.077 | 0.032 | 0.080 | 0.061–0.071 |
| scroll-0.05 · 02:scroll query | 30 | 0.118 | 0.129 | 0.058 | 0.143 | 0.104–0.121 |
| scroll-0.05 · 02:scroll screenshot | 30 | 0.285 | 0.316 | 0.173 | 0.334 | 0.262–0.291 |
| scroll-0.05 · 02:scroll scroll | 30 | 7.769 | 7.958 | 6.398 | 9.038 | 7.491–7.874 |

### Round trips per driver call

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| scroll-0.05 · 00:tap capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.05 · 00:tap drain_interruptions | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.05 · 00:tap notification_banner_frame | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.05 · 00:tap query | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.05 · 00:tap screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| scroll-0.05 · 00:tap tap | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| scroll-0.05 · 01:wait capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.05 · 01:wait drain_interruptions | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.05 · 01:wait screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| scroll-0.05 · 02:scroll capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.05 · 02:scroll drain_interruptions | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.05 · 02:scroll notification_banner_frame | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.05 · 02:scroll query | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.05 · 02:scroll screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| scroll-0.05 · 02:scroll scroll | 30 | 9.000 | 9.000 | 9.000 | 9.000 | 9.000–9.000 |

### Transport round trip (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| scroll-0.05 · 00:tap GET /elements | 30 | 0.163 | 0.178 | 0.078 | 0.223 | 0.151–0.170 |
| scroll-0.05 · 00:tap GET /screenshot | 30 | 0.293 | 0.326 | 0.178 | 0.397 | 0.270–0.302 |
| scroll-0.05 · 00:tap POST /interruptionPolicy/drain | 30 | 0.002 | 0.004 | 0.001 | 0.010 | 0.002–0.003 |
| scroll-0.05 · 00:tap POST /notificationBanner/query | 30 | 0.074 | 0.085 | 0.037 | 0.112 | 0.072–0.077 |
| scroll-0.05 · 00:tap POST /tap | 30 | 0.506 | 0.539 | 0.389 | 0.691 | 0.494–0.524 |
| scroll-0.05 · 01:wait GET /elements?resolveAlerts=true | 30 | 0.129 | 0.143 | 0.063 | 0.170 | 0.123–0.133 |
| scroll-0.05 · 01:wait GET /screenshot | 30 | 0.274 | 0.301 | 0.143 | 0.344 | 0.257–0.289 |
| scroll-0.05 · 02:scroll GET /elements | 30 | 0.115 | 0.126 | 0.057 | 0.140 | 0.102–0.118 |
| scroll-0.05 · 02:scroll GET /elements?resolveAlerts=true | 30 | 1.400 | 1.536 | 0.807 | 1.840 | 1.158–1.479 |
| scroll-0.05 · 02:scroll GET /screen | 30 | 0.002 | 0.003 | 0.001 | 0.006 | 0.002–0.002 |
| scroll-0.05 · 02:scroll GET /screenshot | 30 | 0.285 | 0.315 | 0.167 | 0.333 | 0.261–0.291 |
| scroll-0.05 · 02:scroll POST /interruptionPolicy/drain | 30 | 0.001 | 0.001 | 0.000 | 0.005 | 0.000–0.001 |
| scroll-0.05 · 02:scroll POST /notificationBanner/query | 30 | 0.068 | 0.077 | 0.032 | 0.080 | 0.061–0.071 |
| scroll-0.05 · 02:scroll POST /scroll | 30 | 7.769 | 7.958 | 6.397 | 9.037 | 7.491–7.873 |

