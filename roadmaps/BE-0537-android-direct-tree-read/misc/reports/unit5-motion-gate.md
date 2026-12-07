# Step latency benchmark

- Scenario: `demos/showcase/scenarios/tap_with_motion_android.yaml` (sha256 `1e9e381a0466`)
- Host: macOS-27.2.1-arm64-arm-64bit-Mach-O (arm64)
- Variant `dump`: commit `7a208d7a087e8f269d4dafe6978cfead9c58199a`, devices sdk_gphone64_arm64 (Android 14)
- Variant `traverse`: commit `7a208d7a087e8f269d4dafe6978cfead9c58199a`, devices sdk_gphone64_arm64 (Android 14)

## Variant `dump`

5 repetitions, 5 passed, 0 kept partial.

### Step duration (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait | 5 | 1.342 | 2.024 | 1.101 | 2.063 | 1.101–2.063 |
| taps land on a screen with off-target motion (android) · 01:wait | 5 | 1.383 | 2.068 | 0.800 | 2.213 | 0.800–2.213 |
| taps land on a screen with off-target motion (android) · 02:tap | 5 | 10.981 | 11.190 | 10.199 | 11.281 | 10.199–11.281 |
| taps land on a screen with off-target motion (android) · 03:tap | 5 | 10.129 | 10.416 | 9.875 | 10.573 | 9.875–10.573 |
| taps land on a screen with off-target motion (android) · 04:tap | 5 | 13.414 | 16.391 | 10.568 | 18.212 | 10.568–18.212 |
| taps land on a screen with off-target motion (android) · 05:tap | 5 | 10.503 | 19.655 | 9.793 | 20.396 | 9.793–20.396 |
| taps land on a screen with off-target motion (android) · 06:tap | 5 | 13.508 | 17.437 | 10.071 | 18.438 | 10.071–18.438 |
| taps land on a screen with off-target motion (android) · 07:wait | 5 | 1.131 | 2.228 | 0.665 | 2.480 | 0.665–2.480 |

### Driver call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 00:wait notification_banner_frame | 5 | 1.233 | 1.758 | 0.866 | 1.882 | 0.866–1.882 |
| taps land on a screen with off-target motion (android) · 00:wait query | 5 | 1.110 | 1.758 | 0.939 | 1.796 | 0.939–1.796 |
| taps land on a screen with off-target motion (android) · 00:wait screenshot | 5 | 0.232 | 0.266 | 0.120 | 0.266 | 0.120–0.266 |
| taps land on a screen with off-target motion (android) · 01:wait capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 01:wait notification_banner_frame | 5 | 1.004 | 1.169 | 0.863 | 1.192 | 0.863–1.192 |
| taps land on a screen with off-target motion (android) · 01:wait query | 5 | 1.154 | 1.790 | 0.670 | 1.912 | 0.670–1.912 |
| taps land on a screen with off-target motion (android) · 01:wait screenshot | 5 | 0.228 | 0.276 | 0.128 | 0.300 | 0.128–0.300 |
| taps land on a screen with off-target motion (android) · 02:tap capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 02:tap notification_banner_frame | 5 | 1.124 | 1.515 | 0.444 | 1.694 | 0.444–1.694 |
| taps land on a screen with off-target motion (android) · 02:tap query | 5 | 2.485 | 3.005 | 1.315 | 3.347 | 1.315–3.347 |
| taps land on a screen with off-target motion (android) · 02:tap screenshot | 5 | 0.173 | 0.251 | 0.132 | 0.258 | 0.132–0.258 |
| taps land on a screen with off-target motion (android) · 02:tap tap | 5 | 9.629 | 9.857 | 9.480 | 9.923 | 9.480–9.923 |
| taps land on a screen with off-target motion (android) · 03:tap capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 03:tap notification_banner_frame | 5 | 6.493 | 9.144 | 2.311 | 9.397 | 2.311–9.397 |
| taps land on a screen with off-target motion (android) · 03:tap query | 5 | 9.596 | 13.328 | 1.925 | 15.706 | 1.925–15.706 |
| taps land on a screen with off-target motion (android) · 03:tap screenshot | 5 | 0.223 | 0.274 | 0.133 | 0.293 | 0.133–0.293 |
| taps land on a screen with off-target motion (android) · 03:tap tap | 5 | 9.081 | 9.235 | 8.620 | 9.274 | 8.620–9.274 |
| taps land on a screen with off-target motion (android) · 04:tap capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 04:tap notification_banner_frame | 5 | 8.634 | 10.650 | 1.323 | 11.222 | 1.323–11.222 |
| taps land on a screen with off-target motion (android) · 04:tap query | 5 | 12.681 | 16.475 | 2.401 | 18.626 | 2.401–18.626 |
| taps land on a screen with off-target motion (android) · 04:tap screenshot | 5 | 0.257 | 0.526 | 0.119 | 0.678 | 0.119–0.678 |
| taps land on a screen with off-target motion (android) · 04:tap tap | 5 | 9.138 | 9.393 | 9.078 | 9.560 | 9.078–9.560 |
| taps land on a screen with off-target motion (android) · 05:tap capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 05:tap notification_banner_frame | 5 | 6.268 | 9.542 | 2.182 | 10.054 | 2.182–10.054 |
| taps land on a screen with off-target motion (android) · 05:tap query | 5 | 10.617 | 15.883 | 2.687 | 18.310 | 2.687–18.310 |
| taps land on a screen with off-target motion (android) · 05:tap screenshot | 5 | 0.240 | 0.382 | 0.117 | 0.429 | 0.117–0.429 |
| taps land on a screen with off-target motion (android) · 05:tap tap | 5 | 9.230 | 9.580 | 8.926 | 9.699 | 8.926–9.699 |
| taps land on a screen with off-target motion (android) · 06:tap capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 06:tap notification_banner_frame | 5 | 8.656 | 8.984 | 3.765 | 9.157 | 3.765–9.157 |
| taps land on a screen with off-target motion (android) · 06:tap query | 5 | 9.366 | 12.764 | 3.986 | 12.923 | 3.986–12.923 |
| taps land on a screen with off-target motion (android) · 06:tap screenshot | 5 | 0.237 | 0.275 | 0.122 | 0.290 | 0.122–0.290 |
| taps land on a screen with off-target motion (android) · 06:tap tap | 5 | 9.457 | 9.998 | 8.881 | 10.336 | 8.881–10.336 |
| taps land on a screen with off-target motion (android) · 07:wait capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 07:wait notification_banner_frame | 5 | 1.123 | 1.281 | 0.777 | 1.324 | 0.777–1.324 |
| taps land on a screen with off-target motion (android) · 07:wait query | 5 | 0.906 | 1.959 | 0.551 | 2.237 | 0.551–2.237 |
| taps land on a screen with off-target motion (android) · 07:wait screenshot | 5 | 0.223 | 0.281 | 0.113 | 0.307 | 0.113–0.307 |

### Round trips per driver call

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 00:wait notification_banner_frame | 5 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 00:wait query | 5 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 00:wait screenshot | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 01:wait capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 01:wait notification_banner_frame | 5 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 01:wait query | 5 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 01:wait screenshot | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 02:tap capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 02:tap notification_banner_frame | 5 | 4.000 | 4.000 | 2.000 | 4.000 | 2.000–4.000 |
| taps land on a screen with off-target motion (android) · 02:tap query | 5 | 8.000 | 8.000 | 8.000 | 8.000 | 8.000–8.000 |
| taps land on a screen with off-target motion (android) · 02:tap screenshot | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 02:tap tap | 5 | 25.000 | 28.800 | 17.000 | 30.000 | 17.000–30.000 |
| taps land on a screen with off-target motion (android) · 03:tap capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 03:tap notification_banner_frame | 5 | 4.000 | 4.000 | 1.000 | 4.000 | 1.000–4.000 |
| taps land on a screen with off-target motion (android) · 03:tap query | 5 | 8.000 | 8.000 | 8.000 | 8.000 | 8.000–8.000 |
| taps land on a screen with off-target motion (android) · 03:tap screenshot | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 03:tap tap | 5 | 24.000 | 28.000 | 17.000 | 28.000 | 17.000–28.000 |
| taps land on a screen with off-target motion (android) · 04:tap capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 04:tap notification_banner_frame | 5 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 04:tap query | 5 | 8.000 | 8.000 | 6.000 | 8.000 | 6.000–8.000 |
| taps land on a screen with off-target motion (android) · 04:tap screenshot | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 04:tap tap | 5 | 22.000 | 30.800 | 17.000 | 32.000 | 17.000–32.000 |
| taps land on a screen with off-target motion (android) · 05:tap capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 05:tap notification_banner_frame | 5 | 4.000 | 4.000 | 1.000 | 4.000 | 1.000–4.000 |
| taps land on a screen with off-target motion (android) · 05:tap query | 5 | 8.000 | 8.000 | 8.000 | 8.000 | 8.000–8.000 |
| taps land on a screen with off-target motion (android) · 05:tap screenshot | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 05:tap tap | 5 | 24.000 | 30.200 | 16.000 | 31.000 | 16.000–31.000 |
| taps land on a screen with off-target motion (android) · 06:tap capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 06:tap notification_banner_frame | 5 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 06:tap query | 5 | 8.000 | 8.000 | 8.000 | 8.000 | 8.000–8.000 |
| taps land on a screen with off-target motion (android) · 06:tap screenshot | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 06:tap tap | 5 | 26.000 | 30.200 | 16.000 | 31.000 | 16.000–31.000 |
| taps land on a screen with off-target motion (android) · 07:wait capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 07:wait notification_banner_frame | 5 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 07:wait query | 5 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 07:wait screenshot | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |

### Transport round trip (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait fetch_hierarchy | 5 | 2.341 | 3.515 | 1.865 | 3.677 | 1.865–3.677 |
| taps land on a screen with off-target motion (android) · 01:wait fetch_hierarchy | 5 | 2.157 | 2.958 | 1.531 | 3.102 | 1.531–3.102 |
| taps land on a screen with off-target motion (android) · 02:tap act | 5 | 0.999 | 1.334 | 0.934 | 1.472 | 0.934–1.472 |
| taps land on a screen with off-target motion (android) · 02:tap fetch_clock | 5 | 0.001 | 0.003 | 0.001 | 0.005 | 0.001–0.005 |
| taps land on a screen with off-target motion (android) · 02:tap fetch_hierarchy | 5 | 9.505 | 11.293 | 7.901 | 12.160 | 7.901–12.160 |
| taps land on a screen with off-target motion (android) · 03:tap act | 5 | 0.728 | 0.875 | 0.675 | 0.972 | 0.675–0.972 |
| taps land on a screen with off-target motion (android) · 03:tap fetch_clock | 5 | 0.001 | 0.002 | 0.001 | 0.002 | 0.001–0.002 |
| taps land on a screen with off-target motion (android) · 03:tap fetch_hierarchy | 5 | 17.928 | 27.531 | 14.897 | 31.406 | 14.897–31.406 |
| taps land on a screen with off-target motion (android) · 04:tap act | 5 | 0.724 | 0.733 | 0.714 | 0.737 | 0.714–0.737 |
| taps land on a screen with off-target motion (android) · 04:tap fetch_clock | 5 | 0.001 | 0.002 | 0.001 | 0.002 | 0.001–0.002 |
| taps land on a screen with off-target motion (android) · 04:tap fetch_hierarchy | 5 | 29.405 | 32.469 | 11.827 | 32.903 | 11.827–32.903 |
| taps land on a screen with off-target motion (android) · 05:tap act | 5 | 0.743 | 0.806 | 0.707 | 0.830 | 0.707–0.830 |
| taps land on a screen with off-target motion (android) · 05:tap fetch_clock | 5 | 0.001 | 0.002 | 0.001 | 0.002 | 0.001–0.002 |
| taps land on a screen with off-target motion (android) · 05:tap fetch_hierarchy | 5 | 24.236 | 31.102 | 11.704 | 34.465 | 11.704–34.465 |
| taps land on a screen with off-target motion (android) · 06:tap act | 5 | 0.736 | 0.795 | 0.694 | 0.819 | 0.694–0.819 |
| taps land on a screen with off-target motion (android) · 06:tap fetch_clock | 5 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| taps land on a screen with off-target motion (android) · 06:tap fetch_hierarchy | 5 | 23.590 | 27.633 | 18.133 | 27.936 | 18.133–27.936 |
| taps land on a screen with off-target motion (android) · 07:wait fetch_hierarchy | 5 | 2.027 | 3.217 | 1.371 | 3.452 | 1.371–3.452 |

### Subprocess call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait screenshot_in_background | 5 | 0.212 | 0.236 | 0.130 | 0.250 | 0.130–0.250 |
| taps land on a screen with off-target motion (android) · 01:wait screenshot_in_background | 5 | 0.191 | 0.248 | 0.131 | 0.266 | 0.131–0.266 |
| taps land on a screen with off-target motion (android) · 02:tap screenshot_in_background | 5 | 0.227 | 0.322 | 0.128 | 0.351 | 0.128–0.351 |
| taps land on a screen with off-target motion (android) · 03:tap screenshot_in_background | 5 | 0.207 | 0.236 | 0.121 | 0.246 | 0.121–0.246 |
| taps land on a screen with off-target motion (android) · 04:tap screenshot_in_background | 5 | 0.244 | 0.421 | 0.119 | 0.434 | 0.119–0.434 |
| taps land on a screen with off-target motion (android) · 05:tap screenshot_in_background | 5 | 0.146 | 0.305 | 0.114 | 0.358 | 0.114–0.358 |
| taps land on a screen with off-target motion (android) · 06:tap screenshot_in_background | 5 | 0.215 | 0.314 | 0.113 | 0.359 | 0.113–0.359 |
| taps land on a screen with off-target motion (android) · 07:wait screenshot_in_background | 5 | 0.241 | 0.321 | 0.117 | 0.374 | 0.117–0.374 |

## Variant `traverse`

5 repetitions, 5 passed, 0 kept partial.

### Step duration (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait | 5 | 1.296 | 2.045 | 0.985 | 2.118 | 0.985–2.118 |
| taps land on a screen with off-target motion (android) · 01:wait | 5 | 1.282 | 1.960 | 0.927 | 2.008 | 0.927–2.008 |
| taps land on a screen with off-target motion (android) · 02:tap | 5 | 10.946 | 11.544 | 10.233 | 11.688 | 10.233–11.688 |
| taps land on a screen with off-target motion (android) · 03:tap | 5 | 10.592 | 11.603 | 9.979 | 11.609 | 9.979–11.609 |
| taps land on a screen with off-target motion (android) · 04:tap | 5 | 13.545 | 19.821 | 11.312 | 21.123 | 11.312–21.123 |
| taps land on a screen with off-target motion (android) · 05:tap | 5 | 11.764 | 25.925 | 9.849 | 31.124 | 9.849–31.124 |
| taps land on a screen with off-target motion (android) · 06:tap | 5 | 10.591 | 12.690 | 9.968 | 13.328 | 9.968–13.328 |
| taps land on a screen with off-target motion (android) · 07:wait | 5 | 3.521 | 14.990 | 2.417 | 18.740 | 2.417–18.740 |

### Driver call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 00:wait notification_banner_frame | 5 | 1.016 | 1.352 | 0.713 | 1.480 | 0.713–1.480 |
| taps land on a screen with off-target motion (android) · 00:wait query | 5 | 1.041 | 1.712 | 0.854 | 1.765 | 0.854–1.765 |
| taps land on a screen with off-target motion (android) · 00:wait screenshot | 5 | 0.254 | 0.332 | 0.130 | 0.352 | 0.130–0.352 |
| taps land on a screen with off-target motion (android) · 01:wait capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 01:wait notification_banner_frame | 5 | 0.944 | 1.725 | 0.694 | 1.741 | 0.694–1.741 |
| taps land on a screen with off-target motion (android) · 01:wait query | 5 | 1.018 | 1.674 | 0.814 | 1.759 | 0.814–1.759 |
| taps land on a screen with off-target motion (android) · 01:wait screenshot | 5 | 0.248 | 0.309 | 0.113 | 0.340 | 0.113–0.340 |
| taps land on a screen with off-target motion (android) · 02:tap capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 02:tap notification_banner_frame | 5 | 1.047 | 1.780 | 0.723 | 1.873 | 0.723–1.873 |
| taps land on a screen with off-target motion (android) · 02:tap query | 5 | 2.248 | 2.916 | 1.704 | 2.958 | 1.704–2.958 |
| taps land on a screen with off-target motion (android) · 02:tap screenshot | 5 | 0.242 | 0.272 | 0.129 | 0.275 | 0.129–0.275 |
| taps land on a screen with off-target motion (android) · 02:tap tap | 5 | 9.433 | 10.032 | 9.242 | 10.319 | 9.242–10.319 |
| taps land on a screen with off-target motion (android) · 03:tap capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 03:tap notification_banner_frame | 5 | 8.926 | 9.732 | 3.393 | 10.198 | 3.393–10.198 |
| taps land on a screen with off-target motion (android) · 03:tap query | 5 | 9.601 | 10.580 | 3.167 | 11.054 | 3.167–11.054 |
| taps land on a screen with off-target motion (android) · 03:tap screenshot | 5 | 0.245 | 0.299 | 0.123 | 0.307 | 0.123–0.307 |
| taps land on a screen with off-target motion (android) · 03:tap tap | 5 | 9.260 | 9.706 | 9.094 | 9.856 | 9.094–9.856 |
| taps land on a screen with off-target motion (android) · 04:tap capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 04:tap notification_banner_frame | 5 | 9.031 | 9.466 | 1.844 | 9.474 | 1.844–9.474 |
| taps land on a screen with off-target motion (android) · 04:tap query | 5 | 12.194 | 15.882 | 3.067 | 17.732 | 3.067–17.732 |
| taps land on a screen with off-target motion (android) · 04:tap screenshot | 5 | 0.228 | 0.318 | 0.126 | 0.351 | 0.126–0.351 |
| taps land on a screen with off-target motion (android) · 04:tap tap | 5 | 9.146 | 10.134 | 9.003 | 10.702 | 9.003–10.702 |
| taps land on a screen with off-target motion (android) · 05:tap capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 05:tap notification_banner_frame | 5 | 8.747 | 9.727 | 4.464 | 10.050 | 4.464–10.050 |
| taps land on a screen with off-target motion (android) · 05:tap query | 5 | 11.587 | 14.118 | 4.484 | 14.964 | 4.484–14.964 |
| taps land on a screen with off-target motion (android) · 05:tap screenshot | 5 | 0.245 | 0.287 | 0.123 | 0.313 | 0.123–0.313 |
| taps land on a screen with off-target motion (android) · 05:tap tap | 5 | 9.101 | 17.178 | 8.900 | 22.284 | 8.900–22.284 |
| taps land on a screen with off-target motion (android) · 06:tap capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 06:tap notification_banner_frame | 5 | 8.920 | 10.134 | 8.641 | 10.211 | 8.641–10.211 |
| taps land on a screen with off-target motion (android) · 06:tap query | 5 | 10.024 | 11.070 | 6.339 | 11.677 | 6.339–11.677 |
| taps land on a screen with off-target motion (android) · 06:tap screenshot | 5 | 0.227 | 0.282 | 0.125 | 0.318 | 0.125–0.318 |
| taps land on a screen with off-target motion (android) · 06:tap tap | 5 | 9.139 | 10.052 | 8.980 | 10.466 | 8.980–10.466 |
| taps land on a screen with off-target motion (android) · 07:wait capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 07:wait notification_banner_frame | 5 | 1.286 | 6.925 | 0.364 | 10.512 | 0.364–10.512 |
| taps land on a screen with off-target motion (android) · 07:wait query | 5 | 3.379 | 14.805 | 2.297 | 18.558 | 2.297–18.558 |
| taps land on a screen with off-target motion (android) · 07:wait screenshot | 5 | 0.182 | 0.229 | 0.119 | 0.256 | 0.119–0.256 |

### Round trips per driver call

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 00:wait notification_banner_frame | 5 | 4.000 | 4.000 | 2.000 | 4.000 | 2.000–4.000 |
| taps land on a screen with off-target motion (android) · 00:wait query | 5 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 00:wait screenshot | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 01:wait capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 01:wait notification_banner_frame | 5 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 01:wait query | 5 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 01:wait screenshot | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 02:tap capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 02:tap notification_banner_frame | 5 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 02:tap query | 5 | 8.000 | 8.000 | 6.000 | 8.000 | 6.000–8.000 |
| taps land on a screen with off-target motion (android) · 02:tap screenshot | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 02:tap tap | 5 | 25.000 | 29.800 | 17.000 | 31.000 | 17.000–31.000 |
| taps land on a screen with off-target motion (android) · 03:tap capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 03:tap notification_banner_frame | 5 | 4.000 | 4.000 | 2.000 | 4.000 | 2.000–4.000 |
| taps land on a screen with off-target motion (android) · 03:tap query | 5 | 8.000 | 8.000 | 8.000 | 8.000 | 8.000–8.000 |
| taps land on a screen with off-target motion (android) · 03:tap screenshot | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 03:tap tap | 5 | 26.000 | 28.600 | 18.000 | 29.000 | 18.000–29.000 |
| taps land on a screen with off-target motion (android) · 04:tap capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 04:tap notification_banner_frame | 5 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 04:tap query | 5 | 8.000 | 8.000 | 5.000 | 8.000 | 5.000–8.000 |
| taps land on a screen with off-target motion (android) · 04:tap screenshot | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 04:tap tap | 5 | 27.000 | 30.600 | 18.000 | 31.000 | 18.000–31.000 |
| taps land on a screen with off-target motion (android) · 05:tap capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 05:tap notification_banner_frame | 5 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 05:tap query | 5 | 8.000 | 8.000 | 8.000 | 8.000 | 8.000–8.000 |
| taps land on a screen with off-target motion (android) · 05:tap screenshot | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 05:tap tap | 5 | 27.000 | 29.400 | 16.000 | 31.000 | 16.000–31.000 |
| taps land on a screen with off-target motion (android) · 06:tap capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 06:tap notification_banner_frame | 5 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| taps land on a screen with off-target motion (android) · 06:tap query | 5 | 8.000 | 8.000 | 8.000 | 8.000 | 8.000–8.000 |
| taps land on a screen with off-target motion (android) · 06:tap screenshot | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 06:tap tap | 5 | 26.000 | 32.000 | 11.000 | 32.000 | 11.000–32.000 |
| taps land on a screen with off-target motion (android) · 07:wait capabilities | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| taps land on a screen with off-target motion (android) · 07:wait notification_banner_frame | 5 | 4.000 | 4.000 | 2.000 | 4.000 | 2.000–4.000 |
| taps land on a screen with off-target motion (android) · 07:wait query | 5 | 4.000 | 4.000 | 2.000 | 4.000 | 2.000–4.000 |
| taps land on a screen with off-target motion (android) · 07:wait screenshot | 5 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |

### Transport round trip (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait fetch_hierarchy | 5 | 2.200 | 2.979 | 1.665 | 3.111 | 1.665–3.111 |
| taps land on a screen with off-target motion (android) · 01:wait fetch_hierarchy | 5 | 1.908 | 3.390 | 1.506 | 3.459 | 1.506–3.459 |
| taps land on a screen with off-target motion (android) · 02:tap act | 5 | 1.015 | 1.316 | 0.910 | 1.420 | 0.910–1.420 |
| taps land on a screen with off-target motion (android) · 02:tap fetch_clock | 5 | 0.001 | 0.001 | 0.001 | 0.002 | 0.001–0.002 |
| taps land on a screen with off-target motion (android) · 02:tap fetch_hierarchy | 5 | 9.303 | 11.737 | 8.415 | 12.139 | 8.415–12.139 |
| taps land on a screen with off-target motion (android) · 03:tap act | 5 | 0.771 | 0.892 | 0.712 | 0.947 | 0.712–0.947 |
| taps land on a screen with off-target motion (android) · 03:tap fetch_clock | 5 | 0.001 | 0.003 | 0.001 | 0.003 | 0.001–0.003 |
| taps land on a screen with off-target motion (android) · 03:tap fetch_hierarchy | 5 | 24.232 | 27.079 | 13.411 | 28.565 | 13.411–28.565 |
| taps land on a screen with off-target motion (android) · 04:tap act | 5 | 0.761 | 1.545 | 0.717 | 2.064 | 0.717–2.064 |
| taps land on a screen with off-target motion (android) · 04:tap fetch_clock | 5 | 0.001 | 0.002 | 0.001 | 0.003 | 0.001–0.003 |
| taps land on a screen with off-target motion (android) · 04:tap fetch_hierarchy | 5 | 24.316 | 30.531 | 18.036 | 32.492 | 18.036–32.492 |
| taps land on a screen with off-target motion (android) · 05:tap act | 5 | 0.750 | 0.872 | 0.698 | 0.905 | 0.698–0.905 |
| taps land on a screen with off-target motion (android) · 05:tap fetch_clock | 5 | 0.001 | 0.003 | 0.001 | 0.005 | 0.001–0.005 |
| taps land on a screen with off-target motion (android) · 05:tap fetch_hierarchy | 5 | 29.008 | 33.502 | 18.538 | 36.189 | 18.538–36.189 |
| taps land on a screen with off-target motion (android) · 06:tap act | 5 | 0.809 | 1.434 | 0.685 | 1.770 | 0.685–1.770 |
| taps land on a screen with off-target motion (android) · 06:tap fetch_clock | 5 | 0.001 | 0.010 | 0.001 | 0.016 | 0.001–0.016 |
| taps land on a screen with off-target motion (android) · 06:tap fetch_hierarchy | 5 | 24.321 | 27.671 | 23.351 | 29.743 | 23.351–29.743 |
| taps land on a screen with off-target motion (android) · 07:wait fetch_hierarchy | 5 | 3.949 | 19.780 | 3.055 | 19.842 | 3.055–19.842 |

### Subprocess call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait screenshot_in_background | 5 | 0.262 | 0.343 | 0.125 | 0.395 | 0.125–0.395 |
| taps land on a screen with off-target motion (android) · 01:wait screenshot_in_background | 5 | 0.250 | 0.277 | 0.133 | 0.289 | 0.133–0.289 |
| taps land on a screen with off-target motion (android) · 02:tap screenshot_in_background | 5 | 0.266 | 0.342 | 0.129 | 0.376 | 0.129–0.376 |
| taps land on a screen with off-target motion (android) · 03:tap screenshot_in_background | 5 | 0.242 | 0.292 | 0.122 | 0.314 | 0.122–0.314 |
| taps land on a screen with off-target motion (android) · 04:tap screenshot_in_background | 5 | 0.242 | 0.292 | 0.116 | 0.304 | 0.116–0.304 |
| taps land on a screen with off-target motion (android) · 05:tap screenshot_in_background | 5 | 0.247 | 0.364 | 0.126 | 0.424 | 0.126–0.424 |
| taps land on a screen with off-target motion (android) · 06:tap screenshot_in_background | 5 | 0.180 | 0.243 | 0.119 | 0.252 | 0.119–0.252 |
| taps land on a screen with off-target motion (android) · 07:wait screenshot_in_background | 5 | 0.226 | 0.388 | 0.125 | 0.486 | 0.125–0.486 |

## Comparison: `traverse` over `dump` (ratio of medians)

### Step duration (s)

| key | ratio | ci95 | verdict |
|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait | 0.965 | 0.537–1.723 | within the noise |
| taps land on a screen with off-target motion (android) · 01:wait | 0.927 | 0.501–1.603 | within the noise |
| taps land on a screen with off-target motion (android) · 02:tap | 0.997 | 0.932–1.073 | within the noise |
| taps land on a screen with off-target motion (android) · 03:tap | 1.046 | 0.980–1.148 | within the noise |
| taps land on a screen with off-target motion (android) · 04:tap | 1.010 | 0.744–1.691 | within the noise |
| taps land on a screen with off-target motion (android) · 05:tap | 1.120 | 0.531–2.963 | within the noise |
| taps land on a screen with off-target motion (android) · 06:tap | 0.784 | 0.574–1.055 | within the noise |
| taps land on a screen with off-target motion (android) · 07:wait | 3.113 | 1.306–16.568 | slower |

### Driver call (s)

| key | ratio | ci95 | verdict |
|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait capabilities | 0.966 | 0.667–1.433 | within the noise |
| taps land on a screen with off-target motion (android) · 00:wait notification_banner_frame | 0.824 | 0.530–1.340 | within the noise |
| taps land on a screen with off-target motion (android) · 00:wait query | 0.938 | 0.531–1.593 | within the noise |
| taps land on a screen with off-target motion (android) · 00:wait screenshot | 1.096 | 0.561–2.200 | within the noise |
| taps land on a screen with off-target motion (android) · 01:wait capabilities | 0.816 | 0.511–1.343 | within the noise |
| taps land on a screen with off-target motion (android) · 01:wait notification_banner_frame | 0.940 | 0.691–1.777 | within the noise |
| taps land on a screen with off-target motion (android) · 01:wait query | 0.882 | 0.506–1.557 | within the noise |
| taps land on a screen with off-target motion (android) · 01:wait screenshot | 1.087 | 0.471–1.935 | within the noise |
| taps land on a screen with off-target motion (android) · 02:tap capabilities | 1.053 | 0.725–1.762 | within the noise |
| taps land on a screen with off-target motion (android) · 02:tap notification_banner_frame | 0.932 | 0.580–2.359 | within the noise |
| taps land on a screen with off-target motion (android) · 02:tap query | 0.904 | 0.672–1.709 | within the noise |
| taps land on a screen with off-target motion (android) · 02:tap screenshot | 1.397 | 0.711–1.836 | within the noise |
| taps land on a screen with off-target motion (android) · 02:tap tap | 0.980 | 0.947–1.072 | within the noise |
| taps land on a screen with off-target motion (android) · 03:tap capabilities | 0.921 | 0.535–2.146 | within the noise |
| taps land on a screen with off-target motion (android) · 03:tap notification_banner_frame | 1.375 | 0.523–3.863 | within the noise |
| taps land on a screen with off-target motion (android) · 03:tap query | 1.000 | 0.330–4.986 | within the noise |
| taps land on a screen with off-target motion (android) · 03:tap screenshot | 1.097 | 0.551–2.061 | within the noise |
| taps land on a screen with off-target motion (android) · 03:tap tap | 1.020 | 0.991–1.100 | within the noise |
| taps land on a screen with off-target motion (android) · 04:tap capabilities | 1.402 | 1.014–1.833 | slower |
| taps land on a screen with off-target motion (android) · 04:tap notification_banner_frame | 1.046 | 0.214–6.828 | within the noise |
| taps land on a screen with off-target motion (android) · 04:tap query | 0.962 | 0.242–5.078 | within the noise |
| taps land on a screen with off-target motion (android) · 04:tap screenshot | 0.887 | 0.336–2.258 | within the noise |
| taps land on a screen with off-target motion (android) · 04:tap tap | 1.001 | 0.957–1.171 | within the noise |
| taps land on a screen with off-target motion (android) · 05:tap capabilities | 0.748 | 0.562–1.698 | within the noise |
| taps land on a screen with off-target motion (android) · 05:tap notification_banner_frame | 1.396 | 0.712–4.009 | within the noise |
| taps land on a screen with off-target motion (android) · 05:tap query | 1.091 | 0.422–4.313 | within the noise |
| taps land on a screen with off-target motion (android) · 05:tap screenshot | 1.022 | 0.394–2.108 | within the noise |
| taps land on a screen with off-target motion (android) · 05:tap tap | 0.986 | 0.938–2.414 | within the noise |
| taps land on a screen with off-target motion (android) · 06:tap capabilities | 0.871 | 0.504–1.165 | within the noise |
| taps land on a screen with off-target motion (android) · 06:tap notification_banner_frame | 1.031 | 0.974–2.369 | within the noise |
| taps land on a screen with off-target motion (android) · 06:tap query | 1.070 | 0.677–2.515 | within the noise |
| taps land on a screen with off-target motion (android) · 06:tap screenshot | 0.958 | 0.526–1.877 | within the noise |
| taps land on a screen with off-target motion (android) · 06:tap tap | 0.966 | 0.884–1.107 | within the noise |
| taps land on a screen with off-target motion (android) · 07:wait capabilities | 0.885 | 0.608–1.257 | within the noise |
| taps land on a screen with off-target motion (android) · 07:wait notification_banner_frame | 1.144 | 0.324–9.357 | within the noise |
| taps land on a screen with off-target motion (android) · 07:wait query | 3.731 | 1.489–20.494 | slower |
| taps land on a screen with off-target motion (android) · 07:wait screenshot | 0.814 | 0.493–1.673 | within the noise |

### Round trips per driver call

| key | ratio | ci95 | verdict |
|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait notification_banner_frame | 1.000 | 0.500–1.000 | within the noise |
| taps land on a screen with off-target motion (android) · 00:wait query | 1.000 | 1.000–1.000 | within the noise |
| taps land on a screen with off-target motion (android) · 01:wait notification_banner_frame | 1.000 | 1.000–1.000 | within the noise |
| taps land on a screen with off-target motion (android) · 01:wait query | 1.000 | 1.000–1.000 | within the noise |
| taps land on a screen with off-target motion (android) · 02:tap notification_banner_frame | 1.000 | 1.000–2.000 | within the noise |
| taps land on a screen with off-target motion (android) · 02:tap query | 1.000 | 0.750–1.000 | within the noise |
| taps land on a screen with off-target motion (android) · 02:tap tap | 1.000 | 0.680–1.471 | within the noise |
| taps land on a screen with off-target motion (android) · 03:tap notification_banner_frame | 1.000 | 0.500–4.000 | within the noise |
| taps land on a screen with off-target motion (android) · 03:tap query | 1.000 | 1.000–1.000 | within the noise |
| taps land on a screen with off-target motion (android) · 03:tap tap | 1.083 | 0.714–1.611 | within the noise |
| taps land on a screen with off-target motion (android) · 04:tap notification_banner_frame | 1.000 | 1.000–1.000 | within the noise |
| taps land on a screen with off-target motion (android) · 04:tap query | 1.000 | 0.625–1.333 | within the noise |
| taps land on a screen with off-target motion (android) · 04:tap tap | 1.227 | 0.621–1.765 | within the noise |
| taps land on a screen with off-target motion (android) · 05:tap notification_banner_frame | 1.000 | 1.000–4.000 | within the noise |
| taps land on a screen with off-target motion (android) · 05:tap query | 1.000 | 1.000–1.000 | within the noise |
| taps land on a screen with off-target motion (android) · 05:tap tap | 1.125 | 0.667–1.688 | within the noise |
| taps land on a screen with off-target motion (android) · 06:tap notification_banner_frame | 1.000 | 1.000–1.000 | within the noise |
| taps land on a screen with off-target motion (android) · 06:tap query | 1.000 | 1.000–1.000 | within the noise |
| taps land on a screen with off-target motion (android) · 06:tap tap | 1.000 | 0.423–1.625 | within the noise |
| taps land on a screen with off-target motion (android) · 07:wait notification_banner_frame | 1.000 | 0.500–1.000 | within the noise |
| taps land on a screen with off-target motion (android) · 07:wait query | 1.000 | 0.500–1.000 | within the noise |

### Transport round trip (s)

| key | ratio | ci95 | verdict |
|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait fetch_hierarchy | 0.940 | 0.509–1.491 | within the noise |
| taps land on a screen with off-target motion (android) · 01:wait fetch_hierarchy | 0.884 | 0.573–1.641 | within the noise |
| taps land on a screen with off-target motion (android) · 02:tap act | 1.017 | 0.690–1.422 | within the noise |
| taps land on a screen with off-target motion (android) · 02:tap fetch_clock | 1.099 | 0.226–1.789 | within the noise |
| taps land on a screen with off-target motion (android) · 02:tap fetch_hierarchy | 0.979 | 0.765–1.371 | within the noise |
| taps land on a screen with off-target motion (android) · 03:tap act | 1.060 | 0.793–1.302 | within the noise |
| taps land on a screen with off-target motion (android) · 03:tap fetch_clock | 1.167 | 0.505–3.422 | within the noise |
| taps land on a screen with off-target motion (android) · 03:tap fetch_hierarchy | 1.352 | 0.748–1.636 | within the noise |
| taps land on a screen with off-target motion (android) · 04:tap act | 1.051 | 0.989–2.849 | within the noise |
| taps land on a screen with off-target motion (android) · 04:tap fetch_clock | 1.354 | 0.363–2.585 | within the noise |
| taps land on a screen with off-target motion (android) · 04:tap fetch_hierarchy | 0.827 | 0.613–2.275 | within the noise |
| taps land on a screen with off-target motion (android) · 05:tap act | 1.009 | 0.904–1.217 | within the noise |
| taps land on a screen with off-target motion (android) · 05:tap fetch_clock | 0.810 | 0.383–3.260 | within the noise |
| taps land on a screen with off-target motion (android) · 05:tap fetch_hierarchy | 1.197 | 0.739–2.478 | within the noise |
| taps land on a screen with off-target motion (android) · 06:tap act | 1.101 | 0.931–2.406 | within the noise |
| taps land on a screen with off-target motion (android) · 06:tap fetch_clock | 0.664 | 0.455–14.974 | within the noise |
| taps land on a screen with off-target motion (android) · 06:tap fetch_hierarchy | 1.031 | 0.859–1.355 | within the noise |
| taps land on a screen with off-target motion (android) · 07:wait fetch_hierarchy | 1.948 | 1.084–14.167 | slower |

### Subprocess call (s)

| key | ratio | ci95 | verdict |
|---|---|---|---|
| taps land on a screen with off-target motion (android) · 00:wait screenshot_in_background | 1.233 | 0.585–2.041 | within the noise |
| taps land on a screen with off-target motion (android) · 01:wait screenshot_in_background | 1.307 | 0.674–1.900 | within the noise |
| taps land on a screen with off-target motion (android) · 02:tap screenshot_in_background | 1.169 | 0.466–2.284 | within the noise |
| taps land on a screen with off-target motion (android) · 03:tap screenshot_in_background | 1.169 | 0.564–2.131 | within the noise |
| taps land on a screen with off-target motion (android) · 04:tap screenshot_in_background | 0.994 | 0.298–2.297 | within the noise |
| taps land on a screen with off-target motion (android) · 05:tap screenshot_in_background | 1.697 | 0.560–2.912 | within the noise |
| taps land on a screen with off-target motion (android) · 06:tap screenshot_in_background | 0.836 | 0.484–1.803 | within the noise |
| taps land on a screen with off-target motion (android) · 07:wait screenshot_in_background | 0.939 | 0.518–2.059 | within the noise |

