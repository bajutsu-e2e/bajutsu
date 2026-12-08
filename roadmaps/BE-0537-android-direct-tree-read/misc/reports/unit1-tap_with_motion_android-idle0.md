# Step latency benchmark

- Scenario: `demos/showcase/scenarios/tap_with_motion_android.yaml` (sha256 `1e9e381a0466`)
- Host: macOS-27.2.1-arm64-arm-64bit-Mach-O (arm64)
- Variant `idle0`: commit `2f705b29c2457da0b8d8c003ea3b104fc3dc6968`, devices sdk_gphone64_arm64 (Android 14)

## Variant `idle0`

3 repetitions, 3 passed, 0 kept partial.

### Step duration (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait | 3 | 1.516 | 3.160 | 1.495 | 3.571 | 1.495–3.571 |
| taps land on a screen with off-target motion (android) · 01:wait | 3 | 1.041 | 1.178 | 0.576 | 1.212 | 0.576–1.212 |
| taps land on a screen with off-target motion (android) · 02:tap | 3 | 11.547 | 11.928 | 10.004 | 12.023 | 10.004–12.023 |
| taps land on a screen with off-target motion (android) · 03:tap | 3 | 11.414 | 51.152 | 10.774 | 61.086 | 10.774–61.086 |
| taps land on a screen with off-target motion (android) · 04:tap | 3 | 18.321 | 19.698 | 11.628 | 20.042 | 11.628–20.042 |
| taps land on a screen with off-target motion (android) · 05:tap | 3 | 19.555 | 34.417 | 10.317 | 38.133 | 10.317–38.133 |
| taps land on a screen with off-target motion (android) · 06:tap | 3 | 10.507 | 20.392 | 10.003 | 22.864 | 10.003–22.864 |
| taps land on a screen with off-target motion (android) · 07:wait | 3 | 6.618 | 7.363 | 3.920 | 7.549 | 3.920–7.549 |

### Driver call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 00:wait notification_banner_frame | 3 | 1.246 | 1.697 | 0.942 | 1.810 | 0.942–1.810 |
| taps land on a screen with off-target motion (android) · 00:wait query | 3 | 1.285 | 2.702 | 1.282 | 3.056 | 1.282–3.056 |
| taps land on a screen with off-target motion (android) · 00:wait screenshot | 3 | 0.233 | 0.457 | 0.209 | 0.513 | 0.209–0.513 |
| taps land on a screen with off-target motion (android) · 01:wait capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 01:wait notification_banner_frame | 3 | 1.236 | 1.867 | 1.042 | 2.024 | 1.042–2.024 |
| taps land on a screen with off-target motion (android) · 01:wait query | 3 | 0.884 | 0.959 | 0.341 | 0.977 | 0.341–0.977 |
| taps land on a screen with off-target motion (android) · 01:wait screenshot | 3 | 0.233 | 0.234 | 0.156 | 0.234 | 0.156–0.234 |
| taps land on a screen with off-target motion (android) · 02:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 02:tap notification_banner_frame | 3 | 1.133 | 10.982 | 0.904 | 13.444 | 0.904–13.444 |
| taps land on a screen with off-target motion (android) · 02:tap query | 3 | 3.869 | 57.066 | 1.686 | 70.365 | 1.686–70.365 |
| taps land on a screen with off-target motion (android) · 02:tap screenshot | 3 | 0.241 | 0.247 | 0.236 | 0.249 | 0.236–0.249 |
| taps land on a screen with off-target motion (android) · 02:tap tap | 3 | 9.901 | 10.086 | 8.899 | 10.133 | 8.899–10.133 |
| taps land on a screen with off-target motion (android) · 03:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 03:tap notification_banner_frame | 3 | 8.780 | 9.084 | 0.000 | 9.159 | 0.000–9.159 |
| taps land on a screen with off-target motion (android) · 03:tap query | 3 | 15.354 | 21.918 | 10.132 | 23.559 | 10.132–23.559 |
| taps land on a screen with off-target motion (android) · 03:tap screenshot | 3 | 0.229 | 7.669 | 0.210 | 9.529 | 0.210–9.529 |
| taps land on a screen with off-target motion (android) · 03:tap tap | 3 | 9.427 | 26.531 | 9.350 | 30.807 | 9.350–30.807 |
| taps land on a screen with off-target motion (android) · 04:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 04:tap notification_banner_frame | 3 | 9.153 | 10.337 | 0.000 | 10.633 | 0.000–10.633 |
| taps land on a screen with off-target motion (android) · 04:tap query | 3 | 9.967 | 11.459 | 5.083 | 11.832 | 5.083–11.832 |
| taps land on a screen with off-target motion (android) · 04:tap screenshot | 3 | 0.302 | 0.702 | 0.219 | 0.801 | 0.219–0.801 |
| taps land on a screen with off-target motion (android) · 04:tap tap | 3 | 9.792 | 15.476 | 9.265 | 16.898 | 9.265–16.898 |
| taps land on a screen with off-target motion (android) · 05:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 05:tap notification_banner_frame | 3 | 3.865 | 4.307 | 0.000 | 4.418 | 0.000–4.418 |
| taps land on a screen with off-target motion (android) · 05:tap query | 3 | 11.111 | 12.589 | 1.701 | 12.958 | 1.701–12.958 |
| taps land on a screen with off-target motion (android) · 05:tap screenshot | 3 | 0.264 | 3.754 | 0.241 | 4.626 | 0.241–4.626 |
| taps land on a screen with off-target motion (android) · 05:tap tap | 3 | 9.388 | 20.561 | 9.213 | 23.354 | 9.213–23.354 |
| taps land on a screen with off-target motion (android) · 06:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 06:tap notification_banner_frame | 3 | 9.039 | 9.105 | 0.000 | 9.121 | 0.000–9.121 |
| taps land on a screen with off-target motion (android) · 06:tap query | 3 | 9.690 | 10.325 | 3.126 | 10.483 | 3.126–10.483 |
| taps land on a screen with off-target motion (android) · 06:tap screenshot | 3 | 0.218 | 0.260 | 0.202 | 0.271 | 0.202–0.271 |
| taps land on a screen with off-target motion (android) · 06:tap tap | 3 | 9.101 | 18.148 | 8.959 | 20.409 | 8.959–20.409 |
| taps land on a screen with off-target motion (android) · 07:wait capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 07:wait notification_banner_frame | 3 | 0.640 | 0.872 | 0.000 | 0.930 | 0.000–0.930 |
| taps land on a screen with off-target motion (android) · 07:wait query | 3 | 3.968 | 6.660 | 3.686 | 7.333 | 3.686–7.333 |
| taps land on a screen with off-target motion (android) · 07:wait screenshot | 3 | 0.232 | 2.164 | 0.215 | 2.647 | 0.215–2.647 |

### Round trips per driver call

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 00:wait notification_banner_frame | 3 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 00:wait query | 3 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 00:wait screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 01:wait capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 01:wait notification_banner_frame | 3 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 01:wait query | 3 | 4.000 | 4.000 | 1.000 | 4.000 | 1.000–4.000 |
| taps land on a screen with off-target motion (android) · 01:wait screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 02:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 02:tap notification_banner_frame | 3 | 4.000 | 4.000 | 1.000 | 4.000 | 1.000–4.000 |
| taps land on a screen with off-target motion (android) · 02:tap query | 3 | 8.000 | 8.000 | 7.000 | 8.000 | 7.000–8.000 |
| taps land on a screen with off-target motion (android) · 02:tap screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 02:tap tap | 3 | 19.000 | 23.000 | 19.000 | 24.000 | 19.000–24.000 |
| taps land on a screen with off-target motion (android) · 03:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 03:tap notification_banner_frame | 3 | 4.000 | 4.000 | 0.000 | 4.000 | 0.000–4.000 |
| taps land on a screen with off-target motion (android) · 03:tap query | 3 | 8.000 | 8.000 | 0.000 | 8.000 | 0.000–8.000 |
| taps land on a screen with off-target motion (android) · 03:tap screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 03:tap tap | 3 | 24.000 | 24.800 | 0.000 | 25.000 | 0.000–25.000 |
| taps land on a screen with off-target motion (android) · 04:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 04:tap notification_banner_frame | 3 | 4.000 | 4.000 | 0.000 | 4.000 | 0.000–4.000 |
| taps land on a screen with off-target motion (android) · 04:tap query | 3 | 8.000 | 8.000 | 0.000 | 8.000 | 0.000–8.000 |
| taps land on a screen with off-target motion (android) · 04:tap screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 04:tap tap | 3 | 11.000 | 23.800 | 0.000 | 27.000 | 0.000–27.000 |
| taps land on a screen with off-target motion (android) · 05:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 05:tap notification_banner_frame | 3 | 4.000 | 4.000 | 0.000 | 4.000 | 0.000–4.000 |
| taps land on a screen with off-target motion (android) · 05:tap query | 3 | 8.000 | 8.000 | 0.000 | 8.000 | 0.000–8.000 |
| taps land on a screen with off-target motion (android) · 05:tap screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 05:tap tap | 3 | 26.000 | 26.800 | 0.000 | 27.000 | 0.000–27.000 |
| taps land on a screen with off-target motion (android) · 06:tap capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 06:tap notification_banner_frame | 3 | 4.000 | 4.000 | 0.000 | 4.000 | 0.000–4.000 |
| taps land on a screen with off-target motion (android) · 06:tap query | 3 | 5.000 | 7.400 | 0.000 | 8.000 | 0.000–8.000 |
| taps land on a screen with off-target motion (android) · 06:tap screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 06:tap tap | 3 | 21.000 | 25.800 | 0.000 | 27.000 | 0.000–27.000 |
| taps land on a screen with off-target motion (android) · 07:wait capabilities | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 07:wait notification_banner_frame | 3 | 4.000 | 4.000 | 0.000 | 4.000 | 0.000–4.000 |
| taps land on a screen with off-target motion (android) · 07:wait query | 3 | 4.000 | 4.000 | 0.000 | 4.000 | 0.000–4.000 |
| taps land on a screen with off-target motion (android) · 07:wait screenshot | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |

### Transport round trip (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait fetch_hierarchy | 3 | 2.529 | 4.398 | 2.223 | 4.865 | 2.223–4.865 |
| taps land on a screen with off-target motion (android) · 01:wait fetch_hierarchy | 3 | 2.018 | 2.730 | 1.576 | 2.908 | 1.576–2.908 |
| taps land on a screen with off-target motion (android) · 02:tap act | 3 | 0.648 | 1.515 | 0.538 | 1.732 | 0.538–1.732 |
| taps land on a screen with off-target motion (android) · 02:tap fetch_clock | 3 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| taps land on a screen with off-target motion (android) · 02:tap fetch_hierarchy | 3 | 12.534 | 57.632 | 8.718 | 68.907 | 8.718–68.907 |
| taps land on a screen with off-target motion (android) · 03:tap act | 2 | 0.790 | 0.816 | 0.758 | 0.822 | 0.758–0.822 |
| taps land on a screen with off-target motion (android) · 03:tap fetch_clock | 2 | 0.002 | 0.002 | 0.001 | 0.003 | 0.001–0.003 |
| taps land on a screen with off-target motion (android) · 03:tap fetch_hierarchy | 2 | 28.027 | 30.250 | 25.249 | 30.806 | 25.249–30.806 |
| taps land on a screen with off-target motion (android) · 04:tap act | 2 | 0.910 | 1.042 | 0.745 | 1.075 | 0.745–1.075 |
| taps land on a screen with off-target motion (android) · 04:tap fetch_clock | 2 | 0.013 | 0.023 | 0.001 | 0.026 | 0.001–0.026 |
| taps land on a screen with off-target motion (android) · 04:tap fetch_hierarchy | 2 | 27.706 | 29.790 | 25.101 | 30.311 | 25.101–30.311 |
| taps land on a screen with off-target motion (android) · 05:tap act | 2 | 0.732 | 0.764 | 0.692 | 0.772 | 0.692–0.772 |
| taps land on a screen with off-target motion (android) · 05:tap fetch_clock | 2 | 0.001 | 0.002 | 0.001 | 0.002 | 0.001–0.002 |
| taps land on a screen with off-target motion (android) · 05:tap fetch_hierarchy | 2 | 16.617 | 20.290 | 12.026 | 21.208 | 12.026–21.208 |
| taps land on a screen with off-target motion (android) · 06:tap act | 2 | 0.705 | 0.706 | 0.703 | 0.707 | 0.703–0.707 |
| taps land on a screen with off-target motion (android) · 06:tap fetch_clock | 2 | 0.002 | 0.003 | 0.001 | 0.003 | 0.001–0.003 |
| taps land on a screen with off-target motion (android) · 06:tap fetch_hierarchy | 2 | 21.984 | 25.267 | 17.879 | 26.088 | 17.879–26.088 |
| taps land on a screen with off-target motion (android) · 07:wait fetch_hierarchy | 2 | 6.293 | 7.868 | 4.323 | 8.262 | 4.323–8.262 |

### Subprocess call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait screenshot_in_background | 3 | 0.224 | 0.249 | 0.156 | 0.256 | 0.156–0.256 |
| taps land on a screen with off-target motion (android) · 01:wait screenshot_in_background | 3 | 0.251 | 0.255 | 0.238 | 0.256 | 0.238–0.256 |
| taps land on a screen with off-target motion (android) · 02:tap adb -s emulator-5586 exec-out uiautomator dump /dev/tty | 1 | 21.593 | 21.593 | 21.593 | 21.593 | 21.593–21.593 |
| taps land on a screen with off-target motion (android) · 02:tap screenshot_in_background | 3 | 0.259 | 0.281 | 0.194 | 0.287 | 0.194–0.287 |
| taps land on a screen with off-target motion (android) · 03:tap adb -s emulator-5586 exec-out uiautomator dump /dev/tty | 1 | 52.482 | 52.482 | 52.482 | 52.482 | 52.482–52.482 |
| taps land on a screen with off-target motion (android) · 03:tap adb -s emulator-5586 shell input tap 136 238 | 1 | 1.413 | 1.413 | 1.413 | 1.413 | 1.413–1.413 |
| taps land on a screen with off-target motion (android) · 03:tap screenshot_in_background | 3 | 0.231 | 0.758 | 0.196 | 0.889 | 0.196–0.889 |
| taps land on a screen with off-target motion (android) · 04:tap adb -s emulator-5586 exec-out uiautomator dump /dev/tty | 1 | 21.321 | 21.321 | 21.321 | 21.321 | 21.321–21.321 |
| taps land on a screen with off-target motion (android) · 04:tap adb -s emulator-5586 shell input tap 136 238 | 1 | 0.025 | 0.025 | 0.025 | 0.025 | 0.025–0.025 |
| taps land on a screen with off-target motion (android) · 04:tap screenshot_in_background | 3 | 0.235 | 0.251 | 0.114 | 0.254 | 0.114–0.254 |
| taps land on a screen with off-target motion (android) · 05:tap adb -s emulator-5586 exec-out uiautomator dump /dev/tty | 1 | 35.555 | 35.555 | 35.555 | 35.555 | 35.555–35.555 |
| taps land on a screen with off-target motion (android) · 05:tap adb -s emulator-5586 shell input tap 136 238 | 1 | 0.066 | 0.066 | 0.066 | 0.066 | 0.066–0.066 |
| taps land on a screen with off-target motion (android) · 05:tap screenshot_in_background | 3 | 0.253 | 0.706 | 0.229 | 0.819 | 0.229–0.819 |
| taps land on a screen with off-target motion (android) · 06:tap adb -s emulator-5586 exec-out uiautomator dump /dev/tty | 1 | 28.736 | 28.736 | 28.736 | 28.736 | 28.736–28.736 |
| taps land on a screen with off-target motion (android) · 06:tap adb -s emulator-5586 shell input tap 136 238 | 1 | 0.720 | 0.720 | 0.720 | 0.720 | 0.720–0.720 |
| taps land on a screen with off-target motion (android) · 06:tap screenshot_in_background | 3 | 0.249 | 3.251 | 0.217 | 4.001 | 0.217–4.001 |
| taps land on a screen with off-target motion (android) · 07:wait adb -s emulator-5586 exec-out uiautomator dump /dev/tty | 1 | 3.968 | 3.968 | 3.968 | 3.968 | 3.968–3.968 |
| taps land on a screen with off-target motion (android) · 07:wait screenshot_in_background | 3 | 0.230 | 0.365 | 0.183 | 0.399 | 0.183–0.399 |

