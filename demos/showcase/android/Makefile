# Build targets for the Android showcase pair — four products from two codebases
# (Compose × Views, each in an accessibility-on / -off flavor). See ../SPEC.md §2.
# Invoke from anywhere with `make -C demos/showcase/android <target>`.
#
# `run` / `doctor` land with the BE-0007 adb backend; until then these targets only build.
.PHONY: build-all wrapper \
	compose-build compose-noax-build compose-previous-build views-build views-noax-build e2e e2e-compose e2e-compose-a e2e-compose-b e2e-views e2e-pool e2e-network e2e-golden \
	e2e-fallback e2e-visual e2e-conformance e2e-fault-injection e2e-app-crash e2e-notification-banner e2e-codegen e2e-device-group \
	e2e-location-connect clean

HERE := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
# Every Gradle call goes through the 429 retry wrapper: shared CI runner IPs get rate limited by
# Maven Central, which fails a cold resolution with `Received status code 429`. It retries only that.
GRADLEW := $(abspath $(HERE)/../../../scripts/gradle_retry_429.sh) $(HERE)/gradlew
ROOT   := $(abspath $(HERE)/../../..)
CONFIG := $(HERE)/../showcase.config.yaml
# The attached emulator/device serial; `booted` resolves to the first ready one (adb.resolve_serial).
SERIAL ?= booted
# The core id/tap/type/value scenarios BE-0007 confirmed pass on device (2026-07-07): id resolution,
# taps, text entry, and value assertions against the Compose a11y twin (dotted SPEC ids verbatim).
# BE-0223 taught the adb driver to drive the native tab bar (a Compose NavigationBarItem resolves the
# shared cross-backend selector `{ label, traits: [button] }`), so the tab-switching scenarios rejoin
# the lane: `search` / `data_driven` (Search), `relaunch` (Log), `system` (Permissions) — all verified
# on device. `navigation` (BE-0208 unit 5) never leaves the launch (Stable) tab: tap a catalog row to
# push Horse Detail, toggle the favorite, then pop back via the cross-backend `back` step (Android
# system key) — detail-screen assertions and back-navigation. The golden element-tree check is a
# separate target (`e2e-golden`, BE-0208 unit 4).
#
# The sheet/cover flows `components` / `modals` rejoin the lane (BE-0208 unit 5): they pass on the
# local hardware-accelerated arm64 emulator but their 5s sheet-open waits risk timing out on the CI
# x86_64 software renderer, which draws a modal more slowly. The shared scenarios can't be retuned
# per backend, so instead this lane raises the wait *ceiling* via BAJUTSU_MIN_WAIT_TIMEOUT (below):
# a condition wait returns the instant the sheet presents, so the larger floor never slows the flow
# — it only gives the software renderer time before the step is failed.
#
# Every on-device target sets that floor, not just the scenario lanes. `e2e-golden`, `e2e-fallback`,
# and `e2e-visual` were left without it, so their first wait — the Stable catalog's `stable.row.1`,
# the same one `smoke` opens with — got the scenario's bare 10s while `e2e` gave it 15s. The app's
# first render after launch outruns 10s on this emulator often enough that both jobs failed on it
# with `step 0 (wait): wait timeout`, on a warm AVD, while the scenario lanes passed the identical
# wait. The floor is a ceiling on a condition wait, so a fast render still returns at once.
#
# The deep-scroll flows `controls` / `notices` rejoin the lane (BE-0208 unit 5), and `system` /
# `modals` (above) reveal their far targets the same way since this lane's own audit. All four reveal
# a far target with `scroll` (BE-0326) — `controls` the segmented-control value node below the
# buttons, `notices` a list row well below the fold — a bounded, non-inertial step that re-queries
# the tree and stops the moment the target is on-screen, rather than a swipe chain tuned to a
# fixed distance.
# A fixed-distance chain scrolls far less of Android's dense screen (2400px) than of iOS's (~900pt);
# `scroll`'s re-query removes the need to retune the distance per backend. All four are verified by
# this lane's own x86_64 CI run rather than a local arm64 emulator: `scroll` stops on a re-query of
# the tree, not on a travelled distance, so the two hosts differ in render speed, not in what it
# resolves against. The `gestures` swipe chain below still rests on unit 5's other half: the default
# directional swipe travels a screen *fraction* (`_SWIPE_FRACTION`,
# bajutsu/common/orchestrator/actions/handlers/gestures.py), so it covers the same proportion on either
# backend.
#
# The interrupt-handler flow `interrupts` joins the lane (BE-0314): a syntax demo whose `interrupts`
# entry never actually fires against the real app (its `condition` matches nothing on-screen), so the
# flow underneath is the stable→horse→favorite one `firstlook.yaml` already runs here — no app or
# config change needed. What it adds over `firstlook` is the *check* path against a live tree: a
# `wait` rides its own poll tree at no extra cost, and a bare act step pays one extra `query()` for
# the guard (`loop.py`'s `_InterruptGuard.clear_before_act`, since this scenario declares no
# `screenChanged` policy) — so a never-matching handler is proven on a real device to disturb
# nothing and to cost one bounded read per act, which no fast-suite fake can show. It joins
# `E2E_VIEWS_SCENARIOS` too: its ids carry both dotted SPEC and underscore Android Views forms
# (BE-0221), the same ones `firstlook` already proved on the Views tree.
#
# The single-touch gesture flow `gestures` rejoins the lane (BE-0208 unit 5): its long-press already
# landed, but the double-tap did not register through adb's `input tap ; input tap` (each tap spawns
# a fresh `input` JVM, so the inter-tap gap overruns the platform double-tap window even chained in
# one round-trip). The adb driver now drives a double-tap with a raw `sendevent` touch sequence on a
# rooted device (the `e2e` target roots the emulator below), which fires both taps inside the window;
# on a non-rooted device it falls back to `input tap` unchanged. Verified on a local arm64 emulator.
#
# The runtime-permission flow `permission` joins the lane (BE-0208 unit 6, exercising BE-0210's
# up-front grant). This is the *same* permission.yaml the iOS lane runs: the grant mechanism is in
# config, not the scenario, so one file serves both. showcase-compose grants POST_NOTIFICATIONS up
# front (`grantPermissions` → `pm grant`), so the RequestPermission contract short-circuits to granted
# with no dialog; the scenario's `systemAlert` interrupts entry therefore never fires here — no LLM, no fixed
# sleep on the CI lane (on iOS, where notifications can't be pre-granted, that guard taps "Allow"
# instead). Verified on a local arm64 emulator.
#
# The device-control flow `device` joins the lane (BE-0208 unit 5): it overrides the GPS location
# (`emu geo fix`) and round-trips the clipboard, then re-asserts the settled screen. This is the *same*
# device.yaml the iOS lane runs — `setLocation` and the clipboard are advertised by every device
# backend (clipboard via simctl on iOS, the in-app BajutsuAndroid receiver on Android, BE-0233), so one
# file is preflight-clean on iOS and Android alike (the `push` half lives in push.yaml). It
# runs on the Stable launch tab, needing no tab-bar navigation. `cmd clipboard` is a no-op on-device,
# so the clipboard runs through the receiver the showcase embeds — the read-back is the strong
# assertion PR #934 wanted. Verified on a local arm64 emulator.
#
# The multi-touch gesture flow `gestures_multitouch` joins the lane (BE-0232): the adb driver now
# drives a pinch / rotate as a raw two-slot `sendevent` sweep on the rooted emulator (two contacts
# moving together across interleaved frames), so the shared scenario that iOS runs on XCUITest runs
# unchanged on Android. Unlike the single-touch `gestures` double-tap there is no `input` fallback —
# a two-finger gesture cannot be approximated — so it requires root (the `e2e` target runs `adb root`)
# and fails loudly otherwise. Verified on a local arm64 emulator.
#
# The resident UI Automator server now injects a two-finger gesture through `UiAutomation`, which needs
# no root, and the driver asks it before the `sendevent` sweep. Under `adb root` the lane would pass on
# either route, so the `e2e` target ends with one more `gestures_multitouch` run after `adb unroot`:
# that run can pass only through the server, which is what makes CI prove the unrooted route.
#
# `adb unroot` restarts adbd, and the restart can drop the very connection the command waits on
# (`unable to connect for unroot: closed`) even when the restart went through (#2440). So its exit
# status is not the verdict: each of a bounded number of attempts waits for the device, then reads the
# uid adbd actually runs as, and only a non-zero uid ends the loop — `UNROOT_ATTEMPTS` failures in a
# row fail the target loudly instead of running the unrooted pass as root.
#
# The scenario-authoring flows `extract` / `foreach` join the lane (BE-0285): the web slice (#1184)
# proved them on Playwright, and this is their adb twin. `extract` captures the Log counter's live
# value and reuses it (Log tab, exercised by `relaunch` already); `foreach` iterates the five Stable
# rows and opens each detail, so the tree mutates between iterations — the push/pop a frozen fake
# cannot represent (the whole point of BE-0285). Both reuse the Stable/Log instruments the lane
# already drives, need no app change, and carry both id forms so they run on Views too.
#
# The text-editing flow (select/copy/clear/delete, text_editing.yaml) is not in the lane yet. The
# driver now reads an editable field's text as its `value` (#2388), so `clear` and the `value` checks
# can work here; adding the whole file stays a follow-up that needs its own on-device run. Its
# select/copy half already runs as `text_selection_android` (issue #2389): the clipboard starts on a
# sentinel, so the read-back proves the Ctrl+C chord copied the field's text, and (since a collapsed
# caret copies nothing) that Ctrl+A selected all of it. It carries both id forms, so it runs on Views
# too. Verified on a local arm64 emulator (API 34), Compose and Views alike.
#
# The wheel picker flow `picker_wheel` joins both lanes (BE-0480): the resident server's
# `/setPickerValue` steps an `android.widget.NumberPicker` one row at a time through accessibility
# scroll actions, so the shared scenario iOS runs on XCUITest runs unchanged here. Both apps render
# the picker screen under SHOWCASE_PICKERS — Views natively, Compose through `AndroidView` — and the
# scenario's ids carry both forms.
#
# `app_android` hands the screen to the system Settings app with the `app:` step and back, twice
# (issue #2393); Settings ships on every emulator image, so it needs no extra install. Compose only:
# Views' `singleTask` MainActivity finishes the pushed HorseDetailActivity when `leave_app` starts it
# again, so the scenario's first return would find the catalog instead of the detail screen.
#
# `webview` enters the hybrid screen's WebView with a `web:` block (BE-0482): bajutsu forwards the
# WebView's DevTools socket, which both apps open with `Bajutsu.enableWebViewDebugging` right before
# they create the WebView, and taps and types inside the page over the Chrome DevTools Protocol. The
# call loads the WebView provider, so the apps make it on that screen alone rather than in
# `Application.onCreate`: an early load exposes every other scenario to a relaunch when the WebView
# package's overlays change. Both apps render the screen under
# SHOWCASE_WEBVIEW, and `within` carries both id forms. Verified on a local arm64 emulator (API 34),
# Compose and Views alike.
#
# `open_url_android` launches on the Log deep link, then opens deep links mid-scenario with `openUrl`
# (BE-0487), the launch URL included, through `am start --activity-single-top`. Compose only: its
# ids carry the dotted form alone, and the URLs name the Compose app's own scheme.
#
# `text_entry_password_android` types 7-bit text into a masked field through the resident server's
# `/keys` (BE-0548); both apps render the sign-in screen under SHOWCASE_SIGNIN, and its ids carry
# both forms. It is the least settled entry here. On an emulator under heavy host load, `type`
# steps took 5-26 s, one run on Views lost the `/keys` reply after the first key (the driver does
# not resend, so the scenario's own assertion fails the run, by design), and one run found the
# resident server cold. It has no run history on the software-rendered CI emulator yet, so a red
# one is worth rerunning once before reading it as a regression. Moving it to its own per-PR
# signal job, as the `adb connect` location run below does, is the follow-up if CI shows it flaky.
#
# Observed network capture lands in its own `e2e-network` target below (BE-0283); mocked network
# (deterministic stub responses) stays a follow-up.
#
# CI runs the Compose set as two shards on two emulators (BE-0561), so the list is written as its two
# halves; `E2E_SCENARIOS` is their union and keeps its order. The split is by measured duration, not
# by count: the first half also carries the unrooted multitouch rerun. A new scenario joins whichever
# half is shorter.
E2E_COMPOSE_A_SCENARIOS := smoke firstlook navigation search data_driven relaunch system components \
	modals controls notices gestures gestures_multitouch orientation
E2E_COMPOSE_B_SCENARIOS := permission device extract foreach interrupts text_entry_android \
	text_entry_password_android text_selection_android picker_wheel select_photos select_photo_single \
	app_android location_android webview open_url_android push push_android
E2E_SCENARIOS := $(E2E_COMPOSE_A_SCENARIOS) $(E2E_COMPOSE_B_SCENARIOS)

# Raise the condition-wait ceiling for this lane only: the CI x86_64 software-rendered emulator
# presents sheets/covers slower than the shared scenarios' 5s waits allow. A wait returns as soon as
# it is satisfied, so this is a safe upper bound, not a fixed delay (bajutsu/common/orchestrator/waits/_functions.py).
E2E_WAIT_FLOOR ?= 15

# Quiet by default. Debug here writes a line per read, which measurably lengthened the lane, and the
# investigation it was added for is over: it named the double tap's interval as the cause, and the two
# things worth hearing about — the read-lag barrier spending its budget, and the settle poll falling
# through its deadline — are warnings, so they still print. Raise it for the next timing puzzle:
# `make -C demos/showcase/android e2e E2E_LOG_LEVEL=DEBUG`.
E2E_LOG_LEVEL ?= WARNING
E2E_ENV = BAJUTSU_MIN_WAIT_TIMEOUT=$(E2E_WAIT_FLOOR) BAJUTSU_LOG_LEVEL=$(E2E_LOG_LEVEL)

# The second Android UI toolkit (BE-0221): Compose surfaces the dotted SPEC id verbatim, Views maps
# it to underscores (`android:id` allows neither `.` nor `-`), and each scenario's selectors list both
# forms (`id: [stable.refresh, stable_refresh]`) so one file resolves against either tree. Running the
# shared scenarios on Views too turns "the shared scenarios run unchanged on Android" from a claim
# true for one toolkit into a guarantee checked for both, on every push/PR. Views runs the subset
# whose selectors carry both id forms and that is verified on the Views tree; `components` / `modals`
# stay Compose-only until their id forms and modal timing are confirmed on Views (a BE-0221 follow-up).
# The underscore form belongs only in a scenario some Views lane runs — this list, or a lane that
# drives `showcase-views` directly (`e2e-device-group`, whose scenarios declare the target
# themselves). Anywhere else no lane resolves it, so a typo in it could never fail (issue #2233).
# `device.yaml` carries the underscore form, so it joins (verified on a local arm64 emulator).
E2E_VIEWS_SCENARIOS := smoke firstlook navigation search data_driven relaunch system extract foreach \
	interrupts device text_entry_android text_entry_password_android text_selection_android picker_wheel select_photos select_photo_single location_android \
	webview push push_android

# The wrapper jar IS committed (like any standard Android repo), so a fresh clone builds with no
# extra step. Only run this to bump the pinned Gradle version — never as part of a build, since it
# rewrites the tracked gradlew/properties and would dirty the tree. It goes through the committed
# `./gradlew` (not a system-installed gradle), so no extra tool is needed.
GRADLE_VERSION := 8.9
wrapper:
	cd $(HERE) && $(GRADLEW) wrapper --gradle-version $(GRADLE_VERSION)

build-all: compose-build compose-noax-build views-build views-noax-build

# Each build lands at <module>/build/outputs/apk/<flavor>/debug/<module>-<flavor>-debug.apk,
# exactly where showcase.config.yaml's android targets point their subject.path.
compose-build:
	cd $(HERE) && $(GRADLEW) :compose:assembleA11yDebug
compose-noax-build:
	cd $(HERE) && $(GRADLEW) :compose:assembleNoaxDebug
# The "previous" release of showcase-compose under the same applicationId (BE-0447's update scenario).
compose-previous-build:
	cd $(HERE) && $(GRADLEW) :compose:assemblePreviousDebug
views-build:
	cd $(HERE) && $(GRADLEW) :views:assembleA11yDebug
views-noax-build:
	cd $(HERE) && $(GRADLEW) :views:assembleNoaxDebug

# On-device e2e for both a11y twins over the adb backend (BE-0007 / BE-0221). Builds each APK —
# bajutsu's launch installs it from the config's subject.path — then runs each passing scenario with a
# clean state (the default erase = `pm clear`): Compose over the full set, Views over the id-form-
# verified subset. Not part of `make check`: it needs a booted AVD, so it is driven by
# .github/workflows/android-e2e.yml (Linux + KVM), the Android twin of the iOS and web e2e lanes.
# `adb root` restarts adbd as root so the `gestures` double-tap can write /dev/input via `sendevent`
# (the google_apis image allows it; the driver falls back to `input tap` when it cannot). `wait-for-
# device` blocks until the restarted adbd reconnects before the first scenario runs. Both act on the
# single attached AVD (this lane, like the local flow, only ever has one) rather than `-s $(SERIAL)`.
# Suppress the system's crash / "isn't responding" dialogs for the emulator session.
#
# A cold-created AVD loads its snapshot into a thrashing system, and the Pixel Launcher regularly
# misses its ANR deadline while the first scenario is launching. The dialog that follows takes the
# foreground window, so the run's very first `wait` polls the dialog's tree instead of the app and
# times out — with the app fully drawn behind it. That failure took this lane four times on one PR.
#
# Selecting "Close app" would clear one dialog; `hide_error_dialogs` stops them being posted at all,
# which is the same intent without a coordinate tap on a system surface whose button labels are
# locale-dependent. The app under test is unaffected: the setting governs the system's error UI, not
# whether a process is killed, so a genuine app ANR still ends the run — it just ends it with the
# app's own failure rather than with a dialog the scenario cannot see past.
#
# The broadcast that follows closes one that is already up: the setting only governs dialogs posted
# after it, so a lane that starts with the launcher already wedged would otherwise still open on a
# blocked foreground window. `hide_error_dialogs=1` should hold for the rest of the emulator's
# session once set, but a multi-scenario lane (`e2e`, `run-flutter-android`) calls it again before
# every scenario in its loop rather than trust that once at the top of the job — each call is three
# fast adb round trips, and the alternative is re-diagnosing a mid-loop dialog from a bare timeout.
#
# The tap-based counterpart is showcase.config.yaml's per-target `interrupts`: it covers a
# `bajutsu run` invoked outside any make target, which this setting therefore never reaches. It
# answers the locale half of the objection above — the selector is a resource id, not a button
# label — and still acts on the system surface (a node-level click on the resident channel, an
# `input tap` at the resolved node otherwise), which is acceptable because the *pair* of ids is
# exact: `aerr_wait` selects only the ANR dialog, and within it `aerr_close` names one node, so a
# resolve cannot reach `aerr_report`. Where this setting does reach, suppression stays preferred.
#
# The trailing echo reads the setting straight back rather than trusting the `put` succeeded: a
# lane that fails downstream on an ANR dialog anyway (`adb`'s own failure, a wrong scope, a device
# that dropped the setting) should say so in its own log line, not leave that ambiguity for whoever
# investigates the failure to resolve by re-running and guessing.
#
# `$(ADB)` rather than a bare `adb` so a lane with more than one device attached can address each in
# turn without a second copy of these bodies: `e2e-pool` overrides it per device, and every
# single-device lane leaves the default, expanding to exactly what it did before. `ADB_LABEL` names
# the device in the read-back on the lanes that need it, which is the whole point of the read-back
# when two devices could be the one that dropped the setting.
ADB ?= adb
# Bounded attempts at `e2e`'s `adb unroot` (#2440) — see the `adb unroot` note in the lane comment above.
UNROOT_ATTEMPTS ?= 5
ADB_LABEL ?=
ANR_QUIET = $(ADB) shell settings put global hide_error_dialogs 1 && $(ADB) shell am broadcast -a android.intent.action.CLOSE_SYSTEM_DIALOGS >/dev/null && echo "ANR_QUIET$(ADB_LABEL): hide_error_dialogs=$$($(ADB) shell settings get global hide_error_dialogs | tr -d '\r')"

# Draw every touch on screen, so the captured video answers "where did it actually land" directly
# rather than by inference from the log. `show_touches` is a surface-level effect the input system
# draws, adding no window; `pointer_location` adds a secure system overlay with a coordinate strip.
# The pair is the visual half of the diagnostics BAJUTSU_LOG_LEVEL turns on: the log says which frame
# a selector resolved to, and the video says which pixel the finger reached.
#
# On the scenario lanes only. `e2e-golden` / `e2e-fallback` compare an element tree and `e2e-visual`
# compares pixels against a committed baseline, so an overlay there is a false diff waiting to
# happen — those targets turn the pair off explicitly rather than trusting a fresh AVD's defaults,
# which also keeps a local run honest after someone has been debugging by hand.
TOUCH_DEBUG_ON = $(ADB) shell settings put system show_touches 1 && $(ADB) shell settings put system pointer_location 1
TOUCH_DEBUG_OFF = $(ADB) shell settings put system show_touches 0 && $(ADB) shell settings put system pointer_location 0

# `e2e` is split into shards that android-e2e.yml runs as parallel jobs, each on its own AVD:
# `e2e-compose-a` and `e2e-compose-b` (the two halves of the Compose set, the first plus the unrooted
# multitouch run) and `e2e-views` (the Views subset). `e2e-compose` runs both Compose halves in one
# session. Every shard shares the same prelude (`adb root`, TOUCH_DEBUG) and the same bounded
# `adb unroot` teardown, defined once below. `e2e` composes them for a local run.
define E2E_ROOT
	adb root && adb wait-for-device
	$(TOUCH_DEBUG_ON)
endef

define E2E_UNROOT
	for attempt in $$(seq 1 $(UNROOT_ATTEMPTS)); do \
		adb unroot || true; \
		adb wait-for-device; \
		uid=$$(adb shell id -u 2>/dev/null | tr -d '\r'); \
		if [ "$$uid" -gt 0 ] 2>/dev/null; then echo "adb unroot: uid=$$uid (attempt $$attempt)"; exit 0; fi; \
		echo "adb unroot: attempt $$attempt left uid='$$uid'"; \
	done; \
	echo "adb unroot: adbd still runs as root after $(UNROOT_ATTEMPTS) attempts" >&2; exit 1
endef

# One emulator serves both shards, so they must never overlap: under `make -j` they would interleave
# their `adb root` / `adb unroot` and installs on the same $(SERIAL). Both APKs are built up front so a
# compile error fails before the first scenario, and the shards run as ordered recipe lines.
e2e: compose-build views-build
	$(MAKE) e2e-compose
	$(MAKE) e2e-views

# The Compose scenarios named in $(1), rooted, then unrooted again.
define e2e_compose_run
	$(E2E_ROOT)
	cd $(ROOT) && for s in $(1); do \
		echo "=== showcase-compose / $$s ==="; \
		$(ANR_QUIET) && \
		$(E2E_ENV) \
		uv run bajutsu run --scenario demos/showcase/scenarios/$$s.yaml \
			--target showcase-compose --udid $(SERIAL) --backend android --config $(CONFIG) || exit 1; \
	done
	$(E2E_UNROOT)
endef

define E2E_COMPOSE_MULTITOUCH_UNROOTED
	echo "=== showcase-compose / gestures_multitouch (unrooted) ==="
	$(ANR_QUIET)
	cd $(ROOT) && $(E2E_ENV) uv run bajutsu run \
		--scenario demos/showcase/scenarios/gestures_multitouch.yaml \
		--target showcase-compose --udid $(SERIAL) --backend android --config $(CONFIG)
endef

e2e-compose: compose-build
	$(call e2e_compose_run,$(E2E_SCENARIOS))
	$(E2E_COMPOSE_MULTITOUCH_UNROOTED)

e2e-compose-a: compose-build
	$(call e2e_compose_run,$(E2E_COMPOSE_A_SCENARIOS))
	$(E2E_COMPOSE_MULTITOUCH_UNROOTED)

e2e-compose-b: compose-build
	$(call e2e_compose_run,$(E2E_COMPOSE_B_SCENARIOS))

e2e-views: views-build
	$(E2E_ROOT)
	cd $(ROOT) && for s in $(E2E_VIEWS_SCENARIOS); do \
		echo "=== showcase-views / $$s ==="; \
		$(ANR_QUIET) && \
		$(E2E_ENV) \
		uv run bajutsu run --scenario demos/showcase/scenarios/$$s.yaml \
			--target showcase-views --udid $(SERIAL) --backend android --config $(CONFIG) || exit 1; \
	done
	$(E2E_UNROOT)

# The in-app setLocation route on the emulator lane (BE-0481). `e2e` runs location_android.yaml over
# the local `emulator-<port>` serial, which takes the console's `emu geo fix`; this target runs it again
# over the same emulator reached with `adb connect`, whose `<host>:<port>` serial has no console adb can
# reach, so the routing sends it in-app: the `appops` grant, BajutsuAndroid's location receiver, and
# its result codes — the path a real device takes, which no emulator-serial run would touch. The
# emulator's adbd listens on its console port plus one. CI runs it as its own per-PR signal job,
# `location over adb connect (adb)`, outside the required gate until it has a run history. With
# more than one device attached, name the emulator: `SERIAL=emulator-5554 ADB="adb -s emulator-5554"`.
e2e-location-connect: compose-build views-build
	$(ADB) wait-for-device
	$(ANR_QUIET)
	serial="$(SERIAL)"; \
	[ "$$serial" != booted ] || serial=$$(adb devices | awk '$$1 ~ /^emulator-[0-9]+$$/ && $$2 == "device" { print $$1; exit }'); \
	case "$$serial" in emulator-[0-9]*) ;; *) echo "SERIAL must name a local emulator, got '$$serial'" >&2; exit 1 ;; esac; \
	remote=127.0.0.1:$$(( $${serial#emulator-} + 1 )); \
	adb connect "$$remote" | grep -q "connected to" || { echo "adb connect $$remote failed" >&2; exit 1; }; \
	trap 'adb disconnect "$$remote" >/dev/null 2>&1' EXIT; \
	adb -s "$$remote" wait-for-device; \
	cd $(ROOT) && for t in showcase-compose showcase-views; do \
		echo "=== $$t / location_android (adb connect $$remote) ==="; \
		$(E2E_ENV) \
		uv run bajutsu run --scenario demos/showcase/scenarios/location_android.yaml \
			--target $$t --udid "$$remote" --backend android --config $(CONFIG) || exit 1; \
	done

# On-device network-capture assertion (BE-0283): a `request` assertion observes real emulator traffic
# end to end — the showcase GETs SHOWCASE_API_URL/horses over OkHttp, BajutsuAndroid's interceptor
# reports the exchange to the host collector, and the runner bridges that collector to the emulator
# with `adb reverse` (the transport under test). net_stub.py stands up a throwaway host endpoint the
# emulator reaches at 10.0.2.2 (its host-loopback alias); the scenario points SHOWCASE_API_URL there.
# Backgrounded and trap-killed so the port never leaks past the run. Not part of `make check` (needs a
# booted AVD); android-e2e.yml drives it in its own job. Compose only — one toolkit proves the wire.
# must match SHOWCASE_API_URL in demos/showcase/scenarios/network_android.yaml — not override-safe.
# Keep the comment on its own line: an inline `# …` after a `:=` value leaves the whitespace before
# the `#` in the variable, so the port would carry trailing spaces into the curl URL and net_stub arg.
E2E_NET_STUB_PORT := 8770
e2e-network: compose-build
	adb wait-for-device
	$(ANR_QUIET)
	$(TOUCH_DEBUG_ON)
	cd $(ROOT) && ( python3 demos/showcase/android/net_stub.py $(E2E_NET_STUB_PORT) & \
		stub=$$!; trap "kill $$stub 2>/dev/null" EXIT; \
		ready=0; for i in $$(seq 1 50); do \
		  if curl -sf --max-time 1 -o /dev/null "http://127.0.0.1:$(E2E_NET_STUB_PORT)/"; then ready=1; break; fi; \
		  sleep 0.1; \
		done; \
		if [ "$$ready" -ne 1 ]; then echo "net_stub.py did not answer on port $(E2E_NET_STUB_PORT) within the readiness timeout" >&2; exit 1; fi; \
		$(E2E_ENV) \
		uv run bajutsu run --scenario demos/showcase/scenarios/network_android.yaml \
			--target showcase-compose --udid $(SERIAL) --backend android --config $(CONFIG) )

# The concurrent-device pool run (BE-0298): four scenarios through ONE `bajutsu run --workers 2`
# over two booted emulators, so the device pool has to keep both workers busy at once and its
# isolation claim — a per-worker serial and a per-worker `run_dir/<sid>` evidence dir, no shared mock
# port or index — is exercised against real `adb` contention rather than the fabricated udids
# `tests/runner/test_pool.py` drives. `SERIALS` is the comma list `bajutsu run --udid` resolves into
# the pool (`--workers` is capped to its size), which is why this target takes it rather than the
# single `SERIAL` every other target here uses. One invocation, not the per-file loop `e2e` runs: the
# workers must share one pool, and four scenarios over two devices is one cold resident startup and
# one reuse per device.
#
# The per-device prelude below is the same one `e2e` applies, reached by overriding `ADB` to address
# each device: `e2e` can use the bare default because that lane only ever has one device attached, and
# this one has two. `$$d` is the loop's own variable, so the override expands per iteration — which is
# why `ANR_QUIET` and `TOUCH_DEBUG_ON` are called here rather than copied, and why `ADB_LABEL` puts the
# serial in the read-back: on a red two-device run, "which device dropped the setting" is the question.
# `hide_error_dialogs` matters more here, not less — two emulators on the CI host's four cores make a
# missed ANR deadline likelier than the single-device lane's, and a dialog taking the foreground on
# either device would fail the run for a reason that is not the pool's. The animation scales are this
# lane's own: android-emulator-runner's `disable-animations` reaches only the emulator it booted, and
# this lane boots its second one itself, so both devices must be brought to the same configuration
# here or the pair is asymmetric.
#
# The scenarios are the state-neutral head of E2E_SCENARIOS: each drives only the app's own UI on its
# own device, so neither worker can influence the other through anything but the pool itself. `search`
# is deliberately not among them, unlike the iOS twin's set: this lane's emulators always cold-boot
# (both carry `-read-only`, see the workflow), so the run starts in the settling window that `smoke`'s
# own AVD-cache comment records killing `search`'s app process mid-run at `-cores 1` — and a killed
# process loses the typed query, which no condition wait can recover. `interrupts` takes its place: it
# keeps a worker busy for a comparable stretch over `firstlook`'s own flow, and what it adds is a
# bounded guard read per act (BE-0314), which is contention rather than state.
E2E_POOL_SCENARIOS := smoke firstlook navigation interrupts
# Two 1-core emulators draw the first row slower than the single 2-core one the 15s floor was sized
# for, so this lane needs the same headroom the iOS twin's `pool` job gives itself; a condition wait
# returns the instant it is satisfied, so a fast render pays nothing. `E2E_WAIT_FLOOR=…` still wins.
e2e-pool: E2E_WAIT_FLOOR = 30
e2e-pool: ADB = adb -s $$d
e2e-pool: ADB_LABEL = [$$d]
e2e-pool: compose-build
	@[ -n "$(SERIALS)" ] || { echo "SERIALS is empty: pass the comma list of booted device serials" >&2; exit 1; }
	for d in $$(echo "$(SERIALS)" | tr ',' ' '); do \
		adb -s $$d root && adb -s $$d wait-for-device && \
		$(ANR_QUIET) && \
		adb -s $$d shell settings put global window_animation_scale 0 && \
		adb -s $$d shell settings put global transition_animation_scale 0 && \
		adb -s $$d shell settings put global animator_duration_scale 0 && \
		$(TOUCH_DEBUG_ON) || exit 1; \
	done
	cd $(ROOT) && $(E2E_ENV) uv run bajutsu run \
		$(foreach s,$(E2E_POOL_SCENARIOS),--scenario demos/showcase/scenarios/$(s).yaml) \
		--workers 2 \
		--target showcase-compose --udid $(SERIALS) --backend android --config $(CONFIG)

# On-device golden element-tree assertion (BE-0006, BE-0208 unit 4) for the Compose a11y twin over
# adb. This runs the *same* golden.yaml the iOS lane runs; only the baseline dir differs. The adb tree
# differs from XCUITest's (each backend renders a distinct accessibility tree), so the
# Compose baseline — of the same name, lists.json — lives in its own dir,
# demos/showcase/scenarios/golden/goldens_android/, selected with `--goldens` (the iOS lane uses the
# default goldens/ beside the scenario). The comparison is field-level with a tolerant frame check
# (bajutsu/common/evidence/golden/_functions.py), so the baseline recorded on the local arm64 emulator also passes on the CI
# x86_64 one: identity / label / traits are stable across the ABI, only the density-scaled frame
# differs and it is only sanity-checked. The scenario runs on the Stable tab (the launch tab), so it
# needs no tab-bar navigation. Not part of `make check`: it needs a booted AVD, so
# android-e2e-signals.yml drives it in its own `golden (adb)` job, which runs this target then
# `e2e-fallback` in one AVD boot.
e2e-golden: compose-build
	$(ANR_QUIET)
	$(TOUCH_DEBUG_OFF)
	cd $(ROOT) && $(E2E_ENV) uv run bajutsu run \
		--scenario demos/showcase/scenarios/golden/golden.yaml \
		--goldens demos/showcase/scenarios/golden/goldens_android \
		--target showcase-compose --udid $(SERIAL) --backend android --config $(CONFIG)

# Guard the `uiautomator dump` fallback (BE-0245 unit 5). With the resident server built, reads are
# on the resident channel by default (bajutsu/common/platform_lifecycle/environments/android/android_environment.py), so `e2e` (the smoke job) and
# `e2e-golden` exercise that path; this target pins BAJUTSU_ADB_RESIDENT=0 to run the *same* golden
# through the dump path instead, so the fallback stays exercised on every run and the two paths are
# proven to yield the same element tree. Not part of `make check`: it needs a booted AVD, so
# android-e2e-signals.yml drives it right after `e2e-golden` in the same `golden (adb)` job's AVD
# session.
e2e-fallback: compose-build
	$(ANR_QUIET)
	$(TOUCH_DEBUG_OFF)
	cd $(ROOT) && BAJUTSU_ADB_RESIDENT=0 $(E2E_ENV) uv run bajutsu run \
		--scenario demos/showcase/scenarios/golden/golden.yaml \
		--goldens demos/showcase/scenarios/golden/goldens_android \
		--target showcase-compose --udid $(SERIAL) --backend android --config $(CONFIG)

# On-device visual regression (VRT, BE-0208 unit 4 visual dimension) for the Compose a11y twin over
# adb: pixel-compare the Stable catalog against the committed baseline
# demos/showcase/scenarios/visual/baselines_android/stable.png. Unlike the element-tree golden, a
# pixel baseline is host-specific — the CI x86_64 software renderer (swiftshader) and a local arm64
# emulator diverge per pixel — so the baseline is RECORDED ON CI and committed (see that dir's
# README); this target reads it via --baselines. Runs on the Stable (launch) tab, so it needs no
# tab-bar navigation. Not part of `make check`: it needs a booted AVD, so android-e2e-signals.yml
# drives it in its own `visual (adb)` job (a separate AVD boot). The pixel compare needs Pillow, so
# this pulls in the `visual` extra (the element-tree golden does not) — the adb backend itself has none.
#
# The pin script runs first: the emulator enables the pixel_6 display-cutout overlays at a varying
# point of boot, sometimes not at all, and System UI keeps whatever geometry it laid out first. The
# status-bar strip then moved by a few pixels to half the bar's height between runs. The script pins
# the overlays and restarts System UI against them (its header has the observed failure modes).
e2e-visual: compose-build
	cd $(ROOT) && ADB="$(ADB)" scripts/android_pin_display_cutout.sh
	$(ANR_QUIET)
	$(TOUCH_DEBUG_OFF)
	cd $(ROOT) && $(E2E_ENV) uv run --extra visual bajutsu run \
		--scenario demos/showcase/scenarios/visual/visual_android.yaml \
		--baselines demos/showcase/scenarios/visual/baselines_android \
		--target showcase-compose --udid $(SERIAL) --backend android --config $(CONFIG)
	$(ANR_QUIET)
	cd $(ROOT) && $(E2E_ENV) uv run --extra visual bajutsu run \
		--scenario demos/showcase/scenarios/visual/status_bar_android.yaml \
		--baselines demos/showcase/scenarios/visual/baselines_android \
		--target showcase-compose --udid $(SERIAL) --backend android --config $(CONFIG)

# On-device driver conformance (BE-0114 / BE-0270) plus the settle pins (BE-0547, BE-0562) for the adb
# backend: the backend-agnostic contract (tests/driver_conformance.py) the XCUITest / Playwright /
# FakeDriver suites run, and the render/cycle settle modules that need a real compositor, all against
# the Compose a11y twin. Unlike the other e2e targets this drives pytest, not the run
# CLI, so it needs the dev group (the CI job's `uv sync` keeps it); `launch_driver` installs the APK
# (built here) and boots the app straight into ConformanceScreen. `adb root` matches the `e2e` target:
# the MULTI_TOUCH capability test drives a pinch/rotate, which the driver actuates through the resident
# server and, where that is unavailable, via a rooted `sendevent` sweep (BE-0232). `-n0` runs
# serially (the suite reseeds one shared emulator), and BAJUTSU_CONFORMANCE_SERIAL both routes the
# backend and un-skips these modules. Not part of `make check`: it needs a booted AVD, so CI drives it
# in its own jobs: android-e2e.yml's `conformance` on API 34, and android-e2e-signals.yml's
# `conformance-older-api` on 33 and 32 (BE-0561).
e2e-conformance: compose-build
	adb root && adb wait-for-device
	$(ANR_QUIET)
	$(TOUCH_DEBUG_ON)
	cd $(ROOT) && BAJUTSU_CONFORMANCE_SERIAL=$(SERIAL) \
		uv run pytest tests/test_driver_conformance_ondevice_android.py \
		tests/test_cycle_settle_ondevice_android.py tests/test_render_settle_ondevice_android.py \
		-m ondevice -n0 -v
	cd $(ROOT) && BAJUTSU_CONFORMANCE_SERIAL=$(SERIAL) BAJUTSU_ADB_TREE_READ=traverse \
		uv run pytest tests/test_driver_conformance_ondevice_android.py -m ondevice -n0 -v

# On-device fault injection (BE-0305) for the adb read path: put the display to sleep so the real read
# source serves a genuinely empty accessibility tree, and check that `CoordinateTreeDriver`'s
# transient-empty retry rides over it — the condition its unit test can only fabricate. Like
# `e2e-conformance` this drives pytest (so it needs the dev group) and runs serially; the display is
# left awake whatever happens. `TOUCH_DEBUG_OFF` because nothing here inspects touch overlays, and no
# `adb root`: the cases only read and tap. Not part of `make check` (it needs a booted AVD); in CI,
# android-e2e.yml drives it in its own `fault-injection (adb)` job, on the `E2E (android)` aggregate's
# `needs:` since BE-0305's promotion (it landed as a non-gating signal and was promoted once measured
# stable). The same lane hosts BE-0490's withheld-event case: a screen change the platform cache is
# never told about must still reach the next settled resident read, and BE-0537's equivalence case: the
# direct tree read must build the same elements as the platform dump.
e2e-fault-injection: compose-build
	@[ -n "$(SERIAL)" ] || { echo "SERIAL is empty: the fault-injection module would skip and exit 0"; exit 1; }
	$(ANR_QUIET)
	$(TOUCH_DEBUG_OFF)
	cd $(ROOT) && BAJUTSU_FAULT_INJECTION_SERIAL=$(SERIAL) \
		uv run pytest tests/test_fault_injection_ondevice_android.py \
		tests/test_cache_drop_ondevice_android.py \
		tests/test_tree_traverse_ondevice_android.py -m ondevice -n0 -v

# BE-0424: crash the app under test on purpose and assert the run diagnosed it. The scenario is
# *expected* to fail — `||:` keeps that from ending the recipe — so the verdict comes from the
# assertion script, which reads the finished run's manifest and its `app-crash/` directory. A green
# `bajutsu run` fails the assertion too: it would mean the SHOWCASE_CRASH affordance never faulted.
# The fast suite covers the parsing against stubbed `adb` output; only a real crash shows that
# `logcat`'s crash buffer carries the `FATAL EXCEPTION` block and that `pidof` plus
# `dumpsys activity exit-info` then report it. Not part of `make check`: it needs a booted AVD, so
# android-e2e-signals.yml drives it in its own `app-crash (adb)` job.
#
# `bajutsu run` mints its own timestamped run id (there is no `--run-id` override), so `--runs-dir`
# points at a directory this target creates fresh and owns alone, and the one run inside it is found
# the same way `scripts/android_pool_e2e.sh` finds its own single run directory. Gitignored `tmp/`,
# not the repo root, so run output never sits among tracked files, and removed first so a leftover
# tree from an earlier run is never mistaken for this one's.
APP_CRASH_RUNS := $(ROOT)/tmp/showcase-android-app-crash-runs
e2e-app-crash: compose-build
	$(ANR_QUIET)
	$(TOUCH_DEBUG_OFF)
	rm -rf $(APP_CRASH_RUNS)
	cd $(ROOT) && $(E2E_ENV) uv run bajutsu run \
		--scenario demos/showcase/scenarios/app_crash.yaml \
		--runs-dir $(APP_CRASH_RUNS) \
		--target showcase-compose --udid $(SERIAL) --backend android --config $(CONFIG) ||:
	run_dir_count="$$(find $(APP_CRASH_RUNS) -mindepth 1 -maxdepth 1 -type d | wc -l)"; \
		if [ "$$run_dir_count" -ne 1 ]; then \
			echo "expected exactly one run directory under $(APP_CRASH_RUNS)/, found $$run_dir_count" >&2; \
			exit 1; \
		fi
	cd $(ROOT) && uv run python scripts/assert_app_crash_evidence.py \
		"$$(find $(APP_CRASH_RUNS) -mindepth 1 -maxdepth 1 -type d)"

# BE-0496: a heads-up notification over a control. The scenario posts one from the Permissions tab
# and taps the control under it; the adb driver must swipe the banner away first. The tap alone would
# pass on a run whose notification never appeared, so the verdict is the assertion script, which
# reads the finished run's manifest for a `notificationBanner` dismissal and names the cause when the
# resident channel was down (the guard needs its SystemUI windows). Both toolkits run it, each into
# its own fresh runs directory under gitignored `tmp/`, found the way `e2e-app-crash` finds its one
# run. Builds the resident server too: without it reads fall back to `uiautomator dump`, which
# cannot see the banner. Not part of `make check`: it needs a booted AVD, so
# android-e2e-signals.yml drives it in its own `notification-banner (adb)` job. Rerunning it
# locally within a minute fails the evidence check: SystemUI snoozes an app's heads-ups for a
# minute after one is swiped away, so the next post shows no banner at all. The CI job runs each
# toolkit once on a fresh emulator, and the two toolkits are two packages, so it never meets the
# snooze.
#
# SystemUI drops a heads-up after about five seconds, and a step on a software-rendered CI emulator
# takes seconds of its own: on the first CI run the tap arrived after the banner had left, so the run
# exercised nothing. SystemUI stretches that lifetime to the accessibility timeout the user asked for,
# so the target raises both timeouts to a minute for its runs and deletes them afterwards, failed run
# or not, leaving the device's own defaults behind.
#
# On CI a relaunch of the Views activity mid-run sent the app back to its first tab (issue #2520). The
# run's slice of the device event log goes to the evidence check, which reports any relaunch and its
# mask beside the failure.
NOTIFICATION_BANNER_RUNS := $(ROOT)/tmp/showcase-android-notification-banner-runs
HEADS_UP_TIMEOUTS := accessibility_interactive_ui_timeout_ms accessibility_non_interactive_ui_timeout_ms
e2e-notification-banner: compose-build views-build
	$(MAKE) -C $(ROOT)/BajutsuAndroidUIAutomatorServer build
	$(ANR_QUIET)
	$(TOUCH_DEBUG_OFF)
	rm -rf $(NOTIFICATION_BANNER_RUNS)
	for k in $(HEADS_UP_TIMEOUTS); do $(ADB) shell settings put secure $$k 60000 || exit 1; done
	status=0; \
	for tp in showcase-compose:com.bajutsu.showcase.android.compose \
			showcase-views:com.bajutsu.showcase.android.views; do \
		t="$${tp%%:*}"; pkg="$${tp#*:}"; \
		runs="$(NOTIFICATION_BANNER_RUNS)/$$t"; \
		echo "=== $$t / notification_banner_android ==="; \
		since="$$($(ADB) shell date +%s | tr -d '\r').000"; \
		(cd $(ROOT) && $(E2E_ENV) uv run bajutsu run \
			--scenario demos/showcase/scenarios/notification_banner_android.yaml \
			--runs-dir "$$runs" --target "$$t" --udid $(SERIAL) --backend android \
			--config $(CONFIG)) ||:; \
		run_dir_count="$$(find "$$runs" -mindepth 1 -maxdepth 1 -type d | wc -l)"; \
		if [ "$$run_dir_count" -ne 1 ]; then \
			echo "expected exactly one run directory under $$runs/, found $$run_dir_count" >&2; \
			status=1; break; \
		fi; \
		$(ADB) logcat -b events -d -T "$$since" > "$$runs/device-events.log" || status=1; \
		(cd $(ROOT) && uv run python scripts/assert_notification_banner_evidence.py \
			--events "$$runs/device-events.log" --package "$$pkg" \
			"$$(find "$$runs" -mindepth 1 -maxdepth 1 -type d)") || { status=1; break; }; \
	done; \
	for k in $(HEADS_UP_TIMEOUTS); do $(ADB) shell settings delete secure $$k >/dev/null || status=1; done; \
	exit $$status

# The device-group lane (BE-0447), the Android twin of demos/showcase/Makefile's `e2e-device-group`:
# two apps on one emulator. device_group_update.yaml starts on the `previous` Compose flavor and
# installs the a11y build over it with its data kept; device_group_companion.yaml runs Compose and
# Views side by side and switches between them with `foreground`. `--tag android` picks each file's
# Android scenario. Both files declare their own `targets`, so no `--target` is passed.
e2e-device-group: compose-build compose-previous-build views-build
	$(ANR_QUIET)
	$(TOUCH_DEBUG_ON)
	cd $(ROOT) && $(E2E_ENV) uv run bajutsu run \
		--scenario demos/showcase/scenarios/device_group_update.yaml \
		--scenario demos/showcase/scenarios/device_group_companion.yaml \
		--tag android --udid $(SERIAL) --backend android --config $(CONFIG)

# The codegen output path: a scenario -> native UI Automator (Kotlin) test, compiled and run by
# Gradle's connectedAndroidTest with no bajutsu runtime / adb driver / AI at test time (BE-0294) —
# the Android twin of the iOS `make -C demos/showcase ui-test` target. Re-generates the checked-in
# CodegenAndroidUITest.kt from the scenario first (so a stale check-in cannot mask an emitter or UI
# Automator API drift), then `connectedA11yDebugAndroidTest` builds the app + instrumentation APKs,
# installs both, and runs the generated test against the booted emulator. Compose only, matching the
# XCUITest gate's single-toolkit scope; the a11y flavor carries the ids the test queries by name. Not
# part of `make check`: it needs a booted AVD, so android-e2e-signals.yml drives it in its own
# `uiautomator (codegen)` job (a separate AVD boot).
CODEGEN_SCENARIO := codegen_android
CODEGEN_KT := demos/showcase/android/compose/src/androidTest/java/CodegenAndroidUITest.kt
e2e-codegen:
	cd $(ROOT) && uv run bajutsu codegen demos/showcase/scenarios/$(CODEGEN_SCENARIO).yaml \
		--emit uiautomator --target showcase-compose --config $(CONFIG) -o $(CODEGEN_KT)
	adb wait-for-device
	$(ANR_QUIET)
	# Unlike the bajutsu-driven jobs (whose scenarios set reinstall: clean, so AndroidEnvironment
	# uninstalls before installing), connectedAndroidTest installs incrementally with no such guard.
	# The CI AVD boot snapshot is cached and shared across jobs (android-e2e.yml), so a stale copy of
	# this package signed with another job's ephemeral debug keystore can already be resident;
	# Gradle's install then fails loudly with INSTALL_FAILED_UPDATE_INCOMPATIBLE instead of replacing
	# it. Uninstalling first is idempotent — a harmless no-op when neither package is present — and
	# guarantees a clean install regardless of what the cached snapshot's disk state carries.
	adb uninstall com.bajutsu.showcase.android.compose || true
	adb uninstall com.bajutsu.showcase.android.compose.test || true
	# On failure the generated test dumps the window hierarchy, a screenshot, and the accessibility
	# window list into the directory Gradle names with `additionalTestOutputDir` and copies back into
	# compose/build/outputs/connected_android_test_additional_output — no `adb pull` here, because
	# `adb` cannot read /sdcard/Android/data/<package> from Android 11 on.
	# android-e2e-signals.yml uploads it.
	#
	# This lane has been observed flaky (a launcher ANR dialog transiently stealing window focus so
	# the app's own window drops out of the accessibility tree, or the tree reporting empty right
	# after launch); the still/XML diagnostics above show the state at the moment of failure but not
	# how it got there. Screen-record the whole install+test window alongside it: this lane runs no
	# bajutsu runtime at test time, so it cannot go through `bajutsu run`'s own evidence capture, but
	# the host side (this recipe) already runs bajutsu (`uv run bajutsu codegen` above) and can call
	# `bajutsu.evidence.intervals.start_screenrecord`/`stop` directly — the same SIGINT-then-device-
	# poll-then-pull finalize `bajutsu run` uses, in one place instead of a shell reimplementation that
	# had already drifted from it (PR #1493 review). `demos/showcase/android/screenrecord.py` wraps
	# that call; backgrounded here and stopped by SIGINT after Gradle exits, the same shape
	# `net_stub.py` above uses for its host-side helper. The stop/pull/cleanup lives in a
	# `trap ... EXIT INT TERM` (the `net_stub.py` `trap` above, extended past plain cleanup) rather
	# than only inline after the Gradle call, so the job's own `timeout-minutes: 25` firing on a real
	# hang — the case this recording exists to diagnose — still finalizes and pulls the mp4 instead of
	# leaving the recipe's teardown lines unreached. `rc` defaults to 1 so a trap-triggered finalize
	# (outcome unknown) keeps the video, the same as an explicit test failure. `|| true` on every
	# teardown step so a failed recording/pull/cleanup can never mask (or replace) the real test exit
	# code, which is captured and re-raised via `exit "$$rc"` at the end.
	# Build the APKs *before* the recorder starts: `screenrecord`'s 180s cap is a hard platform ceiling
	# (screenrecord.py explains why 900 would not work), so the recorder must span the install+test
	# window itself rather than a window that also includes the build — a recording starting at build
	# time would already be over by the time the flake's window arrives. screenrecord.py's
	# --size/--bit-rate keep the 180s mp4 small enough for /sdcard and the artifact upload (the
	# default is 20 Mbps at full 1080x2400). The mp4 is always pulled on stop, then discarded here on a
	# green run — matching the failure-only policy the diagnostics above follow — rather than skipping
	# the pull itself, so the finalize/pull/cleanup stays one unconditional call into screenrecord.py.
	# Suppress the system's error dialogs on this lane too, as every other on-device target here
	# does (ANR_QUIET above): the transient launcher ANR dialog this recording exists to diagnose
	# is exactly one of the dialogs that setting stops being posted at all.
	$(ANR_QUIET)
	$(TOUCH_DEBUG_OFF)
	cd $(HERE) && $(GRADLEW) :compose:assembleA11yDebug :compose:assembleA11yDebugAndroidTest
	cd $(ROOT); \
	uv run python3 demos/showcase/android/screenrecord.py $(SERIAL) \
		$(HERE)/compose/build/outputs/screenrecord/uiautomator-codegen.mp4 & \
	rec_pid=$$!; \
	rc=1; \
	finalize_recording() { \
		trap - EXIT INT TERM; \
		kill -INT "$$rec_pid" 2>/dev/null || true; \
		adb shell 'pkill -INT -x screenrecord' >/dev/null 2>&1 || true; \
		wait "$$rec_pid" || true; \
		[ "$$rc" -eq 0 ] && rm -f $(HERE)/compose/build/outputs/screenrecord/uiautomator-codegen.mp4; \
	}; \
	trap finalize_recording EXIT INT TERM; \
	( cd $(HERE) && $(GRADLEW) :compose:connectedA11yDebugAndroidTest ); rc=$$?; \
	exit "$$rc"

# $(APP_CRASH_RUNS) is gitignored run output; clean removes it with the other generated trees,
# like $(NET_RUNS) in demos/showcase/Makefile.
clean:
	rm -rf $(HERE)/build $(HERE)/compose/build $(HERE)/views/build $(HERE)/.gradle $(APP_CRASH_RUNS)
