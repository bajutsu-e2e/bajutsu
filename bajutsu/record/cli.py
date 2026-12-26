"""`bajutsu record` — explore the app with AI toward a goal and author a scenario."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Annotated

import typer

from bajutsu.cli._shared import (
    CONFIG_SOURCE_HELP,
    DEFAULT_CONFIG,
    WORKER_CONFIG_HELP,
    _build_alert_guard,
    _command_preconditions_or_exit,
    _device_udid_or_exit,
    _first_run_or_exit,
    _install_command_gate_or_exit,
    _install_usage_ledger,
    _load_device_worker_or_exit,
    _load_effective_with_source,
    _refuse_out_in_checkout,
    _require_ai_credential,
    _resolve_browser,
    _resolve_kind,
    _resolve_language,
    _select_actuator_or_exit,
    _start_hooks_or_exit,
    _warn_onscreen_secrets,
    _with_context_hooks_or_exit,
    _with_headed,
    _with_worker_device,
    resolve_system_alert_handling_flag,
)
from bajutsu.cli.handoff import make_handoff
from bajutsu.common.agents.ai_redaction import ai_redactor
from bajutsu.common.agents.claude import MODEL as _RECORD_MODEL
from bajutsu.common.agents.factory import make_agent
from bajutsu.common.ai import announce_ai
from bajutsu.common.analytics import usage as _usage
from bajutsu.common.backends import capabilities_for_run
from bajutsu.common.config import Effective
from bajutsu.common.devices import errors as device_errors
from bajutsu.common.devices.browsers import BROWSER_KINDS
from bajutsu.common.drivers import base
from bajutsu.common.handoff import HumanHandoffUnavailable
from bajutsu.common.platform_lifecycle import environment_for
from bajutsu.common.run_meta.files import runs_root
from bajutsu.common.run_meta.id import new_run_id
from bajutsu.common.runner import launch_driver
from bajutsu.common.scenario import dump_scenarios
from bajutsu.record.loop import RecordingIncomplete
from bajutsu.record.loop import mask_outside_tokens as mask_secrets
from bajutsu.record.loop import record as record_loop


def _authoring_captures_video(actuator: str, eff: Effective, udid: str) -> bool:
    """Whether `record` tags the authored scenario for a scenario-wide video (BE-0256).

    The Environment seam answers whether the platform records video while authoring at all, but it
    cannot see the target's route: a real iOS device (`runsOn.ios.kind: device`) has no simctl
    video, and `capabilities_for_run` already drops `video` there (BE-0467). Requiring both keeps
    `record` from requesting a capture every replay would then skip (issue #2258).
    """
    seam_records = environment_for(actuator, udid).captures_video()
    return seam_records and base.Capability.VIDEO in capabilities_for_run(actuator, eff, udid)


def _secret_tokens(eff: Effective) -> list[tuple[str, str]]:
    """`(value, "${secrets.NAME}")` pairs for each declared secret with a non-empty env value.

    The counterpart to `run`'s forward secret resolution (`_resolve_secrets`): `record` uses these
    to rewrite a recorded literal back to its token (BE-0120). An env var that is unset *or empty*
    is skipped — an empty value has no literal to tokenize, and matching one would splice the token
    between every character. (`run` keeps the empty binding but its redactor drops empty values the
    same way, so the effect is identical.) Longest value first so a value that is a substring of
    another is substituted before it, never leaving a partial literal in the written scenario.
    """
    pairs = [
        (os.environ[name], f"${{secrets.{name}}}") for name in eff.secrets if os.environ.get(name)
    ]
    return sorted(pairs, key=lambda pair: len(pair[0]), reverse=True)


_SECRET_TOKEN = re.compile(r"\$\{secrets\.([^}]+)\}")


def _record_out_path(
    eff: Effective,
    out: str,
    name: str,
    goal: str,
    target_name: str,
    *,
    checkout_root: Path | None,
) -> Path:
    """Where `record` writes the authored scenario.

    `--out` when given, else an auto-named, never-overwriting `*.yaml` under the target's configured
    `scenarios` dir (same naming as the web UI's Record tab).

    A Git source is **read-only** (BE-0063): an explicit `--out` may not land inside the checkout, and
    with no `--out` the file auto-names under the **current directory** (the configured `scenarios`
    dir is inside the SHA-keyed cache), so an authored scenario is always a reviewable local file.
    """
    from bajutsu.serve import scenario_out_path, unique_scenario_path

    if out:
        target = Path(out)
    else:
        # The auto-name base: the current directory for a Git source (its configured `scenarios` dir
        # is inside the read-only cache), else the local config's configured dir.
        base = (
            Path()
            if checkout_root is not None
            else (Path(eff.evidence_dirs.scenarios) if eff.evidence_dirs.scenarios else None)
        )
        if base is None:
            typer.echo(
                f"target '{target_name}' has no scenarios dir "
                f"(set targets.{target_name}.scenarios, or pass --out)"
            )
            raise typer.Exit(2)
        # The masked `${secrets.NAME}` token would put `$ { }` in the path, which needs shell
        # quoting everywhere; the stem keeps just the secret's name (issue #3191).
        stem = _SECRET_TOKEN.sub(r"\1", name or goal)
        target = unique_scenario_path(scenario_out_path(base, stem))
    # Guard whatever we resolved — including the auto-named cwd path, in case `record` runs from
    # inside the checkout itself — so a generated scenario never lands in the read-only cache.
    _refuse_out_in_checkout(target, checkout_root)
    return target


def record(
    target_name: str = typer.Option(..., "--target"),
    goal: str = typer.Option(..., "--goal", help="natural-language goal to author"),
    out: str = typer.Option(
        "", "--out", help="explicit output path (overrides the target's configured scenarios dir)"
    ),
    name: str = typer.Option(
        "", "--name", help="file name for the authored scenario (auto-named from the goal if blank)"
    ),
    udid: str = typer.Option("booted"),
    backend: str = typer.Option(""),
    erase: bool = typer.Option(
        True,
        "--erase/--no-erase",
        help="erase the device before launching (app must be installed); the target's "
        "subject.reinstall: erase "
        "does not apply here (default: erase)",
    ),
    system_alert_handling: bool | None = typer.Option(
        None,
        "--system-alert-handling/--no-system-alert-handling",
        help="handle unexpected OS prompts while authoring (default: on; uses the same API key)",
    ),
    max_steps: int = typer.Option(
        30,
        "--max-steps",
        help="cap the number of authoring turns (and therefore worst-case token spend); "
        "default 30 (BE-0194)",
    ),
    screenshot: bool = typer.Option(
        True,
        "--screenshot/--no-screenshot",
        help="send a screenshot each turn; --no-screenshot records elements-only (cheaper) when the "
        "app is fully instrumented (BE-0194)",
    ),
    alert_vision_instruction: str = typer.Option(
        "",
        "--alert-vision-instruction",
        help="free text the AI vision guard reads instead of dismissing the prompt",
    ),
    headed: bool | None = typer.Option(
        None,
        "--headed/--no-headed",
        help="web backend: author against a visible (headed, slow-motion) browser instead of "
        "headless; overrides the target's driver.headless",
    ),
    browser: str = typer.Option(
        "",
        "--browser",
        help=f"web backend: browser to author against — {' / '.join(BROWSER_KINDS)}; "
        "overrides the target's runsOn.browser.kind (default: chromium)",
    ),
    kind: str = typer.Option(
        "",
        "--kind",
        help="iOS and Android: the one of the target's runsOn.<platform>.kind to author on — "
        "simulator / device on iOS, emulator / device on Android; a kind the target does not "
        "declare exits 2 (default: the first listed kind; an any target takes the first candidate "
        "kind with a fitting device, virtual first)",
    ),
    language: str = typer.Option(
        "",
        "--language",
        help="AI output language for the authored prose (from: provenance, reasoning) — "
        "ja / en / auto; overrides `ai.language`, default leaves the config (auto follows the goal)",
    ),
    config_origin: str = typer.Option(
        "operator", "--config-source", hidden=True, help=CONFIG_SOURCE_HELP
    ),
    handoff: str = typer.Option(
        "auto",
        "--handoff",
        hidden=True,
        help="human-in-the-loop handoff responder (BE-0179): auto (interactive when stdin is a TTY, "
        "else none) | prompt | stream (serve sets this) | off",
    ),
    worker_config: Annotated[
        Path | None, typer.Option("--worker-config", help=WORKER_CONFIG_HELP)
    ] = None,
    config: str = typer.Option(DEFAULT_CONFIG),
) -> None:
    """Explore the app with AI toward a goal and write the recorded scenario.

    With `--out` it writes there; otherwise it auto-names a file under the target's configured
    `scenarios` dir — or, for a read-only Git `--config`, under the current directory (BE-0063).
    """
    eff, _source, checkout_root = _load_effective_with_source(config, target_name)
    # --headed/--no-headed overrides the target's `driver.headless` (web only; iOS ignores it).
    eff = _with_headed(eff, headed)
    # --kind picks one of the target's `runsOn.<platform>.kind` (iOS and Android; BE-0468, BE-0518).
    eff = _resolve_kind(eff, kind, single=True)
    # --browser overrides the target's `runsOn.browser.kind` (web only; flag > config > chromium).
    eff = _resolve_browser(eff, browser)
    # --language overrides the target's `ai.language` (flag > config > auto), BE-0188.
    eff = _resolve_language(eff, language)
    # The file name and the console carry the goal too, so both take the masked form; only the
    # agent reads the real goal (issue #2994).
    secret_tokens = _secret_tokens(eff)
    shown_goal = mask_secrets(goal, secret_tokens)
    out_path = _record_out_path(
        eff,
        out,
        mask_secrets(name, secret_tokens),
        shown_goal,
        target_name,
        checkout_root=checkout_root,
    )
    # Attribute this session's AI tokens/cost to the `record` command (BE-0196) — reporting only,
    # never on a verdict path; the ledger only persists when configured.
    _install_usage_ledger(eff, "record", scenario=out_path.stem)
    before = _usage.snapshot()
    before_cat = _usage.snapshot_by_category()  # for the per-category breakdown (BE-0194 §4)
    worker = _load_device_worker_or_exit(worker_config)
    # The worker's command policy governs the config's server and runner build (BE-0492). Installed
    # before the credential check, which reads `ai.keyEnv` under the same policy's secret scope.
    _install_command_gate_or_exit(config_origin, worker, config_dir=eff.base_dir)
    # Fail closed (BE-0047): the authoring agent and the alert guard both reach the model via the
    # resolved SDK provider (Anthropic / Bedrock / ant), so a missing credential is an actionable
    # error here, not a quiet fallback.
    _require_ai_credential(eff)
    # Disclose that on-screen secrets are not redacted from the screenshots sent to the AI or
    # stored under runs/ (BE-0151), before the authoring loop starts.
    _warn_onscreen_secrets(eff)
    # Mask the textual model inputs (element trees, the alert instruction) before they leave the
    # process; the screenshot is sent as-is — images cannot be pixel-masked (BE-0047).
    redactor = ai_redactor(eff)
    authoring_agent = make_agent(ai=eff.ai, redactor=redactor)
    eff = _with_worker_device(eff, worker)
    actuator, _ = _select_actuator_or_exit(backend, eff, [], worker)
    # The device comes through the target's provider, as in `run`: the `--udid` pool, or the grid
    # an `appium` environment names (BE-0452).
    udid = _device_udid_or_exit(eff, udid)
    # Under `runsOn` conditions the command takes the first run's device, never several (BE-0452).
    eff, udid = _first_run_or_exit(eff, actuator, udid)
    alert_guard = None
    # The guard is on unless the flag turns it off: a config can answer or leave a prompt by name,
    # but carries no switch for the whole guard (BE-0473).
    if resolve_system_alert_handling_flag(system_alert_handling, default=True):
        alert_guard = _build_alert_guard(eff, redactor, alert_vision_instruction)
    # Resolve through the selected environment's own device lookup, as `repl` does: simctl for the
    # local iOS route, the endpoint as is for an `appium` grid, and no device at all for the web.
    udid = environment_for(actuator, udid).resolve_device(udid)

    # Run the target's `beforeRun` hooks if it declares any (BE-0491) — the bring-up that replaced
    # `services.server`, so a web target's own host is serving before the browser opens. The
    # matching `afterRun` runs when this command exits (atexit).
    hook_run_id = new_run_id("record-")
    session = _start_hooks_or_exit(
        eff,
        run_id=hook_run_id,
        runs_dir=runs_root(),
        run_dir=runs_root() / hook_run_id,
        teardown_at_exit=True,
        scenarioless=True,
        actuator=actuator,
        udid_spec=udid,
    )
    eff = _with_context_hooks_or_exit(eff, session)

    # Narrate the otherwise-silent device work (reinstall + boot + launch) so the watcher
    # knows what's happening before the agent takes over. Progress goes to stderr, like the
    # record loop's own stream, leaving stdout for the final result line.
    def say(msg: str) -> None:
        typer.echo(msg, err=True)

    announce_ai(say, default_model=_RECORD_MODEL, ai=eff.ai)
    # Resolve the handoff responder before the slow device boot, so an invalid --handoff mode fails
    # fast and cleanly (BE-0179) rather than after launching, or as an uncaught traceback.
    try:
        handoff_responder = make_handoff(handoff, say=say)
    except ValueError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(2) from None
    preconditions = _command_preconditions_or_exit(eff, erase=erase)
    say(
        f"⚙️  preparing the simulator — installing and launching {target_name} (this can take a moment) …"
    )
    try:
        driver, _readiness = launch_driver(udid, eff, actuator, preconditions)
    except (device_errors.DeviceError, base.UnsupportedAction) as e:
        typer.echo(str(e))
        raise typer.Exit(2) from None
    # Read again: a device lease merges its variables into the environment after the early read
    # that named the file, and a secret it supplies must be masked too.
    secret_tokens = _secret_tokens(eff)
    say(f"✅ app is up — authoring toward the goal: {mask_secrets(goal, secret_tokens)!r}")

    def report_usage() -> None:
        # Report what the authoring (and alert-guard) AI consumed; to stderr, like the progress
        # narration, so stdout stays the single result line. The one-line total is followed by a
        # per-category breakdown (plan / next_action / alert-guard) so a token-saving change is
        # measurable (BE-0194 §4) — reporting only, never on the pass/fail path.
        spent = _usage.snapshot() - before
        if spent.calls:
            typer.echo(spent.render(), err=True)
            for line in _usage.breakdown_lines(before_cat, _usage.snapshot_by_category()):
                typer.echo(line, err=True)

    try:
        scenario = record_loop(
            driver,
            goal,
            authoring_agent,
            name=goal,
            max_steps=max_steps,
            with_screenshot=screenshot,
            alert_guard=alert_guard,
            secret_tokens=secret_tokens,
            # Whether to record a scenario-wide screen video while authoring is the platform's to
            # answer, behind the Environment seam (BE-0256): the simctl-backed Simulator (xcuitest)
            # records via a simctl interval, web captures by other means during replay, and the fake
            # actuator has no device. Asking the seam is what fixes xcuitest, which a per-actuator
            # name test historically skipped silently; the run's capabilities narrow it per route.
            capture_video=_authoring_captures_video(actuator, eff, udid),
            report=say,
            # A "needs human" turn hands off to this responder; with no responder (CI, non-interactive)
            # the loop raises below rather than hanging or guessing (BE-0179).
            handoff=handoff_responder,
        )
    except HumanHandoffUnavailable as e:
        # Deterministic under automation: a flow that needs a human is a clean, labeled non-zero
        # exit, not a hang and not an AI guess (BE-0179).
        typer.echo(f"this flow needs human handoff ({e}); re-record interactively", err=True)
        report_usage()  # the plan and every turn up to the handoff were spent
        raise typer.Exit(3) from None
    except RecordingIncomplete as e:
        # No file: a scenario with no assertion passes in `run` whatever the app does, so writing
        # one would hand the author a test that verifies nothing.
        typer.echo(
            f"recording incomplete ({e.reason}) after {len(e.steps)} step(s); "
            "no scenario written — refine the goal or raise --max-steps, then record again",
            err=True,
        )
        # An unfinished recording is the costly outcome, so its spend is reported too.
        report_usage()
        raise typer.Exit(1) from None
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(dump_scenarios([scenario]), encoding="utf-8")
    typer.echo(f"recorded {len(scenario.steps)} steps -> {out_path}")
    report_usage()


def register(app: typer.Typer) -> None:
    """Register this command on the Typer app."""
    app.command()(record)
