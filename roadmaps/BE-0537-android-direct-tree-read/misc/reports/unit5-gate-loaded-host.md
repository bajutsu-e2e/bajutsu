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
| segmented control mirrors the selected choice · 00:tap | 10 | 1.272 | 1.301 | 1.162 | 1.356 | 1.197–1.289 |
| segmented control mirrors the selected choice · 01:wait | 10 | 0.253 | 0.294 | 0.207 | 0.304 | 0.245–0.273 |
| segmented control mirrors the selected choice · 02:scroll | 10 | 5.208 | 5.267 | 3.455 | 5.274 | 5.110–5.243 |
| segmented control mirrors the selected choice · 03:wait | 10 | 2.235 | 2.289 | 0.191 | 2.564 | 0.247–2.257 |
| segmented control mirrors the selected choice · 04:assert_ | 10 | 2.644 | 4.344 | 0.233 | 4.349 | 0.293–4.326 |
| segmented control mirrors the selected choice · 05:tap | 10 | 1.381 | 3.300 | 1.242 | 3.330 | 1.269–3.174 |
| segmented control mirrors the selected choice · 06:assert_ | 10 | 0.246 | 0.348 | 0.237 | 0.707 | 0.242–0.300 |
| segmented control mirrors the selected choice · 07:tap | 10 | 1.266 | 1.371 | 1.235 | 1.403 | 1.244–1.322 |

### Driver call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap notification_banner_frame | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap query | 10 | 0.068 | 0.069 | 0.049 | 0.069 | 0.059–0.069 |
| segmented control mirrors the selected choice · 00:tap screenshot | 10 | 0.135 | 0.138 | 0.099 | 0.140 | 0.120–0.137 |
| segmented control mirrors the selected choice · 00:tap tap | 10 | 1.066 | 1.094 | 1.009 | 1.170 | 1.019–1.080 |
| segmented control mirrors the selected choice · 01:wait capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 01:wait query | 10 | 0.095 | 0.107 | 0.076 | 0.111 | 0.092–0.104 |
| segmented control mirrors the selected choice · 01:wait screenshot | 10 | 0.156 | 0.182 | 0.130 | 0.196 | 0.150–0.169 |
| segmented control mirrors the selected choice · 02:scroll capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll notification_banner_frame | 10 | 2.113 | 2.122 | 0.092 | 2.125 | 1.409–2.120 |
| segmented control mirrors the selected choice · 02:scroll query | 10 | 4.473 | 4.517 | 0.721 | 4.547 | 2.433–4.510 |
| segmented control mirrors the selected choice · 02:scroll screenshot | 10 | 0.149 | 0.174 | 0.097 | 0.174 | 0.129–0.163 |
| segmented control mirrors the selected choice · 02:scroll scroll | 10 | 2.658 | 2.666 | 2.650 | 2.667 | 2.654–2.664 |
| segmented control mirrors the selected choice · 03:wait capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 9 | 2.113 | 2.128 | 0.060 | 2.129 | 0.075–2.128 |
| segmented control mirrors the selected choice · 03:wait query | 10 | 2.115 | 2.169 | 0.074 | 2.446 | 0.089–2.138 |
| segmented control mirrors the selected choice · 03:wait screenshot | 10 | 0.118 | 0.135 | 0.113 | 0.157 | 0.117–0.126 |
| segmented control mirrors the selected choice · 04:assert_ capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 6 | 0.879 | 2.114 | 0.062 | 2.117 | 0.062–2.114 |
| segmented control mirrors the selected choice · 04:assert_ query | 10 | 2.520 | 4.231 | 0.118 | 4.237 | 0.158–4.213 |
| segmented control mirrors the selected choice · 04:assert_ screenshot | 10 | 0.112 | 0.138 | 0.108 | 0.153 | 0.110–0.134 |
| segmented control mirrors the selected choice · 05:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap notification_banner_frame | 10 | 0.000 | 0.012 | 0.000 | 0.119 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap query | 10 | 0.069 | 2.107 | 0.057 | 2.116 | 0.058–1.097 |
| segmented control mirrors the selected choice · 05:tap screenshot | 10 | 0.111 | 0.136 | 0.110 | 0.142 | 0.111–0.130 |
| segmented control mirrors the selected choice · 05:tap tap | 10 | 1.102 | 1.772 | 1.072 | 2.963 | 1.088–1.371 |
| segmented control mirrors the selected choice · 06:assert_ capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 06:assert_ query | 10 | 0.119 | 0.198 | 0.109 | 0.583 | 0.114–0.151 |
| segmented control mirrors the selected choice · 06:assert_ screenshot | 10 | 0.125 | 0.148 | 0.122 | 0.150 | 0.124–0.136 |
| segmented control mirrors the selected choice · 07:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap notification_banner_frame | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap query | 10 | 0.058 | 0.074 | 0.055 | 0.105 | 0.057–0.066 |
| segmented control mirrors the selected choice · 07:tap screenshot | 10 | 0.118 | 0.144 | 0.113 | 0.150 | 0.117–0.131 |
| segmented control mirrors the selected choice · 07:tap tap | 10 | 1.089 | 1.147 | 1.060 | 1.152 | 1.068–1.121 |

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
| segmented control mirrors the selected choice · 02:scroll query | 10 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| segmented control mirrors the selected choice · 02:scroll screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll scroll | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 9 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait query | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 6 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 04:assert_ query | 10 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| segmented control mirrors the selected choice · 04:assert_ screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap notification_banner_frame | 10 | 0.000 | 0.100 | 0.000 | 1.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap query | 10 | 1.000 | 1.100 | 1.000 | 2.000 | 1.000–1.000 |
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
| segmented control mirrors the selected choice · 00:tap act | 10 | 0.825 | 0.852 | 0.783 | 0.940 | 0.805–0.841 |
| segmented control mirrors the selected choice · 00:tap fetch_clock | 10 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| segmented control mirrors the selected choice · 00:tap fetch_hierarchy | 10 | 0.195 | 0.206 | 0.145 | 0.207 | 0.181–0.206 |
| segmented control mirrors the selected choice · 01:wait fetch_hierarchy | 10 | 0.094 | 0.107 | 0.075 | 0.110 | 0.091–0.103 |
| segmented control mirrors the selected choice · 02:scroll fetch_clock | 10 | 0.001 | 0.001 | 0.001 | 0.002 | 0.001–0.001 |
| segmented control mirrors the selected choice · 02:scroll fetch_hierarchy | 10 | 6.586 | 6.625 | 0.811 | 6.661 | 4.228–6.621 |
| segmented control mirrors the selected choice · 03:wait fetch_hierarchy | 10 | 4.226 | 4.256 | 0.088 | 4.265 | 0.150–4.250 |
| segmented control mirrors the selected choice · 04:assert_ fetch_hierarchy | 10 | 2.581 | 6.330 | 0.117 | 6.339 | 0.157–5.929 |
| segmented control mirrors the selected choice · 05:tap act | 10 | 0.874 | 1.086 | 0.847 | 2.702 | 0.858–0.891 |
| segmented control mirrors the selected choice · 05:tap fetch_clock | 10 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| segmented control mirrors the selected choice · 05:tap fetch_hierarchy | 10 | 0.240 | 2.230 | 0.174 | 2.233 | 0.177–1.331 |
| segmented control mirrors the selected choice · 06:assert_ fetch_hierarchy | 10 | 0.117 | 0.197 | 0.107 | 0.582 | 0.112–0.149 |
| segmented control mirrors the selected choice · 07:tap act | 10 | 0.866 | 0.890 | 0.842 | 0.899 | 0.849–0.881 |
| segmented control mirrors the selected choice · 07:tap fetch_clock | 10 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| segmented control mirrors the selected choice · 07:tap fetch_hierarchy | 10 | 0.173 | 0.219 | 0.169 | 0.255 | 0.169–0.195 |

### Subprocess call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap screenshot_in_background | 10 | 0.170 | 0.219 | 0.136 | 0.233 | 0.157–0.199 |
| segmented control mirrors the selected choice · 01:wait screenshot_in_background | 10 | 0.153 | 0.170 | 0.128 | 0.171 | 0.141–0.162 |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell input swipe 540 1444 540 4 2618 | 10 | 2.657 | 2.665 | 2.649 | 2.665 | 2.653–2.663 |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell wm size | 10 | 0.036 | 0.040 | 0.020 | 0.040 | 0.030–0.038 |
| segmented control mirrors the selected choice · 02:scroll screenshot_in_background | 10 | 0.124 | 0.135 | 0.116 | 0.162 | 0.120–0.129 |
| segmented control mirrors the selected choice · 03:wait screenshot_in_background | 10 | 0.115 | 0.136 | 0.113 | 0.153 | 0.114–0.125 |
| segmented control mirrors the selected choice · 04:assert_ screenshot_in_background | 10 | 0.113 | 0.139 | 0.109 | 0.179 | 0.112–0.127 |
| segmented control mirrors the selected choice · 05:tap screenshot_in_background | 10 | 0.132 | 0.155 | 0.120 | 0.164 | 0.122–0.145 |
| segmented control mirrors the selected choice · 06:assert_ screenshot_in_background | 10 | 0.121 | 0.150 | 0.118 | 0.154 | 0.119–0.143 |
| segmented control mirrors the selected choice · 07:tap screenshot_in_background | 10 | 0.129 | 0.159 | 0.120 | 0.184 | 0.122–0.144 |

## Variant `traverse`

10 repetitions, 10 passed, 0 kept partial.

### Step duration (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap | 10 | 1.299 | 1.388 | 1.185 | 1.394 | 1.265–1.362 |
| segmented control mirrors the selected choice · 01:wait | 10 | 0.271 | 0.302 | 0.191 | 0.303 | 0.244–0.294 |
| segmented control mirrors the selected choice · 02:scroll | 10 | 5.190 | 5.258 | 5.062 | 5.272 | 5.117–5.238 |
| segmented control mirrors the selected choice · 03:wait | 10 | 2.244 | 2.269 | 2.223 | 2.328 | 2.238–2.258 |
| segmented control mirrors the selected choice · 04:assert_ | 10 | 4.347 | 4.376 | 1.919 | 4.384 | 3.938–4.374 |
| segmented control mirrors the selected choice · 05:tap | 10 | 3.315 | 3.356 | 1.260 | 3.366 | 1.289–3.347 |
| segmented control mirrors the selected choice · 06:assert_ | 10 | 0.265 | 0.274 | 0.253 | 0.275 | 0.262–0.271 |
| segmented control mirrors the selected choice · 07:tap | 10 | 1.272 | 1.286 | 1.252 | 1.302 | 1.266–1.279 |

### Driver call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap notification_banner_frame | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 00:tap query | 10 | 0.081 | 0.098 | 0.067 | 0.100 | 0.077–0.090 |
| segmented control mirrors the selected choice · 00:tap screenshot | 10 | 0.140 | 0.167 | 0.119 | 0.168 | 0.131–0.154 |
| segmented control mirrors the selected choice · 00:tap tap | 10 | 1.076 | 1.122 | 0.998 | 1.125 | 1.058–1.118 |
| segmented control mirrors the selected choice · 01:wait capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 01:wait query | 10 | 0.108 | 0.124 | 0.076 | 0.124 | 0.095–0.121 |
| segmented control mirrors the selected choice · 01:wait screenshot | 10 | 0.162 | 0.178 | 0.115 | 0.180 | 0.146–0.173 |
| segmented control mirrors the selected choice · 02:scroll capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll notification_banner_frame | 10 | 2.130 | 2.159 | 2.118 | 2.168 | 2.120–2.154 |
| segmented control mirrors the selected choice · 02:scroll query | 10 | 4.468 | 4.547 | 4.414 | 4.572 | 4.434–4.511 |
| segmented control mirrors the selected choice · 02:scroll screenshot | 10 | 0.146 | 0.175 | 0.098 | 0.177 | 0.106–0.163 |
| segmented control mirrors the selected choice · 02:scroll scroll | 10 | 2.661 | 2.671 | 2.646 | 2.673 | 2.659–2.667 |
| segmented control mirrors the selected choice · 03:wait capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 10 | 2.122 | 2.141 | 2.112 | 2.155 | 2.114–2.134 |
| segmented control mirrors the selected choice · 03:wait query | 10 | 2.124 | 2.138 | 2.116 | 2.142 | 2.120–2.135 |
| segmented control mirrors the selected choice · 03:wait screenshot | 10 | 0.119 | 0.130 | 0.106 | 0.191 | 0.115–0.121 |
| segmented control mirrors the selected choice · 04:assert_ capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 10 | 2.123 | 2.145 | 0.067 | 2.158 | 0.068–2.136 |
| segmented control mirrors the selected choice · 04:assert_ query | 10 | 4.238 | 4.263 | 1.818 | 4.273 | 3.829–4.261 |
| segmented control mirrors the selected choice · 04:assert_ screenshot | 10 | 0.110 | 0.112 | 0.098 | 0.113 | 0.100–0.111 |
| segmented control mirrors the selected choice · 05:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap notification_banner_frame | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 05:tap query | 10 | 2.106 | 2.131 | 0.069 | 2.167 | 0.070–2.124 |
| segmented control mirrors the selected choice · 05:tap screenshot | 10 | 0.109 | 0.111 | 0.104 | 0.111 | 0.108–0.110 |
| segmented control mirrors the selected choice · 05:tap tap | 10 | 1.093 | 1.117 | 1.080 | 1.118 | 1.085–1.108 |
| segmented control mirrors the selected choice · 06:assert_ capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 06:assert_ query | 10 | 0.137 | 0.144 | 0.131 | 0.145 | 0.134–0.143 |
| segmented control mirrors the selected choice · 06:assert_ screenshot | 10 | 0.128 | 0.130 | 0.120 | 0.133 | 0.124–0.129 |
| segmented control mirrors the selected choice · 07:tap capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap notification_banner_frame | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 07:tap query | 10 | 0.067 | 0.069 | 0.065 | 0.072 | 0.066–0.068 |
| segmented control mirrors the selected choice · 07:tap screenshot | 10 | 0.118 | 0.120 | 0.114 | 0.124 | 0.116–0.119 |
| segmented control mirrors the selected choice · 07:tap tap | 10 | 1.085 | 1.095 | 1.065 | 1.115 | 1.081–1.091 |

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
| segmented control mirrors the selected choice · 02:scroll query | 10 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000–4.000 |
| segmented control mirrors the selected choice · 02:scroll screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 02:scroll scroll | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait query | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| segmented control mirrors the selected choice · 03:wait screenshot | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ capabilities | 10 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 10 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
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
| segmented control mirrors the selected choice · 00:tap act | 10 | 0.811 | 0.844 | 0.758 | 0.845 | 0.797–0.841 |
| segmented control mirrors the selected choice · 00:tap fetch_clock | 10 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| segmented control mirrors the selected choice · 00:tap fetch_hierarchy | 10 | 0.238 | 0.276 | 0.198 | 0.280 | 0.226–0.258 |
| segmented control mirrors the selected choice · 01:wait fetch_hierarchy | 10 | 0.107 | 0.123 | 0.076 | 0.123 | 0.094–0.120 |
| segmented control mirrors the selected choice · 02:scroll fetch_clock | 10 | 0.001 | 0.001 | 0.001 | 0.003 | 0.001–0.001 |
| segmented control mirrors the selected choice · 02:scroll fetch_hierarchy | 10 | 6.592 | 6.681 | 6.549 | 6.699 | 6.569–6.645 |
| segmented control mirrors the selected choice · 03:wait fetch_hierarchy | 10 | 4.242 | 4.276 | 4.236 | 4.279 | 4.237–4.272 |
| segmented control mirrors the selected choice · 04:assert_ fetch_hierarchy | 10 | 6.363 | 6.405 | 1.884 | 6.429 | 4.236–6.386 |
| segmented control mirrors the selected choice · 05:tap act | 10 | 0.852 | 0.871 | 0.840 | 0.877 | 0.843–0.869 |
| segmented control mirrors the selected choice · 05:tap fetch_clock | 10 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| segmented control mirrors the selected choice · 05:tap fetch_hierarchy | 10 | 2.244 | 2.267 | 0.200 | 2.298 | 0.210–2.262 |
| segmented control mirrors the selected choice · 06:assert_ fetch_hierarchy | 10 | 0.136 | 0.143 | 0.129 | 0.144 | 0.133–0.141 |
| segmented control mirrors the selected choice · 07:tap act | 10 | 0.844 | 0.850 | 0.825 | 0.870 | 0.837–0.847 |
| segmented control mirrors the selected choice · 07:tap fetch_clock | 10 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001–0.001 |
| segmented control mirrors the selected choice · 07:tap fetch_hierarchy | 10 | 0.202 | 0.207 | 0.195 | 0.211 | 0.199–0.205 |

### Subprocess call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap screenshot_in_background | 10 | 0.164 | 0.190 | 0.128 | 0.194 | 0.152–0.187 |
| segmented control mirrors the selected choice · 01:wait screenshot_in_background | 10 | 0.152 | 0.173 | 0.099 | 0.189 | 0.131–0.162 |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell input swipe 540 1444 540 4 2618 | 10 | 2.660 | 2.669 | 2.645 | 2.672 | 2.658–2.666 |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell wm size | 10 | 0.035 | 0.040 | 0.020 | 0.040 | 0.022–0.039 |
| segmented control mirrors the selected choice · 02:scroll screenshot_in_background | 10 | 0.124 | 0.129 | 0.114 | 0.130 | 0.119–0.127 |
| segmented control mirrors the selected choice · 03:wait screenshot_in_background | 10 | 0.114 | 0.116 | 0.101 | 0.118 | 0.107–0.116 |
| segmented control mirrors the selected choice · 04:assert_ screenshot_in_background | 10 | 0.112 | 0.114 | 0.106 | 0.114 | 0.109–0.113 |
| segmented control mirrors the selected choice · 05:tap screenshot_in_background | 10 | 0.129 | 0.131 | 0.122 | 0.131 | 0.126–0.130 |
| segmented control mirrors the selected choice · 06:assert_ screenshot_in_background | 10 | 0.120 | 0.122 | 0.115 | 0.122 | 0.118–0.121 |
| segmented control mirrors the selected choice · 07:tap screenshot_in_background | 10 | 0.131 | 0.137 | 0.124 | 0.139 | 0.129–0.135 |

## Comparison: `traverse` over `dump` (ratio of medians)

### Step duration (s)

| key | ratio | ci95 | verdict |
|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap | 1.021 | 0.991–1.092 | within the noise |
| segmented control mirrors the selected choice · 01:wait | 1.072 | 0.935–1.175 | within the noise |
| segmented control mirrors the selected choice · 02:scroll | 0.997 | 0.983–1.016 | within the noise |
| segmented control mirrors the selected choice · 03:wait | 1.004 | 0.994–9.099 | within the noise |
| segmented control mirrors the selected choice · 04:assert_ | 1.644 | 1.004–14.886 | slower |
| segmented control mirrors the selected choice · 05:tap | 2.400 | 0.816–2.615 | within the noise |
| segmented control mirrors the selected choice · 06:assert_ | 1.076 | 0.882–1.108 | within the noise |
| segmented control mirrors the selected choice · 07:tap | 1.005 | 0.965–1.023 | within the noise |

### Driver call (s)

| key | ratio | ci95 | verdict |
|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap capabilities | 1.098 | 0.776–1.448 | within the noise |
| segmented control mirrors the selected choice · 00:tap notification_banner_frame | 1.359 | 0.477–2.181 | within the noise |
| segmented control mirrors the selected choice · 00:tap query | 1.197 | 1.160–1.380 | slower |
| segmented control mirrors the selected choice · 00:tap screenshot | 1.030 | 0.993–1.202 | within the noise |
| segmented control mirrors the selected choice · 00:tap tap | 1.010 | 0.984–1.068 | within the noise |
| segmented control mirrors the selected choice · 01:wait capabilities | 1.028 | 0.745–1.309 | within the noise |
| segmented control mirrors the selected choice · 01:wait query | 1.135 | 0.985–1.274 | within the noise |
| segmented control mirrors the selected choice · 01:wait screenshot | 1.038 | 0.903–1.113 | within the noise |
| segmented control mirrors the selected choice · 02:scroll capabilities | 1.013 | 0.736–1.274 | within the noise |
| segmented control mirrors the selected choice · 02:scroll notification_banner_frame | 1.008 | 1.002–1.515 | slower |
| segmented control mirrors the selected choice · 02:scroll query | 0.999 | 0.989–1.840 | within the noise |
| segmented control mirrors the selected choice · 02:scroll screenshot | 0.977 | 0.702–1.155 | within the noise |
| segmented control mirrors the selected choice · 02:scroll scroll | 1.001 | 0.999–1.004 | within the noise |
| segmented control mirrors the selected choice · 03:wait capabilities | 1.050 | 0.860–1.215 | within the noise |
| segmented control mirrors the selected choice · 03:wait notification_banner_frame | 1.004 | 0.997–28.252 | within the noise |
| segmented control mirrors the selected choice · 03:wait query | 1.005 | 0.993–23.931 | within the noise |
| segmented control mirrors the selected choice · 03:wait screenshot | 1.007 | 0.942–1.034 | within the noise |
| segmented control mirrors the selected choice · 04:assert_ capabilities | 1.549 | 1.136–2.572 | slower |
| segmented control mirrors the selected choice · 04:assert_ notification_banner_frame | 2.416 | 0.077–34.058 | within the noise |
| segmented control mirrors the selected choice · 04:assert_ query | 1.682 | 1.005–26.748 | slower |
| segmented control mirrors the selected choice · 04:assert_ screenshot | 0.980 | 0.810–1.002 | within the noise |
| segmented control mirrors the selected choice · 05:tap capabilities | 1.127 | 0.854–1.271 | within the noise |
| segmented control mirrors the selected choice · 05:tap notification_banner_frame | 1.149 | 0.606–1.963 | within the noise |
| segmented control mirrors the selected choice · 05:tap query | 30.359 | 0.956–36.553 | within the noise |
| segmented control mirrors the selected choice · 05:tap screenshot | 0.980 | 0.835–0.991 | faster |
| segmented control mirrors the selected choice · 05:tap tap | 0.991 | 0.797–1.009 | within the noise |
| segmented control mirrors the selected choice · 06:assert_ capabilities | 0.841 | 0.638–1.075 | within the noise |
| segmented control mirrors the selected choice · 06:assert_ query | 1.151 | 0.903–1.227 | within the noise |
| segmented control mirrors the selected choice · 06:assert_ screenshot | 1.017 | 0.930–1.033 | within the noise |
| segmented control mirrors the selected choice · 07:tap capabilities | 1.039 | 0.826–1.245 | within the noise |
| segmented control mirrors the selected choice · 07:tap notification_banner_frame | 1.265 | 0.646–2.428 | within the noise |
| segmented control mirrors the selected choice · 07:tap query | 1.145 | 1.022–1.176 | slower |
| segmented control mirrors the selected choice · 07:tap screenshot | 0.997 | 0.895–1.014 | within the noise |
| segmented control mirrors the selected choice · 07:tap tap | 0.996 | 0.969–1.018 | within the noise |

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
| segmented control mirrors the selected choice · 00:tap act | 0.983 | 0.958–1.026 | within the noise |
| segmented control mirrors the selected choice · 00:tap fetch_clock | 1.097 | 0.894–1.319 | within the noise |
| segmented control mirrors the selected choice · 00:tap fetch_hierarchy | 1.222 | 1.130–1.379 | slower |
| segmented control mirrors the selected choice · 01:wait fetch_hierarchy | 1.138 | 0.983–1.276 | within the noise |
| segmented control mirrors the selected choice · 02:scroll fetch_clock | 0.931 | 0.802–1.239 | within the noise |
| segmented control mirrors the selected choice · 02:scroll fetch_hierarchy | 1.001 | 0.995–1.564 | within the noise |
| segmented control mirrors the selected choice · 03:wait fetch_hierarchy | 1.004 | 0.998–28.340 | within the noise |
| segmented control mirrors the selected choice · 04:assert_ fetch_hierarchy | 2.465 | 1.038–38.448 | slower |
| segmented control mirrors the selected choice · 05:tap act | 0.974 | 0.955–0.999 | faster |
| segmented control mirrors the selected choice · 05:tap fetch_clock | 1.046 | 0.926–1.139 | within the noise |
| segmented control mirrors the selected choice · 05:tap fetch_hierarchy | 9.366 | 0.814–12.671 | within the noise |
| segmented control mirrors the selected choice · 06:assert_ fetch_hierarchy | 1.155 | 0.905–1.229 | within the noise |
| segmented control mirrors the selected choice · 07:tap act | 0.975 | 0.959–0.997 | faster |
| segmented control mirrors the selected choice · 07:tap fetch_clock | 1.021 | 0.898–1.171 | within the noise |
| segmented control mirrors the selected choice · 07:tap fetch_hierarchy | 1.164 | 1.036–1.202 | slower |

### Subprocess call (s)

| key | ratio | ci95 | verdict |
|---|---|---|---|
| segmented control mirrors the selected choice · 00:tap screenshot_in_background | 0.962 | 0.804–1.111 | within the noise |
| segmented control mirrors the selected choice · 01:wait screenshot_in_background | 0.993 | 0.850–1.084 | within the noise |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell input swipe 540 1444 540 4 2618 | 1.001 | 0.998–1.004 | within the noise |
| segmented control mirrors the selected choice · 02:scroll adb -s emulator-5586 shell wm size | 0.980 | 0.606–1.190 | within the noise |
| segmented control mirrors the selected choice · 02:scroll screenshot_in_background | 1.002 | 0.951–1.042 | within the noise |
| segmented control mirrors the selected choice · 03:wait screenshot_in_background | 0.993 | 0.890–1.009 | within the noise |
| segmented control mirrors the selected choice · 04:assert_ screenshot_in_background | 0.998 | 0.876–1.008 | within the noise |
| segmented control mirrors the selected choice · 05:tap screenshot_in_background | 0.978 | 0.888–1.055 | within the noise |
| segmented control mirrors the selected choice · 06:assert_ screenshot_in_background | 0.990 | 0.831–1.012 | within the noise |
| segmented control mirrors the selected choice · 07:tap screenshot_in_background | 1.015 | 0.909–1.078 | within the noise |

