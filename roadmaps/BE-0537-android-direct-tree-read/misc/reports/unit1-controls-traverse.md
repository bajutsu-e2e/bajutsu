# Step latency benchmark

- Scenario: `demos/showcase/scenarios/controls.yaml` (sha256 `8dda3310c1f9`)
- Host: macOS-27.2.1-arm64-arm-64bit-Mach-O (arm64)
- Variant `traverse`: commit `2f705b29c2457da0b8d8c003ea3b104fc3dc6968`, devices sdk_gphone64_arm64 (Android 14)

## Variant `traverse`

3 repetitions, 3 passed, 0 kept partial.

### Step duration (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap | 3 | 1.438 | 2.351 | 1.423 | 2.579 | 1.423–2.579 |
| segmented control mirrors the selected choice · 01:wait | 3 | 0.320 | 0.927 | 0.318 | 1.079 | 0.318–1.079 |
| segmented control mirrors the selected choice · 02:scroll | 3 | 5.352 | 5.920 | 5.251 | 6.062 | 5.251–6.062 |
| segmented control mirrors the selected choice · 03:wait | 3 | 2.250 | 2.337 | 0.612 | 2.359 | 0.612–2.359 |
| segmented control mirrors the selected choice · 04:assert_ | 3 | 4.372 | 4.487 | 0.982 | 4.516 | 0.982–4.516 |
| segmented control mirrors the selected choice · 05:tap | 3 | 3.748 | 3.752 | 3.302 | 3.753 | 3.302–3.753 |
| segmented control mirrors the selected choice · 06:assert_ | 3 | 0.517 | 0.691 | 0.267 | 0.735 | 0.267–0.735 |
| segmented control mirrors the selected choice · 07:tap | 3 | 1.822 | 2.413 | 1.246 | 2.561 | 1.246–2.561 |

### Driver call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap notification_banner_frame | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap query | 3 | 0.163 | 0.172 | 0.087 | 0.174 | 0.087–0.174 |
| segmented control mirrors the selected choice · 00:tap screenshot | 3 | 0.190 | 0.222 | 0.144 | 0.229 | 0.144–0.229 |
| segmented control mirrors the selected choice · 00:tap tap | 3 | 1.145 | 1.968 | 1.130 | 2.174 | 1.130–2.174 |
| segmented control mirrors the selected choice · 01:wait capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 01:wait notification_banner_frame | 1 | 0.268 | 0.268 | 0.268 | 0.268 | 0.268–0.268 |
| segmented control mirrors the selected choice · 01:wait query | 3 | 0.140 | 0.414 | 0.115 | 0.482 | 0.115–0.482 |
| segmented control mirrors the selected choice · 01:wait screenshot | 3 | 0.202 | 0.517 | 0.179 | 0.596 | 0.179–0.596 |
| segmented control mirrors the selected choice · 02:scroll capabilities | 3 | 0.000 | 0.001 | 0.000 | 0.001 | 0.000–0.001 |
| segmented control mirrors the selected choice · 02:scroll notification_banner_frame | 3 | 2.153 | 2.194 | 2.026 | 2.204 | 2.026–2.204 |
| segmented control mirrors the selected choice · 02:scroll query | 3 | 4.523 | 4.604 | 3.285 | 4.624 | 3.285–4.624 |
| segmented control mirrors the selected choice · 02:scroll screenshot | 3 | 0.187 | 0.250 | 0.154 | 0.266 | 0.154–0.266 |
| segmented control mirrors the selected choice · 02:scroll scroll | 3 | 2.665 | 2.740 | 2.654 | 2.759 | 2.654–2.759 |
| segmented control mirrors the selected choice · 03:wait capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 3 | 2.097 | 5.739 | 0.208 | 6.650 | 0.208–6.650 |
| segmented control mirrors the selected choice · 03:wait query | 3 | 2.136 | 2.165 | 0.238 | 2.172 | 0.238–2.172 |
| segmented control mirrors the selected choice · 03:wait screenshot | 3 | 0.186 | 0.336 | 0.114 | 0.373 | 0.114–0.373 |
| segmented control mirrors the selected choice · 04:assert_ capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 3 | 2.135 | 2.142 | 0.304 | 2.144 | 0.304–2.144 |
| segmented control mirrors the selected choice · 04:assert_ query | 3 | 4.255 | 4.259 | 0.648 | 4.261 | 0.648–4.261 |
| segmented control mirrors the selected choice · 04:assert_ screenshot | 3 | 0.254 | 0.317 | 0.116 | 0.332 | 0.116–0.332 |
| segmented control mirrors the selected choice · 05:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap notification_banner_frame | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap query | 3 | 2.148 | 2.303 | 0.500 | 2.341 | 0.500–2.341 |
| segmented control mirrors the selected choice · 05:tap screenshot | 3 | 0.162 | 0.368 | 0.108 | 0.419 | 0.108–0.419 |
| segmented control mirrors the selected choice · 05:tap tap | 3 | 1.437 | 2.193 | 1.303 | 2.382 | 1.303–2.382 |
| segmented control mirrors the selected choice · 06:assert_ capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 06:assert_ notification_banner_frame | 1 | 0.206 | 0.206 | 0.206 | 0.206 | 0.206–0.206 |
| segmented control mirrors the selected choice · 06:assert_ query | 3 | 0.273 | 0.361 | 0.146 | 0.383 | 0.146–0.383 |
| segmented control mirrors the selected choice · 06:assert_ screenshot | 3 | 0.243 | 0.330 | 0.120 | 0.351 | 0.120–0.351 |
| segmented control mirrors the selected choice · 07:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap notification_banner_frame | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap query | 3 | 0.107 | 0.213 | 0.066 | 0.240 | 0.066–0.240 |
| segmented control mirrors the selected choice · 07:tap screenshot | 3 | 0.195 | 0.279 | 0.113 | 0.300 | 0.113–0.300 |
| segmented control mirrors the selected choice · 07:tap tap | 3 | 1.519 | 1.921 | 1.067 | 2.021 | 1.067–2.021 |

### Round trips per driver call

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap notification_banner_frame | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap query | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 00:tap screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap tap | 3 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| segmented control mirrors the selected choice · 01:wait capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 01:wait notification_banner_frame | 1 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 01:wait query | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 01:wait screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll notification_banner_frame | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 02:scroll query | 3 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| segmented control mirrors the selected choice · 02:scroll screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll scroll | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 3 | 1.000 | 1.800 | 1.000 | 2.000 | 1.000–2.000 |
| segmented control mirrors the selected choice · 03:wait query | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 04:assert_ query | 3 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| segmented control mirrors the selected choice · 04:assert_ screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap notification_banner_frame | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap query | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 05:tap screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap tap | 3 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| segmented control mirrors the selected choice · 06:assert_ capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 06:assert_ notification_banner_frame | 1 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 06:assert_ query | 3 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| segmented control mirrors the selected choice · 06:assert_ screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap notification_banner_frame | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap query | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 07:tap screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap tap | 3 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |

### Transport round trip (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap act | 3 | 0.908 | 1.526 | 0.867 | 1.680 | 0.867–1.680 |
| segmented control mirrors the selected choice · 00:tap fetch_clock | 3 | 0.001 | 0.002 | 0.001 | 0.002 | 0.001–0.002 |
| segmented control mirrors the selected choice · 00:tap fetch_hierarchy | 3 | 0.320 | 0.514 | 0.222 | 0.562 | 0.222–0.562 |
| segmented control mirrors the selected choice · 01:wait fetch_hierarchy | 3 | 0.140 | 0.628 | 0.115 | 0.750 | 0.115–0.750 |
| segmented control mirrors the selected choice · 02:scroll fetch_clock | 3 | 0.002 | 0.002 | 0.001 | 0.002 | 0.001–0.002 |
| segmented control mirrors the selected choice · 02:scroll fetch_hierarchy | 3 | 6.675 | 6.796 | 5.309 | 6.826 | 5.309–6.826 |
| segmented control mirrors the selected choice · 03:wait fetch_hierarchy | 3 | 4.232 | 7.903 | 0.445 | 8.821 | 0.445–8.821 |
| segmented control mirrors the selected choice · 04:assert_ fetch_hierarchy | 3 | 6.395 | 6.397 | 0.951 | 6.398 | 0.951–6.398 |
| segmented control mirrors the selected choice · 05:tap act | 3 | 1.058 | 1.475 | 0.897 | 1.580 | 0.897–1.580 |
| segmented control mirrors the selected choice · 05:tap fetch_clock | 3 | 0.001 | 0.003 | 0.001 | 0.004 | 0.001–0.004 |
| segmented control mirrors the selected choice · 05:tap fetch_hierarchy | 3 | 2.419 | 2.596 | 1.191 | 2.640 | 1.191–2.640 |
| segmented control mirrors the selected choice · 06:assert_ fetch_hierarchy | 3 | 0.272 | 0.525 | 0.146 | 0.588 | 0.146–0.588 |
| segmented control mirrors the selected choice · 07:tap act | 3 | 1.186 | 1.474 | 0.836 | 1.546 | 0.836–1.546 |
| segmented control mirrors the selected choice · 07:tap fetch_clock | 3 | 0.001 | 0.003 | 0.001 | 0.003 | 0.001–0.003 |
| segmented control mirrors the selected choice · 07:tap fetch_hierarchy | 3 | 0.333 | 0.551 | 0.195 | 0.605 | 0.195–0.605 |

### Subprocess call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap screenshot_in_background | 3 | 0.235 | 0.599 | 0.224 | 0.690 | 0.224–0.690 |
| segmented control mirrors the selected choice · 01:wait screenshot_in_background | 3 | 0.196 | 0.247 | 0.149 | 0.260 | 0.149–0.260 |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell input swipe 540 1444 540 4 2618 | 3 | 2.663 | 2.738 | 2.652 | 2.756 | 2.652–2.756 |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell wm size | 3 | 0.041 | 0.041 | 0.026 | 0.041 | 0.026–0.041 |
| segmented control mirrors the selected choice · 02:scroll screenshot_in_background | 3 | 0.315 | 0.317 | 0.138 | 0.317 | 0.138–0.317 |
| segmented control mirrors the selected choice · 03:wait screenshot_in_background | 3 | 0.270 | 0.294 | 0.118 | 0.301 | 0.118–0.301 |
| segmented control mirrors the selected choice · 04:assert_ screenshot_in_background | 3 | 0.132 | 0.391 | 0.111 | 0.455 | 0.111–0.455 |
| segmented control mirrors the selected choice · 05:tap screenshot_in_background | 3 | 0.298 | 0.550 | 0.137 | 0.614 | 0.137–0.614 |
| segmented control mirrors the selected choice · 06:assert_ screenshot_in_background | 3 | 0.194 | 0.266 | 0.109 | 0.285 | 0.109–0.285 |
| segmented control mirrors the selected choice · 07:tap screenshot_in_background | 3 | 0.296 | 0.419 | 0.141 | 0.450 | 0.141–0.450 |

