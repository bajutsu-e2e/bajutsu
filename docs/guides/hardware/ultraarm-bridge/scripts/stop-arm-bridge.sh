#!/usr/bin/env bash
# afterScenario 用。起動スクリプトが書いた pid だけを止める。常駐させた場合は pid ファイルが無いので何もしない。
here="$(cd "$(dirname "$0")/.." && pwd)"
state="${BAJUTSU_SCRATCH_DIR:-$here/.state}"
[ -f "$state/arm-bridge.pid" ] && kill "$(cat "$state/arm-bridge.pid")" 2>/dev/null || true
exit 0
