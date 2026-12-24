#!/usr/bin/env bash
# Drive one demo lane on a Windows host, from the repository root (.github/workflows/windows-e2e-signals.yml).
#
#   scripts/windows_e2e.sh web|android
#
# The same steps run in two shells: Git Bash on native Windows, and Ubuntu inside WSL2 as root. A
# WSL2 distribution starts empty, so that side also installs what the runner image already carries.
set -euo pipefail

lane=${1:?usage: windows_e2e.sh web|android}
root=$PWD
native=0
script_ext=""
if [ "${OS:-}" = Windows_NT ]; then
	native=1
	script_ext=.bat
fi

say() { printf '\n== %s\n' "$*"; }
bajutsu() { uv run --no-sync bajutsu "$@"; }

if [ "$native" -eq 0 ]; then
	export DEBIAN_FRONTEND=noninteractive
	apt-get update -qq
	apt-get install -y -qq make curl unzip >/dev/null
	command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
	export PATH="$HOME/.local/bin:$PATH"
fi

web() {
	uv sync --no-dev --extra web
	say "help, through a pipe"
	bajutsu --help | cat
	if [ "$native" -eq 0 ]; then
		uv run --no-sync playwright install --with-deps chromium
		say "web scenarios"
		make -C demos/web e2e
		return
	fi
	uv run --no-sync playwright install chromium
	(cd demos/web/app && exec uv run --no-sync python -m http.server 8787 --bind 127.0.0.1 >/dev/null 2>&1) &
	for _ in $(seq 1 100); do
		curl -sf -o /dev/null http://127.0.0.1:8787/index.html && break
		sleep 0.2
	done
	curl -sf -o /dev/null http://127.0.0.1:8787/index.html || {
		echo "the demo server did not answer on 127.0.0.1:8787 within 20 s" >&2
		exit 1
	}
	say "web scenarios"
	BAJUTSU_MIN_WAIT_TIMEOUT=10 bajutsu run --target web --backend web \
		--config demos/web/demo.config.yaml --no-network --exclude network,stream --workers 2
	say "doctor"
	bajutsu doctor --target web --backend web --config demos/web/demo.config.yaml
	say "the server is refused with a reason"
	refusal=$(bajutsu serve 2>&1) && {
		echo "serve started on native Windows" >&2
		exit 1
	}
	grep -F "inside WSL2" <<<"$refusal"
}

install_android_sdk() {
	if [ "$native" -eq 1 ]; then
		ANDROID_HOME=$(cygpath -u "$ANDROID_HOME")
		export JAVA_HOME=$JAVA_HOME_17_X64
	else
		apt-get install -y -qq openjdk-17-jdk-headless >/dev/null
		export ANDROID_HOME=$HOME/android-sdk JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64
		mkdir -p "$ANDROID_HOME/cmdline-tools"
		curl -sSfo /tmp/cmdline-tools.zip \
			https://dl.google.com/android/repository/commandlinetools-linux-11076708_latest.zip
		unzip -q /tmp/cmdline-tools.zip -d "$ANDROID_HOME/cmdline-tools"
		mv "$ANDROID_HOME/cmdline-tools/cmdline-tools" "$ANDROID_HOME/cmdline-tools/latest"
	fi
	tools=$ANDROID_HOME/cmdline-tools/latest/bin
	# The image built for tests. The one with Google's apps spends minutes on their first start, and the
	# nested virtualization of a hosted runner cannot keep up: the device stops answering.
	image="system-images;android-34;aosp_atd;x86_64"
	export PATH="$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$PATH"
	# `yes` ends on a closed pipe, which pipefail would report as this step's result.
	(yes || true) 2>/dev/null | "$tools/sdkmanager$script_ext" --licenses >/dev/null
	"$tools/sdkmanager$script_ext" emulator platform-tools "platforms;android-34" "$image" >/dev/null
	echo no | "$tools/avdmanager$script_ext" create avd -n e2e -d pixel_6 -k "$image" --force >/dev/null
}

gradle() { (cd "$1" && "./gradlew$script_ext" -q "$2"); }

# Keep the system's "isn't responding" dialogs off the screen, as the Linux lane does and for the same
# reason: see `ANR_QUIET` in demos/showcase/android/Makefile.
quiet_system_dialogs() {
	adb shell settings put global hide_error_dialogs 1
	adb shell am broadcast -a android.intent.action.CLOSE_SYSTEM_DIALOGS >/dev/null
	echo "hide_error_dialogs=$(adb shell settings get global hide_error_dialogs | tr -d '\r')"
}

# Which process stopped responding, and what held the CPU then. With the dialogs off, a starved device
# otherwise shows only as a slow read or a refused tap.
report_device_load() {
	say "device load"
	adb shell cat /proc/loadavg || true
	adb shell dumpsys cpuinfo | head -14 || true
	adb logcat -d -b system,main | grep -A 24 ' ANR in ' | cut -c1-200 | head -120 || true
}

boot_emulator() {
	# The Linux lane's size where it fits. The whole WSL2 machine holds half of the runner's memory.
	local memory=4096
	[ "$native" -eq 0 ] || memory=8192
	emulator -accel-check
	emulator -avd e2e -no-window -gpu swiftshader_indirect -noaudio -no-boot-anim -no-snapshot \
		-memory "$memory" -cores 2 >"$root/emulator.log" 2>&1 &
	local started=$SECONDS
	until adb shell getprop sys.boot_completed 2>/dev/null | grep -q 1; do
		if [ $((SECONDS - started)) -gt 600 ]; then
			tail -40 "$root/emulator.log" >&2
			echo "the emulator did not boot within 600 s" >&2
			exit 1
		fi
		sleep 3
	done
	# A first boot reports complete with minutes of broadcasts still queued, longer than the drain that
	# a run bounds before each launch. A queue that never empties is left for the run to report.
	adb shell timeout 600 cmd activity wait-for-broadcast-idle >/dev/null || true
	echo "ready in $((SECONDS - started)) s"
	adb logcat -G 16M
	# This image skips drawing to save time, and the recordings need it.
	adb shell setprop debug.hwui.drawing_enabled 1
	trap report_device_load EXIT
	for scale in window_animation_scale transition_animation_scale animator_duration_scale; do
		adb shell settings put global "$scale" 0
	done
}

android() {
	uv sync --no-dev --extra android
	install_android_sdk
	say "builds"
	gradle demos/showcase/android :compose:assembleA11yDebug
	gradle BajutsuAndroidUIAutomatorServer :server:assembleDebug
	gradle BajutsuAndroidUIAutomatorServer :server:assembleDebugAndroidTest
	# The idle Gradle daemons would keep gigabytes that the emulator needs.
	gradle demos/showcase/android --stop
	say "emulator"
	boot_emulator
	for scenario in smoke evidence; do
		say "android $scenario"
		quiet_system_dialogs
		BAJUTSU_MIN_WAIT_TIMEOUT=15 bajutsu run --target showcase-compose --udid booted \
			--backend android --config demos/showcase/showcase.config.yaml \
			--scenario "demos/showcase/scenarios/$scenario.yaml"
	done
	# `evidence` records the screen, and stopping a recording is host-specific.
	say "recordings"
	find runs -name '*.mp4' -size +0 | grep .
	# A recording cut off before it was finalized has bytes but no index, so nothing can play it.
	# The output decides, not the exit status: what `grep -L` returns differs between versions.
	local unplayable
	unplayable=$(grep -rLaF moov --include='*.mp4' runs || true)
	if [ -n "$unplayable" ]; then
		printf 'no moov atom, so the clip cannot play:\n%s\n' "$unplayable" >&2
		exit 1
	fi
}

case $lane in
web | android) "$lane" ;;
*)
	echo "unknown lane: $lane" >&2
	exit 2
	;;
esac
