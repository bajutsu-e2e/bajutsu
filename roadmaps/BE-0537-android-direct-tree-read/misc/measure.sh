#!/usr/bin/env bash
# Reproduce the BE-0537 measurements: the per-stage baseline (unit 1) and the read-mark gate
# (units 4 and 5; unit 5 also needs its server change, see `gate` below). Run from the repository root with the resident server and showcase-compose built.
#
#   SERIAL=emulator-5554 OUT=/tmp/be0537 roadmaps/BE-0537-android-direct-tree-read/misc/measure.sh baseline
#   SERIAL=emulator-5554 OUT=/tmp/be0537 roadmaps/BE-0537-android-direct-tree-read/misc/measure.sh gate
#
# Set ANDROID_ADB_SERVER_PORT too when the emulator is served by a non-default adb server. Measure
# on a quiet host: the run of 2026-12-07 lost one gate to a load average above 100.
set -euo pipefail

mode=${1:?usage: measure.sh baseline|gate}
: "${SERIAL:?set SERIAL to the adb serial of the emulator}"
: "${OUT:?set OUT to an output directory}"
mkdir -p "$OUT"
config=demos/showcase/showcase.config.yaml
device="args=--udid $SERIAL --backend android"

bench() { # scenario, runs, warmup, out, variant...
  local scenario=$1 runs=$2 warmup=$3 out=$4
  shift 4
  local variants=()
  for v in "$@"; do variants+=(--variant "$v"); done
  uv run python scripts/step_bench.py --config "$config" \
    --scenario "demos/showcase/scenarios/$scenario.yaml" --target showcase-compose \
    --runs "$runs" --warmup "$warmup" "${variants[@]}" --out "$out"
}

case $mode in
  baseline)
    # Unit 1: each variant on its own, the log cleared between them, since a lap line does not name
    # its variant. No warm-up, because the lap script cannot drop warm-up requests.
    adb -s "$SERIAL" logcat -G 16M
    for scenario in controls tap_with_motion_android; do
      for v in "dump=" "idle0=BAJUTSU_ADB_IDLE_WAIT=0" "traverse=BAJUTSU_ADB_TREE_READ=traverse"; do
        name=${v%%=*}
        spec=${v#*=}
        spec=${spec:+$spec,}$device
        adb -s "$SERIAL" logcat -c
        bench "$scenario" 3 0 "$OUT/$scenario-$name" "$name=$spec"
        adb -s "$SERIAL" logcat -d -s BajutsuResidentServer:D \
          | uv run python scripts/resident_laps.py > "$OUT/$scenario-$name.laps.md"
      done
    done
    ;;
  gate)
    # Units 4 and 5: the two reads interleaved in one run, so both see the same device drift. Unit 5
    # adds the animated screen, with fewer repetitions because one run takes minutes. As checked in,
    # this mode reproduces unit 4 alone. Unit 5's server change never landed, so apply it by hand
    # first (skip the idle waits of `GET /source` and `POST /act` on the traversal path). Without it
    # the numbers are not comparable with the unit 5 reports.
    traverse="traverse=BAJUTSU_ADB_TREE_READ=traverse,$device"
    bench controls 10 2 "$OUT/gate" "dump=$device" "$traverse"
    bench tap_with_motion_android 5 1 "$OUT/motion-gate" "dump=$device" "$traverse"
    ;;
  *)
    echo "unknown mode: $mode" >&2
    exit 2
    ;;
esac
