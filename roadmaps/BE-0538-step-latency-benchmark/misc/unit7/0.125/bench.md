# Step latency benchmark

- Scenario: `roadmaps/BE-0538-step-latency-benchmark/misc/scroll-0.125.yaml` (sha256 `7aa6f520da6c`)
- Host: macOS-27.2.1-arm64-arm-64bit-Mach-O (arm64)
- Variant `base`: commit `8ba7067a95e365f8b99bf0ba95dea3d2537b55e1`, devices simlock-3e6d0f1f-130a-4ecc-86eb-ed6b104210cf (iOS 26.5)

## Variant `base`

30 repetitions, 30 passed, 0 kept partial.

### Step duration (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| scroll-0.125 · 00:tap | 30 | 0.730 | 0.768 | 0.518 | 0.802 | 0.647–0.748 |
| scroll-0.125 · 01:wait | 30 | 0.265 | 0.302 | 0.138 | 0.312 | 0.245–0.287 |
| scroll-0.125 · 02:scroll | 30 | 5.594 | 5.736 | 4.615 | 5.869 | 5.289–5.670 |

### Driver call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| scroll-0.125 · 00:tap capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.125 · 00:tap drain_interruptions | 30 | 0.003 | 0.003 | 0.001 | 0.004 | 0.002–0.003 |
| scroll-0.125 · 00:tap notification_banner_frame | 30 | 0.076 | 0.088 | 0.036 | 0.112 | 0.067–0.082 |
| scroll-0.125 · 00:tap query | 30 | 0.098 | 0.111 | 0.050 | 0.115 | 0.089–0.105 |
| scroll-0.125 · 00:tap screenshot | 30 | 0.300 | 0.329 | 0.186 | 0.347 | 0.251–0.319 |
| scroll-0.125 · 00:tap tap | 30 | 0.588 | 0.616 | 0.414 | 0.638 | 0.536–0.598 |
| scroll-0.125 · 01:wait capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.125 · 01:wait drain_interruptions | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.125 · 01:wait screenshot | 30 | 0.265 | 0.306 | 0.151 | 0.312 | 0.244–0.296 |
| scroll-0.125 · 02:scroll capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.125 · 02:scroll drain_interruptions | 30 | 0.001 | 0.001 | 0.000 | 0.001 | 0.001–0.001 |
| scroll-0.125 · 02:scroll notification_banner_frame | 30 | 0.071 | 0.078 | 0.033 | 0.079 | 0.062–0.075 |
| scroll-0.125 · 02:scroll query | 30 | 0.108 | 0.124 | 0.052 | 0.126 | 0.097–0.117 |
| scroll-0.125 · 02:scroll screenshot | 30 | 0.279 | 0.316 | 0.154 | 0.323 | 0.245–0.304 |
| scroll-0.125 · 02:scroll scroll | 30 | 4.714 | 4.807 | 4.076 | 4.849 | 4.557–4.766 |

### Round trips per driver call

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| scroll-0.125 · 00:tap capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.125 · 00:tap drain_interruptions | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.125 · 00:tap notification_banner_frame | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.125 · 00:tap query | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.125 · 00:tap screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| scroll-0.125 · 00:tap tap | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| scroll-0.125 · 01:wait capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.125 · 01:wait drain_interruptions | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.125 · 01:wait screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| scroll-0.125 · 02:scroll capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.125 · 02:scroll drain_interruptions | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.125 · 02:scroll notification_banner_frame | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.125 · 02:scroll query | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.125 · 02:scroll screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| scroll-0.125 · 02:scroll scroll | 30 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |

### Transport round trip (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| scroll-0.125 · 00:tap GET /elements | 30 | 0.163 | 0.182 | 0.079 | 0.193 | 0.144–0.175 |
| scroll-0.125 · 00:tap GET /screenshot | 30 | 0.300 | 0.328 | 0.185 | 0.346 | 0.250–0.318 |
| scroll-0.125 · 00:tap POST /interruptionPolicy/drain | 30 | 0.002 | 0.003 | 0.001 | 0.004 | 0.002–0.003 |
| scroll-0.125 · 00:tap POST /notificationBanner/query | 30 | 0.076 | 0.088 | 0.036 | 0.112 | 0.067–0.082 |
| scroll-0.125 · 00:tap POST /tap | 30 | 0.520 | 0.544 | 0.382 | 0.556 | 0.479–0.527 |
| scroll-0.125 · 01:wait GET /elements?resolveAlerts=true | 30 | 0.127 | 0.145 | 0.063 | 0.149 | 0.121–0.135 |
| scroll-0.125 · 01:wait GET /screenshot | 30 | 0.264 | 0.305 | 0.150 | 0.311 | 0.244–0.296 |
| scroll-0.125 · 02:scroll GET /elements | 30 | 0.106 | 0.119 | 0.050 | 0.123 | 0.095–0.115 |
| scroll-0.125 · 02:scroll GET /elements?resolveAlerts=true | 30 | 0.704 | 0.759 | 0.417 | 0.864 | 0.611–0.736 |
| scroll-0.125 · 02:scroll GET /screen | 30 | 0.002 | 0.003 | 0.001 | 0.003 | 0.002–0.003 |
| scroll-0.125 · 02:scroll GET /screenshot | 30 | 0.278 | 0.315 | 0.147 | 0.322 | 0.245–0.303 |
| scroll-0.125 · 02:scroll POST /interruptionPolicy/drain | 30 | 0.001 | 0.001 | 0.000 | 0.001 | 0.001–0.001 |
| scroll-0.125 · 02:scroll POST /notificationBanner/query | 30 | 0.071 | 0.078 | 0.033 | 0.079 | 0.062–0.075 |
| scroll-0.125 · 02:scroll POST /scroll | 30 | 4.714 | 4.807 | 4.076 | 4.849 | 4.556–4.766 |

