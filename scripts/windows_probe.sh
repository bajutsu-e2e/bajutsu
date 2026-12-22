#!/usr/bin/env bash
# Temporary feasibility probe for the Windows-host proposal: `web` or `android`, from the repo root.
# Runs under Git Bash on Windows and under Ubuntu in WSL2.
set -uo pipefail

lane=$1
say() { printf '\n##### %s\n' "$*"; }
bat=""
[ "${OS:-}" = Windows_NT ] && bat=.bat
rc=0

if [ -z "$bat" ]; then
	export DEBIAN_FRONTEND=noninteractive
	apt-get update -qq && apt-get install -y -qq make curl unzip openjdk-17-jdk-headless >/dev/null 2>&1
	command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh >/dev/null 2>&1
	export PATH="$HOME/.local/bin:$PATH"
else
	# What the proposal would make lazy, patched for this job alone.
	sed -i 's/^import pty$//; s/master, slave = pty.openpty()/import pty; master, slave = pty.openpty()/' bajutsu/common/drivers/xcuitest/touch_monitor.py
	sed -i 's/^from bajutsu.repl.tui import run as run_tui$/run_tui = None/' bajutsu/repl/cli.py
fi
uv sync -q --extra web --extra android
run() { uv run --no-sync bajutsu "$@"; }

if [ "$lane" = web ]; then
	say "help"
	run --help 2>&1 | tail -8
	if [ -n "$bat" ]; then uv run --no-sync playwright install chromium; else uv run --no-sync playwright install --with-deps chromium; fi >/dev/null 2>&1
	(cd demos/web/app && exec uv run --no-sync python -m http.server 8787 --bind 127.0.0.1 >/dev/null 2>&1) &
	for _ in $(seq 1 100); do curl -sf -o /dev/null http://127.0.0.1:8787/index.html && break; sleep 0.2; done
	say "smoke"
	run run --target web --backend web --config demos/web/demo.config.yaml --no-network --scenario demos/web/scenarios/smoke.yaml 2>&1 | tail -30
	say "every web scenario, two workers"
	BAJUTSU_MIN_WAIT_TIMEOUT=10 run run --target web --backend web --config demos/web/demo.config.yaml --no-network --exclude network,stream --workers 2 2>&1 | tail -40 || rc=1
	say "serve"
	timeout 20 uv run --no-sync bajutsu serve --config demos/web/demo.config.yaml --port 8799 2>&1 | tail -15
	exit "$rc"
fi

if [ -z "$bat" ]; then
	export ANDROID_HOME=$HOME/sdk JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64
	mkdir -p "$ANDROID_HOME/cmdline-tools"
	curl -sSfo /tmp/ct.zip https://dl.google.com/android/repository/commandlinetools-linux-11076708_latest.zip
	unzip -q /tmp/ct.zip -d "$ANDROID_HOME/cmdline-tools" && mv "$ANDROID_HOME/cmdline-tools/cmdline-tools" "$ANDROID_HOME/cmdline-tools/latest"
else
	ANDROID_HOME=$(cygpath -u "$ANDROID_HOME")
	JAVA_HOME=$JAVA_HOME_17_X64
	export JAVA_HOME
fi
tools=$ANDROID_HOME/cmdline-tools/latest/bin
export PATH="$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$PATH"
image="system-images;android-34;google_apis;x86_64"
yes 2>/dev/null | "$tools/sdkmanager$bat" --licenses >/dev/null 2>&1
"$tools/sdkmanager$bat" emulator platform-tools "platforms;android-34" "$image" >/dev/null 2>&1
say "acceleration"
emulator -accel-check
say "builds"
for build in demos/showcase/android:compose:assembleA11yDebug BajutsuAndroidUIAutomatorServer:server:assembleDebug BajutsuAndroidUIAutomatorServer:server:assembleDebugAndroidTest; do
	(cd "${build%%:*}" && "./gradlew$bat" -q ":${build#*:}" 2>&1 | tail -8)
done
ls -l demos/showcase/android/compose/build/outputs/apk/a11y/debug/
echo no | "$tools/avdmanager$bat" create avd -n probe -d pixel_6 -k "$image" --force >/dev/null 2>&1
say "boot"
start=$SECONDS
emulator -avd probe -no-window -gpu swiftshader_indirect -noaudio -no-boot-anim -no-snapshot -memory 3072 -cores 2 >emulator.log 2>&1 &
booted=0
while [ $((SECONDS - start)) -lt 600 ]; do
	if adb shell getprop sys.boot_completed 2>/dev/null | grep -q 1; then booted=1; break; fi
	sleep 3
done
echo "booted=$booted after $((SECONDS - start))s"
tail -15 emulator.log
[ "$booted" = 1 ] || exit 1
for setting in window_animation_scale transition_animation_scale animator_duration_scale; do adb shell settings put global "$setting" 0; done
drive() { BAJUTSU_MIN_WAIT_TIMEOUT=15 run run --target showcase-compose --udid booted --backend android --config demos/showcase/showcase.config.yaml "$@" 2>&1 | tail -30; }
say "android smoke"
start=$SECONDS
drive --scenario demos/showcase/scenarios/smoke.yaml || rc=1
echo "took $((SECONDS - start))s"
say "android evidence, with video"
drive --scenario demos/showcase/scenarios/evidence.yaml || rc=1
find runs -name '*.mp4' -size +0 | head
exit "$rc"
