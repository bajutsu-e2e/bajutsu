# BE-0537 measurements

Units 1, 4, and 5 of the roadmap item BE-0537 rest on the measurements in these files. The item proposed a new
read of the Android element tree. The resident server would walk the accessibility nodes itself.
That walk would replace the platform call that dumps the tree. The measurements found no reduction
in read time beyond the noise. The default read stays the dump, by a maintainer decision.

## Conditions

| Field | Value |
|---|---|
| Date | 2026-12-07 |
| Device | Pixel 8 emulator, Android 14, `sdk_gphone64_arm64` |
| Machine | macOS 27.2.1, arm64 |
| Commit | `2f705b29c`, plus the unit 5 server change for the unit 5 runs alone |
| Tools | `make step-bench` ([BE-0538](../../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md)) and `scripts/resident_laps.py` |

[`measure.sh`](measure.sh) reruns both measurements. Its `baseline` mode runs the unit 1 baseline. Its
`gate` mode runs the gate that units 4 and 5 share, on both screens. The unit 5 server change skipped the idle waits of two handlers
on the traversal path. Those handlers serve `GET /source` and `POST /act`. The change never landed.
A unit 5 rerun needs it applied by hand.

## Unit 1, the stages of a read

Each variant ran three times on its own. We cleared the device log between variants. The lap script
read the resident server's log. Three runs give a rough first look, not a confidence interval.

The table gives medians in milliseconds. The `source` columns cover `GET /source`. The last column
covers the tree that `POST /act` returns. A `dump` figure sums every read of the settle.

| Screen | Variant | `source` idle | `source` dump | `source` total | `act tree` dump |
|---|---|---|---|---|---|
| `controls.yaml` | dump | 1 | 69 | 70 | 688 |
| `controls.yaml` | `idle=0` | 1 | 89 | 98 | 281 |
| `controls.yaml` | traverse | 1 | 150 | 192 | 800 |
| motion screen | dump | 2 | 324 | 368 | 839 |
| motion screen | `idle=0` | 2 | 276 | 304 | 409 |
| motion screen | traverse | 2 | 288 | 310 | 760 |

The motion screen comes from `tap_with_motion_android.yaml`. Its ticker never stops moving. The
table supports three findings:

- The idle wait in front of a read costs 1 to 2 ms on both screens.
- The idle waits inside the platform dump slow the act-reply tree by about 400 ms.
- The walk shows no consistent gain. Its `source` median doubles on `controls.yaml` and falls by
  about a tenth on the motion screen.

The read mark is a separate cost, and every variant pays it. A read with a mark waits for an
accessibility event newer than the gesture. Most such reads on `controls.yaml` waited out the whole
2-second budget. The dump did so on 18 of 19 reads. The traversal did so on 20 of 21 reads.
[`reports/unit1-controls-postdate.md`](reports/unit1-controls-postdate.md) lists those log lines.

## Unit 4, the read-mark gate

The gate runs `controls.yaml` ten times per variant, after two warm-ups. The two reads alternate. The
gate passes when the 95 percent intervals of the `scroll` step's median overlap.

| Variant | `scroll` median (s) | 95 percent interval (s) |
|---|---|---|
| dump | 5.530 | 5.265–6.606 |
| traverse | 5.241 | 4.518–5.314 |

The gate passed. The ratio of the medians is 0.948, with an interval of 0.772 to 0.996. That ratio
puts the traversal slightly ahead on this step. The full report is
[`reports/unit4-gate.md`](reports/unit4-gate.md).

## Unit 5, dropping the idle waits

The same gate ran with the unit 5 server change. The motion screen ran after it. The first `controls.yaml`
run lost its timing on a busy Mac, with the load average in three digits. Its report is
[`reports/unit5-gate-loaded-host.md`](reports/unit5-gate-loaded-host.md). The tables below use the
quiet runs: [`reports/unit5-gate.md`](reports/unit5-gate.md) and
[`reports/unit5-motion-gate.md`](reports/unit5-motion-gate.md). The motion screen ran five times per
variant, after one warm-up.

| Screen and step | Dump interval (s) | Traverse interval (s) | Ratio of medians |
|---|---|---|---|
| `controls.yaml`, `scroll` | 4.794–5.316 | 5.215–5.301 | 1.007 |
| motion screen, last `wait` | 0.665–2.480 | 2.417–18.740 | 3.113 |

Both pairs of intervals overlap, so the gate passes by its rule. The overlap on the motion screen is
narrow, and the interval of that ratio excludes one. Other signs point the same way:

- Two `wait` steps of `controls.yaml` have ratios whose intervals exclude one.
- The time in `GET /source` grew on the first two steps of `controls.yaml`, by about 1.3 times.
- No step on either screen spent less time in `GET /source` beyond the noise.

The item exists to shorten that read. The maintainer chose on 2026-12-07 not to land the change, and
not to flip the default. These runs do not show why some waits grew.
