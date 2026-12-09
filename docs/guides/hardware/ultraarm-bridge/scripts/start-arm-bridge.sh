#!/usr/bin/env bash
# beforeScenario 用。ブリッジを切り離して起動し、/health が答えたら終了する。
# サーバーを残して終了しても run は止まらない(出力はファイルへ。docs/reference/config-hooks.md)。
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
state="${BAJUTSU_SCRATCH_DIR:-$here/.state}"; mkdir -p "$state"
port="${ARM_HTTP_PORT:-8790}"
if curl -fsS "http://127.0.0.1:$port/health" >/dev/null 2>&1; then exit 0; fi   # 常駐済みなら何もしない
args=(--http-port "$port")
if [ -n "${ARM_SERIAL_PORT:-}" ]; then args+=(--port "$ARM_SERIAL_PORT"); else args+=(--fake); fi
nohup setsid python3 "$here/arm_bridge.py" "${args[@]}" >"$state/arm-bridge.log" 2>&1 &
echo $! >"$state/arm-bridge.pid"
for _ in $(seq 1 50); do
  curl -fsS "http://127.0.0.1:$port/health" >/dev/null 2>&1 && exit 0
  sleep 0.2
done
echo "arm bridge did not answer; see $state/arm-bridge.log" >&2; exit 1
