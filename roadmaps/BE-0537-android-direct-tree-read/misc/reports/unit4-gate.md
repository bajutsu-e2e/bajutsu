# Step latency benchmark

- Scenario: `demos/showcase/scenarios/controls.yaml` (sha256 `8dda3310c1f9`)
- Host: macOS-27.2.1-arm64-arm-64bit-Mach-O (arm64)
- Variant `dump`: commit `2f705b29c2457da0b8d8c003ea3b104fc3dc6968`, devices sdk_gphone64_arm64 (Android 14)
- Variant `traverse`: commit `2f705b29c2457da0b8d8c003ea3b104fc3dc6968`, devices sdk_gphone64_arm64 (Android 14)

## Variant `dump`

10 repetitions, 10 passed, 0 kept partial.

### Step duration (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap | 10 | 1.937 | 4.971 | 1.301 | 13.868 | 1.365–2.971 |
| segmented control mirrors the selected choice · 01:wait | 10 | 0.420 | 0.688 | 0.257 | 0.956 | 0.303–0.621 |
| segmented control mirrors the selected choice · 02:scroll | 10 | 5.530 | 8.848 | 3.639 | 21.315 | 5.265–6.606 |
| segmented control mirrors the selected choice · 03:wait | 10 | 2.239 | 7.664 | 0.311 | 26.165 | 2.042–3.929 |
| segmented control mirrors the selected choice · 04:assert_ | 10 | 4.332 | 4.746 | 0.419 | 5.030 | 2.788–4.624 |
| segmented control mirrors the selected choice · 05:tap | 10 | 3.383 | 7.016 | 1.561 | 11.205 | 2.949–5.064 |
| segmented control mirrors the selected choice · 06:assert_ | 10 | 0.353 | 0.824 | 0.235 | 0.830 | 0.252–0.718 |
| segmented control mirrors the selected choice · 07:tap | 10 | 1.637 | 2.390 | 1.228 | 4.782 | 1.265–2.059 |

### Driver call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap notification_banner_frame | 10 | 0.000 | 0.036 | 0.000 | 0.357 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap query | 10 | 0.120 | 0.408 | 0.069 | 1.733 | 0.076–0.258 |
| segmented control mirrors the selected choice · 00:tap screenshot | 10 | 0.247 | 0.611 | 0.138 | 1.353 | 0.160–0.405 |
| segmented control mirrors the selected choice · 00:tap tap | 10 | 1.568 | 4.012 | 1.089 | 11.392 | 1.128–2.393 |
| segmented control mirrors the selected choice · 01:wait capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 01:wait notification_banner_frame | 3 | 0.217 | 0.240 | 0.185 | 0.246 | 0.185–0.246 |
| segmented control mirrors the selected choice · 01:wait query | 10 | 0.180 | 0.271 | 0.070 | 0.377 | 0.107–0.247 |
| segmented control mirrors the selected choice · 01:wait screenshot | 10 | 0.239 | 0.429 | 0.166 | 0.708 | 0.190–0.388 |
| segmented control mirrors the selected choice · 02:scroll capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll notification_banner_frame | 10 | 2.135 | 3.053 | 0.138 | 10.971 | 1.243–2.167 |
| segmented control mirrors the selected choice · 02:scroll query | 10 | 4.710 | 16.868 | 0.859 | 17.748 | 4.495–10.816 |
| segmented control mirrors the selected choice · 02:scroll screenshot | 10 | 0.212 | 0.333 | 0.109 | 0.425 | 0.170–0.295 |
| segmented control mirrors the selected choice · 02:scroll scroll | 10 | 2.676 | 2.846 | 2.654 | 3.444 | 2.663–2.766 |
| segmented control mirrors the selected choice · 03:wait capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 9 | 2.103 | 2.225 | 0.306 | 2.372 | 0.599–2.188 |
| segmented control mirrors the selected choice · 03:wait query | 10 | 2.119 | 6.638 | 0.112 | 25.533 | 1.688–3.332 |
| segmented control mirrors the selected choice · 03:wait screenshot | 10 | 0.160 | 0.675 | 0.105 | 1.070 | 0.114–0.586 |
| segmented control mirrors the selected choice · 04:assert_ capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 10 | 2.105 | 2.264 | 0.109 | 3.234 | 0.950–2.156 |
| segmented control mirrors the selected choice · 04:assert_ query | 10 | 4.223 | 4.435 | 0.219 | 4.927 | 2.517–4.336 |
| segmented control mirrors the selected choice · 04:assert_ screenshot | 10 | 0.155 | 0.374 | 0.102 | 0.437 | 0.104–0.333 |
| segmented control mirrors the selected choice · 05:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap notification_banner_frame | 10 | 0.000 | 0.102 | 0.000 | 1.019 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap query | 10 | 1.875 | 2.311 | 0.097 | 2.458 | 0.940–2.192 |
| segmented control mirrors the selected choice · 05:tap screenshot | 10 | 0.184 | 1.106 | 0.103 | 2.187 | 0.107–0.595 |
| segmented control mirrors the selected choice · 05:tap tap | 10 | 1.277 | 2.990 | 1.089 | 9.040 | 1.115–2.024 |
| segmented control mirrors the selected choice · 06:assert_ capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 06:assert_ notification_banner_frame | 2 | 0.193 | 0.203 | 0.181 | 0.205 | 0.181–0.205 |
| segmented control mirrors the selected choice · 06:assert_ query | 10 | 0.180 | 0.374 | 0.110 | 0.441 | 0.122–0.362 |
| segmented control mirrors the selected choice · 06:assert_ screenshot | 10 | 0.172 | 0.392 | 0.118 | 0.488 | 0.129–0.342 |
| segmented control mirrors the selected choice · 07:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap notification_banner_frame | 10 | 0.000 | 0.280 | 0.000 | 2.805 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap query | 10 | 0.104 | 0.720 | 0.052 | 1.280 | 0.058–0.389 |
| segmented control mirrors the selected choice · 07:tap screenshot | 10 | 0.148 | 0.297 | 0.099 | 0.656 | 0.110–0.244 |
| segmented control mirrors the selected choice · 07:tap tap | 10 | 1.218 | 1.935 | 1.067 | 3.833 | 1.098–1.698 |

### Round trips per driver call

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap notification_banner_frame | 10 | 0.000 | 0.100 | 0.000 | 1.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap query | 10 | 1.000 | 1.100 | 1.000 | 2.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 00:tap screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap tap | 10 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| segmented control mirrors the selected choice · 01:wait capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 01:wait notification_banner_frame | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 01:wait query | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 01:wait screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll notification_banner_frame | 10 | 1.000 | 1.200 | 1.000 | 3.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 02:scroll query | 10 | 4.000 | 4.200 | 4.000 | 6.000 | 4.000–4.000 |
| segmented control mirrors the selected choice · 02:scroll screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll scroll | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 9 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait query | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 04:assert_ query | 10 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| segmented control mirrors the selected choice · 04:assert_ screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap notification_banner_frame | 10 | 0.000 | 0.100 | 0.000 | 1.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap query | 10 | 1.000 | 1.100 | 1.000 | 2.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 05:tap screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap tap | 10 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| segmented control mirrors the selected choice · 06:assert_ capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 06:assert_ notification_banner_frame | 2 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 06:assert_ query | 10 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| segmented control mirrors the selected choice · 06:assert_ screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap notification_banner_frame | 10 | 0.000 | 0.100 | 0.000 | 1.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap query | 10 | 1.000 | 1.100 | 1.000 | 2.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 07:tap screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap tap | 10 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |

### Transport round trip (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap act | 10 | 1.249 | 2.881 | 0.836 | 7.877 | 0.876–1.814 |
| segmented control mirrors the selected choice · 00:tap fetch_clock | 10 | 0.001 | 0.004 | 0.001 | 0.015 | 0.001–0.002 |
| segmented control mirrors the selected choice · 00:tap fetch_hierarchy | 10 | 0.334 | 1.467 | 0.190 | 5.483 | 0.220–0.727 |
| segmented control mirrors the selected choice · 01:wait fetch_hierarchy | 10 | 0.180 | 0.449 | 0.070 | 0.492 | 0.107–0.427 |
| segmented control mirrors the selected choice · 02:scroll fetch_clock | 10 | 0.002 | 0.005 | 0.001 | 0.009 | 0.001–0.003 |
| segmented control mirrors the selected choice · 02:scroll fetch_hierarchy | 10 | 6.835 | 19.061 | 0.994 | 27.738 | 6.628–12.619 |
| segmented control mirrors the selected choice · 03:wait fetch_hierarchy | 10 | 4.225 | 8.802 | 0.112 | 25.838 | 3.038–5.573 |
| segmented control mirrors the selected choice · 04:assert_ fetch_hierarchy | 10 | 6.342 | 6.698 | 0.326 | 8.160 | 3.673–6.491 |
| segmented control mirrors the selected choice · 05:tap act | 10 | 0.958 | 2.027 | 0.867 | 4.850 | 0.876–1.501 |
| segmented control mirrors the selected choice · 05:tap fetch_clock | 10 | 0.001 | 0.007 | 0.001 | 0.053 | 0.001–0.001 |
| segmented control mirrors the selected choice · 05:tap fetch_hierarchy | 10 | 2.225 | 3.215 | 0.294 | 6.674 | 1.372–2.546 |
| segmented control mirrors the selected choice · 06:assert_ fetch_hierarchy | 10 | 0.179 | 0.552 | 0.110 | 0.621 | 0.120–0.453 |
| segmented control mirrors the selected choice · 07:tap act | 10 | 0.959 | 1.517 | 0.855 | 2.794 | 0.873–1.245 |
| segmented control mirrors the selected choice · 07:tap fetch_clock | 10 | 0.001 | 0.002 | 0.001 | 0.002 | 0.001–0.002 |
| segmented control mirrors the selected choice · 07:tap fetch_hierarchy | 10 | 0.308 | 1.220 | 0.153 | 5.015 | 0.176–0.594 |

### Subprocess call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap screenshot_in_background | 10 | 0.279 | 0.635 | 0.177 | 1.056 | 0.203–0.486 |
| segmented control mirrors the selected choice · 01:wait screenshot_in_background | 10 | 0.222 | 0.334 | 0.120 | 0.349 | 0.152–0.289 |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell input swipe 540 1444 540 4 2618 | 10 | 2.674 | 2.843 | 2.653 | 3.435 | 2.661–2.764 |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell wm size | 10 | 0.041 | 0.146 | 0.034 | 0.535 | 0.039–0.078 |
| segmented control mirrors the selected choice · 02:scroll screenshot_in_background | 10 | 0.186 | 1.233 | 0.118 | 4.506 | 0.131–0.547 |
| segmented control mirrors the selected choice · 03:wait screenshot_in_background | 10 | 0.157 | 0.530 | 0.104 | 1.161 | 0.105–0.327 |
| segmented control mirrors the selected choice · 04:assert_ screenshot_in_background | 10 | 0.204 | 1.257 | 0.102 | 1.391 | 0.111–0.736 |
| segmented control mirrors the selected choice · 05:tap screenshot_in_background | 10 | 0.193 | 0.442 | 0.117 | 0.455 | 0.126–0.359 |
| segmented control mirrors the selected choice · 06:assert_ screenshot_in_background | 10 | 0.159 | 0.315 | 0.099 | 0.467 | 0.115–0.267 |
| segmented control mirrors the selected choice · 07:tap screenshot_in_background | 10 | 0.186 | 0.613 | 0.128 | 0.998 | 0.132–0.391 |

## Variant `traverse`

10 repetitions, 10 passed, 0 kept partial.

### Step duration (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap | 10 | 1.340 | 3.741 | 1.159 | 4.610 | 1.248–2.512 |
| segmented control mirrors the selected choice · 01:wait | 10 | 0.292 | 0.520 | 0.233 | 1.828 | 0.252–0.368 |
| segmented control mirrors the selected choice · 02:scroll | 10 | 5.241 | 6.989 | 3.330 | 21.446 | 4.518–5.314 |
| segmented control mirrors the selected choice · 03:wait | 10 | 1.382 | 2.247 | 0.225 | 2.267 | 0.263–2.241 |
| segmented control mirrors the selected choice · 04:assert_ | 10 | 1.467 | 4.806 | 0.310 | 8.820 | 0.374–4.333 |
| segmented control mirrors the selected choice · 05:tap | 10 | 1.772 | 5.892 | 1.273 | 8.473 | 1.400–4.475 |
| segmented control mirrors the selected choice · 06:assert_ | 10 | 0.372 | 0.805 | 0.246 | 1.364 | 0.291–0.742 |
| segmented control mirrors the selected choice · 07:tap | 10 | 1.547 | 3.647 | 1.270 | 8.127 | 1.313–2.689 |

### Driver call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap notification_banner_frame | 10 | 0.000 | 0.059 | 0.000 | 0.593 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap query | 10 | 0.087 | 0.335 | 0.060 | 0.698 | 0.067–0.195 |
| segmented control mirrors the selected choice · 00:tap screenshot | 10 | 0.142 | 0.346 | 0.103 | 0.506 | 0.115–0.238 |
| segmented control mirrors the selected choice · 00:tap tap | 10 | 1.105 | 2.966 | 0.993 | 4.084 | 1.044–1.990 |
| segmented control mirrors the selected choice · 01:wait capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 01:wait notification_banner_frame | 1 | 0.368 | 0.368 | 0.368 | 0.368 | 0.368–0.368 |
| segmented control mirrors the selected choice · 01:wait query | 10 | 0.114 | 0.240 | 0.080 | 0.799 | 0.102–0.164 |
| segmented control mirrors the selected choice · 01:wait screenshot | 10 | 0.173 | 0.285 | 0.121 | 1.028 | 0.160–0.196 |
| segmented control mirrors the selected choice · 02:scroll capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll notification_banner_frame | 10 | 2.054 | 2.148 | 0.125 | 2.161 | 0.190–2.144 |
| segmented control mirrors the selected choice · 02:scroll query | 10 | 4.532 | 5.153 | 0.719 | 10.227 | 1.767–4.567 |
| segmented control mirrors the selected choice · 02:scroll screenshot | 10 | 0.160 | 0.226 | 0.110 | 0.451 | 0.130–0.186 |
| segmented control mirrors the selected choice · 02:scroll scroll | 10 | 2.666 | 3.583 | 2.656 | 11.518 | 2.662–2.684 |
| segmented control mirrors the selected choice · 03:wait capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 7 | 2.115 | 2.537 | 0.089 | 2.734 | 0.217–2.405 |
| segmented control mirrors the selected choice · 03:wait query | 10 | 1.182 | 2.127 | 0.092 | 2.143 | 0.114–2.122 |
| segmented control mirrors the selected choice · 03:wait screenshot | 10 | 0.132 | 0.232 | 0.100 | 0.286 | 0.118–0.179 |
| segmented control mirrors the selected choice · 04:assert_ capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 9 | 0.165 | 2.144 | 0.071 | 2.184 | 0.074–2.134 |
| segmented control mirrors the selected choice · 04:assert_ query | 10 | 1.303 | 4.696 | 0.151 | 8.660 | 0.221–4.221 |
| segmented control mirrors the selected choice · 04:assert_ screenshot | 10 | 0.144 | 0.224 | 0.103 | 0.284 | 0.112–0.185 |
| segmented control mirrors the selected choice · 05:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap notification_banner_frame | 10 | 0.000 | 0.300 | 0.000 | 0.509 | 0.000–0.139 |
| segmented control mirrors the selected choice · 05:tap query | 10 | 0.154 | 2.118 | 0.069 | 2.128 | 0.085–1.571 |
| segmented control mirrors the selected choice · 05:tap screenshot | 10 | 0.136 | 0.644 | 0.105 | 1.201 | 0.112–0.360 |
| segmented control mirrors the selected choice · 05:tap tap | 10 | 1.210 | 3.976 | 1.090 | 7.299 | 1.129–2.420 |
| segmented control mirrors the selected choice · 06:assert_ capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 06:assert_ notification_banner_frame | 3 | 0.278 | 0.433 | 0.177 | 0.471 | 0.177–0.471 |
| segmented control mirrors the selected choice · 06:assert_ query | 10 | 0.211 | 0.511 | 0.132 | 1.027 | 0.159–0.448 |
| segmented control mirrors the selected choice · 06:assert_ screenshot | 10 | 0.161 | 0.314 | 0.112 | 0.336 | 0.131–0.288 |
| segmented control mirrors the selected choice · 07:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap notification_banner_frame | 10 | 0.000 | 0.647 | 0.000 | 1.121 | 0.000–0.297 |
| segmented control mirrors the selected choice · 07:tap query | 10 | 0.088 | 1.907 | 0.067 | 2.387 | 0.073–0.974 |
| segmented control mirrors the selected choice · 07:tap screenshot | 10 | 0.137 | 0.345 | 0.110 | 0.806 | 0.123–0.216 |
| segmented control mirrors the selected choice · 07:tap tap | 10 | 1.319 | 3.015 | 1.088 | 6.333 | 1.106–2.429 |

### Round trips per driver call

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap notification_banner_frame | 10 | 0.000 | 0.100 | 0.000 | 1.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap query | 10 | 1.000 | 1.100 | 1.000 | 2.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 00:tap screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap tap | 10 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| segmented control mirrors the selected choice · 01:wait capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 01:wait notification_banner_frame | 1 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 01:wait query | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 01:wait screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll notification_banner_frame | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 02:scroll query | 10 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| segmented control mirrors the selected choice · 02:scroll screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll scroll | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 7 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait query | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 9 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 04:assert_ query | 10 | 2.000 | 2.100 | 2.000 | 3.000 | 2.000–2.000 |
| segmented control mirrors the selected choice · 04:assert_ screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap notification_banner_frame | 10 | 0.000 | 1.000 | 0.000 | 1.000 | 0.000–0.500 |
| segmented control mirrors the selected choice · 05:tap query | 10 | 1.000 | 2.000 | 1.000 | 2.000 | 1.000–1.500 |
| segmented control mirrors the selected choice · 05:tap screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap tap | 10 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| segmented control mirrors the selected choice · 06:assert_ capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 06:assert_ notification_banner_frame | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 06:assert_ query | 10 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| segmented control mirrors the selected choice · 06:assert_ screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap notification_banner_frame | 10 | 0.000 | 1.000 | 0.000 | 1.000 | 0.000–1.000 |
| segmented control mirrors the selected choice · 07:tap query | 10 | 1.000 | 2.000 | 1.000 | 2.000 | 1.000–2.000 |
| segmented control mirrors the selected choice · 07:tap screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap tap | 10 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |

### Transport round trip (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap act | 10 | 0.828 | 2.134 | 0.764 | 3.534 | 0.779–1.426 |
| segmented control mirrors the selected choice · 00:tap fetch_clock | 10 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| segmented control mirrors the selected choice · 00:tap fetch_hierarchy | 10 | 0.250 | 1.120 | 0.182 | 1.734 | 0.216–0.656 |
| segmented control mirrors the selected choice · 01:wait fetch_hierarchy | 10 | 0.113 | 0.276 | 0.080 | 1.166 | 0.101–0.164 |
| segmented control mirrors the selected choice · 02:scroll fetch_clock | 10 | 0.001 | 0.002 | 0.001 | 0.002 | 0.001–0.001 |
| segmented control mirrors the selected choice · 02:scroll fetch_hierarchy | 10 | 6.678 | 7.136 | 0.906 | 10.978 | 1.955–6.699 |
| segmented control mirrors the selected choice · 03:wait fetch_hierarchy | 10 | 2.354 | 4.546 | 0.100 | 4.851 | 0.180–4.373 |
| segmented control mirrors the selected choice · 04:assert_ fetch_hierarchy | 10 | 1.420 | 6.834 | 0.174 | 10.843 | 0.334–6.324 |
| segmented control mirrors the selected choice · 05:tap act | 10 | 0.926 | 2.573 | 0.842 | 5.305 | 0.881–1.614 |
| segmented control mirrors the selected choice · 05:tap fetch_clock | 10 | 0.001 | 0.005 | 0.001 | 0.032 | 0.001–0.001 |
| segmented control mirrors the selected choice · 05:tap fetch_hierarchy | 10 | 0.417 | 2.694 | 0.209 | 3.389 | 0.261–2.435 |
| segmented control mirrors the selected choice · 06:assert_ fetch_hierarchy | 10 | 0.210 | 0.807 | 0.131 | 1.496 | 0.158–0.606 |
| segmented control mirrors the selected choice · 07:tap act | 10 | 0.975 | 2.337 | 0.838 | 3.727 | 0.860–2.061 |
| segmented control mirrors the selected choice · 07:tap fetch_clock | 10 | 0.001 | 0.005 | 0.001 | 0.005 | 0.001–0.003 |
| segmented control mirrors the selected choice · 07:tap fetch_hierarchy | 10 | 0.329 | 3.233 | 0.212 | 6.002 | 0.213–1.667 |

### Subprocess call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap screenshot_in_background | 10 | 0.195 | 0.358 | 0.123 | 0.487 | 0.142–0.274 |
| segmented control mirrors the selected choice · 01:wait screenshot_in_background | 10 | 0.157 | 0.203 | 0.102 | 0.394 | 0.109–0.179 |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell input swipe 540 1444 540 4 2618 | 10 | 2.664 | 3.581 | 2.655 | 11.517 | 2.660–2.682 |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell wm size | 10 | 0.030 | 0.043 | 0.025 | 0.047 | 0.026–0.042 |
| segmented control mirrors the selected choice · 02:scroll screenshot_in_background | 10 | 0.184 | 0.455 | 0.122 | 0.509 | 0.136–0.325 |
| segmented control mirrors the selected choice · 03:wait screenshot_in_background | 10 | 0.149 | 0.229 | 0.101 | 0.261 | 0.116–0.188 |
| segmented control mirrors the selected choice · 04:assert_ screenshot_in_background | 10 | 0.140 | 0.986 | 0.110 | 3.039 | 0.113–0.450 |
| segmented control mirrors the selected choice · 05:tap screenshot_in_background | 10 | 0.223 | 0.374 | 0.118 | 0.453 | 0.123–0.298 |
| segmented control mirrors the selected choice · 06:assert_ screenshot_in_background | 10 | 0.142 | 0.313 | 0.110 | 0.491 | 0.122–0.256 |
| segmented control mirrors the selected choice · 07:tap screenshot_in_background | 10 | 0.301 | 1.655 | 0.129 | 1.904 | 0.146–0.967 |

## Comparison: `traverse` over `dump` (ratio of medians)

### Step duration (s)

| key | ratio | ci95 | verdict |
|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap | 0.692 | 0.449–1.055 | within the noise |
| segmented control mirrors the selected choice · 01:wait | 0.695 | 0.443–1.029 | within the noise |
| segmented control mirrors the selected choice · 02:scroll | 0.948 | 0.772–0.996 | faster |
| segmented control mirrors the selected choice · 03:wait | 0.617 | 0.112–1.015 | within the noise |
| segmented control mirrors the selected choice · 04:assert_ | 0.339 | 0.083–1.006 | within the noise |
| segmented control mirrors the selected choice · 05:tap | 0.524 | 0.386–1.126 | within the noise |
| segmented control mirrors the selected choice · 06:assert_ | 1.055 | 0.478–2.505 | within the noise |
| segmented control mirrors the selected choice · 07:tap | 0.945 | 0.685–1.952 | within the noise |

### Driver call (s)

| key | ratio | ci95 | verdict |
|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap capabilities | 0.935 | 0.620–1.217 | within the noise |
| segmented control mirrors the selected choice · 00:tap notification_banner_frame | 1.178 | 0.759–1.500 | within the noise |
| segmented control mirrors the selected choice · 00:tap query | 0.721 | 0.338–1.286 | within the noise |
| segmented control mirrors the selected choice · 00:tap screenshot | 0.575 | 0.358–0.992 | faster |
| segmented control mirrors the selected choice · 00:tap tap | 0.705 | 0.459–1.041 | within the noise |
| segmented control mirrors the selected choice · 01:wait capabilities | 0.695 | 0.455–1.059 | within the noise |
| segmented control mirrors the selected choice · 01:wait notification_banner_frame | 1.694 | 1.495–1.983 | slower |
| segmented control mirrors the selected choice · 01:wait query | 0.631 | 0.454–1.248 | within the noise |
| segmented control mirrors the selected choice · 01:wait screenshot | 0.727 | 0.447–0.926 | faster |
| segmented control mirrors the selected choice · 02:scroll capabilities | 0.751 | 0.524–1.115 | within the noise |
| segmented control mirrors the selected choice · 02:scroll notification_banner_frame | 0.962 | 0.089–1.012 | within the noise |
| segmented control mirrors the selected choice · 02:scroll query | 0.962 | 0.313–1.008 | within the noise |
| segmented control mirrors the selected choice · 02:scroll screenshot | 0.756 | 0.501–0.996 | faster |
| segmented control mirrors the selected choice · 02:scroll scroll | 0.996 | 0.965–1.003 | within the noise |
| segmented control mirrors the selected choice · 03:wait capabilities | 0.730 | 0.471–1.743 | within the noise |
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 1.006 | 0.103–3.494 | within the noise |
| segmented control mirrors the selected choice · 03:wait query | 0.558 | 0.053–1.009 | within the noise |
| segmented control mirrors the selected choice · 03:wait screenshot | 0.826 | 0.224–1.204 | within the noise |
| segmented control mirrors the selected choice · 04:assert_ capabilities | 1.121 | 0.675–1.768 | within the noise |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 0.079 | 0.043–1.051 | within the noise |
| segmented control mirrors the selected choice · 04:assert_ query | 0.309 | 0.052–1.007 | within the noise |
| segmented control mirrors the selected choice · 04:assert_ screenshot | 0.925 | 0.428–1.473 | within the noise |
| segmented control mirrors the selected choice · 05:tap capabilities | 0.897 | 0.637–1.225 | within the noise |
| segmented control mirrors the selected choice · 05:tap notification_banner_frame | 1.153 | 0.396–47676.375 | within the noise |
| segmented control mirrors the selected choice · 05:tap query | 0.082 | 0.041–0.773 | faster |
| segmented control mirrors the selected choice · 05:tap screenshot | 0.736 | 0.234–1.850 | within the noise |
| segmented control mirrors the selected choice · 05:tap tap | 0.948 | 0.609–1.437 | within the noise |
| segmented control mirrors the selected choice · 06:assert_ capabilities | 0.780 | 0.496–1.648 | within the noise |
| segmented control mirrors the selected choice · 06:assert_ notification_banner_frame | 1.442 | 0.863–2.606 | within the noise |
| segmented control mirrors the selected choice · 06:assert_ query | 1.170 | 0.543–3.431 | within the noise |
| segmented control mirrors the selected choice · 06:assert_ screenshot | 0.937 | 0.452–1.854 | within the noise |
| segmented control mirrors the selected choice · 07:tap capabilities | 1.131 | 0.777–1.391 | within the noise |
| segmented control mirrors the selected choice · 07:tap notification_banner_frame | 2.667 | 0.720–119912.328 | within the noise |
| segmented control mirrors the selected choice · 07:tap query | 0.850 | 0.333–5.651 | within the noise |
| segmented control mirrors the selected choice · 07:tap screenshot | 0.927 | 0.553–1.591 | within the noise |
| segmented control mirrors the selected choice · 07:tap tap | 1.083 | 0.734–2.018 | within the noise |

### Round trips per driver call

| key | ratio | ci95 | verdict |
|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap query | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 00:tap tap | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 01:wait notification_banner_frame | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 01:wait query | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 02:scroll notification_banner_frame | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 02:scroll query | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 02:scroll scroll | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 03:wait query | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 04:assert_ query | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 05:tap query | 1.000 | 1.000–1.500 | within the noise |
| segmented control mirrors the selected choice · 05:tap tap | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 06:assert_ notification_banner_frame | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 06:assert_ query | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 07:tap query | 1.000 | 1.000–2.000 | within the noise |
| segmented control mirrors the selected choice · 07:tap tap | 1.000 | 1.000–1.000 | within the noise |

### Transport round trip (s)

| key | ratio | ci95 | verdict |
|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap act | 0.663 | 0.457–0.979 | faster |
| segmented control mirrors the selected choice · 00:tap fetch_clock | 0.726 | 0.433–0.952 | faster |
| segmented control mirrors the selected choice · 00:tap fetch_hierarchy | 0.747 | 0.325–1.292 | within the noise |
| segmented control mirrors the selected choice · 01:wait fetch_hierarchy | 0.630 | 0.262–1.249 | within the noise |
| segmented control mirrors the selected choice · 02:scroll fetch_clock | 0.712 | 0.396–1.063 | within the noise |
| segmented control mirrors the selected choice · 02:scroll fetch_hierarchy | 0.977 | 0.274–1.008 | within the noise |
| segmented control mirrors the selected choice · 03:wait fetch_hierarchy | 0.557 | 0.038–1.036 | within the noise |
| segmented control mirrors the selected choice · 04:assert_ fetch_hierarchy | 0.224 | 0.052–1.005 | within the noise |
| segmented control mirrors the selected choice · 05:tap act | 0.966 | 0.623–1.305 | within the noise |
| segmented control mirrors the selected choice · 05:tap fetch_clock | 0.870 | 0.593–1.347 | within the noise |
| segmented control mirrors the selected choice · 05:tap fetch_hierarchy | 0.187 | 0.113–1.206 | within the noise |
| segmented control mirrors the selected choice · 06:assert_ fetch_hierarchy | 1.174 | 0.467–3.986 | within the noise |
| segmented control mirrors the selected choice · 07:tap act | 1.016 | 0.761–2.140 | within the noise |
| segmented control mirrors the selected choice · 07:tap fetch_clock | 1.302 | 0.585–3.368 | within the noise |
| segmented control mirrors the selected choice · 07:tap fetch_hierarchy | 1.067 | 0.473–3.444 | within the noise |

### Subprocess call (s)

| key | ratio | ci95 | verdict |
|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap screenshot_in_background | 0.700 | 0.373–1.021 | within the noise |
| segmented control mirrors the selected choice · 01:wait screenshot_in_background | 0.708 | 0.469–1.068 | within the noise |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell input swipe 540 1444 540 4 2618 | 0.996 | 0.965–1.003 | within the noise |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell wm size | 0.714 | 0.420–1.012 | within the noise |
| segmented control mirrors the selected choice · 02:scroll screenshot_in_background | 0.985 | 0.370–1.622 | within the noise |
| segmented control mirrors the selected choice · 03:wait screenshot_in_background | 0.950 | 0.435–1.443 | within the noise |
| segmented control mirrors the selected choice · 04:assert_ screenshot_in_background | 0.687 | 0.208–1.862 | within the noise |
| segmented control mirrors the selected choice · 05:tap screenshot_in_background | 1.158 | 0.479–2.094 | within the noise |
| segmented control mirrors the selected choice · 06:assert_ screenshot_in_background | 0.894 | 0.502–1.732 | within the noise |
| segmented control mirrors the selected choice · 07:tap screenshot_in_background | 1.619 | 0.543–4.240 | within the noise |

