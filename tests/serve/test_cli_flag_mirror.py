"""serve derives its launch argv from the CLI's own option metadata (BE-0134).

These lock the single-source-of-truth contract: every `run`/`record`/`crawl` flag is classified
(so a new CLI flag can't be silently unreachable from serve), an unknown name is rejected (so a
renamed/removed flag is caught), and `_render` maps values to the right on/off form.
"""

from __future__ import annotations

import pytest

from bajutsu.serve import _cli_flags as cf


def _option_names(name: cf.Command) -> set[str]:
    return set(cf.option_names(name))


# --- completeness: every CLI flag is classified, so a new one can't slip through unnoticed ---


def test_run_flag_surface_is_fully_classified() -> None:
    # Base args run_command emits by position, and the flags serve intentionally does not expose:
    # evidence_store is env-driven (BAJUTSU_EVIDENCE_STORE), and score is a CI-log convention tell
    # (doctor's grade to stderr) that serve's own UI supersedes. Everything else must be
    # pass-through-able.
    base_handled = {"target_name", "scenario", "config", "progress"}
    # ios_tipkit_handling stays CLI-only: it is a per-scenario iOS guard, and a serve user sets it as
    # `iosTipKitHandling` in the scenario file serve already edits, rather than as a run-wide toggle.
    # trace_driver (BE-0415) is the same kind of investigator-only diagnostic as score, not an
    # artifact serve's UI offers a download for the way --zip's runs/<id>.zip is; wiring it through
    # would add commands.py/dispatch.py plumbing this item's own design never asked for.
    # step / break_at / break_on_fail open an interactive terminal prompt, and a serve-spawned run has
    # no terminal, so `run` would refuse them with exit 2; serve's own live view is a separate surface.
    not_serve_exposed = {
        "evidence_store",
        "score",
        "ios_tipkit_handling",
        "trace_driver",
        "step",
        "break_at",
        "break_on_fail",
        # The server is not a worker (BE-0450): the worker appends its own `--worker-config` to the
        # leased command, so the server never sets it.
        "worker_config",
        # --kind (BE-0468) narrows a target's iOS kinds on the command line; serve's run request has
        # no field for it yet, so a hosted run covers every kind the target lists.
        "kind",
        # serve forces the build itself (`Job.rebuild`) before it spawns the run, so the spawned run
        # never takes --rebuild and one job builds the app once.
        "rebuild",
        # The worker stamps it from the job spec's own field (BE-0501), so serve's argv never does.
        "scenario_source",
        # --log-level picks the iOS deviceLog's `log stream --level`. Serve's run request has no
        # field for it yet, so a hosted run captures at the default, info.
        "log_level",
        # --maestro (BE-0567) is a command-line migration path: serve lists and edits Bajutsu
        # scenarios, and `--maestro-dump` turns a flow into one.
        "maestro",
        "maestro_dump",
        # --rerun-failed (BE-0531) is a command-line step: the serve run view has no rerun button.
        "rerun_failed",
        "maestro_timeout",
        "maestro_while_max",
    }
    pass_through = {
        "backend",
        "udid",
        "workers",
        "erase",
        "system_alert_handling",
        "headed",
        "baselines",
        "runs_dir",
        "config_origin",
        "browser",
        "browsers",
        "tag",
        "exclude",
        "schemas",
        "goldens",
        "network",
        "log_predicate",
        "log_subsystem",
        "alert_poll_interval",
        "zip_run",
        "config_offline",
        "require_pinned_config",
        "touch_markers",
        # The run-history label serve resolves at enqueue and passes through, so the spawned run's
        # manifest carries the same partition the run row does (BE-0404 unit 2).
        "label",
    }
    buckets = [base_handled, not_serve_exposed, pass_through]
    # disjoint
    for i, a in enumerate(buckets):
        for b in buckets[i + 1 :]:
            assert not (a & b), f"buckets overlap: {a & b}"
    # exhaustive: a new CLI flag lands here and fails this until classified.
    assert base_handled | not_serve_exposed | pass_through == _option_names("run")
    # every pass-through name is a real flag_args can render (no typo in the list above).
    assert not (pass_through - _option_names("run"))


def test_record_flag_surface_is_fully_classified() -> None:
    base_handled = {"target_name", "goal", "config", "out"}
    # name is redundant (serve computes --out); browser and the vision instruction aren't exposed
    # via serve yet.
    # language (BE-0188) is env-driven for serve (BAJUTSU_AI_LANGUAGE, set via /api/provider), like
    # effort/provider — the spawned job inherits it, so serve doesn't pass a per-launch --language.
    # max_steps/screenshot are CLI token-budget knobs (BE-0194); serve doesn't surface them yet.
    not_serve_exposed = {
        "name",
        "browser",
        "alert_vision_instruction",
        "language",
        "max_steps",
        "screenshot",
        # Only the run request reaches an appium grid through serve (BE-0452); a hosted record
        # stays local, so serve passes no worker file.
        "worker_config",
        # --kind (BE-0468): a hosted record takes the target's first kind, as `--kind` is unset.
        "kind",
    }
    pass_through = {"backend", "udid", "erase", "system_alert_handling", "headed", "config_origin"}
    # serve forces --handoff to `stream` (a human at the browser answers over SSE), never a knob (BE-0179).
    serve_forced = {"handoff"}
    assert base_handled | not_serve_exposed | pass_through | serve_forced == _option_names("record")


def test_crawl_flag_surface_is_fully_classified() -> None:
    base_handled = {"target_name", "out", "config", "max_screens", "max_steps"}
    # language (BE-0188) is env-driven for serve (BAJUTSU_AI_LANGUAGE), like effort — see record above.
    # Only the run request reaches an appium grid through serve (BE-0452); a hosted crawl stays
    # local, so serve passes no worker file.
    # --kind (BE-0468): a hosted crawl takes the target's first kind, as `--kind` is unset.
    not_serve_exposed = {
        "prune_global",
        "alert_vision_instruction",
        "language",
        "worker_config",
        "kind",
    }
    pass_through = {
        "backend",
        "udid",
        "workers",
        "erase",
        "system_alert_handling",
        "headed",
        "resume_src",
        "resume_key",
        "continue_crawl",
        "config_origin",
    }
    assert base_handled | not_serve_exposed | pass_through == _option_names("crawl")


def test_triage_flag_surface_is_fully_classified() -> None:
    # run_dir is a positional argument (not an option); --config is passed directly by triage_command.
    base_handled = {"config"}
    # The CLI-only apply/rerun flow: serve previews with --apply then writes through POST /api/scenario,
    # so it never drives --write/--rerun (nor the --rerun-only backend/udid), passes the run dir
    # positionally rather than via --runs, and triages the run's first failed scenario rather than
    # forwarding a --scenario name filter (BE-0147). --flaky/--history are the CLI-only cross-run mode
    # (BE-0220 Half 2); the serve panel is Half 1's flakiness ranking, not this AI proposal.
    not_serve_exposed = {
        "runs",
        "write",
        "rerun",
        "backend",
        "udid",
        "scenario",
        "flaky",
        "history",
        "worker_config",  # forwarded to --rerun's run, which serve never asks for (BE-0452)
    }
    pass_through = {"target_name", "ai", "apply", "json_out"}
    assert base_handled | not_serve_exposed | pass_through == _option_names("triage")


# --- drift: an unknown param name is rejected (catches a renamed/removed CLI flag) ---


def test_flag_args_rejects_unknown_param() -> None:
    with pytest.raises(ValueError, match="not an option"):
        cf.flag_args("run", {"definitely_not_a_flag": "x"})


# --- rendering: value maps to the right on/off form ---


def test_render_bool_flag_pair() -> None:
    assert cf.flag_args("run", {"erase": True}) == ["--erase"]
    assert cf.flag_args("run", {"erase": False}) == ["--no-erase"]
    assert cf.flag_args("run", {"erase": None}) == []  # tri-state: leave the default
    # An empty string is the "unset" sentinel for every option, bool flags included — it must not
    # be read as the off side (which would force --no-erase and silently wipe the device).
    assert cf.flag_args("run", {"erase": ""}) == []


def test_render_store_true_flag_cannot_force_off() -> None:
    # --zip has no --no-zip; True emits it, False/None emit nothing (can't be forced off).
    assert cf.flag_args("run", {"zip_run": True}) == ["--zip"]
    assert cf.flag_args("run", {"zip_run": False}) == []
    assert cf.flag_args("run", {"zip_run": None}) == []


def test_render_value_option_omits_empty() -> None:
    assert cf.flag_args("run", {"tag": "smoke"}) == ["--tag", "smoke"]
    assert cf.flag_args("run", {"tag": ""}) == []  # serve's "unset" sentinel
    assert cf.flag_args("run", {"tag": None}) == []


def test_the_internal_run_module_takes_exactly_runs_flags() -> None:
    # The spec builders emit `python -m bajutsu.run.internal` (BE-0449), so the classification above
    # covers it only while its flag surface is `run`'s own.
    from typer.main import get_command

    from bajutsu.run.internal import build_app

    params = get_command(build_app()).params
    assert {p.name for p in params} == _option_names("run")
