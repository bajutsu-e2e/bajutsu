# Step latency benchmark

- Scenario: `/Users/akiramatsuda/Documents/GitHub/bajutsu/.claude/worktrees/be-0538-implementation-13447b/roadmaps/BE-0538-step-latency-benchmark/misc/elements-read.yaml` (sha256 `9fc140c0f362`)
- Host: macOS-27.2.1-arm64-arm-64bit-Mach-O (arm64)
- Variant `parts`: commit `unknown`, devices simlock-3e6d0f1f-130a-4ecc-86eb-ed6b104210cf (iOS 26.5)

## Variant `parts`

30 repetitions, 30 passed, 0 kept partial.

### Step duration (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| elements-read · 00:tap | 30 | 0.532 | 0.738 | 0.483 | 0.786 | 0.495–0.615 |
| elements-read · 01:wait | 30 | 0.166 | 0.270 | 0.138 | 0.302 | 0.145–0.196 |
| elements-read · 02:assert_ | 30 | 0.133 | 0.237 | 0.118 | 0.258 | 0.121–0.190 |
| elements-read · 03:assert_ | 30 | 0.130 | 0.230 | 0.117 | 0.259 | 0.122–0.177 |
| elements-read · 04:assert_ | 30 | 0.136 | 0.226 | 0.118 | 0.245 | 0.124–0.169 |
| elements-read · 05:assert_ | 30 | 0.140 | 0.236 | 0.117 | 0.253 | 0.123–0.176 |
| elements-read · 06:assert_ | 30 | 0.138 | 0.231 | 0.118 | 0.244 | 0.125–0.184 |
| elements-read · 07:assert_ | 30 | 0.133 | 0.231 | 0.118 | 0.236 | 0.124–0.183 |
| elements-read · 08:assert_ | 30 | 0.131 | 0.238 | 0.118 | 0.253 | 0.126–0.168 |
| elements-read · 09:assert_ | 30 | 0.138 | 0.236 | 0.117 | 0.240 | 0.125–0.175 |
| elements-read · 10:assert_ | 30 | 0.138 | 0.231 | 0.117 | 0.245 | 0.121–0.195 |
| elements-read · 11:assert_ | 30 | 0.136 | 0.234 | 0.117 | 0.246 | 0.124–0.195 |

### Driver call (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| elements-read · 00:tap capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 00:tap drain_interruptions | 30 | 0.001 | 0.002 | 0.001 | 0.004 | 0.001–0.001 |
| elements-read · 00:tap notification_banner_frame | 30 | 0.043 | 0.078 | 0.036 | 0.082 | 0.037–0.056 |
| elements-read · 00:tap query | 30 | 0.060 | 0.102 | 0.048 | 0.107 | 0.049–0.071 |
| elements-read · 00:tap screenshot | 30 | 0.179 | 0.296 | 0.150 | 0.316 | 0.158–0.229 |
| elements-read · 00:tap tap | 30 | 0.452 | 0.598 | 0.412 | 0.651 | 0.422–0.515 |
| elements-read · 01:wait capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 01:wait drain_interruptions | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 01:wait screenshot | 30 | 0.179 | 0.274 | 0.144 | 0.309 | 0.153–0.204 |
| elements-read · 02:assert_ capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 02:assert_ drain_interruptions | 30 | 0.000 | 0.001 | 0.000 | 0.001 | 0.000–0.000 |
| elements-read · 02:assert_ notification_banner_frame | 2 | 0.074 | 0.075 | 0.074 | 0.075 | 0.074–0.075 |
| elements-read · 02:assert_ query | 30 | 0.052 | 0.099 | 0.046 | 0.109 | 0.048–0.077 |
| elements-read · 02:assert_ screenshot | 30 | 0.157 | 0.278 | 0.142 | 0.305 | 0.146–0.219 |
| elements-read · 03:assert_ capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 03:assert_ drain_interruptions | 30 | 0.000 | 0.001 | 0.000 | 0.005 | 0.000–0.001 |
| elements-read · 03:assert_ notification_banner_frame | 8 | 0.064 | 0.068 | 0.044 | 0.072 | 0.059–0.067 |
| elements-read · 03:assert_ query | 30 | 0.053 | 0.094 | 0.046 | 0.106 | 0.048–0.071 |
| elements-read · 03:assert_ screenshot | 30 | 0.157 | 0.267 | 0.142 | 0.304 | 0.146–0.211 |
| elements-read · 04:assert_ capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 04:assert_ drain_interruptions | 30 | 0.000 | 0.001 | 0.000 | 0.001 | 0.000–0.000 |
| elements-read · 04:assert_ notification_banner_frame | 5 | 0.044 | 0.050 | 0.034 | 0.050 | 0.034–0.050 |
| elements-read · 04:assert_ query | 30 | 0.055 | 0.094 | 0.047 | 0.100 | 0.049–0.066 |
| elements-read · 04:assert_ screenshot | 30 | 0.158 | 0.267 | 0.141 | 0.289 | 0.148–0.210 |
| elements-read · 05:assert_ capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 05:assert_ drain_interruptions | 30 | 0.000 | 0.001 | 0.000 | 0.001 | 0.000–0.000 |
| elements-read · 05:assert_ notification_banner_frame | 17 | 0.034 | 0.054 | 0.033 | 0.066 | 0.033–0.034 |
| elements-read · 05:assert_ query | 30 | 0.059 | 0.097 | 0.046 | 0.105 | 0.047–0.069 |
| elements-read · 05:assert_ screenshot | 30 | 0.165 | 0.273 | 0.144 | 0.289 | 0.150–0.207 |
| elements-read · 06:assert_ capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 06:assert_ drain_interruptions | 30 | 0.000 | 0.001 | 0.000 | 0.001 | 0.000–0.001 |
| elements-read · 06:assert_ notification_banner_frame | 7 | 0.066 | 0.069 | 0.058 | 0.069 | 0.062–0.068 |
| elements-read · 06:assert_ query | 30 | 0.055 | 0.095 | 0.046 | 0.102 | 0.048–0.075 |
| elements-read · 06:assert_ screenshot | 30 | 0.164 | 0.272 | 0.141 | 0.277 | 0.149–0.219 |
| elements-read · 07:assert_ capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 07:assert_ drain_interruptions | 30 | 0.000 | 0.001 | 0.000 | 0.004 | 0.000–0.000 |
| elements-read · 07:assert_ notification_banner_frame | 1 | 0.034 | 0.034 | 0.034 | 0.034 | 0.034–0.034 |
| elements-read · 07:assert_ query | 30 | 0.052 | 0.097 | 0.046 | 0.099 | 0.049–0.073 |
| elements-read · 07:assert_ screenshot | 30 | 0.160 | 0.268 | 0.141 | 0.278 | 0.150–0.211 |
| elements-read · 08:assert_ capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 08:assert_ drain_interruptions | 30 | 0.000 | 0.001 | 0.000 | 0.003 | 0.000–0.000 |
| elements-read · 08:assert_ notification_banner_frame | 5 | 0.048 | 0.070 | 0.044 | 0.074 | 0.044–0.074 |
| elements-read · 08:assert_ query | 30 | 0.051 | 0.098 | 0.046 | 0.116 | 0.050–0.067 |
| elements-read · 08:assert_ screenshot | 30 | 0.158 | 0.273 | 0.141 | 0.280 | 0.151–0.203 |
| elements-read · 09:assert_ capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 09:assert_ drain_interruptions | 30 | 0.000 | 0.001 | 0.000 | 0.012 | 0.000–0.000 |
| elements-read · 09:assert_ notification_banner_frame | 9 | 0.066 | 0.072 | 0.033 | 0.078 | 0.044–0.071 |
| elements-read · 09:assert_ query | 30 | 0.056 | 0.097 | 0.046 | 0.100 | 0.048–0.071 |
| elements-read · 09:assert_ screenshot | 30 | 0.168 | 0.275 | 0.140 | 0.288 | 0.149–0.212 |
| elements-read · 10:assert_ capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 10:assert_ drain_interruptions | 30 | 0.000 | 0.001 | 0.000 | 0.001 | 0.000–0.001 |
| elements-read · 10:assert_ notification_banner_frame | 15 | 0.033 | 0.048 | 0.031 | 0.058 | 0.033–0.034 |
| elements-read · 10:assert_ query | 30 | 0.054 | 0.096 | 0.046 | 0.101 | 0.047–0.079 |
| elements-read · 10:assert_ screenshot | 30 | 0.164 | 0.270 | 0.143 | 0.295 | 0.148–0.232 |
| elements-read · 11:assert_ capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 11:assert_ drain_interruptions | 30 | 0.000 | 0.001 | 0.000 | 0.004 | 0.000–0.001 |
| elements-read · 11:assert_ notification_banner_frame | 2 | 0.067 | 0.067 | 0.067 | 0.067 | 0.067–0.067 |
| elements-read · 11:assert_ query | 30 | 0.055 | 0.097 | 0.046 | 0.102 | 0.048–0.078 |
| elements-read · 11:assert_ screenshot | 30 | 0.163 | 0.267 | 0.141 | 0.286 | 0.147–0.226 |

### Round trips per driver call

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| elements-read · 00:tap capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 00:tap drain_interruptions | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 00:tap notification_banner_frame | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 00:tap query | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 00:tap screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| elements-read · 00:tap tap | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| elements-read · 01:wait capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 01:wait drain_interruptions | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 01:wait screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| elements-read · 02:assert_ capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 02:assert_ drain_interruptions | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 02:assert_ notification_banner_frame | 2 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 02:assert_ query | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 02:assert_ screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| elements-read · 03:assert_ capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 03:assert_ drain_interruptions | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 03:assert_ notification_banner_frame | 8 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 03:assert_ query | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 03:assert_ screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| elements-read · 04:assert_ capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 04:assert_ drain_interruptions | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 04:assert_ notification_banner_frame | 5 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 04:assert_ query | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 04:assert_ screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| elements-read · 05:assert_ capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 05:assert_ drain_interruptions | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 05:assert_ notification_banner_frame | 17 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 05:assert_ query | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 05:assert_ screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| elements-read · 06:assert_ capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 06:assert_ drain_interruptions | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 06:assert_ notification_banner_frame | 7 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 06:assert_ query | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 06:assert_ screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| elements-read · 07:assert_ capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 07:assert_ drain_interruptions | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 07:assert_ notification_banner_frame | 1 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 07:assert_ query | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 07:assert_ screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| elements-read · 08:assert_ capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 08:assert_ drain_interruptions | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 08:assert_ notification_banner_frame | 5 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 08:assert_ query | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 08:assert_ screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| elements-read · 09:assert_ capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 09:assert_ drain_interruptions | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 09:assert_ notification_banner_frame | 9 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 09:assert_ query | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 09:assert_ screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| elements-read · 10:assert_ capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 10:assert_ drain_interruptions | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 10:assert_ notification_banner_frame | 15 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 10:assert_ query | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 10:assert_ screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |
| elements-read · 11:assert_ capabilities | 30 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000–0.000 |
| elements-read · 11:assert_ drain_interruptions | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 11:assert_ notification_banner_frame | 2 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 11:assert_ query | 30 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000–1.000 |
| elements-read · 11:assert_ screenshot | 30 | 2.000 | 2.000 | 2.000 | 2.000 | 2.000–2.000 |

### Transport round trip (s)

| key | n | p50 | p90 | low | high | ci95 |
|---|---|---|---|---|---|---|
| elements-read · 00:tap GET /elements | 30 | 0.096 | 0.170 | 0.077 | 0.196 | 0.079–0.120 |
| elements-read · 00:tap GET /screenshot | 30 | 0.178 | 0.295 | 0.149 | 0.314 | 0.157–0.228 |
| elements-read · 00:tap POST /interruptionPolicy/drain | 30 | 0.001 | 0.002 | 0.001 | 0.004 | 0.001–0.001 |
| elements-read · 00:tap POST /notificationBanner/query | 30 | 0.043 | 0.078 | 0.036 | 0.082 | 0.037–0.056 |
| elements-read · 00:tap POST /tap | 30 | 0.415 | 0.528 | 0.381 | 0.550 | 0.390–0.461 |
| elements-read · 01:wait GET /elements?resolveAlerts=true | 30 | 0.076 | 0.132 | 0.063 | 0.145 | 0.064–0.091 |
| elements-read · 01:wait GET /screenshot | 30 | 0.170 | 0.273 | 0.143 | 0.309 | 0.150–0.204 |
| elements-read · 02:assert_ GET /elements | 30 | 0.050 | 0.097 | 0.044 | 0.101 | 0.046–0.075 |
| elements-read · 02:assert_ GET /screenshot | 30 | 0.156 | 0.277 | 0.141 | 0.303 | 0.145–0.218 |
| elements-read · 02:assert_ POST /interruptionPolicy/drain | 30 | 0.000 | 0.001 | 0.000 | 0.001 | 0.000–0.000 |
| elements-read · 02:assert_ POST /notificationBanner/query | 2 | 0.074 | 0.075 | 0.074 | 0.075 | 0.074–0.075 |
| elements-read · 03:assert_ GET /elements | 30 | 0.051 | 0.092 | 0.045 | 0.103 | 0.046–0.069 |
| elements-read · 03:assert_ GET /screenshot | 30 | 0.156 | 0.266 | 0.141 | 0.304 | 0.145–0.207 |
| elements-read · 03:assert_ POST /interruptionPolicy/drain | 30 | 0.000 | 0.001 | 0.000 | 0.005 | 0.000–0.000 |
| elements-read · 03:assert_ POST /notificationBanner/query | 8 | 0.064 | 0.068 | 0.044 | 0.072 | 0.059–0.067 |
| elements-read · 04:assert_ GET /elements | 30 | 0.053 | 0.092 | 0.045 | 0.098 | 0.047–0.065 |
| elements-read · 04:assert_ GET /screenshot | 30 | 0.157 | 0.266 | 0.140 | 0.289 | 0.147–0.209 |
| elements-read · 04:assert_ POST /interruptionPolicy/drain | 30 | 0.000 | 0.001 | 0.000 | 0.001 | 0.000–0.000 |
| elements-read · 04:assert_ POST /notificationBanner/query | 5 | 0.044 | 0.050 | 0.034 | 0.050 | 0.034–0.050 |
| elements-read · 05:assert_ GET /elements | 30 | 0.057 | 0.095 | 0.044 | 0.102 | 0.045–0.067 |
| elements-read · 05:assert_ GET /screenshot | 30 | 0.164 | 0.272 | 0.143 | 0.288 | 0.149–0.207 |
| elements-read · 05:assert_ POST /interruptionPolicy/drain | 30 | 0.000 | 0.001 | 0.000 | 0.001 | 0.000–0.000 |
| elements-read · 05:assert_ POST /notificationBanner/query | 17 | 0.034 | 0.054 | 0.033 | 0.066 | 0.033–0.034 |
| elements-read · 06:assert_ GET /elements | 30 | 0.053 | 0.092 | 0.045 | 0.097 | 0.047–0.073 |
| elements-read · 06:assert_ GET /screenshot | 30 | 0.163 | 0.272 | 0.140 | 0.277 | 0.148–0.219 |
| elements-read · 06:assert_ POST /interruptionPolicy/drain | 30 | 0.000 | 0.001 | 0.000 | 0.001 | 0.000–0.000 |
| elements-read · 06:assert_ POST /notificationBanner/query | 7 | 0.066 | 0.069 | 0.058 | 0.069 | 0.062–0.068 |
| elements-read · 07:assert_ GET /elements | 30 | 0.051 | 0.094 | 0.044 | 0.096 | 0.047–0.071 |
| elements-read · 07:assert_ GET /screenshot | 30 | 0.159 | 0.267 | 0.140 | 0.277 | 0.150–0.210 |
| elements-read · 07:assert_ POST /interruptionPolicy/drain | 30 | 0.000 | 0.001 | 0.000 | 0.004 | 0.000–0.000 |
| elements-read · 07:assert_ POST /notificationBanner/query | 1 | 0.034 | 0.034 | 0.034 | 0.034 | 0.034–0.034 |
| elements-read · 08:assert_ GET /elements | 30 | 0.050 | 0.096 | 0.044 | 0.106 | 0.048–0.066 |
| elements-read · 08:assert_ GET /screenshot | 30 | 0.157 | 0.271 | 0.140 | 0.279 | 0.150–0.202 |
| elements-read · 08:assert_ POST /interruptionPolicy/drain | 30 | 0.000 | 0.001 | 0.000 | 0.003 | 0.000–0.000 |
| elements-read · 08:assert_ POST /notificationBanner/query | 5 | 0.048 | 0.070 | 0.044 | 0.074 | 0.044–0.074 |
| elements-read · 09:assert_ GET /elements | 30 | 0.054 | 0.094 | 0.044 | 0.097 | 0.046–0.069 |
| elements-read · 09:assert_ GET /screenshot | 30 | 0.166 | 0.275 | 0.140 | 0.287 | 0.148–0.211 |
| elements-read · 09:assert_ POST /interruptionPolicy/drain | 30 | 0.000 | 0.001 | 0.000 | 0.012 | 0.000–0.000 |
| elements-read · 09:assert_ POST /notificationBanner/query | 9 | 0.066 | 0.072 | 0.033 | 0.078 | 0.044–0.071 |
| elements-read · 10:assert_ GET /elements | 30 | 0.052 | 0.093 | 0.044 | 0.098 | 0.046–0.078 |
| elements-read · 10:assert_ GET /screenshot | 30 | 0.164 | 0.269 | 0.142 | 0.294 | 0.147–0.232 |
| elements-read · 10:assert_ POST /interruptionPolicy/drain | 30 | 0.000 | 0.001 | 0.000 | 0.001 | 0.000–0.000 |
| elements-read · 10:assert_ POST /notificationBanner/query | 15 | 0.033 | 0.048 | 0.031 | 0.058 | 0.033–0.034 |
| elements-read · 11:assert_ GET /elements | 30 | 0.054 | 0.095 | 0.044 | 0.099 | 0.046–0.076 |
| elements-read · 11:assert_ GET /screenshot | 30 | 0.163 | 0.266 | 0.140 | 0.285 | 0.146–0.225 |
| elements-read · 11:assert_ POST /interruptionPolicy/drain | 30 | 0.000 | 0.001 | 0.000 | 0.004 | 0.000–0.000 |
| elements-read · 11:assert_ POST /notificationBanner/query | 2 | 0.067 | 0.067 | 0.067 | 0.067 | 0.067–0.067 |

