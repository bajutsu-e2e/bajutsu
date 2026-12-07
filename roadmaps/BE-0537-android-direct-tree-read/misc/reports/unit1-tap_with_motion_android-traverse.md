# Step latency benchmark

- Scenario: `demos/showcase/scenarios/tap_with_motion_android.yaml` (sha256 `1e9e381a0466`)
- Host: macOS-27.2.1-arm64-arm-64bit-Mach-O (arm64)
- Variant `traverse`: commit `2f705b29c2457da0b8d8c003ea3b104fc3dc6968`, devices sdk_gphone64_arm64 (Android 14)

## Variant `traverse`

3 repetitions, 3 passed, 0 kept partial.

### Step duration (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait | 3 | 2.196 | 7.741 | 1.807 | 9.127 | 1.807–9.127 |
| taps land on a screen with off-target motion (android) · 01:wait | 3 | 2.695 | 10.231 | 1.133 | 12.115 | 1.133–12.115 |
| taps land on a screen with off-target motion (android) · 02:tap | 3 | 11.530 | 14.146 | 10.402 | 14.800 | 10.402–14.800 |
| taps land on a screen with off-target motion (android) · 03:tap | 3 | 13.310 | 20.119 | 10.084 | 21.821 | 10.084–21.821 |
| taps land on a screen with off-target motion (android) · 04:tap | 3 | 18.458 | 18.786 | 16.466 | 18.868 | 16.466–18.868 |
| taps land on a screen with off-target motion (android) · 05:tap | 3 | 18.023 | 19.347 | 15.240 | 19.678 | 15.240–19.678 |
| taps land on a screen with off-target motion (android) · 06:tap | 3 | 12.852 | 88.094 | 10.134 | 106.905 | 10.134–106.905 |
| taps land on a screen with off-target motion (android) · 07:wait | 3 | 4.662 | 5.581 | 1.783 | 5.811 | 1.783–5.811 |

### Driver call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 00:wait notification_banner_frame | 3 | 1.920 | 3.777 | 1.100 | 4.241 | 1.100–4.241 |
| taps land on a screen with off-target motion (android) · 00:wait query | 3 | 1.891 | 6.770 | 1.568 | 7.990 | 1.568–7.990 |
| taps land on a screen with off-target motion (android) · 00:wait screenshot | 3 | 0.305 | 0.970 | 0.237 | 1.137 | 0.237–1.137 |
| taps land on a screen with off-target motion (android) · 01:wait capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 01:wait notification_banner_frame | 3 | 3.052 | 3.783 | 0.968 | 3.966 | 0.968–3.966 |
| taps land on a screen with off-target motion (android) · 01:wait query | 3 | 2.344 | 9.696 | 0.912 | 11.533 | 0.912–11.533 |
| taps land on a screen with off-target motion (android) · 01:wait screenshot | 3 | 0.350 | 0.535 | 0.221 | 0.581 | 0.221–0.581 |
| taps land on a screen with off-target motion (android) · 02:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 02:tap notification_banner_frame | 3 | 1.009 | 1.053 | 0.332 | 1.064 | 0.332–1.064 |
| taps land on a screen with off-target motion (android) · 02:tap query | 3 | 2.734 | 4.965 | 1.923 | 5.522 | 1.923–5.522 |
| taps land on a screen with off-target motion (android) · 02:tap screenshot | 3 | 0.332 | 0.399 | 0.235 | 0.416 | 0.235–0.416 |
| taps land on a screen with off-target motion (android) · 02:tap tap | 3 | 9.765 | 9.791 | 9.212 | 9.798 | 9.212–9.798 |
| taps land on a screen with off-target motion (android) · 03:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 03:tap notification_banner_frame | 3 | 14.542 | 86.840 | 8.945 | 104.915 | 8.945–104.915 |
| taps land on a screen with off-target motion (android) · 03:tap query | 3 | 8.169 | 9.624 | 4.473 | 9.988 | 4.473–9.988 |
| taps land on a screen with off-target motion (android) · 03:tap screenshot | 3 | 0.247 | 0.251 | 0.172 | 0.252 | 0.172–0.252 |
| taps land on a screen with off-target motion (android) · 03:tap tap | 3 | 11.657 | 18.936 | 8.900 | 20.756 | 8.900–20.756 |
| taps land on a screen with off-target motion (android) · 04:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 04:tap notification_banner_frame | 3 | 9.410 | 9.519 | 0.000 | 9.546 | 0.000–9.546 |
| taps land on a screen with off-target motion (android) · 04:tap query | 3 | 14.141 | 17.030 | 6.262 | 17.752 | 6.262–17.752 |
| taps land on a screen with off-target motion (android) · 04:tap screenshot | 3 | 0.660 | 1.256 | 0.231 | 1.405 | 0.231–1.405 |
| taps land on a screen with off-target motion (android) · 04:tap tap | 3 | 11.183 | 12.847 | 9.398 | 13.263 | 9.398–13.263 |
| taps land on a screen with off-target motion (android) · 05:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 05:tap notification_banner_frame | 3 | 3.592 | 10.621 | 0.000 | 12.378 | 0.000–12.378 |
| taps land on a screen with off-target motion (android) · 05:tap query | 3 | 6.607 | 11.199 | 4.095 | 12.347 | 4.095–12.347 |
| taps land on a screen with off-target motion (android) · 05:tap screenshot | 3 | 0.208 | 0.236 | 0.114 | 0.243 | 0.114–0.243 |
| taps land on a screen with off-target motion (android) · 05:tap tap | 3 | 14.097 | 15.534 | 9.437 | 15.893 | 9.437–15.893 |
| taps land on a screen with off-target motion (android) · 06:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 06:tap notification_banner_frame | 3 | 14.749 | 24.468 | 0.000 | 26.898 | 0.000–26.898 |
| taps land on a screen with off-target motion (android) · 06:tap query | 3 | 5.619 | 7.272 | 2.590 | 7.685 | 2.590–7.685 |
| taps land on a screen with off-target motion (android) · 06:tap screenshot | 3 | 0.220 | 0.516 | 0.217 | 0.591 | 0.217–0.591 |
| taps land on a screen with off-target motion (android) · 06:tap tap | 3 | 10.318 | 85.532 | 9.037 | 104.336 | 9.037–104.336 |
| taps land on a screen with off-target motion (android) · 07:wait capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 07:wait notification_banner_frame | 3 | 0.996 | 1.581 | 0.000 | 1.727 | 0.000–1.727 |
| taps land on a screen with off-target motion (android) · 07:wait query | 3 | 3.679 | 5.085 | 1.154 | 5.437 | 1.154–5.437 |
| taps land on a screen with off-target motion (android) · 07:wait screenshot | 3 | 0.628 | 0.909 | 0.373 | 0.979 | 0.373–0.979 |

### Round trips per driver call

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 00:wait notification_banner_frame | 3 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 00:wait query | 3 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 00:wait screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 01:wait capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 01:wait notification_banner_frame | 3 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 01:wait query | 3 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 01:wait screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 02:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 02:tap notification_banner_frame | 3 | 4.000 | 4.000 | 1.000 | 4.000 | 1.000–4.000 |
| taps land on a screen with off-target motion (android) · 02:tap query | 3 | 8.000 | 8.000 | 8.000 | 8.000 | 8.000–8.000 |
| taps land on a screen with off-target motion (android) · 02:tap screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 02:tap tap | 3 | 24.000 | 26.400 | 9.000 | 27.000 | 9.000–27.000 |
| taps land on a screen with off-target motion (android) · 03:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 03:tap notification_banner_frame | 3 | 4.000 | 4.000 | 2.000 | 4.000 | 2.000–4.000 |
| taps land on a screen with off-target motion (android) · 03:tap query | 3 | 8.000 | 8.000 | 4.000 | 8.000 | 4.000–8.000 |
| taps land on a screen with off-target motion (android) · 03:tap screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 03:tap tap | 3 | 24.000 | 24.800 | 23.000 | 25.000 | 23.000–25.000 |
| taps land on a screen with off-target motion (android) · 04:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 04:tap notification_banner_frame | 3 | 4.000 | 4.000 | 0.000 | 4.000 | 0.000–4.000 |
| taps land on a screen with off-target motion (android) · 04:tap query | 3 | 8.000 | 8.000 | 0.000 | 8.000 | 0.000–8.000 |
| taps land on a screen with off-target motion (android) · 04:tap screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 04:tap tap | 3 | 13.000 | 21.800 | 0.000 | 24.000 | 0.000–24.000 |
| taps land on a screen with off-target motion (android) · 05:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 05:tap notification_banner_frame | 3 | 4.000 | 4.000 | 0.000 | 4.000 | 0.000–4.000 |
| taps land on a screen with off-target motion (android) · 05:tap query | 3 | 8.000 | 8.000 | 0.000 | 8.000 | 0.000–8.000 |
| taps land on a screen with off-target motion (android) · 05:tap screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 05:tap tap | 3 | 7.000 | 19.800 | 0.000 | 23.000 | 0.000–23.000 |
| taps land on a screen with off-target motion (android) · 06:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 06:tap notification_banner_frame | 3 | 4.000 | 4.000 | 0.000 | 4.000 | 0.000–4.000 |
| taps land on a screen with off-target motion (android) · 06:tap query | 3 | 8.000 | 8.000 | 0.000 | 8.000 | 0.000–8.000 |
| taps land on a screen with off-target motion (android) · 06:tap screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 06:tap tap | 3 | 7.000 | 19.000 | 0.000 | 22.000 | 0.000–22.000 |
| taps land on a screen with off-target motion (android) · 07:wait capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 07:wait notification_banner_frame | 3 | 4.000 | 4.000 | 0.000 | 4.000 | 0.000–4.000 |
| taps land on a screen with off-target motion (android) · 07:wait query | 3 | 4.000 | 4.000 | 0.000 | 4.000 | 0.000–4.000 |
| taps land on a screen with off-target motion (android) · 07:wait screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |

### Transport round trip (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait fetch_hierarchy | 3 | 3.809 | 10.546 | 2.668 | 12.230 | 2.668–12.230 |
| taps land on a screen with off-target motion (android) · 01:wait fetch_hierarchy | 3 | 5.394 | 13.477 | 1.879 | 15.498 | 1.879–15.498 |
| taps land on a screen with off-target motion (android) · 02:tap act | 3 | 1.029 | 1.148 | 0.985 | 1.177 | 0.985–1.177 |
| taps land on a screen with off-target motion (android) · 02:tap fetch_clock | 3 | 0.002 | 0.006 | 0.001 | 0.006 | 0.001–0.006 |
| taps land on a screen with off-target motion (android) · 02:tap fetch_hierarchy | 3 | 10.236 | 13.763 | 7.909 | 14.644 | 7.909–14.644 |
| taps land on a screen with off-target motion (android) · 03:tap act | 3 | 0.814 | 7.172 | 0.740 | 8.761 | 0.740–8.761 |
| taps land on a screen with off-target motion (android) · 03:tap fetch_clock | 3 | 0.001 | 0.070 | 0.001 | 0.087 | 0.001–0.087 |
| taps land on a screen with off-target motion (android) · 03:tap fetch_hierarchy | 3 | 28.849 | 46.036 | 24.782 | 50.333 | 24.782–50.333 |
| taps land on a screen with off-target motion (android) · 04:tap act | 2 | 1.180 | 1.488 | 0.794 | 1.565 | 0.794–1.565 |
| taps land on a screen with off-target motion (android) · 04:tap fetch_clock | 2 | 0.006 | 0.010 | 0.002 | 0.011 | 0.002–0.011 |
| taps land on a screen with off-target motion (android) · 04:tap fetch_hierarchy | 2 | 32.903 | 33.417 | 32.262 | 33.545 | 32.262–33.545 |
| taps land on a screen with off-target motion (android) · 05:tap act | 2 | 0.972 | 1.158 | 0.740 | 1.204 | 0.740–1.204 |
| taps land on a screen with off-target motion (android) · 05:tap fetch_clock | 2 | 0.033 | 0.054 | 0.007 | 0.059 | 0.007–0.059 |
| taps land on a screen with off-target motion (android) · 05:tap fetch_hierarchy | 2 | 26.981 | 35.117 | 16.812 | 37.151 | 16.812–37.151 |
| taps land on a screen with off-target motion (android) · 06:tap act | 2 | 1.165 | 1.523 | 0.718 | 1.613 | 0.718–1.613 |
| taps land on a screen with off-target motion (android) · 06:tap fetch_clock | 2 | 0.002 | 0.003 | 0.001 | 0.003 | 0.001–0.003 |
| taps land on a screen with off-target motion (android) · 06:tap fetch_hierarchy | 2 | 33.271 | 40.950 | 23.674 | 42.869 | 23.674–42.869 |
| taps land on a screen with off-target motion (android) · 07:wait fetch_hierarchy | 2 | 4.656 | 6.661 | 2.149 | 7.163 | 2.149–7.163 |

### Subprocess call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait screenshot_in_background | 3 | 0.373 | 0.470 | 0.245 | 0.494 | 0.245–0.494 |
| taps land on a screen with off-target motion (android) · 01:wait screenshot_in_background | 3 | 0.379 | 0.379 | 0.239 | 0.379 | 0.239–0.379 |
| taps land on a screen with off-target motion (android) · 02:tap screenshot_in_background | 3 | 0.226 | 0.235 | 0.192 | 0.237 | 0.192–0.237 |
| taps land on a screen with off-target motion (android) · 03:tap adb -s emulator-5586 exec-out uiautomator dump /dev/tty | 1 | 71.356 | 71.356 | 71.356 | 71.356 | 71.356–71.356 |
| taps land on a screen with off-target motion (android) · 03:tap screenshot_in_background | 3 | 0.469 | 2.784 | 0.210 | 3.362 | 0.210–3.362 |
| taps land on a screen with off-target motion (android) · 04:tap adb -s emulator-5586 exec-out uiautomator dump /dev/tty | 1 | 19.072 | 19.072 | 19.072 | 19.072 | 19.072–19.072 |
| taps land on a screen with off-target motion (android) · 04:tap adb -s emulator-5586 shell input tap 136 238 | 1 | 0.034 | 0.034 | 0.034 | 0.034 | 0.034–0.034 |
| taps land on a screen with off-target motion (android) · 04:tap screenshot_in_background | 3 | 0.254 | 0.459 | 0.147 | 0.510 | 0.147–0.510 |
| taps land on a screen with off-target motion (android) · 05:tap adb -s emulator-5586 exec-out uiautomator dump /dev/tty | 1 | 19.330 | 19.330 | 19.330 | 19.330 | 19.330–19.330 |
| taps land on a screen with off-target motion (android) · 05:tap adb -s emulator-5586 shell input tap 136 238 | 1 | 0.038 | 0.038 | 0.038 | 0.038 | 0.038–0.038 |
| taps land on a screen with off-target motion (android) · 05:tap screenshot_in_background | 3 | 0.196 | 0.633 | 0.187 | 0.742 | 0.187–0.742 |
| taps land on a screen with off-target motion (android) · 06:tap adb -s emulator-5586 exec-out uiautomator dump /dev/tty | 1 | 108.858 | 108.858 | 108.858 | 108.858 | 108.858–108.858 |
| taps land on a screen with off-target motion (android) · 06:tap adb -s emulator-5586 shell input tap 136 238 | 1 | 0.325 | 0.325 | 0.325 | 0.325 | 0.325–0.325 |
| taps land on a screen with off-target motion (android) · 06:tap screenshot_in_background | 3 | 0.492 | 0.867 | 0.301 | 0.961 | 0.301–0.961 |
| taps land on a screen with off-target motion (android) · 07:wait adb -s emulator-5586 exec-out uiautomator dump /dev/tty | 1 | 3.679 | 3.679 | 3.679 | 3.679 | 3.679–3.679 |
| taps land on a screen with off-target motion (android) · 07:wait screenshot_in_background | 3 | 0.284 | 3.217 | 0.254 | 3.951 | 0.254–3.951 |

