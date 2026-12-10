# Build / run targets for the web demo (BE-0041): the Playwright backend driving a tiny static
# web app. Unlike the iOS demos this needs no Mac and no Simulator — it runs on Linux inside the
# same toolchain as `make check`. Invoke from anywhere with `make -C demos/web <target>`.
.PHONY: web-deps app-serve e2e e2e-network e2e-stream e2e-id-attributes e2e-maestro codegen-e2e record record-handoff record-offline record-handoff-offline

ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))/../..)
APP := $(ROOT)/demos/web/app
RECORD := $(ROOT)/demos/web/record
CODEGEN := $(ROOT)/demos/web/codegen
CONFIG := $(ROOT)/demos/web/demo.config.yaml
PORT ?= 8787
# The wait floor `e2e` runs under (BE-0466), as the Android lane's E2E_WAIT_FLOOR does: a step's
# `assert` block polls within it, so an attribute the page settles a beat after a tap is caught.
E2E_WAIT_FLOOR ?= 10

# Install the web backend: the Playwright python package (uv extra) + the Chromium binary it
# drives (a separate download, not a pip dep). Idempotent.
web-deps:
	cd $(ROOT) && uv sync --extra web && uv run playwright install chromium

# Serve the static demo app for manual poking (or to point the Web UI at). Ctrl-C to stop.
app-serve:
	cd $(APP) && python3 -m http.server $(PORT)

# End-to-end: serve the app in the background, wait for it to answer (poll, never a fixed
# sleep — matches the runner's condition-wait discipline), run the demo's scenarios through the
# Playwright backend, then tear the server down. No device, no Simulator — pure Linux.
# --workers 2 runs the two scenarios on two parallel BrowserContext lanes (BE-0054), so this
# also exercises the web pool's parallel path.
e2e: web-deps
	cd $(APP) && python3 -m http.server $(PORT) >/dev/null 2>&1 & srv=$$!; \
	trap 'kill $$srv 2>/dev/null' EXIT; \
	ready=0; for i in $$(seq 1 100); do \
	  if curl -sf --max-time 2 -o /dev/null "http://localhost:$(PORT)/"; then ready=1; break; fi; \
	  sleep 0.1; \
	done; \
	if [ "$$ready" -ne 1 ]; then echo "demo server did not answer on port $(PORT) within the readiness timeout" >&2; exit 1; fi; \
	cd $(ROOT) && BAJUTSU_MIN_WAIT_TIMEOUT=$(E2E_WAIT_FLOOR) uv run bajutsu run --target web --backend web --config $(CONFIG) --no-network --exclude network,stream --workers 2

# Maestro flows run directly (BE-0567): the same background-serve + readiness poll as `e2e`, then
# each top-level flow under maestro/ through `bajutsu run --maestro`. Pure Linux.
e2e-maestro: web-deps
	cd $(APP) && python3 -m http.server $(PORT) >/dev/null 2>&1 & srv=$$!; \
	trap 'kill $$srv 2>/dev/null' EXIT; \
	ready=0; for i in $$(seq 1 100); do \
	  if curl -sf --max-time 2 -o /dev/null "http://localhost:$(PORT)/"; then ready=1; break; fi; \
	  sleep 0.1; \
	done; \
	if [ "$$ready" -ne 1 ]; then echo "demo server did not answer on port $(PORT) within the readiness timeout" >&2; exit 1; fi; \
	cd $(ROOT) && for flow in demos/web/maestro/*.yaml; do \
	  BAJUTSU_MIN_WAIT_TIMEOUT=$(E2E_WAIT_FLOOR) uv run bajutsu run --maestro $$flow --target web --backend web --config $(CONFIG) --no-network || exit 1; \
	done

# Web network smoke (BE-0282): the real network path — page.route interception, requestfinished
# capture, the `mocked` flag, and redaction of really-captured evidence — which `e2e` above opts out
# of with --no-network. Runs ONLY the `network`-tagged scenario (network.yaml) WITH network on
# (--network), into a throwaway runs dir, then asserts the persisted network.json masks the Sync
# request's secret (the redaction gap the run grammar can't assert). Same background-serve +
# readiness poll as `e2e`; no device, no Simulator — pure Linux.
#
# Android has an app-side counterpart, though not a twin of this lane's full coverage: `network
# (adb)` in android-e2e.yml asserts the same `request` shape against real emulator traffic
# (BE-0283), captured by BajutsuAndroid's OkHttp interceptor reporting to a host collector over
# `adb reverse`, and it gates the required `E2E (android)` check just as this lane's job gates
# `E2E (web)`. It asserts only that the exchange was observed: the mock interception, the `mocked`
# flag, and the redaction assertion above stay exclusive to this lane. The adb driver itself still
# declares no native `NETWORK` capability (`observes_network_via_driver` is false — there is no
# native network monitor to actuate), so that job validates the app-side path directly rather than a
# driver capability. The iOS half (wiring `network_mock.yaml` / `network_live.yaml` as a Simulator
# job) is BE-0282's one open unit.
NET_RUNS ?= $(ROOT)/tmp/web-network-runs
e2e-network: web-deps
	cd $(APP) && python3 -m http.server $(PORT) >/dev/null 2>&1 & srv=$$!; \
	trap 'kill $$srv 2>/dev/null' EXIT; \
	ready=0; for i in $$(seq 1 100); do \
	  if curl -sf --max-time 2 -o /dev/null "http://localhost:$(PORT)/"; then ready=1; break; fi; \
	  sleep 0.1; \
	done; \
	if [ "$$ready" -ne 1 ]; then echo "demo server did not answer on port $(PORT) within the readiness timeout" >&2; exit 1; fi; \
	rm -rf $(NET_RUNS); \
	cd $(ROOT) && uv run bajutsu run --target web --backend web --config $(CONFIG) \
		--network --tag network --runs-dir $(NET_RUNS) && \
	uv run python demos/web/network/assert_redaction.py $(NET_RUNS)

# Server-Sent Events (BE-0540): an `http` step reads a local streaming chat API, saves its events,
# and asserts on them with `streamEvents`. Runs ONLY the `stream`-tagged scenario (stream.yaml),
# which the default `e2e` excludes because it needs stream/sse_server.py next to the app server.
# Both servers start in the background, each behind a readiness poll (never a fixed sleep). The run
# writes into its own fresh directory under tmp/ (gitignored), and the lane then checks that it left
# the events in events.json. No device, no Simulator — pure Linux.
STREAM_PORT ?= 8789
e2e-stream: web-deps
	cd $(APP) && python3 -m http.server $(PORT) >/dev/null 2>&1 & srv=$$!; \
	python3 $(ROOT)/demos/web/stream/sse_server.py $(STREAM_PORT) >/dev/null 2>&1 & sse=$$!; \
	trap 'kill $$srv $$sse 2>/dev/null' EXIT; \
	for url in "http://localhost:$(PORT)/" "http://127.0.0.1:$(STREAM_PORT)/health"; do \
	  ready=0; for i in $$(seq 1 100); do \
	    if curl -sf --max-time 2 -o /dev/null "$$url"; then ready=1; break; fi; \
	    sleep 0.1; \
	  done; \
	  if [ "$$ready" -ne 1 ]; then echo "$$url did not answer within the readiness timeout" >&2; exit 1; fi; \
	done; \
	mkdir -p $(ROOT)/tmp; out=$$(mktemp -d $(ROOT)/tmp/web-stream.XXXXXX); \
	cd $(ROOT) && BAJUTSU_MIN_WAIT_TIMEOUT=$(E2E_WAIT_FLOOR) uv run bajutsu run --target web --backend web --config $(CONFIG) \
		--no-network --tag stream --runs-dir $$out || exit 1; \
	ls $$out/*/*/events.json >/dev/null || { echo "the run wrote no events.json" >&2; exit 1; }

# Id attributes (BE-0543): a page with no `data-testid`, addressed by plain `id` attributes through
# the `web-ids` target's `driver.idAttributes`. The negative check runs the very same scenario against
# `web-ids-off` (no such key) and requires it to FAIL because the element is not found, so the lane
# proves the config line is what makes it pass. Each run writes into its own fresh directory under
# tmp/ (gitignored), so nothing needs clearing. Same background-serve + readiness poll as `e2e`; no
# device, no Simulator — pure Linux.
e2e-id-attributes: web-deps
	cd $(APP) && python3 -m http.server $(PORT) >/dev/null 2>&1 & srv=$$!; \
	trap 'kill $$srv 2>/dev/null' EXIT; \
	ready=0; for i in $$(seq 1 100); do \
	  if curl -sf --max-time 2 -o /dev/null "http://localhost:$(PORT)/"; then ready=1; break; fi; \
	  sleep 0.1; \
	done; \
	if [ "$$ready" -ne 1 ]; then echo "demo server did not answer on port $(PORT) within the readiness timeout" >&2; exit 1; fi; \
	mkdir -p $(ROOT)/tmp; out=$$(mktemp -d $(ROOT)/tmp/web-id-attributes.XXXXXX); \
	cd $(ROOT) && BAJUTSU_MIN_WAIT_TIMEOUT=$(E2E_WAIT_FLOOR) uv run bajutsu run --target web-ids --backend web --config $(CONFIG) \
		--no-network --runs-dir $$out/on || exit 1; \
	if BAJUTSU_MIN_WAIT_TIMEOUT=$(E2E_WAIT_FLOOR) uv run bajutsu run --target web-ids-off --backend web --config $(CONFIG) \
		--no-network --runs-dir $$out/off >$$out/off.log 2>&1; then \
	  echo "negative check failed: web-ids-off passed without idAttributes" >&2; exit 1; \
	fi; \
	grep -q "no match: {'id': 'ids.name'}" $$out/off/*/manifest.json || { echo "negative check failed for another reason:" >&2; cat $$out/off.log >&2; exit 1; }; \
	echo "id-attributes: web-ids passed, web-ids-off failed on the unresolved id as expected"

# Real-compile gate for the Playwright codegen target (BE-0293): the web twin of demos/showcase's
# `ui-test`. Where the string-only tests/test_codegen_playwright.py check the emitted source as text,
# this proves codegen's actual claim — that the emitted file is a runnable native test. It (1)
# re-generates the checked-in spec from the smoke scenario, (2) runs the fresh output with the REAL
# @playwright/test runner against a real Chromium — which transpiles the TypeScript and executes it,
# so it is a compile *and* a run, not a `tsc --noEmit` syntax check — then (3) fails if the output
# drifts from the committed fixture, so the emitter and the fixture never silently diverge. The drift
# check runs LAST so a legitimate emitter change still gets exercised (the run is the point); its
# failure just asks you to commit the regenerated spec. `webServer` in codegen/playwright.config.ts
# serves demos/web/app on the baked-in port, so no hand-started server here. Node/npm only (the
# @playwright/test runner is the destination framework, not our Python backend); no Simulator, no
# macOS — pure Linux like `e2e`.
codegen-e2e:
	cd $(ROOT) && uv run bajutsu codegen demos/web/scenarios/smoke.yaml --target web --emit playwright \
		--config $(CONFIG) -o $(CODEGEN)/smoke.spec.ts
	cd $(CODEGEN) && npm ci
	# A transient apt/CDN fault fails `--with-deps` with no code cause, so retry it twice (the last attempt
	# is not caught). The retry lives here rather than in .github/actions/playwright-install because the
	# recipe must also run outside CI, where that composite action does not exist.
	cd $(CODEGEN) && { npx playwright install --with-deps chromium \
		|| { echo "playwright install failed; retrying in 15s" >&2; sleep 15; npx playwright install --with-deps chromium; } \
		|| { echo "playwright install failed; retrying in 30s" >&2; sleep 30; npx playwright install --with-deps chromium; }; }
	cd $(CODEGEN) && npx playwright test
	cd $(ROOT) && git diff --exit-code HEAD -- demos/web/codegen/smoke.spec.ts \
		|| { echo "generated spec drifted from the checked-in fixture — commit the regenerated demos/web/codegen/smoke.spec.ts" >&2; exit 1; }

# AI authoring (Tier 1) against the demo web app: real Claude drives the Playwright backend toward
# a natural-language goal and writes the executed steps out as a deterministic scenario — the web
# twin of `make -C demos record`, only the backend differs (a browser, not a Simulator). Serves the
# app first (same background-serve + readiness poll as e2e), then records. Needs ANTHROPIC_API_KEY;
# the deterministic `run`/e2e above needs none. GOAL overrides the first non-comment line of
# record/goals.txt. The authored scenario lands in a gitignored tmp/ file so it never pollutes the
# tracked scenarios dir.
GOAL ?= $(shell grep -vE '^[[:space:]]*#|^[[:space:]]*$$' $(RECORD)/goals.txt | head -1)
OUT ?= $(ROOT)/tmp/web-record.generated.yaml
record: web-deps
	cd $(APP) && python3 -m http.server $(PORT) >/dev/null 2>&1 & srv=$$!; \
	trap 'kill $$srv 2>/dev/null' EXIT; \
	ready=0; for i in $$(seq 1 100); do \
	  if curl -sf --max-time 2 -o /dev/null "http://localhost:$(PORT)/"; then ready=1; break; fi; \
	  sleep 0.1; \
	done; \
	if [ "$$ready" -ne 1 ]; then echo "demo server did not answer on port $(PORT) within the readiness timeout" >&2; exit 1; fi; \
	mkdir -p $(ROOT)/tmp; \
	cd $(ROOT) && uv run bajutsu record --target web --backend web --config $(CONFIG) \
		--goal "$(GOAL)" --out "$(OUT)" --no-erase --no-system-alert-handling

# Human-in-the-loop handoff demo (BE-0179): a HEADED record you drive alongside the AI. The agent
# opens device verification, recognizes it cannot know the out-of-band one-time code, and hands off
# (`ask_human`). Enter the code shown in the visible browser, click Verify, then answer the terminal
# prompt (`done`) to resume — the loop re-observes the verified screen and finishes. Needs
# ANTHROPIC_API_KEY. Runs in your terminal (a TTY), which is what makes the interactive prompt work.
HANDOFF_GOAL ?= Verify a device: open device verification and complete the one-time code step.
HANDOFF_OUT ?= $(ROOT)/tmp/web-record-handoff.generated.yaml
record-handoff: web-deps
	cd $(APP) && python3 -m http.server $(PORT) >/dev/null 2>&1 & srv=$$!; \
	trap 'kill $$srv 2>/dev/null' EXIT; \
	ready=0; for i in $$(seq 1 100); do \
	  if curl -sf --max-time 2 -o /dev/null "http://localhost:$(PORT)/"; then ready=1; break; fi; \
	  sleep 0.1; \
	done; \
	if [ "$$ready" -ne 1 ]; then echo "demo server did not answer on port $(PORT) within the readiness timeout" >&2; exit 1; fi; \
	mkdir -p $(ROOT)/tmp; \
	cd $(ROOT) && uv run bajutsu record --target web --backend web --config $(CONFIG) \
		--goal "$(HANDOFF_GOAL)" --out "$(HANDOFF_OUT)" --headed --no-erase --no-system-alert-handling

# The offline, API-key-free twin of `record`: the same record loop driven by a deterministic
# keyword agent against an in-memory FakeDriver (no browser, no model), so it's reproducible in the
# `make check` toolchain. Prints the goal, the generated scenario, and a deterministic replay.
record-offline:
	cd $(ROOT) && uv run python demos/web/record/record_offline.py

# The offline, key-free twin of `record-handoff`: the same handoff pause/resume driven by a scripted
# agent + responder against an in-memory app (no browser, no model, no human), so the mechanism is
# reproducible without a TTY or an API key. Prints the request, the response, and the scenario.
record-handoff-offline:
	cd $(ROOT) && uv run python demos/web/record/record_handoff_offline.py
