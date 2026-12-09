# Step latency benchmark

- Scenario: `demos/showcase/scenarios/controls.yaml` (sha256 `8dda3310c1f9`)
- Host: macOS-27.2.1-arm64-arm-64bit-Mach-O (arm64)
- Variant `dump`: commit `2f705b29c2457da0b8d8c003ea3b104fc3dc6968`, devices sdk_gphone64_arm64 (Android 14)

## Variant `dump`

3 repetitions, 3 passed, 0 kept partial.

### Step duration (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap | 3 | 1.317 | 1.371 | 1.219 | 1.385 | 1.219–1.385 |
| segmented control mirrors the selected choice · 01:wait | 3 | 0.240 | 0.297 | 0.213 | 0.311 | 0.213–0.311 |
| segmented control mirrors the selected choice · 02:scroll | 3 | 5.192 | 5.214 | 4.194 | 5.219 | 4.194–5.219 |
| segmented control mirrors the selected choice · 03:wait | 3 | 2.271 | 2.307 | 0.229 | 2.316 | 0.229–2.316 |
| segmented control mirrors the selected choice · 04:assert_ | 3 | 4.336 | 4.366 | 0.332 | 4.374 | 0.332–4.374 |
| segmented control mirrors the selected choice · 05:tap | 3 | 3.333 | 3.594 | 1.465 | 3.659 | 1.465–3.659 |
| segmented control mirrors the selected choice · 06:assert_ | 3 | 0.284 | 0.733 | 0.265 | 0.846 | 0.265–0.846 |
| segmented control mirrors the selected choice · 07:tap | 3 | 1.375 | 1.487 | 1.288 | 1.515 | 1.288–1.515 |

### Driver call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap notification_banner_frame | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap query | 3 | 0.061 | 0.072 | 0.055 | 0.075 | 0.055–0.075 |
| segmented control mirrors the selected choice · 00:tap screenshot | 3 | 0.154 | 0.173 | 0.127 | 0.178 | 0.127–0.178 |
| segmented control mirrors the selected choice · 00:tap tap | 3 | 1.086 | 1.138 | 1.030 | 1.150 | 1.030–1.150 |
| segmented control mirrors the selected choice · 01:wait capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 01:wait query | 3 | 0.088 | 0.125 | 0.070 | 0.134 | 0.070–0.134 |
| segmented control mirrors the selected choice · 01:wait screenshot | 3 | 0.151 | 0.171 | 0.142 | 0.176 | 0.142–0.176 |
| segmented control mirrors the selected choice · 02:scroll capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll notification_banner_frame | 3 | 2.128 | 2.149 | 0.067 | 2.155 | 0.067–2.155 |
| segmented control mirrors the selected choice · 02:scroll query | 3 | 4.479 | 4.521 | 1.450 | 4.532 | 1.450–4.532 |
| segmented control mirrors the selected choice · 02:scroll screenshot | 3 | 0.144 | 0.145 | 0.128 | 0.146 | 0.128–0.146 |
| segmented control mirrors the selected choice · 02:scroll scroll | 3 | 2.658 | 2.659 | 2.656 | 2.660 | 2.656–2.660 |
| segmented control mirrors the selected choice · 03:wait capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 2 | 2.133 | 2.135 | 2.130 | 2.136 | 2.130–2.136 |
| segmented control mirrors the selected choice · 03:wait query | 3 | 2.123 | 2.147 | 0.104 | 2.154 | 0.104–2.154 |
| segmented control mirrors the selected choice · 03:wait screenshot | 3 | 0.147 | 0.159 | 0.123 | 0.162 | 0.123–0.162 |
| segmented control mirrors the selected choice · 04:assert_ capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 2 | 2.117 | 2.129 | 2.101 | 2.132 | 2.101–2.132 |
| segmented control mirrors the selected choice · 04:assert_ query | 3 | 4.219 | 4.250 | 0.191 | 4.257 | 0.191–4.257 |
| segmented control mirrors the selected choice · 04:assert_ screenshot | 3 | 0.114 | 0.134 | 0.114 | 0.139 | 0.114–0.139 |
| segmented control mirrors the selected choice · 05:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap notification_banner_frame | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap query | 3 | 2.115 | 2.157 | 0.111 | 2.167 | 0.111–2.167 |
| segmented control mirrors the selected choice · 05:tap screenshot | 3 | 0.109 | 0.142 | 0.107 | 0.151 | 0.107–0.151 |
| segmented control mirrors the selected choice · 05:tap tap | 3 | 1.202 | 1.348 | 1.108 | 1.385 | 1.108–1.385 |
| segmented control mirrors the selected choice · 06:assert_ capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 06:assert_ query | 3 | 0.146 | 0.615 | 0.118 | 0.732 | 0.118–0.732 |
| segmented control mirrors the selected choice · 06:assert_ screenshot | 3 | 0.137 | 0.144 | 0.113 | 0.146 | 0.113–0.146 |
| segmented control mirrors the selected choice · 07:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap notification_banner_frame | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap query | 3 | 0.060 | 0.070 | 0.051 | 0.072 | 0.051–0.072 |
| segmented control mirrors the selected choice · 07:tap screenshot | 3 | 0.120 | 0.144 | 0.105 | 0.150 | 0.105–0.150 |
| segmented control mirrors the selected choice · 07:tap tap | 3 | 1.152 | 1.316 | 1.106 | 1.357 | 1.106–1.357 |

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
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 2 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait query | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 2 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 04:assert_ query | 3 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| segmented control mirrors the selected choice · 04:assert_ screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap notification_banner_frame | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap query | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 05:tap screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap tap | 3 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| segmented control mirrors the selected choice · 06:assert_ capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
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
| segmented control mirrors the selected choice · 00:tap act | 3 | 0.833 | 0.903 | 0.804 | 0.921 | 0.804–0.921 |
| segmented control mirrors the selected choice · 00:tap fetch_clock | 3 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| segmented control mirrors the selected choice · 00:tap fetch_hierarchy | 3 | 0.183 | 0.213 | 0.177 | 0.221 | 0.177–0.221 |
| segmented control mirrors the selected choice · 01:wait fetch_hierarchy | 3 | 0.088 | 0.124 | 0.070 | 0.134 | 0.070–0.134 |
| segmented control mirrors the selected choice · 02:scroll fetch_clock | 3 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| segmented control mirrors the selected choice · 02:scroll fetch_hierarchy | 3 | 6.605 | 6.669 | 1.514 | 6.685 | 1.514–6.685 |
| segmented control mirrors the selected choice · 03:wait fetch_hierarchy | 3 | 4.257 | 4.277 | 0.104 | 4.282 | 0.104–4.282 |
| segmented control mirrors the selected choice · 04:assert_ fetch_hierarchy | 3 | 6.351 | 6.355 | 0.191 | 6.356 | 0.191–6.356 |
| segmented control mirrors the selected choice · 05:tap act | 3 | 0.955 | 1.124 | 0.887 | 1.166 | 0.887–1.166 |
| segmented control mirrors the selected choice · 05:tap fetch_clock | 3 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| segmented control mirrors the selected choice · 05:tap fetch_hierarchy | 3 | 2.228 | 2.271 | 0.251 | 2.282 | 0.251–2.282 |
| segmented control mirrors the selected choice · 06:assert_ fetch_hierarchy | 3 | 0.145 | 0.614 | 0.117 | 0.732 | 0.117–0.732 |
| segmented control mirrors the selected choice · 07:tap act | 3 | 0.902 | 1.094 | 0.884 | 1.142 | 0.884–1.142 |
| segmented control mirrors the selected choice · 07:tap fetch_clock | 3 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| segmented control mirrors the selected choice · 07:tap fetch_hierarchy | 3 | 0.174 | 0.205 | 0.163 | 0.213 | 0.163–0.213 |

### Subprocess call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap screenshot_in_background | 3 | 0.166 | 0.184 | 0.153 | 0.189 | 0.153–0.189 |
| segmented control mirrors the selected choice · 01:wait screenshot_in_background | 3 | 0.149 | 0.150 | 0.126 | 0.151 | 0.126–0.151 |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell input swipe 540 1444 540 4 2618 | 3 | 2.657 | 2.658 | 2.655 | 2.659 | 2.655–2.659 |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell wm size | 3 | 0.034 | 0.035 | 0.025 | 0.035 | 0.025–0.035 |
| segmented control mirrors the selected choice · 02:scroll screenshot_in_background | 3 | 0.136 | 0.153 | 0.126 | 0.158 | 0.126–0.158 |
| segmented control mirrors the selected choice · 03:wait screenshot_in_background | 3 | 0.123 | 0.173 | 0.120 | 0.186 | 0.120–0.186 |
| segmented control mirrors the selected choice · 04:assert_ screenshot_in_background | 3 | 0.121 | 0.180 | 0.106 | 0.195 | 0.106–0.195 |
| segmented control mirrors the selected choice · 05:tap screenshot_in_background | 3 | 0.134 | 0.171 | 0.113 | 0.180 | 0.113–0.180 |
| segmented control mirrors the selected choice · 06:assert_ screenshot_in_background | 3 | 0.122 | 0.160 | 0.109 | 0.169 | 0.109–0.169 |
| segmented control mirrors the selected choice · 07:tap screenshot_in_background | 3 | 0.155 | 0.165 | 0.128 | 0.168 | 0.128–0.168 |

