# Step latency benchmark

- Scenario: `roadmaps/BE-0538-step-latency-benchmark/misc/scroll-0.6.yaml` (sha256 `1073fe58b3c0`)
- Host: macOS-27.2.1-arm64-arm-64bit-Mach-O (arm64)
- Variant `base`: commit `8ba7067a95e365f8b99bf0ba95dea3d2537b55e1`, devices simlock-3e6d0f1f-130a-4ecc-86eb-ed6b104210cf (iOS 26.5)

## Variant `base`

30 repetitions, 30 passed, 0 kept partial.

### Step duration (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| scroll-0.6 · 00:tap | 30 | 0.813 | 0.935 | 0.723 | 1.117 | 0.797–0.826 |
| scroll-0.6 · 01:wait | 30 | 0.328 | 0.347 | 0.280 | 0.420 | 0.321–0.335 |
| scroll-0.6 · 02:scroll | 30 | 4.053 | 4.109 | 3.965 | 4.320 | 4.039–4.073 |

### Driver call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| scroll-0.6 · 00:tap capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.6 · 00:tap drain_interruptions | 30 | 0.003 | 0.004 | 0.002 | 0.008 | 0.003–0.003 |
| scroll-0.6 · 00:tap notification_banner_frame | 30 | 0.094 | 0.110 | 0.084 | 0.154 | 0.089–0.095 |
| scroll-0.6 · 00:tap query | 30 | 0.122 | 0.127 | 0.102 | 0.174 | 0.120–0.123 |
| scroll-0.6 · 00:tap screenshot | 30 | 0.362 | 0.393 | 0.323 | 0.458 | 0.350–0.372 |
| scroll-0.6 · 00:tap tap | 30 | 0.641 | 0.732 | 0.582 | 0.901 | 0.634–0.648 |
| scroll-0.6 · 01:wait capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.6 · 01:wait drain_interruptions | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.6 · 01:wait screenshot | 30 | 0.336 | 0.355 | 0.288 | 0.416 | 0.328–0.342 |
| scroll-0.6 · 02:scroll capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.6 · 02:scroll drain_interruptions | 30 | 0.001 | 0.002 | 0.001 | 0.011 | 0.001–0.001 |
| scroll-0.6 · 02:scroll notification_banner_frame | 30 | 0.085 | 0.100 | 0.070 | 0.118 | 0.082–0.090 |
| scroll-0.6 · 02:scroll query | 30 | 0.130 | 0.140 | 0.118 | 0.181 | 0.127–0.132 |
| scroll-0.6 · 02:scroll screenshot | 30 | 0.351 | 0.394 | 0.314 | 0.434 | 0.339–0.359 |
| scroll-0.6 · 02:scroll scroll | 30 | 3.578 | 3.604 | 3.534 | 3.701 | 3.565–3.582 |

### Round trips per driver call

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| scroll-0.6 · 00:tap capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.6 · 00:tap drain_interruptions | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.6 · 00:tap notification_banner_frame | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.6 · 00:tap query | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.6 · 00:tap screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| scroll-0.6 · 00:tap tap | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| scroll-0.6 · 01:wait capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.6 · 01:wait drain_interruptions | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.6 · 01:wait screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| scroll-0.6 · 02:scroll capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| scroll-0.6 · 02:scroll drain_interruptions | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.6 · 02:scroll notification_banner_frame | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.6 · 02:scroll query | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| scroll-0.6 · 02:scroll screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| scroll-0.6 · 02:scroll scroll | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |

### Transport round trip (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| scroll-0.6 · 00:tap GET /elements | 30 | 0.198 | 0.213 | 0.169 | 0.294 | 0.194–0.203 |
| scroll-0.6 · 00:tap GET /screenshot | 30 | 0.360 | 0.392 | 0.321 | 0.457 | 0.349–0.371 |
| scroll-0.6 · 00:tap POST /interruptionPolicy/drain | 30 | 0.003 | 0.004 | 0.002 | 0.008 | 0.003–0.003 |
| scroll-0.6 · 00:tap POST /notificationBanner/query | 30 | 0.094 | 0.110 | 0.084 | 0.153 | 0.089–0.095 |
| scroll-0.6 · 00:tap POST /tap | 30 | 0.560 | 0.638 | 0.512 | 0.776 | 0.556–0.567 |
| scroll-0.6 · 01:wait GET /elements?resolveAlerts=true | 30 | 0.157 | 0.172 | 0.136 | 0.211 | 0.151–0.160 |
| scroll-0.6 · 01:wait GET /screenshot | 30 | 0.335 | 0.355 | 0.287 | 0.415 | 0.328–0.341 |
| scroll-0.6 · 02:scroll GET /elements | 30 | 0.127 | 0.136 | 0.115 | 0.178 | 0.124–0.129 |
| scroll-0.6 · 02:scroll GET /elements?resolveAlerts=true | 30 | 0.299 | 0.323 | 0.265 | 0.391 | 0.291–0.302 |
| scroll-0.6 · 02:scroll GET /screen | 30 | 0.003 | 0.005 | 0.002 | 0.011 | 0.003–0.003 |
| scroll-0.6 · 02:scroll GET /screenshot | 30 | 0.350 | 0.393 | 0.313 | 0.433 | 0.338–0.358 |
| scroll-0.6 · 02:scroll POST /interruptionPolicy/drain | 30 | 0.001 | 0.002 | 0.001 | 0.011 | 0.001–0.001 |
| scroll-0.6 · 02:scroll POST /notificationBanner/query | 30 | 0.085 | 0.100 | 0.070 | 0.118 | 0.082–0.090 |
| scroll-0.6 · 02:scroll POST /scroll | 30 | 3.578 | 3.604 | 3.534 | 3.701 | 3.565–3.582 |

