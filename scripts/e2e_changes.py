#!/usr/bin/env python3
"""Decide whether a PR warrants a backend's on-device / real-browser E2E jobs (the `changes` job).

The three E2E lanes — ios-e2e.yml (macOS / idb + XCUITest), android-e2e.yml (Linux / adb under KVM),
and web-e2e.yml (Linux / Playwright) — each carry a required aggregator check (`E2E`, `E2E (android)`,
`E2E (web)`). A required check that never reports blocks a merge, so none of them can be path-gated at
the workflow trigger; instead every lane triggers on every PR and this module decides, per lane,
whether the heavy jobs actually run. The aggregator always reports (a path-skip is a pass), so an
unrelated PR is neither run nor blocked. This module is the single source of truth for that decision,
split into two testable pieces:

- ``changed_files`` lists the PR's *own* changes with a **three-dot** diff (``git diff base...head``,
  i.e. from the merge base of the two commits to ``head``). ``base`` is the base-branch tip, so a
  two-dot ``git diff base head`` compares the tips directly: when ``base`` has advanced past the
  PR's fork point it reports every file main touched meanwhile as "changed". An unrelated
  ``bajutsu/common/runner/…`` commit on main would then trip the filter and burn the metered jobs on, say,
  a roadmap-only PR. The merge-base diff yields only what the PR itself changed.

- ``is_relevant`` is keyed by lane. Every lane shares ``_RUN_PATH`` — the run / codegen
  surface each backend exercises — and adds its own driver, app, scenarios, conformance harness, and
  workflow file. BE-0333 inverts the default for ``bajutsu/``: the shared core sweeps the *whole*
  package and carves out only what is explicitly classified out — the periphery no lane exercises
  (``_PERIPHERY_EXCLUSIONS``, each entry with the reason it is out) and the per-backend leaves each
  lane reclaims (``_LANE_CLAIMED``). A file named in neither is swept in and fires all three lanes,
  so a new top-level ``bajutsu/*.py`` module or CLI command over-fires — a wasted job, the safe
  direction — instead of the silent under-trigger the old hand-kept positive list produced when a
  listed module became a package (``config``, BE-0252; ``platform_lifecycle``) or a run-path file
  went unlisted. A change confined to the periphery still fires nothing. The two per-backend
  directories — ``bajutsu/common/drivers/`` and ``bajutsu/common/platform_lifecycle/environments/`` — follow the
  same shape: swept by the shared core minus exactly the leaves each lane claims, so a lane fires
  only on the driver and environment its own backend imports, while no file is orphaned. A renamed or
  deleted path leaves its pattern matching nothing, so the tests check every literal path and
  exclusion entry against the tree and fail ``make check`` on the PR that moves one.

Invoked by each workflow with ``BASE_SHA`` / ``HEAD_SHA`` in the environment and ``E2E_LANE`` naming
the lane (``ios`` — the default — / ``android`` / ``web``); it writes ``relevant=true|false`` to
``GITHUB_OUTPUT``. An empty ``BASE_SHA`` (a manual ``workflow_dispatch`` with no PR context) always
counts as relevant.

The iOS gate is also tiered, because hosted macOS slots are what CI runs short of. The ``tier``
output is ``full`` (every gate job), ``core`` (``build`` and ``run`` only) or ``post-merge``. A pull
request that reaches the iOS-specific surface (``_IOS_SPECIFIC_SHARED`` plus the lane's own
fragment) is ``full``; one relevant only through shared code is ``core``, and the jobs it leaves out
run after the merge. ``E2E_EVENT`` names the triggering event: ``merge_group`` is always ``full``,
and ``push`` (to ``main``) is ``post-merge``, which runs every gate job except ``run``, unnarrowed.
The other lanes always report ``full`` and read it nowhere.

BE-0561 splits the iOS and Android lanes into a gate workflow (``<lane>-e2e.yml``) and a signal
workflow (``<lane>-e2e-signals.yml``). ``E2E_TIER`` names the tier the ``changes`` job decides for:
``gate`` (the default) or ``signals``. The signal file is relevant to the signals tier alone, so a
signal-only edit never fires the gate. The scenario lookup reads both files of a lane. The signals
tier also writes ``touched`` (the signal jobs whose own scenarios the change edits, read from both
workflow files and, on Android, from ``demos/showcase/android/Makefile``), ``signals_changed`` (the
signal workflow or this module changed), and ``signal_jobs``, the JSON array every signal job guards
on: every signal job on a schedule or a dispatch, under the ``e2e-signals`` label, or when
``signals_changed``; otherwise ``touched`` plus ``pool`` on the parallel-run surface.

A fourth output, ``pool``, keys the concurrent-device job BE-0298 adds. That job boots **two** real
devices, which is the lane's most expensive and most environment-sensitive work, and no other job can
observe what it checks — every other job boots one device, so the pool's cross-worker isolation is
invisible to it. So it is keyed on a surface narrower than ``shared``: the code deciding how a run
splits across devices and where each worker's evidence lands (``touches_pool``). It over-selects the
same way every filter here does, and it is a conjunction with ``relevant``, so a change to the *other*
lane's workflow never fires this one's pool job. Only the Android lane still has such a job — the iOS
half was withdrawn (BE-0298), since two booted Simulators exhaust the hosted macOS runner — so the
iOS and web lanes emit the output and leave it unread.

BE-0322 narrows the fan-out for the one case it can prove safe: a change confined to a lane's
scenario files fires only the jobs that declare a changed scenario, rather than the whole lane.
Alongside ``relevant`` the module emits two more outputs the lane's jobs read: ``shared=true|false``
(a shared-code change — driver / runner / app / workflow code that can affect any scenario, so the
whole lane fires) and ``affected`` (a JSON array of the scenario-keyed jobs a scenario-only change
reached). A scenario-keyed job runs when ``relevant`` is true and (``shared`` is true, or the job is
in ``affected``); a dimension job that declares no scenario runs whenever ``relevant`` is true. On
iOS the ``codegen``, ``visual``, ``network``, and ``device-group`` jobs are scenario-keyed too
(BE-0338): they declare their scenarios in ``demos/showcase/Makefile`` targets rather than a workflow
input, so ``job_scenario_map`` never sees them — ``lane_job_scenario_map`` folds those
Makefile-declared scenarios into the map. Of the gate's jobs, the ``affected`` narrowing keys
``run``, ``codegen``, and ``bundled-runner``; what it then leaves on iOS is ``conformance`` and
``fault-injection``, which declare no scenario subset (each drives its own whole suite) and so fire
whenever ``relevant`` is true; and ``build``, which stages the products every consumer job installs,
on the same bare guard. The decision over-selects toward the whole lane — a shared-code change, an
unattributable scenario fragment, an unreadable workflow, and a lane with no scenario-keyed jobs
(Android, web) all fall back to ``shared`` — so it never skips a job a change could have broken. It
reads only the ``git`` diff, the ``scenarios:`` each job declares, and (for the iOS Makefile-declared
jobs) the showcase Makefile targets those jobs run: no large language model touches the decision, and
it has no bearing on any run's pass/fail verdict.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from collections.abc import Iterable
from pathlib import Path

# The run / codegen surface every backend's E2E exercises — identical across the iOS,
# Android, and web lanes, so it lives here once. BE-0333 inverts the default for `bajutsu/`: rather
# than a hand-kept positive list of the modules the run path imports — which silently under-fired the
# day a listed module became a package (`config`, BE-0252; `platform_lifecycle`) or a new run-path
# file or CLI command was added — the shared core sweeps the whole package and carves out only what
# is explicitly classified out. A file named nowhere below is swept in and fires all three lanes
# until somebody classifies it: a wasted job, the safe direction, rather than an unexercised required
# check that reports green without running the change at all.
#
# Two exclusion sets carve files out of that sweep:
#
# - `_PERIPHERY_EXCLUSIONS` — files under `bajutsu/` no E2E lane exercises (the analytics / analysis
#   stacks, the MCP server, the AI adapters, the GitHub and cloud integrations, the triage feature,
#   and the individual periphery modules of the mixed `agents` / `crawl` packages whose siblings do
#   run). Each carries the reason it is out, so every deliberate "the E2E never runs this" decision
#   reads as a decision in one place (BE-0333 Unit 3 folds the former ad-hoc parity tests in here).
#   `test_periphery_exclusions_fire_no_lane` pins that none of them fire; the Unit 2 closure check
#   pins that the list stays complete as the run path's imports change.
#
# - `_LANE_CLAIMED` — per-backend leaves the shared core must NOT fire on every lane, each re-added
#   by the lane fragment(s) whose backend imports it (the four driver leaves, the four lifecycle
#   `Environment` leaves, the serve backend + templates the web dogfood drives, the provisioner, the
#   resident-channel Python side, the `record` feature no iOS job executes, and the Playwright and
#   UI Automator code generators). The part of the serve backend `bajutsu run` executes through is
#   re-added to the shared core.
#   Sweeping these into the shared core would fire, e.g., the macOS jobs on an adb-only change no
#   XCUITest backend imports — the regression PR #1405 fixed.
_PERIPHERY_EXCLUSIONS: tuple[tuple[str, str], ...] = (
    (
        "bajutsu/scenario_author_skill/",
        "the skill bundle `bajutsu skill install` copies into a project; no lane runs that command",
    ),
    (
        "bajutsu/common/ai/",
        "the AI provider adapters — no run / codegen / record path imports them for a run's verdict",
    ),
    (
        "bajutsu/common/analytics/",
        "the analytics ledger the report writer feeds; a run writes it but never asserts on it",
    ),
    (
        "bajutsu/analysis/",
        "the offline analysis stack (audit / coverage / stats) a serve or CLI report renders",
    ),
    (
        "bajutsu/mcp/",
        "the Model Context Protocol server — a separate transport, never on the on-device run path",
    ),
    (
        "bajutsu/common/github/",
        "the GitHub App / Actions integration, a hosted-CI concern the run never drives",
    ),
    (
        "bajutsu/common/cloud/",
        "the AWS Device Farm submitter — a hosted batch path, not the local on-device run",
    ),
    (
        "bajutsu/run/notify/",
        "run-completion notifications (serve / CI glue), never exercised by a run itself",
    ),
    (
        "bajutsu/triage/",
        "the AI triage command + its M4 self-heal core — an authoring / diagnosis path, not a run",
    ),
    (
        "bajutsu/analysis/trace.py",
        "the `bajutsu trace` diagnostic — it inspects a past run, it is never part of one",
    ),
    # common/agents/: record imports the Agent / EnrichmentAgent *protocols*
    # (`common/agents/protocols`, swept in below), but a run drives no live agent, so the concrete
    # implementations stay out. The factory entry restates the former
    # `test_agent_factory_is_not_relevant_by_parity` (BE-0333 Unit 3).
    (
        "bajutsu/common/agents/factory.py",
        "the agent factory record imports at authoring time; a run drives no live agent",
    ),
    (
        "bajutsu/common/agents/ai_config.py",
        "AI model / credential configuration, an authoring-path concern",
    ),
    (
        "bajutsu/common/agents/alerts/",
        "serve-side alerting over a run's results, not part of the run",
    ),
    (
        "bajutsu/common/agents/anthropic_client.py",
        "the Anthropic API client the live agents use; a run drives none",
    ),
    (
        "bajutsu/common/agents/availability.py",
        "the AI-credential probe doctor's AI half reports; the E2E doctor gate reads only its environment section",
    ),
    (
        "bajutsu/common/agents/claude/",
        "a concrete Claude agent implementation, an authoring / record-proposal path",
    ),
    (
        "bajutsu/common/agents/claude_backed.py",
        "a concrete Claude-backed agent base, authoring-path only",
    ),
    (
        "bajutsu/common/agents/claude_enrich.py",
        "Claude-backed evidence enrichment, a post-run authoring path",
    ),
    (
        "bajutsu/common/agents/claude_triage/",
        "Claude-backed triage, a diagnosis path off the run",
    ),
    ("bajutsu/common/agents/enrich.py", "the enrichment-agent surface a run never invokes"),
    # crawl/: record imports the crawl engine core (`core` / `serialize` / `__init__`, swept in); the
    # guide / report / repro / flows / tabs siblings are periphery the run never imports.
    ("bajutsu/crawl/guide/", "crawl's human-facing guide output, an authoring path"),
    ("bajutsu/crawl/report/", "crawl's report renderer, a post-crawl authoring path"),
    ("bajutsu/crawl/repro.py", "crawl's repro-scenario emitter, an authoring path"),
    ("bajutsu/crawl/flows.py", "crawl's flow-analysis helpers, an authoring path"),
    ("bajutsu/crawl/tabs/", "crawl's tab-tracking helpers, an authoring path"),
    # cli/commands/: only the feature-less commands live here now (BE-0257 follow-on feature
    # colocation moved every other command beside its owning feature — `run`/`crawl`/`record`/
    # `triage`/`mcp`/`codegen`/`serve`/`worker`/`approve`/`audit`/`coverage`/`impact`/`stats`/
    # `flakiness`/`export`/`trace` are covered by their feature directory's own entry, above or in
    # `_LANE_CLAIMED`). `doctor` is the one the lanes drive (swept in); `lint`/`report`/`schema` are
    # static-check / reporting / tooling paths no lane runs.
    (
        "bajutsu/cli/commands/lint.py",
        "the scenario-lint command, a static-check path no run drives",
    ),
    ("bajutsu/cli/commands/report.py", "the report command, a reporting path"),
    ("bajutsu/cli/commands/schema.py", "the schema-dump command, a tooling path"),
    # crawl/cli.py: the crawl command itself, an authoring path (crawl's engine core — `core.py` /
    # `serialize.py` — stays swept in, since record imports it).
    ("bajutsu/crawl/cli.py", "the crawl command, an authoring path"),
)

# Per-backend leaves the shared core sweeps out and each lane fragment re-adds, so a leaf fires only
# the lane(s) whose backend imports it, never all three. `test_lane_claimed_leaves_fire_a_lane` pins
# that each stays claimed by at least one lane (none orphaned by this exclusion), and the per-lane
# surface tests pin which lane(s).
_LANE_CLAIMED: tuple[str, ...] = (
    "bajutsu/common/drivers/adb/",
    "bajutsu/common/drivers/coordinate_tree.py",
    "bajutsu/common/drivers/playwright/",
    "bajutsu/common/drivers/xcuitest/",
    "bajutsu/common/drivers/xcuitest_live/",
    "bajutsu/common/platform_lifecycle/environments/android/",
    "bajutsu/common/platform_lifecycle/environments/web.py",
    "bajutsu/common/platform_lifecycle/environments/xcuitest/",
    "bajutsu/common/platform_lifecycle/environments/xcuitest_live.py",
    "bajutsu/common/provisioning/provision/",
    "bajutsu/common/backend_cli/adb_resident/",
    "bajutsu/serve/",
    "bajutsu/templates/",
    # No iOS job runs `bajutsu record` or anything that calls into the package. The CLI imports it
    # when it registers its commands, which the fast gate's imports already cover.
    "bajutsu/record/",
    # `codegen/emit.py` imports these two, but the iOS codegen job emits XCUITest only, so nothing
    # in them executes there.
    "bajutsu/codegen/playwright.py",
    "bajutsu/codegen/_playwright_dict_match.py",
    "bajutsu/codegen/uiautomator.py",
    "bajutsu/codegen/templates/",
)


def _sweep_lookahead(paths: Iterable[str]) -> str:
    """A negative-lookahead body matching each ``bajutsu/``-relative path — a ``/``-terminated entry
    as a directory prefix, a file anchored with ``$`` — for the shared ``bajutsu/(?!…)`` sweep."""
    fragments = []
    for path in paths:
        rel = path.removeprefix("bajutsu/")
        fragments.append(re.escape(rel) if rel.endswith("/") else re.escape(rel) + r"$")
    return "|".join(fragments)


# The full set carved out of the shared `bajutsu/` sweep: the classified periphery plus the
# per-backend leaves the lanes reclaim. Derived from the two lists above so the regex cannot drift
# from them.
_SWEEP_EXCLUSIONS: tuple[str, ...] = (
    tuple(path for path, _ in _PERIPHERY_EXCLUSIONS) + _LANE_CLAIMED
)

_RUN_PATH = (
    # Sweep the whole shared core, carving out only the classified periphery and the per-backend
    # leaves each lane claims below (BE-0333). A new file under `bajutsu/` fires all three lanes until
    # it is classified here — the safe direction.
    r"bajutsu/(?!" + _sweep_lookahead(_SWEEP_EXCLUSIONS) + r")"
    # The public `bajutsu run` is a one-shot job (BE-0449), so every lane's runs go through this part
    # of `serve/`. The rest of the package is imported on the way but does no work in a run, and the
    # fast gate already covers its imports.
    r"|bajutsu/serve/_cli_flags\.py$"
    r"|bajutsu/serve/jobs\.py$"
    r"|bajutsu/serve/server/one_shot\.py$"
    r"|bajutsu/serve/server/worker_job\.py$"
    r"|bajutsu/serve/logbus/"
    r"|bajutsu/serve/oplog/"
    r"|bajutsu/serve/state/"
    r"|tests/driver_conformance\.py$"
    # The fault-injection scaffolding (BE-0305) two lanes' fault-injection jobs share, so a change to
    # it belongs in the shared core beside the conformance harness above, not in one lane fragment.
    r"|tests/fault_injection\.py$"
    # The onboarding-gate assertion each lane's `doctor` step runs (BE-0304); a change to it must
    # re-run every lane that exercises it, so it lives in the shared core, not one lane fragment.
    r"|scripts/assert_doctor_env\.py$"
    # This module itself. A change to the gate that decides which lanes run must run every lane, or
    # the new decision ships without a single lane ever having exercised it — the same silent
    # under-trigger the sweep guards against, one level up. Such a change is rare, so firing all three
    # lanes on it is cheap next to shipping the gate unvalidated.
    r"|scripts/e2e_changes\.py$"
    r"|pyproject\.toml$"
    r"|uv\.lock$"
)

# Each lane re-adds the per-backend leaves `_LANE_CLAIMED` carved out of the shared sweep — only the
# driver module(s), lifecycle environment(s), code generator, and `record` modules it needs — plus the non-`bajutsu/` surface it owns: its showcase apps, scenarios, conformance
# harness module, and workflow file. `bajutsu codegen` is on the shared sweep now (every lane relays
# it), so no lane names it. `record` is claimed by the web lane, whose serve dogfood reaches it, and
# by Android without the `record` command it does not run.
#
# The per-backend leaves default to over-firing: anything the shared sweep does not carve out —
# including a newly added driver or environment module — fires all three, and a lane fragment only
# narrows a known leaf back to its own backend. An earlier revision allow-listed each driver by name,
# which meant a new `common/drivers/<foo>.py` fired nothing and silently under-triggered every required check.
_LANE_PATHS: dict[str, str] = {
    "ios": (
        r"|bajutsu/common/drivers/(?:xcuitest|xcuitest_live)/"
        # The XCUITest lifecycle environments (cold spawn, the warm resident lease, the BE-0292
        # bundled runner) — the iOS half of the `platform_lifecycle/` carve-out above.
        r"|bajutsu/common/platform_lifecycle/environments/xcuitest/"
        r"|bajutsu/common/platform_lifecycle/environments/xcuitest_live\.py$"
        r"|tests/test_driver_conformance_ondevice\.py$"
        r"|tests/test_fault_injection_ondevice\.py$"
        # The settle contracts the `conformance` job runs, and the helpers its pytest harnesses import.
        r"|tests/test_cycle_settle_ondevice\.py$"
        r"|tests/test_render_settle_ondevice\.py$"
        r"|tests/test_scroll_settle_ondevice\.py$"
        r"|tests/cycle_settle_ondevice_cases\.py$"
        r"|tests/render_settle_ondevice_cases\.py$"
        r"|tests/backend_crash_recovery\.py$"
        r"|tests/ondevice_evidence\.py$"
        r"|tests/ondevice_spec_path\.py$"
        r"|tests/xcuitest_lease\.py$"
        # The pool-isolation assertion the lane's two-device job gates on (BE-0298). Claimed per lane
        # rather than swept into the shared core: only the iOS and Android lanes boot real devices, so
        # the web lane never invokes it and must not re-run its whole fleet when it changes.
        r"|scripts/assert_pool_isolation\.py$"
        # The attach end-to-end case this lane's `actuation` job runs (BE-0455): only the iOS lane
        # invokes it, so a change to it must fire this lane and no other.
        r"|scripts/repl_attach_e2e\.sh$"
        r"|BajutsuKit/"
        # The SwiftPM manifest lives at the repo root (not under BajutsuKit/) so it resolves via
        # `.package(url:)` from another repo, which SPM's git-based resolution requires — but it's
        # still the iOS lane's own build input, so it's claimed here rather than the shared sweep.
        r"|Package\.swift$"
        r"|Package\.resolved$"
        r"|demos/showcase/ios/swiftui/"
        r"|demos/showcase/ios/uikit/"
        # The main config and the BE-0292 bundled-runner config the `bundled-runner (xcuitest)` job runs.
        r"|demos/showcase/showcase(?:\.[^/]+)?\.config\.yaml$"
        r"|demos/showcase/scenarios/"
        # The deterministic check the `network (xcuitest)` job runs over the persisted network.json
        # (BE-0282). iOS-only: the web lane has its own copy under the `demos/web/` sweep below, and
        # no other lane invokes this one.
        r"|demos/showcase/network/"
        r"|Makefile$"
        # The showcase's own Makefile (`e2e-visual` and friends) — the top-level `Makefile$` above is
        # anchored to the repo root and doesn't reach this one, but the `visual` job depends on it.
        r"|demos/showcase/Makefile$"
        r"|\.github/workflows/ios-e2e\.yml$"
        # The bootstrap every macOS job on this lane starts with — select Xcode, install uv and
        # xcodegen, start the Simulator boot, resolve the Xcode version for the cache key. Break it
        # and the whole lane breaks, so a change to it has to fire the lane; without this entry it
        # fired nothing and the required aggregator reported green having run none of it.
        r"|\.github/actions/setup-ios-toolchain/"
        r"|\.github/actions/bajutsu-e2e/"
        r"|\.github/actions/boot-simulator/"
        # The BE-0361 diagnostics collector every Simulator-driving job now calls. It runs on the
        # same jobs the two actions above do, and a change to it (a probe that hangs, a collection
        # that fails a step) can take a lane down as surely as editing the workflow file.
        r"|\.github/actions/collect-ios-diagnostics/"
        # The retrying `ios-build` download every build-artifact consumer starts from (issue #2266).
        r"|\.github/actions/download-ios-build/"
        # The BE-0517 service reduction the Simulator jobs that adopted it apply before installing.
        r"|\.github/actions/reduce-simulator-services/"
    ),
    "android": (
        # Only the adb driver and the Python side of the resident UI Automator channel (BE-0245) this
        # lane exercises. coordinate_tree.py is adb.py's own read/settle core (BE-0254) — a change to
        # it can change adb's runtime behavior even though adb.py itself is untouched.
        r"|bajutsu/common/drivers/adb/"
        r"|bajutsu/common/drivers/coordinate_tree\.py$"
        r"|bajutsu/common/backend_cli/adb_resident/"
        # The Android lifecycle environment (boot, install, the BE-0236 provision profile) — the
        # Android half of the `platform_lifecycle/` carve-out.
        r"|bajutsu/common/platform_lifecycle/environments/android/"
        r"|bajutsu/codegen/uiautomator\.py$"
        r"|bajutsu/codegen/templates/"
        r"|bajutsu/record/(?!cli\.py$)"
        r"|demos/showcase/android/"
        r"|demos/showcase/scenarios/"
        r"|demos/showcase/showcase\.config\.yaml$"
        r"|BajutsuAndroid/"  # the app-side clipboard SDK the showcase APKs build in (BE-0233)
        r"|BajutsuAndroidUIAutomatorServer/"  # the resident server this lane builds + exercises (BE-0245)
        r"|IdentifierTool/"  # the app-side identifier-tagging library the showcase APKs build in (BE-0405)
        r"|tests/test_driver_conformance_ondevice_android\.py$"
        r"|tests/test_fault_injection_ondevice_android\.py$"
        r"|tests/test_tree_traverse_ondevice_android\.py$"
        # Helpers this lane's pytest harnesses share with the iOS ones.
        r"|tests/cycle_settle_ondevice_cases\.py$"
        r"|tests/render_settle_ondevice_cases\.py$"
        r"|tests/ondevice_evidence\.py$"
        # The pool-isolation assertion this lane's two-device job gates on — see the iOS fragment.
        r"|scripts/assert_pool_isolation\.py$"
        # The heads-up proof the `notification-banner (adb)` job gates on (BE-0496); no other lane
        # runs it, so a change confined to it would otherwise fire nothing.
        r"|scripts/assert_notification_banner_evidence\.py$"
        r"|\.github/workflows/android-e2e\.yml$"
        r"|\.github/actions/setup-android-toolchain/"
        # The lane's own diagnostics collection (BE-0367): the host-telemetry action every job
        # brackets its emulator step with, and the device-side sweep each job's `script:` invokes.
        # Both run in every KVM job, so a break in either is only visible on this lane.
        r"|\.github/actions/collect-android-diagnostics/"
        r"|scripts/collect_android_diagnostics\.sh$"
        # The script the lane's two-emulator job runs (BE-0298): it boots the second emulator and
        # invokes the isolation assertion, so only this lane can exercise a change to it.
        r"|scripts/android_pool_e2e\.sh$"
        # The display-cutout pin `e2e-visual` runs before its pixel compare: only this lane runs it.
        r"|scripts/android_pin_display_cutout\.sh$"
    ),
    "web": (
        r"|bajutsu/common/drivers/playwright/"
        # The web lifecycle environment (browser launch, context teardown) — the web half of the
        # `platform_lifecycle/` carve-out.
        r"|bajutsu/common/platform_lifecycle/environments/web\.py$"
        # The real provisioner the `onboarding (doctor / provision)` job runs as `python -m
        # bajutsu.common.provisioning.provision --backend web` (BE-0304) to install Chromium for
        # real. Web-only: no other lane invokes it, and the lanes never run `scripts/install.sh`,
        # its other caller.
        r"|bajutsu/common/provisioning/provision/"
        r"|bajutsu/codegen/(?:playwright|_playwright_dict_match)\.py$"
        r"|bajutsu/record/"
        # The serve-UI dogfood (BE-0058) drives the served SPA, so the serve backend and its templates
        # are web-CI-relevant whenever they change, not only when the harness itself does.
        r"|bajutsu/serve/"
        r"|bajutsu/templates/"
        r"|demos/serve-ui/"
        r"|demos/web/"
        r"|tests/test_driver_conformance_web\.py$"
        r"|tests/test_dom_query_js_web\.py$"
        r"|tests/report/test_report_logfilter_web\.py$"
        r"|Makefile$"
        # The composite actions that publish the smoke job's evidence; no other lane calls them.
        r"|\.github/actions/post-(?:evidence|pr-artifact)/"
        r"|\.github/workflows/web-e2e\.yml$"
    ),
}

# The part of the shared core that is nevertheless iOS-specific: a change here runs the whole iOS
# gate on the pull request, as a change to the lane's own fragment does.
_IOS_SPECIFIC_SHARED = (
    r"|bajutsu/codegen/xcuitest\.py$"
    r"|bajutsu/common/backend_cli/simctl/"
    r"|bajutsu/common/platform_lifecycle/environments/ios\.py$"
    r"|bajutsu/common/platform_lifecycle/environments/_bundled_runner\.py$"
    r"|bajutsu/common/platform_lifecycle/environments/device_runner/"
    # The leaves above are named so a rename fails the path-existence test. This branch carries the
    # default, so a new module here lands `full` rather than `core`: over-tiering only over-spends,
    # while under-tiering ships an iOS break that only the deferred jobs can see.
    r"|bajutsu/common/platform_lifecycle/environments/(?!android/|web\.py$|fake\.py$)"
    # The on-device conformance and fault-injection harnesses.
    r"|tests/driver_conformance\.py$"
    r"|tests/fault_injection\.py$"
    # The tiering itself, so it never ships without the jobs it decides about having run.
    r"|scripts/e2e_changes\.py$"
)

# A Markdown file outside `bajutsu/` is documentation: no lane builds, installs, or runs it, so it
# fires nothing even where a directory prefix (`demos/`, `BajutsuKit/`, `BajutsuAndroid/`) claims
# the folder it sits in. `bajutsu/` is the exception because the package ships Markdown as data, so
# the lists above classify it like code.
_PROSE_PREFIX = r"(?!(?!bajutsu/).*\.md$)"

# The parallel-run surface the concurrent-device `pool` job guards (BE-0298) — narrower than any
# lane's own fragment above, because that job boots two devices where every other job boots one. It
# holds the code that decides how a run splits across devices and where each worker's evidence lands:
# the runner package (the pool itself, the pipeline that fans scenarios out to it), the whole
# lifecycle package (a change to any device's bring-up or teardown changes what two concurrent leases
# contend over), the two evidence modules that name a scenario's own directory, this module and the
# assertion the job gates on, the Android signal workflow holding the job and its two-emulator script,
# the showcase Android Makefile holding the `e2e-pool` target that job runs, and the Android
# toolchain composite that mints its first device. Over-selects by directory, the same safe direction
# the sweep above takes.
_POOL_PATHS = (
    r"bajutsu/common/runner/"
    r"|bajutsu/common/platform_lifecycle/"
    # `_resolve_lanes`: the `--udid` comma list resolved into the pool and `--workers` capped to its
    # size. The split itself lives here, so a change to it belongs on this surface even though the
    # shared `bajutsu/` sweep above already makes the module lane-relevant.
    r"|bajutsu/run/cli\.py$"
    r"|bajutsu/common/evidence/core/"
    r"|bajutsu/common/evidence/sink\.py$"
    r"|scripts/assert_pool_isolation\.py$"
    r"|scripts/e2e_changes\.py$"
    r"|scripts/android_pool_e2e\.sh$"
    r"|\.github/workflows/android-e2e-signals\.yml$"
    r"|\.github/actions/setup-android-toolchain/"
    r"|demos/showcase/android/Makefile$"
)

_POOL_RE = re.compile(r"^" + _PROSE_PREFIX + r"(?:" + _POOL_PATHS + r")")

# The adb read and actuation core whose behavior branches on the device's API level: the traversal
# writer in the resident server differs below 33, at 33, and from 34 (BE-0537). The gate runs the
# conformance contract on API 34 alone, so a change here also selects `conformance-older-api`, the
# signal job that runs it on the older levels (BE-0561). Over-selects by directory.
_ADB_CORE_PATHS = (
    r"bajutsu/common/drivers/adb/"
    r"|bajutsu/common/drivers/coordinate_tree\.py$"
    r"|bajutsu/common/backend_cli/adb_resident/"
    r"|bajutsu/common/platform_lifecycle/environments/android/"
    r"|BajutsuAndroidUIAutomatorServer/"
    r"|tests/driver_conformance\.py$"
    r"|tests/test_driver_conformance_ondevice_android\.py$"
)

_ADB_CORE_RE = re.compile(r"^" + _PROSE_PREFIX + r"(?:" + _ADB_CORE_PATHS + r")")

# Each on-device lane splits into a gate workflow and a signal workflow (BE-0561). The signal file
# belongs to the signals tier alone: naming it in the shared lane fragment would make a signal-only
# edit fire the whole gate.
_LANE_SIGNAL_PATHS: dict[str, str] = {
    "ios": r"|\.github/workflows/ios-e2e-signals\.yml$",
    "android": r"|\.github/workflows/android-e2e-signals\.yml$",
}

GATE_TIER = "gate"
SIGNALS_TIER = "signals"

# One path is enough to trigger; anchored at the start of each path. Compiled once per lane and tier
# so the positive-list reads as a single source of truth.
_LANE_RE: dict[tuple[str, str], re.Pattern[str]] = {
    (lane, GATE_TIER): re.compile(r"^" + _PROSE_PREFIX + r"(?:" + _RUN_PATH + extra + r")")
    for lane, extra in _LANE_PATHS.items()
} | {
    (lane, SIGNALS_TIER): re.compile(
        r"^" + _PROSE_PREFIX + r"(?:" + _RUN_PATH + _LANE_PATHS[lane] + extra + r")"
    )
    for lane, extra in _LANE_SIGNAL_PATHS.items()
}

DEFAULT_LANE = "ios"

FULL_TIER = "full"
CORE_TIER = "core"
POST_MERGE_TIER = "post-merge"

_IOS_FULL_RE = re.compile(
    r"^"
    + _PROSE_PREFIX
    + r"(?:"
    + (_IOS_SPECIFIC_SHARED + _LANE_PATHS["ios"]).removeprefix("|")
    + r")"
)

# The workflow files each lane's jobs live in, gate first (BE-0561).
_LANE_WORKFLOWS: dict[str, tuple[str, ...]] = {
    "ios": ("ios-e2e.yml", "ios-e2e-signals.yml"),
    "android": ("android-e2e.yml", "android-e2e-signals.yml"),
    "web": ("web-e2e.yml",),
}

# The jobs of each signal workflow (BE-0561). `signal_jobs` selects from these, and a test pins them
# against the workflow's own job ids.
SIGNAL_JOBS: dict[str, tuple[str, ...]] = {
    "ios": ("actuation", "golden", "app-crash", "visual", "network", "device-group"),
    "android": (
        "golden",
        "location-connect",
        "app-crash",
        "notification-banner",
        "device-group",
        "visual",
        "codegen",
        "pool",
        "conformance-older-api",
    ),
}

# The label that asks a pull request to run every signal job (BE-0561).
SIGNALS_LABEL = "e2e-signals"

# The scenario-file subset of each lane's relevant surface (BE-0322). A change confined to these
# files is `scenario-only` and can be narrowed to the jobs that declare a changed scenario; a
# relevant change anywhere else is `shared` and fires the whole lane. The showcase scenarios are the
# iOS and Android scenario files; the web lane's scenarios live under its own demos. Each pattern is
# a subset of the lane's own `_LANE_PATHS` fragment above, so a scenario file is always relevant first.
_LANE_SCENARIO_PATHS: dict[str, str] = {
    "ios": r"demos/showcase/scenarios/",
    "android": r"demos/showcase/scenarios/",
    "web": r"demos/serve-ui/|demos/web/",
}

_LANE_SCENARIO_RE: dict[str, re.Pattern[str]] = {
    lane: re.compile(r"^(?:" + pattern + r")") for lane, pattern in _LANE_SCENARIO_PATHS.items()
}

# Repo root, resolved from this file so the workflow read below works regardless of the invoking cwd.
_REPO_ROOT = Path(__file__).resolve().parent.parent

# A `jobs:` block header, a job id (a 2-space-indented key under it), and a `scenarios:` input line
# (nested deeper inside a step's `with:`). `scenarios:` appears only as the bajutsu-e2e action's
# input in these workflows, so every match is a job's declared scenario (BE-0322). A line scan, not
# a YAML parse, keeps the `changes` job on the standard library — its bare `python3` has no PyYAML.
_JOBS_HEADER_RE = re.compile(r"^jobs:\s*(?:#.*)?$")
# A column-0 key ends the jobs block — but not a column-0 comment, which would otherwise cut the scan
# short and silently drop every job below it (an under-fire that could skip a job exercising a
# changed scenario). Comments and blank lines are skipped, so only a real top-level key stops it.
_TOP_LEVEL_KEY_RE = re.compile(r"^[^\s#]")
_JOB_ID_RE = re.compile(r"^  ([A-Za-z0-9_-]+):\s*(?:#.*)?$")
_SCENARIOS_INPUT_RE = re.compile(r"^\s+scenarios:\s*(.*?)\s*(?:#.*)?$")
# A raw `bajutsu run --scenario <path>` in a `run:` step — the form a job uses when its run is expected
# to fail and the bajutsu-e2e action's exit-code check cannot decide it (iOS `app-crash`).
_RAW_SCENARIO_RE = re.compile(r"--scenario\s+(demos/showcase/scenarios/[\w./-]+\.ya?ml)")
# A job's `if:` selecting itself as `pool` — the mark of a two-device job, which names its scenarios
# without being keyed on them (BE-0298). Matched anywhere in the job's block, since the guard is a
# folded scalar spanning lines.
_POOL_GUARD_RE = re.compile(
    r"contains\(fromJSON\(needs\.changes\.outputs\.signal_jobs\),\s*'pool'\)"
)
# A single unquoted scenario path — the only form these workflows use. A `scenarios:` value that is
# quoted, a block scalar (`|` / `>`), or a multi-item list matches neither and is rejected below, so
# the scanner fails loud into the caller's whole-fleet fallback rather than mis-parsing it silently.
_PLAIN_PATH_RE = re.compile(r"^[\w./-]+$")


def _lane_re(lane: str, tier: str = GATE_TIER) -> re.Pattern[str]:
    """The compiled relevance pattern for ``lane``'s ``tier``.

    Raises:
        ValueError: ``lane`` is none of the known lanes, or it has no ``tier``. ``E2E_LANE`` and
            ``E2E_TIER`` are literals each workflow hard-codes, not user input, so an unrecognized
            value is a config bug — it must fail the `changes` job loudly rather than silently
            substitute another lane's filter, which could under-trigger and let a required
            aggregator report green without exercising this lane.
    """
    if lane not in _LANE_PATHS:
        raise ValueError(f"Unknown E2E lane {lane!r}; expected one of {sorted(_LANE_PATHS)}")
    try:
        return _LANE_RE[(lane, tier)]
    except KeyError:
        raise ValueError(f"E2E lane {lane!r} has no {tier!r} tier") from None


def is_relevant(paths: Iterable[str], lane: str = DEFAULT_LANE, tier: str = GATE_TIER) -> bool:
    """Whether any changed path is one the given lane's E2E jobs actually exercise.

    Raises:
        ValueError: ``lane`` is none of the known lanes (see ``_lane_re``).
    """
    pattern = _lane_re(lane, tier)
    return any(pattern.match(p) for p in paths)


def touches_pool(paths: Iterable[str], lane: str = DEFAULT_LANE, tier: str = GATE_TIER) -> bool:
    """Whether ``lane``'s concurrent-device job should run for this change (BE-0298).

    A conjunction: the change must be relevant to the lane at all *and* touch the parallel-run
    surface. The conjunction is what keeps the Android two-device job from firing on another lane's
    workflow file, which ``_POOL_PATHS`` names without distinguishing. Only the Android lane has such
    a job: the iOS half was withdrawn because two booted Simulators exhaust the hosted macOS runner
    (BE-0298), and a web lane's parallel workers are ``BrowserContext`` lanes with no device to
    contend over (BE-0054) — so those two lanes emit the ``pool`` output and leave it unread.

    Raises:
        ValueError: ``lane`` is unknown — see ``_lane_re``.
    """
    paths = list(paths)
    return is_relevant(paths, lane, tier) and any(_POOL_RE.match(path) for path in paths)


def gate_job_tier(paths: Iterable[str], lane: str = DEFAULT_LANE, event: str = "") -> str:
    """Which of a relevant change's gate jobs run: ``full``, ``core``, or ``post-merge``.

    Only the iOS lane is tiered. ``merge_group`` is ``full``, being the last run before ``main``; a
    scenario-only change is still narrowed within it.
    """
    if lane != DEFAULT_LANE:
        return FULL_TIER
    if event == "push":
        return POST_MERGE_TIER
    if event == "merge_group" or any(_IOS_FULL_RE.match(path) for path in paths):
        return FULL_TIER
    return CORE_TIER


def classify_change(paths: Iterable[str], lane: str = DEFAULT_LANE, tier: str = GATE_TIER) -> str:
    """Partition ``lane``'s changed files into ``none`` / ``scenario-only`` / ``shared`` (BE-0322).

    Returns:
        ``none`` when no changed path is one the lane exercises (skip it, as today); ``scenario-only``
        when every relevant path is a scenario file (the affected jobs can be narrowed); ``shared``
        when a relevant path lies outside the scenario files (shared code that can affect any
        scenario — fire the whole lane). Irrelevant paths (a doc, a roadmap file) are ignored, so
        they never tip a scenario-only change into ``shared``.

    Raises:
        ValueError: ``lane`` is none of the known lanes (see ``_lane_re``).
    """
    pattern = _lane_re(lane, tier)
    relevant = [p for p in paths if pattern.match(p)]
    if not relevant:
        return "none"
    scenario_re = _LANE_SCENARIO_RE[lane]
    return "scenario-only" if all(scenario_re.match(p) for p in relevant) else "shared"


def _is_pool_guard(line: str) -> bool:
    """Whether this line is a two-device job's `if:` guard (BE-0298).

    A comment never counts. The scanner reads the comment block above a job key while `current_job`
    still names the *previous* job, so one prose line quoting the expression — which these workflows'
    comments do routinely — would drop that job from the map with no ``ValueError`` and no whole-fleet
    fallback: the single outcome `job_scenario_map` refuses. Every other pattern in this scanner is
    anchored or comment-aware; this keeps that true of the guard too.
    """
    return not line.lstrip().startswith("#") and _POOL_GUARD_RE.search(line) is not None


# One pass of a line-scanning state machine (jobs block, current job, folded block scalar); its
# branches share that mutable state, so splitting it would thread the state through helpers and
# read less clearly than the scan itself (BE-0386).
def job_scenario_map(workflow_text: str) -> dict[str, set[str]]:  # noqa: C901
    """Map each job to the scenario files it declares, read from a lane's workflow file (BE-0322).

    Reads the ``scenarios:`` inputs already present in the workflow, so the map is a lookup over the
    workflow's own declarations rather than a second list to maintain — it cannot drift from what
    each job runs. A job that declares no scenario — a dimension job (codegen / conformance /
    visual), or a lane with no scenario-keyed jobs at all — is simply absent, so an empty map is
    valid. A line scan keeps the caller on the standard library (the ``changes`` job runs a bare
    ``python3`` with no PyYAML); the format is regular block YAML pinned by the tests.

    A job that selects itself as ``pool`` is dropped even when it declares scenarios (BE-0298). The
    two-device job names the scenarios it runs, but it is not *keyed* on them: editing one of those
    files must not fire a job that boots two devices, and ``select_signal_jobs`` adds ``pool`` only
    on the parallel-run surface.

    Raises:
        ValueError: the text has no ``jobs`` block; a ``scenarios:`` value is a quoted path, a list,
            or a literal block scalar (``|``); or a path in a folded block scalar (``>``/``>-``) is
            not a plain unquoted path. The caller falls back to firing the whole lane rather than
            trusting a mis-parsed map that would narrow the lane wrongly.
    """
    result: dict[str, set[str]] = {}
    pool_keyed: set[str] = set()
    in_jobs = False
    current_job: str | None = None
    # When non-None, we're collecting path lines from a folded block scalar (`>-`/`>`).
    # Stores the job key and the indentation of the `scenarios: >-` line.
    block_collecting: str | None = None
    block_indent: int = 0
    for line in workflow_text.splitlines():
        if block_collecting is not None:
            stripped = line.rstrip()
            if not stripped or stripped.lstrip().startswith("#"):
                continue  # blank / comment inside block scalar
            indent = len(stripped) - len(stripped.lstrip())
            if indent > block_indent:
                path = stripped.strip()
                if not _PLAIN_PATH_RE.match(path):
                    raise ValueError(
                        f"unparseable path {path!r} in block-scalar `scenarios:` of job {block_collecting!r}"
                    )
                result.setdefault(block_collecting, set()).add(path)
                continue
            block_collecting = None  # shallower indent: block scalar ended; fall through
        if _JOBS_HEADER_RE.match(line):
            in_jobs = True
            continue
        if not in_jobs:
            continue
        if _TOP_LEVEL_KEY_RE.match(line):
            break  # a new column-0 key ends the jobs block
        if job_match := _JOB_ID_RE.match(line):
            current_job = job_match.group(1)
        elif current_job is not None and _is_pool_guard(line):
            pool_keyed.add(current_job)
        elif current_job is not None and (scenario_match := _SCENARIOS_INPUT_RE.match(line)):
            value = scenario_match.group(1)
            if value in (">-", ">"):
                block_collecting = current_job
                block_indent = len(line) - len(line.lstrip())
            elif _PLAIN_PATH_RE.match(value):
                result.setdefault(current_job, set()).add(value)
            else:
                raise ValueError(f"unparseable `scenarios:` value {value!r} in job {current_job!r}")
        elif current_job is not None and not line.lstrip().startswith("#"):
            for path in _RAW_SCENARIO_RE.findall(line):
                result.setdefault(current_job, set()).add(path)
    if not in_jobs:
        raise ValueError("workflow YAML has no `jobs` mapping")
    for job in pool_keyed:
        result.pop(job, None)
    return result


# These jobs declare their scenarios in `demos/showcase/Makefile` targets, not in a workflow
# `scenarios:` input (BE-0338). `codegen` codegens and runs the `ui-test` + `ui-test-coverage`
# targets; `visual` runs the `e2e-visual` pixel VRT; `network` runs the `e2e-network` capture / mock /
# redaction lane (BE-0282); `device-group` runs the `e2e-device-group` two-apps-on-one-Simulator lane
# (BE-0447). Their attribution is read from those recipes — the one place the scenarios
# are named — so it cannot be a second copy that a Makefile edit outdates.
# `test_makefile_declared_scenarios_match_the_targets` pins the extracted set, so a target gaining or
# losing a scenario fails `make check` unless the attribution moves with it, the same no-drift
# invariant BE-0322's action-input map holds (`conformance` stays a dimension job: it drives the whole
# harness and declares no scenario subset, so it is deliberately absent here).
_MAKEFILE_JOB_TARGETS: dict[str, tuple[str, ...]] = {
    "codegen": ("ui-test", "ui-test-coverage"),
    "visual": ("e2e-visual",),
    "network": ("e2e-network",),
    "device-group": ("e2e-device-group",),
}

# The Android signal jobs and the `demos/showcase/android/Makefile` targets each runs (BE-0561). Read
# only for the signals tier's `touched`, never for the gate's `affected`: the Android gate keys no job
# on scenarios, so a scenario edit still fires it whole. `pool` stays keyed on the parallel-run surface
# alone (BE-0298), so it is absent here.
_ANDROID_MAKEFILE_JOB_TARGETS: dict[str, tuple[str, ...]] = {
    "golden": ("e2e-golden", "e2e-fallback"),
    "visual": ("e2e-visual",),
    "app-crash": ("e2e-app-crash",),
    "notification-banner": ("e2e-notification-banner",),
    "device-group": ("e2e-device-group",),
    "location-connect": ("e2e-location-connect",),
    "codegen": ("e2e-codegen",),
}

# A `demos/showcase/scenarios/…` YAML path as it appears literally in a Makefile recipe — the same
# repo-root-relative form `changed_files` and `_LANE_SCENARIO_RE` compare against.
_MAKEFILE_SCENARIO_RE = re.compile(r"demos/showcase/scenarios/[\w./-]+\.ya?ml")
# A one-line `NAME := value` assignment, expanded into recipes so a scenario named through a variable
# (`$(CODEGEN_SCENARIO).yaml`) still reads as a literal path.
_MAKEFILE_SIMPLE_VAR_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:?=\s*([\w./-]+)\s*$")


def affected_jobs(changed_scenarios: Iterable[str], job_map: dict[str, set[str]]) -> set[str]:
    """The jobs whose declared scenarios intersect the changed scenario files.

    A scenario reused across jobs (``smoke.yaml``, declared by both ``run`` and ``bundled-runner``)
    selects every job that declares it, because each one exercises it.
    """
    changed = set(changed_scenarios)
    return {job for job, scenarios in job_map.items() if scenarios & changed}


def _makefile_target_scenarios(makefile_text: str, target: str) -> set[str]:
    """The scenario files a Makefile target's recipe names (BE-0338).

    Scans the tab-indented recipe lines following the target header and collects every
    ``demos/showcase/scenarios/…yaml`` path they reference. Blank and comment lines inside the recipe
    are skipped; the first column-0 line that is neither blank nor a comment ends the recipe — so a
    prefix-sharing target (``ui-test`` vs ``ui-test-coverage``) or a comment between recipes never
    bleeds one target's scenarios into another's.
    """
    header_re = re.compile(rf"^{re.escape(target)}\s*:(?!=)")
    variables = {
        m.group(1): m.group(2)
        for line in makefile_text.splitlines()
        if (m := _MAKEFILE_SIMPLE_VAR_RE.match(line))
    }
    scenarios: set[str] = set()
    in_recipe = False
    for line in makefile_text.splitlines():
        if in_recipe:
            if line.startswith("\t"):
                # A tab-then-`#` line is a shell comment `make` never runs, so it names no scenario
                # the target exercises — skip it, the same as a column-0 comment.
                if not line.lstrip().startswith("#"):
                    expanded = line
                    for name, value in variables.items():
                        expanded = expanded.replace(f"$({name})", value)
                    scenarios.update(_MAKEFILE_SCENARIO_RE.findall(expanded))
                continue
            if not line.strip() or line.lstrip().startswith("#"):
                continue  # blank / comment within or just after the recipe
            in_recipe = False  # a real column-0 line ends the recipe
        if header_re.match(line):
            in_recipe = True
    return scenarios


def makefile_job_scenarios(
    makefile_text: str, job_targets: dict[str, tuple[str, ...]] | None = None
) -> dict[str, set[str]]:
    """Map each Makefile-declared job to the scenarios its showcase target runs (BE-0338).

    ``job_targets`` defaults to the iOS showcase map; the Android signals tier passes its own.

    Raises:
        ValueError: a mapped job lists no target at all, or any mapped target names no scenario — a
            recipe rename or a parse failure. The scenario check is per target, not per job: a job
            whose second target still yields scenarios would otherwise hide a first target that
            silently went empty, dropping that target's scenarios from the job's set and
            under-attributing it. Failing on the empty target instead makes the caller fall back to
            firing the whole lane, the same fail-closed direction ``job_scenario_map`` takes.
    """
    result: dict[str, set[str]] = {}
    for job, targets in (_MAKEFILE_JOB_TARGETS if job_targets is None else job_targets).items():
        # The one degenerate input the per-target ladder below cannot see: zero targets iterates zero
        # times, so the job would land in the map with an empty scenario set and then be selected by
        # nothing — a silent under-fire, the direction this module exists to avoid.
        if not targets:
            raise ValueError(f"job {job!r} lists no showcase Makefile target")
        scenarios: set[str] = set()
        for target in targets:
            target_scenarios = _makefile_target_scenarios(makefile_text, target)
            if not target_scenarios:
                raise ValueError(
                    f"showcase Makefile target {target!r} for job {job!r} names no scenarios"
                )
            scenarios |= target_scenarios
        result[job] = scenarios
    return result


def showcase_makefile_text(lane: str = DEFAULT_LANE) -> str | None:
    """The text of ``lane``'s showcase Makefile, or None when it is absent (BE-0338)."""
    path = _REPO_ROOT / "demos" / "showcase" / "Makefile"
    if lane == "android":
        path = _REPO_ROOT / "demos" / "showcase" / "android" / "Makefile"
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None


def _workflow_file_text(name: str) -> str | None:
    try:
        return (_REPO_ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
    except OSError:
        return None


def lane_workflow_text(lane: str, tier: str = GATE_TIER) -> str | None:
    """The text of ``lane``'s ``tier`` workflow file, or None when it is absent."""
    files = _LANE_WORKFLOWS.get(lane, (f"{lane}-e2e.yml",))
    index = 1 if tier == SIGNALS_TIER else 0
    return _workflow_file_text(files[index]) if index < len(files) else None


def lane_workflow_texts(lane: str) -> list[str] | None:
    """The text of every workflow file of ``lane``, or None when any of them is absent (BE-0561)."""
    texts = [_workflow_file_text(name) for name in _LANE_WORKFLOWS.get(lane, (f"{lane}-e2e.yml",))]
    return [text for text in texts if text is not None] if None not in texts else None


def lane_job_scenario_map(lane: str, *workflow_texts: str) -> dict[str, set[str]]:
    """The full job-to-scenario map for ``lane`` (BE-0322 + BE-0338 + BE-0561).

    Each workflow's own ``scenarios:`` declarations (``job_scenario_map``), merged across the lane's
    gate and signal files, plus — on the iOS lane only — the scenarios the showcase Makefile declares
    for ``codegen`` / ``visual`` / ``network`` / ``device-group``, folded in so a change to one of
    them names its job in ``affected``. Android and web key no jobs on scenarios, so their map is the
    workflow map unchanged. Each file is scanned on its own, since the scan stops at the first
    column-0 key after `jobs:` and a concatenation would end at the second file's `name:`.

    Raises:
        ValueError: a workflow YAML, or (on iOS) the showcase Makefile, can't be parsed, or one
            scenario-keyed job id appears in two files. The caller falls back to firing the whole
            lane.
    """
    job_map: dict[str, set[str]] = {}
    for text in workflow_texts:
        file_map = job_scenario_map(text)
        if clash := set(file_map) & set(job_map):
            raise ValueError(f"scenario-keyed job ids in more than one workflow: {sorted(clash)}")
        job_map |= file_map
    if lane == DEFAULT_LANE:
        makefile_text = showcase_makefile_text()
        if makefile_text is None:
            raise ValueError(
                "showcase Makefile is absent; cannot key its Makefile-declared jobs on scenarios"
            )
        for job, scenarios in makefile_job_scenarios(makefile_text).items():
            job_map.setdefault(job, set()).update(scenarios)
    return job_map


def _affected_or_fallback(changed: list[str], lane: str) -> list[str] | None:
    """The scenario-keyed jobs a scenario-only change reached, or None to fire the whole lane.

    None means fall back to the whole fleet — the safe over-selection — when the lane's workflow
    can't be read or parsed, or when a changed scenario is not attributable to any job (a shared
    fragment or a scenario no job runs). A lane with no scenario-keyed jobs (Android, web) lands here
    too: its map is empty, so every changed scenario is unattributable and the whole lane fires.
    """
    texts = lane_workflow_texts(lane)
    if texts is None:
        return None
    try:
        job_map = lane_job_scenario_map(lane, *texts)
    except ValueError:
        return None
    scenario_re = _LANE_SCENARIO_RE[lane]
    changed_scenarios = {p for p in changed if scenario_re.match(p)}
    # An empty `job_map` (a lane with no scenario-keyed jobs) unions to the empty set, so every
    # changed scenario is unattributable and the whole lane fires — the safe over-selection.
    declared = set().union(*job_map.values())
    if changed_scenarios - declared:  # a changed scenario no job declares → fire the whole lane
        return None
    return sorted(affected_jobs(changed_scenarios, job_map))


def changed_files(base: str, head: str) -> list[str]:
    """The PR's own changed files, via a merge-base (three-dot) diff of ``base`` and ``head``."""
    out = subprocess.run(
        ["git", "diff", "--name-only", f"{base}...{head}"],
        capture_output=True,
        text=True,
        check=True,
    )
    return [line for line in out.stdout.splitlines() if line]


def _write_outputs(lines: list[str]) -> None:
    for line in lines:
        print(line)
    if output := os.environ.get("GITHUB_OUTPUT"):
        with Path(output).open("a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")


def _emit(
    relevant: bool, shared: bool, affected: list[str], pool: bool, tier: str = FULL_TIER
) -> None:
    """Print the verdict and append it to ``GITHUB_OUTPUT`` when the workflow provides one.

    Emits the three outputs the lane's jobs read (BE-0322): ``relevant`` (run any metered job at
    all), ``shared`` (a shared-code change — fire the whole lane), and ``affected`` (a JSON array of
    the scenario-keyed jobs a scenario-only change reached; empty unless the change was narrowed),
    plus ``pool`` (the change reached the parallel-run surface, so the two-device job runs — BE-0298)
    and ``tier`` (which gate jobs run; see ``gate_job_tier``).
    """
    _write_outputs(
        [
            f"relevant={str(relevant).lower()}",
            f"shared={str(shared).lower()}",
            f"affected={json.dumps(affected)}",
            f"pool={str(pool).lower()}",
            f"tier={tier}",
        ]
    )


def touched_signal_jobs(changed: Iterable[str], lane: str) -> list[str]:
    """The signal jobs whose own scenarios a change edits (BE-0561).

    Worked out for any change, mixed or shared included, because a signal job runs on a pull request
    that edits its scenarios whatever else the pull request edits. An unreadable workflow or Makefile
    selects every signal job, the same over-selection the gate's fallback takes.
    """
    changed_scenarios = {p for p in changed if _LANE_SCENARIO_RE[lane].match(p)}
    if not changed_scenarios:
        return []
    texts = lane_workflow_texts(lane)
    makefile_text = showcase_makefile_text("android") if lane == "android" else ""
    if texts is None or makefile_text is None:
        return list(SIGNAL_JOBS[lane])
    try:
        job_map = lane_job_scenario_map(lane, *texts)
        if lane == "android":
            job_map |= makefile_job_scenarios(makefile_text, _ANDROID_MAKEFILE_JOB_TARGETS)
    except ValueError:
        return list(SIGNAL_JOBS[lane])
    return sorted(affected_jobs(changed_scenarios, job_map) & set(SIGNAL_JOBS[lane]))


def signals_workflow_changed(changed: Iterable[str], lane: str) -> bool:
    """Whether a change edits the signal workflow itself or the selector that reads it (BE-0561)."""
    pattern = re.compile(
        r"^(?:" + _LANE_SIGNAL_PATHS[lane].removeprefix("|") + r"|scripts/e2e_changes\.py$)"
    )
    return any(pattern.match(path) for path in changed)


def touches_adb_core(paths: Iterable[str]) -> bool:
    """Whether a change reaches the adb core whose behavior differs by API level (BE-0537)."""
    return any(_ADB_CORE_RE.match(path) for path in paths)


def select_signal_jobs(changed: list[str] | None, lane: str, labels: Iterable[str]) -> list[str]:
    """The signal jobs to run for this event (BE-0561).

    Every one when there is no pull request diff (a schedule or a dispatch, ``changed`` None), when
    the pull request carries the ``e2e-signals`` label, or when it edits the signal workflow or this
    selector; otherwise the jobs whose scenarios it edits, plus ``pool`` on the parallel-run surface
    and ``conformance-older-api`` on the API-level-dependent adb core.
    """
    every = list(SIGNAL_JOBS[lane])
    if changed is None or SIGNALS_LABEL in labels or signals_workflow_changed(changed, lane):
        return every
    selected = set(touched_signal_jobs(changed, lane))
    if "pool" in every and touches_pool(changed, lane, SIGNALS_TIER):
        selected.add("pool")
    if "conformance-older-api" in every and touches_adb_core(changed):
        selected.add("conformance-older-api")
    return [job for job in every if job in selected]


def _labels_from_env() -> list[str]:
    raw = os.environ.get("LABELS", "")
    parsed = json.loads(raw) if raw else None
    return [label for label in parsed if isinstance(label, str)] if isinstance(parsed, list) else []


def _emit_signals(changed: list[str] | None, lane: str) -> None:
    """The signals tier's extra outputs: ``touched``, ``signals_changed``, ``adb_core``, and ``signal_jobs``."""
    _write_outputs(
        [
            f"touched={json.dumps(touched_signal_jobs(changed or [], lane))}",
            f"signals_changed={str(signals_workflow_changed(changed or [], lane)).lower()}",
            f"adb_core={str(touches_adb_core(changed or [])).lower()}",
            f"signal_jobs={json.dumps(select_signal_jobs(changed, lane, _labels_from_env()))}",
        ]
    )


def main() -> int:
    lane = os.environ.get("E2E_LANE", DEFAULT_LANE)
    tier = os.environ.get("E2E_TIER", GATE_TIER)
    _lane_re(lane, tier)  # fail loudly on a misconfigured lane or tier before touching git
    base = os.environ.get("BASE_SHA", "")
    head = os.environ.get("HEAD_SHA", "")
    if not base:
        # workflow_dispatch: no PR context, so nothing to path-gate against — run the whole lane,
        # the two-device job included (a manual dispatch is how that job is exercised on demand).
        # An empty base on a push (the first post-merge run, or an API error) is still post-merge.
        after_merge = lane == DEFAULT_LANE and os.environ.get("E2E_EVENT") == "push"
        job_tier = POST_MERGE_TIER if after_merge else FULL_TIER
        _emit(relevant=True, shared=True, affected=[], pool=True, tier=job_tier)
        if tier == SIGNALS_TIER:
            _emit_signals(None, lane)
        return 0

    changed = changed_files(base, head)
    print(f"Lane: {lane} ({tier})")
    print("Changed files:")
    for path in changed:
        print(f"  {path}")

    kind = classify_change(changed, lane, tier)
    if kind == "none":
        _emit(relevant=False, shared=False, affected=[], pool=False)
    else:
        # A scenario-only change narrows to the jobs that declare a changed scenario; anything else —
        # a shared-code change, or a scenario-only change the workflows can't attribute (`None`) —
        # fires the whole lane, the safe over-selection.
        job_tier = gate_job_tier(changed, lane, os.environ.get("E2E_EVENT", ""))
        # The post-merge diff spans every merge since the last green run, so it is not narrowed: a
        # narrowed run would leave jobs skipped and the post-merge failure Issue unable to close.
        narrow = kind == "scenario-only" and job_tier != POST_MERGE_TIER
        affected = _affected_or_fallback(changed, lane) if narrow else None
        _emit(
            relevant=True,
            shared=affected is None,
            affected=affected or [],
            pool=touches_pool(changed, lane, tier),
            tier=job_tier,
        )
    if tier == SIGNALS_TIER:
        _emit_signals(changed, lane)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
