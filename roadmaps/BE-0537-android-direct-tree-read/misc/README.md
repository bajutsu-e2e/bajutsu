# BE-0537 measurements

Units 1, 4, and 5 of the roadmap item BE-0537 rest on the measurements in these files. The item proposed a new
read of the Android element tree. The resident server would walk the accessibility nodes itself.
That walk would replace the platform call that dumps the tree. The measurements found no gain from the walk.
Dropping the idle waits also slowed the reads after a gesture. The default read stays the dump.

## Conditions

| Field | Value |
|---|---|
| Date | 2026-12-07 |
| Device | Pixel 8 emulator, Android 14, `sdk_gphone64_arm64` |
| Machine | macOS 27.2.1, arm64 |
| Commit | `2f705b29c`, plus the unit 5 server change for the unit 5 runs alone |
| Tools | `make step-bench` (BE-0538) and `scripts/resident_laps.py` |

[`measure.sh`](measure.sh) reruns both measurements. Its `baseline` mode runs the unit 1 baseline. Its
`gate` mode runs the gate that units 4 and 5 share. The unit 5 server change skipped the idle waits of two handlers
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
- The walk is not faster than the dump. On `controls.yaml` it doubles the `source` median.

The read mark is a separate cost, and every variant pays it. A read with a mark waits for an
accessibility event newer than the gesture. Most such reads on `controls.yaml` waited out the whole
2-second budget. The dump did so on 18 of 19 reads. The traversal did so on 20 of 21 reads.

## Unit 4, the read-mark gate

The gate runs `controls.yaml` ten times per variant, after two warm-ups. The two reads alternate. The
gate passes when the 95 percent intervals of the `scroll` step's median overlap.

| Variant | `scroll` median (s) | 95 percent interval (s) |
|---|---|---|
| dump | 5.530 | 5.265–6.606 |
| traverse | 5.241 | 4.518–5.314 |

The gate passed. The ratio of the medians is 0.948, with an interval of 0.772 to 0.996. No step of
the run was slower on the traversal. The full report is [`reports/unit4-gate.md`](reports/unit4-gate.md).

## Unit 5, dropping the idle waits

The same gate ran again with the unit 5 server change. The first run lost its timing to a busy
machine, with a load average above 100. Its report is
[`reports/unit5-gate-loaded-host.md`](reports/unit5-gate-loaded-host.md). The rerun on a quiet
machine is [`reports/unit5-gate.md`](reports/unit5-gate.md).

| Step | Ratio, traverse over dump | 95 percent interval | Verdict |
|---|---|---|---|
| `scroll` | 1.007 | 0.990–1.100 | within the noise |
| `wait`, before the scroll | 1.154 | 1.043–1.757 | slower |
| `wait`, after the scroll | 1.019 | 1.008–6.755 | slower |

The `scroll` step passes the gate as unit 4 words it. The two `wait` steps show the stall that
the gate exists to catch. After the scroll, every traversal read of the `wait` step ran out its
budget. Its median was 2.130 s. The dump answered the same read in 0.073 s at its fastest. The busy
run showed the same pattern on the next `assert` step. The idle waits help keep the read mark moving.
The change did not land for that reason.
