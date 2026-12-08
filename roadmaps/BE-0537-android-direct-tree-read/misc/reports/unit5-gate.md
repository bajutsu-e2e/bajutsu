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
| segmented control mirrors the selected choice · 00:tap | 10 | 1.298 | 1.385 | 1.209 | 1.545 | 1.262–1.338 |
| segmented control mirrors the selected choice · 01:wait | 10 | 0.268 | 0.283 | 0.242 | 0.288 | 0.247–0.279 |
| segmented control mirrors the selected choice · 02:scroll | 10 | 5.236 | 5.846 | 3.537 | 10.580 | 4.794–5.316 |
| segmented control mirrors the selected choice · 03:wait | 10 | 2.212 | 2.233 | 0.217 | 2.240 | 0.335–2.229 |
| segmented control mirrors the selected choice · 04:assert_ | 10 | 2.786 | 4.359 | 0.270 | 4.380 | 0.425–4.343 |
| segmented control mirrors the selected choice · 05:tap | 10 | 1.537 | 3.455 | 1.249 | 3.547 | 1.301–3.291 |
| segmented control mirrors the selected choice · 06:assert_ | 10 | 0.242 | 0.430 | 0.208 | 0.760 | 0.235–0.383 |
| segmented control mirrors the selected choice · 07:tap | 10 | 1.303 | 1.591 | 1.235 | 2.147 | 1.260–1.465 |

### Driver call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap notification_banner_frame | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap query | 10 | 0.069 | 0.075 | 0.065 | 0.079 | 0.067–0.072 |
| segmented control mirrors the selected choice · 00:tap screenshot | 10 | 0.136 | 0.149 | 0.114 | 0.154 | 0.131–0.143 |
| segmented control mirrors the selected choice · 00:tap tap | 10 | 1.089 | 1.169 | 1.024 | 1.339 | 1.059–1.121 |
| segmented control mirrors the selected choice · 01:wait capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 01:wait query | 10 | 0.096 | 0.117 | 0.090 | 0.118 | 0.092–0.109 |
| segmented control mirrors the selected choice · 01:wait screenshot | 10 | 0.162 | 0.173 | 0.149 | 0.190 | 0.150–0.170 |
| segmented control mirrors the selected choice · 02:scroll capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll notification_banner_frame | 10 | 2.113 | 2.122 | 0.103 | 2.130 | 0.185–2.120 |
| segmented control mirrors the selected choice · 02:scroll query | 10 | 4.485 | 4.904 | 0.792 | 8.020 | 2.451–4.556 |
| segmented control mirrors the selected choice · 02:scroll screenshot | 10 | 0.156 | 0.191 | 0.115 | 0.198 | 0.151–0.175 |
| segmented control mirrors the selected choice · 02:scroll scroll | 10 | 2.666 | 2.668 | 2.657 | 2.670 | 2.662–2.667 |
| segmented control mirrors the selected choice · 03:wait capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 7 | 2.117 | 2.148 | 0.074 | 2.152 | 2.104–2.146 |
| segmented control mirrors the selected choice · 03:wait query | 10 | 2.093 | 2.110 | 0.073 | 2.120 | 0.132–2.108 |
| segmented control mirrors the selected choice · 03:wait screenshot | 10 | 0.122 | 0.207 | 0.116 | 0.252 | 0.119–0.174 |
| segmented control mirrors the selected choice · 04:assert_ capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 9 | 1.044 | 2.223 | 0.064 | 2.511 | 0.075–2.151 |
| segmented control mirrors the selected choice · 04:assert_ query | 10 | 2.675 | 4.249 | 0.141 | 4.268 | 0.223–4.231 |
| segmented control mirrors the selected choice · 04:assert_ screenshot | 10 | 0.112 | 0.211 | 0.108 | 0.302 | 0.109–0.164 |
| segmented control mirrors the selected choice · 05:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap notification_banner_frame | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap query | 10 | 0.101 | 2.106 | 0.058 | 2.120 | 0.073–2.101 |
| segmented control mirrors the selected choice · 05:tap screenshot | 10 | 0.110 | 0.182 | 0.102 | 0.199 | 0.106–0.153 |
| segmented control mirrors the selected choice · 05:tap tap | 10 | 1.200 | 1.377 | 1.060 | 1.707 | 1.089–1.293 |
| segmented control mirrors the selected choice · 06:assert_ capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 06:assert_ notification_banner_frame | 1 | 0.146 | 0.146 | 0.146 | 0.146 | 0.146–0.146 |
| segmented control mirrors the selected choice · 06:assert_ query | 10 | 0.117 | 0.223 | 0.109 | 0.495 | 0.114–0.192 |
| segmented control mirrors the selected choice · 06:assert_ screenshot | 10 | 0.124 | 0.207 | 0.098 | 0.264 | 0.119–0.189 |
| segmented control mirrors the selected choice · 07:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap notification_banner_frame | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap query | 10 | 0.061 | 0.106 | 0.056 | 0.191 | 0.059–0.086 |
| segmented control mirrors the selected choice · 07:tap screenshot | 10 | 0.119 | 0.213 | 0.109 | 0.293 | 0.114–0.172 |
| segmented control mirrors the selected choice · 07:tap tap | 10 | 1.115 | 1.270 | 1.064 | 1.662 | 1.083–1.205 |

### Round trips per driver call

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap notification_banner_frame | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap query | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 00:tap screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap tap | 10 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| segmented control mirrors the selected choice · 01:wait capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 01:wait query | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 01:wait screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll notification_banner_frame | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 02:scroll query | 10 | 4.000 | 4.100 | 4.000 | 5.000 | 4.000–4.000 |
| segmented control mirrors the selected choice · 02:scroll screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll scroll | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 7 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait query | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 9 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 04:assert_ query | 10 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| segmented control mirrors the selected choice · 04:assert_ screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap notification_banner_frame | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap query | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 05:tap screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap tap | 10 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| segmented control mirrors the selected choice · 06:assert_ capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 06:assert_ notification_banner_frame | 1 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 06:assert_ query | 10 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| segmented control mirrors the selected choice · 06:assert_ screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap notification_banner_frame | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap query | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 07:tap screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap tap | 10 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |

### Transport round trip (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap act | 10 | 0.847 | 0.911 | 0.796 | 1.101 | 0.832–0.874 |
| segmented control mirrors the selected choice · 00:tap fetch_clock | 10 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| segmented control mirrors the selected choice · 00:tap fetch_hierarchy | 10 | 0.204 | 0.222 | 0.172 | 0.233 | 0.193–0.213 |
| segmented control mirrors the selected choice · 01:wait fetch_hierarchy | 10 | 0.096 | 0.116 | 0.090 | 0.118 | 0.092–0.108 |
| segmented control mirrors the selected choice · 02:scroll fetch_clock | 10 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| segmented control mirrors the selected choice · 02:scroll fetch_hierarchy | 10 | 6.595 | 6.835 | 0.893 | 8.203 | 4.164–6.669 |
| segmented control mirrors the selected choice · 03:wait fetch_hierarchy | 10 | 4.213 | 4.242 | 0.112 | 4.258 | 0.146–4.237 |
| segmented control mirrors the selected choice · 04:assert_ fetch_hierarchy | 10 | 3.227 | 6.429 | 0.140 | 6.734 | 0.332–6.378 |
| segmented control mirrors the selected choice · 05:tap act | 10 | 0.919 | 1.116 | 0.829 | 1.261 | 0.859–1.003 |
| segmented control mirrors the selected choice · 05:tap fetch_clock | 10 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| segmented control mirrors the selected choice · 05:tap fetch_hierarchy | 10 | 0.290 | 2.248 | 0.178 | 2.298 | 0.213–2.236 |
| segmented control mirrors the selected choice · 06:assert_ fetch_hierarchy | 10 | 0.115 | 0.237 | 0.109 | 0.640 | 0.113–0.190 |
| segmented control mirrors the selected choice · 07:tap act | 10 | 0.885 | 0.968 | 0.845 | 1.235 | 0.867–0.930 |
| segmented control mirrors the selected choice · 07:tap fetch_clock | 10 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| segmented control mirrors the selected choice · 07:tap fetch_hierarchy | 10 | 0.180 | 0.301 | 0.161 | 0.513 | 0.171–0.261 |

### Subprocess call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap screenshot_in_background | 10 | 0.183 | 0.203 | 0.140 | 0.214 | 0.164–0.201 |
| segmented control mirrors the selected choice · 01:wait screenshot_in_background | 10 | 0.162 | 0.192 | 0.116 | 0.192 | 0.148–0.182 |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell input swipe 540 1444 540 4 2618 | 10 | 2.665 | 2.667 | 2.656 | 2.669 | 2.661–2.666 |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell wm size | 10 | 0.036 | 0.040 | 0.031 | 0.041 | 0.033–0.039 |
| segmented control mirrors the selected choice · 02:scroll screenshot_in_background | 10 | 0.132 | 0.204 | 0.119 | 0.301 | 0.125–0.186 |
| segmented control mirrors the selected choice · 03:wait screenshot_in_background | 10 | 0.119 | 0.227 | 0.111 | 0.242 | 0.114–0.177 |
| segmented control mirrors the selected choice · 04:assert_ screenshot_in_background | 10 | 0.113 | 0.158 | 0.109 | 0.211 | 0.111–0.150 |
| segmented control mirrors the selected choice · 05:tap screenshot_in_background | 10 | 0.128 | 0.247 | 0.101 | 0.304 | 0.123–0.208 |
| segmented control mirrors the selected choice · 06:assert_ screenshot_in_background | 10 | 0.123 | 0.216 | 0.106 | 0.364 | 0.116–0.168 |
| segmented control mirrors the selected choice · 07:tap screenshot_in_background | 10 | 0.134 | 0.230 | 0.120 | 0.271 | 0.128–0.193 |

## Variant `traverse`

10 repetitions, 10 passed, 0 kept partial.

### Step duration (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap | 10 | 1.364 | 1.524 | 1.282 | 2.309 | 1.287–1.423 |
| segmented control mirrors the selected choice · 01:wait | 10 | 0.309 | 0.640 | 0.246 | 0.801 | 0.282–0.474 |
| segmented control mirrors the selected choice · 02:scroll | 10 | 5.273 | 5.345 | 5.199 | 5.584 | 5.215–5.301 |
| segmented control mirrors the selected choice · 03:wait | 10 | 2.255 | 2.353 | 1.236 | 2.376 | 2.241–2.309 |
| segmented control mirrors the selected choice · 04:assert_ | 10 | 3.970 | 4.360 | 0.234 | 4.378 | 0.265–4.358 |
| segmented control mirrors the selected choice · 05:tap | 10 | 2.334 | 3.663 | 1.281 | 3.847 | 1.287–3.363 |
| segmented control mirrors the selected choice · 06:assert_ | 10 | 0.267 | 0.276 | 0.257 | 0.292 | 0.262–0.273 |
| segmented control mirrors the selected choice · 07:tap | 10 | 1.279 | 1.316 | 1.259 | 1.321 | 1.272–1.309 |

### Driver call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap notification_banner_frame | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap query | 10 | 0.089 | 0.108 | 0.067 | 0.170 | 0.082–0.099 |
| segmented control mirrors the selected choice · 00:tap screenshot | 10 | 0.150 | 0.173 | 0.130 | 0.230 | 0.138–0.166 |
| segmented control mirrors the selected choice · 00:tap tap | 10 | 1.110 | 1.287 | 1.056 | 1.908 | 1.070–1.179 |
| segmented control mirrors the selected choice · 01:wait capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 01:wait notification_banner_frame | 2 | 0.175 | 0.211 | 0.131 | 0.219 | 0.131–0.219 |
| segmented control mirrors the selected choice · 01:wait query | 10 | 0.126 | 0.263 | 0.080 | 0.583 | 0.117–0.180 |
| segmented control mirrors the selected choice · 01:wait screenshot | 10 | 0.182 | 0.234 | 0.159 | 0.394 | 0.163–0.204 |
| segmented control mirrors the selected choice · 02:scroll capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll notification_banner_frame | 10 | 2.134 | 2.143 | 2.120 | 2.154 | 2.130–2.141 |
| segmented control mirrors the selected choice · 02:scroll query | 10 | 4.522 | 4.590 | 4.468 | 4.834 | 4.490–4.543 |
| segmented control mirrors the selected choice · 02:scroll screenshot | 10 | 0.171 | 0.216 | 0.131 | 0.257 | 0.150–0.196 |
| segmented control mirrors the selected choice · 02:scroll scroll | 10 | 2.669 | 2.675 | 2.654 | 2.687 | 2.659–2.672 |
| segmented control mirrors the selected choice · 03:wait capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 10 | 2.129 | 2.199 | 0.074 | 2.516 | 1.387–2.149 |
| segmented control mirrors the selected choice · 03:wait query | 10 | 2.130 | 2.152 | 1.116 | 2.179 | 2.119–2.142 |
| segmented control mirrors the selected choice · 03:wait screenshot | 10 | 0.121 | 0.219 | 0.118 | 0.238 | 0.118–0.169 |
| segmented control mirrors the selected choice · 04:assert_ capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 9 | 2.124 | 2.154 | 0.066 | 2.168 | 0.069–2.150 |
| segmented control mirrors the selected choice · 04:assert_ query | 10 | 3.864 | 4.253 | 0.136 | 4.265 | 0.149–4.246 |
| segmented control mirrors the selected choice · 04:assert_ screenshot | 10 | 0.110 | 0.115 | 0.098 | 0.115 | 0.105–0.113 |
| segmented control mirrors the selected choice · 05:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap notification_banner_frame | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap query | 10 | 1.095 | 2.185 | 0.067 | 2.574 | 0.071–2.133 |
| segmented control mirrors the selected choice · 05:tap screenshot | 10 | 0.110 | 0.116 | 0.105 | 0.120 | 0.106–0.113 |
| segmented control mirrors the selected choice · 05:tap tap | 10 | 1.110 | 1.192 | 1.101 | 1.418 | 1.103–1.142 |
| segmented control mirrors the selected choice · 06:assert_ capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 06:assert_ query | 10 | 0.140 | 0.149 | 0.131 | 0.157 | 0.138–0.148 |
| segmented control mirrors the selected choice · 06:assert_ screenshot | 10 | 0.124 | 0.130 | 0.110 | 0.134 | 0.123–0.129 |
| segmented control mirrors the selected choice · 07:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap notification_banner_frame | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap query | 10 | 0.069 | 0.070 | 0.064 | 0.070 | 0.067–0.070 |
| segmented control mirrors the selected choice · 07:tap screenshot | 10 | 0.117 | 0.119 | 0.109 | 0.120 | 0.116–0.119 |
| segmented control mirrors the selected choice · 07:tap tap | 10 | 1.090 | 1.133 | 1.078 | 1.139 | 1.084–1.121 |

### Round trips per driver call

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap notification_banner_frame | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap query | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 00:tap screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap tap | 10 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| segmented control mirrors the selected choice · 01:wait capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 01:wait notification_banner_frame | 2 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 01:wait query | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 01:wait screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll notification_banner_frame | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 02:scroll query | 10 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| segmented control mirrors the selected choice · 02:scroll screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll scroll | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait query | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 9 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 04:assert_ query | 10 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| segmented control mirrors the selected choice · 04:assert_ screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap notification_banner_frame | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap query | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 05:tap screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap tap | 10 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| segmented control mirrors the selected choice · 06:assert_ capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 06:assert_ query | 10 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| segmented control mirrors the selected choice · 06:assert_ screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap notification_banner_frame | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap query | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 07:tap screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap tap | 10 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |

### Transport round trip (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap act | 10 | 0.827 | 1.015 | 0.793 | 1.471 | 0.810–0.907 |
| segmented control mirrors the selected choice · 00:tap fetch_clock | 10 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| segmented control mirrors the selected choice · 00:tap fetch_hierarchy | 10 | 0.256 | 0.306 | 0.213 | 0.500 | 0.236–0.281 |
| segmented control mirrors the selected choice · 01:wait fetch_hierarchy | 10 | 0.125 | 0.473 | 0.080 | 0.712 | 0.117–0.289 |
| segmented control mirrors the selected choice · 02:scroll fetch_clock | 10 | 0.001 | 0.002 | 0.001 | 0.002 | 0.001–0.002 |
| segmented control mirrors the selected choice · 02:scroll fetch_hierarchy | 10 | 6.660 | 6.710 | 6.602 | 6.967 | 6.617–6.679 |
| segmented control mirrors the selected choice · 03:wait fetch_hierarchy | 10 | 4.249 | 4.359 | 1.189 | 4.651 | 3.510–4.303 |
| segmented control mirrors the selected choice · 04:assert_ fetch_hierarchy | 10 | 4.958 | 6.402 | 0.147 | 6.417 | 0.220–6.390 |
| segmented control mirrors the selected choice · 05:tap act | 10 | 0.860 | 0.914 | 0.852 | 1.179 | 0.855–0.880 |
| segmented control mirrors the selected choice · 05:tap fetch_clock | 10 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| segmented control mirrors the selected choice · 05:tap fetch_hierarchy | 10 | 1.236 | 2.329 | 0.206 | 2.754 | 0.215–2.275 |
| segmented control mirrors the selected choice · 06:assert_ fetch_hierarchy | 10 | 0.139 | 0.148 | 0.129 | 0.157 | 0.136–0.147 |
| segmented control mirrors the selected choice · 07:tap act | 10 | 0.853 | 0.888 | 0.835 | 0.902 | 0.840–0.872 |
| segmented control mirrors the selected choice · 07:tap fetch_clock | 10 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| segmented control mirrors the selected choice · 07:tap fetch_hierarchy | 10 | 0.203 | 0.209 | 0.196 | 0.217 | 0.199–0.207 |

### Subprocess call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap screenshot_in_background | 10 | 0.186 | 0.297 | 0.161 | 0.424 | 0.171–0.249 |
| segmented control mirrors the selected choice · 01:wait screenshot_in_background | 10 | 0.164 | 0.203 | 0.125 | 0.261 | 0.142–0.183 |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell input swipe 540 1444 540 4 2618 | 10 | 2.668 | 2.673 | 2.653 | 2.684 | 2.658–2.670 |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell wm size | 10 | 0.038 | 0.042 | 0.036 | 0.044 | 0.036–0.041 |
| segmented control mirrors the selected choice · 02:scroll screenshot_in_background | 10 | 0.129 | 0.135 | 0.116 | 0.152 | 0.120–0.132 |
| segmented control mirrors the selected choice · 03:wait screenshot_in_background | 10 | 0.113 | 0.119 | 0.104 | 0.121 | 0.107–0.116 |
| segmented control mirrors the selected choice · 04:assert_ screenshot_in_background | 10 | 0.113 | 0.117 | 0.104 | 0.121 | 0.106–0.117 |
| segmented control mirrors the selected choice · 05:tap screenshot_in_background | 10 | 0.128 | 0.140 | 0.110 | 0.150 | 0.122–0.135 |
| segmented control mirrors the selected choice · 06:assert_ screenshot_in_background | 10 | 0.119 | 0.122 | 0.110 | 0.125 | 0.117–0.120 |
| segmented control mirrors the selected choice · 07:tap screenshot_in_background | 10 | 0.130 | 0.144 | 0.126 | 0.144 | 0.129–0.138 |

## Comparison: `traverse` over `dump` (ratio of medians)

### Step duration (s)

| key | ratio | ci95 | verdict |
|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap | 1.051 | 0.988–1.107 | within the noise |
| segmented control mirrors the selected choice · 01:wait | 1.154 | 1.043–1.757 | slower |
| segmented control mirrors the selected choice · 02:scroll | 1.007 | 0.990–1.100 | within the noise |
| segmented control mirrors the selected choice · 03:wait | 1.019 | 1.008–6.755 | slower |
| segmented control mirrors the selected choice · 04:assert_ | 1.425 | 0.212–8.269 | within the noise |
| segmented control mirrors the selected choice · 05:tap | 1.518 | 0.485–2.524 | within the noise |
| segmented control mirrors the selected choice · 06:assert_ | 1.099 | 0.689–1.143 | within the noise |
| segmented control mirrors the selected choice · 07:tap | 0.981 | 0.871–1.022 | within the noise |

### Driver call (s)

| key | ratio | ci95 | verdict |
|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap capabilities | 0.991 | 0.737–1.666 | within the noise |
| segmented control mirrors the selected choice · 00:tap notification_banner_frame | 0.811 | 0.615–2.216 | within the noise |
| segmented control mirrors the selected choice · 00:tap query | 1.290 | 1.181–1.461 | slower |
| segmented control mirrors the selected choice · 00:tap screenshot | 1.102 | 1.008–1.227 | slower |
| segmented control mirrors the selected choice · 00:tap tap | 1.020 | 0.980–1.092 | within the noise |
| segmented control mirrors the selected choice · 01:wait capabilities | 0.839 | 0.519–1.339 | within the noise |
| segmented control mirrors the selected choice · 01:wait query | 1.305 | 1.158–1.840 | slower |
| segmented control mirrors the selected choice · 01:wait screenshot | 1.128 | 0.980–1.301 | within the noise |
| segmented control mirrors the selected choice · 02:scroll capabilities | 1.273 | 0.927–1.547 | within the noise |
| segmented control mirrors the selected choice · 02:scroll notification_banner_frame | 1.010 | 1.006–11.579 | slower |
| segmented control mirrors the selected choice · 02:scroll query | 1.008 | 0.992–1.846 | within the noise |
| segmented control mirrors the selected choice · 02:scroll screenshot | 1.101 | 0.919–1.270 | within the noise |
| segmented control mirrors the selected choice · 02:scroll scroll | 1.001 | 0.997–1.003 | within the noise |
| segmented control mirrors the selected choice · 03:wait capabilities | 0.991 | 0.724–1.592 | within the noise |
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 1.006 | 0.658–1.019 | within the noise |
| segmented control mirrors the selected choice · 03:wait query | 1.018 | 1.006–16.219 | slower |
| segmented control mirrors the selected choice · 03:wait screenshot | 0.992 | 0.685–1.194 | within the noise |
| segmented control mirrors the selected choice · 04:assert_ capabilities | 0.832 | 0.590–1.058 | within the noise |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 2.034 | 0.033–19.300 | within the noise |
| segmented control mirrors the selected choice · 04:assert_ query | 1.444 | 0.130–15.055 | within the noise |
| segmented control mirrors the selected choice · 04:assert_ screenshot | 0.980 | 0.653–1.016 | within the noise |
| segmented control mirrors the selected choice · 05:tap capabilities | 1.111 | 0.724–1.452 | within the noise |
| segmented control mirrors the selected choice · 05:tap notification_banner_frame | 0.990 | 0.473–1.655 | within the noise |
| segmented control mirrors the selected choice · 05:tap query | 10.887 | 0.065–28.446 | within the noise |
| segmented control mirrors the selected choice · 05:tap screenshot | 0.996 | 0.725–1.038 | within the noise |
| segmented control mirrors the selected choice · 05:tap tap | 0.925 | 0.854–1.032 | within the noise |
| segmented control mirrors the selected choice · 06:assert_ capabilities | 1.115 | 0.608–1.953 | within the noise |
| segmented control mirrors the selected choice · 06:assert_ query | 1.201 | 0.729–1.270 | within the noise |
| segmented control mirrors the selected choice · 06:assert_ screenshot | 0.997 | 0.653–1.060 | within the noise |
| segmented control mirrors the selected choice · 07:tap capabilities | 1.123 | 0.916–1.747 | within the noise |
| segmented control mirrors the selected choice · 07:tap notification_banner_frame | 1.781 | 0.870–3.024 | within the noise |
| segmented control mirrors the selected choice · 07:tap query | 1.118 | 0.793–1.173 | within the noise |
| segmented control mirrors the selected choice · 07:tap screenshot | 0.986 | 0.677–1.029 | within the noise |
| segmented control mirrors the selected choice · 07:tap tap | 0.978 | 0.903–1.017 | within the noise |

### Round trips per driver call

| key | ratio | ci95 | verdict |
|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap query | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 00:tap tap | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 01:wait query | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 02:scroll notification_banner_frame | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 02:scroll query | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 02:scroll scroll | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 03:wait query | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 04:assert_ query | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 05:tap query | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 05:tap tap | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 06:assert_ query | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 07:tap query | 1.000 | 1.000–1.000 | within the noise |
| segmented control mirrors the selected choice · 07:tap tap | 1.000 | 1.000–1.000 | within the noise |

### Transport round trip (s)

| key | ratio | ci95 | verdict |
|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap act | 0.976 | 0.950–1.070 | within the noise |
| segmented control mirrors the selected choice · 00:tap fetch_clock | 1.164 | 1.029–1.566 | slower |
| segmented control mirrors the selected choice · 00:tap fetch_hierarchy | 1.255 | 1.153–1.400 | slower |
| segmented control mirrors the selected choice · 01:wait fetch_hierarchy | 1.306 | 1.161–2.987 | slower |
| segmented control mirrors the selected choice · 02:scroll fetch_clock | 1.177 | 0.993–1.424 | within the noise |
| segmented control mirrors the selected choice · 02:scroll fetch_hierarchy | 1.010 | 0.997–1.600 | within the noise |
| segmented control mirrors the selected choice · 03:wait fetch_hierarchy | 1.009 | 1.001–29.238 | slower |
| segmented control mirrors the selected choice · 04:assert_ fetch_hierarchy | 1.536 | 0.168–12.723 | within the noise |
| segmented control mirrors the selected choice · 05:tap act | 0.935 | 0.857–1.010 | within the noise |
| segmented control mirrors the selected choice · 05:tap fetch_clock | 0.991 | 0.694–1.302 | within the noise |
| segmented control mirrors the selected choice · 05:tap fetch_hierarchy | 4.258 | 0.160–10.485 | within the noise |
| segmented control mirrors the selected choice · 06:assert_ fetch_hierarchy | 1.207 | 0.726–1.279 | within the noise |
| segmented control mirrors the selected choice · 07:tap act | 0.965 | 0.911–0.995 | faster |
| segmented control mirrors the selected choice · 07:tap fetch_clock | 0.865 | 0.689–1.020 | within the noise |
| segmented control mirrors the selected choice · 07:tap fetch_hierarchy | 1.128 | 0.769–1.192 | within the noise |

### Subprocess call (s)

| key | ratio | ci95 | verdict |
|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap screenshot_in_background | 1.019 | 0.905–1.330 | within the noise |
| segmented control mirrors the selected choice · 01:wait screenshot_in_background | 1.012 | 0.837–1.172 | within the noise |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell input swipe 540 1444 540 4 2618 | 1.001 | 0.997–1.003 | within the noise |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell wm size | 1.042 | 0.939–1.178 | within the noise |
| segmented control mirrors the selected choice · 02:scroll screenshot_in_background | 0.974 | 0.679–1.054 | within the noise |
| segmented control mirrors the selected choice · 03:wait screenshot_in_background | 0.945 | 0.622–1.002 | within the noise |
| segmented control mirrors the selected choice · 04:assert_ screenshot_in_background | 1.005 | 0.750–1.037 | within the noise |
| segmented control mirrors the selected choice · 05:tap screenshot_in_background | 1.004 | 0.604–1.072 | within the noise |
| segmented control mirrors the selected choice · 06:assert_ screenshot_in_background | 0.970 | 0.712–1.029 | within the noise |
| segmented control mirrors the selected choice · 07:tap screenshot_in_background | 0.973 | 0.692–1.050 | within the noise |

