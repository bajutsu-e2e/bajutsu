# Build / run targets for the showcase suite — four products from two codebases
# (UIKit × SwiftUI, each in an accessibility-on / -off variant). See SPEC.md.
# Invoke from anywhere with `make -C demos/showcase <target>`.
.PHONY: build-all \
	swiftui-gen swiftui-build swiftui-noax-build swiftui-previous-build \
	uikit-gen uikit-build uikit-noax-build runner-build \
	swiftui-archive-device swiftui-ipa-device runner-build-device swiftui-ipa-simulator \
	run-swiftui run-uikit run-duo run-swiftui-tabs run-uikit-tabs \
	run-swiftui-noax run-uikit-noax doctor record ui-test ui-test-coverage \
	vrt vrt-approve vrt-swiftui vrt-swiftui-approve vrt-uikit vrt-uikit-approve \
	e2e-visual e2e-visual-approve e2e-network e2e-browser e2e-savepassword \
	e2e-savepassword-native e2e-cross-app e2e-springboard-widget e2e-multi-target-web e2e-device-group \
	flutter-build flutter-android-build flutter-android-noax-build \
	run-flutter run-flutter-android clean

ROOT   := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))/../..)
HERE   := $(ROOT)/demos/showcase
CONFIG := $(HERE)/showcase.config.yaml
SWIFTUI := $(HERE)/ios/swiftui
UIKIT   := $(HERE)/ios/uikit
FLUTTER := $(HERE)/flutter
RUNNER  := $(ROOT)/BajutsuKit/Runner

# A built scheme lands at build/dd/Build/Products/Debug-iphonesimulator/<Scheme>.app,
# which is exactly the subject.path each iOS targets.<name> entry in showcase.config.yaml points to.
# (The Android targets' APKs are built by demos/showcase/android/Makefile — see SPEC §2.1.)
define build_scheme
	cd $(1) && xcodegen generate
	cd $(1) && xcodebuild -project $(2).xcodeproj -scheme $(3) \
		-destination 'generic/platform=iOS Simulator' -derivedDataPath build/dd build
endef

# `PREBUILT=1` drops the build prerequisites of the e2e-visual, e2e-network and e2e-device-group
# targets, which otherwise always rebuild. CI sets it in the jobs that install the products its
# `build` job already made (BE-0561); a developer's Mac leaves it unset and builds as before.
PREBUILT ?=

build-all: swiftui-build swiftui-noax-build uikit-build uikit-noax-build

swiftui-gen:
	cd $(SWIFTUI) && xcodegen generate
swiftui-build:
	$(call build_scheme,$(SWIFTUI),BajutsuShowcaseSwiftUI,BajutsuShowcaseSwiftUI)
swiftui-noax-build:
	$(call build_scheme,$(SWIFTUI),BajutsuShowcaseSwiftUI,BajutsuShowcaseSwiftUINoAx)
# The same app under the same bundle id, built as the "previous" release the BE-0447 update
# scenario starts on (scenarios/device_group_update.yaml) before installing swiftui-build over it.
swiftui-previous-build:
	$(call build_scheme,$(SWIFTUI),BajutsuShowcaseSwiftUI,BajutsuShowcaseSwiftUIPrevious)

uikit-gen:
	cd $(UIKIT) && xcodegen generate
uikit-build:
	$(call build_scheme,$(UIKIT),BajutsuShowcaseUIKit,BajutsuShowcaseUIKit)
uikit-noax-build:
	$(call build_scheme,$(UIKIT),BajutsuShowcaseUIKit,BajutsuShowcaseUIKitNoAx)

# The generic XCUITest runner (BE-0019). One app-agnostic .xctestrun drives any installed app
# by the forwarded BAJUTSU_BUNDLE_ID, so this serves every target's `xcuitest.testRunner`. The
# built name carries the SDK version, so copy it to a stable name in the same dir (its __TESTROOT__
# must stay beside the built products). This is the `xcuitest.build` fallback in showcase.config.yaml.
# The previous SDK's `BajutsuRunner_<sdk>.xctestrun` survives an Xcode upgrade beside the new one, so
# the recipe deletes every one before building: the glob in `cp` then matches exactly the fresh file.
RUNNER_PRODUCTS := $(RUNNER)/build/dd/Build/Products
# `-skipPackagePluginValidation` is required, not tidiness: BajutsuRunner applies the Swift OpenAPI
# Generator build-tool plugin, and Xcode gates an unapproved package plugin behind an interactive
# trust prompt it cannot show under `xcodebuild`, failing the build outright with
# `Validate plug-in "OpenAPIGenerator"`. Accepting it is bounded by the manifest's `exact:` pins.
runner-build:
	rm -f $(RUNNER_PRODUCTS)/BajutsuRunner_*.xctestrun
	cd $(RUNNER) && xcodegen generate
	cd $(RUNNER) && xcodebuild build-for-testing -project BajutsuRunner.xcodeproj -scheme BajutsuRunner \
		-destination 'generic/platform=iOS Simulator' -derivedDataPath build/dd \
		-skipPackagePluginValidation $(RUNNER_BUILD_FLAGS)
	cp $(RUNNER_PRODUCTS)/BajutsuRunner_*.xctestrun $(RUNNER_PRODUCTS)/BajutsuRunner.xctestrun

# ---- Device builds for a device cloud (BE-0238 batch route) ---------------------------------------
# The builds above are unsigned Simulator products; a real device — AWS Device Farm or a locally
# attached phone (xcuitest.deviceType: device) — needs a signed device build instead. Signing is
# parameterized on an Apple Developer team, never hardcoded: pass DEVELOPMENT_TEAM=<10-char Team ID>
# with that team signed into Xcode, so -allowProvisioningUpdates can mint the development profile.
# Device Farm re-signs the uploaded .ipa with its own profile, so a development export is enough.
# The runner is the exception: `runner-build-device` signs from the per-user signing file instead
# (BE-0456), because its bundle identifiers must belong to the signing team too.
# The Simulator recipes above are untouched — device signing is turned on only here, via command-line
# build settings, so `make check` and the Simulator lanes stay unsigned. See docs/guides/device-cloud.md
# and demos/showcase/devicefarm/showcase.devicefarm.ios.config.yaml.
SWIFTUI_EXPORT         := $(SWIFTUI)/build/export-device
RUNNER_DD_DEVICE       := $(RUNNER)/build/dd-device
RUNNER_DEVICE_PRODUCTS := $(RUNNER_DD_DEVICE)/Build/Products

define require_team
	@if [ -z "$(DEVELOPMENT_TEAM)" ]; then \
		echo "error: DEVELOPMENT_TEAM=<Apple Team ID> is required for device builds"; \
		echo "  e.g. make -C demos/showcase $(MAKECMDGOALS) DEVELOPMENT_TEAM=ABCDE12345"; \
		exit 1; \
	fi
endef

# The device app archive (signed .xcarchive). `archive` — not `build` — is what exportArchive needs.
swiftui-archive-device:
	$(require_team)
	cd $(SWIFTUI) && xcodegen generate
	cd $(SWIFTUI) && xcodebuild archive -project BajutsuShowcaseSwiftUI.xcodeproj -scheme BajutsuShowcaseSwiftUI \
		-destination 'generic/platform=iOS' -archivePath build/BajutsuShowcaseSwiftUI.xcarchive \
		-derivedDataPath build/dd-device \
		-allowProvisioningUpdates CODE_SIGN_STYLE=Automatic DEVELOPMENT_TEAM=$(DEVELOPMENT_TEAM)

# The device app .ipa (what Device Farm's IOS_APP upload accepts). ExportOptions.plist is a template
# whose __DEVELOPMENT_TEAM__ placeholder is substituted here, so the team stays out of the tree.
swiftui-ipa-device: swiftui-archive-device
	sed 's/__DEVELOPMENT_TEAM__/$(DEVELOPMENT_TEAM)/' $(SWIFTUI)/ExportOptions.plist > $(SWIFTUI)/build/ExportOptions.plist
	cd $(SWIFTUI) && rm -rf build/export-device
	cd $(SWIFTUI) && xcodebuild -exportArchive -archivePath build/BajutsuShowcaseSwiftUI.xcarchive \
		-exportPath build/export-device -exportOptionsPlist build/ExportOptions.plist -allowProvisioningUpdates
	@echo "device .ipa: $(SWIFTUI_EXPORT)/BajutsuShowcaseSwiftUI.ipa"

# The device XCUITest runner (signed .xctestrun), built by `bajutsu runner build --device` (BE-0456)
# from the per-user signing file: bundle identifiers, team, and automatic or manual signing all come
# from it, so DEVELOPMENT_TEAM no longer signs the runner. SIGNING=<path> picks a file explicitly;
# unset, the command falls through to $$BAJUTSU_SIGNING_FILE and ~/.config/bajutsu/signing.yaml.
# The build lands in Bajutsu's cache and --out copies its whole Products dir to the path the Device
# Farm runbook packages, since the .xctestrun's __TESTROOT__ points beside the built products.
runner-build-device:
	@if [ -n "$(DEVELOPMENT_TEAM)" ] && [ -z "$(SIGNING)" ]; then \
		echo "note: DEVELOPMENT_TEAM does not sign the runner; it reads the signing file (docs/guides/device-cloud.md)"; \
	fi
	rm -rf $(RUNNER_DEVICE_PRODUCTS)
	cd $(ROOT) && uv run bajutsu runner build --device --out $(RUNNER_DEVICE_PRODUCTS) $(if $(SIGNING),--signing $(SIGNING))
	@echo "device .xctestrun: $(RUNNER_DEVICE_PRODUCTS)/BajutsuRunner.xctestrun (package its Products dir alongside)"

# ---- A Simulator build for AWS Device Farm (BE-0557) ----------------------------------------------
# Device Farm installs a Simulator app from an IOS_APP upload too: an `.ipa` holding the unsigned
# Simulator `.app` under `Payload/`. Device Farm does not re-sign a Simulator build, so no team or
# signing file takes part. Pair it with `runner-build` (the unsigned Simulator runner) and
# devicefarm/showcase.devicefarm.ios-simulator.config.yaml.
SWIFTUI_SIM_APP     := $(SWIFTUI)/build/dd/Build/Products/Debug-iphonesimulator/BajutsuShowcaseSwiftUI.app
SWIFTUI_SIM_PAYLOAD := $(SWIFTUI)/build/ipa-simulator
SWIFTUI_SIM_IPA     := $(SWIFTUI)/build/BajutsuShowcaseSwiftUI-simulator.ipa

swiftui-ipa-simulator: swiftui-build
	rm -rf $(SWIFTUI_SIM_PAYLOAD) $(SWIFTUI_SIM_IPA)
	mkdir -p $(SWIFTUI_SIM_PAYLOAD)/Payload
	cp -R $(SWIFTUI_SIM_APP) $(SWIFTUI_SIM_PAYLOAD)/Payload/
	cd $(SWIFTUI_SIM_PAYLOAD) && zip -qry $(abspath $(SWIFTUI_SIM_IPA)) Payload
	@echo "Simulator .ipa: $(SWIFTUI_SIM_IPA)"

# Run the shared id-based scenarios against the a11y apps on a booted Simulator. `--backend ios`
# resolves to XCUITest, the sole iOS backend since idb was retired (BE-0290). `scenarios/tabs.yaml`
# stays tagged `xcuitest` and excluded here — a legacy split from when a coordinate backend could not
# reach the tab bar — and `run-swiftui-tabs`/`run-uikit-tabs` below run it on its own; both paths run
# on XCUITest now. `permission_system_alert.yaml` (BE-0316), `paste_system_alert.yaml` (BE-0369),
# `system_alert_handling.yaml`, and push_banner.yaml (BE-0416) are tagged `systemalert` and
# excluded too: these bulk runs discover every scenario file and do not reset per-scenario device
# state, so the `notDetermined` prompt each one answers is not guaranteed here (and
# paste_system_alert.yaml's own decline leaves the pasteboard holding its own string for whatever
# scenario the lane discovers next); push_banner.yaml also needs a screen
# (SHOWCASE_NOTIFICATION_BANNER) that exists on the SwiftUI target only. Each runs instead on a
# named iOS CI scenario list (`run` for the first, `actuation` for the rest), where
# what precedes it is controlled rather than discovered. A dedicated tag keeps them out without
# riding the legacy `xcuitest` tag.
# `browser` (scenarios/browser.yaml, the SFSafariViewController flow) is excluded for the same
# reason as the two below: it needs a fixture page served on BROWSER_PORT, which only its own
# `e2e-browser` lane starts, so discovering it here would leave the browser with nothing to load.
# `app` (scenarios/app.yaml) is excluded for the same "this file has its own lane" reason: it
# always foregrounds Safari.app, which these bulk lanes never expect mid-run — `e2e-cross-app`
# below names it explicitly.
# Two more tags are excluded for the same "this file has its own lane" reason: `visual`
# (scenarios/visual.yaml), because these lanes pass no `--baselines` and every pixel check could only
# report its baseline missing — `vrt` below names that file and its baseline directory explicitly;
# and `android` (scenarios/network_android.yaml), whose endpoint is the Android emulator's
# host-loopback alias, reachable from no Simulator. The UIKit and Flutter lanes additionally drop
# `swiftui` (scenarios/picker_wheel.yaml), which drives the SHOWCASE_PICKERS wheel-picker screen only
# the SwiftUI app renders; the SwiftUI lane keeps it. Backend preflight cannot stand in for the tag —
# it rejects a backend that lacks a capability, not an app that lacks a screen.
# `multi-target` (cross_platform_search.yaml, cross_platform_app_web.yaml, BE-0428; the two
# device_group_*.yaml files, BE-0447) is excluded for the same "this file has its own lane" reason:
# each declares `targets` beyond showcase-swiftui — an Android emulator, the `web` target's own
# server, or a second app built for a device group, none of which this bulk lane brings up —
# and, unlike a single-target scenario, `--target showcase-swiftui` does not stop either from being
# discovered and launched, since it only has to name one of the declared targets.
# `e2e-multi-target-web` below names cross_platform_app_web.yaml explicitly, with the `web` server
# it needs already up — a self-contained lane, one Mac, no second device. cross_platform_search.yaml
# needs an Android emulator too, and no CI runner here brings up a Simulator and an emulator
# together (the iOS lanes are macOS-only, the Android lane's own `android-e2e.yml` Linux-only), so it
# has no lane of its own yet. With both devices already up, run it directly — `bajutsu run
# --scenario demos/showcase/scenarios/cross_platform_search.yaml --config demos/showcase/
# showcase.config.yaml` (self-declaring `targets`, so no `--target` is needed) — and see `bajutsu
# run --help` / docs/reference/cli.md for how to point each declared target's own actuator at its own device
# when more than "whatever's already booted / the sole attached adb device" is needed.
# Prereqs: a booted simulator, `make runner-build`.
# Extracts the UDID from the parenthesized group immediately before "(Booted)" rather than the
# first 36-char hex-ish run on the line: a device whose display name was rewritten to include a
# UDID-shaped substring (e.g. by a recovery process, "iPhone 17 Pro (bajutsu-recovered-<hex>)
# (<real-UDID>) (Booted)") would otherwise match inside that renamed segment instead of the UDID.
SIM ?= $(shell xcrun simctl list devices booted | sed -nE 's/.*\(([0-9A-F-]{36})\) \(Booted\).*/\1/p' | head -1)

# `--touch-markers` draws each touch the app receives into the video and the step screenshots, the
# iOS counterpart of the `show_touches` / `pointer_location` settings android/Makefile turns on for
# its own runs. These targets already exclude the `visual` tag, which is why they carry no
# -DBAJUTSU_ENABLE_CONTROL_CHANNEL build setting: since BE-0365, a `visual` scenario needs that
# channel to hide the markers for its capture, and one added here would fail until the build gains
# the setting.
run-swiftui: swiftui-build runner-build
	cd $(ROOT) && uv run bajutsu run --target showcase-swiftui --udid $(SIM) --backend ios --exclude xcuitest,systemalert,visual,android,browser,app,multi-target --config $(CONFIG) --touch-markers
run-uikit: uikit-build runner-build
	cd $(ROOT) && uv run bajutsu run --target showcase-uikit --udid $(SIM) --backend ios --exclude xcuitest,systemalert,visual,android,swiftui,browser,app,multi-target --config $(CONFIG) --touch-markers

# The foldable scenarios (SPEC §5.7). SIM must be an iPhone Duo on iOS 27.3, and the active Xcode 27.3
# or later, or `setPosture` answers `unsupported`.
run-duo: swiftui-build runner-build
	cd $(ROOT) && uv run bajutsu run --target showcase-duo --udid $(SIM) --backend ios --config $(CONFIG) --touch-markers

# scenarios/tabs.yaml on its own, forced onto XCUITest (see the comment above run-swiftui/run-uikit).
run-swiftui-tabs: swiftui-build runner-build
	cd $(ROOT) && uv run bajutsu run --scenario demos/showcase/scenarios/tabs.yaml --target showcase-swiftui \
		--udid $(SIM) --backend xcuitest --config $(CONFIG)
run-uikit-tabs: uikit-build runner-build
	cd $(ROOT) && uv run bajutsu run --scenario demos/showcase/scenarios/tabs.yaml --target showcase-uikit \
		--udid $(SIM) --backend xcuitest --config $(CONFIG)

# The -noax twin of run-swiftui/run-uikit: the same flows from ios/scenarios-noax (config-bound), by
# visible label + on-screen mirror text, run on XCUITest — a coordinate backend collapsed the tab bar and could not
# reach a -noax element by label, and this app-level need is not a per-scenario capability the [ios]
# ladder can detect, so we pin `--backend xcuitest` rather than let it resolve. The UIKit run drops the
# `swiftui`-tagged scenarios (the SHOWCASE_GESTURES pinch/rotate screen and the SwiftUI-recorded
# `generated.yaml` have no UIKit counterpart). NOT part of `make check` — needs a booted Simulator; the
# permission scenario is non-deterministic on iOS (its alert grant is an AI path, like the a11y twin).
run-swiftui-noax: swiftui-noax-build runner-build
	cd $(ROOT) && uv run bajutsu run --target showcase-swiftui-noax --udid $(SIM) --backend xcuitest --exclude android --config $(CONFIG)
run-uikit-noax: uikit-noax-build runner-build
	cd $(ROOT) && uv run bajutsu run --target showcase-uikit-noax --udid $(SIM) --backend xcuitest --exclude swiftui,android --config $(CONFIG)

# The accessibility A/B: doctor grades the a11y app Ready and the no-a11y app Blocked.
doctor: swiftui-build swiftui-noax-build
	cd $(ROOT) && uv run bajutsu doctor --target showcase-swiftui      --udid $(SIM) --backend ios --config $(CONFIG)
	cd $(ROOT) && uv run bajutsu doctor --target showcase-swiftui-noax --udid $(SIM) --backend ios --config $(CONFIG)

# AI authoring against the no-a11y app — record falls down the stability ladder (DESIGN §5).
# Needs ANTHROPIC_API_KEY. GOAL overrides the first non-comment line of record/goals.txt.
GOAL ?= $(shell grep -vE '^[[:space:]]*#|^[[:space:]]*$$' $(HERE)/record/goals.txt | head -1)
record: swiftui-noax-build
	cd $(ROOT) && uv run bajutsu record --target showcase-swiftui-noax --udid $(SIM) --backend ios \
		--config $(CONFIG) --goal "$(GOAL)"

# Generate a native XCUITest from the representative codegen scenario and run it via
# xcodebuild (no bajutsu runtime or AI at test time — the codegen output path).
# Generates against the SwiftUI a11y app, whose identifiers the test queries by name.
ui-test:
	cd $(ROOT) && uv run bajutsu codegen demos/showcase/scenarios/components.yaml --target showcase-swiftui \
		--config $(CONFIG) -o demos/showcase/ios/swiftui/UITests/ComponentsUITests.swift
	cd $(SWIFTUI) && xcodegen generate
	# -retry-tests-on-failure re-runs only a failed test (up to -test-iterations total, stopping
	# on first pass) so a loaded CI Simulator's intermittent "Failed to terminate" between cases
	# self-heals; a genuinely broken test still fails every attempt and trips the gate.
	cd $(SWIFTUI) && xcodebuild test -project BajutsuShowcaseSwiftUI.xcodeproj -scheme UITests \
		-destination 'platform=iOS Simulator,id=$(SIM)' -derivedDataPath build/dd \
		-retry-tests-on-failure -test-iterations 3

# BE-0297: compile-and-run the DSL constructs the required `ui-test` slice (components.yaml) never
# reaches — text-editing, gestures, multi-touch, and the coordinate-swipe / element-drag /
# compound-selector constructs of codegen_extra.yaml. The first three scenarios are already proven
# on-device by `bajutsu run` (the gestures / multi-touch e2e jobs), so only the *emitted* Swift is
# newly under test. Generated files are gitignored (generation-only); this now folds into the
# required `xcuitest (codegen)` job (BE-0297 Unit 4), having proven stable as a non-gating signal
# first. Runs only the coverage classes (`-only-testing`, an allow-list keyed on the `Coverage*`
# output names below, robust to any Components rename) — the required `ui-test` above owns the
# Components class. Each class name is the `bajutsu codegen` transform of its `-o` stem
# (`CoverageExtra` -> `CoverageextraUITests`). `-retry-tests-on-failure` mirrors the required
# `ui-test` step above: a loaded CI Simulator's intermittent "Failed to terminate" between the four
# coverage classes self-heals, while a genuine emitter/DSL break still fails every iteration and
# trips the now-gating slice.
UITESTS := $(SWIFTUI)/UITests
ui-test-coverage:
	cd $(ROOT) && uv run bajutsu codegen demos/showcase/scenarios/text_editing.yaml --target showcase-swiftui \
		--config $(CONFIG) -o $(UITESTS)/CoverageTextEditing.swift
	cd $(ROOT) && uv run bajutsu codegen demos/showcase/scenarios/gestures.yaml --target showcase-swiftui \
		--config $(CONFIG) -o $(UITESTS)/CoverageGestures.swift
	cd $(ROOT) && uv run bajutsu codegen demos/showcase/scenarios/gestures_multitouch.yaml --target showcase-swiftui \
		--config $(CONFIG) -o $(UITESTS)/CoverageMultitouch.swift
	cd $(ROOT) && uv run bajutsu codegen demos/showcase/scenarios/codegen_extra.yaml --target showcase-swiftui \
		--config $(CONFIG) -o $(UITESTS)/CoverageExtra.swift
	cd $(SWIFTUI) && xcodegen generate
	cd $(SWIFTUI) && xcodebuild test -project BajutsuShowcaseSwiftUI.xcodeproj -scheme UITests \
		-destination 'platform=iOS Simulator,id=$(SIM)' -derivedDataPath build/dd \
		-only-testing:BajutsuShowcaseSwiftUIUITests/CoveragetexteditingUITests \
		-only-testing:BajutsuShowcaseSwiftUIUITests/CoveragegesturesUITests \
		-only-testing:BajutsuShowcaseSwiftUIUITests/CoveragemultitouchUITests \
		-only-testing:BajutsuShowcaseSwiftUIUITests/CoverageextraUITests \
		-retry-tests-on-failure -test-iterations 3

# Visual regression demo — every screen, for BOTH a11y toolkits. The two render the same
# screens but not pixel-identically, so each keeps its own baseline dir (gitignored, regenerate
# locally). The first `vrt` reports missing baselines (exit 1) — that's expected; approve them
# (`make -C demos/showcase vrt-approve`, or the Web UI's Approve button), then re-run `vrt` to
# pixel-match and pass. `-` lets the first failure not abort make.
BASELINES_SWIFTUI = $(HERE)/ios/scenarios/baselines/swiftui
BASELINES_UIKIT   = $(HERE)/ios/scenarios/baselines/uikit

# Both toolkits (run / approve). Use the per-toolkit targets to drive just one.
# Each `-approve` re-runs its own toolkit first, so `approve` (which promotes the *latest*
# run) always sees a run from the matching toolkit — never the other's screenshots.
vrt: vrt-swiftui vrt-uikit
vrt-approve: vrt-swiftui-approve vrt-uikit-approve

vrt-swiftui: swiftui-build runner-build
	-cd $(ROOT) && uv run bajutsu run --scenario demos/showcase/scenarios/visual.yaml --target showcase-swiftui \
		--udid $(SIM) --backend ios --config $(CONFIG) --no-erase --baselines $(BASELINES_SWIFTUI)
vrt-swiftui-approve: vrt-swiftui
	cd $(ROOT) && uv run bajutsu approve --baselines $(BASELINES_SWIFTUI)

vrt-uikit: uikit-build runner-build
	-cd $(ROOT) && uv run bajutsu run --scenario demos/showcase/scenarios/visual.yaml --target showcase-uikit \
		--udid $(SIM) --backend ios --config $(CONFIG) --no-erase --baselines $(BASELINES_UIKIT)
vrt-uikit-approve: vrt-uikit
	cd $(ROOT) && uv run bajutsu approve --baselines $(BASELINES_UIKIT)

# Committed iOS pixel VRT (parity with android/Makefile's e2e-visual + baselines_android). Unlike the
# `vrt` demo above — every screen, XCUITest, local gitignored baselines — this is one screen (the
# Stable catalog on the launch tab, so no tab navigation is needed), compared to a committed baseline
# under scenarios/visual/baselines_ios/. It runs in the non-required ios-e2e-signals.yml workflow
# (the iOS twin of android-e2e-signals.yml's e2e-visual): a pixel baseline is host-specific
# (Simulator renderer varies by Xcode / device / OS), so drift surfaces as a signal rather than
# blocking PRs on the required gate. `e2e-visual-approve` re-records the baseline from the latest run (do this on the
# lane's Simulator if it drifts). Needs the `visual` extra (Pillow); status bar + Liquid Glass tab bar
# are masked in the scenario.
BASELINES_IOS_VRT = $(HERE)/scenarios/visual/baselines_ios
e2e-visual: $(if $(PREBUILT),,swiftui-build)
	cd $(ROOT) && uv run --extra visual bajutsu run \
		--scenario demos/showcase/scenarios/visual/visual_ios.yaml \
		--baselines $(BASELINES_IOS_VRT) \
		--target showcase-swiftui --udid $(SIM) --backend ios --config $(CONFIG)
# Run the VRT first so `approve` (which promotes the *latest* run under runs/) always sees this
# scenario's run, never some other target's leftover. The `-` ignores its expected non-zero exit
# when the baseline is missing/drifted — that failure is exactly what we are approving away, the same
# shape as `vrt-swiftui-approve` above. A recursive `$(MAKE)` avoids duplicating the run recipe.
e2e-visual-approve:
	-$(MAKE) --no-print-directory e2e-visual
	cd $(ROOT) && uv run --extra visual bajutsu approve --baselines $(BASELINES_IOS_VRT)

# On-device network capture, mocking, and redaction over XCUITest (BE-0282) — the iOS twin of
# `make -C demos/web e2e-network` and of the android Makefile's own `e2e-network`. It drives the whole
# BajutsuKit → loopback POST → collector chain: network_mock.yaml proves the in-app stub served the
# Log submit (201, where a live server would answer 200) and network_live.yaml proves an unstubbed
# request is observed. The bulk `run-swiftui`/`run-uikit` lanes sweep both files up incidentally; this
# is the named lane the `network (xcuitest)` CI job runs, into a throwaway runs dir so the redaction
# check that follows reads only this run's evidence. `--network` is `bajutsu run`'s own default, named
# here because network being ON is what defines this lane (its twin `e2e` on the web side has to opt
# out with `--no-network`).
#
# No stub server, deliberately, unlike the android twin: network_mock.yaml never reaches the network
# at all (BajutsuKit answers it in-process), and BajutsuKit reports network_live.yaml's exchange
# whether the request succeeds or fails, so the default SHOWCASE_API_URL needs nothing running. A
# loopback stub would in fact be *invisible* here — `BajutsuURLProtocol.canInit` never intercepts
# loopback, the guard that keeps the collector's own report POSTs from being re-reported.
#
# `assert_network_evidence.py` is what closes BE-0282's sharpest gap: the run grammar can assert on the
# exchanges, but not on the persisted network.json, so whether a *really captured* secret is masked
# there — and whether `mocked` is provenance rather than a default — is checked by that script.
#
# network_echo.yaml runs last, into its own `echo/` subdirectory of the same runs dir: it POSTs the
# same secret-bearing body to a live echo server, whose response repeats those secrets back, so it
# stays out of the evidence check above (which expects exactly one `/post` exchange, the mocked one)
# while the CI artifact upload of `$(NET_RUNS)` still carries its evidence.
#
# `--target showcase-swiftui`, not both toolkits like `run-swiftui`/`run-uikit`: only the SwiftUI Log
# submit sends the Authorization header and the `password` field the redaction check reads
# (ios/uikit/Sources/LogController.swift sends neither), so the UIKit twin would fail that check for
# lack of a secret rather than for a redaction defect.
#
# The `network (xcuitest)` job names this directory literally in its `Upload run artifacts` step and
# uploads it with `if-no-files-found: ignore`, so a rename here would empty that artifact silently.
# tests/test_showcase_network_demo.py::test_the_network_jobs_artifact_uploads_the_makefile_runs_dir
# pins the two together.
NET_RUNS ?= $(ROOT)/tmp/showcase-network-runs
e2e-network: $(if $(PREBUILT),,swiftui-build runner-build)
	rm -rf $(NET_RUNS)
	cd $(ROOT) && uv run bajutsu run \
		--scenario demos/showcase/scenarios/network_mock.yaml \
		--scenario demos/showcase/scenarios/network_live.yaml \
		--target showcase-swiftui --udid $(SIM) --backend xcuitest --config $(CONFIG) \
		--network --runs-dir $(NET_RUNS)
	cd $(ROOT) && uv run python demos/showcase/network/assert_network_evidence.py $(NET_RUNS)
	cd $(ROOT) && uv run bajutsu run \
		--scenario demos/showcase/scenarios/network_echo.yaml \
		--target showcase-swiftui --udid $(SIM) --backend xcuitest --config $(CONFIG) \
		--network --runs-dir $(NET_RUNS)/echo

# ---- In-app browser (SFSafariViewController) -------------------------------------------------------
# scenarios/browser.yaml on its own, with the fixture page it loads served for the length of the run.
# A Simulator reaches the host's loopback, so a plain `python3 -m http.server` is all the browser
# needs — the same shape demos/web/Makefile uses for its own app, including the readiness poll
# (never a fixed sleep, matching the runner's own discipline). The scenario's `launchEnv` carries the
# same port, which no `make` override can reach, so the first line checks the two agree rather than
# asking a reader to keep them in step: a mismatch would otherwise surface only as the page-content
# `wait` timing out. The poll asks for the fixture page's own heading rather than for any 200,
# because a port already in use kills `http.server` at once while curl keeps answering from whatever
# else holds it: the lane would then drive the scenario against unknown content, with nothing for
# the trap to kill. Testing the content settles that regardless of how fast the losing server dies,
# which a liveness check on its process id cannot — the first poll can beat the exit.
# Simulator-only: a real device cannot reach a server on the host's loopback. Runs against both
# toolkits, which expose the same ids for it.
BROWSER_PORT ?= 8799

e2e-browser: swiftui-build uikit-build runner-build
	@grep -q "http://localhost:$(BROWSER_PORT)/" $(HERE)/scenarios/browser.yaml || \
	  { echo "BROWSER_PORT=$(BROWSER_PORT) does not match SHOWCASE_BROWSER_URL in scenarios/browser.yaml" >&2; exit 1; }
	python3 -m http.server --directory $(HERE)/browser $(BROWSER_PORT) >/dev/null 2>&1 & srv=$$!; \
	trap 'kill $$srv 2>/dev/null' EXIT; \
	ready=0; for i in $$(seq 1 100); do \
	  if curl -sf --max-time 2 "http://localhost:$(BROWSER_PORT)/" | grep -q "Bajutsu Browser Fixture"; then ready=1; break; fi; \
	  sleep 0.1; \
	done; \
	if [ "$$ready" -ne 1 ]; then \
	  echo "port $(BROWSER_PORT) never served the fixture page (already held by another server?)" >&2; exit 1; fi; \
	cd $(ROOT) && uv run bajutsu run --scenario demos/showcase/scenarios/browser.yaml \
		--target showcase-swiftui --udid $(SIM) --backend ios --config $(CONFIG) && \
	cd $(ROOT) && uv run bajutsu run --scenario demos/showcase/scenarios/browser.yaml \
		--target showcase-uikit --udid $(SIM) --backend ios --config $(CONFIG)

# The multi-target app+web lane (BE-0428): a native target and a `web` target in one interleaved
# run. Reuses demos/web's own static demo app as the `web` target's server (showcase.config.yaml's
# `targets.web`, on its own port so it never collides with demos/web's own e2e) — see
# cross_platform_app_web.yaml's own header for why the two sides assert independent facts rather
# than a shared value. Self-declaring `targets`, so no `--target` / `--backend` is passed; `--udid`
# still resolves the one Simulator this run's iOS leg needs.
SHOWCASE_WEB_PORT ?= 8789

e2e-multi-target-web: swiftui-build runner-build
	@grep -q "http://127.0.0.1:$(SHOWCASE_WEB_PORT)/index.html" $(CONFIG) || \
	  { echo "SHOWCASE_WEB_PORT=$(SHOWCASE_WEB_PORT) does not match targets.web's subject.url in $(CONFIG)" >&2; exit 1; }
	python3 -m http.server --directory $(ROOT)/demos/web/app $(SHOWCASE_WEB_PORT) >/dev/null 2>&1 & srv=$$!; \
	trap 'kill $$srv 2>/dev/null' EXIT; \
	ready=0; for i in $$(seq 1 100); do \
	  if curl -sf --max-time 2 -o /dev/null "http://127.0.0.1:$(SHOWCASE_WEB_PORT)/index.html"; then ready=1; break; fi; \
	  sleep 0.1; \
	done; \
	if [ "$$ready" -ne 1 ]; then \
	  echo "port $(SHOWCASE_WEB_PORT) never served demos/web/app (already held by another server?)" >&2; exit 1; fi; \
	cd $(ROOT) && uv run bajutsu run --scenario demos/showcase/scenarios/cross_platform_app_web.yaml \
		--udid $(SIM) --config $(CONFIG)

# The `app:` lane: unlike `e2e-browser`, this drives a real second process (Safari.app),
# so it needs no fixture server — Safari serves its own start page — and no showcase-side trigger.
# Simulator-only, like `e2e-browser`: `app:` rests on `XCUIApplication(bundleIdentifier:).activate()`,
# which the resident runner's own Simulator lease provides.
e2e-cross-app: swiftui-build uikit-build runner-build
	cd $(ROOT) && uv run bajutsu run --scenario demos/showcase/scenarios/app.yaml \
		--target showcase-swiftui --udid $(SIM) --backend ios --config $(CONFIG) && \
	cd $(ROOT) && uv run bajutsu run --scenario demos/showcase/scenarios/app.yaml \
		--target showcase-uikit --udid $(SIM) --backend ios --config $(CONFIG)

# The device-group lane (BE-0447): two apps on one Simulator. device_group_update.yaml starts on the
# previous SwiftUI build and installs the current one over it; device_group_companion.yaml runs the
# SwiftUI and UIKit apps side by side and switches between them with `foreground`. `--tag ios` picks
# each file's iOS scenario; the Android twins run from android/Makefile's own `e2e-device-group`. Both
# files declare their own `targets`, so no `--target` is passed, and each group needs one device.
e2e-device-group: $(if $(PREBUILT),,swiftui-build swiftui-previous-build uikit-build runner-build)
	cd $(ROOT) && uv run bajutsu run --scenario demos/showcase/scenarios/device_group_update.yaml \
		--scenario demos/showcase/scenarios/device_group_companion.yaml \
		--tag ios --udid $(SIM) --config $(CONFIG)

# The Home Screen widget lane: `app:` on SpringBoard itself — edit mode, the widget gallery, add a
# Calendar widget, then tap it open. Its own lane because the scenario erases the device to pin the
# Home Screen layout, and leaves Calendar's first-launch prompts up for that next erase to clear.
e2e-springboard-widget: swiftui-build runner-build
	cd $(ROOT) && uv run bajutsu run --scenario demos/showcase/scenarios/widget.yaml \
		--target showcase-swiftui --udid $(SIM) --backend ios --config $(CONFIG)

# The save-password lane: iOS's *real* "Save Password" alert, raised by signing in to a page the
# in-app browser loads. Its own target rather than a line in `e2e-browser` because it needs
# notification authorization still `notDetermined` — hence the `erase` — and leaves the device
# decided once it has run.
# Serves the same fixture directory `e2e-browser` does (login.html lives beside index.html).
#
# Two scenarios, run in sequence against the same fixture server and the two orderings of the same
# pair of prompts: save_password_browser.yaml stacks the notification request *over* the save alert
# and lets the guard answer both, while save_password_interrupts_step.yaml raises it *after* the
# save alert and has a `handleSystemAlert` step answer it through the interruption (BE-0406). Each
# gets its own erase, because the first leaves notification authorization `denied` and the second
# needs it `notDetermined` — the same reason this target erases at all.
SAVEPASSWORD_SCENARIOS := save_password_browser.yaml save_password_interrupts_step.yaml
e2e-savepassword: swiftui-build uikit-build runner-build
	@for s in $(SAVEPASSWORD_SCENARIOS); do \
	  grep -q "http://localhost:$(BROWSER_PORT)/" $(HERE)/scenarios/$$s || \
	    { echo "BROWSER_PORT=$(BROWSER_PORT) does not match SHOWCASE_BROWSER_URL in scenarios/$$s" >&2; exit 1; }; \
	done
	python3 -m http.server --directory $(HERE)/browser $(BROWSER_PORT) >/dev/null 2>&1 & srv=$$!; \
	trap 'kill $$srv 2>/dev/null' EXIT; \
	ready=0; for i in $$(seq 1 100); do \
	  if curl -sf --max-time 2 "http://localhost:$(BROWSER_PORT)/login.html" | grep -q "Bajutsu Sign In"; then ready=1; break; fi; \
	  sleep 0.1; \
	done; \
	if [ "$$ready" -ne 1 ]; then \
	  echo "port $(BROWSER_PORT) never served the sign-in page (already held by another server?)" >&2; exit 1; fi; \
	for s in $(SAVEPASSWORD_SCENARIOS); do \
	  xcrun simctl shutdown $(SIM) >/dev/null 2>&1 || true; \
	  xcrun simctl erase $(SIM) || exit 1; \
	  xcrun simctl bootstatus $(SIM) -b >/dev/null || exit 1; \
	  (cd $(ROOT) && uv run bajutsu run --scenario demos/showcase/scenarios/$$s \
		--target showcase-swiftui --udid $(SIM) --backend ios --config $(CONFIG)) || exit 1; \
	done

# The *native* save-password lane: iOS's own "Save Password" alert raised from the app's own
# `.username` / `.password` fields, rather than from a page the in-app browser loaded. Unlike the
# browser route this one needs Password AutoFill's associated-domain check to pass, and measured,
# declaring the entitlement is not enough — with no HTTPS server publishing
# `apple-app-site-association` and no certificate authority the Simulator trusts, no prompt appears
# at all. So this target stands all three up around the run and takes them down after.
#
# The certificate authority is generated per run into gitignored `tmp/` and deleted afterwards: a
# test key committed to the repository would be a secret in the history (and `make lint-secrets`
# would rightly object). `localtest.me` resolves to 127.0.0.1 in public DNS, so the Simulator reaches
# this machine with no `/etc/hosts` edit, and `?mode=developer` in the entitlement makes iOS fetch
# the association from the host instead of Apple's CDN.
AASA_PORT ?= 8443
AASA_TLS  := $(HERE)/tmp/savepassword-tls
e2e-savepassword-native: swiftui-build runner-build
	@grep -q "localtest.me:$(AASA_PORT)" $(SWIFTUI)/project.yml || \
	  { echo "AASA_PORT=$(AASA_PORT) does not match the associated domain in ios/swiftui/project.yml" >&2; exit 1; }
	rm -rf $(AASA_TLS); mkdir -p $(AASA_TLS)
	openssl req -x509 -newkey rsa:2048 -nodes -days 2 \
	  -keyout $(AASA_TLS)/ca.key -out $(AASA_TLS)/ca.pem \
	  -subj "/CN=bajutsu showcase local CA" 2>/dev/null
	openssl req -newkey rsa:2048 -nodes \
	  -keyout $(AASA_TLS)/leaf.key -out $(AASA_TLS)/leaf.csr \
	  -subj "/CN=localtest.me" 2>/dev/null
	printf "subjectAltName=DNS:localtest.me\nextendedKeyUsage=serverAuth\n" > $(AASA_TLS)/leaf.ext
	openssl x509 -req -in $(AASA_TLS)/leaf.csr -CA $(AASA_TLS)/ca.pem -CAkey $(AASA_TLS)/ca.key \
	  -CAcreateserial -days 2 -extfile $(AASA_TLS)/leaf.ext -out $(AASA_TLS)/leaf.pem 2>/dev/null
	cat $(AASA_TLS)/leaf.pem $(AASA_TLS)/leaf.key > $(AASA_TLS)/server.pem
	python3 $(HERE)/aasa_server.py $(HERE)/browser $(AASA_PORT) $(AASA_TLS)/server.pem >/dev/null 2>&1 & srv=$$!; \
	trap 'kill $$srv 2>/dev/null; rm -rf $(AASA_TLS)' EXIT; \
	ready=0; for i in $$(seq 1 100); do \
	  if curl -sfk --max-time 2 "https://localtest.me:$(AASA_PORT)/.well-known/apple-app-site-association" \
	     | grep -q webcredentials; then ready=1; break; fi; \
	  sleep 0.1; \
	done; \
	if [ "$$ready" -ne 1 ]; then \
	  echo "port $(AASA_PORT) never served the association (already held by another server?)" >&2; exit 1; fi; \
	xcrun simctl shutdown $(SIM) >/dev/null 2>&1 || true; \
	xcrun simctl erase $(SIM); \
	xcrun simctl boot $(SIM) >/dev/null 2>&1 || true; \
	xcrun simctl bootstatus $(SIM) -b >/dev/null; \
	xcrun simctl keychain $(SIM) add-root-cert $(AASA_TLS)/ca.pem; \
	cd $(ROOT) && uv run bajutsu run --scenario demos/showcase/scenarios/save_password_native.yaml \
		--target showcase-swiftui --udid $(SIM) --backend ios --config $(CONFIG)

# ---- Flutter (BE-0008) ----------------------------------------------------------------------------
# The Flutter twin (demos/showcase/flutter), one Dart codebase built for both platforms. It adds no
# backend: `Semantics(identifier: …)` surfaces into the OS accessibility tree the native backends
# already read, so the shared scenarios drive it through XCUITest / adb unchanged (docs/internals/drivers.md).
# `--dart-define=ACCESSIBLE` is the a11y/noax switch (the analog of the iOS ACCESSIBLE condition).
# Flutter must be on PATH. NOT part of `make check` — these need a Simulator / emulator.
flutter-build:
	cd $(FLUTTER) && flutter build ios --simulator --debug --dart-define=ACCESSIBLE=true
flutter-android-build:
	cd $(FLUTTER) && flutter build apk --debug --flavor a11y --dart-define=ACCESSIBLE=true
flutter-android-noax-build:
	cd $(FLUTTER) && flutter build apk --debug --flavor noax --dart-define=ACCESSIBLE=false

# The shared id-based scenarios against the Flutter app. iOS resolves to XCUITest; `--exclude`
# drops what a Flutter target does not serve (see docs/internals/drivers.md "Flutter" out-of-scope): `network`
# (Dart HTTP bypasses the native interceptors, so capture / mocks see nothing), the AI-path
# `systemalert`, `alert` (scenarios/alert.yaml — no Flutter Log screen has a native-alert affordance
# yet), `visual` (scenarios/visual.yaml, which needs the `--baselines` directory `vrt` supplies), and
# `app` (scenarios/app.yaml — its return-leg assertion targets the a11y showcase apps' own
# "Permissions" screen, which Flutter has no counterpart for). `textselection` (scenarios/paste.yaml
# and text_editing.yaml) drops the scenarios that `copy`: the iOS driver copies through UIKit's edit
# menu, and Flutter's own text-selection toolbar closes after "Select All" with no "Copy" item to tap
# (BE-0493; docs/internals/drivers.md "Flutter"). `android` drops the scenarios that only
# an Android target can run.
# Prereqs: a booted Simulator, `make runner-build`; an attached emulator for Android.
run-flutter: flutter-build runner-build
	cd $(ROOT) && uv run bajutsu run --target showcase-flutter --udid $(SIM) --backend xcuitest \
		--exclude network,systemalert,textselection,alert,visual,swiftui,browser,app,android --config $(CONFIG)

# The same on-device set the native Compose lane runs (demos/showcase/android/Makefile), minus three
# files. device.yaml's device-control clipboard round-trip and text_selection_android's sentinel /
# clipboard read-back both go through the in-app BajutsuAndroid receiver, which the plugin-free
# Flutter app does not link (docs/internals/drivers.md "Flutter" out-of-scope).
# text_entry_android's non-ASCII text needs ACTION_SET_TEXT, which no one has checked on a Flutter
# field, so it joins this set only once this lane has run it. `adb root`
# enables the `sendevent` path the gestures double-tap and multi-touch use, exactly as the native
# android-e2e lane does; `text_editing` stays iOS-only in the native suite too. `push` reaches the
# in-app BajutsuAndroid push receiver (BE-0498), which the Flutter app does not link, so it stays out.
# BAJUTSU_MIN_WAIT_TIMEOUT=15 mirrors the native Compose lane (demos/showcase/android/Makefile): a
# CI x86_64 software-rendered emulator presents sheets/covers slower than the shared scenarios' 5s
# waits allow, so the modal/component scenarios need a higher wait ceiling. It is a ceiling on a
# condition wait, not a fixed delay, so a fast (hardware-accelerated) emulator still resolves early.
# Same suppression the native lane applies before its scenario loops — see android/Makefile's
# ANR_QUIET for why `hide_error_dialogs` rather than tapping the dialog's "Close app", and for why
# the trailing echo reads the setting back instead of trusting the `put` succeeded.
ANR_QUIET = adb shell settings put global hide_error_dialogs 1 && adb shell am broadcast -a android.intent.action.CLOSE_SYSTEM_DIALOGS >/dev/null && echo "ANR_QUIET: hide_error_dialogs=$$(adb shell settings get global hide_error_dialogs | tr -d '\r')"

FLUTTER_ANDROID_SCENARIOS := smoke firstlook navigation search data_driven relaunch system \
	components modals controls notices gestures gestures_multitouch permission extract foreach \
	interrupts
run-flutter-android: flutter-android-build
	adb root >/dev/null 2>&1 || true
	adb wait-for-device
	cd $(ROOT) && for s in $(FLUTTER_ANDROID_SCENARIOS); do \
		$(ANR_QUIET) && \
		BAJUTSU_MIN_WAIT_TIMEOUT=15 \
		uv run bajutsu run --scenario demos/showcase/scenarios/$$s.yaml \
			--target showcase-flutter-android --backend android --config $(CONFIG) || exit 1; \
	done

# $(NET_RUNS) is gitignored run output; clean removes it with the other generated trees.
clean:
	rm -rf $(SWIFTUI)/build $(UIKIT)/build \
		$(SWIFTUI)/*.xcodeproj $(UIKIT)/*.xcodeproj $(FLUTTER)/build $(NET_RUNS)
