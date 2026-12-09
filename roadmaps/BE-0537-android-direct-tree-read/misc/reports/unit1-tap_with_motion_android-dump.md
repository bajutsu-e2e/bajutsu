# Step latency benchmark

- Scenario: `demos/showcase/scenarios/tap_with_motion_android.yaml` (sha256 `1e9e381a0466`)
- Host: macOS-27.2.1-arm64-arm-64bit-Mach-O (arm64)
- Variant `dump`: commit `2f705b29c2457da0b8d8c003ea3b104fc3dc6968`, devices sdk_gphone64_arm64 (Android 14)

## Variant `dump`

3 repetitions, 2 passed, 0 kept partial.

### Step duration (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait | 2 | 1.363 | 2.132 | 0.401 | 2.324 | 0.401–2.324 |
| taps land on a screen with off-target motion (android) · 01:wait | 2 | 2.297 | 3.004 | 1.414 | 3.180 | 1.414–3.180 |
| taps land on a screen with off-target motion (android) · 02:tap | 2 | 11.609 | 12.112 | 10.980 | 12.238 | 10.980–12.238 |
| taps land on a screen with off-target motion (android) · 03:tap | 2 | 12.444 | 13.868 | 10.664 | 14.224 | 10.664–14.224 |
| taps land on a screen with off-target motion (android) · 04:tap | 2 | 19.272 | 19.635 | 18.818 | 19.725 | 18.818–19.725 |
| taps land on a screen with off-target motion (android) · 05:tap | 2 | 16.094 | 20.407 | 10.702 | 21.485 | 10.702–21.485 |
| taps land on a screen with off-target motion (android) · 06:tap | 2 | 15.318 | 17.957 | 12.020 | 18.617 | 12.020–18.617 |
| taps land on a screen with off-target motion (android) · 07:wait | 2 | 5.855 | 8.651 | 2.359 | 9.350 | 2.359–9.350 |

### Driver call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait capabilities | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 00:wait notification_banner_frame | 2 | 1.948 | 2.641 | 1.082 | 2.814 | 1.082–2.814 |
| taps land on a screen with off-target motion (android) · 00:wait query | 2 | 1.089 | 1.861 | 0.123 | 2.054 | 0.123–2.054 |
| taps land on a screen with off-target motion (android) · 00:wait screenshot | 2 | 0.273 | 0.277 | 0.269 | 0.278 | 0.269–0.278 |
| taps land on a screen with off-target motion (android) · 01:wait capabilities | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 01:wait notification_banner_frame | 2 | 1.336 | 1.459 | 1.181 | 1.490 | 1.181–1.490 |
| taps land on a screen with off-target motion (android) · 01:wait query | 2 | 2.035 | 2.742 | 1.151 | 2.919 | 1.151–2.919 |
| taps land on a screen with off-target motion (android) · 01:wait screenshot | 2 | 0.261 | 0.262 | 0.260 | 0.262 | 0.260–0.262 |
| taps land on a screen with off-target motion (android) · 02:tap capabilities | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 02:tap notification_banner_frame | 2 | 0.741 | 0.831 | 0.629 | 0.854 | 0.629–0.854 |
| taps land on a screen with off-target motion (android) · 02:tap query | 2 | 2.717 | 3.079 | 2.264 | 3.170 | 2.264–3.170 |
| taps land on a screen with off-target motion (android) · 02:tap screenshot | 2 | 0.289 | 0.370 | 0.186 | 0.391 | 0.186–0.391 |
| taps land on a screen with off-target motion (android) · 02:tap tap | 2 | 9.736 | 9.777 | 9.685 | 9.787 | 9.685–9.787 |
| taps land on a screen with off-target motion (android) · 03:tap capabilities | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 03:tap notification_banner_frame | 2 | 28.760 | 44.039 | 9.662 | 47.858 | 9.662–47.858 |
| taps land on a screen with off-target motion (android) · 03:tap query | 2 | 17.884 | 23.627 | 10.705 | 25.063 | 10.705–25.063 |
| taps land on a screen with off-target motion (android) · 03:tap screenshot | 2 | 0.234 | 0.252 | 0.213 | 0.256 | 0.213–0.256 |
| taps land on a screen with off-target motion (android) · 03:tap tap | 2 | 10.836 | 12.054 | 9.314 | 12.358 | 9.314–12.358 |
| taps land on a screen with off-target motion (android) · 04:tap capabilities | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 04:tap notification_banner_frame | 2 | 4.654 | 8.377 | 0.000 | 9.307 | 0.000–9.307 |
| taps land on a screen with off-target motion (android) · 04:tap query | 2 | 9.996 | 13.146 | 6.059 | 13.933 | 6.059–13.933 |
| taps land on a screen with off-target motion (android) · 04:tap screenshot | 2 | 0.644 | 0.956 | 0.254 | 1.034 | 0.254–1.034 |
| taps land on a screen with off-target motion (android) · 04:tap tap | 2 | 11.955 | 14.206 | 9.141 | 14.769 | 9.141–14.769 |
| taps land on a screen with off-target motion (android) · 05:tap capabilities | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 05:tap notification_banner_frame | 2 | 5.193 | 9.348 | 0.000 | 10.386 | 0.000–10.386 |
| taps land on a screen with off-target motion (android) · 05:tap query | 2 | 7.044 | 9.203 | 4.345 | 9.742 | 4.345–9.742 |
| taps land on a screen with off-target motion (android) · 05:tap screenshot | 2 | 0.249 | 0.251 | 0.248 | 0.251 | 0.248–0.251 |
| taps land on a screen with off-target motion (android) · 05:tap tap | 2 | 14.245 | 18.131 | 9.388 | 19.102 | 9.388–19.102 |
| taps land on a screen with off-target motion (android) · 06:tap capabilities | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 06:tap notification_banner_frame | 2 | 4.863 | 8.753 | 0.000 | 9.725 | 0.000–9.725 |
| taps land on a screen with off-target motion (android) · 06:tap query | 2 | 7.724 | 10.327 | 4.470 | 10.978 | 4.470–10.978 |
| taps land on a screen with off-target motion (android) · 06:tap screenshot | 2 | 0.287 | 0.305 | 0.266 | 0.309 | 0.266–0.309 |
| taps land on a screen with off-target motion (android) · 06:tap tap | 2 | 13.159 | 15.495 | 10.240 | 16.079 | 10.240–16.079 |
| taps land on a screen with off-target motion (android) · 07:wait capabilities | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 07:wait notification_banner_frame | 2 | 1.076 | 1.937 | 0.000 | 2.152 | 0.000–2.152 |
| taps land on a screen with off-target motion (android) · 07:wait query | 2 | 5.620 | 8.412 | 2.130 | 9.110 | 2.130–9.110 |
| taps land on a screen with off-target motion (android) · 07:wait screenshot | 2 | 0.234 | 0.238 | 0.228 | 0.239 | 0.228–0.239 |

### Round trips per driver call

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait capabilities | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 00:wait notification_banner_frame | 2 | 3.500 | 3.900 | 3.000 | 4.000 | 3.000–4.000 |
| taps land on a screen with off-target motion (android) · 00:wait query | 2 | 2.500 | 3.700 | 1.000 | 4.000 | 1.000–4.000 |
| taps land on a screen with off-target motion (android) · 00:wait screenshot | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 01:wait capabilities | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 01:wait notification_banner_frame | 2 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 01:wait query | 2 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 01:wait screenshot | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 02:tap capabilities | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 02:tap notification_banner_frame | 2 | 2.500 | 2.900 | 2.000 | 3.000 | 2.000–3.000 |
| taps land on a screen with off-target motion (android) · 02:tap query | 2 | 8.000 | 8.000 | 8.000 | 8.000 | 8.000–8.000 |
| taps land on a screen with off-target motion (android) · 02:tap screenshot | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 02:tap tap | 2 | 20.000 | 20.800 | 19.000 | 21.000 | 19.000–21.000 |
| taps land on a screen with off-target motion (android) · 03:tap capabilities | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 03:tap notification_banner_frame | 2 | 2.500 | 3.700 | 1.000 | 4.000 | 1.000–4.000 |
| taps land on a screen with off-target motion (android) · 03:tap query | 2 | 6.000 | 7.600 | 4.000 | 8.000 | 4.000–8.000 |
| taps land on a screen with off-target motion (android) · 03:tap screenshot | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 03:tap tap | 2 | 19.000 | 19.800 | 18.000 | 20.000 | 18.000–20.000 |
| taps land on a screen with off-target motion (android) · 04:tap capabilities | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 04:tap notification_banner_frame | 2 | 2.000 | 3.600 | 0.000 | 4.000 | 0.000–4.000 |
| taps land on a screen with off-target motion (android) · 04:tap query | 2 | 4.000 | 7.200 | 0.000 | 8.000 | 0.000–8.000 |
| taps land on a screen with off-target motion (android) · 04:tap screenshot | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 04:tap tap | 2 | 10.000 | 18.000 | 0.000 | 20.000 | 0.000–20.000 |
| taps land on a screen with off-target motion (android) · 05:tap capabilities | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 05:tap notification_banner_frame | 2 | 2.000 | 3.600 | 0.000 | 4.000 | 0.000–4.000 |
| taps land on a screen with off-target motion (android) · 05:tap query | 2 | 4.000 | 7.200 | 0.000 | 8.000 | 0.000–8.000 |
| taps land on a screen with off-target motion (android) · 05:tap screenshot | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 05:tap tap | 2 | 11.000 | 19.800 | 0.000 | 22.000 | 0.000–22.000 |
| taps land on a screen with off-target motion (android) · 06:tap capabilities | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 06:tap notification_banner_frame | 2 | 2.000 | 3.600 | 0.000 | 4.000 | 0.000–4.000 |
| taps land on a screen with off-target motion (android) · 06:tap query | 2 | 4.000 | 7.200 | 0.000 | 8.000 | 0.000–8.000 |
| taps land on a screen with off-target motion (android) · 06:tap screenshot | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 06:tap tap | 2 | 11.500 | 20.700 | 0.000 | 23.000 | 0.000–23.000 |
| taps land on a screen with off-target motion (android) · 07:wait capabilities | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 07:wait notification_banner_frame | 2 | 0.500 | 0.900 | 0.000 | 1.000 | 0.000–1.000 |
| taps land on a screen with off-target motion (android) · 07:wait query | 2 | 2.000 | 3.600 | 0.000 | 4.000 | 0.000–4.000 |
| taps land on a screen with off-target motion (android) · 07:wait screenshot | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |

### Transport round trip (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait fetch_hierarchy | 2 | 3.036 | 4.501 | 1.205 | 4.867 | 1.205–4.867 |
| taps land on a screen with off-target motion (android) · 01:wait fetch_hierarchy | 2 | 3.370 | 3.953 | 2.640 | 4.099 | 2.640–4.099 |
| taps land on a screen with off-target motion (android) · 02:tap act | 2 | 1.158 | 1.199 | 1.107 | 1.209 | 1.107–1.209 |
| taps land on a screen with off-target motion (android) · 02:tap fetch_clock | 2 | 0.002 | 0.004 | 0.001 | 0.004 | 0.001–0.004 |
| taps land on a screen with off-target motion (android) · 02:tap fetch_hierarchy | 2 | 10.263 | 10.632 | 9.802 | 10.724 | 9.802–10.724 |
| taps land on a screen with off-target motion (android) · 03:tap act | 2 | 2.165 | 3.353 | 0.679 | 3.651 | 0.679–3.651 |
| taps land on a screen with off-target motion (android) · 03:tap fetch_clock | 2 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| taps land on a screen with off-target motion (android) · 03:tap fetch_hierarchy | 2 | 37.471 | 45.502 | 27.432 | 47.509 | 27.432–47.509 |
| taps land on a screen with off-target motion (android) · 04:tap act | 1 | 0.720 | 0.720 | 0.720 | 0.720 | 0.720–0.720 |
| taps land on a screen with off-target motion (android) · 04:tap fetch_clock | 1 | 0.002 | 0.002 | 0.002 | 0.002 | 0.002–0.002 |
| taps land on a screen with off-target motion (android) · 04:tap fetch_hierarchy | 1 | 29.901 | 29.901 | 29.901 | 29.901 | 29.901–29.901 |
| taps land on a screen with off-target motion (android) · 05:tap act | 1 | 0.721 | 0.721 | 0.721 | 0.721 | 0.721–0.721 |
| taps land on a screen with off-target motion (android) · 05:tap fetch_clock | 1 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| taps land on a screen with off-target motion (android) · 05:tap fetch_hierarchy | 1 | 26.845 | 26.845 | 26.845 | 26.845 | 26.845–26.845 |
| taps land on a screen with off-target motion (android) · 06:tap act | 1 | 0.719 | 0.719 | 0.719 | 0.719 | 0.719–0.719 |
| taps land on a screen with off-target motion (android) · 06:tap fetch_clock | 1 | 0.004 | 0.004 | 0.004 | 0.004 | 0.004–0.004 |
| taps land on a screen with off-target motion (android) · 06:tap fetch_hierarchy | 1 | 28.148 | 28.148 | 28.148 | 28.148 | 28.148–28.148 |
| taps land on a screen with off-target motion (android) · 07:wait fetch_hierarchy | 1 | 11.261 | 11.261 | 11.261 | 11.261 | 11.261–11.261 |

### Subprocess call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait screenshot_in_background | 2 | 0.246 | 0.247 | 0.243 | 0.248 | 0.243–0.248 |
| taps land on a screen with off-target motion (android) · 01:wait screenshot_in_background | 2 | 0.350 | 0.460 | 0.212 | 0.487 | 0.212–0.487 |
| taps land on a screen with off-target motion (android) · 02:tap screenshot_in_background | 2 | 0.256 | 0.279 | 0.227 | 0.284 | 0.227–0.284 |
| taps land on a screen with off-target motion (android) · 03:tap adb -s emulator-5586 exec-out uiautomator dump /dev/tty | 1 | 32.310 | 32.310 | 32.310 | 32.310 | 32.310–32.310 |
| taps land on a screen with off-target motion (android) · 03:tap screenshot_in_background | 2 | 3.777 | 6.602 | 0.247 | 7.308 | 0.247–7.308 |
| taps land on a screen with off-target motion (android) · 04:tap adb -s emulator-5586 exec-out uiautomator dump /dev/tty | 1 | 20.354 | 20.354 | 20.354 | 20.354 | 20.354–20.354 |
| taps land on a screen with off-target motion (android) · 04:tap adb -s emulator-5586 shell input tap 136 238 | 1 | 0.054 | 0.054 | 0.054 | 0.054 | 0.054–0.054 |
| taps land on a screen with off-target motion (android) · 04:tap screenshot_in_background | 2 | 0.290 | 0.328 | 0.244 | 0.337 | 0.244–0.337 |
| taps land on a screen with off-target motion (android) · 05:tap adb -s emulator-5586 exec-out uiautomator dump /dev/tty | 1 | 22.763 | 22.763 | 22.763 | 22.763 | 22.763–22.763 |
| taps land on a screen with off-target motion (android) · 05:tap adb -s emulator-5586 shell input tap 136 238 | 1 | 0.057 | 0.057 | 0.057 | 0.057 | 0.057–0.057 |
| taps land on a screen with off-target motion (android) · 05:tap screenshot_in_background | 2 | 0.326 | 0.359 | 0.285 | 0.367 | 0.285–0.367 |
| taps land on a screen with off-target motion (android) · 06:tap adb -s emulator-5586 exec-out uiautomator dump /dev/tty | 1 | 19.858 | 19.858 | 19.858 | 19.858 | 19.858–19.858 |
| taps land on a screen with off-target motion (android) · 06:tap adb -s emulator-5586 shell input tap 136 238 | 1 | 0.072 | 0.072 | 0.072 | 0.072 | 0.072–0.072 |
| taps land on a screen with off-target motion (android) · 06:tap screenshot_in_background | 2 | 0.342 | 0.425 | 0.237 | 0.446 | 0.237–0.446 |
| taps land on a screen with off-target motion (android) · 07:wait adb -s emulator-5586 exec-out uiautomator dump /dev/tty | 1 | 2.129 | 2.129 | 2.129 | 2.129 | 2.129–2.129 |
| taps land on a screen with off-target motion (android) · 07:wait screenshot_in_background | 2 | 0.240 | 0.249 | 0.229 | 0.251 | 0.229–0.251 |

