"""`bajutsu serve` — a local web UI to author scenarios and run them.

A Tier-1 convenience (authoring / operation), **never part of the CI gate**.  Two top-level
tabs over the CLI: **Record** authors a scenario from a natural-language goal (``python -m
bajutsu record …``), streaming the agent's turn-by-turn progress and writing the result under
the scenarios dir; **Replay** runs a scenario (``python -m bajutsu.run.internal …``, the body
of ``bajutsu run``) and shows its self-contained ``report.html``.  Each request queues a job that a
``bajutsu worker`` runs (the server never runs one itself, BE-0449), its output streams back, and
the produced ``runs/<id>/`` tree is served so the report's relative asset links resolve.  The default transport is stdlib-only — the same
``ThreadingHTTPServer`` approach as the network collector ([[network]]); ``--asgi`` instead serves
the same UI/API as a FastAPI app over uvicorn (a base dependency, loaded lazily), the transport
the hosted backend uses (BE-0015).

Split into submodules:

* **helpers** — pure query/path/validation functions (no server state)
* **commands** — CLI command builders (the ``python -m bajutsu …`` argv a request spawns)
* **state** — the ``ServeState`` container and its ``Job``/``StoreBundle`` value types
* **jobs** — the run/cancel/build execution lifecycle that mutates a ``Job``
* **handler** — HTTP request handler, ``make_server``, and the embedded SPA
* **bootstrap** — reads the environment, wires ``ServeState``, and starts a transport
"""

from __future__ import annotations

from bajutsu.serve.artifacts import Artifact, ArtifactStore, LocalArtifactStore
from bajutsu.serve.bootstrap import (
    SERVE_BACKENDS,
    MissingServerExtra,
    make_asgi_server,
    serve,
    worker_platforms,
)
from bajutsu.serve.commands import _int, crawl_command, record_command, run_command, triage_command
from bajutsu.serve.executor import UNQUEUED_LINE, RunExecutor, UnqueuedExecutor
from bajutsu.serve.handler import make_server
from bajutsu.serve.helpers import (
    ServeStartupError,
    _scenario_path,
    list_crawl_runs,
    list_fs,
    list_runs,
    list_scenarios,
    list_simulators,
    list_targets,
    load_serve_config_file,
    mask_secret,
    parse_byte_range,
    range_reply,
    scenario_out_path,
    target_build_info,
    target_scenarios_dir,
    unique_scenario_path,
    valid_backend,
    valid_run_id,
    valid_udid,
)
from bajutsu.serve.jobs import cancel_job, run_job
from bajutsu.serve.launchagent import launchagent_plist
from bajutsu.serve.logbus import InMemoryLogBus, LiveLineBudget, LogBus
from bajutsu.serve.scenarios import (
    LocalScenarioScope,
    LocalScenarioStore,
    ScenarioScope,
    ScenarioStore,
)
from bajutsu.serve.state import JOB_KINDS, Job, Popen, ServeState

__all__ = [
    "JOB_KINDS",
    "SERVE_BACKENDS",
    "UNQUEUED_LINE",
    "Artifact",
    "ArtifactStore",
    "InMemoryLogBus",
    "Job",
    "LiveLineBudget",
    "LocalArtifactStore",
    "LocalScenarioScope",
    "LocalScenarioStore",
    "LogBus",
    "MissingServerExtra",
    "Popen",
    "RunExecutor",
    "ScenarioScope",
    "ScenarioStore",
    "ServeStartupError",
    "ServeState",
    "UnqueuedExecutor",
    "_int",
    "_scenario_path",
    "cancel_job",
    "crawl_command",
    "launchagent_plist",
    "list_crawl_runs",
    "list_fs",
    "list_runs",
    "list_scenarios",
    "list_simulators",
    "list_targets",
    "load_serve_config_file",
    "make_asgi_server",
    "make_server",
    "mask_secret",
    "parse_byte_range",
    "range_reply",
    "record_command",
    "run_command",
    "run_job",
    "scenario_out_path",
    "serve",
    "target_build_info",
    "target_scenarios_dir",
    "triage_command",
    "unique_scenario_path",
    "valid_backend",
    "valid_run_id",
    "valid_udid",
    "worker_platforms",
]
