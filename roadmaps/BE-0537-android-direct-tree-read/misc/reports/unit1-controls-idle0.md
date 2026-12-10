# Step latency benchmark

- Scenario: `demos/showcase/scenarios/controls.yaml` (sha256 `8dda3310c1f9`)
- Host: macOS-27.2.1-arm64-arm-64bit-Mach-O (arm64)
- Variant `idle0`: commit `2f705b29c2457da0b8d8c003ea3b104fc3dc6968`, devices sdk_gphone64_arm64 (Android 14)

## Variant `idle0`

3 repetitions, 3 passed, 0 kept partial.

### Step duration (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap | 3 | 1.220 | 1.256 | 1.171 | 1.265 | 1.171–1.265 |
| segmented control mirrors the selected choice · 01:wait | 3 | 0.358 | 0.364 | 0.331 | 0.366 | 0.331–0.366 |
| segmented control mirrors the selected choice · 02:scroll | 3 | 5.293 | 5.320 | 5.189 | 5.327 | 5.189–5.327 |
| segmented control mirrors the selected choice · 03:wait | 3 | 2.234 | 2.256 | 2.220 | 2.261 | 2.220–2.261 |
| segmented control mirrors the selected choice · 04:assert_ | 3 | 4.310 | 4.348 | 2.773 | 4.357 | 2.773–4.357 |
| segmented control mirrors the selected choice · 05:tap | 3 | 1.031 | 2.463 | 0.766 | 2.820 | 0.766–2.820 |
| segmented control mirrors the selected choice · 06:assert_ | 3 | 0.274 | 0.531 | 0.271 | 0.596 | 0.271–0.596 |
| segmented control mirrors the selected choice · 07:tap | 3 | 0.797 | 0.920 | 0.742 | 0.951 | 0.742–0.951 |

### Driver call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap notification_banner_frame | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap query | 3 | 0.089 | 0.093 | 0.069 | 0.094 | 0.069–0.094 |
| segmented control mirrors the selected choice · 00:tap screenshot | 3 | 0.195 | 0.203 | 0.187 | 0.205 | 0.187–0.205 |
| segmented control mirrors the selected choice · 00:tap tap | 3 | 0.929 | 0.978 | 0.893 | 0.990 | 0.893–0.990 |
| segmented control mirrors the selected choice · 01:wait capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 01:wait query | 3 | 0.143 | 0.147 | 0.126 | 0.148 | 0.126–0.148 |
| segmented control mirrors the selected choice · 01:wait screenshot | 3 | 0.215 | 0.216 | 0.204 | 0.217 | 0.204–0.217 |
| segmented control mirrors the selected choice · 02:scroll capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll notification_banner_frame | 3 | 2.116 | 2.123 | 2.103 | 2.125 | 2.103–2.125 |
| segmented control mirrors the selected choice · 02:scroll query | 3 | 4.556 | 4.572 | 4.514 | 4.577 | 4.514–4.577 |
| segmented control mirrors the selected choice · 02:scroll screenshot | 3 | 0.176 | 0.178 | 0.129 | 0.178 | 0.129–0.178 |
| segmented control mirrors the selected choice · 02:scroll scroll | 3 | 2.666 | 2.670 | 2.647 | 2.670 | 2.647–2.670 |
| segmented control mirrors the selected choice · 03:wait capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 3 | 2.109 | 2.124 | 2.091 | 2.127 | 2.091–2.127 |
| segmented control mirrors the selected choice · 03:wait query | 3 | 2.109 | 2.119 | 2.095 | 2.121 | 2.095–2.121 |
| segmented control mirrors the selected choice · 03:wait screenshot | 3 | 0.124 | 0.137 | 0.124 | 0.140 | 0.124–0.140 |
| segmented control mirrors the selected choice · 04:assert_ capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 3 | 0.160 | 1.753 | 0.067 | 2.152 | 0.067–2.152 |
| segmented control mirrors the selected choice · 04:assert_ query | 3 | 4.193 | 4.232 | 2.653 | 4.242 | 2.653–4.242 |
| segmented control mirrors the selected choice · 04:assert_ screenshot | 3 | 0.116 | 0.118 | 0.115 | 0.119 | 0.115–0.119 |
| segmented control mirrors the selected choice · 05:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap notification_banner_frame | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap query | 3 | 0.117 | 1.709 | 0.062 | 2.108 | 0.062–2.108 |
| segmented control mirrors the selected choice · 05:tap screenshot | 3 | 0.116 | 0.137 | 0.115 | 0.142 | 0.115–0.142 |
| segmented control mirrors the selected choice · 05:tap tap | 3 | 0.596 | 0.736 | 0.586 | 0.771 | 0.586–0.771 |
| segmented control mirrors the selected choice · 06:assert_ capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 06:assert_ notification_banner_frame | 1 | 0.055 | 0.055 | 0.055 | 0.055 | 0.055–0.055 |
| segmented control mirrors the selected choice · 06:assert_ query | 3 | 0.141 | 0.370 | 0.140 | 0.427 | 0.140–0.427 |
| segmented control mirrors the selected choice · 06:assert_ screenshot | 3 | 0.132 | 0.161 | 0.130 | 0.168 | 0.130–0.168 |
| segmented control mirrors the selected choice · 07:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap notification_banner_frame | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap query | 3 | 0.072 | 0.084 | 0.059 | 0.087 | 0.059–0.087 |
| segmented control mirrors the selected choice · 07:tap screenshot | 3 | 0.137 | 0.146 | 0.127 | 0.148 | 0.127–0.148 |
| segmented control mirrors the selected choice · 07:tap tap | 3 | 0.589 | 0.719 | 0.518 | 0.752 | 0.518–0.752 |

### Round trips per driver call

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap notification_banner_frame | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap query | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 00:tap screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap tap | 3 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| segmented control mirrors the selected choice · 01:wait capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 01:wait query | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 01:wait screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll notification_banner_frame | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 02:scroll query | 3 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| segmented control mirrors the selected choice · 02:scroll screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll scroll | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait query | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 04:assert_ query | 3 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| segmented control mirrors the selected choice · 04:assert_ screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap notification_banner_frame | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap query | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 05:tap screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap tap | 3 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| segmented control mirrors the selected choice · 06:assert_ capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 06:assert_ notification_banner_frame | 1 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 06:assert_ query | 3 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| segmented control mirrors the selected choice · 06:assert_ screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap notification_banner_frame | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap query | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 07:tap screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap tap | 3 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |

### Transport round trip (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap act | 3 | 0.643 | 0.726 | 0.623 | 0.747 | 0.623–0.747 |
| segmented control mirrors the selected choice · 00:tap fetch_clock | 3 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| segmented control mirrors the selected choice · 00:tap fetch_hierarchy | 3 | 0.254 | 0.269 | 0.207 | 0.273 | 0.207–0.273 |
| segmented control mirrors the selected choice · 01:wait fetch_hierarchy | 3 | 0.143 | 0.147 | 0.126 | 0.148 | 0.126–0.148 |
| segmented control mirrors the selected choice · 02:scroll fetch_clock | 3 | 0.001 | 0.002 | 0.001 | 0.002 | 0.001–0.002 |
| segmented control mirrors the selected choice · 02:scroll fetch_hierarchy | 3 | 6.678 | 6.679 | 6.629 | 6.679 | 6.629–6.679 |
| segmented control mirrors the selected choice · 03:wait fetch_hierarchy | 3 | 4.211 | 4.231 | 4.203 | 4.236 | 4.203–4.236 |
| segmented control mirrors the selected choice · 04:assert_ fetch_hierarchy | 3 | 4.353 | 5.985 | 2.719 | 6.392 | 2.719–6.392 |
| segmented control mirrors the selected choice · 05:tap act | 3 | 0.351 | 0.474 | 0.343 | 0.505 | 0.343–0.505 |
| segmented control mirrors the selected choice · 05:tap fetch_clock | 3 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| segmented control mirrors the selected choice · 05:tap fetch_hierarchy | 3 | 0.277 | 1.857 | 0.191 | 2.251 | 0.191–2.251 |
| segmented control mirrors the selected choice · 06:assert_ fetch_hierarchy | 3 | 0.193 | 0.380 | 0.140 | 0.426 | 0.140–0.426 |
| segmented control mirrors the selected choice · 07:tap act | 3 | 0.359 | 0.476 | 0.298 | 0.505 | 0.298–0.505 |
| segmented control mirrors the selected choice · 07:tap fetch_clock | 3 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| segmented control mirrors the selected choice · 07:tap fetch_hierarchy | 3 | 0.199 | 0.210 | 0.180 | 0.212 | 0.180–0.212 |

### Subprocess call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap screenshot_in_background | 3 | 0.192 | 0.211 | 0.190 | 0.216 | 0.190–0.216 |
| segmented control mirrors the selected choice · 01:wait screenshot_in_background | 3 | 0.185 | 0.199 | 0.170 | 0.202 | 0.170–0.202 |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell input swipe 540 1444 540 4 2618 | 3 | 2.664 | 2.667 | 2.646 | 2.668 | 2.646–2.668 |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell wm size | 3 | 0.038 | 0.045 | 0.027 | 0.046 | 0.027–0.046 |
| segmented control mirrors the selected choice · 02:scroll screenshot_in_background | 3 | 0.134 | 0.164 | 0.131 | 0.172 | 0.131–0.172 |
| segmented control mirrors the selected choice · 03:wait screenshot_in_background | 3 | 0.124 | 0.128 | 0.119 | 0.129 | 0.119–0.129 |
| segmented control mirrors the selected choice · 04:assert_ screenshot_in_background | 3 | 0.119 | 0.190 | 0.115 | 0.208 | 0.115–0.208 |
| segmented control mirrors the selected choice · 05:tap screenshot_in_background | 3 | 0.135 | 0.188 | 0.129 | 0.201 | 0.129–0.201 |
| segmented control mirrors the selected choice · 06:assert_ screenshot_in_background | 3 | 0.134 | 0.160 | 0.131 | 0.167 | 0.131–0.167 |
| segmented control mirrors the selected choice · 07:tap screenshot_in_background | 3 | 0.142 | 0.253 | 0.134 | 0.281 | 0.134–0.281 |

